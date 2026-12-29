from datetime import datetime, timezone
import importlib
import os
import uuid

import asyncpg
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.tenant_context import (
    bind_tenant_context,
    register_tenant_listeners,
    reset_tenant_context,
)
from app.db.base import Base
from app.db.session import apply_pg_tenant_gucs
from app.models.academic import AcademicYear
from app.models.notifications import (
    NotificationChannel,
    NotificationPreference,
    SchoolNotificationSetting,
)
from app.models.school import School
from app.models.student_lifecycle import (
    GuardianPermission,
    GuardianProfile,
    GuardianRelationship,
    StudentGuardian,
    StudentProfile,
)
from app.models.user import User
from app.services.notification_recipient_resolver import (
    AuthorizationSource,
    NotificationRecipientResolver,
    RecipientEligibilityStatus,
)

from notification_schema import add_notification_setting_columns

mig_013 = importlib.import_module("app.db.migrations.013_notification_database_foundation")
mig_014 = importlib.import_module("app.db.migrations.014_email_verification_foundation")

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


PREREQ_DDL = """
CREATE TABLE schools (
    id VARCHAR(50) PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    code VARCHAR(50) UNIQUE NOT NULL,
    state VARCHAR(100) NOT NULL,
    district VARCHAR(100) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE users (
    id VARCHAR(50) PRIMARY KEY,
    school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE,
    user_type VARCHAR(50) NOT NULL,
    name VARCHAR(255) NOT NULL,
    email VARCHAR(255) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    must_change_password BOOLEAN NOT NULL DEFAULT FALSE,
    account_status VARCHAR(24) NOT NULL DEFAULT 'ACTIVE',
    credential_version INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE student_profiles (
    id VARCHAR(64) PRIMARY KEY,
    school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
    user_id VARCHAR(64) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    admission_number VARCHAR(64) NOT NULL,
    full_name VARCHAR(150),
    student_email VARCHAR(255),
    parent_id VARCHAR(64) REFERENCES users(id) ON DELETE SET NULL,
    lifecycle_status VARCHAR(32) NOT NULL DEFAULT 'ACTIVE',
    is_graduated BOOLEAN NOT NULL DEFAULT FALSE,
    row_version INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE guardian_profiles (
    id VARCHAR(64) PRIMARY KEY,
    school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
    user_id VARCHAR(64) REFERENCES users(id) ON DELETE SET NULL,
    display_name VARCHAR(150) NOT NULL,
    relationship_contact_email VARCHAR(255),
    relationship_contact_phone VARCHAR(255),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE guardian_relationships (
    id VARCHAR(64) PRIMARY KEY,
    school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
    guardian_profile_id VARCHAR(64) NOT NULL REFERENCES guardian_profiles(id) ON DELETE CASCADE,
    student_id VARCHAR(64) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
    relationship_type VARCHAR(32) NOT NULL DEFAULT 'GUARDIAN',
    is_primary_contact BOOLEAN NOT NULL DEFAULT FALSE,
    verification_status VARCHAR(32) NOT NULL DEFAULT 'PENDING',
    verified_at TIMESTAMPTZ,
    approved_by VARCHAR(64),
    approved_at TIMESTAMPTZ,
    status VARCHAR(24) NOT NULL DEFAULT 'ACTIVE',
    is_primary_guardian BOOLEAN NOT NULL DEFAULT TRUE,
    has_pickup_permission BOOLEAN NOT NULL DEFAULT TRUE,
    is_financial_payer BOOLEAN NOT NULL DEFAULT TRUE,
    access_status VARCHAR(32) NOT NULL DEFAULT 'ACTIVE',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE guardian_permissions (
    id VARCHAR(64) PRIMARY KEY,
    school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
    guardian_relationship_id VARCHAR(64) NOT NULL REFERENCES guardian_relationships(id) ON DELETE CASCADE,
    permission_code VARCHAR(64) NOT NULL,
    granted_by VARCHAR(64),
    granted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    revoked_by VARCHAR(64),
    revoked_at TIMESTAMPTZ
);

CREATE TABLE student_guardians (
    id VARCHAR(64) PRIMARY KEY,
    school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
    guardian_user_id VARCHAR(64) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    student_id VARCHAR(64) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
    relationship_type VARCHAR(32) NOT NULL DEFAULT 'GUARDIAN',
    is_primary_guardian BOOLEAN NOT NULL DEFAULT TRUE,
    has_pickup_permission BOOLEAN NOT NULL DEFAULT TRUE,
    is_financial_payer BOOLEAN NOT NULL DEFAULT TRUE,
    access_status VARCHAR(32) NOT NULL DEFAULT 'ACTIVE',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""

RLS_PREREQ_TABLES = [
    "users",
    "student_profiles",
    "guardian_profiles",
    "guardian_relationships",
    "guardian_permissions",
    "student_guardians",
]


@pytest_asyncio.fixture(scope="module")
async def pg_env():
    admin_url = _base_admin_pg_url()
    suffix = uuid.uuid4().hex[:10]
    db_name = f"sms_test_notif_02b_{suffix}"
    rls_role = f"sms_notif_rls_02b_{suffix}"
    rls_password = f"RlsPass02b_{suffix}!"

    admin_conn = await asyncpg.connect(admin_url)
    try:
        await admin_conn.execute(f'CREATE DATABASE "{db_name}"')
        await admin_conn.execute(
            f'CREATE ROLE "{rls_role}" LOGIN PASSWORD \'{rls_password}\' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS'
        )
    finally:
        await admin_conn.close()

    test_pg_url = _build_db_url(admin_url, db_name)
    rls_pg_url = _build_db_url(admin_url, db_name, user=rls_role, password=rls_password)
    test_sa_url = test_pg_url.replace("postgresql://", "postgresql+asyncpg://", 1)
    rls_sa_url = rls_pg_url.replace("postgresql://", "postgresql+asyncpg://", 1)

    prereq_engine = create_async_engine(test_sa_url, poolclass=NullPool)
    prereq_tables = [
        School.__table__,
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

    conn = await asyncpg.connect(test_pg_url)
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

    await mig_013.run_migration(database_url=test_pg_url)
    await add_notification_setting_columns(test_pg_url)
    await mig_014.run_migration(database_url=test_pg_url)

    conn = await asyncpg.connect(test_pg_url)
    try:
        await conn.execute(f'GRANT USAGE ON SCHEMA public TO "{rls_role}";')
        await conn.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO "{rls_role}";')
        await conn.execute(f'GRANT EXECUTE ON FUNCTION get_email_verification_challenge_by_digest(TEXT) TO "{rls_role}";')
        await conn.execute(f'GRANT EXECUTE ON FUNCTION consume_email_verification_challenge_by_digest(TEXT) TO "{rls_role}";')

        # Seed two schools, default settings, students, users, and test scenarios
        await conn.execute(
            """
            INSERT INTO schools (id, name, code, state, district, is_active, created_at, updated_at) VALUES
                ('sch-alpha', 'Alpha School', 'ALPHA', 'KA', 'BLR', TRUE, NOW(), NOW()),
                ('sch-beta',  'Beta School',  'BETA',  'MH', 'MUM', TRUE, NOW(), NOW()),
                ('sch-noset', 'NoSettings',   'NOSET', 'TN', 'CHE', TRUE, NOW(), NOW());

            INSERT INTO school_notification_settings (
                id, school_id, email_enabled, sms_enabled, in_app_enabled,
                attendance_alerts_enabled, fee_reminders_enabled, payment_confirmations_enabled
            ) VALUES
                ('sns-alpha', 'sch-alpha', TRUE, FALSE, TRUE, TRUE, TRUE, TRUE),
                ('sns-beta',  'sch-beta',  TRUE, FALSE, TRUE, TRUE, TRUE, TRUE);

            INSERT INTO users (
                id, school_id, user_type, name, email, password_hash,
                is_active, must_change_password, account_status, credential_version, created_at, updated_at
            ) VALUES
                ('usr-a-stu-1',   'sch-alpha', 'student', 'Student One',    'stu1@school.internal', 'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                ('usr-a-stu-2',   'sch-alpha', 'student', 'Student Two',    'stu2@school.internal', 'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                ('usr-a-par-1',   'sch-alpha', 'parent',  'Parent One',     'Par1@Example.COM ',    'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                ('usr-a-par-2',   'sch-alpha', 'parent',  'Parent Two',     'par2@example.com',     'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                ('usr-a-par-rev', 'sch-alpha', 'parent',  'Revoked Parent', 'revoked@example.com',  'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                ('usr-b-stu-1',   'sch-beta',  'student', 'Beta Student',   'bstu@school.internal', 'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                ('usr-b-par-1',   'sch-beta',  'parent',  'Beta Parent',    'bparent@example.com',  'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                ('usr-ns-stu-1',  'sch-noset', 'student', 'NoSet Student',  'ns@school.internal',   'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()),
                ('usr-ns-par-1',  'sch-noset', 'parent',  'NoSet Parent',   'nsparent@example.com', 'h', TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW());

            INSERT INTO student_profiles (
                id, school_id, user_id, admission_number, full_name, student_email, parent_id,
                lifecycle_status, is_graduated, row_version, created_at, updated_at
            ) VALUES
                ('sp-a-1',  'sch-alpha', 'usr-a-stu-1',  'ADM-1',  'Ward One',   'personal.student@example.com', 'usr-a-par-rev', 'ACTIVE', FALSE, 1, NOW(), NOW()),
                ('sp-a-2',  'sch-alpha', 'usr-a-stu-2',  'ADM-2',  'Ward Two',   NULL,                           NULL,            'ACTIVE', FALSE, 1, NOW(), NOW()),
                ('sp-b-1',  'sch-beta',  'usr-b-stu-1',  'ADM-B1', 'Beta Ward',  NULL,                           'usr-b-par-1',   'ACTIVE', FALSE, 1, NOW(), NOW()),
                ('sp-ns-1', 'sch-noset', 'usr-ns-stu-1', 'ADM-N1', 'NoSet Ward', NULL,                           'usr-ns-par-1',  'ACTIVE', FALSE, 1, NOW(), NOW());

            -- Guardians across scenarios
            INSERT INTO guardian_profiles (
                id, school_id, user_id, display_name, relationship_contact_email, created_at, updated_at
            ) VALUES
                ('gp-a-verified',  'sch-alpha', 'usr-a-par-1',   'Verified Parent',      '  Par1@Example.COM ',  NOW(), NOW()),
                ('gp-a-noacct',    'sch-alpha', NULL,            'Accountless Guardian', 'noacct@example.com',   NOW(), NOW()),
                ('gp-a-missing',   'sch-alpha', NULL,            'Missing Email',        NULL,                   NOW(), NOW()),
                ('gp-a-invalid',   'sch-alpha', NULL,            'Bad Email',            'not-an-email',         NOW(), NOW()),
                ('gp-a-internal',  'sch-alpha', NULL,            'Synthetic Email',      'adm1@school.internal', NOW(), NOW()),
                ('gp-a-otp-only',  'sch-alpha', NULL,            'Phone OTP Only',       'otponly@example.com',  NOW(), NOW()),
                ('gp-a-revoked',   'sch-alpha', 'usr-a-par-rev', 'Revoked Guardian',     'revoked@example.com',  NOW(), NOW()),
                ('gp-a-inactive',  'sch-alpha', NULL,            'Inactive Guardian',    'inactive@example.com', NOW(), NOW()),
                ('gp-a-noperm',    'sch-alpha', NULL,            'No Notif Perm',        'noperm@example.com',   NOW(), NOW()),
                ('gp-a-noatt',     'sch-alpha', NULL,            'No Attendance Perm',   'noatt@example.com',    NOW(), NOW()),
                ('gp-a-nopay',     'sch-alpha', NULL,            'No Payer Guardian',    'nopay@example.com',    NOW(), NOW()),
                ('gp-a-dup',       'sch-alpha', NULL,            'Duplicate Email',      'par1@example.com',     NOW(), NOW()),
                ('gp-a-admnover',  'sch-alpha', NULL,            'Admin No Email Ver',   'admnover@example.com', NOW(), NOW()),
                ('gp-b-verified',  'sch-beta',  'usr-b-par-1',   'Beta Verified',        'bparent@example.com',  NOW(), NOW()),
                ('gp-ns-verified', 'sch-noset', 'usr-ns-par-1',  'NoSet Verified',       'nsparent@example.com', NOW(), NOW());

            INSERT INTO guardian_relationships (
                id, school_id, guardian_profile_id, student_id, relationship_type, is_primary_contact,
                verification_status, approved_by, approved_at, status, is_primary_guardian,
                has_pickup_permission, is_financial_payer, access_status, created_at, updated_at
            ) VALUES
                -- Valid verified parent for sp-a-1 and sp-a-2 (multi-ward)
                ('gr-a-verified-1', 'sch-alpha', 'gp-a-verified', 'sp-a-1', 'GUARDIAN', TRUE,  'ADMIN_APPROVED', 'usr-admin', NOW(), 'ACTIVE',   TRUE, TRUE, TRUE,  'ACTIVE', NOW(), NOW()),
                ('gr-a-verified-2', 'sch-alpha', 'gp-a-verified', 'sp-a-2', 'GUARDIAN', TRUE,  'ADMIN_APPROVED', 'usr-admin', NOW(), 'ACTIVE',   TRUE, TRUE, TRUE,  'ACTIVE', NOW(), NOW()),
                -- Accountless verified guardian for sp-a-1
                ('gr-a-noacct-1',   'sch-alpha', 'gp-a-noacct',   'sp-a-1', 'GUARDIAN', FALSE, 'ADMIN_APPROVED', 'usr-admin', NOW(), 'ACTIVE',   TRUE, TRUE, TRUE,  'ACTIVE', NOW(), NOW()),
                -- Duplicate email guardian for sp-a-1
                ('gr-a-dup-1',      'sch-alpha', 'gp-a-dup',      'sp-a-1', 'GUARDIAN', FALSE, 'ADMIN_APPROVED', 'usr-admin', NOW(), 'ACTIVE',   TRUE, TRUE, TRUE,  'ACTIVE', NOW(), NOW()),
                -- Edge cases on sp-a-2
                ('gr-a-missing',    'sch-alpha', 'gp-a-missing',  'sp-a-2', 'GUARDIAN', FALSE, 'ADMIN_APPROVED', 'usr-admin', NOW(), 'ACTIVE',   TRUE, TRUE, TRUE,  'ACTIVE', NOW(), NOW()),
                ('gr-a-invalid',    'sch-alpha', 'gp-a-invalid',  'sp-a-2', 'GUARDIAN', FALSE, 'ADMIN_APPROVED', 'usr-admin', NOW(), 'ACTIVE',   TRUE, TRUE, TRUE,  'ACTIVE', NOW(), NOW()),
                ('gr-a-internal',   'sch-alpha', 'gp-a-internal', 'sp-a-2', 'GUARDIAN', FALSE, 'ADMIN_APPROVED', 'usr-admin', NOW(), 'ACTIVE',   TRUE, TRUE, TRUE,  'ACTIVE', NOW(), NOW()),
                ('gr-a-otp-only',   'sch-alpha', 'gp-a-otp-only', 'sp-a-2', 'GUARDIAN', FALSE, 'OTP_VERIFIED',   NULL,        NULL,  'ACTIVE',   TRUE, TRUE, TRUE,  'ACTIVE', NOW(), NOW()),
                ('gr-a-revoked',    'sch-alpha', 'gp-a-revoked',  'sp-a-1', 'GUARDIAN', FALSE, 'REVOKED',        'usr-admin', NOW(), 'ACTIVE',   TRUE, TRUE, TRUE,  'ACTIVE', NOW(), NOW()),
                ('gr-a-inactive',   'sch-alpha', 'gp-a-inactive', 'sp-a-2', 'GUARDIAN', FALSE, 'ADMIN_APPROVED', 'usr-admin', NOW(), 'INACTIVE', TRUE, TRUE, TRUE,  'ACTIVE', NOW(), NOW()),
                ('gr-a-noperm',     'sch-alpha', 'gp-a-noperm',   'sp-a-2', 'GUARDIAN', FALSE, 'ADMIN_APPROVED', 'usr-admin', NOW(), 'ACTIVE',   TRUE, TRUE, TRUE,  'ACTIVE', NOW(), NOW()),
                ('gr-a-noatt',      'sch-alpha', 'gp-a-noatt',    'sp-a-2', 'GUARDIAN', FALSE, 'ADMIN_APPROVED', 'usr-admin', NOW(), 'ACTIVE',   TRUE, TRUE, TRUE,  'ACTIVE', NOW(), NOW()),
                ('gr-a-nopay',      'sch-alpha', 'gp-a-nopay',    'sp-a-2', 'GUARDIAN', FALSE, 'ADMIN_APPROVED', 'usr-admin', NOW(), 'ACTIVE',   TRUE, TRUE, FALSE, 'ACTIVE', NOW(), NOW()),
                ('gr-a-admnover',   'sch-alpha', 'gp-a-admnover', 'sp-a-2', 'GUARDIAN', FALSE, 'ADMIN_APPROVED', 'usr-admin', NOW(), 'ACTIVE',   TRUE, TRUE, TRUE,  'ACTIVE', NOW(), NOW()),
                -- Beta & NoSet schools
                ('gr-b-verified',   'sch-beta',  'gp-b-verified', 'sp-b-1', 'GUARDIAN', TRUE,  'ADMIN_APPROVED', 'usr-b-adm', NOW(), 'ACTIVE',   TRUE, TRUE, TRUE,  'ACTIVE', NOW(), NOW()),
                ('gr-ns-verified',  'sch-noset', 'gp-ns-verified','sp-ns-1','GUARDIAN', TRUE,  'ADMIN_APPROVED', 'usr-n-adm', NOW(), 'ACTIVE',   TRUE, TRUE, TRUE,  'ACTIVE', NOW(), NOW());

            -- Permissions
            INSERT INTO guardian_permissions (id, school_id, guardian_relationship_id, permission_code, granted_at, revoked_at, created_at, updated_at) VALUES
                ('gpm-1',  'sch-alpha', 'gr-a-verified-1', 'RECEIVE_NOTIFICATIONS', NOW(), NULL,  NOW(), NOW()),
                ('gpm-2',  'sch-alpha', 'gr-a-verified-1', 'VIEW_ATTENDANCE',       NOW(), NULL,  NOW(), NOW()),
                ('gpm-3',  'sch-alpha', 'gr-a-verified-1', 'VIEW_FEES',             NOW(), NULL,  NOW(), NOW()),
                ('gpm-4',  'sch-alpha', 'gr-a-verified-2', 'RECEIVE_NOTIFICATIONS', NOW(), NULL,  NOW(), NOW()),
                ('gpm-5',  'sch-alpha', 'gr-a-verified-2', 'VIEW_ATTENDANCE',       NOW(), NULL,  NOW(), NOW()),
                ('gpm-6',  'sch-alpha', 'gr-a-verified-2', 'VIEW_FEES',             NOW(), NULL,  NOW(), NOW()),
                ('gpm-7',  'sch-alpha', 'gr-a-noacct-1',   'RECEIVE_NOTIFICATIONS', NOW(), NULL,  NOW(), NOW()),
                ('gpm-8',  'sch-alpha', 'gr-a-noacct-1',   'VIEW_ATTENDANCE',       NOW(), NULL,  NOW(), NOW()),
                ('gpm-9',  'sch-alpha', 'gr-a-noacct-1',   'VIEW_FEES',             NOW(), NULL,  NOW(), NOW()),
                ('gpm-10', 'sch-alpha', 'gr-a-dup-1',      'RECEIVE_NOTIFICATIONS', NOW(), NULL,  NOW(), NOW()),
                ('gpm-11', 'sch-alpha', 'gr-a-dup-1',      'VIEW_ATTENDANCE',       NOW(), NULL,  NOW(), NOW()),
                ('gpm-12', 'sch-alpha', 'gr-a-missing',    'RECEIVE_NOTIFICATIONS', NOW(), NULL,  NOW(), NOW()),
                ('gpm-13', 'sch-alpha', 'gr-a-missing',    'VIEW_ATTENDANCE',       NOW(), NULL,  NOW(), NOW()),
                ('gpm-14', 'sch-alpha', 'gr-a-invalid',    'RECEIVE_NOTIFICATIONS', NOW(), NULL,  NOW(), NOW()),
                ('gpm-15', 'sch-alpha', 'gr-a-invalid',    'VIEW_ATTENDANCE',       NOW(), NULL,  NOW(), NOW()),
                ('gpm-16', 'sch-alpha', 'gr-a-internal',   'RECEIVE_NOTIFICATIONS', NOW(), NULL,  NOW(), NOW()),
                ('gpm-17', 'sch-alpha', 'gr-a-internal',   'VIEW_ATTENDANCE',       NOW(), NULL,  NOW(), NOW()),
                ('gpm-18', 'sch-alpha', 'gr-a-otp-only',   'RECEIVE_NOTIFICATIONS', NOW(), NULL,  NOW(), NOW()),
                ('gpm-19', 'sch-alpha', 'gr-a-otp-only',   'VIEW_ATTENDANCE',       NOW(), NULL,  NOW(), NOW()),
                -- Revoked RECEIVE_NOTIFICATIONS on gp-a-noperm
                ('gpm-20', 'sch-alpha', 'gr-a-noperm',     'RECEIVE_NOTIFICATIONS', NOW(), NOW(), NOW(), NOW()),
                ('gpm-21', 'sch-alpha', 'gr-a-noperm',     'VIEW_ATTENDANCE',       NOW(), NULL,  NOW(), NOW()),
                -- Missing VIEW_ATTENDANCE on gp-a-noatt
                ('gpm-22', 'sch-alpha', 'gr-a-noatt',      'RECEIVE_NOTIFICATIONS', NOW(), NULL,  NOW(), NOW()),
                ('gpm-23', 'sch-alpha', 'gr-a-noatt',      'VIEW_FEES',             NOW(), NULL,  NOW(), NOW()),
                -- NO_PAYER restriction on gp-a-nopay
                ('gpm-24', 'sch-alpha', 'gr-a-nopay',      'RECEIVE_NOTIFICATIONS', NOW(), NULL,  NOW(), NOW()),
                ('gpm-25', 'sch-alpha', 'gr-a-nopay',      'VIEW_FEES',             NOW(), NULL,  NOW(), NOW()),
                ('gpm-26', 'sch-alpha', 'gr-a-nopay',      'NO_PAYER',              NOW(), NULL,  NOW(), NOW()),
                -- Beta & NoSet
                ('gpm-27', 'sch-beta',  'gr-b-verified',   'RECEIVE_NOTIFICATIONS', NOW(), NULL,  NOW(), NOW()),
                ('gpm-28', 'sch-beta',  'gr-b-verified',   'VIEW_ATTENDANCE',       NOW(), NULL,  NOW(), NOW()),
                ('gpm-29', 'sch-noset', 'gr-ns-verified',  'RECEIVE_NOTIFICATIONS', NOW(), NULL,  NOW(), NOW()),
                ('gpm-30', 'sch-noset', 'gr-ns-verified',  'VIEW_ATTENDANCE',       NOW(), NULL,  NOW(), NOW()),
                ('gpm-31', 'sch-alpha', 'gr-a-admnover',   'RECEIVE_NOTIFICATIONS', NOW(), NULL,  NOW(), NOW()),
                ('gpm-32', 'sch-alpha', 'gr-a-admnover',   'VIEW_ATTENDANCE',       NOW(), NULL,  NOW(), NOW());

            -- Dedicated email ownership verification records (Component 02D.1).
            -- Note: gp-a-admnover intentionally has ADMIN_APPROVED relationship but NO verified email record.
            INSERT INTO guardian_email_verifications (
                id, school_id, guardian_profile_id, user_id, normalized_email, status, verified_at, created_at, updated_at
            ) VALUES
                ('gev-a-verified',  'sch-alpha', 'gp-a-verified',  'usr-a-par-1',  'par1@example.com',     'VERIFIED', NOW(), NOW(), NOW()),
                ('gev-a-noacct',    'sch-alpha', 'gp-a-noacct',    NULL,           'noacct@example.com',   'VERIFIED', NOW(), NOW(), NOW()),
                ('gev-a-dup',       'sch-alpha', 'gp-a-dup',       NULL,           'par1@example.com',     'VERIFIED', NOW(), NOW(), NOW()),
                ('gev-a-nopay',     'sch-alpha', 'gp-a-nopay',     NULL,           'nopay@example.com',    'VERIFIED', NOW(), NOW(), NOW()),
                ('gev-b-verified',  'sch-beta',  'gp-b-verified',  'usr-b-par-1',  'bparent@example.com',  'VERIFIED', NOW(), NOW(), NOW()),
                ('gev-ns-verified', 'sch-noset', 'gp-ns-verified', 'usr-ns-par-1', 'nsparent@example.com', 'VERIFIED', NOW(), NOW(), NOW());

            -- Conflicting active legacy StudentGuardian row for revoked modern guardian usr-a-par-rev
            INSERT INTO student_guardians (
                id, school_id, guardian_user_id, student_id, relationship_type,
                is_primary_guardian, has_pickup_permission, is_financial_payer, access_status, created_at, updated_at
            ) VALUES
                ('sg-a-conflict', 'sch-alpha', 'usr-a-par-rev', 'sp-a-1', 'GUARDIAN', TRUE, TRUE, TRUE, 'ACTIVE', NOW(), NOW());
            """
        )
    finally:
        await conn.close()

    rls_engine = create_async_engine(rls_sa_url, poolclass=NullPool)
    rls_sm = async_sessionmaker(bind=rls_engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)

    try:
        yield {
            "test_pg_url": test_pg_url,
            "rls_sm": rls_sm,
            "alpha_uuid": uuid.uuid5(uuid.NAMESPACE_DNS, "sch-alpha"),
            "beta_uuid": uuid.uuid5(uuid.NAMESPACE_DNS, "sch-beta"),
            "noset_uuid": uuid.uuid5(uuid.NAMESPACE_DNS, "sch-noset"),
        }
    finally:
        await rls_engine.dispose()
        drop_conn = await asyncpg.connect(admin_url)
        try:
            await drop_conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = $1 AND pid <> pg_backend_pid()",
                db_name,
            )
            await drop_conn.execute(f'DROP DATABASE IF EXISTS "{db_name}"')
            await drop_conn.execute(f'DROP ROLE IF EXISTS "{rls_role}"')
        finally:
            await drop_conn.close()


@pytest.mark.asyncio
async def test_valid_multiple_accountless_dedup_and_legacy_conflict(pg_env):
    tokens = bind_tenant_context(pg_env["alpha_uuid"], "sch-alpha")
    try:
        async with pg_env["rls_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, pg_env["alpha_uuid"], "sch-alpha", bypass_rls=False)
                res = await NotificationRecipientResolver.resolve_recipients(
                    session=session,
                    school_id="sch-alpha",
                    student_id="sp-a-1",
                    event_type="ATTENDANCE_ABSENT",
                    channel="EMAIL",
                )

                # Eligible: gp-a-verified (normalized par1@example.com) + gp-a-noacct (no portal account)
                # gp-a-dup deduplicated (same par1@example.com)
                emails = sorted(r.authorized_destination for r in res.eligible_recipients)
                assert emails == ["noacct@example.com", "par1@example.com"]
                assert any(r.recipient_user_id is None and r.guardian_profile_id == "gp-a-noacct" for r in res.eligible_recipients)

                # PII safety: raw email must not appear in repr/str
                for rec in res.eligible_recipients:
                    assert "@" not in repr(rec)
                    assert "@" not in str(rec)

                # Conflicting modern/legacy: usr-a-par-rev is revoked in GuardianRelationship;
                # active StudentGuardian and student_profiles.parent_id MUST be blocked!
                assert all(r.recipient_user_id != "usr-a-par-rev" for r in res.eligible_recipients)
                legacy_blocked = [
                    r for r in res.excluded_recipients
                    if r.recipient_user_id == "usr-a-par-rev"
                    and r.authorization_source in (AuthorizationSource.STUDENT_GUARDIAN, AuthorizationSource.LEGACY_PARENT_ID)
                ]
                assert len(legacy_blocked) == 2
                assert all(r.suppression_reason == "LEGACY_BYPASS_BLOCKED" for r in legacy_blocked)
    finally:
        reset_tenant_context(tokens)


@pytest.mark.asyncio
async def test_email_validation_ownership_permissions_and_inactive_states(pg_env):
    tokens = bind_tenant_context(pg_env["alpha_uuid"], "sch-alpha")
    try:
        async with pg_env["rls_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, pg_env["alpha_uuid"], "sch-alpha", bypass_rls=False)

                res_att = await NotificationRecipientResolver.resolve_recipients(
                    session=session,
                    school_id="sch-alpha",
                    student_id="sp-a-2",
                    event_type="ATTENDANCE_ABSENT",
                    channel="EMAIL",
                )
                assert [r.authorized_destination for r in res_att.eligible_recipients] == ["par1@example.com"]

                suppressed_by_gp = {r.guardian_profile_id: r.suppression_reason for r in res_att.suppressed_recipients}
                excluded_by_gp = {r.guardian_profile_id: r.suppression_reason for r in res_att.excluded_recipients}

                assert suppressed_by_gp["gp-a-missing"] == "EMAIL_MISSING"
                assert suppressed_by_gp["gp-a-invalid"] == "EMAIL_INVALID"
                assert suppressed_by_gp["gp-a-internal"] == "EMAIL_SYNTHETIC_REJECTED"
                assert suppressed_by_gp["gp-a-otp-only"] == "EMAIL_NOT_VERIFIED"
                assert suppressed_by_gp["gp-a-admnover"] == "EMAIL_NOT_VERIFIED"
                assert suppressed_by_gp["gp-a-noperm"] == "NOTIFICATION_PERMISSION_REVOKED"
                assert suppressed_by_gp["gp-a-noatt"] == "MISSING_ATTENDANCE_PERMISSION"
                assert excluded_by_gp["gp-a-inactive"] == "GUARDIAN_RELATIONSHIP_INACTIVE"

                # Fee event: gp-a-nopay has VIEW_FEES but NO_PAYER + is_financial_payer=False -> suppressed
                res_fee = await NotificationRecipientResolver.resolve_recipients(
                    session=session,
                    school_id="sch-alpha",
                    student_id="sp-a-2",
                    event_type="FEE_REMINDER",
                    channel="EMAIL",
                )
                fee_suppressed_by_gp = {r.guardian_profile_id: r.suppression_reason for r in res_fee.suppressed_recipients}
                assert fee_suppressed_by_gp["gp-a-nopay"] == "FINANCIAL_PAYER_RESTRICTED"
    finally:
        reset_tenant_context(tokens)


@pytest.mark.asyncio
async def test_preferences_multi_ward_and_disabled_school_settings(pg_env):
    # 1. Missing school_notification_settings must NOT enable email
    tokens_ns = bind_tenant_context(pg_env["noset_uuid"], "sch-noset")
    try:
        async with pg_env["rls_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, pg_env["noset_uuid"], "sch-noset", bypass_rls=False)
                res_ns = await NotificationRecipientResolver.resolve_recipients(
                    session=session,
                    school_id="sch-noset",
                    student_id="sp-ns-1",
                    event_type="ATTENDANCE_ABSENT",
                    channel="EMAIL",
                )
                assert res_ns.eligible_recipients == []
                assert any(r.suppression_reason == "SCHOOL_SETTINGS_MISSING" for r in res_ns.suppressed_recipients)
    finally:
        reset_tenant_context(tokens_ns)

    # 2. Student-specific opt-out on sp-a-1 does NOT disable sp-a-2 for same parent (multi-ward)
    tokens_a = bind_tenant_context(pg_env["alpha_uuid"], "sch-alpha")
    try:
        async with pg_env["rls_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, pg_env["alpha_uuid"], "sch-alpha", bypass_rls=False)
                session.add(
                    NotificationPreference(
                        id="npref-a-ward1-optout",
                        school_id="sch-alpha",
                        recipient_user_id="usr-a-par-1",
                        student_id="sp-a-1",
                        event_type="ATTENDANCE_ABSENT",
                        channel=NotificationChannel.EMAIL.value,
                        is_enabled=False,
                    )
                )
                await session.flush()

                res_w1 = await NotificationRecipientResolver.resolve_recipients(
                    session=session,
                    school_id="sch-alpha",
                    student_id="sp-a-1",
                    event_type="ATTENDANCE_ABSENT",
                    channel="EMAIL",
                )
                assert "par1@example.com" not in [r.authorized_destination for r in res_w1.eligible_recipients]
                assert any(
                    r.guardian_profile_id == "gp-a-verified"
                    and r.suppression_reason == "RECIPIENT_PREFERENCE_DISABLED"
                    for r in res_w1.suppressed_recipients
                )

                res_w2 = await NotificationRecipientResolver.resolve_recipients(
                    session=session,
                    school_id="sch-alpha",
                    student_id="sp-a-2",
                    event_type="ATTENDANCE_ABSENT",
                    channel="EMAIL",
                )
                assert [r.authorized_destination for r in res_w2.eligible_recipients] == ["par1@example.com"]
                await session.rollback()

        # 3. Disabled school email setting suppresses all recipients
        async with pg_env["rls_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, pg_env["alpha_uuid"], "sch-alpha", bypass_rls=False)
                setting = await session.get(SchoolNotificationSetting, "sns-alpha")
                assert setting is not None
                setting.email_enabled = False
                await session.flush()

                res_disabled = await NotificationRecipientResolver.resolve_recipients(
                    session=session,
                    school_id="sch-alpha",
                    student_id="sp-a-2",
                    event_type="ATTENDANCE_ABSENT",
                    channel="EMAIL",
                )
                assert res_disabled.eligible_recipients == []
                assert any(r.suppression_reason == "SCHOOL_CHANNEL_DISABLED" for r in res_disabled.suppressed_recipients)
                await session.rollback()
    finally:
        reset_tenant_context(tokens_a)


@pytest.mark.asyncio
async def test_cross_school_and_missing_tenant_context_rejected(pg_env):
    # 1. Missing tenant context rejected (never falls back to sch-main)
    async with pg_env["rls_sm"]() as session:
        await apply_pg_tenant_gucs(session, None, None, bypass_rls=False)
        with pytest.raises(ValueError, match="Missing active tenant context"):
            await NotificationRecipientResolver.resolve_recipients(
                session=session,
                school_id="sch-alpha",
                student_id="sp-a-1",
                event_type="ATTENDANCE_ABSENT",
                channel="EMAIL",
            )

    # 2. Cross-school school_id mismatch rejected
    tokens_a = bind_tenant_context(pg_env["alpha_uuid"], "sch-alpha")
    try:
        async with pg_env["rls_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, pg_env["alpha_uuid"], "sch-alpha", bypass_rls=False)
                with pytest.raises(ValueError, match="Cross-tenant recipient resolution rejected"):
                    await NotificationRecipientResolver.resolve_recipients(
                        session=session,
                        school_id="sch-beta",
                        student_id="sp-b-1",
                        event_type="ATTENDANCE_ABSENT",
                        channel="EMAIL",
                    )

                # 3. Same-school context querying another school's student_id -> excluded via RLS (STUDENT_NOT_FOUND)
                res_cross_stu = await NotificationRecipientResolver.resolve_recipients(
                    session=session,
                    school_id="sch-alpha",
                    student_id="sp-b-1",
                    event_type="ATTENDANCE_ABSENT",
                    channel="EMAIL",
                )
                assert res_cross_stu.eligible_recipients == []
                assert len(res_cross_stu.excluded_recipients) == 1
                assert res_cross_stu.excluded_recipients[0].suppression_reason == "STUDENT_NOT_FOUND"
    finally:
        reset_tenant_context(tokens_a)
