from typing import Any, Dict, List, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.academic import AcademicLifecycleStatus, AcademicTerm, AcademicYear


class AcademicContextService:
    @staticmethod
    async def get_current_context(
        session: AsyncSession,
        school_id: str,
    ) -> Dict[str, Any]:
        # Fetch active academic year
        year_query = select(AcademicYear).where(
            AcademicYear.school_id == school_id,
            AcademicYear.status == AcademicLifecycleStatus.ACTIVE,
        )
        year_res = await session.execute(year_query)
        year = year_res.scalar_one_or_none()

        active_term_data = None
        year_data = None
        context_version = 1

        if year:
            year_data = {
                "id": year.id,
                "name": year.name,
                "code": year.code,
                "start_date": str(year.start_date),
                "end_date": str(year.end_date),
                "status": year.status.value,
            }
            context_version = year.version

            # Fetch active term for this active year
            term_query = select(AcademicTerm).where(
                AcademicTerm.academic_year_id == year.id,
                AcademicTerm.status == AcademicLifecycleStatus.ACTIVE,
            )
            term_res = await session.execute(term_query)
            active_term = term_res.scalar_one_or_none()
            if active_term:
                active_term_data = {
                    "id": active_term.id,
                    "name": active_term.name,
                    "code": active_term.code,
                    "start_date": str(active_term.start_date),
                    "end_date": str(active_term.end_date),
                    "status": active_term.status.value,
                }
                context_version += active_term.version

        return {
            "school_id": school_id,
            "academic_year": year_data,
            "active_term": active_term_data,
            "context_version": context_version,
        }

    @staticmethod
    async def get_accessible_years(
        session: AsyncSession,
        school_id: str,
        role: str,
        user_id: Optional[str] = None,
    ) -> List[AcademicYear]:
        # Admin / Principal see all non-archived years
        if role in ("admin", "principal", "super_admin"):
            q = (
                select(AcademicYear)
                .where(
                    AcademicYear.school_id == school_id,
                    AcademicYear.status != AcademicLifecycleStatus.ARCHIVED,
                )
                .order_by(AcademicYear.start_date.desc())
            )
            res = await session.execute(q)
            return list(res.scalars().all())

        # Teacher, Student, Parent see ACTIVE and CLOSED (historical) years
        q = (
            select(AcademicYear)
            .where(
                AcademicYear.school_id == school_id,
                AcademicYear.status.in_([AcademicLifecycleStatus.ACTIVE, AcademicLifecycleStatus.CLOSED]),
            )
            .order_by(AcademicYear.start_date.desc())
        )
        res = await session.execute(q)
        return list(res.scalars().all())
