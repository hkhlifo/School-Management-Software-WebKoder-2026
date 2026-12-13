from decimal import Decimal
import os
import sys
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from app.api.v1.student.fees import get_student_fee_ledger
from app.models.academic import AcademicYear, Class, Section
from app.models.fee_structure import FeeStructure
from app.models.student_lifecycle import StudentEnrollment, StudentProfile

class TestMedium14Fix(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.mock_session = AsyncMock()
        self.mock_session.add = MagicMock()

    async def test_ledger_initializes_with_actual_class_fee_structure(self):
        sp = MagicMock(spec=StudentProfile)
        sp.id = "sp-1"
        sp.current_academic_year_id = "ay-2025"

        enr = MagicMock(spec=StudentEnrollment)
        ay = MagicMock(spec=AcademicYear)
        ay.id = "ay-2025"
        ay.name = "2025-2026"

        cls = MagicMock(spec=Class)
        cls.id = "cls-grade-10"
        cls.name = "Grade 10"

        sec = MagicMock(spec=Section)
        sec.id = "sec-a"
        sec.name = "A"

        enr_row = (enr, ay, cls, sec)

        fs = MagicMock(spec=FeeStructure)
        fs.id = "fs-grade-10-actual"
        fs.total_amount = Decimal("85000.00")
        fs.due_date = None

        current_user = {
            "user_id": "usr-student-1",
            "school_id": "sch-main",
            "role": "student",
        }

        # 1. auto_sync runs
        # 2. stmt_ledger query -> None (no existing ledger)
        mock_led_res = MagicMock()
        mock_led_res.scalars.return_value.first.return_value = None
        self.mock_session.execute.return_value = mock_led_res

        # 3. FeeStructure query -> fs (85000)
        self.mock_session.scalar.return_value = fs

        with patch("app.api.v1.student.fees._resolve_student_and_enrollment", new_callable=AsyncMock) as mock_res, \
             patch("app.services.fee_ledger_service.FeeLedgerService.auto_sync_enrollments_to_ledgers", new_callable=AsyncMock):

            mock_res.return_value = (sp, enr_row)

            result = await get_student_fee_ledger(
                academic_year_id="ay-2025",
                current_user=current_user,
                session=self.mock_session,
            )

            # Must initialize with 85,000 from FeeStructure, NOT the hardcoded 50,000!
            self.assertEqual(result["summary"]["total_annual_fee"], 85000.0)
            self.assertEqual(result["summary"]["total_pending_balance"], 85000.0)

            # Verify session.add was called with FeeStructure ID linked
            self.assertTrue(self.mock_session.add.called)
            added_ledger = self.mock_session.add.call_args[0][0]
            self.assertEqual(added_ledger.fee_structure_id, "fs-grade-10-actual")
            self.assertEqual(added_ledger.total_amount, Decimal("85000.00"))

    async def test_ledger_no_fee_structure_does_not_commit_50000(self):
        sp = MagicMock(spec=StudentProfile)
        sp.id = "sp-1"
        sp.current_academic_year_id = "ay-2025"

        enr_row = None
        current_user = {
            "user_id": "usr-student-1",
            "school_id": "sch-main",
            "role": "student",
        }

        # No existing ledger
        mock_led_res = MagicMock()
        mock_led_res.scalars.return_value.first.return_value = None
        self.mock_session.execute.return_value = mock_led_res

        # No fee structure in DB
        self.mock_session.scalar.return_value = None

        with patch("app.api.v1.student.fees._resolve_student_and_enrollment", new_callable=AsyncMock) as mock_res, \
             patch("app.services.fee_ledger_service.FeeLedgerService.auto_sync_enrollments_to_ledgers", new_callable=AsyncMock):

            mock_res.return_value = (sp, enr_row)

            result = await get_student_fee_ledger(
                academic_year_id="ay-2025",
                current_user=current_user,
                session=self.mock_session,
            )

            # Must return 0.0 unbilled, and NOT commit a bogus 50,000 row to DB!
            self.assertEqual(result["summary"]["total_annual_fee"], 0.0)
            self.assertEqual(result["summary"]["total_pending_balance"], 0.0)
            # session.commit must NOT be called for a new ledger
            self.assertFalse(self.mock_session.commit.called)

if __name__ == "__main__":
    unittest.main()
