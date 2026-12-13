from datetime import date, datetime
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.parent.deps import require_parent, validate_parent_of_student
from app.db.session import get_db_session
from app.models.student_lifecycle import StudentProfile, StudentEnrollment, GuardianProfile, GuardianRelationship
from app.models.principal import StudentAttendanceRecord, StudentAssessmentMark
from app.models.fee_ledger import StudentFeeLedger
from app.models.portal_extensions import ParentLeaveNote, LeaveStatus

router = APIRouter()


class LeaveNotePayload(BaseModel):
    student_id: str
    start_date: date
    end_date: date
    reason: str


@router.get("/children")
async def get_parent_children(
    user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
):
    user_id = user["user_id"]
    school_id = user["school_id"]

    # Resolve guardian profile
    stmt_gp = select(GuardianProfile).where(GuardianProfile.user_id == user_id).limit(1)
    res_gp = await session.execute(stmt_gp)
    gp = res_gp.scalar_one_or_none()

    children = []
    if gp:
        stmt_rel = (
            select(StudentProfile, StudentEnrollment)
            .join(GuardianRelationship, StudentProfile.id == GuardianRelationship.student_id)
            .outerjoin(StudentEnrollment, StudentProfile.id == StudentEnrollment.student_id)
            .where(
                GuardianRelationship.guardian_profile_id == gp.id,
                GuardianRelationship.school_id == school_id,
                GuardianRelationship.status == "ACTIVE",
                GuardianRelationship.access_status == "ACTIVE",
                GuardianRelationship.verification_status.in_(
                    ["OTP_VERIFIED", "ADMIN_APPROVED", "VERIFIED", "APPROVED"]
                ),
            )
        )
        res_rel = await session.execute(stmt_rel)
        records = res_rel.all()
        for sp, enr in records:
            children.append({
                "student_id": sp.id,
                "full_name": sp.full_name,
                "admission_number": sp.admission_number,
                "class_id": enr.class_id if enr else None,
                "section_id": enr.section_id if enr else None,
                "roll_number": enr.roll_number if enr else None,
            })
    else:
        # Fallback to direct parent_id link on StudentProfile
        stmt_direct = (
            select(StudentProfile, StudentEnrollment)
            .outerjoin(StudentEnrollment, StudentProfile.id == StudentEnrollment.student_id)
            .where(
                StudentProfile.parent_id == user_id,
                StudentProfile.school_id == school_id,
            )
        )
        res_direct = await session.execute(stmt_direct)
        records = res_direct.all()
        for sp, enr in records:
            children.append({
                "student_id": sp.id,
                "full_name": sp.full_name,
                "admission_number": sp.admission_number,
                "class_id": enr.class_id if enr else None,
                "section_id": enr.section_id if enr else None,
                "roll_number": enr.roll_number if enr else None,
            })

    return {"status": "success", "data": children}


@router.get("/child/{student_id}/telemetry")
async def get_child_telemetry(
    student_id: str,
    user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
):
    # Verify parent has active verified custody of student
    await validate_parent_of_student(student_id, user, session)
    school_id = user["school_id"]

    # Fetch attendance scoped to school
    stmt_att = select(StudentAttendanceRecord).where(
        StudentAttendanceRecord.student_id == student_id,
        StudentAttendanceRecord.school_id == school_id,
    )
    res_att = await session.execute(stmt_att)
    att_records = res_att.scalars().all()

    total_days = len(att_records)
    present_days = sum(1 for r in att_records if r.status == "PRESENT")
    att_pct = round((present_days / total_days * 100), 2) if total_days > 0 else 100.0

    # Fetch fee dues scoped to tenant
    stmt_fee = select(StudentFeeLedger).where(
        StudentFeeLedger.student_id == student_id,
        StudentFeeLedger.tenant_id == school_id,
        StudentFeeLedger.status.in_(["PENDING", "PARTIALLY_PAID"]),
    )
    res_fee = await session.execute(stmt_fee)
    fee_ledgers = res_fee.scalars().all()
    total_due = sum(float(l.balance_amount) for l in fee_ledgers)

    return {
        "status": "success",
        "data": {
            "student_id": student_id,
            "attendance": {
                "total_recorded_days": total_days,
                "present_days": present_days,
                "percentage": att_pct,
            },
            "finance": {
                "total_outstanding_balance": total_due,
                "currency": "INR",
                "pending_installments_count": len(fee_ledgers),
            },
        },
    }


@router.post("/leave-note")
async def submit_leave_note(
    payload: LeaveNotePayload,
    user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
):
    user_id = user["user_id"]
    school_id = user["school_id"]

    # Verify parent has active verified custody of student before submitting leave note
    await validate_parent_of_student(payload.student_id, user, session)

    note = ParentLeaveNote(
        school_id=school_id,
        student_id=payload.student_id,
        parent_user_id=user_id,
        start_date=payload.start_date,
        end_date=payload.end_date,
        reason=payload.reason,
        status=LeaveStatus.PENDING,
    )
    session.add(note)
    await session.commit()
    await session.refresh(note)

    return {"status": "success", "message": "Leave note submitted to class teacher.", "data": {"note_id": note.id}}
