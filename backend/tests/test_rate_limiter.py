import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest
import redis.asyncio as aioredis

from app.core import config as app_config
from app.core import login_throttle as lt_mod
from app.main import app
from app.services import student_rate_limit as rl_mod
from app.services.student_rate_limit import (
    RateLimitExceededError,
    SLIDING_WINDOW_LUA,
    StudentRateLimitService,
)


def _clear_mem_windows():
    rl_mod._mem_windows.clear()
    lt_mod._mem_lockouts.clear()


def test_named_policies_and_env_overrides(monkeypatch):
    expected = {
        "SCHOOL_LOOKUP_OK": (200, 3600),
        "SCHOOL_LOOKUP_NOT_FOUND": (15, 3600),
        "LOGIN_FAIL_ACCOUNT_IP": (5, 900),
        "LOGIN_FAIL_ACCOUNT": (20, 3600),
        "LOGIN_FAIL_IP": (60, 900),
        "OTP_VERIFY_ATTEMPTS": (5, 600),
        "OTP_CHALLENGE_PHONE": (3, 3600),
        "OTP_CHALLENGE_IP": (20, 3600),
        "ADMIN_LOGIN_FAIL": (3, 900),
    }
    for name, (exp_max, exp_win) in expected.items():
        pol = app_config.RATE_LIMIT_POLICIES[name]
        assert pol.max_requests == exp_max
        assert pol.window_seconds == exp_win

    monkeypatch.setenv("RATE_LIMIT_LOGIN_FAIL_ACCOUNT_IP_MAX", "7")
    monkeypatch.setenv("RATE_LIMIT_LOGIN_FAIL_ACCOUNT_IP_WINDOW", "1200")
    overridden = app_config._build_policy("LOGIN_FAIL_ACCOUNT_IP", 5, 900, "{tenant}:{account}:{ip}")
    assert overridden.max_requests == 7
    assert overridden.window_seconds == 1200


def test_hmac_key_hides_pii_and_requires_secret_in_prod(monkeypatch):
    raw_email = "alice.student@school.edu"
    raw_phone = "+919876543210"
    raw_ip = "203.0.113.42"

    k1 = StudentRateLimitService.derive_policy_key(
        "LOGIN_FAIL_ACCOUNT_IP",
        tenant="XYZ-01",
        account=raw_email,
        ip=raw_ip,
    )
    k2 = StudentRateLimitService.derive_policy_key(
        "OTP_CHALLENGE_PHONE",
        tenant="XYZ-01",
        phone=raw_phone,
    )
    assert raw_email not in k1
    assert raw_ip not in k1
    assert raw_phone not in k2
    assert k1.startswith("rl:LOGIN_FAIL_ACCOUNT_IP:")

    monkeypatch.delenv("RATE_LIMIT_HMAC_SECRET", raising=False)
    monkeypatch.setattr(app_config, "IS_PRODUCTION", True)
    monkeypatch.setattr(app_config, "ENVIRONMENT", "production")
    with pytest.raises(RuntimeError, match="RATE_LIMIT_HMAC_SECRET"):
        app_config.get_rate_limit_hmac_secret()


@pytest.mark.asyncio
async def test_atomic_lua_invocation_uses_unique_members():
    seen_members = []

    async def fake_eval(script, numkeys, key, now_str, window_str, max_str, member, mode):
        assert script is SLIDING_WINDOW_LUA
        assert numkeys == 1
        assert mode == "check_and_increment"
        seen_members.append(member)
        return [1, len(seen_members), 0]

    mock_redis = MagicMock()
    mock_redis.eval = AsyncMock(side_effect=fake_eval)

    with patch.object(rl_mod, "get_redis_client", return_value=mock_redis):
        results = await asyncio.gather(
            StudentRateLimitService.check_and_increment_policy("SCHOOL_LOOKUP_OK", ip="203.0.113.1"),
            StudentRateLimitService.check_and_increment_policy("SCHOOL_LOOKUP_OK", ip="203.0.113.1"),
            StudentRateLimitService.check_and_increment_policy("SCHOOL_LOOKUP_OK", ip="203.0.113.1"),
        )

    assert len(seen_members) == 3
    assert len(set(seen_members)) == 3  # Unique member per concurrent request
    assert [r[0] for r in results] == [True, True, True]


@pytest.mark.asyncio
async def test_check_record_reset_and_dev_fallback(caplog):
    _clear_mem_windows()
    broken_redis = MagicMock()
    broken_redis.eval = AsyncMock(side_effect=aioredis.ConnectionError("redis down"))
    broken_redis.delete = AsyncMock(side_effect=aioredis.ConnectionError("redis down"))

    with caplog.at_level(logging.WARNING):
        with patch.object(rl_mod, "get_redis_client", return_value=broken_redis):
            # Read-only check starts at 0
            allowed, count, ra = await StudentRateLimitService.check(
                "ADMIN_LOGIN_FAIL", account="admin@x.edu", ip="198.51.100.1"
            )
            assert (allowed, count, ra) == (True, 0, 0)

            # check() does not increment
            allowed, count, ra = await StudentRateLimitService.check(
                "ADMIN_LOGIN_FAIL", account="admin@x.edu", ip="198.51.100.1"
            )
            assert (allowed, count, ra) == (True, 0, 0)

            # record() increments failures (limit = 3 for ADMIN_LOGIN_FAIL)
            for expected_cnt in (1, 2, 3):
                rec_allowed, rec_cnt, _ = await StudentRateLimitService.record(
                    "ADMIN_LOGIN_FAIL", account="admin@x.edu", ip="198.51.100.1"
                )
                assert rec_allowed is True
                assert rec_cnt == expected_cnt

            # Now read-only check blocks with retry_after > 0
            allowed, count, ra = await StudentRateLimitService.check(
                "ADMIN_LOGIN_FAIL", account="admin@x.edu", ip="198.51.100.1"
            )
            assert allowed is False
            assert count == 3
            assert ra >= 1

            # reset(key) clears counter
            derived_key = StudentRateLimitService.derive_policy_key(
                "ADMIN_LOGIN_FAIL", account="admin@x.edu", ip="198.51.100.1"
            )
            await StudentRateLimitService.reset(derived_key)
            allowed, count, ra = await StudentRateLimitService.check(
                "ADMIN_LOGIN_FAIL", account="admin@x.edu", ip="198.51.100.1"
            )
            assert (allowed, count, ra) == (True, 0, 0)

    assert any("in-memory fallback" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_production_redis_outage_fail_closed_vs_fail_open(monkeypatch, caplog):
    _clear_mem_windows()
    monkeypatch.setenv("RATE_LIMIT_HMAC_SECRET", "synthetic-rate-limiter-test-key")
    monkeypatch.setattr(app_config, "IS_PRODUCTION", True)
    monkeypatch.setattr(app_config, "ENVIRONMENT", "production")

    broken_redis = MagicMock()
    broken_redis.eval = AsyncMock(side_effect=aioredis.ConnectionError("redis unreachable"))

    with caplog.at_level(logging.WARNING):
        with patch.object(rl_mod, "get_redis_client", return_value=broken_redis):
            # Login / OTP policies MUST fail closed with 503 + CRITICAL log
            with pytest.raises(HTTPException) as exc:
                await StudentRateLimitService.check(
                    "LOGIN_FAIL_ACCOUNT_IP",
                    tenant="SCH-1",
                    account="u@x.edu",
                    ip="203.0.113.5",
                )
            assert exc.value.status_code == 503
            assert any(r.levelno == logging.CRITICAL for r in caplog.records)

            # Public school lookup MUST fail open + WARNING log
            caplog.clear()
            allowed, count, ra = await StudentRateLimitService.check_and_increment_policy(
                "SCHOOL_LOOKUP_OK", ip="203.0.113.5"
            )
            assert (allowed, count, ra) == (True, 0, 0)
            assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_429_http_response_shape_and_not_found_counting_only_404s(monkeypatch):
    _clear_mem_windows()
    monkeypatch.setitem(
        app_config.RATE_LIMIT_POLICIES,
        "SCHOOL_LOOKUP_NOT_FOUND",
        app_config.RateLimitPolicy("SCHOOL_LOOKUP_NOT_FOUND", 2, 3600, "{ip}", fail_mode="open"),
    )

    broken_redis = MagicMock()
    broken_redis.eval = AsyncMock(side_effect=aioredis.ConnectionError("local dev no redis"))

    async def fake_branding(session, code):
        if code.upper() == "VALID-01":
            return {"school_code": "VALID-01", "name": "Valid School"}
        return None

    async def fake_db():
        yield AsyncMock()

    from app.db.session import get_db_session

    app.dependency_overrides[get_db_session] = fake_db
    from app.db.session import get_login_db_session, get_public_token_db_session
    app.dependency_overrides[get_login_db_session] = fake_db
    app.dependency_overrides[get_public_token_db_session] = fake_db
    try:
        with (
            patch.object(rl_mod, "get_redis_client", return_value=broken_redis),
            patch("app.api.v1.public.get_public_school_branding", side_effect=fake_branding),
            patch("app.api.v1.public.get_cached", new=AsyncMock(return_value=None)),
            patch("app.api.v1.public.set_cached", new=AsyncMock()),
        ):
            client = TestClient(app)

            # Valid lookups do not increment SCHOOL_LOOKUP_NOT_FOUND
            for _ in range(3):
                r_ok = client.get("/api/v1/public/schools/VALID-01")
                assert r_ok.status_code == 200

            # 2 unknown lookups -> 404 each
            assert client.get("/api/v1/public/schools/NOPE-1").status_code == 404
            assert client.get("/api/v1/public/schools/NOPE-2").status_code == 404

            # 3rd unknown lookup -> 429 with Retry-After + exact JSON structure
            r_429 = client.get("/api/v1/public/schools/NOPE-3")
            assert r_429.status_code == 429
            assert "Retry-After" in r_429.headers
            assert int(r_429.headers["Retry-After"]) >= 1
            body = r_429.json()
            assert body["error"] == "RATE_LIMITED"
            assert isinstance(body["retry_after"], int)
            assert body["retry_after"] >= 1
            assert isinstance(body["message"], str) and len(body["message"]) > 0
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        app.dependency_overrides.pop(get_login_db_session, None)
        app.dependency_overrides.pop(get_public_token_db_session, None)


def test_login_counts_only_failures_and_resets_on_success():
    _clear_mem_windows()
    from app.db.session import get_db_session
    from app.services.credential import CredentialService

    pw_hash = CredentialService.hash_password("CorrectPass#2026")
    mock_user = SimpleNamespace(
        id="usr-1",
        school_id="SCH-1",
        user_type="student",
        name="Alice",
        email="alice@school.edu",
        phone="9999999999",
        password_hash=pw_hash,
        is_active=True,
        account_status="ACTIVE",
    )

    broken_redis = MagicMock()
    broken_redis.eval = AsyncMock(side_effect=aioredis.ConnectionError("local dev no redis"))
    broken_redis.get = AsyncMock(side_effect=aioredis.ConnectionError("local dev no redis"))
    broken_redis.setex = AsyncMock(side_effect=aioredis.ConnectionError("local dev no redis"))
    broken_redis.delete = AsyncMock(side_effect=aioredis.ConnectionError("local dev no redis"))

    tenant = SimpleNamespace(id=None, school_id="SCH-1", school_code="SCH-1", status="ACTIVE")

    async def query_result(stmt):
        result = MagicMock()
        result.scalar_one_or_none.return_value = tenant if "FROM tenants" in str(stmt) else mock_user
        return result

    mock_session = AsyncMock()
    mock_session.execute.side_effect = query_result

    async def fake_db():
        yield mock_session

    app.dependency_overrides[get_db_session] = fake_db
    from app.db.session import get_login_db_session, get_public_token_db_session
    app.dependency_overrides[get_login_db_session] = fake_db
    app.dependency_overrides[get_public_token_db_session] = fake_db
    try:
        with (
            patch.object(rl_mod, "get_redis_client", return_value=broken_redis),
            patch("app.core.login_throttle.require_turnstile", new=AsyncMock()),
        ):
            client = TestClient(app)
            url = "/api/v1/students/auth/login"

            # 4 failed attempts -> 401 each
            for _ in range(4):
                r = client.post(
                    url,
                    json={
                        "identifier": "alice@school.edu",
                        "identifier_type": "EMAIL",
                        "method": "PASSWORD",
                        "password": "WrongPassword",
                        "tenant_code": "SCH-1",
                    },
                )
                assert r.status_code == 401

            # 1 successful login -> 200 AND resets account failure counters
            r_ok = client.post(
                url,
                json={
                    "identifier": "alice@school.edu",
                    "identifier_type": "EMAIL",
                    "method": "PASSWORD",
                    "password": "CorrectPass#2026",
                    "tenant_code": "SCH-1",
                },
            )
            assert r_ok.status_code == 200

            # Now 5 fresh failures are allowed before the 6th hits 429
            for _ in range(5):
                r_fail = client.post(
                    url,
                    json={
                        "identifier": "alice@school.edu",
                        "identifier_type": "EMAIL",
                        "method": "PASSWORD",
                        "password": "WrongPassword",
                        "tenant_code": "SCH-1",
                    },
                )
                assert r_fail.status_code == 401

            r_locked = client.post(
                url,
                json={
                    "identifier": "alice@school.edu",
                    "identifier_type": "EMAIL",
                    "method": "PASSWORD",
                    "password": "WrongPassword",
                    "tenant_code": "SCH-1",
                },
            )
            assert r_locked.status_code == 429
            assert "Retry-After" in r_locked.headers
            assert r_locked.json()["error"] == "RATE_LIMITED"
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        app.dependency_overrides.pop(get_login_db_session, None)
        app.dependency_overrides.pop(get_public_token_db_session, None)
