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

from app.middleware.tenant import JWT_ALGORITHM, JWT_SECRET_KEY
from app.core.dependencies import require_roles
from app.db.base import Base
import app.models
import importlib
mig011 = importlib.import_module("app.db.migrations.011_composite_indexes_and_rls")

class TestIssue8And9Fix(unittest.IsolatedAsyncioTestCase):

    async def test_require_roles_binds_session_gucs(self):
        tenant_uuid = uuid.uuid4()
        token_payload = {
            "sub": "user-1",
            "user_id": "user-1",
            "role": "admin",
            "tenant_id": str(tenant_uuid),
            "school_id": "sch-active"
        }
        token = jwt.encode(token_payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)

        request = MagicMock()
        request.headers = {"Authorization": f"Bearer {token}"}
        request.cookies = {}

        active_tenant = MagicMock()
        active_tenant.id = tenant_uuid
        active_tenant.school_id = "sch-active"
        active_tenant.status = "ACTIVE"
        active_tenant.is_active = True
        active_tenant.account_status = "ACTIVE"
        active_tenant.credential_version = 1

        session = AsyncMock()
        session.info = {}
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = active_tenant
        session.execute.return_value = mock_result

        mock_user = MagicMock()
        mock_user.is_active = True
        mock_user.account_status = "ACTIVE"
        mock_user.credential_version = 1
        mock_user.user_type = "admin"
        session.scalar = AsyncMock(return_value=mock_user)

        with patch("app.core.dependencies.apply_pg_tenant_gucs", new_callable=AsyncMock) as mock_apply_gucs:
            role_checker = require_roles(["admin"])
            gen = role_checker(request=request, session=session)
            ctx = await gen.__anext__()

            self.assertEqual(ctx["school_id"], "sch-active")
            self.assertEqual(session.info["tenant_uuid"], tenant_uuid)
            self.assertEqual(session.info["tenant_school_id"], "sch-active")

            # Verify apply_pg_tenant_gucs was called with the verified context
            mock_apply_gucs.assert_called_once_with(
                session, tenant_uuid, "sch-active", bypass_rls=False
            )
            await gen.aclose()

    def test_migration_011_force_rls_and_check_policy(self):
        mig_path = os.path.join(backend_dir, "app", "db", "migrations", "011_composite_indexes_and_rls.py")
        with open(mig_path, "r", encoding="utf-8") as f:
            code = f.read()

        self.assertIn("ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY;", code)
        self.assertIn("nullable_school_check_pred", code)
        self.assertIn("school_id IS NOT NULL", code)

    def test_migration_011_covers_all_tenant_tables(self):
        covered_tables = set(
            mig011.SCHOOL_ID_RLS_TABLES
            + mig011.NULLABLE_SCHOOL_ID_RLS_TABLES
            + mig011.STRING_TENANT_ID_RLS_TABLES
            + mig011.UUID_TENANT_ID_RLS_TABLES
        )

        model_tenant_tables = set()
        for table in Base.metadata.sorted_tables:
            cols = [c.name for c in table.columns]
            if "school_id" in cols or "tenant_id" in cols:
                if table.name != "tenants": # root tenant table
                    model_tenant_tables.add(table.name)

        missing = model_tenant_tables - covered_tables
        self.assertEqual(len(missing), 0, f"Missing RLS for tables: {missing}")

if __name__ == "__main__":
    unittest.main()
