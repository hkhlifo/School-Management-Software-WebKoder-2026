"""Live SES dispatch loop for verification invitations and reminders (Component 03E).

Each pass first drains authenticated SES events from SES_EVENTS_QUEUE_URL (SNS to SQS,
signatures kept), then, only when SES_LIVE_SENDING=1, dispatches due invitations and
reminders. Schools are listed explicitly in SES_DISPATCH_SCHOOLS as
{"<tenant uuid>": "<school id>"}; each runs in its own tenant context, and in production
under that school's worker principal. Event ingestion continues while sending is paused.

    python -m app.workers.ses_dispatch            # loop
    python -m app.workers.ses_dispatch --once     # single pass
"""

import argparse
import asyncio
import json
import logging
import os
import re
import socket
from uuid import UUID

import boto3

from app.core.tenant_context import bind_tenant_context, reset_tenant_context
from app.services.notification_outbox_processor import NotificationOutboxProcessor, live_ses_sending
from app.services.ses_event_service import SesEventIntake, load_event_settings
from app.services.ses_provider import (
    SesEmailDeliveryProvider,
    SesUnavailableError,
    build_admin_clients,
    check_readiness,
    load_ses_settings,
)
from app.services.sns_verification import SnsVerificationError

logger = logging.getLogger("app.workers.ses_dispatch")


async def dispatch_budget(settings, *, ses_client, sts_client, allow_sandbox: bool) -> int:
    """How many messages this pass may claim: the remaining SES 24-hour quota, or 0 to skip.

    Dispatch runs only from the expected account, with sending enabled and production access.
    In the sandbox SES rejects unverified recipients and the invitation fails permanently.
    SES_ALLOW_SANDBOX=1 permits sandbox testing with verified recipients only.
    """
    try:
        readiness = await check_readiness(settings, ses_client=ses_client, sts_client=sts_client)
    except SesUnavailableError:
        logger.warning("SES dispatch skipped: readiness check failed")
        return 0
    if not (readiness.ready and (readiness.production_access or allow_sandbox)):
        logger.warning(
            "SES dispatch skipped: account_matches=%s sending_enabled=%s production_access=%s",
            readiness.account_matches, readiness.sending_enabled, readiness.production_access,
        )
        return 0
    remaining = int(readiness.max_24_hour_send - readiness.sent_last_24_hours)
    if remaining < 1:
        logger.warning("SES dispatch skipped: 24-hour sending quota used")
        return 0
    return remaining


def load_schools(raw: str) -> dict[UUID, str]:
    try:
        data = json.loads(raw or "{}")
        schools = {UUID(tenant): school for tenant, school in data.items()}
    except (ValueError, TypeError, AttributeError):
        raise ValueError("SES_DISPATCH_SCHOOLS must map tenant UUIDs to school IDs") from None
    if not schools or any(not isinstance(s, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", s) for s in schools.values()):
        raise ValueError("SES_DISPATCH_SCHOOLS must map tenant UUIDs to school IDs")
    if len(set(schools.values())) != len(schools):
        raise ValueError("SES_DISPATCH_SCHOOLS must not repeat a school")
    return schools


async def run_once(
    provider: SesEmailDeliveryProvider, schools: dict[UUID, str], *, batch: int, budget: int,
) -> dict[str, int]:
    """One pass over the schools. Claims never exceed budget, the remaining daily quota."""
    from app.db.session import AsyncSessionLocal

    counts: dict[str, int] = {}
    for tenant, school in schools.items():
        if budget < 1:
            break
        context = bind_tenant_context(tenant, school)
        try:
            processor = NotificationOutboxProcessor(
                AsyncSessionLocal, school_id=school, worker_id=f"ses-{socket.gethostname()}-{os.getpid()}",
                provider=provider,
            )
            counts[school] = await processor.run(limit=min(batch, budget))
            budget -= counts[school]
        except Exception as exc:  # one school's failure must not stop the others
            logger.error("SES dispatch failed school=%s error=%s", school, type(exc).__name__)
            counts[school] = -1
        finally:
            reset_tenant_context(context)
    return counts


async def drain_events(intake: SesEventIntake, sqs, queue_url: str, *, batches: int = 5) -> dict[str, int]:
    """Apply queued SNS envelopes. Unverifiable or failing messages stay queued and reach the DLQ."""
    counts: dict[str, int] = {}
    for _ in range(batches):
        response = await asyncio.to_thread(
            sqs.receive_message, QueueUrl=queue_url, MaxNumberOfMessages=10, WaitTimeSeconds=1,
        )
        messages = response.get("Messages", [])
        if not messages:
            break
        for message in messages:
            try:
                outcome = await intake.handle(message["Body"].encode())
            except SnsVerificationError as exc:
                logger.warning("Queued SNS message rejected reason=%s", exc)
                continue
            except Exception as exc:
                logger.error("SES event intake failed error=%s", type(exc).__name__)
                continue
            await asyncio.to_thread(sqs.delete_message, QueueUrl=queue_url, ReceiptHandle=message["ReceiptHandle"])
            counts[outcome] = counts.get(outcome, 0) + 1
    return counts


async def main_async(once: bool) -> None:
    settings = load_ses_settings(os.environ)
    if settings is None:
        raise SystemExit("SES is disabled (SES_ENABLED != 1)")
    provider = SesEmailDeliveryProvider(settings)
    live = live_ses_sending(provider)
    queue_url = os.environ.get("SES_EVENTS_QUEUE_URL", "").strip()
    event_settings = load_event_settings(os.environ, settings)
    if queue_url and (event_settings is None or not re.fullmatch(
        rf"https://sqs\.{settings.region}\.amazonaws\.com/{settings.expected_account_id}/[A-Za-z0-9_-]{{1,80}}",
        queue_url,
    )):
        raise SystemExit("SES_EVENTS_QUEUE_URL must be an SQS queue in the SES account and region")
    if not live and not queue_url:
        raise SystemExit("Nothing to do: set SES_LIVE_SENDING=1 and/or SES_EVENTS_QUEUE_URL")
    intake = SesEventIntake(event_settings) if queue_url else None
    sqs = boto3.session.Session(region_name=settings.region).client("sqs") if queue_url else None
    schools = load_schools(os.environ.get("SES_DISPATCH_SCHOOLS", "")) if live else {}
    ses_admin, sts = build_admin_clients(settings) if live else (None, None)
    allow_sandbox = os.environ.get("SES_ALLOW_SANDBOX", "").strip() == "1"
    batch = min(max(int(os.environ.get("SES_DISPATCH_BATCH_SIZE", "20")), 1), 100)
    interval = min(max(int(os.environ.get("SES_DISPATCH_INTERVAL_SECONDS", "30")), 5), 3600)
    while True:
        if intake is not None:
            logger.info("SES events pass counts=%s", await drain_events(intake, sqs, queue_url))
        budget = await dispatch_budget(
            settings, ses_client=ses_admin, sts_client=sts, allow_sandbox=allow_sandbox,
        ) if live else 0
        if budget:
            logger.info("SES dispatch pass counts=%s", await run_once(provider, schools, batch=batch, budget=budget))
        if once:
            return
        await asyncio.sleep(interval)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--once", action="store_true")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(main_async(parser.parse_args().once))


if __name__ == "__main__":
    main()
