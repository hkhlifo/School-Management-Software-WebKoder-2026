from typing import Any, Dict, List, Optional
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_authenticated_user
from app.db.session import get_db_session
from app.middleware.tenant import (
    get_current_school_id,
    get_current_user_id,
    get_current_user_role,
)
from app.schemas.academic import (
    AcademicTermResponse,
    AcademicYearResponse,
    ApiResponse,
)
from app.services.academic_context import AcademicContextService
from app.services.academic_term import AcademicTermService

router = APIRouter(
    prefix="/academic-context",
    tags=["Shared Academic Context"],
    dependencies=[Depends(require_authenticated_user)],
)


def require_school_id() -> str:
    school_id = get_current_school_id()
    if not school_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant context missing.",
        )
    return str(school_id)


def get_request_id(request: Request) -> str:
    return request.headers.get("X-Request-Id") or f"req-{uuid.uuid4().hex[:12]}"


@router.get("/current", response_model=ApiResponse[Dict[str, Any]])
async def get_current_academic_context(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    context = await AcademicContextService.get_current_context(session, school_id)
    return ApiResponse(
        data=context,
        meta={"request_id": get_request_id(request)},
    )


@router.get("/years", response_model=ApiResponse[List[AcademicYearResponse]])
async def get_accessible_years(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    role = get_current_user_role()
    user_id = get_current_user_id()
    years = await AcademicContextService.get_accessible_years(
        session=session,
        school_id=school_id,
        role=role,
        user_id=user_id,
    )
    data = [AcademicYearResponse.model_validate(y) for y in years]
    return ApiResponse(
        data=data,
        message=f"Retrieved {len(data)} accessible academic year(s).",
        meta={"request_id": get_request_id(request)},
    )


@router.get("/years/{year_id}/terms", response_model=ApiResponse[List[AcademicTermResponse]])
async def get_year_terms(
    request: Request,
    year_id: str,
    session: AsyncSession = Depends(get_db_session),
    school_id: str = Depends(require_school_id),
):
    terms = await AcademicTermService.list_terms(
        session=session,
        school_id=school_id,
        year_id=year_id,
        include_archived=False,
    )
    data = [AcademicTermResponse.model_validate(t) for t in terms]
    return ApiResponse(
        data=data,
        meta={"request_id": get_request_id(request)},
    )
