import asyncio
import importlib
import os
import uuid

import asyncpg
import jwt
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.tenant_context import (
    bind_tenant_context,
    register_tenant_listeners,
    reset_tenant_context,
)
from app.db.base import Base
from app.db.runtime_security import (
    resolve_migration_database_url,
    resolve_runtime_database_url,
    verify_runtime_database_security,
)
from app.core.super_admin_deps import _get_super_admin_secret
from app.db.session import apply_pg_tenant_gucs, attach_pool_tenant_reset_listener, get_db_session
from app.main import app
from app.middleware.tenant import JWT_ALGORITHM
from app.models.academic import AcademicYear
from app.models.audit import AuditLog
from app.models.notifications import Notification, NotificationOutbox, NotificationPreference
from app.models.school import School
from app.models.student_lifecycle import (
    GuardianPermission,
    GuardianProfile,
    GuardianRelationship,
    StudentGuardian,
    StudentProfile,
)
from app.models.tenant import SubscriptionPlan, Tenant
from app.models.user import User

from notification_schema import add_notification_setting_columns

mig_013 = importlib.import_module("app.db.migrations.013_notification_database_foundation")

pytestmark = pytest.mark.asyncio(loop_scope="module")

register_tenant_listeners()


def _base_admin_pg_url() -> str:
    raw = os.getenv("TEST_POSTGRES_ADMIN_URL") or os.getenv("DATABASE_URL") or (
        "postgresql://postgres@localhost:5432/postgres"
    )
    url = raw.replace("postgresql+asyncpg://", "postgresql://")
    if "/" in url.rsplit("@", 1)[-1]:
        prefix = url.rsplit("/", 1)[0]
        return f"{prefix}/postgres"
    return f"{url}/postgres"


def _build_db_url(base_postgres_url: str, db_name: str, user: str = None, password: str = None) -> str:
    prefix = base_postgres_url.rsplit("/", 1)[0]
    if user and password:
        scheme, rest = prefix.split("://", 1)
        host_port = rest.split("@", 1)[-1]
        return f"{scheme}://{user}:{password}@{host_port}/{db_name}"
    return f"{prefix}/{db_name}"


RLS_SCHOOL_TABLES = [
    "users",
    "audit_logs",
    "student_profiles",
    "guardian_profiles",
    "guardian_relationships",
    "guardian_permissions",
    "student_guardians",
]


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def rsec_env():
    admin_url = _base_admin_pg_url()
    suffix = uuid.uuid4().hex[:10]
    db_name = f"sms_test_rsec_02c_{suffix}"
    migrator_role = f"sms_migrator_{suffix}"
    runtime_role = f"sms_runtime_{suffix}"
    bypass_role = f"sms_bypass_{suffix}"
    inherited_role = f"sms_inherited_{suffix}"
    worker_role = f"sms_worker_{suffix}"
    pw = f"SecPass02c_{suffix}!"

    admin_conn = await asyncpg.connect(admin_url)
    try:
        await admin_conn.execute(f'CREATE DATABASE "{db_name}"')
        await admin_conn.execute(
            f"""
            CREATE ROLE "{migrator_role}" LOGIN PASSWORD '{pw}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
            CREATE ROLE "{runtime_role}"  LOGIN PASSWORD '{pw}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
            CREATE ROLE "{bypass_role}"   LOGIN PASSWORD '{pw}' NOSUPERUSER NOCREATEDB NOCREATEROLE BYPASSRLS;
            CREATE ROLE "{inherited_role}" LOGIN PASSWORD '{pw}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
            CREATE ROLE "{worker_role}"   LOGIN PASSWORD '{pw}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
            GRANT "{bypass_role}" TO "{inherited_role}";
            """
        )
    finally:
        await admin_conn.close()

    test_pg_url = _build_db_url(admin_url, db_name)
    migrator_pg_url = _build_db_url(admin_url, db_name, user=migrator_role, password=pw)
    runtime_sa_url = _build_db_url(admin_url, db_name, user=runtime_role, password=pw).replace(
        "postgresql://", "postgresql+asyncpg://", 1
    )
    bypass_sa_url = _build_db_url(admin_url, db_name, user=bypass_role, password=pw).replace(
        "postgresql://", "postgresql+asyncpg://", 1
    )
    inherited_sa_url = _build_db_url(admin_url, db_name, user=inherited_role, password=pw).replace(
        "postgresql://", "postgresql+asyncpg://", 1
    )
    worker_sa_url = _build_db_url(admin_url, db_name, user=worker_role, password=pw).replace(
        "postgresql://", "postgresql+asyncpg://", 1
    )
    superuser_sa_url = test_pg_url.replace("postgresql://", "postgresql+asyncpg://", 1)

    # Grant schema ownership/create to migrator_role and revoke public CREATE
    conn = await asyncpg.connect(test_pg_url)
    try:
        await conn.execute(
            f"""
            REVOKE ALL ON SCHEMA public FROM PUBLIC;
            ALTER SCHEMA public OWNER TO "{migrator_role}";
            GRANT USAGE, CREATE ON SCHEMA public TO "{migrator_role}";
            """
        )
    finally:
        await conn.close()

    # Create prerequisite tables as migrator_role so migrator owns them
    mig_sa_url = migrator_pg_url.replace("postgresql://", "postgresql+asyncpg://", 1)
    mig_engine = create_async_engine(mig_sa_url, poolclass=NullPool)
    prereq_tables = [
        School.__table__,
        SubscriptionPlan.__table__,
        Tenant.__table__,
        User.__table__,
        AuditLog.__table__,
        AcademicYear.__table__,
        StudentProfile.__table__,
        GuardianProfile.__table__,
        GuardianRelationship.__table__,
        GuardianPermission.__table__,
        StudentGuardian.__table__,
    ]
    async with mig_engine.begin() as sa_conn:
        await sa_conn.run_sync(lambda sync_conn: Base.metadata.create_all(sync_conn, tables=prereq_tables))
    await mig_engine.dispose()

    # Run Migration 013 as migrator_role
    await mig_013.run_migration(database_url=migrator_pg_url)
    await add_notification_setting_columns(migrator_pg_url)

    outbox_migration = importlib.import_module("app.db.migrations.018_outbox_processing")
    outbox_migration_engine = create_async_engine(migrator_pg_url.replace("postgresql://", "postgresql+asyncpg://", 1))
    try:
        async with AsyncSession(outbox_migration_engine) as migration_session, migration_session.begin():
            await outbox_migration.upgrade(migration_session)
    finally:
        await outbox_migration_engine.dispose()

    # Enable RLS on prerequisite tables and grant least-privilege access to runtime & worker roles
    conn = await asyncpg.connect(migrator_pg_url)
    try:
        for tbl in RLS_SCHOOL_TABLES:
            await conn.execute(
                f"""
                ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;
                ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;
                CREATE POLICY rls_tenant_isolation ON {tbl}
                    USING (
                        current_setting('app.bypass_rls', true) = 'true'
                        OR school_id = NULLIF(current_setting('app.current_school_id', true), '')
                    )
                    WITH CHECK (
                        current_setting('app.bypass_rls', true) = 'true'
                        OR school_id = NULLIF(current_setting('app.current_school_id', true), '')
                    );
                """
            )

        async with conn.transaction():
            await conn.execute("SELECT set_config('app.bypass_rls', 'true', true);")
            await conn.execute(
                f"""
                REVOKE CREATE ON SCHEMA public FROM "{runtime_role}", "{bypass_role}", "{inherited_role}", "{worker_role}";
                GRANT USAGE ON SCHEMA public TO "{runtime_role}", "{bypass_role}", "{inherited_role}", "{worker_role}";
                GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO "{runtime_role}", "{bypass_role}", "{inherited_role}";
                GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO "{runtime_role}";

                -- Least-privilege future notification worker role
                GRANT SELECT ON schools, tenants, users, student_profiles, guardian_profiles,
                    guardian_relationships, guardian_permissions, student_guardians,
                    school_notification_settings, school_sender_identities, notification_templates,
                    notification_preferences TO "{worker_role}";
                GRANT SELECT, INSERT, UPDATE ON notification_outbox, notifications, notification_deliveries TO "{worker_role}";
                GRANT INSERT ON audit_logs TO "{worker_role}";

                -- Seed School A and School B data
                INSERT INTO schools (id, name, code, state, district, is_active, created_at, updated_at) VALUES
                    ('sch-a', 'School A', 'SCHA', 'KA', 'BLR', TRUE, NOW(), NOW()),
                    ('sch-b', 'School B', 'SCHB', 'MH', 'MUM', TRUE, NOW(), NOW());

                INSERT INTO users (
                    id, school_id, user_type, name, email, password_hash,
                    is_active, must_change_password, account_status, credential_version, created_at, updated_at
                ) VALUES
                    ('usr-a-1', 'sch-a', 'parent', 'Parent A', 'pa@a.edu', 'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                    ('usr-b-1', 'sch-b', 'parent', 'Parent B', 'pb@b.edu', 'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                    ('usr-sa',  NULL,    'super_admin', 'Owner', 'owner@erp.local', 'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW());
                """
            )
    finally:
        await conn.close()

    superuser_engine = create_async_engine(superuser_sa_url, poolclass=NullPool)
    bypass_engine = create_async_engine(bypass_sa_url, poolclass=NullPool)
    inherited_engine = create_async_engine(inherited_sa_url, poolclass=NullPool)
    worker_engine = create_async_engine(worker_sa_url, poolclass=NullPool)

    # Pooled runtime engine (pool_size=1, max_overflow=0) to prove zero connection pool leakage
    pooled_runtime_engine = create_async_engine(runtime_sa_url, pool_size=1, max_overflow=0)
    attach_pool_tenant_reset_listener(pooled_runtime_engine.sync_engine)

    # Concurrent runtime engine (pool_size=4)
    concurrent_runtime_engine = create_async_engine(runtime_sa_url, pool_size=4, max_overflow=0)
    attach_pool_tenant_reset_listener(concurrent_runtime_engine.sync_engine)

    try:
        yield {
            "superuser_engine": superuser_engine,
            "bypass_engine": bypass_engine,
            "inherited_engine": inherited_engine,
            "worker_engine": worker_engine,
            "pooled_runtime_engine": pooled_runtime_engine,
            "concurrent_runtime_engine": concurrent_runtime_engine,
            "runtime_role": runtime_role,
            "alpha_uuid": uuid.uuid5(uuid.NAMESPACE_DNS, "sch-a"),
            "beta_uuid": uuid.uuid5(uuid.NAMESPACE_DNS, "sch-b"),
        }
    finally:
        for eng in (
            superuser_engine,
            bypass_engine,
            inherited_engine,
            worker_engine,
            pooled_runtime_engine,
            concurrent_runtime_engine,
        ):
            await eng.dispose()

        drop_conn = await asyncpg.connect(admin_url)
        try:
            await drop_conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = $1 AND pid <> pg_backend_pid()",
                db_name,
            )
            await drop_conn.execute(f'DROP DATABASE IF EXISTS "{db_name}"')
            for role in (worker_role, inherited_role, bypass_role, runtime_role, migrator_role):
                await drop_conn.execute(f'DROP ROLE IF EXISTS "{role}"')
        finally:
            await drop_conn.close()


@pytest.mark.asyncio(loop_scope="module")
async def test_role_separation_validation_and_privileged_rejections(rsec_env, monkeypatch):
    # 1. Restricted runtime role passes strict validation
    rep_runtime = await verify_runtime_database_security(rsec_env["pooled_runtime_engine"], strict=True)
    assert rep_runtime.is_compliant is True
    assert rep_runtime.role_name == rsec_env["runtime_role"]
    assert rep_runtime.rolsuper is False
    assert rep_runtime.rolbypassrls is False
    assert rep_runtime.schema_create_on_public is False

    # 2. Superuser role rejected
    with pytest.raises(RuntimeError, match="SUPERUSER"):
        await verify_runtime_database_security(rsec_env["superuser_engine"], strict=True)

    # 3. BYPASSRLS role rejected
    with pytest.raises(RuntimeError, match="BYPASSRLS"):
        await verify_runtime_database_security(rsec_env["bypass_engine"], strict=True)

    # 4. Inherited privileged role rejected
    with pytest.raises(RuntimeError, match="inherits privileged role"):
        await verify_runtime_database_security(rsec_env["inherited_engine"], strict=True)

    # 5. Runtime URL resolution never falls back to MIGRATION_DATABASE_URL
    monkeypatch.setenv("MIGRATION_DATABASE_URL", "postgresql+asyncpg://mig:pw@localhost/db")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert "mig:pw" not in resolve_runtime_database_url()
    assert resolve_migration_database_url() == "postgresql+asyncpg://mig:pw@localhost/db"


@pytest.mark.asyncio(loop_scope="module")
async def test_platform_guard_reads_schoolless_admin_under_restricted_rls(rsec_env):
    sessions = async_sessionmaker(rsec_env["pooled_runtime_engine"], expire_on_commit=False)

    async def override_db():
        async with sessions() as session, session.begin():
            await apply_pg_tenant_gucs(session, None, None)
            yield session

    def platform_token(version):
        return jwt.encode({
            "sub": "usr-sa",
            "role": "super_admin",
            "tenant_id": None,
            "school_id": None,
            "iss": "school-erp",
            "aud": "super-admin",
            "credential_version": version,
        }, _get_super_admin_secret(), algorithm=JWT_ALGORITHM)

    app.dependency_overrides[get_db_session] = override_db
    from app.db.session import get_platform_db_session
    app.dependency_overrides[get_platform_db_session] = override_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            path = "/api/v1/super-admin/auth/me"
            denied = await client.get(path, headers={"Authorization": f"Bearer {platform_token(2)}"})
            allowed = await client.get(path, headers={"Authorization": f"Bearer {platform_token(1)}"})
            assert denied.status_code == 401
            assert allowed.status_code == 200
        async with rsec_env["pooled_runtime_engine"].connect() as connection:
            assert await connection.scalar(text("SELECT current_setting('app.bypass_rls', true)")) == "false"
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        app.dependency_overrides.pop(get_platform_db_session, None)


@pytest.mark.asyncio(loop_scope="module")
async def test_runtime_role_cannot_modify_schema_and_worker_is_least_privilege(rsec_env):
    # Unauthorized DDL rejected for runtime role
    async with rsec_env["pooled_runtime_engine"].connect() as conn:
        with pytest.raises(DBAPIError):
            await conn.execute(text("CREATE TABLE rogue_table (id INT);"))
        await conn.rollback()

    # Future worker role passes strict role checks, can read/write outbox, cannot DELETE notifications or CREATE TABLE
    rep_worker = await verify_runtime_database_security(rsec_env["worker_engine"], strict=True)
    assert rep_worker.is_compliant is True
    async with rsec_env["worker_engine"].connect() as conn:
        with pytest.raises(DBAPIError):
            await conn.execute(text("CREATE TABLE rogue_worker_tbl (id INT);"))
        await conn.rollback()
        with pytest.raises(DBAPIError):
            await conn.execute(text("DELETE FROM notifications WHERE id = 'none';"))
        await conn.rollback()


@pytest.mark.asyncio(loop_scope="module")
async def test_rls_isolation_cross_school_dml_missing_context_and_super_admin(rsec_env):
    runtime_sm = async_sessionmaker(
        bind=rsec_env["pooled_runtime_engine"],
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    # Seed one row in sch-a and one row in sch-b
    tok_a = bind_tenant_context(rsec_env["alpha_uuid"], "sch-a")
    try:
        async with runtime_sm() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, rsec_env["alpha_uuid"], "sch-a", bypass_rls=False)
                session.add(
                    NotificationOutbox(
                        id="nout-rsec-a1",
                        school_id="sch-a",
                        event_type="FEE_REMINDER",
                        aggregate_type="ledger",
                        aggregate_id="l1",
                        idempotency_key="rsec-a1",
                    )
                )
    finally:
        reset_tenant_context(tok_a)

    tok_b = bind_tenant_context(rsec_env["beta_uuid"], "sch-b")
    try:
        async with runtime_sm() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, rsec_env["beta_uuid"], "sch-b", bypass_rls=False)
                session.add(
                    NotificationOutbox(
                        id="nout-rsec-b1",
                        school_id="sch-b",
                        event_type="FEE_REMINDER",
                        aggregate_type="ledger",
                        aggregate_id="l2",
                        idempotency_key="rsec-b1",
                    )
                )
    finally:
        reset_tenant_context(tok_b)

    # School A read isolation & cross-school insert/update/delete rejection
    tok_a = bind_tenant_context(rsec_env["alpha_uuid"], "sch-a")
    try:
        async with runtime_sm() as session:
            await apply_pg_tenant_gucs(session, rsec_env["alpha_uuid"], "sch-a", bypass_rls=False)
            rows = (await session.execute(select(NotificationOutbox))).scalars().all()
            assert [r.id for r in rows] == ["nout-rsec-a1"]

            # Cross-school INSERT via SQL blocked by RLS WITH CHECK
            with pytest.raises(DBAPIError):
                await session.execute(
                    text(
                        "INSERT INTO notification_outbox (id, school_id, event_type, aggregate_type, aggregate_id, idempotency_key) "
                        "VALUES ('nout-forged', 'sch-b', 'TEST', 't', '1', 'forged')"
                    )
                )
            await session.rollback()

            # Cross-school UPDATE / DELETE via SQL affects 0 rows under RLS
            await apply_pg_tenant_gucs(session, rsec_env["alpha_uuid"], "sch-a", bypass_rls=False)
            upd = await session.execute(
                text("UPDATE notification_outbox SET status = 'FAILED' WHERE id = 'nout-rsec-b1'")
            )
            assert upd.rowcount == 0
            dele = await session.execute(
                text("DELETE FROM notification_outbox WHERE id = 'nout-rsec-b1'")
            )
            assert dele.rowcount == 0
            await session.rollback()
    finally:
        reset_tenant_context(tok_a)

    # Missing tenant context -> 0 rows visible, insert rejected
    async with runtime_sm() as session:
        await apply_pg_tenant_gucs(session, None, None, bypass_rls=False)
        rows = (await session.execute(select(NotificationOutbox))).scalars().all()
        assert rows == []
        with pytest.raises(DBAPIError):
            await session.execute(
                text(
                    "INSERT INTO notification_outbox (id, school_id, event_type, aggregate_type, aggregate_id, idempotency_key) "
                    "VALUES ('nout-noctx', 'sch-a', 'TEST', 't', '1', 'noctx')"
                )
            )
        await session.rollback()

    # Authorized super-admin bypass_rls=True reads across schools (never reads sch-main fallback)
    async with runtime_sm() as session:
        async with session.begin():
            await apply_pg_tenant_gucs(session, None, None, bypass_rls=True)
            all_rows = (
                await session.execute(
                    select(NotificationOutbox).execution_options(ignore_tenant=True)
                )
            ).scalars().all()
            assert {r.school_id for r in all_rows} == {"sch-a", "sch-b"}


@pytest.mark.asyncio(loop_scope="module")
async def test_connection_pool_leakage_commit_rollback_and_concurrency(rsec_env):
    pooled_sm = async_sessionmaker(
        bind=rsec_env["pooled_runtime_engine"],
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    # 1. Pool reset clears GUCs after commit on single-connection pool (pool_size=1)
    tok_a = bind_tenant_context(rsec_env["alpha_uuid"], "sch-a")
    try:
        async with pooled_sm() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, rsec_env["alpha_uuid"], "sch-a", bypass_rls=False)
                # Also simulate a session-level GUC leak (is_local=false) to prove pool reset listener clears it!
                await session.execute(text("SELECT set_config('app.current_school_id', 'sch-a', false)"))
                await session.execute(text("SELECT set_config('app.bypass_rls', 'true', false)"))
    finally:
        reset_tenant_context(tok_a)

    # Reuse the SAME single pooled connection without binding tenant context
    async with pooled_sm() as session:
        guc_school = await session.scalar(text("SELECT current_setting('app.current_school_id', true)"))
        guc_bypass = await session.scalar(text("SELECT current_setting('app.bypass_rls', true)"))
        assert guc_school == ""
        assert guc_bypass == "false"
        rows = (await session.execute(select(NotificationOutbox))).scalars().all()
        assert rows == []

    # 2. Rollback clears transaction-local GUCs
    async with pooled_sm() as session:
        await apply_pg_tenant_gucs(session, rsec_env["alpha_uuid"], "sch-a", bypass_rls=False)
        assert await session.scalar(text("SELECT current_setting('app.current_school_id', true)")) == "sch-a"
        await session.rollback()
        assert await session.scalar(text("SELECT current_setting('app.current_school_id', true)")) == ""

    # 3. Concurrent tenant requests on shared pooled engine stay isolated
    conc_sm = async_sessionmaker(
        bind=rsec_env["concurrent_runtime_engine"],
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    async def _query_school(tenant_uuid, school_id: str) -> list[str]:
        tok = bind_tenant_context(tenant_uuid, school_id)
        try:
            async with conc_sm() as s:
                async with s.begin():
                    await apply_pg_tenant_gucs(s, tenant_uuid, school_id, bypass_rls=False)
                    await asyncio.sleep(0.02)
                    rows = (await s.execute(select(NotificationOutbox))).scalars().all()
                    return [r.school_id for r in rows]
        finally:
            reset_tenant_context(tok)

    res_list = await asyncio.gather(
        _query_school(rsec_env["alpha_uuid"], "sch-a"),
        _query_school(rsec_env["beta_uuid"], "sch-b"),
        _query_school(rsec_env["alpha_uuid"], "sch-a"),
        _query_school(rsec_env["beta_uuid"], "sch-b"),
    )
    assert res_list == [["sch-a"], ["sch-b"], ["sch-a"], ["sch-b"]]


@pytest.mark.parametrize(
    ("url", "mode", "pooled"),
    [
        ("postgresql+asyncpg://r:p@aws-0-ap-south-1.pooler.supabase.com:6543/postgres", None, True),
        ("postgresql+asyncpg://r:p@aws-0-ap-south-1.pooler.supabase.com:5432/postgres", None, False),
        ("postgresql+asyncpg://r:p@db.internal:6432/app", "1", True),
        ("postgresql+asyncpg://r:p@aws-0-ap-south-1.pooler.supabase.com:6543/postgres", "0", False),
    ],
)
def test_transaction_pooler_disables_prepared_statement_caches(monkeypatch, url, mode, pooled):
    from app.db.runtime_security import transaction_pooler_connect_args

    if mode is None:
        monkeypatch.delenv("DATABASE_TRANSACTION_POOLER", raising=False)
    else:
        monkeypatch.setenv("DATABASE_TRANSACTION_POOLER", mode)
    args = transaction_pooler_connect_args(url)
    assert bool(args) is pooled
    if pooled:
        assert args["statement_cache_size"] == 0 and args["prepared_statement_cache_size"] == 0
        assert args["prepared_statement_name_func"]() != args["prepared_statement_name_func"]()
