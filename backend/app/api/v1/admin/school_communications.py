"""Announcements, exam schedules and result publication, with their guardian emails."""

from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.admin.communication_settings import ClockTime, SchoolStaff, Session, Staff
from app.models.academic import AcademicYear, Class, Section, Subject
from app.models.portal_extensions import Notice, generate_ntc_id
from app.models.principal import StudentAssessmentMark
from app.models.school_communications import (
    ExamSchedule,
    ExamSchedulePaper,
    ExamScheduleStatus,
    ResultPublication,
    ResultPublicationStatus,
)
from app.models.user import User
from app.services.audit import record_audit_log
from app.services.email_templates import MAX_VALUE
from app.services.school_emails import (
    EMAIL_AUDIENCES,
    SETTLE,
    cancel_queued,
    email_counts,
    email_ready,
    queue_fanout,
    school_actor,
    subject_names,
)

router = APIRouter(prefix="/communications", tags=["School Communications"])

Id = Annotated[str, Field(min_length=1, max_length=64)]
NOT_READY = (
    "Email is not active for this school yet, so parents cannot be emailed. "
    "Check the sender address, the settings and go-live status."
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _audit(session: AsyncSession, staff: SchoolStaff, action: str, kind: str, target: str, **details) -> None:
    await record_audit_log(session, staff.user_id, action, kind, target, details=details, school_id=staff.school)


async def _require_ids(session: AsyncSession, model, school: str, ids: set[str], label: str) -> None:
    """Every ID must exist in this school."""
    if ids and await session.scalar(
        select(func.count(model.id)).where(model.school_id == school, model.id.in_(ids))
    ) != len(ids):
        raise HTTPException(422, f"Choose a {label} from this school.")


# ---------------------------------------------------------------------------
# Choices for the forms
# ---------------------------------------------------------------------------
@router.get("/options")
async def form_options(staff: Staff, session: Session) -> dict:
    school = staff.school
    years = await session.execute(
        select(AcademicYear.id, AcademicYear.name, AcademicYear.status, AcademicYear.start_date, AcademicYear.end_date)
        .where(AcademicYear.school_id == school).order_by(AcademicYear.start_date.desc())
    )
    classes = await session.execute(
        select(Class.id, Class.name).where(Class.school_id == school, Class.is_active.is_(True))
        .order_by(Class.order_index, Class.name)
    )
    sections = await session.execute(
        select(Section.id, Section.name, Section.class_id, Section.academic_year_id)
        .where(Section.school_id == school, Section.is_active.is_(True)).order_by(Section.name)
    )
    subjects = await session.execute(
        select(Subject.id, Subject.name, Subject.class_id)
        .where(or_(Subject.school_id == school, Subject.school_id.is_(None)), Subject.is_active.is_(True))
        .order_by(Subject.name)
    )
    return {
        "years": [dict(row) for row in years.mappings()],
        "classes": [dict(row) for row in classes.mappings()],
        "sections": [dict(row) for row in sections.mappings()],
        "subjects": [dict(row) for row in subjects.mappings()],
    }


# ---------------------------------------------------------------------------
# Announcements
# ---------------------------------------------------------------------------
class AnnouncementCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    # The email carries the whole text, so it must fit in one template value.
    content: str = Field(min_length=1, max_length=MAX_VALUE)
    target_audience: Literal["ALL", "PARENTS", "TEACHERS"]
    class_ids: list[Id] = Field(default=[], max_length=50)
    section_ids: list[Id] = Field(default=[], max_length=100)
    send_email: bool = False
    publish_at: AwareDatetime | None = None
    # Made once per form by the client, so a double click or a retry creates one announcement.
    request_key: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")

    @model_validator(mode="after")
    def _audience(self):
        self.title, self.content = " ".join(self.title.split()), self.content.strip()
        if not self.title or not self.content:
            raise ValueError("Write a title and a message.")
        if self.target_audience not in EMAIL_AUDIENCES and (self.send_email or self.class_ids or self.section_ids):
            raise ValueError("Email and class choices are for parents only.")
        return self


def _announcement(notice: Notice, sender: str | None, emails: dict[str, int]) -> dict:
    now = _now()
    state = "CANCELLED" if notice.cancelled_at else "SCHEDULED" if notice.published_at > now else "PUBLISHED"
    return {
        "id": notice.id, "title": notice.title, "content": notice.content, "status": state,
        "target_audience": notice.target_audience, "class_ids": notice.class_ids or [],
        "section_ids": notice.section_ids or [], "send_email": notice.send_email,
        "published_at": notice.published_at, "cancelled_at": notice.cancelled_at,
        "sender_name": sender, "emails": emails,
    }


async def _announcement_view(session: AsyncSession, school: str, notice: Notice) -> dict:
    sender = await session.scalar(select(User.name).where(User.id == notice.created_by_user_id))
    return _announcement(notice, sender, (await email_counts(session, school, "notice", [notice.id]))[notice.id])


@router.get("/announcements")
async def list_announcements(staff: Staff, session: Session) -> list[dict]:
    rows = (await session.execute(
        select(Notice, User.name).outerjoin(User, User.id == Notice.created_by_user_id)
        .where(Notice.school_id == staff.school).order_by(Notice.published_at.desc(), Notice.id).limit(100)
    )).all()
    counts = await email_counts(session, staff.school, "notice", [notice.id for notice, _ in rows])
    return [_announcement(notice, sender, counts[notice.id]) for notice, sender in rows]


@router.post("/announcements", status_code=201)
async def create_announcement(body: AnnouncementCreate, staff: Staff, session: Session) -> dict:
    school, now = staff.school, _now()
    if body.publish_at and body.publish_at > now + timedelta(days=366):
        raise HTTPException(422, "Choose a time within the next year.")
    await _require_ids(session, Class, school, set(body.class_ids), "class")
    await _require_ids(session, Section, school, set(body.section_ids), "section")
    if body.send_email and not await email_ready(session, school, "ANNOUNCEMENT"):
        raise HTTPException(409, NOT_READY)

    published_at = max(body.publish_at or now, now)
    notice_id = await session.scalar(
        insert(Notice).values(
            id=generate_ntc_id(), school_id=school, title=body.title, content=body.content,
            target_audience=body.target_audience, is_published=True, published_at=published_at,
            created_by_user_id=await school_actor(session, school, staff.user_id),
            class_ids=body.class_ids, section_ids=body.section_ids,
            send_email=body.send_email, request_key=body.request_key, created_at=now, updated_at=now,
        ).on_conflict_do_nothing(index_elements=["school_id", "request_key"]).returning(Notice.id)
    )
    if notice_id is not None:
        if body.send_email:
            await queue_fanout(
                session, school, "ANNOUNCEMENT", notice_id, actor_id=staff.user_id, available_at=published_at,
            )
        await _audit(
            session, staff, "CREATE_ANNOUNCEMENT", "SCHOOL_NOTICE", notice_id, title=body.title,
            target_audience=body.target_audience, class_ids=body.class_ids, section_ids=body.section_ids,
            send_email=body.send_email, published_at=published_at.isoformat(),
        )
    notice = await session.scalar(
        select(Notice).where(Notice.school_id == school, Notice.request_key == body.request_key)
    )
    view = await _announcement_view(session, school, notice)
    await session.commit()
    return view


@router.post("/announcements/{notice_id}/cancel")
async def cancel_announcement(notice_id: str, staff: Staff, session: Session) -> dict:
    """Hide the announcement and stop emails that were not sent yet. Sent emails cannot be recalled."""
    notice = await session.scalar(
        select(Notice).where(Notice.school_id == staff.school, Notice.id == notice_id).with_for_update()
    )
    if notice is None:
        raise HTTPException(404, "Announcement not found.")
    if notice.cancelled_at is None:
        notice.cancelled_at = _now()
        notice.is_published = False
        await session.flush()
        await cancel_queued(session, staff.school, "notice", notice.id)
        await _audit(session, staff, "CANCEL_ANNOUNCEMENT", "SCHOOL_NOTICE", notice.id, title=notice.title)
    view = await _announcement_view(session, staff.school, notice)
    await session.commit()
    return view


# ---------------------------------------------------------------------------
# Exam schedules
# ---------------------------------------------------------------------------
class PaperInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_id: Id
    exam_date: date
    start_time: ClockTime
    end_time: ClockTime
    room: str | None = Field(default=None, max_length=50)

    @model_validator(mode="after")
    def _times(self):
        if self.end_time <= self.start_time:
            raise ValueError("A paper must end after it starts.")
        self.room = (self.room or "").strip() or None
        return self


class ExamScheduleInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    academic_year_id: Id
    class_id: Id
    section_id: Id | None = None
    title: str = Field(min_length=1, max_length=150)
    instructions: str | None = Field(default=None, max_length=2000)
    papers: list[PaperInput] = Field(min_length=1, max_length=40)

    @model_validator(mode="after")
    def _clean(self):
        self.title = " ".join(self.title.split())
        self.instructions = (self.instructions or "").strip() or None
        if not self.title:
            raise ValueError("Write an exam title.")
        slots = [(paper.subject_id, paper.exam_date, paper.start_time) for paper in self.papers]
        if len(set(slots)) != len(slots):
            raise ValueError("The same paper is listed twice.")
        return self


def _exam(schedule: ExamSchedule, emails: dict[str, int]) -> dict:
    return {
        "id": schedule.id, "academic_year_id": schedule.academic_year_id, "class_id": schedule.class_id,
        "section_id": schedule.section_id, "title": schedule.title, "instructions": schedule.instructions,
        "status": schedule.status, "published_at": schedule.published_at, "emails": emails,
        "papers": [
            {
                "subject_id": p.subject_id, "exam_date": p.exam_date, "start_time": p.start_time,
                "end_time": p.end_time, "room": p.room,
            }
            for p in sorted(schedule.papers, key=lambda p: (p.exam_date, p.start_time))
        ],
    }


async def _exam_view(session: AsyncSession, school: str, schedule: ExamSchedule) -> dict:
    return _exam(schedule, (await email_counts(session, school, "exam_schedule", [schedule.id]))[schedule.id])


async def _check_exam(session: AsyncSession, school: str, body: ExamScheduleInput) -> None:
    year = await session.scalar(
        select(AcademicYear).where(AcademicYear.school_id == school, AcademicYear.id == body.academic_year_id)
    )
    if year is None:
        raise HTTPException(422, "Choose an academic year from this school.")
    await _require_ids(session, Class, school, {body.class_id}, "class")
    if body.section_id and not await session.scalar(select(Section.id).where(
        Section.school_id == school, Section.id == body.section_id, Section.class_id == body.class_id,
    )):
        raise HTTPException(422, "Choose a section of this class.")
    subjects = {paper.subject_id for paper in body.papers}
    if await session.scalar(select(func.count(Subject.id)).where(
        Subject.id.in_(subjects), or_(Subject.school_id == school, Subject.school_id.is_(None)),
    )) != len(subjects):
        raise HTTPException(422, "Choose subjects from this school.")
    if any(not year.start_date <= paper.exam_date <= year.end_date for paper in body.papers):
        raise HTTPException(422, "Every exam date must be inside the academic year.")


def _apply_exam(schedule: ExamSchedule, body: ExamScheduleInput) -> None:
    for name in ("academic_year_id", "class_id", "section_id", "title", "instructions"):
        setattr(schedule, name, getattr(body, name))
    schedule.papers = [ExamSchedulePaper(school_id=schedule.school_id, **p.model_dump()) for p in body.papers]


async def _locked_exam(session: AsyncSession, school: str, schedule_id: str) -> ExamSchedule:
    schedule = await session.scalar(
        select(ExamSchedule).where(ExamSchedule.school_id == school, ExamSchedule.id == schedule_id).with_for_update()
    )
    if schedule is None:
        raise HTTPException(404, "Exam schedule not found.")
    return schedule


async def _announce_exam(
    session: AsyncSession, staff: SchoolStaff, schedule: ExamSchedule, template: str, *, only_earlier: bool = False,
) -> None:
    """Replace any unsent email about this schedule with one for its new revision."""
    schedule.revision += 1
    await session.flush()
    await cancel_queued(session, staff.school, "exam_schedule", schedule.id)
    await queue_fanout(
        session, staff.school, template, schedule.id, revision=str(schedule.revision), actor_id=staff.user_id,
        available_at=_now() + SETTLE, only_earlier=only_earlier,
        snapshot={"subjects": await subject_names(session, {p.subject_id for p in schedule.papers})},
    )


@router.get("/exam-schedules")
async def list_exam_schedules(staff: Staff, session: Session) -> list[dict]:
    schedules = (await session.scalars(
        select(ExamSchedule).where(ExamSchedule.school_id == staff.school)
        .order_by(ExamSchedule.created_at.desc()).limit(100)
    )).all()
    counts = await email_counts(session, staff.school, "exam_schedule", [s.id for s in schedules])
    return [_exam(schedule, counts[schedule.id]) for schedule in schedules]


@router.post("/exam-schedules", status_code=201)
async def create_exam_schedule(body: ExamScheduleInput, staff: Staff, session: Session) -> dict:
    """Save a draft. Nobody is told until it is published."""
    await _check_exam(session, staff.school, body)
    schedule = ExamSchedule(
        school_id=staff.school, status=ExamScheduleStatus.DRAFT.value, revision=0,
        created_by_user_id=await school_actor(session, staff.school, staff.user_id),
    )
    _apply_exam(schedule, body)
    session.add(schedule)
    await session.flush()
    await _audit(session, staff, "CREATE_EXAM_SCHEDULE", "EXAM_SCHEDULE", schedule.id, title=schedule.title)
    view = await _exam_view(session, staff.school, schedule)
    await session.commit()
    return view


@router.put("/exam-schedules/{schedule_id}")
async def update_exam_schedule(schedule_id: str, body: ExamScheduleInput, staff: Staff, session: Session) -> dict:
    schedule = await _locked_exam(session, staff.school, schedule_id)
    if schedule.status == ExamScheduleStatus.CANCELLED.value:
        raise HTTPException(409, "This schedule was cancelled. Create a new one.")
    published = schedule.status == ExamScheduleStatus.PUBLISHED.value
    scope = (schedule.academic_year_id, schedule.class_id, schedule.section_id)
    if published and scope != (body.academic_year_id, body.class_id, body.section_id):
        raise HTTPException(409, "Cancel this schedule and create a new one to change its class or section.")
    await _check_exam(session, staff.school, body)
    before = _exam(schedule, {})
    _apply_exam(schedule, body)
    await session.flush()
    if _exam(schedule, {}) != before:
        if published:
            await _announce_exam(session, staff, schedule, "EXAM_SCHEDULE_UPDATED")
        await _audit(
            session, staff, "UPDATE_EXAM_SCHEDULE", "EXAM_SCHEDULE", schedule.id,
            title=schedule.title, published=published, revision=schedule.revision,
        )
    view = await _exam_view(session, staff.school, schedule)
    await session.commit()
    return view


@router.post("/exam-schedules/{schedule_id}/publish")
async def publish_exam_schedule(schedule_id: str, staff: Staff, session: Session) -> dict:
    schedule = await _locked_exam(session, staff.school, schedule_id)
    if schedule.status == ExamScheduleStatus.CANCELLED.value:
        raise HTTPException(409, "This schedule was cancelled. Create a new one.")
    if schedule.status == ExamScheduleStatus.DRAFT.value:
        schedule.status = ExamScheduleStatus.PUBLISHED.value
        schedule.published_at = _now()
        await _announce_exam(session, staff, schedule, "EXAM_SCHEDULE_PUBLISHED")
        await _audit(session, staff, "PUBLISH_EXAM_SCHEDULE", "EXAM_SCHEDULE", schedule.id, title=schedule.title)
    view = await _exam_view(session, staff.school, schedule)
    await session.commit()
    return view


@router.post("/exam-schedules/{schedule_id}/cancel")
async def cancel_exam_schedule(schedule_id: str, staff: Staff, session: Session) -> dict:
    """Cancel a published schedule. Only families who already heard about it are told."""
    schedule = await _locked_exam(session, staff.school, schedule_id)
    if schedule.status == ExamScheduleStatus.DRAFT.value:
        raise HTTPException(409, "This schedule is a draft. Delete it instead.")
    if schedule.status == ExamScheduleStatus.PUBLISHED.value:
        schedule.status = ExamScheduleStatus.CANCELLED.value
        await _announce_exam(session, staff, schedule, "EXAM_SCHEDULE_CANCELLED", only_earlier=True)
        await _audit(session, staff, "CANCEL_EXAM_SCHEDULE", "EXAM_SCHEDULE", schedule.id, title=schedule.title)
    view = await _exam_view(session, staff.school, schedule)
    await session.commit()
    return view


@router.delete("/exam-schedules/{schedule_id}", status_code=204)
async def delete_exam_draft(schedule_id: str, staff: Staff, session: Session) -> None:
    schedule = await _locked_exam(session, staff.school, schedule_id)
    if schedule.status != ExamScheduleStatus.DRAFT.value:
        raise HTTPException(409, "Only a draft can be deleted. Cancel a published schedule instead.")
    await session.delete(schedule)
    await _audit(session, staff, "DELETE_EXAM_DRAFT", "EXAM_SCHEDULE", schedule.id, title=schedule.title)
    await session.commit()


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------
class ResultScope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    academic_year_id: Id
    section_id: Id
    term_name: str = Field(min_length=1, max_length=50)


@router.get("/results")
async def list_results(academic_year_id: str, staff: Staff, session: Session) -> list[dict]:
    """Every section and term with recorded marks, and whether parents were told."""
    mark, publication = StudentAssessmentMark, ResultPublication
    rows = (await session.execute(
        select(
            mark.section_id, mark.term_name, Class.name.label("class_name"), Section.name.label("section_name"),
            func.count(mark.student_id.distinct()).label("students"),
            func.count(mark.offering_id.distinct()).label("subjects"),
        )
        .join(Section, Section.id == mark.section_id).join(Class, Class.id == Section.class_id)
        .where(mark.school_id == staff.school, mark.session_id == academic_year_id)
        .group_by(mark.section_id, mark.term_name, Class.name, Section.name, Class.order_index)
        .order_by(Class.order_index, Section.name, mark.term_name)
    )).mappings().all()
    published = {
        (row.section_id, row.term_name): row for row in await session.scalars(
            select(publication).where(
                publication.school_id == staff.school, publication.academic_year_id == academic_year_id,
            )
        )
    }
    counts = await email_counts(session, staff.school, "result_publication", [p.id for p in published.values()])
    result = []
    for row in rows:
        found = published.get((row["section_id"], row["term_name"]))
        result.append({
            **row, "academic_year_id": academic_year_id, "publication_id": found.id if found else None,
            "status": found.status if found else "NOT_PUBLISHED",
            "published_at": found.published_at if found else None, "emails": counts[found.id] if found else None,
        })
    return result


@router.post("/results/publish")
async def publish_results(body: ResultScope, staff: Staff, session: Session) -> dict:
    """Tell parents that one section's results for one term are ready. Marks are never emailed."""
    school, now = staff.school, _now()
    mark, publication = StudentAssessmentMark, ResultPublication
    scope = {"academic_year_id": body.academic_year_id, "section_id": body.section_id, "term_name": body.term_name}
    if not await session.scalar(select(mark.id).where(
        mark.school_id == school, mark.session_id == body.academic_year_id,
        mark.section_id == body.section_id, mark.term_name == body.term_name,
    ).limit(1)):
        raise HTTPException(409, "No marks are recorded for this section and term.")
    actor = await school_actor(session, school, staff.user_id)
    created = await session.scalar(
        insert(publication).values(
            school_id=school, **scope, status=ResultPublicationStatus.PUBLISHED.value, revision=1,
            published_at=now, published_by_user_id=actor,
        ).on_conflict_do_nothing(constraint="uq_result_publications_scope").returning(publication.id)
    )
    row = await session.scalar(
        select(publication).where(publication.school_id == school, *(
            getattr(publication, name) == value for name, value in scope.items()
        )).with_for_update()
    )
    if created is None and row.status == ResultPublicationStatus.PUBLISHED.value:
        return {"id": row.id, "status": row.status, "published_at": row.published_at, "already_published": True}
    if created is None:
        row.status, row.published_at, row.published_by_user_id = ResultPublicationStatus.PUBLISHED.value, now, actor
        row.revision += 1
        await session.flush()
    await queue_fanout(
        session, school, "RESULT_PUBLISHED", row.id, revision=str(row.revision), actor_id=staff.user_id,
        available_at=now + SETTLE,
    )
    await _audit(session, staff, "PUBLISH_RESULTS", "RESULT_PUBLICATION", row.id, revision=row.revision, **scope)
    await session.commit()
    return {"id": row.id, "status": row.status, "published_at": row.published_at, "already_published": False}


@router.post("/results/{publication_id}/withdraw")
async def withdraw_results(publication_id: str, staff: Staff, session: Session) -> dict:
    """Stop emails that were not sent yet, so corrected results can be announced again."""
    row = await session.scalar(
        select(ResultPublication).where(
            ResultPublication.school_id == staff.school, ResultPublication.id == publication_id,
        ).with_for_update()
    )
    if row is None:
        raise HTTPException(404, "Result publication not found.")
    if row.status == ResultPublicationStatus.PUBLISHED.value:
        row.status = ResultPublicationStatus.WITHDRAWN.value
        await session.flush()
        await cancel_queued(session, staff.school, "result_publication", row.id)
        await _audit(session, staff, "WITHDRAW_RESULTS", "RESULT_PUBLICATION", row.id, revision=row.revision)
    await session.commit()
    return {"id": row.id, "status": row.status, "published_at": row.published_at}
