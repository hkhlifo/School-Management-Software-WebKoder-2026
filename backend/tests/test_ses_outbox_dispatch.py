"""03C: the SES adapter behind the outbox processor, on disposable PostgreSQL. No AWS access."""

from datetime import datetime, timezone
import json
import re

import asyncpg
from botocore.exceptions import ClientError, ReadTimeoutError
import pytest
from sqlalchemy import select
from sqlalchemy.engine import make_url

from app.core.tenant_context import bind_tenant_context, reset_tenant_context
from app.models.email_verification import EmailSuppression, EmailVerificationInvitation
from app.models.notifications import (
    NotificationDelivery,
    NotificationOutbox,
    SchoolNotificationSetting,
    SchoolSenderIdentity,
    SchoolSesBinding,
    SchoolSesIdentity,
)
from app.services.email_verification_service import EmailVerificationService
from app.services.notification_outbox_processor import NotificationOutboxProcessor
from app.services.ses_provider import SesEmailDeliveryProvider, SesSettings
from test_verification_reminders_and_eligibility import (
    _add_student_and_guardian,
    _bind_gucs,
    _seed_school_bundle,
    rem_pg_env,  # noqa: F401  (module fixture)
)

pytestmark = pytest.mark.asyncio(loop_scope="module")

SETTINGS = SesSettings(region="ap-south-1", expected_account_id="123456789012", configuration_set="erp-events")


class FakeSendClient:
    def __init__(self, outcome: str = "accept"):
        self.outcome = outcome
        self.requests: list[dict] = []

    def send_email(self, **request):
        self.requests.append(request)
        if self.outcome == "timeout":
            raise ReadTimeoutError(endpoint_url="https://email.ap-south-1.amazonaws.com")
        if self.outcome == "paused":
            raise ClientError(
                {"Error": {"Code": "SendingPausedException"}, "ResponseMetadata": {"HTTPStatusCode": 400}},
                "SendEmail",
            )
        return {"MessageId": f"ses-message-{len(self.requests)}"}


async def _seed(env, code: str, *, ownership=True, tenant_status="ENABLED", account="123456789012",
                identity_revoked=False, linked=True) -> dict:
    bundle = await _seed_school_bundle(env["mig_pg_url"], school_code=code, school_name=f"School {code}")
    guardian = await _add_student_and_guardian(
        env["mig_pg_url"], bundle, adm_no=f"{code}-1", guardian_email=f"guardian@{code}.example"
    )
    now = datetime.now(timezone.utc)
    context = bind_tenant_context(bundle["tenant_uuid"], code)
    try:
        async with env["session_factory"].begin() as session:
            await _bind_gucs(session)
            setting = await session.scalar(select(SchoolNotificationSetting))
            setting.metadata_json = {"email_verification": {"auto_external_dispatch_enabled": True}}
            session.add(SchoolSesBinding(
                id=f"sesb-{code}", school_id=code, aws_account_id=account, region="ap-south-1",
                tenant_name=f"wk-{code}", configuration_set_name="erp-events", sending_status=tenant_status,
                is_active=True,
            ))
            await session.flush()
            session.add(SchoolSesIdentity(
                id=f"sesi-{code}", school_id=code, binding_id=f"sesb-{code}", identity_name=f"{code}.example",
                ownership_token="t" * 32, dkim_tokens=[], ownership_verified_at=now if ownership else None,
                associated_at=now, revoked_at=now if identity_revoked else None,
            ))
            await session.flush()
            session.add(SchoolSenderIdentity(
                id=f"ssi-{code}", school_id=code, channel="EMAIL", display_name=f"School {code}",
                from_email=f"office@{code}.example", verification_status="VERIFIED", verified_at=now,
                is_default=True, ses_identity_id=f"sesi-{code}" if linked else None,
            ))
            event = NotificationOutbox(
                id=f"nout-{code}", school_id=code, event_type="EMAIL_VERIFICATION_INVITATION",
                aggregate_type="email_verification_invitation", aggregate_id=f"evinv-{code}",
                idempotency_key=f"{code}-invite",
                payload_json={
                    "schema_version": 1, "invitation_id": f"evinv-{code}",
                    "guardian_profile_id": guardian["guardian_profile_id"],
                },
            )
            session.add(event)
            await session.flush()
            session.add(EmailVerificationInvitation(
                id=f"evinv-{code}", school_id=code, outbox_id=event.id, source="BULK_ADMIN",
                guardian_profile_id=guardian["guardian_profile_id"],
                normalized_email=f"guardian@{code}.example", idempotency_key=f"{code}-invite",
            ))
    finally:
        reset_tenant_context(context)
    return {"bundle": bundle, "code": code}


async def _run(env, seeded, client, *, hook=None, monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "testing")
    code = seeded["code"]
    context = bind_tenant_context(seeded["bundle"]["tenant_uuid"], code)
    try:
        processor = NotificationOutboxProcessor(
            env["session_factory"], school_id=code, worker_id=f"w-{code}",
            provider=SesEmailDeliveryProvider(SETTINGS, client=client),
            simulation_database=make_url(env["run_pg_url"]).database,
        )
        if hook:
            original = processor.prepare

            async def prepare_then_hook(claim):
                submission = await original(claim)
                await hook(env, code)
                return submission

            processor.prepare = prepare_then_hook
        processed = await processor.run(limit=1)
        async with env["session_factory"].begin() as session:
            await _bind_gucs(session)
            event = await session.get(NotificationOutbox, f"nout-{code}")
            attempt = await session.scalar(select(NotificationDelivery))
            invitation = await session.get(EmailVerificationInvitation, f"evinv-{code}")
            return processed, event, attempt, invitation
    finally:
        reset_tenant_context(context)


async def test_real_submission_records_provider_evidence_without_tokens(rem_pg_env, monkeypatch):
    seeded = await _seed(rem_pg_env, "ses-c1")
    client = FakeSendClient()
    processed, event, attempt, invitation = await _run(rem_pg_env, seeded, client, monkeypatch=monkeypatch)

    assert processed == 1 and len(client.requests) == 1
    request = client.requests[0]
    assert request["TenantName"] == "wk-ses-c1"
    assert request["ConfigurationSetName"] == "erp-events"
    assert request["FromEmailAddress"] == "School ses-c1 <office@ses-c1.example>"
    assert request["Destination"] == {"ToAddresses": ["guardian@ses-c1.example"]}
    assert request["EmailTags"] == [{"Name": "attempt_ref", "Value": attempt.id}]
    assert (attempt.provenance, attempt.provider_name, attempt.status) == ("REAL", "ses", "ACCEPTED_BY_PROVIDER")
    assert attempt.provider_message_id == "ses-message-1"
    assert event.status == "PROCESSED"
    assert invitation.delivery_correlation_ref == attempt.id

    link = re.search(r"https?://\S+", request["Content"]["Simple"]["Body"]["Text"]["Data"]).group(0)
    assert link in request["Content"]["Simple"]["Body"]["Html"]["Data"]
    secret = re.split(r"[#=/]", link)[-1]
    assert len(secret) >= 16
    conn = await asyncpg.connect(rem_pg_env["mig_pg_url"])
    try:
        await conn.execute("SELECT set_config('app.bypass_rls', 'true', false)")
        for table in ("notification_outbox", "notifications", "notification_deliveries",
                      "email_verification_invitations", "email_verification_challenges"):
            rows = await conn.fetch(f"SELECT row_to_json(t)::text AS j FROM {table} t")
            dump = json.dumps([r["j"] for r in rows])
            assert secret not in dump and link not in dump, table
    finally:
        await conn.close()


@pytest.mark.parametrize(
    "unready",
    [
        {"ownership": False},
        {"tenant_status": "DISABLED"},
        {"account": "999999999999"},
        {"identity_revoked": True},
        {"linked": False},
    ],
)
async def test_unready_sender_never_reaches_ses(rem_pg_env, monkeypatch, unready):
    code = "ses-u-" + "-".join(f"{k[:3]}{v}".lower() for k, v in unready.items()).replace("_", "")[:20]
    seeded = await _seed(rem_pg_env, code, **unready)
    client = FakeSendClient()
    _, event, attempt, invitation = await _run(rem_pg_env, seeded, client, monkeypatch=monkeypatch)
    assert client.requests == []
    assert (event.status, event.last_error_code) == ("FAILED", "SENDER_NOT_READY")
    assert attempt is None
    assert invitation.status == "FAILED"


async def _revoke_sender(env, code):
    async with env["session_factory"].begin() as session:
        await _bind_gucs(session)
        sender = await session.get(SchoolSenderIdentity, f"ssi-{code}")
        sender.verification_status, sender.is_active, sender.is_default = "REVOKED", False, False


async def _suppress_recipient(env, code):
    async with env["session_factory"].begin() as session:
        await _bind_gucs(session)
        session.add(EmailSuppression(
            school_id=code, normalized_email=f"guardian@{code}.example", suppression_type="COMPLAINT",
            reason="COMPLAINT", is_active=True, suppressed_at=datetime.now(timezone.utc),
        ))


async def _pause_tenant(env, code):
    async with env["session_factory"].begin() as session:
        await _bind_gucs(session)
        binding = await session.get(SchoolSesBinding, f"sesb-{code}")
        binding.sending_status = "DISABLED"


@pytest.mark.parametrize("hook", [_revoke_sender, _suppress_recipient, _pause_tenant])
async def test_change_between_prepare_and_submit_stops_the_send(rem_pg_env, monkeypatch, hook):
    code = f"ses-h-{hook.__name__.strip('_')[:10]}".replace("_", "-")
    seeded = await _seed(rem_pg_env, code)
    client = FakeSendClient()
    _, event, attempt, _ = await _run(rem_pg_env, seeded, client, hook=hook, monkeypatch=monkeypatch)
    assert client.requests == []
    assert (attempt.status, attempt.error_code, attempt.provenance) == ("FAILED", "TEMPORARY_FAILURE", "REAL")
    assert event.status == "PENDING"  # retried later, when preparation rechecks everything


async def test_lost_response_is_held_and_never_resent(rem_pg_env, monkeypatch):
    seeded = await _seed(rem_pg_env, "ses-lost")
    client = FakeSendClient(outcome="timeout")
    _, event, attempt, _ = await _run(rem_pg_env, seeded, client, monkeypatch=monkeypatch)
    assert len(client.requests) == 1
    assert (attempt.status, attempt.provider_message_id) == ("UNKNOWN_OUTCOME", None)
    assert event.status == "HELD"
    processed, _, _, _ = await _run(rem_pg_env, seeded, client, monkeypatch=monkeypatch)
    assert processed == 0 and len(client.requests) == 1


async def test_sender_cannot_link_another_schools_identity(rem_pg_env):
    await _seed(rem_pg_env, "ses-x1")
    await _seed(rem_pg_env, "ses-x2")
    conn = await asyncpg.connect(rem_pg_env["mig_pg_url"])
    try:
        await conn.execute("SELECT set_config('app.bypass_rls', 'true', false)")
        with pytest.raises(asyncpg.ForeignKeyViolationError):
            await conn.execute(
                "UPDATE school_sender_identities SET ses_identity_id = 'sesi-ses-x2' WHERE id = 'ssi-ses-x1'"
            )
    finally:
        await conn.close()


async def test_direct_request_is_queued_once_then_sent_through_the_outbox(rem_pg_env, monkeypatch):
    seeded = await _seed(rem_pg_env, "ses-q1")
    code, client = "ses-q1", FakeSendClient()

    async def request():
        context = bind_tenant_context(seeded["bundle"]["tenant_uuid"], code)
        try:
            async with rem_pg_env["session_factory"].begin() as session:
                await _bind_gucs(session)
                guardian = await session.scalar(select(EmailVerificationInvitation.guardian_profile_id))
                return await EmailVerificationService().create_challenge(
                    session, school_id=code, guardian_profile_id=guardian, email=f"guardian@{code}.example",
                    cooldown_seconds=0, enforce_public_rate_limits=False, queue_delivery=True,
                )
        finally:
            reset_tenant_context(context)

    async def invitations():
        context = bind_tenant_context(seeded["bundle"]["tenant_uuid"], code)
        try:
            async with rem_pg_env["session_factory"].begin() as session:
                await _bind_gucs(session)
                rows = await session.scalars(select(EmailVerificationInvitation).order_by(EmailVerificationInvitation.created_at))
                return [(i.source, i.status) for i in rows]
        finally:
            reset_tenant_context(context)

    queued = await request()  # The seeded invitation is still pending: nothing new is queued.
    assert (queued.delivery_status, queued.challenge_id, queued.delivery_dispatched) == ("QUEUED", None, False)
    assert await invitations() == [("BULK_ADMIN", "PENDING")]

    await _run(rem_pg_env, seeded, client, monkeypatch=monkeypatch)
    assert len(client.requests) == 1 and await invitations() == [("BULK_ADMIN", "SENT")]

    await request()  # A new request after acceptance replaces the sent invitation with one fresh send.
    await request()
    assert await invitations() == [("BULK_ADMIN", "CANCELLED"), ("REQUEST", "PENDING")]
    await _run(rem_pg_env, seeded, client, monkeypatch=monkeypatch)
    assert len(client.requests) == 2 and await invitations() == [("BULK_ADMIN", "CANCELLED"), ("REQUEST", "SENT")]


async def test_ses_adapter_cannot_serve_the_direct_verification_path():
    # EmailVerificationService.create_challenge sends before commit; SES is reachable only via the outbox.
    assert not hasattr(SesEmailDeliveryProvider, "send_verification_link")


async def test_account_pause_reschedules_one_message_and_leaves_the_batch_queued(rem_pg_env, monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "testing")
    code = "ses-paused"
    seeded = await _seed(rem_pg_env, code)
    second = await _add_student_and_guardian(
        rem_pg_env["mig_pg_url"], seeded["bundle"], adm_no=f"{code}-2", guardian_email=f"second@{code}.example"
    )
    context = bind_tenant_context(seeded["bundle"]["tenant_uuid"], code)
    try:
        async with rem_pg_env["session_factory"].begin() as session:
            await _bind_gucs(session)
            event = NotificationOutbox(
                id=f"nout-{code}-2", school_id=code, event_type="EMAIL_VERIFICATION_INVITATION",
                aggregate_type="email_verification_invitation", aggregate_id=f"evinv-{code}-2",
                idempotency_key=f"{code}-invite-2",
                payload_json={
                    "schema_version": 1, "invitation_id": f"evinv-{code}-2",
                    "guardian_profile_id": second["guardian_profile_id"],
                },
            )
            session.add(event)
            await session.flush()
            session.add(EmailVerificationInvitation(
                id=f"evinv-{code}-2", school_id=code, outbox_id=event.id, source="BULK_ADMIN",
                guardian_profile_id=second["guardian_profile_id"],
                normalized_email=f"second@{code}.example", idempotency_key=f"{code}-invite-2",
            ))
        client = FakeSendClient(outcome="paused")
        processor = NotificationOutboxProcessor(
            rem_pg_env["session_factory"], school_id=code, worker_id=f"w-{code}",
            provider=SesEmailDeliveryProvider(SETTINGS, client=client),
            simulation_database=make_url(rem_pg_env["run_pg_url"]).database,
        )
        assert await processor.run(limit=5) == 1
        assert len(client.requests) == 1
        async with rem_pg_env["session_factory"].begin() as session:
            await _bind_gucs(session)
            events = (await session.scalars(select(NotificationOutbox).order_by(NotificationOutbox.id))).all()
            invitations = (await session.scalars(select(EmailVerificationInvitation))).all()
            attempts = (await session.scalars(select(NotificationDelivery))).all()
    finally:
        reset_tenant_context(context)
    assert [e.status for e in events] == ["PENDING", "PENDING"]
    assert sorted(e.attempt_count for e in events) == [0, 1]
    assert [(a.status, a.error_code) for a in attempts] == [("FAILED", "TEMPORARY_FAILURE")]
    assert all(i.status != "FAILED" for i in invitations)
