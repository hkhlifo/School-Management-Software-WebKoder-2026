"""Install identity-based RLS in an owner-managed transaction during the 02E cutover."""

import re

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


def quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


async def install_principal_policies(session: AsyncSession) -> int:
    """Apply only after staging all principals and grants.

    Retain owner-only legacy policies for migration and existing definer functions.
    Add a restrictive policy so a permissive legacy policy cannot widen access.
    """
    inventory = (
        await session.execute(text("""
            SELECT c.relname, pg_get_userbyid(c.relowner) AS owner, c.relrowsecurity,
                array_agg(a.attname::text) AS columns,
                bool_or(a.attname = 'tenant_id' AND a.atttypid = 'uuid'::regtype) AS uuid_tenant
            FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid
            WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
              AND a.attnum > 0 AND NOT a.attisdropped
            GROUP BY c.oid
            ORDER BY c.relname
        """))
    ).all()
    privileges = {
        row.purpose
        for row in (await session.execute(text("""
            SELECT DISTINCT purpose FROM erp_identity.principals WHERE enabled
        """))).all()
    }
    if not {"school", "worker", "login", "platform_login", "platform", "token"} <= privileges:
        raise RuntimeError("Register all required database principal types before cutover")

    applied = 0
    for relation in inventory:
        table = relation.relname
        columns = set(relation.columns)
        if table == "schools":
            scoped = "p.school_id = id"
        elif table == "tenants":
            scoped = "p.tenant_id = id AND p.school_id = school_id"
        elif "school_id" in columns and "tenant_id" in columns:
            scoped = "p.school_id::text = school_id::text AND p.tenant_id::text = tenant_id::text"
        elif "school_id" in columns:
            scoped = "p.school_id::text = school_id::text"
        elif "tenant_id" in columns:
            scoped = (
                "p.tenant_id = tenant_id" if relation.uuid_tenant
                else "p.school_id::text = tenant_id::text"
            )
        elif relation.relrowsecurity:
            raise RuntimeError(f"Review the scope of existing RLS table {table}")
        else:
            continue

        # Alias outer columns explicitly as erp_identity.scope has the same column names.
        qualified = f"public.{quote_identifier(table)}"
        scoped = re.sub(r"(?<![.\w])(school_id|tenant_id|id)\b", f"{qualified}.\\1", scoped)
        shared_subject = f"{qualified}.school_id IS NULL" if table == "subjects" else "false"
        school_scope = f"p.purpose IN ('school', 'worker') AND ({scoped})"
        login_scope = {
            "schools": "true",
            "tenants": "true",
        }.get(table, "false")
        select_scope = (
            f"{school_scope} OR (p.purpose = 'school' AND {shared_subject}) "
            f"OR (p.purpose = 'login' AND ({login_scope})) OR p.purpose = 'platform'"
        )
        write_scope = f"{school_scope} OR p.purpose = 'platform'"
        read = f"EXISTS (SELECT 1 FROM erp_identity.scope() p WHERE {select_scope})"
        write = f"EXISTS (SELECT 1 FROM erp_identity.scope() p WHERE {write_scope})"
        insert_scope = write
        if table == "audit_logs":
            insert_scope += (
                f" OR ({qualified}.school_id IS NULL AND {qualified}.action = 'SUPER_ADMIN_LOGIN' "
                "AND EXISTS (SELECT 1 FROM erp_identity.scope() p WHERE p.purpose = 'platform_login'))"
            )
        owner = "'" + relation.owner.replace("'", "''") + "'"
        trusted_definer = f"current_user::text = {owner}"
        await session.execute(text(f"ALTER TABLE {qualified} ENABLE ROW LEVEL SECURITY"))
        await session.execute(text(f"ALTER TABLE {qualified} FORCE ROW LEVEL SECURITY"))
        if not relation.relrowsecurity:
            await session.execute(text(
                f"CREATE POLICY identity_schema_owner ON {qualified} "
                f"USING ({trusted_definer}) WITH CHECK ({trusted_definer})"
            ))
        for operation, using, check in (
            ("SELECT", read, None), ("INSERT", None, insert_scope),
            ("UPDATE", write, write), ("DELETE", write, None),
        ):
            for restrictive, prefix in ((True, "identity_limit"), (False, "identity_access")):
                name = f"{prefix}_{operation.lower()}"
                await session.execute(text(f"DROP POLICY IF EXISTS {name} ON {qualified}"))
                clauses = []
                for expression, keyword in ((using, "USING"), (check, "WITH CHECK")):
                    if expression:
                        guard = f"{trusted_definer} OR ({expression})" if restrictive else expression
                        if not restrictive and operation == "SELECT" and table in {"users", "student_profiles"}:
                            guard += (
                                f" OR ({trusted_definer} AND EXISTS "
                                "(SELECT 1 FROM erp_identity.scope() p WHERE p.purpose = 'login'"
                                + (" OR p.purpose = 'platform_login'" if table == "users" else "") + "))"
                            )
                        clauses.append(f"{keyword} ({guard})")
                mode = "RESTRICTIVE" if restrictive else "PERMISSIVE"
                await session.execute(text(
                    f"CREATE POLICY {name} ON {qualified} AS {mode} FOR {operation} "
                    + " ".join(clauses)
                ))
        applied += 1
    await session.execute(text("UPDATE erp_identity.cutover SET enabled = true WHERE id"))
    return applied
