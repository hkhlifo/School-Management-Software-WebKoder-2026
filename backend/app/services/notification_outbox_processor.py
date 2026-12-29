"""Bounded, single-school transactional outbox processing."""

import asyncio
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from html import escape
import logging
import os
from random import uniform
from uuid import uuid4

from sqlalchemy import case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import config
from app.core.safe_errors import safe_error
from app.core.tenant_context import current_tenant_ctx, resolve_active_school_id
from app.db.runtime_security import inspect_runtime_db_role
from app.db.principal_sessions import principal_routing_enabled, principal_session
from app.db.session import apply_pg_tenant_gucs
from app.models.email_verification import (
    EmailSuppression,
    EmailVerificationInvitation,
    EmailVerificationReminder,
    ReminderStatus,
)
from app.models.notifications import (
    Notification,
    NotificationDelivery,
    NotificationLifecycleStatus as Delivery,
    NotificationOutbox,
    OutboxStatus as Outbox,
    SchoolNotificationSetting,
    SchoolSenderIdentity,
    SchoolSesBinding,
    SchoolSesIdentity,
    SenderVerificationStatus,
    SesEventReceipt,
)
from app.models.school import School
from app.models.student_lifecycle import GuardianPermission, GuardianRelationship
from app.services.attendance_absence_notifications import process_absences
from app.services.audit import record_audit_log
from app.services.bulk_email_verification_service import (
    DeliveryOutcomeReconciler,
    EmailVerificationDispatcher,
    SchoolEmailVerificationConfig,
    verified_email_sender,
)
from app.services.email_delivery_provider import (
    DeliveryEvent,
    EmailDeliveryProvider,
    EmailSubmission,
    SubmissionResult,
    SubmissionStatus,
    require_configured_provider,
    validate_provider_database,
)
from app.services.email_verification_service import (
    EmailVerificationDispatchResult,
    EmailVerificationError,
    EmailVerificationService,
)
from app.services.notification_eligibility_engine import NotificationEligibilityEngine
from app.services.payment_confirmation_notifications import PAYMENT_CONFIRMATION, process_payment_confirmations
from app.services.school_emails import (
    SCHOOL_EMAIL,
    compose,
    get_settings,
    process_fanouts,
    process_fee_scan,
    school_zone,
)
from app.services.ses_provider import SesEmailDeliveryProvider
from app.services.ses_sender_service import READY_TENANT_STATUSES, DnsTxtResolver, SenderService, SesProvisioner

logger = logging.getLogger(__name__)

INVITATION = "EMAIL_VERIFICATION_INVITATION"
REMINDER = "EMAIL_VERIFICATION_REMINDER"
EMAIL_EVENTS = (INVITATION, REMINDER, SCHOOL_EMAIL)
_CATEGORY = NotificationOutbox.payload_json["category"].astext
LEASE = timedelta(seconds=60)
SEND_TIMEOUT = 20
REAL = "REAL"
SIMULATED = "SIMULATED"
# An uncertain real submission is treated as never accepted only after this long without
# any SES evidence, and only once newer SES events prove the event pipeline was working.
UNCERTAIN_WINDOW = timedelta(hours=6)
# How old a sender check may get before the worker repeats it.
SENDER_CHECK_VERIFIED, SENDER_CHECK_OTHER = timedelta(hours=24), timedelta(hours=1)


def live_ses_sending(provider) -> bool:
    """Real SES sending is enabled explicitly and only for the SES adapter."""
    return isinstance(provider, SesEmailDeliveryProvider) and os.environ.get("SES_LIVE_SENDING") == "1"


def in_quiet_hours(settings, now: datetime) -> bool:
    """Whether the school's quiet hours cover this moment. A start after the end crosses midnight."""
    start, end = (settings.quiet_hours_start, settings.quiet_hours_end) if settings else (None, None)
    if not start or not end or start == end:
        return False
    clock = f"{now.astimezone(school_zone(settings)):%H:%M}"
    return start <= clock < end if start < end else clock >= start or clock < end


def verification_message(school_name: str, link: str) -> tuple[str, str, str]:
    """Subject, plain text and HTML for an email ownership verification message."""
    name = " ".join((school_name or "Your school").split())[:150]
    subject = f"Verify your email address for {name}"
    body_text = (
        f"{name} asks you to confirm this email address so the school can send you notifications.\n\n"
        f"Confirm your email address:\n{link}\n\n"
        "The link expires soon and can be used once. If you did not expect this message, you can ignore it."
    )
    safe_name, safe_link = escape(name), escape(link, quote=True)
    body_html = (
        "<!DOCTYPE html><html><body style=\"font-family:Arial,sans-serif;color:#1f2937;line-height:1.5\">"
        f"<p>{safe_name} asks you to confirm this email address so the school can send you notifications.</p>"
        f"<p><a href=\"{safe_link}\" style=\"display:inline-block;padding:10px 18px;background:#1d4ed8;"
        f"color:#ffffff;text-decoration:none;border-radius:4px\">Confirm email address</a></p>"
        f"<p style=\"font-size:13px;color:#4b5563\">Or open this link: {safe_link}</p>"
        "<p style=\"font-size:13px;color:#4b5563\">The link expires soon and can be used once. "
        "If you did not expect this message, you can ignore it.</p></body></html>"
    )
    return subject, body_text, body_html


@dataclass(frozen=True)
class Claim:
    event_id: str
    token: str


class CaptureVerificationLink:
    def __init__(self):
        self.link: str | None = None

    async def send_verification_link(self, *, verification_link: str, **_):
        self.link = verification_link
        return EmailVerificationDispatchResult(False, "PREPARED", "outbox")


async def load_targets(session, school_id: str, event):
    """The invitation and optional reminder an outbox event targets, locked, or (None, None)."""
    empty = (None, None)
    if not isinstance(event.payload_json, dict):
        return empty
    version = event.payload_json.get("schema_version")
    if type(version) is not int or version != 1:
        return empty
    invitation_id = event.payload_json.get("invitation_id")
    if not isinstance(invitation_id, str):
        return empty
    if event.event_type == INVITATION:
        if event.aggregate_type != "email_verification_invitation" or event.aggregate_id != invitation_id:
            return empty
    elif event.event_type == REMINDER:
        reminder_number = event.payload_json.get("reminder_number")
        if (
            event.aggregate_type != "email_verification_reminder"
            or event.aggregate_id != event.payload_json.get("reminder_id")
            or type(reminder_number) is not int
            or reminder_number not in (1, 2)
        ):
            return empty
    else:
        return empty
    invitation = await session.scalar(
        select(EmailVerificationInvitation)
        .where(
            EmailVerificationInvitation.school_id == school_id,
            EmailVerificationInvitation.id == invitation_id,
        )
        .with_for_update()
    )
    if invitation is None or invitation.guardian_profile_id != event.payload_json.get("guardian_profile_id"):
        return empty
    if event.event_type == INVITATION:
        return (invitation, None) if invitation.outbox_id == event.id else empty
    reminder = await session.scalar(
        select(EmailVerificationReminder)
        .where(
            EmailVerificationReminder.school_id == school_id,
            EmailVerificationReminder.id == event.aggregate_id,
            EmailVerificationReminder.outbox_id == event.id,
            EmailVerificationReminder.invitation_id == invitation.id,
            EmailVerificationReminder.normalized_email == invitation.normalized_email,
            EmailVerificationReminder.reminder_number == reminder_number,
        )
        .with_for_update()
    )
    return (invitation, reminder) if reminder is not None else empty


def attempt_address(attempt, invitation) -> str | None:
    """Where an attempt went. Verification emails take it from the invitation, school emails record it."""
    return invitation.normalized_email if invitation else attempt.destination_address


async def apply_suppression(session, school_id, provider_name, notification, attempt,
                            invitation, reminder, evidence, now) -> None:
    """Permanent bounce or complaint: suppress the address for this school and stop its reminders."""
    notification.status = attempt.status = Delivery.SUPPRESSED
    attempt.suppressed_at = attempt.suppressed_at or now
    attempt.error_code = evidence
    await DeliveryOutcomeReconciler.record_suppression(
        session, school_id=school_id, normalized_email=attempt_address(attempt, invitation),
        suppression_type=evidence, reason=evidence, provider_name=provider_name,
        correlation_ref=attempt.id, now=now,
    )
    if invitation is None:
        return
    if reminder:
        if reminder.status != ReminderStatus.CANCELLED:
            reminder.cancelled_at = now
        reminder.status = ReminderStatus.CANCELLED
        reminder.cancel_reason = evidence
    else:
        invitation.delivery_outcome = Delivery.SUPPRESSED
        invitation.failure_reason = evidence
        if invitation.status != "VERIFIED":
            invitation.status = "CANCELLED"
    await session.execute(
        update(EmailVerificationReminder)
        .where(
            EmailVerificationReminder.school_id == school_id,
            EmailVerificationReminder.invitation_id == invitation.id,
            EmailVerificationReminder.status == ReminderStatus.PENDING,
        )
        .values(status=ReminderStatus.CANCELLED, cancel_reason=evidence, cancelled_at=now)
    )


class NotificationOutboxProcessor:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        school_id: str,
        worker_id: str,
        provider: EmailDeliveryProvider | None = None,
        simulation_database: str | None = None,
    ):
        active_school = resolve_active_school_id()
        if not school_id or school_id != active_school:
            raise ValueError("Trusted school context is required")
        if not worker_id or len(worker_id) > 128:
            raise ValueError("Invalid worker ID")
        self.sessions = sessions
        self.school_id = school_id
        self.worker_id = worker_id
        self.provider = provider
        self.simulation_database = simulation_database
        # Only the SES adapter submits real mail; every other provider is a simulation.
        self.provenance = REAL if isinstance(provider, SesEmailDeliveryProvider) else SIMULATED
        self.live = live_ses_sending(provider)
        # Measured at the start of run(), for the worker's log and metrics.
        self.oldest_due_seconds = 0
        self.held = 0

    @asynccontextmanager
    async def _transaction(self):
        if resolve_active_school_id() != self.school_id:
            raise RuntimeError("School context mismatch")
        if not self.live:
            require_configured_provider(self.provider, self.simulation_database)
        elif config.IS_PRODUCTION and not principal_routing_enabled():
            # 02E: production sending requires per-school database principals.
            raise RuntimeError("Live SES sending in production requires database principal routing")
        tenant_id = current_tenant_ctx.get()
        if principal_routing_enabled() and tenant_id is None:
            raise RuntimeError("Tenant identity is required for a scoped worker")
        transaction = (
            principal_session("worker", self.school_id, tenant_id)
            if principal_routing_enabled() else self.sessions.begin()
        )
        async with transaction as session:
            if not self.live:
                await validate_provider_database(session, self.simulation_database)
            if not (await inspect_runtime_db_role(await session.connection())).is_compliant:
                raise RuntimeError("Restricted database role required")
            session.info["tenant_school_id"] = self.school_id
            await apply_pg_tenant_gucs(session, tenant_id, self.school_id)
            yield session

    async def run(self, *, limit: int = 20, stop: Callable[[], bool] = lambda: False) -> int:
        """Send up to limit due emails and return how many were claimed. stop ends it between two emails."""
        if not 1 <= limit <= 100:
            raise ValueError("Batch limit must be between 1 and 100")
        await self.recover(limit=limit)
        if self.provenance == REAL:
            await self.resolve_uncertain(limit=limit)
        room, quiet = await self._send_window()
        claimed = 0
        for _ in range(min(limit, room)):
            if stop():
                break
            claim = await self.claim(quiet=quiet)
            if claim is None:
                break
            claimed += 1
            try:
                submission = await self.prepare(claim)
            except EmailVerificationError:
                async with self._transaction() as session:
                    event = await self._owned(session, claim)
                    if event:
                        self._release(event, Outbox.CANCELLED, "VERIFICATION_INELIGIBLE")
                continue
            if submission is None:
                continue
            async with self._transaction() as session:
                owned = await self._owned(session, claim) is not None
                ready = owned and (self.provenance != REAL or await self._still_ready(session, submission))
            if not owned:
                continue
            if not ready:
                # Sender revoked or recipient suppressed after preparation: nothing was sent.
                result = SubmissionResult(SubmissionStatus.TEMPORARY_FAILURE)
            else:
                try:
                    async with asyncio.timeout(SEND_TIMEOUT):
                        result = await self.provider.submit(submission)
                except Exception:
                    result = SubmissionResult(SubmissionStatus.UNKNOWN)
            if not isinstance(result, SubmissionResult) or not isinstance(result.status, SubmissionStatus):
                result = SubmissionResult(SubmissionStatus.UNKNOWN)
            finalized = await self.finalize(claim, submission.attempt_id, result)
            if not finalized and result.status == SubmissionStatus.ACCEPTED:
                await self.reconcile(submission.attempt_id, SubmissionStatus.ACCEPTED)
            if result.status == SubmissionStatus.ACCEPTED and result.simulated_event:
                await self.reconcile(submission.attempt_id, result.simulated_event)
            if result.halt_pass:
                # The failed message is rescheduled as a retry; the rest stay queued untouched.
                break
        return claimed

    async def produce(self, *, limit: int = 20) -> int:
        """Turn the school's events into messages: notices, receipts, fan-outs and fee reminders."""
        steps = {
            "absences": lambda session: process_absences(session, self.school_id, limit=limit),
            "payments": lambda session: process_payment_confirmations(session, self.school_id, limit=limit),
            "fan-out": lambda session: process_fanouts(session, self.school_id),
            "fee-scan": lambda session: process_fee_scan(session, self.school_id),
        }
        done, failed = 0, []
        async with self._transaction() as session:
            operational, _, _ = await NotificationEligibilityEngine._check_school_operational(
                session, self.school_id
            )
            if not operational:
                return 0
            for name, step in steps.items():
                try:
                    # A savepoint per step: one failing step cannot undo or stop the others.
                    async with session.begin_nested():
                        done += await step(session)
                except Exception as exc:
                    logger.error("Event step failed step=%s school=%s error=%s", name, self.school_id, safe_error(exc))
                    failed.append(name)
        if failed:
            # The other steps are committed. The caller counts the failure and carries on.
            raise RuntimeError(f"Event steps failed: {', '.join(failed)}")
        return done

    async def recheck_senders(self, provisioner: SesProvisioner, resolver: DnsTxtResolver, *, limit: int = 5) -> int:
        """Check sender domains again, so one that lost its DNS proof or SES approval stops sending."""
        sender, identity = SchoolSenderIdentity, SchoolSesIdentity
        in_use = (
            sender.school_id == self.school_id, sender.channel == "EMAIL", sender.is_active.is_(True),
            sender.verification_status != SenderVerificationStatus.REVOKED.value,
        )
        for checked in range(limit):
            async with self._transaction() as session:
                now = await session.scalar(select(func.clock_timestamp()))
                verified = sender.verification_status == SenderVerificationStatus.VERIFIED.value
                domain = await session.scalar(
                    select(identity.id)
                    .join(sender, (sender.ses_identity_id == identity.id) & (sender.school_id == identity.school_id))
                    .where(
                        *in_use, identity.revoked_at.is_(None),
                        or_(
                            identity.readiness_checked_at.is_(None),
                            identity.readiness_checked_at < case(
                                (verified, now - SENDER_CHECK_VERIFIED), else_=now - SENDER_CHECK_OTHER,
                            ),
                        ),
                    )
                    .order_by(identity.readiness_checked_at.nulls_first(), identity.id)
                    .limit(1)
                )
                if domain is None:
                    return checked
                service = SenderService(
                    session, school_id=self.school_id, user_id=None, provisioner=provisioner, resolver=resolver,
                )
                # Every address on the domain shares its fate.
                for found in (await session.scalars(select(sender).where(*in_use, sender.ses_identity_id == domain))).all():
                    before = found.verification_status
                    view = await service.sync(found.id)
                    if view.status == before:
                        continue
                    logger.warning("Sender status changed school=%s from=%s to=%s", self.school_id, before, view.status)
                    await record_audit_log(
                        session, None, "SENDER_STATUS_CHANGED", "SCHOOL_SENDER", view.id, school_id=self.school_id,
                        details={"from": before, "to": view.status, "source": "worker"},
                    )
        return limit

    async def _send_window(self) -> tuple[int, bool]:
        """How many more real emails the school may send now, and whether its quiet hours apply."""
        async with self._transaction() as session:
            settings = await get_settings(session, self.school_id)
            now = await session.scalar(select(func.clock_timestamp()))
            quiet = in_quiet_hours(settings, now)
            if self.provenance != REAL:
                return 100, quiet
            oldest = await session.scalar(select(func.min(NotificationOutbox.available_at)).where(*self._due(quiet)))
            self.oldest_due_seconds = int((now - oldest).total_seconds()) if oldest else 0
            self.held = await session.scalar(
                select(func.count(NotificationOutbox.id)).where(
                    NotificationOutbox.school_id == self.school_id,
                    NotificationOutbox.event_type.in_(EMAIL_EVENTS),
                    NotificationOutbox.status == Outbox.HELD,
                )
            )
            limit = config.SES_SCHOOL_DAILY_LIMIT
            if settings and settings.daily_email_limit is not None:
                limit = min(limit, settings.daily_email_limit)
            sent = await session.scalar(
                select(func.count(NotificationDelivery.id)).where(
                    NotificationDelivery.school_id == self.school_id,
                    NotificationDelivery.provenance == REAL,
                    NotificationDelivery.submission_started_at > now - timedelta(hours=24),
                )
            )
        if sent >= limit:
            logger.warning("School %s reached its 24-hour email limit of %s", self.school_id, limit)
        return max(0, limit - sent), quiet

    def _due(self, quiet: bool) -> list:
        """Which queued emails may go out now."""
        conditions = [
            NotificationOutbox.school_id == self.school_id,
            NotificationOutbox.event_type.in_(EMAIL_EVENTS),
            NotificationOutbox.status == Outbox.PENDING,
            NotificationOutbox.available_at <= func.clock_timestamp(),
        ]
        if quiet:
            # A receipt answers something the parent just did, so only receipts are sent at night.
            conditions.append(or_(NotificationOutbox.event_type != SCHOOL_EMAIL, _CATEGORY == PAYMENT_CONFIRMATION))
        return conditions

    async def claim(self, *, quiet: bool = False) -> Claim | None:
        async with self._transaction() as session:
            while True:
                event = await session.scalar(
                    select(NotificationOutbox)
                    .where(*self._due(quiet))
                    # A large announcement must not hold up an absence alert or a receipt.
                    .order_by(
                        case((_CATEGORY == "ANNOUNCEMENT", 1), else_=0),
                        NotificationOutbox.available_at, NotificationOutbox.id,
                    )
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
                if event is None:
                    return None
                if event.attempt_count >= event.max_attempts:
                    self._release(event, Outbox.FAILED, "ATTEMPTS_EXHAUSTED")
                    await session.flush()
                    continue
                now = await session.scalar(select(func.clock_timestamp()))
                event.status = Outbox.PROCESSING
                event.locked_by = self.worker_id
                event.locked_at = now
                event.lease_expires_at = now + LEASE
                event.claim_token = uuid4().hex
                event.attempt_count += 1
                return Claim(event.id, event.claim_token)

    async def _owned(self, session, claim):
        return await session.scalar(
            select(NotificationOutbox)
            .where(
                NotificationOutbox.school_id == self.school_id,
                NotificationOutbox.id == claim.event_id,
                NotificationOutbox.status == Outbox.PROCESSING,
                NotificationOutbox.claim_token == claim.token,
                NotificationOutbox.lease_expires_at > func.clock_timestamp(),
            )
            .with_for_update()
        )

    @staticmethod
    def _release(event, status, reason=None):
        event.status = status
        event.claim_token = None
        event.lease_expires_at = None
        event.last_error_code = reason
        event.last_error_message = None

    async def _targets(self, session, event):
        return await load_targets(session, self.school_id, event)

    async def _has_revoked_permission(self, session, guardian_id):
        return await session.scalar(
            select(
                select(GuardianPermission.id)
                .join(GuardianRelationship, GuardianRelationship.id == GuardianPermission.guardian_relationship_id)
                .where(
                    GuardianPermission.school_id == self.school_id,
                    GuardianRelationship.school_id == self.school_id,
                    GuardianRelationship.guardian_profile_id == guardian_id,
                    GuardianPermission.permission_code == "RECEIVE_NOTIFICATIONS",
                    GuardianPermission.revoked_at.is_not(None),
                )
                .exists()
            )
        )

    async def prepare(self, claim: Claim) -> EmailSubmission | None:
        async with self._transaction() as session:
            event = await self._owned(session, claim)
            if event is None:
                return None
            if event.attempt_count > event.max_attempts:
                self._release(event, Outbox.FAILED, "ATTEMPTS_EXHAUSTED")
                return None
            latest = await self._latest(session, event.id)
            if latest and latest[1].status == Delivery.PROCESSING:
                return None
            if latest and (latest[1].status != Delivery.FAILED or latest[1].provenance != self.provenance):
                self._release(event, Outbox.HELD, "PREVIOUS_SUBMISSION_UNCERTAIN")
                return None
            if event.event_type == SCHOOL_EMAIL:
                return await self._prepare_school_email(session, event, latest)
            invitation, reminder = await self._targets(session, event)
            if invitation is None:
                self._release(event, Outbox.FAILED, "INVALID_EVENT")
                return None
            if reminder is None and invitation.status == "PROCESSING":
                self._release(event, Outbox.HELD, "PREVIOUS_SUBMISSION_UNCERTAIN")
                return None
            if reminder is None and invitation.status not in {"PENDING", "FAILED"}:
                self._release(event, Outbox.CANCELLED, "INVITATION_INELIGIBLE")
                return None
            now = await session.scalar(select(func.clock_timestamp()))
            if reminder and (
                invitation.status != "SENT" or reminder.status != ReminderStatus.PENDING
                or reminder.scheduled_for > now
            ):
                self._release(event, Outbox.CANCELLED, "REMINDER_INELIGIBLE")
                return None
            settings = await SchoolEmailVerificationConfig.resolve(session, self.school_id)
            email_enabled = await session.scalar(
                select(SchoolNotificationSetting.email_enabled)
                .where(SchoolNotificationSetting.school_id == self.school_id)
            )
            operational, reason, _ = await NotificationEligibilityEngine._check_school_operational(
                session, self.school_id
            )
            if not operational or not email_enabled or not settings.auto_external_dispatch_enabled:
                self._cancel(event, invitation, reminder, reason or "EXTERNAL_DISPATCH_DISABLED", now)
                return None
            if (
                await self._suppressed(session, invitation.normalized_email)
                or await self._has_revoked_permission(session, invitation.guardian_profile_id)
            ):
                self._cancel(event, invitation, reminder, "RECIPIENT_SUPPRESSED", now)
                return None
            sender, failure = await EmailVerificationDispatcher.resolve_dispatch_sender(
                session, self.school_id, invitation
            )
            if failure:
                if failure == "SENDER_IDENTITY_UNVERIFIED":
                    self._release(event, Outbox.FAILED, failure)
                    self._update_target(event, invitation, reminder, Delivery.FAILED, now)
                else:
                    self._cancel(event, invitation, reminder, failure, now)
                return None
            provider_tenant = None
            if self.provenance == REAL:
                provider_tenant = await self._ses_tenant(session, sender)
                if provider_tenant is None:
                    self._release(event, Outbox.FAILED, "SENDER_NOT_READY")
                    self._update_target(event, invitation, reminder, Delivery.FAILED, now)
                    return None
            capture = CaptureVerificationLink()
            challenge = await EmailVerificationService(transport=capture).create_challenge(
                session,
                school_id=self.school_id,
                guardian_profile_id=invitation.guardian_profile_id,
                user_id=invitation.user_id,
                email=invitation.normalized_email,
                issued_via="BULK_DISPATCH",
                cooldown_seconds=0,
                enforce_public_rate_limits=False,
            )
            if capture.link is None:
                raise RuntimeError("Verification challenge was not prepared")
            notification, attempt = await self._open_attempt(
                session, event, latest, sender,
                guardian_profile_id=invitation.guardian_profile_id, recipient_user_id=invitation.user_id,
                body_text="Email ownership verification",
            )
            target = reminder or invitation
            target.status = "PROCESSING"
            target.last_challenge_id = challenge.challenge_id
            await session.flush()
            if reminder is None:
                invitation.delivery_correlation_ref = attempt.id
                invitation.delivery_outcome = Delivery.PENDING
            school_name = await session.scalar(select(School.name).where(School.id == self.school_id))
            subject, body_text, body_html = verification_message(school_name, capture.link)
            return EmailSubmission(
                school_id=self.school_id,
                notification_id=notification.id,
                attempt_id=attempt.id,
                sender=sender.from_email,
                sender_name=sender.display_name,
                destination=invitation.normalized_email,
                subject=subject,
                body_text=body_text,
                body_html=body_html,
                reply_to=sender.reply_to_email,
                provider_tenant=provider_tenant,
            )

    async def _open_attempt(self, session, event, latest, sender, *, destination=None, **content):
        """The event's notification and a new attempt, with the lease extended to cover the send."""
        if latest is not None:
            notification, previous = latest
            number = previous.attempt_number + 1
            for name, value in content.items():
                setattr(notification, name, value)
        else:
            notification = Notification(
                school_id=self.school_id, outbox_id=event.id, event_type=event.event_type,
                recipient_type="GUARDIAN_PROFILE" if content.get("guardian_profile_id") else "USER",
                idempotency_key=f"outbox:{event.id}:EMAIL", **content,
            )
            session.add(notification)
            await session.flush()
            number = 1
        notification.status = Delivery.PROCESSING
        now = await session.scalar(select(func.clock_timestamp()))
        if now >= event.lease_expires_at:
            raise RuntimeError("Lease expired while preparing the email")
        event.lease_expires_at = now + LEASE
        attempt = NotificationDelivery(
            school_id=self.school_id, notification_id=notification.id, channel="EMAIL",
            attempt_number=number, retry_count=number - 1,
            idempotency_key=f"outbox:{event.id}:EMAIL:{number}", destination_address=destination,
            sender_identity_id=sender.id, provider_name=self.provider.name,
            submission_started_at=now, provenance=self.provenance, status=Delivery.PROCESSING,
        )
        session.add(attempt)
        await session.flush()
        return notification, attempt

    async def _prepare_school_email(self, session, event, latest) -> EmailSubmission | None:
        """Write one school email from the current records, or close the event with the reason."""
        now = await session.scalar(select(func.clock_timestamp()))
        operational, reason, _ = await NotificationEligibilityEngine._check_school_operational(
            session, self.school_id
        )
        email = reason or "SCHOOL_INACTIVE"
        if operational:
            try:
                async with session.begin_nested():
                    email = await compose(session, self.school_id, event, now)
            except Exception as exc:
                # Close this one, so a single broken message cannot stop the school's other emails.
                logger.error(
                    "School email not written event=%s school=%s error=%s", event.id, self.school_id, safe_error(exc),
                )
                self._release(event, Outbox.FAILED, "COMPOSE_FAILED")
                return None
        if not isinstance(email, str) and await self._suppressed(session, email.address):
            email = "RECIPIENT_SUPPRESSED"
        if isinstance(email, str):
            self._release(event, Outbox.CANCELLED, email)
            event.processed_at = now
            return None
        sender = await verified_email_sender(session, self.school_id)
        if sender is None:
            self._release(event, Outbox.FAILED, "SENDER_IDENTITY_UNVERIFIED")
            return None
        provider_tenant = None
        if self.provenance == REAL:
            provider_tenant = await self._ses_tenant(session, sender)
            if provider_tenant is None:
                self._release(event, Outbox.FAILED, "SENDER_NOT_READY")
                return None
        notification, attempt = await self._open_attempt(
            session, event, latest, sender, destination=email.address,
            guardian_profile_id=email.guardian_profile_id, recipient_user_id=email.user_id,
            student_id=email.student_id, template_id=email.template_id,
            subject=email.subject, body_text=email.body_text,
            metadata_json={"template": email.template.code, "category": email.template.category},
        )
        return EmailSubmission(
            school_id=self.school_id,
            notification_id=notification.id,
            attempt_id=attempt.id,
            sender=sender.from_email,
            sender_name=sender.display_name,
            destination=email.address,
            subject=email.subject,
            body_text=email.body_text,
            body_html=email.body_html,
            reply_to=sender.reply_to_email,
            provider_tenant=provider_tenant,
        )

    async def _suppressed(self, session, address: str) -> bool:
        return await session.scalar(
            select(EmailSuppression.id).where(
                EmailSuppression.school_id == self.school_id,
                EmailSuppression.normalized_email == address,
                EmailSuppression.is_active.is_(True),
            ).limit(1)
        ) is not None

    async def _ses_tenant(self, session, sender) -> str | None:
        """The SES tenant name when this sender is ready in the provider's account, else None."""
        if sender.ses_identity_id is None:
            return None
        settings = self.provider.settings
        return await session.scalar(
            select(SchoolSesBinding.tenant_name)
            .join(
                SchoolSesIdentity,
                (SchoolSesIdentity.binding_id == SchoolSesBinding.id)
                & (SchoolSesIdentity.school_id == SchoolSesBinding.school_id),
            )
            .where(
                SchoolSesIdentity.school_id == self.school_id,
                SchoolSesIdentity.id == sender.ses_identity_id,
                SchoolSesIdentity.revoked_at.is_(None),
                SchoolSesIdentity.ownership_verified_at.is_not(None),
                SchoolSesIdentity.associated_at.is_not(None),
                SchoolSesBinding.is_active.is_(True),
                SchoolSesBinding.sending_status.in_(READY_TENANT_STATUSES),
                SchoolSesBinding.aws_account_id == settings.expected_account_id,
                SchoolSesBinding.region == settings.region,
                SchoolSesBinding.configuration_set_name == settings.configuration_set,
            )
        )

    async def _still_ready(self, session, submission: EmailSubmission) -> bool:
        """Recheck the attempt's sender and the recipient immediately before a real submission."""
        sender = await session.scalar(
            select(SchoolSenderIdentity)
            .join(
                NotificationDelivery,
                (NotificationDelivery.sender_identity_id == SchoolSenderIdentity.id)
                & (NotificationDelivery.school_id == SchoolSenderIdentity.school_id),
            )
            .where(
                NotificationDelivery.school_id == self.school_id,
                NotificationDelivery.id == submission.attempt_id,
                SchoolSenderIdentity.is_active.is_(True),
                SchoolSenderIdentity.verification_status == SenderVerificationStatus.VERIFIED.value,
            )
        )
        if sender is None or await self._ses_tenant(session, sender) != submission.provider_tenant:
            return False
        return not await self._suppressed(session, submission.destination)

    async def _latest(self, session, event_id):
        return (
            await session.execute(
                select(Notification, NotificationDelivery)
                .join(
                    NotificationDelivery,
                    (NotificationDelivery.notification_id == Notification.id)
                    & (NotificationDelivery.school_id == Notification.school_id),
                )
                .where(Notification.school_id == self.school_id, Notification.outbox_id == event_id)
                .where(NotificationDelivery.channel == "EMAIL")
                .order_by(NotificationDelivery.attempt_number.desc())
                .limit(1)
            )
        ).first()

    def _cancel(self, event, invitation, reminder, reason, now):
        self._release(event, Outbox.CANCELLED, reason)
        if reminder:
            reminder.status = ReminderStatus.CANCELLED
            reminder.cancel_reason = reason
            reminder.cancelled_at = now
        elif reason == "ALREADY_VERIFIED":
            invitation.status = "VERIFIED"
            invitation.verified_at = invitation.verified_at or now
        else:
            invitation.status = "CANCELLED"
            invitation.failure_reason = reason

    async def finalize(self, claim: Claim, attempt_id: str, result: SubmissionResult) -> bool:
        async with self._transaction() as session:
            event = await self._owned(session, claim)
            if event is None:
                return False
            latest = await self._latest(session, event.id)
            if latest is None:
                return False
            notification, attempt = latest
            if (
                attempt.id != attempt_id or attempt.provenance != self.provenance
                or attempt.provider_name != self.provider.name or attempt.status != Delivery.PROCESSING
            ):
                return False
            invitation, reminder = await self._targets(session, event)
            now = await session.scalar(select(func.clock_timestamp()))
            if result.status == SubmissionStatus.ACCEPTED:
                attempt.provider_message_id = (
                    result.message_id if self.provenance == REAL else f"simulated:{attempt.id}"
                )
                attempt.provider_accepted_at = now
                attempt.dispatched_at = now
                attempt.status = Delivery.ACCEPTED_BY_PROVIDER
                event.processed_at = now
                self._release(event, Outbox.PROCESSED)
            elif result.status == SubmissionStatus.UNKNOWN:
                attempt.status = Delivery.UNKNOWN_OUTCOME
                self._release(event, Outbox.HELD, SubmissionStatus.UNKNOWN)
            else:
                attempt.status = Delivery.FAILED
                attempt.failed_at = now
                attempt.error_code = result.status
                retries = await session.scalar(
                    select(SchoolNotificationSetting.max_retries)
                    .where(SchoolNotificationSetting.school_id == self.school_id)
                )
                if (
                    result.status in {SubmissionStatus.TEMPORARY_FAILURE, SubmissionStatus.RATE_LIMITED}
                    and event.attempt_count < event.max_attempts
                    and attempt.attempt_number <= (3 if retries is None else retries)
                ):
                    ceiling = min(3600, 30 * 2 ** min(7, attempt.retry_count))
                    delay = max(uniform(ceiling / 2, ceiling), result.retry_after_seconds)
                    event.available_at = now + timedelta(seconds=delay)
                    attempt.next_retry_at = event.available_at
                    self._release(event, Outbox.PENDING, result.status)
                else:
                    reason = (
                        "ATTEMPTS_EXHAUSTED" if result.status in {
                            SubmissionStatus.TEMPORARY_FAILURE, SubmissionStatus.RATE_LIMITED,
                        } else result.status
                    )
                    self._release(event, Outbox.FAILED, reason)
            notification.status = attempt.status
            self._update_target(event, invitation, reminder, attempt.status, now)
            return True

    @staticmethod
    def _update_target(event, invitation, reminder, delivery_status, now):
        target = reminder or invitation
        if target is None or target.status in {"VERIFIED", "CANCELLED", "SKIPPED"}:
            return
        if delivery_status in {Delivery.ACCEPTED_BY_PROVIDER, Delivery.DELIVERED}:
            target.status = "SENT"
            if reminder:
                reminder.sent_at = reminder.sent_at or now
            else:
                invitation.dispatched_at = invitation.dispatched_at or now
                invitation.provider_accepted_at = invitation.provider_accepted_at or now
                invitation.failure_reason = None
        elif delivery_status == Delivery.UNKNOWN_OUTCOME:
            target.status = "PROCESSING"
        elif event.status == Outbox.PENDING:
            target.status = "PENDING"
        else:
            target.status = "FAILED"
            if reminder:
                reminder.cancel_reason = event.last_error_code
            else:
                invitation.failure_reason = event.last_error_code
        if invitation and reminder is None:
            invitation.delivery_outcome = delivery_status

    async def recover(self, *, limit: int = 20) -> int:
        if not 1 <= limit <= 100:
            raise ValueError("Recovery limit must be between 1 and 100")
        async with self._transaction() as session:
            events = (
                await session.scalars(
                    select(NotificationOutbox)
                    .where(
                        NotificationOutbox.school_id == self.school_id,
                        NotificationOutbox.event_type.in_(EMAIL_EVENTS),
                        NotificationOutbox.status == Outbox.PROCESSING,
                        or_(NotificationOutbox.lease_expires_at.is_(None),
                            NotificationOutbox.lease_expires_at <= func.clock_timestamp()),
                    )
                    .order_by(NotificationOutbox.lease_expires_at.nulls_first(), NotificationOutbox.id)
                    .limit(limit)
                    .with_for_update(skip_locked=True)
                )
            ).all()
            now = await session.scalar(select(func.clock_timestamp()))
            for event in events:
                latest = await self._latest(session, event.id)
                if latest and latest[1].status == Delivery.PROCESSING:
                    notification, attempt = latest
                    notification.status = attempt.status = Delivery.UNKNOWN_OUTCOME
                    self._release(event, Outbox.HELD, SubmissionStatus.UNKNOWN)
                    invitation, reminder = await self._targets(session, event)
                    self._update_target(event, invitation, reminder, Delivery.UNKNOWN_OUTCOME, now)
                elif latest and latest[1].status in {
                    Delivery.ACCEPTED_BY_PROVIDER, Delivery.DELIVERED, Delivery.SUPPRESSED,
                }:
                    event.processed_at = now
                    self._release(event, Outbox.PROCESSED)
                elif event.claim_token is None or latest and latest[1].status == Delivery.UNKNOWN_OUTCOME:
                    self._release(event, Outbox.HELD, "PREVIOUS_SUBMISSION_UNCERTAIN")
                elif event.attempt_count >= event.max_attempts:
                    self._release(event, Outbox.FAILED, "ATTEMPTS_EXHAUSTED")
                else:
                    self._release(event, Outbox.PENDING)
            return len(events)

    async def resolve_uncertain(self, *, limit: int = 20) -> int:
        """Release HELD real submissions that SES provably never accepted.

        SES publishes a Send event for every accepted message in the configuration set. An
        attempt with no receipt after UNCERTAIN_WINDOW, in a school whose later SES events
        show the event pipeline was working, is recorded as not accepted and retried.
        """
        async with self._transaction() as session:
            now = await session.scalar(select(func.clock_timestamp()))
            receipt = SesEventReceipt
            attempt_has_receipt = (
                select(receipt.id)
                .where(receipt.school_id == self.school_id, receipt.notification_delivery_id == NotificationDelivery.id)
                .exists()
            )
            pipeline_proven = (
                select(receipt.id)
                .where(
                    receipt.school_id == self.school_id,
                    receipt.received_at > NotificationDelivery.submission_started_at + UNCERTAIN_WINDOW,
                )
                .exists()
            )
            rows = (
                await session.execute(
                    select(NotificationOutbox, Notification, NotificationDelivery)
                    .join(Notification, (Notification.outbox_id == NotificationOutbox.id)
                          & (Notification.school_id == NotificationOutbox.school_id))
                    .join(NotificationDelivery, (NotificationDelivery.notification_id == Notification.id)
                          & (NotificationDelivery.school_id == Notification.school_id))
                    .where(
                        NotificationOutbox.school_id == self.school_id,
                        NotificationOutbox.event_type.in_(EMAIL_EVENTS),
                        NotificationOutbox.status == Outbox.HELD,
                        NotificationDelivery.channel == "EMAIL",
                        NotificationDelivery.status == Delivery.UNKNOWN_OUTCOME,
                        NotificationDelivery.provenance == REAL,
                        NotificationDelivery.provider_name == self.provider.name,
                        NotificationDelivery.provider_message_id.is_(None),
                        NotificationDelivery.submission_started_at < now - UNCERTAIN_WINDOW,
                        ~attempt_has_receipt,
                        pipeline_proven,
                    )
                    .order_by(NotificationDelivery.submission_started_at, NotificationDelivery.id)
                    .limit(limit)
                    .with_for_update(of=NotificationOutbox, skip_locked=True)
                )
            ).all()
            resolved = 0
            for event, notification, attempt in rows:
                latest = await self._latest(session, event.id)
                if latest is None or latest[1].id != attempt.id:
                    continue
                invitation, reminder = await self._targets(session, event)
                notification.status = attempt.status = Delivery.FAILED
                attempt.failed_at = now
                attempt.error_code = "NOT_ACCEPTED_NO_EVIDENCE"
                if event.attempt_count < event.max_attempts:
                    event.available_at = now
                    self._release(event, Outbox.PENDING, "NOT_ACCEPTED_NO_EVIDENCE")
                else:
                    self._release(event, Outbox.FAILED, "ATTEMPTS_EXHAUSTED")
                self._update_target(event, invitation, reminder, Delivery.FAILED, now)
                resolved += 1
            return resolved

    async def reconcile(self, attempt_id: str, evidence: DeliveryEvent | SubmissionStatus) -> bool:
        if not isinstance(evidence, DeliveryEvent) and evidence is not SubmissionStatus.ACCEPTED:
            raise ValueError("Invalid delivery evidence")
        async with self._transaction() as session:
            event = await session.scalar(
                select(NotificationOutbox)
                .join(Notification, (Notification.outbox_id == NotificationOutbox.id)
                      & (Notification.school_id == NotificationOutbox.school_id))
                .join(NotificationDelivery, (NotificationDelivery.notification_id == Notification.id)
                      & (NotificationDelivery.school_id == Notification.school_id))
                .where(
                    NotificationOutbox.school_id == self.school_id,
                    NotificationDelivery.id == attempt_id,
                    NotificationDelivery.provider_name == self.provider.name,
                    NotificationDelivery.provenance == self.provenance,
                )
                .with_for_update(of=NotificationOutbox)
            )
            if event is None:
                return False
            notification, attempt = await self._latest(session, event.id)
            now = await session.scalar(select(func.clock_timestamp()))
            expired_submission = (
                attempt.status == Delivery.PROCESSING
                and event.lease_expires_at is not None
                and event.lease_expires_at <= now
            )
            if attempt.id != attempt_id or (not expired_submission and attempt.status not in {
                Delivery.ACCEPTED_BY_PROVIDER, Delivery.DELIVERED,
                Delivery.SUPPRESSED, Delivery.UNKNOWN_OUTCOME,
            }):
                return False
            if attempt.status == Delivery.SUPPRESSED:
                return True
            invitation, reminder = await self._targets(session, event)
            if invitation is None and event.event_type != SCHOOL_EMAIL:
                return False
            attempt.provider_accepted_at = attempt.provider_accepted_at or now
            attempt.provider_message_id = attempt.provider_message_id or (
                f"simulated:{attempt.id}" if self.provenance == SIMULATED else None
            )
            event.processed_at = event.processed_at or now
            self._release(event, Outbox.PROCESSED)
            if evidence is SubmissionStatus.ACCEPTED:
                if attempt.status != Delivery.DELIVERED:
                    notification.status = attempt.status = Delivery.ACCEPTED_BY_PROVIDER
                    self._update_target(event, invitation, reminder, attempt.status, now)
            elif evidence == DeliveryEvent.DELIVERED:
                notification.status = attempt.status = Delivery.DELIVERED
                attempt.delivered_at = attempt.delivered_at or now
                self._update_target(event, invitation, reminder, Delivery.DELIVERED, now)
            else:
                await apply_suppression(
                    session, self.school_id, self.provider.name, notification, attempt,
                    invitation, reminder, evidence, now,
                )
            return True
