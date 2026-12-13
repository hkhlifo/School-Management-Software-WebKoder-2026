"""Notification scheduler configuration and disposable integration coverage."""

import asyncio
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
import os
import subprocess
import sys
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import make_url

from app.core.tenant_context import bind_tenant_context, reset_tenant_context
from app.models.email_verification import (
    EmailVerificationBulkJob,
    EmailVerificationBulkJobItem,
    EmailVerificationInvitation,
    EmailVerificationReminder,
)
from app.models.fee_ledger import FeeReminderLog, StudentFeeLedger
from app.models.notifications import NotificationDelivery, SchoolNotificationSetting, SchoolSenderIdentity
from app.services.notification_service import fee_reminder_window
from app.workers.notifications import TASK_PREFIX, create_app
from app.workers.notification_tasks import run_tick
from app.workers.settings import QUEUE, load_settings
from test_fee_reminder_reliability import seed_ledgers
from test_verification_reminders_and_eligibility import _add_student_and_guardian, _bind_gucs, _seed_school_bundle, rem_pg_env


def _env(tenant_id, school="synthetic-a"):
    return {
        "ENVIRONMENT": "testing",
        "NOTIFICATION_SCHEDULER_ENABLED": "1",
        "NOTIFICATION_SIMULATION_DATABASE": "school_test",
        "DATABASE_URL": "postgresql://worker@localhost/school_test",
        "NOTIFICATION_BROKER_URL": "redis://localhost:6379/9",
        "NOTIFICATION_SIMULATION_SCHOOLS": json.dumps({str(tenant_id): school}),
    }


def test_scheduler_defaults_to_disabled():
    app = create_app(load_settings({}))
    assert app.conf.beat_schedule == {}
    with pytest.raises(RuntimeError, match="disabled"):
        app.tasks[f"{TASK_PREFIX}.outbox"](str(uuid4()), "synthetic-a")


@pytest.mark.parametrize("override", [
    {"ENVIRONMENT": "production"},
    {"NOTIFICATION_SIMULATION_DATABASE": "wrong"},
    {"NOTIFICATION_SIMULATION_SCHOOLS": "{}"},
    {"NOTIFICATION_SIMULATION_SCHOOLS": "[]"},
    {"NOTIFICATION_BROKER_URL": "redis://localhost:6379/0"},
    {"REDIS_URL": "redis://localhost:6379/9"},
    {"NOTIFICATION_WORKER_BATCH_SIZE": "101"},
    {"NOTIFICATION_BULK_JOBS_PER_TICK": "-1"},
    {"NOTIFICATION_OUTBOX_INTERVAL_SECONDS": "zero"},
    {"NOTIFICATION_FEE_REMINDERS_ENABLED": "1", "NOTIFICATION_FEE_REMINDER_DAY": "29"},
])
def test_scheduler_refuses_unsafe_or_invalid_configuration(override):
    with pytest.raises(ValueError):
        load_settings({**_env(uuid4()), **override})


def test_schedule_routes_only_registered_school_ids():
    tenant = uuid4()
    settings = load_settings({**_env(tenant), "NOTIFICATION_OUTBOX_INTERVAL_SECONDS": "90"})
    app = create_app(settings)
    assert app.conf.task_default_queue == QUEUE
    assert app.conf.accept_content == ["json"]
    assert app.conf.task_ignore_result
    assert {entry["task"] for entry in app.conf.beat_schedule.values()} == {
        f"{TASK_PREFIX}.{task}" for task in ("outbox", "reminders", "bulk")
    }
    assert {entry["args"] for entry in app.conf.beat_schedule.values()} == {(str(tenant), "synthetic-a")}
    assert app.conf.beat_schedule[f"outbox-{tenant}"]["schedule"] == 90
    assert settings.school_for(str(tenant), "synthetic-a") == tenant
    with pytest.raises(ValueError, match="outside"):
        app.tasks[f"{TASK_PREFIX}.reminders"](str(tenant), "another-school")


def test_fee_reminder_schedule_requires_separate_opt_in():
    tenant = uuid4()
    settings = load_settings({
        **_env(tenant), "NOTIFICATION_FEE_REMINDERS_ENABLED": "1",
        "NOTIFICATION_FEE_REMINDER_DAY": "15", "NOTIFICATION_FEE_REMINDERS_INTERVAL_SECONDS": "90",
    })
    app = create_app(settings)
    entry = app.conf.beat_schedule[f"fee_reminders-{tenant}"]
    assert settings.fee_reminder_day == 15
    assert entry["task"] == f"{TASK_PREFIX}.fee_reminders"
    assert entry["args"] == (str(tenant), "synthetic-a")
    assert entry["schedule"] == 90


@contextmanager
def _celery_process(environment, log, *args):
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(
            [sys.executable, "-m", "celery", "-A", "app.workers.notifications", *args],
            stdout=output, stderr=subprocess.STDOUT, env=environment,
        )
        try:
            yield process
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)


@pytest.mark.skipif(
    not os.getenv("NOTIFICATION_04B_TEST_BROKER_URL") or not os.getenv("TEST_POSTGRES_ADMIN_URL"),
    reason="Requires disposable PostgreSQL and a dedicated Redis broker",
)
@pytest.mark.asyncio(loop_scope="module")
async def test_beat_and_workers_drain_reminder_pages_and_resume_bulk(rem_pg_env, tmp_path):
    sessions = rem_pg_env["session_factory"]
    now = datetime.now(timezone.utc)
    bundles = [
        await _seed_school_bundle(rem_pg_env["mig_pg_url"], school_code=f"sch-04b-{name}",
                                  school_name=f"04B synthetic {name}")
        for name in ("a", "b")
    ]
    for bundle in bundles:
        school = bundle["school_code"]
        emails = [f"fixture-{school}-{index}@example.test" for index in range(4)]
        guardians = [
            await _add_student_and_guardian(
                rem_pg_env["mig_pg_url"], bundle, adm_no=f"04B-{index}", guardian_email=email,
            )
            for index, email in enumerate(emails)
        ]
        context = bind_tenant_context(bundle["tenant_uuid"], school)
        try:
            async with sessions.begin() as session:
                await _bind_gucs(session)
                setting = await session.scalar(select(SchoolNotificationSetting))
                setting.sms_enabled = school == "sch-04b-a"
                setting.metadata_json = {"email_verification": {
                    "auto_external_dispatch_enabled": True, "bulk_verification_enabled": True,
                }}
                session.add(SchoolSenderIdentity(
                    school_id=school, channel="EMAIL", display_name="Synthetic school",
                    from_email=f"{school}@example.test", verification_status="VERIFIED", verified_at=now,
                ))
                await seed_ledgers(session, bundle, 2)
                window = await fee_reminder_window(session, school)
                for ledger in (await session.scalars(select(StudentFeeLedger))).all():
                    ledger.due_date = window.local_date.replace(day=1) - timedelta(days=1)
                for index, guardian in enumerate(guardians[:3]):
                    session.add(EmailVerificationInvitation(
                        school_id=school, guardian_profile_id=guardian["guardian_profile_id"],
                        normalized_email=emails[index], source="BULK_ADMIN",
                        idempotency_key=f"04b-invite-{index}", status="SENT",
                        delivery_outcome="ACCEPTED_BY_PROVIDER",
                        dispatched_at=now - timedelta(days=4), provider_accepted_at=now - timedelta(days=4),
                    ))
                job = EmailVerificationBulkJob(
                    school_id=school, idempotency_key="04b-recovery", status="PROCESSING",
                    total_guardians=1, eligible_count=1,
                )
                session.add(job)
                await session.flush()
                session.add(EmailVerificationBulkJobItem(
                    school_id=school, bulk_job_id=job.id, normalized_email=emails[-1],
                    guardian_profile_id=guardians[-1]["guardian_profile_id"], status="PROCESSING",
                ))
        finally:
            reset_tenant_context(context)

    environment = {
        **os.environ,
        **_env(bundles[0]["tenant_uuid"]),
        "DATABASE_URL": rem_pg_env["run_pg_url"],
        "NOTIFICATION_SIMULATION_DATABASE": make_url(rem_pg_env["run_pg_url"]).database,
        "NOTIFICATION_BROKER_URL": os.environ["NOTIFICATION_04B_TEST_BROKER_URL"],
        "NOTIFICATION_SIMULATION_SCHOOLS": json.dumps({
            str(bundle["tenant_uuid"]): bundle["school_code"] for bundle in bundles
        }),
        "NOTIFICATION_WORKER_BATCH_SIZE": "1",
        "NOTIFICATION_OUTBOX_INTERVAL_SECONDS": "1",
        "NOTIFICATION_REMINDERS_INTERVAL_SECONDS": "1",
        "NOTIFICATION_BULK_INTERVAL_SECONDS": "1",
        "NOTIFICATION_FEE_REMINDERS_ENABLED": "1",
        "NOTIFICATION_FEE_REMINDERS_INTERVAL_SECONDS": "1",
        "DATABASE_PRINCIPAL_ROUTING": "0",
    }
    settings = load_settings(environment)
    tenant = str(bundles[0]["tenant_uuid"])
    school = bundles[0]["school_code"]
    with pytest.raises(RuntimeError, match="disposable simulation database"):
        await run_tick(replace(settings, database="different_database"), "bulk", tenant, school, "scope-test")
    swapped = replace(settings, schools={bundles[0]["tenant_uuid"]: bundles[1]["school_code"]})
    with pytest.raises(ValueError, match="matching active simulation school"):
        await run_tick(swapped, "reminders", tenant, bundles[1]["school_code"], "scope-test")

    logs = [tmp_path / f"{name}.log" for name in ("worker-a", "worker-b", "beat")]
    with (
        _celery_process(environment, logs[0], "worker", "--pool=solo", "--hostname=04b-a@%h", "--loglevel=INFO") as first,
        _celery_process(environment, logs[1], "worker", "--pool=solo", "--hostname=04b-b@%h", "--loglevel=INFO") as second,
        _celery_process(environment, logs[2], "beat", "--schedule", str(tmp_path / "beat.db"), "--loglevel=INFO") as beat,
    ):
        for _ in range(40):
            assert all(process.poll() is None for process in (first, second, beat))
            counts = []
            for bundle in bundles:
                school = bundle["school_code"]
                context = bind_tenant_context(bundle["tenant_uuid"], school)
                try:
                    async with sessions.begin() as session:
                        await _bind_gucs(session)
                        reminders = await session.scalar(
                            select(func.count()).select_from(EmailVerificationReminder).where(
                                EmailVerificationReminder.school_id == school,
                            )
                        )
                        delivered = await session.scalar(
                            select(func.count()).select_from(NotificationDelivery).where(
                                NotificationDelivery.school_id == school,
                                NotificationDelivery.provenance == "SIMULATED",
                            )
                        )
                        item = await session.scalar(select(EmailVerificationBulkJobItem.status))
                        fee_reminders = await session.scalar(select(func.count()).select_from(FeeReminderLog))
                        counts.append((reminders, delivered, item, fee_reminders))
                finally:
                    reset_tenant_context(context)
            if counts == [(3, 4, "INVITED", 2), (3, 4, "INVITED", 0)]:
                break
            await asyncio.sleep(1)
        else:
            excerpts = "\n".join(path.read_text(encoding="utf-8", errors="replace")[-3000:] for path in logs)
            pytest.fail(f"04B batch state: {counts}\n{excerpts}")
