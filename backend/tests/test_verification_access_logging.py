import logging

from fastapi.testclient import TestClient

from app.core.access_logging import VerificationQueryRedactor
from app.db.session import get_public_token_db_session
from app.main import app


def test_legacy_verification_token_is_removed_from_access_log():
    redactor = VerificationQueryRedactor()
    for target, expected in (
        ("/api/v1/email-verification/confirm?token=synthetic", "/api/v1/email-verification/confirm"),
        ("/api/v1/email-verification/preview?token=synthetic", "/api/v1/email-verification/preview"),
        ("/verify-email?token=synthetic", "/verify-email"),
        ("/api/v1/students?page=2", "/api/v1/students?page=2"),
    ):
        record = logging.LogRecord(
            "uvicorn.access", logging.INFO, __file__, 1,
            '%s - "%s %s HTTP/%s" %d', ("local", "GET", target, "1.1", 200), None,
        )
        assert redactor.filter(record)
        assert record.getMessage() == f'local - "GET {expected} HTTP/1.1" 200'


def test_verification_validation_does_not_echo_token(monkeypatch):
    async def unused_session():
        yield None

    monkeypatch.setitem(app.dependency_overrides, get_public_token_db_session, unused_session)
    canary = "synthetic-verification-canary" * 25
    response = TestClient(app).post("/api/v1/email-verification/confirm", json={"token": canary})
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid verification request"}
