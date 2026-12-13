"""
Migration 014: Secure Email Verification Foundation (Component 02D.1).

Creates the multi-tenant email ownership verification foundation tables:
  1. guardian_email_verifications
  2. email_verification_challenges

Security & integrity invariants:
  - Operational tenant identifier is `school_id` (VARCHAR(50) -> schools.id) with NO default.
  - Only SHA-256 hex token digests (`token_digest`) are stored; raw tokens are never stored.
  - Composite FK enforces same-school linkage between challenges and verifications.
  - Triggers enforce same-school ownership against guardian_profiles and users,
    prevent `school_id` mutation on UPDATE, and revoke verifications/challenges on
    guardian email change.
  - PostgreSQL Row Level Security (ENABLE + FORCE ROW LEVEL SECURITY) is applied to both tables.
  - Narrowly scoped `SECURITY DEFINER` PostgreSQL functions allow public token preview
    and atomic single-use confirmation without granting `app.bypass_rls = 'true'` to
    application callers.
"""

import asyncio
import os
from typing import Optional

import asyncpg

DEFAULT_DATABASE_URL = "postgresql://postgres@localhost:5432/sms_db"

EMAIL_VERIFICATION_TABLES = [
    "guardian_email_verifications",
    "email_verification_challenges",
]

DDL_STATEMENTS = [
    # 1. guardian_email_verifications
    """
    CREATE TABLE IF NOT EXISTS guardian_email_verifications (
        id VARCHAR(50) PRIMARY KEY,
        school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
        guardian_profile_id VARCHAR(64) REFERENCES guardian_profiles(id) ON DELETE CASCADE,
        user_id VARCHAR(50) REFERENCES users(id) ON DELETE CASCADE,
        normalized_email VARCHAR(254) NOT NULL,
        status VARCHAR(20) NOT NULL DEFAULT 'UNVERIFIED',
        verified_at TIMESTAMPTZ,
        revoked_at TIMESTAMPTZ,
        revoked_reason VARCHAR(100),
        verified_by_challenge_id VARCHAR(50),
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_gev_school_id UNIQUE (school_id, id),
        CONSTRAINT ck_guardian_email_verifications_school_id_nonempty CHECK (btrim(school_id) <> ''),
        CONSTRAINT ck_guardian_email_verifications_normalized_email_nonempty CHECK (btrim(normalized_email) <> ''),
        CONSTRAINT ck_guardian_email_verifications_identity_present CHECK (
            guardian_profile_id IS NOT NULL OR user_id IS NOT NULL
        ),
        CONSTRAINT ck_guardian_email_verifications_status_valid CHECK (
            status IN ('UNVERIFIED', 'PENDING', 'VERIFIED', 'REVOKED')
        )
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_guardian_email_verifications_id ON guardian_email_verifications (id);",
    "CREATE INDEX IF NOT EXISTS ix_guardian_email_verifications_school_id ON guardian_email_verifications (school_id);",
    "CREATE INDEX IF NOT EXISTS ix_guardian_email_verifications_guardian_profile_id ON guardian_email_verifications (guardian_profile_id);",
    "CREATE INDEX IF NOT EXISTS ix_guardian_email_verifications_user_id ON guardian_email_verifications (user_id);",
    "CREATE INDEX IF NOT EXISTS ix_guardian_email_verifications_normalized_email ON guardian_email_verifications (normalized_email);",
    "CREATE INDEX IF NOT EXISTS idx_gev_school_email_status ON guardian_email_verifications (school_id, normalized_email, status);",
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_gev_school_profile_email
    ON guardian_email_verifications (school_id, guardian_profile_id, normalized_email)
    WHERE guardian_profile_id IS NOT NULL;
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_gev_school_user_email
    ON guardian_email_verifications (school_id, user_id, normalized_email)
    WHERE user_id IS NOT NULL AND guardian_profile_id IS NULL;
    """,

    # 2. email_verification_challenges
    """
    CREATE TABLE IF NOT EXISTS email_verification_challenges (
        id VARCHAR(50) PRIMARY KEY,
        school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
        verification_id VARCHAR(50) NOT NULL,
        guardian_profile_id VARCHAR(64) REFERENCES guardian_profiles(id) ON DELETE CASCADE,
        user_id VARCHAR(50) REFERENCES users(id) ON DELETE CASCADE,
        normalized_email VARCHAR(254) NOT NULL,
        purpose VARCHAR(50) NOT NULL DEFAULT 'GUARDIAN_EMAIL_OWNERSHIP',
        token_digest VARCHAR(64) NOT NULL UNIQUE,
        expires_at TIMESTAMPTZ NOT NULL,
        consumed_at TIMESTAMPTZ,
        revoked_at TIMESTAMPTZ,
        replaced_by_challenge_id VARCHAR(50),
        issued_by_user_id VARCHAR(50) REFERENCES users(id) ON DELETE SET NULL,
        issued_via VARCHAR(30) NOT NULL DEFAULT 'ADMIN',
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT fk_evc_school_verification FOREIGN KEY (school_id, verification_id)
            REFERENCES guardian_email_verifications(school_id, id) ON DELETE CASCADE,
        CONSTRAINT ck_email_verification_challenges_school_id_nonempty CHECK (btrim(school_id) <> ''),
        CONSTRAINT ck_email_verification_challenges_normalized_email_nonempty CHECK (btrim(normalized_email) <> ''),
        CONSTRAINT ck_email_verification_challenges_token_digest_sha256_len CHECK (char_length(token_digest) = 64)
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_email_verification_challenges_id ON email_verification_challenges (id);",
    "CREATE INDEX IF NOT EXISTS ix_email_verification_challenges_school_id ON email_verification_challenges (school_id);",
    "CREATE INDEX IF NOT EXISTS ix_email_verification_challenges_verification_id ON email_verification_challenges (verification_id);",
    "CREATE INDEX IF NOT EXISTS ix_email_verification_challenges_guardian_profile_id ON email_verification_challenges (guardian_profile_id);",
    "CREATE INDEX IF NOT EXISTS ix_email_verification_challenges_user_id ON email_verification_challenges (user_id);",
    "CREATE INDEX IF NOT EXISTS idx_evc_school_verification_created ON email_verification_challenges (school_id, verification_id, created_at);",
    "CREATE INDEX IF NOT EXISTS idx_evc_school_profile_created ON email_verification_challenges (school_id, guardian_profile_id, created_at);",
    "CREATE INDEX IF NOT EXISTS idx_evc_school_expires ON email_verification_challenges (school_id, expires_at);",
]

TRIGGER_AND_SECURITY_FUNCTIONS_SQL = """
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
    ref_issuer_id TEXT;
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

    ref_issuer_id := row_data ->> 'issued_by_user_id';
    IF ref_issuer_id IS NOT NULL THEN
        SELECT u.school_id, lower(u.user_type) INTO found_school_id, found_user_type
        FROM users u
        WHERE u.id = ref_issuer_id
        LIMIT 1;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Unknown issued_by_user_id rejected on % (issued_by_user_id=%)',
                TG_TABLE_NAME, ref_issuer_id
                USING ERRCODE = 'foreign_key_violation';
        END IF;
        IF NOT (
            found_school_id = NEW.school_id
            OR (found_school_id IS NULL AND found_user_type = 'super_admin')
        ) THEN
            RAISE EXCEPTION 'Cross-school issuer reference rejected on % (issued_by_user_id=%, school_id=%)',
                TG_TABLE_NAME, ref_issuer_id, NEW.school_id
                USING ERRCODE = 'foreign_key_violation';
        END IF;
    END IF;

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

        PERFORM set_config('app.current_school_id', prev_school, true);
        PERFORM set_config('app.bypass_rls', CASE WHEN prev_bypass = '' THEN 'false' ELSE prev_bypass END, true);
    END IF;
    RETURN NEW;
END;
$$;

-- Narrowly scoped SECURITY DEFINER read-only challenge lookup for public confirmation preview (GET).
-- Never grants app.bypass_rls to caller and never returns student, fee, attendance, or email PII.
CREATE OR REPLACE FUNCTION get_email_verification_challenge_by_digest(p_token_digest TEXT)
RETURNS TABLE (
    is_valid_pending BOOLEAN,
    outcome_status TEXT,
    expires_at TIMESTAMPTZ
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
    LIMIT 1;
    PERFORM set_config('app.bypass_rls', CASE WHEN v_prev_bypass = '' THEN 'false' ELSE v_prev_bypass END, true);

    IF NOT FOUND THEN
        RETURN QUERY SELECT FALSE, 'INVALID_OR_EXPIRED'::TEXT, NULL::TIMESTAMPTZ;
        RETURN;
    END IF;

    -- Switch to school-scoped RLS before reading verification or profile state.
    PERFORM set_config('app.bypass_rls', 'false', true);
    PERFORM set_config('app.current_school_id', v_challenge.school_id, true);

    SELECT v.status, v.revoked_at, v.normalized_email
    INTO v_ver
    FROM guardian_email_verifications v
    WHERE v.school_id = v_challenge.school_id
      AND v.id = v_challenge.verification_id
    LIMIT 1;

    IF NOT FOUND
       OR v_challenge.consumed_at IS NOT NULL
       OR v_challenge.revoked_at IS NOT NULL
       OR v_challenge.expires_at <= NOW()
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
        LIMIT 1;

        IF v_current_email IS NULL OR v_current_email = '' THEN
            IF v_challenge.user_id IS NOT NULL THEN
                SELECT lower(btrim(u.email))
                INTO v_current_email
                FROM users u
                WHERE u.school_id = v_challenge.school_id
                  AND u.id = v_challenge.user_id
                LIMIT 1;
            END IF;
        END IF;

        IF v_current_email IS DISTINCT FROM v_challenge.normalized_email THEN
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
        LIMIT 1;

        IF v_current_email IS DISTINCT FROM v_challenge.normalized_email THEN
            PERFORM set_config('app.current_school_id', v_prev_school, true);
            PERFORM set_config('app.bypass_rls', CASE WHEN v_prev_bypass = '' THEN 'false' ELSE v_prev_bypass END, true);
            RETURN QUERY SELECT FALSE, 'INVALID_OR_EXPIRED'::TEXT, NULL::TIMESTAMPTZ;
            RETURN;
        END IF;
    END IF;

    PERFORM set_config('app.current_school_id', v_prev_school, true);
    PERFORM set_config('app.bypass_rls', CASE WHEN v_prev_bypass = '' THEN 'false' ELSE v_prev_bypass END, true);

    RETURN QUERY SELECT TRUE, 'VALID_PENDING'::TEXT, v_challenge.expires_at;
END;
$$;

-- Narrowly scoped SECURITY DEFINER atomic single-use confirmation function (POST).
-- Acquires FOR UPDATE lock on matching challenge row so concurrent requests cannot double-consume.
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

    -- Confirm the registered email still matches the challenged email (prevents old token verifying new email).
    IF v_challenge.guardian_profile_id IS NOT NULL THEN
        SELECT lower(btrim(gp.relationship_contact_email))
        INTO v_current_email
        FROM guardian_profiles gp
        WHERE gp.school_id = v_challenge.school_id
          AND gp.id = v_challenge.guardian_profile_id
        LIMIT 1;

        IF v_current_email IS NULL OR v_current_email = '' THEN
            IF v_challenge.user_id IS NOT NULL THEN
                SELECT lower(btrim(u.email))
                INTO v_current_email
                FROM users u
                WHERE u.school_id = v_challenge.school_id
                  AND u.id = v_challenge.user_id
                LIMIT 1;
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
        LIMIT 1;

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

    -- Revoke any other active challenges for the same verification record.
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


async def _attach_guardian_email_change_trigger(conn: asyncpg.Connection) -> None:
    await conn.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_tables WHERE schemaname = 'public' AND tablename = 'guardian_profiles'
            ) THEN
                DROP TRIGGER IF EXISTS trg_guardian_profiles_email_change_revoke ON guardian_profiles;
                CREATE TRIGGER trg_guardian_profiles_email_change_revoke
                    AFTER UPDATE OF relationship_contact_email ON guardian_profiles
                    FOR EACH ROW
                    EXECUTE FUNCTION revoke_guardian_email_verification_on_change();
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
                GRANT SELECT, INSERT, UPDATE, DELETE ON guardian_email_verifications, email_verification_challenges TO sms_app_runtime;
                GRANT EXECUTE ON FUNCTION get_email_verification_challenge_by_digest(TEXT) TO sms_app_runtime;
                GRANT EXECUTE ON FUNCTION consume_email_verification_challenge_by_digest(TEXT) TO sms_app_runtime;
            END IF;
            REVOKE ALL ON FUNCTION get_email_verification_challenge_by_digest(TEXT) FROM PUBLIC;
            REVOKE ALL ON FUNCTION consume_email_verification_challenge_by_digest(TEXT) FROM PUBLIC;
            GRANT EXECUTE ON FUNCTION get_email_verification_challenge_by_digest(TEXT) TO CURRENT_USER;
            GRANT EXECUTE ON FUNCTION consume_email_verification_challenge_by_digest(TEXT) TO CURRENT_USER;
        END$$;
        """
    )


async def upgrade_connection(conn: asyncpg.Connection) -> None:
    for stmt in DDL_STATEMENTS:
        await conn.execute(stmt)

    await conn.execute(TRIGGER_AND_SECURITY_FUNCTIONS_SQL)

    for tbl in EMAIL_VERIFICATION_TABLES:
        await _attach_triggers(conn, tbl)
        await _enable_rls_policy(conn, tbl)

    await _attach_guardian_email_change_trigger(conn)
    await _grant_runtime_privileges(conn)


async def run_migration(database_url: Optional[str] = None) -> None:
    conn = await asyncpg.connect(_resolve_database_url(database_url))
    tr = conn.transaction()
    await tr.start()
    try:
        await upgrade_connection(conn)
        await tr.commit()
        print("Migration 014_email_verification_foundation executed successfully!")
    except Exception:
        await tr.rollback()
        raise
    finally:
        await conn.close()


async def rollback_migration(database_url: Optional[str] = None) -> None:
    """Explicit rollback routine for Component 02D.1 (never called by run_migrations.py)."""
    conn = await asyncpg.connect(_resolve_database_url(database_url))
    tr = conn.transaction()
    await tr.start()
    try:
        await conn.execute("DROP TRIGGER IF EXISTS trg_guardian_profiles_email_change_revoke ON guardian_profiles;")
        for tbl in reversed(EMAIL_VERIFICATION_TABLES):
            await conn.execute(f"DROP TABLE IF EXISTS {tbl} CASCADE;")
        await conn.execute("DROP FUNCTION IF EXISTS consume_email_verification_challenge_by_digest(TEXT) CASCADE;")
        await conn.execute("DROP FUNCTION IF EXISTS get_email_verification_challenge_by_digest(TEXT) CASCADE;")
        await conn.execute("DROP FUNCTION IF EXISTS revoke_guardian_email_verification_on_change() CASCADE;")
        await conn.execute("DROP FUNCTION IF EXISTS enforce_email_verification_same_school_refs() CASCADE;")
        await tr.commit()
        print("Rollback 014_email_verification_foundation completed successfully.")
    except Exception:
        await tr.rollback()
        raise
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(run_migration())
