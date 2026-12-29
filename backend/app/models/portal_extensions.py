from datetime import datetime, date
import enum
import uuid
from typing import Optional, List
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, generate_id
from app.models.tenant import SchoolTenantAliasMixin


def generate_sll_id() -> str:
    return generate_id("sll")


def generate_hw_id() -> str:
    return generate_id("hw")


def generate_hws_id() -> str:
    return generate_id("hws")


def generate_ln_id() -> str:
    return generate_id("ln")


def generate_udp_id() -> str:
    return generate_id("udp")


def generate_tpa_id() -> str:
    return generate_id("tpa")


def generate_smr_id() -> str:
    return generate_id("smr")


def generate_ntc_id() -> str:
    return generate_id("ntc")


def generate_slr_id() -> str:
    return generate_id("slr")


def generate_slb_id() -> str:
    return generate_id("slb")


def generate_sla_id() -> str:
    return generate_id("sla")


def generate_sas_id() -> str:
    return generate_id("sas")


def generate_ssrs_id() -> str:
    return generate_id("ssrs")


class HomeworkStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    CLOSED = "CLOSED"


class SubmissionStatus(str, enum.Enum):
    PENDING = "PENDING"
    SUBMITTED = "SUBMITTED"
    GRADED = "GRADED"
    LATE = "LATE"


class LeaveStatus(str, enum.Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class NoticeTarget(str, enum.Enum):
    ALL = "ALL"
    STAFF = "STAFF"
    STUDENTS = "STUDENTS"
    PARENTS = "PARENTS"


class Homework(Base, SchoolTenantAliasMixin):
    __tablename__ = "homework_assignments"
    __table_args__ = (
        Index("idx_hw_section_subject", "section_id", "offering_id"),
        Index("idx_hw_teacher", "teacher_id"),
        Index("idx_hw_tenant_section_offering", "school_id", "section_id", "offering_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_hw_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    session_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("academic_years.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    section_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("sections.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    offering_id: Mapped[str] = mapped_column(String(64), nullable=False)
    teacher_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    assigned_date: Mapped[Optional[date]] = mapped_column(Date, default=date.today)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    max_marks: Mapped[Numeric] = mapped_column(Numeric(5, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default=HomeworkStatus.PUBLISHED.value, nullable=False)
    attachment_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )
    # Raised when a change matters to parents. Emails carry the revision they describe.
    notification_revision: Mapped[int] = mapped_column(
        Integer, default=1, server_default=text("1"), nullable=False
    )

    @property
    def subject_id(self) -> str:
        return self.offering_id

    @property
    def max_score(self) -> float:
        return float(self.max_marks) if self.max_marks is not None else 0.0

    submissions: Mapped[List["HomeworkSubmission"]] = relationship(
        "HomeworkSubmission",
        back_populates="homework",
        cascade="all, delete-orphan",
    )


HomeworkAssignment = Homework


class HomeworkSubmission(Base, SchoolTenantAliasMixin):
    __tablename__ = "homework_submissions"
    __table_args__ = (
        UniqueConstraint("homework_id", "student_id", name="uq_hw_student_submission"),
        Index("idx_hws_student", "student_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_hws_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    homework_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("homework_assignments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("student_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    content: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    attachment_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    submission_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default=SubmissionStatus.SUBMITTED.value, nullable=False)
    marks_obtained: Mapped[Optional[Numeric]] = mapped_column(Numeric(5, 2), nullable=True)
    feedback: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )

    homework: Mapped["Homework"] = relationship("Homework", back_populates="submissions")


class SyllabusLessonLog(Base, SchoolTenantAliasMixin):
    __tablename__ = "syllabus_lesson_logs"
    __table_args__ = (
        Index("idx_sll_section_subject", "section_id", "subject_id"),
        Index("idx_sll_teacher", "teacher_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_sll_id)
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
    section_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("sections.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    subject_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True,
    )
    teacher_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    unit_number: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_title: Mapped[str] = mapped_column(String(200), nullable=False)
    topic_covered: Mapped[str] = mapped_column(String(500), nullable=False)
    completion_status: Mapped[str] = mapped_column(String(30), default="IN_PROGRESS", nullable=False)
    taught_date: Mapped[date] = mapped_column(Date, nullable=False, default=date.today)
    remarks: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )


class ParentLeaveNote(Base, SchoolTenantAliasMixin):
    __tablename__ = "parent_leave_notes"
    __table_args__ = (
        Index("idx_leave_student", "student_id"),
        Index("idx_leave_school", "school_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_ln_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("student_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    parent_user_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default=LeaveStatus.PENDING.value, nullable=False)
    reviewed_by: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    review_remarks: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )


class UserDashboardPreference(Base, SchoolTenantAliasMixin):
    __tablename__ = "user_dashboard_preferences"
    __table_args__ = (
        UniqueConstraint("user_id", name="uq_user_dashboard_pref"),
        Index("idx_udp_user", "user_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_udp_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        default="sch-main",
        index=True,
    )
    user_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    theme: Mapped[str] = mapped_column(String(20), default="light", nullable=False)
    accent_color: Mapped[str] = mapped_column(String(30), default="indigo", nullable=False)
    layout_config: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )


class TeacherProxyAllocation(Base, SchoolTenantAliasMixin):
    __tablename__ = "teacher_proxy_allocations"
    __table_args__ = (
        Index("idx_tpa_school_date", "school_id", "proxy_date"),
        Index("idx_tpa_sub_date", "substitute_teacher_id", "proxy_date"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_tpa_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    original_teacher_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    substitute_teacher_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    section_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("sections.id", ondelete="CASCADE"),
        nullable=True,
    )
    slot_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    period_number: Mapped[int] = mapped_column(Integer, nullable=False)
    proxy_date: Mapped[date] = mapped_column(Date, nullable=False)
    note: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )


class StudentMedicalRecord(Base, SchoolTenantAliasMixin):
    __tablename__ = "student_medical_records"
    __table_args__ = (
        UniqueConstraint("student_id", name="uq_student_medical"),
        Index("idx_smr_student", "student_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_smr_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("student_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    blood_group: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    allergies: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    conditions: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    emergency_contact_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    emergency_contact_phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    doctor_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    doctor_phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )


class Notice(Base, SchoolTenantAliasMixin):
    __tablename__ = "school_notices"
    __table_args__ = (
        Index("idx_notice_school_target", "school_id", "target_audience"),
        UniqueConstraint("school_id", "request_key", name="uq_school_notices_request_key"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_ntc_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    target_audience: Mapped[str] = mapped_column(String(30), default=NoticeTarget.ALL.value, nullable=False)
    is_published: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # A future time schedules the notice; readers must also check published_at <= now.
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    created_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(50), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Empty scope lists mean the whole school.
    class_ids: Mapped[Optional[List[str]]] = mapped_column(JSONB, nullable=True)
    section_ids: Mapped[Optional[List[str]]] = mapped_column(JSONB, nullable=True)
    send_email: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"), nullable=False)
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # Supplied by the client so a repeated submit creates one announcement.
    request_key: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )


class StaffLeaveRequest(Base, SchoolTenantAliasMixin):
    __tablename__ = "staff_leave_requests"
    __table_args__ = (
        Index("idx_slr_staff", "staff_id"),
        Index("idx_slr_school_status", "school_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_slr_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    staff_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    leave_type: Mapped[str] = mapped_column(String(30), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default=LeaveStatus.PENDING.value, nullable=False)
    reviewer_remarks: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )


class StaffLeaveBalance(Base, SchoolTenantAliasMixin):
    __tablename__ = "staff_leave_balances"
    __table_args__ = (
        UniqueConstraint("school_id", "staff_id", "academic_year_id", name="uq_staff_leave_balance"),
        Index("idx_slb_staff", "staff_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_slb_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    staff_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    academic_year_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("academic_years.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    casual_leave_total: Mapped[int] = mapped_column(Integer, default=12, nullable=False)
    casual_leave_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sick_leave_total: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    sick_leave_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    earned_leave_total: Mapped[int] = mapped_column(Integer, default=15, nullable=False)
    earned_leave_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )


class StudentLeaveApplication(Base, SchoolTenantAliasMixin):
    __tablename__ = "student_leave_applications"
    __table_args__ = (
        Index("idx_sla_student", "student_id"),
        Index("idx_sla_school", "school_id"),
        Index("idx_sla_section", "section_id"),
        Index("idx_sla_dates", "start_date", "end_date"),
        Index("idx_sla_tenant_student_status", "school_id", "student_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_sla_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("student_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    section_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("sections.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    academic_year_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("academic_years.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    leave_category: Mapped[str] = mapped_column(String(50), default="OTHER", nullable=False)
    reason_text: Mapped[str] = mapped_column(Text, nullable=False)
    attachment_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="PENDING", nullable=False)
    applied_by: Mapped[str] = mapped_column(String(20), default="STUDENT", nullable=False)
    reviewed_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reviewer_remarks: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )


class StudentAssignmentSubmission(Base, SchoolTenantAliasMixin):
    __tablename__ = "student_assignment_submissions"
    __table_args__ = (
        UniqueConstraint("assignment_id", "student_id", name="uq_student_assignment_submission"),
        Index("idx_sas_student", "student_id"),
        Index("idx_sas_assignment", "assignment_id"),
        Index("idx_sas_tenant_student_assignment", "school_id", "student_id", "assignment_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_sas_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    assignment_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("homework_assignments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("student_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    section_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("sections.id", ondelete="CASCADE"),
        nullable=True,
    )
    submission_text: Mapped[str] = mapped_column(Text, nullable=False)
    attachment_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="SUBMITTED", nullable=False)
    is_late: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    teacher_feedback: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )

    @property
    def tenant_id(self) -> str:
        return self.school_id


def generate_srs_id() -> str:
    return generate_id("srs")


class StudentSyllabusRevisionState(Base, SchoolTenantAliasMixin):
    __tablename__ = "student_syllabus_revision_states"
    __table_args__ = (
        UniqueConstraint("syllabus_log_id", "student_id", name="uq_student_syllabus_revision"),
        Index("idx_srs_student", "student_id"),
        Index("idx_srs_log", "syllabus_log_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_srs_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    syllabus_log_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("syllabus_lesson_logs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("student_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    confidence_level: Mapped[str] = mapped_column(String(30), default="CONFIDENT", nullable=False)
    personal_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )

    @property
    def tenant_id(self) -> str:
        return self.school_id


def generate_saq_id() -> str:
    return generate_id("saq")


class StudentAcademicQuery(Base, SchoolTenantAliasMixin):
    __tablename__ = "student_academic_queries"
    __table_args__ = (
        Index("idx_saq_student", "student_id"),
        Index("idx_saq_teacher", "assigned_teacher_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_saq_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("student_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    section_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("sections.id", ondelete="CASCADE"),
        nullable=True,
    )
    subject_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        ForeignKey("subjects.id", ondelete="SET NULL"),
        nullable=True,
    )
    syllabus_log_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        ForeignKey("syllabus_lesson_logs.id", ondelete="SET NULL"),
        nullable=True,
    )
    assigned_teacher_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    question_title: Mapped[str] = mapped_column(String(255), nullable=False)
    question_body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="OPEN", nullable=False)
    teacher_reply: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    replied_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    is_published_to_section_faq: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )

    @property
    def tenant_id(self) -> str:
        return self.school_id


def generate_pti_id() -> str:
    return generate_id("pti")


class ParentTeacherInquiry(Base, SchoolTenantAliasMixin):
    __tablename__ = "parent_teacher_inquiries"
    __table_args__ = (
        Index("idx_pti_student", "student_id"),
        Index("idx_pti_parent", "parent_user_id"),
        Index("idx_pti_teacher", "teacher_id"),
        Index("idx_pti_status", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_pti_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("student_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    parent_user_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    teacher_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    subject_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        ForeignKey("subjects.id", ondelete="SET NULL"),
        nullable=True,
    )
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="OPEN", nullable=False)
    teacher_reply: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    replied_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )
