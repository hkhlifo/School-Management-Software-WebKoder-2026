"""Exercise payment confirmation delivery through the worker and parent routes."""

import asyncio
import json
import os
from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi import FastAPI, Request
import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.engine import make_url

from app.api.v1.parent import fees
from app.api.v1.parent.deps import require_parent
from app.core.tenant_context import bind_tenant_context, reset_tenant_context
from app.db.session import get_db_session
from app.models.fee_ledger import StudentFeeLedger
from app.models.notifications import Notification, NotificationOutbox
from app.models.student_lifecycle import GuardianPermission
from app.services.fee_payment_posting import post_locked_payment
from app.services.payment_confirmation_notifications import PAYMENT_CONFIRMATION
from app.workers.notification_tasks import run_tick
from app.workers.settings import load_settings
from test_verification_reminders_and_eligibility import _add_student_and_guardian, _bind_gucs, _seed_school_bundle, rem_pg_env


@pytest.mark.skipif(not os.getenv("TEST_POSTGRES_ADMIN_URL"), reason="Requires disposable PostgreSQL")
@pytest.mark.asyncio(loop_scope="module")
async def test_confirmations_are_idempotent_and_require_current_guardian_access(rem_pg_env, monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "testing")
    monkeypatch.setenv("DATABASE_PRINCIPAL_ROUTING", "0")
    school = "sch-07b"
    bundle = await _seed_school_bundle(rem_pg_env["mig_pg_url"], school_code=school, school_name="Synthetic payment school")
    eligible, restricted = [
        await _add_student_and_guardian(
            rem_pg_env["mig_pg_url"], bundle, adm_no=f"07B-{index}",
            guardian_email=f"parent-07b-{index}@example.test", with_user_account=True,
        )
        for index in (1, 2)
    ]
    tenant = bundle["tenant_uuid"]
    sessions = rem_pg_env["session_factory"]
    context = bind_tenant_context(tenant, school)
    try:
        async with sessions.begin() as session:
            await _bind_gucs(session)
            session.add(GuardianPermission(
                school_id=school, guardian_relationship_id=eligible["relationship_id"],
                permission_code="VIEW_FEES", granted_at=datetime.now(timezone.utc),
            ))
            payment_ids = []
            for index, ward in enumerate((eligible, restricted)):
                ledger = StudentFeeLedger(
                    id=f"fixture-07b-fee-{index}", tenant_id=school, student_id=ward["student_id"],
                    academic_year_id=bundle["ay_id"], total_amount=Decimal("400.00"),
                    paid_amount=Decimal("0.00"), due_date=date.today(),
                )
                session.add(ledger)
                await session.flush()
                locked = await session.scalar(select(StudentFeeLedger).where(
                    StudentFeeLedger.id == ledger.id,
                ).with_for_update())
                payment = await post_locked_payment(
                    session, locked, amount=Decimal("50.25"), payment_mode="CASH",
                    transaction_ref=None, actor_user_id=bundle["admin_user_id"], notes=None,
                )
                payment_ids.append(payment.id)
                await session.flush()
            session.add(NotificationOutbox(
                school_id=school, event_type=PAYMENT_CONFIRMATION, aggregate_type="fee_payment",
                aggregate_id="missing-payment", idempotency_key="missing-payment-fixture",
                payload_json={"schema_version": 1},
            ))

        async with sessions.begin() as session:
            await _bind_gucs(session)
            outbox = (await session.scalars(select(NotificationOutbox))).all()
            assert all(event.payload_json == {"schema_version": 1} for event in outbox)
            assert all(event.status == "PENDING" for event in outbox)
            assert not (await session.scalars(select(Notification))).all()

        worker = load_settings({
            "ENVIRONMENT": "testing",
            "NOTIFICATION_SCHEDULER_ENABLED": "1",
            "NOTIFICATION_SIMULATION_DATABASE": make_url(rem_pg_env["run_pg_url"]).database,
            "DATABASE_URL": rem_pg_env["run_pg_url"],
            "NOTIFICATION_BROKER_URL": "redis://127.0.0.1:6379/9",
            "NOTIFICATION_SIMULATION_SCHOOLS": json.dumps({str(tenant): school}),
        })

        async def tick(worker_id):
            return await run_tick(worker, "outbox", str(tenant), school, worker_id)

        results = await asyncio.gather(tick("pay-worker-1"), tick("pay-worker-2"))
        assert sum(result["payments_processed"] for result in results) == 3
        assert (await tick("pay-worker-retry"))["payments_processed"] == 0

        async with sessions.begin() as session:
            await _bind_gucs(session)
            outbox = (await session.scalars(select(NotificationOutbox))).all()
            assert {event.aggregate_id: event.status for event in outbox} == {
                payment_ids[0]: "PROCESSED", payment_ids[1]: "CANCELLED", "missing-payment": "CANCELLED",
            }
            assert (await session.scalars(select(Notification))).one().recipient_user_id == eligible["user_id"]
            await session.execute(update(NotificationOutbox).where(
                NotificationOutbox.aggregate_id == payment_ids[0],
            ).values(status="PENDING"))
        assert (await tick("pay-worker-replay"))["payments_processed"] == 1

        app = FastAPI()
        app.include_router(fees.router, prefix="/parent")

        async def db():
            async with sessions.begin() as session:
                await _bind_gucs(session)
                yield session

        def parent(request: Request):
            return {"school_id": school, "user_id": request.headers["x-fixture-parent"], "role": "parent"}

        app.dependency_overrides.update({get_db_session: db, require_parent: parent})
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as api:
            path = "/parent/fees/payment-confirmations"
            allowed = {"x-fixture-parent": eligible["user_id"]}
            blocked = {"x-fixture-parent": restricted["user_id"]}
            response = await api.get(path, headers=allowed)
            assert response.status_code == 200
            assert response.headers["cache-control"] == "private, no-store"
            [confirmation] = response.json()
            assert confirmation["receipt_id"] == payment_ids[0]
            assert "₹50.25" in confirmation["message"]
            receipt = f"/parent/fees/receipts/{confirmation['receipt_id']}"
            assert (await api.get(receipt, headers=allowed)).status_code == 200
            assert (await api.get(receipt, headers=blocked)).status_code == 403
            assert (await api.get(path, headers=blocked)).json() == []

            async with sessions.begin() as session:
                await _bind_gucs(session)
                await session.execute(update(GuardianPermission).where(
                    GuardianPermission.guardian_relationship_id == eligible["relationship_id"],
                    GuardianPermission.permission_code == "VIEW_FEES",
                ).values(revoked_at=datetime.now(timezone.utc)))
            assert (await api.get(path, headers=allowed)).json() == []
    finally:
        reset_tenant_context(context)
