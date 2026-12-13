import asyncio
import os
import sys
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

# Add backend directory to sys.path
backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)

from fastapi import HTTPException
from app.services.pos_service import PosCashService
from app.schemas.cashier_pos import PosCollectRequest
from app.models.cashier_pos import CashierSession
from app.models.fee_ledger import FeePayment, StudentFeeLedger

async def run_tests():
    print("Testing Medium Issue 22: pos/collect-student-ledger-mismatch-and-drawer-race...")

    mock_session = AsyncMock()
    mock_session.add = MagicMock()
    mock_session.flush = AsyncMock()

    data_mismatch = PosCollectRequest(
        student_id="st_alice",
        ledger_id="led_bob",  # Mismatch! Belongs to Bob
        amount=Decimal("500.00"),
        amount_tendered=Decimal("500.00"),
        denominations={"500": 1},
    )

    # Test 1: Mismatched student_id vs ledger owner is rejected with 400
    mock_ledger_res = MagicMock()
    mock_ledger_res.scalar_one_or_none.return_value = "st_bob"  # Belongs to st_bob, not st_alice!
    mock_session.execute.return_value = mock_ledger_res

    try:
        await PosCashService.collect_fee_cash(
            session=mock_session,
            tenant_id="sch-alpha",
            cashier_user_id="usr_cashier",
            cashier_name="Alice Cashier",
            data=data_mismatch,
        )
        assert False, "Should have rejected ledger mismatch"
    except HTTPException as e:
        assert e.status_code == 400
        assert "does not belong to student" in e.detail
        print("Test 1 Passed: Student/ledger mismatch rejected with 400.")

    # Test 2: Non-existent ledger rejected with 404
    mock_ledger_res.scalar_one_or_none.return_value = None  # Not found
    try:
        await PosCashService.collect_fee_cash(
            session=mock_session,
            tenant_id="sch-alpha",
            cashier_user_id="usr_cashier",
            cashier_name="Alice Cashier",
            data=data_mismatch,
        )
        assert False, "Should have rejected missing ledger"
    except HTTPException as e:
        assert e.status_code == 404
        assert "not found" in e.detail.lower()
        print("Test 2 Passed: Missing ledger rejected with 404.")

    # Test 3: Matching student & ledger succeeds with row-level locked drawer
    data_valid = PosCollectRequest(
        student_id="st_alice",
        ledger_id="led_alice",
        amount=Decimal("500.00"),
        amount_tendered=Decimal("500.00"),
        denominations={"500": 1},
    )

    mock_ledger_res.scalar_one_or_none.return_value = "st_alice"  # Matches!

    drawer = MagicMock(spec=CashierSession)
    drawer.id = "pos_1"
    drawer.opening_float = Decimal("100.00")
    drawer.total_cash_collected = Decimal("0.00")
    drawer.expected_cash = Decimal("100.00")

    payment = MagicMock(spec=FeePayment)
    payment.id = "pay_1"
    payment.receipt_number = "REC-1001"
    payment.paid_at = MagicMock()
    payment.paid_at.isoformat.return_value = "2026-11-29T12:00:00"

    updated_ledger = MagicMock(spec=StudentFeeLedger)
    updated_ledger.balance_amount = Decimal("2500.00")

    with patch.object(PosCashService, "get_active_session", AsyncMock(return_value=drawer)) as mock_get_sess, \
         patch("app.services.pos_service.FeeLedgerService.record_payment", AsyncMock(return_value=(payment, updated_ledger))), \
         patch("app.services.pos_service.get_school_profile", AsyncMock(return_value={})):

        res = await PosCashService.collect_fee_cash(
            session=mock_session,
            tenant_id="sch-alpha",
            cashier_user_id="usr_cashier",
            cashier_name="Alice Cashier",
            data=data_valid,
        )
        assert res["success"] is True
        assert res["receipt_number"] == "REC-1001"
        # Verify get_active_session was called with for_update=True
        mock_get_sess.assert_called_once_with(mock_session, "sch-alpha", "usr_cashier", for_update=True)
        print("Test 3 Passed: Matching student/ledger succeeds with drawer locked via for_update=True.")

    print("\nALL Medium 22 tests passed successfully!")

if __name__ == "__main__":
    asyncio.run(run_tests())
