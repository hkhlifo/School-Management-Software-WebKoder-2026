"""
PostgreSQL Runtime Database Security & Role Separation Validation (Component 02C).

Enforces least-privilege role separation between:
  - Migration Role (`MIGRATION_DATABASE_URL`)
  - Application Runtime Role (`DATABASE_URL`)
  - Future Notification Worker Role (documented & provisioned via least-privilege template)

Never logs or exposes database URLs or credentials.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from typing import Any, List, Optional

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.config import IS_PRODUCTION, IS_TESTING

TEST_FALLBACK_DATABASE_URL = (
    "postgresql+asyncpg://postgres@localhost:5432/sms_db"
)

PRIVILEGED_BUILTIN_ROLES = {
    "pg_read_all_data",
    "pg_write_all_data",
    "pg_execute_server_program",
    "pg_read_server_files",
    "pg_write_server_files",
}


@dataclass(frozen=True)
class RuntimeRoleSecurityReport:
    role_name: str
    rolsuper: bool
    rolbypassrls: bool
    rolcreatedb: bool
    rolcreaterole: bool
    inherited_privileged_roles: List[str] = field(default_factory=list)
    schema_create_on_public: bool = False
    violations: List[str] = field(default_factory=list)

    @property
    def is_compliant(self) -> bool:
        return len(self.violations) == 0


def transaction_pooler_connect_args(url: Any) -> dict[str, Any]:
    """asyncpg options for a transaction-mode pooler such as Supabase port 6543 or PgBouncer.

    These poolers move each transaction to any server connection, so cached or named
    prepared statements break. DATABASE_TRANSACTION_POOLER is auto (Supabase 6543), 1 or 0.
    """
    mode = (os.getenv("DATABASE_TRANSACTION_POOLER") or "auto").strip().lower()
    parsed = make_url(url) if isinstance(url, str) else url
    detected = parsed.port == 6543 and (parsed.host or "").endswith(".pooler.supabase.com")
    if mode == "0" or (mode != "1" and not detected):
        return {}
    from uuid import uuid4

    return {
        "statement_cache_size": 0,
        "prepared_statement_cache_size": 0,
        "prepared_statement_name_func": lambda: f"__asyncpg_{uuid4()}__",
    }


def resolve_runtime_database_url() -> str:
    """Resolve the application runtime DATABASE_URL. Never falls back to MIGRATION_DATABASE_URL."""
    raw = (os.getenv("DATABASE_URL") or "").strip()
    if not raw:
        if IS_TESTING:
            return TEST_FALLBACK_DATABASE_URL
        raise RuntimeError(
            "FATAL SECURITY CONFIGURATION: DATABASE_URL environment variable is not configured."
        )
    return raw


def resolve_migration_database_url() -> str:
    """Resolve the migration database URL, preferring MIGRATION_DATABASE_URL over DATABASE_URL."""
    mig_url = (os.getenv("MIGRATION_DATABASE_URL") or "").strip()
    if IS_PRODUCTION:
        if not mig_url:
            raise RuntimeError("Production migrations require MIGRATION_DATABASE_URL.")
        runtime_user = make_url(resolve_runtime_database_url()).username
        migration_user = make_url(mig_url).username
        if not migration_user or migration_user == runtime_user:
            raise RuntimeError("Production migrations require a separate database role.")
    if mig_url:
        return mig_url
    return resolve_runtime_database_url()


async def inspect_runtime_db_role(conn: AsyncConnection) -> RuntimeRoleSecurityReport:
    """Inspect the active PostgreSQL role's privileges, inherited memberships, and schema DDL rights."""
    role_row = (
        await conn.execute(
            text(
                """
                SELECT
                    r.rolname,
                    r.rolsuper,
                    r.rolbypassrls,
                    r.rolcreatedb,
                    r.rolcreaterole,
                    r.rolreplication,
                    has_schema_privilege(current_user, 'public', 'CREATE') AS schema_create_public
                FROM pg_roles r
                WHERE r.rolname = current_user
                LIMIT 1;
                """
            )
        )
    ).first()

    if role_row is None:
        return RuntimeRoleSecurityReport(
            role_name="unknown",
            rolsuper=False,
            rolbypassrls=False,
            rolcreatedb=False,
            rolcreaterole=False,
            inherited_privileged_roles=[],
            schema_create_on_public=False,
            violations=["Unable to resolve current PostgreSQL role from pg_roles."],
        )

    inherited_rows = (
        await conn.execute(
            text(
                """
                WITH RECURSIVE role_tree AS (
                    SELECT m.roleid, m.member
                    FROM pg_auth_members m
                    JOIN pg_roles cur ON cur.oid = m.member
                    WHERE cur.rolname = current_user
                    UNION ALL
                    SELECT m.roleid, m.member
                    FROM pg_auth_members m
                    JOIN role_tree rt ON rt.roleid = m.member
                )
                SELECT DISTINCT pr.rolname, pr.rolsuper, pr.rolbypassrls, pr.rolcreatedb,
                    pr.rolcreaterole, pr.rolreplication
                FROM role_tree rt
                JOIN pg_roles pr ON pr.oid = rt.roleid;
                """
            )
        )
    ).all()

    inherited_privileged: List[str] = []
    for ir in inherited_rows:
        if (
            ir.rolsuper
            or ir.rolbypassrls
            or ir.rolcreatedb
            or ir.rolcreaterole
            or ir.rolreplication
            or ir.rolname in PRIVILEGED_BUILTIN_ROLES
        ):
            inherited_privileged.append(str(ir.rolname))

    violations: List[str] = []
    if role_row.rolsuper:
        violations.append(
            f"Runtime DB role '{role_row.rolname}' has SUPERUSER privilege (bypasses RLS)."
        )
    if role_row.rolbypassrls:
        violations.append(
            f"Runtime DB role '{role_row.rolname}' has BYPASSRLS privilege (bypasses RLS)."
        )
    if role_row.rolcreatedb:
        violations.append(
            f"Runtime DB role '{role_row.rolname}' has CREATEDB privilege."
        )
    if role_row.rolcreaterole:
        violations.append(
            f"Runtime DB role '{role_row.rolname}' has CREATEROLE privilege."
        )
    if role_row.rolreplication:
        violations.append("Runtime DB role has REPLICATION privilege.")
    if inherited_privileged:
        violations.append(
            f"Runtime DB role '{role_row.rolname}' inherits privileged role(s): "
            f"{', '.join(sorted(inherited_privileged))}."
        )
    if role_row.schema_create_public:
        violations.append(
            f"Runtime DB role '{role_row.rolname}' holds CREATE privilege on schema 'public'."
        )
    owns_application_tables = await conn.scalar(text("""
        SELECT EXISTS (
            SELECT 1
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname IN ('public', 'erp_identity')
              AND c.relkind IN ('r', 'p')
              AND pg_has_role(current_user, c.relowner, 'MEMBER')
        );
    """))
    if owns_application_tables:
        violations.append("Runtime DB role can act as an application table owner.")
    owns_database = await conn.scalar(text("""
        SELECT pg_has_role(current_user, datdba, 'MEMBER') FROM pg_catalog.pg_database
        WHERE datname = current_database()
    """))
    if owns_database:
        violations.append("Runtime DB role can act as the application database owner.")

    return RuntimeRoleSecurityReport(
        role_name=str(role_row.rolname),
        rolsuper=bool(role_row.rolsuper),
        rolbypassrls=bool(role_row.rolbypassrls),
        rolcreatedb=bool(role_row.rolcreatedb),
        rolcreaterole=bool(role_row.rolcreaterole),
        inherited_privileged_roles=sorted(inherited_privileged),
        schema_create_on_public=bool(role_row.schema_create_public),
        violations=violations,
    )


async def verify_runtime_database_security(
    engine: AsyncEngine,
    *,
    strict: Optional[bool] = None,
) -> RuntimeRoleSecurityReport:
    """
    Fail-closed startup validator for the runtime PostgreSQL role.
    Rejects SUPERUSER, BYPASSRLS, privileged role inheritance, and schema DDL rights
    when strict mode is enabled (IS_PRODUCTION or ENFORCE_DB_RUNTIME_SECURITY=1/true).
    """
    if strict is None:
        enforce_env = os.getenv("ENFORCE_DB_RUNTIME_SECURITY", "").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        strict = (IS_PRODUCTION or enforce_env) and not IS_TESTING

    async with engine.connect() as conn:
        report = await inspect_runtime_db_role(conn)

    if strict and not report.is_compliant:
        raise RuntimeError(
            "FATAL DATABASE RUNTIME SECURITY VIOLATION: "
            + " ".join(report.violations)
            + " Configure DATABASE_URL with a least-privilege NOSUPERUSER NOBYPASSRLS runtime role."
        )
    return report


MIGRATION_ROLE_SQL_TEMPLATE = """
-- 1. Migration & Schema Owner Role (used ONLY for migrations and bootstrap_saas)
CREATE ROLE sms_migrator WITH LOGIN PASSWORD '<STRONG_MIGRATOR_PASSWORD>' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
GRANT USAGE, CREATE ON SCHEMA public TO sms_migrator;
"""

RUNTIME_ROLE_SQL_TEMPLATE = """
-- 2. Application Runtime Role (used by FastAPI / Uvicorn API workers)
CREATE ROLE sms_app_runtime WITH LOGIN PASSWORD '<STRONG_RUNTIME_PASSWORD>' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM sms_app_runtime;
GRANT USAGE ON SCHEMA public TO sms_app_runtime;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO sms_app_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO sms_app_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE sms_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO sms_app_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE sms_migrator IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO sms_app_runtime;
"""

WORKER_ROLE_SQL_TEMPLATE = """
-- 3. Notification Worker Role (least-privilege email dispatcher). Grant the same list to every
--    02E worker login. It reads school records to write emails and changes only delivery state.
CREATE ROLE sms_notification_worker WITH LOGIN PASSWORD '<STRONG_WORKER_PASSWORD>' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
REVOKE ALL ON SCHEMA public FROM sms_notification_worker;
GRANT USAGE ON SCHEMA public TO sms_notification_worker;
GRANT SELECT ON schools, tenants, users, student_profiles, guardian_profiles,
    guardian_relationships, guardian_permissions, student_guardians, guardian_email_verifications,
    school_notification_settings, notification_templates, notification_preferences,
    notification_push_devices, academic_years, classes, sections, student_enrollments,
    attendance_sessions, student_attendance_records, homework_assignments,
    student_assessment_marks, school_notices, exam_schedules, exam_schedule_papers,
    result_publications, student_fee_ledgers, fee_structures, fee_payments,
    fee_payment_reversals TO sms_notification_worker;
GRANT SELECT, INSERT, UPDATE ON notification_outbox, notifications, notification_deliveries,
    email_suppressions, email_verification_challenges TO sms_notification_worker;
GRANT SELECT, UPDATE ON email_verification_invitations, email_verification_reminders,
    school_sender_identities, school_ses_bindings, school_ses_identities TO sms_notification_worker;
GRANT SELECT, INSERT ON ses_event_receipts TO sms_notification_worker;
GRANT INSERT ON audit_logs TO sms_notification_worker;
"""
