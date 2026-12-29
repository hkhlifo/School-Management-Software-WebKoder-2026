"""Tenant-scoped implementations for individual scheduler ticks."""

from datetime import datetime, timezone
from uuid import UUID, uuid4

from redis.asyncio import Redis
from redis.exceptions import WatchError
from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.tenant_context import bind_tenant_context, reset_tenant_context
from app.db.principal_sessions import principal_routing_enabled
from app.db.runtime_security import inspect_runtime_db_role
from app.db.session import apply_pg_tenant_gucs
from app.models.email_verification import (
    BulkJobItemStatus,
    BulkJobStatus,
    EmailVerificationBulkJob,
    EmailVerificationBulkJobItem,
    EmailVerificationInvitation,
    InvitationStatus,
)
from app.models.notifications import NotificationOutbox, OutboxStatus
from app.models.school import School
from app.models.tenant import Tenant, TenantStatus
from app.services.attendance_absence_notifications import ATTENDANCE_ABSENCE, process_absences
from app.services.bulk_email_verification_service import (
    BulkEmailVerificationService,
    SchoolEmailVerificationConfig,
)
from app.services.email_delivery_provider import SubmissionStatus, validate_provider_database
from app.services.mock_email_provider import MockEmailProvider
from app.services.notification_outbox_processor import INVITATION, REMINDER, NotificationOutboxProcessor
from app.services.payment_confirmation_notifications import PAYMENT_CONFIRMATION, process_payment_confirmations
from app.services.push_notifications import process_push_simulations
from app.services.school_emails import process_fanouts, process_fee_scan
from app.services.verification_reminder_service import VerificationReminderService
from app.workers.fee_reminders import process_monthly_fee_reminder_page
from app.workers.settings import WorkerSettings


async def _validate_scope(session, database: str, tenant: UUID, school: str) -> None:
    await validate_provider_database(session, database)
    if not (await inspect_runtime_db_role(await session.connection())).is_compliant:
        raise RuntimeError("A restricted simulation database role is required")
    await apply_pg_tenant_gucs(session, tenant, school)
    mapped_school = await session.scalar(
        select(Tenant.id)
        .join(School, School.id == Tenant.school_id)
        .where(Tenant.id == tenant, School.id == school, School.is_active.is_(True),
               Tenant.status.in_([TenantStatus.ACTIVE.value, TenantStatus.GRACE_PERIOD.value]))
    )
    if mapped_school != tenant:
        raise ValueError("A matching active simulation school is required")
    session.info["tenant_school_id"] = school


async def _lock_producer(session, task: str, school: str) -> bool:
    return bool(await session.scalar(
        text("SELECT pg_try_advisory_xact_lock(hashtextextended(:name, 0))"),
        {"name": f"notification-simulation:{task}:{school}"},
    ))


def _recoverable_jobs(school: str, limit: int, now: datetime):
    job = EmailVerificationBulkJob
    item = EmailVerificationBulkJobItem
    invitation = EmailVerificationInvitation
    delayed = select(invitation.id).where(
        invitation.school_id == school,
        invitation.bulk_job_id == item.bulk_job_id,
        invitation.guardian_profile_id == item.guardian_profile_id,
        invitation.status == InvitationStatus.DEFERRED.value,
        invitation.deferred_until > now,
    ).correlate(item).exists()
    has_work = select(item.id).where(
        item.school_id == school,
        item.bulk_job_id == job.id,
        or_(
            item.status.in_([BulkJobItemStatus.PENDING.value, BulkJobItemStatus.PROCESSING.value]),
            (item.status == BulkJobItemStatus.DEFERRED.value) & ~delayed,
        ),
    ).correlate(job).exists()
    return (
        select(job.id)
        .where(job.school_id == school, job.status.in_([BulkJobStatus.PENDING.value, BulkJobStatus.PROCESSING.value]), has_work)
        .order_by(job.updated_at, job.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )


async def _bulk(session, settings: WorkerSettings, school: str) -> dict[str, int]:
    if not await _lock_producer(session, "bulk", school):
        return {"busy": 1}
    config = await SchoolEmailVerificationConfig.resolve(session, school)
    if not config.bulk_verification_enabled:
        return {"processed": 0}
    job_ids = (await session.scalars(
        _recoverable_jobs(school, settings.bulk_jobs_per_tick, datetime.now(timezone.utc))
    )).all()
    for job_id in job_ids:
        await BulkEmailVerificationService.process_bulk_job_batch(
            session, school_id=school, bulk_job_id=job_id,
            batch_size=settings.batch_size, recover_interrupted=True,
        )
    return {"processed": len(job_ids)}


async def _reminders(sessions, settings: WorkerSettings, tenant: UUID, school: str) -> dict[str, int]:
    key = f"notification-simulation:{settings.database}:{tenant}:reminder-cursor"
    async with Redis.from_url(settings.broker_url, decode_responses=True, socket_timeout=5) as redis:
        async with redis.pipeline() as cursor:
            async with sessions.begin() as session:
                await _validate_scope(session, settings.database, tenant, school)
                if not await _lock_producer(session, "reminders", school):
                    return {"busy": 1}
                await cursor.watch(key)
                previous = await cursor.get(key)
                after = previous.partition(":")[2] if previous else None
                result = await VerificationReminderService.schedule_due_reminders(
                    session, school_id=school, limit=settings.batch_size,
                    after_invitation_id=after or None,
                )
            # State advances only after the producer commits. Losing this checkpoint
            # causes a replay on a later tick, guarded by database idempotency.
            cursor.multi()
            cursor.set(key, f"{uuid4()}:{result.next_invitation_id or ''}")
            try:
                await cursor.execute()
            except WatchError:
                pass
    return {"processed": result.reminders_created, "evaluated": result.evaluated_invitations}


async def _outbox(sessions, settings: WorkerSettings, tenant: UUID, school: str, task_id: str) -> dict[str, int]:
    provider = MockEmailProvider([SubmissionStatus.ACCEPTED] * settings.batch_size)
    async with sessions.begin() as session:
        await _validate_scope(session, settings.database, tenant, school)
        oldest_due = await session.scalar(
            select(func.min(NotificationOutbox.available_at)).where(
                NotificationOutbox.school_id == school,
                NotificationOutbox.event_type.in_([INVITATION, REMINDER, ATTENDANCE_ABSENCE, PAYMENT_CONFIRMATION]),
                NotificationOutbox.status == OutboxStatus.PENDING.value,
                NotificationOutbox.available_at <= func.now(),
            )
        )
    processor = NotificationOutboxProcessor(
        sessions, school_id=school, worker_id=task_id,
        provider=provider, simulation_database=settings.database,
    )
    processed = await processor.run(limit=settings.batch_size)
    async with sessions.begin() as session:
        await _validate_scope(session, settings.database, tenant, school)
        absences_processed = await process_absences(
            session, school, limit=settings.batch_size, push_enabled=settings.push_enabled,
        )
        held = await session.scalar(select(func.count()).select_from(NotificationOutbox).where(
            NotificationOutbox.school_id == school,
            NotificationOutbox.event_type.in_([INVITATION, REMINDER]),
            NotificationOutbox.status == OutboxStatus.HELD.value,
        ))
    async with sessions.begin() as session:
        await _validate_scope(session, settings.database, tenant, school)
        payments_processed = await process_payment_confirmations(
            session, school, limit=settings.batch_size, push_enabled=settings.push_enabled,
        )
    async with sessions.begin() as session:
        await _validate_scope(session, settings.database, tenant, school)
        events_expanded = await process_fanouts(session, school) + await process_fee_scan(session, school)
    push_counts = {}
    if settings.push_enabled:
        async with sessions.begin() as session:
            await _validate_scope(session, settings.database, tenant, school)
            push_counts = await process_push_simulations(session, school, limit=settings.batch_size)
    queue_age = max(0, int((datetime.now(timezone.utc) - oldest_due).total_seconds())) if oldest_due else 0
    return {
        "processed": processed,
        "absences_processed": absences_processed,
        "payments_processed": payments_processed,
        "events_expanded": events_expanded,
        "held": held,
        "due_age_seconds": queue_age,
        **push_counts,
    }


async def run_tick(settings: WorkerSettings, task: str, tenant_id: str, school: str, task_id: str) -> dict[str, int]:
    tenant = settings.school_for(tenant_id, school)
    fee_day = settings.fee_reminder_day
    if task == "fee_reminders" and fee_day is None:
        return {"disabled": 1}
    if principal_routing_enabled():
        raise RuntimeError("Use a dedicated simulation role with principal routing disabled in this worker")
    engine = create_async_engine(
        settings.database_url, hide_parameters=True, pool_size=1, max_overflow=0,
        connect_args={"timeout": 5, "command_timeout": 20},
    )
    sessions = async_sessionmaker(engine, autoflush=False, expire_on_commit=False)
    try:
        async with sessions.begin() as session:
            await _validate_scope(session, settings.database, tenant, school)
        context = bind_tenant_context(tenant, school)
        try:
            if task == "outbox":
                return await _outbox(sessions, settings, tenant, school, task_id)
            if task == "reminders":
                return await _reminders(sessions, settings, tenant, school)
            if task == "bulk":
                async with sessions.begin() as session:
                    await _validate_scope(session, settings.database, tenant, school)
                    return await _bulk(session, settings, school)
            if task == "fee_reminders" and fee_day is not None:
                async with sessions.begin() as session:
                    await _validate_scope(session, settings.database, tenant, school)
                    if not await _lock_producer(session, task, school):
                        return {"busy": 1}
                    return await process_monthly_fee_reminder_page(
                        session, school, day=fee_day, limit=settings.batch_size,
                    )
            raise ValueError("Unknown notification task")
        finally:
            reset_tenant_context(context)
    finally:
        await engine.dispose()
