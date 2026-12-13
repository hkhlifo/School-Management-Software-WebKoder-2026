import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.student.deps import require_student
from app.core.storage import (
    build_tenant_storage_key,
    create_presigned_download_url,
    put_object_bytes,
    validate_uploaded_file_extension,
    verify_storage_key_tenant_access,
)
from app.core.tenant_context import current_tenant_ctx
from app.db.base import generate_id
from app.db.session import get_db_session
from app.models.academic import AcademicYear, Class, ClassSubject, Section, Subject
from app.models.audit import AuditLog
from app.models.portal_extensions import (
    Homework,
    HomeworkSubmission,
    StudentAssignmentSubmission,
    generate_hws_id,
    generate_sas_id,
)
from app.models.student_lifecycle import StudentEnrollment, StudentProfile
from app.models.user import User

router = APIRouter(prefix="/assignments", tags=["Student Assignments"])


class AssignmentSubmissionPayload(BaseModel):
    submission_text: str = Field(..., min_length=5, description="Submission content / working steps")
    attachment_url: Optional[str] = Field(None, max_length=500, description="Optional attachment link")

    @field_validator("attachment_url")
    @classmethod
    def validate_attachment_url(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v.strip():
            v_clean = v.strip()
            if not (
                v_clean.startswith("https://")
                or v_clean.startswith("http://")
                or v_clean.startswith("tenants/")
                or v_clean.startswith("/api/v1/storage/")
            ):
                raise ValueError(
                    "Attachment URL must start with http://, https://, tenants/, or /api/v1/storage/"
                )
            return v_clean
        return None


async def _resolve_student_active_context(session: AsyncSession, user_id: str):
    stmt_sp = select(StudentProfile).where(StudentProfile.user_id == user_id).limit(1)
    sp = (await session.execute(stmt_sp)).scalar_one_or_none()
    if not sp:
        raise HTTPException(status_code=404, detail="Student profile not found.")

    stmt_enr = (
        select(StudentEnrollment, AcademicYear, Class, Section)
        .join(AcademicYear, StudentEnrollment.academic_year_id == AcademicYear.id)
        .join(Class, StudentEnrollment.class_id == Class.id)
        .outerjoin(Section, StudentEnrollment.section_id == Section.id)
        .where(
            StudentEnrollment.student_id == sp.id,
            StudentEnrollment.status == "ACTIVE",
        )
        .order_by(AcademicYear.start_date.desc())
        .limit(1)
    )
    enr_row = (await session.execute(stmt_enr)).first()

    section_id = None
    class_id = None
    session_id = None

    if enr_row:
        enr, ay, cls, sec = enr_row
        section_id = sec.id if sec else None
        class_id = cls.id
        session_id = ay.id
    elif sp.current_academic_year_id:
        session_id = sp.current_academic_year_id

    return sp, section_id, class_id, session_id


@router.get("")
async def get_student_assignments(
    subject_id: Optional[str] = Query(None, description="Filter by subject ID"),
    status_filter: Optional[str] = Query("ALL", description="ALL, PENDING, DUE_SOON, PAST_DUE, SUBMITTED"),
    caller: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
):
    """
    MC-S07: Fetches all homework assignments broadcasted to the student's active section,
    with submission telemetry, 48h urgency buckets, and class-inherited subjects list.
    """
    user_id = caller["user_id"]
    sp, section_id, class_id, session_id = await _resolve_student_active_context(session, user_id)

    if not section_id:
        return {
            "summary": {
                "total_assignments": 0,
                "pending_count": 0,
                "due_soon_count": 0,
                "past_due_unsubmitted_count": 0,
                "submitted_count": 0,
            },
            "subjects_filter_list": [],
            "assignments": [],
        }

    # 1. Fetch Class-Inherited Subjects (PP-07) for filter dropdown
    subjects_filter_list: List[Dict[str, Any]] = []
    if class_id:
        stmt_sub = (
            select(Subject)
            .join(ClassSubject, ClassSubject.subject_id == Subject.id)
            .where(ClassSubject.class_id == class_id)
            .order_by(Subject.name.asc())
        )
        sub_rows = (await session.execute(stmt_sub)).scalars().all()
        subjects_filter_list = [
            {"subject_id": s.id, "subject_name": s.name, "subject_code": s.code}
            for s in sub_rows
        ]

    # 2. Query Homework Assignments for this section
    stmt_hw = (
        select(Homework, User)
        .outerjoin(User, Homework.teacher_id == User.id)
        .where(
            Homework.section_id == section_id,
            Homework.status != "DRAFT",
        )
    )
    if subject_id:
        stmt_hw = stmt_hw.where(Homework.offering_id == subject_id)

    stmt_hw = stmt_hw.order_by(Homework.due_date.asc(), Homework.created_at.desc())
    hw_rows = (await session.execute(stmt_hw)).all()

    # 3. Fetch submissions for this student across all these assignments
    hw_ids = [hw.id for hw, _ in hw_rows]
    sas_map: Dict[str, StudentAssignmentSubmission] = {}
    hws_map: Dict[str, HomeworkSubmission] = {}

    if hw_ids:
        stmt_sas = select(StudentAssignmentSubmission).where(
            StudentAssignmentSubmission.assignment_id.in_(hw_ids),
            StudentAssignmentSubmission.student_id == sp.id,
        )
        sas_records = (await session.execute(stmt_sas)).scalars().all()
        for s in sas_records:
            sas_map[s.assignment_id] = s

        stmt_hws = select(HomeworkSubmission).where(
            HomeworkSubmission.homework_id.in_(hw_ids),
            HomeworkSubmission.student_id == sp.id,
        )
        hws_records = (await session.execute(stmt_hws)).scalars().all()
        for hs in hws_records:
            hws_map[hs.homework_id] = hs

    # 4. Lookup Subject details
    offering_ids = list({hw.offering_id for hw, _ in hw_rows})
    subj_map: Dict[str, Subject] = {}
    if offering_ids:
        stmt_s = select(Subject).where(Subject.id.in_(offering_ids))
        subjs = (await session.execute(stmt_s)).scalars().all()
        for s in subjs:
            subj_map[s.id] = s

    today = date.today()
    due_soon_threshold = today + timedelta(days=2)

    total_assignments = len(hw_rows)
    submitted_count = 0
    due_soon_count = 0
    past_due_unsubmitted_count = 0

    all_items: List[Dict[str, Any]] = []

    for hw, teacher_user in hw_rows:
        sas = sas_map.get(hw.id)
        hws = hws_map.get(hw.id)

        # Merge submission record (prefer StudentAssignmentSubmission)
        submission_payload = None
        has_submitted = False
        is_late_flag = False

        if sas:
            has_submitted = sas.status in ("SUBMITTED", "SUBMITTED_LATE", "RESUBMITTED")
            is_late_flag = sas.is_late
            submission_payload = {
                "submission_id": sas.id,
                "submission_text": sas.submission_text,
                "attachment_url": sas.attachment_url,
                "status": sas.status,
                "is_late": sas.is_late,
                "teacher_feedback": sas.teacher_feedback,
                "submitted_at": sas.submitted_at.isoformat() if sas.submitted_at else "",
            }
        elif hws:
            has_submitted = (hws.status or "").upper() in ("SUBMITTED", "GRADED", "LATE")
            is_late_flag = (hws.status or "").upper() == "LATE" or (hw.due_date < hws.submission_date.date() if hws.submission_date else False)
            submission_payload = {
                "submission_id": hws.id,
                "submission_text": hws.content or "",
                "attachment_url": hws.attachment_url,
                "status": "SUBMITTED_LATE" if is_late_flag else "SUBMITTED",
                "is_late": is_late_flag,
                "teacher_feedback": hws.feedback,
                "submitted_at": hws.submission_date.isoformat() if hws.submission_date else "",
            }

        is_past_due = hw.due_date < today

        # Compute bucket
        if has_submitted:
            computed_bucket = "SUBMITTED"
            submitted_count += 1
        elif is_past_due:
            computed_bucket = "PAST_DUE"
            past_due_unsubmitted_count += 1
        elif hw.due_date <= due_soon_threshold:
            computed_bucket = "DUE_SOON"
            due_soon_count += 1
        else:
            computed_bucket = "UPCOMING"

        sub_obj = subj_map.get(hw.offering_id)
        assigned_date_val = hw.assigned_date if hw.assigned_date else (hw.created_at.date() if hw.created_at else today)

        item = {
            "assignment_id": hw.id,
            "title": hw.title,
            "description": hw.description,
            "subject_id": hw.offering_id,
            "subject_name": sub_obj.name if sub_obj else "Subject",
            "subject_code": sub_obj.code if sub_obj else None,
            "teacher_id": hw.teacher_id,
            "teacher_name": teacher_user.name if teacher_user else "Teacher",
            "assigned_date": assigned_date_val.isoformat(),
            "due_date": hw.due_date.isoformat(),
            "is_past_due": is_past_due,
            "computed_bucket": computed_bucket,
            "submission": submission_payload,
        }
        all_items.append(item)

    pending_count = total_assignments - submitted_count

    # Filter by status_filter
    normalized_filter = (status_filter or "ALL").upper().strip()
    filtered_items: List[Dict[str, Any]] = []

    for itm in all_items:
        if normalized_filter == "ALL":
            filtered_items.append(itm)
        elif normalized_filter == "PENDING" and itm["computed_bucket"] != "SUBMITTED":
            filtered_items.append(itm)
        elif normalized_filter == "DUE_SOON" and itm["computed_bucket"] == "DUE_SOON":
            filtered_items.append(itm)
        elif normalized_filter == "PAST_DUE" and itm["computed_bucket"] == "PAST_DUE":
            filtered_items.append(itm)
        elif normalized_filter == "SUBMITTED" and itm["computed_bucket"] == "SUBMITTED":
            filtered_items.append(itm)

    return {
        "summary": {
            "total_assignments": total_assignments,
            "pending_count": pending_count,
            "due_soon_count": due_soon_count,
            "past_due_unsubmitted_count": past_due_unsubmitted_count,
            "submitted_count": submitted_count,
        },
        "subjects_filter_list": subjects_filter_list,
        "assignments": filtered_items,
    }


@router.post("/{assignment_id}/submit", status_code=status.HTTP_200_OK)
async def submit_student_assignment(
    assignment_id: str,
    payload: AssignmentSubmissionPayload,
    caller: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
):
    """
    MC-S07: Submits or resubmits student homework.
    Enforces section scope protection, server-side late detection, and audit trail emission.
    """
    user_id = caller["user_id"]
    sp, section_id, class_id, session_id = await _resolve_student_active_context(session, user_id)

    # 1. Fetch Assignment
    hw = await session.get(Homework, assignment_id)
    if not hw:
        raise HTTPException(status_code=404, detail=f"Assignment '{assignment_id}' not found.")

    # 2. Strict Cross-Section IDOR / Privilege Guard
    if hw.section_id != section_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You cannot submit assignments for another section.",
        )

    # 2b. Tenant storage namespace verification on attachments
    if payload.attachment_url:
        att_clean = payload.attachment_url.strip()
        storage_key_candidate: Optional[str] = None
        if att_clean.startswith("tenants/"):
            storage_key_candidate = att_clean
        elif "/api/v1/storage/" in att_clean:
            parsed = urlparse(att_clean)
            qs = parse_qs(parsed.query)
            if "key" in qs and qs["key"]:
                storage_key_candidate = qs["key"][0]
        if storage_key_candidate is not None:
            verify_storage_key_tenant_access(
                storage_key_candidate,
                caller.get("tenant_id") or current_tenant_ctx.get(),
                actor_school_id=sp.school_id,
            )

    # 3. Server-Authoritative Late Detection
    today = date.today()
    is_late = today > hw.due_date

    # 4. Atomic Upsert of StudentAssignmentSubmission
    stmt_sas = select(StudentAssignmentSubmission).where(
        StudentAssignmentSubmission.assignment_id == assignment_id,
        StudentAssignmentSubmission.student_id == sp.id,
    )
    sas = (await session.execute(stmt_sas)).scalar_one_or_none()

    now = datetime.utcnow()
    sub_status = "SUBMITTED_LATE" if is_late else ("RESUBMITTED" if sas else "SUBMITTED")

    if sas:
        sas.submission_text = payload.submission_text.strip()
        sas.attachment_url = payload.attachment_url.strip() if payload.attachment_url else None
        sas.status = sub_status
        sas.is_late = is_late
        sas.submitted_at = now
        sas.updated_at = now
    else:
        sas = StudentAssignmentSubmission(
            id=generate_sas_id(),
            school_id=hw.school_id,
            assignment_id=assignment_id,
            student_id=sp.id,
            section_id=hw.section_id,
            submission_text=payload.submission_text.strip(),
            attachment_url=payload.attachment_url.strip() if payload.attachment_url else None,
            status=sub_status,
            is_late=is_late,
            teacher_feedback=None,
            submitted_at=now,
            updated_at=now,
        )
        session.add(sas)

    # 5. Mirror to legacy HomeworkSubmission for dashboard parity
    stmt_hws = select(HomeworkSubmission).where(
        HomeworkSubmission.homework_id == assignment_id,
        HomeworkSubmission.student_id == sp.id,
    )
    hws = (await session.execute(stmt_hws)).scalar_one_or_none()
    if hws:
        hws.content = payload.submission_text.strip()
        hws.attachment_url = payload.attachment_url.strip() if payload.attachment_url else None
        hws.status = "SUBMITTED"
        hws.submission_date = now
        hws.updated_at = now
    else:
        hws = HomeworkSubmission(
            id=generate_hws_id(),
            school_id=hw.school_id,
            homework_id=assignment_id,
            student_id=sp.id,
            content=payload.submission_text.strip(),
            attachment_url=payload.attachment_url.strip() if payload.attachment_url else None,
            submission_date=now,
            status="SUBMITTED",
            marks_obtained=None,
            feedback=None,
            created_at=now,
            updated_at=now,
        )
        session.add(hws)

    # 6. Unified Audit Log Emission (AP-10)
    audit = AuditLog(
        id=generate_id("aud"),
        actor_user_id=user_id,
        action="STUDENT_SUBMITTED_ASSIGNMENT",
        target_type="assignment",
        target_id=str(assignment_id),
        details=json.dumps({
            "assignment_id": assignment_id,
            "student_id": sp.id,
            "section_id": hw.section_id,
            "submission_id": sas.id,
            "status": sas.status,
            "is_late": sas.is_late,
            "due_date": hw.due_date.isoformat(),
            "submitted_at": now.isoformat(),
        }),
    )
    session.add(audit)
    await session.commit()

    return {
        "status": "success",
        "message": "Assignment submitted successfully.",
        "data": {
            "submission_id": sas.id,
            "assignment_id": assignment_id,
            "status": sas.status,
            "is_late": sas.is_late,
            "submitted_at": sas.submitted_at.isoformat(),
        },
    }


@router.post("/{assignment_id}/attachment", status_code=status.HTTP_201_CREATED)
async def upload_student_assignment_attachment(
    assignment_id: str,
    file: UploadFile = File(...),
    caller: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
):
    """MC-S07: Upload tenant-namespaced homework attachment (`tenants/{tenant_id}/{ay}/homework/{uuid}_{filename}`)."""
    user_id = caller["user_id"]
    sp, section_id, _class_id, session_id = await _resolve_student_active_context(session, user_id)

    hw = await session.get(Homework, assignment_id)
    if not hw:
        raise HTTPException(status_code=404, detail=f"Assignment '{assignment_id}' not found.")
    if hw.section_id != section_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You cannot upload attachments for another section.",
        )

    tenant_scope = str(caller.get("tenant_id") or current_tenant_ctx.get() or sp.school_id)
    validate_uploaded_file_extension(file.filename)
    content = await file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Attachment exceeds 10 MB limit.",
        )

    storage_key = build_tenant_storage_key(
        tenant_id=tenant_scope,
        academic_year_id=session_id,
        category="homework",
        filename=file.filename or "homework.bin",
    )
    put_object_bytes(storage_key, content)
    presigned_url, exp_ts = create_presigned_download_url(storage_key, tenant_scope)
    return {
        "storage_key": storage_key,
        "presigned_url": presigned_url,
        "expires_at": datetime.fromtimestamp(exp_ts, tz=timezone.utc).isoformat(),
        "size_bytes": len(content),
    }
