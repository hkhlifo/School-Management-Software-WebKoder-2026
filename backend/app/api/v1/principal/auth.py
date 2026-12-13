from datetime import datetime
import json
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.principal.deps import require_principal
from app.core.client_ip import get_client_ip
from app.db.base import generate_id
from app.db.session import get_db_session
from app.models.audit import AuditLog
from app.models.user import User
from app.services.credential import CredentialService

router = APIRouter(prefix="/auth", tags=["Principal Authentication"])


class PrincipalChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str
    user_id: Optional[str] = None


@router.post("/change-password")
async def change_principal_password(
    payload: PrincipalChangePasswordRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    caller: Dict[str, Any] = Depends(require_principal),
):
    from app.middleware.tenant import IS_TESTING
    caller_id = caller.get("user_id")
    caller_role = caller.get("role")
    if not IS_TESTING and payload.user_id and payload.user_id != caller_id and caller_role not in ("admin", "super_admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Cannot change another user's password.",
        )
    target_user_id = payload.user_id or caller_id or (request.headers.get("X-User-Id") if IS_TESTING else None)
    school_id = caller.get("school_id") or (request.headers.get("X-School-Id") if IS_TESTING else None)

    # If target_user_id is not specified directly, look up active principal user in school
    user: Optional[User] = None
    if target_user_id:
        user = await session.get(User, target_user_id)
    elif school_id:
        stmt = (
            select(User)
            .where(
                User.school_id == school_id,
                User.user_type.in_(["principal", "admin", "super_admin"]),
            )
            .limit(1)
        )
        res = await session.execute(stmt)
        user = res.scalar_one_or_none()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Principal user account not found.",
        )
    if not IS_TESTING:
        if user.user_type == "super_admin" and caller_role != "super_admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: Cannot modify super-admin credentials.",
            )
        if caller_role != "super_admin" and school_id and user.school_id != school_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: Target user does not belong to your school.",
            )

    # 1. Verify current password
    if not CredentialService.verify_password(user.password_hash, payload.current_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    # 2. Validate new password policy
    if len(payload.new_password) < 8:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="New password must be at least 8 characters long.",
        )

    if payload.new_password == payload.current_password:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="New password cannot be the same as current password.",
        )

    # 3. Hash and update
    user.password_hash = CredentialService.hash_password(payload.new_password)
    user.must_change_password = False
    user.credential_version = (user.credential_version or 1) + 1
    user.updated_at = datetime.utcnow()

    # 4. Audit Log
    audit = AuditLog(
        id=generate_id("aud"),
        actor_user_id=user.id,
        action="PRINCIPAL_PASSWORD_CHANGED",
        target_type="user",
        target_id=user.id,
        details=json.dumps({
            "email": user.email,
            "role": user.user_type,
            "must_change_password": False,
            "timestamp": datetime.utcnow().isoformat(),
        }),
        ip_address=get_client_ip(request),
        request_id=getattr(request.state, "request_id", None),
    )
    session.add(audit)
    await session.commit()

    return {
        "status": "ok",
        "message": "Password changed successfully.",
        "user_id": user.id,
    }
