from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_roles
from app.db.session import get_db_session
from app.middleware.tenant import get_current_school_id, get_current_user_id
from app.schemas.cashier_pos import (
    CashierSessionResponse,
    CloseHandoverRequest,
    OpenSessionRequest,
    PosCollectRequest,
    PosReceiptResponse,
)
from app.services.pos_service import PosCashService

router = APIRouter(
    prefix="/fees/pos",
    tags=["Counter Cash POS & Cashier Wallets"],
    dependencies=[Depends(require_roles(["admin", "super_admin", "principal", "cashier", "accountant"]))],
)


def require_tenant_id() -> str:
    school_id = get_current_school_id()
    if not school_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant context is required for POS operations.",
        )
    return str(school_id)


def get_actor_user_id() -> str:
    user_id = get_current_user_id()
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user identity is required for POS operations.",
        )
    return str(user_id)


@router.get("/session/active", response_model=Optional[CashierSessionResponse])
async def get_active_drawer_session(
    tenant_id: str = Depends(require_tenant_id),
    user_id: str = Depends(get_actor_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    return await PosCashService.get_active_session(
        session=session,
        tenant_id=tenant_id,
        user_id=user_id,
    )


@router.post("/session/open", response_model=CashierSessionResponse, status_code=status.HTTP_201_CREATED)
async def open_drawer_session(
    data: OpenSessionRequest,
    tenant_id: str = Depends(require_tenant_id),
    user_id: str = Depends(get_actor_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    drawer = await PosCashService.open_session(
        session=session,
        tenant_id=tenant_id,
        user_id=user_id,
        cashier_name=data.cashier_name or "Counter Cashier",
        opening_float=data.opening_float,
    )
    await session.commit()
    return drawer


@router.post("/collect", response_model=PosReceiptResponse)
async def collect_counter_cash(
    data: PosCollectRequest,
    tenant_id: str = Depends(require_tenant_id),
    user_id: str = Depends(get_actor_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    receipt = await PosCashService.collect_fee_cash(
        session=session,
        tenant_id=tenant_id,
        cashier_user_id=user_id,
        cashier_name="Counter Cashier",
        data=data,
    )
    await session.commit()
    return receipt


@router.post("/session/{session_id}/close-handover", response_model=CashierSessionResponse)
async def close_drawer_and_handover(
    session_id: str,
    data: CloseHandoverRequest,
    supervisor_user: Dict[str, Any] = Depends(require_roles(["admin", "super_admin", "principal"])),
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    supervisor_user_id = str(supervisor_user.get("user_id") or supervisor_user.get("sub") or supervisor_user.get("id"))
    return await PosCashService.close_and_handover_session(
        session=session,
        tenant_id=tenant_id,
        session_id=session_id,
        supervisor_user_id=supervisor_user_id,
        data=data,
        supervisor_role=supervisor_user.get("role"),
    )


@router.get("/sessions", response_model=List[CashierSessionResponse])
async def list_drawer_sessions(
    limit: int = Query(20, ge=1, le=100),
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    return await PosCashService.list_sessions(
        session=session,
        tenant_id=tenant_id,
        limit=limit,
    )
