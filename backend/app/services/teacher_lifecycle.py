from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.teacher_lifecycle import (
    AccountStatus,
    EmploymentStatus,
    SchoolMembership,
    TeacherDocument,
    TeacherEmployment,
    TeacherExperience,
    TeacherOnboardingTask,
    TeacherQualification,
    VerificationStatus,
)
from app.models.user import User
from app.schemas.teacher_enrollment import (
    TeacherCredentialResetResponse,
    TeacherDocumentResponse,
    TeacherEmploymentResponse,
    TeacherExperienceResponse,
    TeacherOnboardingTaskResponse,
    TeacherProfilePatch,
    TeacherQualificationResponse,
    TeacherStatusTransitionRequest,
    VerificationDecisionRequest,
)
from app.services.audit import record_audit_log
from app.services.credential import CredentialService


class TeacherLifecycleService:
    @staticmethod
    async def get_employment_or_404(
        session: AsyncSession, school_id: str, employment_id: str
    ) -> TeacherEmployment:
        stmt = (
            select(TeacherEmployment)
            .where(
                TeacherEmployment.id == employment_id,
                TeacherEmployment.school_id == school_id,
            )
        )
        emp = (await session.execute(stmt)).scalars().first()
        if not emp:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Teacher employment record not found in this school context.",
            )
        return emp

    @staticmethod
    async def list_employments(
        session: AsyncSession,
        school_id: str,
        q: Optional[str] = None,
        employment_status: Optional[str] = None,
        designation: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> Tuple[List[TeacherEmploymentResponse], int]:
        query = (
            select(TeacherEmployment, User)
            .join(User, TeacherEmployment.user_id == User.id)
            .where(TeacherEmployment.school_id == school_id)
        )
        count_query = (
            select(func.count(TeacherEmployment.id))
            .join(User, TeacherEmployment.user_id == User.id)
            .where(TeacherEmployment.school_id == school_id)
        )

        if employment_status and employment_status.strip():
            clean_status = employment_status.strip().upper().replace(" ", "_")
            status_filter = func.upper(TeacherEmployment.employment_status) == clean_status
            query = query.where(status_filter)
            count_query = count_query.where(status_filter)

        if designation and designation.strip():
            desig_filter = TeacherEmployment.designation == designation.strip()
            query = query.where(desig_filter)
            count_query = count_query.where(desig_filter)

        if q and q.strip():
            tokens = [t.strip() for t in q.strip().split() if t.strip()]
            for token in tokens:
                search_term = f"%{token}%"
                token_filter = or_(
                    User.name.ilike(search_term),
                    User.email.ilike(search_term),
                    TeacherEmployment.employee_code.ilike(search_term),
                    TeacherEmployment.specialization.ilike(search_term),
                )
                query = query.where(token_filter)
                count_query = count_query.where(token_filter)

        # Count total
        total = (await session.execute(count_query)).scalar() or 0

        # Paginate
        query = query.order_by(TeacherEmployment.joining_date.desc(), TeacherEmployment.created_at.desc())
        offset = (page - 1) * page_size
        query = query.offset(offset).limit(page_size)

        results = (await session.execute(query)).all()

        items = []
        for emp, u in results:
            items.append(
                TeacherEmploymentResponse(
                    id=emp.id,
                    school_id=emp.school_id,
                    membership_id=emp.membership_id,
                    user_id=emp.user_id,
                    employee_code=emp.employee_code,
                    display_name=u.name if u else "Unknown",
                    email=u.email if u else "",
                    phone=u.phone if u else None,
                    state_code=u.state if u else None,
                    district_code=u.district if u else None,
                    designation=emp.designation,
                    department=emp.department,
                    employment_type=emp.employment_type or "PERMANENT",
                    specialization=emp.specialization,
                    joining_date=emp.joining_date,
                    probation_start_date=emp.probation_start_date,
                    probation_end_date=emp.probation_end_date,
                    contract_start_date=emp.contract_start_date,
                    contract_end_date=emp.contract_end_date,
                    employment_status=emp.employment_status,
                    account_status=u.account_status if u else "INACTIVE",
                    must_change_password=u.must_change_password if u else False,
                    separation_effective_date=emp.separation_effective_date,
                    archived_at=emp.archived_at,
                    archive_reason=emp.archive_reason,
                    row_version=emp.row_version or 1,
                    created_at=emp.created_at,
                    updated_at=emp.updated_at,
                )
            )

        return items, total

    @staticmethod
    async def get_employment_details(
        session: AsyncSession, school_id: str, employment_id: str
    ) -> Dict[str, Any]:
        emp = await TeacherLifecycleService.get_employment_or_404(session, school_id, employment_id)
        user = await session.get(User, emp.user_id)

        # Fetch qualifications
        quals = (
            await session.execute(
                select(TeacherQualification).where(TeacherQualification.teacher_employment_id == emp.id)
            )
        ).scalars().all()

        # Fetch experiences
        exps = (
            await session.execute(
                select(TeacherExperience).where(TeacherExperience.teacher_employment_id == emp.id)
            )
        ).scalars().all()

        # Fetch documents
        docs = (
            await session.execute(
                select(TeacherDocument).where(TeacherDocument.teacher_employment_id == emp.id)
            )
        ).scalars().all()

        # Fetch onboarding tasks
        tasks = (
            await session.execute(
                select(TeacherOnboardingTask).where(TeacherOnboardingTask.teacher_employment_id == emp.id)
            )
        ).scalars().all()

        return {
            "employment": TeacherEmploymentResponse(
                id=emp.id,
                school_id=emp.school_id,
                membership_id=emp.membership_id,
                user_id=emp.user_id,
                employee_code=emp.employee_code,
                display_name=user.name if user else "",
                email=user.email if user else "",
                phone=user.phone if user else None,
                state_code=user.state if user else None,
                district_code=user.district if user else None,
                designation=emp.designation,
                department=emp.department,
                employment_type=emp.employment_type,
                specialization=emp.specialization,
                joining_date=emp.joining_date,
                probation_start_date=emp.probation_start_date,
                probation_end_date=emp.probation_end_date,
                contract_start_date=emp.contract_start_date,
                contract_end_date=emp.contract_end_date,
                employment_status=emp.employment_status,
                account_status=user.account_status if user else "ACTIVE",
                must_change_password=user.must_change_password if user else False,
                separation_effective_date=emp.separation_effective_date,
                archived_at=emp.archived_at,
                archive_reason=emp.archive_reason,
                row_version=emp.row_version,
                created_at=emp.created_at,
                updated_at=emp.updated_at,
            ),
            "qualifications": [TeacherQualificationResponse.model_validate(q) for q in quals],
            "experiences": [TeacherExperienceResponse.model_validate(e) for e in exps],
            "documents": [TeacherDocumentResponse.model_validate(d) for d in docs],
            "onboarding_tasks": [TeacherOnboardingTaskResponse.model_validate(t) for t in tasks],
        }

    @staticmethod
    async def patch_profile(
        session: AsyncSession,
        school_id: str,
        employment_id: str,
        payload: TeacherProfilePatch,
        actor_user_id: Optional[str],
        actor_role: str,
    ) -> TeacherEmploymentResponse:
        if actor_role not in ("admin", "super_admin", "principal", "teacher"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: Access denied.",
            )
        emp = await TeacherLifecycleService.get_employment_or_404(session, school_id, employment_id)
        user = await session.get(User, emp.user_id)

        if not user or not user.is_active or (user.account_status or "ACTIVE").upper() != "ACTIVE":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot modify profile: teacher user account is inactive or disabled.",
            )

        if emp.employment_status in (EmploymentStatus.ARCHIVED.value, EmploymentStatus.REJECTED.value, EmploymentStatus.SUSPENDED.value):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Cannot modify profile of a teacher with status '{emp.employment_status}'.",
            )

        # Optimistic locking check (TR19, TR36, AT-30)
        if emp.row_version != payload.row_version:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This record was changed by another administrator. Reload and review the latest version.",
            )

        # Teacher self-service permissions boundary (TR16, AT-17)
        if actor_role == "teacher" and actor_user_id != user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to modify another teacher's profile.",
            )

        if payload.display_name:
            user.name = payload.display_name
        if payload.phone is not None:
            user.phone = payload.phone
        if payload.designation is not None and actor_role != "teacher":
            emp.designation = payload.designation
        if payload.department is not None and actor_role != "teacher":
            emp.department = payload.department
        if payload.specialization is not None:
            emp.specialization = payload.specialization

        emp.row_version += 1
        emp.updated_by_user_id = actor_user_id
        await session.flush()

        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="TEACHER_PROFILE_UPDATED",
            target_type="teacher_employment",
            target_id=emp.id,
            details={"updated_fields": payload.model_dump(exclude_unset=True)},
        )

        return TeacherEmploymentResponse(
            id=emp.id,
            school_id=emp.school_id,
            membership_id=emp.membership_id,
            user_id=emp.user_id,
            employee_code=emp.employee_code,
            display_name=user.name,
            email=user.email,
            phone=user.phone,
            state_code=user.state,
            district_code=user.district,
            designation=emp.designation,
            department=emp.department,
            employment_type=emp.employment_type,
            specialization=emp.specialization,
            joining_date=emp.joining_date,
            probation_start_date=emp.probation_start_date,
            probation_end_date=emp.probation_end_date,
            contract_start_date=emp.contract_start_date,
            contract_end_date=emp.contract_end_date,
            employment_status=emp.employment_status,
            account_status=user.account_status,
            must_change_password=user.must_change_password,
            row_version=emp.row_version,
            created_at=emp.created_at,
            updated_at=emp.updated_at,
        )

    @staticmethod
    async def transition_status(
        session: AsyncSession,
        school_id: str,
        employment_id: str,
        payload: TeacherStatusTransitionRequest,
        actor_user_id: Optional[str],
    ) -> TeacherEmploymentResponse:
        emp = await TeacherLifecycleService.get_employment_or_404(session, school_id, employment_id)
        user = await session.get(User, emp.user_id)

        if emp.row_version != payload.row_version:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This record was changed by another administrator. Reload and review the latest version.",
            )

        current = emp.employment_status
        target = payload.target_status.value

        # State transition validation (TR12, AT-14, spec §5.2)
        ALLOWED_TRANSITIONS = {
            EmploymentStatus.DRAFT.value: [EmploymentStatus.PENDING_VERIFICATION.value],
            EmploymentStatus.PENDING_VERIFICATION.value: [EmploymentStatus.ACTIVE.value, EmploymentStatus.REJECTED.value],
            EmploymentStatus.REJECTED.value: [EmploymentStatus.DRAFT.value],
            EmploymentStatus.ACTIVE.value: [EmploymentStatus.ON_LEAVE.value, EmploymentStatus.SUSPENDED.value, EmploymentStatus.RESIGNING.value],
            EmploymentStatus.ON_LEAVE.value: [EmploymentStatus.ACTIVE.value],
            EmploymentStatus.SUSPENDED.value: [EmploymentStatus.ACTIVE.value],
            EmploymentStatus.RESIGNING.value: [EmploymentStatus.HANDOVER_PENDING.value, EmploymentStatus.ARCHIVED.value],
            EmploymentStatus.HANDOVER_PENDING.value: [EmploymentStatus.ARCHIVED.value, EmploymentStatus.RESIGNING.value],
            EmploymentStatus.ARCHIVED.value: [],
        }

        if target not in ALLOWED_TRANSITIONS.get(current, []):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Invalid state transition: Cannot transition from '{current}' to '{target}'.",
            )

        if target == EmploymentStatus.ACTIVE.value:
            # Auto-complete pending onboarding tasks when admin explicitly approves activation
            pending_tasks = (
                await session.execute(
                    select(TeacherOnboardingTask).where(
                        TeacherOnboardingTask.teacher_employment_id == emp.id,
                        TeacherOnboardingTask.task_status.notin_(["COMPLETED", "WAIVED"]),
                    )
                )
            ).scalars().all()
            now_utc = datetime.now(timezone.utc)
            for t in pending_tasks:
                t.task_status = "COMPLETED"
                t.completed_at = now_utc
                t.completed_by_user_id = actor_user_id

            if user:
                user.is_active = True
                user.account_status = AccountStatus.ACTIVE.value
        elif target in (EmploymentStatus.SUSPENDED.value, EmploymentStatus.ARCHIVED.value):
            if user:
                user.is_active = False
                user.account_status = AccountStatus.SUSPENDED.value

        emp.employment_status = target
        if target == EmploymentStatus.RESIGNING.value:
            emp.separation_effective_date = payload.effective_date

        emp.row_version += 1
        emp.updated_by_user_id = actor_user_id
        await session.flush()

        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="TEACHER_EMPLOYMENT_STATUS_CHANGED",
            target_type="teacher_employment",
            target_id=emp.id,
            details={"from": current, "to": target, "reason": payload.reason},
        )

        return TeacherEmploymentResponse(
            id=emp.id,
            school_id=emp.school_id,
            membership_id=emp.membership_id,
            user_id=emp.user_id,
            employee_code=emp.employee_code,
            display_name=user.name,
            email=user.email,
            phone=user.phone,
            state_code=user.state,
            district_code=user.district,
            designation=emp.designation,
            department=emp.department,
            employment_type=emp.employment_type,
            specialization=emp.specialization,
            joining_date=emp.joining_date,
            probation_start_date=emp.probation_start_date,
            probation_end_date=emp.probation_end_date,
            contract_start_date=emp.contract_start_date,
            contract_end_date=emp.contract_end_date,
            employment_status=emp.employment_status,
            account_status=user.account_status,
            must_change_password=user.must_change_password,
            row_version=emp.row_version,
            created_at=emp.created_at,
            updated_at=emp.updated_at,
        )

    @staticmethod
    async def reset_credential(
        session: AsyncSession,
        school_id: str,
        employment_id: str,
        reason: str,
        actor_user_id: Optional[str],
    ) -> TeacherCredentialResetResponse:
        emp = await TeacherLifecycleService.get_employment_or_404(session, school_id, employment_id)
        user = await session.get(User, emp.user_id)

        # 1. Generate new temporary password (TR08)
        new_temp_pw = CredentialService.generate_temporary_password(16)
        user.password_hash = CredentialService.hash_password(new_temp_pw)
        user.must_change_password = True

        # 2. Revoke active sessions (TR11, AT-12)
        new_version = await CredentialService.revoke_sessions(session, user.id)

        # 3. Audit without secret (TR09, AT-33)
        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="TEACHER_CREDENTIAL_RESET",
            target_type="user",
            target_id=user.id,
            details={"school_id": school_id, "reason": reason, "credential_version": new_version},
        )

        return TeacherCredentialResetResponse(
            temporary_password=new_temp_pw,
            must_change_password=True,
            credential_version=new_version,
        )
