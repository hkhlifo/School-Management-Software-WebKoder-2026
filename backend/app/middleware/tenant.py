from contextvars import ContextVar
import os
import sys
from typing import Callable, Optional
import jwt
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.config import COOKIE_NAME, COOKIE_SECURE as IS_SECURE_COOKIE, IS_PRODUCTION, IS_TESTING

current_school_id: ContextVar[Optional[str]] = ContextVar("current_school_id", default=None)
current_user_id: ContextVar[Optional[str]] = ContextVar("current_user_id", default=None)
current_user_role: ContextVar[Optional[str]] = ContextVar("current_user_role", default=None)

JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY")
if not JWT_SECRET_KEY:
    if IS_TESTING:
        JWT_SECRET_KEY = "sms_super_production_secret_key_32_bytes_min_token_key"
    else:
        raise RuntimeError("FATAL: JWT_SECRET_KEY environment variable is not configured.")

JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
DEFAULT_DEV_SCHOOL_ID = None if IS_PRODUCTION else os.getenv("DEFAULT_SCHOOL_ID", "sch-main")


def get_current_school_id() -> Optional[str]:
    return current_school_id.get() or DEFAULT_DEV_SCHOOL_ID


def get_current_user_id() -> Optional[str]:
    return current_user_id.get()


def get_current_user_role() -> Optional[str]:
    role = current_user_role.get()
    if not role and IS_TESTING:
        return "admin"
    return role


class TenantContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable[[Request], Response]) -> Response:
        token: Optional[str] = None
        auth_header = request.headers.get("Authorization")
        if auth_header and auth_header.startswith("Bearer "):
            token = auth_header.split(" ", 1)[1].strip()

        if not token:
            token = request.cookies.get(COOKIE_NAME) or request.cookies.get("auth_token")

        school_id: Optional[str] = None
        user_id: Optional[str] = None
        user_role: Optional[str] = None

        if IS_TESTING:
            school_id = request.headers.get("X-School-Id")
            user_id = request.headers.get("X-User-Id")
            user_role = request.headers.get("X-User-Role")

        if token:
            try:
                payload = jwt.decode(
                    token,
                    JWT_SECRET_KEY,
                    algorithms=[JWT_ALGORITHM],
                    options={"verify_aud": False, "verify_signature": True},
                )
                school_id = payload.get("school_id") or school_id
                user_id = payload.get("sub") or payload.get("user_id") or user_id
                user_role = payload.get("role") or payload.get("user_type") or user_role
            except Exception:
                pass

        if not school_id:
            school_id = DEFAULT_DEV_SCHOOL_ID
        if IS_TESTING and not user_role:
            user_role = "admin"

        token_reset_school = current_school_id.set(school_id)
        token_reset_user = current_user_id.set(user_id)
        token_reset_role = current_user_role.set(user_role)

        request.state.school_id = school_id
        request.state.user_id = user_id
        request.state.user_role = user_role

        try:
            response = await call_next(request)
            return response
        finally:
            current_school_id.reset(token_reset_school)
            current_user_id.reset(token_reset_user)
            current_user_role.reset(token_reset_role)
