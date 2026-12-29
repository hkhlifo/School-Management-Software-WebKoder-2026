from datetime import date, datetime
import enum
from typing import TYPE_CHECKING, List, Optional
import uuid
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.tenant import SchoolTenantAliasMixin

if TYPE_CHECKING:
    from app.models.school import School
    from app.models.user import User


class AcademicLifecycleStatus(str, enum.Enum):
    PLANNED = "PLANNED"
    ACTIVE = "ACTIVE"
    CLOSED = "CLOSED"
    ARCHIVED = "ARCHIVED"


class GradeScaleVersionStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    RETIRED = "RETIRED"


def generate_year_id() -> str:
    return f"ay-{uuid.uuid4().hex[:12]}"


def generate_term_id() -> str:
    return f"trm-{uuid.uuid4().hex[:12]}"


def generate_class_id() -> str:
    return f"cls-{uuid.uuid4().hex[:10]}"


def generate_offering_id() -> str:
    return f"off-{uuid.uuid4().hex[:10]}"


def generate_stream_id() -> str:
    return f"st-{uuid.uuid4().hex[:10]}"


def generate_section_id() -> str:
    return f"sec-{uuid.uuid4().hex[:10]}"


def generate_grade_scale_id() -> str:
    return f"gs-{uuid.uuid4().hex[:10]}"


def generate_gsv_id() -> str:
    return f"gsv-{uuid.uuid4().hex[:10]}"


def generate_gsr_id() -> str:
    return f"gsr-{uuid.uuid4().hex[:10]}"


def generate_class_type_id() -> str:
    return f"ct-{uuid.uuid4().hex[:10]}"


class AcademicYear(Base, SchoolTenantAliasMixin):
    __tablename__ = "academic_years"
    __table_args__ = (
        UniqueConstraint("school_id", "code", name="uq_academic_years_school_code"),
        UniqueConstraint("school_id", "name", name="uq_academic_years_school_name"),
        UniqueConstraint("school_id", "id", name="uq_academic_years_school_id_id"),
        CheckConstraint("start_date < end_date", name="ck_academic_year_dates"),
        Index(
            "uq_one_active_academic_year_per_school",
            "school_id",
            unique=True,
            postgresql_where="status = 'ACTIVE'",
        ),
        Index("ix_academic_years_school_start", "school_id", "start_date"),
        Index("ix_academic_years_school_status", "school_id", "status"),
    )

    id: Mapped[str] = mapped_column(
        String(50),
        primary_key=True,
        default=generate_year_id,
        index=True,
    )
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[AcademicLifecycleStatus] = mapped_column(
        Enum(
            AcademicLifecycleStatus,
            name="academic_lifecycle_status_enum",
            native_enum=True,
            values_callable=lambda x: [e.value for e in x],
        ),
        nullable=False,
        default=AcademicLifecycleStatus.PLANNED,
    )
    description: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

    # Lifecycle audit fields
    activated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    activated_by: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    close_reason: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    updated_by: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    # Legacy compatibility properties
    @property
    def is_current(self) -> bool:
        return self.status == AcademicLifecycleStatus.ACTIVE

    @property
    def is_active(self) -> bool:
        return self.status in (AcademicLifecycleStatus.ACTIVE, AcademicLifecycleStatus.PLANNED)

    # Relationships
    school: Mapped["School"] = relationship("School")
    terms: Mapped[List["AcademicTerm"]] = relationship(
        "AcademicTerm",
        back_populates="academic_year",
        cascade="all, delete-orphan",
        order_by="AcademicTerm.start_date",
        lazy="selectin",
    )


class AcademicTerm(Base, SchoolTenantAliasMixin):
    __tablename__ = "academic_terms"
    __table_args__ = (
        UniqueConstraint("academic_year_id", "code", name="uq_term_code_per_year"),
        CheckConstraint("start_date <= end_date", name="ck_academic_term_dates"),
        CheckConstraint("periods_per_day >= 1 AND periods_per_day <= 20", name="ck_academic_term_periods"),
        Index(
            "uq_one_active_term_per_year",
            "academic_year_id",
            unique=True,
            postgresql_where="status = 'ACTIVE'",
        ),
        Index("ix_academic_terms_school_year", "school_id", "academic_year_id"),
    )

    id: Mapped[str] = mapped_column(
        String(50),
        primary_key=True,
        default=generate_term_id,
        index=True,
    )
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    academic_year_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("academic_years.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[AcademicLifecycleStatus] = mapped_column(
        Enum(
            AcademicLifecycleStatus,
            name="academic_lifecycle_status_enum",
            native_enum=True,
            values_callable=lambda x: [e.value for e in x],
        ),
        nullable=False,
        default=AcademicLifecycleStatus.PLANNED,
    )
    working_days: Mapped[list] = mapped_column(JSON, nullable=False)
    periods_per_day: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    description: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

    activated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    updated_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    # Relationships
    academic_year: Mapped["AcademicYear"] = relationship("AcademicYear", back_populates="terms")


class ClassType(Base):
    __tablename__ = "class_types"

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_class_type_id)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    code: Mapped[str] = mapped_column(String(16), nullable=False, unique=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class Class(Base, SchoolTenantAliasMixin):
    __tablename__ = "classes"
    __table_args__ = (
        Index("uq_classes_school_lower_name", "school_id", "name", unique=True),
        UniqueConstraint("school_id", "id", name="uq_classes_school_id_id"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_class_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        default="sch-main",
        index=True,
    )
    class_type_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("class_types.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    has_streams: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    academic_year_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("academic_years.id", ondelete="SET NULL"),
        nullable=True,
    )
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    class_type: Mapped[Optional["ClassType"]] = relationship("ClassType", lazy="selectin")
    offerings: Mapped[List["AcademicClassOffering"]] = relationship(
        "AcademicClassOffering",
        back_populates="class_entity",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    sections: Mapped[List["Section"]] = relationship(
        "Section",
        back_populates="class_entity",
        cascade="all, delete-orphan",
        order_by="Section.name",
        lazy="selectin",
    )


class AcademicClassOffering(Base, SchoolTenantAliasMixin):
    __tablename__ = "academic_class_offerings"
    __table_args__ = (
        UniqueConstraint("school_id", "class_id", "academic_year_id", name="uq_offering_school_class_year"),
        Index("ix_offerings_school_year", "school_id", "academic_year_id"),
        Index("ix_offerings_class", "class_id"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_offering_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    class_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("classes.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    academic_year_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("academic_years.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    class_entity: Mapped["Class"] = relationship("Class", back_populates="offerings")
    academic_year: Mapped["AcademicYear"] = relationship("AcademicYear", lazy="selectin")
    sections: Mapped[List["Section"]] = relationship(
        "Section",
        back_populates="class_offering",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class Stream(Base, SchoolTenantAliasMixin):
    __tablename__ = "streams"
    __table_args__ = (
        Index("uq_streams_school_code", "school_id", "code", unique=True),
        Index("uq_streams_school_name", "school_id", "name", unique=True),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_stream_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    code: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class Section(Base, SchoolTenantAliasMixin):
    __tablename__ = "sections"
    __table_args__ = (
        CheckConstraint("capacity > 0", name="ck_sections_capacity"),
        UniqueConstraint("school_id", "id", name="uq_sections_school_id_id"),
        Index("idx_sections_tenant_year_class", "school_id", "academic_year_id", "class_id"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_section_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        default="sch-main",
        index=True,
    )
    class_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("classes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    class_offering_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("academic_class_offerings.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    stream_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("streams.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, default=40, nullable=False)
    room_number: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    academic_year_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("academic_years.id", ondelete="SET NULL"),
        nullable=True,
    )
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    class_entity: Mapped["Class"] = relationship("Class", back_populates="sections")
    class_offering: Mapped[Optional["AcademicClassOffering"]] = relationship("AcademicClassOffering", back_populates="sections")
    stream: Mapped[Optional["Stream"]] = relationship("Stream", lazy="selectin")


class GradeScale(Base, SchoolTenantAliasMixin):
    __tablename__ = "grade_scales"
    __table_args__ = (
        Index("uq_grade_scales_school_name", "school_id", "name", unique=True),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_grade_scale_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        default="sch-main",
        index=True,
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    class_type_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("class_types.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    class_type: Mapped[Optional["ClassType"]] = relationship("ClassType", lazy="selectin")
    versions: Mapped[List["GradeScaleVersion"]] = relationship(
        "GradeScaleVersion",
        back_populates="grade_scale",
        cascade="all, delete-orphan",
        order_by="GradeScaleVersion.version_number.desc()",
        lazy="selectin",
    )


class GradeScaleVersion(Base, SchoolTenantAliasMixin):
    __tablename__ = "grade_scale_versions"
    __table_args__ = (
        UniqueConstraint("grade_scale_id", "version_number", name="uq_gsv_scale_version"),
        Index("ix_gsv_scale_status", "grade_scale_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_gsv_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        default="sch-main",
        index=True,
    )
    grade_scale_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("grade_scales.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="DRAFT", nullable=False)
    effective_from: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    effective_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    change_reason: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    grade_scale: Mapped["GradeScale"] = relationship("GradeScale", back_populates="versions")
    rules: Mapped[List["GradeScaleRule"]] = relationship(
        "GradeScaleRule",
        back_populates="version",
        cascade="all, delete-orphan",
        order_by="GradeScaleRule.sort_order",
        lazy="selectin",
    )


class GradeScaleRule(Base, SchoolTenantAliasMixin):
    __tablename__ = "grade_scale_rules"
    __table_args__ = (
        CheckConstraint("mark_from <= mark_to AND mark_from >= 0 AND mark_to <= 100", name="ck_gsr_mark_bounds"),
        CheckConstraint("grade_point >= 0", name="ck_gsr_grade_point"),
        Index("ix_gsr_version_sort", "grade_scale_version_id", "sort_order"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_gsr_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        default="sch-main",
        index=True,
    )
    grade_scale_version_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("grade_scale_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    grade_label: Mapped[str] = mapped_column(String(16), nullable=False)
    mark_from: Mapped[float] = mapped_column(Numeric(6, 2), nullable=False)
    mark_to: Mapped[float] = mapped_column(Numeric(6, 2), nullable=False)
    grade_point: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False)
    remark: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    version: Mapped["GradeScaleVersion"] = relationship("GradeScaleVersion", back_populates="rules")


def generate_subject_id() -> str:
    return f"sub-{uuid.uuid4().hex[:10]}"


def generate_class_subject_id() -> str:
    return f"cs-{uuid.uuid4().hex[:12]}"


class Subject(Base, SchoolTenantAliasMixin):
    __tablename__ = "subjects"
    __table_args__ = (
        Index("ix_subjects_school_active", "school_id", "is_active"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=generate_subject_id)
    school_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    class_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    slug: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    department: Mapped[str] = mapped_column(String(64), default="General", nullable=False)
    is_core: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class ClassSubject(Base, SchoolTenantAliasMixin):
    __tablename__ = "class_subjects"
    __table_args__ = (
        UniqueConstraint("school_id", "class_id", "subject_id", name="uq_class_subject"),
        Index("idx_cs_class", "class_id"),
        Index("idx_cs_subject", "subject_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_class_subject_id)
    school_id: Mapped[str] = mapped_column(String(50), nullable=False)
    class_id: Mapped[str] = mapped_column(String(50), ForeignKey("classes.id", ondelete="CASCADE"), nullable=False)
    subject_id: Mapped[str] = mapped_column(String(50), nullable=False)
    is_core: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    weekly_periods: Mapped[int] = mapped_column(Integer, default=4, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

