from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.parent.deps import require_parent, validate_parent_of_student
from app.db.session import get_db_session
from app.models.academic import AcademicYear, Class, ClassSubject, Section, Subject
from app.models.portal_extensions import (
    Homework,
    HomeworkSubmission,
    StudentAssignmentSubmission,
)
from app.models.student_lifecycle import StudentEnrollment, StudentProfile
from app.models.user import User

router = APIRouter(prefix="/assignments", tags=["Parent Ward Assignments Oversight"])


@router.get("")
async def get_parent_ward_assignments(
    student_id: str = Query(..., description="Target ward student ID"),
    subject_id: Optional[str] = Query(None, description="Filter by subject ID"),
    status: Optional[str] = Query(None, description="PENDING, SUBMITTED, OVERDUE"),
    current_user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
):
    """
    MC-P07: Read-only homework oversight for guardian.
    Queries section assignments created by teachers (MC-T11) and left-joins the student's submission record (MC-S07).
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
        select(StudentEnrollment, Class, Section)
        .join(Class, StudentEnrollment.class_id == Class.id)
        .outerjoin(Section, StudentEnrollment.section_id == Section.id)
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
            "summary": {
                "total_assignments": 0,
                "pending_count": 0,
                "submitted_count": 0,
                "overdue_count": 0,
            },
            "subjects_filter_list": [],
            "assignments": [],
        }

    enr, cls, sec = enr_row
    section_id = sec.id
    class_id = cls.id

    # 3. Inherited Subjects for Filter Dropdown
    stmt_sub = (
        select(Subject)
        .join(ClassSubject, ClassSubject.subject_id == Subject.id)
        .where(ClassSubject.class_id == class_id)
        .order_by(Subject.name.asc())
    )
    sub_rows = (await session.execute(stmt_sub)).scalars().all()
    subjects_filter_list = [
        {"subject_id": s.id, "subject_name": s.name, "subject_code": s.code}
        for s in sub_rows
    ]

    # 4. Query Homework Assignments for section (non-draft)
    stmt_hw = (
        select(Homework, User)
        .outerjoin(User, Homework.teacher_id == User.id)
        .where(
            Homework.section_id == section_id,
            Homework.status != "DRAFT",
        )
    )
    if subject_id:
        stmt_hw = stmt_hw.where(Homework.offering_id == subject_id)

    stmt_hw = stmt_hw.order_by(Homework.due_date.asc(), Homework.created_at.desc())
    hw_rows = (await session.execute(stmt_hw)).all()

    # 5. Fetch Submissions for student
    hw_ids = [hw.id for hw, _ in hw_rows]
    sas_map: Dict[str, StudentAssignmentSubmission] = {}
    hws_map: Dict[str, HomeworkSubmission] = {}

    if hw_ids:
        stmt_sas = select(StudentAssignmentSubmission).where(
            StudentAssignmentSubmission.assignment_id.in_(hw_ids),
            StudentAssignmentSubmission.student_id == sp.id,
        )
        sas_records = (await session.execute(stmt_sas)).scalars().all()
        for s in sas_records:
            sas_map[s.assignment_id] = s

        stmt_hws = select(HomeworkSubmission).where(
            HomeworkSubmission.homework_id.in_(hw_ids),
            HomeworkSubmission.student_id == sp.id,
        )
        hws_records = (await session.execute(stmt_hws)).scalars().all()
        for hs in hws_records:
            hws_map[hs.homework_id] = hs

    # 6. Lookup Subject details
    offering_ids = list({hw.offering_id for hw, _ in hw_rows})
    subj_map: Dict[str, Subject] = {}
    if offering_ids:
        stmt_s = select(Subject).where(Subject.id.in_(offering_ids))
        subjs = (await session.execute(stmt_s)).scalars().all()
        for s in subjs:
            subj_map[s.id] = s

    today = date.today()
    pending_count = 0
    submitted_count = 0
    overdue_count = 0
    assignments_list: List[Dict[str, Any]] = []

    for hw, tch in hw_rows:
        subj = subj_map.get(hw.offering_id)
        submission = sas_map.get(hw.id)
        legacy_sub = hws_map.get(hw.id)

        is_submitted = submission is not None or legacy_sub is not None
        is_overdue = not is_submitted and hw.due_date < today

        if is_submitted:
            computed_status = "SUBMITTED"
            submitted_count += 1
        elif is_overdue:
            computed_status = "OVERDUE"
            overdue_count += 1
        else:
            computed_status = "PENDING"
            pending_count += 1

        submission_detail = None
        if submission:
            submission_detail = {
                "id": submission.id,
                "submission_text": submission.submission_text,
                "attachment_url": submission.attachment_url,
                "submitted_at": submission.submitted_at.isoformat() if submission.submitted_at else None,
                "is_late": submission.is_late,
                "teacher_feedback": submission.teacher_feedback,
                "status": submission.status,
            }
        elif legacy_sub:
            submission_detail = {
                "id": legacy_sub.id,
                "submission_text": legacy_sub.content,
                "attachment_url": legacy_sub.attachment_url,
                "submitted_at": legacy_sub.submitted_at.isoformat() if legacy_sub.submitted_at else None,
                "is_late": False,
                "teacher_feedback": legacy_sub.feedback,
                "status": legacy_sub.status,
            }

        item = {
            "assignment_id": hw.id,
            "id": hw.id,
            "title": hw.title,
            "description": hw.description,
            "subject_id": hw.offering_id,
            "subject_name": subj.name if subj else hw.offering_id,
            "subject_code": subj.code if subj else None,
            "assigned_date": hw.assigned_date.isoformat() if hw.assigned_date else None,
            "due_date": hw.due_date.isoformat(),
            "max_marks": float(hw.max_marks),
            "teacher_name": tch.name if tch else None,
            "attachment_url": hw.attachment_url,
            "computed_status": computed_status,
            "status": computed_status,
            "submission": submission_detail,
        }

        # Apply status filter if provided
        if status:
            if computed_status.upper() != status.strip().upper():
                continue

        assignments_list.append(item)

    return {
        "status": "success",
        "student_id": sp.id,
        "student_name": sp.full_name,
        "class_name": cls.name,
        "section_name": sec.name,
        "summary": {
            "total_assignments": len(hw_rows),
            "pending_count": pending_count,
            "submitted_count": submitted_count,
            "overdue_count": overdue_count,
        },
        "subjects_filter_list": subjects_filter_list,
        "assignments": assignments_list,
        "data": assignments_list,
    }
