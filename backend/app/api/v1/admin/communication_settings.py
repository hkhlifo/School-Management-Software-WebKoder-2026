"""School settings, email templates and retries for guardian communication."""

from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import config
from app.core.dependencies import require_roles
from app.db.session import get_db_session
from app.models.notifications import (
    NotificationDelivery,
    NotificationOutbox,
    NotificationTemplate,
    OutboxStatus,
    SchoolNotificationSetting,
)
from app.models.student_lifecycle import StudentProfile
from app.services.audit import record_audit_log
from app.services.bulk_email_verification_service import verified_email_sender
from app.services.email_templates import (
    EMAIL,
    EMAIL_TEMPLATES,
    LOCALE,
    MAX_BODY,
    MAX_SUBJECT,
    TemplateError,
    footer_text,
    html_layout,
    render_message,
    text_layout,
    validate_template,
)
from app.services.school_branding import get_school_profile
from app.services.school_emails import (
    RETRYABLE_FAILURES,
    SCHOOL_EMAIL,
    dispatch_enabled,
    fee_schedule,
    get_settings,
    portal_link,
    retry_failed,
    school_actor,
)

router = APIRouter(prefix="/communications", tags=["School Communication Settings"])


class SchoolStaff(BaseModel):
    school: str
    user_id: str


async def school_staff(
    response: Response,
    ctx: Annotated[dict, Depends(require_roles(["admin", "principal"]))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> SchoolStaff:
    """An administrator or principal signed in to exactly one school."""
    school = ctx.get("school_id")
    if not ctx.get("user_id") or not school or session.info.get("tenant_school_id") != school:
        raise HTTPException(403, "A school administrator session is required.")
    response.headers["Cache-Control"] = "private, no-store"
    return SchoolStaff(school=school, user_id=ctx["user_id"])


Staff = Annotated[SchoolStaff, Depends(school_staff)]
Session = Annotated[AsyncSession, Depends(get_db_session)]
ClockTime = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
class FeeSchedule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    before_days: list[Annotated[int, Field(ge=1, le=60)]] = Field(max_length=5)
    on_due_date: bool
    after_days: list[Annotated[int, Field(ge=1, le=180)]] = Field(max_length=8)
    send_hour: int = Field(ge=0, le=23)


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attendance_alerts_enabled: bool
    late_alerts_enabled: bool
    fee_reminders_enabled: bool
    payment_confirmations_enabled: bool
    homework_alerts_enabled: bool
    exam_alerts_enabled: bool
    result_alerts_enabled: bool
    announcements_enabled: bool
    fee_schedule: FeeSchedule
    quiet_hours_start: ClockTime | None = None
    quiet_hours_end: ClockTime | None = None
    daily_email_limit: int | None = Field(default=None, ge=0, le=1_000_000)

    @model_validator(mode="after")
    def _both_quiet_hours(self):
        if (self.quiet_hours_start is None) != (self.quiet_hours_end is None):
            raise ValueError("Set both quiet hours, or neither.")
        return self


class SettingsResponse(SettingsUpdate):
    timezone: str
    platform_daily_limit: int
    sent_last_24_hours: int
    # Read only: WebKoder and the go-live process control these two.
    email_enabled: bool
    external_dispatch_enabled: bool
    has_verified_sender: bool


_SWITCHES = (
    "attendance_alerts_enabled", "late_alerts_enabled", "fee_reminders_enabled", "payment_confirmations_enabled",
    "homework_alerts_enabled", "exam_alerts_enabled", "result_alerts_enabled", "announcements_enabled",
)


async def _settings_response(session: AsyncSession, school: str) -> SettingsResponse:
    settings = await get_settings(session, school)
    delivery = NotificationDelivery
    sent = await session.scalar(select(func.count(delivery.id)).where(
        delivery.school_id == school, delivery.provenance == "REAL",
        delivery.submission_started_at > datetime.now(timezone.utc) - timedelta(hours=24),
    ))
    return SettingsResponse(
        **{name: bool(settings and getattr(settings, name)) for name in _SWITCHES},
        fee_schedule=fee_schedule(settings),
        quiet_hours_start=settings.quiet_hours_start if settings else None,
        quiet_hours_end=settings.quiet_hours_end if settings else None,
        daily_email_limit=settings.daily_email_limit if settings else None,
        timezone=settings.timezone if settings else "Asia/Kolkata",
        platform_daily_limit=config.SES_SCHOOL_DAILY_LIMIT,
        sent_last_24_hours=sent or 0,
        email_enabled=bool(settings and settings.email_enabled),
        external_dispatch_enabled=await dispatch_enabled(session, school),
        has_verified_sender=await verified_email_sender(session, school) is not None,
    )


@router.get("/settings", response_model=SettingsResponse)
async def read_settings(staff: Staff, session: Session):
    return await _settings_response(session, staff.school)


@router.put("/settings", response_model=SettingsResponse)
async def update_settings(body: SettingsUpdate, staff: Staff, session: Session):
    settings = await session.scalar(
        select(SchoolNotificationSetting).where(SchoolNotificationSetting.school_id == staff.school).with_for_update()
    )
    if settings is None:
        settings = SchoolNotificationSetting(school_id=staff.school)
        session.add(settings)
        await session.flush()
    schedule = body.fee_schedule.model_dump()
    schedule["before_days"] = sorted(set(schedule["before_days"]), reverse=True)
    schedule["after_days"] = sorted(set(schedule["after_days"]))
    values = {
        **{name: getattr(body, name) for name in _SWITCHES},
        "fee_reminder_schedule": schedule,
        "quiet_hours_start": body.quiet_hours_start,
        "quiet_hours_end": body.quiet_hours_end,
        "daily_email_limit": body.daily_email_limit,
    }
    changed = {name: value for name, value in values.items() if getattr(settings, name) != value}
    for name, value in changed.items():
        setattr(settings, name, value)
    if changed:
        settings.updated_by_user_id = await school_actor(session, staff.school, staff.user_id)
        await session.flush()
        await record_audit_log(
            session, staff.user_id, "UPDATE_COMMUNICATION_SETTINGS", "SCHOOL_NOTIFICATION_SETTINGS",
            settings.id, details=changed, school_id=staff.school,
        )
    result = await _settings_response(session, staff.school)
    await session.commit()
    return result


# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------
class TemplateText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject: str = Field(max_length=MAX_SUBJECT * 2)
    body: str = Field(max_length=MAX_BODY * 2)


class TemplateResponse(BaseModel):
    code: str
    name: str
    subject: str
    body: str
    variables: dict[str, str]
    is_custom: bool
    updated_at: datetime | None


class PreviewResponse(BaseModel):
    subject: str
    text: str
    html: str


def _known(code: str) -> None:
    if code not in EMAIL_TEMPLATES:
        raise HTTPException(404, "Email template not found.")


def _template(code: str, row: NotificationTemplate | None) -> TemplateResponse:
    spec = EMAIL_TEMPLATES[code]
    return TemplateResponse(
        code=code, name=spec.name, variables=spec.variables, is_custom=row is not None,
        subject=(row.subject_template or "") if row else spec.subject,
        body=row.body_text_template if row else spec.body,
        updated_at=row.created_at if row else None,
    )


def _versions(school: str):
    return select(NotificationTemplate).where(
        NotificationTemplate.school_id == school, NotificationTemplate.channel == EMAIL,
        NotificationTemplate.locale == LOCALE,
    ).order_by(NotificationTemplate.version.desc())


@router.get("/templates", response_model=list[TemplateResponse])
async def list_templates(staff: Staff, session: Session):
    active = (await session.scalars(_versions(staff.school).where(NotificationTemplate.is_active.is_(True)))).all()
    custom = {row.code: row for row in reversed(active)}
    return [_template(code, custom.get(code)) for code in EMAIL_TEMPLATES]


async def _replace_template(session: AsyncSession, staff: SchoolStaff, code: str, text: tuple[str, str] | None):
    """Close the current version and add the new one, so earlier wording stays on record."""
    versions = (await session.scalars(
        _versions(staff.school).where(NotificationTemplate.code == code).with_for_update()
    )).all()
    for row in versions:
        row.is_active = False
    new = None
    if text is not None:
        spec = EMAIL_TEMPLATES[code]
        new = NotificationTemplate(
            school_id=staff.school, code=code, name=spec.name, event_type=spec.category, channel=EMAIL,
            locale=LOCALE, version=versions[0].version + 1 if versions else 1,
            subject_template=text[0], body_text_template=text[1], variables_schema=sorted(spec.variables),
            is_active=True, created_by_user_id=await school_actor(session, staff.school, staff.user_id),
        )
        session.add(new)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(409, "Someone else just changed this template. Reload it and try again.") from None
    await record_audit_log(
        session, staff.user_id, "UPDATE_EMAIL_TEMPLATE" if new else "RESET_EMAIL_TEMPLATE", "EMAIL_TEMPLATE", code,
        details={"version": new.version if new else None}, school_id=staff.school,
    )
    await session.commit()
    return _template(code, new)


@router.put("/templates/{code}", response_model=TemplateResponse)
async def save_template(code: str, body: TemplateText, staff: Staff, session: Session):
    _known(code)
    try:
        text = validate_template(code, body.subject, body.body)
    except TemplateError as exc:
        raise HTTPException(422, str(exc)) from None
    return await _replace_template(session, staff, code, text)


@router.delete("/templates/{code}", response_model=TemplateResponse)
async def reset_template(code: str, staff: Staff, session: Session):
    """Go back to the standard wording."""
    _known(code)
    return await _replace_template(session, staff, code, None)


@router.post("/templates/{code}/preview", response_model=PreviewResponse)
async def preview_template(code: str, body: TemplateText, staff: Staff, session: Session):
    """The finished email with example data. Nothing is saved or sent."""
    _known(code)
    try:
        subject, message = validate_template(code, body.subject, body.body)
    except TemplateError as exc:
        raise HTTPException(422, str(exc)) from None
    profile = await get_school_profile(session, staff.school)
    link, preferences = portal_link(), portal_link("/parent/preferences")
    values = {**EMAIL_TEMPLATES[code].variables, "school_name": profile["name"], "portal_link": link}
    title, text = render_message(subject, message, values)
    footer = footer_text(profile, preferences)
    return PreviewResponse(
        subject=title, text=text_layout(text, footer),
        html=html_layout(profile, title, text, footer, portal_link=link, preferences_link=preferences),
    )


# ---------------------------------------------------------------------------
# Sent, waiting and failed emails
# ---------------------------------------------------------------------------
class EmailRecord(BaseModel):
    id: str
    template: str
    student_name: str | None
    status: OutboxStatus
    reason: str | None
    can_retry: bool
    created_at: datetime


@router.get("/emails", response_model=list[EmailRecord])
async def list_emails(
    staff: Staff, session: Session,
    status: OutboxStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    outbox = NotificationOutbox
    statement = select(outbox, StudentProfile.full_name).outerjoin(
        StudentProfile, (StudentProfile.id == outbox.payload_json["student_id"].astext)
        & (StudentProfile.school_id == outbox.school_id),
    ).where(outbox.school_id == staff.school, outbox.event_type == SCHOOL_EMAIL)
    if status is not None:
        statement = statement.where(outbox.status == status.value)
    rows = await session.execute(statement.order_by(outbox.created_at.desc(), outbox.id.desc()).limit(limit))
    return [
        EmailRecord(
            id=event.id, template=EMAIL_TEMPLATES[event.payload_json["template"]].name, student_name=student,
            status=event.status, reason=event.last_error_code, created_at=event.created_at,
            can_retry=event.status == OutboxStatus.FAILED.value and event.last_error_code in RETRYABLE_FAILURES,
        )
        for event, student in rows
    ]


class RetryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Leave out to retry every failed school email that can be retried.
    event_ids: list[str] | None = Field(default=None, min_length=1, max_length=100)


@router.post("/retry")
async def retry_emails(body: RetryRequest, staff: Staff, session: Session) -> dict[str, int]:
    count = await retry_failed(session, staff.school, body.event_ids)
    if count:
        await session.flush()
        await record_audit_log(
            session, staff.user_id, "RETRY_SCHOOL_EMAILS", "NOTIFICATION_OUTBOX", staff.school,
            details={"count": count, "event_ids": body.event_ids}, school_id=staff.school,
        )
    await session.commit()
    return {"retried": count}
