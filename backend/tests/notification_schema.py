"""Columns that fixtures stopping at an older migration still need, because the models read them."""

import importlib

import asyncpg


async def add_notification_setting_columns(database_url: str) -> None:
    migration = importlib.import_module("app.db.migrations.024_school_communications")
    conn = await asyncpg.connect(database_url)
    try:
        for table, column, definition in migration.NEW_COLUMNS:
            if table == "school_notification_settings":
                await conn.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {definition}")
    finally:
        await conn.close()
