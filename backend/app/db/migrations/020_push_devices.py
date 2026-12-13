"""Install the simulation push device registry with school isolation."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notifications import NotificationPushDevice


async def upgrade(session: AsyncSession) -> None:
    connection = await session.connection()
    await connection.run_sync(
        lambda conn: NotificationPushDevice.__table__.create(conn, checkfirst=True)
    )
    for statement in (
        "ALTER TABLE notification_push_devices ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE notification_push_devices FORCE ROW LEVEL SECURITY",
        "DROP POLICY IF EXISTS rls_tenant_isolation ON notification_push_devices",
        """CREATE POLICY rls_tenant_isolation ON notification_push_devices USING (
               school_id = nullif(current_setting('app.current_school_id', true), '')
               AND EXISTS (
                   SELECT 1 FROM pg_catalog.pg_database
                   WHERE datname = current_database()
                     AND shobj_description(oid, 'pg_database') = 'sms:notification-outbox:synthetic-only'
               )
           ) WITH CHECK (
               school_id = nullif(current_setting('app.current_school_id', true), '')
               AND EXISTS (
                   SELECT 1 FROM pg_catalog.pg_database
                   WHERE datname = current_database()
                     AND shobj_description(oid, 'pg_database') = 'sms:notification-outbox:synthetic-only'
               )
           )""",
    ):
        await session.execute(text(statement))
