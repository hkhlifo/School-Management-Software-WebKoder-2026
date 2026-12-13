import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.student.deps import require_student
from app.db.base import generate_id
from app.db.session import get_db_session
from app.models.academic import AcademicYear, Class, ClassSubject, Section, Subject
from app.models.audit import AuditLog
from app.models.portal_extensions import (
    StudentSyllabusRevisionState,
    SyllabusLessonLog,
    generate_ssrs_id,
)
from app.models.principal import SubjectTeacherAssignment
from app.models.student_lifecycle import StudentEnrollment, StudentProfile
from app.models.user import User

router = APIRouter(prefix="/syllabus", tags=["Student Syllabus & Revision Tracker"])


class SyllabusRevisionPayload(BaseModel):
    confidence_level: str = Field(..., description="CONFIDENT, NEEDS_REVISION, or DOUBT")
    personal_notes: Optional[str] = Field(None, max_length=1000, description="Personal revision notes")


async def _resolve_student_active_context(session: AsyncSession, user_id: str):
    stmt_sp = select(StudentProfile).where(StudentProfile.user_id == user_id).limit(1)
    sp = (await session.execute(stmt_sp)).scalar_one_or_none()
    if not sp:
        raise HTTPException(status_code=404, detail="Student profile not found.")

    stmt_enr = (
        select(StudentEnrollment, AcademicYear, Class, Section)
        .join(AcademicYear, StudentEnrollment.academic_year_id == AcademicYear.id)
        .join(Class, StudentEnrollment.class_id == Class.id)
        .outerjoin(Section, StudentEnrollment.section_id == Section.id)
        .where(
            StudentEnrollment.student_id == sp.id,
            StudentEnrollment.status == "ACTIVE",
        )
        .order_by(AcademicYear.start_date.desc())
        .limit(1)
    )
    enr_row = (await session.execute(stmt_enr)).first()

    section_id = None
    class_id = None
    session_id = None

    if enr_row:
        enr, ay, cls, sec = enr_row
        section_id = sec.id if sec else None
        class_id = cls.id
        session_id = ay.id
    elif sp.current_academic_year_id:
        session_id = sp.current_academic_year_id

    return sp, section_id, class_id, session_id


@router.get("")
async def get_student_syllabus(
    subject_id: Optional[str] = Query(None, description="Optional subject ID filter"),
    caller: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
):
    """
    MC-S08: Fetches syllabus progress, teacher lesson logs, and student's personal revision states
    across all class-inherited subjects.
    """
    user_id = caller["user_id"]
    sp, section_id, class_id, session_id = await _resolve_student_active_context(session, user_id)

    if not class_id or not section_id:
        return {
            "overall_summary": {
                "total_subjects": 0,
                "total_topics_logged": 0,
                "completed_topics_count": 0,
                "in_progress_topics_count": 0,
                "overall_completion_percentage": 0.0,
                "revision_breakdown": {
                    "confident_count": 0,
                    "needs_revision_count": 0,
                    "doubt_count": 0,
                    "unmarked_count": 0,
                },
            },
            "subjects": [],
        }

    # 1. Inherited Class Subjects (PP-07)
    stmt_sub = (
        select(Subject)
        .join(ClassSubject, ClassSubject.subject_id == Subject.id)
        .where(ClassSubject.class_id == class_id)
        .order_by(Subject.name.asc())
    )
    if subject_id:
        stmt_sub = stmt_sub.where(Subject.id == subject_id)

    subjects = (await session.execute(stmt_sub)).scalars().all()

    # 2. Map assigned Subject Teachers (PP-05) for this section
    sta_map: Dict[str, str] = {}
    stmt_sta = (
        select(SubjectTeacherAssignment, User.name)
        .join(User, SubjectTeacherAssignment.teacher_id == User.id)
        .where(
            SubjectTeacherAssignment.section_id == section_id,
        )
    )
    if session_id:
        stmt_sta = stmt_sta.where(SubjectTeacherAssignment.session_id == session_id)

    sta_rows = (await session.execute(stmt_sta)).all()
    for sta, teacher_name in sta_rows:
        sta_map[sta.offering_id] = teacher_name

    # 3. Fetch all syllabus lesson logs for this section
    stmt_logs = (
        select(SyllabusLessonLog)
        .where(SyllabusLessonLog.section_id == section_id)
        .order_by(
            SyllabusLessonLog.unit_number.asc(),
            SyllabusLessonLog.taught_date.asc(),
            SyllabusLessonLog.created_at.asc(),
        )
    )
    all_logs = (await session.execute(stmt_logs)).scalars().all()

    # 4. Fetch all revision states for this student
    log_ids = [l.id for l in all_logs]
    rev_map: Dict[str, StudentSyllabusRevisionState] = {}
    if log_ids:
        stmt_rev = select(StudentSyllabusRevisionState).where(
            StudentSyllabusRevisionState.syllabus_log_id.in_(log_ids),
            StudentSyllabusRevisionState.student_id == sp.id,
        )
        rev_records = (await session.execute(stmt_rev)).scalars().all()
        for r in rev_records:
            rev_map[r.syllabus_log_id] = r

    # Group logs by subject
    logs_by_subject: Dict[str, List[SyllabusLessonLog]] = {}
    for l in all_logs:
        logs_by_subject.setdefault(l.subject_id, []).append(l)

    # 5. Build per-subject cards & cumulative telemetry
    overall_total_topics = 0
    overall_completed_topics = 0
    overall_in_progress_topics = 0
    confident_count = 0
    needs_revision_count = 0
    doubt_count = 0

    subjects_data: List[Dict[str, Any]] = []

    for s in subjects:
        subj_logs = logs_by_subject.get(s.id, [])
        total_sub_topics = len(subj_logs)
        completed_sub_topics = sum(1 for l in subj_logs if (l.completion_status or "").upper() == "COMPLETED")
        sub_completion_pct = round((completed_sub_topics / total_sub_topics) * 100.0, 1) if total_sub_topics > 0 else 0.0

        overall_total_topics += total_sub_topics
        overall_completed_topics += completed_sub_topics
        overall_in_progress_topics += (total_sub_topics - completed_sub_topics)

        formatted_logs: List[Dict[str, Any]] = []
        for l in subj_logs:
            rev = rev_map.get(l.id)
            student_rev_payload = None
            if rev:
                c_level = rev.confidence_level.upper()
                if c_level == "CONFIDENT":
                    confident_count += 1
                elif c_level == "NEEDS_REVISION":
                    needs_revision_count += 1
                elif c_level == "DOUBT":
                    doubt_count += 1

                student_rev_payload = {
                    "confidence_level": rev.confidence_level,
                    "personal_notes": rev.personal_notes,
                    "updated_at": rev.updated_at.isoformat() if rev.updated_at else "",
                }

            unit_text = f"Unit {l.unit_number}: {l.unit_title}" if l.unit_number else l.unit_title
            formatted_logs.append({
                "log_id": l.id,
                "unit_or_chapter": unit_text,
                "topic_title": l.topic_covered,
                "lesson_notes": l.remarks,
                "teacher_status": "COMPLETED" if (l.completion_status or "").upper() == "COMPLETED" else "IN_PROGRESS",
                "logged_date": l.taught_date.isoformat() if l.taught_date else "",
                "student_revision": student_rev_payload,
            })

        teacher_name = sta_map.get(s.id)

        subjects_data.append({
            "subject_id": s.id,
            "subject_name": s.name,
            "subject_code": s.code,
            "teacher_name": teacher_name,
            "total_topics": total_sub_topics,
            "completed_topics": completed_sub_topics,
            "completion_percentage": sub_completion_pct,
            "logs": formatted_logs,
        })

    overall_pct = round((overall_completed_topics / overall_total_topics) * 100.0, 1) if overall_total_topics > 0 else 0.0
    unmarked_count = max(0, overall_total_topics - (confident_count + needs_revision_count + doubt_count))

    return {
        "overall_summary": {
            "total_subjects": len(subjects),
            "total_topics_logged": overall_total_topics,
            "completed_topics_count": overall_completed_topics,
            "in_progress_topics_count": overall_in_progress_topics,
            "overall_completion_percentage": overall_pct,
            "revision_breakdown": {
                "confident_count": confident_count,
                "needs_revision_count": needs_revision_count,
                "doubt_count": doubt_count,
                "unmarked_count": unmarked_count,
            },
        },
        "subjects": subjects_data,
    }


@router.put("/logs/{log_id}/revision", status_code=status.HTTP_200_OK)
async def update_student_syllabus_revision(
    log_id: str,
    payload: SyllabusRevisionPayload,
    caller: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
):
    """
    MC-S08: Tags student personal revision confidence and optional study notes
    against a teacher's syllabus log. Enforces section scope isolation.
    """
    user_id = caller["user_id"]
    sp, section_id, class_id, session_id = await _resolve_student_active_context(session, user_id)

    # 1. Fetch Syllabus Lesson Log
    log = await session.get(SyllabusLessonLog, log_id)
    if not log:
        raise HTTPException(status_code=404, detail=f"Syllabus log '{log_id}' not found.")

    # 2. Section Scope Protection
    if log.section_id != section_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You cannot modify revision tags for another section's syllabus.",
        )

    # 3. Validate confidence level
    conf = payload.confidence_level.strip().upper()
    if conf not in ("CONFIDENT", "NEEDS_REVISION", "DOUBT"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid confidence_level. Must be CONFIDENT, NEEDS_REVISION, or DOUBT.",
        )

    # 4. Atomic Upsert of StudentSyllabusRevisionState
    stmt_rev = select(StudentSyllabusRevisionState).where(
        StudentSyllabusRevisionState.syllabus_log_id == log_id,
        StudentSyllabusRevisionState.student_id == sp.id,
    )
    rev = (await session.execute(stmt_rev)).scalar_one_or_none()

    now = datetime.utcnow()
    clean_notes = payload.personal_notes.strip() if payload.personal_notes else None

    if rev:
        rev.confidence_level = conf
        rev.personal_notes = clean_notes
        rev.updated_at = now
    else:
        rev = StudentSyllabusRevisionState(
            id=generate_ssrs_id(),
            school_id=log.school_id,
            syllabus_log_id=log_id,
            student_id=sp.id,
            confidence_level=conf,
            personal_notes=clean_notes,
            updated_at=now,
        )
        session.add(rev)

    # 5. Audit Trail Emission (AP-10)
    audit = AuditLog(
        id=generate_id("aud"),
        actor_user_id=user_id,
        action="STUDENT_UPDATED_SYLLABUS_REVISION",
        target_type="syllabus_log",
        target_id=str(log_id),
        details=json.dumps({
            "log_id": log_id,
            "student_id": sp.id,
            "section_id": log.section_id,
            "confidence_level": conf,
            "has_notes": bool(clean_notes),
            "updated_at": now.isoformat(),
        }),
    )
    session.add(audit)
    await session.commit()

    return {
        "status": "success",
        "message": "Syllabus revision state updated successfully.",
        "data": {
            "log_id": log_id,
            "confidence_level": rev.confidence_level,
            "personal_notes": rev.personal_notes,
            "updated_at": rev.updated_at.isoformat(),
        },
    }
