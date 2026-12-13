"""
Migration 012: Harden PostgreSQL RLS policies for users, audit_logs, and idempotency_records.

Restricts `users` and `audit_logs` so tenant sessions cannot read platform-level
(school_id IS NULL) super_admin accounts or platform audit logs, and enables
FORCE ROW LEVEL SECURITY on `idempotency_records`.
"""

import asyncio
import os
import asyncpg

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres@localhost:5432/sms_db",
).replace("postgresql+asyncpg://", "postgresql://")


async def _enable_rls_policy(
    conn: asyncpg.Connection,
    table_name: str,
    using_predicate: str,
    check_predicate: str = None,
) -> None:
    check_clause = check_predicate or using_predicate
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
                    USING ({using_predicate})
                    WITH CHECK ({check_clause});
            END IF;
        END$$;
        """
    )


async def upgrade_connection(conn: asyncpg.Connection) -> None:
    school_pred = (
        "current_setting('app.bypass_rls', true) = 'true' "
        "OR school_id = NULLIF(current_setting('app.current_school_id', true), '')"
    )
    for tbl in ("users", "audit_logs", "idempotency_records"):
        await _enable_rls_policy(conn, tbl, school_pred)


async def run_migration():
    conn = await asyncpg.connect(DATABASE_URL)
    tr = conn.transaction()
    await tr.start()
    try:
        await upgrade_connection(conn)
        await tr.commit()
        print("Migration 012 completed successfully.")
    except Exception:
        await tr.rollback()
        raise
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(run_migration())
