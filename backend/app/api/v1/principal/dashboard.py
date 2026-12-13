from datetime import datetime
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import distinct, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.principal.deps import require_principal
from app.db.session import get_db_session
from app.middleware.tenant import get_current_school_id
from app.models.academic import AcademicYear, Class, Section
from app.models.audit import AuditLog
from app.models.principal import (
    ClassTeacherAssignment,
    StudentAssessmentMark,
    StudentAttendanceRecord,
    SubjectTeacherAssignment,
    TimetableSlot,
)
from app.models.student_lifecycle import StudentEnrollment, StudentProfile
from app.models.teacher_lifecycle import TeacherEmployment
from app.models.user import User
from app.services.school_branding import get_school_profile

router = APIRouter(prefix="/dashboard", tags=["Principal Dashboard"])


@router.get("/stats")
async def get_principal_dashboard_stats(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    principal_ctx: Dict[str, Any] = Depends(require_principal),
):
    school_id = principal_ctx.get("school_id") or get_current_school_id() or "sch-main"

    # 1. Resolve active session
    ay_stmt = (
        select(AcademicYear)
        .where(
            AcademicYear.school_id == school_id,
            or_(AcademicYear.is_active == True, AcademicYear.status == "ACTIVE"),
        )
        .order_by(AcademicYear.created_at.desc())
        .limit(1)
    )
    ay_res = await session.execute(ay_stmt)
    active_ay = ay_res.scalar_one_or_none()
    session_id = active_ay.id if active_ay else "ay-2026-2027"
    session_name = active_ay.name if active_ay else "2026-2027"

    # 2. Counts: Students, Teachers, Classes, Sections
    students_count = (
        await session.scalar(
            select(func.count(distinct(StudentProfile.id)))
            .where(
                StudentProfile.school_id == school_id,
                StudentProfile.is_graduated == False,
            )
        )
    ) or 0

    teachers_count = (
        await session.scalar(
            select(func.count(distinct(TeacherEmployment.id)))
            .where(
                TeacherEmployment.school_id == school_id,
                TeacherEmployment.employment_status == "ACTIVE",
            )
        )
    ) or 0

    classes_count = (
        await session.scalar(
            select(func.count(Class.id))
            .where(
                Class.school_id == school_id,
                Class.is_active == True,
            )
        )
    ) or 0

    sections_count = (
        await session.scalar(
            select(func.count(Section.id))
            .where(
                Section.school_id == school_id,
                Section.is_active == True,
            )
        )
    ) or 0

    # 3. Allocation Readiness: Class Teachers & Timetable Slots
    assigned_class_teachers_count = (
        await session.scalar(
            select(func.count(distinct(ClassTeacherAssignment.section_id)))
            .where(
                ClassTeacherAssignment.school_id == school_id,
                ClassTeacherAssignment.session_id == session_id,
            )
        )
    ) or 0

    timetable_slots_count = (
        await session.scalar(
            select(func.count(TimetableSlot.id))
            .where(
                TimetableSlot.school_id == school_id,
                TimetableSlot.session_id == session_id,
            )
        )
    ) or 0

    # 4. Overall Attendance Average (%)
    att_total = (
        await session.scalar(
            select(func.count(StudentAttendanceRecord.id))
            .where(
                StudentAttendanceRecord.school_id == school_id,
                or_(
                    StudentAttendanceRecord.session_id == session_id,
                    StudentAttendanceRecord.academic_year_id == session_id,
                ),
            )
        )
    ) or 0

    att_present = (
        await session.scalar(
            select(func.sum(StudentAttendanceRecord.attendance_credit))
            .where(
                StudentAttendanceRecord.school_id == school_id,
                or_(
                    StudentAttendanceRecord.session_id == session_id,
                    StudentAttendanceRecord.academic_year_id == session_id,
                ),
                StudentAttendanceRecord.status == "PRESENT",
            )
        )
    ) or 0.0

    attendance_average_pct = round((float(att_present) / float(att_total)) * 100.0, 1) if att_total > 0 else 0.0

    # 5. Overall Academic Exam Performance Average (%)
    perf_avg = (
        await session.scalar(
            select(func.avg((StudentAssessmentMark.marks_obtained / StudentAssessmentMark.max_marks) * 100.0))
            .where(
                StudentAssessmentMark.school_id == school_id,
                StudentAssessmentMark.session_id == session_id,
            )
        )
    )
    performance_average_pct = round(float(perf_avg), 1) if perf_avg is not None else 0.0

    # 6. Sections Status Breakdown (All active classes & sections)
    sec_query = (
        select(
            Section.id.label("section_id"),
            Section.name.label("section_name"),
            Class.id.label("class_id"),
            Class.name.label("class_name"),
            Class.order_index,
            User.id.label("teacher_id"),
            User.name.label("teacher_name"),
            func.count(distinct(StudentEnrollment.student_id)).label("enrolled_students"),
        )
        .join(Class, Section.class_id == Class.id)
        .outerjoin(
            ClassTeacherAssignment,
            (ClassTeacherAssignment.section_id == Section.id)
            & (ClassTeacherAssignment.session_id == session_id),
        )
        .outerjoin(User, ClassTeacherAssignment.teacher_id == User.id)
        .outerjoin(
            StudentEnrollment,
            (StudentEnrollment.section_id == Section.id)
            & (StudentEnrollment.academic_year_id == session_id)
            & (StudentEnrollment.status == "ACTIVE"),
        )
        .where(
            Section.school_id == school_id,
            Section.is_active == True,
            Class.is_active == True,
        )
        .group_by(
            Section.id,
            Section.name,
            Class.id,
            Class.name,
            Class.order_index,
            User.id,
            User.name,
        )
        .order_by(Class.order_index.asc(), Section.name.asc())
    )
    sec_rows = (await session.execute(sec_query)).fetchall()

    section_breakdown = [
        {
            "class_id": row.class_id,
            "class_name": row.class_name,
            "section_id": row.section_id,
            "section_name": row.section_name,
            "class_teacher_id": row.teacher_id,
            "class_teacher_name": row.teacher_name or "Unassigned",
            "is_assigned": row.teacher_id is not None,
            "enrolled_students": row.enrolled_students,
        }
        for row in sec_rows
    ]

    # 7. Recent Audit Log Events
    audit_stmt = (
        select(AuditLog)
        .where(AuditLog.school_id == school_id)
        .order_by(AuditLog.created_at.desc())
        .limit(8)
    )
    audit_rows = (await session.execute(audit_stmt)).scalars().all()
    recent_audits = [
        {
            "id": a.id,
            "action": a.action,
            "target_type": a.target_type,
            "target_id": a.target_id,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in audit_rows
    ]

    school_profile = await get_school_profile(session, school_id)

    return {
        "status": "ok",
        "school_profile": school_profile,
        "academic_session": {
            "id": session_id,
            "name": session_name,
        },
        "kpis": {
            "students": students_count,
            "teachers": teachers_count,
            "classes": classes_count,
            "sections": sections_count,
            "sections_with_class_teacher": assigned_class_teachers_count,
            "total_sections": sections_count,
            "class_teacher_allocation_rate": round(
                (assigned_class_teachers_count / sections_count) * 100.0, 1
            )
            if sections_count > 0
            else 0.0,
            "timetable_slots_scheduled": timetable_slots_count,
            "overall_attendance_average_pct": attendance_average_pct,
            "overall_performance_average_pct": performance_average_pct,
        },
        "section_breakdown": section_breakdown,
        "recent_audits": recent_audits,
    }
