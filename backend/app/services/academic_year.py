from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import HTTPException, status
from sqlalchemy import func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.academic import AcademicLifecycleStatus, AcademicTerm, AcademicYear
from app.services.audit import record_audit_log


class AcademicYearService:
    @staticmethod
    async def check_date_overlap(
        session: AsyncSession,
        school_id: str,
        start_date: date,
        end_date: date,
        exclude_year_id: Optional[str] = None,
    ) -> List[AcademicYear]:
        query = select(AcademicYear).where(
            AcademicYear.school_id == school_id,
            AcademicYear.status != AcademicLifecycleStatus.ARCHIVED,
            AcademicYear.start_date <= end_date,
            AcademicYear.end_date >= start_date,
        )
        if exclude_year_id:
            query = query.where(AcademicYear.id != exclude_year_id)

        result = await session.execute(query)
        return list(result.scalars().all())

    @staticmethod
    async def get_year_or_404(
        session: AsyncSession,
        school_id: str,
        year_id: str,
    ) -> AcademicYear:
        query = select(AcademicYear).where(
            AcademicYear.id == year_id,
            AcademicYear.school_id == school_id,
        )
        result = await session.execute(query)
        year = result.scalar_one_or_none()
        if not year:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Academic year not found in this school context.",
            )
        return year

    @staticmethod
    async def list_years(
        session: AsyncSession,
        school_id: str,
        status_filter: Optional[AcademicLifecycleStatus] = None,
        search: Optional[str] = None,
        include_archived: bool = False,
    ) -> List[AcademicYear]:
        query = select(AcademicYear).where(AcademicYear.school_id == school_id)
        if status_filter:
            query = query.where(AcademicYear.status == status_filter)
        elif not include_archived:
            query = query.where(AcademicYear.status != AcademicLifecycleStatus.ARCHIVED)

        if search:
            search_clean = f"%{search.strip()}%"
            query = query.where(
                or_(
                    AcademicYear.name.ilike(search_clean),
                    AcademicYear.code.ilike(search_clean),
                )
            )

        query = query.order_by(AcademicYear.start_date.desc())
        result = await session.execute(query)
        return list(result.scalars().all())

    @staticmethod
    async def create_year(
        session: AsyncSession,
        school_id: str,
        name: str,
        code: str,
        start_date: date,
        end_date: date,
        description: Optional[str] = None,
        activate_immediately: bool = False,
        actor_user_id: Optional[str] = None,
        override_overlap: bool = False,
        overlap_reason: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> AcademicYear:
        if end_date <= start_date:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="The academic year end date must be after the start date.",
            )

        # Check unique code within school
        code_clean = code.strip().upper()
        existing_code = await session.execute(
            select(AcademicYear).where(
                AcademicYear.school_id == school_id,
                AcademicYear.code == code_clean,
            )
        )
        if existing_code.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Academic year code '{code_clean}' already exists for this school.",
            )

        # Overlap check
        overlaps = await AcademicYearService.check_date_overlap(
            session, school_id, start_date, end_date
        )
        if overlaps and not override_overlap:
            overlapping_codes = ", ".join(y.code for y in overlaps)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Proposed academic year dates overlap with existing year(s): {overlapping_codes}. Override required.",
            )

        year = AcademicYear(
            school_id=school_id,
            name=name.strip(),
            code=code_clean,
            start_date=start_date,
            end_date=end_date,
            status=AcademicLifecycleStatus.PLANNED,
            description=description.strip() if description else None,
            created_by=actor_user_id,
            version=1,
        )
        session.add(year)
        await session.flush()

        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="academic_year.created",
            target_type="academic_year",
            target_id=year.id,
            details={
                "name": year.name,
                "code": year.code,
                "start_date": str(year.start_date),
                "end_date": str(year.end_date),
                "overlap_override": override_overlap,
                "overlap_reason": overlap_reason,
            },
            request_id=request_id,
        )

        if activate_immediately:
            await AcademicYearService.activate_year(
                session=session,
                school_id=school_id,
                year_id=year.id,
                reason="Activated immediately upon creation",
                confirm_close_previous=True,
                actor_user_id=actor_user_id,
                request_id=request_id,
            )

        return year

    @staticmethod
    async def update_year(
        session: AsyncSession,
        school_id: str,
        year_id: str,
        name: Optional[str] = None,
        code: Optional[str] = None,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        description: Optional[str] = None,
        expected_version: Optional[int] = None,
        actor_user_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> AcademicYear:
        year = await AcademicYearService.get_year_or_404(session, school_id, year_id)

        if expected_version is not None and year.version != expected_version:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Academic year record has been modified by another request. Please refresh.",
            )

        new_start = start_date if start_date is not None else year.start_date
        new_end = end_date if end_date is not None else year.end_date

        if new_end <= new_start:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="End date must be after start date.",
            )

        if (start_date is not None or end_date is not None) and (new_start != year.start_date or new_end != year.end_date):
            overlaps = await AcademicYearService.check_date_overlap(
                session, school_id, new_start, new_end, exclude_year_id=year.id
            )
            if overlaps:
                overlapping_codes = ", ".join(y.code for y in overlaps)
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Updated dates overlap with existing year(s): {overlapping_codes}.",
                )

            # Ensure existing terms remain inside updated academic year boundary
            term_bounds = await session.execute(
                select(
                    func.min(AcademicTerm.start_date),
                    func.max(AcademicTerm.end_date),
                ).where(AcademicTerm.academic_year_id == year.id)
            )
            min_term_start, max_term_end = term_bounds.first() or (None, None)
            if min_term_start and new_start > min_term_start:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Start date cannot be after the earliest term start date ({min_term_start}).",
                )
            if max_term_end and new_end < max_term_end:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"End date cannot be before the latest term end date ({max_term_end}).",
                )

        if name is not None:
            year.name = name.strip()
        if code is not None:
            code_clean = code.strip().upper()
            if code_clean != year.code:
                code_check = await session.execute(
                    select(AcademicYear).where(
                        AcademicYear.school_id == school_id,
                        AcademicYear.code == code_clean,
                        AcademicYear.id != year.id,
                    )
                )
                if code_check.scalar_one_or_none():
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"Academic year code '{code_clean}' already in use.",
                    )
                year.code = code_clean

        year.start_date = new_start
        year.end_date = new_end
        if description is not None:
            year.description = description.strip() if description else None

        year.updated_by = actor_user_id
        year.version += 1
        await session.flush()

        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="academic_year.updated",
            target_type="academic_year",
            target_id=year.id,
            details={"version": year.version},
            request_id=request_id,
        )
        return year

    @staticmethod
    async def activate_year(
        session: AsyncSession,
        school_id: str,
        year_id: str,
        reason: Optional[str] = None,
        confirm_close_previous: bool = True,
        actor_user_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> AcademicYear:
        # Tenant Concurrency Lock
        await session.execute(
            text("SELECT id FROM schools WHERE id = :school_id FOR UPDATE"),
            {"school_id": school_id},
        )

        year = await AcademicYearService.get_year_or_404(session, school_id, year_id)

        if year.status == AcademicLifecycleStatus.ACTIVE:
            return year

        if year.status == AcademicLifecycleStatus.ARCHIVED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Archived academic year cannot be activated directly. Restore to PLANNED first.",
            )

        if year.status == AcademicLifecycleStatus.CLOSED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Closed academic years cannot be activated directly. Use the reopen workflow with a mandatory justification.",
            )

        # Find existing active academic year
        curr_query = select(AcademicYear).where(
            AcademicYear.school_id == school_id,
            AcademicYear.status == AcademicLifecycleStatus.ACTIVE,
        )
        curr_res = await session.execute(curr_query)
        previous_active = curr_res.scalar_one_or_none()

        now = datetime.now(timezone.utc)

        if previous_active and previous_active.id != year.id:
            if not confirm_close_previous:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Academic year '{previous_active.name}' is currently active. Explicit confirmation to close is required.",
                )

            # Close previous active year
            previous_active.status = AcademicLifecycleStatus.CLOSED
            previous_active.closed_at = now
            previous_active.closed_by = actor_user_id
            previous_active.close_reason = reason or f"Closed upon activation of {year.code}"
            previous_active.version += 1

            # Close all active terms in the previous year
            await session.execute(
                update(AcademicTerm)
                .where(
                    AcademicTerm.academic_year_id == previous_active.id,
                    AcademicTerm.status == AcademicLifecycleStatus.ACTIVE,
                )
                .values(
                    status=AcademicLifecycleStatus.CLOSED,
                    closed_at=now,
                    updated_by_user_id=actor_user_id,
                    version=AcademicTerm.version + 1,
                )
            )

            await record_audit_log(
                session=session,
                actor_user_id=actor_user_id,
                action="academic_year.closed",
                target_type="academic_year",
                target_id=previous_active.id,
                details={"reason": previous_active.close_reason},
                request_id=request_id,
            )

            # Flush closure of previous year first so partial unique index on ACTIVE is satisfied
            await session.flush()

        # Activate target year
        year.status = AcademicLifecycleStatus.ACTIVE
        year.activated_at = now
        year.activated_by = actor_user_id
        year.version += 1

        await session.flush()

        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="academic_year.activated",
            target_type="academic_year",
            target_id=year.id,
            details={
                "reason": reason,
                "previous_year_id": previous_active.id if previous_active else None,
            },
            request_id=request_id,
        )

        return year

    @staticmethod
    async def close_year(
        session: AsyncSession,
        school_id: str,
        year_id: str,
        reason: str,
        confirm_close_terms: bool = True,
        actor_user_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> AcademicYear:
        year = await AcademicYearService.get_year_or_404(session, school_id, year_id)

        if year.status != AcademicLifecycleStatus.ACTIVE:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only currently active academic years can be closed.",
            )

        if not reason or not reason.strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="A valid closure reason is required.",
            )

        now = datetime.now(timezone.utc)
        year.status = AcademicLifecycleStatus.CLOSED
        year.closed_at = now
        year.closed_by = actor_user_id
        year.close_reason = reason.strip()
        year.version += 1

        if confirm_close_terms:
            await session.execute(
                update(AcademicTerm)
                .where(
                    AcademicTerm.academic_year_id == year.id,
                    AcademicTerm.status == AcademicLifecycleStatus.ACTIVE,
                )
                .values(
                    status=AcademicLifecycleStatus.CLOSED,
                    closed_at=now,
                    updated_by_user_id=actor_user_id,
                    version=AcademicTerm.version + 1,
                )
            )

        await session.flush()

        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="academic_year.closed",
            target_type="academic_year",
            target_id=year.id,
            details={"reason": year.close_reason},
            request_id=request_id,
        )
        return year

    @staticmethod
    async def reopen_year(
        session: AsyncSession,
        school_id: str,
        year_id: str,
        reason: str,
        actor_user_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> AcademicYear:
        year = await AcademicYearService.get_year_or_404(session, school_id, year_id)

        if year.status != AcademicLifecycleStatus.CLOSED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only closed academic years can be reopened.",
            )

        if not reason or not reason.strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="A valid reopening reason is required.",
            )

        # Check that no other year is currently ACTIVE
        curr = await session.execute(
            select(AcademicYear).where(
                AcademicYear.school_id == school_id,
                AcademicYear.status == AcademicLifecycleStatus.ACTIVE,
            )
        )
        active_year = curr.scalar_one_or_none()
        if active_year:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot reopen. Academic year '{active_year.name}' is currently active. Close or switch it first.",
            )

        now = datetime.now(timezone.utc)
        year.status = AcademicLifecycleStatus.ACTIVE
        year.activated_at = now
        year.activated_by = actor_user_id
        year.version += 1

        await session.flush()

        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="academic_year.reopened",
            target_type="academic_year",
            target_id=year.id,
            details={"reason": reason.strip()},
            request_id=request_id,
        )
        return year

    @staticmethod
    async def archive_year(
        session: AsyncSession,
        school_id: str,
        year_id: str,
        actor_user_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> AcademicYear:
        year = await AcademicYearService.get_year_or_404(session, school_id, year_id)

        if year.status == AcademicLifecycleStatus.ACTIVE:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Active academic year cannot be archived.",
            )

        year.status = AcademicLifecycleStatus.ARCHIVED
        year.version += 1
        await session.flush()

        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="academic_year.archived",
            target_type="academic_year",
            target_id=year.id,
            request_id=request_id,
        )
        return year

    @staticmethod
    async def restore_year(
        session: AsyncSession,
        school_id: str,
        year_id: str,
        actor_user_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> AcademicYear:
        year = await AcademicYearService.get_year_or_404(session, school_id, year_id)

        if year.status != AcademicLifecycleStatus.ARCHIVED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only archived academic years can be restored.",
            )

        year.status = AcademicLifecycleStatus.PLANNED
        year.version += 1
        await session.flush()

        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="academic_year.restored",
            target_type="academic_year",
            target_id=year.id,
            request_id=request_id,
        )
        return year

    @staticmethod
    async def get_impact_preview(
        session: AsyncSession,
        school_id: str,
        year_id: str,
    ) -> Dict[str, Any]:
        year = await AcademicYearService.get_year_or_404(session, school_id, year_id)

        # Query term counts
        term_count = await session.scalar(
            select(func.count(AcademicTerm.id)).where(AcademicTerm.academic_year_id == year_id)
        ) or 0

        # Query operational record counts across all active academic tables
        deps = {
            "terms": term_count,
            "enrollments": 0,
            "attendance_records": 0,
            "assessment_marks": 0,
            "timetables": 0,
            "fee_structures": 0,
            "class_teacher_assignments": 0,
            "subject_teacher_assignments": 0,
        }

        enr = await session.scalar(
            select(func.count()).select_from(text("student_enrollments")).where(
                text("academic_year_id = :yid AND school_id = :sid")
            ).params(yid=year_id, sid=school_id)
        ) or 0
        deps["enrollments"] = enr

        att = await session.scalar(
            select(func.count()).select_from(text("student_attendance_records")).where(
                text("session_id = :yid AND school_id = :sid")
            ).params(yid=year_id, sid=school_id)
        ) or 0
        deps["attendance_records"] = att

        marks = await session.scalar(
            select(func.count()).select_from(text("student_assessment_marks")).where(
                text("session_id = :yid AND school_id = :sid")
            ).params(yid=year_id, sid=school_id)
        ) or 0
        deps["assessment_marks"] = marks

        tts = await session.scalar(
            select(func.count()).select_from(text("timetable_slots")).where(
                text("session_id = :yid AND school_id = :sid")
            ).params(yid=year_id, sid=school_id)
        ) or 0
        deps["timetables"] = tts

        cta = await session.scalar(
            select(func.count()).select_from(text("class_teacher_assignments")).where(
                text("session_id = :yid AND school_id = :sid")
            ).params(yid=year_id, sid=school_id)
        ) or 0
        deps["class_teacher_assignments"] = cta

        sta = await session.scalar(
            select(func.count()).select_from(text("subject_teacher_assignments")).where(
                text("session_id = :yid AND school_id = :sid")
            ).params(yid=year_id, sid=school_id)
        ) or 0
        deps["subject_teacher_assignments"] = sta

        fees = await session.scalar(
            select(func.count()).select_from(text("fee_structures")).where(
                text("academic_year_id = :yid AND tenant_id = :sid")
            ).params(yid=year_id, sid=school_id)
        ) or 0
        deps["fee_structures"] = fees

        return {
            "year_id": year.id,
            "name": year.name,
            "status": year.status,
            "dependencies": deps,
        }

    @staticmethod
    async def delete_year(
        session: AsyncSession,
        school_id: str,
        year_id: str,
        actor_user_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> None:
        year = await AcademicYearService.get_year_or_404(session, school_id, year_id)

        if year.status == AcademicLifecycleStatus.ACTIVE:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Active academic year cannot be deleted. Close or switch active session first.",
            )

        # Check dependencies
        preview = await AcademicYearService.get_impact_preview(session, school_id, year_id)
        deps = preview["dependencies"]
        operational_count = (
            deps["enrollments"]
            + deps["attendance_records"]
            + deps["assessment_marks"]
            + deps["timetables"]
            + deps["class_teacher_assignments"]
            + deps["subject_teacher_assignments"]
            + deps["fee_structures"]
        )

        if operational_count > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot delete academic year: {operational_count} operational record(s) exist ({deps['enrollments']} enrollments, {deps['attendance_records']} attendance records, {deps['assessment_marks']} assessment marks, {deps['timetables']} timetable slots). Archive it instead to protect historical data.",
            )

        # Capture attributes before deletion
        year_name = year.name
        year_code = year.code

        # Delete terms under this year
        await session.execute(
            text("DELETE FROM academic_terms WHERE academic_year_id = :yid"),
            {"yid": year_id},
        )

        # Delete the academic year
        await session.delete(year)
        await session.flush()

        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="academic_year.deleted",
            target_type="academic_year",
            target_id=year_id,
            details={"name": year_name, "code": year_code},
            request_id=request_id,
        )
