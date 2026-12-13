import os
import sys
import unittest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch
import jwt

# Add backend directory to sys.path
backend_dir = r"d:\school_managemtn_antigravity\backend"
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from fastapi import HTTPException
from app.middleware.tenant import JWT_ALGORITHM, JWT_SECRET_KEY
from app.api.v1.admin.academics import require_admin_role, require_school_id
from app.api.v1.admin.principal import get_principal_status, provision_principal, PrincipalProvisionRequest
from app.models.tenant import Tenant

class TestIssue5Fix(unittest.IsolatedAsyncioTestCase):

    def test_require_school_id_missing_context(self):
        ctx = {"user_id": "u1", "role": "admin", "school_id": None}
        with patch("app.api.v1.admin.academics.get_current_school_id", return_value=None):
            with self.assertRaises(HTTPException) as cm:
                require_school_id(ctx)
            self.assertEqual(cm.exception.status_code, 403)
            self.assertIn("Tenant context missing", cm.exception.detail)

    def test_require_school_id_valid_context(self):
        ctx = {"user_id": "u1", "role": "admin", "school_id": "sch-test"}
        res = require_school_id(ctx)
        self.assertEqual(res, "sch-test")

    async def test_principal_status_no_fallback_to_sch_main(self):
        ctx = {"user_id": "u1", "role": "admin", "school_id": None}
        session = AsyncMock()
        with patch("app.api.v1.admin.principal.get_current_school_id", return_value=None):
            with self.assertRaises(HTTPException) as cm:
                await get_principal_status(ctx=ctx, session=session)
            self.assertEqual(cm.exception.status_code, 403)
            self.assertIn("Tenant context missing", cm.exception.detail)

    async def test_suspended_tenant_rejected_by_require_admin(self):
        from app.core.dependencies import require_admin
        
        tenant_uuid = uuid.uuid4()
        token_payload = {
            "sub": "admin-1",
            "user_id": "admin-1",
            "role": "admin",
            "tenant_id": str(tenant_uuid),
            "school_id": "sch-suspended"
        }
        token = jwt.encode(token_payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)

        request = MagicMock()
        request.headers = {"Authorization": f"Bearer {token}"}
        request.cookies = {}

        # Mock DB returning suspended tenant
        suspended_tenant = MagicMock(spec=Tenant)
        suspended_tenant.id = tenant_uuid
        suspended_tenant.school_id = "sch-suspended"
        suspended_tenant.status = "SUSPENDED"

        session = AsyncMock()
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = suspended_tenant
        session.execute.return_value = mock_result

        with self.assertRaises(HTTPException) as cm:
            gen = require_admin(request=request, session=session)
            await gen.__anext__()
        
        self.assertEqual(cm.exception.status_code, 402)
        self.assertIn("suspended", cm.exception.detail.lower())

if __name__ == "__main__":
    unittest.main()
