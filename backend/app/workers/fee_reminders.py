"""Durable checkpoints for monthly fee reminder simulation scans."""

from datetime import date, datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notifications import NotificationOutbox, OutboxStatus, SchoolNotificationSetting
from app.models.tenant import Tenant, TenantStatus
from app.services.fee_ledger_service import FeeLedgerService
from app.services.notification_service import fee_reminder_window

FEE_REMINDER_SCAN = "FEE_REMINDER_SCAN"


async def process_monthly_fee_reminder_page(
    session: AsyncSession, school: str, *, day: int, limit: int, now: datetime | None = None,
) -> dict[str, int]:
    """Advance one monthly page inside the caller's guarded school transaction."""
    enabled = await session.scalar(
        select(SchoolNotificationSetting.id)
        .join(Tenant, Tenant.school_id == SchoolNotificationSetting.school_id)
        .where(
            SchoolNotificationSetting.school_id == school,
            SchoolNotificationSetting.fee_reminders_enabled.is_(True),
            SchoolNotificationSetting.sms_enabled.is_(True),
            Tenant.status == TenantStatus.ACTIVE.value,
        )
    )
    if not enabled:
        return {"disabled": 1}

    now = now or datetime.now(timezone.utc)
    window = await fee_reminder_window(session, school, at=now)
    cutoff = window.local_date.replace(day=day)
    if window.local_date < cutoff:
        return {"not_due": 1}

    cycle = cutoff.strftime("%Y-%m")
    key = f"fee-reminder-scan:{cycle}"
    event = await session.scalar(
        select(NotificationOutbox)
        .where(
            NotificationOutbox.school_id == school,
            NotificationOutbox.event_type == FEE_REMINDER_SCAN,
            NotificationOutbox.idempotency_key == key,
        )
        .with_for_update()
    )
    if event is None:
        await session.execute(update(NotificationOutbox).where(
            NotificationOutbox.school_id == school,
            NotificationOutbox.event_type == FEE_REMINDER_SCAN,
            NotificationOutbox.aggregate_id < cycle,
            NotificationOutbox.status == OutboxStatus.PENDING.value,
        ).values(
            status=OutboxStatus.CANCELLED.value,
            processed_at=now,
            last_error_code="FEE_SCAN_CYCLE_EXPIRED",
        ))
        event = NotificationOutbox(
            school_id=school,
            event_type=FEE_REMINDER_SCAN,
            aggregate_type="fee_reminder_month",
            aggregate_id=cycle,
            idempotency_key=key,
            payload_json={"due_before": cutoff.isoformat(), "after_ledger_id": None},
        )
        session.add(event)
    elif event.status != OutboxStatus.PENDING.value:
        return {"already_completed": 1}

    payload = event.payload_json
    page = await FeeLedgerService.scan_overdue_reminder_page(
        session, school, window, due_before=date.fromisoformat(payload["due_before"]),
        after_ledger_id=payload["after_ledger_id"], limit=limit,
    )
    event.payload_json = {**payload, "after_ledger_id": page.next_ledger_id}
    if page.next_ledger_id is None:
        event.status = OutboxStatus.PROCESSED.value
        event.processed_at = now
    return {
        "evaluated": page.evaluated,
        "simulated": len(page.reminders),
        "skipped": sum(page.skipped.values()),
        "completed": int(page.next_ledger_id is None),
    }
