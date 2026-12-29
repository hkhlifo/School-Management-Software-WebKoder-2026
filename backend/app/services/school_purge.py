"""Reversible archive first. A permanent purge needs a fresh, verified school export."""

import asyncio
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import Base
from app.models.audit import AuditLog
from app.models.tenant import Tenant, TenantStatus


RETAIN = {
    "tenant_billing_invoices", "school_subscription_invoices", "fee_payments",
    "fee_payment_reversals", "student_fee_ledgers", "student_fee_assignments", "pos_cash_transactions",
    "cashier_sessions", "expenses", "payroll_records", "vendor_payments",
    "attendance_audit_logs", "platform_audit_logs",
}


def purge_available_at(tenant: Tenant) -> datetime | None:
    if tenant.status == TenantStatus.ARCHIVED.value and tenant.archived_at:
        return tenant.archived_at + timedelta(days=30)
    return None


def _save_backup(tenant: Tenant, records: dict[str, list[str]]) -> tuple[str, str]:
    folder = os.environ.get("SCHOOL_PURGE_BACKUP_DIR")
    if not folder and os.getenv("ENVIRONMENT", "").lower() in {"dev", "development", "local"}:
        local = Path.home() / ".webkoder" / "school-backups"
        local.mkdir(mode=0o700, parents=True, exist_ok=True)
        folder = str(local)
    if not folder or not Path(folder).is_absolute():
        raise HTTPException(409, "Configure a private school backup directory before permanent deletion.")
    root = Path(folder)
    if not root.is_dir() or root.is_symlink() or (os.name == "posix" and root.stat().st_mode & 0o077):
        raise HTTPException(409, "A private school backup directory is required.")
    path = root / f"{tenant.id}-{uuid4().hex}.json.gz"
    content = json.dumps({
        "version": 1, "tenant_id": str(tenant.id), "school_id": tenant.school_id,
        "archived_at": tenant.archived_at.isoformat(), "rows": records,
    }, ensure_ascii=False).encode()
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as output:
        output.write(gzip.compress(content))
        output.flush()
        os.fsync(output.fileno())
    if gzip.decompress(path.read_bytes()) != content:
        raise HTTPException(409, "School backup verification failed.")
    return path.name, hashlib.sha256(content).hexdigest()


async def _purge(session: AsyncSession, tenant: Tenant, actor: str) -> None:
    params = {"tid": tenant.id, "sid": tenant.school_id}
    school = await session.scalar(text(
        "SELECT code FROM public.schools WHERE id = :sid AND NOT is_active FOR UPDATE"
    ), params)
    if school != tenant.school_code:
        raise HTTPException(409, "Check the archived school identity and access state.")

    # Read the database's actual columns. Legacy invoices use a UUID school_id,
    # while the current fee tables use a textual tenant_id for the school key.
    fields = (await session.execute(text("""
        SELECT c.table_name, c.column_name, c.udt_name FROM information_schema.columns c
        JOIN pg_catalog.pg_tables t ON t.schemaname = c.table_schema AND t.tablename = c.table_name
        WHERE c.table_schema = 'public' AND c.column_name IN ('school_id', 'tenant_id')
    """))).all()
    predicates = {}
    for name, column, kind in fields:
        if name in {"audit_logs", "tenants", "schools"}:
            continue
        if not name.isidentifier() or kind not in {"uuid", "varchar", "text"}:
            raise HTTPException(409, "Review the school schema before purging.")
        parameter = "tid" if kind == "uuid" else "sid"
        predicates.setdefault(name, []).append(f'p."{column}" = :{parameter}')
    scopes = {name: " OR ".join(clauses) for name, clauses in predicates.items()}
    scopes.update(tenants="p.id = :tid", schools="p.id = :sid")
    records = {}
    for name, predicate in scopes.items():
        rows = (await session.scalars(text(
            f'SELECT to_jsonb(p)::text FROM public."{name}" p WHERE {predicate} FOR UPDATE'
        ), params)).all()
        if not rows:
            continue
        if name in RETAIN:
            raise HTTPException(409, "Financial or audit records require retention. Keep this school archived.")
        if name not in Base.metadata.tables or len(predicates.get(name, [])) > 1:
            raise HTTPException(409, "Additional school records require review. Keep this school archived.")
        records[name] = list(rows)
    if not {"tenants", "schools"} <= records.keys():
        raise HTTPException(409, "The archived school could not be fully backed up.")

    # Refuse cascading changes to unexported rows, including legacy dependencies.
    # PostgreSQL formats identifiers from its FK catalog, never from request data.
    references = (await session.execute(text("""
        SELECT parent.relname, format('%I.%I', ns.nspname, child.relname),
               string_agg(format('c.%I = p.%I', ca.attname, pa.attname), ' AND ')
        FROM pg_constraint f
        JOIN pg_class parent ON parent.oid = f.confrelid
        JOIN pg_class child ON child.oid = f.conrelid
        JOIN pg_namespace ns ON ns.oid = child.relnamespace
        CROSS JOIN LATERAL unnest(f.conkey, f.confkey) AS cols(child_col, parent_col)
        JOIN pg_attribute ca ON ca.attrelid = child.oid AND ca.attnum = cols.child_col
        JOIN pg_attribute pa ON pa.attrelid = parent.oid AND pa.attnum = cols.parent_col
        WHERE f.contype = 'f' AND parent.relnamespace = 'public'::regnamespace
          AND f.confdeltype IN ('c','n','d')
          AND NOT (f.conrelid = 'public.audit_logs'::regclass AND f.confdeltype = 'n')
        GROUP BY f.oid, parent.relname, ns.nspname, child.relname
    """))).all()
    backup, checksum = await asyncio.to_thread(_save_backup, tenant, records)
    await session.execute(text("SELECT set_config('app.authorized_purge', :id, true)"), {"id": str(tenant.id)})
    order = [table.name for table in reversed(Base.metadata.sorted_tables)
             if table.name in records and table.name not in ("schools", "tenants")]
    for name in [*order, "tenants", "schools"]:
        predicate = scopes[name]
        for parent, child, join in references:
            if parent == name and await session.scalar(text(
                f'SELECT EXISTS (SELECT FROM public."{name}" p JOIN {child} c ON {join} WHERE {predicate})'
            ), params):
                raise HTTPException(409, "Linked records require retention. Keep the school archived.")
        result = await session.execute(text(f'DELETE FROM public."{name}" p WHERE {predicate}'), params)
        if result.rowcount != len(records[name]):
            raise HTTPException(409, "School data changed during backup. Deletion cancelled.")
    session.add(AuditLog(
        school_id=None, actor_user_id=actor, action="SUPER_ADMIN_DELETED_TENANT",
        target_type="tenant", target_id=str(tenant.id),
        details=json.dumps({"school_id": tenant.school_id, "school_code": tenant.school_code,
                            "backup": backup, "sha256": checksum, "archived_at": tenant.archived_at.isoformat()}),
    ))
    await session.flush()


async def purge_school(session: AsyncSession, tenant: Tenant, actor: str) -> None:
    available = purge_available_at(tenant)
    if not available or not tenant.school_id or available > datetime.now(timezone.utc):
        raise HTTPException(409, "Archive the school and allow the full 30-day recovery period.")
    try:
        async with session.begin_nested():
            await _purge(session, tenant, actor)
    except (OSError, EOFError, DBAPIError) as exc:
        raise HTTPException(409, "Backup or database checks failed. The school remains archived.") from exc
