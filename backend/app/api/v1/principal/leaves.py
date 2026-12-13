from datetime import datetime, date
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.principal.deps import require_principal
from app.db.session import get_db_session
from app.models.academic import AcademicYear
from app.models.portal_extensions import StaffLeaveBalance, StaffLeaveRequest, LeaveStatus
from app.models.teacher_lifecycle import TeacherEmployment
from app.models.user import User

router = APIRouter(prefix="/leaves", tags=["Principal Staff Leave Management"])


async def resolve_active_academic_year(session: AsyncSession, school_id: str) -> Optional[AcademicYear]:
    stmt = (
        select(AcademicYear)
        .where(
            AcademicYear.school_id == school_id,
            or_(
                AcademicYear.status == "ACTIVE",
                text("academic_years.status::text = 'ACTIVE'"),
            ),
        )
        .order_by(AcademicYear.created_at.desc())
        .limit(1)
    )
    res = await session.execute(stmt)
    ay = res.scalar_one_or_none()
    if not ay:
        stmt_fb = select(AcademicYear).where(AcademicYear.school_id == school_id).order_by(AcademicYear.created_at.desc()).limit(1)
        res_fb = await session.execute(stmt_fb)
        ay = res_fb.scalar_one_or_none()
    return ay


class SetLeaveBalanceRequest(BaseModel):
    staff_id: str
    casual_leave_total: Optional[int] = 12
    sick_leave_total: Optional[int] = 10
    earned_leave_total: Optional[int] = 15


class ReviewLeaveRequest(BaseModel):
    status: str  # APPROVED, REJECTED
    reviewer_remarks: Optional[str] = None


@router.get("/requests")
async def get_all_leave_requests(
    status_filter: Optional[str] = Query(None, alias="status"),
    user: Dict[str, Any] = Depends(require_principal),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Returns all staff leave requests for the Principal to review and approve/reject.
    """
    school_id = user["school_id"]

    stmt = (
        select(StaffLeaveRequest, User)
        .join(User, StaffLeaveRequest.staff_id == User.id)
        .where(StaffLeaveRequest.school_id == school_id)
        .order_by(StaffLeaveRequest.created_at.desc())
    )
    if status_filter:
        stmt = stmt.where(StaffLeaveRequest.status == status_filter.upper())

    res = await session.execute(stmt)
    records = res.all()

    requests_data = []
    for req, u in records:
        requests_data.append({
            "id": req.id,
            "staff_id": req.staff_id,
            "staff_name": getattr(u, "name", None) or getattr(u, "full_name", None) or u.email,
            "email": u.email,
            "leave_type": req.leave_type,
            "start_date": req.start_date.isoformat(),
            "end_date": req.end_date.isoformat(),
            "reason": req.reason,
            "status": req.status,
            "reviewer_remarks": req.reviewer_remarks,
            "created_at": req.created_at.isoformat(),
        })

    return {
        "status": "success",
        "data": {
            "total_requests": len(requests_data),
            "requests": requests_data,
        },
    }


@router.post("/requests/{request_id}/review")
async def review_leave_request(
    request_id: str,
    payload: ReviewLeaveRequest,
    user: Dict[str, Any] = Depends(require_principal),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Principal approves or rejects a staff leave application.
    If approved, automatically increments the teacher's used balance.
    """
    school_id = user["school_id"]

    req = await session.get(StaffLeaveRequest, request_id)
    if not req or req.school_id != school_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Leave request not found.",
        )

    current_status = (req.status or "").upper()
    if current_status != "PENDING":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Leave request has already been reviewed (current status: {current_status}). Only PENDING requests can be reviewed.",
        )

    action_status = payload.status.upper()
    if action_status not in ["APPROVED", "REJECTED"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Status must be APPROVED or REJECTED.",
        )

    req.status = action_status
    req.reviewer_remarks = payload.reviewer_remarks
    req.updated_at = datetime.utcnow()

    # If approved, deduct from balance
    if action_status == "APPROVED":
        # Resolve active session
        ay = await resolve_active_academic_year(session, school_id)
        if not ay:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No active academic session found for this school.",
            )
        stmt_check = select(AcademicYear.id).where(AcademicYear.id == ay.id).limit(1)
        valid_ay_id = (await session.execute(stmt_check)).scalar_one_or_none()
        if not valid_ay_id:
            stmt_any = select(AcademicYear.id).order_by(AcademicYear.created_at.desc()).limit(1)
            valid_ay_id = (await session.execute(stmt_any)).scalar_one_or_none()
        ay_id = valid_ay_id or ay.id

        # Calculate leave duration (days)
        delta = (req.end_date - req.start_date).days + 1
        days = max(1, delta)

        stmt_bal = select(StaffLeaveBalance).where(
            StaffLeaveBalance.school_id == school_id,
            StaffLeaveBalance.staff_id == req.staff_id,
            StaffLeaveBalance.academic_year_id == ay_id,
        ).limit(1)
        res_bal = await session.execute(stmt_bal)
        bal = res_bal.scalar_one_or_none()

        if not bal:
            bal = StaffLeaveBalance(
                school_id=school_id,
                staff_id=req.staff_id,
                academic_year_id=ay_id,
                casual_leave_total=12,
                casual_leave_used=0,
                sick_leave_total=10,
                sick_leave_used=0,
                earned_leave_total=15,
                earned_leave_used=0,
            )
            session.add(bal)
            await session.flush()

        lt = req.leave_type.upper()
        if "CASUAL" in lt:
            bal.casual_leave_used += days
        elif "SICK" in lt:
            bal.sick_leave_used += days
        elif "EARNED" in lt:
            bal.earned_leave_used += days

    await session.flush()

    return {
        "status": "success",
        "message": f"Leave request {action_status.lower()} successfully.",
        "data": {
            "request_id": req.id,
            "status": req.status,
            "reviewer_remarks": req.reviewer_remarks,
        },
    }


@router.post("/balances")
async def set_staff_leave_balance(
    payload: SetLeaveBalanceRequest,
    user: Dict[str, Any] = Depends(require_principal),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Principal sets or updates annual leave quota for a teacher.
    """
    school_id = user["school_id"]

    ay = await resolve_active_academic_year(session, school_id)
    if not ay:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active academic session found for this school.",
        )
    stmt_check = select(AcademicYear.id).where(
        AcademicYear.id == ay.id,
        AcademicYear.school_id == school_id,
    ).limit(1)
    valid_ay_id = (await session.execute(stmt_check)).scalar_one_or_none()
    ay_id = valid_ay_id or ay.id

    staff_user = await session.get(User, payload.staff_id)
    if not staff_user or staff_user.school_id != school_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Staff member not found in this school.",
        )

    stmt_bal = select(StaffLeaveBalance).where(
        StaffLeaveBalance.school_id == school_id,
        StaffLeaveBalance.staff_id == payload.staff_id,
        StaffLeaveBalance.academic_year_id == ay_id,
    ).limit(1)
    res_bal = await session.execute(stmt_bal)
    bal = res_bal.scalar_one_or_none()

    if bal:
        if payload.casual_leave_total is not None:
            bal.casual_leave_total = payload.casual_leave_total
        if payload.sick_leave_total is not None:
            bal.sick_leave_total = payload.sick_leave_total
        if payload.earned_leave_total is not None:
            bal.earned_leave_total = payload.earned_leave_total
    else:
        bal = StaffLeaveBalance(
            school_id=school_id,
            staff_id=payload.staff_id,
            academic_year_id=ay_id,
            casual_leave_total=payload.casual_leave_total or 12,
            sick_leave_total=payload.sick_leave_total or 10,
            earned_leave_total=payload.earned_leave_total or 15,
        )
        session.add(bal)

    await session.flush()

    return {
        "status": "success",
        "message": "Staff leave balances updated successfully.",
        "data": {
            "staff_id": payload.staff_id,
            "casual_leave_total": bal.casual_leave_total,
            "sick_leave_total": bal.sick_leave_total,
            "earned_leave_total": bal.earned_leave_total,
        },
    }
