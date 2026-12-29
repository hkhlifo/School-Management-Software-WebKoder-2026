"""Read-only check that the target database is ready for the numbered migrations.

    python -m app.cli.migration_preflight

Connects with MIGRATION_DATABASE_URL and DATABASE_URL from the environment or backend/.env,
inside read-only transactions. Prints role names, flags and migration versions only, never
connection details. Changes nothing. Exits non-zero when a blocking problem is found.
"""

import asyncio
from pathlib import Path
import re
import sys

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.core import config  # noqa: F401 - loads backend/.env
from app.db.base import Base
from app.db.runtime_security import (
    inspect_runtime_db_role,
    resolve_migration_database_url,
    resolve_runtime_database_url,
    transaction_pooler_connect_args,
)

import app.models  # noqa: F401 - registers every table

MIGRATIONS = Path(__file__).resolve().parents[1] / "db" / "migrations"


def base_tables() -> set[str]:
    """Tables that no migration creates. They must exist before the migrations run."""
    source = "\n".join(path.read_text(encoding="utf-8") for path in MIGRATIONS.glob("[0-9][0-9][0-9]_*.py"))
    created = set(re.findall(r"CREATE TABLE\s+(?:IF NOT EXISTS\s+)?(?:public\.)?\"?(\w+)", source, re.IGNORECASE))
    # Newer migrations create the table from its model, or list the names in NEW_TABLES.
    models = {mapper.class_.__name__: mapper.local_table.name for mapper in Base.registry.mappers}
    created |= {models.get(name) for name in re.findall(r"(\w+)\.__table__\.create", source)}
    for names in re.findall(r"^NEW_TABLES = \((.*?)\)", source, re.MULTILINE | re.DOTALL):
        created |= set(re.findall(r'"(\w+)"', names))
    return set(Base.metadata.tables) - created


def _engine(raw: str):
    url = make_url(raw).set(drivername="postgresql+asyncpg")
    return create_async_engine(
        url, hide_parameters=True,
        connect_args={"timeout": 10, **transaction_pooler_connect_args(url)},
    )


async def _read_only(raw: str, check):
    engine = _engine(raw)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            return await check(conn)
    finally:
        await engine.dispose()


async def _migration_state(conn) -> dict:
    applied = set()
    if await conn.scalar(text("SELECT to_regclass('public.schema_migrations') IS NOT NULL")):
        applied = set((await conn.scalars(text("SELECT version FROM schema_migrations"))).all())
    not_owned = await conn.scalar(text("""
        SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
          AND NOT pg_has_role(current_user, c.relowner, 'USAGE')
    """))
    existing = set((await conn.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'"))).all())
    return {
        "role": await conn.scalar(text("SELECT current_user")),
        "server": await conn.scalar(text("SHOW server_version")),
        "applied": applied,
        "missing_base_tables": sorted(base_tables() - existing),
        "tables_not_owned": not_owned,
        "runtime_role_exists": await conn.scalar(
            text("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sms_app_runtime')")
        ),
    }


async def _runtime_state(conn) -> dict:
    report = await inspect_runtime_db_role(conn)
    return {"role": report.role_name, "violations": report.violations}


async def preflight() -> list[str]:
    problems: list[str] = []
    migration_url, runtime_url = resolve_migration_database_url(), resolve_runtime_database_url()
    if make_url(migration_url).port == 6543:
        problems.append("MIGRATION_DATABASE_URL uses the transaction pooler; use the session pooler (5432)")
    try:
        state = await _read_only(migration_url, _migration_state)
    except Exception as exc:  # noqa: BLE001 - report the class only, never connection details
        return problems + [f"Migration database unreachable ({type(exc).__name__})"]
    try:
        runtime = await _read_only(runtime_url, _runtime_state)
    except Exception as exc:  # noqa: BLE001
        runtime = None
        problems.append(f"Runtime database unreachable ({type(exc).__name__})")

    files = sorted(p.stem for p in MIGRATIONS.glob("[0-9][0-9][0-9]_*.py"))
    pending = [name for name in files if name not in state["applied"]]
    print(f"Migration role: {state['role']} (PostgreSQL {state['server']})")
    print(f"Applied migrations: {len(state['applied'])}; pending: {', '.join(pending) or 'none'}")
    if missing := state["missing_base_tables"]:
        problems.append(
            f"{len(missing)} base tables are missing ({', '.join(missing[:5])}...). The numbered migrations change "
            "an existing WebKoder database and cannot build an empty one. Restore its schema first"
        )
    if state["tables_not_owned"]:
        problems.append(f"{state['tables_not_owned']} public tables are not owned by the migration role")
    if not state["runtime_role_exists"]:
        problems.append("Role sms_app_runtime does not exist, so migration grants would be skipped")
    if runtime is not None:
        print(f"Runtime role: {runtime['role']}")
        if runtime["role"] == state["role"]:
            problems.append("Runtime and migration roles must differ")
        problems += [f"Runtime role: {violation}" for violation in runtime["violations"]]
    return problems


def main() -> None:
    problems = asyncio.run(preflight())
    for problem in problems:
        print(f"BLOCKER: {problem}")
    print("Preflight passed" if not problems else f"Preflight found {len(problems)} blocker(s)")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
