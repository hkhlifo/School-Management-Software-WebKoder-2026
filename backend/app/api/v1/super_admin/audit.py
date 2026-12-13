import json
from typing import Any, Dict, List, Optional
import uuid
from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.super_admin.schemas import AuditLogItem
from app.core.super_admin_deps import require_super_admin
from app.db.session import get_platform_db_session
from app.models.audit import AuditLog
from app.models.tenant import Tenant
from app.models.user import User

router = APIRouter(prefix="/audit-logs", tags=["Super Admin Audit"])


def _parse_details(raw: Optional[str]) -> Dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {"raw": parsed}
    except Exception:
        return {"raw": raw}


@router.get("", response_model=List[AuditLogItem])
async def list_platform_audit_logs(
    tenant_id: Optional[str] = Query(default=None),
    action: Optional[str] = Query(default=None),
    target_type: Optional[str] = Query(default=None),
    role: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _super_admin: User = Depends(require_super_admin),
    session: AsyncSession = Depends(get_platform_db_session),
):
    stmt = (
        select(AuditLog, User.user_type, User.email)
        .outerjoin(User, AuditLog.actor_user_id == User.id)
        .order_by(AuditLog.created_at.desc())
    )

    if tenant_id:
        tenant = None
        try:
            parsed_uuid = uuid.UUID(tenant_id)
            tenant = await session.scalar(
                select(Tenant)
                .where(Tenant.id == parsed_uuid)
                .execution_options(ignore_tenant=True)
            )
        except ValueError:
            tenant = None

        if tenant:
            clauses = [
                AuditLog.target_id == str(tenant.id),
                AuditLog.details.ilike(f"%{tenant.id}%"),
            ]
            if tenant.school_id:
                clauses.extend(
                    [
                        AuditLog.school_id == tenant.school_id,
                        AuditLog.details.ilike(f"%{tenant.school_id}%"),
                    ]
                )
            stmt = stmt.where(or_(*clauses))
        else:
            stmt = stmt.where(
                or_(
                    AuditLog.school_id == tenant_id,
                    AuditLog.target_id == tenant_id,
                    AuditLog.details.ilike(f"%{tenant_id}%"),
                )
            )

    if action:
        stmt = stmt.where(AuditLog.action.ilike(f"%{action.strip()}%"))
    if target_type:
        stmt = stmt.where(AuditLog.target_type == target_type.strip())
    if role:
        stmt = stmt.where(User.user_type == role.strip().lower())

    stmt = stmt.offset(offset).limit(limit).execution_options(ignore_tenant=True)
    rows = (await session.execute(stmt)).all()

    return [
        AuditLogItem(
            id=row.id,
            school_id=row.school_id,
            actor_user_id=row.actor_user_id,
            actor_role=actor_role,
            actor_email=actor_email,
            action=row.action,
            target_type=row.target_type,
            target_id=row.target_id,
            details=_parse_details(row.details),
            created_at=row.created_at,
        )
        for row, actor_role, actor_email in rows
    ]
