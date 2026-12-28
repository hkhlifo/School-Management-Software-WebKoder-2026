"""A save is committed before the API replies, and a failed commit is never reported as a success."""

from contextlib import asynccontextmanager
import time
from uuid import uuid4

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
import jwt
import pytest

from app.db import session as db
from app.middleware.tenant import JWT_ALGORITHM, JWT_SECRET_KEY

SESSIONS = [
    db.get_db_session,
    db.get_login_db_session,
    db.get_platform_db_session,
    db.get_platform_login_db_session,
    db.get_public_token_db_session,
]


def _call(monkeypatch, dependency, *, routed, commit_error=None):
    """Return the status and the order in which the commit and the reply happened."""
    events = []

    @asynccontextmanager
    async def fake_session(*_args):
        yield "session"
        events.append("commit")
        if commit_error:
            raise commit_error

    monkeypatch.setattr(db, "principal_routing_enabled", lambda: routed)
    monkeypatch.setattr(db, "principal_session" if routed else "_legacy_db_session", fake_session)
    api = FastAPI()

    @api.post("/save")
    async def save(session=Depends(dependency)):
        return {"saved": session == "session"}

    async def recorded_api(scope, receive, send):
        async def record(message):
            if message["type"] == "http.response.start":
                events.append("reply")
            await send(message)

        await api(scope, receive, record)

    token = jwt.encode(
        {"sub": "usr-1", "school_id": "sch-1", "tenant_id": str(uuid4()), "exp": int(time.time()) + 60},
        JWT_SECRET_KEY,
        algorithm=JWT_ALGORITHM,
    )
    response = TestClient(recorded_api, raise_server_exceptions=False).post(
        "/save", headers={"Authorization": f"Bearer {token}"}
    )
    return response.status_code, events


@pytest.mark.parametrize("routed", [False, True], ids=["shared-login", "login-per-school"])
@pytest.mark.parametrize("dependency", SESSIONS, ids=lambda dependency: dependency.__name__)
def test_save_is_committed_before_the_reply(monkeypatch, dependency, routed):
    assert _call(monkeypatch, dependency, routed=routed) == (200, ["commit", "reply"])


def test_failed_commit_is_not_reported_as_success(monkeypatch):
    result = _call(monkeypatch, db.get_db_session, routed=False, commit_error=RuntimeError("commit failed"))
    assert result == (500, ["commit", "reply"])
