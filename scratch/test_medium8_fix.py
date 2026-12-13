import os
import sys
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException

from app.core.dependencies import require_admin, require_roles
from app.api.v1.principal.deps import require_principal
from app.models.user import User

class TestMedium8Fix(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.mock_request = MagicMock()
        self.mock_request.headers = {}
        self.mock_request.cookies = {}
        self.mock_session = AsyncMock()
        self.mock_session.info = {}

    async def test_require_roles_rejects_inactive_user(self):
        inactive_user = MagicMock(spec=User)
        inactive_user.is_active = False
        inactive_user.account_status = "ACTIVE"
        inactive_user.user_type = "admin"

        self.mock_session.scalar.return_value = inactive_user

        with patch("app.core.dependencies.extract_token_and_context") as mock_extract, \
             patch("app.core.dependencies.verify_tenant_active", new_callable=AsyncMock) as mock_verify, \
             patch("app.core.dependencies.apply_pg_tenant_gucs", new_callable=AsyncMock):

            mock_extract.return_value = {
                "user_id": "usr-custom-admin",
                "role": "admin",
                "tenant_id": "t-1",
                "school_id": "s-1",
            }
            mock_verify.return_value = (None, "s-1")

            checker = require_roles(["admin"])
            gen = checker(self.mock_request, self.mock_session)
            with self.assertRaises(HTTPException) as ctx:
                await gen.__anext__()
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertIn("inactive or disabled", ctx.exception.detail)

    async def test_require_roles_rejects_suspended_user(self):
        suspended_user = MagicMock(spec=User)
        suspended_user.is_active = True
        suspended_user.account_status = "SUSPENDED"
        suspended_user.user_type = "admin"

        self.mock_session.scalar.return_value = suspended_user

        with patch("app.core.dependencies.extract_token_and_context") as mock_extract, \
             patch("app.core.dependencies.verify_tenant_active", new_callable=AsyncMock) as mock_verify, \
             patch("app.core.dependencies.apply_pg_tenant_gucs", new_callable=AsyncMock):

            mock_extract.return_value = {
                "user_id": "usr-custom-admin",
                "role": "admin",
                "tenant_id": "t-1",
                "school_id": "s-1",
            }
            mock_verify.return_value = (None, "s-1")

            checker = require_roles(["admin"])
            gen = checker(self.mock_request, self.mock_session)
            with self.assertRaises(HTTPException) as ctx:
                await gen.__anext__()
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertIn("inactive or disabled", ctx.exception.detail)

    async def test_require_roles_rejects_revoked_role(self):
        demoted_user = MagicMock(spec=User)
        demoted_user.is_active = True
        demoted_user.account_status = "ACTIVE"
        demoted_user.user_type = "student"  # demoted from admin

        self.mock_session.scalar.return_value = demoted_user

        with patch("app.core.dependencies.extract_token_and_context") as mock_extract, \
             patch("app.core.dependencies.verify_tenant_active", new_callable=AsyncMock) as mock_verify, \
             patch("app.core.dependencies.apply_pg_tenant_gucs", new_callable=AsyncMock):

            mock_extract.return_value = {
                "user_id": "usr-custom-admin",
                "role": "admin",
                "tenant_id": "t-1",
                "school_id": "s-1",
            }
            mock_verify.return_value = (None, "s-1")

            checker = require_roles(["admin"])
            gen = checker(self.mock_request, self.mock_session)
            with self.assertRaises(HTTPException) as ctx:
                await gen.__anext__()
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertIn("revoked", ctx.exception.detail)

    async def test_require_principal_rejects_inactive(self):
        inactive_principal = MagicMock(spec=User)
        inactive_principal.is_active = False
        inactive_principal.account_status = "ACTIVE"
        inactive_principal.user_type = "principal"

        self.mock_session.scalar.return_value = inactive_principal

        with patch("app.api.v1.principal.deps.jwt.decode") as mock_jwt, \
             patch("app.api.v1.principal.deps.verify_tenant_active", new_callable=AsyncMock) as mock_verify:

            self.mock_request.headers = {"Authorization": "Bearer valid-token"}
            mock_jwt.return_value = {
                "user_id": "usr-custom-principal",
                "role": "principal",
                "tenant_id": "t-1",
                "school_id": "s-1",
            }
            mock_verify.return_value = (None, "s-1")

            gen = require_principal(self.mock_request, self.mock_session)
            with self.assertRaises(HTTPException) as ctx:
                await gen.__anext__()
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertIn("inactive or disabled", ctx.exception.detail)

    async def test_require_roles_allows_active_matching_user(self):
        active_user = MagicMock(spec=User)
        active_user.is_active = True
        active_user.account_status = "ACTIVE"
        active_user.user_type = "admin"

        self.mock_session.scalar.return_value = active_user

        with patch("app.core.dependencies.extract_token_and_context") as mock_extract, \
             patch("app.core.dependencies.verify_tenant_active", new_callable=AsyncMock) as mock_verify, \
             patch("app.core.dependencies.apply_pg_tenant_gucs", new_callable=AsyncMock):

            mock_extract.return_value = {
                "user_id": "usr-custom-admin",
                "role": "admin",
                "tenant_id": "t-1",
                "school_id": "s-1",
            }
            mock_verify.return_value = (None, "s-1")

            checker = require_roles(["admin"])
            gen = checker(self.mock_request, self.mock_session)
            try:
                ctx = await gen.__anext__()
                self.assertEqual(ctx["user_id"], "usr-custom-admin")
                self.assertEqual(ctx["role"], "admin")
            finally:
                await gen.aclose()

if __name__ == "__main__":
    unittest.main()
