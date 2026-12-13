from typing import Any, Dict, List, Optional
import logging
import uuid

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, Request, Response, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_admin, require_principal, require_roles
from app.core.tenant_context import resolve_active_school_id
from app.db.session import get_db_session
from app.middleware.tenant import (
    get_current_school_id,
    get_current_user_id,
    get_current_user_role,
)
from app.models.teacher_lifecycle import (
    SchoolMembership,
    TeacherDocument,
    TeacherEmployment,
    TeacherQualification,
)
from app.models.user import User, UserType
from app.schemas.academic import ApiResponse
from app.schemas.teacher_enrollment import (
    TeacherCredentialResetRequest,
    TeacherCredentialResetResponse,
    TeacherDocumentResponse,
    TeacherEmploymentResponse,
    TeacherEnrollmentCreate,
    TeacherEnrollmentSuccessResponse,
    TeacherHandoverCaseResponse,
    TeacherHandoverCompleteRequest,
    TeacherHandoverInitiateRequest,
    TeacherHandoverItemResolveRequest,
    TeacherHandoverItemResponse,
    TeacherImportCommitRequest,
    TeacherImportJobResponse,
    TeacherImportRowResponse,
    TeacherProfilePatch,
    TeacherQualificationCreate,
    TeacherQualificationResponse,
    TeacherStatusTransitionRequest,
    VerificationDecisionRequest,
)
from app.services.audit import record_audit_log
from app.services.geography import GeographyService
from app.services.teacher_enrollment import TeacherEnrollmentService
from app.services.teacher_handover import TeacherHandoverService
from app.services.teacher_import import TeacherImportService
from app.services.teacher_lifecycle import TeacherLifecycleService

router = APIRouter(tags=["Teacher Enrollment & Lifecycle Management"])
logger = logging.getLogger(__name__)


def require_school_id() -> str:
    school_id = resolve_active_school_id() or get_current_school_id()
    if not school_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant context missing.",
        )
    return str(school_id)


require_admin_role = require_admin
require_admin_or_principal = require_principal
require_staff_or_self = require_roles(["admin", "super_admin", "principal", "teacher"])


def get_request_id(request: Request) -> str:
    return getattr(request.state, "request_id", f"req-{uuid.uuid4().hex[:12]}")


# 1. Reference Data for States & Districts
@router.get("/teacher-directory/reference-data")
async def get_reference_data():
    return ApiResponse(
        data={
            "states": GeographyService.get_states(),
            "designations": ["Teacher", "Senior Teacher", "Head of Department", "Class Teacher", "Coordinator", "Lab Assistant"],
            "employment_types": ["PERMANENT", "CONTRACT", "TEMPORARY", "PART_TIME", "VISITING", "OTHER"],
        },
        message="Reference data retrieved.",
    )


@router.get("/teacher-directory/reference-data/districts/{state_code}")
async def get_districts_by_state(state_code: str):
    districts = GeographyService.get_districts(state_code)
    return ApiResponse(
        data=districts,
        message=f"Retrieved {len(districts)} districts.",
    )


# 2. Register Teacher (TR01, TR08, TR09)
@router.post(
    "/teacher-employments",
    response_model=ApiResponse[TeacherEnrollmentSuccessResponse],
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_admin_role)],
)
async def create_teacher_employment(
    request: Request,
    response: Response,
    payload: TeacherEnrollmentCreate,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    req_id = get_request_id(request)

    emp, temp_pw = await TeacherEnrollmentService.create_employment(
        session=session,
        school_id=school_id,
        payload=payload,
        actor_user_id=actor_id,
        request_id=req_id,
    )

    # Cache-Control: no-store (TR09, AT-09)
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"

    return ApiResponse(
        data=TeacherEnrollmentSuccessResponse(
            employment=emp,
            temporary_password=temp_pw,
        ),
        message="Teacher employment created. Share the temporary password securely; it will not be shown again."
        if temp_pw
        else "Teacher employment created for existing faculty member.",
        meta={"request_id": req_id},
    )


# 3. List Teacher Employments Directory (TR23, AT-35, AT-36)
@router.get(
    "/teacher-employments",
    response_model=ApiResponse[List[TeacherEmploymentResponse]],
    dependencies=[Depends(require_admin_or_principal)],
)
async def list_teacher_employments(
    request: Request,
    q: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    designation: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    req_id = get_request_id(request)
    try:
        items, total = await TeacherLifecycleService.list_employments(
            session=session,
            school_id=school_id,
            q=q,
            employment_status=status,
            designation=designation,
            page=page,
            page_size=page_size,
        )
    except Exception as e:
        logger.exception("Failed to query teacher employments directory: %s", e)
        raise HTTPException(
            status_code=500,
            detail="Failed to query teacher directory.",
        )

    return ApiResponse(
        data=items,
        message=f"Retrieved {len(items)} teacher(s).",
        meta={"total": total, "page": page, "page_size": page_size, "request_id": req_id},
    )


# 4. Get Teacher Profile Details
@router.get(
    "/teacher-employments/{employment_id}",
    dependencies=[Depends(require_admin_or_principal)],
)
async def get_teacher_profile(
    employment_id: str,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    details = await TeacherLifecycleService.get_employment_details(session, school_id, employment_id)
    return ApiResponse(data=details, message="Teacher profile retrieved.")


# 5. Patch Profile (TR16, TR19, AT-17, AT-30)
@router.patch(
    "/teacher-employments/{employment_id}",
    response_model=ApiResponse[TeacherEmploymentResponse],
)
async def patch_teacher_profile(
    employment_id: str,
    payload: TeacherProfilePatch,
    caller: Dict[str, Any] = Depends(require_staff_or_self),
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = caller.get("user_id") or get_current_user_id()
    actor_role = caller.get("role") or get_current_user_role()
    updated = await TeacherLifecycleService.patch_profile(
        session=session,
        school_id=school_id,
        employment_id=employment_id,
        payload=payload,
        actor_user_id=actor_id,
        actor_role=actor_role,
    )
    return ApiResponse(data=updated, message="Teacher profile updated successfully.")


# 6. Status Transition (TR12, AT-13, AT-14)
@router.post(
    "/teacher-employments/{employment_id}/transitions",
    response_model=ApiResponse[TeacherEmploymentResponse],
    dependencies=[Depends(require_admin_role)],
)
async def transition_employment_status(
    employment_id: str,
    payload: TeacherStatusTransitionRequest,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    updated = await TeacherLifecycleService.transition_status(
        session=session,
        school_id=school_id,
        employment_id=employment_id,
        payload=payload,
        actor_user_id=actor_id,
    )
    return ApiResponse(data=updated, message=f"Employment status updated to {updated.employment_status}.")


# 7. Credential Reset (TR08, TR11, AT-12)
@router.post(
    "/teacher-employments/{employment_id}/credential-reset",
    response_model=ApiResponse[TeacherCredentialResetResponse],
    dependencies=[Depends(require_admin_role)],
)
async def reset_teacher_credential(
    employment_id: str,
    payload: TeacherCredentialResetRequest,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    result = await TeacherLifecycleService.reset_credential(
        session=session,
        school_id=school_id,
        employment_id=employment_id,
        reason=payload.reason,
        actor_user_id=actor_id,
    )
    return ApiResponse(
        data=result,
        message="A new temporary password was issued. Share it securely with the faculty member; it will not be shown again.",
    )


# 8. Qualifications Management
@router.post(
    "/teacher-employments/{employment_id}/qualifications",
    response_model=ApiResponse[TeacherQualificationResponse],
    dependencies=[Depends(require_admin_role)],
)
async def add_qualification(
    employment_id: str,
    payload: TeacherQualificationCreate,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    emp = await TeacherLifecycleService.get_employment_or_404(session, school_id, employment_id)
    qual = TeacherQualification(
        id=f"ql-{uuid.uuid4().hex[:16]}",
        school_id=school_id,
        teacher_employment_id=emp.id,
        qualification_name=payload.qualification_name,
        field_of_study=payload.field_of_study,
        institution_name=payload.institution_name,
        awarding_body=payload.awarding_body,
        completion_year=payload.completion_year,
        grade_or_classification=payload.grade_or_classification,
        verification_status="NOT_SUBMITTED",
    )
    session.add(qual)
    await session.flush()
    return ApiResponse(data=TeacherQualificationResponse.model_validate(qual), message="Qualification added.")


@router.post(
    "/teacher-qualifications/{qualification_id}/verification",
    response_model=ApiResponse[TeacherQualificationResponse],
    dependencies=[Depends(require_admin_role)],
)
async def verify_qualification(
    qualification_id: str,
    payload: VerificationDecisionRequest,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    qual = await session.scalar(
        select(TeacherQualification).where(
            TeacherQualification.id == qualification_id,
            TeacherQualification.school_id == school_id,
        )
    )
    if not qual:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Qualification not found.")

    actor_id = get_current_user_id()
    qual.verification_status = payload.decision.value
    qual.verified_by_user_id = actor_id
    qual.verified_at = datetime.now()
    qual.verification_note = payload.reason
    await session.flush()

    return ApiResponse(data=TeacherQualificationResponse.model_validate(qual), message="Qualification decision saved.")


# 9. Handover Management (TR14, TR15, AT-21)
@router.post(
    "/teacher-employments/{employment_id}/handover",
    response_model=ApiResponse[TeacherHandoverCaseResponse],
    dependencies=[Depends(require_admin_role)],
)
async def initiate_handover(
    employment_id: str,
    payload: TeacherHandoverInitiateRequest,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    case = await TeacherHandoverService.initiate_handover(
        session=session,
        school_id=school_id,
        employment_id=employment_id,
        payload=payload,
        actor_user_id=actor_id,
    )
    return ApiResponse(data=case, message="Academic handover process initiated.")


@router.post(
    "/teacher-handover-cases/{case_id}/items/{item_id}/resolve",
    response_model=ApiResponse[TeacherHandoverItemResponse],
    dependencies=[Depends(require_admin_role)],
)
async def resolve_handover_item(
    case_id: str,
    item_id: str,
    payload: TeacherHandoverItemResolveRequest,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    resolved = await TeacherHandoverService.resolve_item(
        session=session,
        school_id=school_id,
        case_id=case_id,
        item_id=item_id,
        payload=payload,
        actor_user_id=actor_id,
    )
    return ApiResponse(data=resolved, message="Academic handover item resolved.")


@router.post(
    "/teacher-handover-cases/{case_id}/complete",
    response_model=ApiResponse[TeacherHandoverCaseResponse],
    dependencies=[Depends(require_admin_role)],
)
async def complete_handover(
    case_id: str,
    payload: TeacherHandoverCompleteRequest,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    completed = await TeacherHandoverService.complete_handover(
        session=session,
        school_id=school_id,
        case_id=case_id,
        payload=payload,
        actor_user_id=actor_id,
    )
    return ApiResponse(data=completed, message="Handover completed and faculty employment archived.")


# 10. Bulk Import (TR29, TR30, AT-24, AT-27)
@router.post(
    "/teacher-import-jobs",
    dependencies=[Depends(require_admin_role)],
)
async def upload_import_dry_run(
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    if not file.filename.endswith(".csv"):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only CSV files are supported for bulk faculty import.",
        )

    content_bytes = await file.read()
    if len(content_bytes) > 10 * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Import file exceeds maximum allowed limit of 10 MB.",
        )

    content_str = content_bytes.decode("utf-8", errors="replace")
    actor_id = get_current_user_id() or "usr-superadmin"

    job, rows = await TeacherImportService.create_dry_run_job(
        session=session,
        school_id=school_id,
        csv_content=content_str,
        actor_user_id=actor_id,
    )

    return ApiResponse(
        data={"job": job, "rows": rows},
        message=f"Dry run parsed {job.total_rows} row(s): {job.valid_rows} valid, {job.invalid_rows} invalid.",
    )


@router.post(
    "/teacher-import-jobs/{job_id}/commit",
    response_model=ApiResponse[TeacherImportJobResponse],
    dependencies=[Depends(require_admin_role)],
)
async def commit_import_job(
    job_id: str,
    payload: TeacherImportCommitRequest,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id() or "usr-superadmin"
    committed_job = await TeacherImportService.commit_job(
        session=session,
        school_id=school_id,
        job_id=job_id,
        payload=payload,
        actor_user_id=actor_id,
    )
    return ApiResponse(
        data=committed_job,
        message=f"Import committed {committed_job.committed_rows} faculty members successfully.",
    )


@router.delete(
    "/teacher-employments/{employment_id}",
    response_model=ApiResponse[Dict[str, Any]],
    dependencies=[Depends(require_admin_role)],
)
async def delete_teacher_employment(
    employment_id: str,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    emp = await session.scalar(
        select(TeacherEmployment).where(
            TeacherEmployment.id == employment_id,
            TeacherEmployment.school_id == school_id,
        )
    )
    if not emp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Faculty record not found.",
        )

    user_id = emp.user_id

    # Find teacher profile id(s) scoped strictly to the caller's school_id
    prof_rows = await session.execute(
        text("SELECT id FROM teacher_profiles WHERE (employment_id = :eid OR user_id = :uid) AND school_id = :sid")
        .bindparams(eid=employment_id, uid=user_id, sid=school_id)
    )
    prof_ids = [r[0] for r in prof_rows.fetchall()]

    if prof_ids:
        await session.execute(
            text("DELETE FROM timetable_change_requests WHERE requesting_teacher_id = ANY(:pids) OR swap_with_teacher_id = ANY(:pids)")
            .bindparams(pids=prof_ids)
        )
        await session.execute(
            text("DELETE FROM project_milestones WHERE verified_by_teacher_id = ANY(:pids)")
            .bindparams(pids=prof_ids)
        )
        await session.execute(
            text("DELETE FROM academic_projects WHERE mentor_teacher_id = ANY(:pids)")
            .bindparams(pids=prof_ids)
        )
        await session.execute(
            text("DELETE FROM timetable_master_slots WHERE teacher_id = ANY(:pids)")
            .bindparams(pids=prof_ids)
        )
        await session.execute(
            text("DELETE FROM timetable_slots WHERE teacher_id = ANY(:pids)")
            .bindparams(pids=prof_ids)
        )
        await session.execute(
            text("DELETE FROM assignments WHERE teacher_id = ANY(:pids)")
            .bindparams(pids=prof_ids)
        )
        await session.execute(
            text("DELETE FROM study_materials WHERE teacher_id = ANY(:pids)")
            .bindparams(pids=prof_ids)
        )
        await session.execute(
            text("DELETE FROM teacher_assignments WHERE teacher_id = ANY(:pids)")
            .bindparams(pids=prof_ids)
        )

    # Handover cases
    case_rows = await session.execute(
        text("SELECT id FROM teacher_handover_cases WHERE teacher_employment_id = :eid")
        .bindparams(eid=employment_id)
    )
    case_ids = [r[0] for r in case_rows.fetchall()]
    if case_ids:
        await session.execute(
            text("DELETE FROM teacher_handover_items WHERE handover_case_id = ANY(:cids)")
            .bindparams(cids=case_ids)
        )
        await session.execute(
            text("DELETE FROM teacher_handover_cases WHERE id = ANY(:cids)")
            .bindparams(cids=case_ids)
        )

    await session.execute(
        text("DELETE FROM teacher_documents WHERE teacher_employment_id = :eid")
        .bindparams(eid=employment_id)
    )
    await session.execute(
        text("DELETE FROM teacher_qualifications WHERE teacher_employment_id = :eid")
        .bindparams(eid=employment_id)
    )
    await session.execute(
        text("DELETE FROM teacher_experiences WHERE teacher_employment_id = :eid")
        .bindparams(eid=employment_id)
    )
    await session.execute(
        text("DELETE FROM teacher_onboarding_tasks WHERE teacher_employment_id = :eid")
        .bindparams(eid=employment_id)
    )
    await session.execute(
        text("DELETE FROM teacher_profiles WHERE (employment_id = :eid OR user_id = :uid) AND school_id = :sid")
        .bindparams(eid=employment_id, uid=user_id, sid=school_id)
    )

    await session.delete(emp)
    await session.flush()

    if user_id:
        await session.execute(
            text("DELETE FROM school_memberships WHERE user_id = :uid AND school_id = :sid")
            .bindparams(uid=user_id, sid=school_id)
        )

        remaining_memberships = await session.scalar(
            select(func.count(SchoolMembership.id)).where(
                SchoolMembership.user_id == user_id
            )
        )

        target_user = await session.get(User, user_id)
        if (
            target_user
            and target_user.school_id == school_id
            and target_user.user_type != UserType.SUPER_ADMIN.value
            and (remaining_memberships or 0) == 0
        ):
            await session.execute(
                text("DELETE FROM refresh_tokens WHERE user_id = :uid")
                .bindparams(uid=user_id)
            )
            await session.delete(target_user)

    return ApiResponse(
        data={"deleted_employment_id": employment_id},
        message="Faculty record and associated accounts successfully deleted.",
    )
