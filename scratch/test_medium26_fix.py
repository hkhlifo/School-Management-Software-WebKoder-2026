import asyncio
import os
import sys
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

# Add super_admin/backend directory to sys.path
sa_backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "super_admin", "backend"))
if sa_backend_path not in sys.path:
    sys.path.insert(0, sa_backend_path)

from app.models import School, SchoolAdminCredential
from app.services.erp_sync import sync_rescue_credentials_to_erp, sync_delete_school_from_erp
from app.api.schools import delete_school, rescue_school_credentials, RescueCredentialsRequest

async def run_tests():
    print("Testing Medium Issue 26: super_admin/backend/cross-db-sync-after-commit-desync...")

    # Test 1: sync_rescue_credentials_to_erp preserves suspension state and increments credential_version
    school_suspended = MagicMock(spec=School)
    school_suspended.id = uuid.uuid4()
    school_suspended.status = "SUSPENDED"

    cred = MagicMock(spec=SchoolAdminCredential)
    cred.id = uuid.uuid4()
    cred.admin_name = "Admin Alice"
    cred.admin_email = "admin@suspended.com"
    cred.password_hash = "hashed_pw"
    cred.is_active = True

    mock_erp_session = AsyncMock()
    mock_erp_session.execute = AsyncMock()

    with patch("app.services.erp_sync.get_erp_tx") as mock_get_erp_tx:
        # Context manager returns mock_erp_session
        mock_get_erp_tx.return_value.__aenter__.return_value = mock_erp_session

        await sync_rescue_credentials_to_erp(school_suspended, cred)

        # Inspect the SQL statement and parameters
        call_args = mock_erp_session.execute.call_args
        sql_query = str(call_args[0][0])
        params = call_args[0][1]

        assert "credential_version = COALESCE(credential_version, 1) + 1" in sql_query, "credential_version increment missing from UPDATE"
        assert params["is_active"] is False, f"Expected is_active=False for suspended school, got {params['is_active']}"
        assert params["account_status"] == "SUSPENDED", f"Expected account_status='SUSPENDED', got {params['account_status']}"
        print("Test 1 Passed: sync_rescue_credentials_to_erp preserves suspension and increments credential_version.")

    # Test 2: delete_school rolls back super_admin_db session if ERP sync fails
    mock_sa_session = AsyncMock()
    mock_sa_session.delete = AsyncMock()
    mock_sa_session.commit = AsyncMock()
    mock_sa_session.rollback = AsyncMock()

    target_school_id = uuid.uuid4()
    school_obj = MagicMock(spec=School)
    school_obj.id = target_school_id

    with patch("app.api.schools._get_school_or_404", AsyncMock(return_value=school_obj)), \
         patch("app.api.schools.sync_delete_school_from_erp", AsyncMock(side_effect=RuntimeError("ERP FK constraint error"))):
        try:
            await delete_school(target_school_id, mock_sa_session)
            assert False, "Should have raised exception on ERP sync failure"
        except RuntimeError:
            # Verify rollback was called and commit was NOT called
            mock_sa_session.rollback.assert_called_once()
            mock_sa_session.commit.assert_not_called()
            print("Test 2 Passed: delete_school safely rolls back super_admin_db on ERP sync failure.")

    # Test 3: rescue_school_credentials rolls back on ERP sync failure
    school_obj.admin_credential = cred
    with patch("app.api.schools._get_school_or_404", AsyncMock(return_value=school_obj)), \
         patch("app.api.schools.sync_rescue_credentials_to_erp", AsyncMock(side_effect=RuntimeError("ERP connection error"))):
        try:
            await rescue_school_credentials(target_school_id, RescueCredentialsRequest(), mock_sa_session)
            assert False, "Should have raised exception on ERP rescue failure"
        except RuntimeError:
            mock_sa_session.rollback.assert_called()
            print("Test 3 Passed: rescue_school_credentials safely rolls back on ERP failure.")

    print("\nALL Medium 26 tests passed successfully!")

if __name__ == "__main__":
    asyncio.run(run_tests())
