from datetime import date, datetime
import json
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query
from pydantic import BaseModel, Field
from sqlalchemy import and_, select, func, or_, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.teacher.attendance import AttendanceRecordEntry, AttendanceSubmitPayload, save_daily_register
from app.api.v1.teacher.deps import require_teacher
from app.db.base import generate_id
from app.db.session import get_db_session
from app.models.academic import AcademicYear, Class, Section, Subject
from app.models.audit import AuditLog
from app.models.user import User
from app.models.principal import (
    ClassTeacherAssignment,
    SubjectTeacherAssignment,
    TimetableSlot,
    StudentAttendanceRecord,
    StudentAssessmentMark,
)
from app.models.student_lifecycle import StudentProfile, StudentEnrollment
from app.models.portal_extensions import (
    Homework,
    HomeworkSubmission,
    HomeworkStatus,
    SubmissionStatus,
    TeacherProxyAllocation,
    StudentMedicalRecord,
    Notice,
    StaffLeaveRequest,
    StaffLeaveBalance,
    LeaveStatus,
)
from app.services.school_emails import queue_homework

router = APIRouter(prefix="", tags=["Teacher Portal API"])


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
    res = await session.execute(stmt)
    ay = res.scalar_one_or_none()
    if not ay:
        # Fallback to most recent year
        stmt_fallback = select(AcademicYear).where(AcademicYear.school_id == school_id).order_by(AcademicYear.created_at.desc()).limit(1)
        res_fb = await session.execute(stmt_fallback)
        ay = res_fb.scalar_one_or_none()
    return ay


async def verify_teacher_class_access(
    teacher_id: str,
    school_id: str,
    section_id: str,
    session: AsyncSession,
) -> bool:
    """
    Enforces that teacher has academic access (Homeroom, Subject Teacher, or Proxy).
    Used for homework, rosters, marks.
    """
    stmt = text("""
        SELECT 1 FROM (
            SELECT section_id FROM class_teacher_assignments 
            WHERE school_id = :school_id 
              AND teacher_id = :tid 
              AND section_id = :sec_id
            UNION
            SELECT section_id FROM subject_teacher_assignments 
            WHERE school_id = :school_id 
              AND teacher_id = :tid 
              AND section_id = :sec_id
            UNION
            SELECT section_id FROM teacher_proxy_allocations 
            WHERE school_id = :school_id 
              AND substitute_teacher_id = :tid 
              AND section_id = :sec_id 
              AND proxy_date = CURRENT_DATE
        ) AS valid_allocations LIMIT 1;
    """)
    res = await session.scalar(stmt, {
        "school_id": school_id,
        "tid": teacher_id,
        "sec_id": section_id,
    })
    if not res:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Teacher is not allocated to this class/section."
        )
    return True


# -------------------------------------------------------------
# Pydantic Schemas
# -------------------------------------------------------------
class BulkAttendancePayload(BaseModel):
    section_id: str
    attendance_date: str  # YYYY-MM-DD
    attendance_mode: Optional[str] = "DAILY_HOMEROOM"
    records: List[AttendanceRecordEntry]


class MarkEntry(BaseModel):
    student_id: str
    marks_obtained: float
    max_marks: Optional[float] = 100.0
    grade_letter: Optional[str] = None


class BulkMarksPayload(BaseModel):
    section_id: str
    offering_id: str
    term_name: str
    records: List[MarkEntry]


class CreateHomeworkPayload(BaseModel):
    section_id: str
    offering_id: str
    title: str
    description: Optional[str] = None
    due_date: date
    max_marks: Optional[float] = 10.0
    attachment_url: Optional[str] = None


class ApplyLeavePayload(BaseModel):
    leave_type: str  # CASUAL, SICK, EARNED
    start_date: date
    end_date: date
    reason: str


# -------------------------------------------------------------
# Endpoints
# -------------------------------------------------------------

@router.get("/dashboard/summary")
async def get_teacher_dashboard_summary(
    user: Dict[str, Any] = Depends(require_teacher),
    session: AsyncSession = Depends(get_db_session),
):
    teacher_id = user["user_id"]
    school_id = user["school_id"]

    stmt_user = select(User).where(User.id == teacher_id).limit(1)
    res_user = await session.execute(stmt_user)
    user_obj = res_user.scalar_one_or_none()
    teacher_name = (user_obj.name or user_obj.email) if user_obj else "Teacher"

    active_year = await resolve_active_academic_year(session, school_id)
    session_id = active_year.id if active_year else "active"

    # Class Teacher section
    stmt_cta = select(ClassTeacherAssignment).where(
        ClassTeacherAssignment.school_id == school_id,
        ClassTeacherAssignment.teacher_id == teacher_id,
        ClassTeacherAssignment.session_id == session_id,
    ).limit(1)
    res_cta = await session.execute(stmt_cta)
    cta = res_cta.scalar_one_or_none()

    # Subject assignments
    stmt_sta = select(SubjectTeacherAssignment).where(
        SubjectTeacherAssignment.school_id == school_id,
        SubjectTeacherAssignment.teacher_id == teacher_id,
        SubjectTeacherAssignment.session_id == session_id,
    )
    res_sta = await session.execute(stmt_sta)
    stas = res_sta.scalars().all()

    # Active homework
    stmt_hw = select(func.count(Homework.id)).where(
        Homework.school_id == school_id,
        Homework.teacher_id == teacher_id,
        Homework.status == HomeworkStatus.PUBLISHED,
    )
    res_hw = await session.execute(stmt_hw)
    active_homework_count = res_hw.scalar() or 0

    # Today's proxy count
    today_dt = date.today()
    stmt_proxy = select(func.count(TeacherProxyAllocation.id)).where(
        TeacherProxyAllocation.school_id == school_id,
        TeacherProxyAllocation.substitute_teacher_id == teacher_id,
        TeacherProxyAllocation.proxy_date == today_dt,
    )
    res_proxy = await session.execute(stmt_proxy)
    proxy_count = res_proxy.scalar() or 0

    # Circulars count
    stmt_notices = select(func.count(Notice.id)).where(
        Notice.school_id == school_id,
        Notice.is_published == True,
        Notice.published_at <= func.now(),
        or_(Notice.target_audience == "TEACHERS", Notice.target_audience == "ALL"),
    )
    res_notices = await session.execute(stmt_notices)
    unread_notices = res_notices.scalar() or 0

    return {
        "status": "success",
        "data": {
            "teacher_id": teacher_id,
            "teacher_name": teacher_name,
            "school_id": school_id,
            "session_name": active_year.name if active_year else "Active Session",
            "is_class_teacher": cta is not None,
            "homeroom_section_id": cta.section_id if cta else None,
            "assigned_subjects_count": len(stas),
            "active_homework_count": active_homework_count,
            "today_proxy_count": proxy_count,
            "circulars_count": unread_notices,
        },
    }


@router.get("/dashboard/attendance-duty")
async def get_attendance_duty(
    user: Dict[str, Any] = Depends(require_teacher),
    session: AsyncSession = Depends(get_db_session),
):
    teacher_id = user["user_id"]
    school_id = user["school_id"]

    stmt_user = select(User).where(User.id == teacher_id).limit(1)
    res_user = await session.execute(stmt_user)
    user_obj = res_user.scalar_one_or_none()
    teacher_name = (user_obj.name or user_obj.email) if user_obj else "Teacher"

    active_year = await resolve_active_academic_year(session, school_id)
    session_id = active_year.id if active_year else "active"

    stmt_cta = select(ClassTeacherAssignment).where(
        ClassTeacherAssignment.school_id == school_id,
        ClassTeacherAssignment.teacher_id == teacher_id,
        ClassTeacherAssignment.session_id == session_id,
    ).limit(1)
    res_cta = await session.execute(stmt_cta)
    cta = res_cta.scalar_one_or_none()

    if not cta:
        return {
            "status": "success",
            "data": {
                "is_homeroom_teacher": False,
                "homeroom_section": None,
                "attendance_status": "NOT_APPLICABLE",
                "submission_details": None,
            },
        }

    # Query Section & Class name
    sec = await session.get(Section, cta.section_id)
    cls_obj = await session.get(Class, sec.class_id) if sec else None

    # Count enrolled students
    stmt_count = select(func.count(StudentEnrollment.id)).where(
        StudentEnrollment.school_id == school_id,
        StudentEnrollment.section_id == cta.section_id,
        StudentEnrollment.status == "ACTIVE",
    )
    res_count = await session.execute(stmt_count)
    total_students = res_count.scalar() or 0

    # Check today's attendance submission
    today_str = date.today().isoformat()
    stmt_att = select(StudentAttendanceRecord).where(
        StudentAttendanceRecord.school_id == school_id,
        StudentAttendanceRecord.section_id == cta.section_id,
        or_(
            StudentAttendanceRecord.attendance_date == today_str,
            StudentAttendanceRecord.date == date.today(),
        ),
    ).limit(1)
    res_att = await session.execute(stmt_att)
    att_record = res_att.scalar_one_or_none()

    att_status = "SUBMITTED" if att_record else "PENDING"

    return {
        "status": "success",
        "data": {
            "is_homeroom_teacher": True,
            "homeroom_section": {
                "class_id": sec.class_id if sec else None,
                "class_name": cls_obj.name if cls_obj else "Class",
                "section_id": cta.section_id,
                "section_name": sec.name if sec else "Section",
                "total_students": total_students,
            },
            "attendance_status": att_status,
            "date": today_str,
            "submission_details": {
                "recorded_at": att_record.created_at.isoformat() if att_record else None,
            } if att_record else None,
        },
    }


@router.get("/dashboard/schedule-today")
@router.get("/schedule/today")
async def get_dashboard_schedule_today(
    date_param: Optional[str] = Query(None, alias="date"),
    user: Dict[str, Any] = Depends(require_teacher),
    session: AsyncSession = Depends(get_db_session),
):
    teacher_id = user["user_id"]
    school_id = user["school_id"]

    query_date = date.today()
    if date_param:
        try:
            query_date = datetime.strptime(date_param, "%Y-%m-%d").date()
        except Exception:
            pass

    today_wd = query_date.isoweekday()
    day_of_week = today_wd if today_wd <= 6 else 1

    # Regular slots
    stmt_slots = (
        select(TimetableSlot)
        .where(
            TimetableSlot.school_id == school_id,
            TimetableSlot.teacher_id == teacher_id,
            TimetableSlot.day_of_week == day_of_week,
        )
        .order_by(TimetableSlot.period_number.asc())
    )
    res_slots = await session.execute(stmt_slots)
    regular_slots = res_slots.scalars().all()

    # Proxy slots assigned to this teacher for query_date
    stmt_proxies = select(TeacherProxyAllocation).where(
        TeacherProxyAllocation.school_id == school_id,
        TeacherProxyAllocation.substitute_teacher_id == teacher_id,
        TeacherProxyAllocation.proxy_date == query_date,
    )
    res_proxies = await session.execute(stmt_proxies)
    proxies = res_proxies.scalars().all()

    periods_map = {}

    for s in regular_slots:
        sec = await session.get(Section, s.section_id)
        cls_obj = await session.get(Class, sec.class_id) if sec else None
        
        # Check if attendance marked for this section today
        stmt_chk = select(StudentAttendanceRecord.id).where(
            StudentAttendanceRecord.school_id == school_id,
            StudentAttendanceRecord.section_id == s.section_id,
            or_(
                StudentAttendanceRecord.attendance_date == query_date.isoformat(),
                StudentAttendanceRecord.date == query_date,
            ),
        ).limit(1)
        res_chk = await session.scalar(stmt_chk)
        
        periods_map[s.period_number] = {
            "slot_id": s.id,
            "period_number": s.period_number,
            "time_slot": f"{s.start_time or '00:00'} - {s.end_time or '00:00'}",
            "start_time": s.start_time,
            "end_time": s.end_time,
            "class_id": sec.class_id if sec else None,
            "class_name": cls_obj.name if cls_obj else "",
            "section_id": s.section_id,
            "section_name": sec.name if sec else "",
            "subject_name": s.offering_id,
            "room_number": s.room or "TBD",
            "is_proxy": False,
            "proxy_note": None,
            "attendance_status": "SUBMITTED" if res_chk else "PENDING",
        }

    # Overlay proxies
    for p in proxies:
        sec = await session.get(Section, p.section_id)
        cls_obj = await session.get(Class, sec.class_id) if sec else None
        
        periods_map[p.period_number] = {
            "slot_id": p.id,
            "period_number": p.period_number,
            "time_slot": f"Period {p.period_number}",
            "start_time": None,
            "end_time": None,
            "class_id": sec.class_id if sec else None,
            "class_name": cls_obj.name if cls_obj else "",
            "section_id": p.section_id,
            "section_name": sec.name if sec else "",
            "subject_name": "Substitute Cover",
            "room_number": "Assigned Room",
            "is_proxy": True,
            "proxy_note": p.note or "Covering for absent colleague",
            "attendance_status": "PENDING",
        }

    sorted_periods = [periods_map[k] for k in sorted(periods_map.keys())]

    return {
        "status": "success",
        "data": {
            "date": query_date.isoformat(),
            "day_of_week": query_date.strftime("%A").upper(),
            "total_periods_today": len(sorted_periods),
            "periods": sorted_periods,
            "schedule": sorted_periods,
        },
    }


@router.get("/dashboard/assigned-classes")
async def get_assigned_classes(
    user: Dict[str, Any] = Depends(require_teacher),
    session: AsyncSession = Depends(get_db_session),
):
    teacher_id = user["user_id"]
    school_id = user["school_id"]

    stmt_user = select(User).where(User.id == teacher_id).limit(1)
    res_user = await session.execute(stmt_user)
    user_obj = res_user.scalar_one_or_none()
    teacher_name = (user_obj.name or user_obj.email) if user_obj else "Teacher"

    active_year = await resolve_active_academic_year(session, school_id)
    session_id = active_year.id if active_year else "active"

    # Homeroom Section
    stmt_cta = select(ClassTeacherAssignment).where(
        ClassTeacherAssignment.school_id == school_id,
        ClassTeacherAssignment.teacher_id == teacher_id,
        ClassTeacherAssignment.session_id == session_id,
    ).limit(1)
    res_cta = await session.execute(stmt_cta)
    cta = res_cta.scalar_one_or_none()
    homeroom_sec_id = cta.section_id if cta else None

    # Subject allocations
    stmt_sta = select(SubjectTeacherAssignment).where(
        SubjectTeacherAssignment.school_id == school_id,
        SubjectTeacherAssignment.teacher_id == teacher_id,
        SubjectTeacherAssignment.session_id == session_id,
    )
    res_sta = await session.execute(stmt_sta)
    stas = res_sta.scalars().all()

    assigned_classes = []
    seen_sections = set()

    for s in stas:
        sec = await session.get(Section, s.section_id)
        cls_obj = await session.get(Class, sec.class_id) if sec else None
        
        stmt_count = select(func.count(StudentEnrollment.id)).where(
            StudentEnrollment.school_id == school_id,
            StudentEnrollment.section_id == s.section_id,
            StudentEnrollment.status == "ACTIVE",
        )
        res_c = await session.execute(stmt_count)
        student_count = res_c.scalar() or 0

        assigned_classes.append({
            "class_id": sec.class_id if sec else None,
            "class_name": cls_obj.name if cls_obj else "Class",
            "section_id": s.section_id,
            "section_name": sec.name if sec else "Section",
            "subject_id": s.offering_id,
            "subject_name": s.offering_id,
            "is_homeroom": s.section_id == homeroom_sec_id,
            "student_count": student_count,
        })
        seen_sections.add(s.section_id)

    # If homeroom section is not in subject allocations, include it
    if homeroom_sec_id and homeroom_sec_id not in seen_sections:
        sec = await session.get(Section, homeroom_sec_id)
        cls_obj = await session.get(Class, sec.class_id) if sec else None
        stmt_count = select(func.count(StudentEnrollment.id)).where(
            StudentEnrollment.school_id == school_id,
            StudentEnrollment.section_id == homeroom_sec_id,
            StudentEnrollment.status == "ACTIVE",
        )
        res_c = await session.execute(stmt_count)
        student_count = res_c.scalar() or 0

        assigned_classes.insert(0, {
            "class_id": sec.class_id if sec else None,
            "class_name": cls_obj.name if cls_obj else "Class",
            "section_id": homeroom_sec_id,
            "section_name": sec.name if sec else "Section",
            "subject_id": "HOMEROOM",
            "subject_name": "Class Teacher Roster",
            "is_homeroom": True,
            "student_count": student_count,
        })

    return {
        "status": "success",
        "data": {
            "total_assigned_classes": len(assigned_classes),
            "classes": assigned_classes,
        },
    }


@router.get("/dashboard/medical-alerts")
async def get_medical_alerts(
    user: Dict[str, Any] = Depends(require_teacher),
    session: AsyncSession = Depends(get_db_session),
):
    teacher_id = user["user_id"]
    school_id = user["school_id"]

    # Retrieve all allocated sections for this teacher
    stmt_sec = text("""
        SELECT DISTINCT section_id FROM (
            SELECT section_id FROM class_teacher_assignments 
            WHERE school_id = :sid AND teacher_id = :tid
            UNION
            SELECT section_id FROM subject_teacher_assignments 
            WHERE school_id = :sid AND teacher_id = :tid
            UNION
            SELECT section_id FROM teacher_proxy_allocations 
            WHERE school_id = :sid AND substitute_teacher_id = :tid AND proxy_date = CURRENT_DATE
        ) AS my_sections
    """)
    res_sec = await session.execute(stmt_sec, {"sid": school_id, "tid": teacher_id})
    allocated_section_ids = [r[0] for r in res_sec.fetchall()]

    if not allocated_section_ids:
        return {"status": "success", "data": {"total_alerts": 0, "students": []}}

    # Find students with medical alerts enrolled in allocated sections
    stmt = (
        select(StudentProfile, StudentMedicalRecord, Section, Class)
        .join(StudentMedicalRecord, StudentProfile.id == StudentMedicalRecord.student_id)
        .join(StudentEnrollment, StudentProfile.id == StudentEnrollment.student_id)
        .join(Section, StudentEnrollment.section_id == Section.id)
        .join(Class, Section.class_id == Class.id)
        .where(
            StudentMedicalRecord.school_id == school_id,
            StudentEnrollment.section_id.in_(allocated_section_ids),
            StudentEnrollment.status == "ACTIVE",
        )
    )
    res = await session.execute(stmt)
    records = res.all()

    students = []
    for sp, smr, sec, cls_obj in records:
        allergies_list = [a.strip() for a in (smr.allergies or "").split(",") if a.strip()]
        students.append({
            "student_id": sp.id,
            "student_name": sp.full_name or "Student",
            "class_name": f"{cls_obj.name} - {sec.name}",
            "blood_group": smr.blood_group or "Unknown",
            "allergies": allergies_list,
            "critical_notes": smr.critical_notes or "No critical notes.",
            "emergency_contact": smr.emergency_contact or sp.primary_contact_number,
        })

    return {
        "status": "success",
        "data": {
            "total_alerts": len(students),
            "students": students,
        },
    }


@router.get("/dashboard/notices")
async def get_teacher_notices(
    user: Dict[str, Any] = Depends(require_teacher),
    session: AsyncSession = Depends(get_db_session),
):
    school_id = user["school_id"]

    stmt = (
        select(Notice)
        .where(
            Notice.school_id == school_id,
            Notice.is_published == True,
            Notice.published_at <= func.now(),
            or_(Notice.target_audience == "TEACHERS", Notice.target_audience == "ALL"),
        )
        .order_by(Notice.published_at.desc())
        .limit(10)
    )
    res = await session.execute(stmt)
    notices = res.scalars().all()

    return {
        "status": "success",
        "data": {
            "total_notices": len(notices),
            "notices": [
                {
                    "id": n.id,
                    "title": n.title,
                    "content": n.content,
                    "published_at": n.published_at.isoformat(),
                    "target_audience": n.target_audience,
                }
                for n in notices
            ],
        },
    }


@router.get("/dashboard/birthdays")
async def get_classroom_birthdays(
    user: Dict[str, Any] = Depends(require_teacher),
    session: AsyncSession = Depends(get_db_session),
):
    teacher_id = user["user_id"]
    school_id = user["school_id"]

    stmt_sec = text("""
        SELECT DISTINCT section_id FROM (
            SELECT section_id FROM class_teacher_assignments 
            WHERE school_id = :sid AND teacher_id = :tid
            UNION
            SELECT section_id FROM subject_teacher_assignments 
            WHERE school_id = :sid AND teacher_id = :tid
        ) AS my_sections
    """)
    res_sec = await session.execute(stmt_sec, {"sid": school_id, "tid": teacher_id})
    allocated_section_ids = [r[0] for r in res_sec.fetchall()]

    if not allocated_section_ids:
        return {"status": "success", "data": {"total_birthdays": 0, "students": []}}

    today_dt = date.today()
    stmt = (
        select(StudentProfile, Section, Class)
        .join(StudentEnrollment, StudentProfile.id == StudentEnrollment.student_id)
        .join(Section, StudentEnrollment.section_id == Section.id)
        .join(Class, Section.class_id == Class.id)
        .where(
            StudentProfile.school_id == school_id,
            StudentEnrollment.section_id.in_(allocated_section_ids),
            StudentEnrollment.status == "ACTIVE",
            StudentProfile.date_of_birth.isnot(None),
            func.extract("month", StudentProfile.date_of_birth) == today_dt.month,
            func.extract("day", StudentProfile.date_of_birth) == today_dt.day,
        )
    )
    res = await session.execute(stmt)
    birthdays = []
    for sp, sec, cls_obj in res.all():
        birthdays.append({
            "student_id": sp.id,
            "student_name": sp.full_name or "Student",
            "class_name": f"{cls_obj.name} - {sec.name}",
            "gender": sp.gender,
        })

    return {
        "status": "success",
        "data": {
            "total_birthdays": len(birthdays),
            "students": birthdays,
        },
    }


@router.get("/leaves")
async def get_teacher_leaves(
    user: Dict[str, Any] = Depends(require_teacher),
    session: AsyncSession = Depends(get_db_session),
):
    teacher_id = user["user_id"]
    school_id = user["school_id"]

    stmt = (
        select(StaffLeaveRequest)
        .where(
            StaffLeaveRequest.school_id == school_id,
            StaffLeaveRequest.staff_id == teacher_id,
        )
        .order_by(StaffLeaveRequest.created_at.desc())
    )
    res = await session.execute(stmt)
    leaves = res.scalars().all()

    # Query Principal-managed leave balance
    active_year = await resolve_active_academic_year(session, school_id)
    session_id = active_year.id if active_year else "active"

    stmt_bal = select(StaffLeaveBalance).where(
        StaffLeaveBalance.school_id == school_id,
        StaffLeaveBalance.staff_id == teacher_id,
        StaffLeaveBalance.academic_year_id == session_id,
    ).limit(1)
    res_bal = await session.execute(stmt_bal)
    bal = res_bal.scalar_one_or_none()

    casual_rem = (bal.casual_leave_total - bal.casual_leave_used) if bal else 12
    sick_rem = (bal.sick_leave_total - bal.sick_leave_used) if bal else 10
    earned_rem = (bal.earned_leave_total - bal.earned_leave_used) if bal else 15

    return {
        "status": "success",
        "data": {
            "balances": {
                "casual_leave": max(0, casual_rem),
                "sick_leave": max(0, sick_rem),
                "earned_leave": max(0, earned_rem),
                "managed_by": "Principal",
            },
            "requests": [
                {
                    "id": l.id,
                    "leave_type": l.leave_type,
                    "start_date": l.start_date.isoformat(),
                    "end_date": l.end_date.isoformat(),
                    "reason": l.reason,
                    "status": l.status,
                    "reviewer_remarks": l.reviewer_remarks,
                    "created_at": l.created_at.isoformat(),
                }
                for l in leaves
            ],
        },
    }


@router.post("/leaves/apply")
async def apply_teacher_leave(
    payload: ApplyLeavePayload,
    user: Dict[str, Any] = Depends(require_teacher),
    session: AsyncSession = Depends(get_db_session),
):
    teacher_id = user["user_id"]
    school_id = user["school_id"]

    req = StaffLeaveRequest(
        school_id=school_id,
        staff_id=teacher_id,
        leave_type=payload.leave_type,
        start_date=payload.start_date,
        end_date=payload.end_date,
        reason=payload.reason,
        status=LeaveStatus.PENDING,
    )
    session.add(req)
    await session.flush()

    return {
        "status": "success",
        "message": "Leave application submitted successfully.",
        "data": {"request_id": req.id},
    }


@router.get("/roster/section/{section_id}")
async def get_section_roster(
    section_id: str,
    user: Dict[str, Any] = Depends(require_teacher),
    session: AsyncSession = Depends(get_db_session),
):
    teacher_id = user["user_id"]
    school_id = user["school_id"]

    # Strict RBAC Guard
    await verify_teacher_class_access(teacher_id, school_id, section_id, session)

    stmt = (
        select(StudentProfile, StudentEnrollment)
        .join(StudentEnrollment, StudentProfile.id == StudentEnrollment.student_id)
        .where(
            StudentEnrollment.school_id == school_id,
            StudentEnrollment.section_id == section_id,
            StudentEnrollment.status == "ACTIVE",
        )
        .order_by(StudentEnrollment.roll_number.asc(), StudentProfile.full_name.asc())
    )
    res = await session.execute(stmt)
    records = res.all()

    students = []
    for sp, enr in records:
        students.append({
            "student_id": sp.id,
            "admission_number": sp.admission_number,
            "full_name": sp.full_name,
            "roll_number": enr.roll_number,
            "gender": sp.gender,
        })

    return {
        "status": "success",
        "data": {
            "section_id": section_id,
            "total_students": len(students),
            "students": students,
        },
    }


@router.post("/attendance/bulk")
async def save_bulk_attendance(
    payload: BulkAttendancePayload,
    user: Dict[str, Any] = Depends(require_teacher),
    session: AsyncSession = Depends(get_db_session),
):
    await save_daily_register(
        AttendanceSubmitPayload(
            section_id=payload.section_id,
            target_date=payload.attendance_date,
            records=payload.records,
        ),
        session=session,
        teacher=user,
        allow_proxy=True,
    )
    return {"status": "success", "message": f"Attendance recorded for {len(payload.records)} students."}


@router.post("/marks/bulk")
async def save_bulk_marks(
    payload: BulkMarksPayload,
    user: Dict[str, Any] = Depends(require_teacher),
    session: AsyncSession = Depends(get_db_session),
):
    teacher_id = user["user_id"]
    school_id = user["school_id"]

    await verify_teacher_class_access(teacher_id, school_id, payload.section_id, session)

    active_year = await resolve_active_academic_year(session, school_id)
    session_id = active_year.id if active_year else "active"

    # Enforce active-session SubjectTeacherAssignment
    stmt_sta = select(SubjectTeacherAssignment.id).where(
        SubjectTeacherAssignment.school_id == school_id,
        SubjectTeacherAssignment.teacher_id == teacher_id,
        SubjectTeacherAssignment.section_id == payload.section_id,
        SubjectTeacherAssignment.offering_id == payload.offering_id,
        SubjectTeacherAssignment.session_id == session_id,
    ).limit(1)
    res_sta = await session.execute(stmt_sta)
    if not res_sta.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Teacher does not have an active SubjectTeacherAssignment for this subject and section.",
        )

    # Restrict records to actively enrolled section students & check bounds
    stmt_enr = select(StudentEnrollment.student_id).where(
        StudentEnrollment.school_id == school_id,
        StudentEnrollment.section_id == payload.section_id,
        StudentEnrollment.status.in_(["ACTIVE", "ENROLLED"]),
    )
    res_enr = await session.execute(stmt_enr)
    enrolled_student_ids = set(res_enr.scalars().all())

    for rec in payload.records:
        if rec.student_id not in enrolled_student_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Student {rec.student_id} is not actively enrolled in section {payload.section_id}.",
            )
        max_m = rec.max_marks if rec.max_marks is not None else 100.0
        if rec.marks_obtained is not None:
            if rec.marks_obtained < 0 or rec.marks_obtained > max_m:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Marks obtained ({rec.marks_obtained}) must be between 0 and max marks ({max_m}).",
                )

        stmt_exist = select(StudentAssessmentMark).where(
            StudentAssessmentMark.school_id == school_id,
            StudentAssessmentMark.session_id == session_id,
            StudentAssessmentMark.section_id == payload.section_id,
            StudentAssessmentMark.offering_id == payload.offering_id,
            StudentAssessmentMark.student_id == rec.student_id,
            StudentAssessmentMark.term_name == payload.term_name,
        ).limit(1)
        res_exist = await session.execute(stmt_exist)
        exist = res_exist.scalar_one_or_none()

        if exist:
            exist.marks_obtained = rec.marks_obtained
            exist.max_marks = rec.max_marks or 100.0
            exist.grade_letter = rec.grade_letter
            exist.updated_at = datetime.utcnow()
        else:
            new_mark = StudentAssessmentMark(
                school_id=school_id,
                session_id=session_id,
                section_id=payload.section_id,
                student_id=rec.student_id,
                offering_id=payload.offering_id,
                term_name=payload.term_name,
                marks_obtained=rec.marks_obtained,
                max_marks=rec.max_marks or 100.0,
                grade_letter=rec.grade_letter,
            )
            session.add(new_mark)

    audit = AuditLog(
        id=generate_id("aud"),
        school_id=school_id,
        actor_user_id=teacher_id,
        action="TEACHER_RECORDED_BULK_MARKS",
        target_type="student_assessment_mark",
        target_id=payload.section_id,
        details=json.dumps({
            "section_id": payload.section_id,
            "offering_id": payload.offering_id,
            "term_name": payload.term_name,
            "student_count": len(payload.records),
        }),
        created_at=datetime.utcnow(),
    )
    session.add(audit)

    await session.flush()
    return {"status": "success", "message": f"Marks recorded for {len(payload.records)} students."}


@router.post("/homework")
async def create_homework(
    payload: CreateHomeworkPayload,
    user: Dict[str, Any] = Depends(require_teacher),
    session: AsyncSession = Depends(get_db_session),
):
    teacher_id = user["user_id"]
    school_id = user["school_id"]

    await verify_teacher_class_access(teacher_id, school_id, payload.section_id, session)

    active_year = await resolve_active_academic_year(session, school_id)
    session_id = active_year.id if active_year else "active"

    # Enforce active-session SubjectTeacherAssignment
    stmt_sta = select(SubjectTeacherAssignment.id).where(
        SubjectTeacherAssignment.school_id == school_id,
        SubjectTeacherAssignment.teacher_id == teacher_id,
        SubjectTeacherAssignment.section_id == payload.section_id,
        SubjectTeacherAssignment.offering_id == payload.offering_id,
        SubjectTeacherAssignment.session_id == session_id,
    ).limit(1)
    res_sta = await session.execute(stmt_sta)
    if not res_sta.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Teacher does not have an active SubjectTeacherAssignment for this subject and section.",
        )

    hw = Homework(
        school_id=school_id,
        session_id=session_id,
        section_id=payload.section_id,
        offering_id=payload.offering_id,
        teacher_id=teacher_id,
        title=payload.title,
        description=payload.description,
        due_date=payload.due_date,
        max_marks=payload.max_marks or 10.0,
        status=HomeworkStatus.PUBLISHED,
        attachment_url=payload.attachment_url,
    )
    session.add(hw)
    await session.flush()  # generates hw.id, which the audit entry requires
    await queue_homework(session, hw, "HOMEWORK_ASSIGNED", teacher_id)

    audit = AuditLog(
        id=generate_id("aud"),
        school_id=school_id,
        actor_user_id=teacher_id,
        action="TEACHER_CREATED_HOMEWORK",
        target_type="homework_assignment",
        target_id=hw.id,
        details=json.dumps({
            "section_id": payload.section_id,
            "offering_id": payload.offering_id,
            "homework_id": hw.id,
            "title": hw.title,
        }),
        created_at=datetime.utcnow(),
    )
    session.add(audit)

    await session.flush()

    return {"status": "success", "data": {"homework_id": hw.id, "title": hw.title}}
