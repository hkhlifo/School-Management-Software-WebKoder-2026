import os
import sys
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException

from app.core.tenant_context import build_tenant_jwt_claims
from app.core.dependencies import require_roles
from app.models.user import User

class TestMedium10Fix(unittest.IsolatedAsyncioTestCase):
    def test_build_tenant_jwt_claims_includes_cv_and_jti(self):
        mock_user = MagicMock(spec=User)
        mock_user.credential_version = 3
        mock_user.school_id = "sch-1"

        claims = build_tenant_jwt_claims({"sub": "usr-1", "role": "admin"}, tenant=None, user=mock_user)
        self.assertIn("jti", claims)
        self.assertIsNotNone(claims["jti"])
        self.assertEqual(claims.get("credential_version"), 3)

    async def test_require_roles_rejects_revoked_credential_version(self):
        # User in DB has credential_version = 2 (password was changed/revoked)
        mock_user = MagicMock(spec=User)
        mock_user.id = "usr-custom-admin"
        mock_user.is_active = True
        mock_user.account_status = "ACTIVE"
        mock_user.user_type = "admin"
        mock_user.credential_version = 2

        mock_session = AsyncMock()
        mock_session.info = {}
        mock_session.scalar.return_value = mock_user

        mock_request = MagicMock()
        mock_request.headers = {}
        mock_request.cookies = {}

        with patch("app.core.dependencies.extract_token_and_context") as mock_extract, \
             patch("app.core.dependencies.verify_tenant_active", new_callable=AsyncMock) as mock_verify, \
             patch("app.core.dependencies.apply_pg_tenant_gucs", new_callable=AsyncMock):

            # Incoming token has old credential_version = 1
            mock_extract.return_value = {
                "user_id": "usr-custom-admin",
                "role": "admin",
                "tenant_id": "t-1",
                "school_id": "s-1",
                "credential_version": 1,
            }
            mock_verify.return_value = (None, "s-1")

            checker = require_roles(["admin"])
            gen = checker(mock_request, mock_session)
            with self.assertRaises(HTTPException) as ctx:
                await gen.__anext__()
            self.assertEqual(ctx.exception.status_code, 401)
            self.assertIn("Session has expired or credentials have been revoked", ctx.exception.detail)

    async def test_require_roles_allows_matching_credential_version(self):
        # User in DB has credential_version = 2
        mock_user = MagicMock(spec=User)
        mock_user.id = "usr-custom-admin"
        mock_user.is_active = True
        mock_user.account_status = "ACTIVE"
        mock_user.user_type = "admin"
        mock_user.credential_version = 2

        mock_session = AsyncMock()
        mock_session.info = {}
        mock_session.scalar.return_value = mock_user

        mock_request = MagicMock()
        mock_request.headers = {}
        mock_request.cookies = {}

        with patch("app.core.dependencies.extract_token_and_context") as mock_extract, \
             patch("app.core.dependencies.verify_tenant_active", new_callable=AsyncMock) as mock_verify, \
             patch("app.core.dependencies.apply_pg_tenant_gucs", new_callable=AsyncMock):

            # Incoming token has matching credential_version = 2
            mock_extract.return_value = {
                "user_id": "usr-custom-admin",
                "role": "admin",
                "tenant_id": "t-1",
                "school_id": "s-1",
                "credential_version": 2,
            }
            mock_verify.return_value = (None, "s-1")

            checker = require_roles(["admin"])
            gen = checker(mock_request, mock_session)
            try:
                res = await gen.__anext__()
                self.assertEqual(res["credential_version"], 2)
            finally:
                await gen.aclose()

if __name__ == "__main__":
    unittest.main()
