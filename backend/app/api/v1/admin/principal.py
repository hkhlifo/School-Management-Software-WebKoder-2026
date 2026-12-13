from datetime import datetime
import json
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.client_ip import get_client_ip
from app.core.dependencies import require_admin
from app.db.base import generate_id
from app.db.session import get_db_session
from app.middleware.tenant import get_current_school_id, get_current_user_id, get_current_user_role
from app.models.audit import AuditLog
from app.models.user import User
from app.services.credential import CredentialService

router = APIRouter(prefix="/principal", tags=["Admin Principal Provisioning"])


async def require_admin_role(ctx: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    return ctx


class PrincipalProvisionRequest(BaseModel):
    name: str
    email: EmailStr
    phone: Optional[str] = None


class PrincipalResetPasswordRequest(BaseModel):
    user_id: Optional[str] = None
    email: Optional[EmailStr] = None


@router.get("/status")
async def get_principal_status(
    ctx: Dict[str, Any] = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
):
    school_id = ctx.get("school_id") or get_current_school_id()
    if not school_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant context missing.",
        )

    stmt = (
        select(User)
        .where(
            User.school_id == school_id,
            User.user_type == "principal",
        )
        .limit(1)
    )
    res = await session.execute(stmt)
    user = res.scalar_one_or_none()

    if not user:
        return {
            "status": "ok",
            "is_provisioned": False,
            "principal": None,
        }

    return {
        "status": "ok",
        "is_provisioned": True,
        "principal": {
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "is_active": user.is_active,
            "must_change_password": user.must_change_password,
            "updated_at": user.updated_at.isoformat() if user.updated_at else None,
        },
    }


@router.post("/provision")
async def provision_principal(
    payload: PrincipalProvisionRequest,
    request: Request,
    ctx: Dict[str, Any] = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
):
    school_id = ctx.get("school_id") or get_current_school_id()
    if not school_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant context missing.",
        )
    actor_id = ctx.get("user_id") or get_current_user_id()
    if actor_id:
        actor_user = await session.get(User, actor_id)
        if not actor_user:
            actor_id = None
    clean_email = payload.email.strip().lower()

    # Check if a user with this email or existing principal exists for this tenant
    stmt = (
        select(User)
        .where(
            User.school_id == school_id,
            (User.email.ilike(clean_email)) | (User.user_type == "principal"),
        )
        .limit(1)
    )
    res = await session.execute(stmt)
    user = res.scalar_one_or_none()

    temp_password = CredentialService.generate_temporary_password(16)
    pw_hash = CredentialService.hash_password(temp_password)

    if user:
        user.name = payload.name.strip()
        user.email = clean_email
        user.username = clean_email.split("@")[0]
        user.user_type = "principal"
        user.password_hash = pw_hash
        user.is_active = True
        user.must_change_password = True
        user.credential_version = (user.credential_version or 1) + 1
        user.updated_at = datetime.utcnow()
    else:
        user_id = generate_id("usr")
        user = User(
            id=user_id,
            school_id=school_id,
            user_type="principal",
            name=payload.name.strip(),
            email=clean_email,
            username=clean_email.split("@")[0],
            password_hash=pw_hash,
            is_active=True,
            must_change_password=True,
            credential_version=1,
            account_status="ACTIVE",
        )
        session.add(user)

    await session.flush()

    # Emit Audit Log
    audit = AuditLog(
        id=generate_id("aud"),
        actor_user_id=actor_id,
        action="PRINCIPAL_PROVISIONED",
        target_type="user",
        target_id=user.id,
        details=json.dumps({
            "school_id": school_id,
            "email": user.email,
            "name": user.name,
            "must_change_password": True,
            "timestamp": datetime.utcnow().isoformat(),
        }),
        ip_address=get_client_ip(request),
        request_id=getattr(request.state, "request_id", None),
    )
    session.add(audit)
    await session.commit()

    return {
        "status": "ok",
        "message": "Principal credentials provisioned successfully.",
        "data": {
            "user_id": user.id,
            "school_id": school_id,
            "name": user.name,
            "email": user.email,
            "role": "principal",
            "one_time_password": temp_password,
            "must_change_password": True,
        },
    }


@router.post("/reset-password")
async def reset_principal_password(
    payload: PrincipalResetPasswordRequest,
    request: Request,
    ctx: Dict[str, Any] = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
):
    school_id = ctx.get("school_id") or get_current_school_id()
    if not school_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant context missing.",
        )
    actor_id = ctx.get("user_id") or get_current_user_id()
    if actor_id:
        actor_user = await session.get(User, actor_id)
        if not actor_user:
            actor_id = None

    stmt = select(User).where(User.school_id == school_id, User.user_type == "principal")
    if payload.user_id:
        stmt = stmt.where(User.id == payload.user_id)
    elif payload.email:
        stmt = stmt.where(User.email.ilike(payload.email.strip().lower()))

    res = await session.execute(stmt.limit(1))
    user = res.scalar_one_or_none()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Principal user account not found for this tenant.",
        )

    temp_password = CredentialService.generate_temporary_password(16)
    pw_hash = CredentialService.hash_password(temp_password)

    user.password_hash = pw_hash
    user.must_change_password = True
    user.credential_version = (user.credential_version or 1) + 1
    user.updated_at = datetime.utcnow()

    # Emit Audit Log
    audit = AuditLog(
        id=generate_id("aud"),
        actor_user_id=actor_id,
        action="PRINCIPAL_PASSWORD_RESET",
        target_type="user",
        target_id=user.id,
        details=json.dumps({
            "school_id": school_id,
            "email": user.email,
            "must_change_password": True,
            "timestamp": datetime.utcnow().isoformat(),
        }),
        ip_address=get_client_ip(request),
        request_id=getattr(request.state, "request_id", None),
    )
    session.add(audit)
    await session.commit()

    return {
        "status": "ok",
        "message": "Principal password reset successfully.",
        "data": {
            "user_id": user.id,
            "school_id": school_id,
            "name": user.name,
            "email": user.email,
            "role": "principal",
            "one_time_password": temp_password,
            "must_change_password": True,
        },
    }
