"""Amazon SES v2 email submission adapter (Component 03A).

Implements EmailDeliveryProvider. Every SendEmail call makes exactly one wire attempt:
SES has no idempotency token, so a lost response is reported as UNKNOWN_OUTCOME and
never retried here. The caller owns scheduling and reconciliation.
"""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from email.utils import formataddr
import re
import time
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import (
    ClientError,
    ConnectTimeoutError,
    CredentialRetrievalError,
    EndpointConnectionError,
    NoCredentialsError,
    ParamValidationError,
    PartialCredentialsError,
)

from app.services.email_delivery_provider import EmailSubmission, SubmissionResult, SubmissionStatus

_REGION = re.compile(r"[a-z]{2}(-[a-z]+)+-[0-9]")
_ACCOUNT = re.compile(r"[0-9]{12}")
_RESOURCE_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
_TAG_VALUE = re.compile(r"[A-Za-z0-9_-]{1,256}")
# Display names follow the 03B registration rule; older unsafe names fall back to the bare address.
_UNSAFE_DISPLAY = re.compile(r'[<>"\\\x00-\x1f\x7f]')

_RATE_LIMITED_CODES = {
    "TooManyRequestsException",
    "LimitExceededException",
    "Throttling",
    "ThrottlingException",
}
_PERMANENT_CODES = {
    "MessageRejected",
    "BadRequestException",
}
# The account, credentials or sender setup is interrupted, not this message. SES returned a
# definite rejection, so a later retry cannot duplicate a send. The school's pass stops.
_ACCOUNT_CODES = {
    "AccountSuspendedException",
    "SendingPausedException",
    "AccessDeniedException",
    "NotFoundException",
    "MailFromDomainNotVerifiedException",
}
# Failures raised before any request bytes reach SES.
_NOT_SENT_ERRORS = (EndpointConnectionError, ConnectTimeoutError)
_CREDENTIAL_ERRORS = (NoCredentialsError, PartialCredentialsError, CredentialRetrievalError)

CORRELATION_TAG = "attempt_ref"


class SesUnavailableError(RuntimeError):
    """A sanitized SES or STS failure suitable for logs and API diagnostics."""


@dataclass(frozen=True)
class SesSettings:
    region: str
    expected_account_id: str
    configuration_set: str
    connect_timeout: int = 5
    read_timeout: int = 10
    max_concurrency: int = 4


@dataclass(frozen=True)
class SesReadiness:
    account_matches: bool
    production_access: bool
    sending_enabled: bool
    max_24_hour_send: float
    max_send_rate: float
    sent_last_24_hours: float

    @property
    def ready(self) -> bool:
        return self.account_matches and self.sending_enabled


def _bounded_int(env: Mapping[str, str], name: str, default: int, lower: int, upper: int) -> int:
    try:
        value = int(env.get(name, str(default)))
    except ValueError:
        raise ValueError(f"{name} must be an integer") from None
    if not lower <= value <= upper:
        raise ValueError(f"{name} must be between {lower} and {upper}")
    return value


def load_ses_settings(env: Mapping[str, str]) -> SesSettings | None:
    """Return SES settings, None when disabled, or raise when enabled but incomplete."""
    if env.get("SES_ENABLED", "").strip() != "1":
        return None
    region = env.get("SES_REGION", "").strip()
    account = env.get("SES_EXPECTED_ACCOUNT_ID", "").strip()
    configuration_set = env.get("SES_CONFIGURATION_SET", "").strip()
    if not _REGION.fullmatch(region):
        raise ValueError("SES_REGION must be an explicit AWS region")
    if not _ACCOUNT.fullmatch(account):
        raise ValueError("SES_EXPECTED_ACCOUNT_ID must be a 12-digit AWS account ID")
    if not _RESOURCE_NAME.fullmatch(configuration_set):
        raise ValueError("SES_CONFIGURATION_SET must be a valid configuration set name")
    connect_timeout = _bounded_int(env, "SES_CONNECT_TIMEOUT_SECONDS", 5, 1, 10)
    read_timeout = _bounded_int(env, "SES_READ_TIMEOUT_SECONDS", 10, 1, 14)
    if connect_timeout + read_timeout >= 20:
        raise ValueError("SES timeouts must total less than the 20-second outbox send limit")
    return SesSettings(
        region=region,
        expected_account_id=account,
        configuration_set=configuration_set,
        connect_timeout=connect_timeout,
        read_timeout=read_timeout,
        max_concurrency=_bounded_int(env, "SES_MAX_CONCURRENCY", 4, 1, 32),
    )


def build_send_client(settings: SesSettings, *, endpoint_url: str | None = None) -> Any:
    """SES v2 client for submission: one wire attempt, explicit deadlines."""
    return boto3.session.Session(region_name=settings.region).client(
        "sesv2",
        endpoint_url=endpoint_url,
        config=Config(
            retries={"mode": "standard", "total_max_attempts": 1},
            connect_timeout=settings.connect_timeout,
            read_timeout=settings.read_timeout,
        ),
    )


def build_admin_clients(settings: SesSettings) -> tuple[Any, Any]:
    """Separate SES v2 and STS clients for read-only readiness checks."""
    session = boto3.session.Session(region_name=settings.region)
    config = Config(
        retries={"mode": "standard", "max_attempts": 3},
        connect_timeout=settings.connect_timeout,
        read_timeout=settings.read_timeout,
    )
    return session.client("sesv2", config=config), session.client("sts", config=config)


def classify_send_error(exc: Exception) -> SubmissionStatus:
    """Map an SDK failure to a submission status. Unclear cases stay UNKNOWN_OUTCOME."""
    if isinstance(exc, ClientError):
        error = exc.response.get("Error", {})
        code = error.get("Code", "")
        http_status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        if code in _RATE_LIMITED_CODES:
            return SubmissionStatus.RATE_LIMITED
        if code in _ACCOUNT_CODES:
            return SubmissionStatus.TEMPORARY_FAILURE
        if code in _PERMANENT_CODES:
            return SubmissionStatus.PERMANENT_FAILURE
        if isinstance(http_status, int) and 400 <= http_status < 500:
            return SubmissionStatus.TEMPORARY_FAILURE
        return SubmissionStatus.UNKNOWN
    if isinstance(exc, ParamValidationError):
        return SubmissionStatus.PERMANENT_FAILURE
    if isinstance(exc, _NOT_SENT_ERRORS) or isinstance(exc, _CREDENTIAL_ERRORS):
        return SubmissionStatus.TEMPORARY_FAILURE
    return SubmissionStatus.UNKNOWN


class SesEmailDeliveryProvider:
    name = "ses"

    def __init__(self, settings: SesSettings, *, client: Any | None = None):
        self.settings = settings
        self._client = client if client is not None else build_send_client(settings)
        self._slots = asyncio.Semaphore(settings.max_concurrency)
        self._gap = 0.0  # seconds between two submissions
        self._next = 0.0
        self._pace = asyncio.Lock()

    def set_send_rate(self, per_second: float) -> None:
        """Space submissions to stay under the account's SES send rate."""
        self._gap = 1 / per_second if per_second > 0 else 0.0

    async def _wait_turn(self) -> None:
        async with self._pace:
            wait = self._next - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._next = time.monotonic() + self._gap

    def build_request(self, message: EmailSubmission) -> dict[str, Any]:
        content: dict[str, Any] = {
            "Subject": {"Data": message.subject, "Charset": "UTF-8"},
            "Body": {"Text": {"Data": message.body_text, "Charset": "UTF-8"}},
        }
        if message.body_html is not None:
            content["Body"]["Html"] = {"Data": message.body_html, "Charset": "UTF-8"}
        name = (message.sender_name or "").strip()
        sender = (
            formataddr((name, message.sender), charset="utf-8")
            if name and len(name) <= 150 and not _UNSAFE_DISPLAY.search(name) else message.sender
        )
        request: dict[str, Any] = {
            "FromEmailAddress": sender,
            "Destination": {"ToAddresses": [message.destination]},
            "Content": {"Simple": content},
            "ConfigurationSetName": self.settings.configuration_set,
            "TenantName": message.provider_tenant,
            "EmailTags": [{"Name": CORRELATION_TAG, "Value": message.attempt_id}],
        }
        if message.reply_to:
            request["ReplyToAddresses"] = [message.reply_to]
        return request

    @staticmethod
    def _valid(message: EmailSubmission) -> bool:
        return (
            bool(message.sender and message.destination and message.subject and message.body_text)
            and "," not in message.destination
            and message.provider_tenant is not None
            and _RESOURCE_NAME.fullmatch(message.provider_tenant) is not None
            and _TAG_VALUE.fullmatch(message.attempt_id or "") is not None
        )

    async def submit(self, message: EmailSubmission) -> SubmissionResult:
        if not self._valid(message):
            return SubmissionResult(SubmissionStatus.PERMANENT_FAILURE)
        request = self.build_request(message)
        async with self._slots:
            await self._wait_turn()
            try:
                response = await asyncio.to_thread(self._client.send_email, **request)
            except Exception as exc:  # noqa: BLE001 - every failure is classified, none re-sent
                status = classify_send_error(exc)
                halt = status == SubmissionStatus.RATE_LIMITED or (
                    isinstance(exc, ClientError) and exc.response.get("Error", {}).get("Code") in _ACCOUNT_CODES
                )
                return SubmissionResult(status, halt_pass=halt)
        message_id = response.get("MessageId") if isinstance(response, dict) else None
        if not isinstance(message_id, str) or not message_id:
            return SubmissionResult(SubmissionStatus.UNKNOWN)
        return SubmissionResult(SubmissionStatus.ACCEPTED, message_id=message_id)


async def check_readiness(settings: SesSettings, *, ses_client: Any, sts_client: Any) -> SesReadiness:
    """Read-only account checks: caller identity and SES sending state."""
    try:
        identity = await asyncio.to_thread(sts_client.get_caller_identity)
        account = await asyncio.to_thread(ses_client.get_account)
    except Exception:  # noqa: BLE001
        raise SesUnavailableError("SES readiness check failed") from None
    quota = account.get("SendQuota", {})
    return SesReadiness(
        account_matches=identity.get("Account") == settings.expected_account_id,
        production_access=bool(account.get("ProductionAccessEnabled")),
        sending_enabled=bool(account.get("SendingEnabled")),
        max_24_hour_send=float(quota.get("Max24HourSend", 0)),
        max_send_rate=float(quota.get("MaxSendRate", 0)),
        sent_last_24_hours=float(quota.get("SentLast24Hours", 0)),
    )
