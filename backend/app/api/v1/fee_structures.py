from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_roles
from app.db.session import get_db_session
from app.middleware.tenant import get_current_school_id, get_current_user_id
from app.schemas.fee_structure import (
    BulkAssignRequest,
    BulkAssignResponse,
    FeeStructureCreate,
    FeeStructureListResponse,
    FeeStructureResponse,
    FeeStructureUpdate,
)
from app.services.fee_structure_service import FeeStructureService

router = APIRouter(
    prefix="/fee-structures",
    tags=["Fee Structures & Cohort Allocations"],
    dependencies=[Depends(require_roles(["admin", "super_admin", "principal", "accountant"]))],
)


def require_tenant_id() -> str:
    tid = get_current_school_id()
    if not tid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tenant context (school_id) is missing",
        )
    return tid


@router.post("", response_model=FeeStructureResponse, status_code=status.HTTP_201_CREATED)
async def create_fee_structure(
    data: FeeStructureCreate,
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    actor_id = get_current_user_id()
    return await FeeStructureService.create_structure(
        session=session,
        tenant_id=tenant_id,
        data=data,
        actor_user_id=actor_id,
    )


@router.get("", response_model=FeeStructureListResponse)
async def list_fee_structures(
    academic_year_id: Optional[str] = Query(None),
    class_id: Optional[str] = Query(None),
    is_active: Optional[bool] = Query(None),
    search: Optional[str] = Query(None),
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    items, total = await FeeStructureService.list_structures(
        session=session,
        tenant_id=tenant_id,
        academic_year_id=academic_year_id,
        class_id=class_id,
        is_active=is_active,
        search=search,
    )
    return FeeStructureListResponse(
        success=True,
        items=items,
        total=total,
    )


@router.get("/{structure_id}", response_model=FeeStructureResponse)
async def get_fee_structure(
    structure_id: str,
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    return await FeeStructureService.get_structure_by_id(
        session=session,
        tenant_id=tenant_id,
        structure_id=structure_id,
    )


@router.put("/{structure_id}", response_model=FeeStructureResponse)
async def update_fee_structure(
    structure_id: str,
    data: FeeStructureUpdate,
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    actor_id = get_current_user_id()
    return await FeeStructureService.update_structure(
        session=session,
        tenant_id=tenant_id,
        structure_id=structure_id,
        data=data,
        actor_user_id=actor_id,
    )


@router.delete("/{structure_id}")
async def delete_fee_structure(
    structure_id: str,
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    actor_id = get_current_user_id()
    await FeeStructureService.delete_structure(
        session=session,
        tenant_id=tenant_id,
        structure_id=structure_id,
        actor_user_id=actor_id,
    )
    return {"success": True, "message": "Fee structure deleted successfully"}


@router.post("/{structure_id}/lock", response_model=FeeStructureResponse)
async def lock_fee_structure(
    structure_id: str,
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    actor_id = get_current_user_id()
    return await FeeStructureService.lock_structure(
        session=session,
        tenant_id=tenant_id,
        structure_id=structure_id,
        actor_user_id=actor_id,
    )


@router.post("/{structure_id}/unlock", response_model=FeeStructureResponse)
async def unlock_fee_structure(
    structure_id: str,
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    actor_id = get_current_user_id()
    return await FeeStructureService.unlock_structure(
        session=session,
        tenant_id=tenant_id,
        structure_id=structure_id,
        actor_user_id=actor_id,
    )


@router.post("/{structure_id}/bulk-assign", response_model=BulkAssignResponse)
async def bulk_assign_fee_structure(
    structure_id: str,
    data: BulkAssignRequest,
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    actor_id = get_current_user_id()
    return await FeeStructureService.bulk_assign_to_students(
        session=session,
        tenant_id=tenant_id,
        structure_id=structure_id,
        data=data,
        actor_user_id=actor_id,
    )
