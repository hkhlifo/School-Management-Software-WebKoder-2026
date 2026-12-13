import os
import sys
import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, MagicMock
import jwt

# Add backend directory to sys.path
backend_dir = r"d:\school_managemtn_antigravity\backend"
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.middleware.tenant import JWT_ALGORITHM, JWT_SECRET_KEY
from app.api.v1.super_admin.auth import _get_super_admin_secret, _issue_super_admin_jwt
from app.core.super_admin_deps import require_super_admin
from fastapi import HTTPException

class TestIssue4Fix(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.super_admin_secret = _get_super_admin_secret()

    def test_super_admin_secret_isolated(self):
        # Must not equal general tenant JWT_SECRET_KEY
        self.assertNotEqual(self.super_admin_secret, JWT_SECRET_KEY)
        self.assertTrue(len(self.super_admin_secret) > 0)

    def test_issue_super_admin_jwt_claims(self):
        user = MagicMock()
        user.id = 999
        user.email = "root@platform.local"
        user.credential_version = 3
        
        token = _issue_super_admin_jwt(user)
        decoded = jwt.decode(token, self.super_admin_secret, algorithms=[JWT_ALGORITHM], audience="super-admin", issuer="school-erp")
        self.assertEqual(decoded["sub"], "999")
        self.assertEqual(decoded["email"], "root@platform.local")
        self.assertEqual(decoded["role"], "super_admin")
        self.assertEqual(decoded["iss"], "school-erp")
        self.assertEqual(decoded["aud"], "super-admin")
        self.assertEqual(decoded["credential_version"], 3)

    async def test_tenant_jwt_rejected_by_super_admin_guard(self):
        # A tenant token signed with general JWT_SECRET_KEY
        tenant_payload = {
            "sub": "1",
            "email": "attacker@tenant.com",
            "role": "super_admin", # forged claim in tenant token
            "school_id": 10,
            "exp": datetime.now(timezone.utc) + timedelta(hours=1)
        }
        forged_tenant_token = jwt.encode(tenant_payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)

        request = MagicMock()
        request.headers = {"Authorization": f"Bearer {forged_tenant_token}"}
        request.cookies = {}
        session = AsyncMock()

        with self.assertRaises(HTTPException) as cm:
            gen = require_super_admin(request=request, session=session)
            await gen.__anext__()
        self.assertEqual(cm.exception.status_code, 401)
        self.assertIn("Invalid authentication token", str(cm.exception.detail))

    async def test_revoked_token_via_credential_version(self):
        user = MagicMock()
        user.id = 999
        user.email = "root@platform.local"
        user.credential_version = 1
        
        token = _issue_super_admin_jwt(user)

        # Now simulate credential_version increment in database (e.g. after logout or revocation)
        user_in_db = MagicMock()
        user_in_db.id = 999
        user_in_db.is_active = True
        user_in_db.is_super_admin = True
        user_in_db.credential_version = 2 # Revoked!

        request = MagicMock()
        request.headers = {"Authorization": f"Bearer {token}"}
        request.cookies = {}
        session = AsyncMock()
        session.scalar.return_value = user_in_db

        with self.assertRaises(HTTPException) as cm:
            gen = require_super_admin(request=request, session=session)
            await gen.__anext__()
        self.assertEqual(cm.exception.status_code, 401)
        self.assertIn("Authentication token has been revoked", str(cm.exception.detail))

    async def test_valid_token_accepted_by_super_admin_guard(self):
        user = MagicMock()
        user.id = 999
        user.email = "root@platform.local"
        user.credential_version = 2
        
        token = _issue_super_admin_jwt(user)

        user_in_db = MagicMock()
        user_in_db.id = 999
        user_in_db.is_active = True
        user_in_db.is_super_admin = True
        user_in_db.credential_version = 2

        request = MagicMock()
        request.headers = {"Authorization": f"Bearer {token}"}
        request.cookies = {}
        session = AsyncMock()
        session.scalar.return_value = user_in_db

        gen = require_super_admin(request=request, session=session)
        try:
            authed_user = await gen.__anext__()
            self.assertEqual(authed_user.id, 999)
        finally:
            await gen.aclose()

if __name__ == "__main__":
    unittest.main()
