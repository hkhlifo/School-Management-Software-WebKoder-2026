"""Configuration for disposable notification scheduler runs."""

from dataclasses import dataclass, field
import json
import re
from collections.abc import Mapping
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

TASK_INTERVALS = {"outbox": 60, "reminders": 300, "bulk": 300}
QUEUE = "notification-simulation"


def _integer(env: Mapping[str, str], name: str, default: int, lower: int, upper: int) -> int:
    try:
        value = int(env.get(name, str(default)))
    except ValueError:
        raise ValueError(f"{name} must be an integer") from None
    if not lower <= value <= upper:
        raise ValueError(f"{name} must be between {lower} and {upper}")
    return value


@dataclass(frozen=True)
class WorkerSettings:
    database: str
    database_url: URL = field(repr=False)
    broker_url: str = field(repr=False)
    schools: dict[UUID, str]
    intervals: dict[str, int]
    batch_size: int
    bulk_jobs_per_tick: int
    fee_reminder_day: int | None = None
    push_enabled: bool = False

    def school_for(self, tenant_id: str, school_id: str) -> UUID:
        try:
            tenant_uuid = UUID(tenant_id)
        except (ValueError, TypeError, AttributeError):
            raise ValueError("Invalid scheduled tenant identity") from None
        if not school_id or self.schools.get(tenant_uuid) != school_id:
            raise ValueError("School is outside the notification simulation registry")
        return tenant_uuid


def load_settings(env: Mapping[str, str]) -> WorkerSettings | None:
    if env.get("NOTIFICATION_SCHEDULER_ENABLED") != "1":
        return None
    if env.get("ENVIRONMENT", "").strip().lower() not in {"dev", "development", "local", "test", "testing"}:
        raise ValueError("Notification scheduling requires a local or test environment")
    database = env.get("NOTIFICATION_SIMULATION_DATABASE", "")
    try:
        database_url = make_url(env.get("DATABASE_URL", ""))
    except ArgumentError:
        raise ValueError("A simulation DATABASE_URL is required") from None
    if (
        not database
        or database_url.database != database
        or database_url.drivername not in {"postgres", "postgresql", "postgresql+asyncpg"}
        or not database_url.username
    ):
        raise ValueError("DATABASE_URL must name the configured PostgreSQL simulation database")

    broker = env.get("NOTIFICATION_BROKER_URL", "")
    try:
        broker_url = urlsplit(broker)
        port = broker_url.port
    except ValueError:
        raise ValueError("A dedicated Redis broker URL is required") from None
    if (
        broker_url.scheme not in {"redis", "rediss"}
        or not broker_url.hostname
        or not re.fullmatch(r"/[1-9][0-9]*", broker_url.path)
        or broker_url.query
        or broker_url.fragment
    ):
        raise ValueError("Use a dedicated Redis broker with an explicit nonzero database number")
    app_redis = urlsplit(env.get("REDIS_URL") or "redis://localhost:6379/0")
    broker_location = (broker_url.hostname, port or 6379, broker_url.path)
    app_location = (app_redis.hostname, app_redis.port or 6379, app_redis.path or "/0")
    if broker_location == app_location:
        raise ValueError("The notification broker must have a separate Redis database")

    try:
        raw_schools = json.loads(env.get("NOTIFICATION_SIMULATION_SCHOOLS", "{}"))
        if not isinstance(raw_schools, dict):
            raise ValueError
        schools = {UUID(tenant): school for tenant, school in raw_schools.items()}
        if len(schools) != len(raw_schools) or not schools:
            raise ValueError
        if any(not isinstance(school, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", school) for school in schools.values()):
            raise ValueError
        if len(set(schools.values())) != len(schools):
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Configure a registry of distinct tenant UUIDs and synthetic school IDs") from None

    intervals = {
        task: _integer(env, f"NOTIFICATION_{task.upper()}_INTERVAL_SECONDS", seconds, 1, 86400)
        for task, seconds in TASK_INTERVALS.items()
    }
    fee_reminder_day = None
    if env.get("NOTIFICATION_FEE_REMINDERS_ENABLED") == "1":
        fee_reminder_day = _integer(env, "NOTIFICATION_FEE_REMINDER_DAY", 1, 1, 28)
        intervals["fee_reminders"] = _integer(env, "NOTIFICATION_FEE_REMINDERS_INTERVAL_SECONDS", 300, 1, 86400)

    return WorkerSettings(
        database=database,
        database_url=database_url.set(drivername="postgresql+asyncpg"),
        broker_url=broker,
        schools=schools,
        intervals=intervals,
        batch_size=_integer(env, "NOTIFICATION_WORKER_BATCH_SIZE", 20, 1, 100),
        bulk_jobs_per_tick=_integer(env, "NOTIFICATION_BULK_JOBS_PER_TICK", 3, 1, 20),
        fee_reminder_day=fee_reminder_day,
        push_enabled=env.get("NOTIFICATION_PUSH_SIMULATION_ENABLED") == "1",
    )
