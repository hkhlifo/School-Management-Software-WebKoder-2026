"""Live PostgreSQL regressions for manual fee reminder reliability."""

import asyncio
import os
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from sqlalchemy import select, text, update

from app.api.v1 import fee_ledgers
from app.core.tenant_context import bind_tenant_context, reset_tenant_context
from app.db.session import get_db_session
from app.models.fee_ledger import FeeReminderLog, StudentFeeLedger
from app.models.student_lifecycle import StudentProfile
from app.schemas.fee_ledger import CronRunResponse, FeeReminderLogResponse
from app.services.fee_ledger_service import FeeLedgerService
from app.services.notification_service import fee_reminder_window
from test_verification_reminders_and_eligibility import (
    _add_student_and_guardian, _bind_gucs, _seed_school_bundle, rem_pg_env,
)

pytestmark = [
    pytest.mark.skipif(not os.getenv("TEST_POSTGRES_ADMIN_URL"), reason="Requires disposable PostgreSQL"),
    pytest.mark.asyncio(loop_scope="module"),
]


async def seed_ledgers(session, bundle, size, *, missing_first=False):
    school = bundle["school_code"]
    values = {"school": school, "year": bundle["ay_id"], "size": size, "missing_first": missing_first}
    await session.execute(text("""
        INSERT INTO users (id, school_id, user_type, name, email, password_hash, is_active,
                           must_change_password, account_status, credential_version, created_at, updated_at)
        SELECT :school || '-user-' || n, :school, 'student', 'Synthetic student',
               :school || '-' || n || '@example.test', 'unused', true, false, 'ACTIVE', 1, now(), now()
        FROM generate_series(1, :size) AS n
    """), values)
    await session.execute(text("""
        INSERT INTO student_profiles (id, school_id, user_id, admission_number, full_name,
                                      lifecycle_status, is_graduated, row_version, primary_contact_number,
                                      student_mobile, created_at, updated_at)
        SELECT :school || '-student-' || n, :school, :school || '-user-' || n, 'S-' || n,
               'Synthetic student', 'ACTIVE', false, 1,
               CASE WHEN :missing_first AND n = 1 THEN 'N/A' ELSE '+91 90000 00123' END,
               '+919000001111', now(), now()
        FROM generate_series(1, :size) AS n
    """), values)
    window = await fee_reminder_window(session, school)
    await session.execute(text("""
        INSERT INTO student_fee_ledgers (id, tenant_id, student_id, academic_year_id, total_amount,
                                         paid_amount, status, due_date, created_at, updated_at)
        SELECT :school || '-ledger-' || lpad(CAST(n AS text), 4, '0'), :school,
               :school || '-student-' || n, :year, 500, 100, 'PARTIAL', :due, now(), now()
        FROM generate_series(1, :size) AS n
    """), {**values, "due": window.local_date - timedelta(days=1)})
    return window


async def test_batch_scans_beyond_first_page_and_skips_missing_phone(rem_pg_env):
    sessions = rem_pg_env["session_factory"]
    school = "sch-06a-pagination"
    bundle = await _seed_school_bundle(rem_pg_env["mig_pg_url"], school_code=school, school_name="Synthetic fees")
    other = await _seed_school_bundle(rem_pg_env["mig_pg_url"], school_code="sch-06a-other", school_name="Other school")

    other_scope = bind_tenant_context(other["tenant_uuid"], other["school_code"])
    try:
        async with sessions.begin() as session:
            await _bind_gucs(session)
            await seed_ledgers(session, other, 1)
    finally:
        reset_tenant_context(other_scope)

    scope = bind_tenant_context(bundle["tenant_uuid"], school)
    try:
        async with sessions.begin() as session:
            await _bind_gucs(session)
            window = await seed_ledgers(session, bundle, 104, missing_first=True)
            await session.execute(update(StudentFeeLedger).where(
                StudentFeeLedger.id == school + "-ledger-0103"
            ).values(due_date=window.local_date + timedelta(days=1)))
            await session.execute(update(StudentFeeLedger).where(
                StudentFeeLedger.id == school + "-ledger-0104"
            ).values(paid_amount=500, status="PAID"))

        async with sessions.begin() as session:
            await _bind_gucs(session)
            result = await FeeLedgerService.run_reminder_cron(session, school, bundle["ay_id"], bundle["admin_user_id"])
            assert result.total_defaulters_found == 102
            assert result.messages_dispatched == 101
            assert result.skipped == {
                "already_reminded": 0, "missing_contact": 1, "missing_record": 0, "no_longer_due": 0,
            }
            assert result.reminders[-1].ledger_id == school + "-ledger-0102"
            assert all(log.recipient_phone == "+919000000123" for log in result.reminders)
            assert all(log.notified_balance == Decimal("400.00") for log in result.reminders)
            assert all(log.delivery_status == "SIMULATED" for log in result.reminders)

        async with sessions.begin() as session:
            await _bind_gucs(session)
            again = await FeeLedgerService.run_reminder_cron(session, school)
            assert again.messages_dispatched == 0
            assert again.skipped["already_reminded"] == 101
            assert again.skipped["missing_contact"] == 1
    finally:
        reset_tenant_context(scope)

    other_scope = bind_tenant_context(other["tenant_uuid"], other["school_code"])
    try:
        async with sessions.begin() as session:
            await _bind_gucs(session)
            assert (await session.scalars(select(FeeReminderLog))).all() == []
    finally:
        reset_tenant_context(other_scope)


async def test_paid_ledger_and_revoked_guardian_are_rejected(rem_pg_env):
    school = "sch-06a-ineligible"
    sessions = rem_pg_env["session_factory"]
    bundle = await _seed_school_bundle(
        rem_pg_env["mig_pg_url"], school_code=school, school_name="Synthetic fees",
    )
    student = await _add_student_and_guardian(
        rem_pg_env["mig_pg_url"], bundle, adm_no="06A-R", guardian_email="revoked@example.test",
        relationship_active=False,
    )
    scope = bind_tenant_context(bundle["tenant_uuid"], school)
    try:
        async with sessions.begin() as session:
            await _bind_gucs(session)
            window = await seed_ledgers(session, bundle, 1)
            paid_id = school + "-ledger-0001"
            await session.execute(update(StudentFeeLedger).where(StudentFeeLedger.id == paid_id)
                                  .values(paid_amount=500, status="PAID"))
            await session.execute(update(StudentProfile).where(StudentProfile.id == student["student_id"])
                                  .values(primary_contact_number="+919000000123"))
            session.add(StudentFeeLedger(
                id="06a-revoked-ledger", tenant_id=school, student_id=student["student_id"],
                academic_year_id=bundle["ay_id"], total_amount=Decimal("500.00"),
                paid_amount=Decimal("0.00"), due_date=window.local_date - timedelta(days=1),
            ))

        async with sessions.begin() as session:
            await _bind_gucs(session)
            for ledger_id, expected in ((paid_id, 409), ("06a-revoked-ledger", 400)):
                with pytest.raises(HTTPException) as rejected:
                    await FeeLedgerService.send_single_reminder(session, school, ledger_id)
                assert rejected.value.status_code == expected
            result = await FeeLedgerService.run_reminder_cron(session, school)
            assert result.messages_dispatched == 0
            assert result.skipped["missing_contact"] == 1
            assert (await session.scalars(select(FeeReminderLog))).all() == []
    finally:
        reset_tenant_context(scope)

async def test_single_and_batch_share_daily_idempotency_and_latest_balance(rem_pg_env):
    sessions = rem_pg_env["session_factory"]
    school = "sch-06a-replay"
    bundle = await _seed_school_bundle(rem_pg_env["mig_pg_url"], school_code=school, school_name="Synthetic fees")
    scope = bind_tenant_context(bundle["tenant_uuid"], school)
    try:
        ledger_id = school + "-ledger-0001"
        async with sessions.begin() as session:
            await _bind_gucs(session)
            boundary = await fee_reminder_window(
                session, school, at=datetime(2026, 12, 8, 18, 30, tzinfo=timezone.utc),
            )
            assert boundary.local_date == date(2026, 12, 9)
            window = await seed_ledgers(session, bundle, 2)
            await session.execute(update(StudentFeeLedger).where(
                StudentFeeLedger.id == ledger_id,
            ).values(paid_amount=375))
            await session.execute(update(StudentFeeLedger).where(
                StudentFeeLedger.id == school + "-ledger-0002",
            ).values(due_date=window.local_date + timedelta(days=1)))

        async def db():
            async with sessions.begin() as session:
                await _bind_gucs(session)
                yield session

        app = FastAPI()
        app.include_router(fee_ledgers.router)
        app.dependency_overrides.update({
            fee_ledgers.router.dependencies[0].dependency: lambda: {"role": "admin"},
            fee_ledgers.require_tenant_id: lambda: school,
            get_db_session: db,
        })

        async def post(path):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as api:
                response = await api.post(path)
                assert response.status_code == 200, response.text
                return response.json()

        async def single():
            data = await post(f"/fee-ledgers/{ledger_id}/send-reminder")
            return FeeReminderLogResponse.model_validate(data)

        async def batch():
            return CronRunResponse.model_validate(await post("/fee-reminders/run-cron"))

        single_result, batch_result = await asyncio.gather(single(), batch())
        assert int(not single_result.already_reminded) + batch_result.messages_dispatched == 1
        assert single_result.notified_balance == Decimal("125.00")
        assert (await single()).id == single_result.id
        assert (await single()).already_reminded

        async with sessions.begin() as session:
            await _bind_gucs(session)
            log = (await session.scalars(select(FeeReminderLog))).one()
            log.sent_at = window.start - timedelta(seconds=1)
            log.delivery_status = "SENT"
            await session.execute(update(StudentFeeLedger).where(
                StudentFeeLedger.id == ledger_id,
            ).values(paid_amount=400))
            upcoming = await FeeLedgerService.send_single_reminder(session, school, school + "-ledger-0002")
            assert not upcoming.already_reminded

        next_day_record = await single()
        assert next_day_record.id != single_result.id
        assert next_day_record.notified_balance == Decimal("100.00")
    finally:
        reset_tenant_context(scope)
