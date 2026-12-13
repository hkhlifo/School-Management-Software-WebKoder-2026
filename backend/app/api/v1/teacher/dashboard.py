from datetime import date, datetime
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import distinct, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.teacher.deps import require_teacher
from app.db.session import get_db_session
from app.models.academic import AcademicYear, Class, Section, Subject
from app.models.principal import (
    ClassTeacherAssignment,
    StudentAttendanceRecord,
    SubjectTeacherAssignment,
    TimetableSlot,
)
from app.models.student_lifecycle import StudentEnrollment

router = APIRouter(prefix="/dashboard", tags=["Teacher Dashboard Telemetry"])


async def resolve_active_academic_year(session: AsyncSession, school_id: str) -> Optional[AcademicYear]:
    stmt = (
        select(AcademicYear)
        .where(
            AcademicYear.school_id == school_id,
            AcademicYear.status == "ACTIVE",
        )
        .order_by(AcademicYear.created_at.desc())
        .limit(1)
    )
    ay = (await session.execute(stmt)).scalar_one_or_none()
    if not ay:
        stmt_fb = (
            select(AcademicYear)
            .where(AcademicYear.school_id == school_id)
            .order_by(AcademicYear.created_at.desc())
            .limit(1)
        )
        ay = (await session.execute(stmt_fb)).scalar_one_or_none()
    return ay


@router.get("/stats")
async def get_teacher_dashboard_stats(
    day_of_week: Optional[int] = Query(None, ge=1, le=6),
    caller: Dict[str, Any] = Depends(require_teacher),
    session: AsyncSession = Depends(get_db_session),
):
    user_id = caller["user_id"]
    school_id = caller.get("school_id") or "sch-main"

    ay = await resolve_active_academic_year(session, school_id)
    session_id = ay.id if ay else None
    session_name = ay.name if (ay and ay.name) else "2026-2027"

    # 1. Class Teacher Scope
    cta_stmt = (
        select(
            ClassTeacherAssignment.section_id,
            Section.name.label("section_name"),
            Class.id.label("class_id"),
            Class.name.label("class_name"),
        )
        .join(Section, ClassTeacherAssignment.section_id == Section.id)
        .join(Class, Section.class_id == Class.id)
        .where(
            ClassTeacherAssignment.school_id == school_id,
            ClassTeacherAssignment.teacher_id == user_id,
        )
    )
    if session_id:
        cta_stmt = cta_stmt.where(ClassTeacherAssignment.session_id == session_id)

    cta_row = (await session.execute(cta_stmt)).first()

    is_class_teacher = False
    class_teacher_section = None
    today_attendance_status = None
    all_assigned_section_ids = set()

    if cta_row:
        is_class_teacher = True
        all_assigned_section_ids.add(cta_row.section_id)

        # Count enrolled students in homeroom section
        count_stmt = select(func.count(StudentEnrollment.id)).where(
            StudentEnrollment.section_id == cta_row.section_id,
            StudentEnrollment.school_id == school_id,
            StudentEnrollment.enrollment_status == "ACTIVE",
        )
        homeroom_students_count = (await session.execute(count_stmt)).scalar() or 0

        class_teacher_section = {
            "section_id": cta_row.section_id,
            "section_name": cta_row.section_name,
            "class_id": cta_row.class_id,
            "class_name": cta_row.class_name,
            "student_count": homeroom_students_count,
        }

        # Check today's attendance in homeroom section
        today = date.today()
        today_iso = today.isoformat()
        att_stmt = select(StudentAttendanceRecord).where(
            StudentAttendanceRecord.school_id == school_id,
            StudentAttendanceRecord.section_id == cta_row.section_id,
            or_(
                StudentAttendanceRecord.date == today,
                StudentAttendanceRecord.attendance_date == today_iso,
            ),
        )
        att_records = (await session.execute(att_stmt)).scalars().all()

        if att_records:
            present_cnt = sum(1 for r in att_records if r.status in ("PRESENT", "LATE", "HALF_DAY"))
            absent_cnt = sum(1 for r in att_records if r.status == "ABSENT")
            today_attendance_status = {
                "is_submitted": True,
                "present_count": present_cnt,
                "absent_count": absent_cnt,
                "total_students": len(att_records),
            }
        else:
            today_attendance_status = {
                "is_submitted": False,
                "present_count": 0,
                "absent_count": 0,
                "total_students": homeroom_students_count,
            }

    # 2. Subject Teacher Section IDs
    sta_stmt = select(SubjectTeacherAssignment.section_id).where(
        SubjectTeacherAssignment.school_id == school_id,
        SubjectTeacherAssignment.teacher_id == user_id,
    )
    if session_id:
        sta_stmt = sta_stmt.where(SubjectTeacherAssignment.session_id == session_id)
    sta_section_ids = (await session.execute(sta_stmt)).scalars().all()
    all_assigned_section_ids.update(sta_section_ids)

    total_assigned_sections = len(all_assigned_section_ids)

    # 3. Total Unique Students Taught across all assigned sections
    total_students_taught = 0
    if all_assigned_section_ids:
        stu_taught_stmt = select(func.count(distinct(StudentEnrollment.student_id))).where(
            StudentEnrollment.section_id.in_(list(all_assigned_section_ids)),
            StudentEnrollment.school_id == school_id,
            StudentEnrollment.enrollment_status == "ACTIVE",
        )
        total_students_taught = (await session.execute(stu_taught_stmt)).scalar() or 0

    # 4. Weekly Periods Count from timetable_slots
    tts_weekly_stmt = select(func.count(TimetableSlot.id)).where(
        TimetableSlot.school_id == school_id,
        TimetableSlot.teacher_id == user_id,
    )
    if session_id:
        tts_weekly_stmt = tts_weekly_stmt.where(TimetableSlot.session_id == session_id)
    weekly_periods_count = (await session.execute(tts_weekly_stmt)).scalar() or 0

    # 5. Today's Periods & Schedule
    target_day = day_of_week
    if target_day is None:
        raw_wd = date.today().isoweekday()
        target_day = raw_wd if raw_wd <= 6 else 1

    subj_rows = (await session.execute(select(Subject.id, Subject.name, Subject.code))).fetchall()
    subj_map = {sr.id: (sr.name, sr.code) for sr in subj_rows}

    today_slots_stmt = (
        select(
            TimetableSlot.id.label("slot_id"),
            TimetableSlot.period_number,
            TimetableSlot.day_of_week,
            TimetableSlot.offering_id,
            TimetableSlot.room,
            TimetableSlot.start_time,
            TimetableSlot.end_time,
            Section.id.label("section_id"),
            Section.name.label("section_name"),
            Class.id.label("class_id"),
            Class.name.label("class_name"),
        )
        .join(Section, TimetableSlot.section_id == Section.id)
        .join(Class, Section.class_id == Class.id)
        .where(
            TimetableSlot.school_id == school_id,
            TimetableSlot.teacher_id == user_id,
            TimetableSlot.day_of_week == target_day,
        )
        .order_by(TimetableSlot.period_number.asc())
    )
    if session_id:
        today_slots_stmt = today_slots_stmt.where(TimetableSlot.session_id == session_id)

    today_slot_rows = (await session.execute(today_slots_stmt)).fetchall()

    today_schedule = []
    for r in today_slot_rows:
        s_info = subj_map.get(r.offering_id, (r.offering_id.replace("sub-", "").title(), "GEN"))
        today_schedule.append({
            "slot_id": r.slot_id,
            "period_number": r.period_number,
            "day_of_week": r.day_of_week,
            "class_name": r.class_name,
            "section_name": r.section_name,
            "section_id": r.section_id,
            "subject_name": s_info[0],
            "subject_code": s_info[1],
            "room": r.room or "Room 101",
            "start_time": r.start_time or f"Period {r.period_number}",
            "end_time": r.end_time or "",
        })

    today_periods_count = len(today_schedule)

    payload = {
        "active_session": session_name,
        "is_class_teacher": is_class_teacher,
        "class_teacher_section": class_teacher_section,
        "today_attendance_status": today_attendance_status,
        "total_assigned_sections": total_assigned_sections,
        "total_students_taught": total_students_taught,
        "weekly_periods_count": weekly_periods_count,
        "today_periods_count": today_periods_count,
        "today_schedule": today_schedule,
    }

    return {
        "status": "success",
        "data": payload,
        **payload,
    }
