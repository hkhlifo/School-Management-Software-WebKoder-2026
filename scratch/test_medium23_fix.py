import asyncio
import os
import sys
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

# Add backend directory to sys.path
backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)

from fastapi import HTTPException
from app.services.pos_service import PosCashService
from app.schemas.cashier_pos import CloseHandoverRequest
from app.models.cashier_pos import CashierSession

async def run_tests():
    print("Testing Medium Issue 23: pos/handover-dual-control-and-drawer-idor...")

    mock_session = AsyncMock()
    mock_session.flush = AsyncMock()

    data = CloseHandoverRequest(
        closing_denominations={"500": 2},
        closing_cash=Decimal("1000.00"),
        cashier_signature="Alice Cashier",
        cashier_notes="All matched",
        supervisor_name="Bob Supervisor",
        supervisor_signature="Bob Supervisor",
        supervisor_notes="Verified",
    )

    drawer = MagicMock(spec=CashierSession)
    drawer.id = "pos_1"
    drawer.tenant_id = "sch-alpha"
    drawer.cashier_user_id = "usr_alice"
    drawer.status = "OPEN"
    drawer.expected_cash = Decimal("1000.00")

    mock_session.scalar.return_value = drawer

    # Test 1: Self-approval rejection (dual-control violation)
    try:
        await PosCashService.close_and_handover_session(
            session=mock_session,
            tenant_id="sch-alpha",
            session_id="pos_1",
            supervisor_user_id="usr_alice",  # Same as cashier!
            data=data,
            supervisor_role="admin",
        )
        assert False, "Should have raised 400 for self-approval"
    except HTTPException as e:
        assert e.status_code == 400
        assert "dual-control violation" in e.detail.lower()
        print("Test 1 Passed: Self-approval rejected with 400 (dual-control violation).")

    # Test 2: Non-supervisor role rejection
    try:
        await PosCashService.close_and_handover_session(
            session=mock_session,
            tenant_id="sch-alpha",
            session_id="pos_1",
            supervisor_user_id="usr_bob",
            data=data,
            supervisor_role="cashier",  # Unauthorized role!
        )
        assert False, "Should have raised 403 for unauthorized supervisor role"
    except HTTPException as e:
        assert e.status_code == 403
        assert "requires supervisor role" in e.detail.lower()
        print("Test 2 Passed: Unauthorized supervisor role rejected with 403.")

    # Test 3: Valid distinct supervisor with admin role succeeds
    closed_drawer = await PosCashService.close_and_handover_session(
        session=mock_session,
        tenant_id="sch-alpha",
        session_id="pos_1",
        supervisor_user_id="usr_bob",  # Distinct user
        data=data,
        supervisor_role="admin",  # Authorized supervisor
    )
    assert closed_drawer.status == "CLOSED"
    assert closed_drawer.supervisor_user_id == "usr_bob"
    print("Test 3 Passed: Valid dual-control closeout succeeds and drawer is CLOSED.")

    print("\nALL Medium 23 tests passed successfully!")

if __name__ == "__main__":
    asyncio.run(run_tests())
