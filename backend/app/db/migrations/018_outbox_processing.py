"""Add claims, ambiguity holds and submission provenance to the outbox."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def upgrade(session: AsyncSession) -> None:
    statements = (
        "ALTER TABLE notification_outbox ADD COLUMN IF NOT EXISTS claim_token VARCHAR(32), "
        "ADD COLUMN IF NOT EXISTS lease_expires_at TIMESTAMPTZ",
        "ALTER TABLE notification_outbox DROP CONSTRAINT IF EXISTS ck_notification_outbox_status_valid, "
        "DROP CONSTRAINT IF EXISTS ck_notification_outbox_claim_lease_valid",
        "ALTER TABLE notification_outbox ADD CONSTRAINT ck_notification_outbox_status_valid "
        "CHECK (status IN ('PENDING','PROCESSING','PROCESSED','FAILED','CANCELLED','HELD')), "
        "ADD CONSTRAINT ck_notification_outbox_claim_lease_valid CHECK ("
        "(claim_token IS NULL AND lease_expires_at IS NULL) OR "
        "(claim_token IS NOT NULL AND lease_expires_at IS NOT NULL AND status = 'PROCESSING'))",
        "CREATE INDEX IF NOT EXISTS idx_nout_school_lease "
        "ON notification_outbox (school_id, lease_expires_at) WHERE status = 'PROCESSING'",
        "ALTER TABLE notification_deliveries ADD COLUMN IF NOT EXISTS provenance VARCHAR(20) "
        "NOT NULL DEFAULT 'LEGACY_UNKNOWN', ADD COLUMN IF NOT EXISTS submission_started_at TIMESTAMPTZ",
        "ALTER TABLE notification_deliveries DROP CONSTRAINT IF EXISTS ck_notification_deliveries_provenance_valid",
        "ALTER TABLE notification_deliveries ADD CONSTRAINT ck_notification_deliveries_provenance_valid "
        "CHECK (provenance IN ('SIMULATED','REAL','LEGACY_UNKNOWN') "
        "AND (submission_started_at IS NULL OR provenance <> 'LEGACY_UNKNOWN'))",
        """CREATE OR REPLACE FUNCTION public.keep_notification_delivery_provenance()
           RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
           BEGIN
               IF OLD.provenance IS DISTINCT FROM NEW.provenance THEN
                   RAISE EXCEPTION 'Delivery provenance is immutable';
               END IF;
               RETURN NEW;
           END;
           $$""",
        "DROP TRIGGER IF EXISTS trg_notification_delivery_provenance ON notification_deliveries",
        "CREATE TRIGGER trg_notification_delivery_provenance BEFORE UPDATE OF provenance "
        "ON notification_deliveries FOR EACH ROW EXECUTE FUNCTION public.keep_notification_delivery_provenance()",
    )
    for statement in statements:
        await session.execute(text(statement))
    # The migration role can classify prior in-flight rows across schools.
    previous_bypass = await session.scalar(text("SELECT current_setting('app.bypass_rls', true)"))
    await session.execute(text("SELECT set_config('app.bypass_rls', 'true', true)"))
    await session.execute(text(
        "UPDATE notification_outbox SET status = 'HELD', last_error_code = "
        "'PREVIOUS_SUBMISSION_UNCERTAIN', last_error_message = NULL "
        "WHERE status = 'PROCESSING' AND claim_token IS NULL"
    ))
    await session.execute(
        text("SELECT set_config('app.bypass_rls', :value, true)"),
        {"value": previous_bypass or "false"},
    )
