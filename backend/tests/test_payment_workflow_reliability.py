"""Disposable PostgreSQL checks for payment posting and capture idempotency."""

import asyncio
from decimal import Decimal
import hashlib
import hmac
import os

from fastapi import FastAPI
import httpx
import pytest
from sqlalchemy import select

from app.api.v1 import fee_ledgers
from app.api.v1.student import fees as student_fees
from app.api.v1.student.deps import require_student
from app.core.tenant_context import bind_tenant_context, reset_tenant_context
from app.db.session import get_db_session
from app.models.fee_ledger import FeePayment, StudentFeeLedger
from app.models.notifications import NotificationOutbox
from app.schemas.cashier_pos import PosCollectRequest
from app.services.pos_service import PosCashService
from test_fee_reminder_reliability import seed_ledgers
from test_verification_reminders_and_eligibility import _bind_gucs, _seed_school_bundle, rem_pg_env


@pytest.mark.skipif(not os.getenv("TEST_POSTGRES_ADMIN_URL"), reason="Requires disposable PostgreSQL")
@pytest.mark.asyncio(loop_scope="module")
async def test_payment_routes_keep_exact_balance_and_reject_repeated_capture(rem_pg_env, monkeypatch):
    secret = "synthetic-only-dummy-gateway-key-for-tests"
    monkeypatch.setenv("PAYMENT_GATEWAY_SECRET", secret)
    school = "sch-07a"
    bundle = await _seed_school_bundle(rem_pg_env["mig_pg_url"], school_code=school, school_name="Payment fixtures")
    sessions = rem_pg_env["session_factory"]
    student = school + "-student-1"
    ledger = school + "-ledger-0001"
    context = bind_tenant_context(bundle["tenant_uuid"], school)
    try:
        async with sessions.begin() as session:
            await _bind_gucs(session)
            await seed_ledgers(session, bundle, 1)

        async def db():
            async with sessions.begin() as session:
                await _bind_gucs(session)
                yield session

        app = FastAPI()
        app.include_router(student_fees.router, prefix="/student")
        app.include_router(fee_ledgers.router)
        app.dependency_overrides.update({
            get_db_session: db,
            require_student: lambda: {"user_id": school + "-user-1", "school_id": school},
            fee_ledgers.require_tenant_id: lambda: school,
            fee_ledgers.router.dependencies[0].dependency: lambda: {"role": "admin"},
        })
        path = f"/student/fees/installments/{ledger}/pay"
        proof = {
            "gateway_order_id": "fixture-order",
            "gateway_payment_id": "fixture-capture",
            "gateway_signature": hmac.new(
                secret.encode(), f"fixture-order|fixture-capture|50.10|{school}|{student}|{ledger}".encode(),
                hashlib.sha256,
            ).hexdigest(),
        }
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as api:
            assert (await api.post(path, json={"amount": "0.001", **proof})).status_code == 422
            assert (await api.post(path, json={"amount": "50.10"})).status_code == 400
            assert (await api.post(path, json={"amount": "50.11", **proof})).status_code == 400
            results = await asyncio.gather(*[api.post(path, json={"amount": "50.10", **proof}) for _ in range(2)])
            assert sorted(result.status_code for result in results) == [200, 409]
            successful = next(result.json() for result in results if result.status_code == 200)
            assert Decimal(str(successful["balance_amount"])) == Decimal("349.90")
            assert successful["receipt_number"]

            admin = await api.post(f"/fee-ledgers/{ledger}/payments", json={"amount": "19.90", "payment_mode": "CASH"})
            assert admin.status_code == 200, admin.text
            assert Decimal(str(admin.json()["ledger"]["balance_amount"])) == Decimal("330.00")

        async with sessions.begin() as session:
            await _bind_gucs(session)
            pos = await PosCashService.collect_fee_cash(
                session, school, bundle["admin_user_id"], "Synthetic cashier",
                PosCollectRequest(
                    student_id=student, ledger_id=ledger, amount=Decimal("30.00"),
                    amount_tendered=Decimal("50.00"), denominations={"50": 1},
                ),
            )
            assert pos["remaining_balance"] == 300.0 and pos["change_returned"] == 20.0

        async with sessions.begin() as session:
            await _bind_gucs(session)
            payments = (await session.scalars(select(FeePayment).order_by(FeePayment.amount))).all()
            assert [entry.amount for entry in payments] == [Decimal("19.90"), Decimal("30.00"), Decimal("50.10")]
            assert len({entry.receipt_number for entry in payments}) == 3
            events = (await session.scalars(select(NotificationOutbox))).all()
            assert {event.aggregate_id for event in events} == {payment.id for payment in payments}
            assert all(event.event_type == "PAYMENT_CONFIRMATION" for event in events)
            assert (await session.get(StudentFeeLedger, ledger)).paid_amount == Decimal("200.00")
    finally:
        reset_tenant_context(context)


@pytest.mark.skipif(not os.getenv("TEST_POSTGRES_ADMIN_URL"), reason="Requires disposable PostgreSQL")
@pytest.mark.asyncio(loop_scope="module")
async def test_parent_batch_commits_all_receipts_or_none(rem_pg_env, monkeypatch):
    from app.api.v1.parent import fees as parent_fees
    from app.api.v1.parent.deps import require_parent
    from app.models.student_lifecycle import GuardianProfile, GuardianRelationship
    from app.models.user import User

    secret = "synthetic-only-dummy-gateway-key-for-tests"
    monkeypatch.setenv("PAYMENT_GATEWAY_SECRET", secret)
    school = "sch-07a-batch"
    bundle = await _seed_school_bundle(rem_pg_env["mig_pg_url"], school_code=school, school_name="Family fixtures")
    sessions = rem_pg_env["session_factory"]
    ledgers = [school + f"-ledger-000{i}" for i in (1, 2)]
    students = [school + f"-student-{i}" for i in (1, 2)]
    actor = "fixture-batch-parent"
    context = bind_tenant_context(bundle["tenant_uuid"], school)
    try:
        async with sessions.begin() as session:
            await _bind_gucs(session)
            await seed_ledgers(session, bundle, 2)
            session.add(User(
                id=actor, school_id=school, user_type="parent", name="Synthetic parent",
                email="07a-family@example.test", password_hash="unused",
            ))
            await session.flush()
            guardian = GuardianProfile(school_id=school, user_id=actor, display_name="Synthetic parent")
            session.add(guardian)
            await session.flush()
            for student in students:
                session.add(GuardianRelationship(
                    school_id=school, student_id=student, guardian_profile_id=guardian.id,
                    verification_status="OTP_VERIFIED", is_financial_payer=True,
                ))

        async def db():
            async with sessions.begin() as session:
                await _bind_gucs(session)
                yield session

        app = FastAPI()
        app.include_router(parent_fees.router, prefix="/parent")
        app.dependency_overrides.update({
            get_db_session: db,
            require_parent: lambda: {"user_id": actor, "school_id": school, "role": "parent"},
        })
        signature = hmac.new(
            secret.encode(),
            f"family-order|family-ref|800.00|{school}|{students[0]}|batch:{':'.join(ledgers)}".encode(),
            hashlib.sha256,
        ).hexdigest()
        payload = {
            "installment_ids": list(reversed(ledgers)),
            "gateway_order_id": "family-order",
            "gateway_payment_id": "family-ref",
            "gateway_signature": signature,
        }
        post = parent_fees.post_locked_payment

        async def fail_second(session, ledger, **kwargs):
            if ledger.id == ledgers[1]:
                from fastapi import HTTPException
                raise HTTPException(503, "Interrupted batch fixture")
            return await post(session, ledger, **kwargs)

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as api:
            with monkeypatch.context() as patch:
                patch.setattr(parent_fees, "post_locked_payment", fail_second)
                assert (await api.post("/parent/fees/pay-batch", json=payload)).status_code == 503
            async with sessions.begin() as session:
                await _bind_gucs(session)
                assert not (await session.scalars(select(FeePayment))).all()
                assert not (await session.scalars(select(NotificationOutbox))).all()
                assert (await session.scalars(select(StudentFeeLedger.paid_amount))).all() == [Decimal("100")] * 2

            settled = await api.post("/parent/fees/pay-batch", json=payload)
            assert settled.status_code == 200, settled.text
            assert settled.json()["total_amount_paid"] == 800.0
            assert len(settled.json()["receipts"]) == 2
            async with sessions.begin() as session:
                await _bind_gucs(session)
                events = (await session.scalars(select(NotificationOutbox))).all()
                assert {event.aggregate_id for event in events} == {
                    receipt["receipt_id"] for receipt in settled.json()["receipts"]
                }
    finally:
        reset_tenant_context(context)
