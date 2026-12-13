"""Run the notification simulation worker and Beat as separate processes."""

import asyncio
from datetime import datetime, timezone
import logging
import os
from time import monotonic
from uuid import uuid4

from celery import Celery
from kombu import Queue
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from sqlalchemy.exc import OperationalError

from app.workers.settings import QUEUE, WorkerSettings, load_settings

logger = logging.getLogger(__name__)
TASK_PREFIX = "notifications.simulation"


def create_app(settings: WorkerSettings | None) -> Celery:
    worker = Celery(TASK_PREFIX, broker=settings.broker_url if settings else "memory://")
    schedule = {}
    if settings:
        for task, interval in settings.intervals.items():
            for tenant, school in settings.schools.items():
                schedule[f"{task}-{tenant}"] = {
                    "task": f"{TASK_PREFIX}.{task}",
                    "schedule": interval,
                    "args": (str(tenant), school),
                    "options": {"expires": max(interval, 60)},
                }
    worker.conf.update(
        accept_content=["json"],
        task_serializer="json",
        task_default_queue=QUEUE,
        task_queues=(Queue(QUEUE),),
        task_create_missing_queues=False,
        task_ignore_result=True,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        task_time_limit=240,
        task_soft_time_limit=210,
        worker_prefetch_multiplier=1,
        worker_enable_remote_control=False,
        broker_connection_timeout=5,
        broker_transport_options={"visibility_timeout": 900},
        beat_schedule=schedule,
    )

    def execute(job, task: str, tenant: str, school: str) -> None:
        if settings is None:
            raise RuntimeError("Notification scheduling is disabled")
        settings.school_for(tenant, school)
        from app.workers.notification_tasks import run_tick

        started = monotonic()
        try:
            counts = asyncio.run(run_tick(settings, task, tenant, school, job.request.id or str(uuid4())))
        except (OperationalError, RedisConnectionError, RedisTimeoutError, TimeoutError) as exc:
            logger.warning("Notification tick delayed task=%s school=%s error=%s", task, school, type(exc).__name__)
            raise job.retry(
                exc=RuntimeError("Notification infrastructure temporarily unavailable"),
                countdown=10 * (2 ** job.request.retries),
                max_retries=2,
            ) from None
        except Exception as exc:
            logger.error("Notification tick failed task=%s school=%s error=%s", task, school, type(exc).__name__)
            raise RuntimeError("Notification tick failed") from None
        logger.info(
            "Notification tick completed task=%s school=%s completed_at=%s duration_ms=%d counts=%s",
            task, school, datetime.now(timezone.utc).isoformat(), (monotonic() - started) * 1000, counts,
        )

    @worker.task(name=f"{TASK_PREFIX}.outbox", bind=True, shared=False)
    def outbox(job, tenant_id: str, school_id: str) -> None:
        execute(job, "outbox", tenant_id, school_id)

    @worker.task(name=f"{TASK_PREFIX}.reminders", bind=True, shared=False)
    def reminders(job, tenant_id: str, school_id: str) -> None:
        execute(job, "reminders", tenant_id, school_id)

    @worker.task(name=f"{TASK_PREFIX}.bulk", bind=True, shared=False)
    def bulk(job, tenant_id: str, school_id: str) -> None:
        execute(job, "bulk", tenant_id, school_id)

    @worker.task(name=f"{TASK_PREFIX}.fee_reminders", bind=True, shared=False)
    def fee_reminders(job, tenant_id: str, school_id: str) -> None:
        execute(job, "fee_reminders", tenant_id, school_id)

    return worker


app = create_app(load_settings(os.environ))
