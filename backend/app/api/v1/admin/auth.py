from datetime import datetime, timedelta, timezone
import json
import os
from typing import Any, Dict, Optional
import uuid
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
import jwt
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.client_ip import get_client_ip
from app.core.config import COOKIE_NAME, clear_session_cookie, set_session_cookie
from app.core.login_throttle import LoginThrottle
from app.core.tenant_context import (
    build_tenant_jwt_claims,
    find_tenant_by_code,
    resolve_tenant_for_user,
    verify_tenant_active,
)
from app.middleware.tenant import IS_TESTING, JWT_ALGORITHM, JWT_SECRET_KEY
from app.db.principal_sessions import execute_school_login, principal_routing_enabled
from app.db.session import apply_pg_tenant_gucs, get_db_session, get_login_db_session
from app.models.audit import AuditLog
from app.models.user import User
from app.services.credential import CredentialService

router = APIRouter(prefix="/auth", tags=["Admin Authentication"])

ALLOWED_ADMIN_ROLES = {"admin", "principal"}


class AdminLoginRequest(BaseModel):
    email: str
    password: str
    school_code: Optional[str] = None
    turnstile_token: Optional[str] = None


class AdminUserResponse(BaseModel):
    id: str
    school_id: Optional[str] = None
    tenant_id: Optional[str] = None
    school_code: Optional[str] = None
    email: str
    name: str
    role: str
    must_change_password: bool = False


class AdminLoginResponse(BaseModel):
    status: str
    user: AdminUserResponse
    access_token: str


@router.post("/login", response_model=AdminLoginResponse)
async def admin_login(
    payload: AdminLoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_login_db_session),
):
    throttle = LoginThrottle(
        request,
        identifier=payload.email,
        tenant_code=payload.school_code,
        is_admin=True,
    )
    await throttle.check_before_login(turnstile_token=payload.turnstile_token)

    explicit_tenant = None
    if payload.school_code and payload.school_code.strip():
        explicit_tenant = await find_tenant_by_code(session, payload.school_code)
        if explicit_tenant is None:
            LoginThrottle.verify_or_dummy(None, payload.password)
            await throttle.fail_invalid_credentials("UNKNOWN_SCHOOL")

    if not principal_routing_enabled():
        if explicit_tenant is not None:
            await apply_pg_tenant_gucs(session, explicit_tenant.id, explicit_tenant.school_id, bypass_rls=False)
        else:
            await apply_pg_tenant_gucs(session, None, None, bypass_rls=True)

    identifier = throttle.norm_account.lower()
    stmt = (
        select(User)
        .where(
            or_(
                func.lower(User.email) == identifier,
                func.lower(User.username) == identifier,
            )
        )
        .execution_options(ignore_tenant=True)
    )
    if explicit_tenant is not None:
        stmt = stmt.where(User.school_id == explicit_tenant.school_id)
    login_row = await execute_school_login(
        session, stmt, identifier, explicit_tenant.school_id if explicit_tenant else None,
    )
    user = login_row.scalar_one_or_none()

    is_valid_pw = LoginThrottle.verify_or_dummy(
        user.password_hash if user else None, payload.password
    )
    if not user or not is_valid_pw:
        await throttle.fail_invalid_credentials(
            "UNKNOWN_USER" if not user else "WRONG_PASSWORD"
        )

    if not user.is_active or (user.account_status or "ACTIVE").upper() != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is disabled or suspended.",
        )

    user_role = user.user_type or "admin"
    if user_role == "super_admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Super-administrators must authenticate via the dedicated control plane.",
        )
    if user_role not in ALLOWED_ADMIN_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied. Valid administrative or principal role required.",
        )

    tenant = await resolve_tenant_for_user(session, user, explicit_tenant=explicit_tenant)
    if not principal_routing_enabled() and explicit_tenant is None and tenant is not None:
        await apply_pg_tenant_gucs(session, tenant.id, tenant.school_id, bypass_rls=False)
    await throttle.record_success()

    # Issue signed JWT token
    exp = datetime.now(timezone.utc) + timedelta(days=7)
    jwt_claims = build_tenant_jwt_claims(
        {
            "sub": user.id,
            "user_id": user.id,
            "school_id": user.school_id,
            "role": user_role,
            "email": user.email,
            "exp": exp,
        },
        tenant,
        user,
    )
    token = jwt.encode(jwt_claims, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)

    # Set HTTP-only secure session cookies
    set_session_cookie(response, key=COOKIE_NAME, value=token, max_age=60 * 60 * 24 * 7)
    set_session_cookie(response, key="auth_token", value=token, max_age=60 * 60 * 24 * 7)

    return AdminLoginResponse(
        status="ok",
        user=AdminUserResponse(
            id=user.id,
            school_id=user.school_id,
            tenant_id=str(tenant.id) if tenant is not None else None,
            school_code=tenant.school_code if tenant is not None else None,
            email=user.email,
            name=user.name,
            role=user_role,
            must_change_password=bool(user.must_change_password),
        ),
        access_token="",
    )


@router.post("/logout")
async def admin_logout(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
):
    try:
        user, _, _, _, _ = await _resolve_authenticated_admin(request, session)
        await CredentialService.revoke_sessions(session, user.id)
    except HTTPException:
        pass
    clear_session_cookie(response, key=COOKIE_NAME)
    clear_session_cookie(response, key="auth_token")
    return {"status": "ok", "message": "Logged out successfully."}


async def _resolve_authenticated_admin(
    request: Request,
    session: AsyncSession,
) -> tuple[User, Dict[str, Any], Optional[uuid.UUID], Optional[str], str]:
    token = None
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header.split(" ", 1)[1].strip()
    if not token:
        token = request.cookies.get("access_token") or request.cookies.get("auth_token")

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated.",
        )

    try:
        payload = jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])
        user_id = payload.get("user_id") or payload.get("sub")
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token.",
        )

    stmt = select(User).where(User.id == user_id).execution_options(ignore_tenant=True).limit(1)
    user = (await session.execute(stmt)).scalar_one_or_none()

    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive.",
        )

    token_cv = payload.get("credential_version")
    if token_cv is None or int(token_cv) != int(user.credential_version or 1):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has expired or credentials have been revoked. Please log in again.",
        )

    user_role = user.user_type or "admin"
    if user_role == "super_admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Super-administrators must authenticate via the dedicated control plane.",
        )
    if user_role not in ALLOWED_ADMIN_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied.",
        )

    tenant_uuid, resolved_school_id = await verify_tenant_active(
        session,
        tenant_id_raw=payload.get("tenant_id"),
        school_id_fallback=payload.get("school_id") or user.school_id,
        role=user_role,
        is_testing=IS_TESTING,
    )
    return user, payload, tenant_uuid, resolved_school_id, token


class AdminChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=8, max_length=128)


@router.get("/me", response_model=AdminLoginResponse)
async def admin_get_current_user(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
):
    user, payload, tenant_uuid, resolved_school_id, token = await _resolve_authenticated_admin(
        request, session
    )
    user_role = user.user_type or "admin"

    return AdminLoginResponse(
        status="ok",
        user=AdminUserResponse(
            id=user.id,
            school_id=resolved_school_id or user.school_id,
            tenant_id=str(tenant_uuid) if tenant_uuid is not None else None,
            school_code=payload.get("school_code"),
            email=user.email,
            name=user.name,
            role=user_role,
            must_change_password=bool(user.must_change_password),
        ),
        access_token="",
    )


@router.post("/change-password")
async def admin_change_password(
    body: AdminChangePasswordRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
):
    user, payload, tenant_uuid, resolved_school_id, _token = await _resolve_authenticated_admin(
        request, session
    )

    if not CredentialService.verify_password(user.password_hash, body.current_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect.",
        )

    if body.new_password == body.current_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be different from current password.",
        )

    user.password_hash = CredentialService.hash_password(body.new_password)
    user.must_change_password = False
    user.credential_version = int(user.credential_version or 1) + 1
    await session.flush()

    now = datetime.now(timezone.utc)
    exp = now + timedelta(days=7)
    user_role = user.user_type or "admin"
    effective_school_id = resolved_school_id or user.school_id
    effective_tenant_id = str(tenant_uuid) if tenant_uuid is not None else payload.get("tenant_id")
    new_claims = {
        "sub": user.id,
        "user_id": user.id,
        "school_id": effective_school_id,
        "tenant_id": effective_tenant_id,
        "school_code": payload.get("school_code"),
        "role": user_role,
        "user_type": user_role,
        "email": user.email,
        "credential_version": user.credential_version,
        "jti": uuid.uuid4().hex,
        "iat": now,
        "exp": exp,
    }
    new_token = jwt.encode(new_claims, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)
    set_session_cookie(response, key=COOKIE_NAME, value=new_token, max_age=60 * 60 * 24 * 7)
    set_session_cookie(response, key="auth_token", value=new_token, max_age=60 * 60 * 24 * 7)

    session.add(
        AuditLog(
            id=f"aud-{uuid.uuid4().hex[:16]}",
            school_id=effective_school_id,
            actor_user_id=user.id,
            action="ADMIN_PASSWORD_CHANGED",
            target_type="user",
            target_id=user.id,
            details=json.dumps(
                {
                    "email": user.email,
                    "school_id": effective_school_id,
                    "must_change_password": False,
                }
            ),
            ip_address=get_client_ip(request),
        )
    )
    await session.flush()

    return {
        "status": "ok",
        "message": "Password changed successfully.",
        "must_change_password": False,
    }

