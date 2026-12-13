"""04A processing tests using the existing restricted-role PostgreSQL fixture."""

import asyncio
from datetime import datetime, timedelta, timezone
import importlib

import pytest
from sqlalchemy import select, update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.tenant_context import bind_tenant_context, reset_tenant_context
from app.models.email_verification import EmailVerificationInvitation
from app.models.notifications import (
    NotificationDelivery, NotificationOutbox, SchoolNotificationSetting, SchoolSenderIdentity,
)
from app.services.bulk_email_verification_service import EmailVerificationDispatcher
from app.services.email_delivery_provider import DeliveryEvent, SubmissionResult, SubmissionStatus
from app.services.mock_email_provider import MockEmailProvider
from app.services.notification_outbox_processor import NotificationOutboxProcessor
from app.services.verification_reminder_service import VerificationReminderService
from test_verification_reminders_and_eligibility import (
    _add_student_and_guardian,
    _bind_gucs,
    _seed_school_bundle,
    rem_pg_env,
)


@pytest.mark.asyncio(loop_scope="module")
async def test_outbox_processing_and_recovery(rem_pg_env, monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "testing")
    school = "sch-04a"
    bundle = await _seed_school_bundle(
        rem_pg_env["mig_pg_url"], school_code=school, school_name="Outbox test school"
    )
    other = await _seed_school_bundle(
        rem_pg_env["mig_pg_url"], school_code="sch-04a-other", school_name="Other outbox school"
    )
    guardian = await _add_student_and_guardian(
        rem_pg_env["mig_pg_url"], bundle, adm_no="04A-1", guardian_email="guardian04a@example.org"
    )
    recovery_guardian = await _add_student_and_guardian(
        rem_pg_env["mig_pg_url"], bundle, adm_no="04A-2", guardian_email="recovery04a@example.org"
    )
    sessions = rem_pg_env["session_factory"]
    db_name = make_url(rem_pg_env["run_pg_url"]).database
    now = datetime.now(timezone.utc)
    context = bind_tenant_context(bundle["tenant_uuid"], school)
    provider = MockEmailProvider([DeliveryEvent.DELIVERED, SubmissionStatus.RATE_LIMITED, DeliveryEvent.COMPLAINT])

    def processor(worker):
        return NotificationOutboxProcessor(
            sessions, school_id=school, worker_id=worker, provider=provider, simulation_database=db_name
        )

    try:
        async with sessions.begin() as session:
            await _bind_gucs(session)
            setting = await session.scalar(select(SchoolNotificationSetting))
            setting.metadata_json = {"email_verification": {"auto_external_dispatch_enabled": True}}
            session.add(SchoolSenderIdentity(
                id="ssi-04a", school_id=school, channel="EMAIL", display_name="Outbox school",
                from_email="from@example.org", verification_status="VERIFIED", verified_at=now,
            ))
            event = NotificationOutbox(
                id="nout-04a", school_id=school, event_type="EMAIL_VERIFICATION_INVITATION",
                aggregate_type="email_verification_invitation", aggregate_id="evinv-04a",
                idempotency_key="04a-invite",
                payload_json={
                    "schema_version": 1, "invitation_id": "evinv-04a",
                    "guardian_profile_id": guardian["guardian_profile_id"],
                },
            )
            session.add(event)
            await session.flush()
            session.add(EmailVerificationInvitation(
                id="evinv-04a", school_id=school, outbox_id=event.id, source="BULK_ADMIN",
                guardian_profile_id=guardian["guardian_profile_id"],
                normalized_email="guardian04a@example.org", idempotency_key="04a-invite",
            ))

        primary, secondary = processor("primary"), processor("secondary")
        wrong_database = NotificationOutboxProcessor(
            sessions, school_id=school, worker_id="wrong-database",
            provider=provider, simulation_database="other-database",
        )
        with pytest.raises(RuntimeError, match="disposable simulation database"):
            await wrong_database.claim()
        claims = await asyncio.gather(primary.claim(), secondary.claim())
        assert sum(claim is not None for claim in claims) == 1

        async with sessions.begin() as session:
            await _bind_gucs(session)
            denied = await EmailVerificationDispatcher.dispatch_invitation(
                session, school_id=school, invitation_id="evinv-04a",
            )
            assert denied.error_code == "OUTBOX_OWNS_DISPATCH"
            await session.execute(
                update(NotificationOutbox).where(NotificationOutbox.id == "nout-04a")
                .values(lease_expires_at=now - timedelta(seconds=1))
            )
        assert await secondary.recover() == 1
        assert await primary.prepare(next(claim for claim in claims if claim)) is None
        assert sum(await asyncio.gather(primary.run(limit=1), secondary.run(limit=1))) == 1
        assert len(provider.attempt_ids) == 1

        async with sessions.begin() as session:
            await _bind_gucs(session)
            attempt = await session.scalar(select(NotificationDelivery))
            assert attempt.status == "DELIVERED"
            assert attempt.provenance == "SIMULATED"
            assert attempt.provider_message_id.startswith("simulated:")
            invitation = await session.get(EmailVerificationInvitation, "evinv-04a")
            invitation.provider_accepted_at = now - timedelta(days=4)
            await session.flush()
            reminders = await VerificationReminderService.schedule_due_reminders(
                session, school_id=school, now=now, enforce_quota=False
            )
            assert reminders.reminders_created == 1

        assert await primary.run(limit=1) == 1
        async with sessions.begin() as session:
            await _bind_gucs(session)
            reminder_event = await session.scalar(select(NotificationOutbox).where(
                NotificationOutbox.event_type == "EMAIL_VERIFICATION_REMINDER"
            ))
            assert reminder_event.status == "PENDING"
            assert reminder_event.available_at >= now + timedelta(seconds=120)
            reminder_event.available_at = now
        assert await primary.run(limit=1) == 1
        attempt_id = provider.attempt_ids[-1]
        assert await primary.reconcile(attempt_id, DeliveryEvent.DELIVERED)
        async with sessions.begin() as session:
            await _bind_gucs(session)
            attempt = await session.get(NotificationDelivery, attempt_id)
            assert attempt.status == "SUPPRESSED"
            assert attempt.error_code == "COMPLAINT"
            assert (await session.get(EmailVerificationInvitation, "evinv-04a")).status == "SENT"

        # Reconciliation cannot address a school by changing identifiers.
        other_context = bind_tenant_context(other["tenant_uuid"], other["school_code"])
        try:
            other_processor = NotificationOutboxProcessor(
                sessions, school_id=other["school_code"], worker_id="other",
                provider=provider, simulation_database=db_name,
            )
            assert not await other_processor.reconcile(attempt_id, DeliveryEvent.DELIVERED)
            assert await other_processor.claim() is None
        finally:
            reset_tenant_context(other_context)

        async with sessions.begin() as session:
            await _bind_gucs(session)
            session.add(NotificationOutbox(
                id="nout-04a-recovery", school_id=school, event_type="EMAIL_VERIFICATION_INVITATION",
                aggregate_type="email_verification_invitation", aggregate_id="evinv-04a-recovery",
                idempotency_key="04a-recovery",
                payload_json={
                    "schema_version": 1, "invitation_id": "evinv-04a-recovery",
                    "guardian_profile_id": recovery_guardian["guardian_profile_id"],
                },
            ))
            await session.flush()
            session.add(EmailVerificationInvitation(
                id="evinv-04a-recovery", school_id=school, outbox_id="nout-04a-recovery",
                source="BULK_ADMIN", guardian_profile_id=recovery_guardian["guardian_profile_id"],
                normalized_email="recovery04a@example.org", idempotency_key="04a-recovery",
            ))
        interrupted_claim = await primary.claim()
        submission = await primary.prepare(interrupted_claim)
        assert submission is not None
        assert await primary.prepare(interrupted_claim) is None
        async with sessions.begin() as session:
            await _bind_gucs(session)
            await session.execute(update(NotificationOutbox).where(
                NotificationOutbox.id == interrupted_claim.event_id
            ).values(lease_expires_at=now))
        assert await secondary.recover() == 1
        assert not await primary.finalize(
            interrupted_claim, submission.attempt_id, SubmissionResult(SubmissionStatus.ACCEPTED)
        )
        assert await secondary.run(limit=1) == 0
        async with sessions.begin() as session:
            await _bind_gucs(session)
            event = await session.get(NotificationOutbox, interrupted_claim.event_id)
            assert event.status == "HELD"
            assert (await session.get(NotificationDelivery, submission.attempt_id)).status == "UNKNOWN_OUTCOME"
        assert await secondary.reconcile(submission.attempt_id, SubmissionStatus.ACCEPTED)
        assert await secondary.reconcile(submission.attempt_id, DeliveryEvent.DELIVERED)
        assert await secondary.reconcile(submission.attempt_id, SubmissionStatus.ACCEPTED)
        async with sessions.begin() as session:
            await _bind_gucs(session)
            assert (await session.get(NotificationDelivery, submission.attempt_id)).status == "DELIVERED"

        monkeypatch.setenv("ENVIRONMENT", "production")
        with pytest.raises(RuntimeError, match="provider unavailable"):
            await primary.claim()
        monkeypatch.delenv("ENVIRONMENT")
        with pytest.raises(RuntimeError, match="provider unavailable"):
            await primary.claim()
    finally:
        reset_tenant_context(context)


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", list(SubmissionStatus) + list(DeliveryEvent))
async def test_mock_outcomes(outcome):
    from app.services.email_delivery_provider import EmailSubmission

    provider = MockEmailProvider([outcome])
    message = EmailSubmission("school", "notification", "attempt", "from", "to", "subject", "secret-link")
    outcome_result = await provider.submit(message)
    if isinstance(outcome, DeliveryEvent):
        assert outcome_result == SubmissionResult(SubmissionStatus.ACCEPTED, "simulated:attempt", simulated_event=outcome)
    else:
        assert outcome_result.status == outcome
    assert "secret-link" not in repr(message)


@pytest.mark.asyncio(loop_scope="module")
async def test_migration_preserves_populated_outbox(rem_pg_env):
    school = "sch-04a-migration"
    bundle = await _seed_school_bundle(
        rem_pg_env["mig_pg_url"], school_code=school, school_name="Outbox migration school"
    )
    context = bind_tenant_context(bundle["tenant_uuid"], school)
    sessions = rem_pg_env["session_factory"]
    try:
        async with sessions.begin() as session:
            await _bind_gucs(session)
            for status in ("PENDING", "PROCESSING", "PROCESSED", "FAILED", "CANCELLED"):
                session.add(NotificationOutbox(
                    id=f"legacy-04a-{status}", school_id=school, event_type="LEGACY",
                    aggregate_type="legacy", aggregate_id="legacy-record", idempotency_key=status,
                    status=status,
                ))
        revision = importlib.import_module("app.db.migrations.018_outbox_processing")
        url = make_url(rem_pg_env["mig_pg_url"]).set(drivername="postgresql+asyncpg")
        engine = create_async_engine(url, hide_parameters=True)
        try:
            async with AsyncSession(engine) as session, session.begin():
                await revision.upgrade(session)
        finally:
            await engine.dispose()
        async with sessions.begin() as session:
            await _bind_gucs(session)
            rows = (await session.scalars(select(NotificationOutbox))).all()
            assert {row.idempotency_key: row.status for row in rows} == {
                "PENDING": "PENDING", "PROCESSING": "HELD", "PROCESSED": "PROCESSED",
                "FAILED": "FAILED", "CANCELLED": "CANCELLED",
            }
    finally:
        reset_tenant_context(context)
