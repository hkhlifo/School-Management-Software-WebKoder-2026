"""Full refund or reversal of one recorded fee payment. Payment rows are never edited or deleted."""

from collections.abc import Iterable
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.cashier_pos import CashierSession, PosCashTransaction
from app.models.fee_ledger import FeePayment, StudentFeeLedger
from app.models.school_communications import FeePaymentReversal, ReversalKind
from app.models.user import User
from app.services.audit import record_audit_log
from app.services.payment_confirmation_notifications import PAYMENT_CONFIRMATION
from app.services.school_emails import cancel_queued, email_ready, queue_student_emails


async def reversals_for(
    session: AsyncSession, school: str, payment_ids: Iterable[str],
) -> dict[str, FeePaymentReversal]:
    """Reversals by payment ID, so receipts and payment lists can mark them."""
    ids = list(payment_ids)
    if not ids:
        return {}
    rows = await session.scalars(select(FeePaymentReversal).where(
        FeePaymentReversal.school_id == school, FeePaymentReversal.payment_id.in_(ids),
    ))
    return {row.payment_id: row for row in rows}


def reversal_summary(reversal: FeePaymentReversal | None) -> dict | None:
    """What a family may see. The school's written reason stays internal."""
    return {"kind": reversal.kind, "reversed_at": reversal.reversed_at.isoformat()} if reversal else None


async def reverse_payment(
    session: AsyncSession, school: str, payment_id: str, *,
    kind: ReversalKind, reason: str, reference: str | None, actor_id: str | None,
) -> tuple[FeePayment, FeePaymentReversal]:
    payment = await session.scalar(
        select(FeePayment).where(FeePayment.id == payment_id, FeePayment.tenant_id == school)
    )
    if payment is None:
        raise HTTPException(404, "Fee payment not found.")
    # Same lock order as cash collection: the drawer first, then the ledger.
    drawer = await session.scalar(
        select(CashierSession)
        .join(PosCashTransaction, PosCashTransaction.session_id == CashierSession.id)
        .where(PosCashTransaction.payment_id == payment.id, CashierSession.tenant_id == school)
        .with_for_update(of=CashierSession)
    )
    ledger = await session.scalar(
        select(StudentFeeLedger)
        .where(StudentFeeLedger.id == payment.ledger_id, StudentFeeLedger.tenant_id == school)
        .with_for_update()
    )
    if await reversals_for(session, school, [payment.id]):
        raise HTTPException(409, "This payment was already refunded or reversed.")
    if ledger is None or ledger.paid_amount < payment.amount:
        raise HTTPException(409, "The fee ledger does not match this payment. Check the ledger first.")

    now = datetime.now(timezone.utc)
    reversal = FeePaymentReversal(
        school_id=school, payment_id=payment.id, kind=kind.value, amount=payment.amount,
        reason=reason, reference=reference, reversed_at=now,
        reversed_by_user_id=await session.scalar(select(User.id).where(User.id == actor_id)) if actor_id else None,
    )
    session.add(reversal)
    await session.flush()
    ledger.paid_amount -= payment.amount
    ledger.status = "PARTIALLY_PAID" if ledger.paid_amount > 0 else "UNPAID"
    ledger.last_payment_date = await session.scalar(
        select(func.max(FeePayment.paid_at))
        .outerjoin(FeePaymentReversal, (FeePaymentReversal.payment_id == FeePayment.id)
                   & (FeePaymentReversal.school_id == FeePayment.tenant_id))
        .where(
            FeePayment.ledger_id == ledger.id, FeePayment.tenant_id == school,
            FeePaymentReversal.id.is_(None),
        )
    )
    # A closed drawer was counted and signed, so only an open one changes.
    if drawer is not None and drawer.status == "OPEN":
        drawer.total_cash_collected -= payment.amount
        drawer.expected_cash = drawer.opening_float + drawer.total_cash_collected
    await session.flush()

    await cancel_queued(session, school, "fee_payment", payment.id)
    if await email_ready(session, school, PAYMENT_CONFIRMATION):
        # A corrected mistake only matters to a parent who already got its receipt. A refund always does.
        await queue_student_emails(
            session, school, "PAYMENT_REVERSED", payment.id, payment.student_id,
            actor_id=actor_id, only_earlier=kind is ReversalKind.REVERSAL,
        )
    await record_audit_log(
        session, actor_id, "REVERSE_FEE_PAYMENT", "FEE_PAYMENT", payment.id, school_id=school,
        details={
            "receipt_number": payment.receipt_number, "amount": str(payment.amount), "kind": kind.value,
            "reason": reason, "reference": reference, "new_paid_total": str(ledger.paid_amount),
            "open_drawer_adjusted": bool(drawer is not None and drawer.status == "OPEN"),
        },
    )
    return payment, reversal
