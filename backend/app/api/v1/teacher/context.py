from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.teacher.deps import require_teacher
from app.db.session import get_db_session
from app.models.academic import AcademicYear, Class, Section, Subject
from app.models.principal import (
    ClassTeacherAssignment,
    SubjectTeacherAssignment,
    TimetableSlot,
)
from app.models.student_lifecycle import StudentEnrollment
from app.models.teacher_lifecycle import TeacherEmployment
from app.models.user import User
from app.services.school_branding import get_school_profile

router = APIRouter(tags=["Teacher Context"])


async def resolve_active_academic_year(session: AsyncSession, school_id: str) -> Optional[AcademicYear]:
    stmt = (
        select(AcademicYear)
        .where(
            AcademicYear.school_id == school_id,
            AcademicYear.status == "ACTIVE",
        )
        .order_by(AcademicYear.created_at.desc())
        .limit(1)
    )
    ay = (await session.execute(stmt)).scalar_one_or_none()
    if not ay:
        stmt_fb = (
            select(AcademicYear)
            .where(AcademicYear.school_id == school_id)
            .order_by(AcademicYear.created_at.desc())
            .limit(1)
        )
        ay = (await session.execute(stmt_fb)).scalar_one_or_none()
    return ay


@router.get("/context")
async def get_teacher_context(
    caller: Dict[str, Any] = Depends(require_teacher),
    session: AsyncSession = Depends(get_db_session),
):
    user_id = caller.get("user_id")
    school_id = caller.get("school_id") or "sch-main"

    user = await session.get(User, user_id) if user_id else None

    # Resolve active academic session
    ay = await resolve_active_academic_year(session, school_id)
    session_id = ay.id if ay else None
    session_name = ay.name if (ay and ay.name) else "2026-2027"

    # Teacher Profile & Employment
    stmt_emp = select(TeacherEmployment).where(TeacherEmployment.user_id == user_id)
    emp = (await session.execute(stmt_emp)).scalars().first()

    profile_data = {
        "user_id": user.id if user else user_id,
        "teacher_id": emp.id if emp else user_id,
        "full_name": user.name if user else "Educator",
        "email": user.email if user else "",
        "employee_code": emp.employee_code if emp else "EMP-000",
        "designation": emp.designation if emp else "Teacher",
        "department": emp.department if emp else "Academics",
        "specialization": emp.specialization if emp else None,
        "must_change_password": bool(user.must_change_password) if user else False,
        "academic_session": session_name,
    }

    # Class Teacher Scope (Strict 1-to-1)
    cta_stmt = (
        select(
            ClassTeacherAssignment.id,
            ClassTeacherAssignment.section_id,
            Section.name.label("section_name"),
            Class.id.label("class_id"),
            Class.name.label("class_name"),
        )
        .join(Section, ClassTeacherAssignment.section_id == Section.id)
        .join(Class, Section.class_id == Class.id)
        .where(
            ClassTeacherAssignment.school_id == school_id,
            ClassTeacherAssignment.teacher_id == user_id,
        )
    )
    if session_id:
        cta_stmt = cta_stmt.where(ClassTeacherAssignment.session_id == session_id)

    cta_row = (await session.execute(cta_stmt)).first()

    class_teacher_section = None
    is_class_teacher = False

    if cta_row:
        is_class_teacher = True
        count_stmt = select(func.count(StudentEnrollment.id)).where(
            StudentEnrollment.section_id == cta_row.section_id,
            StudentEnrollment.school_id == school_id,
            StudentEnrollment.enrollment_status == "ACTIVE",
        )
        st_count = (await session.execute(count_stmt)).scalar() or 0

        class_teacher_section = {
            "section_id": cta_row.section_id,
            "section_name": cta_row.section_name,
            "class_id": cta_row.class_id,
            "class_name": cta_row.class_name,
            "student_count": st_count,
        }

    # Subject Teacher Scope (Multi-Section)
    sta_stmt = (
        select(
            SubjectTeacherAssignment.id.label("assignment_id"),
            SubjectTeacherAssignment.section_id,
            Section.name.label("section_name"),
            Class.id.label("class_id"),
            Class.name.label("class_name"),
            Subject.id.label("subject_id"),
            Subject.name.label("subject_name"),
            Subject.code.label("subject_code"),
        )
        .join(Section, SubjectTeacherAssignment.section_id == Section.id)
        .join(Class, Section.class_id == Class.id)
        .join(Subject, SubjectTeacherAssignment.offering_id == Subject.id)
        .where(
            SubjectTeacherAssignment.school_id == school_id,
            SubjectTeacherAssignment.teacher_id == user_id,
        )
    )
    if session_id:
        sta_stmt = sta_stmt.where(SubjectTeacherAssignment.session_id == session_id)

    sta_rows = (await session.execute(sta_stmt)).fetchall()

    subject_assignments = [
        {
            "assignment_id": r.assignment_id,
            "section_id": r.section_id,
            "section_name": r.section_name,
            "class_id": r.class_id,
            "class_name": r.class_name,
            "subject_id": r.subject_id,
            "subject_name": r.subject_name,
            "subject_code": r.subject_code,
        }
        for r in sta_rows
    ]

    # Weekly Workload Summary
    tts_stmt = select(func.count(TimetableSlot.id)).where(
        TimetableSlot.school_id == school_id,
        TimetableSlot.teacher_id == user_id,
    )
    if session_id:
        tts_stmt = tts_stmt.where(TimetableSlot.session_id == session_id)
    weekly_workload = (await session.execute(tts_stmt)).scalar() or 0

    school_profile = await get_school_profile(session, school_id)

    payload = {
        **profile_data,
        "school_profile": school_profile,
        "is_class_teacher": is_class_teacher,
        "class_teacher_section": class_teacher_section,
        "subject_assignments": subject_assignments,
        "weekly_workload": weekly_workload,
    }

    return {
        "status": "success",
        "data": payload,
        **payload,
    }
