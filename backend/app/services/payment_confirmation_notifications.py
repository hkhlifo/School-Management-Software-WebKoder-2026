"""Transactional in-app payment confirmations and queued receipt emails for eligible guardians."""

from datetime import datetime, timezone
from typing_extensions import TypedDict

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.fee_ledger import FeePayment, StudentFeeLedger
from app.models.notifications import (
    Notification, NotificationChannel, NotificationLifecycleStatus, NotificationOutbox,
    OutboxStatus, generate_ntf_id,
)
from app.models.school_communications import FeePaymentReversal
from app.services.notification_recipient_resolver import NotificationRecipientResolver
from app.services.push_notifications import enqueue_push_simulations
from app.services.school_emails import EVENT_MAX_AGE, email_ready, queue_student_emails

PAYMENT_CONFIRMATION = "PAYMENT_CONFIRMATION"


class PaymentConfirmation(TypedDict):
    id: str
    receipt_id: str
    message: str
    created_at: datetime


def enqueue_payment_confirmation(session: AsyncSession, payment: FeePayment) -> None:
    session.add(NotificationOutbox(
        school_id=payment.tenant_id,
        event_type=PAYMENT_CONFIRMATION,
        aggregate_type="fee_payment",
        aggregate_id=payment.id,
        idempotency_key=f"payment-confirmation:{payment.id}",
        payload_json={"schema_version": 1},
        created_by_user_id=payment.collected_by_user_id,
        available_at=func.clock_timestamp(),
    ))


async def _guardian_accounts(session: AsyncSession, school: str, student: str) -> dict[str, str]:
    resolution = await NotificationRecipientResolver.resolve_recipients(
        session, school, student, PAYMENT_CONFIRMATION, NotificationChannel.IN_APP.value,
    )
    return {
        recipient.recipient_user_id: recipient.guardian_profile_id
        for recipient in resolution.eligible_recipients
        if recipient.recipient_user_id and recipient.guardian_profile_id
    }


async def process_payment_confirmations(
    session: AsyncSession, school: str, *, limit: int, push_enabled: bool = False,
) -> int:
    if not 1 <= limit <= 100:
        raise ValueError("Payment confirmation limit must be between 1 and 100")

    outbox = NotificationOutbox
    events = (await session.scalars(select(outbox).where(
        outbox.school_id == school,
        outbox.event_type == PAYMENT_CONFIRMATION,
        outbox.status == OutboxStatus.PENDING.value,
        outbox.available_at <= func.clock_timestamp(),
    ).order_by(outbox.available_at, outbox.id).limit(limit).with_for_update(skip_locked=True))).all()

    now = datetime.now(timezone.utc)
    emails = bool(events) and await email_ready(session, school, PAYMENT_CONFIRMATION)
    for event in events:
        payment = None
        if event.aggregate_type == "fee_payment" and event.payload_json == {"schema_version": 1}:
            payment = await session.scalar(select(FeePayment).join(
                StudentFeeLedger, (StudentFeeLedger.id == FeePayment.ledger_id)
                & (StudentFeeLedger.tenant_id == FeePayment.tenant_id)
                & (StudentFeeLedger.student_id == FeePayment.student_id),
            ).where(FeePayment.id == event.aggregate_id, FeePayment.tenant_id == school))

        reversed_at = await session.scalar(select(FeePaymentReversal.reversed_at).where(
            FeePaymentReversal.school_id == school, FeePaymentReversal.payment_id == payment.id,
        )) if payment else None

        if payment is None or reversed_at is not None:
            event.status = OutboxStatus.CANCELLED.value
            event.last_error_code = "PAYMENT_REVERSED" if payment else "PAYMENT_NOT_AVAILABLE"
        else:
            emailed = 0
            if emails and now - event.available_at <= EVENT_MAX_AGE:
                emailed = await queue_student_emails(
                    session, school, "PAYMENT_RECEIPT", payment.id, payment.student_id,
                    actor_id=event.created_by_user_id,
                )
            accounts = await _guardian_accounts(session, school, payment.student_id)
            if accounts:
                inserted = await session.execute(insert(Notification).values([
                    {
                        "id": generate_ntf_id(),
                        "school_id": school,
                        "outbox_id": event.id,
                        "event_type": PAYMENT_CONFIRMATION,
                        "recipient_type": "GUARDIAN_PROFILE",
                        "recipient_user_id": user_id,
                        "guardian_profile_id": guardian_id,
                        "student_id": payment.student_id,
                        "idempotency_key": f"payment:{payment.id}:{user_id}",
                        "subject": "Fee payment recorded",
                        "body_text": f"Payment of ₹{payment.amount:,.2f} recorded. Receipt {payment.receipt_number}.",
                        "status": NotificationLifecycleStatus.DELIVERED.value,
                        "finalized_at": now,
                    }
                    for user_id, guardian_id in accounts.items()
                ]).on_conflict_do_nothing(index_elements=["school_id", "idempotency_key"]).returning(Notification.id))
                if push_enabled:
                    await enqueue_push_simulations(session, school, inserted.scalars().all())
            if accounts or emailed:
                event.status = OutboxStatus.PROCESSED.value
            else:
                event.status = OutboxStatus.CANCELLED.value
                event.last_error_code = "NO_ELIGIBLE_GUARDIAN"
        event.processed_at = now
    return len(events)


async def list_payment_confirmations(
    session: AsyncSession, school: str, parent_user_id: str,
) -> list[PaymentConfirmation]:
    rows = (await session.execute(
        select(Notification, FeePayment.id)
        .join(NotificationOutbox, (NotificationOutbox.id == Notification.outbox_id)
              & (NotificationOutbox.school_id == Notification.school_id))
        .join(FeePayment, (FeePayment.id == NotificationOutbox.aggregate_id)
              & (FeePayment.tenant_id == Notification.school_id)
              & (FeePayment.student_id == Notification.student_id))
        .where(
            Notification.school_id == school,
            Notification.event_type == PAYMENT_CONFIRMATION,
            Notification.recipient_user_id == parent_user_id,
            Notification.status == NotificationLifecycleStatus.DELIVERED.value,
            NotificationOutbox.event_type == PAYMENT_CONFIRMATION,
            NotificationOutbox.aggregate_type == "fee_payment",
            NotificationOutbox.status == OutboxStatus.PROCESSED.value,
        ).order_by(Notification.created_at.desc(), Notification.id).limit(20)
    )).all()

    profiles: dict[str, str | None] = {}
    visible: list[PaymentConfirmation] = []
    for notification, payment_id in rows:
        student_id = notification.student_id
        if student_id is None:
            continue
        if student_id not in profiles:
            profiles[student_id] = (await _guardian_accounts(session, school, student_id)).get(parent_user_id)
        if notification.guardian_profile_id and profiles[student_id] == notification.guardian_profile_id:
            visible.append({
                "id": notification.id,
                "receipt_id": payment_id,
                "message": notification.body_text,
                "created_at": notification.created_at,
            })
    return visible
