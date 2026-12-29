"""Read-only notification operations for the authenticated school."""

from datetime import datetime
from enum import Enum
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_roles
from app.db.session import get_db_session
from app.models.notifications import Notification, NotificationDelivery, NotificationOutbox, OutboxStatus

router = APIRouter(prefix="/communications", tags=["Admin Communications"])
_require_school_admin = require_roles(["admin"])


class WorkflowEvent(str, Enum):
    EMAIL_INVITATION = "EMAIL_VERIFICATION_INVITATION"
    EMAIL_REMINDER = "EMAIL_VERIFICATION_REMINDER"
    ABSENCE = "ATTENDANCE_ABSENCE"
    PAYMENT = "PAYMENT_CONFIRMATION"
    PUSH_SIMULATION = "PUSH_NOTIFICATION_SIMULATION"
    FEE_SCAN = "FEE_REMINDER_SCAN"
    SCHOOL_EMAIL = "SCHOOL_EMAIL"
    SCHOOL_EMAIL_FANOUT = "SCHOOL_EMAIL_FANOUT"
    FEE_EMAIL_SCAN = "FEE_EMAIL_SCAN"


class WorkflowRecord(BaseModel):
    id: str
    event_type: WorkflowEvent
    status: OutboxStatus
    created_at: datetime


class DeliveryRecord(BaseModel):
    id: str
    event_type: WorkflowEvent
    channel: str
    provenance: str
    status: str
    attempt_number: int
    created_at: datetime


class QueueCounts(BaseModel):
    pending: int = 0
    processing: int = 0
    held: int = 0
    failed: int = 0


class CommunicationDashboard(BaseModel):
    queue: QueueCounts
    workflows: list[WorkflowRecord]
    deliveries: list[DeliveryRecord]


@router.get("/dashboard", response_model=CommunicationDashboard)
async def get_communication_dashboard(
    response: Response,
    ctx: Annotated[dict, Depends(_require_school_admin)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    event_type: WorkflowEvent | None = None,
    status: OutboxStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> CommunicationDashboard:
    school = ctx.get("school_id")
    if not ctx.get("user_id") or not school or session.info.get("tenant_school_id") != school:
        raise HTTPException(403, "A school admin session is required.")
    response.headers["Cache-Control"] = "private, no-store"

    outbox = NotificationOutbox
    known_events = tuple(event.value for event in WorkflowEvent)
    scope = (outbox.school_id == school, outbox.event_type.in_(known_events))
    queue = await session.execute(select(outbox.status, func.count()).where(
        *scope, outbox.status.in_(("PENDING", "PROCESSING", "HELD", "FAILED")),
    ).group_by(outbox.status))

    workflows = select(outbox.id, outbox.event_type, outbox.status, outbox.created_at).where(*scope)
    if event_type is not None:
        workflows = workflows.where(outbox.event_type == event_type.value)
    if status is not None:
        workflows = workflows.where(outbox.status == status.value)
    workflow_rows = await session.execute(workflows.order_by(outbox.created_at.desc(), outbox.id.desc()).limit(limit))

    delivery = NotificationDelivery
    delivery_rows = await session.execute(select(
        delivery.id, Notification.event_type, delivery.channel, delivery.provenance,
        delivery.status, delivery.attempt_number, delivery.created_at,
    ).join(
        Notification, (Notification.school_id == delivery.school_id) & (Notification.id == delivery.notification_id),
    ).where(
        delivery.school_id == school,
        Notification.event_type.in_(known_events),
    ).order_by(delivery.created_at.desc(), delivery.id.desc()).limit(limit))

    return CommunicationDashboard(
        queue=QueueCounts(**{state.lower(): count for state, count in queue}),
        workflows=[WorkflowRecord(**row) for row in workflow_rows.mappings()],
        deliveries=[DeliveryRecord(**row) for row in delivery_rows.mappings()],
    )
