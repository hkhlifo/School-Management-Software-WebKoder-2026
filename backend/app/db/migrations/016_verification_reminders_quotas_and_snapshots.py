"""
Migration 016: Verification Reminders, Atomic Quotas, Bulk Snapshots, and Suppressions (Component 02D.3).

Creates:
  1. email_verification_bulk_job_items (durable keyset snapshot for interrupted bulk recovery)
  2. school_email_verification_quotas (atomic per-school daily quota reservation ledger)
  3. email_verification_reminders (max 2 automatic reminders: +3d, +7d after provider acceptance)
  4. email_suppressions (per-school permanent bounce, complaint, and admin suppression list)

Alters:
  - email_verification_invitations: adds `provider_accepted_at`, `delivery_correlation_ref`,
    `delivery_outcome`, `deferred_until`, `uq_evinv_school_id`, `'DEFERRED'` status, and
    expands active invitation unique indexes to include `'SENT'` (prevents duplicate invitations
    after dispatch).

Security & lifecycle triggers:
  - `ENABLE` + `FORCE ROW LEVEL SECURITY` on all 4 new tables.
  - Updates `revoke_guardian_email_verification_on_change`, `revoke_user_email_verification_on_change`,
    and `consume_email_verification_challenge_by_digest` to cancel pending reminders.
  - Adds `cancel_reminders_on_relationship_revoke` trigger on `guardian_relationships`.
"""

import asyncio
import os
from typing import Optional

import asyncpg

DEFAULT_DATABASE_URL = "postgresql://postgres@localhost:5432/sms_db"

NEW_TABLES_016 = [
    "email_verification_bulk_job_items",
    "school_email_verification_quotas",
    "email_verification_reminders",
    "email_suppressions",
]

DDL_STATEMENTS = [
    # 0. Alter email_verification_invitations idempotently
    """
    ALTER TABLE email_verification_invitations
        ADD COLUMN IF NOT EXISTS provider_accepted_at TIMESTAMPTZ,
        ADD COLUMN IF NOT EXISTS delivery_correlation_ref VARCHAR(128),
        ADD COLUMN IF NOT EXISTS delivery_outcome VARCHAR(32),
        ADD COLUMN IF NOT EXISTS deferred_until TIMESTAMPTZ;
    """,
    """
    DO $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint WHERE conname = 'uq_evinv_school_id'
        ) THEN
            ALTER TABLE email_verification_invitations
                ADD CONSTRAINT uq_evinv_school_id UNIQUE (school_id, id);
        END IF;
    END$$;
    """,
    """
    ALTER TABLE email_verification_invitations
        DROP CONSTRAINT IF EXISTS ck_email_verification_invitations_status_valid;
    ALTER TABLE email_verification_invitations
        ADD CONSTRAINT ck_email_verification_invitations_status_valid CHECK (
            status IN ('PENDING', 'PROCESSING', 'SENT', 'VERIFIED', 'FAILED', 'SKIPPED', 'CANCELLED', 'DEFERRED')
        );
    """,
    "DROP INDEX IF EXISTS uq_evinv_active_profile_email;",
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_evinv_active_profile_email
    ON email_verification_invitations (school_id, guardian_profile_id, normalized_email)
    WHERE guardian_profile_id IS NOT NULL AND status IN ('PENDING', 'PROCESSING', 'SENT');
    """,
    "DROP INDEX IF EXISTS uq_evinv_active_user_email;",
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_evinv_active_user_email
    ON email_verification_invitations (school_id, user_id, normalized_email)
    WHERE user_id IS NOT NULL AND guardian_profile_id IS NULL AND status IN ('PENDING', 'PROCESSING', 'SENT');
    """,
    "CREATE INDEX IF NOT EXISTS idx_evinv_school_corr_ref ON email_verification_invitations (school_id, delivery_correlation_ref);",

    # 1. email_verification_bulk_job_items
    """
    CREATE TABLE IF NOT EXISTS email_verification_bulk_job_items (
        id VARCHAR(50) PRIMARY KEY,
        school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
        bulk_job_id VARCHAR(50) NOT NULL,
        guardian_profile_id VARCHAR(64) NOT NULL REFERENCES guardian_profiles(id) ON DELETE CASCADE,
        user_id VARCHAR(50) REFERENCES users(id) ON DELETE SET NULL,
        normalized_email VARCHAR(254),
        status VARCHAR(24) NOT NULL DEFAULT 'PENDING',
        invitation_id VARCHAR(50),
        skip_reason VARCHAR(100),
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_evbji_job_guardian UNIQUE (school_id, bulk_job_id, guardian_profile_id),
        CONSTRAINT fk_evbji_school_bulk_job FOREIGN KEY (school_id, bulk_job_id)
            REFERENCES email_verification_bulk_jobs(school_id, id) ON DELETE CASCADE,
        CONSTRAINT fk_evbji_school_invitation FOREIGN KEY (school_id, invitation_id)
            REFERENCES email_verification_invitations(school_id, id) ON DELETE SET NULL,
        CONSTRAINT ck_email_verification_bulk_job_items_school_id_nonempty CHECK (btrim(school_id) <> ''),
        CONSTRAINT ck_email_verification_bulk_job_items_status_valid CHECK (
            status IN ('PENDING', 'PROCESSING', 'INVITED', 'SKIPPED', 'DEFERRED', 'FAILED')
        )
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_email_verification_bulk_job_items_id ON email_verification_bulk_job_items (id);",
    "CREATE INDEX IF NOT EXISTS ix_email_verification_bulk_job_items_school_id ON email_verification_bulk_job_items (school_id);",
    "CREATE INDEX IF NOT EXISTS ix_email_verification_bulk_job_items_bulk_job_id ON email_verification_bulk_job_items (bulk_job_id);",
    "CREATE INDEX IF NOT EXISTS ix_email_verification_bulk_job_items_guardian_profile_id ON email_verification_bulk_job_items (guardian_profile_id);",
    "CREATE INDEX IF NOT EXISTS idx_evbji_job_status_keyset ON email_verification_bulk_job_items (school_id, bulk_job_id, status, guardian_profile_id);",

    # 2. school_email_verification_quotas
    """
    CREATE TABLE IF NOT EXISTS school_email_verification_quotas (
        id VARCHAR(50) PRIMARY KEY,
        school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
        quota_date DATE NOT NULL,
        daily_limit INTEGER NOT NULL DEFAULT 2000,
        reserved_count INTEGER NOT NULL DEFAULT 0,
        consumed_count INTEGER NOT NULL DEFAULT 0,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_evq_school_date UNIQUE (school_id, quota_date),
        CONSTRAINT ck_school_email_verification_quotas_school_id_nonempty CHECK (btrim(school_id) <> ''),
        CONSTRAINT ck_school_email_verification_quotas_daily_limit_nonneg CHECK (daily_limit >= 0),
        CONSTRAINT ck_school_email_verification_quotas_reserved_nonneg CHECK (reserved_count >= 0),
        CONSTRAINT ck_school_email_verification_quotas_consumed_nonneg CHECK (consumed_count >= 0)
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_school_email_verification_quotas_id ON school_email_verification_quotas (id);",
    "CREATE INDEX IF NOT EXISTS ix_school_email_verification_quotas_school_id ON school_email_verification_quotas (school_id);",
    "CREATE INDEX IF NOT EXISTS ix_school_email_verification_quotas_quota_date ON school_email_verification_quotas (quota_date);",

    # 3. email_verification_reminders
    """
    CREATE TABLE IF NOT EXISTS email_verification_reminders (
        id VARCHAR(50) PRIMARY KEY,
        school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
        invitation_id VARCHAR(50) NOT NULL,
        guardian_profile_id VARCHAR(64) REFERENCES guardian_profiles(id) ON DELETE CASCADE,
        user_id VARCHAR(50) REFERENCES users(id) ON DELETE CASCADE,
        normalized_email VARCHAR(254) NOT NULL,
        reminder_number INTEGER NOT NULL,
        scheduled_for TIMESTAMPTZ NOT NULL,
        status VARCHAR(24) NOT NULL DEFAULT 'PENDING',
        idempotency_key VARCHAR(255) NOT NULL,
        outbox_id VARCHAR(50),
        last_challenge_id VARCHAR(50),
        cancel_reason VARCHAR(100),
        sent_at TIMESTAMPTZ,
        cancelled_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_evr_invitation_num UNIQUE (school_id, invitation_id, reminder_number),
        CONSTRAINT uq_evr_school_idempotency UNIQUE (school_id, idempotency_key),
        CONSTRAINT fk_evr_school_invitation FOREIGN KEY (school_id, invitation_id)
            REFERENCES email_verification_invitations(school_id, id) ON DELETE CASCADE,
        CONSTRAINT fk_evr_school_outbox FOREIGN KEY (school_id, outbox_id)
            REFERENCES notification_outbox(school_id, id) ON DELETE SET NULL,
        CONSTRAINT ck_email_verification_reminders_school_id_nonempty CHECK (btrim(school_id) <> ''),
        CONSTRAINT ck_email_verification_reminders_reminder_number_valid CHECK (reminder_number IN (1, 2)),
        CONSTRAINT ck_email_verification_reminders_status_valid CHECK (
            status IN ('PENDING', 'PROCESSING', 'SENT', 'CANCELLED', 'SKIPPED', 'FAILED')
        )
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_email_verification_reminders_id ON email_verification_reminders (id);",
    "CREATE INDEX IF NOT EXISTS ix_email_verification_reminders_school_id ON email_verification_reminders (school_id);",
    "CREATE INDEX IF NOT EXISTS ix_email_verification_reminders_invitation_id ON email_verification_reminders (invitation_id);",
    "CREATE INDEX IF NOT EXISTS ix_email_verification_reminders_guardian_profile_id ON email_verification_reminders (guardian_profile_id);",
    "CREATE INDEX IF NOT EXISTS ix_email_verification_reminders_user_id ON email_verification_reminders (user_id);",
    "CREATE INDEX IF NOT EXISTS idx_evr_school_status_sched ON email_verification_reminders (school_id, status, scheduled_for);",

    # 4. email_suppressions
    """
    CREATE TABLE IF NOT EXISTS email_suppressions (
        id VARCHAR(50) PRIMARY KEY,
        school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
        normalized_email VARCHAR(254) NOT NULL,
        suppression_type VARCHAR(32) NOT NULL,
        reason VARCHAR(255),
        source_provider VARCHAR(64),
        source_correlation_ref VARCHAR(255),
        is_active BOOLEAN NOT NULL DEFAULT TRUE,
        suppressed_at TIMESTAMPTZ NOT NULL,
        lifted_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT ck_email_suppressions_school_id_nonempty CHECK (btrim(school_id) <> ''),
        CONSTRAINT ck_email_suppressions_normalized_email_nonempty CHECK (btrim(normalized_email) <> ''),
        CONSTRAINT ck_email_suppressions_suppression_type_valid CHECK (
            suppression_type IN ('PERMANENT_BOUNCE', 'COMPLAINT', 'ADMIN_SUPPRESSED')
        )
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_email_suppressions_id ON email_suppressions (id);",
    "CREATE INDEX IF NOT EXISTS ix_email_suppressions_school_id ON email_suppressions (school_id);",
    "CREATE INDEX IF NOT EXISTS idx_esup_school_email ON email_suppressions (school_id, normalized_email);",
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_esup_school_active_email
    ON email_suppressions (school_id, normalized_email)
    WHERE is_active IS TRUE;
    """,
]

TRIGGER_AND_LIFECYCLE_SQL = """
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
          AND status IN ('PENDING', 'PROCESSING', 'SENT', 'DEFERRED')
          AND (new_norm = '' OR normalized_email <> new_norm);

        UPDATE email_verification_reminders
        SET
            status = 'CANCELLED',
            cancel_reason = 'EMAIL_CHANGED',
            cancelled_at = COALESCE(cancelled_at, NOW()),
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
          AND inv.status IN ('PENDING', 'PROCESSING', 'SENT', 'DEFERRED')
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

        UPDATE email_verification_reminders r
        SET
            status = 'CANCELLED',
            cancel_reason = 'EMAIL_CHANGED',
            cancelled_at = COALESCE(r.cancelled_at, NOW()),
            updated_at = NOW()
        WHERE r.school_id = NEW.school_id
          AND r.status IN ('PENDING', 'PROCESSING')
          AND (
              r.user_id = NEW.id
              OR r.guardian_profile_id IN (
                  SELECT gp.id
                  FROM guardian_profiles gp
                  WHERE gp.school_id = NEW.school_id
                    AND gp.user_id = NEW.id
                    AND lower(btrim(COALESCE(gp.relationship_contact_email, ''))) IN ('', old_norm)
              )
          )
          AND (new_norm = '' OR r.normalized_email <> new_norm);

        PERFORM set_config('app.current_school_id', prev_school, true);
        PERFORM set_config('app.bypass_rls', CASE WHEN prev_bypass = '' THEN 'false' ELSE prev_bypass END, true);
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION cancel_reminders_on_relationship_revoke()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    prev_bypass TEXT := COALESCE(current_setting('app.bypass_rls', true), '');
    prev_school TEXT := COALESCE(current_setting('app.current_school_id', true), '');
    has_other_active BOOLEAN := FALSE;
BEGIN
    IF upper(COALESCE(NEW.status, '')) <> 'ACTIVE'
       OR upper(COALESCE(NEW.access_status, '')) <> 'ACTIVE'
       OR upper(COALESCE(NEW.verification_status, '')) IN ('REVOKED', 'REJECTED')
    THEN
        PERFORM set_config('app.bypass_rls', 'false', true);
        PERFORM set_config('app.current_school_id', NEW.school_id, true);

        SELECT EXISTS (
            SELECT 1
            FROM guardian_relationships gr
            WHERE gr.school_id = NEW.school_id
              AND gr.guardian_profile_id = NEW.guardian_profile_id
              AND upper(gr.status) = 'ACTIVE'
              AND upper(gr.access_status) = 'ACTIVE'
              AND upper(gr.verification_status) NOT IN ('REVOKED', 'REJECTED')
        ) INTO has_other_active;

        IF NOT has_other_active THEN
            UPDATE email_verification_reminders
            SET
                status = 'CANCELLED',
                cancel_reason = 'GUARDIAN_ACCESS_REVOKED',
                cancelled_at = COALESCE(cancelled_at, NOW()),
                updated_at = NOW()
            WHERE school_id = NEW.school_id
              AND guardian_profile_id = NEW.guardian_profile_id
              AND status IN ('PENDING', 'PROCESSING');
        END IF;

        PERFORM set_config('app.current_school_id', prev_school, true);
        PERFORM set_config('app.bypass_rls', CASE WHEN prev_bypass = '' THEN 'false' ELSE prev_bypass END, true);
    END IF;
    RETURN NEW;
END;
$$;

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
      AND status IN ('PENDING', 'PROCESSING', 'SENT', 'DEFERRED')
      AND (
          (v_challenge.guardian_profile_id IS NOT NULL AND guardian_profile_id = v_challenge.guardian_profile_id)
          OR (v_challenge.user_id IS NOT NULL AND user_id = v_challenge.user_id)
      );

    UPDATE email_verification_reminders
    SET
        status = 'CANCELLED',
        cancel_reason = 'VERIFIED',
        cancelled_at = v_now,
        updated_at = v_now
    WHERE school_id = v_challenge.school_id
      AND normalized_email = v_challenge.normalized_email
      AND status IN ('PENDING', 'PROCESSING')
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


async def _attach_relationship_revoke_trigger(conn: asyncpg.Connection) -> None:
    await conn.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_tables WHERE schemaname = 'public' AND tablename = 'guardian_relationships'
            ) THEN
                DROP TRIGGER IF EXISTS trg_guardian_rel_revoke_reminders ON guardian_relationships;
                CREATE TRIGGER trg_guardian_rel_revoke_reminders
                    AFTER UPDATE OF status, access_status, verification_status ON guardian_relationships
                    FOR EACH ROW
                    EXECUTE FUNCTION cancel_reminders_on_relationship_revoke();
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
                GRANT SELECT, INSERT, UPDATE, DELETE ON
                    email_verification_bulk_job_items,
                    school_email_verification_quotas,
                    email_verification_reminders,
                    email_suppressions
                TO sms_app_runtime;
            END IF;
        END$$;
        """
    )


async def upgrade_connection(conn: asyncpg.Connection) -> None:
    for stmt in DDL_STATEMENTS:
        await conn.execute(stmt)

    await conn.execute(TRIGGER_AND_LIFECYCLE_SQL)

    for tbl in NEW_TABLES_016:
        await _attach_triggers(conn, tbl)
        await _enable_rls_policy(conn, tbl)

    await _attach_relationship_revoke_trigger(conn)
    await _grant_runtime_privileges(conn)


async def run_migration(database_url: Optional[str] = None) -> None:
    conn = await asyncpg.connect(_resolve_database_url(database_url))
    tr = conn.transaction()
    await tr.start()
    try:
        await upgrade_connection(conn)
        await tr.commit()
        print("Migration 016_verification_reminders_quotas_and_snapshots executed successfully!")
    except Exception:
        await tr.rollback()
        raise
    finally:
        await conn.close()


async def rollback_migration(database_url: Optional[str] = None) -> None:
    """Explicit rollback routine for Component 02D.3 (never called by run_migrations.py)."""
    conn = await asyncpg.connect(_resolve_database_url(database_url))
    tr = conn.transaction()
    await tr.start()
    try:
        await conn.execute(
            "DROP TRIGGER IF EXISTS trg_guardian_rel_revoke_reminders ON guardian_relationships;"
        )
        for tbl in reversed(NEW_TABLES_016):
            await conn.execute(f"DROP TABLE IF EXISTS {tbl} CASCADE;")
        await conn.execute("DROP FUNCTION IF EXISTS cancel_reminders_on_relationship_revoke() CASCADE;")
        await tr.commit()
        print("Rollback 016_verification_reminders_quotas_and_snapshots completed successfully.")
    except Exception:
        await tr.rollback()
        raise
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(run_migration())
