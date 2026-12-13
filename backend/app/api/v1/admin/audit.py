from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_admin
from app.db.session import get_db_session
from app.models.audit import AuditLog

router = APIRouter(prefix="/audit-logs", tags=["Admin Audit Logs"])


@router.get("")
async def list_audit_logs(
    ctx: Dict[str, Any] = Depends(require_admin),
    action: Optional[str] = Query(None),
    target_type: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    limit: int = Query(25, ge=1, le=100),
    session: AsyncSession = Depends(get_db_session),
):
    school_id = ctx.get("school_id")
    if ctx.get("role") != "super_admin" and not school_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant context required.",
        )

    offset = (page - 1) * limit
    stmt = select(AuditLog)
    count_stmt = select(func.count(AuditLog.id))
    if school_id:
        stmt = stmt.where(AuditLog.school_id == school_id)
        count_stmt = count_stmt.where(AuditLog.school_id == school_id)

    if action:
        stmt = stmt.where(AuditLog.action == action)
        count_stmt = count_stmt.where(AuditLog.action == action)
    if target_type:
        stmt = stmt.where(AuditLog.target_type == target_type)
        count_stmt = count_stmt.where(AuditLog.target_type == target_type)

    total = (await session.scalar(count_stmt)) or 0
    stmt = stmt.order_by(desc(AuditLog.created_at)).offset(offset).limit(limit)
    res = await session.execute(stmt)
    logs = res.scalars().all()

    return {
        "success": True,
        "data": [
            {
                "id": log.id,
                "actor_user_id": log.actor_user_id,
                "action": log.action,
                "target_type": log.target_type,
                "target_id": log.target_id,
                "details": log.details,
                "ip_address": log.ip_address,
                "created_at": log.created_at.isoformat() if log.created_at else None,
            }
            for log in logs
        ],
        "meta": {"total": total, "page": page, "limit": limit},
    }
