from datetime import date, datetime
import enum
from typing import TYPE_CHECKING, List, Optional
import uuid
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.tenant import SchoolTenantAliasMixin

if TYPE_CHECKING:
    from app.models.academic import AcademicYear, Class, Section, Stream
    from app.models.school import School
    from app.models.user import User


class StudentLifecycleStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    TRANSFERRED = "TRANSFERRED"
    WITHDRAWN = "WITHDRAWN"
    PASSED_OUT = "PASSED_OUT"
    ALUMNI = "ALUMNI"


class EnrollmentStatus(str, enum.Enum):
    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    PROMOTED = "PROMOTED"
    RETAINED = "RETAINED"
    PASSED_OUT = "PASSED_OUT"
    TRANSFERRED = "TRANSFERRED"
    WITHDRAWN = "WITHDRAWN"
    CANCELLED = "CANCELLED"


class GuardianVerificationStatus(str, enum.Enum):
    PENDING = "PENDING"
    OTP_VERIFIED = "OTP_VERIFIED"
    ADMIN_APPROVED = "ADMIN_APPROVED"
    REJECTED = "REJECTED"
    REVOKED = "REVOKED"


class PromotionRunStatus(str, enum.Enum):
    PREVIEW = "PREVIEW"
    READY = "READY"
    RUNNING = "RUNNING"
    PARTIAL = "PARTIAL"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class PromotionOutcome(str, enum.Enum):
    PROMOTE = "PROMOTE"
    RETAIN = "RETAIN"
    PASSED_OUT = "PASSED_OUT"
    BLOCKED = "BLOCKED"


class PromotionItemStatus(str, enum.Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class OverrideDecision(str, enum.Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CONSUMED = "CONSUMED"


def generate_student_profile_id() -> str:
    return f"sp-{uuid.uuid4().hex[:12]}"


def generate_enrollment_id() -> str:
    return f"enr-{uuid.uuid4().hex[:12]}"


def generate_placement_history_id() -> str:
    return f"plh-{uuid.uuid4().hex[:12]}"


def generate_guardian_profile_id() -> str:
    return f"gp-{uuid.uuid4().hex[:12]}"


def generate_guardian_rel_id() -> str:
    return f"gr-{uuid.uuid4().hex[:12]}"


def generate_guardian_perm_id() -> str:
    return f"gpm-{uuid.uuid4().hex[:12]}"


def generate_student_guardian_id() -> str:
    return f"sg-{uuid.uuid4().hex[:12]}"


def generate_anf_id() -> str:
    return f"anf-{uuid.uuid4().hex[:12]}"


def generate_anc_id() -> str:
    return f"anc-{uuid.uuid4().hex[:12]}"


def generate_aer_id() -> str:
    return f"aer-{uuid.uuid4().hex[:12]}"


def generate_aor_id() -> str:
    return f"aor-{uuid.uuid4().hex[:12]}"


def generate_spr_id() -> str:
    return f"spr-{uuid.uuid4().hex[:12]}"


def generate_prun_id() -> str:
    return f"prun-{uuid.uuid4().hex[:12]}"


def generate_pitem_id() -> str:
    return f"pri-{uuid.uuid4().hex[:12]}"


class StudentProfile(Base, SchoolTenantAliasMixin):
    __tablename__ = "student_profiles"
    __table_args__ = (
        UniqueConstraint("school_id", "admission_number", name="uq_student_profiles_school_admission"),
        UniqueConstraint("school_id", "sats_id_hash", name="uq_student_profiles_school_sats_hash"),
        Index("idx_student_profiles_tenant_status_name", "school_id", "lifecycle_status", "full_name"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_student_profile_id)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    admission_number: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    full_name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    date_of_birth: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    gender: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    primary_contact_number: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    secondary_contact_number: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    student_mobile: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    student_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    address: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    sats_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    sats_id_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    caste_category: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    current_academic_year_id: Mapped[Optional[str]] = mapped_column(String(32), ForeignKey("academic_years.id"), nullable=True)
    parent_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    lifecycle_status: Mapped[StudentLifecycleStatus] = mapped_column(
        String(32),
        default=StudentLifecycleStatus.ACTIVE,
        nullable=False,
    )
    is_graduated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    graduated_at: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    row_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    # Relationships
    user: Mapped["User"] = relationship("User", foreign_keys=[user_id], lazy="selectin")
    school: Mapped["School"] = relationship("School")
    enrollments: Mapped[List["StudentEnrollment"]] = relationship(
        "StudentEnrollment",
        back_populates="student",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    guardian_relationships: Mapped[List["GuardianRelationship"]] = relationship(
        "GuardianRelationship",
        back_populates="student",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    guardians: Mapped[List["StudentGuardian"]] = relationship(
        "StudentGuardian",
        back_populates="student",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class StudentEnrollment(Base, SchoolTenantAliasMixin):
    __tablename__ = "student_enrollments"
    __table_args__ = (
        UniqueConstraint("student_id", "academic_year_id", name="uq_student_enrollment_per_year"),
        Index("idx_enrollment_active_lookup", "academic_year_id", "class_id", "section_id"),
        Index("idx_student_enrollments_tenant_year_section", "school_id", "academic_year_id", "section_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_enrollment_id)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    student_id: Mapped[str] = mapped_column(String(64), ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    academic_year_id: Mapped[str] = mapped_column(String(50), ForeignKey("academic_years.id", ondelete="RESTRICT"), nullable=False, index=True)
    class_id: Mapped[str] = mapped_column(String(50), ForeignKey("classes.id", ondelete="RESTRICT"), nullable=False, index=True)
    stream_id: Mapped[Optional[str]] = mapped_column(String(50), ForeignKey("streams.id", ondelete="RESTRICT"), nullable=True)
    section_id: Mapped[Optional[str]] = mapped_column(String(50), ForeignKey("sections.id", ondelete="RESTRICT"), nullable=True, index=True)
    roll_number: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="ACTIVE", nullable=False)
    enrollment_status: Mapped[EnrollmentStatus] = mapped_column(String(32), default=EnrollmentStatus.ACTIVE, nullable=False)
    effective_from: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    effective_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    row_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    student: Mapped["StudentProfile"] = relationship("StudentProfile", back_populates="enrollments", lazy="selectin")
    academic_year: Mapped["AcademicYear"] = relationship("AcademicYear", lazy="selectin")
    class_entity: Mapped["Class"] = relationship("Class", lazy="selectin")
    section: Mapped["Section"] = relationship("Section", lazy="selectin")
    stream: Mapped[Optional["Stream"]] = relationship("Stream", lazy="selectin")
    placement_history: Mapped[List["StudentPlacementHistory"]] = relationship(
        "StudentPlacementHistory",
        back_populates="enrollment",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class StudentPlacementHistory(Base, SchoolTenantAliasMixin):
    __tablename__ = "student_placement_history"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_placement_history_id)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    enrollment_id: Mapped[str] = mapped_column(String(64), ForeignKey("student_enrollments.id", ondelete="CASCADE"), nullable=False, index=True)
    student_id: Mapped[str] = mapped_column(String(64), ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    academic_year_id: Mapped[str] = mapped_column(String(50), ForeignKey("academic_years.id", ondelete="RESTRICT"), nullable=False)
    class_id: Mapped[str] = mapped_column(String(50), ForeignKey("classes.id", ondelete="RESTRICT"), nullable=False)
    stream_id: Mapped[Optional[str]] = mapped_column(String(50), ForeignKey("streams.id", ondelete="SET NULL"), nullable=True)
    section_id: Mapped[Optional[str]] = mapped_column(String(50), ForeignKey("sections.id", ondelete="RESTRICT"), nullable=True, index=True)
    roll_number: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    effective_to: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    change_reason: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    changed_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)

    enrollment: Mapped["StudentEnrollment"] = relationship("StudentEnrollment", back_populates="placement_history")
    class_entity: Mapped["Class"] = relationship("Class", foreign_keys=[class_id], lazy="selectin")
    section: Mapped["Section"] = relationship("Section", foreign_keys=[section_id], lazy="selectin")


class GuardianProfile(Base, SchoolTenantAliasMixin):
    __tablename__ = "guardian_profiles"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_guardian_profile_id)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    display_name: Mapped[str] = mapped_column(String(150), nullable=False)
    relationship_contact_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    relationship_contact_phone: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    relationships: Mapped[List["GuardianRelationship"]] = relationship(
        "GuardianRelationship",
        back_populates="guardian_profile",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class GuardianRelationship(Base, SchoolTenantAliasMixin):
    __tablename__ = "guardian_relationships"
    __table_args__ = (
        UniqueConstraint("school_id", "guardian_profile_id", "student_id", name="uq_guardian_student_link"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_guardian_rel_id)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    guardian_profile_id: Mapped[str] = mapped_column(String(64), ForeignKey("guardian_profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    student_id: Mapped[str] = mapped_column(String(64), ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    relationship_type: Mapped[str] = mapped_column(String(32), default="GUARDIAN", nullable=False)
    is_primary_contact: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verification_status: Mapped[GuardianVerificationStatus] = mapped_column(
        String(32),
        default=GuardianVerificationStatus.PENDING,
        nullable=False,
    )
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="ACTIVE", nullable=False)
    is_primary_guardian: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    has_pickup_permission: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_financial_payer: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    access_status: Mapped[str] = mapped_column(String(32), default="ACTIVE", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    guardian_profile: Mapped["GuardianProfile"] = relationship("GuardianProfile", back_populates="relationships")
    student: Mapped["StudentProfile"] = relationship("StudentProfile", back_populates="guardian_relationships")
    permissions: Mapped[List["GuardianPermission"]] = relationship(
        "GuardianPermission",
        back_populates="relationship",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class GuardianPermission(Base, SchoolTenantAliasMixin):
    __tablename__ = "guardian_permissions"
    __table_args__ = (
        UniqueConstraint("guardian_relationship_id", "permission_code", name="uq_guardian_rel_permission"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_guardian_perm_id)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    guardian_relationship_id: Mapped[str] = mapped_column(String(64), ForeignKey("guardian_relationships.id", ondelete="CASCADE"), nullable=False, index=True)
    permission_code: Mapped[str] = mapped_column(String(64), nullable=False)
    granted_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    revoked_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    relationship: Mapped["GuardianRelationship"] = relationship("GuardianRelationship", back_populates="permissions")


class StudentGuardian(Base, SchoolTenantAliasMixin):
    __tablename__ = "student_guardians"
    __table_args__ = (
        UniqueConstraint("school_id", "guardian_user_id", "student_id", name="uq_student_guardians_school_user_student"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_student_guardian_id)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    guardian_user_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    student_id: Mapped[str] = mapped_column(String(64), ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    relationship_type: Mapped[str] = mapped_column(String(32), default="GUARDIAN", nullable=False)
    is_primary_guardian: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    has_pickup_permission: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_financial_payer: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    access_status: Mapped[str] = mapped_column(String(32), default="ACTIVE", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    guardian_user: Mapped["User"] = relationship("User", foreign_keys=[guardian_user_id], lazy="selectin")
    student: Mapped["StudentProfile"] = relationship("StudentProfile", back_populates="guardians", foreign_keys=[student_id], lazy="selectin")


class AdmissionNumberFormat(Base, SchoolTenantAliasMixin):
    __tablename__ = "admission_number_formats"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_anf_id)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    prefix_template: Mapped[str] = mapped_column(String(64), default="ADM/{YEAR}/", nullable=False)
    include_academic_year: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sequence_width: Mapped[int] = mapped_column(Integer, default=4, nullable=False)
    reset_policy: Mapped[str] = mapped_column(String(32), default="PER_ACADEMIC_YEAR", nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, default=date.today, nullable=False)
    effective_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)


class AdmissionNumberCounter(Base, SchoolTenantAliasMixin):
    __tablename__ = "admission_number_counters"
    __table_args__ = (
        UniqueConstraint("school_id", "format_config_id", "sequence_scope_key", name="uq_admission_counter_scope"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_anc_id)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    format_config_id: Mapped[str] = mapped_column(String(64), ForeignKey("admission_number_formats.id", ondelete="CASCADE"), nullable=False)
    sequence_scope_key: Mapped[str] = mapped_column(String(64), nullable=False)
    next_sequence: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class AgeEligibilityRule(Base, SchoolTenantAliasMixin):
    __tablename__ = "age_eligibility_rules"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_aer_id)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    class_id: Mapped[str] = mapped_column(String(50), ForeignKey("classes.id", ondelete="CASCADE"), nullable=False, index=True)
    stream_id: Mapped[Optional[str]] = mapped_column(String(50), ForeignKey("streams.id", ondelete="SET NULL"), nullable=True)
    minimum_age: Mapped[float] = mapped_column(Numeric(4, 1), nullable=False)
    maximum_age: Mapped[float] = mapped_column(Numeric(4, 1), nullable=False)
    age_cutoff_policy: Mapped[str] = mapped_column(String(64), default="SESSION_START", nullable=False)
    effective_from_session_id: Mapped[Optional[str]] = mapped_column(String(50), ForeignKey("academic_years.id", ondelete="SET NULL"), nullable=True)
    effective_to_session_id: Mapped[Optional[str]] = mapped_column(String(50), ForeignKey("academic_years.id", ondelete="SET NULL"), nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)


class AgeOverrideRequest(Base, SchoolTenantAliasMixin):
    __tablename__ = "age_override_requests"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_aor_id)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    student_candidate_reference: Mapped[str] = mapped_column(String(150), nullable=False)
    target_session_id: Mapped[str] = mapped_column(String(50), ForeignKey("academic_years.id", ondelete="CASCADE"), nullable=False)
    class_id: Mapped[str] = mapped_column(String(50), ForeignKey("classes.id", ondelete="CASCADE"), nullable=False)
    calculated_age: Mapped[Optional[float]] = mapped_column(Numeric(4, 1), nullable=True)
    reason: Mapped[str] = mapped_column(String(1000), nullable=False)
    requested_by: Mapped[str] = mapped_column(String(64), nullable=False)
    decision: Mapped[OverrideDecision] = mapped_column(String(32), default=OverrideDecision.PENDING, nullable=False)
    decided_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)


class StreamProgressionRule(Base, SchoolTenantAliasMixin):
    __tablename__ = "stream_progression_rules"
    __table_args__ = (
        UniqueConstraint("school_id", "stream_id", "source_class_id", name="uq_stream_progression"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_spr_id)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    stream_id: Mapped[Optional[str]] = mapped_column(String(50), ForeignKey("streams.id", ondelete="CASCADE"), nullable=True)
    source_class_id: Mapped[str] = mapped_column(String(50), ForeignKey("classes.id", ondelete="CASCADE"), nullable=False)
    target_class_id: Mapped[Optional[str]] = mapped_column(String(50), ForeignKey("classes.id", ondelete="SET NULL"), nullable=True)
    is_final_class: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    effective_from_session_id: Mapped[Optional[str]] = mapped_column(String(50), ForeignKey("academic_years.id", ondelete="SET NULL"), nullable=True)
    effective_to_session_id: Mapped[Optional[str]] = mapped_column(String(50), ForeignKey("academic_years.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)

    source_class: Mapped["Class"] = relationship("Class", foreign_keys=[source_class_id], lazy="selectin")
    target_class: Mapped[Optional["Class"]] = relationship("Class", foreign_keys=[target_class_id], lazy="selectin")


class PromotionRun(Base, SchoolTenantAliasMixin):
    __tablename__ = "promotion_runs"
    __table_args__ = (
        UniqueConstraint("school_id", "idempotency_key", name="uq_promotion_run_idempotency"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_prun_id)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    source_session_id: Mapped[str] = mapped_column(String(50), ForeignKey("academic_years.id", ondelete="RESTRICT"), nullable=False)
    target_session_id: Mapped[str] = mapped_column(String(50), ForeignKey("academic_years.id", ondelete="RESTRICT"), nullable=False)
    run_status: Mapped[PromotionRunStatus] = mapped_column(String(32), default=PromotionRunStatus.PREVIEW, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    started_by: Mapped[str] = mapped_column(String(64), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    summary_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)

    items: Mapped[List["PromotionRunItem"]] = relationship(
        "PromotionRunItem",
        back_populates="promotion_run",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class PromotionRunItem(Base, SchoolTenantAliasMixin):
    __tablename__ = "promotion_run_items"
    __table_args__ = (
        UniqueConstraint("promotion_run_id", "student_id", name="uq_run_item_student"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_pitem_id)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    promotion_run_id: Mapped[str] = mapped_column(String(64), ForeignKey("promotion_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    student_id: Mapped[str] = mapped_column(String(64), ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    source_enrollment_id: Mapped[str] = mapped_column(String(64), ForeignKey("student_enrollments.id", ondelete="RESTRICT"), nullable=False)
    target_enrollment_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("student_enrollments.id", ondelete="SET NULL"), nullable=True)
    outcome: Mapped[PromotionOutcome] = mapped_column(String(32), nullable=False)
    item_status: Mapped[PromotionItemStatus] = mapped_column(String(32), default=PromotionItemStatus.PENDING, nullable=False)
    target_class_id: Mapped[Optional[str]] = mapped_column(String(50), ForeignKey("classes.id", ondelete="SET NULL"), nullable=True)
    target_stream_id: Mapped[Optional[str]] = mapped_column(String(50), ForeignKey("streams.id", ondelete="SET NULL"), nullable=True)
    target_section_id: Mapped[Optional[str]] = mapped_column(String(50), ForeignKey("sections.id", ondelete="SET NULL"), nullable=True)
    error_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    error_detail: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)

    promotion_run: Mapped["PromotionRun"] = relationship("PromotionRun", back_populates="items")
    student: Mapped["StudentProfile"] = relationship("StudentProfile", lazy="selectin")
