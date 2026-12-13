from datetime import datetime, timezone
from decimal import Decimal
import enum
from typing import List, Optional
import uuid
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, generate_id
from app.models.tenant import TenantSchoolAliasMixin


class StudentEnrollmentType(str, enum.Enum):
    NEW_ADMISSION = "NEW_ADMISSION"
    EXISTING = "EXISTING"
    TRANSFER_IN = "TRANSFER_IN"
    RTE = "RTE"


class FeeStructure(Base, TenantSchoolAliasMixin):
    __tablename__ = "fee_structures"

    id: Mapped[str] = mapped_column(
        String(50),
        primary_key=True,
        default=lambda: generate_id("fs"),
        index=True,
    )
    tenant_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    academic_year_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("academic_years.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    class_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("classes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stream_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("streams.id", ondelete="SET NULL"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    enrollment_type: Mapped[str] = mapped_column(
        String(32),
        default="EXISTING",
        nullable=False,
    )
    version_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    items: Mapped[List["FeeStructureItem"]] = relationship(
        "FeeStructureItem",
        back_populates="fee_structure",
        cascade="all, delete-orphan",
        order_by="FeeStructureItem.created_at",
    )
    assignments: Mapped[List["StudentFeeAssignment"]] = relationship(
        "StudentFeeAssignment",
        back_populates="fee_structure",
        cascade="all, delete-orphan",
    )


class FeeStructureItem(Base, TenantSchoolAliasMixin):
    __tablename__ = "fee_structure_items"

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
    fee_structure_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("fee_structures.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    fee_head_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("fee_heads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    is_mandatory: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    fee_structure: Mapped["FeeStructure"] = relationship(
        "FeeStructure",
        back_populates="items",
    )
    fee_head: Mapped["FeeHead"] = relationship("FeeHead")


class StudentFeeAssignment(Base, TenantSchoolAliasMixin):
    __tablename__ = "student_fee_assignments"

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
        String(50),
        ForeignKey("student_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    academic_year_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("academic_years.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    fee_structure_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("fee_structures.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    custom_adjustment_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    fee_structure: Mapped["FeeStructure"] = relationship(
        "FeeStructure",
        back_populates="assignments",
    )
