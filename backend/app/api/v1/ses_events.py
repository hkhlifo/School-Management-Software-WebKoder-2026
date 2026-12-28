"""Public SNS endpoint for SES delivery events (Component 03D).

Nothing is trusted before the SNS signature, topic and certificate checks pass. A 2xx is
returned only after the event commits or is recognised as a duplicate; infrastructure
failures return 503 so SNS redelivers.
"""

from functools import lru_cache
import logging
import os

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Request, Response
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from app.services.ses_event_service import SesEventIntake, load_event_settings
from app.services.ses_provider import load_ses_settings
from app.services.sns_verification import MAX_ENVELOPE_BYTES, SnsVerificationError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/providers/ses", tags=["Provider Events"])


@lru_cache(maxsize=1)
def _intake_for(signature: tuple) -> SesEventIntake | None:
    settings = load_event_settings(os.environ, load_ses_settings(os.environ))
    return SesEventIntake(settings) if settings else None


def get_intake() -> SesEventIntake | None:
    keys = ("SES_ENABLED", "SES_REGION", "SES_EXPECTED_ACCOUNT_ID", "SES_CONFIGURATION_SET", "SES_EVENTS_TOPIC_ARN")
    try:
        return _intake_for(tuple(os.environ.get(k, "") for k in keys))
    except ValueError:
        logger.error("SES event intake is misconfigured")
        return None


async def _bounded_body(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared is not None and (not declared.isdigit() or int(declared) > MAX_ENVELOPE_BYTES):
        raise HTTPException(413, "Payload too large")
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_ENVELOPE_BYTES:
            raise HTTPException(413, "Payload too large")
    return body


@router.post("/events", status_code=204)
async def receive_ses_event(request: Request) -> Response:
    intake = get_intake()
    if intake is None:
        raise HTTPException(404, "Not Found")
    message_type = request.headers.get("x-amz-sns-message-type")
    if message_type not in {"Notification", "SubscriptionConfirmation", "UnsubscribeConfirmation"}:
        raise HTTPException(400, "Unsupported message")
    body = await _bounded_body(request)
    try:
        await intake.handle(body)
    except SnsVerificationError as exc:
        logger.warning("SNS message rejected reason=%s", exc)
        raise HTTPException(403, "Forbidden") from None
    except (SQLAlchemyError, OSError, HTTPException, BotoCoreError, ClientError) as exc:
        logger.error("SES event intake unavailable error=%s", type(exc).__name__)
        raise HTTPException(503, "Temporarily unavailable") from None
    return Response(status_code=204)
