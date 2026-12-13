from datetime import date, datetime
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select, func, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.student.deps import require_student
from app.core.storage import verify_storage_key_tenant_access
from app.db.session import get_db_session
from app.models.academic import AcademicYear
from app.models.principal import (
    TimetableSlot,
    StudentAssessmentMark,
)
from app.models.student_lifecycle import StudentProfile, StudentEnrollment
from app.models.portal_extensions import (
    Homework,
    HomeworkStatus,
    HomeworkSubmission,
    SubmissionStatus,
)

router = APIRouter(tags=["Student Portal Operations"])


class HomeworkSubmissionPayload(BaseModel):
    homework_id: str
    content: Optional[str] = None
    attachment_url: Optional[str] = None


@router.get("/profile")
async def get_student_profile_data(
    user: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
):
    user_id = user["user_id"]
    stmt = (
        select(StudentProfile, StudentEnrollment)
        .outerjoin(StudentEnrollment, StudentProfile.id == StudentEnrollment.student_id)
        .where(StudentProfile.user_id == user_id)
        .limit(1)
    )
    res = await session.execute(stmt)
    row = res.first()
    if not row:
        raise HTTPException(status_code=404, detail="Student profile not found.")

    sp, enr = row
    return {
        "status": "success",
        "data": {
            "student_id": sp.id,
            "admission_number": sp.admission_number,
            "full_name": sp.full_name,
            "gender": sp.gender,
            "class_id": enr.class_id if enr else None,
            "section_id": enr.section_id if enr else None,
            "roll_number": enr.roll_number if enr else None,
        },
    }


@router.get("/timetable/today")
async def get_student_timetable_today(
    day_of_week: Optional[int] = None,
    user: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
):
    user_id = user["user_id"]
    stmt_sp = (
        select(StudentProfile, StudentEnrollment)
        .join(StudentEnrollment, StudentProfile.id == StudentEnrollment.student_id)
        .where(
            StudentProfile.user_id == user_id,
            StudentEnrollment.status == "ACTIVE",
        )
        .limit(1)
    )
    res_sp = await session.execute(stmt_sp)
    row = res_sp.first()
    if not row or not row[1].section_id:
        return {"status": "success", "data": {"day_of_week": day_of_week or 1, "schedule": []}}

    section_id = row[1].section_id

    if not day_of_week:
        today_wd = datetime.utcnow().isoweekday()
        day_of_week = today_wd if today_wd <= 6 else 1

    stmt = (
        select(TimetableSlot)
        .where(
            TimetableSlot.section_id == section_id,
            TimetableSlot.day_of_week == day_of_week,
        )
        .order_by(TimetableSlot.period_number.asc())
    )
    res = await session.execute(stmt)
    slots = res.scalars().all()

    return {
        "status": "success",
        "data": {
            "section_id": section_id,
            "day_of_week": day_of_week,
            "schedule": [
                {
                    "period_number": s.period_number,
                    "offering_id": s.offering_id,
                    "teacher_id": s.teacher_id,
                    "start_time": s.start_time,
                    "end_time": s.end_time,
                    "room": s.room,
                }
                for s in slots
            ],
        },
    }


@router.get("/homework")
async def get_student_homework_list(
    user: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
):
    user_id = user["user_id"]
    stmt_sp = (
        select(StudentProfile, StudentEnrollment)
        .join(StudentEnrollment, StudentProfile.id == StudentEnrollment.student_id)
        .where(
            StudentProfile.user_id == user_id,
            StudentEnrollment.status == "ACTIVE",
        )
        .limit(1)
    )
    res_sp = await session.execute(stmt_sp)
    row = res_sp.first()
    if not row or not row[1].section_id:
        return {"status": "success", "data": []}

    section_id = row[1].section_id
    student_id = row[0].id

    stmt = (
        select(Homework, HomeworkSubmission)
        .outerjoin(
            HomeworkSubmission,
            and_(
                Homework.id == HomeworkSubmission.homework_id,
                HomeworkSubmission.student_id == student_id,
            ),
        )
        .where(Homework.section_id == section_id)
        .order_by(Homework.due_date.desc())
    )
    res = await session.execute(stmt)
    records = res.all()

    hw_list = []
    for hw, sub in records:
        hw_list.append({
            "homework_id": hw.id,
            "title": hw.title,
            "description": hw.description,
            "due_date": str(hw.due_date),
            "max_marks": float(hw.max_marks),
            "is_submitted": sub is not None,
            "submission_status": sub.status if sub else "PENDING",
            "marks_obtained": float(sub.marks_obtained) if sub and sub.marks_obtained is not None else None,
            "feedback": sub.feedback if sub else None,
        })

    return {"status": "success", "data": hw_list}


@router.post("/homework/submit")
async def submit_student_homework(
    payload: HomeworkSubmissionPayload,
    user: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
):
    user_id = user["user_id"]
    school_id = user["school_id"]

    stmt_sp = (
        select(StudentProfile, StudentEnrollment)
        .join(StudentEnrollment, StudentProfile.id == StudentEnrollment.student_id)
        .where(
            StudentProfile.user_id == user_id,
            StudentProfile.school_id == school_id,
            StudentEnrollment.status.in_(["ACTIVE", "ENROLLED"]),
        )
        .limit(1)
    )
    res_sp = await session.execute(stmt_sp)
    row = res_sp.first()
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active student profile or enrollment not found.",
        )

    sp, enr = row[0], row[1]

    # 1. Lookup Homework
    stmt_hw = select(Homework).where(
        Homework.id == payload.homework_id,
        Homework.school_id == school_id,
    ).limit(1)
    res_hw = await session.execute(stmt_hw)
    hw = res_hw.scalar_one_or_none()
    if not hw:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Homework assignment not found.",
        )

    # 2. Status check (Reject DRAFT)
    if hw.status == HomeworkStatus.DRAFT or str(hw.status).upper() == "DRAFT":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot submit to draft homework.",
        )

    # 3. Section ownership check
    if hw.section_id != enr.section_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Student is not enrolled in the section for this homework.",
        )

    # 4. Attachment validation
    clean_attachment: Optional[str] = None
    if payload.attachment_url:
        att_clean = payload.attachment_url.strip()
        storage_key_candidate: Optional[str] = None
        if att_clean.startswith("tenants/"):
            storage_key_candidate = att_clean
        elif att_clean.startswith("/api/v1/storage/"):
            parsed = urlparse(att_clean)
            qs = parse_qs(parsed.query)
            if "key" in qs and qs["key"]:
                storage_key_candidate = qs["key"][0]
        elif not (att_clean.startswith("http://") or att_clean.startswith("https://")):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid attachment URL format. Must start with http://, https://, or tenant storage path.",
            )

        if storage_key_candidate is not None:
            verify_storage_key_tenant_access(
                storage_key_candidate,
                user.get("tenant_id") or school_id,
                actor_school_id=school_id,
            )
        clean_attachment = att_clean

    # 5. Check existing submission & lock GRADED
    stmt_exist = select(HomeworkSubmission).where(
        HomeworkSubmission.homework_id == payload.homework_id,
        HomeworkSubmission.student_id == sp.id,
    ).limit(1)
    res_exist = await session.execute(stmt_exist)
    sub = res_exist.scalar_one_or_none()

    if sub:
        if sub.status == SubmissionStatus.GRADED or str(sub.status).upper() == "GRADED":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Homework submission has already been graded and cannot be resubmitted.",
            )
        sub.content = payload.content
        sub.attachment_url = clean_attachment
        sub.submission_date = datetime.utcnow()
        sub.status = SubmissionStatus.SUBMITTED
    else:
        sub = HomeworkSubmission(
            school_id=school_id,
            homework_id=payload.homework_id,
            student_id=sp.id,
            content=payload.content,
            attachment_url=clean_attachment,
            status=SubmissionStatus.SUBMITTED,
        )
        session.add(sub)

    await session.commit()
    return {"status": "success", "message": "Homework submitted successfully."}
