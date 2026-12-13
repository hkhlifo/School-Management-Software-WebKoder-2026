import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

from fastapi.testclient import TestClient
import redis.asyncio as aioredis

from app.core import config as app_config
from app.db.session import get_db_session
from app.main import app
from app.services import student_rate_limit as rl_mod
from app.services.school_branding import PUBLIC_BRANDING_FIELDS


def _broken_redis():
    m = MagicMock()
    m.eval = AsyncMock(side_effect=aioredis.ConnectionError("dev no redis"))
    return m


def _make_tenant(status: str = "ACTIVE"):
    return SimpleNamespace(
        id=uuid.uuid4(),
        school_id="SCH-XYZ",
        plan_id=uuid.uuid4(),
        name="Alpha Public School",
        school_code="ALPHA-01",
        slug="alpha-public",
        logo_url="https://cdn.example.com/logo.png",
        primary_color_hex="#1d4ed8",
        city="Bengaluru",
        state="Karnataka",
        affiliation_board="CBSE",
        affiliation_number="AFF-999",
        udise_code="292001001",
        address_line="123 MG Road",
        pincode="560001",
        contact_phone="+919999999999",
        contact_email="principal@alpha.edu",
        school_pan="ABCDE1234F",
        school_gstin="29ABCDE1234F1Z5",
        status=status,
    )


def test_public_lookup_returns_only_branding_fields_and_cache_control():
    rl_mod._mem_windows.clear()
    tenant = _make_tenant(status="ACTIVE")

    session = AsyncMock()
    session.scalar = AsyncMock(return_value=tenant)

    async def fake_db():
        yield session

    app.dependency_overrides[get_db_session] = fake_db
    from app.db.session import get_login_db_session
    app.dependency_overrides[get_login_db_session] = fake_db
    try:
        with (
            patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()),
            patch("app.api.v1.public.get_cached", new=AsyncMock(return_value=None)),
            patch("app.api.v1.public.set_cached", new=AsyncMock()) as set_cache_mock,
        ):
            client = TestClient(app, client=("198.51.100.77", 50000))
            r_miss = client.get("/api/v1/public/schools/ALPHA-01")
            assert r_miss.status_code == 200
            assert r_miss.headers.get("Cache-Control") == "public, max-age=300"

            body = r_miss.json()
            assert set(body.keys()) <= set(PUBLIC_BRANDING_FIELDS)
            assert body == {
                "name": "Alpha Public School",
                "school_code": "ALPHA-01",
                "logo_url": "https://cdn.example.com/logo.png",
                "primary_color_hex": "#1d4ed8",
            }
            for forbidden in (
                "id",
                "tenant_id",
                "school_id",
                "plan_id",
                "contact_phone",
                "contact_email",
                "address_line",
                "city",
                "state",
                "pincode",
                "status",
                "affiliation_board",
                "affiliation_number",
                "udise_code",
                "school_pan",
                "school_gstin",
                "slug",
            ):
                assert forbidden not in body

            set_cache_mock.assert_awaited_once()
            _, cached_payload = set_cache_mock.call_args.args[:2]
            assert set(cached_payload.keys()) <= set(PUBLIC_BRANDING_FIELDS)
            assert set_cache_mock.call_args.kwargs.get("ttl_seconds") == 300

        # Cache hit must ALSO filter stale keys and return Cache-Control: public, max-age=300
        stale_cached = {
            "name": "Alpha Public School",
            "school_code": "ALPHA-01",
            "logo_url": "https://cdn.example.com/logo.png",
            "primary_color_hex": "#1d4ed8",
            "city": "Leak City",
            "tenant_id": "secret-uuid",
            "contact_email": "leak@example.com",
            "status": "ACTIVE",
        }
        with (
            patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()),
            patch("app.api.v1.public.get_cached", new=AsyncMock(return_value=stale_cached)),
        ):
            r_hit = client.get("/api/v1/public/schools/ALPHA-01")
            assert r_hit.status_code == 200
            assert r_hit.headers.get("Cache-Control") == "public, max-age=300"
            assert r_hit.json() == {
                "name": "Alpha Public School",
                "school_code": "ALPHA-01",
                "logo_url": "https://cdn.example.com/logo.png",
                "primary_color_hex": "#1d4ed8",
            }
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        app.dependency_overrides.pop(get_login_db_session, None)


def test_public_lookup_not_found_and_inactive_identical_shape_and_timing():
    rl_mod._mem_windows.clear()
    inactive_suspended = _make_tenant(status="SUSPENDED")
    inactive_archived = _make_tenant(status="ARCHIVED")
    inactive_onboarding = _make_tenant(status="ONBOARDING")

    lookup_map = {
        "SUSP-01": inactive_suspended,
        "ARCH-01": inactive_archived,
        "ONBD-01": inactive_onboarding,
    }

    async def fake_scalar(stmt):
        # Match by parameter values embedded or call sequence
        return fake_scalar.next_value

    fake_scalar.next_value = None
    session = AsyncMock()
    session.scalar = AsyncMock(side_effect=fake_scalar)

    async def fake_db():
        yield session

    app.dependency_overrides[get_db_session] = fake_db
    from app.db.session import get_login_db_session
    app.dependency_overrides[get_login_db_session] = fake_db
    try:
        with (
            patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()),
            patch("app.api.v1.public.get_cached", new=AsyncMock(return_value=None)),
        ):
            client = TestClient(app, client=("198.51.100.88", 50000))

            fake_scalar.next_value = None
            t0 = time.perf_counter()
            r_missing = client.get("/api/v1/public/schools/MISSING-01")
            elapsed_missing = time.perf_counter() - t0

            results = {}
            for code, tenant_obj in lookup_map.items():
                fake_scalar.next_value = tenant_obj
                t_start = time.perf_counter()
                resp = client.get(f"/api/v1/public/schools/{code}")
                results[code] = (resp, time.perf_counter() - t_start)

            assert r_missing.status_code == 404
            assert r_missing.json() == {"detail": "School not found."}
            assert "public" not in (r_missing.headers.get("Cache-Control") or "").lower()
            assert elapsed_missing >= 0.012

            for code, (resp, elapsed_inactive) in results.items():
                assert resp.status_code == 404
                assert resp.json() == r_missing.json()
                assert "public" not in (resp.headers.get("Cache-Control") or "").lower()
                assert elapsed_inactive >= 0.012
                assert abs(elapsed_inactive - elapsed_missing) < 0.08
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        app.dependency_overrides.pop(get_login_db_session, None)


def test_public_lookup_uses_get_client_ip_and_dual_limits(monkeypatch):
    rl_mod._mem_windows.clear()
    monkeypatch.setitem(
        app_config.RATE_LIMIT_POLICIES,
        "SCHOOL_LOOKUP_OK",
        app_config.RateLimitPolicy("SCHOOL_LOOKUP_OK", 5, 3600, "{ip}", fail_mode="open"),
    )
    monkeypatch.setitem(
        app_config.RATE_LIMIT_POLICIES,
        "SCHOOL_LOOKUP_NOT_FOUND",
        app_config.RateLimitPolicy("SCHOOL_LOOKUP_NOT_FOUND", 2, 3600, "{ip}", fail_mode="open"),
    )

    active_tenant = _make_tenant(status="ACTIVE")
    session = AsyncMock()
    session.scalar = AsyncMock(return_value=active_tenant)

    async def fake_db():
        yield session

    app.dependency_overrides[get_db_session] = fake_db
    from app.db.session import get_login_db_session
    app.dependency_overrides[get_login_db_session] = fake_db
    try:
        with (
            patch.object(rl_mod, "get_redis_client", return_value=_broken_redis()),
            patch("app.api.v1.public.get_cached", new=AsyncMock(return_value=None)),
            patch("app.api.v1.public.set_cached", new=AsyncMock()),
        ):
            # Untrusted peer spoofing X-Forwarded-For shares the same peer bucket
            untrusted_client = TestClient(app, client=("203.0.113.55", 50000))
            for idx in range(5):
                ok_resp = untrusted_client.get(
                    "/api/v1/public/schools/ALPHA-01",
                    headers={"X-Forwarded-For": f"10.0.0.{idx + 10}"},
                )
                assert ok_resp.status_code == 200

            # 6th request exceeds SCHOOL_LOOKUP_OK (5) despite spoofed XFF
            over_ok = untrusted_client.get(
                "/api/v1/public/schools/ALPHA-01",
                headers={"X-Forwarded-For": "10.0.0.250"},
            )
            assert over_ok.status_code == 429
            assert "Retry-After" in over_ok.headers

            # Trusted Cloudflare proxy respects CF-Connecting-IP per distinct end-user
            cf_client = TestClient(app, client=("173.245.48.10", 50000))
            session.scalar = AsyncMock(return_value=None)
            assert cf_client.get(
                "/api/v1/public/schools/NOPE-1",
                headers={"CF-Connecting-IP": "198.51.100.1"},
            ).status_code == 404
            assert cf_client.get(
                "/api/v1/public/schools/NOPE-2",
                headers={"CF-Connecting-IP": "198.51.100.1"},
            ).status_code == 404
            assert cf_client.get(
                "/api/v1/public/schools/NOPE-3",
                headers={"CF-Connecting-IP": "198.51.100.1"},
            ).status_code == 429

            # Another end-user behind the same Cloudflare IP is unaffected
            assert cf_client.get(
                "/api/v1/public/schools/NOPE-1",
                headers={"CF-Connecting-IP": "198.51.100.2"},
            ).status_code == 404
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        app.dependency_overrides.pop(get_login_db_session, None)
