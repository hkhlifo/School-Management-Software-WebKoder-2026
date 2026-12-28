"""
Secure Email Ownership Verification Service (Component 02D.1).

Implements cryptographically random single-use email confirmation challenges,
SHA-256 digest-only persistence, fail-closed rate limiting and resend cooldown,
trusted confirmation link construction, email change revocation, and an
explicit transport abstraction that never fakes email delivery.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import logging
import os
import secrets
from typing import Optional, Protocol
from urllib.parse import quote, urlparse

from fastapi import HTTPException, status
from sqlalchemy import and_, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import config as app_config
from app.core.tenant_context import current_tenant_ctx, resolve_active_school_id
from app.models.email_verification import (
    DeliveryOutcomeState,
    EmailSuppression,
    EmailVerificationChallenge,
    EmailVerificationInvitation,
    EmailVerificationStatus,
    GuardianEmailVerification,
    InvitationStatus,
    generate_evinv_id,
)
from app.models.notifications import NotificationOutbox, OutboxStatus, generate_nout_id
from app.models.student_lifecycle import GuardianProfile
from app.models.user import User
from app.services.notification_recipient_resolver import (
    normalize_email,
    validate_email_address,
)
from app.services.student_rate_limit import StudentRateLimitService

logger = logging.getLogger(__name__)


class EmailVerificationError(HTTPException):
    """Domain error for email verification operations."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        retry_after: Optional[int] = None,
    ) -> None:
        headers = {"Retry-After": str(retry_after)} if retry_after is not None else None
        payload = {"error": code, "message": message}
        if retry_after is not None:
            payload["retry_after"] = retry_after
        super().__init__(status_code=status_code, detail=payload, headers=headers)
        self.code = code
        self.message = message
        self.retry_after = retry_after


@dataclass(frozen=True)
class EmailVerificationDispatchResult:
    """Safe transport outcome metadata; never contains raw tokens or URLs."""

    dispatched: bool
    status: str
    provider: str
    message_id: Optional[str] = None
    error_code: Optional[str] = None


class EmailVerificationTransport(Protocol):
    """Provider-agnostic interface for future email verification link delivery (e.g., SES)."""

    async def send_verification_link(
        self,
        *,
        school_id: str,
        recipient_email: str,
        verification_link: str,
        expires_at: datetime,
        verification_id: str,
        challenge_id: str,
    ) -> EmailVerificationDispatchResult:
        ...


class UnconfiguredEmailVerificationTransport:
    """Default safe transport when no email provider (such as SES) is configured.

    Never pretends an email was sent and never leaks raw verification tokens or URLs.
    """

    async def send_verification_link(
        self,
        *,
        school_id: str,
        recipient_email: str,
        verification_link: str,
        expires_at: datetime,
        verification_id: str,
        challenge_id: str,
    ) -> EmailVerificationDispatchResult:
        logger.info(
            "Email verification delivery unavailable: no transport configured "
            "(school_id=%s, verification_id=%s, challenge_id=%s).",
            school_id,
            verification_id,
            challenge_id,
        )
        return EmailVerificationDispatchResult(
            dispatched=False,
            status="DELIVERY_UNAVAILABLE",
            provider="unconfigured",
            error_code="EMAIL_DELIVERY_NOT_CONFIGURED",
        )


@dataclass(frozen=True)
class VerificationChallengeCreated:
    """Safe metadata returned after challenge creation; never exposes raw token."""

    school_id: str
    verification_id: str
    challenge_id: Optional[str]  # None when queued: the outbox mints the challenge at send time.
    status: str
    expires_at: Optional[datetime]
    delivery_dispatched: bool
    delivery_status: str
    delivery_provider: str


@dataclass(frozen=True)
class VerificationPreviewResult:
    """Safe public read-only preview state for GET confirmation page."""

    valid: bool
    status: str
    expires_at: Optional[datetime] = None


@dataclass(frozen=True)
class VerificationConfirmResult:
    """Safe public confirmation outcome for POST confirmation action."""

    verified: bool
    status: str
    verified_at: Optional[datetime] = None


@dataclass(frozen=True)
class VerificationStatusSummary:
    """Read-only status metadata for authorized verification checks."""

    school_id: str
    verification_id: Optional[str]
    status: str
    verified_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    revoked_reason: Optional[str] = None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _require_explicit_school_id(school_id: Optional[str]) -> str:
    clean = (school_id or "").strip()
    bound_tenant_uuid = current_tenant_ctx.get()
    active_school = resolve_active_school_id()
    if not clean or (clean.lower() == "sch-main" and bound_tenant_uuid is None):
        raise EmailVerificationError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_TENANT_CONTEXT",
            message="Explicit school tenant context is required for email verification.",
        )

    has_ctx = bound_tenant_uuid is not None or (
        active_school is not None and active_school.strip().lower() != "sch-main"
    )
    if has_ctx and active_school and (
        active_school.strip().lower() != "sch-main" or bound_tenant_uuid is not None
    ):
        if clean != active_school.strip():
            raise EmailVerificationError(
                status_code=status.HTTP_403_FORBIDDEN,
                code="CROSS_TENANT_DENIED",
                message="Cross-tenant email verification request rejected.",
            )
    return clean


class EmailVerificationService:
    """Service managing email verification state, challenges, and lifecycle hooks."""

    def __init__(self, transport: Optional[EmailVerificationTransport] = None) -> None:
        self.transport: EmailVerificationTransport = (
            transport if transport is not None else UnconfiguredEmailVerificationTransport()
        )

    @staticmethod
    def generate_raw_token() -> str:
        """Generate a >=256-bit cryptographically random URL-safe verification token."""
        return secrets.token_urlsafe(32)

    @staticmethod
    def hash_token(raw_token: str) -> str:
        """Return lowercase SHA-256 hex digest of a raw verification token."""
        if not raw_token or not isinstance(raw_token, str):
            return ""
        return hashlib.sha256(raw_token.strip().encode("utf-8")).hexdigest()

    @staticmethod
    def resolve_trusted_base_url(base_url: Optional[str] = None) -> str:
        """Resolve and strictly validate configured confirmation base URL (never Host header)."""
        raw = (
            base_url
            if base_url is not None
            else (
                os.getenv("EMAIL_VERIFICATION_BASE_URL")
                or app_config.EMAIL_VERIFICATION_BASE_URL
            )
        )
        candidate = (raw or "").strip().rstrip("/")
        parsed = urlparse(candidate)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise EmailVerificationError(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                code="INVALID_VERIFICATION_BASE_URL",
                message="Trusted email verification base URL is misconfigured.",
            )
        if app_config.IS_PRODUCTION and parsed.scheme != "https":
            raise EmailVerificationError(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                code="INSECURE_VERIFICATION_BASE_URL",
                message="HTTPS is required for email verification links in production.",
            )
        clean_path = parsed.path.rstrip("/")
        return f"{parsed.scheme}://{parsed.netloc}{clean_path}"

    @classmethod
    def build_verification_link(cls, raw_token: str, *, base_url: Optional[str] = None) -> str:
        """Build confirmation URL exclusively from trusted config base URL."""
        trusted_base = cls.resolve_trusted_base_url(base_url=base_url)
        encoded_token = quote(raw_token, safe="")
        return f"{trusted_base}/verify-email#token={encoded_token}"

    async def create_challenge(
        self,
        session: AsyncSession,
        *,
        school_id: str,
        guardian_profile_id: Optional[str] = None,
        user_id: Optional[str] = None,
        email: str,
        issued_by_user_id: Optional[str] = None,
        issued_via: str = "ADMIN",
        client_ip: Optional[str] = None,
        base_url: Optional[str] = None,
        ttl_hours: Optional[int] = None,
        cooldown_seconds: Optional[int] = None,
        enforce_public_rate_limits: bool = True,
        queue_delivery: bool = False,
    ) -> VerificationChallengeCreated:
        """Issue a single-use expiring verification challenge and invoke configured transport.

        With queue_delivery, the request is handed to the notification outbox instead, which
        mints the challenge and sends through the school's SES identity after commit.
        """
        clean_school_id = _require_explicit_school_id(school_id)
        clean_gp_id = guardian_profile_id.strip() if guardian_profile_id else None
        clean_user_id = user_id.strip() if user_id else None

        if not clean_gp_id and not clean_user_id:
            raise EmailVerificationError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="TARGET_IDENTITY_REQUIRED",
                message="Either guardian_profile_id or user_id is required.",
            )

        norm_email, email_err = validate_email_address(email)
        if norm_email is None:
            raise EmailVerificationError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code=email_err or "EMAIL_INVALID",
                message="Target email address is invalid or unsupported for verification.",
            )

        # 1. Verify target identity exists in this exact school and owns the registered email.
        registered_emails: set[str] = set()
        if clean_gp_id:
            gp_row = (
                await session.execute(
                    select(
                        GuardianProfile.id,
                        GuardianProfile.user_id,
                        GuardianProfile.relationship_contact_email,
                    ).where(
                        GuardianProfile.id == clean_gp_id,
                        GuardianProfile.school_id == clean_school_id,
                    )
                )
            ).first()
            if gp_row is None:
                raise EmailVerificationError(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="GUARDIAN_NOT_FOUND",
                    message="Guardian profile not found in this school.",
                )
            gp_email_norm = normalize_email(gp_row.relationship_contact_email)
            if gp_email_norm:
                registered_emails.add(gp_email_norm)
            effective_uid = clean_user_id or gp_row.user_id
            if gp_row.user_id and clean_user_id and gp_row.user_id != clean_user_id:
                raise EmailVerificationError(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    code="IDENTITY_MISMATCH",
                    message="Provided user_id does not match guardian profile.",
                )
            if effective_uid:
                u_row = (
                    await session.execute(
                        select(User.id, User.email).where(
                            User.id == effective_uid,
                            User.school_id == clean_school_id,
                        )
                    )
                ).first()
                if u_row is None:
                    raise EmailVerificationError(
                        status_code=status.HTTP_404_NOT_FOUND,
                        code="USER_NOT_FOUND",
                        message="Linked user account not found in this school.",
                    )
                clean_user_id = u_row.id
                if not gp_email_norm:
                    u_email_norm = normalize_email(u_row.email)
                    if u_email_norm:
                        registered_emails.add(u_email_norm)
        elif clean_user_id:
            u_row = (
                await session.execute(
                    select(User.id, User.email).where(
                        User.id == clean_user_id,
                        User.school_id == clean_school_id,
                    )
                )
            ).first()
            if u_row is None:
                raise EmailVerificationError(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="USER_NOT_FOUND",
                    message="User account not found in this school.",
                )
            u_email_norm = normalize_email(u_row.email)
            if u_email_norm:
                registered_emails.add(u_email_norm)

        if norm_email not in registered_emails:
            raise EmailVerificationError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="EMAIL_NOT_REGISTERED_TO_GUARDIAN",
                message="Email verification can only be issued for the guardian's registered email.",
            )

        # 2. Enforce resend cooldown (database-backed per identity + email).
        effective_cooldown = (
            cooldown_seconds
            if cooldown_seconds is not None
            else app_config.EMAIL_VERIFICATION_RESEND_COOLDOWN_SECONDS
        )
        now = _utcnow()

        if clean_gp_id:
            ver_query = select(GuardianEmailVerification).where(
                GuardianEmailVerification.school_id == clean_school_id,
                GuardianEmailVerification.guardian_profile_id == clean_gp_id,
                GuardianEmailVerification.normalized_email == norm_email,
            )
        else:
            ver_query = select(GuardianEmailVerification).where(
                GuardianEmailVerification.school_id == clean_school_id,
                GuardianEmailVerification.user_id == clean_user_id,
                GuardianEmailVerification.guardian_profile_id.is_(None),
                GuardianEmailVerification.normalized_email == norm_email,
            )
        verification = (await session.execute(ver_query)).scalar_one_or_none()

        if verification is not None and effective_cooldown > 0:
            latest_created_at = (
                await session.execute(
                    select(EmailVerificationChallenge.created_at)
                    .where(
                        EmailVerificationChallenge.school_id == clean_school_id,
                        EmailVerificationChallenge.verification_id == verification.id,
                    )
                    .order_by(EmailVerificationChallenge.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if latest_created_at is not None:
                if latest_created_at.tzinfo is None:
                    latest_created_at = latest_created_at.replace(tzinfo=timezone.utc)
                elapsed = (now - latest_created_at).total_seconds()
                if elapsed < effective_cooldown:
                    wait_sec = max(1, int(effective_cooldown - elapsed + 0.999))
                    raise EmailVerificationError(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        code="RESEND_COOLDOWN_ACTIVE",
                        message="Please wait before requesting another verification email.",
                        retry_after=wait_sec,
                    )

        # 3. Enforce multi-layer rate limits (guardian identity, school, IP) before minting token.
        if enforce_public_rate_limits:
            identity_key = clean_gp_id or clean_user_id or "unknown"
            await StudentRateLimitService.enforce_and_increment(
                "EMAIL_VERIFY_GUARDIAN",
                message="Too many verification requests for this guardian. Please try again later.",
                school_id=clean_school_id,
                identity=f"{identity_key}:{norm_email}",
            )
            await StudentRateLimitService.enforce_and_increment(
                "EMAIL_VERIFY_SCHOOL",
                message="School email verification rate limit reached. Please try again later.",
                school_id=clean_school_id,
            )
            if client_ip:
                await StudentRateLimitService.enforce_and_increment(
                    "EMAIL_VERIFY_IP",
                    message="Too many verification requests from this network. Please try again later.",
                    ip=client_ip,
                )

        # 4. Upsert verification record and invalidate previous unconsumed challenges.
        if verification is None:
            verification = GuardianEmailVerification(
                school_id=clean_school_id,
                guardian_profile_id=clean_gp_id,
                user_id=clean_user_id,
                normalized_email=norm_email,
                status=EmailVerificationStatus.PENDING.value,
            )
            session.add(verification)
            await session.flush()
        else:
            if verification.user_id is None and clean_user_id is not None:
                verification.user_id = clean_user_id
            if verification.status != EmailVerificationStatus.VERIFIED.value:
                verification.status = EmailVerificationStatus.PENDING.value
                verification.revoked_at = None
                verification.revoked_reason = None
                verification.verified_at = None
                verification.verified_by_challenge_id = None
                await session.flush()

        if queue_delivery:
            return await self._queue_delivery(
                session, clean_school_id, clean_gp_id, clean_user_id, norm_email, verification,
                issued_by_user_id, now,
            )

        # 5. Mint >=256-bit token, store SHA-256 digest only, revoke previous active challenges.
        raw_token = self.generate_raw_token()
        token_digest = self.hash_token(raw_token)
        effective_ttl_hours = (
            ttl_hours if ttl_hours is not None else app_config.EMAIL_VERIFICATION_TTL_HOURS
        )
        expires_at = now + timedelta(hours=effective_ttl_hours)

        challenge = EmailVerificationChallenge(
            school_id=clean_school_id,
            verification_id=verification.id,
            guardian_profile_id=clean_gp_id,
            user_id=clean_user_id,
            normalized_email=norm_email,
            purpose="GUARDIAN_EMAIL_OWNERSHIP",
            token_digest=token_digest,
            expires_at=expires_at,
            issued_by_user_id=issued_by_user_id,
            issued_via=(issued_via or "ADMIN").strip().upper()[:30],
        )
        session.add(challenge)
        await session.flush()

        await session.execute(
            update(EmailVerificationChallenge)
            .where(
                EmailVerificationChallenge.school_id == clean_school_id,
                EmailVerificationChallenge.verification_id == verification.id,
                EmailVerificationChallenge.id != challenge.id,
                EmailVerificationChallenge.consumed_at.is_(None),
                EmailVerificationChallenge.revoked_at.is_(None),
            )
            .values(
                revoked_at=now,
                replaced_by_challenge_id=challenge.id,
                updated_at=now,
            )
        )
        await session.flush()

        # 6. Build trusted confirmation URL and invoke delivery transport abstraction.
        verification_link = self.build_verification_link(raw_token, base_url=base_url)
        dispatch_result = await self.transport.send_verification_link(
            school_id=clean_school_id,
            recipient_email=norm_email,
            verification_link=verification_link,
            expires_at=expires_at,
            verification_id=verification.id,
            challenge_id=challenge.id,
        )

        return VerificationChallengeCreated(
            school_id=clean_school_id,
            verification_id=verification.id,
            challenge_id=challenge.id,
            status=verification.status,
            expires_at=expires_at,
            delivery_dispatched=dispatch_result.dispatched,
            delivery_status=dispatch_result.status,
            delivery_provider=dispatch_result.provider,
        )

    async def _queue_delivery(
        self, session, school_id, gp_id, user_id, email, verification, actor_user_id, now,
    ) -> VerificationChallengeCreated:
        """Queue one invitation for the outbox; at most one is active per identity and email."""
        from app.services.verification_reminder_service import VerificationReminderService

        def result(delivery_status: str) -> VerificationChallengeCreated:
            return VerificationChallengeCreated(
                school_id=school_id, verification_id=verification.id, challenge_id=None,
                status=verification.status, expires_at=None, delivery_dispatched=False,
                delivery_status=delivery_status, delivery_provider="ses",
            )

        suppressed = await session.scalar(
            select(EmailSuppression.id).where(
                EmailSuppression.school_id == school_id,
                EmailSuppression.normalized_email == email,
                EmailSuppression.is_active.is_(True),
            ).limit(1)
        )
        if suppressed:
            return result("RECIPIENT_SUPPRESSED")

        Invitation = EmailVerificationInvitation
        identity = (
            Invitation.guardian_profile_id == gp_id if gp_id
            else and_(Invitation.user_id == user_id, Invitation.guardian_profile_id.is_(None))
        )
        active = (
            await session.execute(
                select(Invitation)
                .where(
                    Invitation.school_id == school_id, identity, Invitation.normalized_email == email,
                    Invitation.status.in_([
                        InvitationStatus.PENDING.value, InvitationStatus.PROCESSING.value, InvitationStatus.SENT.value,
                    ]),
                )
                .with_for_update()
            )
        ).scalars().all()
        if any(inv.status != InvitationStatus.SENT.value for inv in active):
            return result("QUEUED")  # Already waiting or in flight: never send twice.
        for inv in active:
            # A fresh link replaces an accepted one; sending it revokes the old challenge.
            inv.status = InvitationStatus.CANCELLED.value
            inv.failure_reason = "SUPERSEDED_BY_REQUEST"
            inv.updated_at = now
            await VerificationReminderService.cancel_reminders_for_invitation(
                session, school_id=school_id, invitation_id=inv.id, reason="SUPERSEDED_BY_REQUEST", now=now,
            )
        await session.flush()

        invitation_id = generate_evinv_id()
        won = (
            await session.execute(
                pg_insert(Invitation)
                .values(
                    id=invitation_id, school_id=school_id, guardian_profile_id=gp_id, user_id=user_id,
                    normalized_email=email, source="REQUEST", status=InvitationStatus.PENDING.value,
                    idempotency_key=f"req:{school_id}:{invitation_id}",
                    delivery_outcome=DeliveryOutcomeState.PENDING.value, created_at=now, updated_at=now,
                )
                .on_conflict_do_nothing()
                .returning(Invitation.id)
            )
        ).first()
        if won is None:
            return result("QUEUED")  # A concurrent request queued it first.
        outbox_id = generate_nout_id()
        await session.execute(
            pg_insert(NotificationOutbox).values(
                id=outbox_id, school_id=school_id, event_type="EMAIL_VERIFICATION_INVITATION",
                aggregate_type="email_verification_invitation", aggregate_id=invitation_id,
                idempotency_key=f"evinv-outbox:{invitation_id}",
                payload_json={
                    "invitation_id": invitation_id, "guardian_profile_id": gp_id,
                    "source": "REQUEST", "schema_version": 1,
                },
                status=OutboxStatus.PENDING.value, attempt_count=0, max_attempts=5, available_at=now,
                created_by_user_id=actor_user_id, created_at=now, updated_at=now,
            )
        )
        await session.execute(
            update(Invitation)
            .where(Invitation.school_id == school_id, Invitation.id == invitation_id)
            .values(outbox_id=outbox_id, updated_at=now)
        )
        await session.flush()
        return result("QUEUED")

    async def preview_challenge(
        self,
        session: AsyncSession,
        *,
        raw_token: str,
    ) -> VerificationPreviewResult:
        """Read-only confirmation link preview (GET); NEVER mutates or verifies."""
        token_digest = self.hash_token(raw_token)
        if len(token_digest) != 64:
            return VerificationPreviewResult(valid=False, status="INVALID_OR_EXPIRED")

        row = (
            await session.execute(
                text(
                    "SELECT is_valid_pending, outcome_status, expires_at "
                    "FROM get_email_verification_challenge_by_digest(:digest)"
                ),
                {"digest": token_digest},
            )
        ).first()

        if row is None or not bool(row.is_valid_pending):
            return VerificationPreviewResult(valid=False, status="INVALID_OR_EXPIRED")

        return VerificationPreviewResult(
            valid=True,
            status="VALID_PENDING",
            expires_at=row.expires_at,
        )

    async def confirm_challenge(
        self,
        session: AsyncSession,
        *,
        raw_token: str,
    ) -> VerificationConfirmResult:
        """Explicit single-use confirmation (POST) via atomic DB lock."""
        token_digest = self.hash_token(raw_token)
        if len(token_digest) != 64:
            return VerificationConfirmResult(verified=False, status="INVALID_OR_EXPIRED")

        row = (
            await session.execute(
                text(
                    "SELECT verified, outcome_status, verified_at "
                    "FROM consume_email_verification_challenge_by_digest(:digest)"
                ),
                {"digest": token_digest},
            )
        ).first()

        if row is None or not bool(row.verified):
            return VerificationConfirmResult(verified=False, status="INVALID_OR_EXPIRED")

        return VerificationConfirmResult(
            verified=True,
            status="VERIFIED",
            verified_at=row.verified_at,
        )

    async def handle_guardian_email_change(
        self,
        session: AsyncSession,
        *,
        school_id: str,
        guardian_profile_id: Optional[str] = None,
        user_id: Optional[str] = None,
        old_email: Optional[str] = None,
        new_email: Optional[str] = None,
        reason: str = "EMAIL_CHANGED",
    ) -> Optional[GuardianEmailVerification]:
        """Revoke old email verification + outstanding challenges and initialize new email as UNVERIFIED."""
        clean_school_id = _require_explicit_school_id(school_id)
        clean_gp_id = guardian_profile_id.strip() if guardian_profile_id else None
        clean_user_id = user_id.strip() if user_id else None

        if not clean_gp_id and not clean_user_id:
            raise EmailVerificationError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="TARGET_IDENTITY_REQUIRED",
                message="Either guardian_profile_id or user_id is required.",
            )

        norm_old = normalize_email(old_email)
        norm_new = normalize_email(new_email)
        if norm_old and norm_new and norm_old == norm_new:
            return None

        now = _utcnow()
        identity_filters = []
        if clean_gp_id:
            identity_filters.append(GuardianEmailVerification.guardian_profile_id == clean_gp_id)
        if clean_user_id:
            identity_filters.append(GuardianEmailVerification.user_id == clean_user_id)

        ver_conditions = [
            GuardianEmailVerification.school_id == clean_school_id,
            or_(*identity_filters),
            GuardianEmailVerification.status != EmailVerificationStatus.REVOKED.value,
        ]
        if norm_new:
            ver_conditions.append(GuardianEmailVerification.normalized_email != norm_new)

        await session.execute(
            update(GuardianEmailVerification)
            .where(*ver_conditions)
            .values(
                status=EmailVerificationStatus.REVOKED.value,
                revoked_at=now,
                revoked_reason=reason,
                updated_at=now,
            )
        )

        ch_identity_filters = []
        if clean_gp_id:
            ch_identity_filters.append(EmailVerificationChallenge.guardian_profile_id == clean_gp_id)
        if clean_user_id:
            ch_identity_filters.append(EmailVerificationChallenge.user_id == clean_user_id)

        ch_conditions = [
            EmailVerificationChallenge.school_id == clean_school_id,
            or_(*ch_identity_filters),
            EmailVerificationChallenge.consumed_at.is_(None),
            EmailVerificationChallenge.revoked_at.is_(None),
        ]
        if norm_new:
            ch_conditions.append(EmailVerificationChallenge.normalized_email != norm_new)

        await session.execute(
            update(EmailVerificationChallenge)
            .where(*ch_conditions)
            .values(revoked_at=now, updated_at=now)
        )

        inv_identity_filters = []
        if clean_gp_id:
            inv_identity_filters.append(EmailVerificationInvitation.guardian_profile_id == clean_gp_id)
        if clean_user_id:
            inv_identity_filters.append(EmailVerificationInvitation.user_id == clean_user_id)

        inv_conditions = [
            EmailVerificationInvitation.school_id == clean_school_id,
            or_(*inv_identity_filters),
            EmailVerificationInvitation.status.in_(
                [InvitationStatus.PENDING.value, InvitationStatus.PROCESSING.value]
            ),
        ]
        if norm_new:
            inv_conditions.append(EmailVerificationInvitation.normalized_email != norm_new)

        await session.execute(
            update(EmailVerificationInvitation)
            .where(*inv_conditions)
            .values(
                status=InvitationStatus.CANCELLED.value,
                failure_reason=reason,
                updated_at=now,
            )
        )

        if not norm_new:
            await session.flush()
            return None

        valid_new, _ = validate_email_address(norm_new)
        if valid_new is None:
            await session.flush()
            return None

        if clean_gp_id:
            existing = (
                await session.execute(
                    select(GuardianEmailVerification).where(
                        GuardianEmailVerification.school_id == clean_school_id,
                        GuardianEmailVerification.guardian_profile_id == clean_gp_id,
                        GuardianEmailVerification.normalized_email == valid_new,
                    )
                )
            ).scalar_one_or_none()
        else:
            existing = (
                await session.execute(
                    select(GuardianEmailVerification).where(
                        GuardianEmailVerification.school_id == clean_school_id,
                        GuardianEmailVerification.user_id == clean_user_id,
                        GuardianEmailVerification.guardian_profile_id.is_(None),
                        GuardianEmailVerification.normalized_email == valid_new,
                    )
                )
            ).scalar_one_or_none()

        if existing is None:
            existing = GuardianEmailVerification(
                school_id=clean_school_id,
                guardian_profile_id=clean_gp_id,
                user_id=clean_user_id,
                normalized_email=valid_new,
                status=EmailVerificationStatus.UNVERIFIED.value,
            )
            session.add(existing)
        elif existing.status != EmailVerificationStatus.UNVERIFIED.value:
            # Changing to another email always requires fresh verification.
            existing.status = EmailVerificationStatus.UNVERIFIED.value
            existing.verified_at = None
            existing.revoked_at = None
            existing.revoked_reason = None
            existing.verified_by_challenge_id = None

        await session.flush()
        return existing

    async def revoke_verification(
        self,
        session: AsyncSession,
        *,
        school_id: str,
        verification_id: str,
        reason: str = "ADMIN_REVOKED",
    ) -> bool:
        """Revoke a verification record and all of its active challenges."""
        clean_school_id = _require_explicit_school_id(school_id)
        now = _utcnow()
        res = await session.execute(
            update(GuardianEmailVerification)
            .where(
                GuardianEmailVerification.school_id == clean_school_id,
                GuardianEmailVerification.id == verification_id,
                GuardianEmailVerification.status != EmailVerificationStatus.REVOKED.value,
            )
            .values(
                status=EmailVerificationStatus.REVOKED.value,
                revoked_at=now,
                revoked_reason=reason,
                updated_at=now,
            )
        )
        await session.execute(
            update(EmailVerificationChallenge)
            .where(
                EmailVerificationChallenge.school_id == clean_school_id,
                EmailVerificationChallenge.verification_id == verification_id,
                EmailVerificationChallenge.consumed_at.is_(None),
                EmailVerificationChallenge.revoked_at.is_(None),
            )
            .values(revoked_at=now, updated_at=now)
        )
        await session.flush()
        return (res.rowcount or 0) > 0

    async def get_verification_status(
        self,
        session: AsyncSession,
        *,
        school_id: str,
        guardian_profile_id: Optional[str] = None,
        user_id: Optional[str] = None,
        email: str,
    ) -> VerificationStatusSummary:
        """Read-only verification status lookup for a specific school + identity + exact email."""
        clean_school_id = _require_explicit_school_id(school_id)
        norm_email = normalize_email(email)
        if not norm_email or (not guardian_profile_id and not user_id):
            return VerificationStatusSummary(
                school_id=clean_school_id,
                verification_id=None,
                status=EmailVerificationStatus.UNVERIFIED.value,
            )

        filters = [
            GuardianEmailVerification.school_id == clean_school_id,
            GuardianEmailVerification.normalized_email == norm_email,
        ]
        if guardian_profile_id and user_id:
            filters.append(
                or_(
                    GuardianEmailVerification.guardian_profile_id == guardian_profile_id,
                    and_(
                        GuardianEmailVerification.user_id == user_id,
                        GuardianEmailVerification.guardian_profile_id.is_(None),
                    ),
                )
            )
        elif guardian_profile_id:
            filters.append(GuardianEmailVerification.guardian_profile_id == guardian_profile_id)
        else:
            filters.append(
                and_(
                    GuardianEmailVerification.user_id == user_id,
                    GuardianEmailVerification.guardian_profile_id.is_(None),
                )
            )

        rows = (
            await session.execute(
                select(GuardianEmailVerification)
                .where(*filters)
                .order_by(GuardianEmailVerification.updated_at.desc())
            )
        ).scalars().all()

        if not rows:
            return VerificationStatusSummary(
                school_id=clean_school_id,
                verification_id=None,
                status=EmailVerificationStatus.UNVERIFIED.value,
            )

        for row in rows:
            if row.status == EmailVerificationStatus.VERIFIED.value and row.revoked_at is None:
                return VerificationStatusSummary(
                    school_id=clean_school_id,
                    verification_id=row.id,
                    status=row.status,
                    verified_at=row.verified_at,
                )

        first_row = rows[0]
        return VerificationStatusSummary(
            school_id=clean_school_id,
            verification_id=first_row.id,
            status=first_row.status,
            verified_at=first_row.verified_at,
            revoked_at=first_row.revoked_at,
            revoked_reason=first_row.revoked_reason,
        )
