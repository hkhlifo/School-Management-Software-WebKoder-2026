from __future__ import annotations

from typing import Optional
from datetime import datetime
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.login_throttle import LoginThrottle
from app.core.security import create_access_token, decode_access_token, verify_password
from app.db.session import get_db_session
from app.models import SuperAdmin

router = APIRouter(prefix="/api/v1/super-admin/auth", tags=["Super-Admin Auth"])

_bearer_scheme = HTTPBearer(auto_error=False)


class LoginRequest(BaseModel):
    email: str
    password: str
    turnstile_token: Optional[str] = None


class SuperAdminProfile(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    admin: SuperAdminProfile


async def get_current_super_admin(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    session: AsyncSession = Depends(get_db_session),
) -> SuperAdmin:
    """Validate Bearer JWT or HttpOnly cookie and return the authenticated SuperAdmin."""
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing authentication credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    token_str: str | None = None
    if credentials is not None and credentials.scheme.lower() == "bearer":
        token_str = credentials.credentials
    elif request.cookies.get("educore_sa_token"):
        token_str = request.cookies.get("educore_sa_token")

    if not token_str:
        raise unauthorized

    try:
        payload = decode_access_token(token_str)
    except jwt.PyJWTError:
        raise unauthorized

    if payload.get("role") != "super_admin":
        raise unauthorized

    sub = payload.get("sub")
    if not sub:
        raise unauthorized

    try:
        admin_id = uuid.UUID(str(sub))
    except ValueError:
        raise unauthorized

    admin = (
        await session.execute(select(SuperAdmin).where(SuperAdmin.id == admin_id))
    ).scalar_one_or_none()
    if admin is None:
        raise unauthorized

    # Token revocation check via token_version
    token_ver = payload.get("token_version")
    admin_ver = getattr(admin, "token_version", 1)
    if token_ver is None or int(token_ver) != int(admin_ver):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has been revoked or expired. Please re-authenticate.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return admin


@router.post("/login", response_model=TokenResponse)
async def login_super_admin(
    body: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
) -> TokenResponse:
    """Verify Super-Admin Argon2id credentials and issue signed JWT + HttpOnly cookie."""
    throttle = LoginThrottle(request, identifier=body.email)
    await throttle.check_before_login(turnstile_token=body.turnstile_token)

    normalized_email = throttle.norm_account
    admin = (
        await session.execute(
            select(SuperAdmin).where(SuperAdmin.email == normalized_email)
        )
    ).scalar_one_or_none()

    is_valid = LoginThrottle.verify_or_dummy(
        admin.password_hash if admin else None, body.password
    )
    if admin is None or not is_valid:
        await throttle.fail_invalid_credentials(
            "UNKNOWN_USER" if admin is None else "WRONG_PASSWORD"
        )

    await throttle.record_success()

    current_ver = getattr(admin, "token_version", 1)
    token = create_access_token(
        subject=str(admin.id),
        extra_claims={"email": admin.email, "token_version": current_ver},
    )

    response.set_cookie(
        key="educore_sa_token",
        value=token,
        path="/",
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=480 * 60,
    )

    return TokenResponse(
        access_token=token,
        admin=SuperAdminProfile.model_validate(admin),
    )


@router.post("/logout")
async def logout_super_admin(
    response: Response,
    current_admin: SuperAdmin = Depends(get_current_super_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, str]:
    """Revoke active tokens by incrementing token_version and clearing cookie."""
    current_admin.token_version = getattr(current_admin, "token_version", 1) + 1
    await session.commit()
    response.delete_cookie(
        key="educore_sa_token",
        path="/",
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )
    return {"status": "success", "message": "Logged out successfully"}


@router.get("/me", response_model=SuperAdminProfile)
async def get_super_admin_me(
    current_admin: SuperAdmin = Depends(get_current_super_admin),
) -> SuperAdminProfile:
    """Return the currently authenticated Super-Admin profile."""
    return SuperAdminProfile.model_validate(current_admin)

