import logging
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
import pytest
import redis.asyncio as aioredis

from app.core import login_throttle as lt_mod
from app.core.login_throttle import (
    LoginThrottle,
    normalize_account_identifier,
)
from app.core.turnstile import CaptchaRequiredError
from app.db.session import get_db_session
from app.main import app
from app.services import student_rate_limit as rl_mod
from app.services.credential import CredentialService


def _reset_throttle_state():
    rl_mod._mem_windows.clear()
    lt_mod._mem_lockouts.clear()


def _broken_redis():
    m = MagicMock()
    m.eval = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    m.get = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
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
        else:
            res.scalar_one_or_none.return_value = user
            res.scalars.return_value.first.return_value = user
        return res

    async def fake_scalar(stmt):
        sql_str = str(stmt)
        if "FROM tenants" in sql_str:
            return tenant
        return user

    session.execute = AsyncMock(side_effect=fake_execute)
    session.scalar = AsyncMock(side_effect=fake_scalar)
    session.add = MagicMock()
    session.flush = AsyncMock()
    return session


def test_nfkc_trim_lowercase_normalization():
    assert normalize_account_identifier("  Admin@WebKoder.IN ") == "admin@webkoder.in"
    assert normalize_account_identifier("Ａｄｍｉｎ@x.com ") == "admin@x.com"


@pytest.mark.asyncio
async def test_exponential_backoff_steps_and_30min_cap():
    _reset_throttle_state()
    req = SimpleNamespace(client=SimpleNamespace(host="198.51.100.10"), headers={})

    with patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()):
        throttle = LoginThrottle(req, identifier="user@school.edu", tenant_code="SCH-1")
        # Failures 1..4 -> no lockout yet
        for _ in range(4):
            await throttle.record_failure()
        assert await throttle._get_active_lock_retry_after() == 0

        # Failure 5 -> 60s (1 min)
        await throttle.record_failure()
        ra5 = await throttle._get_active_lock_retry_after()
        assert 55 <= ra5 <= 60

        # Failure 6 -> 300s (5 min)
        await throttle.record_failure()
        ra6 = await throttle._get_active_lock_retry_after()
        assert 295 <= ra6 <= 300

        # Failure 7 -> 900s (15 min)
        await throttle.record_failure()
        ra7 = await throttle._get_active_lock_retry_after()
        assert 895 <= ra7 <= 900

        # Failure 8 & 9 -> capped at 1800s (30 min)
        await throttle.record_failure()
        ra8 = await throttle._get_active_lock_retry_after()
        assert 1795 <= ra8 <= 1800

        await throttle.record_failure()
        ra9 = await throttle._get_active_lock_retry_after()
        assert 1795 <= ra9 <= 1800

        # Successful login resets account+IP counter and lockout
        await throttle.record_success()
        assert await throttle._get_active_lock_retry_after() == 0


@pytest.mark.asyncio
async def test_anti_dos_account_wide_triggers_captcha_not_lockout_from_other_ip():
    _reset_throttle_state()
    attacker_ips = [f"203.0.113.{i}" for i in range(1, 25)]
    victim_req = SimpleNamespace(client=SimpleNamespace(host="198.51.100.99"), headers={})

    with patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()):
        # Simulate 24 distributed failures against victim account from attacker IPs
        for ip in attacker_ips:
            req_att = SimpleNamespace(client=SimpleNamespace(host=ip), headers={})
            t_att = LoginThrottle(req_att, identifier="victim@school.edu", tenant_code="SCH-1")
            await t_att.record_failure()

        # Victim from clean IP is NOT hard-blocked at 24/hr; instead CaptchaRequiredError (403) is raised
        t_victim = LoginThrottle(victim_req, identifier="victim@school.edu", tenant_code="SCH-1")
        with pytest.raises(CaptchaRequiredError):
            await t_victim.check_before_login()
        assert t_victim.captcha_required is True
        with patch("app.core.login_throttle.require_turnstile", new=AsyncMock()):
            await t_victim.check_before_login(turnstile_token="valid-tok")


def test_all_endpoints_enforce_generic_401_dummy_hash_logging_and_limits(caplog):
    _reset_throttle_state()
    secret_pw = "MySecretPass#2026"
    wrong_pw = "WrongAttempt#9999"

    # Endpoints tested for unknown user/school + dummy password + structured log + threshold
    portal_cases = [
        # (url, payload, is_admin, expected_limit)
        (
            "/api/v1/auth/login",
            {"identifier": "nobody@x.edu", "password": wrong_pw, "school_code": "NO-SCH"},
            False,
            5,
        ),
        (
            "/api/v1/teacher/auth/login",
            {"identifier": "t@x.edu", "password": wrong_pw, "school_code": "NO-SCH"},
            False,
            5,
        ),
        (
            "/api/v1/student/auth/login",
            {"identifier": "s@x.edu", "password": wrong_pw, "school_code": "NO-SCH"},
            False,
            5,
        ),
        (
            "/api/v1/parent/auth/login",
            {"identifier": "p@x.edu", "password": wrong_pw, "school_code": "NO-SCH"},
            False,
            5,
        ),
        (
            "/api/v1/students/auth/login",
            {
                "identifier": "stu@x.edu",
                "identifier_type": "EMAIL",
                "method": "PASSWORD",
                "password": wrong_pw,
                "tenant_code": "SCH-1",
            },
            False,
            5,
        ),
        (
            "/api/v1/admin/auth/login",
            {"email": "adm@x.edu", "password": wrong_pw, "school_code": "NO-SCH"},
            True,
            3,
        ),
        (
            "/api/v1/super-admin/auth/login",
            {"email": "sa@x.edu", "password": wrong_pw},
            True,
            3,
        ),
    ]

    for url, body, _is_admin, limit in portal_cases:
        _reset_throttle_state()
        mock_sess = _make_fake_session(user=None, tenant=None)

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
                patch("app.core.login_throttle.require_turnstile", new=AsyncMock()),
                patch.object(
                    CredentialService,
                    "verify_password",
                    wraps=CredentialService.verify_password,
                ) as spy_verify,
            ):
                caplog.clear()
                client = TestClient(app)

                for _ in range(limit):
                    r = client.post(url, json=body)
                    assert r.status_code == 401, f"{url} returned {r.status_code}: {r.text}"
                    assert r.json()["detail"] == "Invalid credentials"

                # Dummy hash verification ran once per unknown-user/unknown-school attempt
                assert spy_verify.call_count == limit

                # Next request must be throttled with 429 + Retry-After + generic JSON
                r_429 = client.post(url, json=body)
                assert r_429.status_code == 429, f"{url} expected 429, got {r_429.status_code}"
                assert "Retry-After" in r_429.headers
                assert r_429.json()["error"] == "RATE_LIMITED"

                # Structured logs contain tenant, identifier_hash, ip, outcome and never raw password
                log_text = "\n".join(rec.getMessage() for rec in caplog.records)
                assert "identifier_hash=" in log_text
                assert "outcome=THROTTLED" in log_text
                assert wrong_pw not in log_text
                assert secret_pw not in log_text
        finally:
            app.dependency_overrides.pop(get_db_session, None)
            app.dependency_overrides.pop(get_login_db_session, None)
            app.dependency_overrides.pop(get_platform_db_session, None)
            app.dependency_overrides.pop(get_platform_login_db_session, None)


def test_admin_login_nfkc_normalization_and_reset_on_success():
    _reset_throttle_state()
    pw_hash = CredentialService.hash_password("AdminPass#2026")
    tenant_obj = SimpleNamespace(
        id="00000000-0000-0000-0000-000000000001",
        school_id="sch-1",
        school_code="SCH-1",
        name="Test School",
        status="ACTIVE",
    )
    user_obj = SimpleNamespace(
        id="usr-adm-1",
        school_id="sch-1",
        user_type="admin",
        name="Admin User",
        email="admin@x.com",
        normalized_email="admin@x.com",
        password_hash=pw_hash,
        is_active=True,
        account_status="ACTIVE",
        must_change_password=False,
        credential_version=1,
    )
    mock_sess = _make_fake_session(user=user_obj, tenant=tenant_obj)

    async def _fake_db():
        yield mock_sess

    app.dependency_overrides[get_db_session] = _fake_db
    from app.db.session import get_login_db_session
    app.dependency_overrides[get_login_db_session] = _fake_db
    try:
        with (
            patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()),
            patch("app.core.login_throttle.require_turnstile", new=AsyncMock()),
        ):
            client = TestClient(app)

            # 2 failed attempts with mixed casing/whitespace/NFKC share the 3-attempt admin bucket
            r1 = client.post(
                "/api/v1/admin/auth/login",
                json={"email": "Admin@x.com", "password": "bad", "school_code": "SCH-1"},
            )
            r2 = client.post(
                "/api/v1/admin/auth/login",
                json={"email": " Ａｄｍｉｎ@x.com ", "password": "bad", "school_code": "SCH-1"},
            )
            assert r1.status_code == 401
            assert r2.status_code == 401

            # Successful login succeeds and resets the account+IP counter
            r_ok = client.post(
                "/api/v1/admin/auth/login",
                json={"email": "admin@x.com", "password": "AdminPass#2026", "school_code": "SCH-1"},
            )
            assert r_ok.status_code == 200

            # Full 3 fresh failures allowed again before 4th throttles
            for _ in range(3):
                assert (
                    client.post(
                        "/api/v1/admin/auth/login",
                        json={"email": "admin@x.com", "password": "bad", "school_code": "SCH-1"},
                    ).status_code
                    == 401
                )
            assert (
                client.post(
                    "/api/v1/admin/auth/login",
                    json={"email": "admin@x.com", "password": "bad", "school_code": "SCH-1"},
                ).status_code
                == 429
            )
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        app.dependency_overrides.pop(get_login_db_session, None)


def test_students_auth_login_anti_dos_cross_ip():
    _reset_throttle_state()
    pw_hash = CredentialService.hash_password("StuPass#2026")
    user_obj = SimpleNamespace(
        id="usr-s1",
        school_id="SCH-1",
        user_type="student",
        name="Stu",
        email="victim@stu.edu",
        phone="9999999999",
        password_hash=pw_hash,
        is_active=True,
        account_status="ACTIVE",
    )
    tenant = SimpleNamespace(id=None, school_id="SCH-1", school_code="SCH-1", status="ACTIVE")
    mock_sess = _make_fake_session(user=user_obj, tenant=tenant)

    async def _fake_db():
        yield mock_sess

    app.dependency_overrides[get_db_session] = _fake_db
    from app.db.session import get_login_db_session
    app.dependency_overrides[get_login_db_session] = _fake_db
    try:
        with (
            patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()),
            patch("app.core.login_throttle.require_turnstile", new=AsyncMock()),
        ):
            attacker_client = TestClient(app, client=("173.245.48.10", 50000))
            victim_client = TestClient(app, client=("198.51.100.55", 50001))

            # Attacker sends 5 wrong attempts via Cloudflare edge IP -> throttled on attacker IP
            for _ in range(5):
                r = attacker_client.post(
                    "/api/v1/students/auth/login",
                    headers={"CF-Connecting-IP": "198.51.100.77"},
                    json={
                        "identifier": "victim@stu.edu",
                        "identifier_type": "EMAIL",
                        "method": "PASSWORD",
                        "password": "wrong",
                        "tenant_code": "SCH-1",
                    },
                )
                assert r.status_code == 401

            # 6th attempt from attacker IP is throttled with 429
            r_att_429 = attacker_client.post(
                "/api/v1/students/auth/login",
                headers={"CF-Connecting-IP": "198.51.100.77"},
                json={
                    "identifier": "victim@stu.edu",
                    "identifier_type": "EMAIL",
                    "method": "PASSWORD",
                    "password": "wrong",
                    "tenant_code": "SCH-1",
                },
            )
            assert r_att_429.status_code == 429

            # Victim from their own IP still logs in cleanly (no global account lockout!)
            r_victim = victim_client.post(
                "/api/v1/students/auth/login",
                json={
                    "identifier": "victim@stu.edu",
                    "identifier_type": "EMAIL",
                    "method": "PASSWORD",
                    "password": "StuPass#2026",
                    "tenant_code": "SCH-1",
                },
            )
            assert r_victim.status_code == 200
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        app.dependency_overrides.pop(get_login_db_session, None)


_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_super_admin_standalone_backend_login_throttle():
    # Run isolated check against super_admin/backend in a clean subprocess so `app` package doesn't collide
    code = """
import sys, uuid
from unittest.mock import AsyncMock, MagicMock, patch
sys.path.insert(0, sys.argv[1])
from fastapi.testclient import TestClient
from app.main import app
from app.db.session import get_db_session
from app.core.security import hash_password
from app.core import login_throttle as lt

lt._mem_windows.clear()
lt._mem_lockouts.clear()

admin_obj = MagicMock()
admin_obj.id = uuid.uuid4()
admin_obj.email = "owner@example.com"
admin_obj.full_name = "Platform Owner"
admin_obj.password_hash = hash_password("SuperPass#2026")
admin_obj.token_version = 1
admin_obj.created_at = "2026-01-01T00:00:00Z"

mock_res = MagicMock()
mock_res.scalar_one_or_none.return_value = admin_obj
mock_sess = AsyncMock()
mock_sess.execute.return_value = mock_res

async def fake_db():
    yield mock_sess

app.dependency_overrides[get_db_session] = fake_db
client = TestClient(app)

with patch("app.core.login_throttle.require_turnstile", new=AsyncMock()):
    for _ in range(3):
        r = client.post("/api/v1/super-admin/auth/login", json={"email": "owner@example.com ", "password": "wrong"})
        assert r.status_code == 401
        assert r.json()["detail"] == "Invalid credentials"

    r429 = client.post("/api/v1/super-admin/auth/login", json={"email": "owner@example.com", "password": "wrong"})
    assert r429.status_code == 429
    assert "Retry-After" in r429.headers
    assert r429.json()["error"] == "RATE_LIMITED"
print("SUPER_ADMIN_BACKEND_OK")
"""
    proc = subprocess.run(
        [sys.executable, "-c", code, str(_REPO_ROOT / "super_admin" / "backend")],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "SUPER_ADMIN_BACKEND_OK" in proc.stdout
