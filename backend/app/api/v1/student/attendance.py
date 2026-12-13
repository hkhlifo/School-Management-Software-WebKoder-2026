import calendar
from datetime import date, datetime, timedelta, timezone
import json
import math
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.student.deps import require_student
from app.db.base import generate_id
from app.db.session import get_db_session
from app.models.academic import AcademicYear, Class, Section
from app.models.audit import AuditLog
from app.models.portal_extensions import StudentLeaveApplication
from app.models.principal import (
    ClassTeacherAssignment,
    StudentAttendanceRecord,
)
from app.models.student_lifecycle import StudentEnrollment, StudentProfile
from app.models.user import User

router = APIRouter(prefix="/attendance", tags=["Student Attendance"])


class StudentLeaveApplyRequest(BaseModel):
    start_date: date
    end_date: date
    leave_category: str = Field(default="OTHER", description="MEDICAL, FAMILY_EMERGENCY, SCHOOL_REPRESENTATION, OTHER")
    reason_text: str = Field(..., min_length=10)
    attachment_url: Optional[str] = None

    @field_validator("attachment_url")
    @classmethod
    def validate_attachment_url(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v.strip():
            v_clean = v.strip()
            if not v_clean.startswith(("https://", "http://", "tenants/", "/api/v1/storage/")):
                raise ValueError("Attachment URL must start with http://, https://, tenants/, or /api/v1/storage/")
            return v_clean
        return None


@router.get("/overview")
async def get_student_attendance_overview(
    caller: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
):
    user_id = caller["user_id"]
    stmt_sp = select(StudentProfile).where(StudentProfile.user_id == user_id).limit(1)
    sp = (await session.execute(stmt_sp)).scalar_one_or_none()
    if not sp:
        raise HTTPException(status_code=404, detail="Student profile not found.")

    # Active academic session
    stmt_ay = (
        select(AcademicYear)
        .where(AcademicYear.status == "ACTIVE")
        .order_by(AcademicYear.start_date.desc())
        .limit(1)
    )
    ay = (await session.execute(stmt_ay)).scalar_one_or_none()
    session_id = ay.id if ay else None

    # Query all attendance records for this student in current session
    stmt_att = select(StudentAttendanceRecord).where(StudentAttendanceRecord.student_id == sp.id)
    if session_id:
        stmt_att = stmt_att.where(
            or_(
                StudentAttendanceRecord.academic_year_id == session_id,
                StudentAttendanceRecord.session_id == session_id,
            )
        )
    att_records = (await session.execute(stmt_att)).scalars().all()

    total_sessions = len(att_records)
    present_count = sum(1 for r in att_records if (r.status or "").upper() == "PRESENT")
    absent_count = sum(1 for r in att_records if (r.status or "").upper() == "ABSENT")
    late_count = sum(1 for r in att_records if (r.status or "").upper() == "LATE")
    excused_count = sum(1 for r in att_records if (r.status or "").upper() == "EXCUSED")

    effective_present = present_count + late_count + excused_count
    attendance_pct = (
        round((effective_present / total_sessions) * 100.0, 1)
        if total_sessions > 0
        else 100.0
    )

    is_chronic = total_sessions > 0 and (effective_present / total_sessions) < 0.75

    safe_buffer_days = 0
    recovery_days_needed = 0
    if total_sessions > 0:
        if not is_chronic:
            safe_buffer_days = max(0, math.floor((effective_present - 0.75 * total_sessions) / 0.75))
            recovery_days_needed = 0
        else:
            safe_buffer_days = 0
            recovery_days_needed = max(0, math.ceil((0.75 * total_sessions - effective_present) / 0.25))

    # Monthly Trend Breakdown
    months_map: Dict[str, List[StudentAttendanceRecord]] = {}
    for r in att_records:
        rec_date = r.date
        if not rec_date and r.attendance_date:
            try:
                rec_date = date.fromisoformat(r.attendance_date)
            except Exception:
                pass
        if rec_date:
            key = rec_date.strftime("%Y-%m")
            months_map.setdefault(key, []).append(r)

    monthly_trend = []
    for m_key in sorted(months_map.keys()):
        m_recs = months_map[m_key]
        m_total = len(m_recs)
        m_present = sum(1 for r in m_recs if (r.status or "").upper() in ["PRESENT", "LATE", "EXCUSED"])
        m_pct = round((m_present / m_total) * 100.0, 1) if m_total > 0 else 0.0
        y_str, mo_str = m_key.split("-")
        label = date(int(y_str), int(mo_str), 1).strftime("%b %Y")
        monthly_trend.append({
            "month": m_key,
            "label": label,
            "present": m_present,
            "total": m_total,
            "percentage": m_pct,
        })

    return {
        "student_id": sp.id,
        "academic_year_id": session_id,
        "total_sessions": total_sessions,
        "present_count": present_count,
        "absent_count": absent_count,
        "late_count": late_count,
        "excused_count": excused_count,
        "attendance_percentage": attendance_pct,
        "is_chronic_absentee": is_chronic,
        "safe_buffer_days": safe_buffer_days,
        "recovery_days_needed": recovery_days_needed,
        "monthly_trend": monthly_trend,
    }


@router.get("/telemetry")
async def get_student_attendance_telemetry_compat(
    caller: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
):
    overview = await get_student_attendance_overview(caller, session)
    return {
        "data": {
            "total_days": overview["total_sessions"],
            "present_days": overview["present_count"],
            "absent_days": overview["absent_count"],
            "late_days": overview["late_count"] + overview["excused_count"],
            "attendance_percentage": overview["attendance_percentage"],
        }
    }


@router.get("/matrix")
async def get_student_attendance_matrix(
    year: Optional[int] = Query(None),
    month: Optional[int] = Query(None),
    caller: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
):
    user_id = caller["user_id"]
    stmt_sp = select(StudentProfile).where(StudentProfile.user_id == user_id).limit(1)
    sp = (await session.execute(stmt_sp)).scalar_one_or_none()
    if not sp:
        raise HTTPException(status_code=404, detail="Student profile not found.")

    now_ist = datetime.now(timezone(timedelta(hours=5, minutes=30)))
    target_year = year or now_ist.year
    target_month = month or now_ist.month

    if not (1 <= target_month <= 12):
        raise HTTPException(status_code=400, detail="Invalid month. Must be between 1 and 12.")

    num_days = calendar.monthrange(target_year, target_month)[1]
    start_d = date(target_year, target_month, 1)
    end_d = date(target_year, target_month, num_days)
    month_label = start_d.strftime("%B %Y")

    # Fetch attendance records for this student in the target month with section and teacher
    stmt_records = (
        select(StudentAttendanceRecord, Section, User)
        .outerjoin(Section, StudentAttendanceRecord.section_id == Section.id)
        .outerjoin(User, StudentAttendanceRecord.recorded_by_user_id == User.id)
        .where(
            StudentAttendanceRecord.student_id == sp.id,
            or_(
                (StudentAttendanceRecord.date >= start_d) & (StudentAttendanceRecord.date <= end_d),
                (StudentAttendanceRecord.attendance_date >= start_d.isoformat())
                & (StudentAttendanceRecord.attendance_date <= end_d.isoformat()),
            ),
        )
    )
    rows = (await session.execute(stmt_records)).all()

    # Index records by date string "YYYY-MM-DD"
    records_by_date: Dict[str, tuple] = {}
    for rec, sec, tch in rows:
        d_key = rec.date.isoformat() if rec.date else (rec.attendance_date or "")
        if d_key:
            records_by_date[d_key] = (rec, sec, tch)

    days_list: List[Dict[str, Any]] = []
    sessions_conducted = 0
    present_cnt = 0
    absent_cnt = 0
    late_cnt = 0
    excused_cnt = 0

    for day_num in range(1, num_days + 1):
        cur_date = date(target_year, target_month, day_num)
        date_str = cur_date.isoformat()
        dow = cur_date.strftime("%A").upper()

        if date_str in records_by_date:
            rec, sec, tch = records_by_date[date_str]
            st = (rec.status or "UNMARKED").upper()
            if st != "UNMARKED":
                sessions_conducted += 1
                if st == "PRESENT":
                    present_cnt += 1
                elif st == "ABSENT":
                    absent_cnt += 1
                elif st == "LATE":
                    late_cnt += 1
                elif st == "EXCUSED":
                    excused_cnt += 1

            days_list.append({
                "date": date_str,
                "day_of_month": day_num,
                "day_of_week": dow,
                "status": st,
                "section_id": rec.section_id,
                "section_name": sec.name if sec else None,
                "marked_by_teacher_name": tch.name if tch else None,
                "remarks": rec.remarks,
            })
        else:
            days_list.append({
                "date": date_str,
                "day_of_month": day_num,
                "day_of_week": dow,
                "status": "UNMARKED",
                "section_id": None,
                "section_name": None,
                "marked_by_teacher_name": None,
                "remarks": None,
            })

    monthly_pct = (
        round(((present_cnt + late_cnt + excused_cnt) / sessions_conducted) * 100.0, 1)
        if sessions_conducted > 0
        else 0.0
    )

    summary = {
        "sessions_conducted": sessions_conducted,
        "present": present_cnt,
        "absent": absent_cnt,
        "late": late_cnt,
        "excused": excused_cnt,
        "monthly_percentage": monthly_pct,
    }

    return {
        "year": target_year,
        "month": target_month,
        "month_label": month_label,
        "summary": summary,
        "days": days_list,
    }


@router.get("/leaves")
async def get_student_leaves(
    caller: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
):
    user_id = caller["user_id"]
    stmt_sp = select(StudentProfile).where(StudentProfile.user_id == user_id).limit(1)
    sp = (await session.execute(stmt_sp)).scalar_one_or_none()
    if not sp:
        raise HTTPException(status_code=404, detail="Student profile not found.")

    # Find active enrollment & class teacher
    stmt_enr = (
        select(StudentEnrollment)
        .where(
            StudentEnrollment.student_id == sp.id,
            StudentEnrollment.status.in_(["ACTIVE", "PROMOTED", "ENROLLED"]),
        )
        .order_by(StudentEnrollment.created_at.desc())
        .limit(1)
    )
    enr = (await session.execute(stmt_enr)).scalar_one_or_none()

    class_teacher_name: Optional[str] = None
    if enr and enr.section_id:
        stmt_cta = (
            select(ClassTeacherAssignment, User)
            .join(User, ClassTeacherAssignment.teacher_id == User.id)
            .where(ClassTeacherAssignment.section_id == enr.section_id)
        )
        if enr.academic_year_id:
            stmt_cta = stmt_cta.where(ClassTeacherAssignment.session_id == enr.academic_year_id)
        cta_row = (await session.execute(stmt_cta)).first()
        if cta_row:
            class_teacher_name = cta_row[1].name

    # Query all leaves for this student
    stmt_leaves = (
        select(StudentLeaveApplication, User)
        .outerjoin(User, StudentLeaveApplication.reviewed_by_user_id == User.id)
        .where(StudentLeaveApplication.student_id == sp.id)
        .order_by(StudentLeaveApplication.created_at.desc())
    )
    rows = (await session.execute(stmt_leaves)).all()

    result = []
    for leave, rev_user in rows:
        total_days = (leave.end_date - leave.start_date).days + 1
        result.append({
            "id": leave.id,
            "student_id": leave.student_id,
            "section_id": leave.section_id,
            "academic_year_id": leave.academic_year_id,
            "start_date": leave.start_date.isoformat(),
            "end_date": leave.end_date.isoformat(),
            "total_days": max(1, total_days),
            "leave_category": leave.leave_category,
            "reason_text": leave.reason_text,
            "attachment_url": leave.attachment_url,
            "status": leave.status,
            "class_teacher_name": class_teacher_name,
            "reviewed_by_teacher_name": rev_user.name if rev_user else None,
            "reviewer_remarks": leave.reviewer_remarks,
            "reviewed_at": leave.reviewed_at.isoformat() if leave.reviewed_at else None,
            "created_at": leave.created_at.isoformat() if leave.created_at else None,
        })

    return {
        "leaves": result,
        "class_teacher_name": class_teacher_name,
    }


@router.post("/leaves", status_code=status.HTTP_201_CREATED)
async def apply_student_leave(
    payload: StudentLeaveApplyRequest,
    caller: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
):
    user_id = caller["user_id"]
    user = await session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Student user not found.")

    stmt_sp = select(StudentProfile).where(StudentProfile.user_id == user_id).limit(1)
    sp = (await session.execute(stmt_sp)).scalar_one_or_none()
    if not sp:
        raise HTTPException(status_code=404, detail="Student profile not found.")

    # 1. Date Order Check
    if payload.end_date < payload.start_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="end_date cannot be earlier than start_date",
        )

    # 2. Resolve Active Enrollment & Academic Session Boundary Check
    stmt_ay = (
        select(AcademicYear)
        .where(AcademicYear.status == "ACTIVE")
        .order_by(AcademicYear.start_date.desc())
        .limit(1)
    )
    ay = (await session.execute(stmt_ay)).scalar_one_or_none()
    if not ay:
        raise HTTPException(status_code=400, detail="No active academic session found.")

    if payload.start_date < ay.start_date or payload.end_date > ay.end_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Leave dates must fall within active academic session boundaries ({ay.start_date} to {ay.end_date}).",
        )

    stmt_enr = (
        select(StudentEnrollment)
        .where(
            StudentEnrollment.student_id == sp.id,
            StudentEnrollment.status.in_(["ACTIVE", "PROMOTED", "ENROLLED"]),
        )
        .order_by(StudentEnrollment.created_at.desc())
        .limit(1)
    )
    enr = (await session.execute(stmt_enr)).scalar_one_or_none()
    if not enr:
        raise HTTPException(status_code=400, detail="Active section enrollment not found for student.")

    # 3. Overlap Conflict Guard
    stmt_overlap = (
        select(StudentLeaveApplication)
        .where(
            StudentLeaveApplication.student_id == sp.id,
            StudentLeaveApplication.status.in_(["PENDING", "APPROVED"]),
            StudentLeaveApplication.start_date <= payload.end_date,
            StudentLeaveApplication.end_date >= payload.start_date,
        )
        .limit(1)
    )
    existing_overlap = (await session.execute(stmt_overlap)).scalar_one_or_none()
    if existing_overlap:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An active leave application already overlaps with the selected dates.",
        )

    # 4. Create Leave Application
    leave = StudentLeaveApplication(
        id=generate_id("sla"),
        school_id=user.school_id or "sch-main",
        student_id=sp.id,
        section_id=enr.section_id,
        academic_year_id=ay.id,
        start_date=payload.start_date,
        end_date=payload.end_date,
        leave_category=payload.leave_category.upper(),
        reason_text=payload.reason_text.strip(),
        attachment_url=payload.attachment_url,
        status="PENDING",
    )
    session.add(leave)
    await session.flush()

    # 5. Emit Audit Log
    audit = AuditLog(
        id=generate_id("aud"),
        actor_user_id=user.id,
        action="STUDENT_REQUESTED_LEAVE",
        target_type="student_leave",
        target_id=str(leave.id),
        details=json.dumps({
            "leave_id": leave.id,
            "student_id": sp.id,
            "section_id": enr.section_id,
            "start_date": leave.start_date.isoformat(),
            "end_date": leave.end_date.isoformat(),
            "category": leave.leave_category,
        }),
    )
    session.add(audit)
    await session.commit()

    return {
        "status": "ok",
        "message": "Leave application submitted successfully.",
        "leave": {
            "id": leave.id,
            "student_id": leave.student_id,
            "section_id": leave.section_id,
            "start_date": leave.start_date.isoformat(),
            "end_date": leave.end_date.isoformat(),
            "leave_category": leave.leave_category,
            "status": leave.status,
            "created_at": leave.created_at.isoformat() if leave.created_at else None,
        },
    }


@router.delete("/leaves/{leave_id}")
async def cancel_student_leave(
    leave_id: str,
    caller: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
):
    user_id = caller["user_id"]
    stmt_sp = select(StudentProfile).where(StudentProfile.user_id == user_id).limit(1)
    sp = (await session.execute(stmt_sp)).scalar_one_or_none()
    if not sp:
        raise HTTPException(status_code=404, detail="Student profile not found.")

    leave = await session.get(StudentLeaveApplication, leave_id)
    if not leave or leave.student_id != sp.id:
        raise HTTPException(status_code=404, detail="Leave application not found.")

    if leave.status != "PENDING":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot cancel a leave application that has already been reviewed.",
        )

    leave.status = "CANCELLED"
    leave.updated_at = datetime.now(timezone.utc)

    # Emit Audit Log
    audit = AuditLog(
        id=generate_id("aud"),
        actor_user_id=user_id,
        action="STUDENT_CANCELLED_LEAVE",
        target_type="student_leave",
        target_id=str(leave.id),
        details=json.dumps({
            "leave_id": leave.id,
            "student_id": sp.id,
            "status": "CANCELLED",
        }),
    )
    session.add(audit)
    await session.commit()

    return {
        "status": "ok",
        "message": "Leave application cancelled successfully.",
        "leave_id": leave.id,
    }
