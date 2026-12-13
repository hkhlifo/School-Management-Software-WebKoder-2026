"""Offline checks for the push API, simulation outcomes and FCM request."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from app.api.v1.parent import push_devices
from app.main import app
from app.models.notifications import OutboxStatus
from app.services.firebase_push import FirebaseValidationError, validate_firebase_message
from app.services.push_notifications import NotificationRecipientResolver, process_push_simulations
from app.workers.settings import load_settings


def test_worker_push_simulation_requires_explicit_opt_in():
    env = {
        "NOTIFICATION_SCHEDULER_ENABLED": "1",
        "ENVIRONMENT": "testing",
        "DATABASE_URL": "postgresql://simulation@localhost/push_sim",
        "NOTIFICATION_SIMULATION_DATABASE": "push_sim",
        "NOTIFICATION_BROKER_URL": "redis://localhost:6379/5",
        "NOTIFICATION_SIMULATION_SCHOOLS": '{"af734340-76d9-4699-9bca-65d940f72dc8":"school-a"}',
    }
    assert not load_settings(env).push_enabled
    assert load_settings({**env, "NOTIFICATION_PUSH_SIMULATION_ENABLED": "1"}).push_enabled


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [200, 404])
async def test_firebase_uses_validation_only_and_keeps_provider_details_private(status):
    def handle(request):
        assert str(request.url) == "https://fcm.googleapis.com/v1/projects/synthetic-school/messages:send"
        assert request.headers["Authorization"] == "Bearer synthetic-access"
        assert json.loads(request.content) == {
            "validate_only": True,
            "message": {
                "token": "synthetic-token",
                "notification": {
                    "title": "School update",
                    "body": "Open the school portal to view your update.",
                },
            },
        }
        return httpx.Response(status, json={"error": "synthetic-token"})

    transport = httpx.MockTransport(handle)
    if status == 200:
        await validate_firebase_message("synthetic-school", "synthetic-access", "synthetic-token", transport=transport)
    else:
        with pytest.raises(FirebaseValidationError, match="^FCM validation failed with HTTP 404$"):
            await validate_firebase_message(
                "synthetic-school", "synthetic-access", "synthetic-token", transport=transport,
            )


@pytest.mark.asyncio
async def test_push_enrollment_requires_opt_in_and_redacts_invalid_input(monkeypatch):
    session = AsyncMock()
    registration = AsyncMock(return_value="a" * 32)
    monkeypatch.setattr(push_devices, "register_push_device", registration)
    monkeypatch.setitem(app.dependency_overrides, push_devices._simulation_parent, lambda: ("school-a", "parent-a"))
    monkeypatch.setitem(app.dependency_overrides, push_devices.get_db_session, lambda: session)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        path = "/api/v1/parent/push-devices"
        invalid = await client.post(path, json={"token": "private token", "consent": True})
        assert invalid.status_code == 422
        assert "private token" not in invalid.text
        denied = await client.post(path, json={"token": "synthetic-token", "consent": False})
        assert denied.status_code == 400
        registration.assert_not_awaited()
        accepted = await client.post(path, json={"token": "synthetic-token", "consent": True})
    assert accepted.json() == {"id": "a" * 32}
    registration.assert_awaited_once_with(session, "school-a", "parent-a", "synthetic-token")
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_simulation_marks_only_current_targets_processed(monkeypatch):
    current, revoked = [
        SimpleNamespace(
            aggregate_type="notification",
            aggregate_id=f"notification-{device_id}",
            payload_json={"schema_version": 1, "device_id": device_id * 32},
            status=OutboxStatus.PENDING.value,
        )
        for device_id in ("a", "b")
    ]
    results = Mock()
    results.all.return_value = [current, revoked]
    session = AsyncMock()
    session.scalars.return_value = results
    session.scalar.side_effect = [
        SimpleNamespace(
            student_id="student-a", guardian_profile_id="guardian-a",
            recipient_user_id="parent-a", event_type="ATTENDANCE_ABSENCE",
        ),
        None,
    ]
    resolve = AsyncMock(return_value=SimpleNamespace(eligible_recipients=[
        SimpleNamespace(recipient_user_id="parent-a", guardian_profile_id="guardian-a"),
    ]))
    monkeypatch.setattr(NotificationRecipientResolver, "resolve_recipients", resolve)
    counts = await process_push_simulations(session, "school-a", limit=10)
    assert counts == {"push_simulated": 1, "push_cancelled": 1}
    assert [call.args[-1] for call in resolve.await_args_list] == ["IN_APP", "PUSH"]
    assert current.status == OutboxStatus.PROCESSED.value
    assert revoked.status == OutboxStatus.CANCELLED.value
