"""Post a validated payment against a ledger locked by the calling transaction."""

from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.fee_ledger import FeePayment, StudentFeeLedger
from app.services.payment_confirmation_notifications import enqueue_payment_confirmation
from app.services.tenant_sequence import next_fee_receipt_number


async def post_locked_payment(
    session: AsyncSession,
    ledger: StudentFeeLedger,
    *,
    amount: Decimal,
    payment_mode: str,
    transaction_ref: str | None,
    actor_user_id: str | None,
    notes: str | None,
) -> FeePayment:
    if (
        not amount.is_finite()
        or not 0 < amount <= Decimal("9999999999.99")
        or amount != amount.quantize(Decimal("0.01"))
    ):
        raise HTTPException(422, "Enter a positive payment amount with at most two decimal places.")
    balance = ledger.total_amount - ledger.paid_amount
    if balance <= 0:
        raise HTTPException(400, "This fee ledger is already fully paid.")
    if amount > balance:
        raise HTTPException(400, "Payment amount exceeds the outstanding balance.")

    now = datetime.now(timezone.utc)
    payment = FeePayment(
        id=str(uuid4()),
        tenant_id=ledger.tenant_id,
        ledger_id=ledger.id,
        student_id=ledger.student_id,
        receipt_number=await next_fee_receipt_number(session, ledger.tenant_id),
        amount=amount.quantize(Decimal("0.01")),
        payment_mode=payment_mode.upper(),
        transaction_ref=transaction_ref,
        paid_at=now,
        collected_by_user_id=actor_user_id,
        notes=notes,
    )
    ledger.paid_amount += payment.amount
    ledger.status = "PAID" if ledger.paid_amount == ledger.total_amount else "PARTIALLY_PAID"
    ledger.last_payment_date = now
    ledger.updated_at = now
    session.add(payment)
    enqueue_payment_confirmation(session, payment)
    return payment
