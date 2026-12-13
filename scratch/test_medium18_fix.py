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
from app.api.v1.parent.fees import (
    _check_financial_payer_permission,
    create_parent_payment_order,
    pay_parent_fee_installment,
    ParentCreatePaymentOrderPayload,
    ParentPayInstallmentPayload,
)
from app.models.student_lifecycle import (
    GuardianProfile,
    GuardianRelationship,
    StudentGuardian,
    StudentProfile,
)
from app.models.fee_ledger import StudentFeeLedger

async def run_tests():
    print("Testing Medium Issue 18: parent-fees/financial-payer-permission-bypass...")

    mock_session = AsyncMock()

    # Test 1: _check_financial_payer_permission with StudentGuardian
    # Case A: is_financial_payer is False
    sg_false = MagicMock(spec=StudentGuardian)
    sg_false.is_financial_payer = False
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = sg_false
    mock_session.execute.return_value = mock_result

    res = await _check_financial_payer_permission(mock_session, "p1", "s1", "sch-1")
    assert res is False, f"Expected False when is_financial_payer=False, got {res}"
    print("Test 1A Passed: StudentGuardian is_financial_payer=False blocks payment.")

    # Case B: is_financial_payer is True
    sg_true = MagicMock(spec=StudentGuardian)
    sg_true.is_financial_payer = True
    mock_result.scalar_one_or_none.return_value = sg_true

    res = await _check_financial_payer_permission(mock_session, "p1", "s1", "sch-1")
    assert res is True, f"Expected True when is_financial_payer=True, got {res}"
    print("Test 1B Passed: StudentGuardian is_financial_payer=True permits payment.")

    # Case C: Not found in any model -> fails closed (False)
    mock_result.scalar_one_or_none.return_value = None
    res = await _check_financial_payer_permission(mock_session, "p1", "s1", "sch-1")
    assert res is False, f"Expected False when no record found, got {res}"
    print("Test 1C Passed: Fails closed when no relation found.")

    # Test 2: create_parent_payment_order rejects non-payer
    ledger = MagicMock(spec=StudentFeeLedger)
    ledger.id = "led-1"
    ledger.student_id = "s1"
    ledger.total_amount = Decimal("5000")
    ledger.paid_amount = Decimal("0")

    mock_scalars = MagicMock()
    mock_scalars.first.return_value = ledger
    mock_result.scalars.return_value = mock_scalars

    current_user = {"user_id": "p1", "school_id": "sch-1", "role": "parent"}
    payload = ParentCreatePaymentOrderPayload(amount=1000.0)

    with patch("app.api.v1.parent.fees.validate_parent_of_student", AsyncMock(return_value={"access_status": "ACTIVE"})), \
         patch("app.api.v1.parent.fees._check_financial_payer_permission", AsyncMock(return_value=False)):
        try:
            await create_parent_payment_order("led-1:inst-1", payload, current_user, mock_session)
            assert False, "Should have raised 403 Forbidden"
        except HTTPException as e:
            assert e.status_code == 403
            assert "not authorized as financial payer" in e.detail
            print("Test 2 Passed: create_parent_payment_order blocks non-payer with 403.")

    # Test 3: pay_parent_fee_installment rejects non-payer
    pay_payload = ParentPayInstallmentPayload(
        amount=1000.0,
        payment_mode="ONLINE_UPI",
        gateway_order_id="order_123",
        gateway_payment_id="pay_123",
        gateway_signature="sig_123"
    )

    with patch("app.api.v1.parent.fees.validate_parent_of_student", AsyncMock(return_value={"access_status": "ACTIVE"})), \
         patch("app.api.v1.parent.fees._check_financial_payer_permission", AsyncMock(return_value=False)):
        try:
            await pay_parent_fee_installment("led-1:inst-1", pay_payload, current_user, mock_session)
            assert False, "Should have raised 403 Forbidden"
        except HTTPException as e:
            assert e.status_code == 403
            assert "not authorized as financial payer" in e.detail
            print("Test 3 Passed: pay_parent_fee_installment blocks non-payer with 403.")

    print("\nALL Medium 18 tests passed successfully!")

if __name__ == "__main__":
    asyncio.run(run_tests())
