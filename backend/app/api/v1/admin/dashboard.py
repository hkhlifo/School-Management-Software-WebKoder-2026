from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends
from sqlalchemy import func, select, distinct, or_, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import get_cached, set_cached
from app.core.dependencies import require_principal
from app.db.session import get_db_session
from app.middleware.tenant import get_current_school_id
from app.models.academic import AcademicYear, Class, Section
from app.models.student_lifecycle import StudentEnrollment, StudentProfile
from app.models.teacher_lifecycle import TeacherEmployment
from app.services.school_branding import get_school_profile

router = APIRouter(prefix="/dashboard", tags=["Admin Dashboard"])


@router.get("/stats", dependencies=[Depends(require_principal)])
async def get_dashboard_stats(
    session: AsyncSession = Depends(get_db_session),
):
    school_id = get_current_school_id() or "sch-main"
    cache_key = f"school:{school_id}:dashboard:stats"
    cached = await get_cached(cache_key)
    if cached is not None:
        return cached

    # 1. Active students count
    students_cnt = (
        await session.scalar(
            select(func.count(distinct(StudentProfile.id)))
            .outerjoin(StudentEnrollment, StudentEnrollment.student_id == StudentProfile.id)
            .where(
                StudentProfile.school_id == school_id,
                StudentProfile.is_graduated == False,
                or_(
                    StudentProfile.lifecycle_status == "ACTIVE",
                    StudentEnrollment.status == "ACTIVE",
                ),
            )
        )
    ) or 0

    # 2. Active teaching staff count
    teachers_cnt = (
        await session.scalar(
            select(func.count(TeacherEmployment.id)).where(
                TeacherEmployment.school_id == school_id,
                TeacherEmployment.employment_status == "ACTIVE",
            )
        )
    ) or 0

    # 3. Class levels count
    classes_cnt = (
        await session.scalar(
            select(func.count(Class.id)).where(
                Class.school_id == school_id,
                Class.is_active == True,
            )
        )
    ) or 0

    # 4. Active sections count
    sections_cnt = (
        await session.scalar(
            select(func.count(Section.id)).where(
                Section.school_id == school_id,
                Section.is_active == True,
            )
        )
    ) or 0

    # 5. Current active session
    active_year = (
        await session.scalar(
            select(AcademicYear).where(
                AcademicYear.school_id == school_id,
                AcademicYear.status == "ACTIVE",
            )
        )
    )

    # 6. Current session enrolled students count
    enrolled_in_session = 0
    if active_year:
        enrolled_in_session = (
            await session.scalar(
                select(func.count(StudentEnrollment.id)).where(
                    StudentEnrollment.school_id == school_id,
                    StudentEnrollment.academic_year_id == active_year.id,
                    StudentEnrollment.status == "ACTIVE",
                )
            )
        ) or 0

    school_profile = await get_school_profile(session, school_id)

    payload = {
        "students": students_cnt,
        "teachers": teachers_cnt,
        "classes": classes_cnt,
        "sections": sections_cnt,
        "active_academic_year": active_year.name if active_year else None,
        "active_academic_year_code": active_year.code if active_year else None,
        "enrolled_in_active_session": enrolled_in_session,
        "school_profile": school_profile,
    }
    await set_cached(cache_key, payload, ttl_seconds=30)
    return payload
