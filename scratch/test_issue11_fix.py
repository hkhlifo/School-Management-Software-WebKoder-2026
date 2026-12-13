import os
import sys
import unittest
from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException

# Add backend directory to sys.path
backend_dir = r"d:\school_managemtn_antigravity\backend"
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.api.v1.parent.legacy import get_child_telemetry, submit_leave_note, LeaveNotePayload

class TestIssue11Fix(unittest.IsolatedAsyncioTestCase):

    async def test_child_telemetry_unauthorized_guardian_rejected(self):
        user = {"user_id": "usr-p1", "school_id": "sch-1", "role": "parent"}
        session = AsyncMock()

        with patch("app.api.v1.parent.legacy.validate_parent_of_student", side_effect=HTTPException(status_code=403, detail="Forbidden: Student is not linked to authenticated guardian.")):
            with self.assertRaises(HTTPException) as cm:
                await get_child_telemetry("stu-victim", user=user, session=session)
            self.assertEqual(cm.exception.status_code, 403)
            self.assertIn("not linked", cm.exception.detail)

    async def test_submit_leave_note_unauthorized_guardian_rejected(self):
        user = {"user_id": "usr-p1", "school_id": "sch-1", "role": "parent"}
        session = AsyncMock()
        payload = LeaveNotePayload(
            student_id="stu-victim",
            start_date=date(2026, 12, 1),
            end_date=date(2026, 12, 2),
            reason="Sick"
        )

        with patch("app.api.v1.parent.legacy.validate_parent_of_student", side_effect=HTTPException(status_code=403, detail="Forbidden: Student is not linked to authenticated guardian.")):
            with self.assertRaises(HTTPException) as cm:
                await submit_leave_note(payload, user=user, session=session)
            self.assertEqual(cm.exception.status_code, 403)
            self.assertIn("not linked", cm.exception.detail)

    async def test_child_telemetry_authorized_guardian_accepted(self):
        user = {"user_id": "usr-p1", "school_id": "sch-1", "role": "parent"}
        session = AsyncMock()

        mock_att_res = MagicMock()
        mock_att_res.scalars.return_value.all.return_value = []
        mock_fee_res = MagicMock()
        mock_fee_res.scalars.return_value.all.return_value = []
        session.execute.side_effect = [mock_att_res, mock_fee_res]

        with patch("app.api.v1.parent.legacy.validate_parent_of_student", new_callable=AsyncMock) as mock_val:
            res = await get_child_telemetry("stu-authorized", user=user, session=session)
            mock_val.assert_called_once_with("stu-authorized", user, session)
            self.assertEqual(res["status"], "success")
            self.assertEqual(res["data"]["student_id"], "stu-authorized")

if __name__ == "__main__":
    unittest.main()
