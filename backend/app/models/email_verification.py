from datetime import date, datetime
import enum
from typing import Any, Dict, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    event,
    inspect,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship

from app.db.base import Base, generate_id
from app.models.tenant import SchoolTenantAliasMixin


class EmailVerificationStatus(str, enum.Enum):
    UNVERIFIED = "UNVERIFIED"
    PENDING = "PENDING"
    VERIFIED = "VERIFIED"
    REVOKED = "REVOKED"


class BulkJobStatus(str, enum.Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class InvitationStatus(str, enum.Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    SENT = "SENT"
    VERIFIED = "VERIFIED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    CANCELLED = "CANCELLED"
    DEFERRED = "DEFERRED"


class BulkJobItemStatus(str, enum.Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    INVITED = "INVITED"
    SKIPPED = "SKIPPED"
    DEFERRED = "DEFERRED"
    FAILED = "FAILED"


class ReminderStatus(str, enum.Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    SENT = "SENT"
    CANCELLED = "CANCELLED"
    SKIPPED = "SKIPPED"
    FAILED = "FAILED"


class EmailSuppressionType(str, enum.Enum):
    PERMANENT_BOUNCE = "PERMANENT_BOUNCE"
    COMPLAINT = "COMPLAINT"
    ADMIN_SUPPRESSED = "ADMIN_SUPPRESSED"


class DeliveryOutcomeState(str, enum.Enum):
    PENDING = "PENDING"
    ACCEPTED_BY_PROVIDER = "ACCEPTED_BY_PROVIDER"
    DELIVERED = "DELIVERED"
    FAILED = "FAILED"
    SUPPRESSED = "SUPPRESSED"
    UNKNOWN_OUTCOME = "UNKNOWN_OUTCOME"


def generate_gev_id() -> str:
    return generate_id("gev")


def generate_evc_id() -> str:
    return generate_id("evc")


def generate_evbj_id() -> str:
    return generate_id("evbj")


def generate_evinv_id() -> str:
    return generate_id("evinv")


def generate_evbji_id() -> str:
    return generate_id("evbji")


def generate_evq_id() -> str:
    return generate_id("evq")


def generate_evr_id() -> str:
    return generate_id("evr")


def generate_esup_id() -> str:
    return generate_id("esup")


class GuardianEmailVerification(Base, SchoolTenantAliasMixin):
    """Per-school, per-identity email ownership verification state for a normalized email."""

    __tablename__ = "guardian_email_verifications"
    __table_args__ = (
        UniqueConstraint("school_id", "id", name="uq_gev_school_id"),
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
        CheckConstraint("btrim(normalized_email) <> ''", name="normalized_email_nonempty"),
        CheckConstraint(
            "guardian_profile_id IS NOT NULL OR user_id IS NOT NULL",
            name="identity_present",
        ),
        CheckConstraint(
            "status IN ('UNVERIFIED', 'PENDING', 'VERIFIED', 'REVOKED')",
            name="status_valid",
        ),
        Index(
            "uq_gev_school_profile_email",
            "school_id",
            "guardian_profile_id",
            "normalized_email",
            unique=True,
            postgresql_where=text("guardian_profile_id IS NOT NULL"),
        ),
        Index(
            "uq_gev_school_user_email",
            "school_id",
            "user_id",
            "normalized_email",
            unique=True,
            postgresql_where=text("user_id IS NOT NULL AND guardian_profile_id IS NULL"),
        ),
        Index(
            "idx_gev_school_email_status",
            "school_id",
            "normalized_email",
            "status",
        ),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_gev_id, index=True)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    guardian_profile_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        ForeignKey("guardian_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    user_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    normalized_email: Mapped[str] = mapped_column(String(254), nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(20),
        default=EmailVerificationStatus.UNVERIFIED.value,
        nullable=False,
    )
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_reason: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    verified_by_challenge_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)

    challenges: Mapped[list["EmailVerificationChallenge"]] = relationship(
        "EmailVerificationChallenge",
        back_populates="verification",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return (
            f"<GuardianEmailVerification id={self.id!r} school_id={self.school_id!r} "
            f"guardian_profile_id={self.guardian_profile_id!r} user_id={self.user_id!r} "
            f"status={self.status!r}>"
        )


class EmailVerificationChallenge(Base, SchoolTenantAliasMixin):
    """Single-use expiring email verification challenge storing only a SHA-256 token digest."""

    __tablename__ = "email_verification_challenges"
    __table_args__ = (
        ForeignKeyConstraint(
            ["school_id", "verification_id"],
            ["guardian_email_verifications.school_id", "guardian_email_verifications.id"],
            name="fk_evc_school_verification",
            ondelete="CASCADE",
        ),
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
        CheckConstraint("btrim(normalized_email) <> ''", name="normalized_email_nonempty"),
        CheckConstraint("char_length(token_digest) = 64", name="token_digest_sha256_len"),
        Index(
            "idx_evc_school_verification_created",
            "school_id",
            "verification_id",
            "created_at",
        ),
        Index(
            "idx_evc_school_profile_created",
            "school_id",
            "guardian_profile_id",
            "created_at",
        ),
        Index("idx_evc_school_expires", "school_id", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_evc_id, index=True)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    verification_id: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    guardian_profile_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        ForeignKey("guardian_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    user_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    normalized_email: Mapped[str] = mapped_column(String(254), nullable=False)
    purpose: Mapped[str] = mapped_column(
        String(50),
        default="GUARDIAN_EMAIL_OWNERSHIP",
        nullable=False,
    )
    token_digest: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    replaced_by_challenge_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    issued_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    issued_via: Mapped[str] = mapped_column(String(30), default="ADMIN", nullable=False)

    verification: Mapped["GuardianEmailVerification"] = relationship(
        "GuardianEmailVerification",
        back_populates="challenges",
    )

    def __repr__(self) -> str:
        return (
            f"<EmailVerificationChallenge id={self.id!r} school_id={self.school_id!r} "
            f"verification_id={self.verification_id!r} issued_via={self.issued_via!r}>"
        )


class EmailVerificationBulkJob(Base, SchoolTenantAliasMixin):
    """Auditable per-school bulk email verification invitation preparation batch."""

    __tablename__ = "email_verification_bulk_jobs"
    __table_args__ = (
        UniqueConstraint("school_id", "id", name="uq_evbj_school_id"),
        UniqueConstraint("school_id", "idempotency_key", name="uq_evbj_school_idempotency"),
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
        CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED', 'CANCELLED')",
            name="status_valid",
        ),
        CheckConstraint("batch_size >= 1 AND batch_size <= 500", name="batch_size_range"),
        Index("idx_evbj_school_created", "school_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_evbj_id, index=True)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default=BulkJobStatus.PENDING.value, nullable=False)
    target_filter_json: Mapped[Dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    batch_size: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    requested_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    total_guardians: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    already_verified_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    eligible_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    invited_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skipped_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    invitations: Mapped[list["EmailVerificationInvitation"]] = relationship(
        "EmailVerificationInvitation",
        back_populates="bulk_job",
    )

    def __repr__(self) -> str:
        return (
            f"<EmailVerificationBulkJob id={self.id!r} school_id={self.school_id!r} "
            f"status={self.status!r} invited_count={self.invited_count!r}>"
        )


class EmailVerificationInvitation(Base, SchoolTenantAliasMixin):
    """Durable invitation intent record (no raw verification tokens or token-bearing URLs)."""

    __tablename__ = "email_verification_invitations"
    __table_args__ = (
        UniqueConstraint("school_id", "id", name="uq_evinv_school_id"),
        UniqueConstraint("school_id", "idempotency_key", name="uq_evinv_school_idempotency"),
        ForeignKeyConstraint(
            ["school_id", "bulk_job_id"],
            ["email_verification_bulk_jobs.school_id", "email_verification_bulk_jobs.id"],
            name="fk_evinv_school_bulk_job",
            ondelete="SET NULL",
        ),
        ForeignKeyConstraint(
            ["school_id", "outbox_id"],
            ["notification_outbox.school_id", "notification_outbox.id"],
            name="fk_evinv_school_outbox",
            ondelete="SET NULL",
        ),
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
        CheckConstraint("btrim(normalized_email) <> ''", name="normalized_email_nonempty"),
        CheckConstraint(
            "guardian_profile_id IS NOT NULL OR user_id IS NOT NULL",
            name="identity_present",
        ),
        CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'SENT', 'VERIFIED', 'FAILED', 'SKIPPED', 'CANCELLED', 'DEFERRED')",
            name="status_valid",
        ),
        Index(
            "uq_evinv_active_profile_email",
            "school_id",
            "guardian_profile_id",
            "normalized_email",
            unique=True,
            postgresql_where=text(
                "guardian_profile_id IS NOT NULL AND status IN ('PENDING', 'PROCESSING', 'SENT')"
            ),
        ),
        Index(
            "uq_evinv_active_user_email",
            "school_id",
            "user_id",
            "normalized_email",
            unique=True,
            postgresql_where=text(
                "user_id IS NOT NULL AND guardian_profile_id IS NULL AND status IN ('PENDING', 'PROCESSING', 'SENT')"
            ),
        ),
        Index("idx_evinv_school_status_created", "school_id", "status", "created_at"),
        Index("idx_evinv_school_bulk_job", "school_id", "bulk_job_id"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_evinv_id, index=True)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    bulk_job_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, index=True)
    guardian_profile_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        ForeignKey("guardian_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    user_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    normalized_email: Mapped[str] = mapped_column(String(254), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(30), default="BULK_ADMIN", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default=InvitationStatus.PENDING.value, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    outbox_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, index=True)
    last_challenge_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    failure_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    dispatched_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    provider_accepted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    delivery_correlation_ref: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    delivery_outcome: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    deferred_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    bulk_job: Mapped[Optional["EmailVerificationBulkJob"]] = relationship(
        "EmailVerificationBulkJob",
        back_populates="invitations",
    )

    def __repr__(self) -> str:
        return (
            f"<EmailVerificationInvitation id={self.id!r} school_id={self.school_id!r} "
            f"guardian_profile_id={self.guardian_profile_id!r} status={self.status!r} source={self.source!r}>"
        )


EMAIL_VERIFICATION_MODELS = (
    GuardianEmailVerification,
    EmailVerificationChallenge,
    EmailVerificationBulkJob,
    EmailVerificationInvitation,
)


class EmailVerificationBulkJobItem(Base, SchoolTenantAliasMixin):
    """Durable recipient snapshot item for keyset-paginated bulk jobs and recovery."""

    __tablename__ = "email_verification_bulk_job_items"
    __table_args__ = (
        UniqueConstraint("school_id", "bulk_job_id", "guardian_profile_id", name="uq_evbji_job_guardian"),
        ForeignKeyConstraint(
            ["school_id", "bulk_job_id"],
            ["email_verification_bulk_jobs.school_id", "email_verification_bulk_jobs.id"],
            name="fk_evbji_school_bulk_job",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["school_id", "invitation_id"],
            ["email_verification_invitations.school_id", "email_verification_invitations.id"],
            name="fk_evbji_school_invitation",
            ondelete="SET NULL",
        ),
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
        CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'INVITED', 'SKIPPED', 'DEFERRED', 'FAILED')",
            name="status_valid",
        ),
        Index(
            "idx_evbji_job_status_keyset",
            "school_id",
            "bulk_job_id",
            "status",
            "guardian_profile_id",
        ),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_evbji_id, index=True)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    bulk_job_id: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    guardian_profile_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("guardian_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    normalized_email: Mapped[Optional[str]] = mapped_column(String(254), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default=BulkJobItemStatus.PENDING.value, nullable=False)
    invitation_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    skip_reason: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    def __repr__(self) -> str:
        return (
            f"<EmailVerificationBulkJobItem id={self.id!r} school_id={self.school_id!r} "
            f"bulk_job_id={self.bulk_job_id!r} status={self.status!r}>"
        )


class SchoolEmailVerificationQuota(Base, SchoolTenantAliasMixin):
    """Atomic per-school daily quota reservation and consumption ledger."""

    __tablename__ = "school_email_verification_quotas"
    __table_args__ = (
        UniqueConstraint("school_id", "quota_date", name="uq_evq_school_date"),
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
        CheckConstraint("daily_limit >= 0", name="daily_limit_nonneg"),
        CheckConstraint("reserved_count >= 0", name="reserved_nonneg"),
        CheckConstraint("consumed_count >= 0", name="consumed_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_evq_id, index=True)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    quota_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    daily_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=2000)
    reserved_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    consumed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    def __repr__(self) -> str:
        return (
            f"<SchoolEmailVerificationQuota id={self.id!r} school_id={self.school_id!r} "
            f"quota_date={self.quota_date!r} reserved={self.reserved_count!r}>"
        )


class EmailVerificationReminder(Base, SchoolTenantAliasMixin):
    """Durable automatic verification reminder schedule and outbox linkage."""

    __tablename__ = "email_verification_reminders"
    __table_args__ = (
        UniqueConstraint("school_id", "invitation_id", "reminder_number", name="uq_evr_invitation_num"),
        UniqueConstraint("school_id", "idempotency_key", name="uq_evr_school_idempotency"),
        ForeignKeyConstraint(
            ["school_id", "invitation_id"],
            ["email_verification_invitations.school_id", "email_verification_invitations.id"],
            name="fk_evr_school_invitation",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["school_id", "outbox_id"],
            ["notification_outbox.school_id", "notification_outbox.id"],
            name="fk_evr_school_outbox",
            ondelete="SET NULL",
        ),
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
        CheckConstraint("reminder_number IN (1, 2)", name="reminder_number_valid"),
        CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'SENT', 'CANCELLED', 'SKIPPED', 'FAILED')",
            name="status_valid",
        ),
        Index("idx_evr_school_status_sched", "school_id", "status", "scheduled_for"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_evr_id, index=True)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    invitation_id: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    guardian_profile_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        ForeignKey("guardian_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    user_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    normalized_email: Mapped[str] = mapped_column(String(254), nullable=False, index=True)
    reminder_number: Mapped[int] = mapped_column(Integer, nullable=False)
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default=ReminderStatus.PENDING.value, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    outbox_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    last_challenge_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    cancel_reason: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:
        return (
            f"<EmailVerificationReminder id={self.id!r} school_id={self.school_id!r} "
            f"invitation_id={self.invitation_id!r} reminder_number={self.reminder_number!r} status={self.status!r}>"
        )


class EmailSuppression(Base, SchoolTenantAliasMixin):
    """Per-school permanent bounce, complaint, and administrative email suppression list."""

    __tablename__ = "email_suppressions"
    __table_args__ = (
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
        CheckConstraint("btrim(normalized_email) <> ''", name="normalized_email_nonempty"),
        CheckConstraint(
            "suppression_type IN ('PERMANENT_BOUNCE', 'COMPLAINT', 'ADMIN_SUPPRESSED')",
            name="suppression_type_valid",
        ),
        Index(
            "uq_esup_school_active_email",
            "school_id",
            "normalized_email",
            unique=True,
            postgresql_where=text("is_active IS TRUE"),
        ),
        Index("idx_esup_school_email", "school_id", "normalized_email"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_esup_id, index=True)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    normalized_email: Mapped[str] = mapped_column(String(254), nullable=False)
    suppression_type: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    source_provider: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    source_correlation_ref: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    suppressed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lifted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:
        return (
            f"<EmailSuppression id={self.id!r} school_id={self.school_id!r} "
            f"suppression_type={self.suppression_type!r} is_active={self.is_active!r}>"
        )


EMAIL_VERIFICATION_MODELS = (
    GuardianEmailVerification,
    EmailVerificationChallenge,
    EmailVerificationBulkJob,
    EmailVerificationInvitation,
    EmailVerificationBulkJobItem,
    SchoolEmailVerificationQuota,
    EmailVerificationReminder,
    EmailSuppression,
)


@event.listens_for(Session, "before_flush")
def _validate_email_verification_tenant_guard(
    session: Session, _flush_context: Any, _instances: Any
) -> None:
    """Enforce strict tenant presence, non-fallback school_id, and immutability."""
    from app.core.tenant_context import current_tenant_ctx, resolve_active_school_id

    active_school_id = resolve_active_school_id() or session.info.get("tenant_school_id")
    if isinstance(active_school_id, str):
        active_school_id = active_school_id.strip()
    bound_tenant_uuid = current_tenant_ctx.get()
    has_active_tenant_ctx = bound_tenant_uuid is not None or bool(active_school_id)

    for obj in session.new:
        if not isinstance(obj, EMAIL_VERIFICATION_MODELS):
            continue
        raw_sid = getattr(obj, "school_id", None)
        sid = raw_sid.strip() if isinstance(raw_sid, str) else raw_sid
        if not sid:
            if active_school_id and (active_school_id.lower() != "sch-main" or bound_tenant_uuid is not None):
                sid = active_school_id
                obj.school_id = sid
            else:
                raise ValueError(
                    f"Missing or invalid tenant context for {obj.__class__.__name__}: "
                    "explicit non-empty school_id is required."
                )
        # Reject 'sch-main' when it is an unbound fallback; allow only when explicitly bound to a tenant UUID.
        if isinstance(sid, str) and sid.lower() == "sch-main" and bound_tenant_uuid is None:
            raise ValueError(
                f"Rejected fallback school_id 'sch-main' for {obj.__class__.__name__}: "
                "explicit school tenant context is required."
            )
        obj.school_id = sid
        if has_active_tenant_ctx and active_school_id and (
            active_school_id.lower() != "sch-main" or bound_tenant_uuid is not None
        ) and sid != active_school_id:
            raise ValueError(
                f"Cross-tenant write rejected for {obj.__class__.__name__}: "
                f"record school_id '{sid}' does not match active tenant '{active_school_id}'."
            )

    for obj in session.dirty:
        if not isinstance(obj, EMAIL_VERIFICATION_MODELS):
            continue
        hist = inspect(obj).attrs.school_id.history
        if hist.has_changes():
            raise ValueError(
                f"Unauthorized tenant change rejected for {obj.__class__.__name__}: "
                "school_id is immutable."
            )
