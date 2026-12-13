import logging
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
import httpx
import redis.asyncio as aioredis

from app.core import config as app_config
from app.core import login_throttle as lt_mod
from app.core import turnstile as ts_mod
from app.db.session import get_db_session
from app.main import app
from app.services import student_rate_limit as rl_mod
from app.services.credential import CredentialService


def _reset_all():
    rl_mod._mem_windows.clear()
    lt_mod._mem_lockouts.clear()
    ts_mod._mem_seen_tokens.clear()


def _broken_redis():
    m = MagicMock()
    m.eval = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    m.get = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    m.set = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    m.setex = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    m.delete = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    return m


def _make_fake_session(user=None, tenant=None):
    session = AsyncMock()

    async def fake_execute(stmt):
        res = MagicMock()
        sql_str = str(stmt)
        if "FROM tenants" in sql_str:
            res.scalar_one_or_none.return_value = tenant
            res.scalars.return_value.first.return_value = tenant
        elif "FROM student_profiles" in sql_str:
            res.scalar_one_or_none.return_value = None
            res.scalars.return_value.first.return_value = None
        else:
            res.scalar_one_or_none.return_value = user
            res.scalars.return_value.first.return_value = user
        return res

    async def fake_scalar(stmt):
        sql_str = str(stmt)
        if "FROM tenants" in sql_str:
            return tenant
        if "FROM student_profiles" in sql_str:
            return None
        return user

    session.execute = AsyncMock(side_effect=fake_execute)
    session.scalar = AsyncMock(side_effect=fake_scalar)
    return session


def test_non_admin_login_requires_captcha_after_three_account_failures_and_supports_all_portals():
    portals = [
        ("/api/v1/auth/login", {"identifier": "user@x.edu", "password": "bad", "school_code": "NO-SCH"}),
        ("/api/v1/teacher/auth/login", {"identifier": "t@x.edu", "password": "bad", "school_code": "NO-SCH"}),
        ("/api/v1/student/auth/login", {"identifier": "s@x.edu", "password": "bad", "school_code": "NO-SCH"}),
        ("/api/v1/parent/auth/login", {"identifier": "p@x.edu", "password": "bad", "school_code": "NO-SCH"}),
        (
            "/api/v1/students/auth/login",
            {"identifier": "stu@x.edu", "identifier_type": "EMAIL", "method": "PASSWORD", "password": "bad", "tenant_code": "SCH-1"},
        ),
    ]

    for url, payload in portals:
        _reset_all()
        mock_sess = _make_fake_session()

        async def _fake_db():
            yield mock_sess

        app.dependency_overrides[get_db_session] = _fake_db
        from app.db.session import get_login_db_session, get_platform_db_session, get_platform_login_db_session
        app.dependency_overrides[get_login_db_session] = _fake_db
        app.dependency_overrides[get_platform_db_session] = _fake_db
        app.dependency_overrides[get_platform_login_db_session] = _fake_db
        try:
            with patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()):
                client = TestClient(app, client=("198.51.100.10", 50000))

                # First 3 failures -> 401 Invalid credentials
                for _ in range(3):
                    r = client.post(url, json=payload)
                    assert r.status_code == 401, f"{url}: expected 401, got {r.status_code}"

                # 4th attempt (LOGIN_FAIL_ACCOUNT == 3) -> 403 {"error": "CAPTCHA_REQUIRED"}
                r_cap = client.post(url, json=payload)
                assert r_cap.status_code == 403
                assert r_cap.json() == {"error": "CAPTCHA_REQUIRED"}
        finally:
            app.dependency_overrides.pop(get_db_session, None)
            app.dependency_overrides.pop(get_login_db_session, None)
            app.dependency_overrides.pop(get_platform_db_session, None)
            app.dependency_overrides.pop(get_platform_login_db_session, None)


def test_non_admin_login_requires_captcha_when_ip_exceeds_half_budget(monkeypatch):
    _reset_all()
    monkeypatch.setitem(
        app_config.RATE_LIMIT_POLICIES,
        "LOGIN_FAIL_IP",
        app_config.RateLimitPolicy("LOGIN_FAIL_IP", 6, 900, "{ip}", fail_mode="closed"),
    )
    mock_sess = _make_fake_session()

    async def _fake_db():
        yield mock_sess

    app.dependency_overrides[get_db_session] = _fake_db
    from app.db.session import get_login_db_session, get_platform_db_session, get_platform_login_db_session
    app.dependency_overrides[get_login_db_session] = _fake_db
    app.dependency_overrides[get_platform_db_session] = _fake_db
    app.dependency_overrides[get_platform_login_db_session] = _fake_db
    try:
        with patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()):
            client = TestClient(app, client=("198.51.100.20", 50000))
            # Fail 4 distinct accounts (1 fail each -> LOGIN_FAIL_ACCOUNT=1 < 3, but LOGIN_FAIL_IP=4 > 3)
            for idx in range(4):
                r = client.post(
                    "/api/v1/auth/login",
                    json={"identifier": f"u{idx}@x.edu", "password": "bad", "school_code": "NO-SCH"},
                )
                assert r.status_code == 401

            # Fresh account from the same IP (>50% IP budget) must hit CAPTCHA immediately
            r_fresh = client.post(
                "/api/v1/auth/login",
                json={"identifier": "fresh@x.edu", "password": "bad", "school_code": "NO-SCH"},
            )
            assert r_fresh.status_code == 403
            assert r_fresh.json() == {"error": "CAPTCHA_REQUIRED"}
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        app.dependency_overrides.pop(get_login_db_session, None)
        app.dependency_overrides.pop(get_platform_db_session, None)
        app.dependency_overrides.pop(get_platform_login_db_session, None)


def test_admin_and_super_admin_require_captcha_after_first_failure():
    admin_portals = [
        ("/api/v1/admin/auth/login", {"email": "adm@x.edu", "password": "bad", "school_code": "NO-SCH"}),
        ("/api/v1/super-admin/auth/login", {"email": "sa@x.edu", "password": "bad"}),
    ]
    for url, payload in admin_portals:
        _reset_all()
        mock_sess = _make_fake_session()

        async def _fake_db():
            yield mock_sess

        app.dependency_overrides[get_db_session] = _fake_db
        from app.db.session import get_login_db_session, get_platform_db_session, get_platform_login_db_session
        app.dependency_overrides[get_login_db_session] = _fake_db
        app.dependency_overrides[get_platform_db_session] = _fake_db
        app.dependency_overrides[get_platform_login_db_session] = _fake_db
        try:
            with patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()):
                client = TestClient(app, client=("198.51.100.30", 50000))
                # 1st attempt allowed without Turnstile -> 401
                r1 = client.post(url, json=payload)
                assert r1.status_code == 401

                # Immediately after 1st failure -> 2nd attempt requires Turnstile
                r2 = client.post(url, json=payload)
                assert r2.status_code == 403
                assert r2.json() == {"error": "CAPTCHA_REQUIRED"}
        finally:
            app.dependency_overrides.pop(get_db_session, None)
            app.dependency_overrides.pop(get_login_db_session, None)
            app.dependency_overrides.pop(get_platform_db_session, None)
            app.dependency_overrides.pop(get_platform_login_db_session, None)


def test_siteverify_timeout_remoteip_secret_and_replay_rejection(monkeypatch):
    _reset_all()
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "test-turnstile-secret-from-env")

    captured = {}

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            captured["timeout"] = kwargs.get("timeout")

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, data=None):
            captured["url"] = url
            captured["data"] = dict(data or {})
            resp = MagicMock()
            resp.status_code = 200
            if data.get("response") == "expired-token":
                resp.json.return_value = {"success": False, "error-codes": ["timeout-or-duplicate"]}
            else:
                resp.json.return_value = {"success": True, "action": "login"}
            return resp

    mock_sess = _make_fake_session()

    async def _fake_db():
        yield mock_sess

    app.dependency_overrides[get_db_session] = _fake_db
    from app.db.session import get_login_db_session, get_platform_db_session, get_platform_login_db_session
    app.dependency_overrides[get_login_db_session] = _fake_db
    app.dependency_overrides[get_platform_db_session] = _fake_db
    app.dependency_overrides[get_platform_login_db_session] = _fake_db
    try:
        with (
            patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()),
            patch("app.core.turnstile.httpx.AsyncClient", new=_FakeAsyncClient),
        ):
            client = TestClient(app, client=("198.51.100.44", 50000))
            payload = {"email": "adm@x.edu", "password": "bad", "school_code": "NO-SCH"}

            # 1st failure arms admin CAPTCHA
            assert client.post("/api/v1/admin/auth/login", json=payload).status_code == 401

            # Expired / invalid Cloudflare token -> 403 CAPTCHA_REQUIRED
            r_exp = client.post("/api/v1/admin/auth/login", json={**payload, "turnstile_token": "expired-token"})
            assert r_exp.status_code == 403
            assert r_exp.json() == {"error": "CAPTCHA_REQUIRED"}
            assert captured["timeout"] == 3.0
            assert captured["data"]["secret"] == "test-turnstile-secret-from-env"
            assert captured["data"]["remoteip"] == "198.51.100.44"

            # Valid token succeeds (proceeds to credentials -> 401)
            r_ok = client.post("/api/v1/admin/auth/login", json={**payload, "turnstile_token": "single-use-tok-1"})
            assert r_ok.status_code == 401

            # Replaying the exact same valid token is rejected with 403 CAPTCHA_REQUIRED
            r_replay = client.post("/api/v1/admin/auth/login", json={**payload, "turnstile_token": "single-use-tok-1"})
            assert r_replay.status_code == 403
            assert r_replay.json() == {"error": "CAPTCHA_REQUIRED"}
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        app.dependency_overrides.pop(get_login_db_session, None)
        app.dependency_overrides.pop(get_platform_db_session, None)
        app.dependency_overrides.pop(get_platform_login_db_session, None)


def test_cloudflare_unreachable_fails_closed_for_admin_and_open_for_student(monkeypatch, caplog):
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "test-turnstile-secret-from-env")

    class _DownAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, data=None):
            raise httpx.ConnectTimeout("Cloudflare siteverify timed out")

    # 1. Admin route MUST fail closed when Cloudflare is unreachable
    _reset_all()
    mock_sess = _make_fake_session()

    async def _fake_db():
        yield mock_sess

    app.dependency_overrides[get_db_session] = _fake_db
    from app.db.session import get_login_db_session, get_platform_db_session, get_platform_login_db_session
    app.dependency_overrides[get_login_db_session] = _fake_db
    app.dependency_overrides[get_platform_db_session] = _fake_db
    app.dependency_overrides[get_platform_login_db_session] = _fake_db
    try:
        with (
            caplog.at_level(logging.WARNING),
            patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()),
            patch("app.core.turnstile.httpx.AsyncClient", new=_DownAsyncClient),
        ):
            client = TestClient(app, client=("198.51.100.51", 50000))
            assert client.post("/api/v1/admin/auth/login", json={"email": "adm@x.edu", "password": "bad"}).status_code == 401
            r_admin = client.post(
                "/api/v1/admin/auth/login",
                json={"email": "adm@x.edu", "password": "bad", "turnstile_token": "tok-during-outage"},
            )
            assert r_admin.status_code == 403
            assert r_admin.json() == {"error": "CAPTCHA_REQUIRED"}

        # 2. Student login route MUST fail OPEN (with logged warning) when token is present and Cloudflare is unreachable
        _reset_all()
        pw_hash = CredentialService.hash_password("StuPass#2026")
        student_user = SimpleNamespace(
            id="usr-s1",
            school_id="SCH-1",
            user_type="student",
            name="Stu",
            email="stu@x.edu",
            normalized_email="stu@x.edu",
            password_hash=pw_hash,
            is_active=True,
            account_status="ACTIVE",
            must_change_password=False,
        )
        tenant_obj = SimpleNamespace(
            id="00000000-0000-0000-0000-000000000002",
            school_id="SCH-1",
            school_code="SCH-1",
            name="Test School",
            status="ACTIVE",
        )
        sess_stu = _make_fake_session(user=student_user, tenant=tenant_obj)

        async def _fake_stu_db():
            yield sess_stu

        app.dependency_overrides[get_db_session] = _fake_stu_db
        from app.db.session import get_login_db_session, get_platform_db_session, get_platform_login_db_session
        app.dependency_overrides[get_login_db_session] = _fake_stu_db
        app.dependency_overrides[get_platform_db_session] = _fake_stu_db
        app.dependency_overrides[get_platform_login_db_session] = _fake_stu_db
        with (
            caplog.at_level(logging.WARNING),
            patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()),
            patch("app.core.turnstile.httpx.AsyncClient", new=_DownAsyncClient),
        ):
            caplog.clear()
            stu_client = TestClient(app, client=("198.51.100.52", 50000))
            for _ in range(3):
                assert (
                    stu_client.post(
                        "/api/v1/student/auth/login",
                        json={"identifier": "stu@x.edu", "password": "bad", "school_code": "SCH-1"},
                    ).status_code
                    == 401
                )

            # Missing token still returns 403 even on student route
            assert (
                stu_client.post(
                    "/api/v1/student/auth/login",
                    json={"identifier": "stu@x.edu", "password": "StuPass#2026", "school_code": "SCH-1"},
                ).status_code
                == 403
            )

            # With token supplied and Cloudflare unreachable -> fail OPEN with logged WARNING -> 200 login
            r_stu_ok = stu_client.post(
                "/api/v1/student/auth/login",
                json={
                    "identifier": "stu@x.edu",
                    "password": "StuPass#2026",
                    "school_code": "SCH-1",
                    "turnstile_token": "tok-stu-outage",
                },
            )
            assert r_stu_ok.status_code == 200
            assert any("failing OPEN for student route" in rec.getMessage() for rec in caplog.records)
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        app.dependency_overrides.pop(get_login_db_session, None)
        app.dependency_overrides.pop(get_platform_db_session, None)
        app.dependency_overrides.pop(get_platform_login_db_session, None)


_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_super_admin_standalone_backend_requires_captcha_after_first_failure_and_fails_closed():
    code = """
import sys
from unittest.mock import AsyncMock, MagicMock, patch
import httpx
sys.path.insert(0, sys.argv[1])
from fastapi.testclient import TestClient
from app.main import app
from app.db.session import get_db_session
from app.core import login_throttle as lt
from app.core import turnstile as ts

lt._mem_windows.clear()
lt._mem_lockouts.clear()
ts._mem_seen_tokens.clear()

mock_res = MagicMock()
mock_res.scalar_one_or_none.return_value = None
mock_sess = AsyncMock()
mock_sess.execute.return_value = mock_res

async def fake_db():
    yield mock_sess

app.dependency_overrides[get_db_session] = fake_db
client = TestClient(app, client=("198.51.100.60", 50000))

r1 = client.post("/api/v1/super-admin/auth/login", json={"email": "owner@webkoder.in", "password": "wrong"})
assert r1.status_code == 401

r2 = client.post("/api/v1/super-admin/auth/login", json={"email": "owner@webkoder.in", "password": "wrong"})
assert r2.status_code == 403
assert r2.json() == {"error": "CAPTCHA_REQUIRED"}

class _DownClient:
    def __init__(self, *a, **k): pass
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False
    async def post(self, *a, **k): raise httpx.ConnectTimeout("down")

with patch.dict("os.environ", {"TURNSTILE_SECRET_KEY": "secret-123"}), patch("app.core.turnstile.httpx.AsyncClient", new=_DownClient):
    r3 = client.post("/api/v1/super-admin/auth/login", json={"email": "owner@webkoder.in", "password": "wrong", "turnstile_token": "tok"})
    assert r3.status_code == 403
    assert r3.json() == {"error": "CAPTCHA_REQUIRED"}

print("SUPER_ADMIN_TURNSTILE_OK")
"""
    proc = subprocess.run(
        [sys.executable, "-c", code, str(_REPO_ROOT / "super_admin" / "backend")],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "SUPER_ADMIN_TURNSTILE_OK" in proc.stdout


def test_env_example_files_declare_turnstile_keys_without_hardcoded_secrets():
    for rel in (
        "backend/.env.example",
        "frontend/.env.example",
        "super_admin/backend/.env.example",
    ):
        content = (_REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "TURNSTILE_SITE_KEY=" in content
        if "backend" in rel:
            assert "TURNSTILE_SECRET_KEY=\n" in content or "TURNSTILE_SECRET_KEY=\r\n" in content
