"""Lifecycle regression against an explicitly opted-in disposable PostgreSQL restore."""

from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import json
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi import HTTPException, Request
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.api.v1.super_admin.schemas import SchoolPurgeRequest, TenantOnboardRequest, TenantStatusUpdateRequest
from app.api.v1.super_admin.tenants import (
    LoginThrottle, delete_tenant, onboard_tenant, reset_school_admin_password, update_tenant_status,
)
from app.services.credential import CredentialService
from app.services.school_purge import purge_available_at


def test_only_timestamped_archives_have_a_purge_window():
    now = datetime.now(timezone.utc)
    assert purge_available_at(SimpleNamespace(status="ACTIVE", archived_at=now)) is None
    assert purge_available_at(SimpleNamespace(status="ARCHIVED", archived_at=None)) is None
    assert purge_available_at(SimpleNamespace(status="ARCHIVED", archived_at=now)) == now + timedelta(days=30)


@pytest.mark.asyncio
@pytest.mark.skipif(os.getenv("SCHOOL_ARCHIVE_REHEARSAL") != "1", reason="Requires a disposable restore")
async def test_disposable_school_lifecycle(tmp_path, monkeypatch):
    engine = create_async_engine(os.environ["DATABASE_URL"], hide_parameters=True)
    assert engine.url.database == "school_rehearsal"
    tmp_path.chmod(0o700)
    monkeypatch.setenv("SCHOOL_PURGE_BACKUP_DIR", str(tmp_path))
    monkeypatch.setattr(LoginThrottle, "check_before_login", AsyncMock())
    monkeypatch.setattr(LoginThrottle, "record_failure", AsyncMock())
    request = Request({"type": "http", "headers": [], "client": ("127.0.0.1", 12345)})
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            owner = SimpleNamespace(
                id=await session.scalar(text("SELECT id FROM users WHERE user_type='super_admin' LIMIT 1")),
                email="fixture@example.org", password_hash=CredentialService.hash_password("test-only-secret"),
            )
            assert owner.id
            before = await session.scalar(text("SELECT count(*) FROM tenants"))
            code = "QA-" + uuid4().hex[:10].upper()
            plan = await session.scalar(text("SELECT id FROM subscription_plans WHERE is_active LIMIT 1"))
            created = await onboard_tenant(TenantOnboardRequest(
                name="Synthetic archive", school_code=code, admin_email=f"{code}@example.org", plan_id=plan,
            ), owner, session)
            tid = created.tenant.id

            async def change(status):
                return await update_tenant_status(tid, TenantStatusUpdateRequest(status=status), owner, session)

            async def remove(confirmation=code, password="test-only-secret"):
                return await delete_tenant(tid, SchoolPurgeRequest(
                    school_code=confirmation, password=password,
                ), request, owner, session)

            archived = await change("ARCHIVED")
            assert archived.purge_available_at > datetime.now(timezone.utc) + timedelta(days=29)
            assert not await session.scalar(text("SELECT is_active FROM schools WHERE id=:sid"),
                                            {"sid": created.tenant.school_id})
            with pytest.raises(HTTPException, match="30-day"):
                await remove()
            with pytest.raises(HTTPException, match="Restore"):
                await reset_school_admin_password(tid, owner, session)
            assert (await change("ACTIVE")).purge_available_at is None
            assert (await change("ARCHIVED")).purge_available_at > archived.purge_available_at
            with pytest.raises(HTTPException, match="exact school code"):
                await remove("WRONG")
            with pytest.raises(HTTPException) as error:
                await remove(password="incorrect")
            assert error.value.status_code == 401

            # Age only the synthetic row inside this rollback-only fixture.
            await session.execute(text("ALTER TABLE tenants DISABLE TRIGGER trg_guard_school_archive"))
            await session.execute(text("UPDATE tenants SET archived_at=now()-interval '31 days' WHERE id=:id"),
                                  {"id": tid})
            await session.execute(text("ALTER TABLE tenants ENABLE TRIGGER trg_guard_school_archive"))
            monkeypatch.delenv("SCHOOL_PURGE_BACKUP_DIR")
            with pytest.raises(HTTPException, match="backup directory"):
                await remove()
            monkeypatch.setenv("SCHOOL_PURGE_BACKUP_DIR", str(tmp_path))
            async with session.begin_nested() as fixture:
                await session.execute(text("""
                    INSERT INTO tenant_billing_invoices
                    (id,tenant_id,invoice_number,billing_period_start,billing_period_end,base_amount_inr,
                     gst_amount_inr,total_amount_inr,payment_status,payment_mode,created_at,updated_at)
                    VALUES (:id,:tid,:code,current_date,current_date,100,0,100,'PAID','UPI',now(),now())
                """), {"id": uuid4(), "tid": tid, "code": code})
                with pytest.raises(HTTPException, match="retention"):
                    await remove()
                await fixture.rollback()
            assert (await remove())["deleted"]
            assert await session.scalar(text("SELECT count(*) FROM tenants")) == before
            assert not await session.scalar(text("SELECT 1 FROM schools WHERE code=:code"), {"code": code})
            audit = await session.scalar(text(
                "SELECT details FROM audit_logs WHERE action='SUPER_ADMIN_DELETED_TENANT' AND target_id=:tid"
            ), {"tid": str(tid)})
            evidence = json.loads(audit)
            export = gzip.decompress((tmp_path / evidence["backup"]).read_bytes())
            assert hashlib.sha256(export).hexdigest() == evidence["sha256"]
            assert json.loads(export)["tenant_id"] == str(tid)
            await session.rollback()
    finally:
        await engine.dispose()
