import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.student.deps import require_student
from app.db.session import get_db_session
from app.models.academic import AcademicYear, Class, ClassSubject, Section, Subject
from app.models.fee_ledger import StudentFeeLedger
from app.models.portal_extensions import (
    Homework,
    HomeworkSubmission,
    SyllabusLessonLog,
)
from app.models.principal import (
    StudentAssessmentMark,
    StudentAttendanceRecord,
    TimetableSlot,
)
from app.models.student_lifecycle import StudentEnrollment, StudentProfile
from app.models.user import User

router = APIRouter(prefix="/dashboard", tags=["Student Dashboard"])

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


@router.get("/stats")
async def get_student_dashboard_stats(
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

    student_id = sp.id

    # 1. Resolve Active Enrollment & Academic Session
    stmt_enr = (
        select(StudentEnrollment, AcademicYear, Class, Section)
        .join(AcademicYear, StudentEnrollment.academic_year_id == AcademicYear.id)
        .join(Class, StudentEnrollment.class_id == Class.id)
        .outerjoin(Section, StudentEnrollment.section_id == Section.id)
        .where(
            StudentEnrollment.student_id == student_id,
            StudentEnrollment.status == "ACTIVE",
        )
        .order_by(AcademicYear.start_date.desc())
        .limit(1)
    )
    enr_row = (await session.execute(stmt_enr)).first()

    section_id = None
    class_id = None
    session_id = None

    if enr_row:
        enr, ay, cls, sec = enr_row
        section_id = sec.id if sec else None
        class_id = cls.id
        session_id = ay.id
    elif sp.current_academic_year_id:
        session_id = sp.current_academic_year_id

    # Server IST Timestamp
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    server_timestamp_iso = datetime.now(ist_tz).isoformat()
    today_dt = date.today()
    today_str = today_dt.isoformat()

    # 2. Attendance Telemetry & Chronic Absentee Math
    stmt_att = select(StudentAttendanceRecord).where(
        StudentAttendanceRecord.student_id == student_id
    )
    if session_id:
        stmt_att = stmt_att.where(
            or_(
                StudentAttendanceRecord.session_id == session_id,
                StudentAttendanceRecord.academic_year_id == session_id,
                StudentAttendanceRecord.session_id.is_(None),
            )
        )
    att_records = (await session.execute(stmt_att)).scalars().all()

    total_sessions = len(att_records)
    present_count = 0
    absent_count = 0
    late_count = 0
    excused_count = 0
    today_status = "NOT_MARKED_YET"

    for r in att_records:
        st = (r.status or "").upper()
        if st == "PRESENT":
            present_count += 1
        elif st == "ABSENT":
            absent_count += 1
        elif st == "LATE":
            late_count += 1
        elif st == "EXCUSED":
            excused_count += 1

        rec_date_str = r.attendance_date or (r.date.isoformat() if r.date else "")
        if rec_date_str == today_str:
            today_status = st if st in ("PRESENT", "ABSENT", "LATE", "EXCUSED") else "NOT_MARKED_YET"

    attended_count = present_count + late_count + excused_count

    if total_sessions > 0:
        attendance_percentage = round((attended_count / total_sessions) * 100.0, 1)
        ratio = attended_count / total_sessions
        if ratio >= 0.75:
            is_chronic = False
            safe_buffer_days = math.floor((attended_count - 0.75 * total_sessions) / 0.75)
            recovery_days_needed = 0
        else:
            is_chronic = True
            safe_buffer_days = 0
            recovery_days_needed = math.ceil((0.75 * total_sessions - attended_count) / 0.25)
    else:
        attendance_percentage = 100.0
        is_chronic = False
        safe_buffer_days = 0
        recovery_days_needed = 0

    attendance_health = {
        "total_sessions": total_sessions,
        "present_count": present_count,
        "absent_count": absent_count,
        "late_count": late_count,
        "excused_count": excused_count,
        "attendance_percentage": attendance_percentage,
        "is_chronic_absentee": is_chronic,
        "safe_buffer_days": max(0, safe_buffer_days),
        "recovery_days_needed": max(0, recovery_days_needed),
        "today_status": today_status,
    }

    # 3. Academic Pulse: Inherited Subjects, Syllabus & Latest Assessment
    inherited_subjects_count = 0
    if class_id:
        stmt_sub_cnt = select(func.count(ClassSubject.id)).where(ClassSubject.class_id == class_id)
        inherited_subjects_count = (await session.scalar(stmt_sub_cnt)) or 0

    total_syllabus_topics = 0
    completed_syllabus_topics = 0
    if section_id:
        stmt_syl = select(SyllabusLessonLog).where(SyllabusLessonLog.section_id == section_id)
        if session_id:
            stmt_syl = stmt_syl.where(SyllabusLessonLog.academic_year_id == session_id)
        syl_logs = (await session.execute(stmt_syl)).scalars().all()
        total_syllabus_topics = len(syl_logs)
        completed_syllabus_topics = sum(1 for s in syl_logs if (s.completion_status or "").upper() == "COMPLETED")

    syllabus_pct = (
        round((completed_syllabus_topics / total_syllabus_topics) * 100.0, 1)
        if total_syllabus_topics > 0
        else 0.0
    )

    # Latest Assessment
    stmt_sam = (
        select(StudentAssessmentMark, Subject)
        .outerjoin(Subject, StudentAssessmentMark.offering_id == Subject.id)
        .where(StudentAssessmentMark.student_id == student_id)
        .order_by(StudentAssessmentMark.updated_at.desc(), StudentAssessmentMark.created_at.desc())
        .limit(1)
    )
    sam_row = (await session.execute(stmt_sam)).first()
    latest_assessment = None
    if sam_row:
        sam, subj = sam_row
        max_m = float(sam.max_marks) if sam.max_marks else 100.0
        pct = round((float(sam.marks_obtained) / max_m) * 100.0, 1) if max_m > 0 else 0.0
        latest_assessment = {
            "subject_name": subj.name if subj else (sam.offering_id.replace("sub-", "").title()),
            "exam_title": sam.term_name or "Term Assessment",
            "marks_obtained": float(sam.marks_obtained),
            "max_marks": max_m,
            "percentage": pct,
            "grade": sam.grade_letter,
        }

    academic_pulse = {
        "inherited_subjects_count": inherited_subjects_count,
        "completed_syllabus_topics": completed_syllabus_topics,
        "total_syllabus_topics": total_syllabus_topics,
        "syllabus_completion_percentage": syllabus_pct,
        "latest_assessment": latest_assessment,
    }

    # 4. Homework & Urgent Action Queue
    hw_rows: List[tuple] = []
    if section_id:
        stmt_hw = (
            select(Homework, HomeworkSubmission)
            .outerjoin(
                HomeworkSubmission,
                (Homework.id == HomeworkSubmission.homework_id)
                & (HomeworkSubmission.student_id == student_id),
            )
            .where(
                Homework.section_id == section_id,
                Homework.status != "DRAFT",
            )
            .order_by(Homework.due_date.asc())
        )
        hw_rows = (await session.execute(stmt_hw)).all()

    total_active_assignments = len(hw_rows)
    due_within_48h_count = 0
    past_due_count = 0

    urgent_action_queue: List[Dict[str, Any]] = []

    # Chronic Absentee Urgent Item
    if is_chronic:
        urgent_action_queue.append({
            "item_id": "att-watchlist",
            "item_type": "ATTENDANCE_WATCHLIST",
            "title": f"Chronic Absentee Watchlist ({attendance_percentage}%)",
            "subtitle": f"Attend next {recovery_days_needed} consecutive classes to reach 75.0% threshold.",
            "due_date": None,
            "severity": "CRITICAL",
            "target_route": "/student/attendance",
        })

    threshold_48h = today_dt + timedelta(days=2)

    for hw, sub in hw_rows:
        is_sub = sub is not None and (sub.status or "").upper() in ("SUBMITTED", "GRADED")
        if not is_sub:
            if hw.due_date < today_dt:
                past_due_count += 1
                urgent_action_queue.append({
                    "item_id": f"hw-{hw.id}",
                    "item_type": "HOMEWORK_DUE",
                    "title": f"Overdue: {hw.title}",
                    "subtitle": f"Due date was {hw.due_date.isoformat()}",
                    "due_date": hw.due_date.isoformat(),
                    "severity": "CRITICAL",
                    "target_route": "/student/assignments",
                })
            elif hw.due_date <= threshold_48h:
                due_within_48h_count += 1
                urgent_action_queue.append({
                    "item_id": f"hw-{hw.id}",
                    "item_type": "HOMEWORK_DUE",
                    "title": f"Due Soon: {hw.title}",
                    "subtitle": f"Due by {hw.due_date.isoformat()}",
                    "due_date": hw.due_date.isoformat(),
                    "severity": "HIGH" if hw.due_date == today_dt else "MEDIUM",
                    "target_route": "/student/assignments",
                })

    homework_summary = {
        "total_active_assignments": total_active_assignments,
        "due_within_48h_count": due_within_48h_count,
        "past_due_count": past_due_count,
    }

    # 5. Fee Summary & Urgent Ledger Items
    stmt_fee = select(StudentFeeLedger).where(StudentFeeLedger.student_id == student_id)
    if session_id:
        stmt_fee = stmt_fee.where(StudentFeeLedger.academic_year_id == session_id)
    ledgers = (await session.execute(stmt_fee)).scalars().all()

    total_due_amount = float(sum(l.total_amount for l in ledgers))
    total_paid_amount = float(sum(l.paid_amount for l in ledgers))
    pending_balance = float(sum(l.balance_amount for l in ledgers))
    overdue_count = 0
    unpaid_due_dates: List[date] = []

    for l in ledgers:
        bal = float(l.balance_amount)
        if bal > 0:
            unpaid_due_dates.append(l.due_date)
            if l.due_date < today_dt:
                overdue_count += 1
                urgent_action_queue.append({
                    "item_id": f"fee-{l.id}",
                    "item_type": "FEE_INSTALLMENT_DUE",
                    "title": "Overdue Fee Installment",
                    "subtitle": f"Pending balance: ₹{bal:,.2f} (Due {l.due_date.isoformat()})",
                    "due_date": l.due_date.isoformat(),
                    "severity": "CRITICAL",
                    "target_route": "/student/fees",
                })
            elif l.due_date <= threshold_48h:
                urgent_action_queue.append({
                    "item_id": f"fee-{l.id}",
                    "item_type": "FEE_INSTALLMENT_DUE",
                    "title": "Upcoming Fee Installment",
                    "subtitle": f"Pending balance: ₹{bal:,.2f} (Due {l.due_date.isoformat()})",
                    "due_date": l.due_date.isoformat(),
                    "severity": "HIGH",
                    "target_route": "/student/fees",
                })

    next_due_date = min(unpaid_due_dates).isoformat() if unpaid_due_dates else None

    fee_summary = {
        "total_due_amount": round(total_due_amount, 2),
        "total_paid_amount": round(total_paid_amount, 2),
        "pending_balance": round(pending_balance, 2),
        "next_due_date": next_due_date,
        "overdue_installments_count": overdue_count,
    }

    # 6. Today's Timetable Schedule (Periods 1 to 8)
    day_of_week = today_dt.isoweekday()  # 1 = Mon, ..., 6 = Sat, 7 = Sun
    today_schedule: List[Dict[str, Any]] = []

    slots_by_period: Dict[int, Any] = {}
    if section_id and day_of_week <= 6:
        stmt_slots = (
            select(TimetableSlot, Subject, User)
            .outerjoin(Subject, TimetableSlot.offering_id == Subject.id)
            .outerjoin(User, TimetableSlot.teacher_id == User.id)
            .where(
                TimetableSlot.section_id == section_id,
                TimetableSlot.day_of_week == day_of_week,
            )
        )
        if session_id:
            stmt_slots = stmt_slots.where(TimetableSlot.session_id == session_id)
        slot_rows = (await session.execute(stmt_slots)).all()
        for sl, sb, tch in slot_rows:
            slots_by_period[sl.period_number] = (sl, sb, tch)

    for p_num in range(1, 9):
        timing = DEFAULT_PERIOD_TIMINGS.get(p_num, ("00:00", "00:00"))
        if p_num in slots_by_period:
            sl, sb, tch = slots_by_period[p_num]
            today_schedule.append({
                "slot_id": sl.id,
                "period_number": p_num,
                "start_time": sl.start_time or timing[0],
                "end_time": sl.end_time or timing[1],
                "subject_id": sb.id if sb else sl.offering_id,
                "subject_name": sb.name if sb else sl.offering_id.replace("sub-", "").title(),
                "subject_code": sb.code if sb else None,
                "teacher_id": tch.id if tch else sl.teacher_id,
                "teacher_name": tch.name if tch else None,
            })
        else:
            today_schedule.append({
                "slot_id": None,
                "period_number": p_num,
                "start_time": timing[0],
                "end_time": timing[1],
                "subject_id": None,
                "subject_name": None,
                "subject_code": None,
                "teacher_id": None,
                "teacher_name": None,
            })

    return {
        "server_timestamp_iso": server_timestamp_iso,
        "attendance_health": attendance_health,
        "academic_pulse": academic_pulse,
        "homework_summary": homework_summary,
        "fee_summary": fee_summary,
        "urgent_action_queue": urgent_action_queue,
        "today_schedule": today_schedule,
    }
