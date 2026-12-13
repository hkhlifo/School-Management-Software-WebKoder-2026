"""Regression tests for Gate 2 empirical challenger findings (Area 3: 02E Security)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

from fastapi.testclient import TestClient
import jwt
import pytest
import redis.asyncio as aioredis

from app.api.v1.super_admin.auth import _issue_super_admin_jwt
from app.core import login_throttle as lt_mod
from app.db.session import get_db_session, get_login_db_session, get_platform_db_session, get_platform_login_db_session
from app.main import app
from app.middleware.tenant import JWT_ALGORITHM, JWT_SECRET_KEY
from app.services import student_rate_limit as rl_mod
from app.services.credential import CredentialService


def _reset_state() -> None:
    rl_mod._mem_windows.clear()
    lt_mod._mem_lockouts.clear()


def _broken_redis() -> MagicMock:
    m = MagicMock()
    m.eval = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    m.get = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    m.setex = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    m.delete = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    return m


def _make_tenant(*, code: str = "KLE-001", school_id: str = "sch-kle-001", status: str = "ACTIVE"):
    return SimpleNamespace(
        id=uuid.UUID("11111111-1111-1111-1111-111111111111"),
        school_id=school_id,
        school_code=code,
        slug=code.lower(),
        name="KLE Demo School",
        status=status,
        logo_url=None,
        primary_color_hex="#4f46e5",
    )


def _make_session(user=None, tenant=None):
    events = []
    session = AsyncMock()

    async def fake_execute(stmt, params=None):
        res = MagicMock()
        sql_str = str(stmt)
        cp = {}
        try:
            cp = dict(stmt.compile().params)
        except Exception:
            pass
        if params:
            cp.update(params)

        if "set_config" in sql_str:
            events.append(("guc", cp))
            res.scalar_one_or_none.return_value = None
            return res
        if "erp_identity.lookup_school_login" in sql_str:
            events.append(("principal_lookup", cp))
            res.scalar_one_or_none.return_value = user
            return res
        if "FROM tenants" in sql_str:
            events.append(("tenants", cp))
            res.scalar_one_or_none.return_value = tenant
            return res
        if "FROM teacher_employment" in sql_str or "FROM student_profiles" in sql_str:
            events.append(("post_auth_profile", sql_str))
            res.scalar_one_or_none.return_value = None
            res.scalars.return_value.first.return_value = None
            return res
        if "FROM users" in sql_str:
            events.append(("users", sql_str, cp))
            res.scalar_one_or_none.return_value = user
            return res
        res.scalar_one_or_none.return_value = None
        return res

    session.execute = AsyncMock(side_effect=fake_execute)
    return session, events


@pytest.mark.parametrize(
    "tenant_status,expected_status",
    [
        ("SUSPENDED", 402),
        ("ARCHIVED", 403),
        (None, 403),
    ],
)
def test_students_auth_login_requires_an_operational_tenant(
    monkeypatch, tenant_status: str | None, expected_status: int
):
    _reset_state()
    monkeypatch.setenv("DATABASE_PRINCIPAL_ROUTING", "0")
    pw_hash = CredentialService.hash_password("StuPass#2026")
    tenant = _make_tenant(status=tenant_status) if tenant_status else None
    user = SimpleNamespace(
        id="usr-stu-1",
        school_id="sch-kle-001",
        user_type="student",
        name="Student One",
        email="stu@kle.edu",
        phone="9999999999",
        password_hash=pw_hash,
        is_active=True,
        account_status="ACTIVE",
    )
    sess, _ = _make_session(user=user, tenant=tenant)

    async def _ov():
        yield sess

    app.dependency_overrides[get_login_db_session] = _ov
    try:
        with (
            patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()),
            patch("app.core.login_throttle.require_turnstile", new=AsyncMock()),
        ):
            resp = TestClient(app).post(
                "/api/v1/students/auth/login",
                json={
                    "identifier": "stu@kle.edu",
                    "identifier_type": "EMAIL",
                    "method": "PASSWORD",
                    "password": "StuPass#2026",
                    "tenant_code": "KLE-001" if tenant else user.school_id,
                },
            )
            assert resp.status_code == expected_status, resp.text
    finally:
        app.dependency_overrides.pop(get_login_db_session, None)


def test_teacher_login_rejects_suspended_account_status(monkeypatch):
    _reset_state()
    monkeypatch.setenv("DATABASE_PRINCIPAL_ROUTING", "0")
    pw_hash = CredentialService.hash_password("TeacherPass#2026")
    tenant = _make_tenant()
    user = SimpleNamespace(
        id="usr-tch-susp",
        school_id="sch-kle-001",
        user_type="teacher",
        name="Suspended Teacher",
        email="tch@kle.edu",
        normalized_email="tch@kle.edu",
        password_hash=pw_hash,
        is_active=True,
        account_status="SUSPENDED",
        must_change_password=False,
        credential_version=1,
    )
    sess, _ = _make_session(user=user, tenant=tenant)

    async def _ov():
        yield sess

    app.dependency_overrides[get_login_db_session] = _ov
    try:
        with (
            patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()),
            patch("app.core.login_throttle.require_turnstile", new=AsyncMock()),
        ):
            resp = TestClient(app).post(
                "/api/v1/teacher/auth/login",
                json={
                    "email": "tch@kle.edu",
                    "password": "TeacherPass#2026",
                    "school_code": "KLE-001",
                },
            )
            assert resp.status_code == 403, resp.text
    finally:
        app.dependency_overrides.pop(get_login_db_session, None)


@pytest.mark.parametrize(
    "url",
    [
        "/api/v1/teacher/auth/login",
        "/api/v1/parent/auth/login",
    ],
)
def test_teacher_and_parent_portals_reject_super_admin_in_legacy_mode(monkeypatch, url: str):
    _reset_state()
    monkeypatch.setenv("DATABASE_PRINCIPAL_ROUTING", "0")
    pw_hash = CredentialService.hash_password("AdminPass#2026")
    tenant = _make_tenant()
    sa_user = SimpleNamespace(
        id="usr-sa-1",
        school_id=None,
        user_type="super_admin",
        name="Platform Owner",
        email="owner@erp.local",
        normalized_email="owner@erp.local",
        password_hash=pw_hash,
        is_active=True,
        account_status="ACTIVE",
        must_change_password=False,
        credential_version=1,
    )
    sess, _ = _make_session(user=sa_user, tenant=tenant)

    async def _ov():
        yield sess

    app.dependency_overrides[get_login_db_session] = _ov
    try:
        with (
            patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()),
            patch("app.core.login_throttle.require_turnstile", new=AsyncMock()),
        ):
            resp = TestClient(app).post(
                url,
                json={"email": "owner@erp.local", "password": "AdminPass#2026"},
            )
            assert resp.status_code == 403, resp.text
    finally:
        app.dependency_overrides.pop(get_login_db_session, None)


def test_student_portal_login_normalizes_nfkc_admission_number(monkeypatch):
    _reset_state()
    monkeypatch.setenv("DATABASE_PRINCIPAL_ROUTING", "1")
    pw_hash = CredentialService.hash_password("StuPass#2026")
    tenant = _make_tenant()
    user = SimpleNamespace(
        id="usr-stu-nfkc",
        school_id="sch-kle-001",
        user_type="student",
        name="Student NFKC",
        email="nfkc@kle.edu",
        normalized_email="nfkc@kle.edu",
        password_hash=pw_hash,
        is_active=True,
        account_status="ACTIVE",
        must_change_password=False,
        credential_version=1,
    )
    sess, events = _make_session(user=user, tenant=tenant)

    async def _ov():
        yield sess

    app.dependency_overrides[get_login_db_session] = _ov
    try:
        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def _fake_ps(purpose, sid, tid):
            yield sess

        with (
            patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()),
            patch("app.core.login_throttle.require_turnstile", new=AsyncMock()),
            patch("app.db.principal_sessions.principal_session", side_effect=_fake_ps),
        ):
            resp = TestClient(app).post(
                "/api/v1/student/auth/login",
                json={
                    "identifier": "  ＡＤＭ-2026-01  ",
                    "password": "StuPass#2026",
                    "school_code": "KLE-001",
                },
            )
            assert resp.status_code == 200, resp.text
            pl = [ev for ev in events if ev[0] == "principal_lookup"][0][1]
            assert pl["identifier"] == "adm-2026-01"
    finally:
        app.dependency_overrides.pop(get_login_db_session, None)


def test_admin_change_password_rotates_session_cookies_with_new_credential_version(monkeypatch):
    _reset_state()
    monkeypatch.setenv("DATABASE_PRINCIPAL_ROUTING", "0")
    tenant = _make_tenant()
    user = SimpleNamespace(
        id="usr-adm-rot",
        school_id=tenant.school_id,
        user_type="admin",
        name="School Admin",
        email="adm@kle.edu",
        normalized_email="adm@kle.edu",
        password_hash=CredentialService.hash_password("TempPass#2026"),
        is_active=True,
        account_status="ACTIVE",
        must_change_password=True,
        credential_version=1,
    )
    sess, _ = _make_session(user=user, tenant=tenant)
    sess.add = MagicMock()
    sess.flush = AsyncMock()

    async def _ov_db():
        yield sess

    v1_token = jwt.encode(
        {
            "sub": user.id,
            "user_id": user.id,
            "school_id": tenant.school_id,
            "tenant_id": str(tenant.id),
            "school_code": tenant.school_code,
            "role": "admin",
            "user_type": "admin",
            "email": user.email,
            "credential_version": 1,
        },
        JWT_SECRET_KEY,
        algorithm=JWT_ALGORITHM,
    )

    app.dependency_overrides[get_db_session] = _ov_db
    try:
        client = TestClient(app)
        cp_res = client.post(
            "/api/v1/admin/auth/change-password",
            cookies={"access_token": v1_token},
            json={
                "current_password": "TempPass#2026",
                "new_password": "PermanentPass#2026",
            },
        )
        assert cp_res.status_code == 200, cp_res.text
        assert cp_res.json()["must_change_password"] is False
        new_cookie = cp_res.cookies.get("access_token")
        assert new_cookie
        assert cp_res.cookies.get("auth_token") == new_cookie
        claims = jwt.decode(new_cookie, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])
        assert claims["credential_version"] == 2
        assert claims["school_code"] == "KLE-001"
        assert claims["tenant_id"] == str(tenant.id)

        old_client = TestClient(app)
        old_me = old_client.get(
            "/api/v1/admin/auth/me",
            headers={"Authorization": f"Bearer {v1_token}"},
        )
        assert old_me.status_code == 401, old_me.text

        new_client = TestClient(app)
        new_me = new_client.get(
            "/api/v1/admin/auth/me",
            headers={"Authorization": f"Bearer {new_cookie}"},
        )
        assert new_me.status_code == 200, new_me.text
        assert new_me.json()["user"]["must_change_password"] is False
    finally:
        app.dependency_overrides.pop(get_db_session, None)


def test_panel_b_super_admin_rejects_non_active_account_status(monkeypatch):
    _reset_state()
    monkeypatch.setenv("DATABASE_PRINCIPAL_ROUTING", "0")
    pw_hash = CredentialService.hash_password("OwnerPass#2026")
    sa_user = SimpleNamespace(
        id="usr-sa-susp",
        school_id=None,
        user_type="super_admin",
        name="Suspended Owner",
        email="owner-susp@example.com",
        normalized_email="owner-susp@example.com",
        password_hash=pw_hash,
        is_active=True,
        account_status="SUSPENDED",
        must_change_password=False,
        credential_version=1,
    )
    sess, _ = _make_session(user=sa_user, tenant=None)
    sess.scalar = AsyncMock(return_value=sa_user)

    async def _ov_plat():
        yield sess

    app.dependency_overrides[get_platform_login_db_session] = _ov_plat
    app.dependency_overrides[get_platform_db_session] = _ov_plat
    try:
        with (
            patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()),
            patch("app.core.login_throttle.require_turnstile", new=AsyncMock()),
        ):
            client = TestClient(app)
            login_res = client.post(
                "/api/v1/super-admin/auth/login",
                json={"email": "owner-susp@example.com", "password": "OwnerPass#2026"},
            )
            assert login_res.status_code == 403, login_res.text

            sa_token = _issue_super_admin_jwt(sa_user)
            me_res = client.get(
                "/api/v1/super-admin/auth/me",
                headers={"Authorization": f"Bearer {sa_token}"},
            )
            assert me_res.status_code == 403, me_res.text
    finally:
        app.dependency_overrides.pop(get_platform_login_db_session, None)
        app.dependency_overrides.pop(get_platform_db_session, None)
