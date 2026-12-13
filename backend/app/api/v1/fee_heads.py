from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_roles
from app.db.session import get_db_session
from app.middleware.tenant import get_current_school_id, get_current_user_id
from app.models.fee_head import FeeFrequencyType
from app.schemas.fee_head import (
    FeeCategoryCreate,
    FeeCategoryListResponse,
    FeeCategoryResponse,
    FeeHeadCreate,
    FeeHeadListResponse,
    FeeHeadResponse,
    FeeHeadUpdate,
)
from app.services.fee_head_service import FeeHeadService

router = APIRouter(
    tags=["Fee Catalog & Heads"],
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


# --- Fee Categories ---

@router.post("/fee-categories", response_model=FeeCategoryResponse, status_code=status.HTTP_201_CREATED)
async def create_fee_category(
    data: FeeCategoryCreate,
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    actor_id = get_current_user_id()
    return await FeeHeadService.create_category(
        session=session,
        tenant_id=tenant_id,
        data=data,
        actor_user_id=actor_id,
    )


@router.get("/fee-categories", response_model=FeeCategoryListResponse)
async def list_fee_categories(
    is_active: Optional[bool] = Query(None),
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    categories = await FeeHeadService.list_categories(
        session=session,
        tenant_id=tenant_id,
        is_active=is_active,
    )
    return FeeCategoryListResponse(
        success=True,
        items=categories,
        total=len(categories),
    )


@router.delete("/fee-categories/{category_id}")
async def delete_fee_category(
    category_id: str,
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    actor_id = get_current_user_id()
    await FeeHeadService.delete_category(
        session=session,
        tenant_id=tenant_id,
        category_id=category_id,
        actor_user_id=actor_id,
    )
    return {"success": True, "message": "Fee category deleted successfully"}


# --- Fee Heads ---

@router.post("/fee-heads", response_model=FeeHeadResponse, status_code=status.HTTP_201_CREATED)
async def create_fee_head(
    data: FeeHeadCreate,
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    actor_id = get_current_user_id()
    return await FeeHeadService.create_fee_head(
        session=session,
        tenant_id=tenant_id,
        data=data,
        actor_user_id=actor_id,
    )


@router.get("/fee-heads", response_model=FeeHeadListResponse)
async def list_fee_heads(
    category_id: Optional[str] = Query(None),
    is_active: Optional[bool] = Query(None),
    is_taxable: Optional[bool] = Query(None),
    frequency_type: Optional[FeeFrequencyType] = Query(None),
    search: Optional[str] = Query(None),
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    items, total = await FeeHeadService.list_fee_heads(
        session=session,
        tenant_id=tenant_id,
        category_id=category_id,
        is_active=is_active,
        is_taxable=is_taxable,
        frequency_type=frequency_type,
        search=search,
    )
    return FeeHeadListResponse(
        success=True,
        items=items,
        total=total,
    )


@router.put("/fee-heads/{head_id}", response_model=FeeHeadResponse)
async def update_fee_head(
    head_id: str,
    data: FeeHeadUpdate,
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    actor_id = get_current_user_id()
    return await FeeHeadService.update_fee_head(
        session=session,
        tenant_id=tenant_id,
        head_id=head_id,
        data=data,
        actor_user_id=actor_id,
    )


@router.patch("/fee-heads/{head_id}/status", response_model=FeeHeadResponse)
async def toggle_fee_head_status(
    head_id: str,
    is_active: bool = Query(...),
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    actor_id = get_current_user_id()
    return await FeeHeadService.toggle_status(
        session=session,
        tenant_id=tenant_id,
        head_id=head_id,
        is_active=is_active,
        actor_user_id=actor_id,
    )


@router.delete("/fee-heads/{head_id}")
async def delete_fee_head(
    head_id: str,
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    actor_id = get_current_user_id()
    await FeeHeadService.delete_fee_head(
        session=session,
        tenant_id=tenant_id,
        head_id=head_id,
        actor_user_id=actor_id,
    )
    return {"success": True, "message": "Fee head deleted successfully"}
