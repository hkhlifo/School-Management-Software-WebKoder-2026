"""Authenticated SES event receipts and the narrow event-to-school lookup (Component 03D)."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notifications import SesEventReceipt

SCHOOL_PREDICATE = (
    "current_setting('app.bypass_rls', true) = 'true' "
    "OR school_id = NULLIF(current_setting('app.current_school_id', true), '')"
)

# Resolves an authenticated SES event to exactly one real SES attempt and its school.
# It returns identifiers only, and nothing when the match is missing or ambiguous.
RESOLVE_FUNCTION = """
CREATE OR REPLACE FUNCTION ses_event_resolve_attempt(p_message_id TEXT, p_attempt_ref TEXT)
RETURNS TABLE(school_id VARCHAR, tenant_id UUID, attempt_id VARCHAR)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
#variable_conflict use_column
DECLARE
    v_prev_bypass TEXT := COALESCE(current_setting('app.bypass_rls', true), '');
BEGIN
    IF p_message_id IS NULL OR p_message_id !~ '^[A-Za-z0-9._-]{1,255}$' THEN
        RAISE EXCEPTION 'Invalid message id' USING ERRCODE = '22023';
    END IF;
    IF p_attempt_ref IS NOT NULL AND p_attempt_ref !~ '^[A-Za-z0-9_-]{1,50}$' THEN
        RAISE EXCEPTION 'Invalid attempt reference' USING ERRCODE = '22023';
    END IF;
    PERFORM set_config('app.bypass_rls', 'true', true);
    RETURN QUERY
        WITH m AS MATERIALIZED (
            SELECT d.school_id AS s, d.id AS a
            FROM notification_deliveries d
            WHERE d.provider_name = 'ses' AND d.provenance = 'REAL' AND d.channel = 'EMAIL'
              AND (d.provider_message_id = p_message_id
                   OR (p_attempt_ref IS NOT NULL AND d.id = p_attempt_ref AND d.provider_message_id IS NULL))
            LIMIT 2
        )
        SELECT m.s, t.id, m.a
        FROM m JOIN tenants t ON t.school_id = m.s
        WHERE (SELECT count(*) FROM m) = 1;
    PERFORM set_config('app.bypass_rls', v_prev_bypass, true);
END;
$$;
"""


async def upgrade(session: AsyncSession) -> None:
    await session.execute(text("""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'uq_notification_deliveries_school_id_id') THEN
                ALTER TABLE notification_deliveries
                    ADD CONSTRAINT uq_notification_deliveries_school_id_id UNIQUE (school_id, id);
            END IF;
        END$$
    """))
    connection = await session.connection()
    await connection.run_sync(lambda conn: SesEventReceipt.__table__.create(conn, checkfirst=True))
    statements = [
        "ALTER TABLE ses_event_receipts ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE ses_event_receipts FORCE ROW LEVEL SECURITY",
        "DROP POLICY IF EXISTS rls_tenant_isolation ON ses_event_receipts",
        f"CREATE POLICY rls_tenant_isolation ON ses_event_receipts "
        f"USING ({SCHOOL_PREDICATE}) WITH CHECK ({SCHOOL_PREDICATE})",
        "DROP TRIGGER IF EXISTS trg_ses_event_receipts_immutable_school ON ses_event_receipts",
        "CREATE TRIGGER trg_ses_event_receipts_immutable_school BEFORE UPDATE ON ses_event_receipts "
        "FOR EACH ROW EXECUTE FUNCTION prevent_notification_school_id_change()",
        RESOLVE_FUNCTION,
        "REVOKE ALL ON FUNCTION ses_event_resolve_attempt(TEXT, TEXT) FROM PUBLIC",
        """DO $$
           BEGIN
               IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sms_app_runtime') THEN
                   GRANT SELECT, INSERT ON ses_event_receipts TO sms_app_runtime;
                   GRANT EXECUTE ON FUNCTION ses_event_resolve_attempt(TEXT, TEXT) TO sms_app_runtime;
               END IF;
           END$$""",
    ]
    for statement in statements:
        await session.execute(text(statement))
