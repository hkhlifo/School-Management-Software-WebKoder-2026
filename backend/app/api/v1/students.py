import csv
from datetime import date, datetime, timezone
import io
from typing import Any, Dict, List, Optional
import uuid
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from sqlalchemy import Integer, case, cast, distinct, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import config as app_config
from app.core.client_ip import get_client_ip
from app.core.dependencies import require_admin, require_principal
from app.core.login_throttle import LoginThrottle
from app.core.tenant_context import (
    current_tenant_ctx,
    find_tenant_by_code,
    resolve_active_school_id,
    resolve_tenant_for_user,
)
from app.core.turnstile import require_turnstile
from app.db.principal_sessions import execute_school_login, principal_routing_enabled
from app.db.session import apply_pg_tenant_gucs, get_db_session, get_login_db_session
from app.middleware.tenant import get_current_school_id, get_current_user_id, get_current_user_role
from app.models.academic import AcademicYear, Class, Section
from app.models.student_lifecycle import (
    AgeOverrideRequest,
    GuardianRelationship,
    OverrideDecision,
    StudentEnrollment,
    StudentLifecycleStatus,
    StudentProfile,
)
from app.models.user import User
from app.schemas.academic import ApiResponse
from app.schemas.student_enrollment import (
    AgeEligibilityCheckResponse,
    AgeOverrideDecisionRequest,
    AgeOverrideRequestCreate,
    DirectAdmissionRequest,
    DirectAdmissionResponse,
    DuplicateCandidate,
    GuardianInput,
    LifecycleTransitionRequest,
    LoginRequest,
    OTPChallengeRequest,
    OTPVerifyRequest,
    ParentLoginCreateRequest,
    ParentLoginResponse,
    PlacementChangeRequest,
    RolloverPreviewResponse,
    RolloverRunRequest,
    RolloverRunResponse,
    StudentEnrollmentResponse,
    StudentProfileResponse,
    StudentUpdateRequest,
)
from app.services.credential import CredentialService
from app.services.guardian_service import GuardianService
from app.services.parent_login import ParentLoginService
from app.services.rollover_engine import RolloverEngine
from app.services.student_admission import StudentAdmissionService
from app.services.student_lifecycle import StudentLifecycleService
from app.services.student_rate_limit import RateLimitExceededError, StudentRateLimitService

router = APIRouter(prefix="/students", tags=["Student Management"])


def require_school_id() -> str:
    sid = resolve_active_school_id() or get_current_school_id()
    if not sid:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Tenant context missing.")
    return sid


def get_request_id(request: Request) -> str:
    return request.headers.get("X-Request-Id") or f"req-{uuid.uuid4().hex[:12]}"


# ---------------------------------------------------------------------------
# ADMISSION & ONBOARDING
# ---------------------------------------------------------------------------

@router.post("", response_model=ApiResponse[DirectAdmissionResponse], status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_principal)])
async def direct_admit_student(
    request: Request,
    payload: DirectAdmissionRequest,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    req_id = get_request_id(request)
    resp = await StudentAdmissionService.direct_admit(
        session=session,
        school_id=school_id,
        payload=payload,
        actor_user_id=actor_id,
        request_id=req_id,
    )
    return ApiResponse(data=resp, message="Student admitted successfully.", meta={"request_id": req_id})


def _parse_dob(raw: str) -> date:
    cleaned = raw.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Invalid date_of_birth '{raw}'. Use YYYY-MM-DD or DD/MM/YYYY.")


def _pick_csv_val(row: Dict[str, str], *aliases: str) -> str:
    for alias in aliases:
        val = row.get(alias)
        if val is not None and str(val).strip():
            return str(val).strip()
    return ""


@router.post("/bulk-import", response_model=ApiResponse[Dict[str, Any]], status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_principal)])
async def bulk_import_students(
    request: Request,
    academic_session_id: str = Form(...),
    class_id: str = Form(...),
    section_id: Optional[str] = Form(None),
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    req_id = get_request_id(request)

    ay = await session.scalar(
        select(AcademicYear).where(AcademicYear.id == academic_session_id, AcademicYear.school_id == school_id)
    )
    if not ay:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Selected academic year not found.")

    cls = await session.scalar(
        select(Class).where(Class.id == class_id, Class.school_id == school_id)
    )
    if not cls:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Selected class not found.")

    clean_section_id = (section_id or "").strip() or None
    if clean_section_id:
        sec = await session.scalar(
            select(Section).where(
                Section.id == clean_section_id,
                Section.class_id == class_id,
                Section.school_id == school_id,
            )
        )
        if not sec:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Selected section not found for this class.")

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded CSV file is empty.")
    if len(raw_bytes) > 5 * 1024 * 1024:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="CSV file exceeds 5 MB limit.")

    try:
        decoded = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        decoded = raw_bytes.decode("latin-1")

    reader = csv.DictReader(io.StringIO(decoded))
    if not reader.fieldnames:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="CSV file is missing a header row.")

    imported: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    total_rows = 0

    for row_num, raw_row in enumerate(reader, start=2):
        # Normalize keys to lowercase snake_case
        norm_row: Dict[str, str] = {}
        for k, v in raw_row.items():
            if k is None:
                continue
            nk = k.strip().lower().replace(" ", "_").replace("-", "_")
            norm_row[nk] = (v or "").strip()

        if not any(norm_row.values()):
            continue

        total_rows += 1
        full_name = _pick_csv_val(norm_row, "full_name", "student_name", "name")
        dob_raw = _pick_csv_val(norm_row, "date_of_birth", "dob", "birth_date")

        if not full_name or len(full_name) < 2:
            errors.append({"row": row_num, "full_name": full_name or "—", "reason": "Missing or invalid full_name."})
            continue
        if not dob_raw:
            errors.append({"row": row_num, "full_name": full_name, "reason": "Missing date_of_birth."})
            continue

        try:
            dob = _parse_dob(dob_raw)
        except ValueError as ve:
            errors.append({"row": row_num, "full_name": full_name, "reason": str(ve)})
            continue

        gender = (_pick_csv_val(norm_row, "gender") or "MALE").upper()
        primary_contact = _pick_csv_val(norm_row, "primary_contact_number", "primary_phone", "phone", "mobile", "contact")
        secondary_contact = _pick_csv_val(norm_row, "secondary_contact_number", "secondary_phone", "alternate_phone")
        student_email = _pick_csv_val(norm_row, "student_email", "email")
        guardian_name = _pick_csv_val(norm_row, "guardian_name", "parent_name", "father_name", "mother_name")
        guardian_phone = _pick_csv_val(norm_row, "guardian_phone", "parent_phone", "guardian_mobile") or primary_contact
        guardian_email = _pick_csv_val(
            norm_row,
            "guardian_email",
            "parent_email",
            "father_email",
            "mother_email",
            "guardian_contact_email",
        )
        guardian_rel = (_pick_csv_val(norm_row, "guardian_relationship", "relationship", "relation") or "FATHER").upper()

        guardians: List[GuardianInput] = []
        if guardian_name and len(guardian_name) >= 2:
            guardians.append(
                GuardianInput(
                    full_name=guardian_name,
                    phone=guardian_phone or None,
                    email=guardian_email or None,
                    relationship_type=guardian_rel[:32],
                    is_primary_contact=True,
                )
            )

        try:
            payload = DirectAdmissionRequest(
                full_name=full_name,
                date_of_birth=dob,
                gender=gender,
                primary_contact_number=primary_contact if len(primary_contact) >= 7 else None,
                secondary_contact_number=secondary_contact if len(secondary_contact) >= 7 else None,
                student_email=student_email or None,
                academic_session_id=academic_session_id,
                class_id=class_id,
                section_id=clean_section_id,
                guardians=guardians,
            )
            async with session.begin_nested():
                resp = await StudentAdmissionService.direct_admit(
                    session=session,
                    school_id=school_id,
                    payload=payload,
                    actor_user_id=actor_id,
                    request_id=req_id,
                    invitation_source="BULK_IMPORT",
                )
            imported.append(
                {
                    "row": row_num,
                    "student_id": resp.student_id,
                    "full_name": full_name,
                    "admission_number": resp.admission_number,
                    "temporary_password": resp.temporary_activation_token or "",
                }
            )
        except HTTPException as he:
            errors.append({"row": row_num, "full_name": full_name, "reason": str(he.detail)})
        except Exception as exc:
            errors.append({"row": row_num, "full_name": full_name, "reason": str(exc)})

    if total_rows == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No student rows found in CSV file.")

    return ApiResponse(
        data={
            "total_rows": total_rows,
            "imported_count": len(imported),
            "failed_count": len(errors),
            "imported": imported,
            "errors": errors,
        },
        message=f"Imported {len(imported)} of {total_rows} student(s).",
        meta={"request_id": req_id},
    )


@router.get("/duplicate-check", response_model=ApiResponse[List[DuplicateCandidate]], dependencies=[Depends(require_principal)])
async def check_duplicates(
    full_name: str = Query(..., min_length=2),
    date_of_birth: Optional[date] = Query(None),
    guardian_phone: Optional[str] = Query(None),
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    candidates = await StudentAdmissionService.check_duplicates(
        session=session,
        school_id=school_id,
        full_name=full_name,
        date_of_birth=date_of_birth,
        guardian_phone=guardian_phone,
    )
    return ApiResponse(data=candidates, message=f"Found {len(candidates)} candidate(s).")


@router.get("/age-eligibility", response_model=ApiResponse[AgeEligibilityCheckResponse], dependencies=[Depends(require_principal)])
async def check_age_eligibility(
    class_id: str = Query(...),
    target_session_id: str = Query(...),
    date_of_birth: date = Query(...),
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    res = await StudentAdmissionService.check_age_eligibility(
        session=session,
        school_id=school_id,
        class_id=class_id,
        target_session_id=target_session_id,
        date_of_birth=date_of_birth,
    )
    return ApiResponse(data=res)


@router.post("/age-overrides", response_model=ApiResponse[Dict[str, Any]], dependencies=[Depends(require_principal)])
async def request_age_override(
    payload: AgeOverrideRequestCreate,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id() or "admin"
    override = AgeOverrideRequest(
        school_id=school_id,
        student_candidate_reference=payload.student_candidate_reference,
        target_session_id=payload.target_session_id,
        class_id=payload.class_id,
        calculated_age=payload.calculated_age,
        reason=payload.reason,
        requested_by=actor_id,
    )
    session.add(override)
    await session.flush()
    return ApiResponse(data={"id": override.id, "decision": override.decision}, message="Age override request submitted.")


@router.post("/age-overrides/{override_id}/decision", response_model=ApiResponse[Dict[str, Any]], dependencies=[Depends(require_principal)])
async def decide_age_override(
    override_id: str,
    payload: AgeOverrideDecisionRequest,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id() or "principal"
    res = await session.execute(
        select(AgeOverrideRequest).where(AgeOverrideRequest.id == override_id, AgeOverrideRequest.school_id == school_id)
    )
    override = res.scalar_one_or_none()
    if not override:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Override request not found.")

    override.decision = payload.decision
    override.decided_by = actor_id
    override.decided_at = datetime.now(timezone.utc)
    override.decision_note = payload.decision_note
    await session.flush()
    return ApiResponse(data={"id": override.id, "decision": override.decision}, message=f"Override decision: {override.decision}.")


# ---------------------------------------------------------------------------
# DIRECTORY & PROFILE
# ---------------------------------------------------------------------------

@router.get("", response_model=ApiResponse[List[Dict[str, Any]]], dependencies=[Depends(require_principal)])
async def list_students(
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
    academic_year_id: Optional[str] = Query(None),
    class_id: Optional[str] = Query(None),
    section_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    page: Optional[int] = Query(None),
    limit: int = Query(50, ge=1, le=100),
    offset: Optional[int] = Query(None),
):
    if page is not None and page > 0:
        eff_offset = (page - 1) * limit
    else:
        eff_offset = offset if offset is not None else 0

    norm_status = (status or status_filter or "").strip().upper()
    search_term = (search or q or "").strip().lower()

    # Join latest or matching enrollment
    join_cond = (StudentProfile.id == StudentEnrollment.student_id)
    if academic_year_id:
        join_cond = join_cond & (StudentEnrollment.academic_year_id == academic_year_id)

    base_query = (
        select(StudentProfile, StudentEnrollment, Class, Section, AcademicYear)
        .join(StudentEnrollment, join_cond, isouter=True)
        .join(Class, StudentEnrollment.class_id == Class.id, isouter=True)
        .join(Section, StudentEnrollment.section_id == Section.id, isouter=True)
        .join(AcademicYear, StudentEnrollment.academic_year_id == AcademicYear.id, isouter=True)
        .where(StudentProfile.school_id == school_id)
    )

    if class_id:
        base_query = base_query.where(StudentEnrollment.class_id == class_id)
    if section_id:
        base_query = base_query.where(StudentEnrollment.section_id == section_id)
    if norm_status:
        base_query = base_query.where(
            or_(
                func.upper(StudentEnrollment.status) == norm_status,
                func.upper(StudentEnrollment.enrollment_status) == norm_status,
                func.upper(StudentProfile.lifecycle_status) == norm_status,
            )
        )
    if search_term:
        s_like = f"%{search_term}%"
        base_query = base_query.where(
            or_(
                func.lower(StudentProfile.full_name).like(s_like),
                func.lower(StudentProfile.admission_number).like(s_like),
            )
        )

    # Count query
    subq = base_query.subquery()
    count_stmt = select(func.count(distinct(subq.c.id)))
    total_count = await session.scalar(count_stmt) or 0

    roll_numeric_order = case(
        (StudentEnrollment.roll_number.op("~")(r"^\d+$"), cast(StudentEnrollment.roll_number, Integer)),
        else_=None,
    )
    query = (
        base_query.order_by(
            Class.order_index.asc().nulls_last(),
            Section.name.asc().nulls_last(),
            roll_numeric_order.asc().nulls_last(),
            StudentEnrollment.roll_number.asc().nulls_last(),
            StudentProfile.full_name.asc(),
        )
        .limit(limit)
        .offset(eff_offset)
    )
    res = await session.execute(query)
    rows = res.all()

    # Step 2: Auto-populate sequential alphabetical roll numbers if unassigned
    cohorts_needing_rolls = set()
    for prof, enr, cls, sec, ay in rows:
        if enr and (not enr.roll_number or enr.roll_number == "—") and enr.class_id and enr.section_id:
            cohorts_needing_rolls.add((enr.class_id, enr.section_id, enr.academic_year_id))

    if cohorts_needing_rolls:
        for c_id, s_id, ay_id in cohorts_needing_rolls:
            await StudentLifecycleService.assign_alphabetical_roll_numbers(
                session=session,
                school_id=school_id,
                class_id=c_id,
                section_id=s_id,
                academic_year_id=ay_id,
            )
        await session.flush()
        res = await session.execute(query)
        rows = res.all()

    items = []
    seen_ids = set()
    for prof, enr, cls, sec, ay in rows:
        if prof.id in seen_ids:
            continue
        seen_ids.add(prof.id)
        effective_st = (enr.status if enr and enr.status else (prof.lifecycle_status or "ACTIVE"))
        items.append({
            "id": prof.id,
            "student_id": prof.id,
            "admission_number": prof.admission_number,
            "full_name": prof.full_name,
            "date_of_birth": str(prof.date_of_birth) if prof.date_of_birth else None,
            "gender": prof.gender,
            "primary_contact_number": prof.primary_contact_number or prof.student_mobile or "—",
            "secondary_contact_number": prof.secondary_contact_number or "—",
            "student_mobile": prof.student_mobile or prof.primary_contact_number,
            "student_email": prof.student_email,
            "lifecycle_status": prof.lifecycle_status,
            "class_name": cls.name if cls else "—",
            "section_name": sec.name if sec else "—",
            "section_id": sec.id if sec else None,
            "class_id": cls.id if cls else None,
            "academic_year_id": enr.academic_year_id if enr else None,
            "academic_year_name": ay.name if ay else "2026-2027",
            "status": effective_st,
            "enrollment_status": enr.enrollment_status if enr else effective_st,
            "roll_number": enr.roll_number if enr else "—",
            "created_at": prof.created_at.isoformat() if prof.created_at else None,
        })

    eff_page = (eff_offset // limit) + 1
    return ApiResponse(
        data=items,
        message=f"Retrieved {len(items)} student(s).",
        meta={"total": total_count, "page": eff_page, "limit": limit}
    )


@router.delete("/{student_id}", response_model=ApiResponse[Dict[str, Any]], dependencies=[Depends(require_admin)])
async def delete_student(
    student_id: str,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    prof = await session.scalar(
        select(StudentProfile).where(
            StudentProfile.id == student_id,
            StudentProfile.school_id == school_id
        )
    )
    if not prof:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student not found."
        )

    user_id = prof.user_id

    # Cascade delete student records
    await session.execute(text("DELETE FROM attendance_audit_logs WHERE student_id = :sid").bindparams(sid=student_id))
    await session.execute(text("DELETE FROM attendance_notification_logs WHERE student_id = :sid").bindparams(sid=student_id))
    await session.execute(text("DELETE FROM student_attendance_records WHERE student_id = :sid").bindparams(sid=student_id))
    await session.execute(text("DELETE FROM attendance_records WHERE student_id = :sid").bindparams(sid=student_id))
    await session.execute(text("DELETE FROM exam_marks WHERE student_id = :sid").bindparams(sid=student_id))
    await session.execute(text("DELETE FROM assignment_submissions WHERE student_id = :sid").bindparams(sid=student_id))
    await session.execute(text("DELETE FROM fee_payments WHERE student_id = :sid").bindparams(sid=student_id))
    await session.execute(text("DELETE FROM scratch_cards WHERE student_id = :sid").bindparams(sid=student_id))
    await session.execute(text("DELETE FROM leave_requests WHERE student_id = :sid").bindparams(sid=student_id))
    await session.execute(text("DELETE FROM field_trip_consents WHERE student_id = :sid").bindparams(sid=student_id))
    await session.execute(text("DELETE FROM student_extracurriculars WHERE student_id = :sid").bindparams(sid=student_id))
    await session.execute(text("DELETE FROM pta_rsvps WHERE student_id = :sid").bindparams(sid=student_id))
    await session.execute(text("DELETE FROM parent_volunteers WHERE student_id = :sid").bindparams(sid=student_id))
    await session.execute(text("DELETE FROM final_selection_list WHERE enrolled_student_profile_id = :sid").bindparams(sid=student_id))
    await session.execute(text("DELETE FROM student_slot_preferences WHERE student_id = :sid").bindparams(sid=student_id))
    await session.execute(text("DELETE FROM promotion_run_items WHERE student_id = :sid").bindparams(sid=student_id))
    await session.execute(text("DELETE FROM student_placement_history WHERE student_id = :sid").bindparams(sid=student_id))
    await session.execute(text("DELETE FROM student_enrollments WHERE student_id = :sid").bindparams(sid=student_id))
    await session.execute(text("DELETE FROM guardian_relationships WHERE student_id = :sid").bindparams(sid=student_id))
    await session.execute(text("DELETE FROM parent_child_links WHERE student_profile_id = :sid").bindparams(sid=student_id))
    await session.delete(prof)
    await session.flush()

    if user_id:
        await session.execute(text("DELETE FROM school_memberships WHERE user_id = :uid").bindparams(uid=user_id))
        await session.execute(text("DELETE FROM refresh_tokens WHERE user_id = :uid").bindparams(uid=user_id))
        await session.execute(text("DELETE FROM users WHERE id = :uid").bindparams(uid=user_id))

    return ApiResponse(
        data={"deleted_student_id": student_id},
        message="Student profile and associated records successfully deleted."
    )


@router.get("/{student_id}", response_model=ApiResponse[StudentProfileResponse], dependencies=[Depends(require_principal)])
async def get_student(
    student_id: str,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    resp = await StudentLifecycleService.get_student_details(session, school_id, student_id)
    return ApiResponse(data=resp)


@router.put("/{student_id}", response_model=ApiResponse[Dict[str, Any]], dependencies=[Depends(require_principal)])
async def update_student(
    student_id: str,
    payload: StudentUpdateRequest,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    prof = await session.scalar(
        select(StudentProfile).where(
            StudentProfile.id == student_id,
            StudentProfile.school_id == school_id,
        )
    )
    if not prof:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student profile not found.")

    if payload.full_name is not None:
        prof.full_name = payload.full_name.strip()
    if payload.date_of_birth is not None:
        prof.date_of_birth = payload.date_of_birth
    if payload.gender is not None:
        prof.gender = payload.gender
    if payload.primary_contact_number is not None:
        prof.primary_contact_number = payload.primary_contact_number.strip()
        prof.student_mobile = payload.primary_contact_number.strip()
    if payload.secondary_contact_number is not None:
        prof.secondary_contact_number = payload.secondary_contact_number.strip()
    if payload.student_email is not None:
        prof.student_email = payload.student_email.strip()
    if payload.address is not None:
        prof.address = payload.address

    if prof.user_id:
        user = await session.get(User, prof.user_id)
        if user:
            if payload.full_name is not None:
                user.name = payload.full_name.strip()
            if payload.primary_contact_number is not None:
                user.phone = payload.primary_contact_number.strip()
            if payload.student_email is not None:
                user.email = payload.student_email.strip()

    if payload.roll_number is not None:
        active_enr = await session.scalar(
            select(StudentEnrollment).where(
                StudentEnrollment.student_id == student_id,
                StudentEnrollment.school_id == school_id,
                StudentEnrollment.status == "ACTIVE",
            )
        )
        if active_enr:
            active_enr.roll_number = payload.roll_number.strip()

    prof.updated_at = datetime.now(timezone.utc)
    await session.commit()

    return ApiResponse(
        data={
            "id": prof.id,
            "admission_number": prof.admission_number,
            "full_name": prof.full_name,
            "date_of_birth": str(prof.date_of_birth) if prof.date_of_birth else None,
            "gender": prof.gender,
            "primary_contact_number": prof.primary_contact_number,
            "secondary_contact_number": prof.secondary_contact_number,
            "student_email": prof.student_email,
            "roll_number": payload.roll_number,
        },
        message="Student details updated successfully."
    )


@router.post("/classes/{class_id}/sections/{section_id}/resequence-rolls", response_model=ApiResponse[List[Dict[str, Any]]], dependencies=[Depends(require_principal)])
async def resequence_rolls(
    class_id: str,
    section_id: str,
    academic_year_id: Optional[str] = Query(None),
    school_id: str = Depends(require_school_id),
    session: AsyncSession = Depends(get_db_session),
):
    updates = await StudentLifecycleService.assign_alphabetical_roll_numbers(
        session=session,
        school_id=school_id,
        class_id=class_id,
        section_id=section_id,
        academic_year_id=academic_year_id,
    )
    await session.commit()
    return ApiResponse(
        data=updates,
        message=f"Resequenced {len(updates)} roll numbers alphabetically.",
    )


@router.post("/{student_id}/placement-change", response_model=ApiResponse[StudentEnrollmentResponse], dependencies=[Depends(require_principal)])
async def change_placement(
    request: Request,
    student_id: str,
    payload: PlacementChangeRequest,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    # Find active enrollment
    enr = await session.scalar(
        select(StudentEnrollment).where(
            StudentEnrollment.student_id == student_id,
            StudentEnrollment.school_id == school_id,
            StudentEnrollment.status == "ACTIVE",
        )
    )
    if not enr:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No active enrollment found for placement change.")

    res = await StudentLifecycleService.change_section_placement(
        session=session,
        school_id=school_id,
        enrollment_id=enr.id,
        payload=payload,
        actor_user_id=actor_id,
        request_id=get_request_id(request),
    )
    return ApiResponse(data=res, message="Section placement changed successfully.")


@router.post("/{student_id}/lifecycle-transition", response_model=ApiResponse[Dict[str, Any]], dependencies=[Depends(require_principal)])
async def transition_lifecycle(
    request: Request,
    student_id: str,
    payload: LifecycleTransitionRequest,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    prof = await StudentLifecycleService.transition_lifecycle(
        session=session,
        school_id=school_id,
        student_id=student_id,
        target_status=payload.target_status,
        reason=payload.reason,
        actor_user_id=actor_id,
        request_id=get_request_id(request),
    )
    return ApiResponse(data={"id": prof.id, "lifecycle_status": prof.lifecycle_status}, message=f"Transitioned to {prof.lifecycle_status}.")


# ---------------------------------------------------------------------------
# PARENT LOGINS
# ---------------------------------------------------------------------------

@router.post("/{student_id}/parent-logins", response_model=ApiResponse[ParentLoginResponse], status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_principal)])
async def create_parent_login(
    request: Request,
    student_id: str,
    payload: ParentLoginCreateRequest,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    resp = await ParentLoginService.create(
        session, school_id, student_id, payload, get_current_user_id(), get_request_id(request)
    )
    return ApiResponse(
        data=resp,
        message="Parent login created."
        if resp.temporary_password
        else "This parent already had a login. The student was added to it.",
    )


@router.post("/{student_id}/parent-logins/{relationship_id}/reset-password", response_model=ApiResponse[ParentLoginResponse], dependencies=[Depends(require_principal)])
async def reset_parent_login_password(
    request: Request,
    student_id: str,
    relationship_id: str,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    resp = await ParentLoginService.reset_password(
        session, school_id, student_id, relationship_id, get_current_user_id(), get_request_id(request)
    )
    return ApiResponse(data=resp, message="Parent password reset.")


@router.delete("/{student_id}/parent-logins/{relationship_id}", response_model=ApiResponse[Dict[str, Any]], dependencies=[Depends(require_principal)])
async def remove_parent_login(
    request: Request,
    student_id: str,
    relationship_id: str,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    account_closed = await ParentLoginService.remove(
        session, school_id, student_id, relationship_id, get_current_user_id(), get_request_id(request)
    )
    return ApiResponse(
        data={"account_closed": account_closed},
        message="Parent login removed."
        if account_closed
        else "Access to this student removed. The parent can still see their other children.",
    )


# ---------------------------------------------------------------------------
# ROLLOVER & PROMOTION
# ---------------------------------------------------------------------------

@router.post("/rollover/preview", response_model=ApiResponse[RolloverPreviewResponse], dependencies=[Depends(require_principal)])
async def rollover_preview(
    source_session_id: str = Query(...),
    target_session_id: str = Query(...),
    retention_exceptions: Optional[List[str]] = Query(None),
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    resp = await RolloverEngine.generate_preview(
        session=session,
        school_id=school_id,
        source_session_id=source_session_id,
        target_session_id=target_session_id,
        retention_student_ids=retention_exceptions,
    )
    return ApiResponse(data=resp)


@router.post("/rollover/execute", response_model=ApiResponse[RolloverRunResponse], dependencies=[Depends(require_principal)])
async def rollover_execute(
    payload: RolloverRunRequest,
    source_session_id: str = Query(...),
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id() or "admin"
    resp = await RolloverEngine.execute_rollover(
        session=session,
        school_id=school_id,
        source_session_id=source_session_id,
        target_session_id=payload.target_session_id,
        idempotency_key=payload.idempotency_key,
        actor_user_id=actor_id,
        retention_student_ids=payload.retention_exceptions,
    )
    return ApiResponse(data=resp, message="Academic rollover execution complete.")


# ---------------------------------------------------------------------------
# AUTHENTICATION & RATE LIMITING
# ---------------------------------------------------------------------------

@router.post("/auth/login", response_model=ApiResponse[Dict[str, Any]])
async def student_guardian_login(
    request: Request,
    payload: LoginRequest,
    session: AsyncSession = Depends(get_login_db_session),
):
    tenant = payload.tenant_code or "sch-main"
    throttle = LoginThrottle(
        request,
        identifier=payload.identifier,
        tenant_code=tenant,
        is_admin=False,
        fail_open_on_captcha_outage=True,
    )
    await throttle.check_before_login(turnstile_token=payload.turnstile_token)

    explicit_tenant = None
    if payload.tenant_code and payload.tenant_code.strip():
        explicit_tenant = await find_tenant_by_code(session, payload.tenant_code)

    target_school_id = (
        explicit_tenant.school_id
        if explicit_tenant is not None
        else (payload.tenant_code or "sch-main")
    )

    if not principal_routing_enabled():
        await apply_pg_tenant_gucs(
            session,
            explicit_tenant.id if explicit_tenant is not None else None,
            target_school_id,
            bypass_rls=False,
        )

    ident_lower = throttle.norm_account
    by_admission = (payload.identifier_type or "").strip().upper() == "ADMISSION_NUMBER"

    ident_clauses = [
        func.lower(User.email) == ident_lower,
        func.lower(User.username) == ident_lower,
        func.lower(User.normalized_email) == ident_lower,
    ]
    stmt = select(User)
    if by_admission:
        stmt = stmt.outerjoin(
            StudentProfile,
            (StudentProfile.user_id == User.id) & (StudentProfile.school_id == target_school_id),
        )
        ident_clauses.append(func.lower(StudentProfile.admission_number) == ident_lower)

    stmt = (
        stmt.where(User.school_id == target_school_id, or_(*ident_clauses))
        .execution_options(ignore_tenant=True)
    )
    res = await execute_school_login(
        session,
        stmt,
        ident_lower,
        target_school_id,
        normalized=ident_lower,
        by_admission=by_admission,
    )
    user = res.scalar_one_or_none()

    if payload.method == "PASSWORD":
        is_valid = LoginThrottle.verify_or_dummy(
            user.password_hash if user else None, payload.password or ""
        )
        if not user or not payload.password or not is_valid:
            await throttle.fail_invalid_credentials(
                "UNKNOWN_USER" if not user else "WRONG_PASSWORD"
            )
    elif payload.method == "OTP":
        if not payload.otp_challenge_id or not payload.otp_code:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="OTP challenge and code required.")
        if not user:
            await throttle.fail_invalid_credentials("UNKNOWN_USER")
        valid = await GuardianService.verify_otp_challenge(
            payload.otp_challenge_id,
            payload.otp_code,
            allowed_identities=[i for i in (payload.identifier, user.email, user.phone) if i],
            tenant_id=tenant,
        )
        if not valid:
            await throttle.fail_invalid_credentials("INVALID_OTP")
    else:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Unsupported authentication method.")

    if (user.user_type or "").lower() == "super_admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Super-administrators must authenticate via the dedicated control plane.",
        )

    if not user.is_active or (user.account_status or "ACTIVE").upper() != "ACTIVE":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled or suspended.")

    await resolve_tenant_for_user(session, user, explicit_tenant=explicit_tenant)

    await throttle.record_success()

    return ApiResponse(
        data={
            "user_id": user.id,
            "user_type": user.user_type,
            "school_id": user.school_id,
            "name": user.name,
        },
        message="Login successful.",
    )


@router.post("/auth/otp/challenge", response_model=ApiResponse[Dict[str, Any]])
async def issue_otp_challenge(payload: OTPChallengeRequest, request: Request):
    ident = payload.phone or "test@school.internal"
    client_ip = get_client_ip(request)
    tenant_scope = (
        getattr(payload, "tenant_code", None)
        or request.headers.get("X-School-Id")
        or (str(current_tenant_ctx.get()) if current_tenant_ctx.get() else None)
        or resolve_active_school_id()
        or get_current_school_id()
        or "sch-main"
    )
    ip_allowed, ip_count, ip_retry_after = await StudentRateLimitService.check(
        "OTP_CHALLENGE_IP",
        ip=client_ip,
    )
    if not ip_allowed:
        raise RateLimitExceededError(
            retry_after=ip_retry_after,
            message="Too many OTP requests from this network. Please try again later.",
        )

    phone_allowed, _phone_count, phone_retry_after = await StudentRateLimitService.check(
        "OTP_CHALLENGE_PHONE",
        tenant=tenant_scope,
        phone=ident,
    )
    if not phone_allowed:
        raise RateLimitExceededError(
            retry_after=phone_retry_after,
            message="Too many OTP requests for this phone number. Please try again later.",
        )

    cooldown_remaining = await GuardianService.get_resend_cooldown_remaining(
        ident,
        tenant_id=tenant_scope,
    )
    if cooldown_remaining > 0:
        raise RateLimitExceededError(
            retry_after=cooldown_remaining,
            message="Please wait before requesting another verification code.",
        )

    ip_policy = app_config.RATE_LIMIT_POLICIES["OTP_CHALLENGE_IP"]
    if ip_count >= max(1, ip_policy.max_requests // 2):
        turnstile_token = (
            getattr(payload, "turnstile_token", None)
            or request.headers.get("cf-turnstile-response")
            or request.headers.get("x-turnstile-token")
        )
        await require_turnstile(
            turnstile_token,
            remote_ip=client_ip,
            expected_action="otp_challenge",
            fail_open=True,
        )

    await StudentRateLimitService.record("OTP_CHALLENGE_IP", ip=client_ip)
    await StudentRateLimitService.record(
        "OTP_CHALLENGE_PHONE",
        tenant=tenant_scope,
        phone=ident,
    )
    await GuardianService.set_resend_cooldown(ident, tenant_id=tenant_scope)
    cid = await GuardianService.create_otp_challenge(ident, tenant_id=tenant_scope)
    return ApiResponse(
        data={"challenge_id": cid},
        message="If an account matches the provided contact, a verification code has been sent.",
    )


@router.post("/auth/otp/verify", response_model=ApiResponse[Dict[str, Any]])
async def verify_otp(payload: OTPVerifyRequest, request: Request):
    client_ip = get_client_ip(request)
    tenant_scope = (
        getattr(payload, "tenant_code", None)
        or request.headers.get("X-School-Id")
        or (str(current_tenant_ctx.get()) if current_tenant_ctx.get() else None)
        or resolve_active_school_id()
        or get_current_school_id()
        or "sch-main"
    )
    await StudentRateLimitService.enforce_check(
        "LOGIN_FAIL_IP",
        ip=client_ip,
        message="Too many verification attempts. Please try again later.",
    )
    await StudentRateLimitService.enforce_check(
        "OTP_VERIFY_ATTEMPTS",
        tenant=tenant_scope,
        challenge_id=payload.challenge_id,
        message="Too many invalid verification attempts. Please request a new code.",
    )
    valid = await GuardianService.verify_otp_challenge(
        payload.challenge_id,
        payload.code,
        tenant_id=tenant_scope,
    )
    if not valid:
        await StudentRateLimitService.record("LOGIN_FAIL_IP", ip=client_ip)
        await StudentRateLimitService.record(
            "OTP_VERIFY_ATTEMPTS",
            tenant=tenant_scope,
            challenge_id=payload.challenge_id,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired verification code.",
        )
    await StudentRateLimitService.reset(
        "OTP_VERIFY_ATTEMPTS",
        tenant=tenant_scope,
        challenge_id=payload.challenge_id,
    )
    return ApiResponse(data={"verified": True}, message="Verification successful.")
