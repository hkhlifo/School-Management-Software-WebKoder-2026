from datetime import date, datetime, timezone
import uuid
from typing import Any, Dict, List, Optional
from fastapi import HTTPException, status
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.academic import AcademicYear, Class, Section, Stream
from app.models.student_lifecycle import (
    EnrollmentStatus,
    GuardianPermission,
    GuardianProfile,
    GuardianRelationship,
    StudentEnrollment,
    StudentLifecycleStatus,
    StudentPlacementHistory,
    StudentProfile,
)
from app.models.user import User
from app.schemas.student_enrollment import (
    GuardianRelationshipResponse,
    PlacementChangeRequest,
    StudentEnrollmentResponse,
    StudentPlacementHistoryResponse,
    StudentProfileResponse,
)
from app.services.audit import record_audit_log
from app.services.parent_login import login_id_of


class StudentLifecycleService:
    @staticmethod
    async def get_student_details(
        session: AsyncSession,
        school_id: str,
        student_id: str,
    ) -> StudentProfileResponse:
        stmt = (
            select(StudentProfile)
            .where(
                StudentProfile.id == student_id,
                StudentProfile.school_id == school_id,
            )
        )
        res = await session.execute(stmt)
        prof = res.scalar_one_or_none()
        if not prof:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student profile not found.")

        # Get active enrollment
        enr_stmt = (
            select(StudentEnrollment)
            .where(
                StudentEnrollment.student_id == student_id,
                StudentEnrollment.school_id == school_id,
                StudentEnrollment.status == "ACTIVE",
            )
            .order_by(StudentEnrollment.created_at.desc())
            .limit(1)
        )
        enr_res = await session.execute(enr_stmt)
        enr = enr_res.scalar_one_or_none()

        enr_resp = None
        if enr:
            enr_resp = StudentEnrollmentResponse(
                id=enr.id,
                school_id=enr.school_id,
                student_id=enr.student_id,
                academic_year_id=enr.academic_year_id,
                academic_year_name=enr.academic_year.name if enr.academic_year else None,
                class_id=enr.class_id,
                class_name=enr.class_entity.name if enr.class_entity else None,
                stream_id=enr.stream_id,
                stream_name=enr.stream.name if enr.stream else None,
                section_id=enr.section_id,
                section_name=enr.section.name if enr.section else None,
                roll_number=enr.roll_number,
                enrollment_status=enr.enrollment_status,
                effective_from=enr.effective_from,
                effective_to=enr.effective_to,
                created_at=enr.created_at,
            )

        # Get guardians
        g_stmt = (
            select(GuardianRelationship)
            .options(selectinload(GuardianRelationship.guardian_profile))
            .where(
                GuardianRelationship.student_id == student_id,
                GuardianRelationship.school_id == school_id,
                GuardianRelationship.status == "ACTIVE",
            )
        )
        g_res = await session.execute(g_stmt)
        guardians = g_res.scalars().all()

        login_ids = [g.guardian_profile.user_id for g in guardians if g.guardian_profile and g.guardian_profile.user_id]
        logins = {
            u.id: u
            for u in await session.scalars(select(User).where(User.school_id == school_id, User.id.in_(login_ids)))
        }

        guardian_resps: List[GuardianRelationshipResponse] = []
        for g in guardians:
            login = logins.get(g.guardian_profile.user_id) if g.guardian_profile else None
            perms = [p.permission_code for p in g.permissions if p.revoked_at is None]
            guardian_resps.append(
                GuardianRelationshipResponse(
                    id=g.id,
                    guardian_profile_id=g.guardian_profile_id,
                    student_id=g.student_id,
                    display_name=g.guardian_profile.display_name if g.guardian_profile else "Guardian",
                    relationship_type=g.relationship_type,
                    is_primary_contact=g.is_primary_contact,
                    verification_status=g.verification_status,
                    verified_at=g.verified_at,
                    contact_phone=g.guardian_profile.relationship_contact_phone if g.guardian_profile else None,
                    contact_email=g.guardian_profile.relationship_contact_email if g.guardian_profile else None,
                    permissions=perms,
                    login_id=login_id_of(login) if login else None,
                    login_pending=bool(login and login.must_change_password),
                )
            )

        return StudentProfileResponse(
            id=prof.id,
            school_id=prof.school_id,
            user_id=prof.user_id,
            admission_number=prof.admission_number,
            full_name=prof.full_name,
            date_of_birth=prof.date_of_birth,
            gender=prof.gender,
            primary_contact_number=prof.primary_contact_number or prof.student_mobile,
            secondary_contact_number=prof.secondary_contact_number,
            student_mobile=prof.student_mobile or prof.primary_contact_number,
            student_email=prof.student_email,
            address=prof.address,
            lifecycle_status=prof.lifecycle_status,
            created_at=prof.created_at,
            current_enrollment=enr_resp,
            guardians=guardian_resps,
        )

    @staticmethod
    async def change_section_placement(
        session: AsyncSession,
        school_id: str,
        enrollment_id: str,
        payload: PlacementChangeRequest,
        actor_user_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> StudentEnrollmentResponse:
        enr_stmt = (
            select(StudentEnrollment)
            .where(
                StudentEnrollment.id == enrollment_id,
                StudentEnrollment.school_id == school_id,
            )
        )
        res = await session.execute(enr_stmt)
        enr = res.scalar_one_or_none()
        if not enr:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student enrollment not found.")

        # Capacity check on target section with lock
        sec_lock = await session.execute(
            text("SELECT id, capacity, name, class_id FROM sections WHERE id = :sec_id AND school_id = :sid FOR UPDATE;"),
            {"sec_id": payload.target_section_id, "sid": school_id},
        )
        sec_row = sec_lock.fetchone()
        if not sec_row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target section not found.")

        if sec_row[3] != enr.class_id:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Target section must belong to the same class.")

        target_cap = sec_row[1]
        active_count = await session.scalar(
            select(func.count(StudentEnrollment.id)).where(
                StudentEnrollment.section_id == payload.target_section_id,
                StudentEnrollment.status == "ACTIVE",
            )
        ) or 0

        if active_count >= target_cap:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Target section has no available capacity.")

        # Close current placement history
        now = datetime.now(timezone.utc)
        await session.execute(
            text("""
                UPDATE student_placement_history
                SET effective_to = :now
                WHERE enrollment_id = :eid AND effective_to IS NULL;
            """),
            {"now": now, "eid": enrollment_id},
        )

        # Update enrollment
        old_section_id = enr.section_id
        enr.section_id = payload.target_section_id
        if payload.target_stream_id:
            enr.stream_id = payload.target_stream_id
        if payload.roll_number:
            enr.roll_number = payload.roll_number
        enr.row_version += 1
        await session.flush()

        # Create new placement history interval
        new_hist = StudentPlacementHistory(
            school_id=school_id,
            enrollment_id=enrollment_id,
            student_id=enr.student_id,
            academic_year_id=enr.academic_year_id,
            class_id=enr.class_id,
            stream_id=enr.stream_id,
            section_id=enr.section_id,
            roll_number=enr.roll_number,
            effective_from=now,
            change_reason=payload.change_reason,
            changed_by=actor_user_id,
        )
        session.add(new_hist)

        # Audit
        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="student.section_changed",
            target_type="student_enrollment",
            target_id=enr.id,
            details={
                "old_section_id": old_section_id,
                "new_section_id": enr.section_id,
                "reason": payload.change_reason,
            },
            request_id=request_id,
        )

        return StudentEnrollmentResponse(
            id=enr.id,
            school_id=enr.school_id,
            student_id=enr.student_id,
            academic_year_id=enr.academic_year_id,
            class_id=enr.class_id,
            stream_id=enr.stream_id,
            section_id=enr.section_id,
            roll_number=enr.roll_number,
            enrollment_status=enr.enrollment_status,
            effective_from=enr.effective_from,
            effective_to=enr.effective_to,
            created_at=enr.created_at,
        )

    @staticmethod
    async def transition_lifecycle(
        session: AsyncSession,
        school_id: str,
        student_id: str,
        target_status: StudentLifecycleStatus,
        reason: str,
        actor_user_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> StudentProfile:
        prof_res = await session.execute(
            select(StudentProfile).where(StudentProfile.id == student_id, StudentProfile.school_id == school_id)
        )
        prof = prof_res.scalar_one_or_none()
        if not prof:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student profile not found.")

        old_status = prof.lifecycle_status
        prof.lifecycle_status = target_status
        prof.row_version += 1

        if target_status in [StudentLifecycleStatus.TRANSFERRED, StudentLifecycleStatus.WITHDRAWN]:
            # Close active enrollment
            await session.execute(
                text("""
                    UPDATE student_enrollments
                    SET status = :st, enrollment_status = :st, effective_to = CURRENT_DATE, row_version = row_version + 1
                    WHERE student_id = :sid AND school_id = :school_id AND status = 'ACTIVE';
                """),
                {"st": target_status.value, "sid": student_id, "school_id": school_id},
            )

        await session.flush()

        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="student.lifecycle_transitioned",
            target_type="student_profile",
            target_id=student_id,
            details={"from": old_status.value, "to": target_status.value, "reason": reason},
            request_id=request_id,
        )
        return prof

    @staticmethod
    async def assign_alphabetical_roll_numbers(
        session: AsyncSession,
        school_id: str,
        class_id: str,
        section_id: str,
        academic_year_id: Optional[str] = None,
        actor_user_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Step 2: Sequential alphabetical roll number assignment.
        Retrieves all active students in (school_id, class_id, section_id),
        sorts them alphabetically by full_name (case-insensitive),
        and assigns sequential integers as their roll number (1, 2, 3...).
        Atomically updates student_enrollments in the database.
        """
        stmt = (
            select(StudentEnrollment, StudentProfile.full_name)
            .join(StudentProfile, StudentEnrollment.student_id == StudentProfile.id)
            .where(
                StudentEnrollment.school_id == school_id,
                StudentEnrollment.class_id == class_id,
                StudentEnrollment.section_id == section_id,
                StudentEnrollment.status == "ACTIVE",
            )
        )
        if academic_year_id:
            stmt = stmt.where(StudentEnrollment.academic_year_id == academic_year_id)

        stmt = stmt.order_by(
            func.lower(func.trim(StudentProfile.full_name)).asc(),
            StudentProfile.admission_number.asc(),
        )
        rows = (await session.execute(stmt)).all()

        if not rows:
            return []

        updates = []
        for idx, (enr, full_name) in enumerate(rows, start=1):
            new_roll = str(idx)
            if enr.roll_number != new_roll:
                enr.roll_number = new_roll
                enr.updated_at = datetime.now(timezone.utc)
            updates.append({
                "enrollment_id": enr.id,
                "student_id": enr.student_id,
                "full_name": full_name,
                "roll_number": new_roll,
            })

        await session.flush()
        return updates
