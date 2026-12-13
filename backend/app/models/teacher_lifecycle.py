from datetime import date, datetime
import enum
from typing import Optional
from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.tenant import SchoolTenantAliasMixin


class AccountStatus(str, enum.Enum):
    PENDING_ACTIVATION = "PENDING_ACTIVATION"
    ACTIVE = "ACTIVE"
    LOCKED = "LOCKED"
    DISABLED = "DISABLED"


class EmploymentStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    PENDING_VERIFICATION = "PENDING_VERIFICATION"
    ACTIVE = "ACTIVE"
    ON_LEAVE = "ON_LEAVE"
    SUSPENDED = "SUSPENDED"
    RESIGNING = "RESIGNING"
    HANDOVER_PENDING = "HANDOVER_PENDING"
    ARCHIVED = "ARCHIVED"
    REJECTED = "REJECTED"


class EmploymentType(str, enum.Enum):
    PERMANENT = "PERMANENT"
    CONTRACT = "CONTRACT"
    TEMPORARY = "TEMPORARY"
    PART_TIME = "PART_TIME"
    VISITING = "VISITING"
    OTHER = "OTHER"


class VerificationStatus(str, enum.Enum):
    NOT_SUBMITTED = "NOT_SUBMITTED"
    PENDING = "PENDING"
    VERIFIED = "VERIFIED"
    REJECTED = "REJECTED"
    WAIVED = "WAIVED"


class DocumentScanStatus(str, enum.Enum):
    PENDING = "PENDING"
    CLEAN = "CLEAN"
    QUARANTINED = "QUARANTINED"
    REJECTED = "REJECTED"
    SCAN_UNAVAILABLE = "SCAN_UNAVAILABLE"


class HandoverStatus(str, enum.Enum):
    OPEN = "OPEN"
    IN_PROGRESS = "IN_PROGRESS"
    BLOCKED = "BLOCKED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class HandoverResolutionStatus(str, enum.Enum):
    PENDING = "PENDING"
    REASSIGNED = "REASSIGNED"
    CLOSED_NO_REPLACEMENT = "CLOSED_NO_REPLACEMENT"
    WAIVED = "WAIVED"


class ImportJobStatus(str, enum.Enum):
    UPLOADED = "UPLOADED"
    VALIDATING = "VALIDATING"
    PREVIEW_READY = "PREVIEW_READY"
    COMMITTING = "COMMITTING"
    COMPLETED = "COMPLETED"
    COMPLETED_WITH_ERRORS = "COMPLETED_WITH_ERRORS"
    FAILED = "FAILED"
    EXPIRED = "EXPIRED"


class ImportRowStatus(str, enum.Enum):
    VALID = "VALID"
    INVALID = "INVALID"
    DUPLICATE = "DUPLICATE"
    COMMITTED = "COMMITTED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class SchoolMembership(Base, SchoolTenantAliasMixin):
    __tablename__ = "school_memberships"
    __table_args__ = (
        UniqueConstraint("school_id", "user_id", "role", name="uq_school_user_role"),
        Index("idx_memberships_tenant_role_status", "school_id", "role", "membership_status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    membership_status: Mapped[str] = mapped_column(String(24), default="ACTIVE", nullable=False)
    row_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    user = relationship("User", foreign_keys=[user_id])
    school = relationship("School", foreign_keys=[school_id])


class TeacherEmployment(Base, SchoolTenantAliasMixin):
    __tablename__ = "teacher_employments"
    __table_args__ = (
        UniqueConstraint("school_id", "employee_code", name="uq_teacher_school_code"),
        Index("idx_teacher_emp_tenant_status_user", "school_id", "employment_status", "user_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    membership_id: Mapped[str] = mapped_column(String(64), ForeignKey("school_memberships.id", ondelete="RESTRICT"), nullable=False)
    user_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    employee_code: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    designation: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    department: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    employment_type: Mapped[str] = mapped_column(String(32), default=EmploymentType.PERMANENT.value, nullable=False)
    specialization: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    joining_date: Mapped[date] = mapped_column(Date, nullable=False)
    probation_start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    probation_end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    contract_start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    contract_end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    reporting_manager_membership_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("school_memberships.id", ondelete="SET NULL"), nullable=True)
    employment_status: Mapped[str] = mapped_column(String(32), default=EmploymentStatus.PENDING_VERIFICATION.value, nullable=False, index=True)
    separation_effective_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    archive_reason: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    created_by_user_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by_user_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    row_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    user = relationship("User", foreign_keys=[user_id])
    membership = relationship("SchoolMembership", foreign_keys=[membership_id])
    qualifications = relationship("TeacherQualification", back_populates="employment", cascade="all, delete-orphan")
    experiences = relationship("TeacherExperience", back_populates="employment", cascade="all, delete-orphan")
    documents = relationship("TeacherDocument", back_populates="employment", cascade="all, delete-orphan")
    onboarding_tasks = relationship("TeacherOnboardingTask", back_populates="employment", cascade="all, delete-orphan")


class TeacherQualification(Base, SchoolTenantAliasMixin):
    __tablename__ = "teacher_qualifications"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False)
    teacher_employment_id: Mapped[str] = mapped_column(String(64), ForeignKey("teacher_employments.id", ondelete="CASCADE"), nullable=False, index=True)
    qualification_name: Mapped[str] = mapped_column(String(160), nullable=False)
    field_of_study: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    institution_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    awarding_body: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    completion_year: Mapped[Optional[int]] = mapped_column(SmallInteger, nullable=True)
    grade_or_classification: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    verification_status: Mapped[str] = mapped_column(String(24), default=VerificationStatus.NOT_SUBMITTED.value, nullable=False)
    verified_by_user_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    verification_note: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)

    employment = relationship("TeacherEmployment", back_populates="qualifications")


class TeacherExperience(Base, SchoolTenantAliasMixin):
    __tablename__ = "teacher_experiences"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False)
    teacher_employment_id: Mapped[str] = mapped_column(String(64), ForeignKey("teacher_employments.id", ondelete="CASCADE"), nullable=False, index=True)
    organization_name: Mapped[str] = mapped_column(String(200), nullable=False)
    designation: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    description: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)

    employment = relationship("TeacherEmployment", back_populates="experiences")


class TeacherDocument(Base, SchoolTenantAliasMixin):
    __tablename__ = "teacher_documents"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False)
    teacher_employment_id: Mapped[str] = mapped_column(String(64), ForeignKey("teacher_employments.id", ondelete="CASCADE"), nullable=False, index=True)
    document_type: Mapped[str] = mapped_column(String(48), nullable=False)
    original_file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_object_key: Mapped[str] = mapped_column(String(500), nullable=False)
    mime_type_detected: Mapped[str] = mapped_column(String(120), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256_checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    scan_status: Mapped[str] = mapped_column(String(24), default=DocumentScanStatus.CLEAN.value, nullable=False)
    verification_status: Mapped[str] = mapped_column(String(24), default=VerificationStatus.PENDING.value, nullable=False)
    uploaded_by_user_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    verified_by_user_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    verification_note: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)

    employment = relationship("TeacherEmployment", back_populates="documents")


class TeacherOnboardingTask(Base, SchoolTenantAliasMixin):
    __tablename__ = "teacher_onboarding_tasks"
    __table_args__ = (
        UniqueConstraint("teacher_employment_id", "task_code", name="uq_teacher_task_code"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False)
    teacher_employment_id: Mapped[str] = mapped_column(String(64), ForeignKey("teacher_employments.id", ondelete="CASCADE"), nullable=False, index=True)
    task_code: Mapped[str] = mapped_column(String(64), nullable=False)
    task_name: Mapped[str] = mapped_column(String(160), nullable=False)
    is_required: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    task_status: Mapped[str] = mapped_column(String(24), default="PENDING", nullable=False)
    completed_by_user_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    waived_by_user_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    waived_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    waiver_reason: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)

    employment = relationship("TeacherEmployment", back_populates="onboarding_tasks")


class TeacherHandoverCase(Base, SchoolTenantAliasMixin):
    __tablename__ = "teacher_handover_cases"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    teacher_employment_id: Mapped[str] = mapped_column(String(64), ForeignKey("teacher_employments.id", ondelete="RESTRICT"), nullable=False)
    initiated_by_user_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    handover_status: Mapped[str] = mapped_column(String(24), default=HandoverStatus.OPEN.value, nullable=False)
    reason: Mapped[str] = mapped_column(String(1000), nullable=False)
    completed_by_user_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    employment = relationship("TeacherEmployment", foreign_keys=[teacher_employment_id])
    items = relationship("TeacherHandoverItem", back_populates="case", cascade="all, delete-orphan")


class TeacherHandoverItem(Base, SchoolTenantAliasMixin):
    __tablename__ = "teacher_handover_items"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False)
    handover_case_id: Mapped[str] = mapped_column(String(64), ForeignKey("teacher_handover_cases.id", ondelete="CASCADE"), nullable=False, index=True)
    dependency_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_record_id: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    replacement_membership_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("school_memberships.id", ondelete="SET NULL"), nullable=True)
    resolution_status: Mapped[str] = mapped_column(String(24), default=HandoverResolutionStatus.PENDING.value, nullable=False)
    resolution_note: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    resolved_by_user_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    case = relationship("TeacherHandoverCase", back_populates="items")


class TeacherImportJob(Base, SchoolTenantAliasMixin):
    __tablename__ = "teacher_import_jobs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by_user_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    file_object_key: Mapped[str] = mapped_column(String(500), nullable=False)
    file_checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    job_status: Mapped[str] = mapped_column(String(24), default=ImportJobStatus.UPLOADED.value, nullable=False)
    total_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    valid_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    invalid_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    committed_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    rows = relationship("TeacherImportRow", back_populates="job", cascade="all, delete-orphan")


class TeacherImportRow(Base, SchoolTenantAliasMixin):
    __tablename__ = "teacher_import_rows"
    __table_args__ = (
        UniqueConstraint("import_job_id", "row_number", name="uq_import_job_row"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(50), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False)
    import_job_id: Mapped[str] = mapped_column(String(64), ForeignKey("teacher_import_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    normalized_payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    row_status: Mapped[str] = mapped_column(String(24), default=ImportRowStatus.VALID.value, nullable=False)
    error_codes: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    created_employment_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("teacher_employments.id", ondelete="SET NULL"), nullable=True)

    job = relationship("TeacherImportJob", back_populates="rows")
