import json
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.teacher.deps import require_teacher
from app.db.base import generate_id
from app.db.session import get_db_session
from app.middleware.tenant import get_current_school_id
from app.models.academic import AcademicYear, Class, Section, Subject
from app.models.audit import AuditLog
from app.models.portal_extensions import (
    Homework,
    HomeworkAssignment,
    SyllabusLessonLog,
    generate_hw_id,
    generate_sll_id,
)
from app.models.principal import SubjectTeacherAssignment
from app.services.school_emails import cancel_queued, homework_snapshot, queue_fanout, queue_homework

router = APIRouter(tags=["Teacher Assignments & Syllabus"])


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------
async def _resolve_active_session_id(session: AsyncSession, school_id: str) -> str:
    stmt = (
        select(AcademicYear.id)
        .where(
            AcademicYear.school_id == school_id,
            or_(
                AcademicYear.status == "ACTIVE",
                text("academic_years.status::text = 'ACTIVE'"),
            ),
        )
        .order_by(AcademicYear.created_at.desc())
        .limit(1)
    )
    ay_id = await session.scalar(stmt)
    if ay_id:
        return ay_id

    stmt_any = (
        select(AcademicYear.id)
        .where(AcademicYear.school_id == school_id)
        .order_by(AcademicYear.created_at.desc())
        .limit(1)
    )
    ay_id = await session.scalar(stmt_any)
    return ay_id or "ay-2026-2027"


async def _assert_subject_teacher_assignment(
    session: AsyncSession,
    school_id: str,
    session_id: str,
    teacher_id: str,
    section_id: str,
    subject_id: str,
) -> None:
    stmt = select(SubjectTeacherAssignment.id).where(
        SubjectTeacherAssignment.school_id == school_id,
        SubjectTeacherAssignment.session_id == session_id,
        SubjectTeacherAssignment.section_id == section_id,
        SubjectTeacherAssignment.offering_id == subject_id,
        SubjectTeacherAssignment.teacher_id == teacher_id,
    )
    sta_id = await session.scalar(stmt)
    if not sta_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Forbidden: You are not assigned as the Subject Teacher for subject '{subject_id}' in section '{section_id}'.",
        )


# -----------------------------------------------------------------------------
# Pydantic Schemas
# -----------------------------------------------------------------------------
class SyllabusLogCreatePayload(BaseModel):
    section_id: str
    subject_id: str
    unit_number: int
    unit_title: str
    topic_covered: str
    completion_status: str = "IN_PROGRESS"
    taught_date: Optional[date] = None
    remarks: Optional[str] = None


class SyllabusLogUpdatePayload(BaseModel):
    unit_number: Optional[int] = None
    unit_title: Optional[str] = None
    topic_covered: Optional[str] = None
    completion_status: Optional[str] = None
    taught_date: Optional[date] = None
    remarks: Optional[str] = None


class HomeworkCreatePayload(BaseModel):
    section_id: str
    subject_id: str
    title: str
    description: Optional[str] = None
    assigned_date: Optional[date] = None
    due_date: date
    max_score: Optional[float] = 10.0


class HomeworkUpdatePayload(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: Optional[str] = None
    due_date: date
    max_score: float = Field(default=10.0, gt=0, le=999)


# -----------------------------------------------------------------------------
# MC-T10: Syllabus & Lesson Diary Endpoints
# -----------------------------------------------------------------------------
@router.get("/syllabus/logs")
async def get_syllabus_logs(
    section_id: str = Query(..., description="Section ID"),
    subject_id: str = Query(..., description="Subject / Offering ID"),
    session: AsyncSession = Depends(get_db_session),
    teacher: Dict[str, Any] = Depends(require_teacher),
):
    """
    Returns all logged syllabus topics for the specified section & subject
    ordered by unit_number ascending and taught_date descending, along with
    syllabus completion telemetry.
    """
    school_id = teacher.get("school_id") or get_current_school_id() or "sch-main"
    teacher_id = teacher["user_id"]
    session_id = await _resolve_active_session_id(session, school_id)

    # 1. Enforce Strict Subject Teacher Guard
    await _assert_subject_teacher_assignment(
        session=session,
        school_id=school_id,
        session_id=session_id,
        teacher_id=teacher_id,
        section_id=section_id,
        subject_id=subject_id,
    )

    # 2. Query syllabus lesson logs
    stmt = (
        select(SyllabusLessonLog)
        .where(
            SyllabusLessonLog.school_id == school_id,
            SyllabusLessonLog.academic_year_id == session_id,
            SyllabusLessonLog.section_id == section_id,
            SyllabusLessonLog.subject_id == subject_id,
        )
        .order_by(
            SyllabusLessonLog.unit_number.asc(),
            SyllabusLessonLog.taught_date.desc(),
            SyllabusLessonLog.created_at.desc(),
        )
    )
    logs = (await session.scalars(stmt)).all()

    # 3. Compute telemetry
    total_topics = len(logs)
    completed_cnt = sum(1 for l in logs if (l.completion_status or "").upper() == "COMPLETED")
    in_progress_cnt = total_topics - completed_cnt
    pct = round((completed_cnt / total_topics) * 100.0, 1) if total_topics > 0 else 0.0

    return {
        "status": "success",
        "data": {
            "section_id": section_id,
            "subject_id": subject_id,
            "telemetry": {
                "total_topics_logged": total_topics,
                "completed_topics_count": completed_cnt,
                "in_progress_count": in_progress_cnt,
                "completion_percentage": pct,
            },
            "logs": [
                {
                    "id": l.id,
                    "section_id": l.section_id,
                    "subject_id": l.subject_id,
                    "teacher_id": l.teacher_id,
                    "unit_number": l.unit_number,
                    "unit_title": l.unit_title,
                    "topic_covered": l.topic_covered,
                    "completion_status": l.completion_status,
                    "taught_date": l.taught_date.isoformat() if l.taught_date else None,
                    "remarks": l.remarks,
                    "created_at": l.created_at.isoformat() if l.created_at else None,
                }
                for l in logs
            ],
        },
    }


@router.post("/syllabus/logs", status_code=status.HTTP_201_CREATED)
async def create_syllabus_log(
    payload: SyllabusLogCreatePayload,
    session: AsyncSession = Depends(get_db_session),
    teacher: Dict[str, Any] = Depends(require_teacher),
):
    """
    Logs a new lesson / syllabus topic covered by the assigned subject teacher.
    """
    school_id = teacher.get("school_id") or get_current_school_id() or "sch-main"
    teacher_id = teacher["user_id"]
    session_id = await _resolve_active_session_id(session, school_id)

    # 1. Enforce Strict Subject Teacher Guard
    await _assert_subject_teacher_assignment(
        session=session,
        school_id=school_id,
        session_id=session_id,
        teacher_id=teacher_id,
        section_id=payload.section_id,
        subject_id=payload.subject_id,
    )

    # 2. Validation
    if payload.unit_number < 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unit number must be greater than or equal to 1.",
        )
    if not payload.unit_title or not payload.unit_title.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unit title cannot be empty.",
        )
    if not payload.topic_covered or not payload.topic_covered.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Topic covered cannot be empty.",
        )

    norm_status = (payload.completion_status or "IN_PROGRESS").strip().upper()
    if norm_status not in ("IN_PROGRESS", "COMPLETED"):
        norm_status = "IN_PROGRESS"

    # 3. Create Record
    log = SyllabusLessonLog(
        id=generate_sll_id(),
        school_id=school_id,
        academic_year_id=session_id,
        section_id=payload.section_id,
        subject_id=payload.subject_id,
        teacher_id=teacher_id,
        unit_number=payload.unit_number,
        unit_title=payload.unit_title.strip(),
        topic_covered=payload.topic_covered.strip(),
        completion_status=norm_status,
        taught_date=payload.taught_date or date.today(),
        remarks=payload.remarks.strip() if payload.remarks else None,
    )
    session.add(log)

    # 4. Audit Log
    audit_entry = AuditLog(
        id=generate_id("aud"),
        actor_user_id=teacher_id,
        action="TEACHER_LOGGED_SYLLABUS_TOPIC",
        target_type="section",
        target_id=payload.section_id,
        details=json.dumps({
            "log_id": log.id,
            "unit_number": log.unit_number,
            "unit_title": log.unit_title,
            "topic_covered": log.topic_covered,
            "subject_id": log.subject_id,
            "status": log.completion_status,
        }),
    )
    session.add(audit_entry)
    await session.commit()

    return {
        "status": "success",
        "message": "Syllabus lesson topic logged successfully.",
        "data": {
            "id": log.id,
            "section_id": log.section_id,
            "subject_id": log.subject_id,
            "unit_number": log.unit_number,
            "unit_title": log.unit_title,
            "topic_covered": log.topic_covered,
            "completion_status": log.completion_status,
            "taught_date": log.taught_date.isoformat() if log.taught_date else None,
            "remarks": log.remarks,
        },
    }


@router.put("/syllabus/logs/{log_id}")
async def update_syllabus_log(
    log_id: str,
    payload: SyllabusLogUpdatePayload,
    session: AsyncSession = Depends(get_db_session),
    teacher: Dict[str, Any] = Depends(require_teacher),
):
    """
    Updates or marks complete a syllabus lesson log.
    """
    school_id = teacher.get("school_id") or get_current_school_id() or "sch-main"
    teacher_id = teacher["user_id"]

    log = await session.get(SyllabusLessonLog, log_id)
    if not log or log.school_id != school_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Syllabus lesson log '{log_id}' not found.",
        )

    # Verification: only owner or assigned subject teacher can edit
    if log.teacher_id != teacher_id:
        # Check if caller is assigned
        stmt_check = select(SubjectTeacherAssignment.id).where(
            SubjectTeacherAssignment.school_id == school_id,
            SubjectTeacherAssignment.section_id == log.section_id,
            SubjectTeacherAssignment.offering_id == log.subject_id,
            SubjectTeacherAssignment.teacher_id == teacher_id,
        )
        if not (await session.scalar(stmt_check)):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: You do not have permission to edit this lesson log.",
            )

    if payload.completion_status is not None:
        c_status = payload.completion_status.strip().upper()
        if c_status in ("IN_PROGRESS", "COMPLETED"):
            log.completion_status = c_status

    if payload.remarks is not None:
        log.remarks = payload.remarks.strip()

    if payload.unit_title is not None and payload.unit_title.strip():
        log.unit_title = payload.unit_title.strip()

    if payload.topic_covered is not None and payload.topic_covered.strip():
        log.topic_covered = payload.topic_covered.strip()

    if payload.unit_number is not None and payload.unit_number >= 1:
        log.unit_number = payload.unit_number

    if payload.taught_date is not None:
        log.taught_date = payload.taught_date

    log.updated_at = datetime.utcnow()
    await session.commit()

    return {
        "status": "success",
        "message": "Syllabus lesson topic updated successfully.",
        "data": {
            "id": log.id,
            "section_id": log.section_id,
            "subject_id": log.subject_id,
            "unit_number": log.unit_number,
            "unit_title": log.unit_title,
            "topic_covered": log.topic_covered,
            "completion_status": log.completion_status,
            "taught_date": log.taught_date.isoformat() if log.taught_date else None,
            "remarks": log.remarks,
        },
    }


# -----------------------------------------------------------------------------
# MC-T11: Digital Homework & Assignment Board Endpoints
# -----------------------------------------------------------------------------
@router.get("/assignments")
async def get_teacher_assignments(
    section_id: Optional[str] = Query(None, description="Filter by section ID"),
    subject_id: Optional[str] = Query(None, description="Filter by subject ID"),
    session: AsyncSession = Depends(get_db_session),
    teacher: Dict[str, Any] = Depends(require_teacher),
):
    """
    Returns assignments scoped strictly to sections/subjects taught by the logged-in teacher.
    """
    school_id = teacher.get("school_id") or get_current_school_id() or "sch-main"
    teacher_id = teacher["user_id"]
    session_id = await _resolve_active_session_id(session, school_id)

    # 1. Fetch authorized (section_id, offering_id) pairs
    sta_stmt = select(SubjectTeacherAssignment).where(
        SubjectTeacherAssignment.school_id == school_id,
        SubjectTeacherAssignment.session_id == session_id,
        SubjectTeacherAssignment.teacher_id == teacher_id,
    )
    sta_records = (await session.scalars(sta_stmt)).all()
    authorized_sections = {sta.section_id for sta in sta_records}
    authorized_pairs = {(sta.section_id, sta.offering_id) for sta in sta_records}

    # If caller filters by section_id, ensure caller is assigned to it
    if section_id:
        if section_id not in authorized_sections:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Forbidden: You are not assigned to section '{section_id}'.",
            )

    if not authorized_sections:
        return {"status": "success", "data": {"total_count": 0, "assignments": []}}

    # 2. Query Homework Assignments
    query = (
        select(Homework)
        .where(
            Homework.school_id == school_id,
            Homework.session_id == session_id,
        )
    )

    if section_id and subject_id and (section_id, subject_id) not in authorized_pairs:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You are not assigned to this subject in this section.",
        )

    if section_id:
        query = query.where(Homework.section_id == section_id)
    else:
        query = query.where(Homework.section_id.in_(list(authorized_sections)))

    if subject_id:
        query = query.where(Homework.offering_id == subject_id)

    query = query.order_by(Homework.due_date.desc(), Homework.created_at.desc())
    homework_list = [
        h for h in (await session.scalars(query)).all()
        if (h.section_id, h.offering_id) in authorized_pairs
    ]

    # 3. Batch lookup Class, Section, and Subject metadata
    sec_ids = list({h.section_id for h in homework_list})
    subj_ids = list({h.offering_id for h in homework_list})

    sec_map: Dict[str, Dict[str, str]] = {}
    if sec_ids:
        sec_stmt = (
            select(Section.id, Section.name, Class.name.label("class_name"))
            .join(Class, Section.class_id == Class.id)
            .where(Section.id.in_(sec_ids))
        )
        sec_rows = (await session.execute(sec_stmt)).all()
        for r in sec_rows:
            sec_map[r.id] = {"section_name": r.name, "class_name": r.class_name}

    subj_map: Dict[str, Dict[str, str]] = {}
    if subj_ids:
        sub_stmt = select(Subject.id, Subject.name, Subject.code).where(Subject.id.in_(subj_ids))
        sub_rows = (await session.execute(sub_stmt)).all()
        for r in sub_rows:
            subj_map[r.id] = {"subject_name": r.name, "subject_code": r.code or ""}

    today_date = date.today()
    items = []
    for h in homework_list:
        meta_sec = sec_map.get(h.section_id, {})
        meta_sub = subj_map.get(h.offering_id, {})
        assigned_d = h.assigned_date if h.assigned_date else (h.created_at.date() if h.created_at else today_date)

        items.append({
            "id": h.id,
            "section_id": h.section_id,
            "subject_id": h.offering_id,
            "teacher_id": h.teacher_id,
            "title": h.title,
            "description": h.description,
            "assigned_date": assigned_d.isoformat(),
            "due_date": h.due_date.isoformat(),
            "max_score": float(h.max_marks) if h.max_marks is not None else 10.0,
            "status": h.status,
            "is_past_due": h.due_date < today_date,
            "class_name": meta_sec.get("class_name", "Class"),
            "section_name": meta_sec.get("section_name", "Section"),
            "subject_name": meta_sub.get("subject_name", "Subject"),
            "subject_code": meta_sub.get("subject_code", ""),
            "created_at": h.created_at.isoformat() if h.created_at else None,
        })

    return {
        "status": "success",
        "data": {
            "total_count": len(items),
            "assignments": items,
        },
    }


@router.post("/assignments", status_code=status.HTTP_201_CREATED)
async def create_teacher_assignment(
    payload: HomeworkCreatePayload,
    session: AsyncSession = Depends(get_db_session),
    teacher: Dict[str, Any] = Depends(require_teacher),
):
    """
    Creates and broadcasts a new homework assignment to students in the section.
    """
    school_id = teacher.get("school_id") or get_current_school_id() or "sch-main"
    teacher_id = teacher["user_id"]
    session_id = await _resolve_active_session_id(session, school_id)

    # 1. Enforce Strict Subject Teacher Guard
    await _assert_subject_teacher_assignment(
        session=session,
        school_id=school_id,
        session_id=session_id,
        teacher_id=teacher_id,
        section_id=payload.section_id,
        subject_id=payload.subject_id,
    )

    # 2. Date Validation (HTTP 400 Bad Request)
    assigned_d = payload.assigned_date or date.today()
    if payload.due_date < assigned_d:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Due date cannot be earlier than assigned date",
        )

    if not payload.title or not payload.title.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Title cannot be empty.",
        )

    # 3. Create Homework Record
    hw = Homework(
        id=generate_hw_id(),
        school_id=school_id,
        session_id=session_id,
        section_id=payload.section_id,
        offering_id=payload.subject_id,
        teacher_id=teacher_id,
        title=payload.title.strip(),
        description=payload.description.strip() if payload.description else None,
        assigned_date=assigned_d,
        due_date=payload.due_date,
        max_marks=float(payload.max_score) if payload.max_score is not None else 10.0,
        status="ACTIVE",
    )
    session.add(hw)
    await session.flush()
    await queue_homework(session, hw, "HOMEWORK_ASSIGNED", teacher_id)

    # 4. Audit Log
    audit_entry = AuditLog(
        id=generate_id("aud"),
        actor_user_id=teacher_id,
        action="TEACHER_POSTED_HOMEWORK",
        target_type="section",
        target_id=payload.section_id,
        details=json.dumps({
            "homework_id": hw.id,
            "title": hw.title,
            "subject_id": payload.subject_id,
            "assigned_date": assigned_d.isoformat(),
            "due_date": payload.due_date.isoformat(),
            "max_score": float(hw.max_marks),
        }),
    )
    session.add(audit_entry)
    await session.commit()

    return {
        "status": "success",
        "message": "Homework assignment created successfully.",
        "data": {
            "id": hw.id,
            "section_id": hw.section_id,
            "subject_id": hw.offering_id,
            "title": hw.title,
            "description": hw.description,
            "assigned_date": hw.assigned_date.isoformat() if hw.assigned_date else assigned_d.isoformat(),
            "due_date": hw.due_date.isoformat(),
            "max_score": float(hw.max_marks),
            "status": hw.status,
            "is_past_due": hw.due_date < date.today(),
            "created_at": hw.created_at.isoformat() if hw.created_at else None,
        },
    }


@router.put("/assignments/{assignment_id}")
async def update_teacher_assignment(
    assignment_id: str,
    payload: HomeworkUpdatePayload,
    session: AsyncSession = Depends(get_db_session),
    teacher: Dict[str, Any] = Depends(require_teacher),
):
    """
    Changes a homework assignment owned by the teacher. Parents hear about a new title,
    due date or instructions once, however many quick edits the teacher makes.
    """
    school_id = teacher.get("school_id") or get_current_school_id() or "sch-main"
    teacher_id = teacher["user_id"]

    hw = await session.scalar(
        select(Homework).where(Homework.id == assignment_id, Homework.school_id == school_id).with_for_update()
    )
    if not hw:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Homework assignment '{assignment_id}' not found.",
        )
    if hw.teacher_id != teacher_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You can only change your own homework assignments.",
        )
    title = payload.title.strip()
    if not title:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Title cannot be empty.")
    if hw.assigned_date and payload.due_date < hw.assigned_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Due date cannot be earlier than assigned date",
        )

    before = {"title": hw.title, "description": hw.description, "due_date": hw.due_date.isoformat()}
    hw.title = title
    hw.description = (payload.description or "").strip() or None
    hw.due_date = payload.due_date
    hw.max_marks = payload.max_score
    after = {"title": hw.title, "description": hw.description, "due_date": hw.due_date.isoformat()}
    if before != after:
        hw.notification_revision += 1
        await session.flush()
        await cancel_queued(session, school_id, "homework", hw.id)
        await queue_homework(session, hw, "HOMEWORK_UPDATED", teacher_id)

    session.add(AuditLog(
        id=generate_id("aud"),
        school_id=school_id,
        actor_user_id=teacher_id,
        action="TEACHER_UPDATED_HOMEWORK",
        target_type="homework_assignment",
        target_id=hw.id,
        details=json.dumps({"before": before, "after": after, "max_score": float(hw.max_marks)}),
    ))
    await session.commit()

    return {
        "status": "success",
        "message": "Homework assignment updated successfully.",
        "data": {"id": hw.id, **after, "max_score": float(hw.max_marks), "is_past_due": hw.due_date < date.today()},
    }


@router.delete("/assignments/{assignment_id}")
async def delete_teacher_assignment(
    assignment_id: str,
    session: AsyncSession = Depends(get_db_session),
    teacher: Dict[str, Any] = Depends(require_teacher),
):
    """
    Deletes a homework assignment owned by the teacher.
    """
    school_id = teacher.get("school_id") or get_current_school_id() or "sch-main"
    teacher_id = teacher["user_id"]

    hw = await session.get(Homework, assignment_id)
    if not hw or hw.school_id != school_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Homework assignment '{assignment_id}' not found.",
        )

    # Enforce ownership
    if hw.teacher_id != teacher_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You can only delete your own homework assignments.",
        )

    target_sec_id = hw.section_id
    hw_title = hw.title
    revision = str(hw.notification_revision)
    snapshot = await homework_snapshot(session, hw)

    await session.delete(hw)
    await session.flush()
    await cancel_queued(session, school_id, "homework", assignment_id)
    # Only families who already heard about this homework hear that it was cancelled.
    await queue_fanout(
        session, school_id, "HOMEWORK_CANCELLED", assignment_id,
        revision=revision, actor_id=teacher_id, only_earlier=True, snapshot=snapshot,
    )

    # Audit Log
    audit_entry = AuditLog(
        id=generate_id("aud"),
        actor_user_id=teacher_id,
        action="TEACHER_DELETED_HOMEWORK",
        target_type="section",
        target_id=target_sec_id,
        details=json.dumps({
            "homework_id": assignment_id,
            "title": hw_title,
        }),
    )
    session.add(audit_entry)

    await session.commit()

    return {
        "status": "success",
        "message": "Homework assignment deleted successfully.",
    }
