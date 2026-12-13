from datetime import datetime, timezone
import json
from typing import Any, Dict, Optional
import uuid
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant_context import resolve_active_school_id


async def record_audit_log(
    session: AsyncSession,
    actor_user_id: Optional[str],
    action: str,
    target_type: str,
    target_id: str,
    details: Optional[Dict[str, Any]] = None,
    ip_address: Optional[str] = None,
    request_id: Optional[str] = None,
    school_id: Optional[str] = None,
) -> None:
    audit_id = f"aud-{uuid.uuid4().hex[:16]}"
    resolved_school_id = school_id or resolve_active_school_id() or (details.get("school_id") if isinstance(details, dict) else None)

    # Validate actor_user_id exists to satisfy foreign key constraint
    valid_actor_id = None
    if actor_user_id:
        user_exists = (await session.execute(
            text("SELECT 1 FROM users WHERE id = :uid"), {"uid": actor_user_id}
        )).scalar()
        if user_exists:
            valid_actor_id = actor_user_id
        else:
            if details is None:
                details = {}
            details["unlinked_actor"] = actor_user_id

    details_str = json.dumps(details if details is not None else {})

    stmt = text("""
        INSERT INTO audit_logs (
            id, school_id, actor_user_id, action, target_type, target_id,
            details, ip_address, request_id, created_at, updated_at
        ) VALUES (
            :id, :school_id, :actor_user_id, :action, :target_type, :target_id,
            :details, :ip_address, :request_id, :now, :now
        )
    """)
    now = datetime.now(timezone.utc)
    await session.execute(
        stmt,
        {
            "id": audit_id,
            "school_id": resolved_school_id,
            "actor_user_id": valid_actor_id,
            "action": action,
            "target_type": target_type,
            "target_id": target_id,
            "details": details_str,
            "ip_address": ip_address,
            "request_id": request_id,
            "now": now,
        },
    )


class AuditService:
    @staticmethod
    async def log_event(
        session: AsyncSession,
        school_id: Optional[str],
        actor_id: Optional[str],
        action: str,
        target_entity: str,
        target_id: str,
        before_state: Optional[Dict[str, Any]] = None,
        after_state: Optional[Dict[str, Any]] = None,
        reason: Optional[str] = None,
    ) -> None:
        details: Dict[str, Any] = {}
        if school_id:
            details["school_id"] = school_id
        if before_state:
            details["before"] = before_state
        if after_state:
            details["after"] = after_state
        if reason:
            details["reason"] = reason
        await record_audit_log(
            session=session,
            actor_user_id=actor_id,
            action=action,
            target_type=target_entity,
            target_id=target_id,
            details=details,
            school_id=school_id,
        )
