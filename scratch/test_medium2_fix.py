import os
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

# Add backend directory to sys.path
backend_dir = r"d:\school_managemtn_antigravity\backend"
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.services.audit import record_audit_log, AuditService

class TestMedium2Fix(unittest.IsolatedAsyncioTestCase):

    async def test_record_audit_log_inserts_explicit_school_id(self):
        session = AsyncMock()
        # Mock user exists check
        mock_user_res = MagicMock()
        mock_user_res.scalar.return_value = 1
        session.execute.return_value = mock_user_res

        await record_audit_log(
            session=session,
            actor_user_id="usr-123",
            action="TEST_ACTION",
            target_type="student",
            target_id="stu-456",
            school_id="sch-alpha",
        )

        calls = session.execute.call_args_list
        insert_call = calls[-1]
        sql_text = str(insert_call[0][0])
        params = insert_call[0][1]

        self.assertIn("school_id", sql_text)
        self.assertEqual(params["school_id"], "sch-alpha")

    async def test_record_audit_log_resolves_school_id_from_context(self):
        session = AsyncMock()
        mock_user_res = MagicMock()
        mock_user_res.scalar.return_value = 1
        session.execute.return_value = mock_user_res

        with patch("app.services.audit.resolve_active_school_id", return_value="sch-from-ctx"):
            await record_audit_log(
                session=session,
                actor_user_id="usr-123",
                action="TEST_ACTION",
                target_type="student",
                target_id="stu-456",
            )

        insert_call = session.execute.call_args_list[-1]
        params = insert_call[0][1]
        self.assertEqual(params["school_id"], "sch-from-ctx")

    async def test_audit_service_log_event_propagates_school_id(self):
        session = AsyncMock()
        with patch("app.services.audit.record_audit_log", new_callable=AsyncMock) as mock_record:
            await AuditService.log_event(
                session=session,
                school_id="sch-beta",
                actor_id="usr-123",
                action="UPDATE_MARKS",
                target_entity="marks",
                target_id="m-1",
            )
            mock_record.assert_called_once()
            self.assertEqual(mock_record.call_args[1]["school_id"], "sch-beta")

if __name__ == "__main__":
    unittest.main()
