"""Defensive integration checks for the 02E database access boundary."""

import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import asyncpg
import jwt
import pytest
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.cli.configure_database_principals import enable_registered_principals, register_principal
from app.db.principal_policies import quote_identifier
from app.db.principal_sessions import principal_session
from app.db.session import get_db_session
from app.middleware.tenant import JWT_ALGORITHM, JWT_SECRET_KEY
from test_verification_reminders_and_eligibility import _base_admin_pg_url, _seed_school_bundle, rem_pg_env


@pytest.mark.asyncio(loop_scope="module")
async def test_authenticated_database_principals_limit_visible_rows(rem_pg_env, monkeypatch):
    target = rem_pg_env["mig_pg_url"]
    a = await _seed_school_bundle(target, school_code="sch-02e-a", school_name="02E School A")
    b = await _seed_school_bundle(target, school_code="sch-02e-b", school_name="02E School B")
    suffix = uuid4().hex[:12]
    password = uuid4().hex
    principals = [
        ("school_a", "school", a), ("school_b", "school", b), ("worker", "worker", a),
        ("login", "login", None), ("platform", "platform", None),
        ("platform_login", "platform_login", None), ("token", "token", None),
    ]
    roles = {label: f"erp_{label}_{suffix}" for label, _, _ in principals}
    admin = await asyncpg.connect(_base_admin_pg_url())
    database_admin = await asyncpg.connect(
        make_url(_base_admin_pg_url()).set(database=make_url(target).database).render_as_string(hide_password=False)
    )
    engine = create_async_engine(make_url(target).set(drivername="postgresql+asyncpg"), hide_parameters=True)
    try:
        for role in roles.values():
            await admin.execute(f"CREATE ROLE {quote_identifier(role)} LOGIN PASSWORD '{password}'")
        async with AsyncSession(engine) as session, session.begin():
            await session.execute(text("SELECT set_config('app.bypass_rls', 'true', true)"))
            for label, purpose, school in principals:
                await register_principal(session, {
                    "role": roles[label],
                    "purpose": purpose,
                    "school_id": school["school_code"] if school else None,
                    "tenant_id": str(school["tenant_uuid"]) if school else None,
                })
                if purpose in {"school", "platform"}:
                    quoted = quote_identifier(roles[label])
                    await session.execute(text(f"GRANT SELECT, UPDATE ON public.users TO {quoted}"))
                if purpose == "school":
                    await session.execute(text(
                        "GRANT EXECUTE ON FUNCTION public.ses_identity_claim_conflicts(text) "
                        f"TO {quote_identifier(roles[label])}"
                    ))
            assert await enable_registered_principals(session) > 0

        def url_for(label):
            return make_url(target).set(username=roles[label], password=password).render_as_string(hide_password=False)

        monkeypatch.setenv("DATABASE_SCHOOL_URLS", json.dumps({
            a["school_code"]: url_for("school_a"), b["school_code"]: url_for("school_b"),
        }))
        monkeypatch.setenv("DATABASE_LOGIN_URL", url_for("login"))
        monkeypatch.setenv("DATABASE_PLATFORM_URL", url_for("platform"))
        monkeypatch.setenv("DATABASE_PLATFORM_LOGIN_URL", url_for("platform_login"))
        monkeypatch.setenv("DATABASE_WORKER_URLS", json.dumps({a["school_code"]: url_for("worker")}))
        monkeypatch.setenv("DATABASE_TOKEN_URL", url_for("token"))
        monkeypatch.setenv("DATABASE_PRINCIPAL_ROUTING", "1")

        application = FastAPI()

        @application.get("/school")
        async def school_identity(session: AsyncSession = Depends(get_db_session)):
            return await session.scalar(text("SELECT school_id FROM erp_identity.scope()"))

        def bearer(school_id, tenant_id):
            claims = {
                "school_id": school_id, "tenant_id": str(tenant_id),
                "sub": "synthetic-user", "exp": datetime.now(timezone.utc) + timedelta(minutes=1),
            }
            return jwt.encode(claims, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)

        async with AsyncClient(transport=ASGITransport(app=application), base_url="http://test") as client:
            assert (await client.get("/school", headers={"X-School-Id": a["school_code"]})).status_code == 401
            response = await client.get("/school", headers={
                "Authorization": f"Bearer {bearer(a['school_code'], a['tenant_uuid'])}",
            })
            assert response.json() == a["school_code"]
            mismatch = await client.get("/school", headers={
                "Authorization": f"Bearer {bearer(a['school_code'], b['tenant_uuid'])}",
            })
            assert mismatch.status_code == 503

        for school in (a, b, a):
            async with principal_session("school", school["school_code"], school["tenant_uuid"]) as session:
                assert (await session.scalars(text("SELECT DISTINCT school_id FROM public.users"))).all() == [
                    school["school_code"]
                ]
                other = b if school is a else a
                changed = await session.execute(text(
                    "UPDATE public.users SET name = 'unexpected' WHERE school_id = :school"
                ), {"school": other["school_code"]})
                assert changed.rowcount == 0
                assert not await session.scalar(text(
                    "SELECT has_table_privilege(current_user, 'erp_identity.principals', 'UPDATE')"
                ))
                # Sender registration's cross-school domain check needs the routed school context.
                assert await session.scalar(text(
                    "SELECT ses_identity_claim_conflicts('school-02e.example')"
                )) is False

        async with principal_session("platform") as session:
            assert await session.scalar(text("SELECT count(DISTINCT school_id) FROM public.users")) >= 2
        async with principal_session("platform_login") as session:
            assert not await session.scalar(text(
                "SELECT has_table_privilege(current_user, 'public.users', 'SELECT')"
            ))
        async with principal_session("worker", a["school_code"], a["tenant_uuid"]) as session:
            assert await session.scalar(text("SELECT school_id FROM erp_identity.scope()")) == a["school_code"]
        async with principal_session("token") as session:
            assert not await session.scalar(text(
                "SELECT has_table_privilege(current_user, 'public.guardian_email_verifications', 'SELECT')"
            ))
            assert await session.scalar(text(
                "SELECT count(*) FROM public.get_email_verification_challenge_by_digest(:digest)"
            ), {"digest": "0" * 64}) <= 1
        async with principal_session("login") as session:
            assert not await session.scalar(text(
                "SELECT has_table_privilege(current_user, 'public.users', 'SELECT')"
            ))
            assert await session.scalar(text(
                "SELECT count(*) FROM erp_identity.lookup_school_login(:email, :email, :school, false)"
            ), {"email": f"admin-{a['school_code']}@example.edu", "school": a["school_code"]}) == 1
    finally:
        await engine.dispose()
        for role in roles.values():
            await database_admin.execute(f"DROP OWNED BY {quote_identifier(role)}")
            await admin.execute(f"DROP ROLE IF EXISTS {quote_identifier(role)}")
        await database_admin.close()
        await admin.close()
