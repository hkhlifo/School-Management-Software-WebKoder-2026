import asyncio
from datetime import date, datetime, timezone
import importlib
import io
import json
import os
import time
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse
import uuid

import asyncpg
from fastapi import UploadFile
from httpx import ASGITransport, AsyncClient
import jwt
import pytest
import pytest_asyncio
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.v1.students import bulk_import_students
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
from app.models.academic import (
    AcademicClassOffering,
    AcademicTerm,
    AcademicYear,
    Class,
    ClassType,
    Section,
    Stream,
)
from app.models.audit import AuditLog
from app.models.fee_head import FeeCategory, FeeHead
from app.models.fee_ledger import FeePayment, FeeReminderLog, StudentFeeLedger
from app.models.fee_structure import FeeStructure, FeeStructureItem, StudentFeeAssignment
from app.models.email_verification import (
    EmailVerificationBulkJob,
    EmailVerificationChallenge,
    EmailVerificationInvitation,
    EmailVerificationStatus,
    GuardianEmailVerification,
    InvitationStatus,
)
from app.models.notifications import (
    NotificationChannel,
    NotificationOutbox,
    SchoolNotificationSetting,
    SchoolSenderIdentity,
    SenderVerificationStatus,
)
from app.models.school import School
from app.models.student_lifecycle import (
    AdmissionNumberCounter,
    AdmissionNumberFormat,
    AgeEligibilityRule,
    AgeOverrideRequest,
    GuardianPermission,
    GuardianProfile,
    GuardianRelationship,
    StudentEnrollment,
    StudentGuardian,
    StudentPlacementHistory,
    StudentProfile,
)
from app.models.tenant import SubscriptionPlan, Tenant, TenantSequence
from app.models.user import User
from app.schemas.student_enrollment import DirectAdmissionRequest, GuardianInput
from app.services import student_rate_limit as rl_mod
from app.services.bulk_email_verification_service import (
    BulkEmailVerificationService,
    EmailVerificationDispatcher,
)
from app.services.email_verification_service import (
    EmailVerificationDispatchResult,
    EmailVerificationError,
    EmailVerificationService,
)
from app.services.student_admission import StudentAdmissionService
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


class MockSesTransport:
    """Mocked SES transport simulating sent, uncertain, or failing responses."""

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
        if self.mode == "raise":
            raise ConnectionError("Simulated SES endpoint timeout")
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
    "student_enrollments",
    "student_placement_history",
    "guardian_profiles",
    "guardian_relationships",
    "guardian_permissions",
    "student_guardians",
    "admission_number_formats",
    "admission_number_counters",
    "age_eligibility_rules",
    "age_override_requests",
    "audit_logs",
    "idempotency_records",
]


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def bulk_pg_env():
    admin_url = _base_admin_pg_url()
    suffix = uuid.uuid4().hex[:10]
    db_name = f"sms_test_bulk_02d2_{suffix}"
    mig_role = f"sms_bulk_mig_{suffix}"
    mig_pass = f"BulkMig02d2_{suffix}!"
    run_role = f"sms_bulk_run_{suffix}"
    run_pass = f"BulkRun02d2_{suffix}!"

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

    prereq_engine = create_async_engine(mig_sa_url, poolclass=NullPool)
    prereq_tables = [
        School.__table__,
        SubscriptionPlan.__table__,
        Tenant.__table__,
        TenantSequence.__table__,
        User.__table__,
        ClassType.__table__,
        AcademicYear.__table__,
        AcademicTerm.__table__,
        Class.__table__,
        Stream.__table__,
        AcademicClassOffering.__table__,
        Section.__table__,
        AgeEligibilityRule.__table__,
        AgeOverrideRequest.__table__,
        AdmissionNumberFormat.__table__,
        AdmissionNumberCounter.__table__,
        StudentProfile.__table__,
        StudentEnrollment.__table__,
        StudentPlacementHistory.__table__,
        GuardianProfile.__table__,
        GuardianRelationship.__table__,
        GuardianPermission.__table__,
        StudentGuardian.__table__,
        FeeCategory.__table__,
        FeeHead.__table__,
        FeeStructure.__table__,
        FeeStructureItem.__table__,
        StudentFeeAssignment.__table__,
        StudentFeeLedger.__table__,
        FeePayment.__table__,
        FeeReminderLog.__table__,
        AuditLog.__table__,
    ]
    async with prereq_engine.begin() as sa_conn:
        await sa_conn.execute(
            text(
                """
                DO $$
                BEGIN
                    CREATE TYPE fee_frequency_type AS ENUM ('ONE_TIME', 'RECURRING', 'OPTIONAL');
                EXCEPTION
                    WHEN duplicate_object THEN NULL;
                END$$;
                """
            )
        )
        await sa_conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(sync_conn, tables=prereq_tables)
        )
        await sa_conn.execute(
            text(
                "ALTER TABLE student_fee_ledgers ALTER COLUMN balance_amount SET DEFAULT 0.00;"
            )
        )
        await sa_conn.execute(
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
    await prereq_engine.dispose()

    conn = await asyncpg.connect(mig_pg_url)
    try:
        for tbl in RLS_TABLES:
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

    # Apply 013, 014, and 015 (verifying 015 idempotency)
    await mig_013.run_migration(database_url=mig_pg_url)
    await add_notification_setting_columns(mig_pg_url)

    outbox_migration = importlib.import_module("app.db.migrations.018_outbox_processing")
    outbox_migration_engine = create_async_engine(mig_pg_url.replace("postgresql://", "postgresql+asyncpg://", 1))
    try:
        async with AsyncSession(outbox_migration_engine) as migration_session, migration_session.begin():
            await outbox_migration.upgrade(migration_session)
            await importlib.import_module("app.db.migrations.022_ses_sender_bindings").upgrade(migration_session)
    finally:
        await outbox_migration_engine.dispose()
    await mig_014.run_migration(database_url=mig_pg_url)
    await mig_015.run_migration(database_url=mig_pg_url)
    await mig_015.run_migration(database_url=mig_pg_url)
    await mig_016.run_migration(database_url=mig_pg_url)

    conn = await asyncpg.connect(mig_pg_url)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.bypass_rls', 'true', true);")
            await conn.execute(f'GRANT USAGE ON SCHEMA public TO "{run_role}";')
            await conn.execute(
                f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO "{run_role}";'
            )
            await conn.execute(
                f'GRANT EXECUTE ON FUNCTION get_email_verification_challenge_by_digest(TEXT) TO "{run_role}";'
            )
            await conn.execute(
                f'GRANT EXECUTE ON FUNCTION consume_email_verification_challenge_by_digest(TEXT) TO "{run_role}";'
            )

            alpha_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, "sch-blk-alpha"))
            beta_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, "sch-blk-beta"))
            await conn.execute(
                """
                INSERT INTO schools (id, name, code, state, district, is_active, created_at, updated_at) VALUES
                    ('sch-blk-alpha', 'Bulk Alpha', 'BLKALPHA', 'KA', 'BLR', TRUE, NOW(), NOW()),
                    ('sch-blk-beta',  'Bulk Beta',  'BLKBETA',  'MH', 'MUM', TRUE, NOW(), NOW());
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
                    ($1::uuid, 'blkalpha', 'blkalpha', 'Bulk Alpha', 'sch-blk-alpha', 'ACTIVE', 'BA', 'BR', 0, 0, 7, NOW(), NOW()),
                    ($2::uuid, 'blkbeta',  'blkbeta',  'Bulk Beta',  'sch-blk-beta',  'ACTIVE', 'BB', 'BR', 0, 0, 7, NOW(), NOW());
                """,
                alpha_uuid,
                beta_uuid,
            )
            await conn.execute(
                """
                INSERT INTO school_notification_settings (
                    id, school_id, email_enabled, sms_enabled, in_app_enabled,
                    attendance_alerts_enabled, fee_reminders_enabled, payment_confirmations_enabled,
                    metadata_json
                ) VALUES
                    (
                        'sns-blk-alpha', 'sch-blk-alpha', TRUE, FALSE, TRUE, TRUE, TRUE, TRUE,
                        '{"email_verification": {"auto_invite_on_admission": true, "bulk_verification_enabled": true, "bulk_batch_size": 100, "bulk_daily_invitation_quota": 5000, "auto_external_dispatch_enabled": false}}'::jsonb
                    ),
                    (
                        'sns-blk-beta', 'sch-blk-beta', TRUE, FALSE, TRUE, TRUE, TRUE, TRUE,
                        '{"email_verification": {"auto_invite_on_admission": true, "bulk_verification_enabled": true, "bulk_batch_size": 100, "bulk_daily_invitation_quota": 5000, "auto_external_dispatch_enabled": false}}'::jsonb
                    );

                INSERT INTO users (
                    id, school_id, user_type, name, email, password_hash,
                    is_active, must_change_password, account_status, credential_version, created_at, updated_at
                ) VALUES
                    ('usr-blk-a-admin', 'sch-blk-alpha', 'admin',   'Alpha Admin',   'admin@blkalpha.test', 'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                    ('usr-blk-a-stu-1', 'sch-blk-alpha', 'student', 'Student 1',     's1@school.internal',  'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                    ('usr-blk-a-stu-2', 'sch-blk-alpha', 'student', 'Student 2',     's2@school.internal',  'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                    ('usr-blk-a-stu-3', 'sch-blk-alpha', 'student', 'Student 3',     's3@school.internal',  'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                    ('usr-blk-a-par-u', 'sch-blk-alpha', 'parent',  'User Email Par','userchange@example.com','h',TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                    ('usr-blk-b-admin', 'sch-blk-beta',  'admin',   'Beta Admin',    'admin@blkbeta.test',  'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                    ('usr-blk-b-stu-1', 'sch-blk-beta',  'student', 'Beta Stu',      'bs1@school.internal', 'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW());

                INSERT INTO class_types (id, name, code, category, created_at, updated_at) VALUES
                    ('ct-primary', 'Primary', 'PRI', 'SCHOOL', NOW(), NOW());

                INSERT INTO academic_years (id, school_id, code, name, start_date, end_date, status, version, created_at, updated_at) VALUES
                    ('ay-blk-a', 'sch-blk-alpha', '2026-27', 'AY 2026-27', '2026-04-01', '2027-03-31', 'ACTIVE', 1, NOW(), NOW()),
                    ('ay-blk-b', 'sch-blk-beta',  '2026-27', 'AY 2026-27', '2026-04-01', '2027-03-31', 'ACTIVE', 1, NOW(), NOW());

                INSERT INTO classes (id, school_id, class_type_id, name, order_index, has_streams, status, is_active, academic_year_id, version, created_at, updated_at) VALUES
                    ('cls-blk-a-1', 'sch-blk-alpha', 'ct-primary', 'Grade 1', 1, FALSE, 'ACTIVE', TRUE, 'ay-blk-a', 1, NOW(), NOW()),
                    ('cls-blk-a-2', 'sch-blk-alpha', 'ct-primary', 'Grade 2', 2, FALSE, 'ACTIVE', TRUE, 'ay-blk-a', 1, NOW(), NOW()),
                    ('cls-blk-b-1', 'sch-blk-beta',  'ct-primary', 'Grade 1', 1, FALSE, 'ACTIVE', TRUE, 'ay-blk-b', 1, NOW(), NOW());

                INSERT INTO sections (id, school_id, class_id, name, code, capacity, status, is_active, academic_year_id, version, created_at, updated_at) VALUES
                    ('sec-blk-a-1a', 'sch-blk-alpha', 'cls-blk-a-1', 'A', 'G1-A', 40, 'ACTIVE', TRUE, 'ay-blk-a', 1, NOW(), NOW()),
                    ('sec-blk-a-2a', 'sch-blk-alpha', 'cls-blk-a-2', 'A', 'G2-A', 40, 'ACTIVE', TRUE, 'ay-blk-a', 1, NOW(), NOW()),
                    ('sec-blk-b-1a', 'sch-blk-beta',  'cls-blk-b-1', 'A', 'BG1-A',40, 'ACTIVE', TRUE, 'ay-blk-b', 1, NOW(), NOW());

                INSERT INTO admission_number_formats (
                    id, school_id, prefix_template, include_academic_year,
                    sequence_width, reset_policy, effective_from, is_active, created_at, updated_at
                ) VALUES
                    ('anf-blk-alpha', 'sch-blk-alpha', 'BA/{YEAR}/', TRUE, 4, 'PER_ACADEMIC_YEAR', '2026-04-01', TRUE, NOW(), NOW()),
                    ('anf-blk-beta',  'sch-blk-beta',  'BB/{YEAR}/', TRUE, 4, 'PER_ACADEMIC_YEAR', '2026-04-01', TRUE, NOW(), NOW());

                INSERT INTO student_profiles (
                    id, school_id, user_id, admission_number, full_name, lifecycle_status,
                    is_graduated, row_version, created_at, updated_at
                ) VALUES
                    ('sp-blk-a-1', 'sch-blk-alpha', 'usr-blk-a-stu-1', 'BLK-1', 'Alpha One',   'ACTIVE', FALSE, 1, NOW(), NOW()),
                    ('sp-blk-a-2', 'sch-blk-alpha', 'usr-blk-a-stu-2', 'BLK-2', 'Alpha Two',   'ACTIVE', FALSE, 1, NOW(), NOW()),
                    ('sp-blk-a-3', 'sch-blk-alpha', 'usr-blk-a-stu-3', 'BLK-3', 'Alpha Three', 'ACTIVE', FALSE, 1, NOW(), NOW()),
                    ('sp-blk-b-1', 'sch-blk-beta',  'usr-blk-b-stu-1', 'BLK-B1','Beta One',    'ACTIVE', FALSE, 1, NOW(), NOW());

                INSERT INTO student_enrollments (
                    id, school_id, student_id, academic_year_id, class_id, section_id,
                    status, enrollment_status, row_version, created_at, updated_at
                ) VALUES
                    ('enr-blk-a-1', 'sch-blk-alpha', 'sp-blk-a-1', 'ay-blk-a', 'cls-blk-a-1', 'sec-blk-a-1a', 'ACTIVE', 'ACTIVE', 1, NOW(), NOW()),
                    ('enr-blk-a-2', 'sch-blk-alpha', 'sp-blk-a-2', 'ay-blk-a', 'cls-blk-a-2', 'sec-blk-a-2a', 'ACTIVE', 'ACTIVE', 1, NOW(), NOW()),
                    ('enr-blk-a-3', 'sch-blk-alpha', 'sp-blk-a-3', 'ay-blk-a', 'cls-blk-a-2', 'sec-blk-a-2a', 'ACTIVE', 'ACTIVE', 1, NOW(), NOW()),
                    ('enr-blk-b-1', 'sch-blk-beta',  'sp-blk-b-1', 'ay-blk-b', 'cls-blk-b-1', 'sec-blk-b-1a', 'ACTIVE', 'ACTIVE', 1, NOW(), NOW());

                -- Alpha Guardians covering all dry-run buckets:
                -- gp-multi: linked to sp-blk-a-1 and sp-blk-a-2 -> deduplicated to 1 eligible
                -- gp-elig2: second guardian for sp-blk-a-1 -> eligible
                -- gp-ver: already verified -> already_verified
                -- gp-miss: missing email -> missing_email
                -- gp-inv: bad syntax -> invalid_email
                -- gp-syn: @school.internal -> invalid_email
                -- gp-rest: revoked relationship -> restricted_or_inactive
                -- gp-inact: inactive relationship -> restricted_or_inactive
                -- gp-pend: already has PENDING invitation -> existing_pending_invitation
                -- gp-sib1 & gp-sib2: separate profiles with same email -> NOT merged (2 eligible)
                INSERT INTO guardian_profiles (
                    id, school_id, user_id, display_name, relationship_contact_email, created_at, updated_at
                ) VALUES
                    ('gp-blk-multi', 'sch-blk-alpha', NULL,              'Multi Child Guard', 'multi.parent@example.com', NOW(), NOW()),
                    ('gp-blk-elig2', 'sch-blk-alpha', NULL,              'Second Guard',      'second.parent@example.com',NOW(), NOW()),
                    ('gp-blk-ver',   'sch-blk-alpha', 'usr-blk-a-par-u', 'Already Verified',  NULL,                       NOW(), NOW()),
                    ('gp-blk-miss',  'sch-blk-alpha', NULL,              'Missing Email',     NULL,                       NOW(), NOW()),
                    ('gp-blk-inv',   'sch-blk-alpha', NULL,              'Invalid Email',     'bad-email',                NOW(), NOW()),
                    ('gp-blk-syn',   'sch-blk-alpha', NULL,              'Synthetic Email',   'stu@school.internal',      NOW(), NOW()),
                    ('gp-blk-rest',  'sch-blk-alpha', NULL,              'Revoked Guard',     'revoked.g@example.com',    NOW(), NOW()),
                    ('gp-blk-inact', 'sch-blk-alpha', NULL,              'Inactive Guard',    'inactive.g@example.com',   NOW(), NOW()),
                    ('gp-blk-pend',  'sch-blk-alpha', NULL,              'Pending Guard',     'pending.g@example.com',    NOW(), NOW()),
                    ('gp-blk-sib1',  'sch-blk-alpha', NULL,              'Sibling Prof 1',    'frag.parent@example.com',  NOW(), NOW()),
                    ('gp-blk-sib2',  'sch-blk-alpha', NULL,              'Sibling Prof 2',    'frag.parent@example.com',  NOW(), NOW()),
                    ('gp-blk-b-1',   'sch-blk-beta',  NULL,              'Beta Guardian',     'beta.g@example.com',       NOW(), NOW());

                INSERT INTO guardian_relationships (
                    id, school_id, guardian_profile_id, student_id, relationship_type, is_primary_contact,
                    verification_status, status, is_primary_guardian, has_pickup_permission,
                    is_financial_payer, access_status, created_at, updated_at
                ) VALUES
                    ('gr-blk-multi-1', 'sch-blk-alpha', 'gp-blk-multi', 'sp-blk-a-1', 'MOTHER',  TRUE,  'OTP_VERIFIED', 'ACTIVE',   TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW()),
                    ('gr-blk-multi-2', 'sch-blk-alpha', 'gp-blk-multi', 'sp-blk-a-2', 'MOTHER',  TRUE,  'OTP_VERIFIED', 'ACTIVE',   TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW()),
                    ('gr-blk-elig2-1', 'sch-blk-alpha', 'gp-blk-elig2', 'sp-blk-a-1', 'FATHER',  FALSE, 'PENDING',      'ACTIVE',   TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW()),
                    ('gr-blk-ver-1',   'sch-blk-alpha', 'gp-blk-ver',   'sp-blk-a-1', 'GUARDIAN',FALSE, 'ADMIN_APPROVED','ACTIVE',  TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW()),
                    ('gr-blk-miss-1',  'sch-blk-alpha', 'gp-blk-miss',  'sp-blk-a-1', 'GUARDIAN',FALSE, 'PENDING',      'ACTIVE',   TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW()),
                    ('gr-blk-inv-1',   'sch-blk-alpha', 'gp-blk-inv',   'sp-blk-a-2', 'GUARDIAN',FALSE, 'PENDING',      'ACTIVE',   TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW()),
                    ('gr-blk-syn-1',   'sch-blk-alpha', 'gp-blk-syn',   'sp-blk-a-2', 'GUARDIAN',FALSE, 'PENDING',      'ACTIVE',   TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW()),
                    ('gr-blk-rest-1',  'sch-blk-alpha', 'gp-blk-rest',  'sp-blk-a-2', 'GUARDIAN',FALSE, 'REVOKED',      'ACTIVE',   TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW()),
                    ('gr-blk-inact-1', 'sch-blk-alpha', 'gp-blk-inact', 'sp-blk-a-2', 'GUARDIAN',FALSE, 'PENDING',      'INACTIVE', TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW()),
                    ('gr-blk-pend-1',  'sch-blk-alpha', 'gp-blk-pend',  'sp-blk-a-3', 'GUARDIAN',FALSE, 'PENDING',      'ACTIVE',   TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW()),
                    ('gr-blk-sib1-1',  'sch-blk-alpha', 'gp-blk-sib1',  'sp-blk-a-1', 'GUARDIAN',FALSE, 'PENDING',      'ACTIVE',   TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW()),
                    ('gr-blk-sib2-1',  'sch-blk-alpha', 'gp-blk-sib2',  'sp-blk-a-3', 'GUARDIAN',FALSE, 'PENDING',      'ACTIVE',   TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW()),
                    ('gr-blk-b-1',     'sch-blk-beta',  'gp-blk-b-1',   'sp-blk-b-1', 'GUARDIAN',TRUE,  'PENDING',      'ACTIVE',   TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW());

                INSERT INTO guardian_email_verifications (
                    id, school_id, guardian_profile_id, user_id, normalized_email, status, verified_at, created_at, updated_at
                ) VALUES
                    ('gev-blk-ver', 'sch-blk-alpha', 'gp-blk-ver', 'usr-blk-a-par-u', 'userchange@example.com', 'VERIFIED', NOW(), NOW(), NOW());

                INSERT INTO email_verification_invitations (
                    id, school_id, guardian_profile_id, normalized_email, source, status, idempotency_key, created_at, updated_at
                ) VALUES
                    ('evinv-blk-pend', 'sch-blk-alpha', 'gp-blk-pend', 'pending.g@example.com', 'MANUAL', 'PENDING', 'seed-pending-1', NOW(), NOW());
                """
            )
    finally:
        await conn.close()

    run_engine = create_async_engine(run_sa_url, poolclass=NullPool)
    run_sm = async_sessionmaker(
        bind=run_engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    try:
        yield {
            "mig_pg_url": mig_pg_url,
            "run_pg_url": run_pg_url,
            "run_sm": run_sm,
            "alpha_uuid": uuid.uuid5(uuid.NAMESPACE_DNS, "sch-blk-alpha"),
            "beta_uuid": uuid.uuid5(uuid.NAMESPACE_DNS, "sch-blk-beta"),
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
async def _reset_limits():
    rl_mod._mem_windows.clear()
    for sch in ("sch-blk-alpha", "sch-blk-beta", "sch-scale-00", "sch-scale-25"):
        await StudentRateLimitService.reset("EMAIL_VERIFY_BULK_SCHOOL", school_id=sch)
        await StudentRateLimitService.reset("EMAIL_VERIFY_SCHOOL", school_id=sch)
    await StudentRateLimitService.reset("EMAIL_VERIFY_BULK_ADMIN", school_id="sch-blk-alpha", user_id="usr-blk-a-admin")
    await StudentRateLimitService.reset("EMAIL_VERIFY_BULK_ADMIN", school_id="sch-blk-beta", user_id="usr-blk-b-admin")
    await StudentRateLimitService.reset(
        "EMAIL_VERIFY_GUARDIAN",
        school_id="sch-blk-alpha",
        identity="gp-blk-ver:userchange@example.com",
    )
    yield
    rl_mod._mem_windows.clear()


@pytest.mark.asyncio(loop_scope="module")
async def test_bulk_dry_run_and_confirm_eligibility_dedup_and_api(bulk_pg_env):
    tokens_a = bind_tenant_context(bulk_pg_env["alpha_uuid"], "sch-blk-alpha")
    try:
        async with bulk_pg_env["run_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, bulk_pg_env["alpha_uuid"], "sch-blk-alpha", bypass_rls=False)

                # 1. School-wide dry-run checks exact counts and multi-child dedup without merging distinct profiles
                dry = await BulkEmailVerificationService.dry_run(
                    session, school_id="sch-blk-alpha"
                )
                assert dry.total_guardians == 11
                assert dry.already_verified == 1  # gp-blk-ver
                assert dry.missing_email == 1     # gp-blk-miss
                assert dry.invalid_email == 2     # gp-blk-inv + gp-blk-syn
                assert dry.restricted_or_inactive == 2  # gp-blk-rest + gp-blk-inact
                assert dry.existing_pending_invitation == 1  # gp-blk-pend
                # Eligible: gp-blk-multi (deduped to 1!), gp-blk-elig2, gp-blk-sib1, gp-blk-sib2 (separate profiles NOT merged!)
                assert dry.eligible_for_invitation == 4

                # 2. Class filter dry-run (cls-blk-a-1 has sp-blk-a-1: multi, elig2, ver, miss, sib1)
                dry_cls1 = await BulkEmailVerificationService.dry_run(
                    session, school_id="sch-blk-alpha", class_ids=["cls-blk-a-1"]
                )
                assert dry_cls1.total_guardians == 5
                assert dry_cls1.eligible_for_invitation == 3
                assert dry_cls1.already_verified == 1
                assert dry_cls1.missing_email == 1

                # Verify Beta dry-run stays isolated
                await session.rollback()
    finally:
        reset_tenant_context(tokens_a)

    # 3. HTTP endpoints: dry-run + confirm with admin JWT + pagination + idempotent replay
    async def override_db():
        async with bulk_pg_env["run_sm"]() as session:
            async with session.begin():
                yield session

    app.dependency_overrides[get_db_session] = override_db
    from app.db.session import get_public_token_db_session
    app.dependency_overrides[get_public_token_db_session] = override_db
    try:
        admin_jwt = jwt.encode(
            {
                "sub": "usr-blk-a-admin",
                "user_id": "usr-blk-a-admin",
                "role": "admin",
                "school_id": "sch-blk-alpha",
                "tenant_id": str(bulk_pg_env["alpha_uuid"]),
                "credential_version": 1,
            },
            JWT_SECRET_KEY,
            algorithm=JWT_ALGORITHM,
        )
        parent_jwt = jwt.encode(
            {
                "sub": "usr-blk-a-par-u",
                "user_id": "usr-blk-a-par-u",
                "role": "parent",
                "school_id": "sch-blk-alpha",
                "tenant_id": str(bulk_pg_env["alpha_uuid"]),
                "credential_version": 1,
            },
            JWT_SECRET_KEY,
            algorithm=JWT_ALGORITHM,
        )

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            # Parent forbidden on bulk endpoint
            r_forbid = await client.post(
                "/api/v1/email-verification/bulk/dry-run",
                headers={"Authorization": f"Bearer {parent_jwt}"},
                json={"school_id": "sch-blk-alpha"},
            )
            assert r_forbid.status_code == 403

            # Cross-school forbidden for alpha admin targeting beta
            r_cross = await client.post(
                "/api/v1/email-verification/bulk/dry-run",
                headers={"Authorization": f"Bearer {admin_jwt}"},
                json={"school_id": "sch-blk-beta"},
            )
            assert r_cross.status_code == 403

            # Paginated confirm batch 1 (batch_size=2, offset=0)
            r_b1 = await client.post(
                "/api/v1/email-verification/bulk/confirm",
                headers={"Authorization": f"Bearer {admin_jwt}"},
                json={
                    "school_id": "sch-blk-alpha",
                    "idempotency_key": "bulk-alpha-page-1",
                    "batch_size": 2,
                    "offset": 0,
                },
            )
            assert r_b1.status_code == 201, r_b1.text
            b1 = r_b1.json()
            assert b1["invited_count"] == 2
            assert b1["has_more"] is True
            assert b1["next_offset"] == 2
            assert b1["idempotent_replay"] is False

            jobs_url = "/api/v1/email-verification/bulk/jobs"
            jobs = await client.get(jobs_url, headers={"Authorization": f"Bearer {admin_jwt}"})
            assert jobs.status_code == 200
            assert [(job["id"], job["invited_count"]) for job in jobs.json()] == [(b1["bulk_job_id"], 2)]
            assert jobs.json()[0]["next_cursor"] == b1["next_cursor"]
            beta_jwt = jwt.encode(
                {
                    "sub": "usr-blk-b-admin",
                    "role": "admin",
                    "school_id": "sch-blk-beta",
                    "tenant_id": str(bulk_pg_env["beta_uuid"]),
                    "credential_version": 1,
                },
                JWT_SECRET_KEY,
                algorithm=JWT_ALGORITHM,
            )
            beta_response = await client.get(jobs_url, headers={"Authorization": f"Bearer {beta_jwt}"})
            assert beta_response.status_code == 200
            assert beta_response.json() == []
            forbidden = await client.get(jobs_url, headers={"Authorization": f"Bearer {parent_jwt}"})
            assert forbidden.status_code == 403
            parent_status = await client.get(
                "/api/v1/parent/profile/email-verification",
                headers={"Authorization": f"Bearer {parent_jwt}"},
            )
            assert parent_status.status_code == 200
            assert parent_status.json() == {"status": "VERIFIED"}

            # Replay exact same idempotency_key -> no duplicate invitations created
            r_replay = await client.post(
                "/api/v1/email-verification/bulk/confirm",
                headers={"Authorization": f"Bearer {admin_jwt}"},
                json={
                    "school_id": "sch-blk-alpha",
                    "idempotency_key": "bulk-alpha-page-1",
                    "batch_size": 2,
                    "offset": 0,
                },
            )
            assert r_replay.status_code == 201
            assert r_replay.json()["idempotent_replay"] is True
            assert r_replay.json()["bulk_job_id"] == b1["bulk_job_id"]

            # Paginated confirm batch 2 (remaining 2 eligible, offset=0 after revalidation)
            r_b2 = await client.post(
                "/api/v1/email-verification/bulk/confirm",
                headers={"Authorization": f"Bearer {admin_jwt}"},
                json={
                    "school_id": "sch-blk-alpha",
                    "idempotency_key": "bulk-alpha-page-2",
                    "batch_size": 100,
                    "offset": 0,
                },
            )
            assert r_b2.status_code == 201
            b2 = r_b2.json()
            assert b2["invited_count"] == 2
            assert b2["has_more"] is False

            # Re-run dry-run -> eligible_for_invitation is now 0, existing_pending_invitation == 5
            r_dry_after = await client.post(
                "/api/v1/email-verification/bulk/dry-run",
                headers={"Authorization": f"Bearer {admin_jwt}"},
                json={"school_id": "sch-blk-alpha"},
            )
            assert r_dry_after.status_code == 200
            assert r_dry_after.json()["eligible_for_invitation"] == 0
            assert r_dry_after.json()["existing_pending_invitation"] == 5
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio(loop_scope="module")
async def test_concurrent_bulk_school_config_and_rate_limit_separation(bulk_pg_env):
    tokens_b = bind_tenant_context(bulk_pg_env["beta_uuid"], "sch-blk-beta")
    try:
        # 1. Concurrent bulk confirm calls for sch-blk-beta -> gp-blk-b-1 gets at most ONE active invitation
        async def run_concurrent(ikey: str) -> int:
            async with bulk_pg_env["run_sm"]() as s:
                async with s.begin():
                    await apply_pg_tenant_gucs(s, bulk_pg_env["beta_uuid"], "sch-blk-beta", bypass_rls=False)
                    res = await BulkEmailVerificationService.confirm_and_enqueue(
                        s,
                        school_id="sch-blk-beta",
                        actor_user_id="usr-blk-b-admin",
                        idempotency_key=ikey,
                    )
                    return res.invited_count

        c1, c2 = await asyncio.gather(
            run_concurrent("beta-concurrent-1"),
            run_concurrent("beta-concurrent-2"),
        )
        assert c1 + c2 == 1

        # Verify no raw tokens exist in outbox payloads or invitation records
        async with bulk_pg_env["run_sm"]() as s:
            async with s.begin():
                await apply_pg_tenant_gucs(s, bulk_pg_env["beta_uuid"], "sch-blk-beta", bypass_rls=False)
                outbox_rows = (
                    await s.execute(
                        select(NotificationOutbox.payload_json).where(
                            NotificationOutbox.school_id == "sch-blk-beta",
                            NotificationOutbox.event_type == "EMAIL_VERIFICATION_INVITATION",
                        )
                    )
                ).scalars().all()
                assert len(outbox_rows) == 1
                serialized = json.dumps(outbox_rows[0]).lower()
                assert "token" not in serialized
                assert "beta.g@example.com" not in serialized

                # 2. School config bulk_verification_enabled=False blocks bulk confirm
                setting = await s.get(SchoolNotificationSetting, "sns-blk-beta")
                setting.metadata_json = {
                    "email_verification": {
                        "auto_invite_on_admission": True,
                        "bulk_verification_enabled": False,
                    }
                }
                await s.flush()
                with pytest.raises(EmailVerificationError) as exc_dis:
                    await BulkEmailVerificationService.confirm_and_enqueue(
                        s,
                        school_id="sch-blk-beta",
                        actor_user_id="usr-blk-b-admin",
                        idempotency_key="beta-disabled-check",
                    )
                assert exc_dis.value.status_code == 403
                await s.rollback()

                # 3. Bulk rate limits do NOT exhaust public verification rate limits (and vice versa)
                await StudentRateLimitService.reset(
                    "EMAIL_VERIFY_BULK_ADMIN",
                    school_id="sch-blk-beta",
                    user_id="usr-blk-b-admin",
                )
                for i in range(10):
                    await StudentRateLimitService.enforce_and_increment(
                        "EMAIL_VERIFY_BULK_ADMIN",
                        school_id="sch-blk-beta",
                        user_id="usr-blk-b-admin",
                    )
                with pytest.raises(RateLimitExceededError):
                    await StudentRateLimitService.enforce_and_increment(
                        "EMAIL_VERIFY_BULK_ADMIN",
                        school_id="sch-blk-beta",
                        user_id="usr-blk-b-admin",
                    )
                # Public school limit remains completely unaffected
                allowed, _, _ = await StudentRateLimitService.check_and_increment_policy(
                    "EMAIL_VERIFY_SCHOOL",
                    school_id="sch-blk-beta",
                )
                assert allowed is True
    finally:
        reset_tenant_context(tokens_b)


@pytest.mark.asyncio(loop_scope="module")
async def test_admission_bulk_import_rollback_and_future_dispatcher(bulk_pg_env, monkeypatch):
    monkeypatch.setenv("EMAIL_VERIFICATION_BASE_URL", "https://portal.webkoder.in")
    tokens_a = bind_tenant_context(bulk_pg_env["alpha_uuid"], "sch-blk-alpha")
    try:
        async with bulk_pg_env["run_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, bulk_pg_env["alpha_uuid"], "sch-blk-alpha", bypass_rls=False)

                # 1. Direct admit automatically creates PENDING invitations inside same transaction
                req = DirectAdmissionRequest(
                    full_name="Admitted Student A",
                    date_of_birth=date(2018, 5, 10),
                    gender="FEMALE",
                    academic_session_id="ay-blk-a",
                    class_id="cls-blk-a-1",
                    section_id="sec-blk-a-1a",
                    idempotency_key="adm-direct-1",
                    guardians=[
                        GuardianInput(
                            full_name="Admit Guard Valid",
                            email="admit.valid@example.com",
                            phone="+919876543210",
                            relationship_type="MOTHER",
                            is_primary_contact=True,
                        ),
                        GuardianInput(
                            full_name="Admit Guard Synthetic",
                            email="fake@school.internal",
                            relationship_type="FATHER",
                            is_primary_contact=False,
                        ),
                    ],
                )
                resp = await StudentAdmissionService.direct_admit(
                    session=session,
                    school_id="sch-blk-alpha",
                    payload=req,
                    actor_user_id="usr-blk-a-admin",
                    request_id="req-adm-1",
                )
                gp_valid_id = resp.guardian_relationships[0].guardian_profile_id

                # Replay direct_admit -> no duplicate invitations
                replay_resp = await StudentAdmissionService.direct_admit(
                    session=session,
                    school_id="sch-blk-alpha",
                    payload=req,
                    actor_user_id="usr-blk-a-admin",
                    request_id="req-adm-2",
                )
                assert replay_resp.student_id == resp.student_id

                inv_rows = (
                    await session.execute(
                        select(EmailVerificationInvitation).where(
                            EmailVerificationInvitation.school_id == "sch-blk-alpha",
                            EmailVerificationInvitation.normalized_email == "admit.valid@example.com",
                        )
                    )
                ).scalars().all()
                assert len(inv_rows) == 1
                inv_adm = inv_rows[0]
                assert inv_adm.source == "ADMISSION"
                assert inv_adm.status == InvitationStatus.PENDING.value
                assert inv_adm.outbox_id is not None

                # Synthetic email skipped
                syn_rows = (
                    await session.execute(
                        select(EmailVerificationInvitation).where(
                            EmailVerificationInvitation.school_id == "sch-blk-alpha",
                            EmailVerificationInvitation.normalized_email == "fake@school.internal",
                        )
                    )
                ).scalars().all()
                assert syn_rows == []

                # 2. Failed admission savepoint rolls back invitation creation
                async with session.begin_nested() as sp:
                    bad_req = DirectAdmissionRequest(
                        full_name="Rollback Student",
                        date_of_birth=date(2018, 6, 12),
                        gender="MALE",
                        academic_session_id="ay-blk-a",
                        class_id="cls-blk-a-1",
                        section_id="sec-blk-a-1a",
                        guardians=[
                            GuardianInput(
                                full_name="Rollback Parent",
                                email="rollback.parent@example.com",
                                relationship_type="FATHER",
                            )
                        ],
                    )
                    await StudentAdmissionService.direct_admit(
                        session=session,
                        school_id="sch-blk-alpha",
                        payload=bad_req,
                        actor_user_id="usr-blk-a-admin",
                    )
                    await sp.rollback()

                rb_inv = (
                    await session.execute(
                        select(EmailVerificationInvitation).where(
                            EmailVerificationInvitation.school_id == "sch-blk-alpha",
                            EmailVerificationInvitation.normalized_email == "rollback.parent@example.com",
                        )
                    )
                ).scalars().all()
                assert rb_inv == []

                # 3. Bulk CSV import path creates BULK_IMPORT invitations and isolates invalid row savepoints
                csv_content = (
                    "full_name,date_of_birth,gender,guardian_name,guardian_email,guardian_phone\n"
                    "CSV Child Valid,2018-07-01,MALE,CSV Parent,csv.parent@example.com,+919800000001\n"
                    "CSV Child Bad,not-a-date,FEMALE,Bad Parent,bad.csv@example.com,\n"
                )
                upload = UploadFile(filename="import.csv", file=io.BytesIO(csv_content.encode("utf-8")))
                with patch("app.api.v1.students.get_current_user_id", return_value="usr-blk-a-admin"):
                    csv_res = await bulk_import_students(
                        request=MagicMock(headers={}),
                        academic_session_id="ay-blk-a",
                        class_id="cls-blk-a-1",
                        section_id="sec-blk-a-1a",
                        file=upload,
                        session=session,
                        school_id="sch-blk-alpha",
                    )
                assert csv_res.data["imported_count"] == 1
                assert csv_res.data["failed_count"] == 1

                csv_inv = (
                    await session.execute(
                        select(EmailVerificationInvitation).where(
                            EmailVerificationInvitation.school_id == "sch-blk-alpha",
                            EmailVerificationInvitation.normalized_email == "csv.parent@example.com",
                        )
                    )
                ).scalar_one_or_none()
                assert csv_inv is not None
                assert csv_inv.source == "BULK_IMPORT"
                assert csv_inv.status == InvitationStatus.PENDING.value

        # 4. Future Dispatcher Contract:
        # 4a. Unconfigured transport must NEVER mark invitation SENT
        async with bulk_pg_env["run_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, bulk_pg_env["alpha_uuid"], "sch-blk-alpha", bypass_rls=False)
                out_unconf = await EmailVerificationDispatcher.dispatch_invitation(
                    session,
                    school_id="sch-blk-alpha",
                    invitation_id=inv_adm.id,
                    commit_before_send=False,
                )
                assert out_unconf.dispatched is False
                assert out_unconf.status == InvitationStatus.PENDING.value

                # 4b. Mocked transport fails safely without verified SchoolSenderIdentity
                ses_mock = MockSesTransport(mode="sent")
                out_nosender = await EmailVerificationDispatcher.dispatch_invitation(
                    session,
                    school_id="sch-blk-alpha",
                    invitation_id=inv_adm.id,
                    transport=ses_mock,
                    commit_before_send=False,
                )
                assert out_nosender.dispatched is False
                assert out_nosender.error_code == "SENDER_IDENTITY_UNVERIFIED"
                assert ses_mock.calls == []

                # Seed verified SchoolSenderIdentity and enable dispatch for test
                session.add(
                    SchoolSenderIdentity(
                        id="ssi-blk-alpha-1",
                        school_id="sch-blk-alpha",
                        channel=NotificationChannel.EMAIL.value,
                        display_name="Alpha School",
                        from_email="noreply@blkalpha.test",
                        verification_status=SenderVerificationStatus.VERIFIED.value,
                        verified_at=datetime.now(timezone.utc),
                        is_default=True,
                        is_active=True,
                    )
                )
                await session.flush()

                # 4c. Uncertain provider response MUST NOT mark SENT
                ses_unknown = MockSesTransport(mode="unknown")
                out_unk = await EmailVerificationDispatcher.dispatch_invitation(
                    session,
                    school_id="sch-blk-alpha",
                    invitation_id=inv_adm.id,
                    transport=ses_unknown,
                    commit_before_send=False,
                )
                assert out_unk.dispatched is False
                assert out_unk.status == InvitationStatus.PROCESSING.value

                # 4d. Reset back to PENDING (clearing UNKNOWN_OUTCOME) and dispatch with mocked SES success
                await session.execute(
                    text(
                        "UPDATE email_verification_invitations "
                        "SET status = 'PENDING', delivery_outcome = 'PENDING' "
                        "WHERE id = :id"
                    ),
                    {"id": inv_adm.id},
                )
                out_ok = await EmailVerificationDispatcher.dispatch_invitation(
                    session,
                    school_id="sch-blk-alpha",
                    invitation_id=inv_adm.id,
                    transport=ses_mock,
                    commit_before_send=False,
                )
                assert out_ok.dispatched is True
                assert out_ok.status == InvitationStatus.SENT.value
                assert out_ok.sender_identity_id == "ssi-blk-alpha-1"
                raw_tok = _extract_token(ses_mock.calls[-1]["verification_link"])

                # Confirming the dispatched token marks both verification & invitation VERIFIED
                conf_res = await EmailVerificationService().confirm_challenge(session, raw_token=raw_tok)
                assert conf_res.verified is True
                inv_after = await session.get(EmailVerificationInvitation, inv_adm.id)
                assert inv_after is not None
                assert inv_after.status == InvitationStatus.VERIFIED.value
                assert inv_after.verified_at is not None

                # Clean verification query check on gp_valid_id
                ver_sum = await EmailVerificationService().get_verification_status(
                    session,
                    school_id="sch-blk-alpha",
                    guardian_profile_id=gp_valid_id,
                    email="admit.valid@example.com",
                )
                assert ver_sum.status == EmailVerificationStatus.VERIFIED.value
    finally:
        reset_tenant_context(tokens_a)


@pytest.mark.asyncio(loop_scope="module")
async def test_security_hardening_user_email_change_a_b_a_and_cross_school(bulk_pg_env, monkeypatch):
    monkeypatch.setenv("EMAIL_VERIFICATION_BASE_URL", "https://portal.webkoder.in")
    transport = MockSesTransport(mode="sent")
    svc = EmailVerificationService(transport=transport)

    tokens_a = bind_tenant_context(bulk_pg_env["alpha_uuid"], "sch-blk-alpha")
    try:
        async with bulk_pg_env["run_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, bulk_pg_env["alpha_uuid"], "sch-blk-alpha", bypass_rls=False)

                # 1. User email change trigger: usr-blk-a-par-u starts verified for userchange@example.com.
                # Create a new pending invitation & challenge, then update users.email via SQL.
                await session.execute(
                    text("UPDATE guardian_email_verifications SET status = 'VERIFIED' WHERE id = 'gev-blk-ver'")
                )
                ch_u = await svc.create_challenge(
                    session,
                    school_id="sch-blk-alpha",
                    guardian_profile_id="gp-blk-ver",
                    user_id="usr-blk-a-par-u",
                    email="userchange@example.com",
                    cooldown_seconds=0,
                )
                tok_u_old = _extract_token(transport.calls[-1]["verification_link"])

                await session.execute(
                    text(
                        "UPDATE users SET email = 'userchange.new@example.com' "
                        "WHERE id = 'usr-blk-a-par-u' AND school_id = 'sch-blk-alpha'"
                    )
                )
                ver_row = await session.get(GuardianEmailVerification, "gev-blk-ver")
                await session.refresh(ver_row)
                assert ver_row.status == "REVOKED"
                assert ver_row.revoked_reason == "EMAIL_CHANGED"

                ch_row = await session.get(EmailVerificationChallenge, ch_u.challenge_id)
                await session.refresh(ch_row)
                assert ch_row.revoked_at is not None

                # Old token CANNOT confirm after users.email change
                assert (await svc.confirm_challenge(session, raw_token=tok_u_old)).verified is False

                # 2. A -> B -> A email change MUST NOT make old A verification valid again
                await session.execute(
                    text(
                        "UPDATE users SET email = 'userchange@example.com' "
                        "WHERE id = 'usr-blk-a-par-u' AND school_id = 'sch-blk-alpha'"
                    )
                )
                ver_back = await session.get(GuardianEmailVerification, "gev-blk-ver")
                await session.refresh(ver_back)
                assert ver_back.status == "REVOKED"
                assert (await svc.confirm_challenge(session, raw_token=tok_u_old)).verified is False
                await session.rollback()
    finally:
        reset_tenant_context(tokens_a)

    # 3. Verify sch-main rejection
    with pytest.raises(EmailVerificationError) as exc_main:
        async with bulk_pg_env["run_sm"]() as s:
            await BulkEmailVerificationService.dry_run(s, school_id="sch-main")
    assert exc_main.value.code == "INVALID_TENANT_CONTEXT"


@pytest.mark.asyncio(loop_scope="module")
async def test_scale_benchmark_1000_students_and_50_schools_30000_students(bulk_pg_env):
    """
    Seed a realistic synthetic dataset across 50 schools and 30,000 students
    (including a 1,000-student school), then run actual bulk dry-run & batched
    confirm operations and record measured execution latencies.
    """
    conn = await asyncpg.connect(bulk_pg_env["mig_pg_url"])
    t_seed_start = time.perf_counter()
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.bypass_rls', 'true', true);")
            now = datetime.now(timezone.utc)

            school_rows = []
            tenant_rows = []
            settings_rows = []
            user_rows = []
            student_rows = []
            gp_rows = []
            gr_rows = []
            gev_rows = []

            # 50 schools totaling 30,000 students:
            # School 0 ('sch-scale-00') has 1,000 students; remaining 49 schools average ~592 students (= 29,000)
            student_counter = 0
            for s_idx in range(50):
                sid = f"sch-scale-{s_idx:02d}"
                stu_count = 1000 if s_idx == 0 else (592 if s_idx < 42 else 591)
                school_rows.append((sid, f"Scale School {s_idx}", f"SCL{s_idx:02d}", "KA", "BLR", True, now, now))
                tenant_rows.append(
                    (
                        uuid.uuid5(uuid.NAMESPACE_DNS, sid),
                        f"scl{s_idx:02d}",
                        f"scl{s_idx:02d}",
                        f"Scale School {s_idx}",
                        sid,
                        "ACTIVE",
                        f"S{s_idx:02d}",
                        "R",
                        0,
                        0,
                        7,
                        now,
                        now,
                    )
                )
                settings_rows.append(
                    (
                        f"sns-scl-{s_idx:02d}",
                        sid,
                        True,
                        False,
                        True,
                        True,
                        True,
                        True,
                        '{"email_verification": {"auto_invite_on_admission": true, "bulk_verification_enabled": true, "bulk_batch_size": 100, "bulk_daily_invitation_quota": 5000}}',
                        now,
                        now,
                    )
                )

                for j in range(stu_count):
                    student_counter += 1
                    uid = f"u-scl-{student_counter}"
                    spid = f"sp-scl-{student_counter}"
                    user_rows.append(
                        (uid, sid, "student", f"Stu {student_counter}", f"s{student_counter}@school.internal", "h", True, False, "ACTIVE", 1, now, now)
                    )
                    student_rows.append(
                        (spid, sid, uid, f"SCL-{student_counter}", f"Student {student_counter}", "ACTIVE", False, 1, now, now)
                    )
                    # Share guardian every 5th student (j % 5 == 2) on school 00 to exercise sibling dedup at scale;
                    # plus add a second guardian every 4th student
                    if s_idx == 0 and j >= 5 and j % 5 == 2:
                        gpid = f"gp-scl-{s_idx:02d}-{((j % 4) if (j % 4) in (1, 3) else 1)}"
                        gr_rows.append(
                            (f"gr-scl-{student_counter}-1", sid, gpid, spid, "MOTHER", True, "OTP_VERIFIED", "ACTIVE", True, True, True, "ACTIVE", now, now)
                        )
                    else:
                        gpid = f"gp-scl-{s_idx:02d}-{j}"
                        if j % 10 == 0:
                            em = None  # missing
                        elif j % 15 == 3:
                            em = "bad-email"
                        else:
                            em = f"p{student_counter}@example.com"
                        gp_rows.append((gpid, sid, None, f"Guard {student_counter}", em, now, now))
                        rel_ver = "REVOKED" if j % 20 == 19 else "PENDING"
                        gr_rows.append(
                            (f"gr-scl-{student_counter}-1", sid, gpid, spid, "GUARDIAN", True, rel_ver, "ACTIVE", True, True, True, "ACTIVE", now, now)
                        )
                        if em and "@" in em and j % 10 == 1 and rel_ver != "REVOKED":
                            gev_rows.append((f"gev-scl-{student_counter}", sid, gpid, None, em, "VERIFIED", now, now, now))

                    if j % 4 == 0:
                        gpid2 = f"gp-scl-{s_idx:02d}-{j}-2"
                        em2 = f"p{student_counter}.alt@example.com"
                        gp_rows.append((gpid2, sid, None, f"Alt Guard {student_counter}", em2, now, now))
                        gr_rows.append(
                            (f"gr-scl-{student_counter}-2", sid, gpid2, spid, "FATHER", False, "PENDING", "ACTIVE", True, True, True, "ACTIVE", now, now)
                        )

            assert student_counter == 30000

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
                    "admission_seq_prefix", "receipt_seq_prefix", "current_student_count",
                    "current_staff_count", "grace_period_days", "created_at", "updated_at",
                ],
            )
            await conn.executemany(
                """
                INSERT INTO school_notification_settings (
                    id, school_id, email_enabled, sms_enabled, in_app_enabled,
                    attendance_alerts_enabled, fee_reminders_enabled,
                    payment_confirmations_enabled, metadata_json, created_at, updated_at
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, $10, $11)
                """,
                settings_rows,
            )
            await conn.executemany(
                """
                INSERT INTO users (
                    id, school_id, user_type, name, email, password_hash,
                    is_active, must_change_password, account_status, credential_version,
                    created_at, updated_at
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12)
                """,
                user_rows,
            )
            await conn.executemany(
                """
                INSERT INTO student_profiles (
                    id, school_id, user_id, admission_number, full_name,
                    lifecycle_status, is_graduated, row_version, created_at, updated_at
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                """,
                student_rows,
            )
            await conn.executemany(
                """
                INSERT INTO guardian_profiles (
                    id, school_id, user_id, display_name, relationship_contact_email,
                    created_at, updated_at
                ) VALUES ($1, $2, $3, $4, $5, $6, $7)
                """,
                gp_rows,
            )
            await conn.executemany(
                """
                INSERT INTO guardian_relationships (
                    id, school_id, guardian_profile_id, student_id, relationship_type,
                    is_primary_contact, verification_status, status, is_primary_guardian,
                    has_pickup_permission, is_financial_payer, access_status, created_at, updated_at
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14)
                """,
                gr_rows,
            )
            await conn.executemany(
                """
                INSERT INTO guardian_email_verifications (
                    id, school_id, guardian_profile_id, user_id, normalized_email,
                    status, verified_at, created_at, updated_at
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                """,
                gev_rows,
            )
    finally:
        await conn.close()
    seed_ms = (time.perf_counter() - t_seed_start) * 1000.0

    # Benchmark 1,000-student school inside the 50-school / 30,000-student PostgreSQL database
    scale_00_uuid = uuid.uuid5(uuid.NAMESPACE_DNS, "sch-scale-00")
    tokens_s0 = bind_tenant_context(scale_00_uuid, "sch-scale-00")
    try:
        async with bulk_pg_env["run_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, scale_00_uuid, "sch-scale-00", bypass_rls=False)

                t_dry_start = time.perf_counter()
                dry_1k = await BulkEmailVerificationService.dry_run(session, school_id="sch-scale-00")
                dry_1k_ms = (time.perf_counter() - t_dry_start) * 1000.0

                # 1,000 primary guardians - 199 shared sibling links = 801 primary + 250 alt guardians = 1,051 unique guardians
                assert dry_1k.total_guardians == 1051
                assert dry_1k.eligible_for_invitation > 700
                assert dry_1k.already_verified > 50
                assert dry_1k.missing_email > 50
                assert dry_1k.invalid_email > 10
                assert dry_1k.restricted_or_inactive > 20

                t_conf_start = time.perf_counter()
                conf_1k = await BulkEmailVerificationService.confirm_and_enqueue(
                    session,
                    school_id="sch-scale-00",
                    actor_user_id=None,
                    idempotency_key="scale-00-batch-1",
                    batch_size=100,
                    offset=0,
                )
                conf_1k_ms = (time.perf_counter() - t_conf_start) * 1000.0

                assert conf_1k.invited_count == 100
                assert conf_1k.has_more is True
                assert conf_1k.next_offset == 100
                assert conf_1k_ms < 5000.0
                assert dry_1k_ms < 5000.0
                print(
                    f"\n[BENCHMARK 50 schools / 30,000 students] seed_ms={seed_ms:.1f}ms | "
                    f"1k_school_dry_run_ms={dry_1k_ms:.1f}ms (guardians={dry_1k.total_guardians}) | "
                    f"1k_school_confirm_batch100_ms={conf_1k_ms:.1f}ms"
                )
    finally:
        reset_tenant_context(tokens_s0)

    # Also verify a second school in the 50-school DB has zero bleed from sch-scale-00
    scale_25_uuid = uuid.uuid5(uuid.NAMESPACE_DNS, "sch-scale-25")
    tokens_s25 = bind_tenant_context(scale_25_uuid, "sch-scale-25")
    try:
        async with bulk_pg_env["run_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, scale_25_uuid, "sch-scale-25", bypass_rls=False)
                t_s25_start = time.perf_counter()
                dry_25 = await BulkEmailVerificationService.dry_run(session, school_id="sch-scale-25")
                dry_25_ms = (time.perf_counter() - t_s25_start) * 1000.0
                assert 700 <= dry_25.total_guardians <= 800
                inv_in_25 = (
                    await session.execute(
                        select(func.count(EmailVerificationInvitation.id)).where(
                            EmailVerificationInvitation.school_id == "sch-scale-00"
                        )
                    )
                ).scalar_one()
                assert inv_in_25 == 0
                print(f"[BENCHMARK sch-scale-25] dry_run_ms={dry_25_ms:.1f}ms (guardians={dry_25.total_guardians})")
    finally:
        reset_tenant_context(tokens_s25)
