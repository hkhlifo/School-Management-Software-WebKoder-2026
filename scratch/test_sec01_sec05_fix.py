import asyncio
import sys
import os
sys.path.insert(0, os.path.abspath("backend"))

from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException
from app.api.v1.admin.auth import admin_login, AdminLoginRequest
from app.api.v1.auth import unified_login, UnifiedLoginRequest
from app.models.user import User

async def test_auth_security():
    session = AsyncMock()

    # Create an inactive teacher user
    inactive_user = User(
        id="usr_inactive",
        email="inactive@example.com",
        username="inactive_admin",
        password_hash="argon2_hashed_secret",
        is_active=False,
        account_status="SUSPENDED",
        user_type="student",  # Non-admin
    )

    mock_res = MagicMock()
    mock_res.scalar_one_or_none.return_value = inactive_user
    session.execute.return_value = mock_res

    response_mock = MagicMock()

    # Test 1: Admin login with incorrect password must return 401, NOT 403
    with patch("app.services.credential.CredentialService.verify_password", return_value=False):
        req = AdminLoginRequest(email="inactive@example.com", password="wrongpassword")
        try:
            await admin_login(payload=req, response=response_mock, session=session)
            assert False, "Should have failed with 401"
        except HTTPException as e:
            assert e.status_code == 401, f"Expected 401, got {e.status_code}"
            assert "Invalid email or password" in e.detail
            print("[PASS] Test 1: admin_login rejects incorrect password with 401 without leaking inactive status or role")

    # Test 2: Admin login with correct password for inactive user returns 403
    with patch("app.services.credential.CredentialService.verify_password", return_value=True):
        req = AdminLoginRequest(email="inactive@example.com", password="correctpassword")
        try:
            await admin_login(payload=req, response=response_mock, session=session)
            assert False, "Should have failed with 403 for active status"
        except HTTPException as e:
            assert e.status_code == 403
            assert "Account is disabled or suspended" in e.detail
            print("[PASS] Test 2: admin_login returns 403 for inactive user ONLY AFTER password verification")

    # Test 3: Unified login requires school_code for non-email usernames
    req_no_code = UnifiedLoginRequest(identifier="student123", password="any", school_code=None)
    try:
        await unified_login(payload=req_no_code, response=response_mock, session=session)
        assert False, "Should have failed with 400 for missing school_code"
    except HTTPException as e:
        assert e.status_code == 400
        assert "School code is required" in e.detail
        print("[PASS] Test 3: unified_login requires school_code for non-email identifier (SEC-05)")

    # Test 4: Unified login with incorrect password returns 401 without leaking account status
    with patch("app.services.credential.CredentialService.verify_password", return_value=False):
        req_email = UnifiedLoginRequest(identifier="inactive@example.com", password="wrongpassword")
        try:
            await unified_login(payload=req_email, response=response_mock, session=session)
            assert False, "Should have failed with 401"
        except HTTPException as e:
            assert e.status_code == 401, f"Expected 401, got {e.status_code}"
            assert "Invalid credentials" in e.detail
            print("[PASS] Test 4: unified_login returns 401 without leaking status on wrong password (SEC-01)")

if __name__ == "__main__":
    asyncio.run(test_auth_security())
