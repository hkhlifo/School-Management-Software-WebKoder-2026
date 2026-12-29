"""Apply authenticated SES events to delivery state in PostgreSQL (Component 03D).

Flow: verify the SNS envelope, resolve the event to one real SES attempt through the
narrow definer lookup, then open a session scoped to that attempt's school. Inside it, lock
the attempt, check that the event matches the stored attempt, record a deduplicated
receipt and apply a monotonic state transition in the same transaction.
"""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from email.utils import parseaddr
import json
import logging
from collections.abc import Mapping
from typing import Any, Callable
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import generate_id
from app.db.principal_sessions import principal_routing_enabled, principal_session
from app.db.session import apply_pg_tenant_gucs
from app.models.notifications import (
    Notification,
    NotificationDelivery,
    NotificationLifecycleStatus as Delivery,
    NotificationOutbox,
    OutboxStatus as Outbox,
    SchoolSenderIdentity,
    SchoolSesBinding,
    SchoolSesIdentity,
    SesEventReceipt,
)
from app.services.email_delivery_provider import DeliveryEvent
from app.services.notification_outbox_processor import (
    NotificationOutboxProcessor,
    apply_suppression,
    attempt_address,
    load_targets,
)
from app.services.ses_provider import CORRELATION_TAG, SesSettings
from app.services.sns_verification import SnsEnvelope, SnsVerificationError, SnsVerifier, topic_region

logger = logging.getLogger(__name__)

SEND, DELIVERY, BOUNCE, COMPLAINT = "Send", "Delivery", "Bounce", "Complaint"
DELAY, REJECT, RENDERING_FAILURE = "DeliveryDelay", "Reject", "RenderingFailure"
EVENT_TYPES = {SEND, DELIVERY, BOUNCE, COMPLAINT, DELAY, REJECT, RENDERING_FAILURE}
ACCEPTANCE_EVIDENCE = {SEND, DELIVERY, BOUNCE, COMPLAINT, DELAY}
OPEN_STATES = {Delivery.PROCESSING, Delivery.UNKNOWN_OUTCOME, Delivery.FAILED}
# Allowlisted SES bounce, complaint and delay codes; anything else is stored as "other".
_DETAIL_ALLOWED = {
    "Permanent", "Transient", "Undetermined", "abuse", "auth-failure", "fraud", "not-spam", "other", "virus",
    "ContentRejected", "InternalFailure", "General", "MailboxFull", "SpamDetected", "RecipientServerError",
    "IPFailure", "TransientCommunicationFailure", "BYOIPHostNameLookupUnavailable", "SendingDeferral",
}

APPLIED, DUPLICATE, IGNORED, REJECTED, UNMATCHED, CONFIRMED = (
    "APPLIED", "DUPLICATE", "IGNORED", "REJECTED", "UNMATCHED", "CONFIRMED",
)


@dataclass(frozen=True)
class SesEvent:
    event_type: str
    message_id: str
    attempt_ref: str | None
    source: str
    destinations: tuple[str, ...]
    configuration_set: str | None
    detail: str | None
    affected: tuple[str, ...]
    event_at: datetime | None


@dataclass(frozen=True)
class SesEventSettings:
    topic_arn: str
    ses: SesSettings


def load_event_settings(env: Mapping[str, str], ses: SesSettings | None) -> SesEventSettings | None:
    topic = env.get("SES_EVENTS_TOPIC_ARN", "").strip()
    if ses is None or not topic:
        return None
    if topic_region(topic) != ses.region or topic.split(":")[4] != ses.expected_account_id:
        raise ValueError("SES_EVENTS_TOPIC_ARN must be in the SES account and region")
    return SesEventSettings(topic_arn=topic, ses=ses)


def _first(tags: Any, name: str) -> str | None:
    values = tags.get(name) if isinstance(tags, dict) else None
    return values[0] if isinstance(values, list) and values and isinstance(values[0], str) else None


def _time(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else None
    except ValueError:
        return None


def _addresses(items: Any, key: str | None = "emailAddress") -> tuple[str, ...]:
    if not isinstance(items, list):
        return ()
    values = [item.get(key) if key and isinstance(item, dict) else item for item in items]
    return tuple(parseaddr(v)[1].lower() for v in values if isinstance(v, str))


def parse_ses_event(message: str) -> SesEvent | None:
    """An SES event-publishing record, or None when the message is not one."""
    try:
        data = json.loads(message)
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("eventType") not in EVENT_TYPES:
        return None
    mail = data.get("mail")
    if not isinstance(mail, dict) or not isinstance(mail.get("messageId"), str):
        return None
    kind = data["eventType"]
    section = data.get({DELAY: "deliveryDelay", RENDERING_FAILURE: "failure"}.get(kind, kind.lower()))
    section = section if isinstance(section, dict) else {}
    detail, affected = None, ()
    if kind == BOUNCE:
        detail = section.get("bounceType")
        affected = _addresses(section.get("bouncedRecipients"))
    elif kind == COMPLAINT:
        detail = section.get("complaintFeedbackType")
        affected = _addresses(section.get("complainedRecipients"))
    elif kind == DELAY:
        detail = section.get("delayType")
        affected = _addresses(section.get("delayedRecipients"))
    elif kind == DELIVERY:
        affected = _addresses(section.get("recipients"), None)
    elif kind == REJECT:
        detail = "virus" if "virus" in str(section.get("reason", "")).lower() else "ContentRejected"
    tags = mail.get("tags")
    return SesEvent(
        event_type=kind,
        message_id=mail["messageId"],
        attempt_ref=_first(tags, CORRELATION_TAG),
        source=parseaddr(mail.get("source") or "")[1].lower(),
        destinations=_addresses(mail.get("destination"), None),
        configuration_set=_first(tags, "ses:configuration-set"),
        detail=detail if detail in _DETAIL_ALLOWED else (None if detail is None else "other"),
        affected=affected,
        event_at=_time(section.get("timestamp")) or _time(mail.get("timestamp")),
    )


async def _consistency_failure(session, school_id, attempt, event, invitation) -> str | None:
    """Why the event cannot belong to this attempt, or None when everything matches."""
    if attempt.provider_message_id and attempt.provider_message_id != event.message_id:
        return "MESSAGE_ID_MISMATCH"
    if event.attempt_ref and event.attempt_ref != attempt.id:
        return "ATTEMPT_MISMATCH"
    row = (
        await session.execute(
            select(SchoolSenderIdentity.from_email, SchoolSesBinding.configuration_set_name)
            .join(
                SchoolSesIdentity,
                (SchoolSesIdentity.id == SchoolSenderIdentity.ses_identity_id)
                & (SchoolSesIdentity.school_id == SchoolSenderIdentity.school_id),
            )
            .join(
                SchoolSesBinding,
                (SchoolSesBinding.id == SchoolSesIdentity.binding_id)
                & (SchoolSesBinding.school_id == SchoolSesIdentity.school_id),
            )
            .where(SchoolSenderIdentity.school_id == school_id, SchoolSenderIdentity.id == attempt.sender_identity_id)
        )
    ).first()
    if row is None or event.source != row.from_email:
        return "SENDER_MISMATCH"
    if event.configuration_set and event.configuration_set != row.configuration_set_name:
        return "CONFIGURATION_SET_MISMATCH"
    if attempt_address(attempt, invitation) not in event.destinations:
        return "DESTINATION_MISMATCH"
    return None


async def apply_event(session: AsyncSession, *, school_id: str, attempt_id: str,
                      envelope: SnsEnvelope, event: SesEvent) -> str:
    """Record and apply one event inside a session already scoped to school_id."""
    attempt = await session.scalar(
        select(NotificationDelivery)
        .where(NotificationDelivery.school_id == school_id, NotificationDelivery.id == attempt_id)
        .with_for_update()
    )
    if attempt is None or attempt.provider_name != "ses" or attempt.provenance != "REAL":
        return UNMATCHED
    notification = await session.scalar(
        select(Notification).where(Notification.school_id == school_id, Notification.id == attempt.notification_id)
        .with_for_update()
    )
    outbox = await session.scalar(
        select(NotificationOutbox).where(
            NotificationOutbox.school_id == school_id, NotificationOutbox.id == notification.outbox_id
        ).with_for_update()
    )
    invitation, reminder = await load_targets(session, school_id, outbox)
    failure = await _consistency_failure(session, school_id, attempt, event, invitation)

    inserted = await session.scalar(
        pg_insert(SesEventReceipt)
        .values(
            id=generate_id("sesr"), school_id=school_id, notification_delivery_id=attempt.id,
            topic_arn=envelope.topic_arn, sns_message_id=envelope.message_id, ses_message_id=event.message_id,
            event_type=event.event_type, event_detail=event.detail, event_at=event.event_at,
            result=REJECTED if failure else APPLIED,
            received_at=func.clock_timestamp(), created_at=func.clock_timestamp(),
            updated_at=func.clock_timestamp(),
        )
        .on_conflict_do_nothing(constraint="uq_ses_event_receipts_topic_message")
        .returning(SesEventReceipt.id)
    )
    if inserted is None:
        return DUPLICATE
    if failure:
        logger.warning("SES event rejected school=%s attempt=%s reason=%s", school_id, attempt.id, failure)
        return REJECTED

    now = await session.scalar(select(func.clock_timestamp()))
    latest_number = await session.scalar(
        select(NotificationDelivery.attempt_number)
        .where(NotificationDelivery.school_id == school_id, NotificationDelivery.notification_id == notification.id,
               NotificationDelivery.channel == "EMAIL")
        .order_by(NotificationDelivery.attempt_number.desc()).limit(1)
    )
    is_latest = latest_number == attempt.attempt_number
    attempt.provider_message_id = attempt.provider_message_id or event.message_id
    status = attempt.status
    kind = event.event_type
    permanent = (kind == BOUNCE and event.detail == "Permanent") or kind == COMPLAINT
    affected = event.affected or event.destinations
    if event.event_type in ACCEPTANCE_EVIDENCE:
        attempt.provider_accepted_at = attempt.provider_accepted_at or event.event_at or now
        attempt.dispatched_at = attempt.dispatched_at or attempt.provider_accepted_at

    new_status = None
    if permanent:
        evidence = DeliveryEvent.COMPLAINT if kind == COMPLAINT else DeliveryEvent.BOUNCE
        if status != Delivery.SUPPRESSED and attempt_address(attempt, invitation) in affected:
            await apply_suppression(session, school_id, "ses", notification, attempt, invitation,
                                    reminder if is_latest else None, evidence, now)
            new_status = Delivery.SUPPRESSED
    elif kind == DELIVERY and status != Delivery.SUPPRESSED:
        attempt.delivered_at = attempt.delivered_at or event.event_at or now
        new_status = Delivery.DELIVERED
    elif kind in {SEND, DELAY} and status in OPEN_STATES:
        new_status = Delivery.ACCEPTED_BY_PROVIDER
    elif kind in {BOUNCE, REJECT, RENDERING_FAILURE} and status in OPEN_STATES | {Delivery.ACCEPTED_BY_PROVIDER}:
        new_status = Delivery.FAILED
        attempt.failed_at = attempt.failed_at or now
        attempt.error_code = "TRANSIENT_BOUNCE" if kind == BOUNCE else "SES_REJECTED"

    if new_status is None or new_status == status:
        return APPLIED
    attempt.status = new_status
    if not is_latest:
        return APPLIED
    notification.status = new_status
    if new_status in {Delivery.ACCEPTED_BY_PROVIDER, Delivery.DELIVERED, Delivery.SUPPRESSED}:
        # Authentic acceptance evidence: never let the outbox submit this message again.
        if outbox.status != Outbox.PROCESSED:
            outbox.processed_at = outbox.processed_at or now
            NotificationOutboxProcessor._release(outbox, Outbox.PROCESSED)
    elif outbox.status in {Outbox.HELD, Outbox.PROCESSED}:
        outbox.last_error_code = attempt.error_code
        if outbox.status == Outbox.HELD:
            NotificationOutboxProcessor._release(outbox, Outbox.FAILED, attempt.error_code)
    if new_status != Delivery.SUPPRESSED:
        NotificationOutboxProcessor._update_target(outbox, invitation, reminder, new_status, now)
    return APPLIED


def _legacy_sessions() -> async_sessionmaker:
    from app.db.session import AsyncSessionLocal

    return AsyncSessionLocal


class SesEventIntake:
    def __init__(
        self,
        settings: SesEventSettings,
        *,
        verifier: SnsVerifier | None = None,
        sessions: async_sessionmaker | None = None,
        sns_client: Any | None = None,
        confirm: Callable[[SnsEnvelope], Any] | None = None,
    ):
        self.settings = settings
        self.verifier = verifier or SnsVerifier(settings.topic_arn)
        self._sessions = sessions
        self._sns = sns_client
        self._confirm = confirm

    @asynccontextmanager
    async def _session(self, purpose: str, school_id: str | None = None, tenant_id: UUID | None = None):
        if principal_routing_enabled():
            async with principal_session(purpose, school_id, tenant_id) as session:
                yield session
            return
        async with (self._sessions or _legacy_sessions())() as session:
            async with session.begin():
                if school_id:
                    session.info["tenant_school_id"] = school_id
                    await apply_pg_tenant_gucs(session, tenant_id, school_id)
                yield session

    async def confirm_subscription(self, envelope: SnsEnvelope) -> None:
        """Confirm through the authenticated SNS API, never by following SubscribeURL."""
        if self._confirm is not None:
            await self._confirm(envelope)
            return
        if self._sns is None:
            import boto3

            self._sns = boto3.session.Session(region_name=self.settings.ses.region).client("sns")
        await asyncio.to_thread(
            self._sns.confirm_subscription,
            TopicArn=self.settings.topic_arn, Token=envelope.token, AuthenticateOnUnsubscribe="true",
        )

    async def handle(self, body: bytes) -> str:
        envelope = self.verifier.verify(body)
        if envelope.type == "SubscriptionConfirmation":
            await self.confirm_subscription(envelope)
            logger.info("SNS subscription confirmed topic=%s", envelope.topic_arn)
            return CONFIRMED
        if envelope.type != "Notification":
            return IGNORED
        event = parse_ses_event(envelope.message)
        if event is None:
            return IGNORED
        async with self._session("token") as session:
            resolved = (
                await session.execute(
                    text("SELECT school_id, tenant_id, attempt_id FROM ses_event_resolve_attempt(:m, :a)"),
                    {"m": event.message_id, "a": event.attempt_ref},
                )
            ).first()
        if resolved is None:
            logger.info("SES event unmatched type=%s sns_message=%s", event.event_type, envelope.message_id)
            return UNMATCHED
        school_id, tenant_id, attempt_id = resolved
        async with self._session("worker", school_id, tenant_id) as session:
            return await apply_event(
                session, school_id=school_id, attempt_id=attempt_id, envelope=envelope, event=event,
            )


__all__ = [
    "SesEvent", "SesEventIntake", "SesEventSettings", "SnsVerificationError", "apply_event",
    "load_event_settings", "parse_ses_event",
]
