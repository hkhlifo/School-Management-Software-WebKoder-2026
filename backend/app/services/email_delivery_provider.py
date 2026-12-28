"""Provider-independent email submission and delivery evidence."""

from dataclasses import dataclass, field
from enum import StrEnum
import os
from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import config

SIMULATION_DATABASE_MARKER = "sms:notification-outbox:synthetic-only"


class SubmissionStatus(StrEnum):
    ACCEPTED = "ACCEPTED_BY_PROVIDER"
    TEMPORARY_FAILURE = "TEMPORARY_FAILURE"
    PERMANENT_FAILURE = "PERMANENT_FAILURE"
    RATE_LIMITED = "RATE_LIMITED"
    UNKNOWN = "UNKNOWN_OUTCOME"


class DeliveryEvent(StrEnum):
    DELIVERED = "DELIVERED"
    BOUNCE = "PERMANENT_BOUNCE"
    COMPLAINT = "COMPLAINT"


@dataclass(frozen=True)
class EmailSubmission:
    school_id: str
    notification_id: str
    attempt_id: str
    sender: str = field(repr=False)
    destination: str = field(repr=False)
    subject: str = field(repr=False)
    body_text: str = field(repr=False)
    reply_to: str | None = field(default=None, repr=False)
    body_html: str | None = field(default=None, repr=False)
    sender_name: str | None = field(default=None, repr=False)
    provider_tenant: str | None = None


@dataclass(frozen=True)
class SubmissionResult:
    status: SubmissionStatus
    message_id: str | None = None
    retry_after_seconds: int = 0
    simulated_event: DeliveryEvent | None = None
    # The provider is throttled or interrupted for every message: stop the current pass.
    halt_pass: bool = False


class EmailDeliveryProvider(Protocol):
    name: str

    async def submit(self, message: EmailSubmission) -> SubmissionResult:
        ...


def require_configured_provider(provider: EmailDeliveryProvider | None, database: str | None) -> None:
    environment = os.environ.get("ENVIRONMENT", "").strip().lower()
    if (
        config.IS_PRODUCTION
        or environment not in {"dev", "development", "local", "test", "testing"}
        or not database
        or provider is None
    ):
        raise RuntimeError("Email outbox provider unavailable")


async def validate_provider_database(session: AsyncSession, database: str) -> None:
    row = (
        await session.execute(text(
            "SELECT datname, shobj_description(oid, 'pg_database') AS marker, "
            "pg_has_role(datdba, 'USAGE') AS owns_database "
            "FROM pg_catalog.pg_database WHERE datname = current_database()"
        ))
    ).one()
    if row.datname != database or row.marker != SIMULATION_DATABASE_MARKER or row.owns_database:
        raise RuntimeError("A marked, disposable simulation database is required")
