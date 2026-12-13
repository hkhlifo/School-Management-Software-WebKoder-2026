import asyncio
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

# Add backend directory to sys.path
backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)

from fastapi import HTTPException, Request
from app.services.school_branding import get_public_school_branding
from app.api.v1.public import get_public_school_by_code_or_slug
from app.models.tenant import Tenant

async def run_tests():
    print("Testing Low Issue 2: backend-public/unauthenticated-tenant-enumeration-and-billing-status-disclosure...")

    mock_session = AsyncMock()

    tenant_active = MagicMock(spec=Tenant)
    tenant_active.name = "Model Public School"
    tenant_active.school_code = "SCH001"
    tenant_active.slug = "sch-main"
    tenant_active.logo_url = "https://cdn.example.com/logo.png"
    tenant_active.primary_color_hex = "#003366"
    tenant_active.city = "New Delhi"
    tenant_active.state = "Delhi"
    tenant_active.affiliation_board = "CBSE"
    tenant_active.status = "SUSPENDED"  # Suspended / billing issue!

    mock_session.scalar.return_value = tenant_active

    # Test 1: get_public_school_branding does NOT expose status
    branding = await get_public_school_branding(mock_session, "SCH001")
    assert branding is not None
    assert "status" not in branding, f"Internal status must NOT be disclosed in public branding! Got {branding}"
    assert branding["name"] == "Model Public School"
    assert branding["school_code"] == "SCH001"
    print("Test 1 Passed: Public branding does not leak tenant billing/lifecycle status.")

    # Test 2: ARCHIVED/DEBOARDED tenants return None
    tenant_deboarded = MagicMock(spec=Tenant)
    tenant_deboarded.status = "DEBOARDED"
    mock_session.scalar.return_value = tenant_deboarded

    res = await get_public_school_branding(mock_session, "DPS001")
    assert res is None, "Deboarded school branding must return None"
    print("Test 2 Passed: Deboarded/Archived schools return None.")

    # Test 3: Rate limiting blocks abusive requests with 429
    mock_request = MagicMock(spec=Request)
    mock_request.client.host = "192.168.1.100"
    mock_request.headers.get.return_value = None

    with patch("app.api.v1.public.StudentRateLimitService.check_and_increment", AsyncMock(side_effect=HTTPException(status_code=429, detail="LOGIN_RATE_LIMITED"))):
        try:
            await get_public_school_by_code_or_slug("DPS001", mock_request, mock_session)
            assert False, "Should have raised 429 Too Many Requests"
        except HTTPException as e:
            assert e.status_code == 429
            print("Test 3 Passed: Public branding lookup rate limit enforced with 429.")

    print("\nALL Low 2 tests passed successfully!")

if __name__ == "__main__":
    asyncio.run(run_tests())
