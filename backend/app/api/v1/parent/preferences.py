"""Which school emails a guardian wants. This can only turn emails off, never widen access."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.parent.deps import require_parent
from app.db.base import generate_id
from app.db.session import get_db_session
from app.models.notifications import NotificationPreference
from app.services.audit import record_audit_log
from app.services.email_templates import EMAIL

router = APIRouter(prefix="/email-preferences", tags=["Parent Email Preferences"])

CATEGORIES = {
    "ATTENDANCE_ABSENCE": "Absence alerts",
    "ATTENDANCE_LATE": "Late arrival alerts",
    "FEE_REMINDER": "Fee reminders",
    "PAYMENT_CONFIRMATION": "Payment receipts",
    "HOMEWORK": "Homework",
    "EXAM_SCHEDULE": "Exam schedules",
    "RESULT": "Results",
    "ANNOUNCEMENT": "School announcements",
}


class PreferenceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: dict[str, bool]


def _scope(current_user: Dict[str, Any]) -> tuple[str, str]:
    school, user = current_user.get("school_id"), current_user.get("user_id")
    if current_user.get("role") != "parent" or not school or not user:
        raise HTTPException(403, "Parent account required.")
    return school, user


async def _read(session: AsyncSession, school: str, user: str) -> list[dict]:
    preference = NotificationPreference
    rows = (await session.scalars(select(preference).where(
        preference.school_id == school, preference.recipient_user_id == user,
        preference.student_id.is_(None), preference.channel == EMAIL,
        preference.event_type.in_([*CATEGORIES, "ALL"]),
    ))).all()
    off = {row.event_type for row in rows if not row.is_enabled or row.suppressed_at or row.suppressed_reason}
    # Set by the school, for example after a complaint. A guardian cannot switch these back on here.
    locked = {row.event_type for row in rows if row.suppressed_at or row.suppressed_reason}
    return [
        {
            "category": code, "name": name, "enabled": not {code, "ALL"} & off,
            "locked": bool({code, "ALL"} & locked),
        }
        for code, name in CATEGORIES.items()
    ]


@router.get("")
async def read_preferences(
    current_user: Dict[str, Any] = Depends(require_parent), session: AsyncSession = Depends(get_db_session),
) -> list[dict]:
    return await _read(session, *_scope(current_user))


@router.put("")
async def update_preferences(
    body: PreferenceUpdate,
    current_user: Dict[str, Any] = Depends(require_parent), session: AsyncSession = Depends(get_db_session),
) -> list[dict]:
    school, user = _scope(current_user)
    if not body.enabled or not body.enabled.keys() <= CATEGORIES.keys():
        raise HTTPException(422, "Choose from the listed email types.")
    values = [
        {
            "id": generate_id("npref"), "school_id": school, "recipient_user_id": user, "event_type": code,
            "channel": EMAIL, "is_enabled": enabled,
        }
        for code, enabled in body.enabled.items()
    ]
    statement = insert(NotificationPreference).values(values)
    await session.execute(statement.on_conflict_do_update(
        index_elements=["school_id", "recipient_user_id", "student_id", "event_type", "channel"],
        index_where=NotificationPreference.recipient_user_id.is_not(None),
        # Only the choice changes. A suppression set by the school stays.
        set_={"is_enabled": statement.excluded.is_enabled, "updated_at": statement.excluded.updated_at},
    ))
    await record_audit_log(
        session, user, "UPDATE_EMAIL_PREFERENCES", "NOTIFICATION_PREFERENCE", user,
        details=body.enabled, school_id=school,
    )
    result = await _read(session, school, user)
    await session.commit()
    return result
