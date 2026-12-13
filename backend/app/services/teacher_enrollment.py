from datetime import datetime, timezone
import secrets
from typing import Optional, Tuple
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.school import School
from app.models.teacher_lifecycle import (
    AccountStatus,
    EmploymentStatus,
    SchoolMembership,
    TeacherEmployment,
    TeacherOnboardingTask,
)
from app.models.user import User, UserType
from app.schemas.teacher_enrollment import TeacherEnrollmentCreate, TeacherEmploymentResponse
from app.services.audit import record_audit_log
from app.services.credential import CredentialService
from app.services.geography import GeographyService
from app.services.tenant_quota import enforce_and_increment_staff_quota


class TeacherEnrollmentService:
    @staticmethod
    async def generate_unique_employee_code(session: AsyncSession, school_id: str) -> str:
        """
        Generates server-side unique employee code with collision retry handling (TR06, AT-07).
        """
        for _ in range(5):
            suffix = secrets.token_hex(3).upper()
            code = f"SCH-TCH-{suffix}"
            exists = await session.scalar(
                select(func.count(TeacherEmployment.id)).where(
                    TeacherEmployment.school_id == school_id,
                    TeacherEmployment.employee_code == code,
                )
            )
            if not exists:
                return code
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="We could not generate an employee code. Please retry.",
        )

    @staticmethod
    async def create_employment(
        session: AsyncSession,
        school_id: str,
        payload: TeacherEnrollmentCreate,
        actor_user_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> Tuple[TeacherEmploymentResponse, Optional[str]]:
        # 1. Geography validation (TR28, AT-05, AT-40)
        if not GeographyService.is_valid_state(payload.state_code):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Select a valid State or Union Territory: '{payload.state_code}'.",
            )
        if not GeographyService.is_valid_district(payload.state_code, payload.district_code):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"District '{payload.district_code}' does not belong to State '{payload.state_code}'.",
            )

        # 2. Check school exists
        school = await session.get(School, school_id)
        if not school:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="School tenant not found.",
            )

        norm_email = payload.email.strip().lower()

        # 3. Prevent cross-tenant linking or hijacking of platform super_admin
        sa_stmt = (
            select(User.id)
            .where(
                User.school_id.is_(None),
                User.user_type == UserType.SUPER_ADMIN.value,
                func.lower(func.trim(User.email)) == norm_email,
            )
            .execution_options(ignore_tenant=True)
        )
        if (await session.execute(sa_stmt)).scalars().first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This email address is reserved for platform administration.",
            )

        # Resolve User identity strictly within the caller's school tenant
        user_stmt = (
            select(User)
            .where(
                User.school_id == school_id,
                func.lower(func.trim(User.email)) == norm_email,
            )
        )
        user = (await session.execute(user_stmt)).scalars().first()

        temp_password: Optional[str] = None
        user_is_new = False

        if not user:
            # Create new school-scoped Person/User identity
            user_is_new = True
            temp_password = CredentialService.generate_temporary_password(16)
            hashed_pw = await CredentialService.hash_password_async(temp_password)

            full_display_name = payload.display_name or f"{payload.given_name} {payload.family_name or ''}".strip()
            user_id = f"usr-{uuid.uuid4().hex[:16]}"
            user = User(
                id=user_id,
                school_id=school_id,
                user_type=UserType.TEACHER.value,
                name=full_display_name,
                email=norm_email,
                normalized_email=norm_email,
                username=norm_email,
                password_hash=hashed_pw,
                is_active=True,
                must_change_password=True,
                account_status=AccountStatus.ACTIVE.value,
                credential_version=1,
                phone=payload.phone,
                state=payload.state_code,
                district=payload.district_code,
            )
            session.add(user)
            await session.flush()
        else:
            if user.user_type in (UserType.STUDENT.value, UserType.PARENT.value, UserType.SUPER_ADMIN.value):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="User account in this school is assigned to a different non-faculty role.",
                )

            # Existing Person in this school: Check if active Teacher membership already exists for this school
            existing_mem = await session.scalar(
                select(SchoolMembership).where(
                    SchoolMembership.school_id == school_id,
                    SchoolMembership.user_id == user.id,
                    SchoolMembership.role == "TEACHER",
                    SchoolMembership.membership_status == "ACTIVE",
                )
            )
            if existing_mem:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This faculty member already holds an active teaching membership in this school.",
                )

        # 3b. Plan Staff Quota Check & Atomic Increment
        await enforce_and_increment_staff_quota(session, school_id)

        # 4. Create School Membership (TR01)
        membership_id = f"mem-{uuid.uuid4().hex[:16]}"
        membership = SchoolMembership(
            id=membership_id,
            school_id=school_id,
            user_id=user.id,
            role="TEACHER",
            membership_status="ACTIVE",
            row_version=1,
        )
        session.add(membership)
        await session.flush()

        # 5. Generate unique employee code
        employee_code = await TeacherEnrollmentService.generate_unique_employee_code(session, school_id)

        # 6. Create Teacher Employment record (TR01, TR12)
        employment_id = f"emp-{uuid.uuid4().hex[:16]}"
        employment = TeacherEmployment(
            id=employment_id,
            school_id=school_id,
            membership_id=membership.id,
            user_id=user.id,
            employee_code=employee_code,
            designation=payload.designation,
            department=payload.department,
            employment_type=payload.employment_type.value,
            specialization=payload.specialization,
            joining_date=payload.joining_date,
            probation_start_date=payload.probation_start_date,
            probation_end_date=payload.probation_end_date,
            contract_start_date=payload.contract_start_date,
            contract_end_date=payload.contract_end_date,
            employment_status=EmploymentStatus.PENDING_VERIFICATION.value,
            created_by_user_id=actor_user_id,
            updated_by_user_id=actor_user_id,
            row_version=1,
        )
        session.add(employment)
        await session.flush()

        # 7. Seed required onboarding tasks (TR27)
        tasks = [
            ("TASK-ID-VERIFY", "Identity Document & Address Verification", True),
            ("TASK-QUAL-VERIFY", "Academic Qualification & Degree Verification", True),
            ("TASK-BG-CHECK", "Background & Police Verification Check", True),
            ("TASK-SYS-ORIENTATION", "WebKoder School ERP Software System & Policy Orientation", False),
        ]
        for t_code, t_name, req in tasks:
            t = TeacherOnboardingTask(
                id=f"tsk-{uuid.uuid4().hex[:16]}",
                school_id=school_id,
                teacher_employment_id=employment.id,
                task_code=t_code,
                task_name=t_name,
                is_required=req,
                task_status="PENDING",
            )
            session.add(t)

        # 8. Record immutable audit log (TR09, TR17)
        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="TEACHER_ENROLLMENT_CREATED",
            target_type="teacher_employment",
            target_id=employment.id,
            details={
                "school_id": school_id,
                "user_id": user.id,
                "employee_code": employee_code,
                "user_created": user_is_new,
                "employment_status": employment.employment_status,
            },
            request_id=request_id,
        )

        resp = TeacherEmploymentResponse(
            id=employment.id,
            school_id=employment.school_id,
            membership_id=employment.membership_id,
            user_id=employment.user_id,
            employee_code=employment.employee_code,
            display_name=user.name,
            email=user.email,
            phone=user.phone,
            state_code=user.state,
            district_code=user.district,
            designation=employment.designation,
            department=employment.department,
            employment_type=employment.employment_type,
            specialization=employment.specialization,
            joining_date=employment.joining_date,
            probation_start_date=employment.probation_start_date,
            probation_end_date=employment.probation_end_date,
            contract_start_date=employment.contract_start_date,
            contract_end_date=employment.contract_end_date,
            employment_status=employment.employment_status,
            account_status=user.account_status,
            must_change_password=user.must_change_password,
            row_version=employment.row_version,
            created_at=employment.created_at,
            updated_at=employment.updated_at,
        )

        return resp, temp_password
