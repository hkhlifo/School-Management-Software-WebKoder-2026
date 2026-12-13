import io
import os
import sys
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from scripts.create_admin import create_or_reset_admin

class TestMedium7Fix(unittest.IsolatedAsyncioTestCase):
    async def test_production_blocks_default_password(self):
        with patch("scripts.create_admin.IS_PRODUCTION", True):
            # Test default weak password blocked
            with self.assertRaises(RuntimeError) as ctx:
                await create_or_reset_admin(email="admin@corp.com", password="admin123")
            self.assertIn("Weak or default admin password", str(ctx.exception))

            # Test short password blocked
            with self.assertRaises(RuntimeError) as ctx:
                await create_or_reset_admin(email="admin@corp.com", password="Short1!")
            self.assertIn("Weak or default admin password", str(ctx.exception))

    async def test_production_requires_credentials(self):
        with patch("scripts.create_admin.IS_PRODUCTION", True):
            with patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(RuntimeError) as ctx:
                    await create_or_reset_admin()
                self.assertIn("environment variable must be set in production", str(ctx.exception))

    async def test_dev_success_sets_must_change_password_and_no_password_leak(self):
        mock_session = AsyncMock()
        mock_result = MagicMock()
        mock_result.fetchone.return_value = ("sch-main",)
        mock_session.execute.return_value = mock_result

        class MockSessionContext:
            async def __aenter__(self):
                return mock_session
            async def __aexit__(self, *args):
                pass

        with patch("scripts.create_admin.IS_PRODUCTION", False), \
             patch("scripts.create_admin.AsyncSessionLocal", return_value=MockSessionContext()), \
             patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:

            await create_or_reset_admin(
                email="admin@school.edu",
                password="DevAdminPassword2025!",
            )

            output = mock_stdout.getvalue()
            # Ensure plaintext password was NOT printed
            self.assertNotIn("DevAdminPassword2025!", output)
            self.assertIn("Must change password on first login: true", output)

            # Ensure execute was called with SQL that sets must_change_password = true
            calls = mock_session.execute.call_args_list
            insert_call = calls[1]
            sql_text = str(insert_call[0][0])
            self.assertIn("must_change_password = true", sql_text)

if __name__ == "__main__":
    unittest.main()
