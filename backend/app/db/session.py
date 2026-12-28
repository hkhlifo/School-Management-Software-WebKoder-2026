from contextlib import asynccontextmanager
import os
import sys
from typing import Any, AsyncGenerator, Optional
from uuid import UUID

import jwt
from fastapi import Depends
from starlette.exceptions import HTTPException
from starlette.requests import Request
from sqlalchemy import event, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import COOKIE_NAME, IS_PRODUCTION, IS_TESTING
from app.core.tenant_context import (
    current_tenant_ctx,
    register_tenant_listeners,
    register_tenant_mapping,
    resolve_active_school_id,
)
from app.db.principal_sessions import principal_routing_enabled, principal_session
from app.db.runtime_security import resolve_runtime_database_url, transaction_pooler_connect_args
from app.middleware.tenant import JWT_ALGORITHM, JWT_SECRET_KEY, get_current_school_id

from sqlalchemy.pool import NullPool

register_tenant_listeners()

DATABASE_URL = make_url(resolve_runtime_database_url())
if DATABASE_URL.drivername in {"postgres", "postgresql"}:
    DATABASE_URL = DATABASE_URL.set(drivername="postgresql+asyncpg")

engine_kwargs = {
    "pool_pre_ping": True,
    "echo": False,
    "hide_parameters": True,
    "connect_args": transaction_pooler_connect_args(DATABASE_URL),
}
if IS_TESTING:
    engine_kwargs["poolclass"] = NullPool
else:
    engine_kwargs["pool_size"] = int(os.getenv("DB_POOL_SIZE", "20"))
    engine_kwargs["max_overflow"] = int(os.getenv("DB_MAX_OVERFLOW", "10"))
    engine_kwargs["pool_timeout"] = int(os.getenv("DB_POOL_TIMEOUT", "30"))
    engine_kwargs["pool_recycle"] = int(os.getenv("DB_POOL_RECYCLE", "1800"))

engine = create_async_engine(
    DATABASE_URL,
    **engine_kwargs,
)


def attach_pool_tenant_reset_listener(sync_engine: Any) -> None:
    """Clear session-level tenant GUCs whenever a pooled connection is checked out."""

    @event.listens_for(sync_engine, "checkout")
    def _reset_tenant_gucs_on_checkout(
        dbapi_connection: Any, _connection_record: Any, _connection_proxy: Any
    ) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute(
                "SELECT "
                "set_config('app.current_school_id', '', false), "
                "set_config('app.current_tenant_id', '', false), "
                "set_config('app.bypass_rls', 'false', false)"
            )
        finally:
            cursor.close()


if not IS_TESTING:
    attach_pool_tenant_reset_listener(engine.sync_engine)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def clear_pg_tenant_gucs(session: AsyncSession) -> None:
    """Explicitly clear PostgreSQL tenant GUCs on the active connection."""
    await session.execute(
        text(
            "SELECT "
            "set_config('app.current_school_id', '', false), "
            "set_config('app.current_tenant_id', '', false), "
            "set_config('app.bypass_rls', 'false', false)"
        )
    )


async def apply_pg_tenant_gucs(
    session: AsyncSession,
    tenant_uuid: Optional[Any],
    school_id: Optional[str],
    bypass_rls: bool = False,
) -> None:
    """Bind transaction-local PostgreSQL RLS GUC settings for defense-in-depth."""
    stmt = text(
        "SELECT "
        "set_config('app.current_school_id', :school_id, true), "
        "set_config('app.current_tenant_id', :tenant_id, true), "
        "set_config('app.bypass_rls', :bypass_rls, true)"
    ).bindparams(
        school_id=str(school_id or ""),
        tenant_id=str(tenant_uuid or ""),
        bypass_rls="true" if bypass_rls else "false",
    )
    await session.execute(stmt)


@asynccontextmanager
async def _legacy_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        async with session.begin():
            tenant_uuid = current_tenant_ctx.get()
            school_id = resolve_active_school_id()
            if tenant_uuid is not None:
                session.info["tenant_uuid"] = tenant_uuid
                if not school_id:
                    res = await session.execute(
                        text("SELECT school_id FROM tenants WHERE id = :tid LIMIT 1"),
                        {"tid": str(tenant_uuid)},
                    )
                    school_id = res.scalar_one_or_none()
                    if school_id:
                        register_tenant_mapping(tenant_uuid, school_id)
                if school_id:
                    session.info["tenant_school_id"] = school_id
            if not school_id and not IS_PRODUCTION:
                school_id = get_current_school_id()
            await apply_pg_tenant_gucs(session, tenant_uuid, school_id, bypass_rls=False)
            yield session


# A session commits when it closes. By default FastAPI closes a "yield" dependency after it has sent
# the response, so a client could act on data that was not saved yet, and a failed commit still looked
# like a success. The sessions below are opened with scope="function", which closes them first.


async def _open_school_session(request: Request) -> AsyncGenerator[AsyncSession, None]:
    if not principal_routing_enabled():
        async with _legacy_db_session() as session:
            yield session
        return
    auth = request.headers.get("Authorization", "")
    bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else None
    token = bearer or request.cookies.get(COOKIE_NAME) or request.cookies.get("auth_token")
    try:
        claims = jwt.decode(
            token or "", JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM],
            options={"require": ["exp", "school_id", "tenant_id"]},
        )
        tenant_id = UUID(claims["tenant_id"])
        school_id = claims["school_id"]
        if not isinstance(school_id, str) or not school_id or not (claims.get("sub") or claims.get("user_id")):
            raise ValueError("Invalid school identity")
    except (jwt.InvalidTokenError, ValueError, TypeError, AttributeError):
        raise HTTPException(401, "School authentication required") from None
    async with principal_session("school", school_id, tenant_id) as session:
        yield session


async def get_db_session(
    session: AsyncSession = Depends(_open_school_session, scope="function"),
) -> AsyncSession:
    return session


@asynccontextmanager
async def _service_db_session(purpose: str):
    if principal_routing_enabled():
        async with principal_session(purpose) as session:
            yield session
    else:
        async with _legacy_db_session() as session:
            yield session


def _service_session(purpose: str):
    async def open_session() -> AsyncGenerator[AsyncSession, None]:
        async with _service_db_session(purpose) as session:
            yield session

    return Depends(open_session, scope="function")


async def get_login_db_session(session: AsyncSession = _service_session("login")) -> AsyncSession:
    return session


async def get_platform_db_session(session: AsyncSession = _service_session("platform")) -> AsyncSession:
    return session


async def get_platform_login_db_session(
    session: AsyncSession = _service_session("platform_login"),
) -> AsyncSession:
    return session


async def get_public_token_db_session(session: AsyncSession = _service_session("token")) -> AsyncSession:
    return session
