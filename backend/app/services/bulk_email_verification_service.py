"""
Bulk Email Verification, Admission Integration & Future Dispatcher Contract (Component 02D.2).

Implements:
  - Per-school configuration resolution (`SchoolEmailVerificationConfig`).
  - Read-only bulk eligibility dry-run & deduplication (`BulkEmailVerificationService.dry_run`).
  - Idempotent, concurrency-safe, rate-limited bulk invitation preparation (`confirm_and_enqueue`).
  - Same-transaction admission invitation preparation (`enqueue_admission_invitations`).
  - Future Amazon SES delivery contract (`EmailVerificationDispatcher`) that revalidates
    eligibility, resolves authorized sender identities, commits challenges before sending,
    and never stores raw tokens in queues or logs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import logging
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
import uuid

from fastapi import status
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import config as app_config
from app.core.tenant_context import current_tenant_ctx, resolve_active_school_id
from app.models.email_verification import (
    BulkJobItemStatus,
    BulkJobStatus,
    DeliveryOutcomeState,
    EmailSuppression,
    EmailSuppressionType,
    EmailVerificationBulkJob,
    EmailVerificationBulkJobItem,
    EmailVerificationInvitation,
    EmailVerificationReminder,
    EmailVerificationStatus,
    GuardianEmailVerification,
    InvitationStatus,
    ReminderStatus,
    generate_esup_id,
    generate_evbj_id,
    generate_evbji_id,
    generate_evinv_id,
)
from app.models.notifications import (
    NotificationChannel,
    NotificationDelivery,
    NotificationOutbox,
    OutboxStatus,
    SchoolNotificationSetting,
    SchoolSenderIdentity,
    SenderVerificationStatus,
    generate_nout_id,
)
from app.models.student_lifecycle import (
    GuardianProfile,
    GuardianRelationship,
    GuardianVerificationStatus,
    StudentEnrollment,
    StudentLifecycleStatus,
    StudentProfile,
)
from app.models.user import User
from app.services.email_verification_quota_service import SchoolQuotaService
from app.services.email_verification_service import (
    EmailVerificationError,
    EmailVerificationService,
    EmailVerificationTransport,
    UnconfiguredEmailVerificationTransport,
)
from app.services.notification_recipient_resolver import (
    normalize_email,
    validate_email_address,
)
from app.services.student_rate_limit import StudentRateLimitService

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SchoolEmailVerificationConfig:
    """Resolved per-school configuration for bulk & admission email verification."""

    auto_invite_on_admission: bool = True
    bulk_verification_enabled: bool = True
    bulk_batch_size: int = 100
    bulk_daily_invitation_quota: int = 2000
    auto_external_dispatch_enabled: bool = False

    @classmethod
    async def resolve(
        cls,
        session: AsyncSession,
        school_id: str,
    ) -> "SchoolEmailVerificationConfig":
        row = (
            await session.execute(
                select(SchoolNotificationSetting.metadata_json).where(
                    SchoolNotificationSetting.school_id == school_id
                )
            )
        ).first()
        meta = (row.metadata_json or {}) if row is not None else {}
        cfg = meta.get("email_verification") if isinstance(meta, dict) else None
        if not isinstance(cfg, dict):
            cfg = {}

        default_batch = app_config.EMAIL_VERIFICATION_BULK_BATCH_SIZE
        raw_batch = cfg.get("bulk_batch_size", default_batch)
        try:
            batch_size = max(1, min(500, int(raw_batch)))
        except (TypeError, ValueError):
            batch_size = default_batch

        raw_quota = cfg.get("bulk_daily_invitation_quota", 2000)
        try:
            daily_quota = max(0, int(raw_quota))
        except (TypeError, ValueError):
            daily_quota = 2000

        return cls(
            auto_invite_on_admission=bool(cfg.get("auto_invite_on_admission", True)),
            bulk_verification_enabled=bool(cfg.get("bulk_verification_enabled", True)),
            bulk_batch_size=batch_size,
            bulk_daily_invitation_quota=daily_quota,
            # Keep external sending disabled unless explicitly approved and configured
            auto_external_dispatch_enabled=bool(cfg.get("auto_external_dispatch_enabled", False)),
        )


async def verified_email_sender(session: AsyncSession, school_id: str) -> Optional[SchoolSenderIdentity]:
    """The school's active verified email sender, its default first."""
    return await session.scalar(
        select(SchoolSenderIdentity)
        .where(
            SchoolSenderIdentity.school_id == school_id,
            SchoolSenderIdentity.channel == NotificationChannel.EMAIL.value,
            SchoolSenderIdentity.is_active.is_(True),
            SchoolSenderIdentity.verification_status == SenderVerificationStatus.VERIFIED.value,
        )
        .order_by(SchoolSenderIdentity.is_default.desc(), SchoolSenderIdentity.created_at.asc())
        .limit(1)
    )


@dataclass(frozen=True)
class _EligibleCandidate:
    guardian_profile_id: str
    user_id: Optional[str]
    normalized_email: str


@dataclass(frozen=True)
class BulkDryRunResult:
    school_id: str
    total_guardians: int
    already_verified: int
    eligible_for_invitation: int
    missing_email: int
    invalid_email: int
    existing_pending_invitation: int
    restricted_or_inactive: int
    recommended_batch_size: int
    unverified_only: bool
    _eligible_candidates: Tuple[_EligibleCandidate, ...] = field(default=(), repr=False)


@dataclass(frozen=True)
class BulkConfirmResult:
    school_id: str
    bulk_job_id: str
    idempotency_key: str
    status: str
    total_guardians: int
    already_verified: int
    eligible_for_invitation: int
    invited_count: int
    skipped_count: int
    batch_size: int
    offset: int
    has_more: bool
    next_offset: Optional[int]
    next_cursor: Optional[str] = None
    deferred_count: int = 0
    idempotent_replay: bool = False


@dataclass(frozen=True)
class AdmissionInvitationOutcome:
    created_count: int
    skipped_count: int
    auto_invite_enabled: bool
    deferred_count: int = 0


@dataclass(frozen=True)
class DispatcherOutcome:
    invitation_id: str
    status: str
    dispatched: bool
    challenge_id: Optional[str] = None
    sender_identity_id: Optional[str] = None
    delivery_correlation_ref: Optional[str] = None
    delivery_outcome: Optional[str] = None
    error_code: Optional[str] = None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _next_utc_midnight(now: Optional[datetime] = None) -> datetime:
    ref = now or _utcnow()
    return (ref + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


def _require_explicit_school_id(school_id: Optional[str]) -> str:
    clean = (school_id or "").strip()
    bound_tenant_uuid = current_tenant_ctx.get()
    active_school = resolve_active_school_id()
    if not clean or (clean.lower() == "sch-main" and bound_tenant_uuid is None):
        raise EmailVerificationError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_TENANT_CONTEXT",
            message="Explicit school tenant context is required.",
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
                message="Cross-tenant bulk verification operation rejected.",
            )
    return clean


def _normalize_ver_status(raw_status: Any) -> str:
    if isinstance(raw_status, GuardianVerificationStatus):
        return raw_status.value
    val = str(raw_status or "").strip().upper()
    if "." in val:
        val = val.rsplit(".", 1)[-1]
    return val


def _evaluate_guardian_group_eligibility(
    rows: Sequence[Any],
    *,
    verified_profile_emails: Set[Tuple[str, str]],
    verified_user_emails: Set[Tuple[str, str]],
    pending_profile_emails: Set[Tuple[str, str]],
    pending_user_emails: Set[Tuple[str, str]],
    suppressed_emails: Optional[Set[str]] = None,
) -> Tuple[str, Optional[_EligibleCandidate]]:
    """
    Evaluate all relationship rows for one `(school_id, guardian_profile_id)` group.

    Returns (bucket_name, eligible_candidate_or_None).
    Buckets:
      - 'restricted_or_inactive'
      - 'missing_email'
      - 'invalid_email'
      - 'already_verified'
      - 'existing_pending_invitation'
      - 'eligible_for_invitation'
    """
    first = rows[0]
    gp_id: str = first.gp_id
    gp_user_id: Optional[str] = first.gp_user_id

    # Restrictive user-account check
    if gp_user_id is not None:
        if (
            not first.user_is_active
            or str(first.user_account_status or "ACTIVE").strip().upper() != "ACTIVE"
        ):
            return "restricted_or_inactive", None

    has_active_rel = False
    for r in rows:
        rel_status = str(r.rel_status or "").strip().upper()
        acc_status = str(r.rel_access_status or "").strip().upper()
        ver_status = _normalize_ver_status(r.rel_verification_status)
        if ver_status in (
            GuardianVerificationStatus.REVOKED.value,
            GuardianVerificationStatus.REJECTED.value,
        ):
            return "restricted_or_inactive", None
        if acc_status != "ACTIVE":
            return "restricted_or_inactive", None
        if rel_status == "ACTIVE":
            has_active_rel = True

    if not has_active_rel:
        return "restricted_or_inactive", None

    # Determine registered email: prefer explicit relationship_contact_email;
    # fall back to linked user.email only when relationship_contact_email is absent/blank.
    raw_gp_email = first.gp_email
    raw_user_email = first.user_email
    selected_raw: Optional[str] = None
    if raw_gp_email is not None and str(raw_gp_email).strip():
        selected_raw = str(raw_gp_email)
    elif raw_user_email is not None and str(raw_user_email).strip():
        selected_raw = str(raw_user_email)

    if selected_raw is None:
        return "missing_email", None

    norm_email, email_err = validate_email_address(selected_raw)
    if norm_email is None:
        return ("missing_email" if email_err == "EMAIL_MISSING" else "invalid_email"), None

    if suppressed_emails and norm_email in suppressed_emails:
        return "restricted_or_inactive", None

    is_verified = (gp_id, norm_email) in verified_profile_emails or (
        gp_user_id is not None and (gp_user_id, norm_email) in verified_user_emails
    )
    if is_verified:
        return "already_verified", None

    has_pending = (gp_id, norm_email) in pending_profile_emails or (
        gp_user_id is not None and (gp_user_id, norm_email) in pending_user_emails
    )
    if has_pending:
        return "existing_pending_invitation", None

    return "eligible_for_invitation", _EligibleCandidate(
        guardian_profile_id=gp_id,
        user_id=gp_user_id,
        normalized_email=norm_email,
    )


class BulkEmailVerificationService:
    """School-scoped bulk dry-run, idempotent invitation queuing, and admission hook."""

    @staticmethod
    async def dry_run(
        session: AsyncSession,
        *,
        school_id: str,
        class_ids: Optional[Sequence[str]] = None,
        section_ids: Optional[Sequence[str]] = None,
        student_ids: Optional[Sequence[str]] = None,
        unverified_only: bool = True,
    ) -> BulkDryRunResult:
        """Read-only eligibility evaluation returning exact guardian & invitation counts."""
        clean_school_id = _require_explicit_school_id(school_id)
        cfg = await SchoolEmailVerificationConfig.resolve(session, clean_school_id)

        clean_class_ids = [c.strip() for c in (class_ids or []) if c and c.strip()]
        clean_section_ids = [s.strip() for s in (section_ids or []) if s and s.strip()]
        clean_student_ids = [st.strip() for st in (student_ids or []) if st and st.strip()]

        stmt = (
            select(
                GuardianProfile.id.label("gp_id"),
                GuardianProfile.user_id.label("gp_user_id"),
                GuardianProfile.relationship_contact_email.label("gp_email"),
                User.email.label("user_email"),
                User.is_active.label("user_is_active"),
                User.account_status.label("user_account_status"),
                GuardianRelationship.status.label("rel_status"),
                GuardianRelationship.access_status.label("rel_access_status"),
                GuardianRelationship.verification_status.label("rel_verification_status"),
            )
            .select_from(GuardianRelationship)
            .join(
                GuardianProfile,
                and_(
                    GuardianRelationship.guardian_profile_id == GuardianProfile.id,
                    GuardianProfile.school_id == clean_school_id,
                ),
            )
            .join(
                StudentProfile,
                and_(
                    GuardianRelationship.student_id == StudentProfile.id,
                    StudentProfile.school_id == clean_school_id,
                ),
            )
            .outerjoin(
                User,
                and_(
                    GuardianProfile.user_id == User.id,
                    User.school_id == clean_school_id,
                ),
            )
            .where(
                GuardianRelationship.school_id == clean_school_id,
                StudentProfile.lifecycle_status == StudentLifecycleStatus.ACTIVE.value,
            )
        )

        if clean_student_ids:
            stmt = stmt.where(StudentProfile.id.in_(clean_student_ids))

        if clean_class_ids or clean_section_ids:
            enr_conds = [
                StudentEnrollment.student_id == StudentProfile.id,
                StudentEnrollment.school_id == clean_school_id,
                StudentEnrollment.status == "ACTIVE",
            ]
            if clean_class_ids:
                enr_conds.append(StudentEnrollment.class_id.in_(clean_class_ids))
            if clean_section_ids:
                enr_conds.append(StudentEnrollment.section_id.in_(clean_section_ids))
            stmt = stmt.join(StudentEnrollment, and_(*enr_conds))

        stmt = stmt.order_by(GuardianProfile.id.asc(), GuardianRelationship.created_at.asc())
        rel_rows = (await session.execute(stmt)).all()

        if not rel_rows:
            return BulkDryRunResult(
                school_id=clean_school_id,
                total_guardians=0,
                already_verified=0,
                eligible_for_invitation=0,
                missing_email=0,
                invalid_email=0,
                existing_pending_invitation=0,
                restricted_or_inactive=0,
                recommended_batch_size=cfg.bulk_batch_size,
                unverified_only=unverified_only,
            )

        # Group by guardian_profile_id (preserves deterministic order; deduplicates multi-child guardians)
        grouped: Dict[str, List[Any]] = {}
        for row in rel_rows:
            grouped.setdefault(row.gp_id, []).append(row)

        # Bulk-load verified email ownership records in this school
        ver_rows = (
            await session.execute(
                select(
                    GuardianEmailVerification.guardian_profile_id,
                    GuardianEmailVerification.user_id,
                    GuardianEmailVerification.normalized_email,
                ).where(
                    GuardianEmailVerification.school_id == clean_school_id,
                    GuardianEmailVerification.status == EmailVerificationStatus.VERIFIED.value,
                    GuardianEmailVerification.revoked_at.is_(None),
                )
            )
        ).all()
        verified_profile_emails: Set[Tuple[str, str]] = set()
        verified_user_emails: Set[Tuple[str, str]] = set()
        for gp_id_v, uid_v, norm_em in ver_rows:
            em = normalize_email(norm_em)
            if not em:
                continue
            if gp_id_v:
                verified_profile_emails.add((gp_id_v, em))
            if uid_v:
                verified_user_emails.add((uid_v, em))

        # Bulk-load active (PENDING / PROCESSING / SENT) invitations in this school
        inv_rows = (
            await session.execute(
                select(
                    EmailVerificationInvitation.guardian_profile_id,
                    EmailVerificationInvitation.user_id,
                    EmailVerificationInvitation.normalized_email,
                ).where(
                    EmailVerificationInvitation.school_id == clean_school_id,
                    EmailVerificationInvitation.status.in_(
                        [
                            InvitationStatus.PENDING.value,
                            InvitationStatus.PROCESSING.value,
                            InvitationStatus.SENT.value,
                        ]
                    ),
                )
            )
        ).all()
        pending_profile_emails: Set[Tuple[str, str]] = set()
        pending_user_emails: Set[Tuple[str, str]] = set()
        for gp_id_i, uid_i, norm_em in inv_rows:
            em = normalize_email(norm_em)
            if not em:
                continue
            if gp_id_i:
                pending_profile_emails.add((gp_id_i, em))
            if uid_i:
                pending_user_emails.add((uid_i, em))

        # Bulk-load active bounce/complaint/admin email suppressions in this school
        sup_rows = (
            await session.execute(
                select(EmailSuppression.normalized_email).where(
                    EmailSuppression.school_id == clean_school_id,
                    EmailSuppression.is_active.is_(True),
                )
            )
        ).scalars().all()
        suppressed_emails: Set[str] = {
            em for em in (normalize_email(raw) for raw in sup_rows) if em
        }

        counts = {
            "already_verified": 0,
            "eligible_for_invitation": 0,
            "missing_email": 0,
            "invalid_email": 0,
            "existing_pending_invitation": 0,
            "restricted_or_inactive": 0,
        }
        eligible_candidates: List[_EligibleCandidate] = []

        for gp_id, rows_for_gp in grouped.items():
            bucket, candidate = _evaluate_guardian_group_eligibility(
                rows_for_gp,
                verified_profile_emails=verified_profile_emails,
                verified_user_emails=verified_user_emails,
                pending_profile_emails=pending_profile_emails,
                pending_user_emails=pending_user_emails,
                suppressed_emails=suppressed_emails,
            )
            counts[bucket] += 1
            if candidate is not None:
                eligible_candidates.append(candidate)

        return BulkDryRunResult(
            school_id=clean_school_id,
            total_guardians=len(grouped),
            already_verified=counts["already_verified"],
            eligible_for_invitation=counts["eligible_for_invitation"],
            missing_email=counts["missing_email"],
            invalid_email=counts["invalid_email"],
            existing_pending_invitation=counts["existing_pending_invitation"],
            restricted_or_inactive=counts["restricted_or_inactive"],
            recommended_batch_size=cfg.bulk_batch_size,
            unverified_only=unverified_only,
            _eligible_candidates=tuple(eligible_candidates),
        )

    @staticmethod
    async def confirm_and_enqueue(
        session: AsyncSession,
        *,
        school_id: str,
        actor_user_id: Optional[str],
        idempotency_key: str,
        class_ids: Optional[Sequence[str]] = None,
        section_ids: Optional[Sequence[str]] = None,
        student_ids: Optional[Sequence[str]] = None,
        unverified_only: bool = True,
        batch_size: Optional[int] = None,
        offset: int = 0,
        cursor_guardian_profile_id: Optional[str] = None,
        bulk_job_id: Optional[str] = None,
    ) -> BulkConfirmResult:
        """
        Create (or replay/resume) a durable bulk snapshot and enqueue one bounded keyset batch.

        Eliminates offset-shift skipping by snapshotting eligible guardian IDs into
        `email_verification_bulk_job_items` and advancing via keyset cursor
        (`guardian_profile_id > cursor`). Enforces atomic PostgreSQL quota reservation.
        """
        clean_school_id = _require_explicit_school_id(school_id)
        clean_idemp_key = (idempotency_key or "").strip()
        if not clean_idemp_key:
            raise EmailVerificationError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="IDEMPOTENCY_KEY_REQUIRED",
                message="idempotency_key is required to confirm a bulk verification batch.",
            )

        cfg = await SchoolEmailVerificationConfig.resolve(session, clean_school_id)
        if not cfg.bulk_verification_enabled:
            raise EmailVerificationError(
                status_code=status.HTTP_403_FORBIDDEN,
                code="BULK_VERIFICATION_DISABLED",
                message="Bulk email verification is disabled for this school.",
            )

        # Idempotent replay check before rate-limiting or quota reservation
        existing_job = (
            await session.execute(
                select(EmailVerificationBulkJob).where(
                    EmailVerificationBulkJob.school_id == clean_school_id,
                    EmailVerificationBulkJob.idempotency_key == clean_idemp_key,
                )
            )
        ).scalar_one_or_none()
        if existing_job is not None:
            meta_json = existing_job.target_filter_json or {}
            return BulkConfirmResult(
                school_id=clean_school_id,
                bulk_job_id=existing_job.id,
                idempotency_key=clean_idemp_key,
                status=existing_job.status,
                total_guardians=existing_job.total_guardians,
                already_verified=existing_job.already_verified_count,
                eligible_for_invitation=existing_job.eligible_count,
                invited_count=existing_job.invited_count,
                skipped_count=existing_job.skipped_count,
                batch_size=existing_job.batch_size,
                offset=int(meta_json.get("offset", 0)),
                has_more=bool(meta_json.get("has_more", False)),
                next_offset=meta_json.get("next_offset"),
                next_cursor=meta_json.get("next_cursor"),
                deferred_count=int(meta_json.get("deferred_count", 0)),
                idempotent_replay=True,
            )

        # Enforce dedicated bulk rate limits (strictly separate from public limits)
        await StudentRateLimitService.enforce_and_increment(
            "EMAIL_VERIFY_BULK_SCHOOL",
            message="School bulk verification limit reached. Please try again later.",
            school_id=clean_school_id,
        )
        if actor_user_id:
            await StudentRateLimitService.enforce_and_increment(
                "EMAIL_VERIFY_BULK_ADMIN",
                message="Administrator bulk verification limit reached. Please try again later.",
                school_id=clean_school_id,
                user_id=actor_user_id,
            )

        effective_batch = (
            max(1, min(500, int(batch_size))) if batch_size is not None else cfg.bulk_batch_size
        )
        safe_offset = max(0, int(offset))

        if bulk_job_id:
            return await BulkEmailVerificationService.process_bulk_job_batch(
                session,
                school_id=clean_school_id,
                bulk_job_id=bulk_job_id,
                actor_user_id=actor_user_id,
                batch_size=effective_batch,
                cursor_guardian_profile_id=cursor_guardian_profile_id,
                idempotency_key=clean_idemp_key,
            )

        # Snapshot eligible recipients at confirmation time (ordered by guardian_profile_id ASC)
        revalidated = await BulkEmailVerificationService.dry_run(
            session,
            school_id=clean_school_id,
            class_ids=class_ids,
            section_ids=section_ids,
            student_ids=student_ids,
            unverified_only=unverified_only,
        )

        now = _utcnow()
        job_id = generate_evbj_id()
        filter_payload = {
            "class_ids": list(class_ids or []),
            "section_ids": list(section_ids or []),
            "student_ids": list(student_ids or []),
            "unverified_only": unverified_only,
            "offset": safe_offset,
            "has_more": False,
            "next_offset": None,
            "next_cursor": None,
            "deferred_count": 0,
        }

        bulk_job = EmailVerificationBulkJob(
            id=job_id,
            school_id=clean_school_id,
            idempotency_key=clean_idemp_key,
            status=BulkJobStatus.PROCESSING.value,
            target_filter_json=filter_payload,
            batch_size=effective_batch,
            requested_by_user_id=actor_user_id,
            total_guardians=revalidated.total_guardians,
            already_verified_count=revalidated.already_verified,
            eligible_count=revalidated.eligible_for_invitation,
            skipped_count=(
                revalidated.total_guardians
                - revalidated.already_verified
                - revalidated.eligible_for_invitation
            ),
            started_at=now,
        )
        session.add(bulk_job)
        await session.flush()

        # Materialize durable recipient snapshot items in bounded chunks
        candidates = revalidated._eligible_candidates
        if candidates:
            chunk_size = 500
            for idx in range(0, len(candidates), chunk_size):
                chunk = candidates[idx : idx + chunk_size]
                item_rows = [
                    {
                        "id": generate_evbji_id(),
                        "school_id": clean_school_id,
                        "bulk_job_id": job_id,
                        "guardian_profile_id": cand.guardian_profile_id,
                        "user_id": cand.user_id,
                        "normalized_email": cand.normalized_email,
                        "status": BulkJobItemStatus.PENDING.value,
                        "created_at": now,
                        "updated_at": now,
                    }
                    for cand in chunk
                ]
                await session.execute(
                    pg_insert(EmailVerificationBulkJobItem)
                    .values(item_rows)
                    .on_conflict_do_nothing(constraint="uq_evbji_job_guardian")
                )
            await session.flush()

        return await BulkEmailVerificationService.process_bulk_job_batch(
            session,
            school_id=clean_school_id,
            bulk_job_id=job_id,
            actor_user_id=actor_user_id,
            batch_size=effective_batch,
            cursor_guardian_profile_id=cursor_guardian_profile_id,
            offset_compat=safe_offset if cursor_guardian_profile_id is None else 0,
            idempotency_key=clean_idemp_key,
        )

    @staticmethod
    async def process_bulk_job_batch(
        session: AsyncSession,
        *,
        school_id: str,
        bulk_job_id: str,
        actor_user_id: Optional[str] = None,
        batch_size: Optional[int] = None,
        cursor_guardian_profile_id: Optional[str] = None,
        offset_compat: int = 0,
        idempotency_key: Optional[str] = None,
        recover_interrupted: bool = False,
    ) -> BulkConfirmResult:
        """
        Process one keyset-paginated batch of an existing bulk job snapshot.

        Revalidates live guardian eligibility, reserves atomic daily school quota,
        defers excess recipients cleanly when quota is exhausted, and supports
        recovery of interrupted PROCESSING items.
        """
        clean_school_id = _require_explicit_school_id(school_id)
        cfg = await SchoolEmailVerificationConfig.resolve(session, clean_school_id)
        if not cfg.bulk_verification_enabled:
            raise EmailVerificationError(
                status_code=status.HTTP_403_FORBIDDEN,
                code="BULK_VERIFICATION_DISABLED",
                message="Bulk email verification is disabled for this school.",
            )
        effective_batch = (
            max(1, min(500, int(batch_size))) if batch_size is not None else cfg.bulk_batch_size
        )

        bulk_job = (
            await session.execute(
                select(EmailVerificationBulkJob)
                .where(
                    EmailVerificationBulkJob.school_id == clean_school_id,
                    EmailVerificationBulkJob.id == bulk_job_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if bulk_job is None:
            raise EmailVerificationError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="BULK_JOB_NOT_FOUND",
                message="Bulk email verification job not found in this school.",
            )

        now = _utcnow()
        if recover_interrupted:
            await session.execute(
                update(EmailVerificationBulkJobItem)
                .where(
                    EmailVerificationBulkJobItem.school_id == clean_school_id,
                    EmailVerificationBulkJobItem.bulk_job_id == bulk_job_id,
                    EmailVerificationBulkJobItem.status == BulkJobItemStatus.PROCESSING.value,
                )
                .values(status=BulkJobItemStatus.PENDING.value, updated_at=now)
            )
            await session.flush()

        item_model = EmailVerificationBulkJobItem
        invitation_model = EmailVerificationInvitation
        job_items = (item_model.school_id == clean_school_id, item_model.bulk_job_id == bulk_job_id)
        pending = item_model.status == BulkJobItemStatus.PENDING.value
        deferred = item_model.status == BulkJobItemStatus.DEFERRED.value
        waiting_for_quota = select(invitation_model.id).where(
            invitation_model.school_id == clean_school_id,
            invitation_model.bulk_job_id == bulk_job_id,
            invitation_model.guardian_profile_id == item_model.guardian_profile_id,
            invitation_model.status == InvitationStatus.DEFERRED.value,
            invitation_model.deferred_until > now,
        ).exists()
        ready = or_(pending, and_(deferred, ~waiting_for_quota))
        item_stmt = select(EmailVerificationBulkJobItem).where(
            *job_items, ready,
        )
        if cursor_guardian_profile_id:
            item_stmt = item_stmt.where(
                EmailVerificationBulkJobItem.guardian_profile_id > cursor_guardian_profile_id.strip()
            )
        elif offset_compat > 0:
            item_stmt = item_stmt.offset(offset_compat)

        item_stmt = item_stmt.order_by(EmailVerificationBulkJobItem.guardian_profile_id.asc()).limit(
            effective_batch
        )
        batch_items = list((await session.execute(item_stmt)).scalars().all())

        if not batch_items:
            deferred_count, has_more = await BulkEmailVerificationService._refresh_bulk_job_state(
                session, bulk_job, job_items, ready, now
            )
            meta_json = dict(bulk_job.target_filter_json or {})
            meta_json.update(
                offset=0, has_more=has_more, next_offset=None,
                next_cursor=None, deferred_count=deferred_count,
            )
            bulk_job.target_filter_json = meta_json
            await session.flush()
            return BulkConfirmResult(
                school_id=clean_school_id,
                bulk_job_id=bulk_job.id,
                idempotency_key=idempotency_key or bulk_job.idempotency_key,
                status=bulk_job.status,
                total_guardians=bulk_job.total_guardians,
                already_verified=bulk_job.already_verified_count,
                eligible_for_invitation=bulk_job.eligible_count,
                invited_count=0,
                skipped_count=0,
                batch_size=effective_batch,
                offset=offset_compat,
                has_more=has_more,
                next_offset=None,
                next_cursor=None,
                deferred_count=deferred_count,
                idempotent_replay=False,
            )

        deferred_item_ids = {
            item.id for item in batch_items if item.status == BulkJobItemStatus.DEFERRED.value
        }
        # Mark batch items PROCESSING to guard against concurrent workers
        batch_item_ids = [it.id for it in batch_items]
        await session.execute(
            update(EmailVerificationBulkJobItem)
            .where(
                EmailVerificationBulkJobItem.school_id == clean_school_id,
                EmailVerificationBulkJobItem.id.in_(batch_item_ids),
            )
            .values(status=BulkJobItemStatus.PROCESSING.value, updated_at=now)
        )
        await session.flush()

        # Revalidate live eligibility for ONLY this bounded batch of guardian_profile_ids
        gp_ids = [it.guardian_profile_id for it in batch_items]
        deferred_invitations = {
            invitation.guardian_profile_id: invitation
            for invitation in (
                await session.scalars(
                    select(invitation_model).where(
                        invitation_model.school_id == clean_school_id,
                        invitation_model.bulk_job_id == bulk_job_id,
                        invitation_model.guardian_profile_id.in_(gp_ids),
                        invitation_model.status == InvitationStatus.DEFERRED.value,
                    ).with_for_update()
                )
            ).all()
        }
        live_rows = (
            await session.execute(
                select(
                    GuardianProfile.id.label("gp_id"),
                    GuardianProfile.user_id.label("gp_user_id"),
                    GuardianProfile.relationship_contact_email.label("gp_email"),
                    User.email.label("user_email"),
                    User.is_active.label("user_is_active"),
                    User.account_status.label("user_account_status"),
                    GuardianRelationship.status.label("rel_status"),
                    GuardianRelationship.access_status.label("rel_access_status"),
                    GuardianRelationship.verification_status.label("rel_verification_status"),
                )
                .select_from(GuardianRelationship)
                .join(
                    GuardianProfile,
                    and_(
                        GuardianRelationship.guardian_profile_id == GuardianProfile.id,
                        GuardianProfile.school_id == clean_school_id,
                    ),
                )
                .outerjoin(
                    User,
                    and_(
                        GuardianProfile.user_id == User.id,
                        User.school_id == clean_school_id,
                    ),
                )
                .where(
                    GuardianRelationship.school_id == clean_school_id,
                    GuardianProfile.id.in_(gp_ids),
                )
            )
        ).all()
        grouped_live: Dict[str, List[Any]] = {}
        for lr in live_rows:
            grouped_live.setdefault(lr.gp_id, []).append(lr)

        ver_rows = (
            await session.execute(
                select(
                    GuardianEmailVerification.guardian_profile_id,
                    GuardianEmailVerification.user_id,
                    GuardianEmailVerification.normalized_email,
                ).where(
                    GuardianEmailVerification.school_id == clean_school_id,
                    GuardianEmailVerification.status == EmailVerificationStatus.VERIFIED.value,
                    GuardianEmailVerification.revoked_at.is_(None),
                    GuardianEmailVerification.guardian_profile_id.in_(gp_ids),
                )
            )
        ).all()
        verified_profile_emails = {
            (r[0], normalize_email(r[2])) for r in ver_rows if r[0] and normalize_email(r[2])
        }
        verified_user_emails = {
            (r[1], normalize_email(r[2])) for r in ver_rows if r[1] and normalize_email(r[2])
        }

        active_inv_rows = (
            await session.execute(
                select(
                    EmailVerificationInvitation.guardian_profile_id,
                    EmailVerificationInvitation.user_id,
                    EmailVerificationInvitation.normalized_email,
                ).where(
                    EmailVerificationInvitation.school_id == clean_school_id,
                    EmailVerificationInvitation.guardian_profile_id.in_(gp_ids),
                    EmailVerificationInvitation.status.in_(
                        [
                            InvitationStatus.PENDING.value,
                            InvitationStatus.PROCESSING.value,
                            InvitationStatus.SENT.value,
                        ]
                    ),
                )
            )
        ).all()
        pending_profile_emails = {
            (r[0], normalize_email(r[2]))
            for r in active_inv_rows
            if r[0] and normalize_email(r[2])
        }
        pending_user_emails = {
            (r[1], normalize_email(r[2]))
            for r in active_inv_rows
            if r[1] and normalize_email(r[2])
        }

        sup_rows = (
            await session.execute(
                select(EmailSuppression.normalized_email).where(
                    EmailSuppression.school_id == clean_school_id,
                    EmailSuppression.is_active.is_(True),
                )
            )
        ).scalars().all()
        suppressed_emails = {
            em for em in (normalize_email(raw) for raw in sup_rows) if em
        }

        live_eligible_items: List[Tuple[EmailVerificationBulkJobItem, _EligibleCandidate]] = []
        batch_skipped = 0
        for item in batch_items:
            deferred_invitation = deferred_invitations.get(item.guardian_profile_id)
            rows_for_gp = grouped_live.get(item.guardian_profile_id)
            if not rows_for_gp:
                if deferred_invitation:
                    deferred_invitation.status = InvitationStatus.CANCELLED.value
                item.status = BulkJobItemStatus.SKIPPED.value
                item.skip_reason = "GUARDIAN_NOT_FOUND"
                batch_skipped += 1
                continue
            bucket, cand = _evaluate_guardian_group_eligibility(
                rows_for_gp,
                verified_profile_emails=verified_profile_emails,
                verified_user_emails=verified_user_emails,
                pending_profile_emails=pending_profile_emails,
                pending_user_emails=pending_user_emails,
                suppressed_emails=suppressed_emails,
            )
            if item.id in deferred_item_ids and cand and (
                cand.normalized_email != item.normalized_email
                or cand.user_id != item.user_id
            ):
                bucket, cand = "guardian_contact_changed", None
            if cand is None:
                if deferred_invitation:
                    deferred_invitation.status = InvitationStatus.CANCELLED.value
                item.status = BulkJobItemStatus.SKIPPED.value
                item.skip_reason = bucket.upper()
                batch_skipped += 1
                continue
            live_eligible_items.append((item, cand))

        # Reserve atomic school daily quota for live-eligible items
        invited_count = 0
        if live_eligible_items:
            reservation = await SchoolQuotaService.reserve_quota(
                session,
                school_id=clean_school_id,
                requested_count=len(live_eligible_items),
                daily_limit=cfg.bulk_daily_invitation_quota,
                quota_date=now.date(),
                allow_partial=True,
            )
            granted_pairs = live_eligible_items[: reservation.granted]
            deferred_pairs = live_eligible_items[reservation.granted :]

            if granted_pairs:
                inv_rows_to_insert: List[Dict[str, Any]] = []
                item_by_inv_id: Dict[str, Tuple[EmailVerificationBulkJobItem, _EligibleCandidate]] = {}
                won_inv_ids = []
                for item, cand in granted_pairs:
                    deferred_invitation = deferred_invitations.get(item.guardian_profile_id)
                    if deferred_invitation:
                        inv_id = deferred_invitation.id
                        item_by_inv_id[inv_id] = (item, cand)
                        try:
                            async with session.begin_nested():
                                deferred_invitation.status = InvitationStatus.PENDING.value
                                deferred_invitation.deferred_until = None
                                await session.flush()
                        except IntegrityError as exc:
                            if getattr(exc.orig, "sqlstate", None) != "23505":
                                raise
                            await session.refresh(deferred_invitation)
                            deferred_invitation.status = InvitationStatus.CANCELLED.value
                        else:
                            won_inv_ids.append(inv_id)
                        continue
                    inv_id = generate_evinv_id()
                    inv_key = f"bulk:{bulk_job_id}:{cand.guardian_profile_id}:{cand.normalized_email}"
                    item_by_inv_id[inv_id] = (item, cand)
                    inv_rows_to_insert.append(
                        {
                            "id": inv_id,
                            "school_id": clean_school_id,
                            "bulk_job_id": bulk_job_id,
                            "guardian_profile_id": cand.guardian_profile_id,
                            "user_id": cand.user_id,
                            "normalized_email": cand.normalized_email,
                            "source": "BULK_ADMIN",
                            "status": InvitationStatus.PENDING.value,
                            "idempotency_key": inv_key,
                            "delivery_outcome": DeliveryOutcomeState.PENDING.value,
                            "created_at": now,
                            "updated_at": now,
                        }
                    )

                if inv_rows_to_insert:
                    insert_inv_stmt = (
                        pg_insert(EmailVerificationInvitation)
                        .values(inv_rows_to_insert)
                        .on_conflict_do_nothing()
                        .returning(EmailVerificationInvitation.id)
                    )
                    won_inv_ids.extend((await session.scalars(insert_inv_stmt)).all())
                won_set = set(won_inv_ids)
                invited_count = len(won_inv_ids)

                if won_inv_ids:
                    outbox_rows_to_insert: List[Dict[str, Any]] = []
                    outbox_by_inv_id: Dict[str, str] = {}
                    for won_inv_id in won_inv_ids:
                        item, cand = item_by_inv_id[won_inv_id]
                        nout_id = generate_nout_id()
                        outbox_by_inv_id[won_inv_id] = nout_id
                        outbox_rows_to_insert.append(
                            {
                                "id": nout_id,
                                "school_id": clean_school_id,
                                "event_type": "EMAIL_VERIFICATION_INVITATION",
                                "aggregate_type": "email_verification_invitation",
                                "aggregate_id": won_inv_id,
                                "idempotency_key": f"evinv-outbox:{won_inv_id}",
                                "payload_json": {
                                    "invitation_id": won_inv_id,
                                    "bulk_job_id": bulk_job_id,
                                    "guardian_profile_id": cand.guardian_profile_id,
                                    "source": "BULK_ADMIN",
                                    "schema_version": 1,
                                },
                                "status": OutboxStatus.PENDING.value,
                                "attempt_count": 0,
                                "max_attempts": 5,
                                "available_at": now,
                                "created_by_user_id": actor_user_id,
                                "created_at": now,
                                "updated_at": now,
                            }
                        )
                        item.status = BulkJobItemStatus.INVITED.value
                        item.invitation_id = won_inv_id
                        item.skip_reason = None

                    await session.execute(
                        pg_insert(NotificationOutbox)
                        .values(outbox_rows_to_insert)
                        .on_conflict_do_nothing()
                    )
                    for won_inv_id, nout_id in outbox_by_inv_id.items():
                        await session.execute(
                            update(EmailVerificationInvitation)
                            .where(
                                EmailVerificationInvitation.school_id == clean_school_id,
                                EmailVerificationInvitation.id == won_inv_id,
                            )
                            .values(outbox_id=nout_id, updated_at=now)
                        )

                for cand_inv_id, (item, _) in item_by_inv_id.items():
                    if cand_inv_id not in won_set:
                        item.status = BulkJobItemStatus.SKIPPED.value
                        item.skip_reason = "CONCURRENT_DUPLICATE"
                        batch_skipped += 1

                unused_quota = max(0, reservation.granted - invited_count)
                await SchoolQuotaService.commit_and_release_unused(
                    session,
                    school_id=clean_school_id,
                    quota_date=reservation.quota_date,
                    consumed_count=invited_count,
                    unused_count=unused_quota,
                )

            if deferred_pairs:
                deferred_until = _next_utc_midnight(now)
                for item, cand in deferred_pairs:
                    item.status = BulkJobItemStatus.DEFERRED.value
                    item.skip_reason = "QUOTA_EXCEEDED_DEFERRED"
                    item.normalized_email = cand.normalized_email
                    item.user_id = cand.user_id
                    existing_deferred = deferred_invitations.get(item.guardian_profile_id)
                    if existing_deferred:
                        existing_deferred.deferred_until = deferred_until
                        item.invitation_id = existing_deferred.id
                        continue
                    # Also stage deferred invitation intent for next quota cycle if none exists
                    def_id = generate_evinv_id()
                    item.invitation_id = await session.scalar(
                        pg_insert(EmailVerificationInvitation)
                        .values(
                            id=def_id,
                            school_id=clean_school_id,
                            bulk_job_id=bulk_job_id,
                            guardian_profile_id=cand.guardian_profile_id,
                            user_id=cand.user_id,
                            normalized_email=cand.normalized_email,
                            source="BULK_ADMIN",
                            status=InvitationStatus.DEFERRED.value,
                            idempotency_key=f"bulk-def:{bulk_job_id}:{cand.guardian_profile_id}:{cand.normalized_email}",
                            deferred_until=deferred_until,
                            delivery_outcome=DeliveryOutcomeState.PENDING.value,
                            created_at=now,
                            updated_at=now,
                        )
                        .on_conflict_do_nothing()
                        .returning(EmailVerificationInvitation.id)
                    )

        await session.flush()
        last_cursor = batch_items[-1].guardian_profile_id
        remaining_after_cursor = (
            await session.execute(
                select(EmailVerificationBulkJobItem.id)
                .where(
                    *job_items,
                    ready,
                    EmailVerificationBulkJobItem.guardian_profile_id > last_cursor,
                )
                .limit(1)
            )
        ).first()
        bulk_job.invited_count = int(bulk_job.invited_count or 0) + invited_count
        bulk_job.skipped_count = int(bulk_job.skipped_count or 0) + batch_skipped
        deferred_count, has_more = await BulkEmailVerificationService._refresh_bulk_job_state(
            session, bulk_job, job_items, ready, now
        )
        next_cursor = last_cursor if remaining_after_cursor is not None else None
        next_offset = (offset_compat + len(batch_items)) if next_cursor else None

        meta_json = dict(bulk_job.target_filter_json or {})
        meta_json.update(
            {
                "offset": offset_compat,
                "has_more": has_more,
                "next_offset": next_offset,
                "next_cursor": next_cursor,
                "deferred_count": deferred_count,
            }
        )
        bulk_job.target_filter_json = meta_json
        await session.flush()

        return BulkConfirmResult(
            school_id=clean_school_id,
            bulk_job_id=bulk_job.id,
            idempotency_key=idempotency_key or bulk_job.idempotency_key,
            status=bulk_job.status,
            total_guardians=bulk_job.total_guardians,
            already_verified=bulk_job.already_verified_count,
            eligible_for_invitation=bulk_job.eligible_count,
            invited_count=invited_count,
            skipped_count=bulk_job.skipped_count,
            batch_size=effective_batch,
            offset=offset_compat,
            has_more=has_more,
            next_offset=next_offset,
            next_cursor=next_cursor,
            deferred_count=deferred_count,
            idempotent_replay=False,
        )

    @staticmethod
    async def _refresh_bulk_job_state(session, job, job_items, ready, now) -> tuple[int, bool]:
        """Keep completion independent of the requested page and retry window."""
        await session.flush()
        item = EmailVerificationBulkJobItem
        outstanding, deferred, ready_count = (
            await session.execute(
                select(
                    func.count().filter(item.status.in_((
                        BulkJobItemStatus.PENDING.value,
                        BulkJobItemStatus.PROCESSING.value,
                        BulkJobItemStatus.DEFERRED.value,
                    ))),
                    func.count().filter(item.status == BulkJobItemStatus.DEFERRED.value),
                    func.count().filter(ready),
                ).where(*job_items)
            )
        ).one()
        job.status = BulkJobStatus.PROCESSING.value if outstanding else BulkJobStatus.COMPLETED.value
        job.completed_at = None if outstanding else job.completed_at or now
        return deferred, bool(ready_count)

    @staticmethod
    async def enqueue_admission_invitations(
        session: AsyncSession,
        *,
        school_id: str,
        student_id: str,
        guardians: Sequence[Tuple[str, Optional[str], Optional[str], str, str, str]],
        actor_user_id: Optional[str] = None,
        source: str = "ADMISSION",
    ) -> AdmissionInvitationOutcome:
        """
        Prepare durable verification invitation intents inside an admission transaction.

        `guardians` items are `(guardian_profile_id, user_id, email, rel_status, access_status, verification_status)`.
        Performs zero external network calls, skips already-verified or invalid emails, and prevents
        duplicates via partial unique indexes + deterministic idempotency keys.
        """
        clean_school_id = _require_explicit_school_id(school_id)
        cfg = await SchoolEmailVerificationConfig.resolve(session, clean_school_id)
        if not cfg.auto_invite_on_admission:
            return AdmissionInvitationOutcome(
                created_count=0,
                skipped_count=len(guardians),
                auto_invite_enabled=False,
            )

        if not guardians:
            return AdmissionInvitationOutcome(
                created_count=0,
                skipped_count=0,
                auto_invite_enabled=True,
            )

        candidates: List[_EligibleCandidate] = []
        seen_keys: Set[Tuple[str, str]] = set()
        skipped = 0

        for gp_id, uid, raw_email, rel_status, acc_status, ver_status in guardians:
            if (
                str(rel_status or "").strip().upper() != "ACTIVE"
                or str(acc_status or "ACTIVE").strip().upper() != "ACTIVE"
                or _normalize_ver_status(ver_status)
                in (
                    GuardianVerificationStatus.REVOKED.value,
                    GuardianVerificationStatus.REJECTED.value,
                )
            ):
                skipped += 1
                continue

            norm_email, _ = validate_email_address(raw_email)
            if norm_email is None:
                skipped += 1
                continue

            dedup_key = (gp_id, norm_email)
            if dedup_key in seen_keys:
                skipped += 1
                continue
            seen_keys.add(dedup_key)
            candidates.append(
                _EligibleCandidate(
                    guardian_profile_id=gp_id,
                    user_id=uid,
                    normalized_email=norm_email,
                )
            )

        if not candidates:
            return AdmissionInvitationOutcome(
                created_count=0,
                skipped_count=skipped,
                auto_invite_enabled=True,
            )

        gp_ids = [c.guardian_profile_id for c in candidates]
        verified_set: Set[Tuple[str, str]] = set()
        ver_rows = (
            await session.execute(
                select(
                    GuardianEmailVerification.guardian_profile_id,
                    GuardianEmailVerification.normalized_email,
                ).where(
                    GuardianEmailVerification.school_id == clean_school_id,
                    GuardianEmailVerification.guardian_profile_id.in_(gp_ids),
                    GuardianEmailVerification.status == EmailVerificationStatus.VERIFIED.value,
                    GuardianEmailVerification.revoked_at.is_(None),
                )
            )
        ).all()
        for gp_id_v, norm_em in ver_rows:
            em = normalize_email(norm_em)
            if gp_id_v and em:
                verified_set.add((gp_id_v, em))

        now = _utcnow()
        # Filter out verified and suppressed emails before quota reservation
        sup_rows = (
            await session.execute(
                select(EmailSuppression.normalized_email).where(
                    EmailSuppression.school_id == clean_school_id,
                    EmailSuppression.is_active.is_(True),
                    EmailSuppression.normalized_email.in_([c.normalized_email for c in candidates]),
                )
            )
        ).scalars().all()
        suppressed_set = {em for em in (normalize_email(r) for r in sup_rows) if em}

        eligible_candidates: List[_EligibleCandidate] = []
        for cand in candidates:
            if (cand.guardian_profile_id, cand.normalized_email) in verified_set:
                skipped += 1
                continue
            if cand.normalized_email in suppressed_set:
                skipped += 1
                continue
            eligible_candidates.append(cand)

        if not eligible_candidates:
            return AdmissionInvitationOutcome(
                created_count=0,
                skipped_count=skipped,
                auto_invite_enabled=True,
                deferred_count=0,
            )

        # Atomic quota reservation (never block admission if quota is exhausted -> defer excess)
        reservation = await SchoolQuotaService.reserve_quota(
            session,
            school_id=clean_school_id,
            requested_count=len(eligible_candidates),
            daily_limit=cfg.bulk_daily_invitation_quota,
            quota_date=now.date(),
            allow_partial=True,
        )
        granted_cands = eligible_candidates[: reservation.granted]
        deferred_cands = eligible_candidates[reservation.granted :]

        created = 0
        for cand in granted_cands:
            inv_id = generate_evinv_id()
            inv_idemp = f"adm:{clean_school_id}:{student_id}:{cand.guardian_profile_id}:{cand.normalized_email}"
            ins_inv = (
                pg_insert(EmailVerificationInvitation)
                .values(
                    id=inv_id,
                    school_id=clean_school_id,
                    guardian_profile_id=cand.guardian_profile_id,
                    user_id=cand.user_id,
                    normalized_email=cand.normalized_email,
                    source=(source or "ADMISSION").strip().upper()[:30],
                    status=InvitationStatus.PENDING.value,
                    idempotency_key=inv_idemp,
                    delivery_outcome=DeliveryOutcomeState.PENDING.value,
                    created_at=now,
                    updated_at=now,
                )
                .on_conflict_do_nothing()
                .returning(EmailVerificationInvitation.id)
            )
            won_row = (await session.execute(ins_inv)).first()
            if won_row is None:
                skipped += 1
                continue

            nout_id = generate_nout_id()
            await session.execute(
                pg_insert(NotificationOutbox)
                .values(
                    id=nout_id,
                    school_id=clean_school_id,
                    event_type="EMAIL_VERIFICATION_INVITATION",
                    aggregate_type="email_verification_invitation",
                    aggregate_id=inv_id,
                    idempotency_key=f"evinv-outbox:{inv_id}",
                    payload_json={
                        "invitation_id": inv_id,
                        "student_id": student_id,
                        "guardian_profile_id": cand.guardian_profile_id,
                        "source": source,
                        "schema_version": 1,
                    },
                    status=OutboxStatus.PENDING.value,
                    attempt_count=0,
                    max_attempts=5,
                    available_at=now,
                    created_by_user_id=actor_user_id,
                    created_at=now,
                    updated_at=now,
                )
                .on_conflict_do_nothing()
            )
            await session.execute(
                update(EmailVerificationInvitation)
                .where(
                    EmailVerificationInvitation.school_id == clean_school_id,
                    EmailVerificationInvitation.id == inv_id,
                )
                .values(outbox_id=nout_id, updated_at=now)
            )
            created += 1

        unused_quota = max(0, reservation.granted - created)
        await SchoolQuotaService.commit_and_release_unused(
            session,
            school_id=clean_school_id,
            quota_date=reservation.quota_date,
            consumed_count=created,
            unused_count=unused_quota,
        )

        deferred_count = 0
        if deferred_cands:
            deferred_until = _next_utc_midnight(now)
            for cand in deferred_cands:
                def_id = generate_evinv_id()
                def_idemp = f"adm-def:{clean_school_id}:{student_id}:{cand.guardian_profile_id}:{cand.normalized_email}"
                won_def = (
                    await session.execute(
                        pg_insert(EmailVerificationInvitation)
                        .values(
                            id=def_id,
                            school_id=clean_school_id,
                            guardian_profile_id=cand.guardian_profile_id,
                            user_id=cand.user_id,
                            normalized_email=cand.normalized_email,
                            source=(source or "ADMISSION").strip().upper()[:30],
                            status=InvitationStatus.DEFERRED.value,
                            idempotency_key=def_idemp,
                            deferred_until=deferred_until,
                            delivery_outcome=DeliveryOutcomeState.PENDING.value,
                            created_at=now,
                            updated_at=now,
                        )
                        .on_conflict_do_nothing()
                        .returning(EmailVerificationInvitation.id)
                    )
                ).first()
                if won_def is not None:
                    deferred_count += 1

        await session.flush()
        return AdmissionInvitationOutcome(
            created_count=created,
            skipped_count=skipped,
            auto_invite_enabled=True,
            deferred_count=deferred_count,
        )


class EmailVerificationDispatcher:
    """Future Amazon SES delivery contract executed against durable invitations.

    Revalidates guardian eligibility, resolves a verified `SchoolSenderIdentity`,
    mints & persists a challenge BEFORE invoking the transport, never stores raw
    tokens in queues/logs, and never marks invitations SENT when transport fails
    or is unconfigured.
    """

    @staticmethod
    async def resolve_dispatch_sender(session, clean_school_id, invitation):
        """Validate current ownership-invitation policy and select the school sender."""
        # 1. Revalidate guardian eligibility and exact current registered email
        rel_rows = (
            await session.execute(
                select(
                    GuardianProfile.id.label("gp_id"),
                    GuardianProfile.user_id.label("gp_user_id"),
                    GuardianProfile.relationship_contact_email.label("gp_email"),
                    User.email.label("user_email"),
                    User.is_active.label("user_is_active"),
                    User.account_status.label("user_account_status"),
                    GuardianRelationship.status.label("rel_status"),
                    GuardianRelationship.access_status.label("rel_access_status"),
                    GuardianRelationship.verification_status.label("rel_verification_status"),
                )
                .select_from(GuardianRelationship)
                .join(
                    GuardianProfile,
                    and_(
                        GuardianRelationship.guardian_profile_id == GuardianProfile.id,
                        GuardianProfile.school_id == clean_school_id,
                    ),
                )
                .outerjoin(
                    User,
                    and_(
                        GuardianProfile.user_id == User.id,
                        User.school_id == clean_school_id,
                    ),
                )
                .where(
                    GuardianRelationship.school_id == clean_school_id,
                    GuardianProfile.id == invitation.guardian_profile_id,
                )
            )
        ).all()

        if not rel_rows:
            return None, "GUARDIAN_NOT_FOUND"

        first = rel_rows[0]
        is_restricted = (
            first.gp_user_id is not None
            and (
                not first.user_is_active
                or str(first.user_account_status or "ACTIVE").upper() != "ACTIVE"
            )
        )
        has_active_rel = False
        for r in rel_rows:
            ver_st = _normalize_ver_status(r.rel_verification_status)
            if ver_st in (
                GuardianVerificationStatus.REVOKED.value,
                GuardianVerificationStatus.REJECTED.value,
            ) or str(r.rel_access_status or "").upper() != "ACTIVE":
                is_restricted = True
                break
            if str(r.rel_status or "").upper() == "ACTIVE":
                has_active_rel = True

        if is_restricted or not has_active_rel:
            return None, "GUARDIAN_RESTRICTED_OR_INACTIVE"

        raw_current_email = (
            first.gp_email
            if (first.gp_email is not None and str(first.gp_email).strip())
            else first.user_email
        )
        current_norm_email, _ = validate_email_address(raw_current_email)
        if current_norm_email != invitation.normalized_email:
            return None, "EMAIL_CHANGED"

        already_verified = (
            await session.execute(
                select(GuardianEmailVerification.id).where(
                    GuardianEmailVerification.school_id == clean_school_id,
                    GuardianEmailVerification.guardian_profile_id == invitation.guardian_profile_id,
                    GuardianEmailVerification.normalized_email == invitation.normalized_email,
                    GuardianEmailVerification.status == EmailVerificationStatus.VERIFIED.value,
                    GuardianEmailVerification.revoked_at.is_(None),
                )
            )
        ).first()
        if already_verified is not None:
            return None, "ALREADY_VERIFIED"

        # 2. Resolve school's authorized verified EMAIL sender identity
        sender_identity = await verified_email_sender(session, clean_school_id)
        if sender_identity is None:
            return None, "SENDER_IDENTITY_UNVERIFIED"

        return sender_identity, None

    @staticmethod
    async def dispatch_invitation(
        session: AsyncSession,
        *,
        school_id: str,
        invitation_id: str,
        transport: Optional[EmailVerificationTransport] = None,
        base_url: Optional[str] = None,
        enforce_school_dispatch_setting: bool = True,
        commit_before_send: bool = True,
    ) -> DispatcherOutcome:
        clean_school_id = _require_explicit_school_id(school_id)
        active_transport = (
            transport if transport is not None else UnconfiguredEmailVerificationTransport()
        )
        now = _utcnow()

        # Follow the processor's lock order for linked intents. Read the key first,
        # then lock the event before the invitation.
        linked_outbox_id = await session.scalar(
            select(EmailVerificationInvitation.outbox_id).where(
                EmailVerificationInvitation.school_id == clean_school_id,
                EmailVerificationInvitation.id == invitation_id,
            )
        )
        if linked_outbox_id:
            event = await session.scalar(
                select(NotificationOutbox)
                .where(NotificationOutbox.school_id == clean_school_id,
                       NotificationOutbox.id == linked_outbox_id)
                .with_for_update()
            )
            if event and (
                event.locked_by or event.claim_token or event.status in (
                    OutboxStatus.HELD.value, OutboxStatus.PROCESSED.value,
                    OutboxStatus.FAILED.value, OutboxStatus.CANCELLED.value,
                )
            ):
                return DispatcherOutcome(
                    invitation_id=invitation_id, status=event.status,
                    dispatched=False, error_code="OUTBOX_OWNS_DISPATCH",
                )

        invitation = (
            await session.execute(
                select(EmailVerificationInvitation)
                .where(
                    EmailVerificationInvitation.school_id == clean_school_id,
                    EmailVerificationInvitation.id == invitation_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()

        if invitation is None:
            raise EmailVerificationError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="INVITATION_NOT_FOUND",
                message="Email verification invitation not found in this school.",
            )

        if invitation.delivery_outcome == DeliveryOutcomeState.UNKNOWN_OUTCOME.value:
            return DispatcherOutcome(
                invitation_id=invitation.id,
                status=invitation.status,
                dispatched=False,
                challenge_id=invitation.last_challenge_id,
                delivery_correlation_ref=invitation.delivery_correlation_ref,
                delivery_outcome=DeliveryOutcomeState.UNKNOWN_OUTCOME.value,
                error_code="UNKNOWN_OUTCOME_REQUIRES_RECONCILIATION",
            )

        if invitation.status == InvitationStatus.VERIFIED.value:
            return DispatcherOutcome(
                invitation_id=invitation.id,
                status=invitation.status,
                dispatched=False,
                error_code="ALREADY_VERIFIED",
            )

        if invitation.status not in (
            InvitationStatus.PENDING.value,
            InvitationStatus.FAILED.value,
        ):
            return DispatcherOutcome(
                invitation_id=invitation.id,
                status=invitation.status,
                dispatched=False,
                error_code="INVITATION_NOT_DISPATCHABLE",
            )

        cfg = await SchoolEmailVerificationConfig.resolve(session, clean_school_id)
        if enforce_school_dispatch_setting and not cfg.auto_external_dispatch_enabled:
            if isinstance(active_transport, UnconfiguredEmailVerificationTransport):
                return DispatcherOutcome(
                    invitation_id=invitation.id,
                    status=invitation.status,
                    dispatched=False,
                    error_code="EXTERNAL_DISPATCH_DISABLED",
                )

        # Fail safely before minting challenges if transport is unconfigured
        if isinstance(active_transport, UnconfiguredEmailVerificationTransport):
            return DispatcherOutcome(
                invitation_id=invitation.id,
                status=invitation.status,
                dispatched=False,
                error_code="EMAIL_DELIVERY_NOT_CONFIGURED",
            )

        sender_identity, failure = await EmailVerificationDispatcher.resolve_dispatch_sender(
            session, clean_school_id, invitation
        )
        if failure:
            if failure == "ALREADY_VERIFIED":
                invitation.status = InvitationStatus.VERIFIED.value
                invitation.verified_at = now
            elif failure == "SENDER_IDENTITY_UNVERIFIED":
                invitation.status = InvitationStatus.FAILED.value
                invitation.failure_reason = failure
            else:
                invitation.status = InvitationStatus.CANCELLED.value
                invitation.failure_reason = failure
            await session.flush()
            return DispatcherOutcome(
                invitation_id=invitation.id, status=invitation.status,
                dispatched=False, error_code=failure,
            )

        # 3. Prepare fresh verification challenge & correlation ref, then release DB lock BEFORE transport call
        corr_ref = invitation.delivery_correlation_ref or f"evdel-{uuid.uuid4().hex[:16]}"
        invitation.status = InvitationStatus.PROCESSING.value
        invitation.delivery_correlation_ref = corr_ref
        invitation.delivery_outcome = DeliveryOutcomeState.PENDING.value
        await session.flush()

        # Defer external dispatch until after challenge row is flushed/committed
        captured_dispatch_args: Dict[str, Any] = {}

        class _DeferringTransport:
            async def send_verification_link(self, **kwargs: Any) -> Any:
                captured_dispatch_args.update(kwargs)
                from app.services.email_verification_service import (
                    EmailVerificationDispatchResult,
                )

                return EmailVerificationDispatchResult(
                    dispatched=True,
                    status="DEFERRED_FOR_COMMIT",
                    provider="deferred",
                )

        ev_service = EmailVerificationService(transport=_DeferringTransport())
        created_challenge = await ev_service.create_challenge(
            session,
            school_id=clean_school_id,
            guardian_profile_id=invitation.guardian_profile_id,
            user_id=invitation.user_id,
            email=invitation.normalized_email,
            issued_via="BULK_DISPATCH",
            base_url=base_url,
            cooldown_seconds=0,
            enforce_public_rate_limits=False,
        )
        invitation.last_challenge_id = created_challenge.challenge_id
        if invitation.outbox_id:
            await session.execute(
                update(NotificationOutbox)
                .where(
                    NotificationOutbox.school_id == clean_school_id,
                    NotificationOutbox.id == invitation.outbox_id,
                )
                .values(status=OutboxStatus.PROCESSING.value, updated_at=now)
            )
        # Flush / commit challenge + processing state before invoking external provider
        await session.flush()
        if commit_before_send and not session.in_nested_transaction():
            await session.commit()

        # 4. Invoke provider transport with NO database lock held
        try:
            dispatch_res = await active_transport.send_verification_link(**captured_dispatch_args)
        except Exception as exc:
            invitation.status = InvitationStatus.FAILED.value
            invitation.delivery_outcome = DeliveryOutcomeState.FAILED.value
            invitation.failure_reason = f"PROVIDER_ERROR:{type(exc).__name__}"[:255]
            await session.flush()
            if commit_before_send and not session.in_nested_transaction():
                await session.commit()
            return DispatcherOutcome(
                invitation_id=invitation.id,
                status=invitation.status,
                dispatched=False,
                challenge_id=created_challenge.challenge_id,
                sender_identity_id=sender_identity.id,
                delivery_correlation_ref=corr_ref,
                delivery_outcome=DeliveryOutcomeState.FAILED.value,
                error_code=invitation.failure_reason,
            )

        if dispatch_res.dispatched:
            done_at = _utcnow()
            outcome_val = (
                DeliveryOutcomeState.DELIVERED.value
                if (dispatch_res.status or "").upper() == DeliveryOutcomeState.DELIVERED.value
                else DeliveryOutcomeState.ACCEPTED_BY_PROVIDER.value
            )
            invitation.status = InvitationStatus.SENT.value
            invitation.dispatched_at = done_at
            invitation.provider_accepted_at = invitation.provider_accepted_at or done_at
            invitation.delivery_outcome = outcome_val
            invitation.failure_reason = None
            if invitation.outbox_id:
                await session.execute(
                    update(NotificationOutbox)
                    .where(
                        NotificationOutbox.school_id == clean_school_id,
                        NotificationOutbox.id == invitation.outbox_id,
                    )
                    .values(
                        status=OutboxStatus.PROCESSED.value,
                        processed_at=done_at,
                        updated_at=done_at,
                    )
                )
            await session.flush()
            if commit_before_send and not session.in_nested_transaction():
                await session.commit()
            return DispatcherOutcome(
                invitation_id=invitation.id,
                status=invitation.status,
                dispatched=True,
                challenge_id=created_challenge.challenge_id,
                sender_identity_id=sender_identity.id,
                delivery_correlation_ref=corr_ref,
                delivery_outcome=outcome_val,
            )

        raw_status_upper = (dispatch_res.status or "").upper()
        uncertain = raw_status_upper in ("UNKNOWN_OUTCOME", "UNCERTAIN")
        suppressed = raw_status_upper == DeliveryOutcomeState.SUPPRESSED.value
        if uncertain:
            invitation.status = InvitationStatus.PROCESSING.value
            invitation.delivery_outcome = DeliveryOutcomeState.UNKNOWN_OUTCOME.value
        elif suppressed:
            invitation.status = InvitationStatus.CANCELLED.value
            invitation.delivery_outcome = DeliveryOutcomeState.SUPPRESSED.value
        else:
            invitation.status = InvitationStatus.FAILED.value
            invitation.delivery_outcome = DeliveryOutcomeState.FAILED.value

        invitation.failure_reason = (dispatch_res.error_code or dispatch_res.status or "DELIVERY_FAILED")[:255]
        await session.flush()
        if commit_before_send and not session.in_nested_transaction():
            await session.commit()
        return DispatcherOutcome(
            invitation_id=invitation.id,
            status=invitation.status,
            dispatched=False,
            challenge_id=created_challenge.challenge_id,
            sender_identity_id=sender_identity.id,
            delivery_correlation_ref=corr_ref,
            delivery_outcome=invitation.delivery_outcome,
            error_code=invitation.failure_reason,
        )


class DeliveryOutcomeReconciler:
    """Provider-independent reconciliation interface for future SES/SNS delivery events."""

    @staticmethod
    async def record_suppression(
        session: AsyncSession, *, school_id: str, normalized_email: str,
        suppression_type: str, reason: str, provider_name: str,
        correlation_ref: str, now: datetime,
    ) -> None:
        await session.execute(
            pg_insert(EmailSuppression)
            .values(
                id=generate_esup_id(),
                school_id=school_id,
                normalized_email=normalized_email,
                suppression_type=suppression_type,
                reason=(reason or suppression_type)[:255],
                source_provider=provider_name,
                source_correlation_ref=correlation_ref,
                is_active=True,
                suppressed_at=now,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_nothing()
        )

    @staticmethod
    async def reconcile_provider_event(
        session: AsyncSession,
        *,
        school_id: str,
        delivery_correlation_ref: str,
        event_type: str,
        provider_name: str = "ses",
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_school_id = _require_explicit_school_id(school_id)
        clean_ref = (delivery_correlation_ref or "").strip()
        norm_event = (event_type or "").strip().upper()
        now = _utcnow()

        managed_attempt = await session.scalar(
            select(NotificationDelivery.id).where(
                NotificationDelivery.school_id == clean_school_id,
                NotificationDelivery.id == clean_ref,
            )
        )
        if managed_attempt is not None:
            return {"matched": False, "delivery_correlation_ref": clean_ref}

        inv = (
            await session.execute(
                select(EmailVerificationInvitation)
                .where(
                    EmailVerificationInvitation.school_id == clean_school_id,
                    EmailVerificationInvitation.delivery_correlation_ref == clean_ref,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if inv is None:
            return {"matched": False, "delivery_correlation_ref": clean_ref}

        if norm_event in ("ACCEPTED", "ACCEPTED_BY_PROVIDER"):
            if inv.status in (InvitationStatus.PROCESSING.value, InvitationStatus.FAILED.value):
                inv.status = InvitationStatus.SENT.value
            inv.delivery_outcome = DeliveryOutcomeState.ACCEPTED_BY_PROVIDER.value
            inv.provider_accepted_at = inv.provider_accepted_at or now
            inv.dispatched_at = inv.dispatched_at or now
            inv.failure_reason = None
        elif norm_event == "DELIVERED":
            if inv.status != InvitationStatus.VERIFIED.value:
                inv.status = InvitationStatus.SENT.value
            inv.delivery_outcome = DeliveryOutcomeState.DELIVERED.value
            inv.provider_accepted_at = inv.provider_accepted_at or now
            inv.dispatched_at = inv.dispatched_at or now
            inv.failure_reason = None
        elif norm_event in ("PERMANENT_BOUNCE", "COMPLAINT"):
            suppression_type = (
                EmailSuppressionType.COMPLAINT.value
                if norm_event == "COMPLAINT"
                else EmailSuppressionType.PERMANENT_BOUNCE.value
            )
            inv.status = InvitationStatus.CANCELLED.value
            inv.delivery_outcome = DeliveryOutcomeState.SUPPRESSED.value
            inv.failure_reason = (reason or suppression_type)[:255]
            await DeliveryOutcomeReconciler.record_suppression(
                session, school_id=clean_school_id, normalized_email=inv.normalized_email,
                suppression_type=suppression_type, reason=reason or suppression_type,
                provider_name=provider_name, correlation_ref=clean_ref, now=now,
            )
            await session.execute(
                update(EmailVerificationReminder)
                .where(
                    EmailVerificationReminder.school_id == clean_school_id,
                    EmailVerificationReminder.invitation_id == inv.id,
                    EmailVerificationReminder.status.in_(
                        [ReminderStatus.PENDING.value, ReminderStatus.PROCESSING.value]
                    ),
                )
                .values(
                    status=ReminderStatus.CANCELLED.value,
                    cancel_reason=suppression_type,
                    cancelled_at=now,
                    updated_at=now,
                )
            )
        elif norm_event == "FAILED":
            inv.status = InvitationStatus.FAILED.value
            inv.delivery_outcome = DeliveryOutcomeState.FAILED.value
            inv.failure_reason = (reason or "PROVIDER_DELIVERY_FAILED")[:255]

        inv.updated_at = now
        await session.flush()
        return {
            "matched": True,
            "invitation_id": inv.id,
            "status": inv.status,
            "delivery_outcome": inv.delivery_outcome,
            "delivery_correlation_ref": clean_ref,
        }
