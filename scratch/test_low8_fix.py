import asyncio
import sys
import os
import uuid
from decimal import Decimal
from pydantic import ValidationError

sys.path.insert(0, os.path.abspath("super_admin/backend"))

from app.models import School
from app.api.payments import (
    RecordPaymentRequest,
    FeeAgreementUpdateRequest,
    record_school_payment,
    _get_school_or_404,
)
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException

async def test_sa_payments():
    # 1. Test Decimal validation
    try:
        RecordPaymentRequest(amount=Decimal("100.555"), payment_mode="UPI")
        assert False, "Should have failed validation for >2 decimal places"
    except ValidationError:
        print("[PASS] Test 1: RecordPaymentRequest rejects >2 decimal places")

    try:
        FeeAgreementUpdateRequest(total_agreed_fee=Decimal("-10.00"))
        assert False, "Should have failed validation for negative fee"
    except ValidationError:
        print("[PASS] Test 2: FeeAgreementUpdateRequest rejects negative fee")

    # 2. Test School balance recalculation
    school = School(
        id=uuid.uuid4(),
        school_code="SCH001",
        name="Test Academy",
        status="ACTIVE",
        total_agreed_fee=Decimal("50000.00"),
        amount_paid=Decimal("50000.00"),
    )
    school.recalculate_balance()
    assert school.remaining_balance == Decimal("0.00")
    assert school.payment_status == "FULLY_PAID"
    print("[PASS] Test 3: Balance recalculation sets FULLY_PAID and remaining_balance=0.00")

    # 3. Test Row Locking (for_update=True)
    session = AsyncMock()
    mock_execute = MagicMock()
    session.execute = AsyncMock(return_value=mock_execute)
    mock_execute.scalar_one_or_none.return_value = school

    # Spy on _get_school_or_404
    with patch("app.api.payments.select") as mock_select:
        mock_stmt = MagicMock()
        mock_select.return_value.where.return_value = mock_stmt
        mock_stmt.with_for_update.return_value = mock_stmt

        await _get_school_or_404(session, school.id, for_update=True)
        assert mock_stmt.with_for_update.called, "stmt.with_for_update() must be called when for_update=True"
        print("[PASS] Test 4: _get_school_or_404 executes with_for_update")

    # 4. Test Overpayment rejection
    school.amount_paid = Decimal("40000.00")
    school.recalculate_balance()  # remaining is 10000.00

    with patch("app.api.payments._get_school_or_404", AsyncMock(return_value=school)):
        req = RecordPaymentRequest(amount=Decimal("15000.00"), payment_mode="UPI")
        try:
            await record_school_payment(school.id, req, session)
            assert False, "Should reject overpayment exceeding remaining balance"
        except HTTPException as e:
            assert e.status_code == 400
            assert "exceeds remaining balance" in e.detail
            print("[PASS] Test 5: Overpayment rejected with 400")

if __name__ == "__main__":
    asyncio.run(test_sa_payments())
