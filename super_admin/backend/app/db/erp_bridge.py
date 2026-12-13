from __future__ import annotations

from contextlib import asynccontextmanager
import os
from typing import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings

erp_engine = create_async_engine(
    settings.ERP_DATABASE_URL,
    pool_pre_ping=True,
    poolclass=NullPool if settings.is_testing else None,
    echo=False,
    hide_parameters=True,
)

ErpAsyncSessionLocal = async_sessionmaker(
    bind=erp_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


@asynccontextmanager
async def get_erp_tx() -> AsyncIterator[AsyncSession]:
    """Open an atomic ERP transaction under the provisioning identity."""
    async with ErpAsyncSessionLocal() as session:
        async with session.begin():
            if os.getenv("DATABASE_PRINCIPAL_ROUTING") == "1":
                purpose = await session.scalar(text(
                    "SELECT purpose FROM erp_identity.scope() WHERE erp_identity.ready()"
                ))
                if purpose != "platform":
                    raise RuntimeError("ERP bridge database principal is not authorized")
            else:
                await session.execute(text("SET LOCAL app.bypass_rls = 'true'"))
            yield session

