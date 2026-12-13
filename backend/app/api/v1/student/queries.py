import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.student.deps import require_student
from app.db.base import generate_id
from app.db.session import get_db_session
from app.models.academic import AcademicYear, Class, ClassSubject, Section, Subject
from app.models.audit import AuditLog
from app.models.principal import SubjectTeacherAssignment
from app.models.portal_extensions import StudentAcademicQuery, SyllabusLessonLog, generate_saq_id
from app.models.student_lifecycle import StudentEnrollment, StudentProfile
from app.models.user import User

router = APIRouter(prefix="/queries", tags=["Student Academic Queries & Doubt Clearance"])


# -----------------------------------------------------------------------------
# Schemas
# -----------------------------------------------------------------------------
class CreateAcademicQueryRequest(BaseModel):
    subject_id: str
    syllabus_log_id: Optional[str] = None
    question_title: str = Field(..., min_length=5, max_length=255)
    question_body: str = Field(..., min_length=10)


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------
async def _resolve_student_and_placement(
    session: AsyncSession, user_id: str
) -> tuple[StudentProfile, StudentEnrollment, Class, Section]:
    stmt_sp = select(StudentProfile).where(StudentProfile.user_id == user_id)
    sp = (await session.execute(stmt_sp)).scalar_one_or_none()
    if not sp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student profile not found.",
        )

    stmt_enr = (
        select(StudentEnrollment, Class, Section)
        .join(Class, StudentEnrollment.class_id == Class.id)
        .join(Section, StudentEnrollment.section_id == Section.id)
        .where(
            StudentEnrollment.student_id == sp.id,
            StudentEnrollment.status == "ACTIVE",
        )
        .order_by(StudentEnrollment.created_at.desc())
        .limit(1)
    )
    row = (await session.execute(stmt_enr)).first()
    if not row:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Active class/section enrollment not found for student.",
        )

    enr, cls, sec = row
    return sp, enr, cls, sec


# -----------------------------------------------------------------------------
# Endpoints
# -----------------------------------------------------------------------------
@router.get("")
async def get_student_academic_queries(
    subject_id: Optional[str] = Query(None),
    view_mode: str = Query("MY_QUERIES", description="'MY_QUERIES' or 'SECTION_FAQ'"),
    current_user: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Returns the student's academic doubt queries or published section FAQ items,
    along with inherited curriculum subjects and taught syllabus lesson topics.
    """
    user_id = current_user.get("user_id") or current_user.get("sub")
    school_id = current_user.get("school_id") or "sch-main"

    sp, enr, cls, sec = await _resolve_student_and_placement(session, user_id)

    # 1. Inherited Subjects for the Class (PP-07)
    stmt_subs = (
        select(Subject, ClassSubject.is_core)
        .join(ClassSubject, Subject.id == ClassSubject.subject_id)
        .where(
            ClassSubject.class_id == cls.id,
            Subject.is_active == True,
        )
        .order_by(Subject.name.asc())
    )
    subs_rows = (await session.execute(stmt_subs)).all()

    # Get Assigned Faculty for each subject (PP-05)
    stmt_stas = (
        select(SubjectTeacherAssignment, User)
        .join(User, SubjectTeacherAssignment.teacher_id == User.id)
        .where(SubjectTeacherAssignment.section_id == sec.id)
    )
    sta_rows = (await session.execute(stmt_stas)).all()
    teacher_by_sub = {sta.offering_id: u.name for sta, u in sta_rows}

    inherited_subjects = [
        {
            "id": s.id,
            "name": s.name,
            "code": s.code or "",
            "is_core": is_core,
            "teacher_name": teacher_by_sub.get(s.id, "Faculty Allocated"),
        }
        for s, is_core in subs_rows
    ]

    # 2. Taught Syllabus Topics in Section (MC-T10)
    stmt_topics = (
        select(SyllabusLessonLog)
        .where(
            SyllabusLessonLog.section_id == sec.id,
            SyllabusLessonLog.school_id == school_id,
        )
        .order_by(SyllabusLessonLog.unit_number.asc(), SyllabusLessonLog.created_at.desc())
    )
    topics_rows = (await session.execute(stmt_topics)).scalars().all()
    syllabus_topics = [
        {
            "id": t.id,
            "subject_id": t.subject_id,
            "unit_number": t.unit_number,
            "unit_title": t.unit_title,
            "topic_covered": t.topic_covered,
            "completion_status": t.completion_status,
        }
        for t in topics_rows
    ]

    # Map topics for quick lookup
    topic_map = {t.id: f"Unit {t.unit_number}: {t.topic_covered}" for t in topics_rows}
    subject_map = {s.id: (s.name, s.code or "") for s, _ in subs_rows}

    # 3. Fetch Queries
    base_query = (
        select(StudentAcademicQuery, User.name.label("teacher_name"))
        .outerjoin(User, StudentAcademicQuery.assigned_teacher_id == User.id)
        .where(StudentAcademicQuery.school_id == school_id)
    )

    if view_mode == "SECTION_FAQ":
        base_query = base_query.where(
            StudentAcademicQuery.section_id == sec.id,
            StudentAcademicQuery.is_published_to_section_faq == True,
        )
    else:
        base_query = base_query.where(StudentAcademicQuery.student_id == sp.id)

    if subject_id:
        base_query = base_query.where(StudentAcademicQuery.subject_id == subject_id)

    base_query = base_query.order_by(desc(StudentAcademicQuery.created_at))
    query_results = (await session.execute(base_query)).all()

    items = []
    for q, t_name in query_results:
        sub_info = subject_map.get(q.subject_id, ("Subject", "SUB"))
        items.append({
            "id": q.id,
            "subject_id": q.subject_id,
            "subject_name": sub_info[0],
            "subject_code": sub_info[1],
            "syllabus_log_id": q.syllabus_log_id,
            "syllabus_topic": topic_map.get(q.syllabus_log_id) if q.syllabus_log_id else None,
            "assigned_teacher_id": q.assigned_teacher_id,
            "assigned_teacher_name": t_name or teacher_by_sub.get(q.subject_id, "Subject Faculty"),
            "question_title": q.question_title,
            "question_body": q.question_body,
            "status": q.status,
            "teacher_reply": q.teacher_reply,
            "replied_at": q.replied_at.isoformat() if q.replied_at else None,
            "is_published_to_section_faq": q.is_published_to_section_faq,
            "created_at": q.created_at.isoformat(),
            "updated_at": q.updated_at.isoformat(),
            "is_own_query": q.student_id == sp.id,
        })

    return {
        "view_mode": view_mode,
        "class_name": cls.name,
        "section_name": sec.name,
        "queries": items,
        "inherited_subjects": inherited_subjects,
        "syllabus_topics": syllabus_topics,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_academic_query(
    payload: CreateAcademicQueryRequest,
    current_user: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Posts a contextual academic doubt routed directly to the student's assigned subject faculty,
    with curriculum verification and rate-limiting safeguards.
    """
    user_id = current_user.get("user_id") or current_user.get("sub")
    school_id = current_user.get("school_id") or "sch-main"

    sp, enr, cls, sec = await _resolve_student_and_placement(session, user_id)

    # 1. Curriculum Inheritance Guard (PP-07)
    stmt_check_sub = select(ClassSubject.id).where(
        ClassSubject.class_id == cls.id,
        ClassSubject.subject_id == payload.subject_id,
    )
    is_inherited = (await session.execute(stmt_check_sub)).scalar_one_or_none()
    if not is_inherited:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Subject is not part of student's class curriculum.",
        )

    # 2. Syllabus Topic Scope Check (MC-T10)
    if payload.syllabus_log_id:
        stmt_check_topic = select(SyllabusLessonLog.id).where(
            SyllabusLessonLog.id == payload.syllabus_log_id,
            SyllabusLessonLog.section_id == sec.id,
            SyllabusLessonLog.subject_id == payload.subject_id,
        )
        topic_valid = (await session.execute(stmt_check_topic)).scalar_one_or_none()
        if not topic_valid:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Syllabus topic does not belong to this section and subject.",
            )

    # 3. Subject Teacher Auto-Routing (PP-05)
    stmt_teacher = select(SubjectTeacherAssignment.teacher_id).where(
        SubjectTeacherAssignment.section_id == sec.id,
        SubjectTeacherAssignment.offering_id == payload.subject_id,
    )
    assigned_teacher_id = (await session.execute(stmt_teacher)).scalar_one_or_none()

    # 4. Rate-Limit Guard: Max 5 OPEN queries per subject per student
    stmt_open_count = select(func.count(StudentAcademicQuery.id)).where(
        StudentAcademicQuery.student_id == sp.id,
        StudentAcademicQuery.subject_id == payload.subject_id,
        StudentAcademicQuery.status == "OPEN",
    )
    open_count = (await session.execute(stmt_open_count)).scalar() or 0
    if open_count >= 5:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Maximum 5 open queries allowed per subject. Please close resolved queries before submitting new ones.",
        )

    # 5. Insert Query
    now_utc = datetime.now(timezone.utc)
    new_query = StudentAcademicQuery(
        id=generate_saq_id(),
        school_id=school_id,
        student_id=sp.id,
        section_id=sec.id,
        subject_id=payload.subject_id,
        syllabus_log_id=payload.syllabus_log_id,
        assigned_teacher_id=assigned_teacher_id,
        question_title=payload.question_title.strip(),
        question_body=payload.question_body.strip(),
        status="OPEN",
        teacher_reply=None,
        replied_at=None,
        is_published_to_section_faq=False,
        created_at=now_utc,
        updated_at=now_utc,
    )
    session.add(new_query)
    await session.flush()

    # 6. Audit Trail Emission
    audit = AuditLog(
        id=generate_id("aud"),
        actor_user_id=user_id,
        action="STUDENT_POSTED_ACADEMIC_QUERY",
        target_type="academic_query",
        target_id=str(new_query.id),
        details=json.dumps({
            "query_id": new_query.id,
            "student_id": sp.id,
            "section_id": sec.id,
            "subject_id": payload.subject_id,
            "assigned_teacher_id": assigned_teacher_id,
            "question_title": new_query.question_title,
        }),
    )
    session.add(audit)
    await session.commit()

    return {
        "success": True,
        "query_id": new_query.id,
        "assigned_teacher_id": assigned_teacher_id,
        "status": new_query.status,
        "created_at": new_query.created_at.isoformat(),
        "message": "Academic query posted and routed to subject faculty.",
    }


@router.patch("/{query_id}/close")
async def close_academic_query(
    query_id: str,
    current_user: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Allows a student to mark their academic query as CLOSED once satisfied.
    """
    user_id = current_user.get("user_id") or current_user.get("sub")
    school_id = current_user.get("school_id") or "sch-main"

    sp, _, _, _ = await _resolve_student_and_placement(session, user_id)

    stmt_q = select(StudentAcademicQuery).where(
        StudentAcademicQuery.id == query_id,
        StudentAcademicQuery.school_id == school_id,
    )
    query_obj = (await session.execute(stmt_q)).scalar_one_or_none()

    if not query_obj:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Academic query not found.",
        )

    if query_obj.student_id != sp.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only close your own queries.",
        )

    now_utc = datetime.now(timezone.utc)
    query_obj.status = "CLOSED"
    query_obj.updated_at = now_utc

    # Audit Trail Emission
    audit = AuditLog(
        id=generate_id("aud"),
        actor_user_id=user_id,
        action="STUDENT_CLOSED_ACADEMIC_QUERY",
        target_type="academic_query",
        target_id=str(query_obj.id),
        details=json.dumps({
            "query_id": query_obj.id,
            "student_id": sp.id,
            "status": "CLOSED",
        }),
    )
    session.add(audit)
    await session.commit()

    return {
        "success": True,
        "query_id": query_obj.id,
        "status": query_obj.status,
        "message": "Academic query closed successfully.",
    }
