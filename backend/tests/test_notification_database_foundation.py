import asyncio
from datetime import date, datetime, timezone
import os
import uuid

import asyncpg
import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.tenant_context import (
    bind_tenant_context,
    register_tenant_listeners,
    reset_tenant_context,
)
from app.db.session import apply_pg_tenant_gucs
import importlib

mig_013 = importlib.import_module("app.db.migrations.013_notification_database_foundation")

from app.models.notifications import (
    DeliveryStatus,
    Notification,
    NotificationChannel,
    NotificationDelivery,
    NotificationOutbox,
    NotificationPreference,
    NotificationStatus,
    NotificationTemplate,
    OutboxStatus,
    RecipientType,
    SchoolNotificationSetting,
    SchoolSenderIdentity,
    SenderVerificationStatus,
)

from notification_schema import add_notification_setting_columns

register_tenant_listeners()


def _base_admin_pg_url() -> str:
    raw = os.getenv("TEST_POSTGRES_ADMIN_URL") or os.getenv("DATABASE_URL") or (
        "postgresql://postgres@localhost:5432/postgres"
    )
    url = raw.replace("postgresql+asyncpg://", "postgresql://")
    # Connect to 'postgres' maintenance DB to create/drop isolated test DB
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

CREATE TABLE fee_reminder_logs (
    id VARCHAR(50) PRIMARY KEY,
    tenant_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
    ledger_id VARCHAR(50) NOT NULL,
    student_id VARCHAR(64) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
    recipient_phone VARCHAR(20) NOT NULL,
    recipient_name VARCHAR(150),
    notified_balance NUMERIC(12, 2) NOT NULL,
    channel VARCHAR(20) NOT NULL DEFAULT 'SMS',
    message_body TEXT NOT NULL,
    delivery_status VARCHAR(30) NOT NULL DEFAULT 'SENT',
    sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""


@pytest_asyncio.fixture(scope="module")
async def pg_env():
    admin_url = _base_admin_pg_url()
    suffix = uuid.uuid4().hex[:10]
    db_name = f"sms_test_notif_02a_{suffix}"
    rls_role = f"sms_notif_rls_{suffix}"
    rls_password = f"RlsPass_{suffix}!"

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

    conn = await asyncpg.connect(test_pg_url)
    try:
        await conn.execute(PREREQ_DDL)
        # Seed two schools, users, students, guardians (including accountless guardian), and existing fee_reminder_logs
        await conn.execute(
            """
            INSERT INTO schools (id, name, code, state, district) VALUES
                ('sch-alpha', 'Alpha Academy', 'ALPHA', 'KA', 'BLR'),
                ('sch-beta',  'Beta High',     'BETA',  'MH', 'MUM');

            INSERT INTO users (id, school_id, user_type, name, email, password_hash) VALUES
                ('usr-a-admin',   'sch-alpha', 'admin',   'Alpha Admin',   'admin@alpha.edu',  'hash'),
                ('usr-a-parent',  'sch-alpha', 'parent',  'Alpha Parent',  'parent@alpha.edu', 'hash'),
                ('usr-a-student', 'sch-alpha', 'student', 'Alpha Student', 'stu@alpha.edu',    'hash'),
                ('usr-b-admin',   'sch-beta',  'admin',   'Beta Admin',    'admin@beta.edu',   'hash'),
                ('usr-b-parent',  'sch-beta',  'parent',  'Beta Parent',   'parent@beta.edu',  'hash'),
                ('usr-b-student', 'sch-beta',  'student', 'Beta Student',  'stu@beta.edu',     'hash');

            INSERT INTO student_profiles (id, school_id, user_id, admission_number, full_name, parent_id) VALUES
                ('sp-alpha-1', 'sch-alpha', 'usr-a-student', 'ADM-A-001', 'Aarav Alpha', 'usr-a-parent'),
                ('sp-beta-1',  'sch-beta',  'usr-b-student', 'ADM-B-001', 'Bhavya Beta', 'usr-b-parent');

            INSERT INTO guardian_profiles (id, school_id, user_id, display_name, relationship_contact_email, relationship_contact_phone) VALUES
                ('gp-alpha-noacct', 'sch-alpha', NULL,           'Accountless Guardian A', 'nologin-a@example.com', '+919000000001'),
                ('gp-alpha-acct',   'sch-alpha', 'usr-a-parent', 'Portal Guardian A',      'parent@alpha.edu',      '+919000000002'),
                ('gp-beta-1',       'sch-beta',  'usr-b-parent', 'Portal Guardian B',      'parent@beta.edu',       '+919000000003');

            INSERT INTO fee_reminder_logs (id, tenant_id, ledger_id, student_id, recipient_phone, recipient_name, notified_balance, message_body) VALUES
                ('frl-existing-1', 'sch-alpha', 'led-1', 'sp-alpha-1', '+919000000002', 'Portal Guardian A', 5000.00, 'Fee reminder');
            """
        )
    finally:
        await conn.close()

    # Execute Migration 013 twice to verify idempotency and existing data preservation
    await mig_013.run_migration(database_url=test_pg_url)
    await mig_013.run_migration(database_url=test_pg_url)
    await add_notification_setting_columns(test_pg_url)

    outbox_migration = importlib.import_module("app.db.migrations.018_outbox_processing")
    outbox_migration_engine = create_async_engine(test_pg_url.replace("postgresql://", "postgresql+asyncpg://", 1))
    try:
        async with AsyncSession(outbox_migration_engine) as migration_session, migration_session.begin():
            await outbox_migration.upgrade(migration_session)
            await importlib.import_module("app.db.migrations.022_ses_sender_bindings").upgrade(migration_session)
    finally:
        await outbox_migration_engine.dispose()

    # Grant DML privileges to the NOBYPASSRLS application role
    conn = await asyncpg.connect(test_pg_url)
    try:
        await conn.execute(f'GRANT USAGE ON SCHEMA public TO "{rls_role}";')
        await conn.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO "{rls_role}";')
    finally:
        await conn.close()

    admin_engine = create_async_engine(test_sa_url, poolclass=NullPool)
    rls_engine = create_async_engine(rls_sa_url, poolclass=NullPool)
    admin_sm = async_sessionmaker(bind=admin_engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    rls_sm = async_sessionmaker(bind=rls_engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)

    try:
        yield {
            "test_pg_url": test_pg_url,
            "rls_pg_url": rls_pg_url,
            "admin_sm": admin_sm,
            "rls_sm": rls_sm,
            "rls_role": rls_role,
            "alpha_tenant_uuid": uuid.uuid5(uuid.NAMESPACE_DNS, "sch-alpha"),
            "beta_tenant_uuid": uuid.uuid5(uuid.NAMESPACE_DNS, "sch-beta"),
        }
    finally:
        await admin_engine.dispose()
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
async def test_migration_preserves_existing_data_and_schema(pg_env):
    conn = await asyncpg.connect(pg_env["test_pg_url"])
    try:
        tables = await conn.fetch(
            """
            SELECT tablename, rowsecurity
            FROM pg_tables
            WHERE schemaname = 'public'
              AND tablename IN (
                'school_notification_settings',
                'school_sender_identities',
                'notification_templates',
                'notification_preferences',
                'notification_outbox',
                'notifications',
                'notification_deliveries',
                'fee_reminder_logs'
              )
            ORDER BY tablename;
            """
        )
        by_name = {r["tablename"]: r["rowsecurity"] for r in tables}
        assert set(by_name.keys()) == {
            "school_notification_settings",
            "school_sender_identities",
            "notification_templates",
            "notification_preferences",
            "notification_outbox",
            "notifications",
            "notification_deliveries",
            "fee_reminder_logs",
        }
        for tbl in (
            "school_notification_settings",
            "school_sender_identities",
            "notification_templates",
            "notification_preferences",
            "notification_outbox",
            "notifications",
            "notification_deliveries",
        ):
            assert by_name[tbl] is True

        # Verify FORCE ROW LEVEL SECURITY (relforcerowsecurity = true)
        rls_flags = await conn.fetch(
            """
            SELECT relname, relrowsecurity, relforcerowsecurity
            FROM pg_class
            WHERE relname = ANY($1::text[]);
            """,
            [
                "school_notification_settings",
                "school_sender_identities",
                "notification_templates",
                "notification_preferences",
                "notification_outbox",
                "notifications",
                "notification_deliveries",
            ],
        )
        assert len(rls_flags) == 7
        for r in rls_flags:
            assert r["relrowsecurity"] is True
            assert r["relforcerowsecurity"] is True

        # Existing fee_reminder_logs row preserved untouched
        frl = await conn.fetchrow("SELECT * FROM fee_reminder_logs WHERE id = 'frl-existing-1'")
        assert frl is not None
        assert frl["tenant_id"] == "sch-alpha"
        assert float(frl["notified_balance"]) == 5000.00
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_model_creation_lifecycle_and_accountless_guardian(pg_env):
    tokens = bind_tenant_context(pg_env["alpha_tenant_uuid"], "sch-alpha")
    try:
        async with pg_env["rls_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, pg_env["alpha_tenant_uuid"], "sch-alpha", bypass_rls=False)

                setting = SchoolNotificationSetting(
                    school_id="sch-alpha",
                    email_enabled=True,
                    attendance_alerts_enabled=True,
                    updated_by_user_id="usr-a-admin",
                )
                sender = SchoolSenderIdentity(
                    school_id="sch-alpha",
                    channel=NotificationChannel.EMAIL.value,
                    display_name="Alpha Academy Office",
                    from_email="noreply@alpha.edu",
                    verification_status=SenderVerificationStatus.VERIFIED.value,
                    is_default=True,
                    is_active=True,
                    created_by_user_id="usr-a-admin",
                )
                template = NotificationTemplate(
                    school_id="sch-alpha",
                    code="FEE_REMINDER",
                    name="Fee Reminder Email",
                    event_type="FEE_REMINDER",
                    channel=NotificationChannel.EMAIL.value,
                    subject_template="Fee Due for {{student_name}}",
                    body_text_template="Please clear balance {{balance}}.",
                    created_by_user_id="usr-a-admin",
                )
                pref_guardian_noacct = NotificationPreference(
                    school_id="sch-alpha",
                    guardian_profile_id="gp-alpha-noacct",
                    student_id="sp-alpha-1",
                    event_type="ATTENDANCE_ABSENT",
                    channel=NotificationChannel.EMAIL.value,
                    is_enabled=True,
                )
                outbox = NotificationOutbox(
                    school_id="sch-alpha",
                    event_type="ATTENDANCE_ABSENT",
                    aggregate_type="student_attendance_record",
                    aggregate_id="att-1",
                    idempotency_key="att:sp-alpha-1:2026-12-08",
                    payload_json={"student_id": "sp-alpha-1"},
                    status=OutboxStatus.PROCESSED.value,
                    created_by_user_id="usr-a-admin",
                )
                session.add_all([setting, sender, template, pref_guardian_noacct, outbox])
                await session.flush()

                notif = Notification(
                    school_id="sch-alpha",
                    outbox_id=outbox.id,
                    template_id=template.id,
                    event_type="ATTENDANCE_ABSENT",
                    recipient_type=RecipientType.GUARDIAN_PROFILE.value,
                    recipient_user_id=None,  # Accountless guardian!
                    guardian_profile_id="gp-alpha-noacct",
                    student_id="sp-alpha-1",
                    recipient_contact_snapshot="nologin-a@example.com",
                    idempotency_key="ntf:att:sp-alpha-1:gp-alpha-noacct:2026-12-08",
                    subject="Attendance Alert",
                    body_text="Your ward was marked ABSENT.",
                    status=NotificationStatus.ACCEPTED_BY_PROVIDER.value,
                )
                session.add(notif)
                await session.flush()

                # Attempt 1 failed, Attempt 2 delivered (legitimate sequential retries)
                d1 = NotificationDelivery(
                    school_id="sch-alpha",
                    notification_id=notif.id,
                    sender_identity_id=sender.id,
                    channel=NotificationChannel.EMAIL.value,
                    attempt_number=1,
                    idempotency_key=f"del:{notif.id}:email:1",
                    destination_address="nologin-a@example.com",
                    provider_name="stub",
                    status=DeliveryStatus.FAILED.value,
                    retry_count=1,
                    failed_at=datetime.now(timezone.utc),
                    error_code="TRANSIENT_TIMEOUT",
                )
                d2 = NotificationDelivery(
                    school_id="sch-alpha",
                    notification_id=notif.id,
                    sender_identity_id=sender.id,
                    channel=NotificationChannel.EMAIL.value,
                    attempt_number=2,
                    idempotency_key=f"del:{notif.id}:email:2",
                    destination_address="nologin-a@example.com",
                    provider_name="stub",
                    provider_message_id="msg-alpha-001",
                    status=DeliveryStatus.DELIVERED.value,
                    retry_count=1,
                    dispatched_at=datetime.now(timezone.utc),
                    delivered_at=datetime.now(timezone.utc),
                )
                session.add_all([d1, d2])
                await session.flush()

                # Verify PII is never leaked in repr()
                assert "nologin-a@example.com" not in repr(notif)
                assert "nologin-a@example.com" not in repr(d1)
                assert "noreply@alpha.edu" not in repr(sender)

                # Verify all 8 lifecycle states are accepted by DB CHECK constraint
                for idx, st in enumerate(
                    [
                        "PENDING",
                        "PROCESSING",
                        "ACCEPTED_BY_PROVIDER",
                        "DELIVERED",
                        "FAILED",
                        "SUPPRESSED",
                        "CANCELLED",
                        "UNKNOWN_OUTCOME",
                    ],
                    start=10,
                ):
                    n_st = Notification(
                        school_id="sch-alpha",
                        event_type="FEE_REMINDER",
                        recipient_type=RecipientType.USER.value,
                        recipient_user_id="usr-a-parent",
                        student_id="sp-alpha-1",
                        idempotency_key=f"ntf:state:{st}:{idx}",
                        body_text="State test",
                        status=st,
                    )
                    session.add(n_st)
                await session.flush()
    finally:
        reset_tenant_context(tokens)


@pytest.mark.asyncio
async def test_missing_or_invalid_tenant_context_rejected(pg_env):
    # Ensure no active tenant context and school_id=None / "" is rejected (never falls back to sch-main)
    async with pg_env["admin_sm"]() as session:
        bad_none = NotificationOutbox(
            school_id=None,  # type: ignore[arg-type]
            event_type="TEST",
            aggregate_type="test",
            aggregate_id="1",
            idempotency_key="missing-tenant-none",
        )
        session.add(bad_none)
        with pytest.raises(ValueError, match="Missing or invalid tenant context"):
            await session.flush()
        await session.rollback()

    async with pg_env["admin_sm"]() as session:
        bad_blank = NotificationOutbox(
            school_id="   ",
            event_type="TEST",
            aggregate_type="test",
            aggregate_id="1",
            idempotency_key="missing-tenant-blank",
        )
        session.add(bad_blank)
        with pytest.raises(ValueError, match="Missing or invalid tenant context"):
            await session.flush()
        await session.rollback()

    # DB-level RLS with NOBYPASSRLS role and NO app.current_school_id set must reject INSERT and return 0 rows
    async with pg_env["rls_sm"]() as session:
        async with session.begin():
            await apply_pg_tenant_gucs(session, None, None, bypass_rls=False)
            rows = (await session.execute(select(NotificationOutbox))).scalars().all()
            assert rows == []
            with pytest.raises(DBAPIError):
                await session.execute(
                    text(
                        "INSERT INTO notification_outbox (id, school_id, event_type, aggregate_type, aggregate_id, idempotency_key) "
                        "VALUES ('nout-no-guc', 'sch-alpha', 'TEST', 'test', '1', 'no-guc-key')"
                    )
                )


@pytest.mark.asyncio
async def test_foreign_key_and_cross_school_reference_rejection(pg_env):
    # 1. Invalid school_id FK rejected
    tokens = bind_tenant_context(pg_env["alpha_tenant_uuid"], "sch-nonexistent")
    try:
        async with pg_env["admin_sm"]() as session:
            async with session.begin():
                session.add(
                    NotificationOutbox(
                        school_id="sch-nonexistent",
                        event_type="TEST",
                        aggregate_type="test",
                        aggregate_id="1",
                        idempotency_key="bad-school-fk",
                    )
                )
                with pytest.raises(IntegrityError):
                    await session.flush()
    finally:
        reset_tenant_context(tokens)

    # 2. Seed a Beta outbox & Beta sender identity, then try cross-school FK reference from Alpha
    tokens_b = bind_tenant_context(pg_env["beta_tenant_uuid"], "sch-beta")
    try:
        async with pg_env["rls_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, pg_env["beta_tenant_uuid"], "sch-beta", bypass_rls=False)
                beta_outbox = NotificationOutbox(
                    id="nout-beta-ref-1",
                    school_id="sch-beta",
                    event_type="FEE_REMINDER",
                    aggregate_type="ledger",
                    aggregate_id="led-b-1",
                    idempotency_key="beta-ref-1",
                )
                beta_sender = SchoolSenderIdentity(
                    id="ssi-beta-ref-1",
                    school_id="sch-beta",
                    channel="EMAIL",
                    display_name="Beta Office",
                    from_email="noreply@beta.edu",
                )
                session.add_all([beta_outbox, beta_sender])
                await session.flush()
    finally:
        reset_tenant_context(tokens_b)

    # Cross-school composite FK (sch-alpha Notification referencing sch-beta outbox_id) -> IntegrityError
    tokens_a = bind_tenant_context(pg_env["alpha_tenant_uuid"], "sch-alpha")
    try:
        async with pg_env["admin_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, pg_env["alpha_tenant_uuid"], "sch-alpha", bypass_rls=False)
                session.add(
                    Notification(
                        school_id="sch-alpha",
                        outbox_id="nout-beta-ref-1",
                        event_type="FEE_REMINDER",
                        recipient_type="USER",
                        recipient_user_id="usr-a-parent",
                        idempotency_key="cross-school-outbox-1",
                        body_text="Cross school attempt",
                    )
                )
                with pytest.raises(IntegrityError):
                    await session.flush()

        # Cross-school guardian_profile_id (sch-alpha Notification referencing gp-beta-1) -> trigger IntegrityError
        async with pg_env["admin_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, pg_env["alpha_tenant_uuid"], "sch-alpha", bypass_rls=False)
                session.add(
                    Notification(
                        school_id="sch-alpha",
                        event_type="FEE_REMINDER",
                        recipient_type="GUARDIAN_PROFILE",
                        guardian_profile_id="gp-beta-1",
                        idempotency_key="cross-school-guardian-1",
                        body_text="Cross school guardian attempt",
                    )
                )
                with pytest.raises(IntegrityError):
                    await session.flush()

        # Cross-school student_id -> trigger IntegrityError
        async with pg_env["admin_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, pg_env["alpha_tenant_uuid"], "sch-alpha", bypass_rls=False)
                session.add(
                    Notification(
                        school_id="sch-alpha",
                        event_type="FEE_REMINDER",
                        recipient_type="USER",
                        recipient_user_id="usr-a-parent",
                        student_id="sp-beta-1",
                        idempotency_key="cross-school-student-1",
                        body_text="Cross school student attempt",
                    )
                )
                with pytest.raises(IntegrityError):
                    await session.flush()
    finally:
        reset_tenant_context(tokens_a)


@pytest.mark.asyncio
async def test_rls_enforcement_and_school_immutability_with_app_role(pg_env):
    # Connect as NOBYPASSRLS role bound to sch-beta
    tokens_b = bind_tenant_context(pg_env["beta_tenant_uuid"], "sch-beta")
    try:
        async with pg_env["rls_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, pg_env["beta_tenant_uuid"], "sch-beta", bypass_rls=False)

                # Beta must NOT see any sch-alpha notifications or outbox rows
                alpha_rows = (
                    await session.execute(
                        text("SELECT id FROM notifications WHERE school_id = 'sch-alpha'")
                    )
                ).fetchall()
                assert alpha_rows == []

                beta_rows = (
                    await session.execute(select(NotificationOutbox))
                ).scalars().all()
                assert all(r.school_id == "sch-beta" for r in beta_rows)

                # Beta cannot INSERT a row claiming school_id = 'sch-alpha' (RLS WITH CHECK blocks it)
                with pytest.raises(DBAPIError):
                    await session.execute(
                        text(
                            "INSERT INTO notification_outbox (id, school_id, event_type, aggregate_type, aggregate_id, idempotency_key) "
                            "VALUES ('nout-rls-forged', 'sch-alpha', 'TEST', 'test', '1', 'rls-forged-1')"
                        )
                    )

        # Verify school_id immutability on UPDATE (both ORM and raw SQL trigger)
        async with pg_env["rls_sm"]() as session:
            await apply_pg_tenant_gucs(session, pg_env["beta_tenant_uuid"], "sch-beta", bypass_rls=False)
            row = (
                await session.execute(
                    select(NotificationOutbox).where(NotificationOutbox.id == "nout-beta-ref-1")
                )
            ).scalar_one()
            row.school_id = "sch-alpha"
            with pytest.raises(ValueError, match="school_id is immutable"):
                await session.flush()
            await session.rollback()

        # Raw SQL bypass of ORM attempting UPDATE school_id -> rejected by DB trigger (with bypass_rls=true)
        async with pg_env["admin_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, None, None, bypass_rls=True)
                with pytest.raises(DBAPIError):
                    await session.execute(
                        text("UPDATE notification_outbox SET school_id = 'sch-alpha' WHERE id = 'nout-beta-ref-1'")
                    )
    finally:
        reset_tenant_context(tokens_b)


@pytest.mark.asyncio
async def test_duplicate_event_prevention_and_concurrent_insertions(pg_env):
    # 1. Duplicate idempotency_key in same school rejected, while different school or separate reminder key allowed
    tokens_a = bind_tenant_context(pg_env["alpha_tenant_uuid"], "sch-alpha")
    try:
        async with pg_env["rls_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, pg_env["alpha_tenant_uuid"], "sch-alpha", bypass_rls=False)
                session.add(
                    NotificationOutbox(
                        school_id="sch-alpha",
                        event_type="FEE_REMINDER",
                        aggregate_type="student_fee_ledger",
                        aggregate_id="led-100",
                        idempotency_key="fee:led-100:2026-12",
                    )
                )
                await session.flush()

        # Legitimate separate reminder for next cycle succeeds
        async with pg_env["rls_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, pg_env["alpha_tenant_uuid"], "sch-alpha", bypass_rls=False)
                session.add(
                    NotificationOutbox(
                        school_id="sch-alpha",
                        event_type="FEE_REMINDER",
                        aggregate_type="student_fee_ledger",
                        aggregate_id="led-100",
                        idempotency_key="fee:led-100:2027-01",
                    )
                )
                await session.flush()

        # Sequential duplicate rejected
        async with pg_env["rls_sm"]() as session:
            async with session.begin():
                await apply_pg_tenant_gucs(session, pg_env["alpha_tenant_uuid"], "sch-alpha", bypass_rls=False)
                session.add(
                    NotificationOutbox(
                        school_id="sch-alpha",
                        event_type="FEE_REMINDER",
                        aggregate_type="student_fee_ledger",
                        aggregate_id="led-100",
                        idempotency_key="fee:led-100:2026-12",
                    )
                )
                with pytest.raises(IntegrityError):
                    await session.flush()
    finally:
        reset_tenant_context(tokens_a)

    # 2. Concurrent duplicate insertion across two independent PostgreSQL connections
    shared_key = f"concurrent-outbox-{uuid.uuid4().hex[:8]}"

    async def _attempt_insert(worker_num: int):
        conn = await asyncpg.connect(pg_env["rls_pg_url"])
        try:
            async with conn.transaction():
                await conn.execute("SELECT set_config('app.current_school_id', 'sch-alpha', true)")
                await conn.execute(
                    """
                    INSERT INTO notification_outbox (
                        id, school_id, event_type, aggregate_type, aggregate_id, idempotency_key
                    ) VALUES ($1, 'sch-alpha', 'PAYMENT_CONFIRMED', 'fee_payment', 'pay-1', $2)
                    """,
                    f"nout-conc-{worker_num}-{uuid.uuid4().hex[:6]}",
                    shared_key,
                )
            return "OK"
        except asyncpg.UniqueViolationError:
            return "UNIQUE_VIOLATION"
        finally:
            await conn.close()

    results = await asyncio.gather(_attempt_insert(1), _attempt_insert(2))
    assert sorted(results) == ["OK", "UNIQUE_VIOLATION"]
