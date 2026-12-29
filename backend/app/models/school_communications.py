"""Exam schedules, result publications and payment reversals behind school emails (024)."""

from datetime import date, datetime
from decimal import Decimal
import enum
from typing import List, Optional

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, generate_id
from app.models.tenant import SchoolTenantAliasMixin


class ExamScheduleStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    CANCELLED = "CANCELLED"


class ResultPublicationStatus(str, enum.Enum):
    PUBLISHED = "PUBLISHED"
    WITHDRAWN = "WITHDRAWN"


class ReversalKind(str, enum.Enum):
    REFUND = "REFUND"  # money returned to the payer
    REVERSAL = "REVERSAL"  # entry was wrong, or the payment never settled


def _school_id() -> Mapped[str]:
    return mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)


def _user_id() -> Mapped[Optional[str]]:
    return mapped_column(String(50), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class ExamSchedule(Base, SchoolTenantAliasMixin):
    """One examination timetable for a class, or for one section of it."""

    __tablename__ = "exam_schedules"
    __table_args__ = (
        UniqueConstraint("school_id", "id", name="uq_exam_schedules_school_id_id"),
        ForeignKeyConstraint(
            ["school_id", "academic_year_id"], ["academic_years.school_id", "academic_years.id"],
            name="fk_exam_schedules_school_year", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["school_id", "class_id"], ["classes.school_id", "classes.id"],
            name="fk_exam_schedules_school_class", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["school_id", "section_id"], ["sections.school_id", "sections.id"],
            name="fk_exam_schedules_school_section", ondelete="CASCADE",
        ),
        Index("idx_exam_schedules_school_year_class", "school_id", "academic_year_id", "class_id"),
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
        CheckConstraint("status IN ('DRAFT', 'PUBLISHED', 'CANCELLED')", name="status_valid"),
        CheckConstraint("revision >= 0", name="revision_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=lambda: generate_id("exs"))
    school_id: Mapped[str] = _school_id()
    academic_year_id: Mapped[str] = mapped_column(String(50), nullable=False)
    class_id: Mapped[str] = mapped_column(String(50), nullable=False)
    section_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    instructions: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default=ExamScheduleStatus.DRAFT.value, nullable=False)
    # Raised on every publish, published change and cancellation. Emails carry the revision they describe.
    revision: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[Optional[str]] = _user_id()

    papers: Mapped[List["ExamSchedulePaper"]] = relationship(
        "ExamSchedulePaper", cascade="all, delete-orphan", lazy="selectin",
        order_by=lambda: (ExamSchedulePaper.exam_date, ExamSchedulePaper.start_time),
    )


class ExamSchedulePaper(Base, SchoolTenantAliasMixin):
    __tablename__ = "exam_schedule_papers"
    __table_args__ = (
        ForeignKeyConstraint(
            ["school_id", "schedule_id"], ["exam_schedules.school_id", "exam_schedules.id"],
            name="fk_exam_schedule_papers_school_schedule", ondelete="CASCADE",
        ),
        Index("idx_exam_schedule_papers_schedule", "school_id", "schedule_id", "exam_date"),
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
        CheckConstraint("end_time > start_time", name="time_order_valid"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=lambda: generate_id("exp"))
    school_id: Mapped[str] = _school_id()
    schedule_id: Mapped[str] = mapped_column(String(50), nullable=False)
    # Shared subjects have no school, so this follows homework and marks: checked in code, no foreign key.
    subject_id: Mapped[str] = mapped_column(String(64), nullable=False)
    exam_date: Mapped[date] = mapped_column(Date, nullable=False)
    start_time: Mapped[str] = mapped_column(String(5), nullable=False)
    end_time: Mapped[str] = mapped_column(String(5), nullable=False)
    room: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)


class ResultPublication(Base, SchoolTenantAliasMixin):
    """The school's decision to announce one section's results for one term."""

    __tablename__ = "result_publications"
    __table_args__ = (
        UniqueConstraint(
            "school_id", "academic_year_id", "section_id", "term_name", name="uq_result_publications_scope",
        ),
        ForeignKeyConstraint(
            ["school_id", "academic_year_id"], ["academic_years.school_id", "academic_years.id"],
            name="fk_result_publications_school_year", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["school_id", "section_id"], ["sections.school_id", "sections.id"],
            name="fk_result_publications_school_section", ondelete="CASCADE",
        ),
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
        CheckConstraint("status IN ('PUBLISHED', 'WITHDRAWN')", name="status_valid"),
        CheckConstraint("revision >= 1", name="revision_positive"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=lambda: generate_id("rpub"))
    school_id: Mapped[str] = _school_id()
    academic_year_id: Mapped[str] = mapped_column(String(50), nullable=False)
    section_id: Mapped[str] = mapped_column(String(50), nullable=False)
    term_name: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default=ResultPublicationStatus.PUBLISHED.value, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    published_by_user_id: Mapped[Optional[str]] = _user_id()


class FeePaymentReversal(Base, SchoolTenantAliasMixin):
    """The full refund or reversal of one fee payment. The payment row itself never changes."""

    __tablename__ = "fee_payment_reversals"
    __table_args__ = (
        UniqueConstraint("school_id", "payment_id", name="uq_fee_payment_reversals_payment"),
        ForeignKeyConstraint(
            ["school_id", "payment_id"], ["fee_payments.tenant_id", "fee_payments.id"],
            name="fk_fee_payment_reversals_school_payment", ondelete="CASCADE",
        ),
        CheckConstraint("btrim(school_id) <> ''", name="school_id_nonempty"),
        CheckConstraint("kind IN ('REFUND', 'REVERSAL')", name="kind_valid"),
        CheckConstraint("amount > 0", name="amount_positive"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=lambda: generate_id("fprv"))
    school_id: Mapped[str] = _school_id()
    payment_id: Mapped[str] = mapped_column(String(50), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    reference: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    reversed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reversed_by_user_id: Mapped[Optional[str]] = _user_id()
