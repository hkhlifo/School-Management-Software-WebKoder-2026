"""Offline checks of the dashboard's access, query scope and response contract."""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock

from httpx import ASGITransport, AsyncClient
import pytest
from sqlalchemy.dialects import postgresql

from app.core import dependencies
from app.db.session import get_db_session
from app.main import app


URL = "/api/v1/admin/communications/dashboard"
ADMIN = {"X-User-Role": "admin", "X-User-Id": "usr-admin-1", "X-School-Id": "school-a"}


@pytest.fixture
def session(monkeypatch):
    session = AsyncMock()
    session.info = {}
    monkeypatch.setitem(app.dependency_overrides, get_db_session, lambda: session)
    monkeypatch.setattr(
        dependencies, "verify_tenant_active",
        AsyncMock(side_effect=lambda _session, **claims: (None, claims["school_id_fallback"])),
    )
    monkeypatch.setattr(dependencies, "apply_pg_tenant_gucs", AsyncMock())
    return session


@pytest.mark.asyncio
async def test_dashboard_uses_authenticated_school_and_projects_only_safe_fields(session):
    workflow = Mock()
    delivery = Mock()
    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    workflow.mappings.return_value = [{
        "id": "workflow-a", "event_type": "PAYMENT_CONFIRMATION", "status": "PENDING", "created_at": now,
    }]
    delivery.mappings.return_value = [{
        "id": "delivery-a", "event_type": "EMAIL_VERIFICATION_INVITATION", "channel": "EMAIL",
        "status": "ACCEPTED_BY_PROVIDER", "provenance": "SIMULATED", "attempt_number": 1, "created_at": now,
    }]
    session.execute.side_effect = [[("PENDING", 3)], workflow, delivery]

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(URL, headers=ADMIN, params={
            "event_type": "PAYMENT_CONFIRMATION", "status": "PENDING", "limit": 5, "school_id": "school-b",
        })

    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    body = response.json()
    assert body["queue"] == {"pending": 3, "processing": 0, "held": 0, "failed": 0}
    assert body["workflows"][0].keys() == {"id", "event_type", "status", "created_at"}
    assert body["deliveries"][0]["provenance"] == "SIMULATED"
    assert body["deliveries"][0].keys() == {
        "id", "event_type", "channel", "status", "provenance", "attempt_number", "created_at",
    }

    queue, workflows, deliveries = [
        str(call.args[0].compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
        for call in session.execute.await_args_list
    ]
    assert all("'school-a'" in sql and "school-b" not in sql for sql in [queue, workflows, deliveries])
    assert "notification_outbox.event_type = 'PAYMENT_CONFIRMATION'" in workflows
    assert "notification_outbox.status = 'PENDING'" in workflows
    assert "LIMIT 5" in workflows and "LIMIT 5" in deliveries
    assert "notifications.school_id = notification_deliveries.school_id" in deliveries
    for secret in ("destination_address", "recipient_user_id", "payload_json", "provider_response_json", "body_text"):
        assert all(secret not in sql for sql in [queue, workflows, deliveries])


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["parent", "teacher", "principal", "super_admin"])
async def test_dashboard_rejects_non_school_admin_roles(session, role):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(URL, headers={**ADMIN, "X-User-Role": role})
    assert response.status_code == 403
    session.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_dashboard_rejects_missing_school_and_invalid_filters(session):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        dependencies.verify_tenant_active.side_effect = None
        dependencies.verify_tenant_active.return_value = (None, None)
        missing = await client.get(URL, headers={**ADMIN, "X-School-Id": ""})
        invalid = await client.get(URL, headers=ADMIN, params={"status": "DELIVERED", "limit": 51})
    assert missing.status_code == 403
    assert invalid.status_code == 422
    session.execute.assert_not_awaited()
