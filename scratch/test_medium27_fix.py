import asyncio
import os
import sys
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

# Add super_admin/backend directory to sys.path
sa_backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "super_admin", "backend"))
if sa_backend_path not in sys.path:
    sys.path.insert(0, sa_backend_path)

from fastapi import HTTPException, Request, Response
from app.models import SuperAdmin
from app.api.auth import login_super_admin, logout_super_admin, get_current_super_admin, LoginRequest
from app.core.security import create_access_token

async def run_tests():
    print("Testing Medium Issue 27: super_admin/frontend/src/lib/api.ts:localstorage-jwt-no-server-revocation...")

    mock_session = AsyncMock()
    mock_session.commit = AsyncMock()

    admin_id = uuid.uuid4()
    admin = MagicMock(spec=SuperAdmin)
    admin.id = admin_id
    admin.email = "sa@educore.internal"
    admin.password_hash = "argon2id_hash"
    admin.full_name = "Super Admin"
    admin.token_version = 1

    mock_res = MagicMock()
    mock_res.scalar_one_or_none.return_value = admin
    mock_session.execute.return_value = mock_res

    # Test 1: Login sets HttpOnly cookie and embeds token_version
    response = Response()
    body = LoginRequest(email="sa@educore.internal", password="valid_password")

    with patch("app.api.auth.verify_password", return_value=True):
        login_res = await login_super_admin(body, response, mock_session)
        assert login_res.access_token is not None
        # Check cookie in response headers
        set_cookie_header = response.headers.get("set-cookie", "")
        assert "educore_sa_token=" in set_cookie_header, "HttpOnly cookie not set in response"
        assert "httponly" in set_cookie_header.lower(), "Cookie missing HttpOnly attribute"
        print("Test 1 Passed: login_super_admin issues JWT with HttpOnly cookie.")

    # Test 2: Authenticate via HttpOnly cookie (no Bearer header)
    mock_request = MagicMock(spec=Request)
    mock_request.cookies = {"educore_sa_token": login_res.access_token}

    authed_admin = await get_current_super_admin(mock_request, None, mock_session)
    assert authed_admin.id == admin_id
    print("Test 2 Passed: get_current_super_admin authenticates via HttpOnly cookie.")

    # Test 3: Logout revokes session by incrementing token_version
    logout_resp = Response()
    await logout_super_admin(logout_resp, admin, mock_session)
    assert admin.token_version == 2, f"Expected token_version to increment to 2, got {admin.token_version}"
    assert "educore_sa_token" in logout_resp.headers.get("set-cookie", ""), "Cookie not cleared on logout"
    print("Test 3 Passed: logout_super_admin increments token_version and deletes cookie.")

    # Test 4: Subsequent access with old token (token_version=1) is rejected with 401
    try:
        await get_current_super_admin(mock_request, None, mock_session)
        assert False, "Should have rejected revoked token"
    except HTTPException as e:
        assert e.status_code == 401
        assert "revoked or expired" in e.detail.lower()
        print("Test 4 Passed: Revoked super-admin token rejected with 401.")

    print("\nALL Medium 27 tests passed successfully!")

if __name__ == "__main__":
    asyncio.run(run_tests())
