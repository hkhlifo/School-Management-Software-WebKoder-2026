import enum
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PgUUID
from sqlalchemy.orm import Mapped, declared_attr, mapped_column, relationship, synonym

from app.db.base import Base


class SchoolTenantAliasMixin:
    """Exposes SQLAlchemy synonym `tenant_id` mapped to the operational `school_id` column."""

    @declared_attr
    def tenant_id(cls) -> Mapped[Any]:
        return synonym("school_id")


class TenantSchoolAliasMixin:
    """Exposes SQLAlchemy synonym `school_id` mapped to the existing `tenant_id` column."""

    @declared_attr
    def school_id(cls) -> Mapped[Any]:
        return synonym("tenant_id")


class TenantStatus(str, enum.Enum):
    ONBOARDING = "ONBOARDING"
    ACTIVE = "ACTIVE"
    GRACE_PERIOD = "GRACE_PERIOD"
    SUSPENDED = "SUSPENDED"
    ARCHIVED = "ARCHIVED"


class TenantSequenceType(str, enum.Enum):
    ADMISSION = "ADMISSION"
    EMPLOYEE = "EMPLOYEE"
    RECEIPT = "RECEIPT"
    CERTIFICATE = "CERTIFICATE"


class TenantScopedMixin:
    """Reusable mixin adding a non-nullable tenant_id FK to tenants.id.

    Note: User (`users`) and AuditLog (`audit_logs`) MUST use nullable=True
    (via NullableTenantScopedMixin) so platform `super_admin` accounts and
    platform-level audit events can exist with `tenant_id = NULL`.
    """

    tenant_id: Mapped[UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )


class NullableTenantScopedMixin:
    """Variant of TenantScopedMixin for User and AuditLog where platform-level rows have tenant_id=NULL."""

    tenant_id: Mapped[Optional[UUID]] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        index=True,
        nullable=True,
    )


class SubscriptionPlan(Base):
    """SaaS subscription tier defining tenant capacity limits, pricing, and feature flags."""

    __tablename__ = "subscription_plans"

    id: Mapped[UUID] = mapped_column(
        PgUUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    max_students: Mapped[int] = mapped_column(Integer, default=500, nullable=False)
    max_staff: Mapped[int] = mapped_column(Integer, default=50, nullable=False)
    annual_price_inr: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False,
    )
    features_json: Mapped[Dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    tenants: Mapped[List["Tenant"]] = relationship("Tenant", back_populates="plan")


class Tenant(Base):
    """Centralized multi-tenant school record with branding, compliance, billing status, and usage counters."""

    __tablename__ = "tenants"

    id: Mapped[UUID] = mapped_column(
        PgUUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        index=True,
    )
    school_code: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    slug: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    school_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="RESTRICT"),
        unique=True,
        nullable=True,
        index=True,
    )

    affiliation_board: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    affiliation_number: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    udise_code: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    logo_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    primary_color_hex: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)

    address_line: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    city: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    state: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    pincode: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    contact_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    contact_phone: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)

    plan_id: Mapped[Optional[UUID]] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("subscription_plans.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(
        String(24),
        default=TenantStatus.ONBOARDING.value,
        nullable=False,
        index=True,
    )
    subscription_starts_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    subscription_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    grace_period_days: Mapped[int] = mapped_column(Integer, default=7, nullable=False)
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    suspension_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    school_pan: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    school_gstin: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    section_80c_registration_no: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    admission_seq_prefix: Mapped[str] = mapped_column(String(20), default="ADM", nullable=False)
    receipt_seq_prefix: Mapped[str] = mapped_column(String(20), default="RCP", nullable=False)
    current_student_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_staff_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    plan: Mapped[Optional["SubscriptionPlan"]] = relationship("SubscriptionPlan", back_populates="tenants")
    invoices: Mapped[List["TenantBillingInvoice"]] = relationship(
        "TenantBillingInvoice",
        back_populates="tenant",
        cascade="all, delete-orphan",
    )
    sequences: Mapped[List["TenantSequence"]] = relationship(
        "TenantSequence",
        back_populates="tenant",
        cascade="all, delete-orphan",
    )


class TenantBillingInvoice(Base):
    """Subscription invoice and payment ledger entry for a tenant school."""

    __tablename__ = "tenant_billing_invoices"

    id: Mapped[UUID] = mapped_column(
        PgUUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        index=True,
    )
    tenant_id: Mapped[UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    invoice_number: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    plan_id: Mapped[Optional[UUID]] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("subscription_plans.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    billing_period_start: Mapped[date] = mapped_column(Date, nullable=False)
    billing_period_end: Mapped[date] = mapped_column(Date, nullable=False)
    base_amount_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    gst_amount_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    total_amount_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    payment_status: Mapped[str] = mapped_column(String(24), default="PENDING", nullable=False, index=True)
    payment_mode: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    transaction_reference: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    recorded_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    paid_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="invoices")
    plan: Mapped[Optional["SubscriptionPlan"]] = relationship("SubscriptionPlan")


class TenantSequence(Base):
    """Atomic per-tenant, per-academic-year counter for admission, employee, and receipt numbers."""

    __tablename__ = "tenant_sequences"

    id = None  # Override Base.id; composite PK below uniquely identifies each counter row.

    tenant_id: Mapped[UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        primary_key=True,
    )
    sequence_type: Mapped[str] = mapped_column(String(32), primary_key=True)
    academic_year_label: Mapped[str] = mapped_column(String(32), primary_key=True, default="GLOBAL")
    current_value: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)

    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="sequences")
