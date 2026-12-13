from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
import pytest
import redis.asyncio as aioredis

from app.api.v1.students import router as students_router, student_guardian_login
from app.core import login_throttle as lt_mod
from app.db.session import get_login_db_session
from app.main import app
from app.services import student_rate_limit as rl_mod
from app.services.credential import CredentialService


def _reset_state():
    rl_mod._mem_windows.clear()
    lt_mod._mem_lockouts.clear()


def _broken_redis():
    m = MagicMock()
    m.eval = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    m.get = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    m.setex = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    m.delete = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    return m


def _make_tenant(code: str = "KLE-001", school_id: str = "sch-kle-001"):
    return SimpleNamespace(
        id=uuid.UUID("11111111-1111-1111-1111-111111111111"),
        school_id=school_id,
        school_code=code,
        slug=code.lower(),
        name="KLE Demo School",
        status="ACTIVE",
        logo_url=None,
        primary_color_hex="#4f46e5",
    )


def _make_recording_session(user=None, tenant=None):
    events = []
    session = AsyncMock()

    async def fake_execute(stmt, params=None):
        res = MagicMock()
        sql_str = str(stmt)
        compiled_params = {}
        try:
            compiled_params = dict(stmt.compile().params)
        except Exception:
            pass
        if params:
            compiled_params.update(params)

        if "set_config" in sql_str:
            events.append(("guc", compiled_params))
            res.scalar_one_or_none.return_value = None
            res.scalars.return_value.first.return_value = None
            return res

        if "erp_identity.lookup_school_login" in sql_str:
            events.append(("principal_lookup", compiled_params))
            res.scalar_one_or_none.return_value = user
            res.scalars.return_value.first.return_value = user
            return res

        if "FROM tenants" in sql_str:
            events.append(("tenants", sql_str, compiled_params))
            res.scalar_one_or_none.return_value = tenant
            res.scalars.return_value.first.return_value = tenant
            return res

        if "FROM teacher_employment" in sql_str or "FROM student_profiles" in sql_str:
            events.append(("post_auth_profile", sql_str))
            res.scalar_one_or_none.return_value = None
            res.scalars.return_value.first.return_value = None
            return res

        if "FROM users" in sql_str:
            events.append(("users", sql_str, compiled_params))
            res.scalar_one_or_none.return_value = user
            res.scalars.return_value.first.return_value = user
            return res

        events.append(("other", sql_str, compiled_params))
        res.scalar_one_or_none.return_value = None
        res.scalars.return_value.first.return_value = None
        return res

    session.execute = AsyncMock(side_effect=fake_execute)
    return session, events


def test_students_login_route_depends_on_get_login_db_session():
    matching = [
        route
        for route in students_router.routes
        if isinstance(route, APIRoute) and route.path == "/students/auth/login"
    ]
    assert len(matching) == 1
    dep_calls = [dep.call for dep in matching[0].dependant.dependencies]
    assert get_login_db_session in dep_calls
    assert matching[0].endpoint is student_guardian_login


def test_students_guardian_login_principal_routing_uses_execute_school_login(monkeypatch):
    _reset_state()
    monkeypatch.setenv("DATABASE_PRINCIPAL_ROUTING", "1")
    pw_hash = CredentialService.hash_password("StudentPass#2026")
    tenant = _make_tenant(code="KLE-001", school_id="sch-kle-001")
    user = SimpleNamespace(
        id="usr-stu-1",
        school_id="sch-kle-001",
        user_type="student",
        name="Aarav",
        email="aarav@kle.edu",
        phone="9999999999",
        password_hash=pw_hash,
        is_active=True,
        account_status="ACTIVE",
    )
    session, events = _make_recording_session(user=user, tenant=tenant)

    async def fake_login_db():
        yield session

    app.dependency_overrides[get_login_db_session] = fake_login_db
    try:
        with (
            patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()),
            patch("app.core.login_throttle.require_turnstile", new=AsyncMock()),
        ):
            client = TestClient(app)
            resp = client.post(
                "/api/v1/students/auth/login",
                json={
                    "identifier": "  ADM-2026-01 ",
                    "identifier_type": "ADMISSION_NUMBER",
                    "method": "PASSWORD",
                    "password": "StudentPass#2026",
                    "tenant_code": "KLE-001",
                },
            )
            assert resp.status_code == 200, resp.text
            assert resp.json()["data"]["school_id"] == "sch-kle-001"
    finally:
        app.dependency_overrides.pop(get_login_db_session, None)

    assert not any(ev[0] == "guc" for ev in events)
    principal_calls = [ev for ev in events if ev[0] == "principal_lookup"]
    assert len(principal_calls) == 1
    params = principal_calls[0][1]
    assert params["identifier"] == "adm-2026-01"
    assert params["normalized"] == "adm-2026-01"
    assert params["school"] == "sch-kle-001"
    assert params["by_admission"] is True


def test_students_guardian_login_legacy_mode_sets_rls_gucs_and_rejects_super_admin(monkeypatch):
    _reset_state()
    monkeypatch.setenv("DATABASE_PRINCIPAL_ROUTING", "0")
    pw_hash = CredentialService.hash_password("StudentPass#2026")
    tenant = _make_tenant(code="KLE-001", school_id="sch-kle-001")
    user = SimpleNamespace(
        id="usr-stu-2",
        school_id="sch-kle-001",
        user_type="student",
        name="Diya",
        email="diya@kle.edu",
        phone="9999999999",
        password_hash=pw_hash,
        is_active=True,
        account_status="ACTIVE",
    )
    session, events = _make_recording_session(user=user, tenant=tenant)

    async def fake_login_db():
        yield session

    app.dependency_overrides[get_login_db_session] = fake_login_db
    try:
        with (
            patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()),
            patch("app.core.login_throttle.require_turnstile", new=AsyncMock()),
        ):
            client = TestClient(app)
            resp = client.post(
                "/api/v1/students/auth/login",
                json={
                    "identifier": "Diya@kle.edu",
                    "identifier_type": "EMAIL",
                    "method": "PASSWORD",
                    "password": "StudentPass#2026",
                    "tenant_code": "KLE-001",
                },
            )
            assert resp.status_code == 200, resp.text
    finally:
        app.dependency_overrides.pop(get_login_db_session, None)

    event_types = [ev[0] for ev in events]
    assert event_types == ["tenants", "guc", "users"]
    guc_params = events[1][1]
    assert guc_params["school_id"] == "sch-kle-001"
    assert guc_params["tenant_id"] == str(tenant.id)
    assert guc_params["bypass_rls"] == "false"

    user_sql = events[2][1]
    assert "users.school_id IS NULL" not in user_sql
    assert "users.school_id =" in user_sql

    # Super-admin accounts must be rejected with 403 on student/guardian login
    _reset_state()
    sa_user = SimpleNamespace(
        id="usr-sa-1",
        school_id="sch-kle-001",
        user_type="super_admin",
        name="SA",
        email="sa@kle.edu",
        phone="9999999999",
        password_hash=pw_hash,
        is_active=True,
        account_status="ACTIVE",
    )
    sa_session, _ = _make_recording_session(user=sa_user, tenant=tenant)

    async def fake_sa_db():
        yield sa_session

    app.dependency_overrides[get_login_db_session] = fake_sa_db
    try:
        with (
            patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()),
            patch("app.core.login_throttle.require_turnstile", new=AsyncMock()),
        ):
            client = TestClient(app)
            resp_sa = client.post(
                "/api/v1/students/auth/login",
                json={
                    "identifier": "sa@kle.edu",
                    "identifier_type": "EMAIL",
                    "method": "PASSWORD",
                    "password": "StudentPass#2026",
                    "tenant_code": "KLE-001",
                },
            )
            assert resp_sa.status_code == 403
    finally:
        app.dependency_overrides.pop(get_login_db_session, None)


@pytest.mark.parametrize(
    "url,user_type,has_post_auth_profile",
    [
        ("/api/v1/admin/auth/login", "admin", False),
        ("/api/v1/teacher/auth/login", "teacher", True),
        ("/api/v1/student/auth/login", "student", True),
        ("/api/v1/parent/auth/login", "parent", False),
    ],
)
def test_portal_logins_set_legacy_rls_gucs_and_drop_bypass_after_tenant_resolution(
    monkeypatch, url, user_type, has_post_auth_profile
):
    _reset_state()
    monkeypatch.setenv("DATABASE_PRINCIPAL_ROUTING", "0")
    pw_hash = CredentialService.hash_password("PortalPass#2026")
    tenant = _make_tenant(code="KLE-001", school_id="sch-kle-001")
    user = SimpleNamespace(
        id=f"usr-{user_type}-1",
        school_id="sch-kle-001",
        user_type=user_type,
        name=f"Test {user_type}",
        email=f"{user_type}@kle.edu",
        normalized_email=f"{user_type}@kle.edu",
        password_hash=pw_hash,
        is_active=True,
        account_status="ACTIVE",
        must_change_password=False,
        credential_version=1,
    )

    # 1. Explicit school_code provided: bypass_rls=False with tenant GUCs before querying users
    session_explicit, events_explicit = _make_recording_session(user=user, tenant=tenant)

    async def fake_explicit_db():
        yield session_explicit

    app.dependency_overrides[get_login_db_session] = fake_explicit_db
    try:
        with (
            patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()),
            patch("app.core.login_throttle.require_turnstile", new=AsyncMock()),
        ):
            client = TestClient(app)
            body = {
                "email": f"{user_type}@kle.edu",
                "password": "PortalPass#2026",
                "school_code": "KLE-001",
            }
            resp = client.post(url, json=body)
            assert resp.status_code == 200, f"{url} explicit failed: {resp.text}"
    finally:
        app.dependency_overrides.pop(get_login_db_session, None)

    explicit_types = [ev[0] for ev in events_explicit]
    assert explicit_types[0:3] == ["tenants", "guc", "users"]
    assert events_explicit[1][1] == {
        "school_id": "sch-kle-001",
        "tenant_id": str(tenant.id),
        "bypass_rls": "false",
    }

    # 2. No school_code provided: bypass_rls=True before users, then dropped to bypass_rls=False right after resolve_tenant_for_user
    _reset_state()
    session_implicit, events_implicit = _make_recording_session(user=user, tenant=tenant)

    async def fake_implicit_db():
        yield session_implicit

    app.dependency_overrides[get_login_db_session] = fake_implicit_db
    try:
        with (
            patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()),
            patch("app.core.login_throttle.require_turnstile", new=AsyncMock()),
        ):
            client = TestClient(app)
            body = {
                "email": f"{user_type}@kle.edu",
                "password": "PortalPass#2026",
            }
            resp = client.post(url, json=body)
            assert resp.status_code == 200, f"{url} implicit failed: {resp.text}"
    finally:
        app.dependency_overrides.pop(get_login_db_session, None)

    implicit_types = [ev[0] for ev in events_implicit]
    expected_prefix = ["guc", "users", "tenants", "guc"]
    if has_post_auth_profile:
        expected_prefix.append("post_auth_profile")
    assert implicit_types == expected_prefix

    # Pre-user GUC enables bypass_rls=true for cross-tenant email lookup
    assert events_implicit[0][1] == {
        "school_id": "",
        "tenant_id": "",
        "bypass_rls": "true",
    }
    # Post-resolve_tenant_for_user GUC drops bypass_rls=false and scopes to resolved tenant BEFORE any profile lookup
    assert events_implicit[3][1] == {
        "school_id": "sch-kle-001",
        "tenant_id": str(tenant.id),
        "bypass_rls": "false",
    }
