import json
import calendar
import math
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select, func, or_, text, case
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.teacher.deps import require_teacher
from app.db.base import generate_id
from app.db.session import get_db_session
from app.middleware.tenant import get_current_school_id
from app.models.academic import AcademicYear, Class, Section
from app.models.audit import AuditLog
from app.models.portal_extensions import TeacherProxyAllocation
from app.models.principal import (
    ClassTeacherAssignment,
    SubjectTeacherAssignment,
    AttendanceSession,
    StudentAttendanceRecord,
)
from app.models.student_lifecycle import (
    StudentProfile,
    StudentEnrollment,
    GuardianProfile,
    GuardianRelationship,
)
from app.models.user import User
from app.services.attendance_absence_notifications import enqueue_absences
from app.services.attendance_register import (
    ATTENDANCE_CREDIT, get_register, get_register_records, get_roster, lock_register, parse_register_date,
)
from app.services.school_emails import queue_fanout

router = APIRouter(prefix="", tags=["Teacher Portal - Attendance Register"])


class AttendanceRecordEntry(BaseModel):
    student_id: str
    status: str  # PRESENT, ABSENT, LATE, EXCUSED
    remarks: Optional[str] = Field(default=None, max_length=255)


class AttendanceSubmitPayload(BaseModel):
    section_id: str
    target_date: Optional[str] = None
    date: Optional[str] = None  # Backwards compatibility
    records: Optional[List[AttendanceRecordEntry]] = None
    absent_student_ids: Optional[List[str]] = None  # Fast submit compatibility
    late_student_ids: Optional[List[str]] = None
    remarks: Optional[Dict[str, str]] = None


class AttendanceFinalizePayload(BaseModel):
    section_id: str
    target_date: str
    register_updated_at: datetime


async def _resolve_active_session_id(
    session: AsyncSession, school_id: str, *, require_active: bool = False,
) -> str:
    stmt = (
        select(AcademicYear.id)
        .where(AcademicYear.school_id == school_id, AcademicYear.status == "ACTIVE")
        .order_by(AcademicYear.created_at.desc())
        .limit(1)
    )
    ay_id = await session.scalar(stmt)
    if not ay_id and require_active:
        raise HTTPException(409, "Activate an academic year before taking attendance.")
    return ay_id or "ay-2026-2027"


async def _verify_homeroom_authority(
    session: AsyncSession,
    teacher_id: str,
    school_id: str,
    section_id: str,
    session_id: str,
    proxy_day: date | None = None,
) -> bool:
    """
    Enforces strict Class Teacher authority on roll-call attendance register.
    """
    stmt = (
        select(ClassTeacherAssignment.id)
        .where(
            ClassTeacherAssignment.school_id == school_id,
            ClassTeacherAssignment.teacher_id == teacher_id,
            ClassTeacherAssignment.section_id == section_id,
            ClassTeacherAssignment.session_id == session_id,
        )
        .limit(1)
    )
    cta = await session.scalar(stmt)
    if not cta and proxy_day == date.today():
        cta = await session.scalar(select(TeacherProxyAllocation.id).where(
            TeacherProxyAllocation.school_id == school_id,
            TeacherProxyAllocation.section_id == section_id,
            TeacherProxyAllocation.substitute_teacher_id == teacher_id,
            TeacherProxyAllocation.proxy_date == proxy_day,
        ).limit(1))
    if not cta:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the designated Class Teacher for this section can manage daily roll-call attendance",
        )
    return True


async def _get_teacher_authorized_sections(
    session: AsyncSession,
    teacher_id: str,
    school_id: str,
    session_id: str,
) -> Dict[str, Any]:
    # 1. Homeroom / Class teacher assignments
    stmt_cta = (
        select(ClassTeacherAssignment.section_id)
        .where(
            ClassTeacherAssignment.school_id == school_id,
            ClassTeacherAssignment.teacher_id == teacher_id,
            ClassTeacherAssignment.session_id == session_id,
        )
    )
    homeroom_section_ids = set((await session.execute(stmt_cta)).scalars().all())

    # 2. Subject teacher assignments
    stmt_sta = (
        select(SubjectTeacherAssignment.section_id)
        .where(
            SubjectTeacherAssignment.school_id == school_id,
            SubjectTeacherAssignment.teacher_id == teacher_id,
            SubjectTeacherAssignment.session_id == session_id,
        )
    )
    subject_section_ids = set((await session.execute(stmt_sta)).scalars().all())

    authorized_section_ids = homeroom_section_ids.union(subject_section_ids)
    return {
        "homeroom_section_ids": homeroom_section_ids,
        "subject_section_ids": subject_section_ids,
        "authorized_section_ids": authorized_section_ids,
    }


@router.get("/attendance/sheet")
async def get_daily_attendance_sheet(
    section_id: Optional[str] = Query(None),
    target_date: Optional[str] = Query(None),
    session: AsyncSession = Depends(get_db_session),
    teacher: Dict[str, Any] = Depends(require_teacher),
):
    school_id = teacher.get("school_id") or get_current_school_id() or "sch-main"
    teacher_id = teacher["user_id"]
    session_id = await _resolve_active_session_id(session, school_id)

    # 1. Resolve Target Section
    if not section_id:
        stmt_cta = (
            select(ClassTeacherAssignment.section_id)
            .where(
                ClassTeacherAssignment.school_id == school_id,
                ClassTeacherAssignment.teacher_id == teacher_id,
                ClassTeacherAssignment.session_id == session_id,
            )
            .limit(1)
        )
        section_id = await session.scalar(stmt_cta)
        if not section_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You have no assigned Class Teacher homeroom section",
            )

    # 2. Strict Class Teacher Authorization Guard
    await _verify_homeroom_authority(session, teacher_id, school_id, section_id, session_id)

    query_date = parse_register_date(target_date) if target_date is not None else date.today()
    query_date_str = query_date.isoformat()
    register = await get_register(session, school_id, section_id, session_id, query_date)

    # 3. Query Section & Class details
    sec = await session.get(Section, section_id)
    if not sec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Section not found.")
    cls_obj = await session.get(Class, sec.class_id)
    class_name = cls_obj.name if cls_obj else "Class"

    # 4. Query Enrolled Students in section
    stmt_students = (
        select(
            StudentProfile.id.label("student_id"),
            StudentProfile.admission_number,
            StudentProfile.full_name.label("profile_full_name"),
            User.name.label("user_name"),
            StudentEnrollment.id.label("enrollment_id"),
            StudentEnrollment.roll_number,
            GuardianProfile.display_name.label("guardian_name"),
            GuardianProfile.relationship_contact_phone.label("guardian_phone"),
        )
        .join(User, StudentProfile.user_id == User.id)
        .join(
            StudentEnrollment,
            (StudentEnrollment.student_id == StudentProfile.id)
            & (StudentEnrollment.academic_year_id == session_id)
            & (StudentEnrollment.status.in_(["ACTIVE", "ENROLLED"])),
        )
        .outerjoin(
            GuardianRelationship,
            (GuardianRelationship.student_id == StudentProfile.id)
            & (GuardianRelationship.is_primary_contact == True),
        )
        .outerjoin(GuardianProfile, GuardianRelationship.guardian_profile_id == GuardianProfile.id)
        .where(
            StudentProfile.school_id == school_id,
            StudentEnrollment.section_id == section_id,
        )
        .order_by(
            StudentEnrollment.roll_number.asc().nulls_last(),
            StudentProfile.admission_number.asc(),
        )
    )
    stu_rows = list({
        row.student_id: row for row in (await session.execute(stmt_students)).fetchall()
    }.values())

    student_ids = [r.student_id for r in stu_rows]

    # 5. Fetch existing attendance records for target_date
    record_scope = register or AttendanceSession(
        school_id=school_id, section_id=section_id, academic_year_id=session_id,
        attendance_date=query_date_str,
    )
    existing_records_map = await get_register_records(session, record_scope, query_date, set(student_ids))
    last_updated_at = max((record.updated_at for record in existing_records_map.values()), default=None)
    is_already_submitted = bool(existing_records_map)

    # 6. Cumulative attendance history for all students up to this session
    cum_att_map: Dict[str, Dict[str, Any]] = {}
    if student_ids:
        stmt_cum = (
            select(
                StudentAttendanceRecord.student_id,
                func.count(StudentAttendanceRecord.id).label("total_days"),
                func.sum(StudentAttendanceRecord.attendance_credit).label("present_days"),
            )
            .where(
                StudentAttendanceRecord.school_id == school_id,
                StudentAttendanceRecord.student_id.in_(student_ids),
                or_(
                    StudentAttendanceRecord.session_id == session_id,
                    StudentAttendanceRecord.academic_year_id == session_id,
                ),
            )
            .group_by(StudentAttendanceRecord.student_id)
        )
        for cr in (await session.execute(stmt_cum)).fetchall():
            tot = cr.total_days or 0
            pres = float(cr.present_days or 0.0)
            pct = round((pres / tot) * 100.0, 1) if tot > 0 else 0.0
            cum_att_map[cr.student_id] = {
                "percentage": pct,
                "is_chronic_absentee": pct < 75.0 if tot > 0 else False,
            }

    # 7. Formulate Sheet Response & Summary Counts
    present_cnt = 0
    absent_cnt = 0
    late_cnt = 0
    excused_cnt = 0

    students_sheet = []
    for r in stu_rows:
        exist = existing_records_map.get(r.student_id)
        curr_status = exist.status if exist else None
        curr_remarks = exist.remarks if exist else ""

        if curr_status == "PRESENT":
            present_cnt += 1
        elif curr_status == "ABSENT":
            absent_cnt += 1
        elif curr_status == "LATE":
            late_cnt += 1
        elif curr_status == "EXCUSED":
            excused_cnt += 1

        cum_info = cum_att_map.get(r.student_id, {"percentage": 100.0, "is_chronic_absentee": False})

        students_sheet.append({
            "student_id": r.student_id,
            "enrollment_id": r.enrollment_id,
            "roll_number": r.roll_number or "-",
            "admission_number": r.admission_number,
            "full_name": r.profile_full_name or r.user_name or "Student",
            "guardian_name": r.guardian_name or "-",
            "guardian_phone": r.guardian_phone or "-",
            "status": curr_status,
            "remarks": curr_remarks or "",
            "overall_attendance_percentage": cum_info["percentage"],
            "is_chronic_absentee": cum_info["is_chronic_absentee"],
        })

    total_stu = len(stu_rows)
    daily_pct = round(((present_cnt + (late_cnt * 0.5) + excused_cnt) / total_stu) * 100.0, 1) if total_stu > 0 else 0.0

    return {
        "status": "success",
        "data": {
            "section_id": section_id,
            "class_id": sec.class_id,
            "class_name": class_name,
            "section_name": sec.name,
            "target_date": query_date_str,
            "academic_session": session_id,
            "is_already_submitted": is_already_submitted,
            "register_status": register.status if register else None,
            "register_updated_at": register.updated_at.isoformat() if register else None,
            "last_updated_at": last_updated_at.isoformat() if last_updated_at else None,
            "summary": {
                "total_students": total_stu,
                "present_count": present_cnt,
                "absent_count": absent_cnt,
                "late_count": late_cnt,
                "excused_count": excused_cnt,
                "attendance_percentage": daily_pct,
            },
            "students": students_sheet,
        },
    }


async def _authorized_register_scope(
    session: AsyncSession, teacher: Dict[str, Any], section_id: str, day: date,
    *, allow_proxy: bool = False,
) -> tuple[str, str, str]:
    school_id = teacher.get("school_id")
    if not school_id:
        raise HTTPException(403, "A school identity is required for attendance.")
    if day > date.today():
        raise HTTPException(422, "Cannot record attendance for future dates.")
    year_id = await _resolve_active_session_id(session, school_id, require_active=True)
    teacher_id = teacher["user_id"]
    await _verify_homeroom_authority(
        session, teacher_id, school_id, section_id, year_id, proxy_day=day if allow_proxy else None,
    )
    await lock_register(session, school_id, section_id, day)
    return school_id, year_id, teacher_id


def _summarize_register(register: AttendanceSession, records: dict, roster: set[str]) -> None:
    counts = {status: 0 for status in ATTENDANCE_CREDIT}
    for record in records.values():
        if record.status in counts:
            counts[record.status] += 1
    register.total_enrolled = len(roster)
    register.present_count = counts["PRESENT"]
    register.absent_count = counts["ABSENT"]
    register.late_count = counts["LATE"]
    register.excused_leave_count = counts["EXCUSED"]


@router.post("/attendance/submit")
async def submit_daily_attendance(
    payload: AttendanceSubmitPayload,
    session: AsyncSession = Depends(get_db_session),
    teacher: Dict[str, Any] = Depends(require_teacher),
):
    return await save_daily_register(payload, session, teacher)


async def save_daily_register(
    payload: AttendanceSubmitPayload,
    session: AsyncSession,
    teacher: Dict[str, Any],
    *,
    allow_proxy: bool = False,
):
    date_value = payload.target_date if payload.target_date is not None else payload.date
    day = parse_register_date(date_value) if date_value is not None else date.today()
    school, year, teacher_id = await _authorized_register_scope(
        session, teacher, payload.section_id, day, allow_proxy=allow_proxy,
    )
    register = await get_register(session, school, payload.section_id, year, day)
    is_update = register is not None
    if register and register.status == "FINALIZED":
        raise HTTPException(409, "This attendance register is finalized.")

    roster = await get_roster(session, school, payload.section_id, year)
    if payload.records is not None:
        entries = {record.student_id: record for record in payload.records}
        if len(entries) != len(payload.records):
            raise HTTPException(422, "Submit only one attendance entry per student.")
    else:
        absent, late = set(payload.absent_student_ids or []), set(payload.late_student_ids or [])
        if not (absent | late) <= roster or absent & late:
            raise HTTPException(422, "Invalid absent or late student selection.")
        entries = {
            student: AttendanceRecordEntry(
                student_id=student,
                status="ABSENT" if student in absent else "LATE" if student in late else "PRESENT",
                remarks=(payload.remarks or {}).get(student),
            )
            for student in roster
        }
    if not entries or not entries.keys() <= roster:
        raise HTTPException(422, "Submit attendance for enrolled students in this section.")
    if any(entry.status.upper() not in ATTENDANCE_CREDIT for entry in entries.values()):
        raise HTTPException(422, "Attendance status must be present, absent, late or excused.")

    now = datetime.now(timezone.utc)
    if register is None:
        class_id = await session.scalar(select(Section.class_id).where(
            Section.id == payload.section_id, Section.school_id == school,
        ))
        if not class_id:
            raise HTTPException(404, "Section not found.")
        register = AttendanceSession(
            school_id=school, academic_year_id=year, class_id=class_id,
            section_id=payload.section_id, attendance_date=day.isoformat(), session_mode="DAILY",
            status="SUBMITTED", entry_source="WEB", marked_by_user_id=teacher_id,
            submitted_at=now.isoformat(),
        )
        session.add(register)
        await session.flush()

    records = await get_register_records(session, register, day, roster)
    for student, entry in entries.items():
        record = records.get(student)
        if record is None:
            record = StudentAttendanceRecord(
                school_id=school, class_id=register.class_id, section_id=register.section_id,
                student_id=student, version=1,
            )
            session.add(record)
            records[student] = record
        else:
            record.version += 1
        record.session_id = year
        record.academic_year_id = year
        record.attendance_date = day.isoformat()
        record.date = day
        record.status = entry.status.upper()
        record.attendance_credit = ATTENDANCE_CREDIT[record.status]
        record.remarks = entry.remarks
        record.recorded_by_user_id = teacher_id
        record.updated_at = now

    _summarize_register(register, records, roster)
    register.status = "SUBMITTED"
    register.last_modified_by_user_id = teacher_id
    register.updated_at = now
    session.add(AuditLog(
        school_id=school, actor_user_id=teacher_id,
        action="TEACHER_UPDATED_ATTENDANCE" if is_update else "TEACHER_SUBMITTED_ATTENDANCE",
        target_type="attendance_session", target_id=register.id,
        details=json.dumps({"section_id": payload.section_id, "attendance_date": day.isoformat(),
                            "total_submitted": len(entries)}),
    ))
    await session.commit()
    total = len(records)
    percentage = round(
        (register.present_count + register.late_count * 0.5 + register.excused_leave_count) * 100 / total, 1,
    )
    return {
        "status": "success",
        "message": f"Daily register saved for {len(entries)} students.",
        "data": {
            "section_id": payload.section_id, "attendance_date": day.isoformat(), "session_id": register.id,
            "total_students": total, "present_count": register.present_count, "absent_count": register.absent_count,
            "late_count": register.late_count, "excused_count": register.excused_leave_count,
            "attendance_percentage": percentage, "recorded_at": now.isoformat(),
        },
    }


@router.post("/attendance/finalize")
async def finalize_daily_attendance(
    payload: AttendanceFinalizePayload,
    session: AsyncSession = Depends(get_db_session),
    teacher: Dict[str, Any] = Depends(require_teacher),
):
    day = parse_register_date(payload.target_date)
    school, year, teacher_id = await _authorized_register_scope(session, teacher, payload.section_id, day)
    register = await get_register(session, school, payload.section_id, year, day)
    if register is None:
        raise HTTPException(404, "Save the daily register before finalizing it.")
    if register.status == "FINALIZED":
        return {"status": "success", "data": {"register_status": "FINALIZED", "session_id": register.id}}
    if register.status != "SUBMITTED" or register.updated_at != payload.register_updated_at:
        raise HTTPException(409, "The saved register changed. Reload it before finalizing.")

    roster = await get_roster(session, school, payload.section_id, year)
    records = await get_register_records(session, register, day, roster)
    if not roster or records.keys() != roster or any(record.status not in ATTENDANCE_CREDIT for record in records.values()):
        raise HTTPException(409, "Save a valid attendance status for every enrolled student before finalizing.")

    _summarize_register(register, records, roster)
    register.status = "FINALIZED"
    register.updated_at = datetime.now(timezone.utc)
    register.last_modified_by_user_id = teacher_id
    queued = await enqueue_absences(
        session, register, [student for student, record in records.items() if record.status == "ABSENT"], teacher_id,
    )
    await queue_fanout(
        session, school, "ATTENDANCE_LATE", register.id, actor_id=teacher_id,
        student_ids=[student for student, record in records.items() if record.status == "LATE"],
    )
    session.add(AuditLog(
        school_id=school, actor_user_id=teacher_id, action="TEACHER_FINALIZED_ATTENDANCE",
        target_type="attendance_session", target_id=register.id,
        details=json.dumps({"section_id": payload.section_id, "attendance_date": day.isoformat(), "queued": queued}),
    ))
    await session.commit()
    return {"status": "success", "data": {"register_status": "FINALIZED", "session_id": register.id}}


# =========================================================================
# MC-T05: Section Attendance Analytics & Chronic Absentee Watchlist (<75%)
# =========================================================================

@router.get("/attendance/sections")
async def get_teacher_attendance_sections(
    session: AsyncSession = Depends(get_db_session),
    teacher: Dict[str, Any] = Depends(require_teacher),
):
    """
    Returns all sections authorized for this teacher in the active academic session.
    """
    school_id = teacher.get("school_id") or get_current_school_id() or "sch-main"
    teacher_id = teacher["user_id"]
    session_id = await _resolve_active_session_id(session, school_id)

    scopes = await _get_teacher_authorized_sections(session, teacher_id, school_id, session_id)
    authorized_ids = list(scopes["authorized_section_ids"])

    if not authorized_ids:
        return {"status": "success", "data": []}

    stmt = (
        select(
            Section.id.label("section_id"),
            Section.name.label("section_name"),
            Class.id.label("class_id"),
            Class.name.label("class_name"),
            func.count(StudentEnrollment.id).label("student_count"),
        )
        .join(Class, Section.class_id == Class.id)
        .outerjoin(
            StudentEnrollment,
            (StudentEnrollment.section_id == Section.id)
            & (StudentEnrollment.status == "ACTIVE")
            & (StudentEnrollment.school_id == school_id),
        )
        .where(
            Section.school_id == school_id,
            Section.id.in_(authorized_ids),
        )
        .group_by(Section.id, Section.name, Class.id, Class.name)
        .order_by(Class.name.asc(), Section.name.asc())
    )
    rows = (await session.execute(stmt)).fetchall()

    results = []
    for r in rows:
        results.append({
            "section_id": r.section_id,
            "class_id": r.class_id,
            "class_name": r.class_name,
            "section_name": r.section_name,
            "is_class_teacher": r.section_id in scopes["homeroom_section_ids"],
            "student_count": r.student_count or 0,
        })

    return {"status": "success", "data": results}


@router.get("/attendance/analytics")
async def get_section_attendance_analytics(
    section_id: Optional[str] = Query(None),
    session: AsyncSession = Depends(get_db_session),
    teacher: Dict[str, Any] = Depends(require_teacher),
):
    """
    Telemetry for an authorized section: overall percentage, recent daily trend,
    and chronic absentee watchlist (< 75%) matching Principal Panel calculations.
    """
    school_id = teacher.get("school_id") or get_current_school_id() or "sch-main"
    teacher_id = teacher["user_id"]
    session_id = await _resolve_active_session_id(session, school_id)

    scopes = await _get_teacher_authorized_sections(session, teacher_id, school_id, session_id)
    if not section_id:
        if scopes["homeroom_section_ids"]:
            section_id = sorted(list(scopes["homeroom_section_ids"]))[0]
        elif scopes["authorized_section_ids"]:
            section_id = sorted(list(scopes["authorized_section_ids"]))[0]
        else:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You have no assigned sections for attendance analytics",
            )

    if section_id not in scopes["authorized_section_ids"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You are not authorized to view attendance analytics for this section",
        )

    sec = await session.get(Section, section_id)
    if not sec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Section not found.")
    cls_obj = await session.get(Class, sec.class_id)
    class_name = cls_obj.name if cls_obj else "Class"

    is_class_teacher = section_id in scopes["homeroom_section_ids"]

    # 1. Total enrolled students in section
    stmt_enr = select(func.count(StudentEnrollment.id)).where(
        StudentEnrollment.school_id == school_id,
        StudentEnrollment.section_id == section_id,
        StudentEnrollment.status == "ACTIVE",
    )
    total_enrolled = (await session.scalar(stmt_enr)) or 0

    # 2. Distinct working days recorded for section
    stmt_days = select(func.count(func.distinct(StudentAttendanceRecord.attendance_date))).where(
        StudentAttendanceRecord.school_id == school_id,
        StudentAttendanceRecord.section_id == section_id,
    )
    total_working_days = (await session.scalar(stmt_days)) or 0

    # 3. Overall attendance percentage (exact Principal Panel formula)
    stmt_overall = select(
        func.avg(
            case((StudentAttendanceRecord.status == "PRESENT", 100.0), else_=0.0)
        )
    ).where(
        StudentAttendanceRecord.school_id == school_id,
        StudentAttendanceRecord.section_id == section_id,
    )
    overall_avg = await session.scalar(stmt_overall)
    section_att_pct = round(float(overall_avg), 1) if overall_avg is not None else 0.0

    # 4. Recent daily trend (last 7 recorded dates)
    trend_sql = text("""
        SELECT 
            attendance_date,
            SUM(CASE WHEN status = 'PRESENT' THEN 1 ELSE 0 END) AS present_count,
            SUM(CASE WHEN status = 'ABSENT' THEN 1 ELSE 0 END) AS absent_count,
            SUM(CASE WHEN status = 'LATE' THEN 1 ELSE 0 END) AS late_count,
            COUNT(id) AS total_count,
            AVG(CASE WHEN status = 'PRESENT' THEN 100.0 ELSE 0.0 END) AS att_pct
        FROM student_attendance_records
        WHERE school_id = :school_id AND section_id = :section_id
        GROUP BY attendance_date
        ORDER BY attendance_date DESC
        LIMIT 7
    """)
    trend_rows = (await session.execute(trend_sql, {"school_id": school_id, "section_id": section_id})).fetchall()
    recent_trend = [
        {
            "date": str(r.attendance_date),
            "present_count": int(r.present_count or 0),
            "absent_count": int(r.absent_count or 0),
            "late_count": int(r.late_count or 0),
            "total_count": int(r.total_count or 0),
            "attendance_percentage": round(float(r.att_pct), 1) if r.att_pct is not None else 0.0,
        }
        for r in reversed(trend_rows)
    ]

    # 5. Chronic Absentee Watchlist (< 75.0% attendance, exact Principal Panel formula)
    chronic_sql = text("""
        SELECT 
            sar.student_id,
            sp.admission_number,
            COALESCE(sp.full_name, u.name) AS full_name,
            enr.roll_number,
            sp.primary_contact_number AS guardian_phone,
            gp_u.name AS guardian_name,
            AVG(CASE WHEN sar.status = 'PRESENT' THEN 100.0 ELSE 0.0 END) AS st_pct,
            SUM(CASE WHEN sar.status = 'PRESENT' THEN 1 ELSE 0 END) AS present_days,
            SUM(CASE WHEN sar.status = 'ABSENT' THEN 1 ELSE 0 END) AS absent_days,
            COUNT(sar.id) AS total_days
        FROM student_attendance_records sar
        JOIN student_profiles sp ON sar.student_id = sp.id
        JOIN users u ON sp.user_id = u.id
        JOIN student_enrollments enr ON enr.student_id = sp.id AND enr.section_id = sar.section_id AND enr.status = 'ACTIVE'
        LEFT JOIN guardian_relationships gr ON gr.student_id = sp.id AND gr.is_primary_contact = true
        LEFT JOIN guardian_profiles gp ON gr.guardian_profile_id = gp.id
        LEFT JOIN users gp_u ON gp.user_id = gp_u.id
        WHERE sar.school_id = :school_id AND sar.section_id = :section_id
        GROUP BY sar.student_id, sp.admission_number, sp.full_name, u.name, enr.roll_number, sp.primary_contact_number, gp_u.name
        HAVING AVG(CASE WHEN sar.status = 'PRESENT' THEN 100.0 ELSE 0.0 END) < 75.0
        ORDER BY st_pct ASC, enr.roll_number ASC
    """)
    chronic_rows = (await session.execute(chronic_sql, {"school_id": school_id, "section_id": section_id})).fetchall()

    watchlist = []
    for r in chronic_rows:
        pct = round(float(r.st_pct), 1)
        tot = int(r.total_days or 0)
        pres = int(r.present_days or 0)
        deficit = max(0, math.ceil(3 * tot - 4 * pres)) if tot > 0 else 0

        watchlist.append({
            "student_id": r.student_id,
            "roll_number": str(r.roll_number or "-"),
            "admission_number": r.admission_number,
            "full_name": r.full_name or "Student",
            "guardian_name": r.guardian_name or "Parent / Guardian",
            "guardian_phone": r.guardian_phone or "Not on file",
            "days_present": pres,
            "days_absent": int(r.absent_days or 0),
            "total_days": tot,
            "attendance_percentage": pct,
            "deficit_to_75_percent": deficit,
        })

    return {
        "status": "success",
        "data": {
            "section_id": section_id,
            "class_name": class_name,
            "section_name": sec.name,
            "is_class_teacher": is_class_teacher,
            "total_enrolled_students": total_enrolled,
            "total_working_days_recorded": total_working_days,
            "section_overall_attendance_percentage": section_att_pct,
            "recent_daily_trend": recent_trend,
            "chronic_absentee_watchlist": watchlist,
        },
    }


# =========================================================================
# MC-T06: Monthly Attendance Register Grid Matrix
# =========================================================================

@router.get("/attendance/monthly-register")
async def get_monthly_attendance_register(
    section_id: str = Query(...),
    year: Optional[int] = Query(None),
    month: Optional[int] = Query(None),
    session: AsyncSession = Depends(get_db_session),
    teacher: Dict[str, Any] = Depends(require_teacher),
):
    """
    Monthly attendance matrix (Students x Days of Month) for an authorized section.
    """
    school_id = teacher.get("school_id") or get_current_school_id() or "sch-main"
    teacher_id = teacher["user_id"]
    session_id = await _resolve_active_session_id(session, school_id)

    scopes = await _get_teacher_authorized_sections(session, teacher_id, school_id, session_id)
    if section_id not in scopes["authorized_section_ids"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You are not authorized to view the monthly register for this section",
        )

    sec = await session.get(Section, section_id)
    if not sec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Section not found.")
    cls_obj = await session.get(Class, sec.class_id)
    class_name = cls_obj.name if cls_obj else "Class"

    current_date = date.today()
    req_year = year or current_date.year
    req_month = month or current_date.month

    if req_month < 1 or req_month > 12:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Month must be between 1 and 12")

    _, num_days = calendar.monthrange(req_year, req_month)
    days_in_month = [f"{req_year:04d}-{req_month:02d}-{d:02d}" for d in range(1, num_days + 1)]
    start_date_str = days_in_month[0]
    end_date_str = days_in_month[-1]

    # Enrolled students ordered by roll_number asc
    stmt_students = (
        select(
            StudentProfile.id.label("student_id"),
            StudentProfile.admission_number,
            StudentProfile.full_name.label("profile_full_name"),
            User.name.label("user_name"),
            StudentEnrollment.roll_number,
        )
        .join(User, StudentProfile.user_id == User.id)
        .join(
            StudentEnrollment,
            (StudentEnrollment.student_id == StudentProfile.id)
            & (StudentEnrollment.section_id == section_id)
            & (StudentEnrollment.status == "ACTIVE")
            & (StudentEnrollment.school_id == school_id),
        )
        .where(StudentProfile.school_id == school_id)
        .order_by(StudentEnrollment.roll_number.asc(), StudentProfile.admission_number.asc())
    )
    stu_rows = (await session.execute(stmt_students)).fetchall()

    # Query attendance records in the month for this section
    stmt_records = (
        select(
            StudentAttendanceRecord.student_id,
            StudentAttendanceRecord.attendance_date,
            StudentAttendanceRecord.status,
        )
        .where(
            StudentAttendanceRecord.school_id == school_id,
            StudentAttendanceRecord.section_id == section_id,
            StudentAttendanceRecord.attendance_date >= start_date_str,
            StudentAttendanceRecord.attendance_date <= end_date_str,
        )
    )
    records = (await session.execute(stmt_records)).fetchall()

    record_map: Dict[str, Dict[str, str]] = {}
    recorded_dates_set = set()

    for r in records:
        sid = r.student_id
        d_str = str(r.attendance_date)
        recorded_dates_set.add(d_str)
        if sid not in record_map:
            record_map[sid] = {}
        record_map[sid][d_str] = r.status.upper()

    recorded_dates = sorted(list(recorded_dates_set))

    students_result = []
    for s in stu_rows:
        sid = s.student_id
        s_records = record_map.get(sid, {})

        daily_status: Dict[str, Optional[str]] = {}
        present_cnt = 0
        absent_cnt = 0
        late_cnt = 0
        excused_cnt = 0

        for d in days_in_month:
            st = s_records.get(d)
            daily_status[d] = st
            if st == "PRESENT":
                present_cnt += 1
            elif st == "ABSENT":
                absent_cnt += 1
            elif st == "LATE":
                late_cnt += 1
            elif st == "EXCUSED":
                excused_cnt += 1

        total_marked = len(recorded_dates)
        pct = (
            round(((present_cnt + late_cnt * 0.5 + excused_cnt) / total_marked) * 100.0, 1)
            if total_marked > 0
            else 0.0
        )

        students_result.append({
            "student_id": sid,
            "roll_number": str(s.roll_number or "-"),
            "admission_number": s.admission_number,
            "full_name": s.profile_full_name or s.user_name or "Student",
            "daily_status": daily_status,
            "month_summary": {
                "present": present_cnt,
                "absent": absent_cnt,
                "late": late_cnt,
                "excused": excused_cnt,
                "percentage": pct,
            },
        })

    return {
        "status": "success",
        "data": {
            "section_id": section_id,
            "class_name": class_name,
            "section_name": sec.name,
            "year": req_year,
            "month": req_month,
            "days_in_month": days_in_month,
            "recorded_dates": recorded_dates,
            "students": students_result,
        },
    }
