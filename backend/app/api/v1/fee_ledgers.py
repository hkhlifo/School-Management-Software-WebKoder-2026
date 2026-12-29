from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_roles
from app.db.session import get_db_session
from app.middleware.tenant import get_current_school_id, get_current_user_id
from app.schemas.fee_ledger import (
    CronRunResponse,
    FeeDueDateConfirm,
    FeeLedgerCreate,
    FeeLedgerResponse,
    FeePaymentCreate,
    FeePaymentResponse,
    FeePaymentReverse,
    FeeReminderLogResponse,
)
from app.services.fee_ledger_service import FeeLedgerService
from app.services.fee_payment_reversal import reverse_payment
from app.services.school_branding import get_school_profile

router = APIRouter(
    tags=["Fee Ledgers & SMS Reminder Engine"],
    dependencies=[Depends(require_roles(["admin", "super_admin", "principal", "accountant"]))],
)


def require_tenant_id() -> str:
    school_id = get_current_school_id()
    if not school_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant context missing.",
        )
    return str(school_id)


# --- 1. Ledger Routes ---

@router.get("/fee-ledgers", response_model=List[FeeLedgerResponse])
async def list_fee_ledgers(
    academic_year_id: Optional[str] = Query(None),
    class_id: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    only_defaulters: bool = Query(False),
    search: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    return await FeeLedgerService.list_ledgers(
        session=session,
        tenant_id=tenant_id,
        academic_year_id=academic_year_id,
        class_id=class_id,
        status_filter=status_filter,
        only_defaulters=only_defaulters,
        search=search,
        limit=limit,
        offset=offset,
    )


@router.post("/fee-ledgers", status_code=status.HTTP_201_CREATED)
async def create_or_initialize_ledger(
    data: FeeLedgerCreate,
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    actor_id = get_current_user_id()
    ledger = await FeeLedgerService.create_or_update_ledger(
        session=session,
        tenant_id=tenant_id,
        data=data,
        actor_user_id=actor_id,
    )
    return {"success": True, "ledger_id": ledger.id, "total_amount": float(ledger.total_amount)}


@router.post("/fee-ledgers/due-date")
async def confirm_fee_due_date(
    data: FeeDueDateConfirm,
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    """Set the real due date for a class or a year. Fee reminder emails need it."""
    result = await FeeLedgerService.confirm_due_date(session, tenant_id, data, get_current_user_id())
    await session.commit()
    return {"success": True, **result}


@router.post(
    "/fee-payments/{payment_id}/reverse",
    dependencies=[Depends(require_roles(["admin", "super_admin", "principal"]))],
)
async def reverse_fee_payment(
    payment_id: str,
    data: FeePaymentReverse,
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    """Record a full refund or reversal. The receipt stays on record and is marked."""
    payment, reversal = await reverse_payment(
        session, tenant_id, payment_id, kind=data.kind, reason=data.reason.strip(),
        reference=(data.reference or "").strip() or None, actor_id=get_current_user_id(),
    )
    ledger = await FeeLedgerService.get_ledger_by_id(session, tenant_id, payment.ledger_id)
    await session.commit()
    return {
        "success": True,
        "receipt_number": payment.receipt_number,
        "kind": reversal.kind,
        "reversed_at": reversal.reversed_at.isoformat(),
        "ledger": ledger,
    }


@router.post("/fee-ledgers/{ledger_id}/payments")
async def record_ledger_payment(
    ledger_id: str,
    data: FeePaymentCreate,
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    actor_id = get_current_user_id()
    payment, updated_ledger = await FeeLedgerService.record_payment(
        session=session,
        tenant_id=tenant_id,
        ledger_id=ledger_id,
        data=data,
        actor_user_id=actor_id,
    )
    school_profile = await get_school_profile(session, tenant_id)
    await session.commit()
    return {
        "success": True,
        "receipt_number": payment.receipt_number,
        "amount_paid": float(payment.amount),
        "payment_mode": payment.payment_mode,
        "paid_at": payment.paid_at.isoformat(),
        "ledger": updated_ledger,
        "school_profile": school_profile,
    }


@router.post("/fee-ledgers/{ledger_id}/send-reminder", response_model=FeeReminderLogResponse)
async def send_single_ledger_reminder(
    ledger_id: str,
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    actor_id = get_current_user_id()
    result = await FeeLedgerService.send_single_reminder(
        session=session,
        tenant_id=tenant_id,
        ledger_id=ledger_id,
        actor_user_id=actor_id,
    )
    await session.commit()
    return result


# --- 2. Cron Job & SMS Reminder Routes ---

@router.post("/fee-reminders/run-cron", response_model=CronRunResponse)
async def trigger_fee_reminders_cron(
    academic_year_id: Optional[str] = Query(None),
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    actor_id = get_current_user_id()
    result = await FeeLedgerService.run_reminder_cron(
        session=session,
        tenant_id=tenant_id,
        academic_year_id=academic_year_id,
        actor_user_id=actor_id,
    )
    await session.commit()
    return result


@router.get("/fee-reminders/logs", response_model=List[FeeReminderLogResponse])
async def list_reminder_logs(
    limit: int = Query(50, ge=1, le=200),
    tenant_id: str = Depends(require_tenant_id),
    session: AsyncSession = Depends(get_db_session),
):
    return await FeeLedgerService.list_reminder_logs(
        session=session,
        tenant_id=tenant_id,
        limit=limit,
    )
