from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.academic import AcademicLifecycleStatus, AcademicTerm, AcademicYear
from app.services.audit import record_audit_log

ALLOWED_WEEKDAYS = {"MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"}


class AcademicTermService:
    @staticmethod
    def validate_working_days(days: List[str]) -> List[str]:
        if not days:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="At least one working day must be specified.",
            )
        normalized = []
        seen = set()
        for d in days:
            upper = d.strip().upper()
            if upper not in ALLOWED_WEEKDAYS:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Invalid weekday: '{d}'. Must be one of {sorted(list(ALLOWED_WEEKDAYS))}.",
                )
            if upper in seen:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Duplicate weekday detected: '{upper}'.",
                )
            seen.add(upper)
            normalized.append(upper)
        return normalized

    @staticmethod
    async def get_term_or_404(
        session: AsyncSession,
        school_id: str,
        year_id: str,
        term_id: str,
    ) -> AcademicTerm:
        query = select(AcademicTerm).where(
            AcademicTerm.id == term_id,
            AcademicTerm.academic_year_id == year_id,
            AcademicTerm.school_id == school_id,
        )
        result = await session.execute(query)
        term = result.scalar_one_or_none()
        if not term:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Academic term not found under this academic year.",
            )
        return term

    @staticmethod
    async def list_terms(
        session: AsyncSession,
        school_id: str,
        year_id: str,
        include_archived: bool = False,
    ) -> List[AcademicTerm]:
        query = select(AcademicTerm).where(
            AcademicTerm.school_id == school_id,
            AcademicTerm.academic_year_id == year_id,
        )
        if not include_archived:
            query = query.where(AcademicTerm.status != AcademicLifecycleStatus.ARCHIVED)

        query = query.order_by(AcademicTerm.start_date.asc())
        result = await session.execute(query)
        return list(result.scalars().all())

    @staticmethod
    async def create_term(
        session: AsyncSession,
        school_id: str,
        year_id: str,
        name: str,
        code: str,
        start_date: date,
        end_date: date,
        working_days: List[str],
        periods_per_day: int = 7,
        description: Optional[str] = None,
        actor_user_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> AcademicTerm:
        # Load parent year
        parent_year = await session.scalar(
            select(AcademicYear).where(
                AcademicYear.id == year_id,
                AcademicYear.school_id == school_id,
            )
        )
        if not parent_year:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Parent academic year not found.",
            )

        if parent_year.status == AcademicLifecycleStatus.ARCHIVED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot add terms to an archived academic year.",
            )

        if end_date < start_date:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Term end date cannot be earlier than start date.",
            )

        # Check containment within parent academic year
        if start_date < parent_year.start_date or end_date > parent_year.end_date:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Term date range ({start_date} to {end_date}) must be contained within parent academic year ({parent_year.start_date} to {parent_year.end_date}).",
            )

        # Validate periods
        if periods_per_day < 1 or periods_per_day > 20:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Periods per day must be between 1 and 20.",
            )

        norm_days = AcademicTermService.validate_working_days(working_days)
        code_clean = code.strip().upper()

        # Check duplicate code in this year
        existing_code = await session.scalar(
            select(AcademicTerm).where(
                AcademicTerm.academic_year_id == year_id,
                AcademicTerm.code == code_clean,
            )
        )
        if existing_code:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Term code '{code_clean}' already exists in this academic year.",
            )

        # Check sibling overlap
        overlap = await session.scalar(
            select(AcademicTerm).where(
                AcademicTerm.academic_year_id == year_id,
                AcademicTerm.status != AcademicLifecycleStatus.ARCHIVED,
                AcademicTerm.start_date <= end_date,
                AcademicTerm.end_date >= start_date,
            )
        )
        if overlap:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Term dates overlap with sibling term '{overlap.name}' ({overlap.start_date} to {overlap.end_date}).",
            )

        term = AcademicTerm(
            school_id=school_id,
            academic_year_id=year_id,
            name=name.strip(),
            code=code_clean,
            start_date=start_date,
            end_date=end_date,
            working_days=norm_days,
            periods_per_day=periods_per_day,
            description=description.strip() if description else None,
            status=AcademicLifecycleStatus.PLANNED,
            created_by_user_id=actor_user_id,
            version=1,
        )
        session.add(term)
        await session.flush()

        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="academic_term.created",
            target_type="academic_term",
            target_id=term.id,
            details={"name": term.name, "code": term.code, "year_id": year_id},
            request_id=request_id,
        )
        return term

    @staticmethod
    async def update_term(
        session: AsyncSession,
        school_id: str,
        year_id: str,
        term_id: str,
        name: Optional[str] = None,
        code: Optional[str] = None,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        working_days: Optional[List[str]] = None,
        periods_per_day: Optional[int] = None,
        description: Optional[str] = None,
        expected_version: Optional[int] = None,
        actor_user_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> AcademicTerm:
        term = await AcademicTermService.get_term_or_404(session, school_id, year_id, term_id)
        parent_year = await session.scalar(
            select(AcademicYear).where(AcademicYear.id == year_id)
        )

        if expected_version is not None and term.version != expected_version:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Term has been modified by another request. Please refresh.",
            )

        new_start = start_date if start_date is not None else term.start_date
        new_end = end_date if end_date is not None else term.end_date

        if new_end < new_start:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Term end date cannot be earlier than start date.",
            )

        if parent_year and (new_start < parent_year.start_date or new_end > parent_year.end_date):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Term date range must remain within parent academic year ({parent_year.start_date} to {parent_year.end_date}).",
            )

        if (start_date is not None or end_date is not None) and (new_start != term.start_date or new_end != term.end_date):
            overlap = await session.scalar(
                select(AcademicTerm).where(
                    AcademicTerm.academic_year_id == year_id,
                    AcademicTerm.id != term.id,
                    AcademicTerm.status != AcademicLifecycleStatus.ARCHIVED,
                    AcademicTerm.start_date <= new_end,
                    AcademicTerm.end_date >= new_start,
                )
            )
            if overlap:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Updated term dates overlap with sibling term '{overlap.name}'.",
                )

        if name is not None:
            term.name = name.strip()
        if code is not None:
            code_clean = code.strip().upper()
            if code_clean != term.code:
                code_check = await session.scalar(
                    select(AcademicTerm).where(
                        AcademicTerm.academic_year_id == year_id,
                        AcademicTerm.code == code_clean,
                        AcademicTerm.id != term.id,
                    )
                )
                if code_check:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"Term code '{code_clean}' already in use in this year.",
                    )
                term.code = code_clean

        term.start_date = new_start
        term.end_date = new_end
        if working_days is not None:
            term.working_days = AcademicTermService.validate_working_days(working_days)
        if periods_per_day is not None:
            if periods_per_day < 1 or periods_per_day > 20:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Periods per day must be between 1 and 20.",
                )
            term.periods_per_day = periods_per_day
        if description is not None:
            term.description = description.strip() if description else None

        term.updated_by_user_id = actor_user_id
        term.version += 1
        await session.flush()

        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="academic_term.updated",
            target_type="academic_term",
            target_id=term.id,
            details={"version": term.version},
            request_id=request_id,
        )
        return term

    @staticmethod
    async def activate_term(
        session: AsyncSession,
        school_id: str,
        year_id: str,
        term_id: str,
        actor_user_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> AcademicTerm:
        term = await AcademicTermService.get_term_or_404(session, school_id, year_id, term_id)
        parent_year = await session.scalar(
            select(AcademicYear).where(AcademicYear.id == year_id, AcademicYear.school_id == school_id)
        )

        if not parent_year or parent_year.status != AcademicLifecycleStatus.ACTIVE:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A term can only be activated if its parent academic year is ACTIVE.",
            )

        now = datetime.now(timezone.utc)

        # Close any currently active term in this year
        await session.execute(
            update(AcademicTerm)
            .where(
                AcademicTerm.academic_year_id == year_id,
                AcademicTerm.status == AcademicLifecycleStatus.ACTIVE,
                AcademicTerm.id != term.id,
            )
            .values(
                status=AcademicLifecycleStatus.CLOSED,
                closed_at=now,
                updated_by_user_id=actor_user_id,
                version=AcademicTerm.version + 1,
            )
        )

        term.status = AcademicLifecycleStatus.ACTIVE
        term.activated_at = now
        term.updated_by_user_id = actor_user_id
        term.version += 1
        await session.flush()

        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="academic_term.activated",
            target_type="academic_term",
            target_id=term.id,
            request_id=request_id,
        )
        return term

    @staticmethod
    async def close_term(
        session: AsyncSession,
        school_id: str,
        year_id: str,
        term_id: str,
        actor_user_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> AcademicTerm:
        term = await AcademicTermService.get_term_or_404(session, school_id, year_id, term_id)

        if term.status != AcademicLifecycleStatus.ACTIVE:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only active terms can be closed.",
            )

        now = datetime.now(timezone.utc)
        term.status = AcademicLifecycleStatus.CLOSED
        term.closed_at = now
        term.updated_by_user_id = actor_user_id
        term.version += 1
        await session.flush()

        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="academic_term.closed",
            target_type="academic_term",
            target_id=term.id,
            request_id=request_id,
        )
        return term

    @staticmethod
    async def archive_term(
        session: AsyncSession,
        school_id: str,
        year_id: str,
        term_id: str,
        actor_user_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> AcademicTerm:
        term = await AcademicTermService.get_term_or_404(session, school_id, year_id, term_id)

        if term.status == AcademicLifecycleStatus.ACTIVE:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Active term cannot be archived.",
            )

        term.status = AcademicLifecycleStatus.ARCHIVED
        term.version += 1
        await session.flush()

        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="academic_term.archived",
            target_type="academic_term",
            target_id=term.id,
            request_id=request_id,
        )
        return term

    @staticmethod
    async def restore_term(
        session: AsyncSession,
        school_id: str,
        year_id: str,
        term_id: str,
        actor_user_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> AcademicTerm:
        term = await AcademicTermService.get_term_or_404(session, school_id, year_id, term_id)

        if term.status != AcademicLifecycleStatus.ARCHIVED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only archived terms can be restored.",
            )

        term.status = AcademicLifecycleStatus.PLANNED
        term.version += 1
        await session.flush()

        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="academic_term.restored",
            target_type="academic_term",
            target_id=term.id,
            request_id=request_id,
        )
        return term
