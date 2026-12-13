import os
import sys
import unittest
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException

# Add backend directory to sys.path
backend_dir = r"d:\school_managemtn_antigravity\backend"
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.services.fee_ledger_service import FeeLedgerService
from app.models.fee_ledger import StudentFeeLedger
from app.schemas.fee_ledger import FeePaymentCreate, FeeLedgerResponse
from app.api.v1.fee_ledgers import require_tenant_id

class TestMedium4Fix(unittest.IsolatedAsyncioTestCase):

    def test_require_tenant_id_missing_context(self):
        with patch("app.api.v1.fee_ledgers.get_current_school_id", return_value=None):
            with self.assertRaises(HTTPException) as cm:
                require_tenant_id()
            self.assertEqual(cm.exception.status_code, 403)
            self.assertIn("Tenant context missing", cm.exception.detail)

    @patch("app.services.fee_ledger_service.FeeLedgerService.auto_sync_enrollments_to_ledgers")
    async def test_list_ledgers_default_no_autosync(self, mock_autosync):
        session = AsyncMock()
        mock_result = MagicMock()
        mock_result.all.return_value = []
        session.execute.return_value = mock_result

        results = await FeeLedgerService.list_ledgers(
            session=session,
            tenant_id="sch-test",
        )
        self.assertEqual(results, [])
        mock_autosync.assert_not_called()

    @patch("app.services.fee_ledger_service.FeeLedgerService.list_ledgers")
    @patch("app.services.fee_ledger_service.FeeLedgerService.get_ledger_by_id")
    @patch("app.services.fee_ledger_service.next_fee_receipt_number")
    @patch("app.services.fee_ledger_service._resolve_actor_id")
    async def test_record_payment_uses_get_ledger_by_id_not_list_ledgers(
        self, mock_actor, mock_receipt, mock_get_by_id, mock_list_ledgers
    ):
        session = AsyncMock()
        session.add = MagicMock()
        mock_receipt.return_value = "RCP-001"
        mock_actor.return_value = "usr-admin"

        ledger_mock = MagicMock(spec=StudentFeeLedger)
        ledger_mock.id = "led-123"
        ledger_mock.tenant_id = "sch-test"
        ledger_mock.student_id = "stu-456"
        ledger_mock.total_amount = Decimal("1000.00")
        ledger_mock.paid_amount = Decimal("200.00")
        ledger_mock.academic_year_id = "ay-2026"
        ledger_mock.payments = []

        mock_first = MagicMock()
        mock_first.scalars.return_value.first.return_value = ledger_mock
        session.execute.return_value = mock_first

        expected_response = MagicMock(spec=FeeLedgerResponse)
        expected_response.id = "led-123"
        mock_get_by_id.return_value = expected_response

        payment_data = FeePaymentCreate(
            amount=Decimal("300.00"),
            payment_mode="CASH",
        )

        p_res, l_res = await FeeLedgerService.record_payment(
            session=session,
            tenant_id="sch-test",
            ledger_id="led-123",
            data=payment_data,
            actor_user_id="usr-admin",
        )

        # Assert list_ledgers was NOT called during record_payment
        mock_list_ledgers.assert_not_called()
        # Assert get_ledger_by_id WAS called
        mock_get_by_id.assert_called_once_with(
            session=session,
            tenant_id="sch-test",
            ledger_id="led-123",
        )
        self.assertEqual(l_res, expected_response)

if __name__ == "__main__":
    unittest.main()
