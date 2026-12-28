from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
import uuid

import httpx
import pytest
from sqlalchemy.exc import IntegrityError

from app.api import schools as schools_api
from app.api.auth import get_current_super_admin
from app.db.session import get_db_session
from app.main import app
from app.services import erp_sync


class _FakeErpSession:
    def __init__(self, optional_columns: list[str]) -> None:
        self.optional_columns = optional_columns
        self.calls: list[tuple[str, dict[str, object] | None]] = []

    async def execute(self, statement, params=None):
        sql = str(statement)
        self.calls.append((sql, params))
        res = MagicMock()
        if "SELECT id FROM subscription_plans" in sql:
            res.scalar_one.return_value = uuid.uuid4()
        elif "FROM information_schema.columns" in sql:
            res.all.return_value = [(col,) for col in self.optional_columns]
        elif "SELECT id FROM class_types" in sql:
            res.scalar_one.return_value = "ct-resolved"
        return res

    async def scalar(self, statement, params=None):
        # Deletion-protection lookups: a new school has no tenant row and no deletion audit.
        self.calls.append((str(statement), params))
        return None


def _make_school(board: str | None = "CBSE", city: str | None = "Belagavi") -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.UUID("11111111-1111-1111-1111-111111111111"),
        name="Synthetic Test School",
        school_code="SYNTH-001",
        board=board,
        city=city,
        contact_email="office@synth.edu",
        contact_phone="9988776655",
        status="ACTIVE",
        suspension_reason=None,
        due_date=None,
    )


def _find_school_insert(session: _FakeErpSession) -> tuple[str, dict[str, object]]:
    for sql, params in session.calls:
        if "INSERT INTO schools" in sql:
            assert params is not None
            return sql, params
    raise AssertionError("INSERT INTO schools statement was not executed")


@pytest.mark.asyncio
async def test_sync_onboard_school_includes_historical_columns_when_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_session = _FakeErpSession(["board", "city", "email", "phone"])

    @asynccontextmanager
    async def _fake_tx():
        yield fake_session

    monkeypatch.setattr(erp_sync, "get_erp_tx", _fake_tx)

    await erp_sync.sync_onboard_school_to_erp(_make_school(board="", city="Belagavi"), None)

    sql, params = _find_school_insert(fake_session)
    for col in ("board", "city", "email", "phone"):
        assert col in sql
        assert f"{col} = EXCLUDED.{col}" in sql
    assert params["board"] == "CBSE"
    assert params["city"] == "Belagavi"
    assert params["email"] == "office@synth.edu"
    assert params["phone"] == "9988776655"


@pytest.mark.asyncio
async def test_sync_onboard_school_omits_optional_columns_on_trimmed_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_session = _FakeErpSession([])

    @asynccontextmanager
    async def _fake_tx():
        yield fake_session

    monkeypatch.setattr(erp_sync, "get_erp_tx", _fake_tx)

    await erp_sync.sync_onboard_school_to_erp(_make_school(), None)

    sql, params = _find_school_insert(fake_session)
    for col in ("board", "city", "email", "phone"):
        assert col not in sql
        assert col not in params
    assert set(params.keys()) == {"id", "name", "code", "district", "is_active", "now"}


@pytest.mark.asyncio
async def test_onboard_school_returns_409_on_erp_duplicate_school_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = AsyncMock()
    session.add = MagicMock()
    credential_id = uuid.uuid4()

    async def _flush():
        for call in session.add.call_args_list:
            model = call.args[0]
            if isinstance(model, schools_api.SchoolAdminCredential):
                model.id = credential_id

    session.flush = AsyncMock(side_effect=_flush)
    session.commit = AsyncMock()
    session.rollback = AsyncMock()

    def _exec(*_args, **_kwargs):
        res = MagicMock()
        res.scalar_one_or_none.return_value = None
        return res

    session.execute = AsyncMock(side_effect=_exec)

    class _FakePgUniqueError(Exception):
        sqlstate = "23505"
        constraint_name = "ix_schools_code"

    async def _raise_unique(_school, credential):
        assert credential.id == credential_id
        raise IntegrityError(
            "INSERT INTO schools ...",
            {},
            _FakePgUniqueError('duplicate key value violates unique constraint "ix_schools_code"'),
        )

    async def _override_db():
        yield session

    monkeypatch.setattr(schools_api, "sync_onboard_school_to_erp", _raise_unique)
    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_current_super_admin] = lambda: SimpleNamespace(
        id=uuid.uuid4(),
        email="synthetic-admin@example.test",
    )

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            resp = await client.post(
                "/api/v1/super-admin/schools",
                json={
                    "name": "Synthetic School",
                    "school_code": "XYZ-01",
                    "board": "CBSE",
                    "city": "Belagavi",
                    "contact_person": "Synthetic Contact",
                    "contact_phone": "+919738176663",
                    "contact_email": "office@synthetic.test",
                    "admin_name": "Synthetic Admin",
                    "admin_email": "admin@synthetic.test",
                    "total_agreed_fee": "15000",
                    "initial_paid_amount": "10000",
                    "payment_mode": "UPI",
                    "due_date": "2027-01-10",
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 409, resp.text
    detail = resp.json()["detail"]
    assert "XYZ-01" in detail
    assert "already exists in the ERP database" in detail
    session.rollback.assert_awaited_once()
