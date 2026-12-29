import asyncio
import base64
from datetime import datetime, timedelta, timezone
import importlib
import os
from typing import Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, urlparse
import uuid

import asyncpg
from httpx import ASGITransport, AsyncClient
import jwt
import pytest
import pytest_asyncio
import redis.asyncio as aioredis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.v1.email_verification import get_email_verification_transport
from app.core import config as app_config
from app.core.tenant_context import (
    bind_tenant_context,
    register_tenant_listeners,
    reset_tenant_context,
)
from app.db.base import Base
from app.db.session import apply_pg_tenant_gucs, get_db_session
from app.main import app
from app.middleware.tenant import JWT_ALGORITHM, JWT_SECRET_KEY
from app.models.academic import AcademicYear
from app.models.email_verification import (
    EmailVerificationChallenge,
    EmailVerificationStatus,
    GuardianEmailVerification,
)
from app.models.notifications import (
    NotificationChannel,
    NotificationPreference,
    SchoolNotificationSetting,
)
from app.models.school import School
from app.models.tenant import SubscriptionPlan, Tenant
from app.models.student_lifecycle import (
    GuardianPermission,
    GuardianProfile,
    GuardianRelationship,
    StudentGuardian,
    StudentProfile,
)
from app.models.user import User
from app.services import student_rate_limit as rl_mod
from app.services.email_verification_service import (
    EmailVerificationDispatchResult,
    EmailVerificationError,
    EmailVerificationService,
    UnconfiguredEmailVerificationTransport,
)
from app.services.notification_recipient_resolver import NotificationRecipientResolver
from app.services.student_rate_limit import RateLimitExceededError, StudentRateLimitService

from notification_schema import add_notification_setting_columns

mig_013 = importlib.import_module("app.db.migrations.013_notification_database_foundation")
mig_014 = importlib.import_module("app.db.migrations.014_email_verification_foundation")
mig_015 = importlib.import_module("app.db.migrations.015_bulk_email_verification_and_invitations")
mig_016 = importlib.import_module("app.db.migrations.016_verification_reminders_quotas_and_snapshots")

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


def _build_db_url(
    base_postgres_url: str,
    db_name: str,
    user: Optional[str] = None,
    password: Optional[str] = None,
) -> str:
    prefix = base_postgres_url.rsplit("/", 1)[0]
    if user and password:
        scheme, rest = prefix.split("://", 1)
        host_port = rest.split("@", 1)[-1]
        return f"{scheme}://{user}:{password}@{host_port}/{db_name}"
    return f"{prefix}/{db_name}"


class CaptureVerificationTransport:
    """Test-only transport capturing verification links without sending real email."""

    def __init__(self) -> None:
        self.sent_calls: List[Dict[str, str]] = []

    async def send_verification_link(
        self,
        *,
        school_id: str,
        recipient_email: str,
        verification_link: str,
        expires_at: datetime,
        verification_id: str,
        challenge_id: str,
    ) -> EmailVerificationDispatchResult:
        self.sent_calls.append(
            {
                "school_id": school_id,
                "recipient_email": recipient_email,
                "verification_link": verification_link,
                "expires_at": expires_at.isoformat(),
                "verification_id": verification_id,
                "challenge_id": challenge_id,
            }
        )
        return EmailVerificationDispatchResult(
            dispatched=True,
            status="SENT_TO_MOCK",
            provider="test-mock",
            message_id=f"mock-{challenge_id}",
        )


def _extract_token(link: str) -> str:
    parsed = urlparse(link)
    return parse_qs(parsed.fragment)["token"][0]


RLS_PREREQ_TABLES = [
    "users",
    "student_profiles",
    "guardian_profiles",
    "guardian_relationships",
    "guardian_permissions",
    "student_guardians",
]


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def ev_pg_env():
    admin_url = _base_admin_pg_url()
    suffix = uuid.uuid4().hex[:10]
    db_name = f"sms_test_ev_02d1_{suffix}"
    mig_role = f"sms_ev_mig_{suffix}"
    mig_pass = f"MigPass02d1_{suffix}!"
    run_role = f"sms_ev_run_{suffix}"
    run_pass = f"RunPass02d1_{suffix}!"

    admin_conn = await asyncpg.connect(admin_url)
    try:
        await admin_conn.execute(f'CREATE DATABASE "{db_name}"')
        await admin_conn.execute(
            f'CREATE ROLE "{mig_role}" LOGIN PASSWORD \'{mig_pass}\' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS'
        )
        await admin_conn.execute(
            f'CREATE ROLE "{run_role}" LOGIN PASSWORD \'{run_pass}\' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS'
        )
    finally:
        await admin_conn.close()

    mig_pg_url = _build_db_url(admin_url, db_name, user=mig_role, password=mig_pass)
    run_pg_url = _build_db_url(admin_url, db_name, user=run_role, password=run_pass)
    mig_sa_url = mig_pg_url.replace("postgresql://", "postgresql+asyncpg://", 1)
    run_sa_url = run_pg_url.replace("postgresql://", "postgresql+asyncpg://", 1)

    super_db_conn = await asyncpg.connect(_build_db_url(admin_url, db_name))
    try:
        await super_db_conn.execute(f'ALTER SCHEMA public OWNER TO "{mig_role}";')
    finally:
        await super_db_conn.close()

    # Create prerequisite tables as mig_role
    prereq_engine = create_async_engine(mig_sa_url, poolclass=NullPool)
    prereq_tables = [
        School.__table__,
        SubscriptionPlan.__table__,
        Tenant.__table__,
        User.__table__,
        AcademicYear.__table__,
        StudentProfile.__table__,
        GuardianProfile.__table__,
        GuardianRelationship.__table__,
        GuardianPermission.__table__,
        StudentGuardian.__table__,
    ]
    async with prereq_engine.begin() as sa_conn:
        await sa_conn.run_sync(lambda sync_conn: Base.metadata.create_all(sync_conn, tables=prereq_tables))
    await prereq_engine.dispose()

    conn = await asyncpg.connect(mig_pg_url)
    try:
        for tbl in RLS_PREREQ_TABLES:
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
    finally:
        await conn.close()

    # Run migrations 013 + 014 + 015 as migrator role, and verify 014 idempotency.
    await mig_013.run_migration(database_url=mig_pg_url)
    await add_notification_setting_columns(mig_pg_url)
    await mig_014.run_migration(database_url=mig_pg_url)
    await mig_014.run_migration(database_url=mig_pg_url)
    await mig_015.run_migration(database_url=mig_pg_url)
    await mig_016.run_migration(database_url=mig_pg_url)

    conn = await asyncpg.connect(mig_pg_url)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.bypass_rls', 'true', true);")
            await conn.execute(f'GRANT USAGE ON SCHEMA public TO "{run_role}";')
            await conn.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO "{run_role}";')
            await conn.execute(f'GRANT EXECUTE ON FUNCTION get_email_verification_challenge_by_digest(TEXT) TO "{run_role}";')
            await conn.execute(f'GRANT EXECUTE ON FUNCTION consume_email_verification_challenge_by_digest(TEXT) TO "{run_role}";')

            await conn.execute(
                """
                INSERT INTO schools (id, name, code, state, district, is_active, created_at, updated_at) VALUES
                    ('sch-ev-alpha', 'EV Alpha School', 'EVALPHA', 'KA', 'BLR', TRUE, NOW(), NOW()),
                    ('sch-ev-beta',  'EV Beta School',  'EVBETA',  'MH', 'MUM', TRUE, NOW(), NOW());
                """
            )
            await conn.execute(
                """
                INSERT INTO tenants (
                    id, school_code, slug, name, school_id, status,
                    admission_seq_prefix, receipt_seq_prefix,
                    current_student_count, current_staff_count, grace_period_days,
                    created_at, updated_at
                ) VALUES
                    ($1::uuid, 'evalpha', 'evalpha', 'EV Alpha School', 'sch-ev-alpha', 'ACTIVE', 'ADM', 'RCPT', 0, 0, 7, NOW(), NOW()),
                    ($2::uuid, 'evbeta',  'evbeta',  'EV Beta School',  'sch-ev-beta',  'ACTIVE', 'ADM', 'RCPT', 0, 0, 7, NOW(), NOW());
                """,
                str(uuid.uuid5(uuid.NAMESPACE_DNS, "sch-ev-alpha")),
                str(uuid.uuid5(uuid.NAMESPACE_DNS, "sch-ev-beta")),
            )
            await conn.execute(
            """
            INSERT INTO school_notification_settings (
                id, school_id, email_enabled, sms_enabled, in_app_enabled,
                attendance_alerts_enabled, fee_reminders_enabled, payment_confirmations_enabled
            ) VALUES
                ('sns-ev-alpha', 'sch-ev-alpha', TRUE, TRUE, TRUE, TRUE, TRUE, TRUE),
                ('sns-ev-beta',  'sch-ev-beta',  TRUE, TRUE, TRUE, TRUE, TRUE, TRUE);

            INSERT INTO users (
                id, school_id, user_type, name, email, password_hash,
                is_active, must_change_password, account_status, credential_version, created_at, updated_at
            ) VALUES
                ('usr-ev-a-admin', 'sch-ev-alpha', 'admin',   'Alpha Admin',   'admin@alpha.test',  'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                ('usr-ev-a-stu-1', 'sch-ev-alpha', 'student', 'Student One',   'stu1@school.internal', 'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                ('usr-ev-a-stu-2', 'sch-ev-alpha', 'student', 'Student Two',   'stu2@school.internal', 'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                ('usr-ev-a-par-1', 'sch-ev-alpha', 'parent',  'Portal Parent', 'portal.parent@example.com', 'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                ('usr-ev-b-stu-1', 'sch-ev-beta',  'student', 'Beta Student',  'bstu@school.internal', 'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                ('usr-ev-b-par-1', 'sch-ev-beta',  'parent',  'Beta Parent',   'shared@example.com',   'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW());

            INSERT INTO student_profiles (
                id, school_id, user_id, admission_number, full_name, lifecycle_status,
                is_graduated, row_version, created_at, updated_at
            ) VALUES
                ('sp-ev-a-1', 'sch-ev-alpha', 'usr-ev-a-stu-1', 'EV-1', 'Child One',   'ACTIVE', FALSE, 1, NOW(), NOW()),
                ('sp-ev-a-2', 'sch-ev-alpha', 'usr-ev-a-stu-2', 'EV-2', 'Child Two',   'ACTIVE', FALSE, 1, NOW(), NOW()),
                ('sp-ev-b-1', 'sch-ev-beta',  'usr-ev-b-stu-1', 'EV-B1','Beta Child',  'ACTIVE', FALSE, 1, NOW(), NOW());

            INSERT INTO guardian_profiles (
                id, school_id, user_id, display_name, relationship_contact_email, created_at, updated_at
            ) VALUES
                ('gp-ev-a-acct',   'sch-ev-alpha', 'usr-ev-a-par-1', 'Portal Guardian',      'portal.parent@example.com', NOW(), NOW()),
                ('gp-ev-a-noacct', 'sch-ev-alpha', NULL,             'Accountless Guardian', 'noacct.parent@example.com', NOW(), NOW()),
                ('gp-ev-a-admin',  'sch-ev-alpha', NULL,             'Admin Approved Unver', 'admin.unver@example.com',   NOW(), NOW()),
                ('gp-ev-a-shared', 'sch-ev-alpha', NULL,             'Alpha Shared Email',   'shared@example.com',        NOW(), NOW()),
                ('gp-ev-a-chg',    'sch-ev-alpha', NULL,             'Change Email Guard',   'old.addr@example.com',      NOW(), NOW()),
                ('gp-ev-a-trig',   'sch-ev-alpha', NULL,             'SQL Trigger Guard',    'trig.old@example.com',      NOW(), NOW()),
                ('gp-ev-a-pref',   'sch-ev-alpha', NULL,             'Null Pref Guard',      'nullpref@example.com',      NOW(), NOW()),
                ('gp-ev-b-shared', 'sch-ev-beta',  'usr-ev-b-par-1', 'Beta Shared Email',    'shared@example.com',        NOW(), NOW());

            INSERT INTO guardian_relationships (
                id, school_id, guardian_profile_id, student_id, relationship_type, is_primary_contact,
                verification_status, approved_by, approved_at, status, is_primary_guardian,
                has_pickup_permission, is_financial_payer, access_status, created_at, updated_at
            ) VALUES
                ('gr-ev-a-acct-1',   'sch-ev-alpha', 'gp-ev-a-acct',   'sp-ev-a-1', 'GUARDIAN', TRUE,  'ADMIN_APPROVED', 'usr-ev-a-admin', NOW(), 'ACTIVE', TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW()),
                ('gr-ev-a-acct-2',   'sch-ev-alpha', 'gp-ev-a-acct',   'sp-ev-a-2', 'GUARDIAN', TRUE,  'ADMIN_APPROVED', 'usr-ev-a-admin', NOW(), 'ACTIVE', TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW()),
                ('gr-ev-a-noacct-1', 'sch-ev-alpha', 'gp-ev-a-noacct', 'sp-ev-a-1', 'GUARDIAN', FALSE, 'ADMIN_APPROVED', 'usr-ev-a-admin', NOW(), 'ACTIVE', TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW()),
                ('gr-ev-a-admin-1',  'sch-ev-alpha', 'gp-ev-a-admin',  'sp-ev-a-1', 'GUARDIAN', FALSE, 'ADMIN_APPROVED', 'usr-ev-a-admin', NOW(), 'ACTIVE', TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW()),
                ('gr-ev-a-chg-1',    'sch-ev-alpha', 'gp-ev-a-chg',    'sp-ev-a-2', 'GUARDIAN', FALSE, 'ADMIN_APPROVED', 'usr-ev-a-admin', NOW(), 'ACTIVE', TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW()),
                ('gr-ev-a-pref-1',   'sch-ev-alpha', 'gp-ev-a-pref',   'sp-ev-a-2', 'GUARDIAN', FALSE, 'ADMIN_APPROVED', 'usr-ev-a-admin', NOW(), 'ACTIVE', TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW()),
                ('gr-ev-b-shared-1', 'sch-ev-beta',  'gp-ev-b-shared', 'sp-ev-b-1', 'GUARDIAN', TRUE,  'ADMIN_APPROVED', 'usr-ev-b-adm',   NOW(), 'ACTIVE', TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW());

            INSERT INTO guardian_permissions (
                id, school_id, guardian_relationship_id, permission_code, granted_at, revoked_at, created_at, updated_at
            ) VALUES
                ('gpm-ev-1',  'sch-ev-alpha', 'gr-ev-a-acct-1',   'RECEIVE_NOTIFICATIONS', NOW(), NULL, NOW(), NOW()),
                ('gpm-ev-2',  'sch-ev-alpha', 'gr-ev-a-acct-1',   'VIEW_ATTENDANCE',       NOW(), NULL, NOW(), NOW()),
                ('gpm-ev-3',  'sch-ev-alpha', 'gr-ev-a-acct-2',   'RECEIVE_NOTIFICATIONS', NOW(), NULL, NOW(), NOW()),
                ('gpm-ev-4',  'sch-ev-alpha', 'gr-ev-a-acct-2',   'VIEW_ATTENDANCE',       NOW(), NULL, NOW(), NOW()),
                ('gpm-ev-5',  'sch-ev-alpha', 'gr-ev-a-noacct-1', 'RECEIVE_NOTIFICATIONS', NOW(), NULL, NOW(), NOW()),
                ('gpm-ev-6',  'sch-ev-alpha', 'gr-ev-a-noacct-1', 'VIEW_ATTENDANCE',       NOW(), NULL, NOW(), NOW()),
                ('gpm-ev-7',  'sch-ev-alpha', 'gr-ev-a-admin-1',  'RECEIVE_NOTIFICATIONS', NOW(), NULL, NOW(), NOW()),
                ('gpm-ev-8',  'sch-ev-alpha', 'gr-ev-a-admin-1',  'VIEW_ATTENDANCE',       NOW(), NULL, NOW(), NOW()),
                ('gpm-ev-9',  'sch-ev-alpha', 'gr-ev-a-chg-1',    'RECEIVE_NOTIFICATIONS', NOW(), NULL, NOW(), NOW()),
                ('gpm-ev-10', 'sch-ev-alpha', 'gr-ev-a-chg-1',    'VIEW_ATTENDANCE',       NOW(), NULL, NOW(), NOW()),
                ('gpm-ev-11', 'sch-ev-alpha', 'gr-ev-a-pref-1',   'RECEIVE_NOTIFICATIONS', NOW(), NULL, NOW(), NOW()),
                ('gpm-ev-12', 'sch-ev-alpha', 'gr-ev-a-pref-1',   'VIEW_ATTENDANCE',       NOW(), NULL, NOW(), NOW()),
                ('gpm-ev-13', 'sch-ev-beta',  'gr-ev-b-shared-1', 'RECEIVE_NOTIFICATIONS', NOW(), NULL, NOW(), NOW()),
                ('gpm-ev-14', 'sch-ev-beta',  'gr-ev-b-shared-1', 'VIEW_ATTENDANCE',       NOW(), NULL, NOW(), NOW());
            """
        )
    finally:
        await conn.close()

    run_engine = create_async_engine(run_sa_url, poolclass=NullPool)
    run_sm = async_sessionmaker(bind=run_engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)

    try:
        yield {
            "mig_pg_url": mig_pg_url,
            "run_pg_url": run_pg_url,
            "run_sm": run_sm,
            "alpha_uuid": uuid.uuid5(uuid.NAMESPACE_DNS, "sch-ev-alpha"),
            "beta_uuid": uuid.uuid5(uuid.NAMESPACE_DNS, "sch-ev-beta"),
        }
    finally:
        await run_engine.dispose()
        drop_conn = await asyncpg.connect(admin_url)
        try:
            await drop_conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = $1 AND pid <> pg_backend_pid()",
                db_name,
            )
            await drop_conn.execute(f'DROP DATABASE IF EXISTS "{db_name}"')
            await drop_conn.execute(f'DROP ROLE IF EXISTS "{run_role}"')
            await drop_conn.execute(f'DROP ROLE IF EXISTS "{mig_role}"')
        finally:
            await drop_conn.close()


@pytest_asyncio.fixture(autouse=True, loop_scope="module")
async def _clear_rate_limits():
    rl_mod._mem_windows.clear()
    for gp_id, email in [
        ("gp-ev-a-acct", "portal.parent@example.com"),
        ("gp-ev-a-noacct", "noacct.parent@example.com"),
        ("gp-ev-a-admin", "admin.unver@example.com"),
        ("gp-ev-a-shared", "shared@example.com"),
        ("gp-ev-a-chg", "old.addr@example.com"),
        ("gp-ev-a-trig", "trig.old@example.com"),
    ]:
        await StudentRateLimitService.reset(
            "EMAIL_VERIFY_GUARDIAN",
            school_id="sch-ev-alpha",
            identity=f"{gp_id}:{email}",
        )
    await StudentRateLimitService.reset("EMAIL_VERIFY_SCHOOL", school_id="sch-ev-alpha")
    await StudentRateLimitService.reset("EMAIL_VERIFY_SCHOOL", school_id="sch-ev-beta")
    for ip_val in ("127.0.0.1", "unknown", "203.0.113.10", "198.51.100.1", "198.51.100.2"):
        await StudentRateLimitService.reset("EMAIL_VERIFY_IP", ip=ip_val)
        await StudentRateLimitService.reset("EMAIL_VERIFY_CONFIRM_IP", ip=ip_val)
    yield
    rl_mod._mem_windows.clear()


@pytest.mark.asyncio(loop_scope="module")
async def test_schema_rls_runtime_role_and_entropy(ev_pg_env):
    # Verify restricted runtime role privileges and FORCE ROW LEVEL SECURITY
    conn = await asyncpg.connect(ev_pg_env["run_pg_url"])
    try:
        role_row = await conn.fetchrow(
            "SELECT rolname, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname = current_user"
        )
        assert role_row is not None
        assert role_row["rolsuper"] is False
        assert role_row["rolbypassrls"] is False
        assert role_row["rolcreatedb"] is False
        assert role_row["rolcreaterole"] is False

        rls_rows = await conn.fetch(
            """
            SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public'
              AND c.relname IN ('guardian_email_verifications', 'email_verification_challenges')
            """
        )
        assert len(rls_rows) == 2
        for r in rls_rows:
            assert r["relrowsecurity"] is True
            assert r["relforcerowsecurity"] is True
    finally:
        await conn.close()

    # Token entropy >= 256 bits
    tokens = [EmailVerificationService.generate_raw_token() for _ in range(5)]
    assert len(set(tokens)) == 5
    for tok in tokens:
        padded = tok + "=" * (-len(tok) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
        assert len(decoded) >= 32
        digest = EmailVerificationService.hash_token(tok)
        assert len(digest) == 64
        assert digest != tok


@pytest.mark.asyncio(loop_scope="module")
async def test_unconfigured_transport_and_digest_only_and_host_ignored(ev_pg_env, monkeypatch):
    monkeypatch.setenv("EMAIL_VERIFICATION_BASE_URL", "https://portal.webkoder.in")
    svc = EmailVerificationService()  # UnconfiguredEmailVerificationTransport

    tokens_a = bind_tenant_context(ev_pg_env["alpha_uuid"], "sch-ev-alpha")
    try:
        async with ev_pg_env["run_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, ev_pg_env["alpha_uuid"], "sch-ev-alpha", bypass_rls=False)
                created = await svc.create_challenge(
                    session,
                    school_id="sch-ev-alpha",
                    guardian_profile_id="gp-ev-a-admin",
                    email="admin.unver@example.com",
                    issued_by_user_id="usr-ev-a-admin",
                    client_ip="203.0.113.10",
                    cooldown_seconds=0,
                )
                assert created.delivery_dispatched is False
                assert created.delivery_status == "DELIVERY_UNAVAILABLE"
                assert created.delivery_provider == "unconfigured"
                assert created.status == EmailVerificationStatus.PENDING.value
                # DTO never exposes raw token
                assert not hasattr(created, "raw_token")
                assert not hasattr(created, "token")

                ch = await session.get(EmailVerificationChallenge, created.challenge_id)
                ver = await session.get(GuardianEmailVerification, created.verification_id)
                assert ch is not None and ver is not None
                assert len(ch.token_digest) == 64
                # PII-safe __repr__
                assert "admin.unver@example.com" not in repr(ver)
                assert "admin.unver@example.com" not in repr(ch)
                assert ch.token_digest not in repr(ch)
                await session.rollback()
    finally:
        reset_tenant_context(tokens_a)

    # Trusted base URL rejects Host header tampering (build_verification_link has no Request dependency)
    link = EmailVerificationService.build_verification_link("sample-token-xyz")
    assert link.startswith("https://portal.webkoder.in/verify-email#token=")


@pytest.mark.asyncio(loop_scope="module")
async def test_http_get_does_not_verify_post_verifies_accountless_and_single_use(ev_pg_env, monkeypatch):
    monkeypatch.setenv("EMAIL_VERIFICATION_BASE_URL", "https://portal.webkoder.in")
    transport = CaptureVerificationTransport()

    async def override_db():
        async with ev_pg_env["run_sm"]() as session:
            async with session.begin():
                yield session

    app.dependency_overrides[get_db_session] = override_db
    from app.db.session import get_public_token_db_session
    app.dependency_overrides[get_public_token_db_session] = override_db
    app.dependency_overrides[get_email_verification_transport] = lambda: transport

    try:
        # 1. Admin issues challenge for accountless guardian (gp-ev-a-noacct) even with spoofed Host header
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://evil.attacker.test") as client:
            # Unauthorized caller cannot issue challenges
            unauth_resp = await client.post(
                "/api/v1/email-verification/challenges",
                json={
                    "school_id": "sch-ev-alpha",
                    "guardian_profile_id": "gp-ev-a-noacct",
                    "email": "noacct.parent@example.com",
                },
            )
            assert unauth_resp.status_code in (401, 403)

            # Parent cannot request verification for another guardian's profile
            parent_jwt = jwt.encode(
                {
                    "sub": "usr-ev-a-par-1",
                    "user_id": "usr-ev-a-par-1",
                    "role": "parent",
                    "school_id": "sch-ev-alpha",
                    "tenant_id": str(ev_pg_env["alpha_uuid"]),
                    "credential_version": 1,
                },
                JWT_SECRET_KEY,
                algorithm=JWT_ALGORITHM,
            )
            parent_forbid = await client.post(
                "/api/v1/email-verification/challenges",
                headers={"Authorization": f"Bearer {parent_jwt}"},
                json={
                    "school_id": "sch-ev-alpha",
                    "guardian_profile_id": "gp-ev-a-noacct",
                    "email": "noacct.parent@example.com",
                },
            )
            assert parent_forbid.status_code == 403

            # Admin issues challenge using signed JWT
            admin_jwt = jwt.encode(
                {
                    "sub": "usr-ev-a-admin",
                    "user_id": "usr-ev-a-admin",
                    "role": "admin",
                    "school_id": "sch-ev-alpha",
                    "tenant_id": str(ev_pg_env["alpha_uuid"]),
                    "credential_version": 1,
                },
                JWT_SECRET_KEY,
                algorithm=JWT_ALGORITHM,
            )
            create_resp = await client.post(
                "/api/v1/email-verification/challenges",
                headers={
                    "Host": "evil.attacker.test",
                    "X-Forwarded-Host": "evil.attacker.test",
                    "Authorization": f"Bearer {admin_jwt}",
                },
                json={
                    "school_id": "sch-ev-alpha",
                    "guardian_profile_id": "gp-ev-a-noacct",
                    "email": "noacct.parent@example.com",
                },
            )
            assert create_resp.status_code == 201, create_resp.text
            payload = create_resp.json()
            assert "token" not in payload
            assert "verification_link" not in payload
            assert payload["status"] == "PENDING"
            assert payload["delivery_dispatched"] is True

            captured_link = transport.sent_calls[-1]["verification_link"]
            assert captured_link.startswith("https://portal.webkoder.in/verify-email#token=")
            assert "evil.attacker.test" not in captured_link
            raw_token = _extract_token(captured_link)

            # 2. Public GET preview does NOT verify or mutate DB and exposes zero PII
            get_resp = await client.get("/api/v1/email-verification/confirm", params={"token": raw_token})
            assert get_resp.status_code == 200
            get_body = get_resp.json()
            assert get_body["valid"] is True
            assert get_body["status"] == "VALID_PENDING"
            no_query_preview = await client.post(
                "/api/v1/email-verification/preview", json={"token": raw_token}
            )
            assert no_query_preview.status_code == 200
            assert no_query_preview.json() == get_body
            assert raw_token not in no_query_preview.text
            serialized_get = get_resp.text.lower()
            for forbidden in ("noacct.parent", "child one", "sp-ev-a-1", "fee", "attendance", "accountless guardian"):
                assert forbidden not in serialized_get

            # Confirm DB is still PENDING
            tokens_a = bind_tenant_context(ev_pg_env["alpha_uuid"], "sch-ev-alpha")
            try:
                async with ev_pg_env["run_sm"]() as s_chk:
                    async with s_chk.begin():
                        await apply_pg_tenant_gucs(s_chk, ev_pg_env["alpha_uuid"], "sch-ev-alpha", bypass_rls=False)
                        ver = await s_chk.get(GuardianEmailVerification, payload["verification_id"])
                        ch = await s_chk.get(EmailVerificationChallenge, payload["challenge_id"])
                        assert ver.status == "PENDING"
                        assert ch.consumed_at is None
            finally:
                reset_tenant_context(tokens_a)

            # 3. Public POST confirmation verifies accountless guardian WITHOUT portal login
            post_resp = await client.post("/api/v1/email-verification/confirm", json={"token": raw_token})
            assert post_resp.status_code == 200
            assert post_resp.json()["verified"] is True
            assert post_resp.json()["status"] == "VERIFIED"

            # 4. Reusing consumed token fails with generic response (identical to unknown token)
            reuse_resp = await client.post("/api/v1/email-verification/confirm", json={"token": raw_token})
            unknown_resp = await client.post("/api/v1/email-verification/confirm", json={"token": "nonexistent-token-xyz"})
            assert reuse_resp.status_code == 400
            assert unknown_resp.status_code == 400
            assert reuse_resp.json()["status"] == "INVALID_OR_EXPIRED"
            assert reuse_resp.json()["message"] == unknown_resp.json()["message"]

            # GET on already-consumed and unknown token also return identical generic state
            get_reuse = await client.get("/api/v1/email-verification/confirm", params={"token": raw_token})
            get_unk = await client.get("/api/v1/email-verification/confirm", params={"token": "nonexistent-token-xyz"})
            assert get_reuse.status_code == 200
            assert get_reuse.json() == get_unk.json()
            assert get_reuse.json()["valid"] is False
            assert get_reuse.json()["status"] == "INVALID_OR_EXPIRED"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio(loop_scope="module")
async def test_concurrent_confirm_expired_resend_cooldown_and_rate_limits(ev_pg_env, monkeypatch):
    monkeypatch.setenv("EMAIL_VERIFICATION_BASE_URL", "https://portal.webkoder.in")
    transport = CaptureVerificationTransport()
    svc = EmailVerificationService(transport=transport)

    # 1. Verify guardian with portal account + multi-child in same school; test resend invalidation + concurrent POST
    tokens_a = bind_tenant_context(ev_pg_env["alpha_uuid"], "sch-ev-alpha")
    try:
        async with ev_pg_env["run_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, ev_pg_env["alpha_uuid"], "sch-ev-alpha", bypass_rls=False)
                c1 = await svc.create_challenge(
                    session,
                    school_id="sch-ev-alpha",
                    guardian_profile_id="gp-ev-a-acct",
                    email="portal.parent@example.com",
                    issued_by_user_id="usr-ev-a-par-1",
                    issued_via="GUARDIAN",
                    client_ip="198.51.100.1",
                )
                tok1 = _extract_token(transport.sent_calls[-1]["verification_link"])

                # Cooldown enforced (60s) immediately after
                with pytest.raises(EmailVerificationError) as exc_cd:
                    await svc.create_challenge(
                        session,
                        school_id="sch-ev-alpha",
                        guardian_profile_id="gp-ev-a-acct",
                        email="portal.parent@example.com",
                        issued_by_user_id="usr-ev-a-par-1",
                        issued_via="GUARDIAN",
                        client_ip="198.51.100.1",
                    )
                assert exc_cd.value.status_code == 429
                assert exc_cd.value.code == "RESEND_COOLDOWN_ACTIVE"

                # Bypass cooldown in test call (cooldown_seconds=0) -> resend invalidates tok1
                c2 = await svc.create_challenge(
                    session,
                    school_id="sch-ev-alpha",
                    guardian_profile_id="gp-ev-a-acct",
                    email="portal.parent@example.com",
                    issued_by_user_id="usr-ev-a-par-1",
                    issued_via="GUARDIAN",
                    client_ip="198.51.100.1",
                    cooldown_seconds=0,
                )
                tok2 = _extract_token(transport.sent_calls[-1]["verification_link"])
                ch1_row = await session.get(EmailVerificationChallenge, c1.challenge_id)
                assert ch1_row.revoked_at is not None
                assert ch1_row.replaced_by_challenge_id == c2.challenge_id

                # Old invalidated token cannot preview or confirm
                prev1 = await svc.preview_challenge(session, raw_token=tok1)
                assert prev1.valid is False
                conf1 = await svc.confirm_challenge(session, raw_token=tok1)
                assert conf1.verified is False
            await session.commit()
    finally:
        reset_tenant_context(tokens_a)

    # Concurrent confirmation on tok2 -> exactly one succeeds
    async def attempt_confirm():
        async with ev_pg_env["run_sm"]() as s:
            async with s.begin():
                res = await svc.confirm_challenge(s, raw_token=tok2)
                return res.verified

    r1, r2 = await asyncio.gather(attempt_confirm(), attempt_confirm())
    assert sorted([r1, r2]) == [False, True]

    # 2. Expired token rejected
    tokens_a = bind_tenant_context(ev_pg_env["alpha_uuid"], "sch-ev-alpha")
    try:
        async with ev_pg_env["run_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, ev_pg_env["alpha_uuid"], "sch-ev-alpha", bypass_rls=False)
                await svc.create_challenge(
                    session,
                    school_id="sch-ev-alpha",
                    guardian_profile_id="gp-ev-a-admin",
                    email="admin.unver@example.com",
                    issued_by_user_id="usr-ev-a-admin",
                    client_ip="198.51.100.2",
                    ttl_hours=-1,
                    cooldown_seconds=0,
                )
                expired_tok = _extract_token(transport.sent_calls[-1]["verification_link"])
                prev_exp = await svc.preview_challenge(session, raw_token=expired_tok)
                conf_exp = await svc.confirm_challenge(session, raw_token=expired_tok)
                assert prev_exp.valid is False
                assert conf_exp.verified is False
                await session.rollback()
    finally:
        reset_tenant_context(tokens_a)

    # 3. Guardian rate limit (5/hr) enforced and fails closed (503) when Redis unavailable in non-dev
    rl_mod._mem_windows.clear()
    tokens_a = bind_tenant_context(ev_pg_env["alpha_uuid"], "sch-ev-alpha")
    try:
        async with ev_pg_env["run_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, ev_pg_env["alpha_uuid"], "sch-ev-alpha", bypass_rls=False)
                for i in range(5):
                    await svc.create_challenge(
                        session,
                        school_id="sch-ev-alpha",
                        guardian_profile_id="gp-ev-a-shared",
                        email="shared@example.com",
                        issued_by_user_id="usr-ev-a-admin",
                        client_ip=f"198.51.100.{20 + i}",
                        cooldown_seconds=0,
                    )
                with pytest.raises(RateLimitExceededError) as rl_exc:
                    await svc.create_challenge(
                        session,
                        school_id="sch-ev-alpha",
                        guardian_profile_id="gp-ev-a-shared",
                        email="shared@example.com",
                        issued_by_user_id="usr-ev-a-admin",
                        client_ip="198.51.100.29",
                        cooldown_seconds=0,
                    )
                assert rl_exc.value.status_code == 429

                # Fail closed when rate limiter unavailable in non-dev
                broken_redis = MagicMock()
                broken_redis.eval = AsyncMock(side_effect=aioredis.ConnectionError("redis unavailable"))
                with (
                    patch.object(app_config, "IS_PRODUCTION", True),
                    patch.object(app_config, "ENVIRONMENT", "production"),
                    patch.object(rl_mod, "get_redis_client", return_value=broken_redis),
                ):
                    with pytest.raises(Exception) as fail_closed_exc:
                        await svc.create_challenge(
                            session,
                            school_id="sch-ev-alpha",
                            guardian_profile_id="gp-ev-a-shared",
                            email="shared@example.com",
                            issued_by_user_id="usr-ev-a-admin",
                            client_ip="198.51.100.30",
                            cooldown_seconds=0,
                        )
                    assert getattr(fail_closed_exc.value, "status_code", None) == 503
                await session.rollback()
    finally:
        reset_tenant_context(tokens_a)


@pytest.mark.asyncio(loop_scope="module")
async def test_email_change_revokes_and_blocks_old_token_even_before_reverify(ev_pg_env, monkeypatch):
    monkeypatch.setenv("EMAIL_VERIFICATION_BASE_URL", "https://portal.webkoder.in")
    transport = CaptureVerificationTransport()
    svc = EmailVerificationService(transport=transport)

    tokens_a = bind_tenant_context(ev_pg_env["alpha_uuid"], "sch-ev-alpha")
    try:
        # 1. Verify old email, create another challenge for old email, then change email via service
        async with ev_pg_env["run_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, ev_pg_env["alpha_uuid"], "sch-ev-alpha", bypass_rls=False)
                old_created = await svc.create_challenge(
                    session,
                    school_id="sch-ev-alpha",
                    guardian_profile_id="gp-ev-a-chg",
                    email="old.addr@example.com",
                    issued_by_user_id="usr-ev-a-admin",
                    client_ip="198.51.100.40",
                    cooldown_seconds=0,
                )
                old_tok = _extract_token(transport.sent_calls[-1]["verification_link"])
                conf = await svc.confirm_challenge(session, raw_token=old_tok)
                assert conf.verified is True

                # Create pending challenge then change guardian email
                await svc.create_challenge(
                    session,
                    school_id="sch-ev-alpha",
                    guardian_profile_id="gp-ev-a-chg",
                    email="old.addr@example.com",
                    issued_by_user_id="usr-ev-a-admin",
                    client_ip="198.51.100.41",
                    cooldown_seconds=0,
                )
                pending_old_tok = _extract_token(transport.sent_calls[-1]["verification_link"])

                gp = await session.get(GuardianProfile, "gp-ev-a-chg")
                gp.relationship_contact_email = "new.addr@example.com"
                new_ver = await svc.handle_guardian_email_change(
                    session,
                    school_id="sch-ev-alpha",
                    guardian_profile_id="gp-ev-a-chg",
                    old_email="old.addr@example.com",
                    new_email="new.addr@example.com",
                )
                assert new_ver is not None
                assert new_ver.status == EmailVerificationStatus.UNVERIFIED.value

                old_ver_row = await session.get(GuardianEmailVerification, old_created.verification_id)
                await session.refresh(old_ver_row)
                assert old_ver_row.status == EmailVerificationStatus.REVOKED.value
                assert old_ver_row.revoked_reason == "EMAIL_CHANGED"

                # Old unconsumed token CANNOT verify the changed email
                old_conf_after = await svc.confirm_challenge(session, raw_token=pending_old_tok)
                assert old_conf_after.verified is False

                # Resolver MUST now suppress gp-ev-a-chg for email until new email is verified
                res_after_change = await NotificationRecipientResolver.resolve_recipients(
                    session=session,
                    school_id="sch-ev-alpha",
                    student_id="sp-ev-a-2",
                    event_type="ATTENDANCE_ABSENT",
                    channel="EMAIL",
                )
                assert "new.addr@example.com" not in [r.authorized_destination for r in res_after_change.eligible_recipients]
                assert any(
                    r.guardian_profile_id == "gp-ev-a-chg" and r.suppression_reason == "EMAIL_NOT_VERIFIED"
                    for r in res_after_change.suppressed_recipients
                )
            await session.commit()

        # 2. Direct SQL UPDATE trigger test on gp-ev-a-trig
        async with ev_pg_env["run_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, ev_pg_env["alpha_uuid"], "sch-ev-alpha", bypass_rls=False)
                trig_created = await svc.create_challenge(
                    session,
                    school_id="sch-ev-alpha",
                    guardian_profile_id="gp-ev-a-trig",
                    email="trig.old@example.com",
                    issued_by_user_id="usr-ev-a-admin",
                    client_ip="198.51.100.42",
                    cooldown_seconds=0,
                )
                trig_tok = _extract_token(transport.sent_calls[-1]["verification_link"])
                assert (await svc.confirm_challenge(session, raw_token=trig_tok)).verified is True

                await session.execute(
                    text(
                        "UPDATE guardian_profiles SET relationship_contact_email = 'trig.new@example.com' "
                        "WHERE id = 'gp-ev-a-trig' AND school_id = 'sch-ev-alpha'"
                    )
                )
                row = (
                    await session.execute(
                        select(GuardianEmailVerification.status, GuardianEmailVerification.revoked_reason).where(
                            GuardianEmailVerification.id == trig_created.verification_id
                        )
                    )
                ).first()
                assert row.status == "REVOKED"
                assert row.revoked_reason == "EMAIL_CHANGED"
    finally:
        reset_tenant_context(tokens_a)


@pytest.mark.asyncio(loop_scope="module")
async def test_cross_school_isolation_sch_main_and_resolver_integration(ev_pg_env):
    # 1. Reject sch-main fallback and missing tenant context
    with pytest.raises(ValueError, match="sch-main"):
        async with ev_pg_env["run_sm"]() as s:
            s.add(
                GuardianEmailVerification(
                    school_id="sch-main",
                    guardian_profile_id="gp-ev-a-acct",
                    normalized_email="portal.parent@example.com",
                )
            )
            await s.flush()

    svc = EmailVerificationService()
    with pytest.raises(EmailVerificationError) as err_main:
        async with ev_pg_env["run_sm"]() as s:
            await svc.create_challenge(
                s,
                school_id="sch-main",
                guardian_profile_id="gp-ev-a-acct",
                email="portal.parent@example.com",
            )
    assert err_main.value.code == "INVALID_TENANT_CONTEXT"

    # 2. Resolver verifies multi-child guardian verified once, blocks ADMIN_APPROVED without verified email,
    # allows verified accountless guardian, and does NOT block non-email channels for unverified email.
    tokens_a = bind_tenant_context(ev_pg_env["alpha_uuid"], "sch-ev-alpha")
    try:
        async with ev_pg_env["run_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, ev_pg_env["alpha_uuid"], "sch-ev-alpha", bypass_rls=False)

                res_1 = await NotificationRecipientResolver.resolve_recipients(
                    session=session,
                    school_id="sch-ev-alpha",
                    student_id="sp-ev-a-1",
                    event_type="ATTENDANCE_ABSENT",
                    channel=NotificationChannel.EMAIL.value,
                )
                eligible_1 = sorted(r.authorized_destination for r in res_1.eligible_recipients)
                assert eligible_1 == ["noacct.parent@example.com", "portal.parent@example.com"]
                assert any(
                    r.guardian_profile_id == "gp-ev-a-admin" and r.suppression_reason == "EMAIL_NOT_VERIFIED"
                    for r in res_1.suppressed_recipients
                )

                # Same guardian verified once applies to second child sp-ev-a-2 in same school
                res_2 = await NotificationRecipientResolver.resolve_recipients(
                    session=session,
                    school_id="sch-ev-alpha",
                    student_id="sp-ev-a-2",
                    event_type="ATTENDANCE_ABSENT",
                    channel=NotificationChannel.EMAIL.value,
                )
                assert [r.authorized_destination for r in res_2.eligible_recipients] == ["portal.parent@example.com"]

                # Non-email channel (IN_APP / PUSH / SMS) must NOT be blocked solely because email is unverified
                res_inapp = await NotificationRecipientResolver.resolve_recipients(
                    session=session,
                    school_id="sch-ev-alpha",
                    student_id="sp-ev-a-1",
                    event_type="ATTENDANCE_ABSENT",
                    channel=NotificationChannel.IN_APP.value,
                )
                assert not any(
                    r.guardian_profile_id == "gp-ev-a-admin" and r.suppression_reason == "EMAIL_NOT_VERIFIED"
                    for r in res_inapp.suppressed_recipients
                )

                # Verify SQL NULL handling for school-wide notification preferences (student_id IS NULL)
                session.add(
                    GuardianEmailVerification(
                        id="gev-ev-a-pref",
                        school_id="sch-ev-alpha",
                        guardian_profile_id="gp-ev-a-pref",
                        normalized_email="nullpref@example.com",
                        status=EmailVerificationStatus.VERIFIED.value,
                        verified_at=datetime.now(timezone.utc),
                    )
                )
                session.add(
                    NotificationPreference(
                        id="npref-ev-null-student",
                        school_id="sch-ev-alpha",
                        guardian_profile_id="gp-ev-a-pref",
                        student_id=None,
                        event_type="ATTENDANCE_ABSENT",
                        channel=NotificationChannel.EMAIL.value,
                        is_enabled=False,
                    )
                )
                await session.flush()

                res_pref = await NotificationRecipientResolver.resolve_recipients(
                    session=session,
                    school_id="sch-ev-alpha",
                    student_id="sp-ev-a-2",
                    event_type="ATTENDANCE_ABSENT",
                    channel=NotificationChannel.EMAIL.value,
                )
                assert "nullpref@example.com" not in [r.authorized_destination for r in res_pref.eligible_recipients]
                assert any(
                    r.guardian_profile_id == "gp-ev-a-pref"
                    and r.suppression_reason == "RECIPIENT_PREFERENCE_DISABLED"
                    for r in res_pref.suppressed_recipients
                )
                await session.rollback()
    finally:
        reset_tenant_context(tokens_a)

    # 3. Same email verified in sch-ev-alpha must NOT make sch-ev-beta eligible (no cross-school identity sharing)
    tokens_b = bind_tenant_context(ev_pg_env["beta_uuid"], "sch-ev-beta")
    try:
        async with ev_pg_env["run_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, ev_pg_env["beta_uuid"], "sch-ev-beta", bypass_rls=False)
                # Alpha's verifications are invisible under Beta's RLS
                alpha_rows = (
                    await session.execute(
                        select(GuardianEmailVerification).where(
                            GuardianEmailVerification.school_id == "sch-ev-alpha"
                        )
                    )
                ).scalars().all()
                assert alpha_rows == []

                res_beta = await NotificationRecipientResolver.resolve_recipients(
                    session=session,
                    school_id="sch-ev-beta",
                    student_id="sp-ev-b-1",
                    event_type="ATTENDANCE_ABSENT",
                    channel=NotificationChannel.EMAIL.value,
                )
                assert res_beta.eligible_recipients == []
                assert any(
                    r.guardian_profile_id == "gp-ev-b-shared" and r.suppression_reason == "EMAIL_NOT_VERIFIED"
                    for r in res_beta.suppressed_recipients
                )
    finally:
        reset_tenant_context(tokens_b)
