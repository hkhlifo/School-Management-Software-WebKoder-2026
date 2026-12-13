"""School-scoped push device registration and simulation outbox work."""

from collections.abc import Sequence
from datetime import datetime, timezone
from hashlib import sha256
from uuid import uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notifications import (
    Notification, NotificationChannel, NotificationLifecycleStatus, NotificationOutbox,
    NotificationPushDevice, OutboxStatus,
)
from app.services.notification_recipient_resolver import NotificationRecipientResolver


PUSH_SIMULATION = "PUSH_NOTIFICATION_SIMULATION"
SOURCE_EVENTS = ("ATTENDANCE_ABSENCE", "PAYMENT_CONFIRMATION")


async def register_push_device(session: AsyncSession, school: str, user_id: str, token: str) -> str | None:
    device = NotificationPushDevice
    digest = sha256(token.encode("ascii")).hexdigest()
    device_id = await session.scalar(insert(device).values(
        id=uuid4().hex, school_id=school, user_id=user_id, token_digest=digest,
    ).on_conflict_do_nothing(index_elements=[device.token_digest]).returning(device.id))
    if device_id is not None:
        return device_id
    return await session.scalar(select(device.id).where(
        device.school_id == school, device.user_id == user_id, device.token_digest == digest,
    ))


async def revoke_push_device(session: AsyncSession, school: str, user_id: str, device_id: str) -> None:
    device = NotificationPushDevice
    await session.execute(delete(device).where(
        device.school_id == school, device.user_id == user_id, device.id == device_id,
    ))


async def enqueue_push_simulations(
    session: AsyncSession, school: str, notification_ids: Sequence[str],
) -> None:
    if not notification_ids:
        return
    notification = Notification
    device = NotificationPushDevice
    targets = (await session.execute(select(notification.id, device.id).join(
        device, (device.school_id == notification.school_id)
        & (device.user_id == notification.recipient_user_id),
    ).where(
        notification.school_id == school,
        notification.id.in_(notification_ids),
        notification.event_type.in_(SOURCE_EVENTS),
        notification.status == NotificationLifecycleStatus.DELIVERED.value,
    ))).all()
    if targets:
        await session.execute(insert(NotificationOutbox).values([
            {
                "school_id": school,
                "event_type": PUSH_SIMULATION,
                "aggregate_type": "notification",
                "aggregate_id": notification_id,
                "idempotency_key": f"push-simulation:{notification_id}:{device_id}",
                "payload_json": {"schema_version": 1, "device_id": device_id},
            }
            for notification_id, device_id in targets
        ]).on_conflict_do_nothing(index_elements=["school_id", "idempotency_key"]))


async def process_push_simulations(session: AsyncSession, school: str, *, limit: int) -> dict[str, int]:
    if not 1 <= limit <= 100:
        raise ValueError("Push simulation limit must be between 1 and 100")
    outbox = NotificationOutbox
    events = (await session.scalars(select(outbox).where(
        outbox.school_id == school,
        outbox.event_type == PUSH_SIMULATION,
        outbox.status == OutboxStatus.PENDING.value,
        outbox.available_at <= func.clock_timestamp(),
    ).order_by(outbox.available_at, outbox.id).limit(limit).with_for_update(skip_locked=True))).all()

    simulated = 0
    for event in events:
        eligible = await _eligible_push_target(session, school, event)
        if eligible:
            event.status = OutboxStatus.PROCESSED.value
            simulated += 1
        else:
            event.status = OutboxStatus.CANCELLED.value
            event.last_error_code = "PUSH_TARGET_INELIGIBLE"
        event.processed_at = datetime.now(timezone.utc)
    return {"push_simulated": simulated, "push_cancelled": len(events) - simulated}


async def _eligible_push_target(session: AsyncSession, school: str, event: NotificationOutbox) -> bool:
    payload = event.payload_json
    if event.aggregate_type != "notification" or not isinstance(payload, dict) or payload.get("schema_version") != 1:
        return False
    device_id = payload.get("device_id")
    if not isinstance(device_id, str) or len(device_id) != 32:
        return False

    notification = Notification
    device = NotificationPushDevice
    source = await session.scalar(select(notification).join(
        device, (device.school_id == notification.school_id)
        & (device.user_id == notification.recipient_user_id),
    ).where(
        device.id == device_id,
        notification.id == event.aggregate_id,
        notification.school_id == school,
        notification.event_type.in_(SOURCE_EVENTS),
        notification.status == NotificationLifecycleStatus.DELIVERED.value,
    ))
    if source is None or not source.student_id or not source.guardian_profile_id:
        return False
    for channel in (NotificationChannel.IN_APP, NotificationChannel.PUSH):
        resolution = await NotificationRecipientResolver.resolve_recipients(
            session, school, source.student_id, source.event_type, channel.value,
        )
        if not any(
            recipient.recipient_user_id == source.recipient_user_id
            and recipient.guardian_profile_id == source.guardian_profile_id
            for recipient in resolution.eligible_recipients
        ):
            return False
    return True
