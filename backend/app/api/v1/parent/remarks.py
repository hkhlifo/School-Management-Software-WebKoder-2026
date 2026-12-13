from datetime import datetime, timezone
import json
from typing import Any, Dict, List, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.parent.deps import require_parent, validate_parent_of_student
from app.db.base import generate_id
from app.db.session import get_db_session
from app.models.audit import AuditLog
from app.models.principal import StudentTermRemark
from app.models.student_lifecycle import StudentProfile
from app.models.user import User

router = APIRouter(prefix="/remarks", tags=["Parent Ward Remarks & Acknowledgment"])


@router.get("")
async def get_parent_ward_remarks(
    student_id: str = Query(..., description="Target ward student ID"),
    current_user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Fetch homeroom conduct and academic remarks for student_id (from MC-T09),
    including parent acknowledgment status and teacher info.
    """
    sid = str(student_id)
    # 1. Enforce IDOR and custody guard
    await validate_parent_of_student(sid, current_user, session)

    sp = await session.get(StudentProfile, sid)
    if not sp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student profile not found.",
        )

    # 2. Query homeroom remarks for this student
    stmt = (
        select(StudentTermRemark, User)
        .outerjoin(User, StudentTermRemark.teacher_id == User.id)
        .where(StudentTermRemark.student_id == sp.id)
        .order_by(StudentTermRemark.created_at.desc())
    )
    rows = (await session.execute(stmt)).all()

    remarks_list: List[Dict[str, Any]] = []
    unacknowledged_count = 0

    for rem, tch in rows:
        is_ack = bool(rem.parent_acknowledged)
        if not is_ack:
            unacknowledged_count += 1

        remarks_list.append({
            "id": rem.id,
            "remark_id": rem.id,
            "student_id": rem.student_id,
            "student_name": sp.full_name,
            "session_id": rem.session_id,
            "section_id": rem.section_id,
            "term_name": rem.term_name,
            "remarks": rem.remarks,
            "teacher_id": rem.teacher_id,
            "teacher_name": tch.name if tch else None,
            "teacher_email": tch.email if tch else None,
            "parent_acknowledged": is_ack,
            "parent_acknowledged_at": (
                rem.parent_acknowledged_at.isoformat()
                if rem.parent_acknowledged_at
                else None
            ),
            "acknowledged_by_user_id": rem.acknowledged_by_user_id,
            "created_at": rem.created_at.isoformat() if rem.created_at else None,
        })

    return {
        "status": "success",
        "student_id": sp.id,
        "student_name": sp.full_name,
        "unacknowledged_count": unacknowledged_count,
        "remarks": remarks_list,
        "data": remarks_list,
    }


@router.post("/{remark_id}/acknowledge")
async def acknowledge_parent_ward_remark(
    remark_id: str,
    current_user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Verify remark_id belongs to a linked ward (HTTP 403 otherwise).
    Mark parent_acknowledged = True, parent_acknowledged_at = utcnow(), acknowledged_by_user_id = current_user.id.
    Write audit event PARENT_ACKNOWLEDGED_REMARK to audit_logs.
    """
    rem = await session.get(StudentTermRemark, remark_id)
    if not rem:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Remark not found.",
        )

    # 1. Enforce IDOR & custody guard: verify remark belongs to a linked ward
    await validate_parent_of_student(str(rem.student_id), current_user, session)

    # 2. Update remark acknowledgment
    now_utc = datetime.now(timezone.utc)
    rem.parent_acknowledged = True
    rem.parent_acknowledged_at = now_utc
    rem.acknowledged_by_user_id = current_user["user_id"]
    rem.updated_at = now_utc

    # 3. Write Audit Event PARENT_ACKNOWLEDGED_REMARK
    audit = AuditLog(
        id=generate_id("aud"),
        actor_user_id=current_user["user_id"],
        action="PARENT_ACKNOWLEDGED_REMARK",
        target_type="student_term_remarks",
        target_id=str(rem.id),
        details=json.dumps({
            "remark_id": rem.id,
            "student_id": rem.student_id,
            "term_name": rem.term_name,
            "acknowledged_at": now_utc.isoformat(),
        }),
    )
    session.add(audit)
    await session.commit()

    return {
        "status": "success",
        "message": "Homeroom remark acknowledged successfully.",
        "remark_id": rem.id,
        "parent_acknowledged": True,
        "parent_acknowledged_at": now_utc.isoformat(),
    }
