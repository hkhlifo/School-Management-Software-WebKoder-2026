from datetime import date, datetime
from typing import Any, Dict, List, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.parent.deps import require_parent, validate_parent_of_student
from app.db.session import get_db_session
from app.models.academic import AcademicYear, Class, ClassSubject, Section, Subject
from app.models.portal_extensions import (
    StudentSyllabusRevisionState,
    SyllabusLessonLog,
)
from app.models.principal import SubjectTeacherAssignment
from app.models.student_lifecycle import StudentEnrollment, StudentProfile
from app.models.user import User

router = APIRouter(prefix="/syllabus", tags=["Parent Ward Syllabus Oversight"])


@router.get("")
async def get_parent_ward_syllabus(
    student_id: str = Query(..., description="Target ward student ID"),
    subject_id: Optional[str] = Query(None, description="Optional subject ID filter"),
    current_user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
):
    """
    MC-P08: Live Syllabus Lesson Tracker with Child Confidence Overlay.
    Combines inherited class_subjects, teacher daily lesson logs, and student personal revision states.
    """
    sid = str(student_id)
    # 1. Enforce IDOR and custody guard
    await validate_parent_of_student(sid, current_user, session)

    sp = await session.get(StudentProfile, sid)
    if not sp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student profile not found.",
        )

    # 2. Resolve Active Enrollment
    stmt_enr = (
        select(StudentEnrollment, Class, Section, AcademicYear)
        .join(Class, StudentEnrollment.class_id == Class.id)
        .outerjoin(Section, StudentEnrollment.section_id == Section.id)
        .outerjoin(AcademicYear, StudentEnrollment.academic_year_id == AcademicYear.id)
        .where(
            StudentEnrollment.student_id == sp.id,
            StudentEnrollment.status.in_(["ACTIVE", "PROMOTED", "ENROLLED"]),
        )
        .order_by(StudentEnrollment.created_at.desc())
        .limit(1)
    )
    enr_row = (await session.execute(stmt_enr)).first()
    if not enr_row or not enr_row[2]:
        return {
            "status": "success",
            "student_id": sp.id,
            "student_name": sp.full_name,
            "overall_summary": {
                "total_subjects": 0,
                "total_topics_logged": 0,
                "completed_topics_count": 0,
                "in_progress_topics_count": 0,
                "overall_completion_percentage": 0.0,
            },
            "subjects": [],
        }

    enr, cls, sec, ay = enr_row
    section_id = sec.id
    class_id = cls.id
    session_id = ay.id if ay else enr.academic_year_id

    # 3. Inherited Class Subjects (PP-07)
    stmt_sub = (
        select(Subject)
        .join(ClassSubject, ClassSubject.subject_id == Subject.id)
        .where(ClassSubject.class_id == class_id)
        .order_by(Subject.name.asc())
    )
    if subject_id:
        stmt_sub = stmt_sub.where(Subject.id == subject_id)

    subjects = (await session.execute(stmt_sub)).scalars().all()

    # 4. Map assigned Subject Teachers (PP-05) for this section
    sta_map: Dict[str, str] = {}
    stmt_sta = (
        select(SubjectTeacherAssignment, User.name)
        .join(User, SubjectTeacherAssignment.teacher_id == User.id)
        .where(SubjectTeacherAssignment.section_id == section_id)
    )
    if session_id:
        stmt_sta = stmt_sta.where(SubjectTeacherAssignment.session_id == session_id)

    sta_rows = (await session.execute(stmt_sta)).all()
    for sta, teacher_name in sta_rows:
        sta_map[sta.offering_id] = teacher_name

    # 5. Fetch all syllabus lesson logs for this section
    stmt_logs = (
        select(SyllabusLessonLog, User)
        .outerjoin(User, SyllabusLessonLog.teacher_id == User.id)
        .where(SyllabusLessonLog.section_id == section_id)
        .order_by(
            SyllabusLessonLog.unit_number.asc(),
            SyllabusLessonLog.taught_date.asc(),
            SyllabusLessonLog.created_at.asc(),
        )
    )
    log_rows = (await session.execute(stmt_logs)).all()

    # 6. Fetch Student Revision States for this ward
    log_ids = [l.id for l, _ in log_rows]
    rev_map: Dict[str, StudentSyllabusRevisionState] = {}
    if log_ids:
        stmt_rev = select(StudentSyllabusRevisionState).where(
            StudentSyllabusRevisionState.syllabus_log_id.in_(log_ids),
            StudentSyllabusRevisionState.student_id == sp.id,
        )
        rev_records = (await session.execute(stmt_rev)).scalars().all()
        for r in rev_records:
            rev_map[r.syllabus_log_id] = r

    # Group logs by subject_id
    logs_by_subject: Dict[str, List[tuple]] = {}
    for l, tch in log_rows:
        logs_by_subject.setdefault(l.subject_id, []).append((l, tch))

    # 7. Build per-subject cards & cumulative telemetry
    overall_total_topics = 0
    overall_completed_topics = 0
    overall_in_progress_topics = 0
    confident_total = 0
    needs_practice_total = 0
    struggling_total = 0

    subjects_output: List[Dict[str, Any]] = []

    for s in subjects:
        subj_logs = logs_by_subject.get(s.id, [])
        total_sub_topics = len(subj_logs)
        completed_count = sum(1 for l, _ in subj_logs if l.completion_status == "COMPLETED")
        in_progress_count = total_sub_topics - completed_count
        completion_pct = (
            round((completed_count / total_sub_topics) * 100.0, 1)
            if total_sub_topics > 0
            else 0.0
        )

        overall_total_topics += total_sub_topics
        overall_completed_topics += completed_count
        overall_in_progress_topics += in_progress_count

        assigned_teacher = sta_map.get(s.id)

        # Build topic list
        topics_list: List[Dict[str, Any]] = []
        for l, tch in subj_logs:
            rev = rev_map.get(l.id)
            conf = rev.confidence_level if rev else "UNMARKED"
            conf_norm = conf.upper()
            if conf_norm in ["CONFIDENT"]:
                confident_total += 1
            elif conf_norm in ["NEEDS_PRACTICE", "NEEDS_REVISION"]:
                needs_practice_total += 1
            elif conf_norm in ["STRUGGLING", "DOUBT"]:
                struggling_total += 1

            topics_list.append({
                "log_id": l.id,
                "id": l.id,
                "unit_number": l.unit_number,
                "unit_title": l.unit_title,
                "topic_covered": l.topic_covered,
                "completion_status": l.completion_status,
                "taught_date": l.taught_date.isoformat(),
                "teacher_remarks": l.remarks,
                "teacher_name": tch.name if tch else assigned_teacher,
                "student_confidence": conf,
                "student_confidence_level": conf,
                "student_revision_notes": rev.personal_notes if rev else None,
            })

        subjects_output.append({
            "subject_id": s.id,
            "subject_name": s.name,
            "subject_code": s.code,
            "assigned_teacher": assigned_teacher,
            "total_topics": total_sub_topics,
            "completed_topics": completed_count,
            "in_progress_topics": in_progress_count,
            "completion_percentage": completion_pct,
            "topics": topics_list,
        })

    overall_completion_pct = (
        round((overall_completed_topics / overall_total_topics) * 100.0, 1)
        if overall_total_topics > 0
        else 0.0
    )

    return {
        "status": "success",
        "student_id": sp.id,
        "student_name": sp.full_name,
        "class_name": cls.name,
        "section_name": sec.name,
        "overall_summary": {
            "total_subjects": len(subjects),
            "total_topics_logged": overall_total_topics,
            "completed_topics_count": overall_completed_topics,
            "in_progress_topics_count": overall_in_progress_topics,
            "overall_completion_percentage": overall_completion_pct,
            "confidence_breakdown": {
                "confident_count": confident_total,
                "needs_practice_count": needs_practice_total,
                "struggling_count": struggling_total,
            },
        },
        "subjects": subjects_output,
        "data": subjects_output,
    }
