from datetime import datetime, timedelta, timezone
import json
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
import jwt
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.student.deps import require_student
from app.db.base import generate_id
from app.db.principal_sessions import (
    authenticated_school_login_session,
    execute_school_login,
    principal_routing_enabled,
)
from app.db.session import apply_pg_tenant_gucs, get_db_session, get_login_db_session
from app.models.audit import AuditLog
from app.models.student_lifecycle import StudentProfile, StudentLifecycleStatus
from app.models.user import User
from app.services.credential import CredentialService
from app.core.client_ip import get_client_ip
from app.core.config import COOKIE_NAME, clear_session_cookie, set_session_cookie
from app.core.login_throttle import LoginThrottle
from app.core.tenant_context import (
    build_tenant_jwt_claims,
    find_tenant_by_code,
    resolve_tenant_for_user,
)
from app.middleware.tenant import JWT_ALGORITHM, JWT_SECRET_KEY

router = APIRouter(prefix="/auth", tags=["Student Authentication"])


class StudentLoginRequest(BaseModel):
    email: Optional[str] = None
    identifier: Optional[str] = None
    password: str
    school_code: Optional[str] = None
    turnstile_token: Optional[str] = None


class StudentChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


@router.post("/login")
async def student_login(
    payload: StudentLoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_login_db_session),
):
    raw_ident = payload.identifier or payload.email
    if not raw_ident:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Email or admission number is required.",
        )

    throttle = LoginThrottle(
        request,
        identifier=raw_ident,
        tenant_code=payload.school_code,
        is_admin=False,
        fail_open_on_captcha_outage=True,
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

    ident_lower = throttle.norm_account.lower()
    norm_lower = throttle.norm_account.lower()
    # Find user by email, username, or student profile admission_number
    stmt = (
        select(User)
        .outerjoin(StudentProfile, StudentProfile.user_id == User.id)
        .where(
            or_(
                func.lower(User.email) == ident_lower,
                func.lower(User.username) == ident_lower,
                func.lower(User.normalized_email) == norm_lower,
                func.lower(StudentProfile.admission_number) == ident_lower,
            )
        )
        .execution_options(ignore_tenant=True)
    )
    if explicit_tenant is not None:
        stmt = stmt.where(User.school_id == explicit_tenant.school_id)
    login_row = await execute_school_login(
        session, stmt, ident_lower, explicit_tenant.school_id if explicit_tenant else None, normalized=norm_lower, by_admission=True,
    )
    user = login_row.scalar_one_or_none()

    is_valid = LoginThrottle.verify_or_dummy(
        user.password_hash if user else None, payload.password
    )
    if not user or not is_valid:
        await throttle.fail_invalid_credentials(
            "UNKNOWN_USER" if not user else "WRONG_PASSWORD"
        )

    user_role = (user.user_type or "").lower()
    if user_role != "student":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: User is not authorized for student portal.",
        )

    if not user.is_active or (user.account_status or "ACTIVE").upper() != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive or disabled.",
        )

    tenant = await resolve_tenant_for_user(session, user, explicit_tenant=explicit_tenant)
    if not principal_routing_enabled() and explicit_tenant is None and tenant is not None:
        await apply_pg_tenant_gucs(session, tenant.id, tenant.school_id, bypass_rls=False)
    await throttle.record_success()

    # Verify student profile lifecycle status
    stmt_sp = (
        select(StudentProfile)
        .where(StudentProfile.user_id == user.id)
        .execution_options(ignore_tenant=True)
        .limit(1)
    )
    async with authenticated_school_login_session(session, tenant) as authorized:
        sp = (await authorized.execute(stmt_sp)).scalar_one_or_none()
    if sp and (sp.lifecycle_status or "").upper() != StudentLifecycleStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Student account is {sp.lifecycle_status}, expected ACTIVE.",
        )

    now = datetime.now(timezone.utc)
    exp = now + timedelta(days=7)
    token_claims = build_tenant_jwt_claims(
        {
            "sub": user.id,
            "user_id": user.id,
            "student_id": sp.id if sp else None,
            "school_id": user.school_id,
            "email": user.email,
            "role": "student",
            "user_type": "student",
            "exp": exp,
            "iat": now,
        },
        tenant,
        user,
    )
    token = jwt.encode(token_claims, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)

    set_session_cookie(response, key=COOKIE_NAME, value=token, max_age=7 * 24 * 3600)

    return {
        "status": "ok",
        "access_token": token,
        "must_change_password": bool(user.must_change_password),
        "user": {
            "id": user.id,
            "student_id": sp.id if sp else None,
            "school_id": user.school_id,
            "email": user.email,
            "name": user.name,
            "role": "student",
            "must_change_password": bool(user.must_change_password),
        },
    }


@router.post("/logout")
async def student_logout(response: Response):
    clear_session_cookie(response, key=COOKIE_NAME)
    clear_session_cookie(response, key="auth_token")
    return {"status": "ok", "message": "Logged out successfully."}


@router.post("/change-password")
async def student_change_password(
    payload: StudentChangePasswordRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    caller: Dict[str, Any] = Depends(require_student),
):
    target_user_id = caller.get("user_id")

    user = await session.get(User, target_user_id) if target_user_id else None
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student user account not found.",
        )

    # 1. Verify current password with Argon2id
    if not CredentialService.verify_password(user.password_hash, payload.current_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    # 2. Validate new password policy
    if len(payload.new_password) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be at least 8 characters long.",
        )

    if payload.new_password == payload.current_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password cannot be the same as current password.",
        )

    # 3. Hash and update
    user.password_hash = CredentialService.hash_password(payload.new_password)
    user.must_change_password = False
    user.credential_version = (user.credential_version or 1) + 1
    user.updated_at = datetime.now(timezone.utc)

    # 4. Audit Log
    audit = AuditLog(
        id=generate_id("aud"),
        actor_user_id=user.id,
        action="STUDENT_PASSWORD_CHANGED",
        target_type="user",
        target_id=str(user.id),
        details=json.dumps({
            "email": user.email,
            "role": "student",
            "must_change_password": False,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }),
        ip_address=get_client_ip(request),
        request_id=getattr(request.state, "request_id", None),
    )
    session.add(audit)
    await session.flush()

    return {"status": "ok", "message": "Password updated successfully."}
