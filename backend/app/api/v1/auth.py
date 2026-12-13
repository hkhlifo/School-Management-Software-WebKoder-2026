from datetime import datetime, timedelta
import os
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
import jwt
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import COOKIE_NAME, clear_session_cookie, set_session_cookie
from app.core.login_throttle import LoginThrottle
from app.core.tenant_context import (
    build_tenant_jwt_claims,
    find_tenant_by_code,
    resolve_tenant_for_user,
)
from app.middleware.tenant import JWT_ALGORITHM, JWT_SECRET_KEY
from app.db.session import apply_pg_tenant_gucs, get_login_db_session
from app.db.principal_sessions import execute_school_login
from app.models.user import User
from app.services.credential import CredentialService

router = APIRouter(prefix="/auth", tags=["Multi-Portal Authentication"])

ROLE_PORTAL_ROUTING = {
    "admin": "/",
    "super_admin": "/",
    "principal": "/principal",
    "teacher": "/teacher",
    "student": "/student",
    "parent": "/parent",
}


class UnifiedLoginRequest(BaseModel):
    identifier: str
    password: str
    school_code: Optional[str] = None
    turnstile_token: Optional[str] = None


class UnifiedUserResponse(BaseModel):
    id: str
    school_id: Optional[str] = None
    tenant_id: Optional[str] = None
    school_code: Optional[str] = None
    email: str
    name: str
    role: str
    redirect_path: str
    must_change_password: bool = False


class UnifiedLoginResponse(BaseModel):
    status: str
    user: UnifiedUserResponse
    access_token: str


@router.post("/logout")
async def unified_logout(response: Response):
    clear_session_cookie(response, key=COOKIE_NAME)
    clear_session_cookie(response, key="auth_token")
    return {"status": "ok", "message": "Logged out successfully."}


@router.post("/login", response_model=UnifiedLoginResponse)
async def unified_login(
    payload: UnifiedLoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_login_db_session),
):
    throttle = LoginThrottle(
        request,
        identifier=payload.identifier,
        tenant_code=payload.school_code,
        is_admin=False,
    )
    await throttle.check_before_login(turnstile_token=payload.turnstile_token)

    ident = throttle.norm_account
    if "@" not in ident and not (payload.school_code and payload.school_code.strip()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="School code is required when logging in with a username or admission number.",
        )

    explicit_tenant = None
    if payload.school_code and payload.school_code.strip():
        explicit_tenant = await find_tenant_by_code(session, payload.school_code)
        if explicit_tenant is None:
            LoginThrottle.verify_or_dummy(None, payload.password)
            await throttle.fail_invalid_credentials("UNKNOWN_SCHOOL")

    if explicit_tenant is not None:
        await apply_pg_tenant_gucs(session, explicit_tenant.id, explicit_tenant.school_id, bypass_rls=False)
    else:
        await apply_pg_tenant_gucs(session, None, None, bypass_rls=True)

    ident_lower = ident.lower()
    stmt = (
        select(User)
        .where(
            or_(
                func.lower(User.email) == ident_lower,
                func.lower(User.username) == ident_lower,
                func.lower(User.normalized_email) == ident_lower,
            )
        )
        .execution_options(ignore_tenant=True)
    )
    if explicit_tenant is not None:
        stmt = stmt.where(User.school_id == explicit_tenant.school_id)
    res = await execute_school_login(
        session, stmt, ident_lower, explicit_tenant.school_id if explicit_tenant else None,
    )
    user = res.scalar_one_or_none()

    is_valid = LoginThrottle.verify_or_dummy(
        user.password_hash if user else None, payload.password
    )
    if not user or not is_valid:
        await throttle.fail_invalid_credentials(
            "UNKNOWN_USER" if not user else "WRONG_PASSWORD"
        )

    if not user.is_active or (user.account_status or "ACTIVE").upper() != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is inactive or disabled.",
        )

    tenant = await resolve_tenant_for_user(session, user, explicit_tenant=explicit_tenant)
    user_role = (user.user_type or "student").lower()
    if user_role == "super_admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Super-administrators must authenticate via the dedicated control plane.",
        )

    await throttle.record_success()
    redirect_path = ROLE_PORTAL_ROUTING.get(user_role, "/")

    now = datetime.utcnow()
    exp = now + timedelta(days=7)
    token_claims = build_tenant_jwt_claims(
        {
            "sub": user.id,
            "user_id": user.id,
            "school_id": user.school_id,
            "email": user.email,
            "role": user_role,
            "user_type": user_role,
            "exp": exp,
            "iat": now,
        },
        tenant,
        user,
    )
    token = jwt.encode(token_claims, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)

    set_session_cookie(
        response,
        key=COOKIE_NAME,
        value=token,
        max_age=7 * 24 * 3600,
    )

    return UnifiedLoginResponse(
        status="success",
        user=UnifiedUserResponse(
            id=user.id,
            school_id=user.school_id,
            tenant_id=str(tenant.id) if tenant is not None else None,
            school_code=tenant.school_code if tenant is not None else None,
            email=user.email,
            name=user.name,
            role=user_role,
            redirect_path=redirect_path,
            must_change_password=user.must_change_password,
        ),
        access_token=token,
    )
