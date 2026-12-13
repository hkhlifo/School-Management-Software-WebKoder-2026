from datetime import datetime
import enum
from typing import List, Optional
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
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


def generate_cta_id() -> str:
    return generate_id("cta")


def generate_sta_id() -> str:
    return generate_id("sta")


def generate_tts_id() -> str:
    return generate_id("tts")


def generate_att_id() -> str:
    return generate_id("att")


def generate_asess_id() -> str:
    return generate_id("asess")


def generate_sam_id() -> str:
    return generate_id("sam")


def generate_str_id() -> str:
    return generate_id("str")


def generate_bst_id() -> str:
    return generate_id("bst")


def generate_bss_id() -> str:
    return generate_id("bss")


def generate_cbs_id() -> str:
    return generate_id("cbs")


class PeriodSlotType(str, enum.Enum):
    ACADEMIC = "ACADEMIC"
    BREAK = "BREAK"
    ASSEMBLY = "ASSEMBLY"
    ACTIVITY = "ACTIVITY"
    OTHER = "OTHER"


class ClassTeacherAssignment(Base, SchoolTenantAliasMixin):
    __tablename__ = "class_teacher_assignments"
    __table_args__ = (
        UniqueConstraint("school_id", "session_id", "section_id", name="uq_class_teacher_section_session"),
        Index("idx_cta_school_session", "school_id", "session_id"),
        Index("idx_cta_teacher", "teacher_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_cta_id)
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
    section_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("sections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    teacher_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    assigned_by: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )


class SubjectTeacherAssignment(Base, SchoolTenantAliasMixin):
    __tablename__ = "subject_teacher_assignments"
    __table_args__ = (
        UniqueConstraint("school_id", "session_id", "section_id", "offering_id", name="uq_subject_teacher_offering"),
        Index("idx_sta_section", "section_id"),
        Index("idx_sta_teacher", "teacher_id"),
        Index("idx_sta_tenant_section_offering", "school_id", "section_id", "offering_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_sta_id)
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
    section_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("sections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    offering_id: Mapped[str] = mapped_column(String(64), nullable=False)
    teacher_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    assigned_by: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )


class TimetableSlot(Base, SchoolTenantAliasMixin):
    __tablename__ = "timetable_slots"
    __table_args__ = (
        UniqueConstraint("school_id", "session_id", "section_id", "day_of_week", "period_number", name="uq_timetable_section_slot"),
        UniqueConstraint("school_id", "session_id", "day_of_week", "period_number", "teacher_id", name="uq_timetable_teacher_slot"),
        CheckConstraint("day_of_week BETWEEN 1 AND 6", name="chk_timetable_day_of_week"),
        CheckConstraint("period_number >= 1", name="chk_timetable_period_number"),
        Index("idx_tts_section", "section_id", "day_of_week"),
        Index("idx_tts_teacher", "teacher_id", "day_of_week"),
        Index("idx_timetable_tenant_section_day_period", "school_id", "section_id", "day_of_week", "period_number"),
        Index("idx_timetable_tenant_teacher_day_period", "school_id", "teacher_id", "day_of_week", "period_number"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_tts_id)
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
    section_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("sections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    day_of_week: Mapped[int] = mapped_column(Integer, nullable=False)
    period_number: Mapped[int] = mapped_column(Integer, nullable=False)
    slot_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    start_time: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    end_time: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    offering_id: Mapped[str] = mapped_column(String(64), nullable=False)
    teacher_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    room: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )


class BellScheduleTemplate(Base, SchoolTenantAliasMixin):
    __tablename__ = "bell_schedule_templates"
    __table_args__ = (
        UniqueConstraint("school_id", "session_id", "name", name="uq_bell_template_name"),
        Index("idx_bst_school_session", "school_id", "session_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_bst_id)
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
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    slots: Mapped[List["BellScheduleSlot"]] = relationship(
        "BellScheduleSlot", backref="template", cascade="all, delete-orphan", order_by="BellScheduleSlot.order_index"
    )
    class_mappings: Mapped[List["ClassBellSchedule"]] = relationship(
        "ClassBellSchedule", backref="template", cascade="all, delete-orphan"
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )


class BellScheduleSlot(Base, SchoolTenantAliasMixin):
    __tablename__ = "bell_schedule_slots"
    __table_args__ = (
        UniqueConstraint("template_id", "order_index", name="uq_template_order_index"),
        UniqueConstraint("template_id", "name", name="uq_template_slot_name"),
        CheckConstraint("end_time > start_time", name="chk_slot_time_order"),
        Index("idx_bss_template", "template_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_bss_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    template_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("bell_schedule_templates.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    slot_type: Mapped[PeriodSlotType] = mapped_column(Enum(PeriodSlotType), default=PeriodSlotType.ACADEMIC, nullable=False)
    start_time: Mapped[str] = mapped_column(String(5), nullable=False)
    end_time: Mapped[str] = mapped_column(String(5), nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )


class ClassBellSchedule(Base, SchoolTenantAliasMixin):
    __tablename__ = "class_bell_schedules"
    __table_args__ = (
        UniqueConstraint("school_id", "session_id", "class_id", name="uq_class_bell_schedule"),
        Index("idx_cbs_class", "class_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_cbs_id)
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
    class_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("classes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    template_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("bell_schedule_templates.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )


class AttendanceSession(Base, SchoolTenantAliasMixin):
    __tablename__ = "attendance_sessions"
    __table_args__ = (
        Index("idx_attendance_sessions_tenant_section_date", "school_id", "section_id", "attendance_date"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_asess_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        default="sch-main",
        index=True,
    )
    academic_year_id: Mapped[str] = mapped_column(String(50), nullable=False)
    class_id: Mapped[str] = mapped_column(String(50), nullable=False)
    section_id: Mapped[str] = mapped_column(String(50), nullable=False)
    attendance_date: Mapped[str] = mapped_column(String(32), nullable=False)
    session_mode: Mapped[str] = mapped_column(String(32), default="DAILY", nullable=False)
    subject_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    period_slot_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    total_enrolled: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    present_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    absent_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    late_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    half_day_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    excused_leave_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="SUBMITTED", nullable=False)
    entry_source: Mapped[str] = mapped_column(String(32), default="WEB", nullable=False)
    marked_by_user_id: Mapped[str] = mapped_column(String(50), nullable=False)
    last_modified_by_user_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    submitted_at: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    lock_expires_at: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    unlocked_by_principal_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    unlock_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    unlocked_until: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class StudentAttendanceRecord(Base, SchoolTenantAliasMixin):
    __tablename__ = "student_attendance_records"
    __table_args__ = (
        Index("idx_att_section_date", "section_id", "attendance_date"),
        Index("idx_att_student", "student_id"),
        Index("idx_attendance_tenant_student", "school_id", "student_id"),
        Index("idx_attendance_tenant_section_date", "school_id", "section_id", "attendance_date"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_att_id)
    school_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    session_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("academic_years.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    academic_year_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("academic_years.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    class_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    section_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("sections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("student_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attendance_date: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    date: Mapped[Optional[datetime.date]] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="PRESENT", nullable=False)
    attendance_credit: Mapped[Optional[float]] = mapped_column(Numeric(3, 2), default=1.0, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    remarks: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    recorded_by_user_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )


class StudentAssessmentMark(Base, SchoolTenantAliasMixin):
    __tablename__ = "student_assessment_marks"
    __table_args__ = (
        UniqueConstraint("school_id", "session_id", "student_id", "offering_id", "term_name", name="uq_student_assessment_offering_term"),
        Index("idx_sam_section", "section_id", "term_name"),
        Index("idx_sam_student", "student_id"),
        Index("idx_marks_tenant_section_offering", "school_id", "section_id", "offering_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_sam_id)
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
    section_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("sections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("student_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    offering_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    term_name: Mapped[str] = mapped_column(String(50), default="Term 1", nullable=False)
    marks_obtained: Mapped[float] = mapped_column(Numeric(6, 2), nullable=False)
    max_marks: Mapped[float] = mapped_column(Numeric(6, 2), default=100.00, nullable=False)
    grade_letter: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    grade_point: Mapped[Optional[float]] = mapped_column(Numeric(4, 2), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )

class StudentTermRemark(Base, SchoolTenantAliasMixin):
    __tablename__ = "student_term_remarks"
    __table_args__ = (
        UniqueConstraint("school_id", "session_id", "section_id", "student_id", "term_name", name="uq_student_term_remarks"),
        Index("idx_str_section_term", "section_id", "term_name"),
        Index("idx_str_student", "student_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_str_id)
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
    section_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("sections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("student_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    teacher_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    term_name: Mapped[str] = mapped_column(String(50), default="Mid-Term", nullable=False)
    remarks: Mapped[str] = mapped_column(String(500), nullable=False)
    parent_acknowledged: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    parent_acknowledged_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledged_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )
