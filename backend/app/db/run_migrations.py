"""Idempotent ordered runner for numbered asyncpg migrations under app.db.migrations."""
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


def main() -> None:
    migration_url = resolve_migration_database_url()
    direct_url = migration_url.replace("postgresql+asyncpg://", "postgresql://", 1)
    os.environ["DATABASE_URL"] = direct_url.replace("postgresql://", "postgresql+asyncpg://", 1)
    from app.db.session import AsyncSessionLocal

    # Older migration modules read the native asyncpg URL when imported.
    os.environ["DATABASE_URL"] = direct_url
    asyncio.run(run_all_migrations(AsyncSessionLocal))


if __name__ == "__main__":
    main()
