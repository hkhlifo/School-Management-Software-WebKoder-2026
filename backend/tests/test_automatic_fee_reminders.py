"""Disposable PostgreSQL tests for monthly automatic fee reminder checkpoints."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
import os

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.engine import make_url

from app.core.tenant_context import bind_tenant_context, reset_tenant_context
from app.models.fee_ledger import FeeReminderLog, StudentFeeLedger
from app.models.notifications import NotificationOutbox, SchoolNotificationSetting
from app.services.fee_ledger_service import FeeLedgerService
from app.services.notification_service import fee_reminder_window
from app.workers.fee_reminders import FEE_REMINDER_SCAN, process_monthly_fee_reminder_page
from app.workers.notification_tasks import run_tick
from app.workers.settings import load_settings
from test_fee_reminder_reliability import seed_ledgers
from test_verification_reminders_and_eligibility import _bind_gucs, _seed_school_bundle, rem_pg_env


@pytest.mark.skipif(not os.getenv("TEST_POSTGRES_ADMIN_URL"), reason="Requires disposable PostgreSQL")
@pytest.mark.asyncio(loop_scope="module")
async def test_monthly_pages_resume_after_rollback_and_never_repeat_completed_cycle(rem_pg_env, monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "testing")
    monkeypatch.setenv("DATABASE_PRINCIPAL_ROUTING", "0")
    school = "sch-06b-at"
    bundle = await _seed_school_bundle(rem_pg_env["mig_pg_url"], school_code=school, school_name="Synthetic fees")
    tenant = bundle["tenant_uuid"]
    sessions = rem_pg_env["session_factory"]
    worker = load_settings({
        "ENVIRONMENT": "testing",
        "NOTIFICATION_SCHEDULER_ENABLED": "1",
        "NOTIFICATION_SIMULATION_DATABASE": make_url(rem_pg_env["run_pg_url"]).database,
        "DATABASE_URL": rem_pg_env["run_pg_url"],
        "NOTIFICATION_BROKER_URL": "redis://127.0.0.1:6379/9",
        "NOTIFICATION_SIMULATION_SCHOOLS": json.dumps({str(tenant): school}),
        "NOTIFICATION_FEE_REMINDERS_ENABLED": "1",
        "NOTIFICATION_WORKER_BATCH_SIZE": "1",
    })

    async def tick(settings=worker):
        return await run_tick(settings, "fee_reminders", str(tenant), school, "fixture")

    assert await tick(replace(worker, fee_reminder_day=None)) == {"disabled": 1}
    assert await tick() == {"disabled": 1}  # School SMS switch starts off.

    context = bind_tenant_context(tenant, school)
    try:
        async with sessions.begin() as session:
            await _bind_gucs(session)
            window = await seed_ledgers(session, bundle, 4)
            cutoff = window.local_date.replace(day=1)
            await session.execute(update(StudentFeeLedger).where(
                StudentFeeLedger.id != school + "-ledger-0004",
            ).values(due_date=cutoff - timedelta(days=1)))
            await session.execute(update(StudentFeeLedger).where(
                StudentFeeLedger.id == school + "-ledger-0004",
            ).values(due_date=cutoff))
            settings = await session.scalar(select(SchoolNotificationSetting))
            settings.sms_enabled = True
            preceding_month = (cutoff - timedelta(days=1)).strftime("%Y-%m")
            session.add(NotificationOutbox(
                school_id=school,
                event_type=FEE_REMINDER_SCAN,
                aggregate_type="fee_reminder_month",
                aggregate_id=preceding_month,
                idempotency_key=f"fee-reminder-scan:{preceding_month}",
                payload_json={},
            ))
            first_day_utc = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
            assert await process_monthly_fee_reminder_page(
                session, school, day=15, limit=1, now=first_day_utc,
            ) == {"not_due": 1}

        assert await tick() == {"evaluated": 1, "simulated": 1, "skipped": 0, "completed": 0}

        scan = FeeLedgerService.scan_overdue_reminder_page

        async def interrupted_page(*args, **kwargs):
            await scan(*args, **kwargs)
            raise RuntimeError("Interrupted page fixture")

        with monkeypatch.context() as patch:
            patch.setattr(FeeLedgerService, "scan_overdue_reminder_page", staticmethod(interrupted_page))
            with pytest.raises(RuntimeError, match="Interrupted page"):
                await tick()

        async with sessions.begin() as session:
            await _bind_gucs(session)
            cycle = await session.scalar(select(NotificationOutbox).where(
                NotificationOutbox.aggregate_id == cutoff.strftime("%Y-%m"),
            ))
            assert cycle.payload_json["after_ledger_id"] == school + "-ledger-0001"
            assert await session.scalar(select(func.count()).select_from(FeeReminderLog)) == 1

            # Staff requested the second reminder while the batch was interrupted.
            result = await FeeLedgerService.send_single_reminder(session, school, school + "-ledger-0002")
            assert result.delivery_status == "SIMULATED"

        assert await tick() == {"evaluated": 1, "simulated": 0, "skipped": 1, "completed": 0}
        assert await tick() == {"evaluated": 1, "simulated": 1, "skipped": 0, "completed": 1}
        assert await tick() == {"already_completed": 1}
        async with sessions.begin() as session:
            await _bind_gucs(session)
            events = (await session.scalars(
                select(NotificationOutbox).order_by(NotificationOutbox.aggregate_id)
            )).all()
            assert [event.status for event in events] == ["CANCELLED", "PROCESSED"]
            assert await session.scalar(select(func.count()).select_from(FeeReminderLog)) == 3
    finally:
        reset_tenant_context(context)
