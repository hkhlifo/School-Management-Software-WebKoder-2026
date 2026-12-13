from datetime import date
import os
import sys
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException

from app.api.v1.principal.leaves import ReviewLeaveRequest, review_leave_request
from app.models.academic import AcademicYear
from app.models.portal_extensions import StaffLeaveBalance, StaffLeaveRequest

class TestMedium13Fix(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.mock_session = AsyncMock()

    async def test_review_rejects_non_pending_leave_request(self):
        # Leave request already APPROVED
        req = MagicMock(spec=StaffLeaveRequest)
        req.id = "lr-1"
        req.school_id = "sch-main"
        req.status = "APPROVED"

        self.mock_session.get.return_value = req
        payload = ReviewLeaveRequest(status="APPROVED", reviewer_remarks="Looks good again")
        user = {"school_id": "sch-main", "user_id": "usr-p1"}

        with self.assertRaises(HTTPException) as ctx:
            await review_leave_request(
                request_id="lr-1",
                payload=payload,
                user=user,
                session=self.mock_session,
            )
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertIn("already been reviewed", ctx.exception.detail)

    async def test_review_succeeds_on_pending_request(self):
        req = MagicMock(spec=StaffLeaveRequest)
        req.id = "lr-1"
        req.school_id = "sch-main"
        req.staff_id = "staff-1"
        req.status = "PENDING"
        req.leave_type = "CASUAL"
        req.start_date = date(2025, 5, 1)
        req.end_date = date(2025, 5, 2)  # 2 days

        ay = MagicMock(spec=AcademicYear)
        ay.id = "ay-2025"

        bal = MagicMock(spec=StaffLeaveBalance)
        bal.casual_leave_used = 1

        self.mock_session.get.return_value = req

        # AcademicYear check and StaffLeaveBalance check
        mock_ay_res = MagicMock()
        mock_ay_res.scalar_one_or_none.return_value = "ay-2025"

        mock_bal_res = MagicMock()
        mock_bal_res.scalar_one_or_none.return_value = bal

        self.mock_session.execute.side_effect = [mock_ay_res, mock_bal_res]

        payload = ReviewLeaveRequest(status="APPROVED", reviewer_remarks="Approved")
        user = {"school_id": "sch-main", "user_id": "usr-p1"}

        with patch("app.api.v1.principal.leaves.resolve_active_academic_year", new_callable=AsyncMock) as mock_res_ay:
            mock_res_ay.return_value = ay

            result = await review_leave_request(
                request_id="lr-1",
                payload=payload,
                user=user,
                session=self.mock_session,
            )
            self.assertEqual(result["status"], "success")
            self.assertEqual(req.status, "APPROVED")
            self.assertEqual(bal.casual_leave_used, 3)  # 1 + 2 = 3

if __name__ == "__main__":
    unittest.main()
