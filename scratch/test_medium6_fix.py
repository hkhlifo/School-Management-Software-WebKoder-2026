import os
import sys
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

import unittest
from unittest.mock import AsyncMock
from fastapi import Response
from fastapi.testclient import TestClient

from app.core.config import get_cookie_settings, set_session_cookie
from app.db.session import get_db_session
from app.main import app

class TestMedium6Fix(unittest.TestCase):
    def setUp(self):
        async def dummy_session():
            yield AsyncMock()
        app.dependency_overrides[get_db_session] = dummy_session
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_super_admin_cookie_host_only(self):
        # When domain_override="" is used, cookie must NOT contain Domain=.yourdomain.com
        res = Response()
        set_session_cookie(res, key="super_admin_token", value="dummy-jwt", max_age=3600, domain_override="")
        cookie_header = res.headers.get("set-cookie", "")
        self.assertIn("super_admin_token=dummy-jwt", cookie_header)
        self.assertNotIn("Domain=", cookie_header)

    def test_super_admin_cors_guard_blocks_tenant_subdomain(self):
        # A tenant subdomain origin should be blocked on super-admin routes with 403
        headers = {"Origin": "https://tenant-malicious.yourdomain.com"}
        response = self.client.get("/api/v1/super-admin/auth/me", headers=headers)
        self.assertEqual(response.status_code, 403)
        data = response.json()
        self.assertEqual(data.get("error", {}).get("code"), "CORS_ORIGIN_DENIED")

    def test_super_admin_cors_guard_allows_exact_origin(self):
        # Exact origin from CORS_ORIGINS (e.g., http://localhost:3000) should pass CORS guard
        headers = {"Origin": "http://localhost:3000"}
        # Expect 401 because not authenticated, NOT 403 CORS_ORIGIN_DENIED
        response = self.client.get("/api/v1/super-admin/auth/me", headers=headers)
        self.assertEqual(response.status_code, 401)
        self.assertNotEqual(response.json().get("error", {}).get("code"), "CORS_ORIGIN_DENIED")

    def test_normal_route_allows_origin(self):
        # A normal public/tenant route should work with origin
        headers = {"Origin": "https://tenant-sub.yourdomain.com"}
        response = self.client.get("/health", headers=headers)
        self.assertEqual(response.status_code, 200)

if __name__ == "__main__":
    unittest.main()
