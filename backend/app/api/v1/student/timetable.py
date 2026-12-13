from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.student.deps import require_student
from app.db.session import get_db_session
from app.models.academic import AcademicYear, Class, ClassSubject, Section, Subject
from app.models.principal import (
    ClassTeacherAssignment,
    SubjectTeacherAssignment,
    TimetableSlot,
)
from app.models.student_lifecycle import StudentEnrollment, StudentProfile
from app.models.user import User

router = APIRouter(prefix="/timetable", tags=["Student Timetable"])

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
async def get_student_timetable(
    caller: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
):
    user_id = caller["user_id"]
    user = await session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Student user not found.")

    # 1. Resolve Profile & Active Enrollment
    stmt_sp = select(StudentProfile).where(StudentProfile.user_id == user_id).limit(1)
    sp = (await session.execute(stmt_sp)).scalar_one_or_none()
    if not sp:
        raise HTTPException(status_code=404, detail="Student profile not found.")

    # Active session
    stmt_year = (
        select(AcademicYear)
        .where(AcademicYear.status == "ACTIVE")
        .order_by(AcademicYear.start_date.desc())
        .limit(1)
    )
    active_year = (await session.execute(stmt_year)).scalar_one_or_none()

    stmt_enr = (
        select(StudentEnrollment)
        .where(
            StudentEnrollment.student_id == sp.id,
            StudentEnrollment.status.in_(["ACTIVE", "PROMOTED", "ENROLLED"]),
        )
    )
    if active_year:
        stmt_enr = stmt_enr.where(StudentEnrollment.academic_year_id == active_year.id)
    stmt_enr = stmt_enr.order_by(StudentEnrollment.created_at.desc()).limit(1)
    enr = (await session.execute(stmt_enr)).scalar_one_or_none()

    if not enr:
        raise HTTPException(
            status_code=404,
            detail="Active enrollment record not found for student in current session.",
        )

    section_id = enr.section_id
    class_id = enr.class_id
    session_id = enr.academic_year_id

    # 2. Section, Class, Session Details
    sec = await session.get(Section, section_id)
    cls = await session.get(Class, class_id)
    sess_obj = await session.get(AcademicYear, session_id) if session_id else None

    # 3. Homeroom Teacher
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
            "teacher_id": tch.id,
            "teacher_name": tch.name,
            "email": tch.email,
        }

    # 4. Fetch Timetable Slots for Section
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
    weekly_subject_periods: Dict[str, int] = {}

    for sl, sb, tch in slot_rows:
        d = sl.day_of_week
        p = sl.period_number
        if 1 <= d <= 6 and 1 <= p <= 8:
            slots_by_day_period[d][p] = (sl, sb, tch)
        subj_key = sb.id if sb else sl.offering_id
        if subj_key:
            weekly_subject_periods[subj_key] = weekly_subject_periods.get(subj_key, 0) + 1

    # Build Grid
    grid: Dict[str, Dict[int, Optional[Dict[str, Any]]]] = {}
    for day_num in range(1, 7):
        day_str = DAY_MAP[day_num]
        grid[day_str] = {}
        for p_num in range(1, 9):
            timing = DEFAULT_PERIOD_TIMINGS.get(p_num, ("00:00", "00:00"))
            if p_num in slots_by_day_period[day_num]:
                sl, sb, tch = slots_by_day_period[day_num][p_num]
                grid[day_str][p_num] = {
                    "slot_id": sl.id,
                    "period_number": p_num,
                    "start_time": sl.start_time or timing[0],
                    "end_time": sl.end_time or timing[1],
                    "subject_id": sb.id if sb else sl.offering_id,
                    "subject_name": sb.name if sb else (sl.offering_id.replace("sub-", "").title() if sl.offering_id else "Class"),
                    "subject_code": sb.code if sb else None,
                    "teacher_id": tch.id if tch else sl.teacher_id,
                    "teacher_name": tch.name if tch else (sl.teacher_id if sl.teacher_id else None),
                    "room_number": sl.room,
                }
            else:
                grid[day_str][p_num] = None

    # 5. Subject Faculty Roster (Inherited Class Subjects + Assigned Faculty + Weekly Periods)
    stmt_cs = (
        select(ClassSubject, Subject)
        .join(Subject, ClassSubject.subject_id == Subject.id)
        .where(ClassSubject.class_id == class_id)
        .order_by(Subject.name.asc())
    )
    cs_rows = (await session.execute(stmt_cs)).all()

    # Get Assigned Faculty for Section
    stmt_sta = (
        select(SubjectTeacherAssignment, User)
        .join(User, SubjectTeacherAssignment.teacher_id == User.id)
        .where(SubjectTeacherAssignment.section_id == section_id)
    )
    if session_id:
        stmt_sta = stmt_sta.where(SubjectTeacherAssignment.session_id == session_id)
    sta_rows = (await session.execute(stmt_sta)).all()
    teacher_by_subject: Dict[str, User] = {}
    for sta, tch in sta_rows:
        teacher_by_subject[sta.offering_id] = tch

    subject_faculty_roster: List[Dict[str, Any]] = []
    seen_subjects = set()

    for cs, sb in cs_rows:
        seen_subjects.add(sb.id)
        tch_user = teacher_by_subject.get(sb.id)
        weekly_count = weekly_subject_periods.get(sb.id, 0)
        subject_faculty_roster.append({
            "subject_id": sb.id,
            "subject_name": sb.name,
            "subject_code": sb.code,
            "teacher_id": tch_user.id if tch_user else None,
            "teacher_name": tch_user.name if tch_user else None,
            "weekly_periods_count": weekly_count,
        })

    # Include any subjects scheduled in timetable slots not in class_subjects
    for subj_key, count in weekly_subject_periods.items():
        if subj_key not in seen_subjects:
            sb = await session.get(Subject, subj_key)
            tch_user = teacher_by_subject.get(subj_key)
            subject_faculty_roster.append({
                "subject_id": sb.id if sb else subj_key,
                "subject_name": sb.name if sb else subj_key.replace("sub-", "").title(),
                "subject_code": sb.code if sb else None,
                "teacher_id": tch_user.id if tch_user else None,
                "teacher_name": tch_user.name if tch_user else None,
                "weekly_periods_count": count,
            })

    return {
        "section_id": section_id,
        "section_name": sec.name if sec else "Section",
        "class_id": class_id,
        "class_name": cls.name if cls else "Class",
        "session_id": session_id,
        "session_name": sess_obj.name if sess_obj else "Academic Session",
        "homeroom_teacher": homeroom_teacher,
        "grid": grid,
        "subject_faculty_roster": subject_faculty_roster,
    }
