"""Register DBA-provisioned PostgreSQL login roles for the 02E cutover."""

import argparse
import asyncio
import json
import os
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.db.principal_policies import install_principal_policies, quote_identifier
from app.db.runtime_security import resolve_migration_database_url

SCOPED_PURPOSES = {"school", "worker"}
PURPOSES = SCOPED_PURPOSES | {"login", "platform_login", "platform", "token"}
TOKEN_FUNCTIONS = (
    "public.get_email_verification_challenge_by_digest(text)",
    "public.consume_email_verification_challenge_by_digest(text)",
    "public.ses_event_resolve_attempt(text, text)",
)


async def register_principal(session: AsyncSession, entry: dict) -> None:
    name = entry["role"]
    purpose = entry["purpose"]
    school_id = entry.get("school_id")
    raw_tenant = entry.get("tenant_id")
    tenant_id = UUID(raw_tenant) if raw_tenant else None
    if purpose not in PURPOSES:
        raise ValueError("Invalid database principal purpose")
    if purpose in SCOPED_PURPOSES:
        matched = await session.scalar(text(
            "SELECT EXISTS (SELECT 1 FROM public.tenants WHERE id = :tenant AND school_id = :school)"
        ), {"tenant": tenant_id, "school": school_id})
        if not matched:
            raise ValueError("School and tenant must refer to the same registration")
    elif school_id or tenant_id:
        raise ValueError("Service principals must be registered without a school")

    role_oid = await session.scalar(text("""
        SELECT r.oid FROM pg_catalog.pg_roles r
        WHERE r.rolname = :name AND r.rolcanlogin
          AND NOT (r.rolsuper OR r.rolbypassrls OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication)
          AND NOT has_schema_privilege(r.oid, 'public', 'CREATE')
          AND NOT has_schema_privilege(r.oid, 'erp_identity', 'CREATE')
          AND NOT EXISTS (
              SELECT 1 FROM pg_catalog.pg_class c
              JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
              WHERE n.nspname IN ('public', 'erp_identity') AND pg_has_role(r.oid, c.relowner, 'MEMBER')
          )
    """), {"name": name})
    if role_oid is None:
        raise ValueError("Database login is missing or privileged")

    await session.execute(text("""
        INSERT INTO erp_identity.principals(role_oid, purpose, school_id, tenant_id)
        VALUES (:role, :purpose, :school, :tenant)
        ON CONFLICT (role_oid) DO NOTHING
    """), {"role": role_oid, "purpose": purpose, "school": school_id, "tenant": tenant_id})
    existing = (
        await session.execute(text("""
            SELECT purpose, school_id, tenant_id, enabled FROM erp_identity.principals WHERE role_oid = :role
        """), {"role": role_oid})
    ).one()
    if tuple(existing) != (purpose, school_id, tenant_id, True):
        raise ValueError("Existing database login registration differs")

    role = quote_identifier(name)
    await session.execute(text(f"GRANT USAGE ON SCHEMA public, erp_identity TO {role}"))
    await session.execute(text(f"GRANT EXECUTE ON FUNCTION erp_identity.scope() TO {role}"))
    await session.execute(text(f"GRANT EXECUTE ON FUNCTION erp_identity.ready() TO {role}"))
    if purpose == "login":
        await session.execute(text(f"GRANT SELECT ON public.schools, public.tenants TO {role}"))
        await session.execute(text(
            f"GRANT EXECUTE ON FUNCTION erp_identity.lookup_school_login(text, text, text, boolean) TO {role}"
        ))
    if purpose == "token":
        for function in TOKEN_FUNCTIONS:
            await session.execute(text(f"GRANT EXECUTE ON FUNCTION {function} TO {role}"))
    if purpose == "platform_login":
        await session.execute(text(f"GRANT INSERT ON public.audit_logs TO {role}"))
        await session.execute(text(f"GRANT EXECUTE ON FUNCTION erp_identity.lookup_platform_login(text, text) TO {role}"))


async def enable_registered_principals(session: AsyncSession) -> int:
    shared_membership = await session.scalar(text("""
        SELECT EXISTS (
            SELECT 1 FROM erp_identity.principals a
            CROSS JOIN erp_identity.principals b
            WHERE a.enabled AND b.enabled AND a.role_oid <> b.role_oid
              AND pg_has_role(a.role_oid, b.role_oid, 'MEMBER')
        )
    """))
    if shared_membership:
        raise RuntimeError("Registered database logins must have independent memberships")
    for function in TOKEN_FUNCTIONS:
        previous_grants = (
            await session.execute(text("""
                SELECT r.rolname
                FROM pg_catalog.pg_proc f
                CROSS JOIN LATERAL aclexplode(f.proacl) g
                JOIN pg_catalog.pg_roles r ON r.oid = g.grantee
                LEFT JOIN erp_identity.principals p ON p.role_oid = r.oid
                WHERE f.oid = to_regprocedure(:function)
                  AND g.grantee <> f.proowner
                  AND NOT COALESCE(p.enabled AND p.purpose = 'token', false)
            """), {"function": function})
        ).scalars()
        await session.execute(text(f"REVOKE EXECUTE ON FUNCTION {function} FROM PUBLIC"))
        for role in set(previous_grants):
            await session.execute(text(
                f"REVOKE EXECUTE ON FUNCTION {function} FROM {quote_identifier(role)}"
            ))
    return await install_principal_policies(session)


async def configure(*, enable_policies: bool) -> None:
    entries = json.loads(os.environ["DATABASE_PRINCIPAL_REGISTRY"])
    if not isinstance(entries, list) or not entries:
        raise ValueError("A database principal registry is required")
    url = make_url(resolve_migration_database_url()).set(drivername="postgresql+asyncpg")
    engine = create_async_engine(url, hide_parameters=True)
    try:
        async with AsyncSession(engine) as session, session.begin():
            # The migration owner may need the legacy policy to see tenant metadata.
            await session.execute(text("SELECT set_config('app.bypass_rls', 'true', true)"))
            for entry in entries:
                await register_principal(session, entry)
            if enable_policies:
                count = await enable_registered_principals(session)
                print(f"Installed identity policies on {count} tables")
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--enable-policies", action="store_true")
    args = parser.parse_args()
    asyncio.run(configure(enable_policies=args.enable_policies))


if __name__ == "__main__":
    main()
