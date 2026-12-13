from typing import Any, Dict, List, Optional
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.parent.deps import require_parent, validate_parent_of_student
from app.db.session import get_db_session
from app.models.academic import AcademicYear, Class, ClassSubject, Section, Subject
from app.models.principal import (
    ClassTeacherAssignment,
    SubjectTeacherAssignment,
    TimetableSlot,
)
from app.models.student_lifecycle import StudentEnrollment, StudentProfile
from app.models.user import User

router = APIRouter(prefix="/timetable", tags=["Parent Ward Timetable"])

DAY_MAP = {
    1: "MONDAY",
    2: "TUESDAY",
    3: "WEDNESDAY",
    4: "THURSDAY",
    5: "FRIDAY",
    6: "SATURDAY",
}

DEFAULT_PERIOD_TIMINGS = {
    1: ("08:30", "09:15"),
    2: ("09:15", "10:00"),
    3: ("10:15", "11:00"),
    4: ("11:00", "11:45"),
    5: ("12:30", "13:15"),
    6: ("13:15", "14:00"),
    7: ("14:15", "15:00"),
    8: ("15:00", "15:45"),
}


@router.get("")
async def get_parent_ward_timetable(
    student_id: str = Query(..., description="Target ward student ID"),
    current_user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
):
    sid = str(student_id)
    # 1. Enforce IDOR and custody guard: must be actively linked to parent
    await validate_parent_of_student(sid, current_user, session)

    sp = await session.get(StudentProfile, sid)
    if not sp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student profile not found.",
        )

    # 2. Resolve Active Enrollment in 2026-2027 (or active academic year)
    stmt_enr = (
        select(StudentEnrollment, AcademicYear, Class, Section)
        .join(AcademicYear, StudentEnrollment.academic_year_id == AcademicYear.id)
        .join(Class, StudentEnrollment.class_id == Class.id)
        .outerjoin(Section, StudentEnrollment.section_id == Section.id)
        .where(
            StudentEnrollment.student_id == sp.id,
            or_(
                AcademicYear.status == "ACTIVE",
                AcademicYear.name == "2026-2027",
            ),
        )
        .order_by(StudentEnrollment.created_at.desc())
        .limit(1)
    )
    enr_row = (await session.execute(stmt_enr)).first()

    if not enr_row:
        stmt_fb = (
            select(StudentEnrollment, AcademicYear, Class, Section)
            .join(AcademicYear, StudentEnrollment.academic_year_id == AcademicYear.id)
            .join(Class, StudentEnrollment.class_id == Class.id)
            .outerjoin(Section, StudentEnrollment.section_id == Section.id)
            .where(StudentEnrollment.student_id == sp.id)
            .order_by(StudentEnrollment.created_at.desc())
            .limit(1)
        )
        enr_row = (await session.execute(stmt_fb)).first()

    if not enr_row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active enrollment record not found for student.",
        )

    enr, ay, cls, sec = enr_row
    section_id = sec.id if sec else None
    class_id = cls.id if cls else None
    session_id = ay.id if ay else None

    if not section_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Student is not assigned to a section.",
        )

    # 3. Class Teacher / Homeroom
    homeroom_teacher: Optional[Dict[str, Any]] = None
    stmt_cta = (
        select(ClassTeacherAssignment, User)
        .join(User, ClassTeacherAssignment.teacher_id == User.id)
        .where(ClassTeacherAssignment.section_id == section_id)
    )
    if session_id:
        stmt_cta = stmt_cta.where(ClassTeacherAssignment.session_id == session_id)
    cta_row = (await session.execute(stmt_cta)).first()
    if cta_row:
        _, tch = cta_row
        homeroom_teacher = {
            "teacher_id": str(tch.id),
            "teacher_name": tch.name,
            "email": tch.email,
        }

    # 4. Query Timetable Slots for the section
    stmt_slots = (
        select(TimetableSlot, Subject, User)
        .outerjoin(Subject, TimetableSlot.offering_id == Subject.id)
        .outerjoin(User, TimetableSlot.teacher_id == User.id)
        .where(TimetableSlot.section_id == section_id)
    )
    if session_id:
        stmt_slots = stmt_slots.where(TimetableSlot.session_id == session_id)

    slot_rows = (await session.execute(stmt_slots)).all()

    # Pre-organize by day (1..6) and period (1..8)
    slots_by_day_period: Dict[int, Dict[int, Any]] = {d: {} for d in range(1, 7)}
    for sl, sb, tch in slot_rows:
        d = sl.day_of_week
        p = sl.period_number
        if 1 <= d <= 6 and 1 <= p <= 8:
            slots_by_day_period[d][p] = (sl, sb, tch)

    # Build 6-day x 8-period conflict-free weekly schedule grid
    grid: Dict[str, Dict[str, Optional[Dict[str, Any]]]] = {}
    for day_num in range(1, 7):
        day_str = DAY_MAP[day_num]
        grid[day_str] = {}
        for p_num in range(1, 9):
            timing = DEFAULT_PERIOD_TIMINGS.get(p_num, ("00:00", "00:00"))
            if p_num in slots_by_day_period[day_num]:
                sl, sb, tch = slots_by_day_period[day_num][p_num]
                subject_name = sb.name if sb else (sl.offering_id.replace("sub-", "").title() if sl.offering_id else "Class")
                grid[day_str][str(p_num)] = {
                    "slot_id": str(sl.id),
                    "period_number": p_num,
                    "start_time": sl.start_time or timing[0],
                    "end_time": sl.end_time or timing[1],
                    "subject_id": str(sb.id) if sb else sl.offering_id,
                    "subject_name": subject_name,
                    "subject_code": sb.code if sb else None,
                    "teacher_id": str(tch.id) if tch else sl.teacher_id,
                    "teacher_name": tch.name if tch else (sl.teacher_id if sl.teacher_id else None),
                    "room_number": sl.room,
                }
            else:
                grid[day_str][str(p_num)] = None

    # 5. Subject Roster for Section
    stmt_cs = (
        select(ClassSubject, Subject)
        .join(Subject, ClassSubject.subject_id == Subject.id)
        .where(ClassSubject.class_id == class_id)
        .order_by(Subject.name.asc())
    )
    cs_rows = (await session.execute(stmt_cs)).all()

    stmt_sta = (
        select(SubjectTeacherAssignment, User)
        .join(User, SubjectTeacherAssignment.teacher_id == User.id)
        .where(SubjectTeacherAssignment.section_id == section_id)
    )
    if session_id:
        stmt_sta = stmt_sta.where(SubjectTeacherAssignment.session_id == session_id)
    sta_rows = (await session.execute(stmt_sta)).all()
    teacher_by_subject: Dict[str, User] = {sta.offering_id: tch for sta, tch in sta_rows}

    subjects_roster = []
    for cs, sb in cs_rows:
        assigned_tch = teacher_by_subject.get(sb.id)
        subjects_roster.append({
            "subject_id": str(sb.id),
            "subject_name": sb.name,
            "subject_code": sb.code,
            "teacher_name": assigned_tch.name if assigned_tch else None,
            "teacher_email": assigned_tch.email if assigned_tch else None,
        })

    return {
        "status": "success",
        "student_id": sp.id,
        "student_name": sp.full_name,
        "admission_number": sp.admission_number,
        "academic_year": ay.name if ay else "2026-2027",
        "class_id": str(cls.id) if cls else None,
        "class_name": cls.name if cls else None,
        "section_id": str(sec.id) if sec else None,
        "section_name": sec.name if sec else None,
        "homeroom_teacher": homeroom_teacher,
        "schedule": grid,
        "grid": grid,
        "subjects": subjects_roster,
        "data": {
            "student_id": sp.id,
            "student_name": sp.full_name,
            "class_name": cls.name if cls else None,
            "section_name": sec.name if sec else None,
            "homeroom_teacher": homeroom_teacher,
            "schedule": grid,
            "grid": grid,
            "subjects": subjects_roster,
        },
    }
