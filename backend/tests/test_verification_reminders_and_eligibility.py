from __future__ import annotations

import asyncio
import importlib
import os
from pathlib import Path
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

import asyncpg
import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.tenant_context import (
    bind_tenant_context,
    current_tenant_school_id_ctx,
    current_tenant_ctx,
    register_tenant_listeners,
    reset_tenant_context,
)
from app.db.base import Base
from app.db.session import apply_pg_tenant_gucs, get_db_session
from app.models.email_verification import (
    BulkJobItemStatus,
    BulkJobStatus,
    DeliveryOutcomeState,
    EmailSuppression,
    EmailSuppressionType,
    EmailVerificationBulkJob,
    EmailVerificationBulkJobItem,
    EmailVerificationChallenge,
    EmailVerificationInvitation,
    InvitationStatus,
    EmailVerificationReminder,
    ReminderStatus,
    SchoolEmailVerificationQuota,
)
from app.models.notifications import (
    Notification,
    NotificationChannel,
    NotificationDelivery,
    NotificationLifecycleStatus,
    NotificationOutbox,
    NotificationPreference,
    RecipientType,
    SchoolNotificationSetting,
    SchoolSenderIdentity,
    SenderVerificationStatus,
)
from app.models.tenant import TenantStatus
from app.schemas.student_enrollment import DirectAdmissionRequest, GuardianInput
from app.services.bulk_email_verification_service import (
    BulkEmailVerificationService,
    DeliveryOutcomeReconciler,
    EmailVerificationDispatcher,
    SchoolEmailVerificationConfig,
)
from app.services.email_verification_quota_service import SchoolQuotaService
from app.services.email_verification_service import (
    EmailVerificationDispatchResult,
    EmailVerificationError,
    EmailVerificationService,
)
from app.services.notification_eligibility_engine import NotificationEligibilityEngine
from app.services.student_admission import StudentAdmissionService
from app.services.verification_reminder_service import VerificationReminderService

mig_013 = importlib.import_module("app.db.migrations.013_notification_database_foundation")
mig_014 = importlib.import_module("app.db.migrations.014_email_verification_foundation")
mig_015 = importlib.import_module("app.db.migrations.015_bulk_email_verification_and_invitations")
mig_016 = importlib.import_module("app.db.migrations.016_verification_reminders_quotas_and_snapshots")

register_tenant_listeners()


def _base_admin_pg_url() -> str:
    raw = (
        os.getenv("TEST_POSTGRES_ADMIN_URL")
        or os.getenv("DATABASE_URL")
        or "postgresql://postgres@localhost:5432/postgres"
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


class MockSesTransport:
    def __init__(self, mode: str = "sent") -> None:
        self.mode = mode
        self.calls: List[Dict[str, Any]] = []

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
        self.calls.append(
            {
                "school_id": school_id,
                "recipient_email": recipient_email,
                "verification_link": verification_link,
                "challenge_id": challenge_id,
            }
        )
        if self.mode == "unknown":
            return EmailVerificationDispatchResult(
                dispatched=False,
                status="UNKNOWN_OUTCOME",
                provider="mock-ses",
                error_code="SES_RESPONSE_TIMEOUT",
            )
        return EmailVerificationDispatchResult(
            dispatched=True,
            status="ACCEPTED_BY_PROVIDER",
            provider="mock-ses",
            message_id=f"ses-{challenge_id}",
        )


def _extract_token(link: str) -> str:
    return parse_qs(urlparse(link).fragment)["token"][0]


RLS_TABLES = [
    "users",
    "academic_years",
    "classes",
    "sections",
    "student_profiles",
    "guardian_profiles",
    "guardian_relationships",
    "guardian_permissions",
    "student_guardians",
]


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def rem_pg_env():
    admin_url = _base_admin_pg_url()
    suffix = uuid.uuid4().hex[:10]
    db_name = f"sms_test_02d3_{suffix}"
    mig_role = f"sms_02d3_mig_{suffix}"
    mig_pass = f"MigPass02d3_{suffix}!"
    run_role = f"sms_02d3_app_{suffix}"
    run_pass = f"AppPass02d3_{suffix}!"

    admin_conn = await asyncpg.connect(admin_url)
    try:
        await admin_conn.execute(
            f"""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{mig_role}') THEN
                    CREATE ROLE "{mig_role}" LOGIN PASSWORD '{mig_pass}' NOSUPERUSER NOCREATEDB NOCREATEROLE;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{run_role}') THEN
                    CREATE ROLE "{run_role}" LOGIN PASSWORD '{run_pass}' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT;
                END IF;
            END
            $$;
            """
        )
        await admin_conn.execute(f'CREATE DATABASE "{db_name}" OWNER "{mig_role}";')
        await admin_conn.execute(f"""COMMENT ON DATABASE "{db_name}" IS 'sms:notification-outbox:synthetic-only'""")
    finally:
        await admin_conn.close()

    mig_pg_url = _build_db_url(admin_url, db_name, mig_role, mig_pass)
    mig_async_url = mig_pg_url.replace("postgresql://", "postgresql+asyncpg://", 1)
    run_pg_url = _build_db_url(admin_url, db_name, run_role, run_pass)
    run_async_url = run_pg_url.replace("postgresql://", "postgresql+asyncpg://", 1)

    db_admin_conn = await asyncpg.connect(_build_db_url(admin_url, db_name))
    try:
        await db_admin_conn.execute(f'ALTER SCHEMA public OWNER TO "{mig_role}";')
    finally:
        await db_admin_conn.close()

    mig_engine = create_async_engine(mig_async_url, echo=False)
    try:
        async with mig_engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    DO $$
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'fee_frequency_type') THEN
                            CREATE TYPE fee_frequency_type AS ENUM (
                                'MONTHLY', 'QUARTERLY', 'HALF_YEARLY', 'YEARLY', 'ONE_TIME', 'CUSTOM'
                            );
                        END IF;
                    END
                    $$;
                    """
                )
            )
            await conn.run_sync(Base.metadata.create_all)
            await conn.execute(
                text(
                    "ALTER TABLE student_fee_ledgers ALTER COLUMN balance_amount SET DEFAULT 0.00;"
                )
            )
            await conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS idempotency_records (
                        id VARCHAR(64) PRIMARY KEY,
                        school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                        actor_user_id VARCHAR(64),
                        operation VARCHAR(64) NOT NULL,
                        idempotency_key VARCHAR(128) NOT NULL,
                        request_fingerprint VARCHAR(128),
                        result_reference JSONB,
                        status VARCHAR(24) NOT NULL DEFAULT 'COMPLETED',
                        created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        expires_at TIMESTAMPTZ NOT NULL,
                        CONSTRAINT uq_idempotency_scope UNIQUE (school_id, operation, idempotency_key)
                    );
                    """
                )
            )
    finally:
        await mig_engine.dispose()

    conn = await asyncpg.connect(mig_pg_url)
    try:
        for table in RLS_TABLES:
            await conn.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY;')
            await conn.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY;')
            await conn.execute(f'DROP POLICY IF EXISTS tenant_isolation_policy ON "{table}";')
            await conn.execute(
                f"""
                CREATE POLICY tenant_isolation_policy ON "{table}"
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

    await mig_013.run_migration(database_url=mig_pg_url)
    await mig_014.run_migration(database_url=mig_pg_url)
    await mig_015.run_migration(database_url=mig_pg_url)
    await mig_016.run_migration(database_url=mig_pg_url)
    # Verify 016 idempotency
    await mig_016.run_migration(database_url=mig_pg_url)

    conn = await asyncpg.connect(mig_pg_url)
    try:
        await conn.execute(
            "CREATE TABLE schema_migrations (version VARCHAR(255) PRIMARY KEY, "
            "applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"
        )
        migration_dir = Path(mig_016.__file__).parent
        await conn.executemany(
            "INSERT INTO schema_migrations (version) VALUES ($1)",
            [(path.stem,) for path in sorted(migration_dir.glob("[0-9][0-9][0-9]_*.py"))
             if path.name[:3] <= "016"],
        )
        migration = await asyncio.create_subprocess_exec(
            sys.executable, "-B", "-m", "app.db.run_migrations",
            env={
                **os.environ,
                "DATABASE_URL": run_pg_url,
                "MIGRATION_DATABASE_URL": mig_pg_url.replace("postgresql://", "postgresql+asyncpg://", 1),
            },
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await migration.communicate()
        if migration.returncode != 0:
            pytest.fail(stderr.decode(), pytrace=False)
        assert await conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM schema_migrations WHERE version = "
            "'017_notification_definer_hardening')"
        )
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.bypass_rls', 'true', true);")
            await conn.execute(f'GRANT USAGE ON SCHEMA public TO "{run_role}";')
            await conn.execute(
                f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO "{run_role}";'
            )
            await conn.execute(
                f'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO "{run_role}";'
            )
            for name in (
                "get_email_verification_challenge_by_digest",
                "consume_email_verification_challenge_by_digest",
            ):
                await conn.execute(f'GRANT EXECUTE ON FUNCTION public.{name}(text) TO "{run_role}"')
    finally:
        await conn.close()

    run_engine = create_async_engine(run_async_url, echo=False, pool_size=20, max_overflow=20)
    run_session_factory = async_sessionmaker(
        bind=run_engine, class_=AsyncSession, expire_on_commit=False
    )

    try:
        yield {
            "mig_pg_url": mig_pg_url,
            "run_pg_url": run_pg_url,
            "run_role": run_role,
            "session_factory": run_session_factory,
        }
    finally:
        await run_engine.dispose()
        cleanup_conn = await asyncpg.connect(admin_url)
        try:
            await cleanup_conn.execute(
                """
                SELECT pg_terminate_backend(pid)
                FROM pg_stat_activity
                WHERE datname = $1 AND pid <> pg_backend_pid();
                """,
                db_name,
            )
            await cleanup_conn.execute(f'DROP DATABASE IF EXISTS "{db_name}";')
            await cleanup_conn.execute(f'DROP ROLE IF EXISTS "{run_role}";')
            await cleanup_conn.execute(f'DROP ROLE IF EXISTS "{mig_role}";')
        finally:
            await cleanup_conn.close()


async def _seed_school_bundle(
    mig_pg_url: str,
    *,
    school_code: str,
    school_name: str,
    tenant_status: str = TenantStatus.ACTIVE.value,
    school_active: bool = True,
) -> Dict[str, Any]:
    tenant_uuid = uuid.uuid4()
    school_uuid = uuid.uuid4()
    ay_id = f"ay-{school_code[:20]}"
    cls_id = f"cls-{school_code[:20]}"
    sec_id = f"sec-{school_code[:20]}"
    admin_user_id = f"usr-adm-{school_code[:20]}"

    conn = await asyncpg.connect(mig_pg_url)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.bypass_rls', 'true', true);")
            await conn.execute(
                """
                INSERT INTO schools (id, name, code, state, district, is_active, created_at, updated_at)
                VALUES ($1, $2, $3, 'KA', 'BLR', $4, NOW(), NOW())
                """,
                school_code,
                school_name,
                school_code,
                school_active,
            )
            await conn.execute(
                """
                INSERT INTO tenants (
                    id, school_code, slug, name, school_id, status,
                    grace_period_days, admission_seq_prefix, receipt_seq_prefix,
                    current_student_count, current_staff_count, created_at, updated_at
                )
                VALUES (
                    $1, $2, $2, $3, $2, $4, 7, 'ADM', 'RCP', 0, 0, NOW(), NOW()
                )
                """,
                tenant_uuid,
                school_code,
                school_name,
                tenant_status,
            )
            await conn.execute(
                """
                INSERT INTO class_types (id, name, code, category, created_at, updated_at)
                VALUES ('ct-primary', 'Primary', 'PRI', 'SCHOOL', NOW(), NOW())
                ON CONFLICT (id) DO NOTHING
                """
            )
            await conn.execute(
                """
                INSERT INTO school_notification_settings (
                    id, school_id, email_enabled, sms_enabled, in_app_enabled,
                    attendance_alerts_enabled, fee_reminders_enabled, payment_confirmations_enabled,
                    timezone, max_retries, metadata_json, created_at, updated_at
                )
                VALUES (
                    $1, $2, TRUE, FALSE, TRUE, TRUE, TRUE, TRUE, 'Asia/Kolkata', 3,
                    '{"email_verification": {"auto_invite_on_admission": true, "bulk_verification_enabled": true, "bulk_batch_size": 200, "bulk_daily_invitation_quota": 5000, "auto_external_dispatch_enabled": false}}'::jsonb,
                    NOW(), NOW()
                )
                """,
                f"sns-{school_code}",
                school_code,
            )
            await conn.execute(
                """
                INSERT INTO users (
                    id, school_id, user_type, name, email, password_hash,
                    is_active, must_change_password, account_status, credential_version, created_at, updated_at
                )
                VALUES ($1, $2, 'admin', 'School Admin', $3, 'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW())
                """,
                admin_user_id,
                school_code,
                f"admin-{school_code}@example.edu",
            )
            await conn.execute(
                """
                INSERT INTO academic_years (id, school_id, code, name, start_date, end_date, status, version, created_at, updated_at)
                VALUES ($1, $2, '2026-27', '2026-2027', DATE '2026-04-01', DATE '2027-03-31', 'ACTIVE', 1, NOW(), NOW())
                """,
                ay_id,
                school_code,
            )
            await conn.execute(
                """
                INSERT INTO classes (id, school_id, class_type_id, name, order_index, has_streams, status, is_active, academic_year_id, version, created_at, updated_at)
                VALUES ($1, $2, 'ct-primary', 'Class 1', 1, FALSE, 'ACTIVE', TRUE, $3, 1, NOW(), NOW())
                """,
                cls_id,
                school_code,
                ay_id,
            )
            await conn.execute(
                """
                INSERT INTO sections (id, school_id, class_id, name, code, capacity, status, is_active, academic_year_id, version, created_at, updated_at)
                VALUES ($1, $2, $3, 'A', 'C1-A', 1200, 'ACTIVE', TRUE, $4, 1, NOW(), NOW())
                """,
                sec_id,
                school_code,
                cls_id,
                ay_id,
            )
            await conn.execute(
                """
                INSERT INTO admission_number_formats (
                    id, school_id, prefix_template, include_academic_year,
                    sequence_width, reset_policy, effective_from, is_active, created_at, updated_at
                )
                VALUES ($1, $2, 'ADM/{YEAR}/', TRUE, 4, 'PER_ACADEMIC_YEAR', DATE '2026-04-01', TRUE, NOW(), NOW())
                """,
                f"anf-{school_code}",
                school_code,
            )
    finally:
        await conn.close()

    return {
        "tenant_uuid": tenant_uuid,
        "school_uuid": school_uuid,
        "school_code": school_code,
        "ay_id": ay_id,
        "cls_id": cls_id,
        "sec_id": sec_id,
        "admin_user_id": admin_user_id,
    }


async def _bind_gucs(session: AsyncSession) -> None:
    await apply_pg_tenant_gucs(
        session,
        current_tenant_ctx.get(),
        current_tenant_school_id_ctx.get(),
        bypass_rls=False,
    )


async def _add_student_and_guardian(
    mig_pg_url: str,
    bundle: Dict[str, Any],
    *,
    adm_no: str,
    guardian_email: Optional[str],
    email_verified: bool = False,
    with_user_account: bool = False,
    phone_number: Optional[str] = "+919999900001",
    student_status: str = "ACTIVE",
    relationship_active: bool = True,
    can_receive_notifications: bool = True,
    receive_attendance_alerts: bool = True,
) -> Dict[str, Any]:
    school_code = bundle["school_code"]
    student_id = str(uuid.uuid4())
    stu_user_id = str(uuid.uuid4())
    gp_id = str(uuid.uuid4())
    rel_id = str(uuid.uuid4())
    enr_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4()) if with_user_account else None

    conn = await asyncpg.connect(mig_pg_url)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.bypass_rls', 'true', true);")
            await conn.execute(
                """
                INSERT INTO users (
                    id, school_id, user_type, name, email, password_hash,
                    is_active, must_change_password, account_status, credential_version, created_at, updated_at
                )
                VALUES ($1, $2, 'student', $3, $4, 'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW())
                """,
                stu_user_id,
                school_code,
                f"Student {adm_no}",
                f"stu-{adm_no.lower()}-{stu_user_id[:6]}@school.internal",
            )
            if user_id:
                await conn.execute(
                    """
                    INSERT INTO users (
                        id, school_id, user_type, name, email, password_hash,
                        is_active, must_change_password, account_status, credential_version, created_at, updated_at
                    )
                    VALUES ($1, $2, 'parent', $3, $4, 'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW())
                    """,
                    user_id,
                    school_code,
                    f"Parent {adm_no}",
                    guardian_email or f"user-{uuid.uuid4().hex[:8]}@example.edu",
                )
            await conn.execute(
                """
                INSERT INTO student_profiles (
                    id, school_id, user_id, admission_number, full_name, lifecycle_status,
                    is_graduated, row_version, created_at, updated_at
                )
                VALUES ($1, $2, $3, $4, $5, $6, FALSE, 1, NOW(), NOW())
                """,
                student_id,
                school_code,
                stu_user_id,
                adm_no,
                f"Student {adm_no}",
                student_status,
            )
            await conn.execute(
                """
                INSERT INTO student_enrollments (
                    id, school_id, student_id, academic_year_id, class_id, section_id,
                    status, enrollment_status, row_version, created_at, updated_at
                )
                VALUES ($1, $2, $3, $4, $5, $6, 'ACTIVE', 'ACTIVE', 1, NOW(), NOW())
                """,
                enr_id,
                school_code,
                student_id,
                bundle["ay_id"],
                bundle["cls_id"],
                bundle["sec_id"],
            )
            await conn.execute(
                """
                INSERT INTO guardian_profiles (
                    id, school_id, user_id, display_name, relationship_contact_email,
                    created_at, updated_at
                )
                VALUES ($1, $2, $3, $4, $5, NOW(), NOW())
                """,
                gp_id,
                school_code,
                user_id,
                f"Guardian {adm_no}",
                guardian_email,
            )
            if email_verified and guardian_email:
                await conn.execute(
                    """
                    INSERT INTO guardian_email_verifications (
                        id, school_id, guardian_profile_id, user_id, normalized_email, status, verified_at, created_at, updated_at
                    )
                    VALUES ($1, $2, $3, $4, $5, 'VERIFIED', NOW(), NOW(), NOW())
                    """,
                    f"gev-{uuid.uuid4().hex[:12]}",
                    school_code,
                    gp_id,
                    user_id,
                    guardian_email.strip().lower(),
                )
            await conn.execute(
                """
                INSERT INTO guardian_relationships (
                    id, school_id, guardian_profile_id, student_id, relationship_type, is_primary_contact,
                    verification_status, status, is_primary_guardian, has_pickup_permission,
                    is_financial_payer, access_status, created_at, updated_at
                )
                VALUES ($1, $2, $3, $4, 'MOTHER', TRUE, $5, $6, TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW())
                """,
                rel_id,
                school_code,
                gp_id,
                student_id,
                "OTP_VERIFIED" if relationship_active else "REVOKED",
                "ACTIVE" if relationship_active else "INACTIVE",
            )
            if can_receive_notifications:
                await conn.execute(
                    """
                    INSERT INTO guardian_permissions (
                        id, school_id, guardian_relationship_id, permission_code, granted_at, created_at, updated_at
                    )
                    VALUES
                        ($1, $2, $3, 'RECEIVE_NOTIFICATIONS', NOW(), NOW(), NOW()),
                        ($4, $2, $3, 'VIEW_ATTENDANCE', NOW(), NOW(), NOW())
                    """,
                    f"gpperm-{uuid.uuid4().hex[:12]}",
                    school_code,
                    rel_id,
                    f"gpperm-{uuid.uuid4().hex[:12]}",
                )
    finally:
        await conn.close()

    return {
        "student_id": student_id,
        "guardian_profile_id": gp_id,
        "relationship_id": rel_id,
        "user_id": user_id,
    }


@pytest.mark.asyncio(loop_scope="module")
async def test_016_schema_rls_and_controlled_clock_reminders(rem_pg_env):
    mig_pg_url = rem_pg_env["mig_pg_url"]
    session_factory = rem_pg_env["session_factory"]
    async with session_factory() as session:
        privileges = (await session.execute(text("""
            SELECT
                has_function_privilege('public.enforce_notification_same_school_refs()', 'EXECUTE'),
                has_function_privilege('public.get_email_verification_challenge_by_digest(text)', 'EXECUTE')
        """))).one()
        assert tuple(privileges) == (False, True)

    conn = await asyncpg.connect(mig_pg_url)
    try:
        for table in [
            "email_verification_bulk_job_items",
            "school_email_verification_quotas",
            "email_verification_reminders",
            "email_suppressions",
        ]:
            row = await conn.fetchrow(
                """
                SELECT relrowsecurity, relforcerowsecurity
                FROM pg_class WHERE relname = $1
                """,
                table,
            )
            assert row is not None and row["relrowsecurity"] and row["relforcerowsecurity"]
    finally:
        await conn.close()

    bundle = await _seed_school_bundle(
        mig_pg_url, school_code="sch-rem-1", school_name="Reminder School 1"
    )
    rec = await _add_student_and_guardian(
        mig_pg_url, bundle, adm_no="REM-001", guardian_email="rem1@example.org"
    )
    unaccepted = await _add_student_and_guardian(
        mig_pg_url, bundle, adm_no="REM-002", guardian_email="rem2@example.org"
    )

    t0 = datetime(2026, 5, 1, 10, 0, tzinfo=timezone.utc)
    tok = bind_tenant_context(bundle["tenant_uuid"], bundle["school_code"])
    try:
        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                inv1 = EmailVerificationInvitation(
                    id=f"evinv-rem1-{uuid.uuid4().hex[:8]}",
                    school_id=bundle["school_code"],
                    guardian_profile_id=rec["guardian_profile_id"],
                    normalized_email="rem1@example.org",
                    source="BULK_ADMIN",
                    idempotency_key=f"idem-rem1-{uuid.uuid4().hex[:8]}",
                    status=InvitationStatus.SENT.value,
                    delivery_outcome=DeliveryOutcomeState.ACCEPTED_BY_PROVIDER.value,
                    dispatched_at=t0,
                    provider_accepted_at=t0,
                    delivery_correlation_ref="evdel-rem1",
                )
                inv2 = EmailVerificationInvitation(
                    id=f"evinv-rem2-{uuid.uuid4().hex[:8]}",
                    school_id=bundle["school_code"],
                    guardian_profile_id=unaccepted["guardian_profile_id"],
                    normalized_email="rem2@example.org",
                    source="BULK_ADMIN",
                    idempotency_key=f"idem-rem2-{uuid.uuid4().hex[:8]}",
                    status=InvitationStatus.PROCESSING.value,
                    delivery_outcome=DeliveryOutcomeState.UNKNOWN_OUTCOME.value,
                    provider_accepted_at=None,
                    delivery_correlation_ref="evdel-rem2",
                )
                session.add_all([inv1, inv2])

        # +2 days -> 0 reminders
        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                r2 = await VerificationReminderService.schedule_due_reminders(
                    session, school_id=bundle["school_code"], now=t0 + timedelta(days=2)
                )
                assert r2.reminders_created == 0

        # +3 days -> Reminder #1 for accepted invitation only
        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                r3 = await VerificationReminderService.schedule_due_reminders(
                    session, school_id=bundle["school_code"], now=t0 + timedelta(days=3)
                )
                assert r3.reminders_created == 1

                rems = (
                    await session.scalars(
                        select(EmailVerificationReminder).where(
                            EmailVerificationReminder.invitation_id == inv1.id
                        )
                    )
                ).all()
                assert len(rems) == 1
                assert rems[0].reminder_number == 1
                assert rems[0].outbox_id is not None
                outbox = await session.get(NotificationOutbox, rems[0].outbox_id)
                assert outbox is not None
                assert outbox.event_type == "EMAIL_VERIFICATION_REMINDER"

                # Ensure never-accepted invitation received 0 reminders
                rems_unk = (
                    await session.scalars(
                        select(EmailVerificationReminder).where(
                            EmailVerificationReminder.invitation_id == inv2.id
                        )
                    )
                ).all()
                assert len(rems_unk) == 0

        # Replay at +3d1h -> DB-backed idempotency creates 0 duplicates
        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                r3_dup = await VerificationReminderService.schedule_due_reminders(
                    session,
                    school_id=bundle["school_code"],
                    now=t0 + timedelta(days=3, hours=1),
                )
                assert r3_dup.reminders_created == 0

        # +7 days -> Reminder #2 (final)
        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                r7 = await VerificationReminderService.schedule_due_reminders(
                    session, school_id=bundle["school_code"], now=t0 + timedelta(days=7)
                )
                assert r7.reminders_created == 1

        # +14 days -> max 2 enforced
        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                r14 = await VerificationReminderService.schedule_due_reminders(
                    session, school_id=bundle["school_code"], now=t0 + timedelta(days=14)
                )
                assert r14.reminders_created == 0
    finally:
        reset_tenant_context(tok)


@pytest.mark.asyncio(loop_scope="module")
async def test_reminder_cancellations_and_suppression_skip(rem_pg_env):
    mig_pg_url = rem_pg_env["mig_pg_url"]
    session_factory = rem_pg_env["session_factory"]

    bundle = await _seed_school_bundle(
        mig_pg_url, school_code="sch-rem-cancel", school_name="Cancel School"
    )
    g_verify = await _add_student_and_guardian(
        mig_pg_url, bundle, adm_no="CANC-1", guardian_email="canc1@example.org"
    )
    g_revoke = await _add_student_and_guardian(
        mig_pg_url, bundle, adm_no="CANC-2", guardian_email="canc2@example.org"
    )
    g_email = await _add_student_and_guardian(
        mig_pg_url, bundle, adm_no="CANC-3", guardian_email="canc3@example.org"
    )
    g_supp = await _add_student_and_guardian(
        mig_pg_url, bundle, adm_no="CANC-4", guardian_email="bounced@example.org"
    )

    t0 = datetime(2026, 5, 2, 10, 0, tzinfo=timezone.utc)
    transport = MockSesTransport("sent")
    tok = bind_tenant_context(bundle["tenant_uuid"], bundle["school_code"])
    try:
        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                svc = EmailVerificationService(transport=transport)
                inv_ids = {}
                tokens = {}
                for key, rec, email in [
                    ("verify", g_verify, "canc1@example.org"),
                    ("revoke", g_revoke, "canc2@example.org"),
                    ("email", g_email, "canc3@example.org"),
                    ("supp", g_supp, "bounced@example.org"),
                ]:
                    res = await svc.create_challenge(
                        session,
                        school_id=bundle["school_code"],
                        guardian_profile_id=rec["guardian_profile_id"],
                        email=email,
                        issued_via="BULK_IMPORT",
                    )
                    inv_id = f"evinv-canc-{key}-{uuid.uuid4().hex[:6]}"
                    inv = EmailVerificationInvitation(
                        id=inv_id,
                        school_id=bundle["school_code"],
                        guardian_profile_id=rec["guardian_profile_id"],
                        normalized_email=email,
                        source="BULK_ADMIN",
                        idempotency_key=f"idem-canc-{key}-{uuid.uuid4().hex[:6]}",
                        status=InvitationStatus.SENT.value,
                        delivery_outcome=DeliveryOutcomeState.ACCEPTED_BY_PROVIDER.value,
                        dispatched_at=t0,
                        provider_accepted_at=t0,
                        last_challenge_id=res.challenge_id,
                        delivery_correlation_ref=f"evdel-{key}",
                    )
                    session.add(inv)
                    inv_ids[key] = inv_id
                    tokens[key] = _extract_token(transport.calls[-1]["verification_link"])

                # Add permanent bounce suppression for bounced@example.org
                session.add(
                    EmailSuppression(
                        school_id=bundle["school_code"],
                        normalized_email="bounced@example.org",
                        suppression_type=EmailSuppressionType.PERMANENT_BOUNCE.value,
                        reason="Simulated 550 bounce",
                        is_active=True,
                        suppressed_at=datetime.now(timezone.utc),
                    )
                )

        # Schedule first reminders at +3d (supp should be skipped!)
        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                sched = await VerificationReminderService.schedule_due_reminders(
                    session, school_id=bundle["school_code"], now=t0 + timedelta(days=3)
                )
                assert sched.reminders_created == 3
                assert sched.reminders_skipped_suppressed >= 1

        # 1) Verify canc1 -> reminder cancelled via confirm_challenge trigger
        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                svc = EmailVerificationService()
                res = await svc.confirm_challenge(session, raw_token=tokens["verify"])
                assert res.verified is True

        # 2) Revoke canc2 relationship & 3) Change canc3 email (DB triggers cancel reminders)
        conn = await asyncpg.connect(mig_pg_url)
        try:
            async with conn.transaction():
                await conn.execute("SELECT set_config('app.bypass_rls', 'true', true);")
                await conn.execute(
                    """
                    UPDATE guardian_relationships
                    SET status = 'INACTIVE', access_status = 'REVOKED'
                    WHERE id = $1
                    """,
                    g_revoke["relationship_id"],
                )
                await conn.execute(
                    """
                    UPDATE guardian_profiles
                    SET relationship_contact_email = 'new-canc3@example.org'
                    WHERE id = $1
                    """,
                    g_email["guardian_profile_id"],
                )
        finally:
            await conn.close()

        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                for key in ("verify", "revoke", "email"):
                    rem = await session.scalar(
                        select(EmailVerificationReminder).where(
                            EmailVerificationReminder.invitation_id == inv_ids[key]
                        )
                    )
                    assert rem is not None
                    assert rem.status == ReminderStatus.CANCELLED.value
    finally:
        reset_tenant_context(tok)


@pytest.mark.asyncio(loop_scope="module")
async def test_notification_eligibility_engine_all_11_dimensions(rem_pg_env):
    mig_pg_url = rem_pg_env["mig_pg_url"]
    session_factory = rem_pg_env["session_factory"]

    bundle = await _seed_school_bundle(
        mig_pg_url, school_code="sch-elig-1", school_name="Eligibility School"
    )
    g_ok = await _add_student_and_guardian(
        mig_pg_url,
        bundle,
        adm_no="ELIG-1",
        guardian_email="verified-parent@example.org",
        email_verified=True,
        with_user_account=True,
    )
    # Guardian with UNVERIFIED email + active user account on same student
    gp_unver = str(uuid.uuid4())
    user_unver = str(uuid.uuid4())
    rel_unver = str(uuid.uuid4())
    perm_unver = str(uuid.uuid4())

    conn = await asyncpg.connect(mig_pg_url)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.bypass_rls', 'true', true);")
            await conn.execute(
                """
                INSERT INTO users (
                    id, school_id, user_type, name, email, password_hash,
                    is_active, must_change_password, account_status, credential_version, created_at, updated_at
                )
                VALUES ($1, $2, 'parent', 'Unverified Parent', 'unverified-parent@example.org', 'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW())
                """,
                user_unver,
                bundle["school_code"],
            )
            await conn.execute(
                """
                INSERT INTO guardian_profiles (
                    id, school_id, user_id, display_name, relationship_contact_email, created_at, updated_at
                )
                VALUES ($1, $2, $3, 'Unverified Parent', 'unverified-parent@example.org', NOW(), NOW())
                """,
                gp_unver,
                bundle["school_code"],
                user_unver,
            )
            await conn.execute(
                """
                INSERT INTO guardian_relationships (
                    id, school_id, guardian_profile_id, student_id, relationship_type, is_primary_contact,
                    verification_status, status, is_primary_guardian, has_pickup_permission,
                    is_financial_payer, access_status, created_at, updated_at
                )
                VALUES ($1, $2, $3, $4, 'FATHER', FALSE, 'OTP_VERIFIED', 'ACTIVE', TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW())
                """,
                rel_unver,
                bundle["school_code"],
                gp_unver,
                g_ok["student_id"],
            )
            await conn.execute(
                """
                INSERT INTO guardian_permissions (
                    id, school_id, guardian_relationship_id, permission_code, granted_at, created_at, updated_at
                )
                VALUES
                    ($1, $2, $3, 'RECEIVE_NOTIFICATIONS', NOW(), NOW(), NOW()),
                    ($4, $2, $3, 'VIEW_ATTENDANCE', NOW(), NOW(), NOW())
                """,
                f"gpperm-{uuid.uuid4().hex[:12]}",
                bundle["school_code"],
                rel_unver,
                f"gpperm-{uuid.uuid4().hex[:12]}",
            )
    finally:
        await conn.close()

    tok = bind_tenant_context(bundle["tenant_uuid"], bundle["school_code"])
    try:
        # 1) Missing verified sender identity -> EMAIL blocked with SENDER_IDENTITY_UNVERIFIED
        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                rep_no_sender = await NotificationEligibilityEngine.evaluate(
                    session,
                    school_id=bundle["school_code"],
                    student_id=g_ok["student_id"],
                    event_type="ATTENDANCE_ABSENCE",
                    channel=NotificationChannel.EMAIL.value,
                )
                assert rep_no_sender.sender_identity_verified is False
                assert "SENDER_IDENTITY_UNVERIFIED" in rep_no_sender.school_block_reasons
                assert len(rep_no_sender.eligible_recipients) == 0

                # Add verified EMAIL sender identity
                sender = SchoolSenderIdentity(
                    id=f"ssi-elig-{uuid.uuid4().hex[:8]}",
                    school_id=bundle["school_code"],
                    channel=NotificationChannel.EMAIL.value,
                    display_name="Eligibility School",
                    from_email="noreply@elig1.example.edu",
                    verification_status=SenderVerificationStatus.VERIFIED.value,
                    verified_at=datetime.now(timezone.utc),
                    is_default=True,
                    is_active=True,
                )
                session.add(sender)

        # 2) Verified EMAIL -> g_ok ELIGIBLE, gp_unver blocked EMAIL_NOT_VERIFIED
        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                rep_email = await NotificationEligibilityEngine.evaluate(
                    session,
                    school_id=bundle["school_code"],
                    student_id=g_ok["student_id"],
                    event_type="ATTENDANCE_ABSENCE",
                    channel=NotificationChannel.EMAIL.value,
                    idempotency_key="att-elig-001",
                )
                assert rep_email.school_operational is True
                assert rep_email.sender_identity_verified is True
                assert len(rep_email.eligible_recipients) == 1
                assert rep_email.eligible_recipients[0].guardian_profile_id == g_ok["guardian_profile_id"]
                assert all(c.passed for c in rep_email.eligible_recipients[0].checks.values())
                assert len(rep_email.ineligible_recipients) == 1
                assert "GUARDIAN_RELATIONSHIP_UNVERIFIED" in rep_email.ineligible_recipients[0].reason_codes or "EMAIL_NOT_VERIFIED" in rep_email.ineligible_recipients[0].reason_codes

                # 3) Unverified email MUST NOT block IN_APP channel!
                rep_in_app = await NotificationEligibilityEngine.evaluate(
                    session,
                    school_id=bundle["school_code"],
                    student_id=g_ok["student_id"],
                    event_type="ATTENDANCE_ABSENCE",
                    channel=NotificationChannel.IN_APP.value,
                )
                assert len(rep_in_app.eligible_recipients) == 2

                # 4) Duplicate delivery prevention with existing Notification + Delivery
                notif = Notification(
                    id=f"ntf-elig-{uuid.uuid4().hex[:8]}",
                    school_id=bundle["school_code"],
                    student_id=g_ok["student_id"],
                    guardian_profile_id=g_ok["guardian_profile_id"],
                    recipient_user_id=g_ok["user_id"],
                    recipient_type=RecipientType.GUARDIAN_PROFILE.value,
                    event_type="ATTENDANCE_ABSENCE",
                    idempotency_key="att-elig-001",
                    body_text="Attendance absence notice",
                    status=NotificationLifecycleStatus.DELIVERED.value,
                )
                session.add(notif)
                await session.flush()
                session.add(
                    NotificationDelivery(
                        id=f"ndel-elig-{uuid.uuid4().hex[:8]}",
                        school_id=bundle["school_code"],
                        notification_id=notif.id,
                        sender_identity_id=sender.id,
                        channel=NotificationChannel.EMAIL.value,
                        attempt_number=1,
                        idempotency_key="ndel-att-elig-001",
                        destination_address="verified-parent@example.org",
                        status=NotificationLifecycleStatus.DELIVERED.value,
                    )
                )

        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                rep_dup = await NotificationEligibilityEngine.evaluate(
                    session,
                    school_id=bundle["school_code"],
                    student_id=g_ok["student_id"],
                    event_type="ATTENDANCE_ABSENCE",
                    channel=NotificationChannel.EMAIL.value,
                    idempotency_key="att-elig-001",
                )
                assert rep_dup.duplicate_delivery_prevented is True
                assert len(rep_dup.eligible_recipients) == 0

                # 5) Bounce suppression blocks even verified email
                session.add(
                    EmailSuppression(
                        school_id=bundle["school_code"],
                        normalized_email="verified-parent@example.org",
                        suppression_type=EmailSuppressionType.COMPLAINT.value,
                        is_active=True,
                        suppressed_at=datetime.now(timezone.utc),
                    )
                )

        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                rep_supp = await NotificationEligibilityEngine.evaluate(
                    session,
                    school_id=bundle["school_code"],
                    student_id=g_ok["student_id"],
                    event_type="ATTENDANCE_ABSENCE",
                    channel=NotificationChannel.EMAIL.value,
                    idempotency_key="att-elig-002",
                )
                g_ok_dec = [
                    d for d in rep_supp.all_decisions if d.guardian_profile_id == g_ok["guardian_profile_id"]
                ][0]
                assert g_ok_dec.eligible is False
                assert "EMAIL_SUPPRESSED_BOUNCE_OR_COMPLAINT" in g_ok_dec.reason_codes

        # 6) Suspended tenant blocks everything
        conn = await asyncpg.connect(mig_pg_url)
        try:
            await conn.execute(
                "UPDATE tenants SET status = 'SUSPENDED' WHERE id = $1",
                bundle["tenant_uuid"],
            )
        finally:
            await conn.close()

        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                rep_susp = await NotificationEligibilityEngine.evaluate(
                    session,
                    school_id=bundle["school_code"],
                    student_id=g_ok["student_id"],
                    event_type="ATTENDANCE_ABSENCE",
                    channel=NotificationChannel.IN_APP.value,
                )
                assert rep_susp.school_operational is False
                assert "SCHOOL_TENANT_NOT_OPERATIONAL" in rep_susp.school_block_reasons
                assert len(rep_susp.eligible_recipients) == 0
    finally:
        reset_tenant_context(tok)


@pytest.mark.asyncio(loop_scope="module")
async def test_keyset_pagination_1000_students_and_interrupted_recovery(rem_pg_env):
    mig_pg_url = rem_pg_env["mig_pg_url"]
    session_factory = rem_pg_env["session_factory"]

    bundle = await _seed_school_bundle(
        mig_pg_url,
        school_code=f"sch-1000-{uuid.uuid4().hex[:6]}",
        school_name="1000 Student School",
    )
    # Seed 1000 students + 1000 guardians using fast COPY
    tenant_uuid = bundle["tenant_uuid"]
    school_code = bundle["school_code"]
    now_utc = datetime.now(timezone.utc)
    stu_user_rows = []
    st_rows = []
    enr_rows = []
    gp_rows = []
    rel_rows = []
    for idx in range(1000):
        st_id = str(uuid.uuid4())
        stu_uid = str(uuid.uuid4())
        gp_id = str(uuid.uuid4())
        stu_user_rows.append(
            (stu_uid, school_code, "student", f"Student {idx}", f"stu-{idx:04d}@k1000.internal", "h", True, False, "ACTIVE", 1, now_utc, now_utc)
        )
        st_rows.append(
            (st_id, school_code, stu_uid, f"K1000-{idx:04d}", f"Student {idx}", "ACTIVE", False, 1, now_utc, now_utc)
        )
        enr_rows.append(
            (str(uuid.uuid4()), school_code, st_id, bundle["ay_id"], bundle["cls_id"], bundle["sec_id"], "ACTIVE", "ACTIVE", 1, now_utc, now_utc)
        )
        gp_rows.append(
            (gp_id, school_code, None, f"Guardian {idx}", f"parent{idx:04d}@k1000.example.org", now_utc, now_utc)
        )
        rel_rows.append(
            (str(uuid.uuid4()), school_code, gp_id, st_id, "MOTHER", True, "OTP_VERIFIED", "ACTIVE", True, True, True, "ACTIVE", now_utc, now_utc)
        )

    conn = await asyncpg.connect(mig_pg_url)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.bypass_rls', 'true', true);")
            await conn.executemany(
                "INSERT INTO users (id, school_id, user_type, name, email, password_hash, is_active, must_change_password, account_status, credential_version, created_at, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)",
                stu_user_rows,
            )
            await conn.executemany(
                "INSERT INTO student_profiles (id, school_id, user_id, admission_number, full_name, lifecycle_status, is_graduated, row_version, created_at, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)",
                st_rows,
            )
            await conn.executemany(
                "INSERT INTO student_enrollments (id, school_id, student_id, academic_year_id, class_id, section_id, status, enrollment_status, row_version, created_at, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)",
                enr_rows,
            )
            await conn.executemany(
                "INSERT INTO guardian_profiles (id, school_id, user_id, display_name, relationship_contact_email, created_at, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7)",
                gp_rows,
            )
            await conn.executemany(
                "INSERT INTO guardian_relationships (id, school_id, guardian_profile_id, student_id, relationship_type, is_primary_contact, verification_status, status, is_primary_guardian, has_pickup_permission, is_financial_payer, access_status, created_at, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)",
                rel_rows,
            )
    finally:
        await conn.close()

    tok = bind_tenant_context(tenant_uuid, school_code)
    try:
        # Raise daily quota to 2000 for this school so all 1000 proceed immediately
        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                session.add(
                    SchoolEmailVerificationQuota(
                        school_id=school_code,
                        quota_date=datetime.now(timezone.utc).date(),
                        daily_limit=2000,
                        reserved_count=0,
                        consumed_count=0,
                    )
                )

        total_invited = 0
        cursor = None
        job_id = None
        batch_num = 0
        while True:
            batch_num += 1
            async with session_factory() as session:
                async with session.begin():
                    await _bind_gucs(session)
                    res = await BulkEmailVerificationService.confirm_and_enqueue(
                        session,
                        school_id=school_code,
                        actor_user_id=bundle["admin_user_id"],
                        idempotency_key=f"k1000-b-{batch_num}",
                        batch_size=200,
                        cursor_guardian_profile_id=cursor,
                        bulk_job_id=job_id,
                    )
                    total_invited += res.invited_count
                    assert res.skipped_count == 0
                    job_id = res.bulk_job_id
                    cursor = res.next_cursor
                    if not res.has_more:
                        break

        assert total_invited == 1000
        assert batch_num == 5

        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                inv_count = await session.scalar(
                    select(func.count()).select_from(EmailVerificationInvitation).where(
                        EmailVerificationInvitation.school_id == school_code
                    )
                )
                assert inv_count == 1000

                # Test interrupted recovery: flip 1 item back to PENDING, mark job RUNNING, recover_interrupted=True
                one_item = await session.scalar(
                    select(EmailVerificationBulkJobItem).where(
                        EmailVerificationBulkJobItem.bulk_job_id == job_id
                    ).limit(1)
                )
                one_item.status = BulkJobItemStatus.PENDING.value
                one_item.invitation_id = None
                job = await session.get(EmailVerificationBulkJob, job_id)
                job.status = BulkJobStatus.PROCESSING.value

        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                rec_res = await BulkEmailVerificationService.process_bulk_job_batch(
                    session,
                    school_id=school_code,
                    bulk_job_id=job_id,
                    batch_size=10,
                    recover_interrupted=True,
                )
                # Live revalidation sees existing PENDING invitation from earlier -> skipped cleanly, no duplicate!
                assert rec_res.skipped_count == 1
                assert rec_res.invited_count == 0
    finally:
        reset_tenant_context(tok)


@pytest.mark.asyncio(loop_scope="module")
async def test_deferred_bulk_job_resumes_once_after_quota_reset(rem_pg_env, monkeypatch):
    from app.services import bulk_email_verification_service as bulk_module

    bundle = await _seed_school_bundle(
        rem_pg_env["mig_pg_url"], school_code="sch-bulk-deferred", school_name="Deferred Bulk"
    )
    school_id = bundle["school_code"]
    await _add_student_and_guardian(
        rem_pg_env["mig_pg_url"], bundle, adm_no="DEF-001", guardian_email="deferred@example.org"
    )
    revoked = await _add_student_and_guardian(
        rem_pg_env["mig_pg_url"], bundle, adm_no="DEF-002", guardian_email="revoked@example.org"
    )
    current_time = datetime(2026, 5, 1, 23, tzinfo=timezone.utc)
    monkeypatch.setattr(bulk_module, "_utcnow", lambda: current_time)

    async def allow_bulk_rate_limit(*args, **kwargs):
        return None

    monkeypatch.setattr(
        bulk_module.StudentRateLimitService, "enforce_and_increment", allow_bulk_rate_limit
    )

    sessions = rem_pg_env["session_factory"]
    token = bind_tenant_context(bundle["tenant_uuid"], school_id)
    try:
        async with sessions() as session, session.begin():
            await _bind_gucs(session)
            session.add(SchoolEmailVerificationQuota(
                school_id=school_id, quota_date=current_time.date(),
                daily_limit=5000, reserved_count=5000, consumed_count=5000,
            ))
            await session.flush()
            result = await BulkEmailVerificationService.confirm_and_enqueue(
                session, school_id=school_id, actor_user_id=bundle["admin_user_id"],
                idempotency_key="bulk-deferred-test",
            )
            assert result.deferred_count == 2
            assert result.status == BulkJobStatus.PROCESSING.value
            assert not result.has_more
            invitation = await session.scalar(select(EmailVerificationInvitation).where(
                EmailVerificationInvitation.bulk_job_id == result.bulk_job_id,
                EmailVerificationInvitation.normalized_email == "deferred@example.org",
            ))
            assert invitation.status == InvitationStatus.DEFERRED.value
            assert invitation.outbox_id is None
            invitation_id = invitation.id

        async def resume():
            async with sessions() as session, session.begin():
                await _bind_gucs(session)
                return await BulkEmailVerificationService.process_bulk_job_batch(
                    session, school_id=school_id, bulk_job_id=result.bulk_job_id,
                    actor_user_id=bundle["admin_user_id"], recover_interrupted=True,
                )

        early = await resume()
        assert early.invited_count == 0
        assert early.deferred_count == 2
        assert early.status == BulkJobStatus.PROCESSING.value

        current_time += timedelta(hours=2)
        async with sessions() as session, session.begin():
            await _bind_gucs(session)
            await session.execute(text(
                "UPDATE guardian_relationships SET access_status = 'REVOKED' "
                "WHERE school_id = :school_id AND guardian_profile_id = :guardian_id"
            ), {"school_id": school_id, "guardian_id": revoked["guardian_profile_id"]})
        attempts = await asyncio.gather(resume(), resume())
        assert sorted(attempt.invited_count for attempt in attempts) == [0, 1]
        assert all(attempt.status == BulkJobStatus.COMPLETED.value for attempt in attempts)
        assert all(attempt.deferred_count == 0 for attempt in attempts)

        async with sessions() as session, session.begin():
            await _bind_gucs(session)
            invitations = (await session.scalars(select(EmailVerificationInvitation).where(
                EmailVerificationInvitation.bulk_job_id == result.bulk_job_id
            ))).all()
            states = {invitation.normalized_email: invitation for invitation in invitations}
            assert len(invitations) == 2
            assert states["deferred@example.org"].id == invitation_id
            assert states["deferred@example.org"].status == InvitationStatus.PENDING.value
            assert states["revoked@example.org"].status == InvitationStatus.CANCELLED.value
            assert states["revoked@example.org"].outbox_id is None
            events = (await session.scalars(select(NotificationOutbox).where(
                NotificationOutbox.aggregate_id == invitation_id
            ))).all()
            assert len(events) == 1
            assert states["deferred@example.org"].outbox_id == events[0].id
    finally:
        reset_tenant_context(token)


@pytest.mark.asyncio(loop_scope="module")
async def test_concurrent_atomic_quota_deferral_and_non_blocking_admission(rem_pg_env):
    mig_pg_url = rem_pg_env["mig_pg_url"]
    session_factory = rem_pg_env["session_factory"]

    bundle = await _seed_school_bundle(
        mig_pg_url, school_code="sch-quota-1", school_name="Quota School"
    )
    conn_q = await asyncpg.connect(mig_pg_url)
    try:
        async with conn_q.transaction():
            await conn_q.execute("SELECT set_config('app.bypass_rls', 'true', true);")
            await conn_q.execute(
                """
                UPDATE school_notification_settings
                SET metadata_json = '{"email_verification": {"auto_invite_on_admission": true, "bulk_verification_enabled": true, "bulk_batch_size": 200, "bulk_daily_invitation_quota": 3, "auto_external_dispatch_enabled": false}}'::jsonb
                WHERE school_id = $1
                """,
                bundle["school_code"],
            )
    finally:
        await conn_q.close()
    tok = bind_tenant_context(bundle["tenant_uuid"], bundle["school_code"])
    try:
        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                session.add(
                    SchoolEmailVerificationQuota(
                        school_id=bundle["school_code"],
                        quota_date=datetime.now(timezone.utc).date(),
                        daily_limit=3,
                        reserved_count=0,
                        consumed_count=0,
                    )
                )

        async def _reserve_two() -> int:
            async with session_factory() as session:
                async with session.begin():
                    await _bind_gucs(session)
                    res = await SchoolQuotaService.reserve_quota(
                        session,
                        school_id=bundle["school_code"],
                        requested_count=2,
                        daily_limit=3,
                    )
                    return res.granted

        g1, g2 = await asyncio.gather(_reserve_two(), _reserve_two())
        assert sorted([g1, g2]) == [1, 2]

        # Quota is now exhausted (3/3). Admit a student -> admission MUST NOT fail!
        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                req_adm = DirectAdmissionRequest(
                    full_name="Admitted Child",
                    date_of_birth=datetime(2016, 6, 1).date(),
                    gender="FEMALE",
                    academic_session_id=bundle["ay_id"],
                    class_id=bundle["cls_id"],
                    section_id=bundle["sec_id"],
                    idempotency_key="q-adm-01",
                    guardians=[
                        GuardianInput(
                            full_name="Quota Exhausted Parent",
                            relationship_type="MOTHER",
                            phone="+919999900111",
                            email="quota-parent@example.org",
                            is_primary_contact=True,
                        )
                    ],
                )
                admitted = await StudentAdmissionService.direct_admit(
                    session=session,
                    school_id=bundle["school_code"],
                    payload=req_adm,
                    actor_user_id=bundle["admin_user_id"],
                    request_id="req-q-adm-01",
                )
                assert admitted.student_id is not None

        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                inv = await session.scalar(
                    select(EmailVerificationInvitation).where(
                        EmailVerificationInvitation.school_id == bundle["school_code"],
                        EmailVerificationInvitation.normalized_email == "quota-parent@example.org",
                    )
                )
                assert inv is not None
                assert inv.status == InvitationStatus.DEFERRED.value
                assert inv.deferred_until is not None
    finally:
        reset_tenant_context(tok)


@pytest.mark.asyncio(loop_scope="module")
async def test_uncertain_delivery_reconciler_bound_sch_main_and_50_school_30k_scale(rem_pg_env):
    mig_pg_url = rem_pg_env["mig_pg_url"]
    session_factory = rem_pg_env["session_factory"]

    # 1) Bound sch-main vs unbound sch-main fallback
    main_bundle = await _seed_school_bundle(
        mig_pg_url, school_code="sch-main", school_name="Main Operational School"
    )
    main_rec = await _add_student_and_guardian(
        mig_pg_url, main_bundle, adm_no="MAIN-1", guardian_email="main@example.org"
    )

    # Unbound sch-main rejected
    async with session_factory() as session:
        async with session.begin():
            svc = EmailVerificationService()
            with pytest.raises(EmailVerificationError):
                await svc.create_challenge(
                    session,
                    school_id="sch-main",
                    guardian_profile_id=main_rec["guardian_profile_id"],
                    email="main@example.org",
                )

    # Bound sch-main succeeds + uncertain delivery + reconciler
    tok = bind_tenant_context(main_bundle["tenant_uuid"], "sch-main")
    try:
        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                inv_main = EmailVerificationInvitation(
                    id=f"evinv-main-{uuid.uuid4().hex[:8]}",
                    school_id="sch-main",
                    guardian_profile_id=main_rec["guardian_profile_id"],
                    normalized_email="main@example.org",
                    source="BULK_ADMIN",
                    idempotency_key=f"idem-main-{uuid.uuid4().hex[:8]}",
                    status=InvitationStatus.PENDING.value,
                    delivery_outcome=DeliveryOutcomeState.PENDING.value,
                )
                session.add(inv_main)
                session.add(
                    SchoolSenderIdentity(
                        id=f"ssi-main-{uuid.uuid4().hex[:8]}",
                        school_id="sch-main",
                        channel=NotificationChannel.EMAIL.value,
                        display_name="Main School",
                        from_email="noreply@main.example.edu",
                        verification_status=SenderVerificationStatus.VERIFIED.value,
                        verified_at=datetime.now(timezone.utc),
                        is_default=True,
                        is_active=True,
                    )
                )
                inv_id = inv_main.id

        # Dispatch with unknown outcome -> UNKNOWN_OUTCOME, no auto-retry, correlation ref preserved
        unk_transport = MockSesTransport("unknown")
        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                d_res = await EmailVerificationDispatcher.dispatch_invitation(
                    session,
                    school_id="sch-main",
                    invitation_id=inv_id,
                    transport=unk_transport,
                    commit_before_send=False,
                )
                assert d_res.delivery_outcome == DeliveryOutcomeState.UNKNOWN_OUTCOME.value
                assert d_res.delivery_correlation_ref is not None
                corr_ref = d_res.delivery_correlation_ref

        # Re-dispatching an UNKNOWN_OUTCOME invitation MUST NEVER auto-retry
        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                b_res = await EmailVerificationDispatcher.dispatch_invitation(
                    session,
                    school_id="sch-main",
                    invitation_id=inv_id,
                    transport=MockSesTransport("sent"),
                    commit_before_send=False,
                )
                assert b_res.dispatched is False
                assert b_res.error_code == "UNKNOWN_OUTCOME_REQUIRES_RECONCILIATION"

                # Reconcile UNKNOWN_OUTCOME -> DELIVERED sets provider_accepted_at
                rec_res = await DeliveryOutcomeReconciler.reconcile_provider_event(
                    session,
                    school_id="sch-main",
                    delivery_correlation_ref=corr_ref,
                    event_type="DELIVERED",
                )
                assert rec_res["matched"] is True
                assert rec_res["delivery_outcome"] == DeliveryOutcomeState.DELIVERED.value
                inv = await session.get(EmailVerificationInvitation, inv_id)
                assert inv.provider_accepted_at is not None
    finally:
        reset_tenant_context(tok)

    # 2) 50-school / 30,000-student scale test
    t_seed_start = time.perf_counter()
    now_utc = datetime.now(timezone.utc)
    tenant_rows = []
    school_rows = []
    ay_rows = []
    cls_rows = []
    sec_rows = []
    sns_rows = []
    stu_user_rows = []
    st_rows = []
    enr_rows = []
    gp_rows = []
    rel_rows = []

    sample_school = None
    sample_student_id = None
    for s_idx in range(50):
        t_uid = uuid.uuid4()
        s_code = f"sch-scale-{s_idx:02d}"
        ay_id = str(uuid.uuid4())
        cls_id = str(uuid.uuid4())
        sec_id = str(uuid.uuid4())
        tenant_rows.append(
            (t_uid, s_code, s_code, f"Scale School {s_idx}", s_code, "ACTIVE", 7, "ADM", "RCP", 0, 0, now_utc, now_utc)
        )
        school_rows.append((s_code, f"Scale School {s_idx}", s_code, "KA", "BLR", True, now_utc, now_utc))
        ay_rows.append((ay_id, s_code, "2026-27", "2026-2027", datetime(2026, 4, 1).date(), datetime(2027, 3, 31).date(), "ACTIVE", 1, now_utc, now_utc))
        cls_rows.append((cls_id, s_code, "ct-primary", "Class 1", 1, False, "ACTIVE", True, ay_id, 1, now_utc, now_utc))
        sec_rows.append((sec_id, s_code, cls_id, "A", "C1-A", 1000, "ACTIVE", True, ay_id, 1, now_utc, now_utc))
        sns_rows.append((f"sns-{s_code}", s_code, True, False, True, True, True, True, "Asia/Kolkata", 3, '{"email_verification": {"auto_invite_on_admission": true, "bulk_verification_enabled": true, "bulk_batch_size": 200, "bulk_daily_invitation_quota": 5000, "auto_external_dispatch_enabled": false}}', now_utc, now_utc))
        for st_idx in range(600):
            st_id = str(uuid.uuid4())
            stu_uid = str(uuid.uuid4())
            gp_id = str(uuid.uuid4())
            if s_idx == 0 and st_idx == 0:
                sample_school = (t_uid, s_code)
                sample_student_id = st_id
            stu_user_rows.append(
                (stu_uid, s_code, "student", f"Scale Student {st_idx}", f"stu-{s_idx:02d}-{st_idx:04d}@scale.internal", "h", True, False, "ACTIVE", 1, now_utc, now_utc)
            )
            st_rows.append(
                (st_id, s_code, stu_uid, f"S{s_idx:02d}-{st_idx:04d}", f"Scale Student {st_idx}", "ACTIVE", False, 1, now_utc, now_utc)
            )
            enr_rows.append(
                (str(uuid.uuid4()), s_code, st_id, ay_id, cls_id, sec_id, "ACTIVE", "ACTIVE", 1, now_utc, now_utc)
            )
            gp_rows.append(
                (gp_id, s_code, None, f"Scale Parent {st_idx}", f"p{s_idx:02d}_{st_idx:04d}@scale.example.org", now_utc, now_utc)
            )
            rel_rows.append(
                (str(uuid.uuid4()), s_code, gp_id, st_id, "MOTHER", True, "OTP_VERIFIED", "ACTIVE", True, True, True, "ACTIVE", now_utc, now_utc)
            )

    conn = await asyncpg.connect(mig_pg_url)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.bypass_rls', 'true', true);")
            await conn.copy_records_to_table(
                "schools",
                records=school_rows,
                columns=["id", "name", "code", "state", "district", "is_active", "created_at", "updated_at"],
            )
            await conn.copy_records_to_table(
                "tenants",
                records=tenant_rows,
                columns=[
                    "id", "school_code", "slug", "name", "school_id", "status",
                    "grace_period_days", "admission_seq_prefix", "receipt_seq_prefix",
                    "current_student_count", "current_staff_count", "created_at", "updated_at",
                ],
            )
            await conn.executemany(
                "INSERT INTO academic_years (id, school_id, code, name, start_date, end_date, status, version, created_at, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)",
                ay_rows,
            )
            await conn.executemany(
                "INSERT INTO classes (id, school_id, class_type_id, name, order_index, has_streams, status, is_active, academic_year_id, version, created_at, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)",
                cls_rows,
            )
            await conn.executemany(
                "INSERT INTO sections (id, school_id, class_id, name, code, capacity, status, is_active, academic_year_id, version, created_at, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)",
                sec_rows,
            )
            await conn.executemany(
                "INSERT INTO school_notification_settings (id, school_id, email_enabled, sms_enabled, in_app_enabled, attendance_alerts_enabled, fee_reminders_enabled, payment_confirmations_enabled, timezone, max_retries, metadata_json, created_at, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11::jsonb,$12,$13)",
                sns_rows,
            )
            await conn.executemany(
                "INSERT INTO users (id, school_id, user_type, name, email, password_hash, is_active, must_change_password, account_status, credential_version, created_at, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)",
                stu_user_rows,
            )
            await conn.executemany(
                "INSERT INTO student_profiles (id, school_id, user_id, admission_number, full_name, lifecycle_status, is_graduated, row_version, created_at, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)",
                st_rows,
            )
            await conn.executemany(
                "INSERT INTO student_enrollments (id, school_id, student_id, academic_year_id, class_id, section_id, status, enrollment_status, row_version, created_at, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)",
                enr_rows,
            )
            await conn.executemany(
                "INSERT INTO guardian_profiles (id, school_id, user_id, display_name, relationship_contact_email, created_at, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7)",
                gp_rows,
            )
            await conn.executemany(
                "INSERT INTO guardian_relationships (id, school_id, guardian_profile_id, student_id, relationship_type, is_primary_contact, verification_status, status, is_primary_guardian, has_pickup_permission, is_financial_payer, access_status, created_at, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)",
                rel_rows,
            )
    finally:
        await conn.close()
    t_seed = time.perf_counter() - t_seed_start

    tok_scale = bind_tenant_context(sample_school[0], sample_school[1])
    try:
        t_dry_start = time.perf_counter()
        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                dry = await BulkEmailVerificationService.dry_run(
                    session, school_id=sample_school[1]
                )
                assert dry.total_guardians == 600
                assert dry.eligible_for_invitation == 600
        t_dry = time.perf_counter() - t_dry_start

        t_bulk_start = time.perf_counter()
        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                session.add(
                    SchoolEmailVerificationQuota(
                        school_id=sample_school[1],
                        quota_date=datetime.now(timezone.utc).date(),
                        daily_limit=1000,
                        reserved_count=0,
                        consumed_count=0,
                    )
                )
        invited_scale = 0
        cursor_scale = None
        job_scale = None
        for idx in range(3):
            async with session_factory() as session:
                async with session.begin():
                    await _bind_gucs(session)
                    b = await BulkEmailVerificationService.confirm_and_enqueue(
                        session,
                        school_id=sample_school[1],
                        actor_user_id=None,
                        idempotency_key=f"scale-b-{idx}",
                        batch_size=200,
                        cursor_guardian_profile_id=cursor_scale,
                        bulk_job_id=job_scale,
                    )
                    invited_scale += b.invited_count
                    cursor_scale = b.next_cursor
                    job_scale = b.bulk_job_id
        assert invited_scale == 600
        t_bulk = time.perf_counter() - t_bulk_start

        t_elig_start = time.perf_counter()
        async with session_factory() as session:
            async with session.begin():
                await _bind_gucs(session)
                rep = await NotificationEligibilityEngine.evaluate(
                    session,
                    school_id=sample_school[1],
                    student_id=sample_student_id,
                    event_type="ATTENDANCE_ABSENCE",
                    channel=NotificationChannel.EMAIL.value,
                )
                assert len(rep.ineligible_recipients) == 1
        t_elig = time.perf_counter() - t_elig_start

        print(
            f"\n[SCALE_BENCHMARK] 50 schools / 30,000 students seeded in {t_seed:.2f}s | "
            f"600-student dry_run={t_dry*1000:.1f}ms | "
            f"600-student keyset bulk enqueue={t_bulk*1000:.1f}ms | "
            f"eligibility evaluate={t_elig*1000:.1f}ms"
        )
    finally:
        reset_tenant_context(tok_scale)
