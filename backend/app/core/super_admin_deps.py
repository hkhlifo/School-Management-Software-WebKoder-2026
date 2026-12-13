import os
from typing import AsyncGenerator
import jwt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant_context import bind_tenant_context, reset_tenant_context
from app.db.session import apply_pg_tenant_gucs, get_platform_db_session
from app.middleware.tenant import JWT_ALGORITHM, JWT_SECRET_KEY
from app.models.user import User


def _get_super_admin_secret() -> str:
    return os.getenv("SUPER_ADMIN_JWT_SECRET") or (JWT_SECRET_KEY + "_super_admin_isolated_key")


def _extract_bearer_or_cookie_token(request: Request) -> str:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        if token:
            return token

    cookie_token = request.cookies.get("super_admin_token")
    if cookie_token:
        return cookie_token.strip()

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Super-admin authentication required.",
    )


async def require_super_admin(
    request: Request,
    session: AsyncSession = Depends(get_platform_db_session),
) -> AsyncGenerator[User, None]:
    """
    Strict platform-owner guard:
    - Decodes JWT using isolated super-admin secret with issuer and audience validation
    - Requires role == 'super_admin' and tenant_id/school_id is None
    - Validates token credential_version against User.credential_version for server-side revocation
    - Confirms active DB User with user_type == 'super_admin' and school_id IS NULL
    - Forces current_tenant_ctx = None for cross-tenant visibility
    """
    token = _extract_bearer_or_cookie_token(request)
    secret = _get_super_admin_secret()
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[JWT_ALGORITHM],
            issuer="school-erp",
            audience="super-admin",
            options={"verify_aud": True, "verify_iss": True},
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired.",
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
        )

    role = payload.get("role")
    tenant_id = payload.get("tenant_id")
    school_id = payload.get("school_id")
    user_id = payload.get("user_id") or payload.get("sub")
    token_cv = payload.get("credential_version")

    if role != "super_admin" or tenant_id is not None or school_id is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Platform super-admin privileges required.",
        )

    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token payload.",
        )

    tokens = bind_tenant_context(None, None)
    try:
        # Platform rows have no school scope. Switch only after checking the
        # dedicated signed platform token and its tenant-free claims.
        await apply_pg_tenant_gucs(session, None, None, bypass_rls=True)
        user = await session.scalar(
            select(User)
            .where(
                User.id == str(user_id),
                User.user_type == "super_admin",
                User.school_id.is_(None),
                User.is_active.is_(True),
            )
            .execution_options(ignore_tenant=True)
        )
        if not user or (user.account_status or "ACTIVE").upper() != "ACTIVE":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: Super-admin account inactive or unauthorized.",
            )

        expected_cv = user.credential_version or 1
        if token_cv is None or token_cv != expected_cv:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication token has been revoked.",
            )

        yield user
    finally:
        reset_tenant_context(tokens)
