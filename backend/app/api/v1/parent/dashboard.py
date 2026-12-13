from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.parent.deps import require_parent, validate_parent_of_student
from app.db.session import get_db_session
from app.models.academic import AcademicYear, Class, Section, Subject
from app.models.fee_ledger import StudentFeeLedger
from app.models.portal_extensions import Homework, HomeworkSubmission
from app.models.principal import (
    StudentAssessmentMark,
    StudentAttendanceRecord,
    StudentTermRemark,
)
from app.models.student_lifecycle import (
    GuardianProfile,
    GuardianRelationship,
    StudentEnrollment,
    StudentGuardian,
    StudentProfile,
)

router = APIRouter(prefix="/dashboard", tags=["Parent Dashboard"])


async def _resolve_active_wards(
    session: AsyncSession,
    guardian_user_id: str,
    school_id: str,
) -> List[StudentProfile]:
    student_map: Dict[str, StudentProfile] = {}

    # 1. StudentGuardian
    stmt_sg = (
        select(StudentGuardian, StudentProfile)
        .join(StudentProfile, StudentGuardian.student_id == StudentProfile.id)
        .where(
            StudentGuardian.guardian_user_id == guardian_user_id,
            StudentGuardian.access_status == "ACTIVE",
        )
    )
    if school_id:
        stmt_sg = stmt_sg.where(StudentGuardian.school_id == school_id)
    sg_rows = (await session.execute(stmt_sg)).all()
    for sg, sp in sg_rows:
        student_map[sp.id] = sp

    # 2. GuardianRelationship
    stmt_gr = (
        select(GuardianRelationship, StudentProfile)
        .join(GuardianProfile, GuardianRelationship.guardian_profile_id == GuardianProfile.id)
        .join(StudentProfile, GuardianRelationship.student_id == StudentProfile.id)
        .where(
            GuardianProfile.user_id == guardian_user_id,
            GuardianRelationship.status == "ACTIVE",
        )
    )
    if school_id:
        stmt_gr = stmt_gr.where(GuardianRelationship.school_id == school_id)
    gr_rows = (await session.execute(stmt_gr)).all()
    for gr, sp in gr_rows:
        if getattr(gr, "access_status", "ACTIVE") == "ACTIVE" and sp.id not in student_map:
            student_map[sp.id] = sp

    # 3. Direct parent_id
    stmt_sp = select(StudentProfile).where(StudentProfile.parent_id == guardian_user_id)
    if school_id:
        stmt_sp = stmt_sp.where(StudentProfile.school_id == school_id)
    sp_rows = (await session.execute(stmt_sp)).scalars().all()
    for sp in sp_rows:
        if sp.id not in student_map:
            student_map[sp.id] = sp

    return list(student_map.values())


async def compute_ward_telemetry(
    session: AsyncSession,
    sp: StudentProfile,
    school_id: str,
    today_dt: date,
) -> Dict[str, Any]:
    # 1. Active Enrollment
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

    section_id = enr_row[3].id if enr_row and enr_row[3] else None
    section_name = enr_row[3].name if enr_row and enr_row[3] else None
    class_id = enr_row[2].id if enr_row and enr_row[2] else None
    class_name = enr_row[2].name if enr_row and enr_row[2] else None
    session_id = enr_row[1].id if enr_row and enr_row[1] else sp.current_academic_year_id
    roll_number = enr_row[0].roll_number if enr_row and enr_row[0] else None

    # 2. Attendance & Chronic Absentee Calculation
    stmt_att = select(StudentAttendanceRecord).where(
        StudentAttendanceRecord.student_id == sp.id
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
    present_count = sum(1 for r in att_records if (r.status or "").upper() == "PRESENT")
    late_count = sum(1 for r in att_records if (r.status or "").upper() == "LATE")
    excused_count = sum(1 for r in att_records if (r.status or "").upper() == "EXCUSED")
    absent_count = sum(1 for r in att_records if (r.status or "").upper() == "ABSENT")

    attended = present_count + late_count + excused_count
    if total_sessions > 0:
        att_pct = round((attended / total_sessions) * 100.0, 1)
        is_chronic = att_pct < 75.0
    else:
        att_pct = 100.0
        is_chronic = False

    # 3. Homework / Assignments & 48h Queue
    hw_rows = []
    if section_id:
        stmt_hw = (
            select(Homework, HomeworkSubmission)
            .outerjoin(
                HomeworkSubmission,
                (Homework.id == HomeworkSubmission.homework_id)
                & (HomeworkSubmission.student_id == sp.id),
            )
            .where(
                Homework.section_id == section_id,
                Homework.status != "DRAFT",
            )
            .order_by(Homework.due_date.asc())
        )
        hw_rows = (await session.execute(stmt_hw)).all()

    pending_assignments = 0
    overdue_assignments = 0
    hw_action_items: List[Dict[str, Any]] = []
    threshold_48h = today_dt + timedelta(days=2)

    for hw, sub in hw_rows:
        is_submitted = sub is not None and (sub.status or "").upper() in ("SUBMITTED", "GRADED")
        if not is_submitted:
            pending_assignments += 1
            if hw.due_date < today_dt:
                overdue_assignments += 1
                hw_action_items.append({
                    "item_id": f"hw-{hw.id}",
                    "item_type": "OVERDUE_HOMEWORK",
                    "student_id": sp.id,
                    "student_name": sp.full_name,
                    "title": f"Overdue: {hw.title}",
                    "subtitle": f"Due date was {hw.due_date.isoformat()}",
                    "due_date": hw.due_date.isoformat(),
                    "severity": "CRITICAL",
                    "action_label": "Submit Homework",
                    "action_url": f"/parent/assignments?student_id={sp.id}",
                })
            elif hw.due_date <= threshold_48h:
                hw_action_items.append({
                    "item_id": f"hw-{hw.id}",
                    "item_type": "UPCOMING_HOMEWORK",
                    "student_id": sp.id,
                    "student_name": sp.full_name,
                    "title": f"Due Soon: {hw.title}",
                    "subtitle": f"Due by {hw.due_date.isoformat()}",
                    "due_date": hw.due_date.isoformat(),
                    "severity": "HIGH",
                    "action_label": "View Homework",
                    "action_url": f"/parent/assignments?student_id={sp.id}",
                })

    # 4. Fee Installments & Balance
    stmt_fee = select(StudentFeeLedger).where(
        StudentFeeLedger.student_id == sp.id,
        StudentFeeLedger.status.in_(["UNPAID", "PENDING", "PARTIALLY_PAID", "OVERDUE"]),
    )
    if session_id:
        stmt_fee = stmt_fee.where(
            or_(
                StudentFeeLedger.academic_year_id == session_id,
                StudentFeeLedger.academic_year_id.is_(None),
            )
        )
    ledgers = (await session.execute(stmt_fee)).scalars().all()
    outstanding_fee = round(float(sum(float(l.balance_amount) for l in ledgers)), 2)

    fee_action_items: List[Dict[str, Any]] = []
    for l in ledgers:
        bal = float(l.balance_amount)
        if bal > 0:
            if l.due_date < today_dt:
                fee_action_items.append({
                    "item_id": f"fee-{l.id}",
                    "item_type": "OVERDUE_FEE",
                    "student_id": sp.id,
                    "student_name": sp.full_name,
                    "title": f"Overdue Fee Installment (₹{bal:,.2f})",
                    "subtitle": f"Due date was {l.due_date.isoformat()}",
                    "due_date": l.due_date.isoformat(),
                    "severity": "CRITICAL",
                    "action_label": "Pay Now",
                    "action_url": f"/parent/fees?student_id={sp.id}",
                    "amount": bal,
                })
            elif l.due_date <= threshold_48h:
                fee_action_items.append({
                    "item_id": f"fee-{l.id}",
                    "item_type": "UPCOMING_FEE",
                    "student_id": sp.id,
                    "student_name": sp.full_name,
                    "title": f"Upcoming Fee Installment (₹{bal:,.2f})",
                    "subtitle": f"Due by {l.due_date.isoformat()}",
                    "due_date": l.due_date.isoformat(),
                    "severity": "HIGH",
                    "action_label": "Pay Installment",
                    "action_url": f"/parent/fees?student_id={sp.id}",
                    "amount": bal,
                })

    # 5. Term GPA & Competition Rank
    stmt_marks = select(StudentAssessmentMark).where(
        StudentAssessmentMark.student_id == sp.id
    )
    if session_id:
        stmt_marks = stmt_marks.where(StudentAssessmentMark.session_id == session_id)
    marks = (await session.execute(stmt_marks)).scalars().all()

    term_gpa = None
    if marks:
        gp_list = [float(m.grade_point) for m in marks if m.grade_point is not None]
        if gp_list:
            term_gpa = round(sum(gp_list) / len(gp_list), 2)
        else:
            pct_list = [
                (float(m.marks_obtained) / float(m.max_marks)) * 10.0
                for m in marks
                if float(m.max_marks or 0) > 0 and (m.grade_letter or "") != "AB"
            ]
            term_gpa = round(sum(pct_list) / len(pct_list), 2) if pct_list else None

    competition_rank = None
    if section_id:
        stmt_sec_marks = select(StudentAssessmentMark).where(
            StudentAssessmentMark.section_id == section_id
        )
        if session_id:
            stmt_sec_marks = stmt_sec_marks.where(StudentAssessmentMark.session_id == session_id)
        all_marks = (await session.execute(stmt_sec_marks)).scalars().all()

        student_totals: Dict[str, Dict[str, float]] = {}
        for m in all_marks:
            if m.student_id not in student_totals:
                student_totals[m.student_id] = {"obtained": 0.0, "max": 0.0}
            if (m.grade_letter or "") != "AB":
                student_totals[m.student_id]["obtained"] += float(m.marks_obtained)
            student_totals[m.student_id]["max"] += float(m.max_marks)

        if sp.id in student_totals:
            score_list = []
            for sid, tot in student_totals.items():
                pct = (tot["obtained"] / tot["max"] * 100.0) if tot["max"] > 0 else 0.0
                score_list.append({"student_id": sid, "pct": pct, "obtained": tot["obtained"]})
            score_list.sort(key=lambda s: (s["pct"], s["obtained"]), reverse=True)

            rank_map = {}
            prev_pct = None
            prev_obt = None
            prev_rank = 1
            for idx, item in enumerate(score_list):
                if idx == 0:
                    rank_map[item["student_id"]] = 1
                    prev_rank = 1
                else:
                    if item["pct"] == prev_pct and item["obtained"] == prev_obt:
                        rank_map[item["student_id"]] = prev_rank
                    else:
                        rank_map[item["student_id"]] = idx + 1
                        prev_rank = idx + 1
                prev_pct = item["pct"]
                prev_obt = item["obtained"]
            competition_rank = rank_map.get(sp.id)

    # 6. Remarks & Chronic Attendance action items
    other_actions: List[Dict[str, Any]] = []
    if is_chronic:
        other_actions.append({
            "item_id": f"att-{sp.id}",
            "item_type": "CHRONIC_ABSENTEE_WARNING",
            "student_id": sp.id,
            "student_name": sp.full_name,
            "title": f"Low Attendance Alert ({att_pct}%)",
            "subtitle": "Attendance below 75% threshold. Mandatory warning issued.",
            "due_date": None,
            "severity": "CRITICAL",
            "action_label": "Submit Leave Note",
            "action_url": f"/parent/attendance?student_id={sp.id}",
        })

    stmt_rem = select(StudentTermRemark).where(StudentTermRemark.student_id == sp.id)
    remarks = (await session.execute(stmt_rem)).scalars().all()
    for r in remarks:
        if r.remarks:
            other_actions.append({
                "item_id": f"rem-{r.id}",
                "item_type": "HOMEROOM_REMARK",
                "student_id": sp.id,
                "student_name": sp.full_name,
                "title": f"Homeroom Remark: {r.term_name}",
                "subtitle": r.remarks[:100],
                "due_date": None,
                "severity": "MEDIUM",
                "action_label": "View Remark",
                "action_url": f"/parent/communications?student_id={sp.id}",
            })

    urgent_queue = other_actions + hw_action_items + fee_action_items

    return {
        "student_id": sp.id,
        "student_name": sp.full_name,
        "admission_number": sp.admission_number,
        "class_id": class_id,
        "class_name": class_name,
        "section_id": section_id,
        "section_name": section_name,
        "roll_number": roll_number,
        "attendance": {
            "percentage": att_pct,
            "total_sessions": total_sessions,
            "present_count": present_count,
            "absent_count": absent_count,
            "late_count": late_count,
            "excused_count": excused_count,
            "is_chronic_absentee": is_chronic,
        },
        "attendance_percentage": att_pct,
        "is_chronic_absentee": is_chronic,
        "pending_assignments_count": pending_assignments,
        "overdue_assignments_count": overdue_assignments,
        "term_gpa": term_gpa,
        "competition_rank": competition_rank,
        "outstanding_fee_balance": outstanding_fee,
        "urgent_action_queue": urgent_queue,
    }


@router.get("/telemetry")
async def get_parent_dashboard_telemetry(
    student_id: Optional[str] = Query(None, description="Target ward student ID"),
    mode: Literal["SCOPED", "FAMILY"] = Query("SCOPED", description="SCOPED or FAMILY mode"),
    current_user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
):
    guardian_user_id = str(current_user["user_id"])
    school_id = str(current_user["school_id"] or "")
    today_dt = date.today()

    active_wards = await _resolve_active_wards(session, guardian_user_id, school_id)
    if not active_wards:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No active wards linked to this guardian.",
        )

    severity_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}

    if mode == "FAMILY":
        # Aggregate across all linked active wards
        wards_telemetry: List[Dict[str, Any]] = []
        merged_queue: List[Dict[str, Any]] = []
        total_outstanding_fee = 0.0
        total_pending_hw = 0
        total_overdue_hw = 0
        att_percentages: List[float] = []
        has_any_chronic = False

        for ward in active_wards:
            w_tel = await compute_ward_telemetry(session, ward, school_id, today_dt)
            wards_telemetry.append(w_tel)
            total_outstanding_fee += w_tel["outstanding_fee_balance"]
            total_pending_hw += w_tel["pending_assignments_count"]
            total_overdue_hw += w_tel["overdue_assignments_count"]
            att_percentages.append(w_tel["attendance_percentage"])
            if w_tel["is_chronic_absentee"]:
                has_any_chronic = True
            merged_queue.extend(w_tel["urgent_action_queue"])

        merged_queue.sort(
            key=lambda x: (
                severity_order.get(x.get("severity", "MEDIUM"), 2),
                x.get("due_date") or "9999-99-99",
            )
        )

        avg_attendance = (
            round(sum(att_percentages) / len(att_percentages), 1)
            if att_percentages
            else 100.0
        )

        return {
            "status": "success",
            "mode": "FAMILY",
            "guardian_id": guardian_user_id,
            "wards_count": len(active_wards),
            "attendance_percentage": avg_attendance,
            "is_chronic_absentee": has_any_chronic,
            "pending_assignments_count": total_pending_hw,
            "overdue_assignments_count": total_overdue_hw,
            "outstanding_fee_balance": round(total_outstanding_fee, 2),
            "urgent_action_queue": merged_queue,
            "wards": wards_telemetry,
            "data": {
                "mode": "FAMILY",
                "attendance_percentage": avg_attendance,
                "is_chronic_absentee": has_any_chronic,
                "pending_assignments_count": total_pending_hw,
                "overdue_assignments_count": total_overdue_hw,
                "outstanding_fee_balance": round(total_outstanding_fee, 2),
                "urgent_action_queue": merged_queue,
                "wards": wards_telemetry,
            },
        }

    else:  # SCOPED mode
        target_sid = str(student_id) if student_id else active_wards[0].id
        await validate_parent_of_student(target_sid, current_user, session)

        target_ward = next((w for w in active_wards if w.id == target_sid), None)
        if not target_ward:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Target ward profile not found.",
            )

        ward_tel = await compute_ward_telemetry(session, target_ward, school_id, today_dt)
        ward_tel["urgent_action_queue"].sort(
            key=lambda x: (
                severity_order.get(x.get("severity", "MEDIUM"), 2),
                x.get("due_date") or "9999-99-99",
            )
        )

        return {
            "status": "success",
            "mode": "SCOPED",
            "student_id": target_sid,
            "student_name": target_ward.full_name,
            **ward_tel,
            "data": {
                "mode": "SCOPED",
                **ward_tel,
            },
        }
