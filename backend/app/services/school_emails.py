"""School emails to guardians: who gets one, when, and what it says.

Business code queues an email in its own transaction, so the email exists only if the change does:
  queue_fanout          one school event for many students, expanded later in pages
  queue_student_emails  one event for one student
  cancel_queued         the event changed, so unsent emails about it are dropped

The outbox processor calls compose() just before sending. It reads the record again, so a paid fee,
a corrected register or a cancelled exam never sends old news. The outbox holds no email address,
only a hash of it, and compose() finds the address through the recipient rules every time.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
import logging
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import Select, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import config
from app.core.safe_errors import safe_error
from app.models.academic import AcademicLifecycleStatus, AcademicYear, Class, Section, Subject
from app.models.fee_ledger import FeePayment, StudentFeeLedger
from app.models.fee_structure import FeeStructure
from app.models.notifications import (
    NotificationOutbox,
    OutboxStatus,
    SchoolNotificationSetting,
    generate_nout_id,
)
from app.models.portal_extensions import Homework, Notice
from app.models.principal import StudentAssessmentMark
from app.models.school_communications import (
    ExamSchedule,
    ExamScheduleStatus,
    FeePaymentReversal,
    ResultPublication,
    ResultPublicationStatus,
    ReversalKind,
)
from app.models.student_lifecycle import GuardianProfile, StudentEnrollment, StudentProfile
from app.models.user import User
from app.services.attendance_register import finalized_register
from app.services.bulk_email_verification_service import SchoolEmailVerificationConfig, verified_email_sender
from app.services.email_templates import (
    EMAIL,
    EMAIL_TEMPLATES,
    EmailTemplate,
    TemplateError,
    footer_text,
    html_layout,
    render_message,
    school_template,
    text_layout,
    validate_template,
)
from app.services.notification_recipient_resolver import NotificationRecipientResolver, school_switch_reason
from app.services.school_branding import get_school_profile

logger = logging.getLogger(__name__)

SCHOOL_EMAIL = "SCHOOL_EMAIL"
SCHOOL_EMAIL_FANOUT = "SCHOOL_EMAIL_FANOUT"
FEE_EMAIL_SCAN = "FEE_EMAIL_SCAN"
FEE_REMINDER = "FEE_REMINDER"

FANOUT_PAGE = 50
FEE_PAGE = 100
DEFAULT_ZONE = "Asia/Kolkata"
ENROLLED = ("ACTIVE", "ENROLLED")
EMAIL_AUDIENCES = ("ALL", "PARENTS")
# An email in one of these states reached the guardian, or may have.
_MAY_HAVE_ARRIVED = (OutboxStatus.PROCESSING.value, OutboxStatus.PROCESSED.value, OutboxStatus.HELD.value)
# Failures where a later retry can work. Rejections, bounces and uncertain sends are never retried here.
RETRYABLE_FAILURES = (
    "ATTEMPTS_EXHAUSTED", "SENDER_NOT_READY", "SENDER_IDENTITY_UNVERIFIED", "COMPOSE_FAILED",
)
# How long a queued email stays news. Fees, homework and exams end by their own dates instead.
_MAX_AGE = {
    "attendance_session": timedelta(days=2),
    "fee_payment": timedelta(days=14),
    "result_publication": timedelta(days=14),
    "notice": timedelta(days=7),
}
ATTENDANCE_MAX_DAYS = 3
# Absence and payment events older than this waited for a stopped worker. They make no email.
EVENT_MAX_AGE = timedelta(days=2)
# Homework, exam and result news waits this long, so a quick correction or undo replaces it.
SETTLE = timedelta(minutes=10)
_PORTAL_PATHS = {
    "student_fee_ledger": "/parent/fees",
    "fee_payment": "/parent/fees",
    "attendance_session": "/parent/attendance",
    "homework": "/parent/assignments",
    "result_publication": "/parent/results",
}

DEFAULT_FEE_SCHEDULE = {"before_days": [7, 3, 1], "on_due_date": True, "after_days": [1, 7, 15, 30], "send_hour": 9}


@dataclass(frozen=True)
class ComposedEmail:
    guardian_profile_id: str
    user_id: str | None
    student_id: str
    address: str
    template: EmailTemplate
    template_id: str | None
    subject: str
    body_text: str
    body_html: str


@dataclass(frozen=True)
class _Job:
    """One queued event, read from its outbox row."""

    school: str
    template: EmailTemplate
    source_id: str
    revision: str
    now: datetime
    today: date  # in the school's time zone
    settings: SchoolNotificationSetting
    student: str | None = None  # None while expanding an event for many students
    # Facts saved when the event was queued: subject names, and details of homework that is now deleted.
    snapshot: dict = field(default_factory=dict)


@dataclass(frozen=True)
class _Source:
    """The current state of a record that may still be emailed about."""

    values: dict[str, str]
    year_id: str | None
    # Student IDs in one column. None when the event names its students itself.
    audience: Select | None = None


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def address_ref(address: str) -> str:
    return sha256(address.encode()).hexdigest()[:24]


def school_zone(settings: SchoolNotificationSetting | None) -> ZoneInfo:
    try:
        return ZoneInfo((settings.timezone if settings else None) or DEFAULT_ZONE)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(DEFAULT_ZONE)


def portal_link(path: str = "/parent") -> str:
    return config.EMAIL_VERIFICATION_BASE_URL.rstrip("/") + path


def _money(amount) -> str:
    return f"₹{amount:,.2f}"


def _day(value: date) -> str:
    return f"{value.day} {value:%B %Y}"


async def get_settings(session: AsyncSession, school: str) -> SchoolNotificationSetting | None:
    return await session.scalar(
        select(SchoolNotificationSetting).where(SchoolNotificationSetting.school_id == school)
    )


async def dispatch_enabled(session: AsyncSession, school: str) -> bool:
    """The school's activation switches. This module only reads them."""
    settings = await get_settings(session, school)
    return bool(
        settings and settings.email_enabled
        and (await SchoolEmailVerificationConfig.resolve(session, school)).auto_external_dispatch_enabled
    )


async def email_ready(session: AsyncSession, school: str, category: str) -> bool:
    """Nothing is queued before the school can send it, so activation never releases a backlog."""
    return bool(
        await dispatch_enabled(session, school)
        and school_switch_reason(await get_settings(session, school), EMAIL, category) is None
        and await verified_email_sender(session, school)
    )


# ---------------------------------------------------------------------------
# Queueing
# ---------------------------------------------------------------------------
async def _enqueue(session: AsyncSession, rows: list[dict]) -> int:
    if not rows:
        return 0
    added = await session.scalars(
        insert(NotificationOutbox).values(rows)
        .on_conflict_do_nothing(index_elements=["school_id", "idempotency_key"])
        .returning(NotificationOutbox.id)
    )
    return len(added.all())


async def school_actor(session: AsyncSession, school: str, actor_id: str | None) -> str | None:
    """Platform users belong to no school, and outbox rows accept only same-school users."""
    if not actor_id:
        return None
    return await session.scalar(select(User.id).where(User.id == actor_id, User.school_id == school))


async def queue_fanout(
    session: AsyncSession, school: str, template: str, source_id: str, *,
    revision: str = "1", actor_id: str | None = None, available_at: datetime | None = None,
    student_ids: list[str] | None = None, only_earlier: bool = False, snapshot: dict | None = None,
) -> bool:
    """Queue one school event. Returns False when the school cannot send it or it is already queued."""
    spec = EMAIL_TEMPLATES[template]
    if student_ids is not None and not student_ids:
        return False
    if not await email_ready(session, school, spec.category):
        return False
    key = f"fanout:{template}:{source_id}:{revision}"
    if student_ids:
        key += f":{address_ref(','.join(sorted(student_ids)))}"
    return bool(await _enqueue(session, [{
        "id": generate_nout_id(),
        "school_id": school,
        "event_type": SCHOOL_EMAIL_FANOUT,
        "aggregate_type": spec.source,
        "aggregate_id": source_id,
        "idempotency_key": key,
        "payload_json": {
            "schema_version": 1, "template": template, "revision": revision,
            "student_ids": student_ids, "only_earlier": only_earlier, "snapshot": snapshot,
        },
        "created_by_user_id": await school_actor(session, school, actor_id),
        "available_at": available_at or func.clock_timestamp(),
    }]))


async def queue_student_emails(
    session: AsyncSession, school: str, template: str, source_id: str, student_id: str, *,
    revision: str = "1", actor_id: str | None = None, only_earlier: bool = False, snapshot: dict | None = None,
) -> int:
    """Queue one email per eligible guardian address. The caller has checked email_ready().

    only_earlier limits it to guardians who already got an email about this record, so nobody
    hears that something they never knew about was cancelled.
    """
    spec = EMAIL_TEMPLATES[template]
    outbox = NotificationOutbox
    resolution = await NotificationRecipientResolver.resolve_recipients(
        session, school, student_id, spec.category, EMAIL,
    )
    refs = [address_ref(r.authorized_destination) for r in resolution.eligible_recipients if r.guardian_profile_id]
    if not refs:
        return 0
    told: set[str] = set()
    if only_earlier or spec.first_time:
        told = set((await session.scalars(
            select(outbox.payload_json["address_ref"].astext).where(
                outbox.school_id == school,
                outbox.aggregate_type == spec.source,
                outbox.aggregate_id == source_id,
                outbox.event_type == SCHOOL_EMAIL,
                outbox.status.in_(_MAY_HAVE_ARRIVED),
                outbox.payload_json["student_id"].astext == student_id,
            )
        )).all())
    actor = await school_actor(session, school, actor_id)
    rows = []
    for ref in refs:
        code = template
        if ref not in told:
            if only_earlier:
                continue
            code = spec.first_time or template
        # Announcements are for the family, so a guardian with several children gets one email.
        scope = "any" if spec.source == "notice" else student_id
        rows.append({
            "id": generate_nout_id(),
            "school_id": school,
            "event_type": SCHOOL_EMAIL,
            "aggregate_type": spec.source,
            "aggregate_id": source_id,
            "idempotency_key": f"email:{code}:{source_id}:{revision}:{scope}:{ref}",
            "payload_json": {
                "schema_version": 1, "template": code, "category": spec.category, "revision": revision,
                "student_id": student_id, "address_ref": ref, "snapshot": snapshot,
            },
            "created_by_user_id": actor,
            "available_at": func.clock_timestamp(),
        })
    return await _enqueue(session, rows)


async def queue_homework(session: AsyncSession, homework: Homework, template: str, actor_id: str | None) -> bool:
    """Announce new or changed homework. Homework set for a later day is announced that morning."""
    when = datetime.now(timezone.utc) + SETTLE
    if homework.assigned_date:
        zone = school_zone(await get_settings(session, homework.school_id))
        when = max(when, datetime.combine(homework.assigned_date, time(8), zone))
    return await queue_fanout(
        session, homework.school_id, template, homework.id,
        revision=str(homework.notification_revision), actor_id=actor_id, available_at=when,
        snapshot=await homework_snapshot(session, homework),
    )


async def cancel_queued(session: AsyncSession, school: str, source: str, source_id: str) -> None:
    """Drop unsent emails about a record that changed. An email being sent right now is not affected."""
    outbox = NotificationOutbox
    await session.execute(
        update(outbox).where(
            outbox.school_id == school,
            outbox.aggregate_type == source,
            outbox.aggregate_id == source_id,
            outbox.event_type.in_([SCHOOL_EMAIL, SCHOOL_EMAIL_FANOUT]),
            outbox.status == OutboxStatus.PENDING.value,
        ).values(
            status=OutboxStatus.CANCELLED.value, last_error_code="SOURCE_CHANGED",
            processed_at=func.clock_timestamp(),
        ).execution_options(synchronize_session=False)
    )


async def email_counts(
    session: AsyncSession, school: str, source: str, source_ids: list[str],
) -> dict[str, dict[str, int]]:
    """How many emails about each record are queued, sent, failed or skipped."""
    groups = {
        OutboxStatus.PENDING.value: "queued", OutboxStatus.PROCESSING.value: "queued",
        OutboxStatus.PROCESSED.value: "sent", OutboxStatus.CANCELLED.value: "skipped",
        # HELD means SES may have sent it, so it is checked before anything is sent again.
        OutboxStatus.FAILED.value: "failed", OutboxStatus.HELD.value: "checking",
    }
    counts = {id_: dict.fromkeys(("queued", "sent", "failed", "checking", "skipped"), 0) for id_ in source_ids}
    if not source_ids:
        return counts
    outbox = NotificationOutbox
    rows = await session.execute(
        select(outbox.aggregate_id, outbox.status, func.count(outbox.id)).where(
            outbox.school_id == school, outbox.aggregate_type == source,
            outbox.aggregate_id.in_(source_ids), outbox.event_type == SCHOOL_EMAIL,
        ).group_by(outbox.aggregate_id, outbox.status)
    )
    for source_id, status, count in rows:
        counts[source_id][groups[status]] += count
    return counts


async def retry_failed(session: AsyncSession, school: str, event_ids: list[str] | None = None) -> int:
    """Queue failed school emails again. compose() still drops the ones that are out of date."""
    outbox = NotificationOutbox
    statement = select(outbox).where(
        outbox.school_id == school,
        outbox.event_type == SCHOOL_EMAIL,
        outbox.status == OutboxStatus.FAILED.value,
        outbox.last_error_code.in_(RETRYABLE_FAILURES),
    ).order_by(outbox.created_at, outbox.id).limit(500).with_for_update(skip_locked=True)
    if event_ids is not None:
        statement = statement.where(outbox.id.in_(event_ids))
    events = (await session.scalars(statement)).all()
    now = datetime.now(timezone.utc)
    for event in events:
        event.status = OutboxStatus.PENDING.value
        event.attempt_count = 0
        event.available_at = now
        event.last_error_code = None
    return len(events)


# ---------------------------------------------------------------------------
# Records behind each email. Each reader returns the current facts, or why to stay silent.
# ---------------------------------------------------------------------------
def fee_schedule(settings: SchoolNotificationSetting | None) -> dict:
    return {**DEFAULT_FEE_SCHEDULE, **((settings.fee_reminder_schedule if settings else None) or {})}


def fee_stage(due: date, today: date, schedule: dict) -> tuple[str, str] | None:
    """The reminder step a due date is in today, as (stage, template)."""
    days = (due - today).days
    if days > 0:
        reached = [d for d in schedule["before_days"] if days <= d]
        return (f"B{min(reached)}", "FEE_UPCOMING") if reached else None
    if days == 0:
        return ("D0", "FEE_DUE") if schedule["on_due_date"] else None
    reached = [d for d in schedule["after_days"] if -days >= d]
    return (f"A{max(reached)}", "FEE_OVERDUE") if reached else None


async def _year_name(session: AsyncSession, school: str, year_id: str | None) -> str:
    return await session.scalar(
        select(AcademicYear.name).where(AcademicYear.id == year_id, AcademicYear.school_id == school)
    ) or ""


async def subject_names(session: AsyncSession, ids: set[str]) -> dict[str, str]:
    """Names to save with an event. The worker's database login cannot read subjects shared by all schools."""
    rows = await session.execute(select(Subject.id, Subject.name).where(Subject.id.in_(ids)))
    return {row.id: row.name for row in rows}


def _enrolled(school: str, year_id: str, *conditions) -> Select:
    return select(StudentEnrollment.student_id.label("student_id")).where(
        StudentEnrollment.school_id == school,
        StudentEnrollment.academic_year_id == year_id,
        StudentEnrollment.status.in_(ENROLLED),
        *conditions,
    )


async def _fee(session: AsyncSession, job: _Job) -> _Source | str:
    ledger = await session.scalar(select(StudentFeeLedger).where(
        StudentFeeLedger.id == job.source_id,
        StudentFeeLedger.tenant_id == job.school,
        StudentFeeLedger.student_id == job.student,
    ))
    if ledger is None:
        return "SOURCE_MISSING"
    balance = ledger.total_amount - ledger.paid_amount
    if balance <= 0:
        return "FEE_SETTLED"
    stage = fee_stage(ledger.due_date, job.today, fee_schedule(job.settings))
    if (
        not ledger.due_date_confirmed or stage is None or stage[1] != job.template.code
        or job.revision != f"{ledger.due_date}:{stage[0]}"
    ):
        return "SOURCE_CHANGED"
    return _Source({
        "academic_year": await _year_name(session, job.school, ledger.academic_year_id),
        "due_date": _day(ledger.due_date),
        "total_amount": _money(ledger.total_amount),
        "paid_amount": _money(ledger.paid_amount),
        "balance_amount": _money(balance),
        "days_overdue": str(max(0, (job.today - ledger.due_date).days)),
    }, ledger.academic_year_id)


async def _attendance(session: AsyncSession, job: _Job) -> _Source | str:
    late = job.template.code == "ATTENDANCE_LATE"
    register = await finalized_register(
        session, job.school, job.source_id, job.student or "", "LATE" if late else "ABSENT",
    )
    if register is None:
        return "SOURCE_CHANGED"
    day = date.fromisoformat(register.attendance_date)
    if (job.today - day).days > ATTENDANCE_MAX_DAYS:
        return "TOO_OLD"
    return _Source(
        {"attendance_date": _day(day), "attendance_status": "Late" if late else "Absent"},
        register.academic_year_id,
    )


async def _payment(session: AsyncSession, job: _Job) -> _Source | str:
    row = (await session.execute(
        select(FeePayment, StudentFeeLedger, FeePaymentReversal, FeeStructure.name.label("fee_name"))
        .join(StudentFeeLedger, (StudentFeeLedger.id == FeePayment.ledger_id)
              & (StudentFeeLedger.tenant_id == FeePayment.tenant_id)
              & (StudentFeeLedger.student_id == FeePayment.student_id))
        .outerjoin(FeePaymentReversal, (FeePaymentReversal.payment_id == FeePayment.id)
                   & (FeePaymentReversal.school_id == FeePayment.tenant_id))
        .outerjoin(FeeStructure, FeeStructure.id == StudentFeeLedger.fee_structure_id)
        .where(
            FeePayment.id == job.source_id, FeePayment.tenant_id == job.school,
            FeePayment.student_id == job.student,
        )
    )).first()
    if row is None:
        return "SOURCE_MISSING"
    payment, ledger, reversal, fee_name = row
    if (reversal is not None) != (job.template.code == "PAYMENT_REVERSED"):
        return "SOURCE_CHANGED"
    zone = school_zone(job.settings)
    reference = payment.transaction_ref or ""
    values = {
        "academic_year": await _year_name(session, job.school, ledger.academic_year_id),
        "fee_name": fee_name or "School fee",
        "amount": _money(payment.amount),
        "receipt_number": payment.receipt_number,
        "payment_date": _day(payment.paid_at.astimezone(zone).date()),
        "payment_method": (payment.payment_mode or "").replace("_", " ").title(),
        # Counter payments carry the school's own drawer ID, which means nothing to a parent.
        "transaction_reference": "Not applicable" if not reference or reference.startswith("POS-DRAWER:") else reference,
        "balance_amount": _money(max(ledger.total_amount - ledger.paid_amount, 0)),
    }
    if reversal is not None:
        values["reversal_type"] = "refunded" if reversal.kind == ReversalKind.REFUND.value else "reversed"
        values["reversal_date"] = _day(reversal.reversed_at.astimezone(zone).date())
    return _Source(values, ledger.academic_year_id)


async def homework_snapshot(session: AsyncSession, homework: Homework) -> dict:
    names = await subject_names(session, {homework.offering_id})
    return {
        "subject_name": names.get(homework.offering_id, "Subject"),
        "homework_title": homework.title,
        "due_date": homework.due_date.isoformat(),
        "year_id": homework.session_id,
    }


async def _homework(session: AsyncSession, job: _Job) -> _Source | str:
    homework = await session.scalar(
        select(Homework).where(Homework.id == job.source_id, Homework.school_id == job.school)
    )
    facts = job.snapshot
    if job.template.code == "HOMEWORK_CANCELLED":
        if homework is not None or not facts:
            return "SOURCE_CHANGED"
        title, due, year_id = facts["homework_title"], date.fromisoformat(facts["due_date"]), facts["year_id"]
        audience, instructions = None, ""
    else:
        if homework is None or str(homework.notification_revision) != job.revision or homework.status == "DRAFT":
            return "SOURCE_CHANGED"
        title, due, year_id = homework.title, homework.due_date, homework.session_id
        audience = _enrolled(job.school, year_id, StudentEnrollment.section_id == homework.section_id)
        instructions = homework.description or ""
    if due < job.today:
        return "PAST_DUE"
    return _Source({
        "subject_name": facts.get("subject_name", "Subject"), "homework_title": title,
        "due_date": _day(due), "instructions": instructions,
    }, year_id, audience)


async def _exam(session: AsyncSession, job: _Job) -> _Source | str:
    schedule = await session.scalar(
        select(ExamSchedule).where(ExamSchedule.id == job.source_id, ExamSchedule.school_id == job.school)
    )
    cancelled = job.template.code == "EXAM_SCHEDULE_CANCELLED"
    expected = ExamScheduleStatus.CANCELLED if cancelled else ExamScheduleStatus.PUBLISHED
    if schedule is None or str(schedule.revision) != job.revision or schedule.status != expected.value:
        return "SOURCE_CHANGED"
    if not schedule.papers or max(p.exam_date for p in schedule.papers) < job.today:
        return "PAST_DUE"
    names = job.snapshot.get("subjects", {})
    timetable = "\n".join(
        f"{p.exam_date:%a}, {_day(p.exam_date)}, {p.start_time} to {p.end_time}: "
        f"{names.get(p.subject_id, 'Subject')}{f' ({p.room})' if p.room else ''}"
        for p in schedule.papers
    )
    scope = [StudentEnrollment.class_id == schedule.class_id]
    if schedule.section_id:
        scope.append(StudentEnrollment.section_id == schedule.section_id)
    return _Source(
        {
            "academic_year": await _year_name(session, job.school, schedule.academic_year_id),
            "exam_title": schedule.title, "exam_timetable": timetable, "instructions": schedule.instructions or "",
        },
        schedule.academic_year_id,
        None if cancelled else _enrolled(job.school, schedule.academic_year_id, *scope),
    )


async def _result(session: AsyncSession, job: _Job) -> _Source | str:
    publication = await session.scalar(select(ResultPublication).where(
        ResultPublication.id == job.source_id, ResultPublication.school_id == job.school,
    ))
    if (
        publication is None or str(publication.revision) != job.revision
        or publication.status != ResultPublicationStatus.PUBLISHED.value
    ):
        return "SOURCE_CHANGED"
    mark = StudentAssessmentMark
    return _Source(
        {
            "academic_year": await _year_name(session, job.school, publication.academic_year_id),
            "term_name": publication.term_name,
        },
        publication.academic_year_id,
        select(mark.student_id.label("student_id")).where(
            mark.school_id == job.school, mark.session_id == publication.academic_year_id,
            mark.section_id == publication.section_id, mark.term_name == publication.term_name,
        ).distinct(),
    )


async def _notice(session: AsyncSession, job: _Job) -> _Source | str:
    notice = await session.scalar(select(Notice).where(Notice.id == job.source_id, Notice.school_id == job.school))
    if (
        notice is None or notice.cancelled_at is not None or not notice.is_published or not notice.send_email
        or notice.published_at > job.now or notice.target_audience not in EMAIL_AUDIENCES
    ):
        return "SOURCE_CHANGED"
    year_id = await session.scalar(select(AcademicYear.id).where(
        AcademicYear.school_id == job.school, AcademicYear.status == AcademicLifecycleStatus.ACTIVE,
    ))
    if year_id is None:
        return "NO_ACTIVE_YEAR"
    sender = await session.scalar(
        select(User.name).where(User.id == notice.created_by_user_id, User.school_id == job.school)
    ) if notice.created_by_user_id else None
    # Chosen classes and single sections add up. Choosing none means the whole school.
    scope = [or_(
        StudentEnrollment.class_id.in_(notice.class_ids or []),
        StudentEnrollment.section_id.in_(notice.section_ids or []),
    )] if notice.class_ids or notice.section_ids else []
    return _Source(
        {
            "announcement_title": notice.title, "announcement_body": notice.content,
            "sender_name": sender or "School office",
        },
        year_id, _enrolled(job.school, year_id, *scope),
    )


_SOURCES = {
    "student_fee_ledger": _fee,
    "attendance_session": _attendance,
    "fee_payment": _payment,
    "homework": _homework,
    "exam_schedule": _exam,
    "result_publication": _result,
    "notice": _notice,
}


def _job(event: NotificationOutbox, settings: SchoolNotificationSetting, now: datetime) -> _Job | None:
    payload = event.payload_json if isinstance(event.payload_json, dict) else {}
    template = EMAIL_TEMPLATES.get(str(payload.get("template")))
    if payload.get("schema_version") != 1 or template is None or template.source != event.aggregate_type:
        return None
    return _Job(
        event.school_id, template, event.aggregate_id, str(payload.get("revision")), now,
        now.astimezone(school_zone(settings)).date(), settings,
        payload.get("student_id"), payload.get("snapshot") or {},
    )


# ---------------------------------------------------------------------------
# Sending: called by the outbox processor for one claimed event
# ---------------------------------------------------------------------------
async def compose(
    session: AsyncSession, school: str, event: NotificationOutbox, now: datetime,
) -> ComposedEmail | str:
    """The finished email, or the reason it must not be sent any more."""
    settings = await get_settings(session, school)
    if settings is None or not await dispatch_enabled(session, school):
        return "EXTERNAL_DISPATCH_DISABLED"
    job = _job(event, settings, now)
    if job is None or not job.student:
        return "INVALID_EVENT"
    if now - event.created_at > _MAX_AGE.get(job.template.source, timedelta.max):
        return "TOO_OLD"
    source = await _SOURCES[job.template.source](session, job)
    if isinstance(source, str):
        return source
    if source.audience is not None:
        students = source.audience.subquery()
        if not await session.scalar(
            select(students.c.student_id).where(students.c.student_id == job.student).limit(1)
        ):
            return "NOT_IN_AUDIENCE"

    # The rules decide again: consent, permissions, preferences and a verified address.
    ref = event.payload_json.get("address_ref")
    resolution = await NotificationRecipientResolver.resolve_recipients(
        session, school, job.student, job.template.category, EMAIL,
    )
    recipient = next(
        (r for r in resolution.eligible_recipients if address_ref(r.authorized_destination) == ref), None,
    )
    if recipient is None or recipient.guardian_profile_id is None:
        return next(
            (r.suppression_reason for r in resolution.suppressed_recipients
             if r.authorized_destination and address_ref(r.authorized_destination) == ref),
            None,
        ) or "RECIPIENT_NOT_ELIGIBLE"

    profile = await get_school_profile(session, school)
    guardian = await session.scalar(select(GuardianProfile.display_name).where(
        GuardianProfile.id == recipient.guardian_profile_id, GuardianProfile.school_id == school,
    ))
    student = await session.scalar(select(StudentProfile.full_name).where(
        StudentProfile.id == job.student, StudentProfile.school_id == school,
    ))
    placement = (await session.execute(
        select(Class.name, Section.name.label("section_name"))
        .select_from(StudentEnrollment)
        .join(Class, Class.id == StudentEnrollment.class_id)
        .outerjoin(Section, Section.id == StudentEnrollment.section_id)
        .where(
            StudentEnrollment.school_id == school, StudentEnrollment.student_id == job.student,
            StudentEnrollment.academic_year_id == source.year_id,
        ).limit(1)
    )).first()
    link = portal_link(_PORTAL_PATHS.get(job.template.source, "/parent"))
    values = {
        "guardian_name": (guardian or "").strip() or "Parent or guardian",
        "school_name": profile["name"],
        "portal_link": link,
        "student_name": (student or "").strip() or "your child",
        "class_name": " - ".join(part for part in placement if part) if placement else "class not recorded",
        **source.values,
    }

    subject, body = job.template.subject, job.template.body
    override = await school_template(session, school, job.template.code)
    if override is not None:
        try:
            subject, body = validate_template(
                job.template.code, override.subject_template or "", override.body_text_template,
            )
        except TemplateError as exc:
            logger.warning("Template %s of school %s is invalid, using the default: %s", override.id, school, exc)
            override = None
    title, message = render_message(subject, body, values)
    preferences = portal_link("/parent/preferences")
    footer = footer_text(profile, preferences)
    return ComposedEmail(
        guardian_profile_id=recipient.guardian_profile_id,
        user_id=recipient.recipient_user_id,
        student_id=job.student,
        address=recipient.authorized_destination,
        template=job.template,
        template_id=override.id if override is not None else None,
        subject=title,
        body_text=text_layout(message, footer),
        body_html=html_layout(profile, title, message, footer, portal_link=link, preferences_link=preferences),
    )


# ---------------------------------------------------------------------------
# Background expansion: one bounded page per call, called by the worker
# ---------------------------------------------------------------------------
async def _expand(session: AsyncSession, school: str, event: NotificationOutbox, now: datetime) -> str | None:
    """Queue one page of a school event. Returns why the event ends early, or None."""
    outbox = NotificationOutbox
    settings = await get_settings(session, school)
    job = _job(event, settings, now) if settings else None
    if job is None:
        return "INVALID_EVENT"
    if not await email_ready(session, school, job.template.category):
        return "EXTERNAL_DISPATCH_DISABLED"
    payload = event.payload_json
    if payload.get("student_ids"):
        audience = select(StudentProfile.id.label("student_id")).where(
            StudentProfile.school_id == school, StudentProfile.id.in_(payload["student_ids"]),
        )
    else:
        source = await _SOURCES[job.template.source](session, job)
        if isinstance(source, str):
            return source
        audience = source.audience
        if payload.get("only_earlier") or audience is None:
            audience = select(outbox.payload_json["student_id"].astext.label("student_id")).where(
                outbox.school_id == school, outbox.event_type == SCHOOL_EMAIL,
                outbox.aggregate_type == event.aggregate_type, outbox.aggregate_id == event.aggregate_id,
                outbox.status.in_(_MAY_HAVE_ARRIVED),
            ).distinct()
    students = audience.subquery()
    page = (await session.scalars(
        select(students.c.student_id).where(students.c.student_id > payload.get("cursor", ""))
        .order_by(students.c.student_id).limit(FANOUT_PAGE)
    )).all()
    for student in page:
        await queue_student_emails(
            session, school, job.template.code, event.aggregate_id, student, revision=job.revision,
            actor_id=event.created_by_user_id, only_earlier=bool(payload.get("only_earlier")),
            snapshot=payload.get("snapshot"),
        )
    if len(page) == FANOUT_PAGE:
        event.payload_json = {**payload, "cursor": page[-1]}
    else:
        event.status = OutboxStatus.PROCESSED.value
        event.processed_at = now
    return None


async def _scan_fees(session: AsyncSession, school: str, event: NotificationOutbox, now: datetime) -> str | None:
    """Queue reminders for one page of unpaid ledgers. Returns why the scan ends early, or None."""
    if not await email_ready(session, school, FEE_REMINDER):
        return "EXTERNAL_DISPATCH_DISABLED"
    settings = await get_settings(session, school)
    schedule, today = fee_schedule(settings), now.astimezone(school_zone(settings)).date()
    ledger = StudentFeeLedger
    page = (await session.scalars(
        select(ledger).where(
            ledger.tenant_id == school,
            ledger.id > event.payload_json.get("cursor", ""),
            ledger.total_amount > ledger.paid_amount,
            # Generated ledgers have a placeholder amount and date. Parents must never be asked for those.
            ledger.due_date_confirmed.is_(True),
            ledger.due_date <= today + timedelta(days=max(schedule["before_days"], default=0)),
        ).order_by(ledger.id).limit(FEE_PAGE)
    )).all()
    outbox = NotificationOutbox
    queued = {tuple(found) for found in await session.execute(
        select(outbox.aggregate_id, outbox.payload_json["revision"].astext).where(
            outbox.school_id == school, outbox.aggregate_type == "student_fee_ledger",
            outbox.aggregate_id.in_([row.id for row in page]), outbox.event_type == SCHOOL_EMAIL,
        )
    )} if page else set()
    for row in page:
        stage = fee_stage(row.due_date, today, schedule)
        revision = f"{row.due_date}:{stage[0]}" if stage else ""
        if stage and (row.id, revision) not in queued:
            await queue_student_emails(session, school, stage[1], row.id, row.student_id, revision=revision)
    if len(page) == FEE_PAGE:
        event.payload_json = {**event.payload_json, "cursor": page[-1].id}
    else:
        event.status = OutboxStatus.PROCESSED.value
        event.processed_at = now
    return None


async def _run_page(session: AsyncSession, school: str, event_type: str, step, now: datetime) -> int:
    """Run one page of the oldest due event. A failing event backs off and cannot block the others."""
    outbox = NotificationOutbox
    event = await session.scalar(
        select(outbox).where(
            outbox.school_id == school, outbox.event_type == event_type,
            outbox.status == OutboxStatus.PENDING.value, outbox.available_at <= now,
        ).order_by(outbox.available_at, outbox.id).limit(1).with_for_update(skip_locked=True)
    )
    if event is None:
        return 0
    event_id = event.id
    try:
        async with session.begin_nested():
            reason = await step(session, school, event, now)
            if reason:
                event.status = OutboxStatus.CANCELLED.value
                event.last_error_code = reason
                event.processed_at = now
    except Exception as exc:
        # The savepoint undid this page.
        logger.error("Event not expanded type=%s event=%s school=%s error=%s", event_type, event_id, school, safe_error(exc))
        await session.refresh(event)
        event.attempt_count += 1
        event.last_error_code = "EXPANSION_FAILED"
        if event.attempt_count >= event.max_attempts:
            event.status = OutboxStatus.FAILED.value
        else:
            event.available_at = now + timedelta(minutes=5 * event.attempt_count)
    await session.flush()
    return 1


async def process_fanouts(session: AsyncSession, school: str) -> int:
    return await _run_page(session, school, SCHOOL_EMAIL_FANOUT, _expand, datetime.now(timezone.utc))


async def process_fee_scan(session: AsyncSession, school: str) -> int:
    """Start today's fee reminder scan once the school's send hour is reached, then run one page."""
    now = datetime.now(timezone.utc)
    if not await email_ready(session, school, FEE_REMINDER):
        return 0
    settings = await get_settings(session, school)
    local = now.astimezone(school_zone(settings))
    if local.hour < fee_schedule(settings)["send_hour"]:
        return 0
    key = f"fee-email-scan:{local.date()}"
    outbox = NotificationOutbox
    if not await session.scalar(select(outbox.id).where(outbox.school_id == school, outbox.idempotency_key == key)):
        # Yesterday's unfinished scan would use old stages, so today's replaces it.
        await session.execute(
            update(outbox).where(
                outbox.school_id == school, outbox.event_type == FEE_EMAIL_SCAN,
                outbox.status == OutboxStatus.PENDING.value,
            ).values(status=OutboxStatus.CANCELLED.value, last_error_code="SUPERSEDED", processed_at=now)
            .execution_options(synchronize_session=False)
        )
        await _enqueue(session, [{
            "id": generate_nout_id(), "school_id": school, "event_type": FEE_EMAIL_SCAN,
            "aggregate_type": "school", "aggregate_id": school, "idempotency_key": key,
            "payload_json": {"schema_version": 1}, "available_at": now,
        }])
    return await _run_page(session, school, FEE_EMAIL_SCAN, _scan_fees, now)
