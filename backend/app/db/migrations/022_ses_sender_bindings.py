"""SES tenant bindings, exclusive domain identities and sender links (Component 03B)."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notifications import SchoolSesBinding, SchoolSesIdentity

NEW_TABLES = ("school_ses_bindings", "school_ses_identities")
SCHOOL_PREDICATE = (
    "current_setting('app.bypass_rls', true) = 'true' "
    "OR school_id = NULLIF(current_setting('app.current_school_id', true), '')"
)

# Answers one question across schools without exposing any row: does another school
# hold an active claim on this domain, a parent of it, or a subdomain of it?
CONFLICT_FUNCTION = """
CREATE OR REPLACE FUNCTION ses_identity_claim_conflicts(p_identity TEXT)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
DECLARE
    v_school TEXT := NULLIF(current_setting('app.current_school_id', true), '');
    v_prev_bypass TEXT := COALESCE(current_setting('app.bypass_rls', true), '');
    v_conflict BOOLEAN;
BEGIN
    IF v_school IS NULL THEN
        RAISE EXCEPTION 'School context is required' USING ERRCODE = '42501';
    END IF;
    IF p_identity IS NULL OR p_identity !~ '^[a-z0-9.-]{1,253}$' THEN
        RAISE EXCEPTION 'Invalid identity' USING ERRCODE = '22023';
    END IF;
    PERFORM set_config('app.bypass_rls', 'true', true);
    SELECT EXISTS (
        SELECT 1 FROM school_ses_identities i
        WHERE i.revoked_at IS NULL
          AND i.school_id <> v_school
          AND (
              i.identity_name = p_identity
              OR right(p_identity, char_length(i.identity_name) + 1) = '.' || i.identity_name
              OR right(i.identity_name, char_length(p_identity) + 1) = '.' || p_identity
          )
    ) INTO v_conflict;
    PERFORM set_config('app.bypass_rls', v_prev_bypass, true);
    RETURN v_conflict;
END;
$$;
"""


async def upgrade(session: AsyncSession) -> None:
    connection = await session.connection()
    await connection.run_sync(lambda conn: SchoolSesBinding.__table__.create(conn, checkfirst=True))
    await connection.run_sync(lambda conn: SchoolSesIdentity.__table__.create(conn, checkfirst=True))

    statements = [
        "ALTER TABLE school_sender_identities ADD COLUMN IF NOT EXISTS ses_identity_id VARCHAR(50)",
        """DO $$
           BEGIN
               IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_ssi_school_ses_identity') THEN
                   ALTER TABLE school_sender_identities
                       ADD CONSTRAINT fk_ssi_school_ses_identity
                       FOREIGN KEY (school_id, ses_identity_id)
                       REFERENCES school_ses_identities (school_id, id) ON DELETE RESTRICT;
               END IF;
           END$$""",
    ]
    for table in NEW_TABLES:
        statements += [
            f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
            f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
            f"DROP POLICY IF EXISTS rls_tenant_isolation ON {table}",
            f"CREATE POLICY rls_tenant_isolation ON {table} "
            f"USING ({SCHOOL_PREDICATE}) WITH CHECK ({SCHOOL_PREDICATE})",
            f"DROP TRIGGER IF EXISTS trg_{table}_immutable_school ON {table}",
            f"CREATE TRIGGER trg_{table}_immutable_school BEFORE UPDATE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION prevent_notification_school_id_change()",
        ]
    statements += [
        CONFLICT_FUNCTION,
        "REVOKE ALL ON FUNCTION ses_identity_claim_conflicts(TEXT) FROM PUBLIC",
        "GRANT EXECUTE ON FUNCTION ses_identity_claim_conflicts(TEXT) TO CURRENT_USER",
        """DO $$
           BEGIN
               IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sms_app_runtime') THEN
                   GRANT SELECT, INSERT, UPDATE ON school_ses_bindings, school_ses_identities TO sms_app_runtime;
                   GRANT EXECUTE ON FUNCTION ses_identity_claim_conflicts(TEXT) TO sms_app_runtime;
               END IF;
           END$$""",
    ]
    for statement in statements:
        await session.execute(text(statement))
