"""
Migration 015: Bulk Email Verification and Invitations (Component 02D.2).

Creates:
  1. email_verification_bulk_jobs
  2. email_verification_invitations

Security hardening included:
  - `ENABLE` + `FORCE ROW LEVEL SECURITY` on both tables.
  - Same-school ownership triggers (`requested_by_user_id`, `guardian_profile_id`, `user_id`)
    and immutable `school_id` triggers.
  - `users.email` change trigger (`revoke_user_email_verification_on_change`) revoking
    verification records, open challenges, and pending invitations when linked user email changes.
  - Updated `revoke_guardian_email_verification_on_change` trigger to cancel pending invitations
    when `guardian_profiles.relationship_contact_email` changes.
  - Hardened `consume_email_verification_challenge_by_digest` using `FOR SHARE` row locking on
    `guardian_profiles`/`users` to prevent concurrent email-change confirmation races, and
    marking matching `email_verification_invitations` as `VERIFIED`.
"""

import asyncio
import os
from typing import Optional

import asyncpg

DEFAULT_DATABASE_URL = "postgresql://postgres@localhost:5432/sms_db"

BULK_EV_TABLES = [
    "email_verification_bulk_jobs",
    "email_verification_invitations",
]

DDL_STATEMENTS = [
    # 1. email_verification_bulk_jobs
    """
    CREATE TABLE IF NOT EXISTS email_verification_bulk_jobs (
        id VARCHAR(50) PRIMARY KEY,
        school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
        idempotency_key VARCHAR(128) NOT NULL,
        status VARCHAR(24) NOT NULL DEFAULT 'PENDING',
        target_filter_json JSONB NOT NULL DEFAULT '{}'::jsonb,
        batch_size INTEGER NOT NULL DEFAULT 100,
        requested_by_user_id VARCHAR(50) REFERENCES users(id) ON DELETE SET NULL,
        total_guardians INTEGER NOT NULL DEFAULT 0,
        already_verified_count INTEGER NOT NULL DEFAULT 0,
        eligible_count INTEGER NOT NULL DEFAULT 0,
        invited_count INTEGER NOT NULL DEFAULT 0,
        skipped_count INTEGER NOT NULL DEFAULT 0,
        failed_count INTEGER NOT NULL DEFAULT 0,
        started_at TIMESTAMPTZ,
        completed_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_evbj_school_id UNIQUE (school_id, id),
        CONSTRAINT uq_evbj_school_idempotency UNIQUE (school_id, idempotency_key),
        CONSTRAINT ck_email_verification_bulk_jobs_school_id_nonempty CHECK (btrim(school_id) <> ''),
        CONSTRAINT ck_email_verification_bulk_jobs_status_valid CHECK (
            status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED', 'CANCELLED')
        ),
        CONSTRAINT ck_email_verification_bulk_jobs_batch_size_range CHECK (batch_size >= 1 AND batch_size <= 500)
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_email_verification_bulk_jobs_id ON email_verification_bulk_jobs (id);",
    "CREATE INDEX IF NOT EXISTS ix_email_verification_bulk_jobs_school_id ON email_verification_bulk_jobs (school_id);",
    "CREATE INDEX IF NOT EXISTS idx_evbj_school_created ON email_verification_bulk_jobs (school_id, created_at);",

    # 2. email_verification_invitations
    """
    CREATE TABLE IF NOT EXISTS email_verification_invitations (
        id VARCHAR(50) PRIMARY KEY,
        school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
        bulk_job_id VARCHAR(50),
        guardian_profile_id VARCHAR(64) REFERENCES guardian_profiles(id) ON DELETE CASCADE,
        user_id VARCHAR(50) REFERENCES users(id) ON DELETE CASCADE,
        normalized_email VARCHAR(254) NOT NULL,
        source VARCHAR(30) NOT NULL DEFAULT 'BULK_ADMIN',
        status VARCHAR(24) NOT NULL DEFAULT 'PENDING',
        idempotency_key VARCHAR(255) NOT NULL,
        outbox_id VARCHAR(50),
        last_challenge_id VARCHAR(50),
        failure_reason VARCHAR(255),
        dispatched_at TIMESTAMPTZ,
        verified_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_evinv_school_idempotency UNIQUE (school_id, idempotency_key),
        CONSTRAINT fk_evinv_school_bulk_job FOREIGN KEY (school_id, bulk_job_id)
            REFERENCES email_verification_bulk_jobs(school_id, id) ON DELETE SET NULL,
        CONSTRAINT fk_evinv_school_outbox FOREIGN KEY (school_id, outbox_id)
            REFERENCES notification_outbox(school_id, id) ON DELETE SET NULL,
        CONSTRAINT ck_email_verification_invitations_school_id_nonempty CHECK (btrim(school_id) <> ''),
        CONSTRAINT ck_email_verification_invitations_normalized_email_nonempty CHECK (btrim(normalized_email) <> ''),
        CONSTRAINT ck_email_verification_invitations_identity_present CHECK (
            guardian_profile_id IS NOT NULL OR user_id IS NOT NULL
        ),
        CONSTRAINT ck_email_verification_invitations_status_valid CHECK (
            status IN ('PENDING', 'PROCESSING', 'SENT', 'VERIFIED', 'FAILED', 'SKIPPED', 'CANCELLED')
        )
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_email_verification_invitations_id ON email_verification_invitations (id);",
    "CREATE INDEX IF NOT EXISTS ix_email_verification_invitations_school_id ON email_verification_invitations (school_id);",
    "CREATE INDEX IF NOT EXISTS ix_email_verification_invitations_bulk_job_id ON email_verification_invitations (bulk_job_id);",
    "CREATE INDEX IF NOT EXISTS ix_email_verification_invitations_guardian_profile_id ON email_verification_invitations (guardian_profile_id);",
    "CREATE INDEX IF NOT EXISTS ix_email_verification_invitations_user_id ON email_verification_invitations (user_id);",
    "CREATE INDEX IF NOT EXISTS ix_email_verification_invitations_normalized_email ON email_verification_invitations (normalized_email);",
    "CREATE INDEX IF NOT EXISTS ix_email_verification_invitations_outbox_id ON email_verification_invitations (outbox_id);",
    "CREATE INDEX IF NOT EXISTS idx_evinv_school_status_created ON email_verification_invitations (school_id, status, created_at);",
    "CREATE INDEX IF NOT EXISTS idx_evinv_school_bulk_job ON email_verification_invitations (school_id, bulk_job_id);",
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_evinv_active_profile_email
    ON email_verification_invitations (school_id, guardian_profile_id, normalized_email)
    WHERE guardian_profile_id IS NOT NULL AND status IN ('PENDING', 'PROCESSING');
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_evinv_active_user_email
    ON email_verification_invitations (school_id, user_id, normalized_email)
    WHERE user_id IS NOT NULL AND guardian_profile_id IS NULL AND status IN ('PENDING', 'PROCESSING');
    """,
]

HARDENED_FUNCTIONS_SQL = """
CREATE OR REPLACE FUNCTION enforce_email_verification_same_school_refs()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    row_data JSONB := to_jsonb(NEW);
    ref_guardian_id TEXT;
    ref_user_id TEXT;
    ref_actor_id TEXT;
    found_school_id TEXT;
    found_user_type TEXT;
BEGIN
    ref_guardian_id := row_data ->> 'guardian_profile_id';
    IF ref_guardian_id IS NOT NULL THEN
        SELECT gp.school_id INTO found_school_id
        FROM guardian_profiles gp
        WHERE gp.id = ref_guardian_id
        LIMIT 1;
        IF found_school_id IS NULL OR found_school_id IS DISTINCT FROM NEW.school_id THEN
            RAISE EXCEPTION 'Cross-school guardian_profile reference rejected on % (guardian_profile_id=%, school_id=%)',
                TG_TABLE_NAME, ref_guardian_id, NEW.school_id
                USING ERRCODE = 'foreign_key_violation';
        END IF;
    END IF;

    ref_user_id := row_data ->> 'user_id';
    IF ref_user_id IS NOT NULL THEN
        SELECT u.school_id INTO found_school_id
        FROM users u
        WHERE u.id = ref_user_id
        LIMIT 1;
        IF found_school_id IS NULL OR found_school_id IS DISTINCT FROM NEW.school_id THEN
            RAISE EXCEPTION 'Cross-school user reference rejected on % (user_id=%, school_id=%)',
                TG_TABLE_NAME, ref_user_id, NEW.school_id
                USING ERRCODE = 'foreign_key_violation';
        END IF;
    END IF;

    FOREACH ref_actor_id IN ARRAY ARRAY[
        row_data ->> 'issued_by_user_id',
        row_data ->> 'requested_by_user_id'
    ]
    LOOP
        IF ref_actor_id IS NOT NULL THEN
            SELECT u.school_id, lower(u.user_type) INTO found_school_id, found_user_type
            FROM users u
            WHERE u.id = ref_actor_id
            LIMIT 1;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Unknown actor user reference rejected on % (actor_user_id=%)',
                    TG_TABLE_NAME, ref_actor_id
                    USING ERRCODE = 'foreign_key_violation';
            END IF;
            IF NOT (
                found_school_id = NEW.school_id
                OR (found_school_id IS NULL AND found_user_type = 'super_admin')
            ) THEN
                RAISE EXCEPTION 'Cross-school actor reference rejected on % (actor_user_id=%, school_id=%)',
                    TG_TABLE_NAME, ref_actor_id, NEW.school_id
                    USING ERRCODE = 'foreign_key_violation';
            END IF;
        END IF;
    END LOOP;

    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION revoke_guardian_email_verification_on_change()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    old_norm TEXT := lower(btrim(COALESCE(OLD.relationship_contact_email, '')));
    new_norm TEXT := lower(btrim(COALESCE(NEW.relationship_contact_email, '')));
    prev_bypass TEXT := COALESCE(current_setting('app.bypass_rls', true), '');
    prev_school TEXT := COALESCE(current_setting('app.current_school_id', true), '');
BEGIN
    IF old_norm IS DISTINCT FROM new_norm THEN
        PERFORM set_config('app.bypass_rls', 'false', true);
        PERFORM set_config('app.current_school_id', NEW.school_id, true);

        UPDATE guardian_email_verifications
        SET
            status = 'REVOKED',
            revoked_at = COALESCE(revoked_at, NOW()),
            revoked_reason = 'EMAIL_CHANGED',
            updated_at = NOW()
        WHERE school_id = NEW.school_id
          AND guardian_profile_id = NEW.id
          AND status <> 'REVOKED'
          AND (new_norm = '' OR normalized_email <> new_norm);

        UPDATE email_verification_challenges
        SET
            revoked_at = COALESCE(revoked_at, NOW()),
            updated_at = NOW()
        WHERE school_id = NEW.school_id
          AND guardian_profile_id = NEW.id
          AND consumed_at IS NULL
          AND revoked_at IS NULL
          AND (new_norm = '' OR normalized_email <> new_norm);

        UPDATE email_verification_invitations
        SET
            status = 'CANCELLED',
            failure_reason = COALESCE(failure_reason, 'EMAIL_CHANGED'),
            updated_at = NOW()
        WHERE school_id = NEW.school_id
          AND guardian_profile_id = NEW.id
          AND status IN ('PENDING', 'PROCESSING')
          AND (new_norm = '' OR normalized_email <> new_norm);

        PERFORM set_config('app.current_school_id', prev_school, true);
        PERFORM set_config('app.bypass_rls', CASE WHEN prev_bypass = '' THEN 'false' ELSE prev_bypass END, true);
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION revoke_user_email_verification_on_change()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    old_norm TEXT := lower(btrim(COALESCE(OLD.email, '')));
    new_norm TEXT := lower(btrim(COALESCE(NEW.email, '')));
    prev_bypass TEXT := COALESCE(current_setting('app.bypass_rls', true), '');
    prev_school TEXT := COALESCE(current_setting('app.current_school_id', true), '');
BEGIN
    IF NEW.school_id IS NOT NULL AND (old_norm IS DISTINCT FROM new_norm) THEN
        PERFORM set_config('app.bypass_rls', 'false', true);
        PERFORM set_config('app.current_school_id', NEW.school_id, true);

        UPDATE guardian_email_verifications v
        SET
            status = 'REVOKED',
            revoked_at = COALESCE(v.revoked_at, NOW()),
            revoked_reason = 'EMAIL_CHANGED',
            updated_at = NOW()
        WHERE v.school_id = NEW.school_id
          AND v.status <> 'REVOKED'
          AND (
              v.user_id = NEW.id
              OR v.guardian_profile_id IN (
                  SELECT gp.id
                  FROM guardian_profiles gp
                  WHERE gp.school_id = NEW.school_id
                    AND gp.user_id = NEW.id
                    AND lower(btrim(COALESCE(gp.relationship_contact_email, ''))) IN ('', old_norm)
              )
          )
          AND (new_norm = '' OR v.normalized_email <> new_norm);

        UPDATE email_verification_challenges c
        SET
            revoked_at = COALESCE(c.revoked_at, NOW()),
            updated_at = NOW()
        WHERE c.school_id = NEW.school_id
          AND c.consumed_at IS NULL
          AND c.revoked_at IS NULL
          AND (
              c.user_id = NEW.id
              OR c.guardian_profile_id IN (
                  SELECT gp.id
                  FROM guardian_profiles gp
                  WHERE gp.school_id = NEW.school_id
                    AND gp.user_id = NEW.id
                    AND lower(btrim(COALESCE(gp.relationship_contact_email, ''))) IN ('', old_norm)
              )
          )
          AND (new_norm = '' OR c.normalized_email <> new_norm);

        UPDATE email_verification_invitations inv
        SET
            status = 'CANCELLED',
            failure_reason = COALESCE(inv.failure_reason, 'EMAIL_CHANGED'),
            updated_at = NOW()
        WHERE inv.school_id = NEW.school_id
          AND inv.status IN ('PENDING', 'PROCESSING')
          AND (
              inv.user_id = NEW.id
              OR inv.guardian_profile_id IN (
                  SELECT gp.id
                  FROM guardian_profiles gp
                  WHERE gp.school_id = NEW.school_id
                    AND gp.user_id = NEW.id
                    AND lower(btrim(COALESCE(gp.relationship_contact_email, ''))) IN ('', old_norm)
              )
          )
          AND (new_norm = '' OR inv.normalized_email <> new_norm);

        PERFORM set_config('app.current_school_id', prev_school, true);
        PERFORM set_config('app.bypass_rls', CASE WHEN prev_bypass = '' THEN 'false' ELSE prev_bypass END, true);
    END IF;
    RETURN NEW;
END;
$$;

-- Hardened consume function: acquires FOR SHARE lock on guardian_profiles / users
-- to serialize concurrent email updates vs token confirmation, and marks matching
-- email_verification_invitations as VERIFIED.
CREATE OR REPLACE FUNCTION consume_email_verification_challenge_by_digest(p_token_digest TEXT)
RETURNS TABLE (
    verified BOOLEAN,
    outcome_status TEXT,
    verified_at TIMESTAMPTZ
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_prev_bypass TEXT := COALESCE(current_setting('app.bypass_rls', true), '');
    v_prev_school TEXT := COALESCE(current_setting('app.current_school_id', true), '');
    v_challenge RECORD;
    v_ver RECORD;
    v_current_email TEXT;
    v_now TIMESTAMPTZ := NOW();
BEGIN
    IF p_token_digest IS NULL OR char_length(p_token_digest) <> 64 OR p_token_digest !~ '^[0-9a-f]{64}$' THEN
        RETURN QUERY SELECT FALSE, 'INVALID_OR_EXPIRED'::TEXT, NULL::TIMESTAMPTZ;
        RETURN;
    END IF;

    PERFORM set_config('app.bypass_rls', 'true', true);
    SELECT
        c.id,
        c.school_id,
        c.verification_id,
        c.guardian_profile_id,
        c.user_id,
        c.normalized_email,
        c.expires_at,
        c.consumed_at,
        c.revoked_at
    INTO v_challenge
    FROM email_verification_challenges c
    WHERE c.token_digest = p_token_digest
    FOR UPDATE;
    PERFORM set_config('app.bypass_rls', 'false', true);

    IF NOT FOUND THEN
        PERFORM set_config('app.bypass_rls', CASE WHEN v_prev_bypass = '' THEN 'false' ELSE v_prev_bypass END, true);
        RETURN QUERY SELECT FALSE, 'INVALID_OR_EXPIRED'::TEXT, NULL::TIMESTAMPTZ;
        RETURN;
    END IF;

    PERFORM set_config('app.current_school_id', v_challenge.school_id, true);

    IF v_challenge.consumed_at IS NOT NULL
       OR v_challenge.revoked_at IS NOT NULL
       OR v_challenge.expires_at <= v_now
    THEN
        PERFORM set_config('app.current_school_id', v_prev_school, true);
        PERFORM set_config('app.bypass_rls', CASE WHEN v_prev_bypass = '' THEN 'false' ELSE v_prev_bypass END, true);
        RETURN QUERY SELECT FALSE, 'INVALID_OR_EXPIRED'::TEXT, NULL::TIMESTAMPTZ;
        RETURN;
    END IF;

    SELECT v.id, v.status, v.revoked_at, v.normalized_email
    INTO v_ver
    FROM guardian_email_verifications v
    WHERE v.school_id = v_challenge.school_id
      AND v.id = v_challenge.verification_id
    FOR UPDATE;

    IF NOT FOUND
       OR v_ver.revoked_at IS NOT NULL
       OR v_ver.status = 'REVOKED'
       OR v_ver.normalized_email IS DISTINCT FROM v_challenge.normalized_email
    THEN
        PERFORM set_config('app.current_school_id', v_prev_school, true);
        PERFORM set_config('app.bypass_rls', CASE WHEN v_prev_bypass = '' THEN 'false' ELSE v_prev_bypass END, true);
        RETURN QUERY SELECT FALSE, 'INVALID_OR_EXPIRED'::TEXT, NULL::TIMESTAMPTZ;
        RETURN;
    END IF;

    IF v_challenge.guardian_profile_id IS NOT NULL THEN
        SELECT lower(btrim(gp.relationship_contact_email))
        INTO v_current_email
        FROM guardian_profiles gp
        WHERE gp.school_id = v_challenge.school_id
          AND gp.id = v_challenge.guardian_profile_id
        LIMIT 1
        FOR SHARE;

        IF v_current_email IS NULL OR v_current_email = '' THEN
            IF v_challenge.user_id IS NOT NULL THEN
                SELECT lower(btrim(u.email))
                INTO v_current_email
                FROM users u
                WHERE u.school_id = v_challenge.school_id
                  AND u.id = v_challenge.user_id
                LIMIT 1
                FOR SHARE;
            END IF;
        END IF;

        IF v_current_email IS DISTINCT FROM v_challenge.normalized_email THEN
            UPDATE email_verification_challenges
            SET revoked_at = v_now, updated_at = v_now
            WHERE school_id = v_challenge.school_id
              AND id = v_challenge.id
              AND consumed_at IS NULL
              AND revoked_at IS NULL;

            PERFORM set_config('app.current_school_id', v_prev_school, true);
            PERFORM set_config('app.bypass_rls', CASE WHEN v_prev_bypass = '' THEN 'false' ELSE v_prev_bypass END, true);
            RETURN QUERY SELECT FALSE, 'INVALID_OR_EXPIRED'::TEXT, NULL::TIMESTAMPTZ;
            RETURN;
        END IF;
    ELSIF v_challenge.user_id IS NOT NULL THEN
        SELECT lower(btrim(u.email))
        INTO v_current_email
        FROM users u
        WHERE u.school_id = v_challenge.school_id
          AND u.id = v_challenge.user_id
        LIMIT 1
        FOR SHARE;

        IF v_current_email IS DISTINCT FROM v_challenge.normalized_email THEN
            UPDATE email_verification_challenges
            SET revoked_at = v_now, updated_at = v_now
            WHERE school_id = v_challenge.school_id
              AND id = v_challenge.id
              AND consumed_at IS NULL
              AND revoked_at IS NULL;

            PERFORM set_config('app.current_school_id', v_prev_school, true);
            PERFORM set_config('app.bypass_rls', CASE WHEN v_prev_bypass = '' THEN 'false' ELSE v_prev_bypass END, true);
            RETURN QUERY SELECT FALSE, 'INVALID_OR_EXPIRED'::TEXT, NULL::TIMESTAMPTZ;
            RETURN;
        END IF;
    END IF;

    UPDATE email_verification_challenges
    SET
        consumed_at = v_now,
        updated_at = v_now
    WHERE school_id = v_challenge.school_id
      AND id = v_challenge.id
      AND consumed_at IS NULL
      AND revoked_at IS NULL;

    IF NOT FOUND THEN
        PERFORM set_config('app.current_school_id', v_prev_school, true);
        PERFORM set_config('app.bypass_rls', CASE WHEN v_prev_bypass = '' THEN 'false' ELSE v_prev_bypass END, true);
        RETURN QUERY SELECT FALSE, 'INVALID_OR_EXPIRED'::TEXT, NULL::TIMESTAMPTZ;
        RETURN;
    END IF;

    UPDATE email_verification_challenges
    SET
        revoked_at = v_now,
        updated_at = v_now
    WHERE school_id = v_challenge.school_id
      AND verification_id = v_challenge.verification_id
      AND id <> v_challenge.id
      AND consumed_at IS NULL
      AND revoked_at IS NULL;

    UPDATE guardian_email_verifications
    SET
        status = 'VERIFIED',
        verified_at = v_now,
        revoked_at = NULL,
        revoked_reason = NULL,
        verified_by_challenge_id = v_challenge.id,
        updated_at = v_now
    WHERE school_id = v_challenge.school_id
      AND id = v_challenge.verification_id;

    UPDATE email_verification_invitations
    SET
        status = 'VERIFIED',
        verified_at = v_now,
        last_challenge_id = COALESCE(last_challenge_id, v_challenge.id),
        updated_at = v_now
    WHERE school_id = v_challenge.school_id
      AND normalized_email = v_challenge.normalized_email
      AND status IN ('PENDING', 'PROCESSING', 'SENT')
      AND (
          (v_challenge.guardian_profile_id IS NOT NULL AND guardian_profile_id = v_challenge.guardian_profile_id)
          OR (v_challenge.user_id IS NOT NULL AND user_id = v_challenge.user_id)
      );

    PERFORM set_config('app.current_school_id', v_prev_school, true);
    PERFORM set_config('app.bypass_rls', CASE WHEN v_prev_bypass = '' THEN 'false' ELSE v_prev_bypass END, true);

    RETURN QUERY SELECT TRUE, 'VERIFIED'::TEXT, v_now;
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
            EXECUTE FUNCTION enforce_email_verification_same_school_refs();
        """
    )


async def _attach_user_email_change_trigger(conn: asyncpg.Connection) -> None:
    await conn.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_tables WHERE schemaname = 'public' AND tablename = 'users'
            ) THEN
                DROP TRIGGER IF EXISTS trg_users_email_change_revoke ON users;
                CREATE TRIGGER trg_users_email_change_revoke
                    AFTER UPDATE OF email ON users
                    FOR EACH ROW
                    EXECUTE FUNCTION revoke_user_email_verification_on_change();
            END IF;
        END$$;
        """
    )


async def _grant_runtime_privileges(conn: asyncpg.Connection) -> None:
    await conn.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sms_app_runtime') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON email_verification_bulk_jobs, email_verification_invitations TO sms_app_runtime;
            END IF;
        END$$;
        """
    )


async def upgrade_connection(conn: asyncpg.Connection) -> None:
    for stmt in DDL_STATEMENTS:
        await conn.execute(stmt)

    await conn.execute(HARDENED_FUNCTIONS_SQL)

    for tbl in BULK_EV_TABLES:
        await _attach_triggers(conn, tbl)
        await _enable_rls_policy(conn, tbl)

    await _attach_user_email_change_trigger(conn)
    await _grant_runtime_privileges(conn)


async def run_migration(database_url: Optional[str] = None) -> None:
    conn = await asyncpg.connect(_resolve_database_url(database_url))
    tr = conn.transaction()
    await tr.start()
    try:
        await upgrade_connection(conn)
        await tr.commit()
        print("Migration 015_bulk_email_verification_and_invitations executed successfully!")
    except Exception:
        await tr.rollback()
        raise
    finally:
        await conn.close()


async def rollback_migration(database_url: Optional[str] = None) -> None:
    """Explicit rollback routine for Component 02D.2 (never called by run_migrations.py)."""
    conn = await asyncpg.connect(_resolve_database_url(database_url))
    tr = conn.transaction()
    await tr.start()
    try:
        await conn.execute("DROP TRIGGER IF EXISTS trg_users_email_change_revoke ON users;")
        for tbl in reversed(BULK_EV_TABLES):
            await conn.execute(f"DROP TABLE IF EXISTS {tbl} CASCADE;")
        await conn.execute("DROP FUNCTION IF EXISTS revoke_user_email_verification_on_change() CASCADE;")
        await tr.commit()
        print("Rollback 015_bulk_email_verification_and_invitations completed successfully.")
    except Exception:
        await tr.rollback()
        raise
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(run_migration())
