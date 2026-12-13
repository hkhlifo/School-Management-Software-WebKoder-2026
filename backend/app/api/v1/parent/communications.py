from datetime import datetime, timezone
import json
from typing import Any, Dict, List, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.v1.parent.deps import require_parent, validate_parent_of_student
from app.db.base import generate_id
from app.db.session import get_db_session
from app.models.academic import Subject
from app.models.audit import AuditLog
from app.models.portal_extensions import ParentTeacherInquiry
from app.models.principal import ClassTeacherAssignment, SubjectTeacherAssignment
from app.models.student_lifecycle import StudentEnrollment, StudentProfile
from app.models.user import User

router = APIRouter(prefix="/communications", tags=["Parent Teacher Communications & PTM"])


class ParentInquiryCreatePayload(BaseModel):
    student_id: str
    teacher_id: str
    subject_id: Optional[str] = None
    category: str  # ACADEMIC_PROGRESS, ATTENDANCE_HEALTH, PTM_REQUEST, GENERAL_QUERY
    title: str
    message: str


@router.get("")
async def get_parent_communications(
    student_id: str = Query(..., description="Target ward student ID"),
    current_user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Fetch structured inquiries and PTM slot requests for student_id,
    along with the list of allocated teachers eligible for direct communication.
    """
    sid = str(student_id)
    await validate_parent_of_student(sid, current_user, session)

    sp = await session.get(StudentProfile, sid)
    if not sp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student profile not found.",
        )

    # 1. Fetch Inquiries for this ward
    TeacherUser = aliased(User)
    stmt_inq = (
        select(ParentTeacherInquiry, TeacherUser, Subject)
        .outerjoin(TeacherUser, ParentTeacherInquiry.teacher_id == TeacherUser.id)
        .outerjoin(Subject, ParentTeacherInquiry.subject_id == Subject.id)
        .where(ParentTeacherInquiry.student_id == sp.id)
        .order_by(ParentTeacherInquiry.created_at.desc())
    )
    inq_rows = (await session.execute(stmt_inq)).all()

    inquiries_data = []
    for inq, t_user, subj in inq_rows:
        inquiries_data.append(
            {
                "id": str(inq.id),
                "student_id": str(inq.student_id),
                "teacher_id": str(inq.teacher_id),
                "teacher_name": t_user.name if t_user else "Assigned Teacher",
                "subject_id": str(inq.subject_id) if inq.subject_id else None,
                "subject_name": subj.name if subj else None,
                "category": inq.category,
                "title": inq.title,
                "message": inq.message,
                "status": inq.status,
                "teacher_reply": inq.teacher_reply,
                "replied_at": inq.replied_at.isoformat() if inq.replied_at else None,
                "created_at": inq.created_at.isoformat() if inq.created_at else None,
                "updated_at": inq.updated_at.isoformat() if inq.updated_at else None,
            }
        )

    # 2. Fetch Allocated Teachers for Ward's Current Section
    stmt_enr = (
        select(StudentEnrollment)
        .where(
            StudentEnrollment.student_id == sp.id,
            StudentEnrollment.enrollment_status == "ACTIVE",
        )
        .order_by(StudentEnrollment.created_at.desc())
    )
    enr = (await session.execute(stmt_enr)).scalars().first()

    allocated_teachers = []
    allocated_teacher_ids = set()

    if enr and enr.section_id:
        # Class Teacher
        stmt_ct = (
            select(ClassTeacherAssignment, User)
            .join(User, ClassTeacherAssignment.teacher_id == User.id)
            .where(ClassTeacherAssignment.section_id == enr.section_id)
        )
        ct_rows = (await session.execute(stmt_ct)).all()
        for ct, usr in ct_rows:
            allocated_teacher_ids.add(str(usr.id))
            allocated_teachers.append(
                {
                    "teacher_id": str(usr.id),
                    "teacher_name": usr.name,
                    "role_description": "Class Teacher (Homeroom)",
                    "subject_id": None,
                    "subject_name": "Homeroom / General",
                }
            )

        # Subject Teachers
        stmt_st = (
            select(SubjectTeacherAssignment, User, Subject)
            .join(User, SubjectTeacherAssignment.teacher_id == User.id)
            .outerjoin(Subject, SubjectTeacherAssignment.offering_id == Subject.id)
            .where(SubjectTeacherAssignment.section_id == enr.section_id)
        )
        st_rows = (await session.execute(stmt_st)).all()
        for st, usr, subj in st_rows:
            subj_title = subj.name if subj else "Subject Specialist"
            allocated_teachers.append(
                {
                    "teacher_id": str(usr.id),
                    "teacher_name": usr.name,
                    "role_description": f"Subject Teacher - {subj_title}",
                    "subject_id": str(st.offering_id) if st.offering_id else None,
                    "subject_name": subj_title,
                }
            )

    return {
        "status": "success",
        "student_id": str(sp.id),
        "student_name": sp.full_name or "Ward",
        "total_inquiries": len(inquiries_data),
        "inquiries": inquiries_data,
        "allocated_teachers": allocated_teachers,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_parent_communication(
    payload: ParentInquiryCreatePayload,
    current_user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Open a new structured parent-teacher communication thread or PTM request.
    Strict Allocation Guard: Target teacher must be allocated to ward's section.
    Rate Limit Guard: Max 5 open inquiries per student.
    """
    sid = str(payload.student_id)
    await validate_parent_of_student(sid, current_user, session)

    sp = await session.get(StudentProfile, sid)
    if not sp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student profile not found.",
        )

    # 1. Active enrollment check
    stmt_enr = (
        select(StudentEnrollment)
        .where(
            StudentEnrollment.student_id == sp.id,
            StudentEnrollment.enrollment_status == "ACTIVE",
        )
        .order_by(StudentEnrollment.created_at.desc())
    )
    enr = (await session.execute(stmt_enr)).scalars().first()
    if not enr:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot submit teacher inquiry: ward does not have an ACTIVE enrollment.",
        )

    # 2. Allocation Validation Guard (PP-04, PP-05)
    # Check Class Teacher
    stmt_ct = select(ClassTeacherAssignment).where(
        ClassTeacherAssignment.section_id == enr.section_id,
        ClassTeacherAssignment.teacher_id == payload.teacher_id,
    )
    is_class_teacher = (await session.execute(stmt_ct)).scalars().first() is not None

    # Check Subject Teacher
    stmt_st = select(SubjectTeacherAssignment).where(
        SubjectTeacherAssignment.section_id == enr.section_id,
        SubjectTeacherAssignment.teacher_id == payload.teacher_id,
    )
    is_subject_teacher = (await session.execute(stmt_st)).scalars().first() is not None

    if not is_class_teacher and not is_subject_teacher:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Target teacher is not allocated to ward's current class or section.",
        )

    # 3. Rate Limit Guard: Max 5 open active inquiries per ward
    stmt_cnt = select(func.count(ParentTeacherInquiry.id)).where(
        ParentTeacherInquiry.student_id == sp.id,
        ParentTeacherInquiry.status == "OPEN",
    )
    open_count = (await session.execute(stmt_cnt)).scalar_one()
    if open_count >= 5:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Active inquiry limit reached: Maximum 5 open threads allowed per ward.",
        )

    user_id = str(current_user.get("user_id") or current_user.get("id") or current_user.get("sub"))
    # 4. Insert Inquiry
    inquiry = ParentTeacherInquiry(
        id=f"pti_{uuid.uuid4().hex[:16]}",
        school_id=sp.school_id,
        student_id=sp.id,
        parent_user_id=user_id,
        teacher_id=payload.teacher_id,
        subject_id=payload.subject_id,
        category=payload.category,
        title=payload.title.strip(),
        message=payload.message.strip(),
        status="OPEN",
    )
    session.add(inquiry)

    # 5. Audit Logging
    audit = AuditLog(
        id=generate_id(),
        actor_user_id=user_id,
        action="PARENT_POSTED_TEACHER_INQUIRY",
        target_type="parent_teacher_inquiry",
        target_id=str(inquiry.id),
        details=json.dumps(
            {
                "student_id": str(sp.id),
                "teacher_id": payload.teacher_id,
                "category": payload.category,
                "title": payload.title,
            }
        ),
        created_at=datetime.now(timezone.utc),
    )
    session.add(audit)

    await session.commit()

    return {
        "status": "success",
        "message": "Inquiry submitted successfully.",
        "inquiry_id": str(inquiry.id),
    }


@router.patch("/{inquiry_id}/close")
async def close_parent_communication(
    inquiry_id: str,
    current_user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Close an open inquiry thread.
    """
    inq = await session.get(ParentTeacherInquiry, inquiry_id)
    if not inq:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Inquiry not found.",
        )

    # Ensure requesting parent is authorized for the student linked to this inquiry
    await validate_parent_of_student(str(inq.student_id), current_user, session)

    inq.status = "CLOSED"
    inq.updated_at = datetime.now(timezone.utc)

    user_id = str(current_user.get("user_id") or current_user.get("id") or current_user.get("sub"))
    audit = AuditLog(
        id=generate_id(),
        actor_user_id=user_id,
        action="PARENT_CLOSED_TEACHER_INQUIRY",
        target_type="parent_teacher_inquiry",
        target_id=str(inq.id),
        details=json.dumps({"student_id": str(inq.student_id)}),
        created_at=datetime.now(timezone.utc),
    )
    session.add(audit)

    await session.commit()

    return {
        "status": "success",
        "message": "Inquiry thread closed successfully.",
        "inquiry_id": str(inq.id),
    }
