import asyncio
import logging
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

import fakeredis
import fakeredis.aioredis
from fastapi.testclient import TestClient
import pytest
import redis.asyncio as aioredis

from app.core import config as app_config
from app.core import login_throttle as lt_mod
from app.core.login_throttle import LoginThrottle
from app.core import turnstile as ts_mod
from app.db.session import get_db_session
from app.main import app
from app.services import guardian_service as gs_mod
from app.services import student_rate_limit as rl_mod
from app.services.credential import CredentialService
from app.services.guardian_service import GuardianService
from app.services.student_rate_limit import StudentRateLimitService


def _clear_mem_stores():
    rl_mod._mem_windows.clear()
    lt_mod._mem_lockouts.clear()
    ts_mod._mem_seen_tokens.clear()
    gs_mod._mem_otps.clear()
    gs_mod._mem_otp_attempts.clear()
    gs_mod._mem_otp_cooldowns.clear()


def _fake_redis_factory(server: fakeredis.FakeServer):
    """Return a FakeAsyncRedis bound to the shared FakeServer without hard-binding a single event loop."""
    return lambda: fakeredis.aioredis.FakeRedis(server=server, decode_responses=True)


def _make_tenant(code: str = "SCH-1", school_id: str = "sch-1"):
    return SimpleNamespace(
        id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
        school_id=school_id,
        school_code=code,
        slug=code.lower(),
        name="Demo School",
        status="ACTIVE",
        logo_url=None,
        primary_color_hex="#4f46e5",
    )


def _make_db_session(users_by_email: dict, tenant=None):
    session = AsyncMock()

    async def fake_execute(stmt):
        res = MagicMock()
        sql_str = str(stmt)
        if "FROM tenants" in sql_str:
            res.scalar_one_or_none.return_value = tenant
            res.scalars.return_value.first.return_value = tenant
            return res
        if "FROM student_profiles" in sql_str:
            res.scalar_one_or_none.return_value = None
            res.scalars.return_value.first.return_value = None
            return res

        # Match the queried user email from compiled bind params when present
        matched_user = None
        try:
            params = stmt.compile().params
            for val in params.values():
                if isinstance(val, str):
                    key = val.strip().lower()
                    if key in users_by_email:
                        matched_user = users_by_email[key]
                        break
        except Exception:
            pass
        if matched_user is None and len(users_by_email) == 1:
            # Wait: only fall back if no params matched? No, preserve None when testing unknown users!
            pass
        res.scalar_one_or_none.return_value = matched_user
        res.scalars.return_value.first.return_value = matched_user
        return res

    async def fake_scalar(stmt):
        sql_str = str(stmt)
        if "FROM tenants" in sql_str:
            return tenant
        if "FROM student_profiles" in sql_str:
            return None
        return None

    session.execute = AsyncMock(side_effect=fake_execute)
    session.scalar = AsyncMock(side_effect=fake_scalar)
    return session


def test_1_thirty_students_behind_one_ip_all_log_in_without_throttling():
    _clear_mem_stores()
    server = fakeredis.FakeServer()
    pw_hash = CredentialService.hash_password("StudentPass#2026")
    tenant = _make_tenant()
    users = {
        f"student{i:02d}@school.edu": SimpleNamespace(
            id=f"usr-stu-{i:02d}",
            school_id="sch-1",
            user_type="student",
            name=f"Student {i:02d}",
            email=f"student{i:02d}@school.edu",
            normalized_email=f"student{i:02d}@school.edu",
            password_hash=pw_hash,
            is_active=True,
            account_status="ACTIVE",
            must_change_password=False,
        )
        for i in range(1, 31)
    }
    session = _make_db_session(users, tenant=tenant)

    async def fake_db():
        yield session

    app.dependency_overrides[get_db_session] = fake_db
    from app.db.session import get_login_db_session, get_platform_db_session, get_platform_login_db_session
    app.dependency_overrides[get_login_db_session] = fake_db
    app.dependency_overrides[get_platform_db_session] = fake_db
    app.dependency_overrides[get_platform_login_db_session] = fake_db
    try:
        with (
            patch.object(rl_mod, "get_redis_client", side_effect=_fake_redis_factory(server)),
            patch(
                "app.core.turnstile.verify_turnstile_token",
                new=AsyncMock(side_effect=lambda tok, **kw: bool(tok)),
            ),
        ):
            client = TestClient(app, client=("203.0.113.10", 50000))
            for i in range(1, 31):
                resp = client.post(
                    "/api/v1/student/auth/login",
                    json={
                        "identifier": f"student{i:02d}@school.edu",
                        "password": "StudentPass#2026",
                        "school_code": "SCH-1",
                    },
                )
                assert resp.status_code == 200, f"student{i:02d} got {resp.status_code}: {resp.text}"

            # Confirm LOGIN_FAIL_IP counter in Redis is zero after 30 successful logins
            r_sync = fakeredis.FakeRedis(server=server, decode_responses=True)
            ip_key = StudentRateLimitService.derive_policy_key("LOGIN_FAIL_IP", ip="203.0.113.10")
            assert r_sync.zcard(ip_key) == 0
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        app.dependency_overrides.pop(get_login_db_session, None)
        app.dependency_overrides.pop(get_platform_db_session, None)
        app.dependency_overrides.pop(get_platform_login_db_session, None)


def test_2_and_3_five_wrong_passwords_isolation_captcha_and_reset_on_success():
    _clear_mem_stores()
    server = fakeredis.FakeServer()
    pw_hash = CredentialService.hash_password("CorrectPass#2026")
    tenant = _make_tenant()
    users = {
        "a@school.edu": SimpleNamespace(
            id="usr-a",
            school_id="sch-1",
            user_type="student",
            name="Student A",
            email="a@school.edu",
            normalized_email="a@school.edu",
            password_hash=pw_hash,
            is_active=True,
            account_status="ACTIVE",
            must_change_password=False,
        ),
        "b@school.edu": SimpleNamespace(
            id="usr-b",
            school_id="sch-1",
            user_type="student",
            name="Student B",
            email="b@school.edu",
            normalized_email="b@school.edu",
            password_hash=pw_hash,
            is_active=True,
            account_status="ACTIVE",
            must_change_password=False,
        ),
    }
    session = _make_db_session(users, tenant=tenant)

    async def fake_db():
        yield session

    app.dependency_overrides[get_db_session] = fake_db
    from app.db.session import get_login_db_session, get_platform_db_session, get_platform_login_db_session
    app.dependency_overrides[get_login_db_session] = fake_db
    app.dependency_overrides[get_platform_db_session] = fake_db
    app.dependency_overrides[get_platform_login_db_session] = fake_db
    try:
        with (
            patch.object(rl_mod, "get_redis_client", side_effect=_fake_redis_factory(server)),
            patch(
                "app.core.turnstile.verify_turnstile_token",
                new=AsyncMock(side_effect=lambda tok, **kw: bool(tok)),
            ),
        ):
            client_ip_x = TestClient(app, client=("198.51.100.1", 50000))
            client_ip_y = TestClient(app, client=("198.51.100.2", 50001))

            # --- Part 2: 5 wrong passwords for Account A from IP X ---
            for attempt in range(5):
                payload = {
                    "identifier": "a@school.edu",
                    "password": "WrongPassword!",
                    "school_code": "SCH-1",
                }
                if attempt >= 3:
                    # Attempts 4 and 5 require Turnstile after LOGIN_FAIL_ACCOUNT >= 3
                    payload["turnstile_token"] = f"tok-x-{attempt}"
                r = client_ip_x.post("/api/v1/auth/login", json=payload)
                assert r.status_code == 401

            # 6th attempt for Account A from IP X -> 429 with Retry-After
            r_locked = client_ip_x.post(
                "/api/v1/auth/login",
                json={
                    "identifier": "a@school.edu",
                    "password": "WrongPassword!",
                    "school_code": "SCH-1",
                    "turnstile_token": "tok-x-5",
                },
            )
            assert r_locked.status_code == 429
            assert int(r_locked.headers["Retry-After"]) >= 1
            assert r_locked.json()["error"] == "RATE_LIMITED"

            # Account B from the SAME IP X is completely unaffected
            r_b = client_ip_x.post(
                "/api/v1/auth/login",
                json={"identifier": "b@school.edu", "password": "CorrectPass#2026", "school_code": "SCH-1"},
            )
            assert r_b.status_code == 200

            # Account A from IP Y is NOT 429-locked; account-wide >= 3 requires CAPTCHA, then succeeds with token
            r_y_no_cap = client_ip_y.post(
                "/api/v1/auth/login",
                json={"identifier": "a@school.edu", "password": "CorrectPass#2026", "school_code": "SCH-1"},
            )
            assert r_y_no_cap.status_code == 403
            assert r_y_no_cap.json() == {"error": "CAPTCHA_REQUIRED"}

            r_y_ok = client_ip_y.post(
                "/api/v1/auth/login",
                json={
                    "identifier": "a@school.edu",
                    "password": "CorrectPass#2026",
                    "school_code": "SCH-1",
                    "turnstile_token": "tok-y-ok",
                },
            )
            assert r_y_ok.status_code == 200

            # --- Part 3: Successful login resets the account+IP counter (test on Account B + IP X) ---
            for attempt in range(4):
                p = {"identifier": "b@school.edu", "password": "WrongPassword!", "school_code": "SCH-1"}
                if attempt >= 3:
                    p["turnstile_token"] = f"tok-b-{attempt}"
                assert client_ip_x.post("/api/v1/auth/login", json=p).status_code == 401

            r_sync = fakeredis.FakeRedis(server=server, decode_responses=True)
            acct_ip_key_b = StudentRateLimitService.derive_policy_key(
                "LOGIN_FAIL_ACCOUNT_IP", tenant="sch-1", account="b@school.edu", ip="198.51.100.1"
            )
            assert r_sync.zcard(acct_ip_key_b) == 4

            assert (
                client_ip_x.post(
                    "/api/v1/auth/login",
                    json={
                        "identifier": "b@school.edu",
                        "password": "CorrectPass#2026",
                        "school_code": "SCH-1",
                        "turnstile_token": "tok-b-ok",
                    },
                ).status_code
                == 200
            )
            assert r_sync.zcard(acct_ip_key_b) == 0
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        app.dependency_overrides.pop(get_login_db_session, None)
        app.dependency_overrides.pop(get_platform_db_session, None)
        app.dependency_overrides.pop(get_platform_login_db_session, None)


def test_4_unknown_user_vs_wrong_password_identical_body_status_and_similar_timing():
    _clear_mem_stores()
    server = fakeredis.FakeServer()
    pw_hash = CredentialService.hash_password("RealUserPass#2026")
    tenant = _make_tenant()
    users = {
        "real@school.edu": SimpleNamespace(
            id="usr-real",
            school_id="sch-1",
            user_type="student",
            name="Real User",
            email="real@school.edu",
            normalized_email="real@school.edu",
            password_hash=pw_hash,
            is_active=True,
            account_status="ACTIVE",
            must_change_password=False,
        )
    }
    session = _make_db_session(users, tenant=tenant)

    async def fake_db():
        yield session

    app.dependency_overrides[get_db_session] = fake_db
    from app.db.session import get_login_db_session, get_platform_db_session, get_platform_login_db_session
    app.dependency_overrides[get_login_db_session] = fake_db
    app.dependency_overrides[get_platform_db_session] = fake_db
    app.dependency_overrides[get_platform_login_db_session] = fake_db
    try:
        with (
            patch.object(rl_mod, "get_redis_client", side_effect=_fake_redis_factory(server)),
            patch(
                "app.core.turnstile.verify_turnstile_token",
                new=AsyncMock(side_effect=lambda tok, **kw: bool(tok)),
            ),
        ):
            unknown_times = []
            wrong_pw_times = []

            # Warm dummy hash once so initial lazy hash generation doesn't skew first timing
            lt_mod._get_dummy_hash()

            for i in range(4):
                c_unk = TestClient(app, client=(f"198.51.101.{i + 1}", 50000))
                t0 = time.perf_counter()
                r_unk = c_unk.post(
                    "/api/v1/auth/login",
                    json={"identifier": f"ghost{i}@school.edu", "password": "SomePassword#1", "school_code": "SCH-1"},
                )
                unknown_times.append(time.perf_counter() - t0)

                c_bad = TestClient(app, client=(f"198.51.102.{i + 1}", 50000))
                t1 = time.perf_counter()
                r_bad = c_bad.post(
                    "/api/v1/auth/login",
                    json={
                        "identifier": "real@school.edu",
                        "password": "WrongPassword#1",
                        "school_code": "SCH-1",
                        "turnstile_token": f"tok-t-{i}",
                    },
                )
                wrong_pw_times.append(time.perf_counter() - t1)

                assert r_unk.status_code == r_bad.status_code == 401
                assert r_unk.json() == r_bad.json() == {"detail": "Invalid credentials"}

            avg_unk = sum(unknown_times) / len(unknown_times)
            avg_bad = sum(wrong_pw_times) / len(wrong_pw_times)
            ratio = max(avg_unk, avg_bad) / max(1e-6, min(avg_unk, avg_bad))
            assert ratio < 3.0, f"Timing diverged too far: unknown={avg_unk:.4f}s vs wrong_pw={avg_bad:.4f}s"
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        app.dependency_overrides.pop(get_login_db_session, None)
        app.dependency_overrides.pop(get_platform_db_session, None)
        app.dependency_overrides.pop(get_platform_login_db_session, None)


def test_5_spoofed_xff_from_untrusted_peer_cannot_bypass_limits():
    _clear_mem_stores()
    server = fakeredis.FakeServer()
    session = _make_db_session({}, tenant=None)

    async def fake_db():
        yield session

    app.dependency_overrides[get_db_session] = fake_db
    from app.db.session import get_login_db_session, get_platform_db_session, get_platform_login_db_session
    app.dependency_overrides[get_login_db_session] = fake_db
    app.dependency_overrides[get_platform_db_session] = fake_db
    app.dependency_overrides[get_platform_login_db_session] = fake_db
    try:
        with (
            patch.object(rl_mod, "get_redis_client", side_effect=_fake_redis_factory(server)),
            patch(
                "app.core.turnstile.verify_turnstile_token",
                new=AsyncMock(side_effect=lambda tok, **kw: bool(tok)),
            ),
        ):
            client = TestClient(app, client=("198.51.100.99", 50000))
            for i in range(5):
                payload = {
                    "identifier": "target@school.edu",
                    "password": "bad",
                    "school_code": "SCH-1",
                }
                if i >= 3:
                    payload["turnstile_token"] = f"tok-spoof-{i}"
                r = client.post(
                    "/api/v1/auth/login",
                    headers={
                        "X-Forwarded-For": f"10.0.0.{i + 1}",
                        "CF-Connecting-IP": f"10.0.1.{i + 1}",
                    },
                    json=payload,
                )
                assert r.status_code == 401

            r_429 = client.post(
                "/api/v1/auth/login",
                headers={
                    "X-Forwarded-For": "10.0.0.250",
                    "CF-Connecting-IP": "10.0.1.250",
                },
                json={
                    "identifier": "target@school.edu",
                    "password": "bad",
                    "school_code": "SCH-1",
                    "turnstile_token": "tok-spoof-5",
                },
            )
            assert r_429.status_code == 429
            assert "Retry-After" in r_429.headers
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        app.dependency_overrides.pop(get_login_db_session, None)
        app.dependency_overrides.pop(get_platform_db_session, None)
        app.dependency_overrides.pop(get_platform_login_db_session, None)


@pytest.mark.asyncio
async def test_6_two_hundred_concurrent_requests_atomic_lua_never_exceeds_limit():
    _clear_mem_stores()
    server = fakeredis.FakeServer()

    with patch.object(rl_mod, "get_redis_client", side_effect=_fake_redis_factory(server)):
        results = await asyncio.gather(
            *[
                StudentRateLimitService.check_and_increment_policy(
                    "SCHOOL_LOOKUP_NOT_FOUND", ip="203.0.113.200"
                )
                for _ in range(200)
            ]
        )

    allowed_count = sum(1 for allowed, _, _ in results if allowed)
    denied_count = sum(1 for allowed, _, _ in results if not allowed)
    assert allowed_count == 15
    assert denied_count == 185

    r_sync = fakeredis.FakeRedis(server=server, decode_responses=True)
    key = StudentRateLimitService.derive_policy_key("SCHOOL_LOOKUP_NOT_FOUND", ip="203.0.113.200")
    assert r_sync.zcard(key) == 15


_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_7_two_worker_processes_share_counters_over_tcp_redis():
    server = fakeredis.TcpFakeServer(("127.0.0.1", 0))
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    worker_script = """
import os, sys
from unittest.mock import AsyncMock, MagicMock, patch
sys.path.insert(0, __BACKEND_DIR__)
from fastapi.testclient import TestClient
from app.main import app
from app.db.session import get_db_session

mock_res = MagicMock()
mock_res.scalar_one_or_none.return_value = None
mock_res.scalars.return_value.first.return_value = None
mock_sess = AsyncMock()
mock_sess.execute = AsyncMock(return_value=mock_res)
mock_sess.scalar = AsyncMock(return_value=None)

async def fake_db():
    yield mock_sess

app.dependency_overrides[get_db_session] = fake_db
from app.db.session import get_login_db_session, get_platform_db_session, get_platform_login_db_session
app.dependency_overrides[get_login_db_session] = fake_db
app.dependency_overrides[get_platform_db_session] = fake_db
count = int(sys.argv[1])
with_tok = sys.argv[2] == "1"
with TestClient(app, client=("198.51.100.77", 50000)) as client:
    with patch(
        "app.core.turnstile.verify_turnstile_token",
        new=AsyncMock(side_effect=lambda tok, **kw: bool(tok)),
    ):
        codes = []
        for i in range(count):
            payload = {"identifier": "shared@school.edu", "password": "bad", "school_code": "SCH-1"}
            if with_tok:
                payload["turnstile_token"] = f"proc-tok-{i}"
            resp = client.post("/api/v1/auth/login", json=payload)
            codes.append(resp.status_code)
print("CODES=" + ",".join(str(c) for c in codes))
"""

    env = os.environ.copy()
    env["TESTING"] = "1"
    env["REDIS_URL"] = f"redis://127.0.0.1:{port}/0"
    env["RATE_LIMIT_HMAC_SECRET"] = "shared-worker-hmac-secret-key-2026"

    worker_script = worker_script.replace(
        "__BACKEND_DIR__", repr(str(_REPO_ROOT / "backend"))
    )

    try:
        # Worker process 1 records 3 failures
        p1 = subprocess.run(
            [sys.executable, "-c", worker_script, "3", "0"],
            cwd=str(_REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
        )
        assert p1.returncode == 0, f"Worker 1 failed: {p1.stderr}"
        assert "CODES=401,401,401" in p1.stdout

        # Worker process 2 (separate OS process) shares the exact Redis counters:
        # 2 more failures hit 5 -> 3rd attempt in worker 2 immediately returns 429!
        p2 = subprocess.run(
            [sys.executable, "-c", worker_script, "3", "1"],
            cwd=str(_REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
        )
        assert p2.returncode == 0, f"Worker 2 failed: {p2.stderr}"
        assert "CODES=401,401,429" in p2.stdout
    finally:
        server.shutdown()
        server.server_close()


def test_8_redis_down_in_production_fails_closed_for_login_and_open_for_lookup(monkeypatch, caplog):
    _clear_mem_stores()
    monkeypatch.setattr(app_config, "IS_PRODUCTION", True)
    monkeypatch.setattr(app_config, "ENVIRONMENT", "production")

    broken_redis = MagicMock()
    broken_redis.eval = AsyncMock(side_effect=aioredis.ConnectionError("redis down"))
    broken_redis.get = AsyncMock(side_effect=aioredis.ConnectionError("redis down"))

    tenant = _make_tenant()
    session = _make_db_session({}, tenant=tenant)

    async def fake_db():
        yield session

    app.dependency_overrides[get_db_session] = fake_db
    from app.db.session import get_login_db_session, get_platform_db_session, get_platform_login_db_session
    app.dependency_overrides[get_login_db_session] = fake_db
    app.dependency_overrides[get_platform_db_session] = fake_db
    app.dependency_overrides[get_platform_login_db_session] = fake_db
    try:
        with (
            caplog.at_level(logging.WARNING),
            patch.object(rl_mod, "get_redis_client", return_value=broken_redis),
            patch("app.api.v1.public.get_public_school_branding", new=AsyncMock(return_value={"name": "Demo School", "school_code": "SCH-1"})),
            patch("app.api.v1.public.get_cached", new=AsyncMock(return_value=None)),
            patch("app.api.v1.public.set_cached", new=AsyncMock()),
        ):
            client = TestClient(app, client=("198.51.100.88", 50000))

            r_login = client.post(
                "/api/v1/auth/login",
                json={"identifier": "u@x.edu", "password": "pw", "school_code": "SCH-1"},
            )
            assert r_login.status_code == 503
            assert any(rec.levelno == logging.CRITICAL for rec in caplog.records)

            caplog.clear()
            r_lookup = client.get("/api/v1/public/schools/SCH-1")
            assert r_lookup.status_code == 200
            assert r_lookup.json()["school_code"] == "SCH-1"
            assert any(rec.levelno == logging.WARNING for rec in caplog.records)
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        app.dependency_overrides.pop(get_login_db_session, None)
        app.dependency_overrides.pop(get_platform_db_session, None)
        app.dependency_overrides.pop(get_platform_login_db_session, None)


def test_9_otp_invalidated_after_five_wrong_verifications_and_resend_cooldown_with_fakeredis():
    _clear_mem_stores()
    server = fakeredis.FakeServer()

    with (
        patch.object(rl_mod, "get_redis_client", side_effect=_fake_redis_factory(server)),
        patch.object(gs_mod, "get_redis_client", side_effect=_fake_redis_factory(server)),
        patch("app.services.guardian_service.secrets.randbelow", return_value=456789),  # 556789
    ):
        client = TestClient(app, client=("198.51.100.90", 50000))
        r1 = client.post(
            "/api/v1/students/auth/otp/challenge",
            json={"phone": "+15551112233", "tenant_code": "sch-demo"},
        )
        assert r1.status_code == 200
        cid = r1.json()["data"]["challenge_id"]

        # Immediate resend hits 30s cooldown -> 429 with Retry-After <= 30
        r_cd = client.post(
            "/api/v1/students/auth/otp/challenge",
            json={"phone": "+15551112233", "tenant_code": "sch-demo"},
        )
        assert r_cd.status_code == 429
        assert 1 <= int(r_cd.headers["Retry-After"]) <= 30

        r_sync = fakeredis.FakeRedis(server=server, decode_responses=True)
        otp_key = GuardianService.derive_otp_cache_key(cid, tenant_id="sch-demo")
        assert 0 < r_sync.ttl(otp_key) <= 300

        # 5 wrong verify attempts delete the OTP permanently from Redis
        for _ in range(5):
            r_bad = client.post(
                "/api/v1/students/auth/otp/verify",
                json={"challenge_id": cid, "code": "000000", "tenant_code": "sch-demo"},
            )
            assert r_bad.status_code == 401

        assert r_sync.get(otp_key) is None


@pytest.mark.asyncio
async def test_10_backoff_escalates_1_5_15_30_minutes_and_caps_in_fakeredis():
    _clear_mem_stores()
    server = fakeredis.FakeServer()
    req = SimpleNamespace(client=SimpleNamespace(host="198.51.100.95"), headers={})

    with patch.object(rl_mod, "get_redis_client", side_effect=_fake_redis_factory(server)):
        throttle = LoginThrottle(req, identifier="backoff@school.edu", tenant_code="SCH-1")

        # First 4 failures do not arm lockout
        for _ in range(4):
            await throttle.record_failure()
        assert await throttle._get_active_lock_retry_after() == 0

        # Failures 5, 6, 7, 8, 9 -> 60s, 300s, 900s, 1800s, and capped at 1800s
        expected_tiers = [60, 300, 900, 1800, 1800]
        for expected_sec in expected_tiers:
            await throttle.record_failure()
            ra = await throttle._get_active_lock_retry_after()
            assert expected_sec - 5 <= ra <= expected_sec


def test_11_verify_password_argument_order_regression():
    _clear_mem_stores()
    server = fakeredis.FakeServer()
    pw_hash = CredentialService.hash_password("RegTestPass#2026")

    assert CredentialService.verify_password(pw_hash, "RegTestPass#2026") is True
    assert CredentialService.verify_password(pw_hash, "WrongPass#2026") is False
    # Swapped arguments (plaintext first, hash second) must NOT succeed
    assert CredentialService.verify_password("RegTestPass#2026", pw_hash) is False

    # End-to-end /students/auth/login regression check with real Argon2id + FakeRedis
    user = SimpleNamespace(
        id="usr-reg",
        school_id="sch-main",
        user_type="student",
        name="Regression Student",
        email="reg@school.edu",
        phone="9999999999",
        password_hash=pw_hash,
        is_active=True,
        account_status="ACTIVE",
    )
    session = _make_db_session(
        {"reg@school.edu": user}, tenant=_make_tenant(code="sch-main", school_id="sch-main")
    )

    async def fake_db():
        yield session

    app.dependency_overrides[get_db_session] = fake_db
    from app.db.session import get_login_db_session, get_platform_db_session, get_platform_login_db_session
    app.dependency_overrides[get_login_db_session] = fake_db
    app.dependency_overrides[get_platform_db_session] = fake_db
    app.dependency_overrides[get_platform_login_db_session] = fake_db
    try:
        with patch.object(rl_mod, "get_redis_client", side_effect=_fake_redis_factory(server)):
            client = TestClient(app, client=("198.51.100.98", 50000))
            ok = client.post(
                "/api/v1/students/auth/login",
                json={
                    "identifier": "reg@school.edu",
                    "identifier_type": "EMAIL",
                    "method": "PASSWORD",
                    "password": "RegTestPass#2026",
                    "tenant_code": "sch-main",
                },
            )
            assert ok.status_code == 200
            bad = client.post(
                "/api/v1/students/auth/login",
                json={
                    "identifier": "reg@school.edu",
                    "identifier_type": "EMAIL",
                    "method": "PASSWORD",
                    "password": "WrongPassword!",
                    "tenant_code": "sch-main",
                },
            )
            assert bad.status_code == 401
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        app.dependency_overrides.pop(get_login_db_session, None)
        app.dependency_overrides.pop(get_platform_db_session, None)
        app.dependency_overrides.pop(get_platform_login_db_session, None)
