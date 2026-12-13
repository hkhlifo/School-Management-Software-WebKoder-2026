"""Upgrade a recorded 011+ installation through 021 in one PostgreSQL transaction."""

import argparse
import asyncio
import importlib
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.db.runtime_security import resolve_migration_database_url


async def upgrade(apply: bool) -> None:
    url = make_url(resolve_migration_database_url()).set(drivername="postgresql+asyncpg")
    engine = create_async_engine(url, hide_parameters=True)
    try:
        async with AsyncSession(engine) as session, session.begin():
            await session.execute(text("SET LOCAL lock_timeout = '5s'"))
            await session.execute(text("LOCK TABLE public.schema_migrations IN EXCLUSIVE MODE"))
            await session.execute(text("SELECT set_config('app.bypass_rls', 'true', true)"))
            applied = set(await session.scalars(text("SELECT version FROM public.schema_migrations")))
            folder = Path(__file__).resolve().parents[1] / "db" / "migrations"
            versions = sorted(path.stem for path in folder.glob("[0-9][0-9][0-9]_*.py")
                              if int(path.name[:3]) <= 21)
            if len(versions) != 21 or not set(versions[:11]) <= applied:
                raise RuntimeError("Expected the complete 001 through 011 migration history")
            pending = [version for version in versions if version not in applied]
            if pending and pending != versions[-len(pending):]:
                raise RuntimeError("Unexpected migration history gap")
            raw = await (await session.connection()).get_raw_connection()
            for version in pending:
                module = importlib.import_module(f"app.db.migrations.{version}")
                if hasattr(module, "upgrade_connection"):
                    await module.upgrade_connection(raw.driver_connection)
                else:
                    await module.upgrade(session)
                await session.execute(text("INSERT INTO public.schema_migrations(version) VALUES (:version)"),
                                      {"version": version})
                print("Checked", version)
            if not apply:
                await session.rollback()
        print("Committed" if apply else "Rehearsal rolled back", len(pending), "migrations")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Commit after a successful rehearsal")
    asyncio.run(upgrade(parser.parse_args().apply))
