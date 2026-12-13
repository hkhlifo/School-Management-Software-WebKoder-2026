from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
import uuid

import httpx
import pytest
from httpx import ASGITransport

from app.core import login_throttle
from app.core.config import Settings, parse_bool_env, settings
from app.core.security import hash_password
from app.db.session import get_db_session
from app.main import app


def _make_synthetic_admin() -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        email="synthetic-admin@example.test",
        full_name="Synthetic Admin",
        password_hash=hash_password("SyntheticPass!2026"),
        token_version=1,
        created_at=datetime.now(timezone.utc),
    )


def _make_mock_session(admin: SimpleNamespace) -> AsyncMock:
    session = AsyncMock()

    def _execute(statement, *_args, **_kwargs):
        result = MagicMock()
        result.scalar_one_or_none.return_value = admin
        return result

    session.execute = AsyncMock(side_effect=_execute)
    session.commit = AsyncMock()
    return session


@pytest.fixture(autouse=True)
def _reset_state(monkeypatch: pytest.MonkeyPatch):
    login_throttle._mem_windows.clear()
    login_throttle._mem_lockouts.clear()
    yield
    app.dependency_overrides.clear()
    login_throttle._mem_windows.clear()
    login_throttle._mem_lockouts.clear()


def test_cookie_secure_settings_validation_and_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("COOKIE_SECURE", raising=False)

    dev_empty = Settings(_env_file=None, ENVIRONMENT="development", COOKIE_SECURE="")
    assert dev_empty.cookie_secure is False

    dev_unset = Settings(_env_file=None, ENVIRONMENT="development", COOKIE_SECURE=None)
    assert dev_unset.cookie_secure is False

    dev_false = Settings(_env_file=None, ENVIRONMENT="development", COOKIE_SECURE="false")
    assert dev_false.cookie_secure is False

    dev_true = Settings(_env_file=None, ENVIRONMENT="development", COOKIE_SECURE="true")
    assert dev_true.cookie_secure is True

    prod_forced = Settings(_env_file=None, ENVIRONMENT="production", COOKIE_SECURE="")
    assert prod_forced.cookie_secure is True

    prod_ignores_false = Settings(_env_file=None, ENVIRONMENT="production", COOKIE_SECURE="false")
    assert prod_ignores_false.cookie_secure is True

    assert parse_bool_env(None, False) is False
    assert parse_bool_env("", False) is False
    assert parse_bool_env("  ", True) is True
    assert parse_bool_env("1", False) is True
    assert parse_bool_env("yes", False) is True
    assert parse_bool_env("on", False) is True
    assert parse_bool_env("0", True) is False


@pytest.mark.asyncio
@pytest.mark.parametrize("cookie_secure_env", [None, ""])
async def test_development_http_localhost_cookie_login_me_and_logout(
    monkeypatch: pytest.MonkeyPatch,
    cookie_secure_env: str | None,
) -> None:
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "COOKIE_SECURE", cookie_secure_env)
    monkeypatch.delenv("COOKIE_SECURE", raising=False)

    assert settings.cookie_secure is False

    admin = _make_synthetic_admin()
    mock_session = _make_mock_session(admin)

    async def _override_db():
        yield mock_session

    app.dependency_overrides[get_db_session] = _override_db

    async with httpx.AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://localhost:3001",
    ) as client:
        login_res = await client.post(
            "/api/v1/super-admin/auth/login",
            json={"email": admin.email, "password": "SyntheticPass!2026"},
        )
        assert login_res.status_code == 200

        set_cookie_headers = login_res.headers.get_list("set-cookie")
        assert len(set_cookie_headers) == 1
        login_cookie_attrs = [part.strip().lower() for part in set_cookie_headers[0].split(";")]
        assert login_cookie_attrs[0].startswith("educore_sa_token=")
        assert "httponly" in login_cookie_attrs
        assert "path=/" in login_cookie_attrs
        assert "samesite=lax" in login_cookie_attrs
        assert "max-age=28800" in login_cookie_attrs
        assert "secure" not in login_cookie_attrs

        me_res = await client.get("/api/v1/super-admin/auth/me")
        assert me_res.status_code == 200
        me_payload = me_res.json()
        assert me_payload["email"] == admin.email
        assert me_payload["full_name"] == admin.full_name

        logout_res = await client.post("/api/v1/super-admin/auth/logout")
        assert logout_res.status_code == 200
        assert admin.token_version == 2
        mock_session.commit.assert_awaited_once()

        logout_cookies = logout_res.headers.get_list("set-cookie")
        assert len(logout_cookies) == 1
        logout_cookie_attrs = [part.strip().lower() for part in logout_cookies[0].split(";")]
        assert logout_cookie_attrs[0].startswith("educore_sa_token=")
        assert "httponly" in logout_cookie_attrs
        assert "path=/" in logout_cookie_attrs
        assert "samesite=lax" in logout_cookie_attrs
        assert "max-age=0" in logout_cookie_attrs
        assert "secure" not in logout_cookie_attrs

        post_logout_me = await client.get("/api/v1/super-admin/auth/me")
        assert post_logout_me.status_code == 401


@pytest.mark.asyncio
async def test_production_mode_sets_and_deletes_secure_cookie(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "COOKIE_SECURE", "")

    assert settings.cookie_secure is True

    admin = _make_synthetic_admin()
    mock_session = _make_mock_session(admin)

    async def _override_db():
        yield mock_session

    app.dependency_overrides[get_db_session] = _override_db

    async with httpx.AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://control.example.test",
    ) as client:
        login_res = await client.post(
            "/api/v1/super-admin/auth/login",
            json={"email": admin.email, "password": "SyntheticPass!2026"},
        )
        assert login_res.status_code == 200

        login_cookies = login_res.headers.get_list("set-cookie")
        assert len(login_cookies) == 1
        login_cookie_attrs = [part.strip().lower() for part in login_cookies[0].split(";")]
        assert "secure" in login_cookie_attrs
        assert "httponly" in login_cookie_attrs
        assert "path=/" in login_cookie_attrs
        assert "samesite=lax" in login_cookie_attrs

        me_res = await client.get("/api/v1/super-admin/auth/me")
        assert me_res.status_code == 200

        logout_res = await client.post("/api/v1/super-admin/auth/logout")
        assert logout_res.status_code == 200

        logout_cookies = logout_res.headers.get_list("set-cookie")
        assert len(logout_cookies) == 1
        logout_cookie_attrs = [part.strip().lower() for part in logout_cookies[0].split(";")]
        assert "secure" in logout_cookie_attrs
        assert "httponly" in logout_cookie_attrs
        assert "path=/" in logout_cookie_attrs
        assert "samesite=lax" in logout_cookie_attrs
        assert "max-age=0" in logout_cookie_attrs
