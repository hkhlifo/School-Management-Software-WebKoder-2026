"""Resolve database principals from trusted server configuration."""

import asyncio
from contextlib import asynccontextmanager
import json
import os
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from starlette.exceptions import HTTPException

from app.db.runtime_security import inspect_runtime_db_role, transaction_pooler_connect_args


def principal_routing_enabled() -> bool:
    return os.getenv("DATABASE_PRINCIPAL_ROUTING") == "1"


def _database_url(purpose: str, school_id: str | None):
    if purpose in {"school", "worker"}:
        key = f"DATABASE_{purpose.upper()}_URLS"
        try:
            urls = json.loads(os.environ[key])
            raw_url = urls[school_id]
        except (KeyError, TypeError, ValueError):
            raise HTTPException(503, "Database principal is unavailable") from None
    else:
        raw_url = os.environ.get(f"DATABASE_{purpose.upper()}_URL")
    try:
        url = make_url(raw_url)
    except Exception:
        raise HTTPException(503, "Database principal is unavailable") from None
    if url.get_backend_name() != "postgresql" or not url.username:
        raise HTTPException(503, "Database principal is unavailable")
    return url.set(drivername="postgresql+asyncpg")


# Bound concurrent database sessions per API process even with many schools.
_school_connections = asyncio.Semaphore(16)
_service_connections = asyncio.Semaphore(4)


@asynccontextmanager
async def principal_session(purpose: str, school_id: str | None = None, tenant_id: UUID | None = None):
    url = _database_url(purpose, school_id)
    gate = _school_connections if purpose in {"school", "worker"} else _service_connections
    async with gate:
        engine = create_async_engine(
            url, poolclass=NullPool, hide_parameters=True,
            connect_args={"timeout": 10, **transaction_pooler_connect_args(url)},
        )
        sessions = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
        try:
            async with sessions.begin() as session:
                connection = await session.connection()
                if not (await inspect_runtime_db_role(connection)).is_compliant:
                    raise HTTPException(503, "Database principal failed privilege validation")
                if not await session.scalar(text("SELECT erp_identity.ready()")):
                    raise HTTPException(503, "Database principal policies are not active")
                identity = (
                    await session.execute(text("SELECT purpose, school_id, tenant_id FROM erp_identity.scope()"))
                ).one_or_none()
                if identity is None or tuple(identity) != (purpose, school_id, tenant_id):
                    raise HTTPException(503, "Database principal failed scope validation")
                if school_id:
                    session.info.update(tenant_uuid=tenant_id, tenant_school_id=school_id)
                    # School-context definer functions, such as ses_identity_claim_conflicts, read these.
                    # The login's identity policies still bound access, so this cannot widen it.
                    await session.execute(text(
                        "SELECT set_config('app.current_school_id', :school, true), "
                        "set_config('app.current_tenant_id', :tenant, true), "
                        "set_config('app.bypass_rls', 'false', true)"
                    ), {"school": school_id, "tenant": str(tenant_id)})
                yield session
        finally:
            await engine.dispose()


async def execute_school_login(
    session, fallback_stmt, identifier, school_id, *, normalized=None, by_admission=False,
):
    if not principal_routing_enabled():
        return await session.execute(fallback_stmt.limit(1))
    from sqlalchemy import select
    from app.models.user import User

    statement = select(User).from_statement(text(
        "SELECT * FROM erp_identity.lookup_school_login(:identifier, :normalized, :school, :by_admission)"
    ))
    return await session.execute(statement, {
        "identifier": identifier, "normalized": normalized or identifier,
        "school": school_id, "by_admission": by_admission,
    })


@asynccontextmanager
async def authenticated_school_login_session(login_session, tenant):
    if not principal_routing_enabled():
        yield login_session
    elif tenant is None or not tenant.school_id:
        raise HTTPException(403, "School membership is required")
    else:
        async with principal_session("school", tenant.school_id, tenant.id) as session:
            yield session
