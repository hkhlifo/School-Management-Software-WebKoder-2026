"""FCM HTTP v1 validation. A successful response is never a delivery."""

import re

import httpx


PUSH_NOTIFICATION = {
    "title": "School update",
    "body": "Open the school portal to view your update.",
}


class FirebaseValidationError(RuntimeError):
    """A sanitized failure suitable for logs or diagnostics."""


async def validate_firebase_message(
    project_id: str, access_token: str, device_token: str, *, transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project_id):
        raise ValueError("Invalid Firebase project ID")
    if not re.fullmatch(r"[!-~]{1,4096}", access_token) or not re.fullmatch(r"[!-~]{1,4096}", device_token):
        raise ValueError("Invalid Firebase credential or device token")
    async with httpx.AsyncClient(transport=transport, timeout=10, trust_env=False) as client:
        try:
            response = await client.post(
                f"https://fcm.googleapis.com/v1/projects/{project_id}/messages:send",
                headers={"Authorization": f"Bearer {access_token}"},
                json={
                    "validate_only": True,
                    "message": {"token": device_token, "notification": PUSH_NOTIFICATION},
                },
            )
        except httpx.HTTPError:
            raise FirebaseValidationError("FCM validation request failed") from None
    if response.status_code != 200:
        raise FirebaseValidationError(f"FCM validation failed with HTTP {response.status_code}")
