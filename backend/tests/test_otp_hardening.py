from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
import pytest
import redis.asyncio as aioredis

from app.core import config as app_config
from app.main import app
from app.services import guardian_service as gs_mod
from app.services import student_rate_limit as rl_mod


def _reset_otp_state():
    rl_mod._mem_windows.clear()
    gs_mod._mem_otps.clear()
    gs_mod._mem_otp_attempts.clear()
    gs_mod._mem_otp_cooldowns.clear()


def _broken_redis():
    m = MagicMock()
    m.eval = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    m.get = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    m.setex = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    m.incr = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    m.expire = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    m.ttl = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    m.delete = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    return m


def test_verify_invalidates_otp_after_five_wrong_attempts_and_uses_constant_time_compare():
    _reset_otp_state()
    client = TestClient(app, client=("198.51.100.10", 50000))

    with (
        patch("app.services.student_rate_limit.get_redis_client", return_value=_broken_redis()),
        patch("app.services.guardian_service.get_redis_client", return_value=_broken_redis()),
        patch("app.services.guardian_service.secrets.randbelow", return_value=234567),  # OTP = 334567
    ):
        ch_resp = client.post(
            "/api/v1/students/auth/otp/challenge",
            json={"phone": "+15550001111", "tenant_code": "sch-alpha"},
        )
        assert ch_resp.status_code == 200
        challenge_id = ch_resp.json()["data"]["challenge_id"]

        with patch(
            "app.services.guardian_service.hmac.compare_digest",
            wraps=gs_mod.hmac.compare_digest,
        ) as compare_spy:
            for _ in range(5):
                bad = client.post(
                    "/api/v1/students/auth/otp/verify",
                    json={"challenge_id": challenge_id, "code": "000000", "tenant_code": "sch-alpha"},
                )
                assert bad.status_code == 401
                assert bad.json()["detail"] == "Invalid or expired verification code."
            assert compare_spy.call_count == 5

        # Attempt 6 is blocked by OTP_VERIFY_ATTEMPTS; even if window resets, OTP itself was deleted
        blocked = client.post(
            "/api/v1/students/auth/otp/verify",
            json={"challenge_id": challenge_id, "code": "334567", "tenant_code": "sch-alpha"},
        )
        assert blocked.status_code == 429
        assert "Retry-After" in blocked.headers

        rl_mod._mem_windows.clear()
        after_clear = client.post(
            "/api/v1/students/auth/otp/verify",
            json={"challenge_id": challenge_id, "code": "334567", "tenant_code": "sch-alpha"},
        )
        assert after_clear.status_code == 401


def test_verify_single_use_and_five_minute_expiry():
    _reset_otp_state()
    assert gs_mod.OTP_TTL_SECONDS == 300
    client = TestClient(app, client=("198.51.100.11", 50000))

    with (
        patch("app.services.student_rate_limit.get_redis_client", return_value=_broken_redis()),
        patch("app.services.guardian_service.get_redis_client", return_value=_broken_redis()),
        patch("app.services.guardian_service.secrets.randbelow", return_value=111111),  # OTP = 211111
    ):
        ch_resp = client.post(
            "/api/v1/students/auth/otp/challenge",
            json={"phone": "+15550002222", "tenant_code": "sch-alpha"},
        )
        assert ch_resp.status_code == 200
        challenge_id = ch_resp.json()["data"]["challenge_id"]

        ok = client.post(
            "/api/v1/students/auth/otp/verify",
            json={"challenge_id": challenge_id, "code": "211111", "tenant_code": "sch-alpha"},
        )
        assert ok.status_code == 200
        assert ok.json()["data"]["verified"] is True

        # Replay of the exact same OTP must fail because it is single-use
        replay = client.post(
            "/api/v1/students/auth/otp/verify",
            json={"challenge_id": challenge_id, "code": "211111", "tenant_code": "sch-alpha"},
        )
        assert replay.status_code == 401

        # Expiry test: issue new challenge for another phone, force expiry past 5 minutes
        ch2 = client.post(
            "/api/v1/students/auth/otp/challenge",
            json={"phone": "+15550003333", "tenant_code": "sch-alpha"},
        )
        assert ch2.status_code == 200
        cid2 = ch2.json()["data"]["challenge_id"]
        otp_key = gs_mod.GuardianService.derive_otp_cache_key(cid2, tenant_id="sch-alpha")
        _, payload_val = gs_mod._mem_otps[otp_key]
        gs_mod._mem_otps[otp_key] = (0.0, payload_val)

        expired = client.post(
            "/api/v1/students/auth/otp/verify",
            json={"challenge_id": cid2, "code": "211111", "tenant_code": "sch-alpha"},
        )
        assert expired.status_code == 401


def test_verify_applies_login_fail_ip_and_generic_unknown_error():
    _reset_otp_state()
    client = TestClient(app, client=("198.51.100.12", 50000))

    # Unknown challenge and wrong code must produce identical generic 401 detail
    with (
        patch("app.services.student_rate_limit.get_redis_client", return_value=_broken_redis()),
        patch("app.services.guardian_service.get_redis_client", return_value=_broken_redis()),
    ):
        r_unknown = client.post(
            "/api/v1/students/auth/otp/verify",
            json={"challenge_id": "otp-does-not-exist", "code": "123456", "tenant_code": "sch-alpha"},
        )
        assert r_unknown.status_code == 401
        assert r_unknown.json()["detail"] == "Invalid or expired verification code."

        # Exhaust LOGIN_FAIL_IP (60 / 900s) across different challenge IDs from the same IP
        ip_limit = app_config.RATE_LIMIT_POLICIES["LOGIN_FAIL_IP"].max_requests
        for idx in range(ip_limit - 1):
            r = client.post(
                "/api/v1/students/auth/otp/verify",
                json={"challenge_id": f"otp-missing-{idx}", "code": "123456", "tenant_code": "sch-alpha"},
            )
            assert r.status_code == 401

        r_blocked = client.post(
            "/api/v1/students/auth/otp/verify",
            json={"challenge_id": "otp-missing-final", "code": "123456", "tenant_code": "sch-alpha"},
        )
        assert r_blocked.status_code == 429
        assert "Retry-After" in r_blocked.headers
        assert r_blocked.json()["error"] == "RATE_LIMITED"


def test_challenge_phone_cooldown_phone_quota_across_ips_and_generic_response():
    _reset_otp_state()

    with (
        patch("app.services.student_rate_limit.get_redis_client", return_value=_broken_redis()),
        patch("app.services.guardian_service.get_redis_client", return_value=_broken_redis()),
    ):
        c1 = TestClient(app, client=("198.51.100.21", 50000))
        r1 = c1.post(
            "/api/v1/students/auth/otp/challenge",
            json={"phone": "+15559990001", "tenant_code": "sch-alpha"},
        )
        assert r1.status_code == 200
        generic_msg = r1.json()["message"]

        # Unregistered / arbitrary phone produces exact same generic message
        r_other = c1.post(
            "/api/v1/students/auth/otp/challenge",
            json={"phone": "+15559999999", "tenant_code": "sch-alpha"},
        )
        assert r_other.status_code == 200
        assert r_other.json()["message"] == generic_msg

        # Immediate resend to same phone from a DIFFERENT IP hits 30s cooldown -> 429 + Retry-After
        c2 = TestClient(app, client=("198.51.100.22", 50000))
        r_cool = c2.post(
            "/api/v1/students/auth/otp/challenge",
            json={"phone": "+15559990001", "tenant_code": "sch-alpha"},
        )
        assert r_cool.status_code == 429
        assert int(r_cool.headers["Retry-After"]) >= 1
        assert int(r_cool.headers["Retry-After"]) <= 30

        # Clear only cooldown (simulating 30s elapsed) across rotating IPs until OTP_CHALLENGE_PHONE (3/hr) trips
        gs_mod._mem_otp_cooldowns.clear()
        r2 = c2.post(
            "/api/v1/students/auth/otp/challenge",
            json={"phone": "+15559990001", "tenant_code": "sch-alpha"},
        )
        assert r2.status_code == 200

        gs_mod._mem_otp_cooldowns.clear()
        c3 = TestClient(app, client=("198.51.100.23", 50000))
        r3 = c3.post(
            "/api/v1/students/auth/otp/challenge",
            json={"phone": "+15559990001", "tenant_code": "sch-alpha"},
        )
        assert r3.status_code == 200

        gs_mod._mem_otp_cooldowns.clear()
        c4 = TestClient(app, client=("198.51.100.24", 50000))
        r4 = c4.post(
            "/api/v1/students/auth/otp/challenge",
            json={"phone": "+15559990001", "tenant_code": "sch-alpha"},
        )
        assert r4.status_code == 429
        assert "Retry-After" in r4.headers


def test_challenge_turnstile_required_at_half_ip_budget_and_enforces_ip_cap():
    _reset_otp_state()
    client = TestClient(app, client=("198.51.100.50", 50000))
    ip_policy = app_config.RATE_LIMIT_POLICIES["OTP_CHALLENGE_IP"]
    half_budget = ip_policy.max_requests // 2  # 10 of 20

    with (
        patch("app.services.student_rate_limit.get_redis_client", return_value=_broken_redis()),
        patch("app.services.guardian_service.get_redis_client", return_value=_broken_redis()),
    ):
        # First 10 requests from the same IP succeed without Turnstile
        for i in range(half_budget):
            resp = client.post(
                "/api/v1/students/auth/otp/challenge",
                json={"phone": f"+155588800{i:02d}", "tenant_code": "sch-alpha"},
            )
            assert resp.status_code == 200

        # Request 11 without turnstile_token -> 403 CAPTCHA_REQUIRED
        no_tok = client.post(
            "/api/v1/students/auth/otp/challenge",
            json={"phone": "+15558880099", "tenant_code": "sch-alpha"},
        )
        assert no_tok.status_code == 403
        assert no_tok.json()["error"] == "CAPTCHA_REQUIRED"

        # Request 11 with invalid Turnstile response -> 403 CAPTCHA_REQUIRED
        with patch("app.core.turnstile.verify_turnstile_token", new=AsyncMock(return_value=False)):
            bad_tok = client.post(
                "/api/v1/students/auth/otp/challenge",
                json={"phone": "+15558880099", "tenant_code": "sch-alpha", "turnstile_token": "bad"},
            )
            assert bad_tok.status_code == 403

        # Requests 11..20 with valid Turnstile pass
        with patch("app.core.turnstile.verify_turnstile_token", new=AsyncMock(return_value=True)) as ts_mock:
            for i in range(half_budget, ip_policy.max_requests):
                ok_tok = client.post(
                    "/api/v1/students/auth/otp/challenge",
                    json={"phone": f"+155588810{i:02d}", "tenant_code": "sch-alpha", "turnstile_token": "good-tok"},
                )
                assert ok_tok.status_code == 200
            assert ts_mock.call_count == ip_policy.max_requests - half_budget

            # Request 21 hits OTP_CHALLENGE_IP ceiling -> 429
            over_ip = client.post(
                "/api/v1/students/auth/otp/challenge",
                json={"phone": "+15558889999", "tenant_code": "sch-alpha", "turnstile_token": "good-tok"},
            )
            assert over_ip.status_code == 429
            assert "Retry-After" in over_ip.headers
