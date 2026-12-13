import calendar
from datetime import date, datetime, timedelta, timezone
import json
import math
from typing import Any, Dict, List, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.parent.deps import require_parent, validate_parent_of_student
from app.db.base import generate_id
from app.db.session import get_db_session
from app.models.academic import AcademicYear, Class, Section
from app.models.audit import AuditLog
from app.models.notifications import Notification, NotificationLifecycleStatus
from app.models.portal_extensions import StudentLeaveApplication
from app.models.principal import (
    ClassTeacherAssignment,
    StudentAttendanceRecord,
)
from app.models.student_lifecycle import StudentEnrollment, StudentProfile
from app.models.user import User
from app.services.attendance_absence_notifications import ATTENDANCE_ABSENCE, eligible_guardian_accounts

router = APIRouter(prefix="/attendance", tags=["Parent Ward Attendance"])


class ParentLeaveApplyRequest(BaseModel):
    student_id: str
    start_date: date
    end_date: date
    leave_type: str = Field(default="PERSONAL", description="MEDICAL, PERSONAL, FAMILY_EVENT, OTHER")
    reason: str = Field(..., min_length=3)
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
async def get_parent_ward_attendance_overview(
    student_id: str = Query(..., description="Target ward student ID"),
    month: Optional[str] = Query(None, description="Month in YYYY-MM format"),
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

    # 2. Resolve Active Academic Session
    stmt_ay = (
        select(AcademicYear)
        .where(
            or_(
                AcademicYear.status == "ACTIVE",
                AcademicYear.name == "2026-2027",
            )
        )
        .order_by(AcademicYear.start_date.desc())
        .limit(1)
    )
    ay = (await session.execute(stmt_ay)).scalar_one_or_none()
    session_id = ay.id if ay else None

    # 3. Cumulative Session Attendance Statistics (across any mid-year section placement changes)
    stmt_all_att = select(StudentAttendanceRecord).where(
        StudentAttendanceRecord.student_id == sp.id
    )
    if session_id:
        stmt_all_att = stmt_all_att.where(
            or_(
                StudentAttendanceRecord.academic_year_id == session_id,
                StudentAttendanceRecord.session_id == session_id,
            )
        )
    all_records = (await session.execute(stmt_all_att)).scalars().all()

    total_sessions = len(all_records)
    present_cnt = sum(1 for r in all_records if (r.status or "").upper() == "PRESENT")
    absent_cnt = sum(1 for r in all_records if (r.status or "").upper() == "ABSENT")
    late_cnt = sum(1 for r in all_records if (r.status or "").upper() == "LATE")
    excused_cnt = sum(1 for r in all_records if (r.status or "").upper() == "EXCUSED")

    effective_present = present_cnt + late_cnt + excused_cnt
    attendance_pct = (
        round((effective_present / total_sessions) * 100.0, 1)
        if total_sessions > 0
        else 100.0
    )

    # Strictly flag chronic_absentee_warning = True when attendance_percentage < 75.0
    chronic_absentee_warning = total_sessions > 0 and attendance_pct < 75.0

    # 4. Resolve Target Month for Daily Register Matrix
    now_ist = datetime.now(timezone(timedelta(hours=5, minutes=30)))
    if month:
        try:
            parts = month.split("-")
            target_year = int(parts[0])
            target_month = int(parts[1])
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid month format. Expected YYYY-MM.",
            )
    else:
        target_year = now_ist.year
        target_month = now_ist.month

    if not (1 <= target_month <= 12):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid month number. Must be between 1 and 12.",
        )

    num_days = calendar.monthrange(target_year, target_month)[1]
    start_d = date(target_year, target_month, 1)
    end_d = date(target_year, target_month, num_days)
    month_label = start_d.strftime("%B %Y")
    month_key = f"{target_year:04d}-{target_month:02d}"

    # Fetch attendance records for target month with Section and Teacher info
    stmt_month_att = (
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
    month_rows = (await session.execute(stmt_month_att)).all()

    records_by_date: Dict[str, tuple] = {}
    for rec, sec, tch in month_rows:
        d_key = rec.date.isoformat() if rec.date else (rec.attendance_date or "")
        if d_key:
            records_by_date[d_key] = (rec, sec, tch)

    daily_register_matrix: List[Dict[str, Any]] = []
    m_sessions = 0
    m_present = 0
    m_absent = 0
    m_late = 0
    m_excused = 0

    for day_num in range(1, num_days + 1):
        cur_date = date(target_year, target_month, day_num)
        date_str = cur_date.isoformat()
        dow = cur_date.strftime("%A").upper()

        if date_str in records_by_date:
            rec, sec, tch = records_by_date[date_str]
            st = (rec.status or "UNMARKED").upper()
            if st != "UNMARKED":
                m_sessions += 1
                if st == "PRESENT":
                    m_present += 1
                elif st == "ABSENT":
                    m_absent += 1
                elif st == "LATE":
                    m_late += 1
                elif st == "EXCUSED":
                    m_excused += 1

            daily_register_matrix.append({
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
            daily_register_matrix.append({
                "date": date_str,
                "day_of_month": day_num,
                "day_of_week": dow,
                "status": "UNMARKED",
                "section_id": None,
                "section_name": None,
                "marked_by_teacher_name": None,
                "remarks": None,
            })

    m_effective = m_present + m_late + m_excused
    m_pct = (
        round((m_effective / m_sessions) * 100.0, 1)
        if m_sessions > 0
        else 0.0
    )

    # 5. Resolve Active Enrollment and Assigned Class Teacher
    stmt_enr = (
        select(StudentEnrollment, Class, Section)
        .join(Class, StudentEnrollment.class_id == Class.id)
        .outerjoin(Section, StudentEnrollment.section_id == Section.id)
        .where(
            StudentEnrollment.student_id == sp.id,
            StudentEnrollment.status.in_(["ACTIVE", "PROMOTED", "ENROLLED"]),
        )
        .order_by(StudentEnrollment.created_at.desc())
        .limit(1)
    )
    enr_row = (await session.execute(stmt_enr)).first()

    class_teacher_info: Optional[Dict[str, Any]] = None
    if enr_row and enr_row[2]:
        sec = enr_row[2]
        stmt_cta = (
            select(ClassTeacherAssignment, User)
            .join(User, ClassTeacherAssignment.teacher_id == User.id)
            .where(ClassTeacherAssignment.section_id == sec.id)
        )
        if session_id:
            stmt_cta = stmt_cta.where(ClassTeacherAssignment.session_id == session_id)
        cta_row = (await session.execute(stmt_cta)).first()
        if cta_row:
            tch = cta_row[1]
            class_teacher_info = {
                "teacher_id": str(tch.id),
                "teacher_name": tch.name,
                "email": tch.email,
            }

    # 6. List of Leave Applications for that student
    stmt_leaves = (
        select(StudentLeaveApplication, User)
        .outerjoin(User, StudentLeaveApplication.reviewed_by_user_id == User.id)
        .where(StudentLeaveApplication.student_id == sp.id)
        .order_by(StudentLeaveApplication.created_at.desc())
    )
    leaves_rows = (await session.execute(stmt_leaves)).all()

    leave_applications: List[Dict[str, Any]] = []
    for leave, rev_user in leaves_rows:
        total_days = (leave.end_date - leave.start_date).days + 1
        applied_by = getattr(leave, "applied_by", "STUDENT") or "STUDENT"
        leave_applications.append({
            "id": leave.id,
            "student_id": leave.student_id,
            "section_id": leave.section_id,
            "academic_year_id": leave.academic_year_id,
            "start_date": leave.start_date.isoformat(),
            "end_date": leave.end_date.isoformat(),
            "total_days": max(1, total_days),
            "leave_type": leave.leave_category,
            "leave_category": leave.leave_category,
            "reason": leave.reason_text,
            "reason_text": leave.reason_text,
            "attachment_url": leave.attachment_url,
            "status": leave.status,
            "applied_by": applied_by,
            "class_teacher": class_teacher_info,
            "class_teacher_name": class_teacher_info["teacher_name"] if class_teacher_info else None,
            "reviewed_by_teacher_name": rev_user.name if rev_user else None,
            "reviewer_remarks": leave.reviewer_remarks,
            "reviewed_at": leave.reviewed_at.isoformat() if leave.reviewed_at else None,
            "created_at": leave.created_at.isoformat() if leave.created_at else None,
        })

    alerts = (await session.scalars(select(Notification).where(
        Notification.school_id == sp.school_id,
        Notification.student_id == sid,
        Notification.recipient_user_id == current_user["user_id"],
        Notification.event_type == ATTENDANCE_ABSENCE,
        Notification.status == NotificationLifecycleStatus.DELIVERED.value,
    ).order_by(Notification.created_at.desc(), Notification.id).limit(20))).all()
    if alerts:
        recipients = await eligible_guardian_accounts(session, sp.school_id, sid)
        alerts = [
            alert for alert in alerts
            if recipients.get(current_user["user_id"]) == alert.guardian_profile_id
            and alert.guardian_profile_id is not None
        ]

    return {
        "status": "success",
        "student_id": sp.id,
        "student_name": sp.full_name,
        "absence_alerts": [
            {"id": alert.id, "message": alert.body_text, "created_at": alert.created_at.isoformat()}
            for alert in alerts
        ],
        "academic_year": ay.name if ay else "2026-2027",
        "class_name": enr_row[1].name if enr_row else None,
        "section_name": enr_row[2].name if enr_row and enr_row[2] else None,
        "class_teacher": class_teacher_info,
        "cumulative": {
            "total_sessions": total_sessions,
            "present": present_cnt,
            "absent": absent_cnt,
            "late": late_cnt,
            "excused": excused_cnt,
            "attendance_percentage": attendance_pct,
            "chronic_absentee_warning": chronic_absentee_warning,
        },
        "monthly_stats": {
            "month": month_key,
            "month_label": month_label,
            "total_sessions": m_sessions,
            "present": m_present,
            "absent": m_absent,
            "late": m_late,
            "excused": m_excused,
            "attendance_percentage": m_pct,
        },
        "total_sessions": total_sessions,
        "present": present_cnt,
        "absent": absent_cnt,
        "late": late_cnt,
        "excused": excused_cnt,
        "attendance_percentage": attendance_pct,
        "chronic_absentee_warning": chronic_absentee_warning,
        "is_chronic_absentee": chronic_absentee_warning,
        "daily_register_matrix": daily_register_matrix,
        "leave_applications": leave_applications,
        "data": {
            "student_id": sp.id,
            "student_name": sp.full_name,
            "total_sessions": total_sessions,
            "present": present_cnt,
            "absent": absent_cnt,
            "late": late_cnt,
            "excused": excused_cnt,
            "attendance_percentage": attendance_pct,
            "chronic_absentee_warning": chronic_absentee_warning,
            "is_chronic_absentee": chronic_absentee_warning,
            "daily_register_matrix": daily_register_matrix,
            "leave_applications": leave_applications,
            "class_teacher": class_teacher_info,
        },
    }


@router.post("/leave", status_code=status.HTTP_201_CREATED)
async def request_parent_ward_leave(
    payload: ParentLeaveApplyRequest,
    current_user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
):
    sid = str(payload.student_id)
    # 1. Enforce IDOR and custody guard: must be actively linked to parent
    await validate_parent_of_student(sid, current_user, session)

    sp = await session.get(StudentProfile, sid)
    if not sp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student profile not found.",
        )

    # 2. Check Ward's Enrollment is ACTIVE (HTTP 400 if ALUMNI or inactive)
    lifecycle_val = getattr(sp, "lifecycle_status", None) or getattr(sp, "status", "ACTIVE")
    if str(lifecycle_val).upper() in ["ALUMNI", "WITHDRAWN", "INACTIVE", "SUSPENDED", "PASSED_OUT", "TRANSFERRED"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot apply leave: Student profile lifecycle status is {lifecycle_val} (must be ACTIVE).",
        )

    stmt_enr = (
        select(StudentEnrollment)
        .where(
            StudentEnrollment.student_id == sp.id,
        )
        .order_by(StudentEnrollment.created_at.desc())
        .limit(1)
    )
    enr = (await session.execute(stmt_enr)).scalar_one_or_none()
    if not enr or (enr.status or "").upper() not in ["ACTIVE", "ENROLLED", "PROMOTED"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot apply leave: Ward's enrollment is {enr.status if enr else 'None'} (must be ACTIVE).",
        )

    # 3. Validate end_date >= start_date
    if payload.end_date < payload.start_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="end_date cannot be earlier than start_date.",
        )

    # 4. Resolve Active Academic Session
    stmt_ay = (
        select(AcademicYear)
        .where(
            or_(
                AcademicYear.status == "ACTIVE",
                AcademicYear.name == "2026-2027",
            )
        )
        .order_by(AcademicYear.start_date.desc())
        .limit(1)
    )
    ay = (await session.execute(stmt_ay)).scalar_one_or_none()
    academic_year_id = ay.id if ay else enr.academic_year_id

    # 5. Overlap Conflict Guard: Prevent overlapping active leave applications (PENDING or APPROVED)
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
            detail="An active leave application (PENDING or APPROVED) already overlaps with the selected date range.",
        )

    # 6. Route automatically to the ward's current Class Teacher
    class_teacher_info: Optional[Dict[str, Any]] = None
    if enr.section_id:
        stmt_cta = (
            select(ClassTeacherAssignment, User)
            .join(User, ClassTeacherAssignment.teacher_id == User.id)
            .where(ClassTeacherAssignment.section_id == enr.section_id)
        )
        if academic_year_id:
            stmt_cta = stmt_cta.where(ClassTeacherAssignment.session_id == academic_year_id)
        cta_row = (await session.execute(stmt_cta)).first()
        if cta_row:
            tch = cta_row[1]
            class_teacher_info = {
                "teacher_id": str(tch.id),
                "teacher_name": tch.name,
                "email": tch.email,
            }

    # 7. Create StudentLeaveApplication with applied_by = "PARENT"
    leave_id = generate_id("sla")
    leave = StudentLeaveApplication(
        id=leave_id,
        school_id=current_user.get("school_id") or "sch-main",
        student_id=sp.id,
        section_id=enr.section_id,
        academic_year_id=academic_year_id or "ay-2026",
        start_date=payload.start_date,
        end_date=payload.end_date,
        leave_category=payload.leave_type.upper(),
        reason_text=payload.reason.strip(),
        attachment_url=payload.attachment_url,
        status="PENDING",
        applied_by="PARENT",
    )
    session.add(leave)
    await session.flush()

    # 8. Write Audit Event PARENT_REQUESTED_LEAVE
    audit = AuditLog(
        id=generate_id("aud"),
        actor_user_id=current_user.get("user_id"),
        action="PARENT_REQUESTED_LEAVE",
        target_type="student_leave_application",
        target_id=str(leave.id),
        details=json.dumps({
            "leave_id": leave.id,
            "student_id": sp.id,
            "section_id": enr.section_id,
            "start_date": leave.start_date.isoformat(),
            "end_date": leave.end_date.isoformat(),
            "leave_type": payload.leave_type,
            "applied_by": "PARENT",
            "class_teacher": class_teacher_info,
        }),
    )
    session.add(audit)
    await session.commit()

    total_days = (leave.end_date - leave.start_date).days + 1
    return {
        "status": "success",
        "message": "Leave application submitted to class teacher successfully.",
        "leave": {
            "id": leave.id,
            "student_id": leave.student_id,
            "section_id": leave.section_id,
            "start_date": leave.start_date.isoformat(),
            "end_date": leave.end_date.isoformat(),
            "total_days": max(1, total_days),
            "leave_type": leave.leave_category,
            "reason": leave.reason_text,
            "status": leave.status,
            "applied_by": "PARENT",
            "class_teacher": class_teacher_info,
        },
        "data": {
            "id": leave.id,
            "student_id": leave.student_id,
            "status": leave.status,
            "applied_by": "PARENT",
        },
    }


@router.patch("/leave/{leave_id}/cancel")
async def cancel_parent_ward_leave(
    leave_id: str,
    current_user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
):
    leave = await session.get(StudentLeaveApplication, leave_id)
    if not leave:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Leave application not found.",
        )

    # 1. Enforce IDOR and custody guard: verify leave belongs to a ward linked to the guardian
    await validate_parent_of_student(str(leave.student_id), current_user, session)

    # 2. Allow cancellation only if status == "PENDING"
    if leave.status != "PENDING":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot cancel leave application with status '{leave.status}'. Only PENDING leaves can be cancelled.",
        )

    # 3. Cancel Leave
    leave.status = "CANCELLED"
    leave.updated_at = datetime.now(timezone.utc)

    # 4. Write Audit Event PARENT_CANCELLED_LEAVE
    audit = AuditLog(
        id=generate_id("aud"),
        actor_user_id=current_user.get("user_id"),
        action="PARENT_CANCELLED_LEAVE",
        target_type="student_leave_application",
        target_id=str(leave.id),
        details=json.dumps({
            "leave_id": leave.id,
            "student_id": leave.student_id,
            "previous_status": "PENDING",
            "new_status": "CANCELLED",
        }),
    )
    session.add(audit)
    await session.commit()

    return {
        "status": "success",
        "message": "Leave application cancelled successfully.",
        "leave_id": leave.id,
        "status": "CANCELLED",
    }


# Also support DELETE as alias for frontend convenience
@router.delete("/leave/{leave_id}")
async def delete_parent_ward_leave_alias(
    leave_id: str,
    current_user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
):
    return await cancel_parent_ward_leave(leave_id, current_user, session)
