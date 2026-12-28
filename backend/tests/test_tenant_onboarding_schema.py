"""In-app super admin onboarding on the model schema and on older schemas with legacy schools columns."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.api.v1.super_admin.schemas import TenantOnboardRequest
from app.api.v1.super_admin.tenants import SCHOOLS_LEGACY_COLUMNS, onboard_tenant
from app.cli.bootstrap_saas import bootstrap_saas
from app.db.session import apply_pg_tenant_gucs
from test_verification_reminders_and_eligibility import rem_pg_env  # noqa: F401  (module fixture)

pytestmark = pytest.mark.asyncio(loop_scope="module")


@pytest.mark.parametrize("legacy_schema", [False, True], ids=["model-schema", "legacy-schema"])
async def test_onboarding_writes_only_the_schools_columns_that_exist(rem_pg_env, legacy_schema):
    engine = create_async_engine(
        rem_pg_env["mig_pg_url"].replace("postgresql://", "postgresql+asyncpg://", 1), hide_parameters=True
    )
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            await session.begin()
            try:
                await apply_pg_tenant_gucs(session, None, None, bypass_rls=True)
                if legacy_schema:
                    for column in SCHOOLS_LEGACY_COLUMNS:
                        await session.execute(text(f"ALTER TABLE schools ADD COLUMN {column} VARCHAR(255)"))
                seeded = await bootstrap_saas(
                    session, super_admin_email="owner@example.org", super_admin_password="Test-Only-Owner-2026!",
                )
                code = "ONB-" + uuid4().hex[:8].upper()
                created = await onboard_tenant(TenantOnboardRequest(
                    name="Onboarding School", school_code=code, admin_email=f"admin.{code.lower()}@example.org",
                    city="Belagavi", affiliation_number="AFF-42", address_line="1 School Road",
                    contact_phone="9988776655",
                ), SimpleNamespace(id=seeded["super_admin_user_id"]), session)

                row = (await session.execute(
                    text("SELECT * FROM schools WHERE id = :id"), {"id": created.tenant.school_id}
                )).mappings().one()
                assert (row["code"], row["state"], row["district"], row["is_active"]) == (
                    code, "Karnataka", "Belagavi", True
                )
                if legacy_schema:
                    assert {column: row[column] for column in SCHOOLS_LEGACY_COLUMNS} == {
                        "board": "CBSE", "city": "Belagavi", "address": "1 School Road",
                        "phone": "9988776655", "email": f"admin.{code.lower()}@example.org",
                        "affiliation_no": "AFF-42",
                    }
                else:
                    assert not set(SCHOOLS_LEGACY_COLUMNS) & set(row.keys())
                assert created.credentials.must_change_password is True
                assert created.tenant.affiliation_board == "CBSE"
            finally:
                await session.rollback()  # the shared test database keeps its model schema
    finally:
        await engine.dispose()
