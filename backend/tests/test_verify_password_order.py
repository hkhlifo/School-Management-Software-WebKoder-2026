import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.api.v1.students import student_guardian_login
from app.schemas.student_enrollment import LoginRequest
from app.services.credential import CredentialService


def test_credential_service_verify_password_argument_order(caplog):
    """Verify (password_hash, plaintext) succeeds, wrong password fails, and swapped args fail."""
    plaintext = "StrongDemoPass#2026"
    wrong_plaintext = "WrongDemoPass#2026"
    hashed = CredentialService.hash_password(plaintext)

    with caplog.at_level(logging.DEBUG):
        assert CredentialService.verify_password(hashed, plaintext) is True
        assert CredentialService.verify_password(hashed, wrong_plaintext) is False
        # Swapped arguments (plaintext first, hash second) must return False
        assert CredentialService.verify_password(plaintext, hashed) is False

    for record in caplog.records:
        msg = record.getMessage()
        assert plaintext not in msg
        assert wrong_plaintext not in msg
        assert hashed not in msg


@pytest.mark.asyncio
async def test_student_guardian_login_real_argon2_and_no_secret_logs(caplog):
    """Verify student_guardian_login passes (user.password_hash, payload.password) without logging secrets."""
    plaintext = "StudentPass#2026"
    wrong_plaintext = "WrongPass#2026"
    hashed = CredentialService.hash_password(plaintext)

    mock_user = SimpleNamespace(
        id="usr-stu-1",
        school_id="sch-test",
        user_type="student",
        name="Test Student",
        email="student@test.edu",
        phone="9999999999",
        password_hash=hashed,
        is_active=True,
        account_status="ACTIVE",
    )

    tenant = SimpleNamespace(id=None, school_id="sch-test", school_code="sch-test", status="ACTIVE")

    async def query_result(stmt):
        result = MagicMock()
        result.scalar_one_or_none.return_value = tenant if "FROM tenants" in str(stmt) else mock_user
        return result

    mock_session = AsyncMock()
    mock_session.execute.side_effect = query_result

    mock_request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers={})

    with caplog.at_level(logging.DEBUG):
        with (
            patch(
                "app.core.login_throttle.LoginThrottle.check_before_login",
                new_callable=AsyncMock,
            ),
            patch(
                "app.core.login_throttle.LoginThrottle.record_failure",
                new_callable=AsyncMock,
            ),
            patch(
                "app.core.login_throttle.LoginThrottle.record_success",
                new_callable=AsyncMock,
            ),
        ):
            # 1. Correct password succeeds against real Argon2id verification
            ok_payload = LoginRequest(
                identifier="student@test.edu",
                identifier_type="EMAIL",
                method="PASSWORD",
                password=plaintext,
                tenant_code="sch-test",
            )
            resp = await student_guardian_login(
                request=mock_request, payload=ok_payload, session=mock_session
            )
            assert resp.data["user_id"] == "usr-stu-1"

            # 2. Wrong password fails with 401
            bad_payload = LoginRequest(
                identifier="student@test.edu",
                identifier_type="EMAIL",
                method="PASSWORD",
                password=wrong_plaintext,
                tenant_code="sch-test",
            )
            with pytest.raises(HTTPException) as exc_bad:
                await student_guardian_login(
                    request=mock_request, payload=bad_payload, session=mock_session
                )
            assert exc_bad.value.status_code == 401

            # 3. Passing the hash itself as password fails with 401
            hash_as_pw_payload = LoginRequest(
                identifier="student@test.edu",
                identifier_type="EMAIL",
                method="PASSWORD",
                password=hashed,
                tenant_code="sch-test",
            )
            with pytest.raises(HTTPException) as exc_hash:
                await student_guardian_login(
                    request=mock_request, payload=hash_as_pw_payload, session=mock_session
                )
            assert exc_hash.value.status_code == 401

    for record in caplog.records:
        msg = record.getMessage()
        assert plaintext not in msg
        assert wrong_plaintext not in msg
        assert hashed not in msg
