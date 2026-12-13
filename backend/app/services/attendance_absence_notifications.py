"""Transactional in-app delivery for finalized attendance absences."""

from datetime import date, datetime, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notifications import (
    Notification, NotificationChannel, NotificationLifecycleStatus, NotificationOutbox,
    OutboxStatus, generate_nout_id, generate_ntf_id,
)
from app.models.principal import AttendanceSession
from app.services.attendance_register import get_register_records
from app.services.notification_recipient_resolver import NotificationRecipientResolver
from app.services.push_notifications import enqueue_push_simulations

ATTENDANCE_ABSENCE = "ATTENDANCE_ABSENCE"


async def enqueue_absences(
    session: AsyncSession, register: AttendanceSession, student_ids: list[str], actor_id: str,
) -> int:
    if register.status != "FINALIZED":
        raise ValueError("Only finalized registers can enqueue absence events")
    if not student_ids:
        return 0
    result = await session.scalars(
        insert(NotificationOutbox).values([
            {
                "id": generate_nout_id(),
                "school_id": register.school_id,
                "event_type": ATTENDANCE_ABSENCE,
                "aggregate_type": "attendance_session",
                "aggregate_id": register.id,
                "idempotency_key": f"attendance-absence:{register.id}:{student_id}",
                "payload_json": {"schema_version": 1, "student_id": student_id},
                "created_by_user_id": actor_id,
                "available_at": func.clock_timestamp(),
            }
            for student_id in student_ids
        ]).on_conflict_do_nothing(index_elements=["school_id", "idempotency_key"])
        .returning(NotificationOutbox.id)
    )
    return len(result.all())


async def eligible_guardian_accounts(session: AsyncSession, school: str, student: str) -> dict[str, str]:
    resolution = await NotificationRecipientResolver.resolve_recipients(
        session, school, student, ATTENDANCE_ABSENCE, NotificationChannel.IN_APP.value,
    )
    return {
        recipient.recipient_user_id: recipient.guardian_profile_id
        for recipient in resolution.eligible_recipients
        if recipient.recipient_user_id and recipient.guardian_profile_id
    }


async def _finalized_absence(
    session: AsyncSession, school: str, event: NotificationOutbox, student: str,
) -> AttendanceSession | None:
    register = await session.scalar(select(AttendanceSession).where(
        AttendanceSession.school_id == school,
        AttendanceSession.id == event.aggregate_id,
        AttendanceSession.session_mode == "DAILY",
        AttendanceSession.status == "FINALIZED",
    ))
    if register is None:
        return None
    try:
        records = await get_register_records(
            session, register, date.fromisoformat(register.attendance_date), {student},
        )
    except ValueError:
        return None
    except HTTPException as exc:
        if exc.status_code != 409:
            raise
        return None
    record = records.get(student)
    return register if record and record.status == "ABSENT" else None


async def process_absences(session: AsyncSession, school: str, *, limit: int, push_enabled: bool = False) -> int:
    if not 1 <= limit <= 100:
        raise ValueError("Absence batch limit must be between 1 and 100")

    outbox = NotificationOutbox
    events = (await session.scalars(select(outbox).where(
        outbox.school_id == school,
        outbox.event_type == ATTENDANCE_ABSENCE,
        outbox.status == OutboxStatus.PENDING.value,
        outbox.available_at <= func.clock_timestamp(),
    ).order_by(outbox.available_at, outbox.id).limit(limit).with_for_update(skip_locked=True))).all()

    now = datetime.now(timezone.utc)
    for event in events:
        payload = event.payload_json
        student = payload.get("student_id") if isinstance(payload, dict) else None
        valid = (
            event.aggregate_type == "attendance_session"
            and isinstance(student, str) and bool(student)
            and payload.get("schema_version") == 1
        )
        register = await _finalized_absence(session, school, event, student) if valid else None
        recipients = await eligible_guardian_accounts(session, school, student) if register else {}
        if recipients:
            inserted = await session.execute(insert(Notification).values([
                {
                    "id": generate_ntf_id(),
                    "school_id": school,
                    "outbox_id": event.id,
                    "event_type": ATTENDANCE_ABSENCE,
                    "recipient_type": "GUARDIAN_PROFILE",
                    "recipient_user_id": user_id,
                    "guardian_profile_id": guardian_id,
                    "student_id": student,
                    "idempotency_key": f"{event.id}:{user_id}",
                    "subject": "Attendance absence",
                    "body_text": f"Your child was marked absent on {register.attendance_date}.",
                    "status": NotificationLifecycleStatus.DELIVERED.value,
                    "finalized_at": now,
                }
                for user_id, guardian_id in recipients.items()
            ]).on_conflict_do_nothing(index_elements=["school_id", "idempotency_key"]).returning(Notification.id))
            if push_enabled:
                await enqueue_push_simulations(session, school, inserted.scalars().all())
            event.status = OutboxStatus.PROCESSED.value
        else:
            event.status = OutboxStatus.CANCELLED.value
            event.last_error_code = "NO_ELIGIBLE_GUARDIAN" if register else "ABSENCE_NO_LONGER_VALID"
        event.processed_at = now
    return len(events)
