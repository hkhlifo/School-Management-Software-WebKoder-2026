"""School communication emails: settings, exam schedules, results, reversals and notices.

Additive and idempotent. Existing rows keep their meaning: every new alert starts off except
announcements, which still need an administrator to write one and to choose email.

Needs 013 (notification tables and the immutable-school trigger function) and the ERP base
tables. Runs under the migration role. Under 02E principal routing, rerun
`python -m app.cli.configure_database_principals --enable-policies` afterwards so the four
new tables get the identity policies too.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.school_communications import (
    ExamSchedule,
    ExamSchedulePaper,
    FeePaymentReversal,
    ResultPublication,
)

NEW_TABLES = ("exam_schedules", "exam_schedule_papers", "result_publications", "fee_payment_reversals")
SCHOOL_PREDICATE = (
    "current_setting('app.bypass_rls', true) = 'true' "
    "OR school_id = NULLIF(current_setting('app.current_school_id', true), '')"
)

PLACEHOLDER_DUE_DATE = "EXTRACT(MONTH FROM due_date) = 12 AND EXTRACT(DAY FROM due_date) = 31"

# Composite foreign keys need a unique (school, id) pair on every table they point to.
UNIQUE_KEYS = (
    ("academic_years", "uq_academic_years_school_id_id", "school_id, id"),
    ("classes", "uq_classes_school_id_id", "school_id, id"),
    ("sections", "uq_sections_school_id_id", "school_id, id"),
    ("fee_payments", "uq_fee_payments_tenant_id_id", "tenant_id, id"),
    ("school_notices", "uq_school_notices_request_key", "school_id, request_key"),
)

NEW_COLUMNS = (
    ("school_notification_settings", "late_alerts_enabled", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("school_notification_settings", "homework_alerts_enabled", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("school_notification_settings", "exam_alerts_enabled", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("school_notification_settings", "result_alerts_enabled", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("school_notification_settings", "announcements_enabled", "BOOLEAN NOT NULL DEFAULT TRUE"),
    ("school_notification_settings", "fee_reminder_schedule", "JSONB"),
    ("school_notification_settings", "daily_email_limit", "INTEGER"),
    ("student_fee_ledgers", "due_date_confirmed", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("homework_assignments", "notification_revision", "INTEGER NOT NULL DEFAULT 1"),
    ("school_notices", "created_by_user_id", "VARCHAR(50) REFERENCES users(id) ON DELETE SET NULL"),
    ("school_notices", "class_ids", "JSONB"),
    ("school_notices", "section_ids", "JSONB"),
    ("school_notices", "send_email", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("school_notices", "cancelled_at", "TIMESTAMPTZ"),
    ("school_notices", "request_key", "VARCHAR(64)"),
)


def _add_constraint(table: str, name: str, definition: str) -> str:
    return f"""DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = '{name}' AND conrelid = '{table}'::regclass
            ) THEN
                ALTER TABLE {table} ADD CONSTRAINT {name} {definition};
            END IF;
        END$$"""


async def upgrade(session: AsyncSession) -> None:
    # Fail instead of queueing behind a long transaction and blocking live traffic.
    await session.execute(text("SET LOCAL lock_timeout = '15s'"))
    await session.execute(text("SELECT set_config('app.bypass_rls', 'true', true)"))
    for table, column, definition in NEW_COLUMNS:
        await session.execute(text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {definition}"))
    # Generated ledgers carry a 31 December placeholder. Any other date was entered by the school.
    await session.execute(text(
        "UPDATE student_fee_ledgers SET due_date_confirmed = TRUE "
        f"WHERE NOT due_date_confirmed AND NOT ({PLACEHOLDER_DUE_DATE})"
    ))
    for table, name, columns in UNIQUE_KEYS:
        await session.execute(text(_add_constraint(table, name, f"UNIQUE ({columns})")))
    await session.execute(text(_add_constraint(
        "school_notification_settings", "ck_school_notification_settings_daily_email_limit_nonneg",
        "CHECK (daily_email_limit IS NULL OR daily_email_limit >= 0)",
    )))

    connection = await session.connection()
    for model in (ExamSchedule, ExamSchedulePaper, ResultPublication, FeePaymentReversal):
        table = model.__table__
        await connection.run_sync(lambda conn, table=table: table.create(conn, checkfirst=True))

    statements = [
        "CREATE INDEX IF NOT EXISTS idx_ndel_school_submission "
        "ON notification_deliveries (school_id, submission_started_at) WHERE submission_started_at IS NOT NULL",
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
    statements.append("""DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sms_app_runtime') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON exam_schedules, exam_schedule_papers TO sms_app_runtime;
                GRANT SELECT, INSERT, UPDATE ON result_publications TO sms_app_runtime;
                GRANT SELECT, INSERT ON fee_payment_reversals TO sms_app_runtime;
            END IF;
        END$$""")
    for statement in statements:
        await session.execute(text(statement))


async def downgrade(session: AsyncSession) -> None:
    """Undo 024, but only while nothing recorded with it would be lost."""
    await session.execute(text("SET LOCAL lock_timeout = '15s'"))
    await session.execute(text("SELECT set_config('app.bypass_rls', 'true', true)"))
    in_use = await session.scalar(text(f"""
        SELECT EXISTS (SELECT 1 FROM exam_schedules)
            OR EXISTS (SELECT 1 FROM result_publications)
            OR EXISTS (SELECT 1 FROM fee_payment_reversals)
            OR EXISTS (SELECT 1 FROM school_notices
                       WHERE send_email OR request_key IS NOT NULL OR cancelled_at IS NOT NULL)
            OR EXISTS (SELECT 1 FROM homework_assignments WHERE notification_revision > 1)
            OR EXISTS (SELECT 1 FROM student_fee_ledgers WHERE due_date_confirmed AND {PLACEHOLDER_DUE_DATE})
            OR EXISTS (SELECT 1 FROM school_notification_settings
                       WHERE late_alerts_enabled OR homework_alerts_enabled OR exam_alerts_enabled
                          OR result_alerts_enabled OR NOT announcements_enabled
                          OR fee_reminder_schedule IS NOT NULL OR daily_email_limit IS NOT NULL)
    """))
    if in_use:
        raise RuntimeError("Migration 024 holds school data. Restore from a backup instead of reverting it.")
    for table in ("exam_schedule_papers", "exam_schedules", "result_publications", "fee_payment_reversals"):
        await session.execute(text(f"DROP TABLE IF EXISTS {table}"))
    await session.execute(text("DROP INDEX IF EXISTS idx_ndel_school_submission"))
    for table, name, _ in UNIQUE_KEYS:
        await session.execute(text(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}"))
    await session.execute(text(
        "ALTER TABLE school_notification_settings "
        "DROP CONSTRAINT IF EXISTS ck_school_notification_settings_daily_email_limit_nonneg"
    ))
    for table, column, _ in NEW_COLUMNS:
        await session.execute(text(f"ALTER TABLE {table} DROP COLUMN IF EXISTS {column}"))
