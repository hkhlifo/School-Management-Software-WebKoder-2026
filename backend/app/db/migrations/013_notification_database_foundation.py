"""
Migration 013: Notification Database Foundation (Component 02A).

Creates the 7 multi-tenant notification foundation tables:
  1. school_notification_settings
  2. school_sender_identities
  3. notification_templates
  4. notification_preferences
  5. notification_outbox
  6. notifications
  7. notification_deliveries

Security & integrity invariants:
  - Operational tenant identifier is `school_id` (VARCHAR(50) -> schools.id) with NO default.
  - Composite foreign keys enforce same-school ownership across notification tables.
  - Triggers enforce same-school ownership against users, student_profiles, and guardian_profiles,
    and prevent `school_id` mutation on UPDATE.
  - PostgreSQL Row Level Security (ENABLE + FORCE ROW LEVEL SECURITY) is applied to every table
    using the repository's existing GUC convention (`app.bypass_rls` and `app.current_school_id`).
  - Preserves all existing tables and data (including `fee_reminder_logs`).
"""

import asyncio
import os
from typing import Optional
import asyncpg

DEFAULT_DATABASE_URL = "postgresql://postgres@localhost:5432/sms_db"

NOTIFICATION_TABLES = [
    "school_notification_settings",
    "school_sender_identities",
    "notification_templates",
    "notification_preferences",
    "notification_outbox",
    "notifications",
    "notification_deliveries",
]

DDL_STATEMENTS = [
    # 1. school_notification_settings
    """
    CREATE TABLE IF NOT EXISTS school_notification_settings (
        id VARCHAR(50) PRIMARY KEY,
        school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
        email_enabled BOOLEAN NOT NULL DEFAULT FALSE,
        sms_enabled BOOLEAN NOT NULL DEFAULT FALSE,
        in_app_enabled BOOLEAN NOT NULL DEFAULT TRUE,
        attendance_alerts_enabled BOOLEAN NOT NULL DEFAULT FALSE,
        fee_reminders_enabled BOOLEAN NOT NULL DEFAULT FALSE,
        payment_confirmations_enabled BOOLEAN NOT NULL DEFAULT TRUE,
        quiet_hours_start VARCHAR(5),
        quiet_hours_end VARCHAR(5),
        timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Kolkata',
        max_retries INTEGER NOT NULL DEFAULT 3,
        metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
        updated_by_user_id VARCHAR(50) REFERENCES users(id) ON DELETE SET NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_school_notification_settings_school_id UNIQUE (school_id),
        CONSTRAINT ck_school_notification_settings_school_id_nonempty CHECK (btrim(school_id) <> ''),
        CONSTRAINT ck_school_notification_settings_max_retries_range CHECK (max_retries >= 0 AND max_retries <= 20)
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_school_notification_settings_id ON school_notification_settings (id);",
    "CREATE INDEX IF NOT EXISTS ix_school_notification_settings_school_id ON school_notification_settings (school_id);",

    # 2. school_sender_identities
    """
    CREATE TABLE IF NOT EXISTS school_sender_identities (
        id VARCHAR(50) PRIMARY KEY,
        school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
        channel VARCHAR(20) NOT NULL DEFAULT 'EMAIL',
        display_name VARCHAR(150) NOT NULL,
        from_email VARCHAR(255) NOT NULL,
        reply_to_email VARCHAR(255),
        domain VARCHAR(255),
        verification_status VARCHAR(24) NOT NULL DEFAULT 'UNVERIFIED',
        verification_token VARCHAR(255),
        verified_at TIMESTAMPTZ,
        is_default BOOLEAN NOT NULL DEFAULT FALSE,
        is_active BOOLEAN NOT NULL DEFAULT TRUE,
        provider_identity_ref VARCHAR(255),
        created_by_user_id VARCHAR(50) REFERENCES users(id) ON DELETE SET NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_school_sender_identities_school_id_id UNIQUE (school_id, id),
        CONSTRAINT uq_school_sender_identities_channel_from UNIQUE (school_id, channel, from_email),
        CONSTRAINT ck_school_sender_identities_school_id_nonempty CHECK (btrim(school_id) <> ''),
        CONSTRAINT ck_school_sender_identities_channel_valid CHECK (channel IN ('EMAIL', 'SMS')),
        CONSTRAINT ck_school_sender_identities_verification_status_valid CHECK (
            verification_status IN ('UNVERIFIED', 'PENDING', 'VERIFIED', 'FAILED', 'REVOKED')
        )
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_school_sender_identities_id ON school_sender_identities (id);",
    "CREATE INDEX IF NOT EXISTS ix_school_sender_identities_school_id ON school_sender_identities (school_id);",
    "CREATE INDEX IF NOT EXISTS idx_ssi_school_channel_status ON school_sender_identities (school_id, channel, verification_status);",
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_school_sender_identities_default_active
    ON school_sender_identities (school_id, channel)
    WHERE is_default IS TRUE AND is_active IS TRUE;
    """,

    # 3. notification_templates
    """
    CREATE TABLE IF NOT EXISTS notification_templates (
        id VARCHAR(50) PRIMARY KEY,
        school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
        code VARCHAR(80) NOT NULL,
        name VARCHAR(150) NOT NULL,
        event_type VARCHAR(64) NOT NULL,
        channel VARCHAR(20) NOT NULL,
        locale VARCHAR(16) NOT NULL DEFAULT 'en',
        version INTEGER NOT NULL DEFAULT 1,
        subject_template VARCHAR(255),
        body_text_template TEXT NOT NULL,
        body_html_template TEXT,
        variables_schema JSONB NOT NULL DEFAULT '[]'::jsonb,
        is_active BOOLEAN NOT NULL DEFAULT TRUE,
        created_by_user_id VARCHAR(50) REFERENCES users(id) ON DELETE SET NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_notification_templates_school_id_id UNIQUE (school_id, id),
        CONSTRAINT uq_notification_templates_code_channel_locale_ver UNIQUE (school_id, code, channel, locale, version),
        CONSTRAINT ck_notification_templates_school_id_nonempty CHECK (btrim(school_id) <> ''),
        CONSTRAINT ck_notification_templates_version_positive CHECK (version >= 1),
        CONSTRAINT ck_notification_templates_channel_valid CHECK (channel IN ('EMAIL', 'SMS', 'IN_APP', 'PUSH'))
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_notification_templates_id ON notification_templates (id);",
    "CREATE INDEX IF NOT EXISTS ix_notification_templates_school_id ON notification_templates (school_id);",
    "CREATE INDEX IF NOT EXISTS idx_ntpl_school_event_channel_active ON notification_templates (school_id, event_type, channel, is_active);",

    # 4. notification_preferences
    """
    CREATE TABLE IF NOT EXISTS notification_preferences (
        id VARCHAR(50) PRIMARY KEY,
        school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
        recipient_user_id VARCHAR(50) REFERENCES users(id) ON DELETE CASCADE,
        guardian_profile_id VARCHAR(64) REFERENCES guardian_profiles(id) ON DELETE CASCADE,
        student_id VARCHAR(64) REFERENCES student_profiles(id) ON DELETE CASCADE,
        event_type VARCHAR(64) NOT NULL,
        channel VARCHAR(20) NOT NULL,
        is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
        suppressed_reason VARCHAR(128),
        suppressed_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT ck_notification_preferences_school_id_nonempty CHECK (btrim(school_id) <> ''),
        CONSTRAINT ck_notification_preferences_recipient_ref_present CHECK (
            recipient_user_id IS NOT NULL OR guardian_profile_id IS NOT NULL
        ),
        CONSTRAINT ck_notification_preferences_channel_valid CHECK (channel IN ('EMAIL', 'SMS', 'IN_APP', 'PUSH'))
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_notification_preferences_id ON notification_preferences (id);",
    "CREATE INDEX IF NOT EXISTS ix_notification_preferences_school_id ON notification_preferences (school_id);",
    "CREATE INDEX IF NOT EXISTS ix_notification_preferences_recipient_user_id ON notification_preferences (recipient_user_id);",
    "CREATE INDEX IF NOT EXISTS ix_notification_preferences_guardian_profile_id ON notification_preferences (guardian_profile_id);",
    "CREATE INDEX IF NOT EXISTS ix_notification_preferences_student_id ON notification_preferences (student_id);",
    "CREATE INDEX IF NOT EXISTS idx_npref_school_user ON notification_preferences (school_id, recipient_user_id);",
    "CREATE INDEX IF NOT EXISTS idx_npref_school_guardian ON notification_preferences (school_id, guardian_profile_id);",
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_npref_user_scope
    ON notification_preferences (school_id, recipient_user_id, student_id, event_type, channel)
    NULLS NOT DISTINCT
    WHERE recipient_user_id IS NOT NULL;
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_npref_guardian_scope
    ON notification_preferences (school_id, guardian_profile_id, student_id, event_type, channel)
    NULLS NOT DISTINCT
    WHERE guardian_profile_id IS NOT NULL;
    """,

    # 5. notification_outbox
    """
    CREATE TABLE IF NOT EXISTS notification_outbox (
        id VARCHAR(50) PRIMARY KEY,
        school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
        event_type VARCHAR(64) NOT NULL,
        aggregate_type VARCHAR(64) NOT NULL,
        aggregate_id VARCHAR(64) NOT NULL,
        idempotency_key VARCHAR(255) NOT NULL,
        payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
        status VARCHAR(24) NOT NULL DEFAULT 'PENDING',
        attempt_count INTEGER NOT NULL DEFAULT 0,
        max_attempts INTEGER NOT NULL DEFAULT 5,
        available_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        locked_at TIMESTAMPTZ,
        locked_by VARCHAR(128),
        processed_at TIMESTAMPTZ,
        last_error_code VARCHAR(64),
        last_error_message TEXT,
        created_by_user_id VARCHAR(50) REFERENCES users(id) ON DELETE SET NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_notification_outbox_school_id_id UNIQUE (school_id, id),
        CONSTRAINT uq_notification_outbox_school_idempotency UNIQUE (school_id, idempotency_key),
        CONSTRAINT ck_notification_outbox_school_id_nonempty CHECK (btrim(school_id) <> ''),
        CONSTRAINT ck_notification_outbox_status_valid CHECK (
            status IN ('PENDING', 'PROCESSING', 'PROCESSED', 'FAILED', 'CANCELLED')
        ),
        CONSTRAINT ck_notification_outbox_attempt_count_nonneg CHECK (attempt_count >= 0),
        CONSTRAINT ck_notification_outbox_max_attempts_positive CHECK (max_attempts >= 1)
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_notification_outbox_id ON notification_outbox (id);",
    "CREATE INDEX IF NOT EXISTS ix_notification_outbox_school_id ON notification_outbox (school_id);",
    "CREATE INDEX IF NOT EXISTS idx_nout_school_status_available ON notification_outbox (school_id, status, available_at);",
    "CREATE INDEX IF NOT EXISTS idx_nout_school_aggregate ON notification_outbox (school_id, aggregate_type, aggregate_id);",

    # 6. notifications
    """
    CREATE TABLE IF NOT EXISTS notifications (
        id VARCHAR(50) PRIMARY KEY,
        school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
        outbox_id VARCHAR(50),
        template_id VARCHAR(50),
        event_type VARCHAR(64) NOT NULL,
        recipient_type VARCHAR(32) NOT NULL,
        recipient_user_id VARCHAR(50) REFERENCES users(id) ON DELETE SET NULL,
        guardian_profile_id VARCHAR(64) REFERENCES guardian_profiles(id) ON DELETE SET NULL,
        student_id VARCHAR(64) REFERENCES student_profiles(id) ON DELETE SET NULL,
        recipient_contact_snapshot VARCHAR(255),
        idempotency_key VARCHAR(255) NOT NULL,
        subject VARCHAR(255),
        body_text TEXT NOT NULL,
        body_html TEXT,
        metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
        status VARCHAR(32) NOT NULL DEFAULT 'PENDING',
        suppression_reason VARCHAR(128),
        read_at TIMESTAMPTZ,
        scheduled_for TIMESTAMPTZ,
        finalized_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_notifications_school_id_id UNIQUE (school_id, id),
        CONSTRAINT uq_notifications_school_idempotency UNIQUE (school_id, idempotency_key),
        CONSTRAINT fk_notifications_school_outbox FOREIGN KEY (school_id, outbox_id)
            REFERENCES notification_outbox(school_id, id) ON DELETE RESTRICT,
        CONSTRAINT fk_notifications_school_template FOREIGN KEY (school_id, template_id)
            REFERENCES notification_templates(school_id, id) ON DELETE RESTRICT,
        CONSTRAINT ck_notifications_school_id_nonempty CHECK (btrim(school_id) <> ''),
        CONSTRAINT ck_notifications_recipient_link_present CHECK (
            recipient_user_id IS NOT NULL OR guardian_profile_id IS NOT NULL OR student_id IS NOT NULL
        ),
        CONSTRAINT ck_notifications_recipient_type_valid CHECK (
            recipient_type IN ('GUARDIAN_PROFILE', 'USER', 'STUDENT_PROFILE')
        ),
        CONSTRAINT ck_notifications_status_valid CHECK (
            status IN (
                'PENDING', 'PROCESSING', 'ACCEPTED_BY_PROVIDER', 'DELIVERED',
                'FAILED', 'SUPPRESSED', 'CANCELLED', 'UNKNOWN_OUTCOME'
            )
        )
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_notifications_id ON notifications (id);",
    "CREATE INDEX IF NOT EXISTS ix_notifications_school_id ON notifications (school_id);",
    "CREATE INDEX IF NOT EXISTS ix_notifications_recipient_user_id ON notifications (recipient_user_id);",
    "CREATE INDEX IF NOT EXISTS ix_notifications_guardian_profile_id ON notifications (guardian_profile_id);",
    "CREATE INDEX IF NOT EXISTS ix_notifications_student_id ON notifications (student_id);",
    "CREATE INDEX IF NOT EXISTS idx_ntf_school_user_read_created ON notifications (school_id, recipient_user_id, read_at, created_at);",
    "CREATE INDEX IF NOT EXISTS idx_ntf_school_guardian_created ON notifications (school_id, guardian_profile_id, created_at);",
    "CREATE INDEX IF NOT EXISTS idx_ntf_school_student_event_created ON notifications (school_id, student_id, event_type, created_at);",
    "CREATE INDEX IF NOT EXISTS idx_ntf_school_status_created ON notifications (school_id, status, created_at);",

    # 7. notification_deliveries
    """
    CREATE TABLE IF NOT EXISTS notification_deliveries (
        id VARCHAR(50) PRIMARY KEY,
        school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
        notification_id VARCHAR(50) NOT NULL,
        sender_identity_id VARCHAR(50),
        channel VARCHAR(20) NOT NULL,
        attempt_number INTEGER NOT NULL DEFAULT 1,
        idempotency_key VARCHAR(255) NOT NULL,
        destination_address VARCHAR(255),
        provider_name VARCHAR(64),
        provider_message_id VARCHAR(255),
        status VARCHAR(32) NOT NULL DEFAULT 'PENDING',
        retry_count INTEGER NOT NULL DEFAULT 0,
        next_retry_at TIMESTAMPTZ,
        dispatched_at TIMESTAMPTZ,
        provider_accepted_at TIMESTAMPTZ,
        delivered_at TIMESTAMPTZ,
        failed_at TIMESTAMPTZ,
        suppressed_at TIMESTAMPTZ,
        cancelled_at TIMESTAMPTZ,
        error_code VARCHAR(64),
        error_message TEXT,
        provider_response_json JSONB NOT NULL DEFAULT '{}'::jsonb,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT fk_notification_deliveries_school_notification FOREIGN KEY (school_id, notification_id)
            REFERENCES notifications(school_id, id) ON DELETE CASCADE,
        CONSTRAINT fk_notification_deliveries_school_sender FOREIGN KEY (school_id, sender_identity_id)
            REFERENCES school_sender_identities(school_id, id) ON DELETE RESTRICT,
        CONSTRAINT uq_notification_deliveries_school_idempotency UNIQUE (school_id, idempotency_key),
        CONSTRAINT uq_notification_deliveries_attempt UNIQUE (school_id, notification_id, channel, attempt_number),
        CONSTRAINT ck_notification_deliveries_school_id_nonempty CHECK (btrim(school_id) <> ''),
        CONSTRAINT ck_notification_deliveries_channel_valid CHECK (channel IN ('EMAIL', 'SMS', 'IN_APP', 'PUSH')),
        CONSTRAINT ck_notification_deliveries_status_valid CHECK (
            status IN (
                'PENDING', 'PROCESSING', 'ACCEPTED_BY_PROVIDER', 'DELIVERED',
                'FAILED', 'SUPPRESSED', 'CANCELLED', 'UNKNOWN_OUTCOME'
            )
        ),
        CONSTRAINT ck_notification_deliveries_attempt_number_positive CHECK (attempt_number >= 1),
        CONSTRAINT ck_notification_deliveries_retry_count_nonneg CHECK (retry_count >= 0)
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_notification_deliveries_id ON notification_deliveries (id);",
    "CREATE INDEX IF NOT EXISTS ix_notification_deliveries_school_id ON notification_deliveries (school_id);",
    "CREATE INDEX IF NOT EXISTS ix_notification_deliveries_provider_message_id ON notification_deliveries (provider_message_id);",
    "CREATE INDEX IF NOT EXISTS idx_ndel_school_status_retry ON notification_deliveries (school_id, status, next_retry_at);",
    "CREATE INDEX IF NOT EXISTS idx_ndel_school_notification_channel ON notification_deliveries (school_id, notification_id, channel);",
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_ndel_school_provider_msg
    ON notification_deliveries (school_id, provider_name, provider_message_id)
    WHERE provider_name IS NOT NULL AND provider_message_id IS NOT NULL;
    """,
]

TRIGGER_FUNCTIONS_SQL = """
CREATE OR REPLACE FUNCTION prevent_notification_school_id_change()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.school_id IS DISTINCT FROM OLD.school_id THEN
        RAISE EXCEPTION 'Unauthorized tenant change: school_id is immutable on %.%', TG_TABLE_SCHEMA, TG_TABLE_NAME
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION enforce_notification_same_school_refs()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    row_data JSONB := to_jsonb(NEW);
    ref_user_id TEXT;
    ref_guardian_id TEXT;
    ref_student_id TEXT;
    found_school_id TEXT;
BEGIN
    -- Validate user FKs (recipient_user_id, created_by_user_id, updated_by_user_id)
    FOREACH ref_user_id IN ARRAY ARRAY[
        row_data ->> 'recipient_user_id',
        row_data ->> 'created_by_user_id',
        row_data ->> 'updated_by_user_id'
    ]
    LOOP
        IF ref_user_id IS NOT NULL THEN
            SELECT u.school_id INTO found_school_id FROM users u WHERE u.id = ref_user_id LIMIT 1;
            IF found_school_id IS NULL OR found_school_id IS DISTINCT FROM NEW.school_id THEN
                RAISE EXCEPTION 'Cross-school user reference rejected on % (user_id=%, school_id=%)',
                    TG_TABLE_NAME, ref_user_id, NEW.school_id
                    USING ERRCODE = 'foreign_key_violation';
            END IF;
        END IF;
    END LOOP;

    -- Validate guardian_profile_id
    ref_guardian_id := row_data ->> 'guardian_profile_id';
    IF ref_guardian_id IS NOT NULL THEN
        SELECT gp.school_id INTO found_school_id FROM guardian_profiles gp WHERE gp.id = ref_guardian_id LIMIT 1;
        IF found_school_id IS NULL OR found_school_id IS DISTINCT FROM NEW.school_id THEN
            RAISE EXCEPTION 'Cross-school guardian_profile reference rejected on % (guardian_profile_id=%, school_id=%)',
                TG_TABLE_NAME, ref_guardian_id, NEW.school_id
                USING ERRCODE = 'foreign_key_violation';
        END IF;
    END IF;

    -- Validate student_id
    ref_student_id := row_data ->> 'student_id';
    IF ref_student_id IS NOT NULL THEN
        SELECT sp.school_id INTO found_school_id FROM student_profiles sp WHERE sp.id = ref_student_id LIMIT 1;
        IF found_school_id IS NULL OR found_school_id IS DISTINCT FROM NEW.school_id THEN
            RAISE EXCEPTION 'Cross-school student_profile reference rejected on % (student_id=%, school_id=%)',
                TG_TABLE_NAME, ref_student_id, NEW.school_id
                USING ERRCODE = 'foreign_key_violation';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;
"""


def _resolve_database_url(database_url: Optional[str] = None) -> str:
    raw = database_url or os.getenv("DATABASE_URL") or DEFAULT_DATABASE_URL
    return raw.replace("postgresql+asyncpg://", "postgresql://")


async def _enable_rls_policy(conn: asyncpg.Connection, table_name: str) -> None:
    school_pred = (
        "current_setting('app.bypass_rls', true) = 'true' "
        "OR school_id = NULLIF(current_setting('app.current_school_id', true), '')"
    )
    await conn.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_tables WHERE schemaname = 'public' AND tablename = '{table_name}'
            ) THEN
                ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY;
                ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY;
                DROP POLICY IF EXISTS rls_tenant_isolation ON {table_name};
                CREATE POLICY rls_tenant_isolation ON {table_name}
                    USING ({school_pred})
                    WITH CHECK ({school_pred});
            END IF;
        END$$;
        """
    )


async def _attach_triggers(conn: asyncpg.Connection, table_name: str) -> None:
    await conn.execute(
        f"""
        DROP TRIGGER IF EXISTS trg_{table_name}_immutable_school ON {table_name};
        CREATE TRIGGER trg_{table_name}_immutable_school
            BEFORE UPDATE ON {table_name}
            FOR EACH ROW
            EXECUTE FUNCTION prevent_notification_school_id_change();

        DROP TRIGGER IF EXISTS trg_{table_name}_same_school_refs ON {table_name};
        CREATE TRIGGER trg_{table_name}_same_school_refs
            BEFORE INSERT OR UPDATE ON {table_name}
            FOR EACH ROW
            EXECUTE FUNCTION enforce_notification_same_school_refs();
        """
    )


async def _preserve_legacy_notifications(conn: asyncpg.Connection) -> bool:
    columns = set(await conn.fetchval("""
        SELECT array_agg(column_name::text) FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'notifications'
    """) or [])
    if not columns or "school_id" in columns:
        return False
    if columns != {"id", "recipient_user_id", "title", "message", "category", "priority",
                   "link", "is_read", "created_at", "updated_at"}:
        raise RuntimeError("Unknown notifications layout. Review the legacy schema first.")
    await conn.execute("LOCK TABLE public.notifications IN ACCESS EXCLUSIVE MODE")
    if await conn.fetchval("""
        SELECT EXISTS (SELECT FROM public.notifications n
            LEFT JOIN public.users u ON u.id = n.recipient_user_id
            WHERE u.school_id IS NULL)
        OR EXISTS (SELECT FROM pg_constraint WHERE confrelid = 'public.notifications'::regclass)
    """):
        raise RuntimeError("Resolve unmapped notification owners or inbound foreign keys first.")
    await conn.execute("""
        CREATE SCHEMA notification_history;
        REVOKE ALL ON SCHEMA notification_history FROM PUBLIC;
        ALTER TABLE public.notifications SET SCHEMA notification_history;
    """)
    return True


async def upgrade_connection(conn: asyncpg.Connection) -> None:
    legacy = await _preserve_legacy_notifications(conn)
    for stmt in DDL_STATEMENTS:
        await conn.execute(stmt)

    if legacy:
        await conn.execute("""
            INSERT INTO public.notifications (
                id, school_id, event_type, recipient_type, recipient_user_id, idempotency_key,
                subject, body_text, metadata_json, status, read_at, created_at, updated_at
            )
            SELECT n.id, u.school_id, 'LEGACY_NOTIFICATION', 'USER', n.recipient_user_id,
                   'legacy:' || n.id, n.title, n.message,
                   jsonb_build_object('category', n.category, 'priority', n.priority,
                                      'link', n.link, 'is_read', n.is_read),
                   'DELIVERED', CASE WHEN n.is_read THEN n.updated_at END, n.created_at, n.updated_at
            FROM notification_history.notifications n
            JOIN public.users u ON u.id = n.recipient_user_id
        """)
        if await conn.fetchval("""
            SELECT (SELECT count(*) FROM notification_history.notifications)
                <> (SELECT count(*) FROM public.notifications)
        """):
            raise RuntimeError("Legacy notification count mismatch")

    await conn.execute(TRIGGER_FUNCTIONS_SQL)

    for tbl in NOTIFICATION_TABLES:
        await _attach_triggers(conn, tbl)
        await _enable_rls_policy(conn, tbl)


async def run_migration(database_url: Optional[str] = None) -> None:
    conn = await asyncpg.connect(_resolve_database_url(database_url))
    tr = conn.transaction()
    await tr.start()
    try:
        await upgrade_connection(conn)
        await tr.commit()
        print("Migration 013_notification_database_foundation executed successfully!")
    except Exception:
        await tr.rollback()
        raise
    finally:
        await conn.close()


async def rollback_migration(database_url: Optional[str] = None) -> None:
    """Explicit rollback routine for Component 02A (never called by run_migrations.py)."""
    conn = await asyncpg.connect(_resolve_database_url(database_url))
    tr = conn.transaction()
    await tr.start()
    try:
        for tbl in reversed(NOTIFICATION_TABLES):
            await conn.execute(f"DROP TABLE IF EXISTS {tbl} CASCADE;")
        await conn.execute("DROP FUNCTION IF EXISTS enforce_notification_same_school_refs() CASCADE;")
        await conn.execute("DROP FUNCTION IF EXISTS prevent_notification_school_id_change() CASCADE;")
        await tr.commit()
        print("Rollback 013_notification_database_foundation completed successfully.")
    except Exception:
        await tr.rollback()
        raise
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(run_migration())
