from datetime import datetime, timezone
import enum
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
    inspect,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship

from app.db.base import Base, generate_id
from app.models.tenant import SchoolTenantAliasMixin


class NotificationChannel(str, enum.Enum):
    EMAIL = "EMAIL"
    SMS = "SMS"
    IN_APP = "IN_APP"
    PUSH = "PUSH"


class SenderVerificationStatus(str, enum.Enum):
    UNVERIFIED = "UNVERIFIED"
    PENDING = "PENDING"
    VERIFIED = "VERIFIED"
    FAILED = "FAILED"
    REVOKED = "REVOKED"


class RecipientType(str, enum.Enum):
    GUARDIAN_PROFILE = "GUARDIAN_PROFILE"
    USER = "USER"
    STUDENT_PROFILE = "STUDENT_PROFILE"


class OutboxStatus(str, enum.Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    PROCESSED = "PROCESSED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    HELD = "HELD"


class NotificationLifecycleStatus(str, enum.Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    ACCEPTED_BY_PROVIDER = "ACCEPTED_BY_PROVIDER"
    DELIVERED = "DELIVERED"
    FAILED = "FAILED"
    SUPPRESSED = "SUPPRESSED"
    CANCELLED = "CANCELLED"
    UNKNOWN_OUTCOME = "UNKNOWN_OUTCOME"


NotificationStatus = NotificationLifecycleStatus
DeliveryStatus = NotificationLifecycleStatus


def generate_sns_id() -> str:
    return generate_id("sns")


def generate_ssi_id() -> str:
    return generate_id("ssi")


def generate_sesb_id() -> str:
    return generate_id("sesb")


def generate_sesi_id() -> str:
    return generate_id("sesi")


def generate_ntpl_id() -> str:
    return generate_id("ntpl")


def generate_npref_id() -> str:
    return generate_id("npref")


def generate_nout_id() -> str:
    return generate_id("nout")


def generate_ntf_id() -> str:
    return generate_id("ntf")


def generate_ndel_id() -> str:
    return generate_id("ndel")


class SchoolNotificationSetting(Base, SchoolTenantAliasMixin):
    """Per-school notification feature toggles, quiet hours, and retry policy."""

    __tablename__ = "school_notification_settings"
    __table_args__ = (
        UniqueConstraint("school_id", name="uq_school_notification_settings_school_id"),
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
        CheckConstraint("max_retries >= 0 AND max_retries <= 20", name="max_retries_range"),
        CheckConstraint("daily_email_limit IS NULL OR daily_email_limit >= 0", name="daily_email_limit_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_sns_id, index=True)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    email_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sms_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    in_app_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    attendance_alerts_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    fee_reminders_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    payment_confirmations_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    late_alerts_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    homework_alerts_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    exam_alerts_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    result_alerts_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    announcements_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False
    )
    # NULL uses the default schedule in app.services.school_emails.
    fee_reminder_schedule: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    # Most real emails this school may send in 24 hours. NULL uses SES_SCHOOL_DAILY_LIMIT.
    daily_email_limit: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    quiet_hours_start: Mapped[Optional[str]] = mapped_column(String(5), nullable=True)
    quiet_hours_end: Mapped[Optional[str]] = mapped_column(String(5), nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)
    max_retries: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    metadata_json: Mapped[Dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    updated_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    def __repr__(self) -> str:
        return (
            f"<SchoolNotificationSetting id={self.id!r} school_id={self.school_id!r} "
            f"email_enabled={self.email_enabled!r} sms_enabled={self.sms_enabled!r}>"
        )


class SchoolSenderIdentity(Base, SchoolTenantAliasMixin):
    """Per-school verified sender email/SMS identity metadata."""

    __tablename__ = "school_sender_identities"
    __table_args__ = (
        UniqueConstraint("school_id", "id", name="uq_school_sender_identities_school_id_id"),
        UniqueConstraint("school_id", "channel", "from_email", name="uq_school_sender_identities_channel_from"),
        Index(
            "uq_school_sender_identities_default_active",
            "school_id",
            "channel",
            unique=True,
            postgresql_where=text("is_default IS TRUE AND is_active IS TRUE"),
        ),
        Index("idx_ssi_school_channel_status", "school_id", "channel", "verification_status"),
        ForeignKeyConstraint(
            ["school_id", "ses_identity_id"],
            ["school_ses_identities.school_id", "school_ses_identities.id"],
            name="fk_ssi_school_ses_identity",
            ondelete="RESTRICT",
        ),
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
        CheckConstraint("channel IN ('EMAIL', 'SMS')", name="channel_valid"),
        CheckConstraint(
            "verification_status IN ('UNVERIFIED', 'PENDING', 'VERIFIED', 'FAILED', 'REVOKED')",
            name="verification_status_valid",
        ),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_ssi_id, index=True)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    channel: Mapped[str] = mapped_column(String(20), default=NotificationChannel.EMAIL.value, nullable=False)
    display_name: Mapped[str] = mapped_column(String(150), nullable=False)
    from_email: Mapped[str] = mapped_column(String(255), nullable=False)
    reply_to_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    domain: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    verification_status: Mapped[str] = mapped_column(
        String(24),
        default=SenderVerificationStatus.UNVERIFIED.value,
        nullable=False,
    )
    verification_token: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    provider_identity_ref: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    ses_identity_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    created_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    def __repr__(self) -> str:
        return (
            f"<SchoolSenderIdentity id={self.id!r} school_id={self.school_id!r} "
            f"channel={self.channel!r} status={self.verification_status!r}>"
        )


class SchoolSesBinding(Base, SchoolTenantAliasMixin):
    """One SES tenant per school in one approved AWS account and region (03B)."""

    __tablename__ = "school_ses_bindings"
    __table_args__ = (
        UniqueConstraint("school_id", "id", name="uq_school_ses_bindings_school_id_id"),
        UniqueConstraint(
            "aws_account_id", "region", "tenant_name", name="uq_school_ses_bindings_account_region_tenant"
        ),
        Index(
            "uq_school_ses_bindings_active_school",
            "school_id",
            unique=True,
            postgresql_where=text("is_active IS TRUE"),
        ),
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
        CheckConstraint("aws_account_id ~ '^[0-9]{12}$'", name="aws_account_id_valid"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_sesb_id, index=True)
    school_id: Mapped[str] = mapped_column(
        String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True
    )
    aws_account_id: Mapped[str] = mapped_column(String(12), nullable=False)
    region: Mapped[str] = mapped_column(String(32), nullable=False)
    tenant_name: Mapped[str] = mapped_column(String(64), nullable=False)
    configuration_set_name: Mapped[str] = mapped_column(String(64), nullable=False)
    tenant_arn: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    sending_status: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    readiness_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class SchoolSesIdentity(Base, SchoolTenantAliasMixin):
    """A domain sending identity claimed exclusively by one school (03B)."""

    __tablename__ = "school_ses_identities"
    __table_args__ = (
        UniqueConstraint("school_id", "id", name="uq_school_ses_identities_school_id_id"),
        ForeignKeyConstraint(
            ["school_id", "binding_id"],
            ["school_ses_bindings.school_id", "school_ses_bindings.id"],
            name="fk_school_ses_identities_school_binding",
            ondelete="RESTRICT",
        ),
        Index(
            "uq_school_ses_identities_active_identity",
            "identity_name",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
        CheckConstraint("identity_name = lower(identity_name)", name="identity_name_lowercase"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_sesi_id, index=True)
    school_id: Mapped[str] = mapped_column(
        String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True
    )
    binding_id: Mapped[str] = mapped_column(String(50), nullable=False)
    identity_name: Mapped[str] = mapped_column(String(253), nullable=False)
    identity_arn: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    ses_verification_status: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    dkim_status: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    dkim_tokens: Mapped[List[str]] = mapped_column(JSONB, default=list, nullable=False)
    ownership_token: Mapped[str] = mapped_column(String(64), nullable=False)
    ownership_verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    associated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    readiness_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(50), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    revocation_reason: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)


class SesEventReceipt(Base, SchoolTenantAliasMixin):
    """One authenticated SNS delivery of an SES event, deduplicated per topic (03D).

    Holds no message content, addresses or tokens: only what links the event to an attempt.
    """

    __tablename__ = "ses_event_receipts"
    __table_args__ = (
        UniqueConstraint("topic_arn", "sns_message_id", name="uq_ses_event_receipts_topic_message"),
        ForeignKeyConstraint(
            ["school_id", "notification_delivery_id"],
            ["notification_deliveries.school_id", "notification_deliveries.id"],
            name="fk_ses_event_receipts_school_delivery",
            ondelete="RESTRICT",
        ),
        Index("idx_ses_event_receipts_school_delivery", "school_id", "notification_delivery_id"),
        Index("idx_ses_event_receipts_school_received", "school_id", "received_at"),
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=lambda: generate_id("sesr"))
    school_id: Mapped[str] = mapped_column(
        String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True
    )
    notification_delivery_id: Mapped[str] = mapped_column(String(50), nullable=False)
    topic_arn: Mapped[str] = mapped_column(String(300), nullable=False)
    sns_message_id: Mapped[str] = mapped_column(String(100), nullable=False)
    ses_message_id: Mapped[str] = mapped_column(String(255), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    event_detail: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    event_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    result: Mapped[str] = mapped_column(String(24), nullable=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )


class NotificationTemplate(Base, SchoolTenantAliasMixin):
    """Per-school versioned message templates per event type, channel, and locale."""

    __tablename__ = "notification_templates"
    __table_args__ = (
        UniqueConstraint("school_id", "id", name="uq_notification_templates_school_id_id"),
        UniqueConstraint(
            "school_id",
            "code",
            "channel",
            "locale",
            "version",
            name="uq_notification_templates_code_channel_locale_ver",
        ),
        Index("idx_ntpl_school_event_channel_active", "school_id", "event_type", "channel", "is_active"),
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("channel IN ('EMAIL', 'SMS', 'IN_APP', 'PUSH')", name="channel_valid"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_ntpl_id, index=True)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    locale: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    subject_template: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    body_text_template: Mapped[str] = mapped_column(Text, nullable=False)
    body_html_template: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    variables_schema: Mapped[List[Any]] = mapped_column(JSONB, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    def __repr__(self) -> str:
        return (
            f"<NotificationTemplate id={self.id!r} school_id={self.school_id!r} "
            f"code={self.code!r} channel={self.channel!r} version={self.version!r}>"
        )


class NotificationPreference(Base, SchoolTenantAliasMixin):
    """Channel/event opt-in and suppression preferences for users or accountless guardian profiles."""

    __tablename__ = "notification_preferences"
    __table_args__ = (
        Index(
            "uq_npref_user_scope",
            "school_id",
            "recipient_user_id",
            "student_id",
            "event_type",
            "channel",
            unique=True,
            postgresql_where=text("recipient_user_id IS NOT NULL"),
            postgresql_nulls_not_distinct=True,
        ),
        Index(
            "uq_npref_guardian_scope",
            "school_id",
            "guardian_profile_id",
            "student_id",
            "event_type",
            "channel",
            unique=True,
            postgresql_where=text("guardian_profile_id IS NOT NULL"),
            postgresql_nulls_not_distinct=True,
        ),
        Index("idx_npref_school_user", "school_id", "recipient_user_id"),
        Index("idx_npref_school_guardian", "school_id", "guardian_profile_id"),
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
        CheckConstraint(
            "recipient_user_id IS NOT NULL OR guardian_profile_id IS NOT NULL",
            name="recipient_ref_present",
        ),
        CheckConstraint("channel IN ('EMAIL', 'SMS', 'IN_APP', 'PUSH')", name="channel_valid"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_npref_id, index=True)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    recipient_user_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    guardian_profile_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        ForeignKey("guardian_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    student_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        ForeignKey("student_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    suppressed_reason: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    suppressed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:
        return (
            f"<NotificationPreference id={self.id!r} school_id={self.school_id!r} "
            f"event_type={self.event_type!r} channel={self.channel!r} is_enabled={self.is_enabled!r}>"
        )


class NotificationPushDevice(Base, SchoolTenantAliasMixin):
    """Explicit opt-in for one browser installation in the push simulation."""

    __tablename__ = "notification_push_devices"
    __table_args__ = (Index("idx_push_device_school_user", "school_id", "user_id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    school_id: Mapped[str] = mapped_column(ForeignKey("schools.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token_digest: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)


class NotificationOutbox(Base, SchoolTenantAliasMixin):
    """Durable transactional outbox storing business events to be fanned out."""

    __tablename__ = "notification_outbox"
    __table_args__ = (
        UniqueConstraint("school_id", "id", name="uq_notification_outbox_school_id_id"),
        UniqueConstraint("school_id", "idempotency_key", name="uq_notification_outbox_school_idempotency"),
        Index("idx_nout_school_status_available", "school_id", "status", "available_at"),
        Index("idx_nout_school_aggregate", "school_id", "aggregate_type", "aggregate_id"),
        Index("idx_nout_school_lease", "school_id", "lease_expires_at",
              postgresql_where=text("status = 'PROCESSING'")),
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
        CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'PROCESSED', 'FAILED', 'CANCELLED', 'HELD')",
            name="status_valid",
        ),
        CheckConstraint(
            "(claim_token IS NULL AND lease_expires_at IS NULL) OR "
            "(claim_token IS NOT NULL AND lease_expires_at IS NOT NULL AND status = 'PROCESSING')",
            name="claim_lease_valid",
        ),
        CheckConstraint("attempt_count >= 0", name="attempt_count_nonneg"),
        CheckConstraint("max_attempts >= 1", name="max_attempts_positive"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_nout_id, index=True)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    aggregate_type: Mapped[str] = mapped_column(String(64), nullable=False)
    aggregate_id: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    payload_json: Mapped[Dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default=OutboxStatus.PENDING.value, nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    locked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    claim_token: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    lease_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    last_error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    notifications: Mapped[List["Notification"]] = relationship(
        "Notification",
        back_populates="outbox_event",
        overlaps="template",
    )

    def __repr__(self) -> str:
        return (
            f"<NotificationOutbox id={self.id!r} school_id={self.school_id!r} "
            f"event_type={self.event_type!r} status={self.status!r}>"
        )


class Notification(Base, SchoolTenantAliasMixin):
    """Logical per-recipient notification record and in-app notification history."""

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("school_id", "id", name="uq_notifications_school_id_id"),
        UniqueConstraint("school_id", "idempotency_key", name="uq_notifications_school_idempotency"),
        ForeignKeyConstraint(
            ["school_id", "outbox_id"],
            ["notification_outbox.school_id", "notification_outbox.id"],
            name="fk_notifications_school_outbox",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["school_id", "template_id"],
            ["notification_templates.school_id", "notification_templates.id"],
            name="fk_notifications_school_template",
            ondelete="RESTRICT",
        ),
        Index("idx_ntf_school_user_read_created", "school_id", "recipient_user_id", "read_at", "created_at"),
        Index("idx_ntf_school_guardian_created", "school_id", "guardian_profile_id", "created_at"),
        Index("idx_ntf_school_student_event_created", "school_id", "student_id", "event_type", "created_at"),
        Index("idx_ntf_school_status_created", "school_id", "status", "created_at"),
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
        CheckConstraint(
            "recipient_user_id IS NOT NULL OR guardian_profile_id IS NOT NULL OR student_id IS NOT NULL",
            name="recipient_link_present",
        ),
        CheckConstraint(
            "recipient_type IN ('GUARDIAN_PROFILE', 'USER', 'STUDENT_PROFILE')",
            name="recipient_type_valid",
        ),
        CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'ACCEPTED_BY_PROVIDER', 'DELIVERED', "
            "'FAILED', 'SUPPRESSED', 'CANCELLED', 'UNKNOWN_OUTCOME')",
            name="status_valid",
        ),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_ntf_id, index=True)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    outbox_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    template_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    recipient_type: Mapped[str] = mapped_column(String(32), nullable=False)
    recipient_user_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    guardian_profile_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        ForeignKey("guardian_profiles.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    student_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        ForeignKey("student_profiles.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    recipient_contact_snapshot: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    subject: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    body_text: Mapped[str] = mapped_column(Text, nullable=False)
    body_html: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[Dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        default=NotificationLifecycleStatus.PENDING.value,
        nullable=False,
    )
    suppression_reason: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    scheduled_for: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    finalized_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    outbox_event: Mapped[Optional["NotificationOutbox"]] = relationship(
        "NotificationOutbox",
        back_populates="notifications",
        overlaps="template",
    )
    template: Mapped[Optional["NotificationTemplate"]] = relationship(
        "NotificationTemplate",
        overlaps="outbox_event,notifications",
    )
    deliveries: Mapped[List["NotificationDelivery"]] = relationship(
        "NotificationDelivery",
        back_populates="notification",
        cascade="all, delete-orphan",
        order_by="NotificationDelivery.attempt_number.asc()",
        overlaps="sender_identity",
    )

    def __repr__(self) -> str:
        return (
            f"<Notification id={self.id!r} school_id={self.school_id!r} "
            f"event_type={self.event_type!r} status={self.status!r}>"
        )


class NotificationDelivery(Base, SchoolTenantAliasMixin):
    """Channel-specific delivery attempt tracking, provider IDs, and retry state."""

    __tablename__ = "notification_deliveries"
    __table_args__ = (
        ForeignKeyConstraint(
            ["school_id", "notification_id"],
            ["notifications.school_id", "notifications.id"],
            name="fk_notification_deliveries_school_notification",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["school_id", "sender_identity_id"],
            ["school_sender_identities.school_id", "school_sender_identities.id"],
            name="fk_notification_deliveries_school_sender",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("school_id", "id", name="uq_notification_deliveries_school_id_id"),
        UniqueConstraint("school_id", "idempotency_key", name="uq_notification_deliveries_school_idempotency"),
        UniqueConstraint(
            "school_id",
            "notification_id",
            "channel",
            "attempt_number",
            name="uq_notification_deliveries_attempt",
        ),
        Index(
            "uq_ndel_school_provider_msg",
            "school_id",
            "provider_name",
            "provider_message_id",
            unique=True,
            postgresql_where=text("provider_name IS NOT NULL AND provider_message_id IS NOT NULL"),
        ),
        Index("idx_ndel_school_status_retry", "school_id", "status", "next_retry_at"),
        Index("idx_ndel_school_notification_channel", "school_id", "notification_id", "channel"),
        Index("idx_ndel_school_submission", "school_id", "submission_started_at",
              postgresql_where=text("submission_started_at IS NOT NULL")),
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
        CheckConstraint("channel IN ('EMAIL', 'SMS', 'IN_APP', 'PUSH')", name="channel_valid"),
        CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'ACCEPTED_BY_PROVIDER', 'DELIVERED', "
            "'FAILED', 'SUPPRESSED', 'CANCELLED', 'UNKNOWN_OUTCOME')",
            name="status_valid",
        ),
        CheckConstraint("attempt_number >= 1", name="attempt_number_positive"),
        CheckConstraint("retry_count >= 0", name="retry_count_nonneg"),
        CheckConstraint(
            "provenance IN ('SIMULATED', 'REAL', 'LEGACY_UNKNOWN') "
            "AND (submission_started_at IS NULL OR provenance <> 'LEGACY_UNKNOWN')",
            name="provenance_valid",
        ),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_ndel_id, index=True)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    notification_id: Mapped[str] = mapped_column(String(50), nullable=False)
    sender_identity_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    destination_address: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    provider_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    provenance: Mapped[str] = mapped_column(String(20), server_default="LEGACY_UNKNOWN", nullable=False)
    submission_started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    provider_message_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)
    status: Mapped[str] = mapped_column(
        String(32),
        default=NotificationLifecycleStatus.PENDING.value,
        nullable=False,
    )
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    next_retry_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    dispatched_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    provider_accepted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    delivered_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    failed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    suppressed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    error_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    provider_response_json: Mapped[Dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)

    notification: Mapped["Notification"] = relationship(
        "Notification",
        back_populates="deliveries",
        overlaps="sender_identity",
    )
    sender_identity: Mapped[Optional["SchoolSenderIdentity"]] = relationship(
        "SchoolSenderIdentity",
        overlaps="notification,deliveries",
    )

    def __repr__(self) -> str:
        return (
            f"<NotificationDelivery id={self.id!r} school_id={self.school_id!r} "
            f"channel={self.channel!r} attempt={self.attempt_number!r} status={self.status!r}>"
        )


NOTIFICATION_MODELS = (
    SchoolNotificationSetting,
    SchoolSenderIdentity,
    NotificationTemplate,
    NotificationPreference,
    NotificationOutbox,
    Notification,
    NotificationDelivery,
)


@event.listens_for(Session, "before_flush")
def _validate_notification_tenant_guard(
    session: Session, _flush_context: Any, _instances: Any
) -> None:
    """Enforce strict tenant presence and school_id immutability on notification models.

    Never falls back to 'sch-main'. Rejects missing/empty school_id, cross-tenant
    writes when an active tenant context is bound, and school_id mutations.
    """
    from app.core.tenant_context import current_tenant_ctx, resolve_active_school_id

    active_school_id = resolve_active_school_id() or session.info.get("tenant_school_id")
    has_active_tenant_ctx = current_tenant_ctx.get() is not None or bool(active_school_id)

    for obj in session.new:
        if not isinstance(obj, NOTIFICATION_MODELS):
            continue
        raw_sid = getattr(obj, "school_id", None)
        sid = raw_sid.strip() if isinstance(raw_sid, str) else raw_sid
        if not sid:
            if active_school_id and str(active_school_id).strip():
                obj.school_id = str(active_school_id).strip()
            else:
                raise ValueError(
                    f"Missing or invalid tenant context for {obj.__class__.__name__}: "
                    "non-empty school_id is required."
                )
        else:
            obj.school_id = sid
            if has_active_tenant_ctx and active_school_id and sid != active_school_id:
                raise ValueError(
                    f"Cross-tenant write rejected for {obj.__class__.__name__}: "
                    f"record school_id '{sid}' does not match active tenant '{active_school_id}'."
                )

    for obj in session.dirty:
        if not isinstance(obj, NOTIFICATION_MODELS):
            continue
        hist = inspect(obj).attrs.school_id.history
        if hist.has_changes():
            raise ValueError(
                f"Unauthorized tenant change rejected for {obj.__class__.__name__}: "
                "school_id is immutable."
            )
