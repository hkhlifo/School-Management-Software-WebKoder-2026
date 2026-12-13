from datetime import datetime, timedelta, timezone
import json
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.super_admin.schemas import (
    SuperAdminLoginRequest,
    SuperAdminLoginResponse,
    SuperAdminUserPayload,
)
from app.core.client_ip import get_client_ip
from app.core.config import COOKIE_NAME, clear_session_cookie, set_session_cookie
from app.core.login_throttle import LoginThrottle
from app.core.super_admin_deps import require_super_admin
from app.db.principal_sessions import principal_routing_enabled
from app.db.session import apply_pg_tenant_gucs, get_platform_db_session, get_platform_login_db_session
from app.middleware.tenant import JWT_ALGORITHM, JWT_SECRET_KEY
from app.models.audit import AuditLog
from app.models.user import User
from app.services.credential import CredentialService
import os
import uuid

router = APIRouter(prefix="/auth", tags=["Super Admin Auth"])


def _get_super_admin_secret() -> str:
    return os.getenv("SUPER_ADMIN_JWT_SECRET") or (JWT_SECRET_KEY + "_super_admin_isolated_key")


def _issue_super_admin_jwt(user: User) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "user_id": str(user.id),
        "role": "super_admin",
        "tenant_id": None,
        "school_id": None,
        "email": user.email,
        "iss": "school-erp",
        "aud": "super-admin",
        "credential_version": getattr(user, "credential_version", 1) or 1,
        "iat": now,
        "exp": now + timedelta(hours=12),
    }
    secret = _get_super_admin_secret()
    return jwt.encode(payload, secret, algorithm=JWT_ALGORITHM)


@router.post("/login", response_model=SuperAdminLoginResponse)
async def super_admin_login(
    payload: SuperAdminLoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_platform_login_db_session),
):
    throttle = LoginThrottle(
        request,
        identifier=payload.email,
        tenant_code="platform",
        is_admin=True,
    )
    await throttle.check_before_login(turnstile_token=payload.turnstile_token)

    normalized = throttle.norm_account
    if principal_routing_enabled():
        stmt = select(User).from_statement(text(
            "SELECT * FROM erp_identity.lookup_platform_login(:normalized, :original)"
        ))
        user = (await session.execute(
            stmt, {"normalized": normalized, "original": payload.email.strip()}
        )).scalar_one_or_none()
    else:
        await apply_pg_tenant_gucs(session, None, None, bypass_rls=True)
        user = await session.scalar(
            select(User)
            .where(
                User.user_type == "super_admin",
                User.school_id.is_(None),
                User.normalized_email == normalized,
            )
            .execution_options(ignore_tenant=True)
        )
    if user is None and not principal_routing_enabled():
        user = await session.scalar(
            select(User)
            .where(
                User.user_type == "super_admin",
                User.school_id.is_(None),
                User.email == payload.email.strip(),
            )
            .execution_options(ignore_tenant=True)
        )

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

    await throttle.record_success()
    token = _issue_super_admin_jwt(user)
    # Enforce host-only cookie for super-admin to prevent transmission across tenant subdomains
    set_session_cookie(response, key="super_admin_token", value=token, max_age=60 * 60 * 12, domain_override="")

    session.add(
        AuditLog(
            id=f"aud-{uuid.uuid4().hex[:16]}",
            school_id=None,
            actor_user_id=user.id,
            action="SUPER_ADMIN_LOGIN",
            target_type="user",
            target_id=user.id,
            details=json.dumps({"email": user.email}),
            ip_address=get_client_ip(request),
        )
    )
    await session.flush()

    return SuperAdminLoginResponse(
        access_token=token,
        user=SuperAdminUserPayload(
            id=user.id,
            email=user.email,
            name=user.name,
            role="super_admin",
            tenant_id=None,
        ),
    )


@router.post("/logout")
async def super_admin_logout(
    response: Response,
    session: AsyncSession = Depends(get_platform_db_session),
    current_user: User = Depends(require_super_admin),
):
    current_user.credential_version = (current_user.credential_version or 1) + 1
    await session.flush()
    clear_session_cookie(response, key="super_admin_token", domain_override="")
    clear_session_cookie(response, key=COOKIE_NAME, domain_override="")
    return {"message": "Signed out cleanly."}


@router.get("/me", response_model=SuperAdminUserPayload)
async def super_admin_me(current_user: User = Depends(require_super_admin)):
    return SuperAdminUserPayload(
        id=current_user.id,
        email=current_user.email,
        name=current_user.name,
        role="super_admin",
        tenant_id=None,
    )
