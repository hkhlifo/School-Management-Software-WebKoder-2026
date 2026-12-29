import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import List, Optional
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    FetchedValue,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.tenant import TenantSchoolAliasMixin


class StudentFeeLedger(Base, TenantSchoolAliasMixin):
    __tablename__ = "student_fee_ledgers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "student_id", "academic_year_id", name="uq_student_year_ledger"),
        Index("idx_fee_ledgers_tenant_student_status", "tenant_id", "student_id", "status"),
        Index("idx_fee_ledgers_tenant_status_due", "tenant_id", "status", "due_date"),
    )

    id: Mapped[str] = mapped_column(
        String(50),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
        index=True,
    )
    tenant_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
    )
    student_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("student_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    academic_year_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("academic_years.id"),
        nullable=False,
        index=True,
    )
    fee_structure_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("fee_structures.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    paid_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    balance_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        server_default=FetchedValue(),
        server_onupdate=FetchedValue(),
    )
    status: Mapped[str] = mapped_column(String(30), default="UNPAID", nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    # False while due_date is the placeholder that auto-sync writes. Reminder emails need True.
    due_date_confirmed: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    last_payment_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    payments: Mapped[List["FeePayment"]] = relationship(
        "FeePayment",
        back_populates="ledger",
        cascade="all, delete-orphan",
        order_by="FeePayment.paid_at.desc()",
    )
    reminders: Mapped[List["FeeReminderLog"]] = relationship(
        "FeeReminderLog",
        back_populates="ledger",
        cascade="all, delete-orphan",
        order_by="FeeReminderLog.sent_at.desc()",
    )


class FeePayment(Base, TenantSchoolAliasMixin):
    __tablename__ = "fee_payments"
    __table_args__ = (
        Index(
            "uq_fee_payments_tx_ref_ledger",
            "transaction_ref",
            "ledger_id",
            unique=True,
            postgresql_where=text("transaction_ref IS NOT NULL"),
        ),
    )
    __table_args__ = (
        UniqueConstraint("tenant_id", "receipt_number", name="uq_fee_payments_tenant_receipt"),
        UniqueConstraint("tenant_id", "id", name="uq_fee_payments_tenant_id_id"),
        Index("idx_fee_payments_tenant_student_paid_at", "tenant_id", "student_id", "paid_at"),
    )

    id: Mapped[str] = mapped_column(
        String(50),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
        index=True,
    )
    tenant_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
    )
    ledger_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("student_fee_ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("student_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    receipt_number: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    payment_mode: Mapped[str] = mapped_column(String(30), default="CASH", nullable=False)
    transaction_ref: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    paid_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    collected_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    ledger: Mapped["StudentFeeLedger"] = relationship("StudentFeeLedger", back_populates="payments")


class FeeReminderLog(Base, TenantSchoolAliasMixin):
    __tablename__ = "fee_reminder_logs"

    id: Mapped[str] = mapped_column(
        String(50),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
        index=True,
    )
    tenant_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
    )
    ledger_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("student_fee_ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("student_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    recipient_phone: Mapped[str] = mapped_column(String(20), nullable=False)
    recipient_name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    notified_balance: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    channel: Mapped[str] = mapped_column(String(20), default="SMS", nullable=False)
    message_body: Mapped[str] = mapped_column(Text, nullable=False)
    delivery_status: Mapped[str] = mapped_column(String(30), default="SENT", nullable=False)
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    ledger: Mapped["StudentFeeLedger"] = relationship("StudentFeeLedger", back_populates="reminders")
