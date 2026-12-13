from typing import Any, Dict, List, Optional
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_admin
from app.db.session import get_db_session
from app.middleware.tenant import (
    get_current_school_id,
    get_current_user_id,
    get_current_user_role,
)
from app.models.academic import AcademicLifecycleStatus
from app.schemas.academic import (
    AcademicTermCreate,
    AcademicTermResponse,
    AcademicTermUpdate,
    AcademicYearActivateRequest,
    AcademicYearCloseRequest,
    AcademicYearCreate,
    AcademicYearReopenRequest,
    AcademicYearResponse,
    AcademicYearUpdate,
    ApiResponse,
)
from app.services.academic_term import AcademicTermService
from app.services.academic_year import AcademicYearService

router = APIRouter(tags=["Admin Academic Years & Terms"])


def require_school_id(ctx: Dict[str, Any] = Depends(require_admin)) -> str:
    school_id = ctx.get("school_id") or get_current_school_id()
    if not school_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant context missing.",
        )
    return str(school_id)


async def require_admin_role(ctx: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    return ctx


def get_request_id(request: Request) -> str:
    return request.headers.get("X-Request-Id") or f"req-{uuid.uuid4().hex[:12]}"


# =========================================================================
# Academic Years Endpoints
# =========================================================================

@router.get(
    "/academic-years",
    response_model=ApiResponse[List[AcademicYearResponse]],
    dependencies=[Depends(require_admin_role)],
)
async def list_academic_years(
    request: Request,
    status_filter: Optional[AcademicLifecycleStatus] = Query(None, alias="status"),
    search: Optional[str] = Query(None),
    include_archived: bool = Query(False),
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    years = await AcademicYearService.list_years(
        session=session,
        school_id=school_id,
        status_filter=status_filter,
        search=search,
        include_archived=include_archived,
    )
    data = [AcademicYearResponse.model_validate(y) for y in years]
    return ApiResponse(
        data=data,
        message=f"Retrieved {len(data)} academic year(s).",
        meta={"request_id": get_request_id(request)},
    )


@router.post(
    "/academic-years",
    response_model=ApiResponse[AcademicYearResponse],
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_admin_role)],
)
async def create_academic_year(
    request: Request,
    payload: AcademicYearCreate,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    req_id = get_request_id(request)
    year = await AcademicYearService.create_year(
        session=session,
        school_id=school_id,
        name=payload.name,
        code=payload.code,
        start_date=payload.start_date,
        end_date=payload.end_date,
        description=payload.description,
        activate_immediately=payload.activate_immediately,
        actor_user_id=actor_id,
        override_overlap=payload.override_overlap,
        overlap_reason=payload.overlap_reason,
        request_id=req_id,
    )
    return ApiResponse(
        data=AcademicYearResponse.model_validate(year),
        message="Academic year created successfully.",
        meta={"request_id": req_id},
    )


@router.get(
    "/academic-years/{year_id}",
    response_model=ApiResponse[AcademicYearResponse],
    dependencies=[Depends(require_admin_role)],
)
async def get_academic_year(
    request: Request,
    year_id: str,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    year = await AcademicYearService.get_year_or_404(session, school_id, year_id)
    return ApiResponse(
        data=AcademicYearResponse.model_validate(year),
        meta={"request_id": get_request_id(request)},
    )


@router.patch(
    "/academic-years/{year_id}",
    response_model=ApiResponse[AcademicYearResponse],
    dependencies=[Depends(require_admin_role)],
)
async def update_academic_year(
    request: Request,
    year_id: str,
    payload: AcademicYearUpdate,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    req_id = get_request_id(request)
    year = await AcademicYearService.update_year(
        session=session,
        school_id=school_id,
        year_id=year_id,
        name=payload.name,
        code=payload.code,
        start_date=payload.start_date,
        end_date=payload.end_date,
        description=payload.description,
        expected_version=payload.expected_version,
        actor_user_id=actor_id,
        request_id=req_id,
    )
    return ApiResponse(
        data=AcademicYearResponse.model_validate(year),
        message="Academic year updated successfully.",
        meta={"request_id": req_id},
    )


@router.post(
    "/academic-years/{year_id}/activate",
    response_model=ApiResponse[AcademicYearResponse],
    dependencies=[Depends(require_admin_role)],
)
async def activate_academic_year(
    request: Request,
    year_id: str,
    payload: Optional[AcademicYearActivateRequest] = None,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    req_id = get_request_id(request)
    reason = payload.reason if payload else None
    confirm = payload.confirm_close_previous_year if payload else True

    year = await AcademicYearService.activate_year(
        session=session,
        school_id=school_id,
        year_id=year_id,
        reason=reason,
        confirm_close_previous=confirm,
        actor_user_id=actor_id,
        request_id=req_id,
    )
    return ApiResponse(
        data=AcademicYearResponse.model_validate(year),
        message="Academic year activated successfully.",
        meta={"request_id": req_id},
    )


@router.post(
    "/academic-years/{year_id}/close",
    response_model=ApiResponse[AcademicYearResponse],
    dependencies=[Depends(require_admin_role)],
)
async def close_academic_year(
    request: Request,
    year_id: str,
    payload: AcademicYearCloseRequest,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    req_id = get_request_id(request)
    year = await AcademicYearService.close_year(
        session=session,
        school_id=school_id,
        year_id=year_id,
        reason=payload.reason,
        confirm_close_terms=payload.confirm_close_active_terms,
        actor_user_id=actor_id,
        request_id=req_id,
    )
    return ApiResponse(
        data=AcademicYearResponse.model_validate(year),
        message="Academic year closed successfully.",
        meta={"request_id": req_id},
    )


@router.post(
    "/academic-years/{year_id}/reopen",
    response_model=ApiResponse[AcademicYearResponse],
    dependencies=[Depends(require_admin_role)],
)
async def reopen_academic_year(
    request: Request,
    year_id: str,
    payload: AcademicYearReopenRequest,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    req_id = get_request_id(request)
    year = await AcademicYearService.reopen_year(
        session=session,
        school_id=school_id,
        year_id=year_id,
        reason=payload.reason,
        actor_user_id=actor_id,
        request_id=req_id,
    )
    return ApiResponse(
        data=AcademicYearResponse.model_validate(year),
        message="Academic year reopened successfully.",
        meta={"request_id": req_id},
    )


@router.post(
    "/academic-years/{year_id}/archive",
    response_model=ApiResponse[AcademicYearResponse],
    dependencies=[Depends(require_admin_role)],
)
async def archive_academic_year(
    request: Request,
    year_id: str,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    req_id = get_request_id(request)
    year = await AcademicYearService.archive_year(
        session=session,
        school_id=school_id,
        year_id=year_id,
        actor_user_id=actor_id,
        request_id=req_id,
    )
    return ApiResponse(
        data=AcademicYearResponse.model_validate(year),
        message="Academic year archived successfully.",
        meta={"request_id": req_id},
    )


@router.post(
    "/academic-years/{year_id}/restore",
    response_model=ApiResponse[AcademicYearResponse],
    dependencies=[Depends(require_admin_role)],
)
async def restore_academic_year(
    request: Request,
    year_id: str,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    req_id = get_request_id(request)
    year = await AcademicYearService.restore_year(
        session=session,
        school_id=school_id,
        year_id=year_id,
        actor_user_id=actor_id,
        request_id=req_id,
    )
    return ApiResponse(
        data=AcademicYearResponse.model_validate(year),
        message="Academic year restored to PLANNED.",
        meta={"request_id": req_id},
    )


@router.delete(
    "/academic-years/{year_id}",
    response_model=ApiResponse[Dict[str, Any]],
    dependencies=[Depends(require_admin_role)],
)
async def delete_academic_year(
    request: Request,
    year_id: str,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    req_id = get_request_id(request)
    await AcademicYearService.delete_year(
        session=session,
        school_id=school_id,
        year_id=year_id,
        actor_user_id=actor_id,
        request_id=req_id,
    )
    return ApiResponse(
        data={"deleted": True, "year_id": year_id},
        message="Academic year deleted successfully.",
        meta={"request_id": req_id},
    )


@router.get(
    "/academic-years/{year_id}/impact-preview",
    response_model=ApiResponse[Dict[str, Any]],
    dependencies=[Depends(require_admin_role)],
)
async def get_impact_preview(
    request: Request,
    year_id: str,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    preview = await AcademicYearService.get_impact_preview(session, school_id, year_id)
    return ApiResponse(
        data=preview,
        meta={"request_id": get_request_id(request)},
    )


# =========================================================================
# Academic Terms Endpoints
# =========================================================================

@router.get(
    "/academic-years/{year_id}/terms",
    response_model=ApiResponse[List[AcademicTermResponse]],
    dependencies=[Depends(require_admin_role)],
)
async def list_terms(
    request: Request,
    year_id: str,
    include_archived: bool = Query(False),
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    terms = await AcademicTermService.list_terms(
        session=session,
        school_id=school_id,
        year_id=year_id,
        include_archived=include_archived,
    )
    data = [AcademicTermResponse.model_validate(t) for t in terms]
    return ApiResponse(
        data=data,
        message=f"Retrieved {len(data)} term(s).",
        meta={"request_id": get_request_id(request)},
    )


@router.post(
    "/academic-years/{year_id}/terms",
    response_model=ApiResponse[AcademicTermResponse],
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_admin_role)],
)
async def create_term(
    request: Request,
    year_id: str,
    payload: AcademicTermCreate,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    req_id = get_request_id(request)
    term = await AcademicTermService.create_term(
        session=session,
        school_id=school_id,
        year_id=year_id,
        name=payload.name,
        code=payload.code,
        start_date=payload.start_date,
        end_date=payload.end_date,
        working_days=payload.working_days,
        periods_per_day=payload.periods_per_day,
        description=payload.description,
        actor_user_id=actor_id,
        request_id=req_id,
    )
    return ApiResponse(
        data=AcademicTermResponse.model_validate(term),
        message="Academic term created successfully.",
        meta={"request_id": req_id},
    )


@router.get(
    "/academic-years/{year_id}/terms/{term_id}",
    response_model=ApiResponse[AcademicTermResponse],
    dependencies=[Depends(require_admin_role)],
)
async def get_term(
    request: Request,
    year_id: str,
    term_id: str,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    term = await AcademicTermService.get_term_or_404(session, school_id, year_id, term_id)
    return ApiResponse(
        data=AcademicTermResponse.model_validate(term),
        meta={"request_id": get_request_id(request)},
    )


@router.patch(
    "/academic-years/{year_id}/terms/{term_id}",
    response_model=ApiResponse[AcademicTermResponse],
    dependencies=[Depends(require_admin_role)],
)
async def update_term(
    request: Request,
    year_id: str,
    term_id: str,
    payload: AcademicTermUpdate,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    req_id = get_request_id(request)
    term = await AcademicTermService.update_term(
        session=session,
        school_id=school_id,
        year_id=year_id,
        term_id=term_id,
        name=payload.name,
        code=payload.code,
        start_date=payload.start_date,
        end_date=payload.end_date,
        working_days=payload.working_days,
        periods_per_day=payload.periods_per_day,
        description=payload.description,
        expected_version=payload.expected_version,
        actor_user_id=actor_id,
        request_id=req_id,
    )
    return ApiResponse(
        data=AcademicTermResponse.model_validate(term),
        message="Academic term updated successfully.",
        meta={"request_id": req_id},
    )


@router.post(
    "/academic-years/{year_id}/terms/{term_id}/activate",
    response_model=ApiResponse[AcademicTermResponse],
    dependencies=[Depends(require_admin_role)],
)
async def activate_term(
    request: Request,
    year_id: str,
    term_id: str,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    req_id = get_request_id(request)
    term = await AcademicTermService.activate_term(
        session=session,
        school_id=school_id,
        year_id=year_id,
        term_id=term_id,
        actor_user_id=actor_id,
        request_id=req_id,
    )
    return ApiResponse(
        data=AcademicTermResponse.model_validate(term),
        message="Academic term activated successfully.",
        meta={"request_id": req_id},
    )


@router.post(
    "/academic-years/{year_id}/terms/{term_id}/close",
    response_model=ApiResponse[AcademicTermResponse],
    dependencies=[Depends(require_admin_role)],
)
async def close_term(
    request: Request,
    year_id: str,
    term_id: str,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    req_id = get_request_id(request)
    term = await AcademicTermService.close_term(
        session=session,
        school_id=school_id,
        year_id=year_id,
        term_id=term_id,
        actor_user_id=actor_id,
        request_id=req_id,
    )
    return ApiResponse(
        data=AcademicTermResponse.model_validate(term),
        message="Academic term closed successfully.",
        meta={"request_id": req_id},
    )


@router.post(
    "/academic-years/{year_id}/terms/{term_id}/archive",
    response_model=ApiResponse[AcademicTermResponse],
    dependencies=[Depends(require_admin_role)],
)
async def archive_term(
    request: Request,
    year_id: str,
    term_id: str,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    req_id = get_request_id(request)
    term = await AcademicTermService.archive_term(
        session=session,
        school_id=school_id,
        year_id=year_id,
        term_id=term_id,
        actor_user_id=actor_id,
        request_id=req_id,
    )
    return ApiResponse(
        data=AcademicTermResponse.model_validate(term),
        message="Academic term archived successfully.",
        meta={"request_id": req_id},
    )


@router.post(
    "/academic-years/{year_id}/terms/{term_id}/restore",
    response_model=ApiResponse[AcademicTermResponse],
    dependencies=[Depends(require_admin_role)],
)
async def restore_term(
    request: Request,
    year_id: str,
    term_id: str,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    actor_id = get_current_user_id()
    req_id = get_request_id(request)
    term = await AcademicTermService.restore_term(
        session=session,
        school_id=school_id,
        year_id=year_id,
        term_id=term_id,
        actor_user_id=actor_id,
        request_id=req_id,
    )
    return ApiResponse(
        data=AcademicTermResponse.model_validate(term),
        message="Academic term restored to PLANNED.",
        meta={"request_id": req_id},
    )
