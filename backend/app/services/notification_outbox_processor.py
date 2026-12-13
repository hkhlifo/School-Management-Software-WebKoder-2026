"""Bounded, single-school transactional outbox processing."""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from random import uniform
from uuid import uuid4

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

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
)
from app.models.student_lifecycle import GuardianPermission, GuardianRelationship
from app.services.bulk_email_verification_service import (
    DeliveryOutcomeReconciler,
    EmailVerificationDispatcher,
    SchoolEmailVerificationConfig,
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

INVITATION = "EMAIL_VERIFICATION_INVITATION"
REMINDER = "EMAIL_VERIFICATION_REMINDER"
LEASE = timedelta(seconds=60)
SEND_TIMEOUT = 20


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

    @asynccontextmanager
    async def _transaction(self):
        if resolve_active_school_id() != self.school_id:
            raise RuntimeError("School context mismatch")
        require_configured_provider(self.provider, self.simulation_database)
        tenant_id = current_tenant_ctx.get()
        if principal_routing_enabled() and tenant_id is None:
            raise RuntimeError("Tenant identity is required for a scoped worker")
        transaction = (
            principal_session("worker", self.school_id, tenant_id)
            if principal_routing_enabled() else self.sessions.begin()
        )
        async with transaction as session:
            await validate_provider_database(session, self.simulation_database)
            if not (await inspect_runtime_db_role(await session.connection())).is_compliant:
                raise RuntimeError("Restricted database role required")
            session.info["tenant_school_id"] = self.school_id
            await apply_pg_tenant_gucs(session, tenant_id, self.school_id)
            yield session

    async def run(self, *, limit: int = 20) -> int:
        if not 1 <= limit <= 100:
            raise ValueError("Batch limit must be between 1 and 100")
        await self.recover(limit=limit)
        claimed = 0
        for _ in range(limit):
            claim = await self.claim()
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
                if await self._owned(session, claim) is None:
                    continue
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
        return claimed

    async def claim(self) -> Claim | None:
        async with self._transaction() as session:
            while True:
                event = await session.scalar(
                    select(NotificationOutbox)
                    .where(
                        NotificationOutbox.school_id == self.school_id,
                        NotificationOutbox.event_type.in_([INVITATION, REMINDER]),
                        NotificationOutbox.status == Outbox.PENDING,
                        NotificationOutbox.available_at <= func.clock_timestamp(),
                    )
                    .order_by(NotificationOutbox.available_at, NotificationOutbox.id)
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
                EmailVerificationInvitation.school_id == self.school_id,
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
                EmailVerificationReminder.school_id == self.school_id,
                EmailVerificationReminder.id == event.aggregate_id,
                EmailVerificationReminder.outbox_id == event.id,
                EmailVerificationReminder.invitation_id == invitation.id,
                EmailVerificationReminder.normalized_email == invitation.normalized_email,
                EmailVerificationReminder.reminder_number == reminder_number,
            )
            .with_for_update()
        )
        return (invitation, reminder) if reminder is not None else empty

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
            if latest and (latest[1].status != Delivery.FAILED or latest[1].provenance != "SIMULATED"):
                self._release(event, Outbox.HELD, "PREVIOUS_SUBMISSION_UNCERTAIN")
                return None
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
            suppression = await session.scalar(
                select(EmailSuppression.id).where(
                    EmailSuppression.school_id == self.school_id,
                    EmailSuppression.normalized_email == invitation.normalized_email,
                    EmailSuppression.is_active.is_(True),
                )
            )
            if suppression or await self._has_revoked_permission(session, invitation.guardian_profile_id):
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
            if latest is not None:
                notification, previous = latest
                number = previous.attempt_number + 1
            else:
                notification = Notification(
                    school_id=self.school_id, outbox_id=event.id, event_type=event.event_type,
                    guardian_profile_id=invitation.guardian_profile_id, recipient_user_id=invitation.user_id,
                    recipient_type="GUARDIAN_PROFILE" if invitation.guardian_profile_id else "USER",
                    idempotency_key=f"outbox:{event.id}:EMAIL",
                    body_text="Email ownership verification",
                )
                session.add(notification)
                await session.flush()
                number = 1
            notification.status = Delivery.PROCESSING
            now = await session.scalar(select(func.clock_timestamp()))
            if now >= event.lease_expires_at:
                raise RuntimeError("Lease expired while preparing verification")
            event.lease_expires_at = now + LEASE
            attempt = NotificationDelivery(
                school_id=self.school_id, notification_id=notification.id, channel="EMAIL",
                attempt_number=number, retry_count=number - 1,
                idempotency_key=f"outbox:{event.id}:EMAIL:{number}",
                sender_identity_id=sender.id, provider_name=self.provider.name,
                submission_started_at=now, provenance="SIMULATED", status=Delivery.PROCESSING,
            )
            session.add(attempt)
            target = reminder or invitation
            target.status = "PROCESSING"
            target.last_challenge_id = challenge.challenge_id
            await session.flush()
            if reminder is None:
                invitation.delivery_correlation_ref = attempt.id
                invitation.delivery_outcome = Delivery.PENDING
            return EmailSubmission(
                school_id=self.school_id,
                notification_id=notification.id,
                attempt_id=attempt.id,
                sender=sender.from_email,
                destination=invitation.normalized_email,
                subject="Verify your email address",
                body_text=f"Confirm your email address using this link:\n{capture.link}",
                reply_to=sender.reply_to_email,
            )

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
                attempt.id != attempt_id or attempt.provenance != "SIMULATED"
                or attempt.provider_name != self.provider.name or attempt.status != Delivery.PROCESSING
            ):
                return False
            invitation, reminder = await self._targets(session, event)
            now = await session.scalar(select(func.clock_timestamp()))
            if result.status == SubmissionStatus.ACCEPTED:
                attempt.provider_message_id = f"simulated:{attempt.id}"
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
                        NotificationOutbox.event_type.in_([INVITATION, REMINDER]),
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
                    NotificationDelivery.provenance == "SIMULATED",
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
            if invitation is None:
                return False
            attempt.provider_accepted_at = attempt.provider_accepted_at or now
            attempt.provider_message_id = attempt.provider_message_id or f"simulated:{attempt.id}"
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
                notification.status = attempt.status = Delivery.SUPPRESSED
                attempt.suppressed_at = now
                attempt.error_code = evidence
                await DeliveryOutcomeReconciler.record_suppression(
                    session, school_id=self.school_id, normalized_email=invitation.normalized_email,
                    suppression_type=evidence, reason=evidence, provider_name=self.provider.name,
                    correlation_ref=attempt.id, now=now,
                )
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
                        EmailVerificationReminder.school_id == self.school_id,
                        EmailVerificationReminder.invitation_id == invitation.id,
                        EmailVerificationReminder.status == ReminderStatus.PENDING,
                    )
                    .values(status=ReminderStatus.CANCELLED, cancel_reason=evidence, cancelled_at=now)
                )
            return True
