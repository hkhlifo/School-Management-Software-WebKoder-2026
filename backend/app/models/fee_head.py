import enum
import uuid
from decimal import Decimal
from typing import List, Optional
from sqlalchemy import Boolean, ForeignKey, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ENUM as PgEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, generate_id
from app.models.tenant import TenantSchoolAliasMixin


class FeeFrequencyType(str, enum.Enum):
    ONE_TIME = "ONE_TIME"
    RECURRING = "RECURRING"
    OPTIONAL = "OPTIONAL"


class FeeCategory(Base, TenantSchoolAliasMixin):
    __tablename__ = "fee_categories"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_fee_categories_tenant_code"),
        UniqueConstraint("tenant_id", "name", name="uq_fee_categories_tenant_name"),
    )

    id: Mapped[str] = mapped_column(
        String(50),
        primary_key=True,
        default=lambda: generate_id("fc"),
        index=True,
    )
    tenant_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    fee_heads: Mapped[List["FeeHead"]] = relationship(
        "FeeHead",
        back_populates="category",
        cascade="all, delete-orphan",
        order_by="FeeHead.name",
    )


class FeeHead(Base, TenantSchoolAliasMixin):
    __tablename__ = "fee_heads"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_fee_heads_tenant_code"),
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
    category_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("fee_categories.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    frequency_type: Mapped[FeeFrequencyType] = mapped_column(
        PgEnum(FeeFrequencyType, name="fee_frequency_type", create_type=False),
        default=FeeFrequencyType.RECURRING,
        nullable=False,
    )
    is_refundable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_taxable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    hsn_sac_code: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    gst_rate_pct: Mapped[Decimal] = mapped_column(
        Numeric(5, 2),
        default=Decimal("0.00"),
        nullable=False,
    )
    ledger_account_code: Mapped[str] = mapped_column(String(50), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    category: Mapped["FeeCategory"] = relationship(
        "FeeCategory",
        back_populates="fee_heads",
    )
