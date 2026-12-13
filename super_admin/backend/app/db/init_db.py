from __future__ import annotations

import asyncio

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import hash_password
from app.db.base import Base
from app.db.session import AsyncSessionLocal, engine
from app.models import (  # noqa: F401
    School,
    SchoolAdminCredential,
    SchoolPaymentTransaction,
    SuperAdmin,
)
from app.services.erp_sync import backfill_existing_schools_to_erp


async def create_tables_if_not_exist() -> None:
    """Create Super-Admin tables idempotently and apply lightweight column migrations."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(
            text(
                "ALTER TABLE super_admins "
                "ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 1"
            )
        )


async def seed_default_super_admin(
    session: AsyncSession,
    *,
    email: str | None = None,
    password: str | None = None,
    full_name: str | None = None,
) -> SuperAdmin:
    """Idempotently seed the default Super-Admin user with an Argon2id hash."""
    target_email = (email or settings.SUPER_ADMIN_EMAIL).strip().lower()
    target_password = password or settings.SUPER_ADMIN_PASSWORD
    target_name = (full_name or settings.SUPER_ADMIN_NAME).strip()

    existing = (
        await session.execute(
            select(SuperAdmin).where(SuperAdmin.email == target_email)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    if not target_email or not target_password:
        raise RuntimeError("SUPER_ADMIN_EMAIL and SUPER_ADMIN_PASSWORD must be set to seed the initial Super-Admin.")

    admin = SuperAdmin(
        email=target_email,
        full_name=target_name,
        password_hash=hash_password(target_password),
    )
    session.add(admin)
    await session.flush()
    return admin


async def init_and_bootstrap() -> None:
    """Run idempotent schema creation, default Super-Admin seeding, and ERP backfill."""
    await create_tables_if_not_exist()
    async with AsyncSessionLocal() as session:
        async with session.begin():
            await seed_default_super_admin(session)
        await backfill_existing_schools_to_erp(session)


if __name__ == "__main__":
    asyncio.run(init_and_bootstrap())
    print("WebKoder School ERP Software Super-Admin schema & bootstrap completed.")
