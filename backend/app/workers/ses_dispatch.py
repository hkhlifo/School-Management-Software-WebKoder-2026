"""Live SES dispatch loop for school email.

Each pass:
  1. applies authenticated SES events from SES_EVENTS_QUEUE_URL (SNS to SQS, signatures kept);
  2. with SES_LIVE_SENDING=1, turns each school's events into messages and sends what is due,
     inside the account quota, the account send rate and the school's own daily limit;
  3. about once an hour, checks sender domains again.
Schools are listed explicitly in SES_DISPATCH_SCHOOLS as {"<tenant uuid>": "<school id>"}; each
runs in its own tenant context, and in production under that school's worker principal. Event
ingestion continues while sending is paused. SIGTERM finishes the current email, then stops.

    python -m app.workers.ses_dispatch            # loop
    python -m app.workers.ses_dispatch --once     # single pass
    python -m app.workers.ses_dispatch --health   # exit 0 while the loop is alive
"""

import argparse
import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import re
import signal
import socket
import sys
import tempfile
import time
from uuid import UUID

import boto3

from app.core import config
from app.core.safe_errors import safe_error
from app.core.tenant_context import bind_tenant_context, reset_tenant_context
from app.db.principal_sessions import principal_routing_enabled
from app.services.notification_outbox_processor import NotificationOutboxProcessor, live_ses_sending
from app.services.ses_event_service import SesEventIntake, load_event_settings
from app.services.ses_provider import (
    SesEmailDeliveryProvider,
    SesReadiness,
    SesUnavailableError,
    build_admin_clients,
    check_readiness,
    load_ses_settings,
)
from app.services.ses_sender_service import PublicDnsResolver, SesProvisioner
from app.services.sns_verification import SnsVerificationError

logger = logging.getLogger("app.workers.ses_dispatch")

SENDER_CHECK_SECONDS = 3600
# One school's batch can take minutes when SES is slow, so the heartbeat may be this old.
HEARTBEAT_MAX_AGE_SECONDS = 900


@dataclass
class PassReport:
    """What one pass did. Counts only, so it is safe to log and to publish as metrics."""

    failures: int = 0
    events: int = 0
    claimed: int = 0
    held: int = 0
    oldest_due_seconds: int = 0
    quota_used_percent: float = 0.0


async def dispatch_budget(
    settings, *, ses_client, sts_client, allow_sandbox: bool, on_ready: Callable[[SesReadiness], None] | None = None,
) -> int:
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
    if on_ready is not None:
        on_ready(readiness)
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


async def _guarded(report: PassReport, name: str, action: Awaitable, school: str = "-"):
    """Run one step. A failure is logged and counted, and never stops the other steps or schools."""
    try:
        return await action
    except Exception as exc:  # noqa: BLE001
        report.failures += 1
        logger.error("Worker step failed step=%s school=%s error=%s", name, school, safe_error(exc))
        return None


async def run_once(
    provider: SesEmailDeliveryProvider, schools: dict[UUID, str], report: PassReport, *, batch: int, budget: int,
    provisioner: SesProvisioner, sender_checks: dict[str, float], stop: Callable[[], bool] = lambda: False,
) -> bool:
    """One pass over the schools. Claims never exceed budget, the remaining daily quota.

    Returns True when a school made progress, so more work may be waiting.
    """
    from app.db.session import AsyncSessionLocal

    more = False
    for tenant, school in schools.items():
        if stop():
            break
        context = bind_tenant_context(tenant, school)
        try:
            processor = NotificationOutboxProcessor(
                AsyncSessionLocal, school_id=school, worker_id=f"ses-{socket.gethostname()}-{os.getpid()}"[:128],
                provider=provider,
            )
            if time.monotonic() >= sender_checks.get(school, 0.0):
                sender_checks[school] = time.monotonic() + SENDER_CHECK_SECONDS
                await _guarded(
                    report, "sender-check", processor.recheck_senders(provisioner, PublicDnsResolver()), school,
                )
            more = bool(await _guarded(report, "produce", processor.produce(), school)) or more
            if budget > 0:
                limit = min(batch, budget)
                claimed = await _guarded(report, "dispatch", processor.run(limit=limit, stop=stop), school) or 0
                budget -= claimed
                more = more or claimed == limit
                report.claimed += claimed
                report.held += processor.held
                report.oldest_due_seconds = max(report.oldest_due_seconds, processor.oldest_due_seconds)
        finally:
            reset_tenant_context(context)
            beat()
    return more


async def drain_events(
    intake: SesEventIntake, sqs, queue_url: str, *, batches: int = 20, stop: Callable[[], bool] = lambda: False,
) -> dict[str, int]:
    """Apply queued SNS envelopes. Unverifiable or failing messages stay queued and reach the DLQ."""
    counts: dict[str, int] = {}

    async def apply(message) -> str:
        try:
            outcome = await intake.handle(message["Body"].encode())
        except SnsVerificationError as exc:
            logger.warning("Queued SNS message rejected reason=%s", exc)
            return "UNVERIFIED"
        except Exception as exc:
            logger.error("SES event intake failed error=%s", safe_error(exc))
            return "FAILED"
        await asyncio.to_thread(sqs.delete_message, QueueUrl=queue_url, ReceiptHandle=message["ReceiptHandle"])
        return outcome

    for _ in range(batches):
        if stop():
            break
        response = await asyncio.to_thread(
            sqs.receive_message, QueueUrl=queue_url, MaxNumberOfMessages=10, WaitTimeSeconds=1,
        )
        messages = response.get("Messages", [])
        if not messages:
            break
        for outcome in await asyncio.gather(*(apply(message) for message in messages)):
            counts[outcome] = counts.get(outcome, 0) + 1
    return counts


def _heartbeat_path() -> Path:
    configured = os.environ.get("SES_WORKER_HEARTBEAT_FILE", "").strip()
    return Path(configured) if configured else Path(tempfile.gettempdir()) / "webkoder-ses-worker.heartbeat"


def beat() -> None:
    """Show that the loop is alive. Failures inside it are reported by the log and the metrics."""
    try:
        _heartbeat_path().touch()
    except OSError as exc:
        logger.warning("Heartbeat not written error=%s", type(exc).__name__)


def is_alive() -> bool:
    try:
        return time.time() - _heartbeat_path().stat().st_mtime <= HEARTBEAT_MAX_AGE_SECONDS + _interval()
    except OSError:
        return False


def _interval() -> int:
    return min(max(int(os.environ.get("SES_DISPATCH_INTERVAL_SECONDS", "30")), 5), 3600)


async def publish_metrics(cloudwatch, namespace: str, report: PassReport) -> None:
    """Counts for the alarms in app.cli.provision_ses_infrastructure. No school or person is named."""
    values = (
        ("WorkerHeartbeat", 1, "Count"),
        ("WorkerFailures", report.failures, "Count"),
        ("EmailsClaimed", report.claimed, "Count"),
        ("EmailsHeld", report.held, "Count"),
        ("OldestDueEmail", report.oldest_due_seconds, "Seconds"),
        ("QuotaUsed", report.quota_used_percent, "Percent"),
    )
    try:
        await asyncio.to_thread(
            cloudwatch.put_metric_data, Namespace=namespace,
            MetricData=[{"MetricName": name, "Value": value, "Unit": unit} for name, value, unit in values],
        )
    except Exception as exc:  # noqa: BLE001 - monitoring must not stop dispatch
        logger.warning("Metrics not published error=%s", type(exc).__name__)


def _stop_on_signal(stop: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()
    for name in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(name, stop.set)
        except NotImplementedError:  # Windows development machines
            signal.signal(name, lambda *_: loop.call_soon_threadsafe(stop.set))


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
    if live and config.IS_PRODUCTION and not principal_routing_enabled():
        raise SystemExit("Live sending in production needs DATABASE_PRINCIPAL_ROUTING=1")
    aws = boto3.session.Session(region_name=settings.region)
    intake = SesEventIntake(event_settings) if queue_url else None
    sqs = aws.client("sqs") if queue_url else None
    schools = load_schools(os.environ.get("SES_DISPATCH_SCHOOLS", "")) if live else {}
    ses_admin, sts = build_admin_clients(settings) if live else (None, None)
    provisioner = SesProvisioner(settings, ses_admin) if live else None
    allow_sandbox = os.environ.get("SES_ALLOW_SANDBOX", "").strip() == "1"
    batch = min(max(int(os.environ.get("SES_DISPATCH_BATCH_SIZE", "20")), 1), 100)
    interval = _interval()
    namespace = os.environ.get("SES_METRICS_NAMESPACE", "").strip()
    cloudwatch = aws.client("cloudwatch") if namespace else None
    sender_checks: dict[str, float] = {}
    stop = asyncio.Event()
    _stop_on_signal(stop)
    logger.info("SES worker started live=%s schools=%s events=%s", live, len(schools), intake is not None)

    while not stop.is_set():
        report, more = PassReport(), False
        beat()

        def on_ready(readiness: SesReadiness) -> None:
            provider.set_send_rate(readiness.max_send_rate)
            if readiness.max_24_hour_send > 0:
                report.quota_used_percent = 100 * readiness.sent_last_24_hours / readiness.max_24_hour_send

        if intake is not None:
            counts = await _guarded(
                report, "events", drain_events(intake, sqs, queue_url, stop=stop.is_set),
            ) or {}
            report.events = sum(counts.values())
            report.failures += counts.get("FAILED", 0) + counts.get("UNVERIFIED", 0)
            if counts:
                logger.info("SES events pass counts=%s", counts)
        if live and not stop.is_set():
            budget = await _guarded(report, "budget", dispatch_budget(
                settings, ses_client=ses_admin, sts_client=sts, allow_sandbox=allow_sandbox, on_ready=on_ready,
            )) or 0
            more = await run_once(
                provider, schools, report, batch=batch, budget=budget, provisioner=provisioner,
                sender_checks=sender_checks, stop=stop.is_set,
            )
        if report.claimed or report.failures or report.held:
            logger.info("SES dispatch pass %s", report)
        if cloudwatch is not None:
            await publish_metrics(cloudwatch, namespace, report)
        if once:
            if report.failures:
                raise SystemExit(f"The pass had {report.failures} failure(s). See the log.")
            return
        # With more work waiting, pause one second only: SES allows one account check per second.
        busy = more or report.events >= 200
        with suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=1 if busy else interval)
    logger.info("SES worker stopped")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--health", action="store_true", help="Exit 0 when the running worker is alive")
    args = parser.parse_args()
    if args.health:
        sys.exit(0 if is_alive() else 1)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(main_async(args.once))


if __name__ == "__main__":
    main()
