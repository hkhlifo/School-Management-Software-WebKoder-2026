"""03D: authenticated SNS intake and SES event reconciliation on disposable PostgreSQL."""

import base64
from datetime import datetime, timedelta, timezone
import json
import uuid

import asyncpg
from botocore.exceptions import ClientError
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
import pytest
from sqlalchemy import select

from app.core.tenant_context import bind_tenant_context, reset_tenant_context
from app.models.email_verification import EmailSuppression, EmailVerificationInvitation
from app.models.notifications import NotificationDelivery, NotificationOutbox
from app.services.notification_outbox_processor import NotificationOutboxProcessor
from app.services.ses_event_service import SesEventIntake, SesEventSettings
from app.services.ses_provider import SesEmailDeliveryProvider
from app.services.sns_verification import SnsVerificationError, SnsVerifier
from test_ses_outbox_dispatch import SETTINGS, FakeSendClient, _run, _seed
from test_verification_reminders_and_eligibility import _bind_gucs, rem_pg_env  # noqa: F401

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOPIC = "arn:aws:sns:ap-south-1:123456789012:ses-events"
CERT_URL = "https://sns.ap-south-1.amazonaws.com/SimpleNotificationService-test1.pem"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_now = datetime.now(timezone.utc)
CERT_PEM = (
    x509.CertificateBuilder()
    .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "sns.amazonaws.com")]))
    .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test-ca")]))
    .public_key(KEY.public_key()).serial_number(1)
    .not_valid_before(_now - timedelta(days=1)).not_valid_after(_now + timedelta(days=1))
    .sign(KEY, hashes.SHA256())
    .public_bytes(serialization.Encoding.PEM)
)
VERIFIER = SnsVerifier(TOPIC, fetch=lambda url: CERT_PEM)


def envelope(message: dict | str, *, topic=TOPIC, kind="Notification", version="2", cert=CERT_URL,
             timestamp=None, tamper=False) -> bytes:
    data = {
        "Type": kind, "MessageId": str(uuid.uuid4()), "TopicArn": topic,
        "Message": message if isinstance(message, str) else json.dumps(message),
        "Timestamp": (timestamp or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "SignatureVersion": version, "SigningCertURL": cert,
    }
    fields = ("Message", "MessageId", "Subject", "Timestamp", "TopicArn", "Type")
    canonical = "".join(f"{f}\n{data[f]}\n" for f in fields if f in data).encode()
    data["Signature"] = base64.b64encode(KEY.sign(canonical, padding.PKCS1v15(), hashes.SHA256())).decode()
    if tamper:
        data["Message"] += " "
    return json.dumps(data).encode()


def ses_event(kind, message_id, attempt_ref, code, *, to=None, extra=None) -> dict:
    return {
        "eventType": kind,
        "mail": {
            "timestamp": datetime.now(timezone.utc).isoformat(), "messageId": message_id,
            "source": f"School {code} <office@{code}.example>",
            "destination": [to or f"guardian@{code}.example"],
            "tags": {"attempt_ref": [attempt_ref], "ses:configuration-set": ["erp-events"]},
        },
        **(extra or {}),
    }


async def _intake(env) -> SesEventIntake:
    conn = await asyncpg.connect(env["mig_pg_url"])
    try:
        await conn.execute(f'GRANT EXECUTE ON FUNCTION ses_event_resolve_attempt(text, text) TO "{env["run_role"]}"')
    finally:
        await conn.close()
    return SesEventIntake(SesEventSettings(TOPIC, SETTINGS), verifier=VERIFIER, sessions=env["session_factory"])


async def _state(env, seeded):
    code = seeded["code"]
    context = bind_tenant_context(seeded["bundle"]["tenant_uuid"], code)
    try:
        async with env["session_factory"].begin() as session:
            await _bind_gucs(session)
            attempts = (await session.scalars(
                select(NotificationDelivery).order_by(NotificationDelivery.attempt_number)
            )).all()
            event = await session.get(NotificationOutbox, f"nout-{code}")
            invitation = await session.get(EmailVerificationInvitation, f"evinv-{code}")
            suppressed = await session.scalar(select(EmailSuppression.id).where(EmailSuppression.is_active.is_(True)))
            return attempts, event, invitation, suppressed
    finally:
        reset_tenant_context(context)


@pytest.mark.parametrize("bad", [
    {"tamper": True}, {"topic": "arn:aws:sns:ap-south-1:123456789012:other"}, {"version": "1"},
    {"cert": "https://evil.example/SimpleNotificationService-x.pem"},
    {"cert": "https://sns.ap-south-1.amazonaws.com.evil.example/SimpleNotificationService-x.pem"},
    {"timestamp": datetime.now(timezone.utc) - timedelta(days=2)},
])
async def test_unauthentic_envelopes_are_rejected(bad):
    VERIFIER.verify(envelope({"x": 1}))
    with pytest.raises(SnsVerificationError):
        VERIFIER.verify(envelope({"x": 1}, **bad))


async def test_events_resolve_uncertainty_dedupe_and_suppress(rem_pg_env, monkeypatch):
    intake = await _intake(rem_pg_env)
    seeded = await _seed(rem_pg_env, "evt-a")
    await _run(rem_pg_env, seeded, FakeSendClient("timeout"), monkeypatch=monkeypatch)
    (attempt,), event, _, _ = await _state(rem_pg_env, seeded)
    assert (attempt.status, event.status) == ("UNKNOWN_OUTCOME", "HELD")

    send = envelope(ses_event("Send", "ses-real-1", attempt.id, "evt-a"))
    assert await intake.handle(send) == "APPLIED"
    assert await intake.handle(send) == "DUPLICATE"
    (attempt,), event, invitation, _ = await _state(rem_pg_env, seeded)
    assert (attempt.status, attempt.provider_message_id) == ("ACCEPTED_BY_PROVIDER", "ses-real-1")
    assert (event.status, invitation.status) == ("PROCESSED", "SENT")

    delivery = ses_event("Delivery", "ses-real-1", attempt.id, "evt-a",
                         extra={"delivery": {"recipients": ["guardian@evt-a.example"]}})
    assert await intake.handle(envelope(delivery)) == "APPLIED"
    # A late Send never downgrades delivery.
    assert await intake.handle(envelope(ses_event("Send", "ses-real-1", attempt.id, "evt-a"))) == "APPLIED"
    (attempt,), _, invitation, suppressed = await _state(rem_pg_env, seeded)
    assert (attempt.status, invitation.delivery_outcome, suppressed) == ("DELIVERED", "DELIVERED", None)

    complaint = ses_event("Complaint", "ses-real-1", attempt.id, "evt-a", extra={"complaint": {
        "complainedRecipients": [{"emailAddress": "guardian@evt-a.example"}], "complaintFeedbackType": "abuse"}})
    assert await intake.handle(envelope(complaint)) == "APPLIED"
    (attempt,), _, invitation, suppressed = await _state(rem_pg_env, seeded)
    assert attempt.status == "SUPPRESSED" and suppressed is not None
    assert invitation.delivery_outcome == "SUPPRESSED"

    # Unknown message: authenticated but matches no attempt.
    assert await intake.handle(envelope(ses_event("Send", "ses-unknown", "ndel-none", "evt-a"))) == "UNMATCHED"


async def test_event_inconsistent_with_attempt_is_rejected(rem_pg_env, monkeypatch):
    intake = await _intake(rem_pg_env)
    seeded_b = await _seed(rem_pg_env, "evt-b")
    await _run(rem_pg_env, seeded_b, FakeSendClient(), monkeypatch=monkeypatch)
    (attempt,), _, _, _ = await _state(rem_pg_env, seeded_b)
    # School B's message id with another school's sender and recipient.
    bounce = ses_event("Bounce", attempt.provider_message_id, attempt.id, "evt-c", extra={"bounce": {
        "bounceType": "Permanent", "bouncedRecipients": [{"emailAddress": "guardian@evt-c.example"}]}})
    assert await intake.handle(envelope(bounce)) == "REJECTED"
    (attempt,), event, _, suppressed = await _state(rem_pg_env, seeded_b)
    assert (attempt.status, event.status, suppressed) == ("ACCEPTED_BY_PROVIDER", "PROCESSED", None)


class _ThrottleThenTimeout(FakeSendClient):
    def send_email(self, **request):
        if not self.requests:
            self.requests.append(request)
            raise ClientError({"Error": {"Code": "Throttling"}, "ResponseMetadata": {"HTTPStatusCode": 400}}, "SendEmail")
        return super().send_email(**request)


async def test_stale_uncertainty_is_released_only_with_pipeline_proof(rem_pg_env, monkeypatch):
    seeded = await _seed(rem_pg_env, "evt-d")
    client = _ThrottleThenTimeout("timeout")
    await _run(rem_pg_env, seeded, client, monkeypatch=monkeypatch)
    conn = await asyncpg.connect(rem_pg_env["mig_pg_url"])
    try:
        await conn.execute("SELECT set_config('app.bypass_rls', 'true', false)")
        await conn.execute("UPDATE notification_outbox SET available_at = now() WHERE id = 'nout-evt-d'")
        await _run(rem_pg_env, seeded, client, monkeypatch=monkeypatch)
        (first, second), event, _, _ = await _state(rem_pg_env, seeded)
        assert (first.status, second.status, event.status) == ("FAILED", "UNKNOWN_OUTCOME", "HELD")
        await conn.execute(
            "UPDATE notification_deliveries SET submission_started_at = now() - interval '7 hours' WHERE id = $1",
            second.id,
        )

        async def resolve():
            context = bind_tenant_context(seeded["bundle"]["tenant_uuid"], "evt-d")
            try:
                processor = NotificationOutboxProcessor(
                    rem_pg_env["session_factory"], school_id="evt-d", worker_id="w-evt-d",
                    provider=SesEmailDeliveryProvider(SETTINGS, client=client),
                    simulation_database=rem_pg_env["run_pg_url"].rsplit("/", 1)[-1],
                )
                return await processor.resolve_uncertain()
            finally:
                reset_tenant_context(context)

        monkeypatch.setenv("ENVIRONMENT", "testing")
        assert await resolve() == 0  # no proof that SES events were flowing: stay HELD
        await conn.execute(
            "INSERT INTO ses_event_receipts (id, school_id, notification_delivery_id, topic_arn, sns_message_id, "
            "ses_message_id, event_type, result, received_at, created_at, updated_at) "
            "VALUES ('sesr-proof', 'evt-d', $1, $2, 'sns-proof', 'ses-other', 'Delivery', 'APPLIED', now(), now(), now())",
            first.id, TOPIC,
        )
        assert await resolve() == 1
        (_, second), event, invitation, _ = await _state(rem_pg_env, seeded)
        assert (second.status, second.error_code) == ("FAILED", "NOT_ACCEPTED_NO_EVIDENCE")
        assert (event.status, invitation.status) == ("PENDING", "PENDING")
    finally:
        await conn.close()
