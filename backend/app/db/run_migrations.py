"""Idempotent ordered runner for numbered asyncpg migrations under app.db.migrations.

    python -m app.db.run_migrations                                      # apply pending
    python -m app.db.run_migrations --revert 024_school_communications   # undo the latest one
"""
import argparse
import asyncio
import importlib
import os
from pathlib import Path
from sqlalchemy import text

from app.db.runtime_security import resolve_migration_database_url

async def ensure_schema_migrations_table(session) -> None:
    await session.execute(text("""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version VARCHAR(255) PRIMARY KEY,
            applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
    """))
    await session.commit()


async def get_applied_migrations(session) -> set:
    result = await session.execute(text("SELECT version FROM schema_migrations;"))
    return {row[0] for row in result.fetchall()}


async def record_migration(session, version: str) -> None:
    await session.execute(
        text("INSERT INTO schema_migrations (version) VALUES (:ver) ON CONFLICT (version) DO NOTHING;"),
        {"ver": version},
    )
    await session.commit()


async def run_all_migrations(session_factory) -> None:
    async with session_factory() as session:
        await ensure_schema_migrations_table(session)
        applied = await get_applied_migrations(session)

    migrations_dir = Path(__file__).resolve().parent / "migrations"
    files = sorted(
        f.stem
        for f in migrations_dir.glob("[0-9][0-9][0-9]_*.py")
        if f.is_file()
    )
    for mod_name in files:
        if mod_name in applied:
            print(f"[migrations] Migration {mod_name} already applied, skipping.")
            continue

        mod = importlib.import_module(f"app.db.migrations.{mod_name}")
        if hasattr(mod, "run_migration"):
            print(f"Applying migration {mod_name}...")
            await mod.run_migration()
        elif hasattr(mod, "upgrade"):
            print(f"Applying SQLAlchemy session migration {mod_name}...")
            async with session_factory() as session:
                async with session.begin():
                    await mod.upgrade(session)
        else:
            raise RuntimeError(f"Migration {mod_name} has neither run_migration nor upgrade entrypoint.")

        async with session_factory() as session:
            await record_migration(session, mod_name)


async def revert_migration(session_factory, version: str) -> None:
    """Undo the latest applied migration in one transaction, if it supports that."""
    async with session_factory() as session:
        applied = await get_applied_migrations(session)
    if not applied or version != max(applied):
        raise SystemExit("Only the latest applied migration can be reverted.")
    downgrade = getattr(importlib.import_module(f"app.db.migrations.{version}"), "downgrade", None)
    if downgrade is None:
        raise SystemExit(f"Migration {version} cannot be reverted.")
    async with session_factory() as session:
        async with session.begin():
            await downgrade(session)
            await session.execute(text("DELETE FROM schema_migrations WHERE version = :ver"), {"ver": version})
    print(f"Reverted {version}.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply or revert numbered migrations.")
    parser.add_argument("--revert", metavar="VERSION")
    revert = parser.parse_args().revert
    migration_url = resolve_migration_database_url()
    direct_url = migration_url.replace("postgresql+asyncpg://", "postgresql://", 1)
    os.environ["DATABASE_URL"] = direct_url.replace("postgresql://", "postgresql+asyncpg://", 1)
    from app.db.session import AsyncSessionLocal

    # Older migration modules read the native asyncpg URL when imported.
    os.environ["DATABASE_URL"] = direct_url
    if revert:
        asyncio.run(revert_migration(AsyncSessionLocal, revert))
    else:
        asyncio.run(run_all_migrations(AsyncSessionLocal))


if __name__ == "__main__":
    main()
