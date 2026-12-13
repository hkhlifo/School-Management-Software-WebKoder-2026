import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Dict, List, Optional
from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    JSON,
    Numeric,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.tenant import TenantSchoolAliasMixin


class CashierSession(Base, TenantSchoolAliasMixin):
    __tablename__ = "cashier_sessions"
    __table_args__ = (
        Index("idx_cashier_sessions_tenant_status", "tenant_id", "status", "opened_at"),
        Index(
            "uq_cashier_open_session",
            "tenant_id",
            "cashier_user_id",
            unique=True,
            postgresql_where=text("status = 'OPEN'"),
        ),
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
        index=True,
    )
    cashier_user_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True,
    )
    cashier_name: Mapped[str] = mapped_column(String(150), nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="OPEN", nullable=False)  # OPEN, CLOSED
    
    opening_float: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    total_cash_collected: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    expected_cash: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    closing_cash: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    cash_difference: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)

    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # Dual signoff
    cashier_signature: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    cashier_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    supervisor_user_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
    )
    supervisor_name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    supervisor_signature: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    supervisor_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    closing_denominations: Mapped[Optional[Dict[str, int]]] = mapped_column(JSON, nullable=True)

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

    transactions: Mapped[List["PosCashTransaction"]] = relationship(
        "PosCashTransaction",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="PosCashTransaction.created_at.desc()",
    )


class PosCashTransaction(Base, TenantSchoolAliasMixin):
    __tablename__ = "pos_cash_transactions"
    __table_args__ = (
        Index("idx_pos_tx_tenant_session_student", "tenant_id", "session_id", "student_id"),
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
        index=True,
    )
    session_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("cashier_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    payment_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("fee_payments.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    student_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("student_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ledger_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("student_fee_ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    receipt_number: Mapped[str] = mapped_column(String(50), nullable=False, index=True)

    amount_due: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    amount_tendered: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    change_returned: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    denominations: Mapped[Dict[str, int]] = mapped_column(JSON, nullable=False)  # {"500": 2, "200": 1, ...}

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    session: Mapped["CashierSession"] = relationship("CashierSession", back_populates="transactions")
