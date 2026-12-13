from datetime import date, datetime, timezone
import json
import uuid
from typing import Any, Dict, List, Optional
from fastapi import HTTPException, status
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.academic import AcademicYear, Class, Section
from app.models.student_lifecycle import (
    AgeEligibilityRule,
    AgeOverrideRequest,
    EnrollmentStatus,
    GuardianPermission,
    GuardianProfile,
    GuardianRelationship,
    GuardianVerificationStatus,
    OverrideDecision,
    StudentEnrollment,
    StudentLifecycleStatus,
    StudentPlacementHistory,
    StudentProfile,
)
from app.models.user import User, UserType
from app.schemas.student_enrollment import (
    AgeEligibilityCheckResponse,
    DirectAdmissionRequest,
    DirectAdmissionResponse,
    DuplicateCandidate,
    GuardianRelationshipResponse,
)
from app.services.admission_number import AdmissionNumberService
from app.services.audit import record_audit_log
from app.services.bulk_email_verification_service import BulkEmailVerificationService
from app.services.credential import CredentialService
from app.services.tenant_quota import enforce_and_increment_student_quota


class StudentAdmissionService:
    @staticmethod
    async def check_duplicates(
        session: AsyncSession,
        school_id: str,
        full_name: str,
        date_of_birth: Optional[date] = None,
        guardian_phone: Optional[str] = None,
    ) -> List[DuplicateCandidate]:
        candidates: List[DuplicateCandidate] = []
        clean_name = full_name.strip().lower()

        stmt = (
            select(StudentProfile)
            .where(
                StudentProfile.school_id == school_id,
                func.lower(StudentProfile.full_name) == clean_name,
            )
        )
        res = await session.execute(stmt)
        matched_profiles = res.scalars().all()

        for prof in matched_profiles:
            reasons = ["Matching full name"]
            score = 0.7
            if date_of_birth and prof.date_of_birth == date_of_birth:
                reasons.append("Matching date of birth")
                score += 0.25

            candidates.append(
                DuplicateCandidate(
                    student_id=prof.id,
                    admission_number=prof.admission_number,
                    full_name=prof.full_name,
                    date_of_birth=prof.date_of_birth,
                    similarity_score=min(1.0, score),
                    match_reasons=reasons,
                )
            )

        return candidates

    @staticmethod
    async def check_age_eligibility(
        session: AsyncSession,
        school_id: str,
        class_id: str,
        target_session_id: str,
        date_of_birth: date,
    ) -> AgeEligibilityCheckResponse:
        session_res = await session.execute(
            select(AcademicYear).where(AcademicYear.id == target_session_id, AcademicYear.school_id == school_id)
        )
        ay = session_res.scalar_one_or_none()
        if not ay:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target academic session not found.")

        cutoff_date = ay.start_date
        age_in_days = (cutoff_date - date_of_birth).days
        calculated_age = round(age_in_days / 365.25, 1)

        rule_res = await session.execute(
            select(AgeEligibilityRule).where(
                AgeEligibilityRule.school_id == school_id,
                AgeEligibilityRule.class_id == class_id,
            ).limit(1)
        )
        rule = rule_res.scalar_one_or_none()

        min_age = float(rule.minimum_age) if rule else 3.0
        max_age = float(rule.maximum_age) if rule else 20.0

        if calculated_age < min_age or calculated_age > max_age:
            return AgeEligibilityCheckResponse(
                eligible=False,
                calculated_age=calculated_age,
                cutoff_date=cutoff_date,
                minimum_age=min_age,
                maximum_age=max_age,
                reason=f"Age {calculated_age} years is outside required range ({min_age} - {max_age} years) as of {cutoff_date}.",
                requires_override=True,
            )

        return AgeEligibilityCheckResponse(
            eligible=True,
            calculated_age=calculated_age,
            cutoff_date=cutoff_date,
            minimum_age=min_age,
            maximum_age=max_age,
            reason=None,
            requires_override=False,
        )

    @staticmethod
    async def direct_admit(
        session: AsyncSession,
        school_id: str,
        payload: DirectAdmissionRequest,
        actor_user_id: Optional[str] = None,
        request_id: Optional[str] = None,
        invitation_source: str = "ADMISSION",
    ) -> DirectAdmissionResponse:
        # 1. Idempotency Check
        if payload.idempotency_key:
            idem_res = await session.execute(
                text("SELECT result_reference FROM idempotency_records WHERE school_id = :sid AND operation = 'direct_admit' AND idempotency_key = :ikey"),
                {"sid": school_id, "ikey": payload.idempotency_key},
            )
            existing_result = idem_res.scalar_one_or_none()
            if existing_result:
                return DirectAdmissionResponse.model_validate(existing_result)

        # 2. Duplicate Detection (cannot be bypassed by age_override_request_id)
        duplicates = await StudentAdmissionService.check_duplicates(
            session=session,
            school_id=school_id,
            full_name=payload.full_name,
            date_of_birth=payload.date_of_birth,
        )
        if duplicates:
            # If exact match exists with similarity >= 0.9, require review
            high_match = [d for d in duplicates if d.similarity_score >= 0.9]
            if high_match:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Possible duplicate student record detected ({high_match[0].full_name}, {high_match[0].admission_number}). Review required before admission.",
                )

        # 3. Age Eligibility & Override Check
        age_check = await StudentAdmissionService.check_age_eligibility(
            session=session,
            school_id=school_id,
            class_id=payload.class_id,
            target_session_id=payload.academic_session_id,
            date_of_birth=payload.date_of_birth,
        )

        if not age_check.eligible:
            if not payload.age_override_request_id:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Age eligibility failed: {age_check.reason}. Approved age override required to proceed.",
                )

            # Verify override approval with row-level lock
            override_res = await session.execute(
                select(AgeOverrideRequest)
                .where(
                    AgeOverrideRequest.id == payload.age_override_request_id,
                    AgeOverrideRequest.school_id == school_id,
                    AgeOverrideRequest.decision == OverrideDecision.APPROVED,
                )
                .with_for_update()
            )
            override = override_res.scalar_one_or_none()
            if not override:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Specified age override request is not approved or not found.",
                )

            # Bind to class_id
            if override.class_id != payload.class_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Age override is approved for class {override.class_id}, not {payload.class_id}.",
                )

            # Bind to target_session_id
            if override.target_session_id != payload.academic_session_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Age override is approved for academic session {override.target_session_id}, not {payload.academic_session_id}.",
                )

            # Candidate binding
            cand_ref = (override.student_candidate_reference or "").strip().lower()
            cand_name = (payload.full_name or "").strip().lower()
            if cand_ref and cand_name and cand_ref not in cand_name and cand_name not in cand_ref:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Age override candidate '{override.student_candidate_reference}' does not match '{payload.full_name}'.",
                )

            # Single-use consumption
            override.decision = OverrideDecision.CONSUMED

        # 4. Atomic Section Capacity Check with Row-Level Lock (optional)
        if payload.section_id:
            sec_lock = await session.execute(
                text("SELECT id, capacity, name, class_id FROM sections WHERE id = :sec_id AND school_id = :sid FOR UPDATE;"),
                {"sec_id": payload.section_id, "sid": school_id},
            )
            sec_row = sec_lock.fetchone()
            if not sec_row:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target section not found.")

            if sec_row[3] != payload.class_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Section {payload.section_id} belongs to class {sec_row[3]}, not {payload.class_id}.",
                )

            section_capacity = sec_row[1]
            active_enrollments = await session.scalar(
                select(func.count(StudentEnrollment.id)).where(
                    StudentEnrollment.section_id == payload.section_id,
                    StudentEnrollment.status == "ACTIVE",
                )
            ) or 0

            if active_enrollments >= section_capacity:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"SECTION_CAPACITY_REACHED: Section '{sec_row[2]}' is at full capacity ({active_enrollments}/{section_capacity} seats).",
                )

        # 4b. Plan Student Quota Check & Atomic Increment
        await enforce_and_increment_student_quota(session, school_id)

        # 5. Fetch Session & Class info for Admission Number (tenant-scoped)
        ay_res = await session.execute(
            select(AcademicYear).where(
                AcademicYear.id == payload.academic_session_id,
                AcademicYear.school_id == school_id,
            )
        )
        ay = ay_res.scalar_one_or_none()
        if not ay:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Academic session not found.")
        cls_res = await session.execute(
            select(Class).where(
                Class.id == payload.class_id,
                Class.school_id == school_id,
            )
        )
        cls = cls_res.scalar_one_or_none()
        if not cls:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target class not found.")

        admission_num = await AdmissionNumberService.generate_admission_number(
            session=session,
            school_id=school_id,
            academic_year_code=ay.code,
            class_name=cls.name,
        )

        # 6. Provision Student User Account (Argon2id, CSPRNG Temporary Password)
        user_id = f"usr-{uuid.uuid4().hex[:12]}"
        temp_pw = CredentialService.generate_temporary_password()
        pw_hash = CredentialService.hash_password(temp_pw)
        student_email = payload.student_email or f"{admission_num.replace('/', '').lower()}@school.internal"

        user = User(
            id=user_id,
            school_id=school_id,
            user_type=UserType.STUDENT.value,
            name=payload.full_name,
            email=student_email,
            username=admission_num,
            password_hash=pw_hash,
            is_active=True,
            must_change_password=True,
            account_status="ACTIVE",
            credential_version=1,
            normalized_email=student_email.strip().lower(),
            phone=payload.primary_contact_number or payload.student_mobile,
        )
        session.add(user)
        await session.flush()

        # 7. Create StudentProfile
        primary_phone = payload.primary_contact_number or payload.student_mobile or None
        secondary_phone = payload.secondary_contact_number or None

        student_prof = StudentProfile(
            school_id=school_id,
            user_id=user_id,
            admission_number=admission_num,
            full_name=payload.full_name,
            date_of_birth=payload.date_of_birth,
            gender=payload.gender,
            primary_contact_number=primary_phone,
            secondary_contact_number=secondary_phone,
            student_mobile=payload.student_mobile or primary_phone,
            student_email=payload.student_email,
            address=payload.address,
            current_academic_year_id=payload.academic_session_id,
            lifecycle_status=StudentLifecycleStatus.ACTIVE,
            row_version=1,
        )
        session.add(student_prof)
        await session.flush()

        # 8. Create StudentEnrollment
        enrollment = StudentEnrollment(
            school_id=school_id,
            student_id=student_prof.id,
            academic_year_id=payload.academic_session_id,
            class_id=payload.class_id,
            stream_id=payload.stream_id,
            section_id=payload.section_id,
            status="ACTIVE",
            enrollment_status=EnrollmentStatus.ACTIVE,
            effective_from=date.today(),
            row_version=1,
        )
        session.add(enrollment)
        await session.flush()

        # 9. Create StudentPlacementHistory
        placement = StudentPlacementHistory(
            school_id=school_id,
            enrollment_id=enrollment.id,
            student_id=student_prof.id,
            academic_year_id=payload.academic_session_id,
            class_id=payload.class_id,
            stream_id=payload.stream_id,
            section_id=payload.section_id,
            change_reason="Initial administrative admission",
            changed_by=actor_user_id,
        )
        session.add(placement)

        # 10. Process Guardians
        guardian_responses: List[GuardianRelationshipResponse] = []
        admitted_guardian_invites = []
        for g_input in payload.guardians:
            # Check or create GuardianProfile
            gp_id = f"gp-{uuid.uuid4().hex[:12]}"
            guardian_prof = GuardianProfile(
                id=gp_id,
                school_id=school_id,
                display_name=g_input.full_name,
                relationship_contact_email=g_input.email,
                relationship_contact_phone=g_input.phone,
            )
            session.add(guardian_prof)
            await session.flush()

            rel_id = f"gr-{uuid.uuid4().hex[:12]}"
            rel = GuardianRelationship(
                id=rel_id,
                school_id=school_id,
                guardian_profile_id=guardian_prof.id,
                student_id=student_prof.id,
                relationship_type=g_input.relationship_type,
                is_primary_contact=g_input.is_primary_contact,
                verification_status=GuardianVerificationStatus.OTP_VERIFIED if g_input.phone else GuardianVerificationStatus.PENDING,
                verified_at=datetime.now(timezone.utc) if g_input.phone else None,
                status="ACTIVE",
            )
            session.add(rel)
            await session.flush()

            # Assign requested permissions
            for p_code in g_input.requested_permissions:
                perm = GuardianPermission(
                    school_id=school_id,
                    guardian_relationship_id=rel.id,
                    permission_code=p_code,
                    granted_by=actor_user_id,
                )
                session.add(perm)

            admitted_guardian_invites.append(
                (
                    guardian_prof.id,
                    guardian_prof.user_id,
                    guardian_prof.relationship_contact_email,
                    rel.status,
                    rel.access_status,
                    rel.verification_status.value
                    if hasattr(rel.verification_status, "value")
                    else str(rel.verification_status),
                )
            )
            guardian_responses.append(
                GuardianRelationshipResponse(
                    id=rel.id,
                    guardian_profile_id=guardian_prof.id,
                    student_id=student_prof.id,
                    display_name=guardian_prof.display_name,
                    relationship_type=rel.relationship_type,
                    is_primary_contact=rel.is_primary_contact,
                    verification_status=rel.verification_status,
                    verified_at=rel.verified_at,
                    contact_phone=guardian_prof.relationship_contact_phone,
                    contact_email=guardian_prof.relationship_contact_email,
                    permissions=g_input.requested_permissions,
                )
            )

        # 10a. Enqueue email verification invitation intents inside the same admission transaction
        if admitted_guardian_invites:
            await BulkEmailVerificationService.enqueue_admission_invitations(
                session=session,
                school_id=school_id,
                student_id=student_prof.id,
                guardians=admitted_guardian_invites,
                actor_user_id=actor_user_id,
                source=invitation_source,
            )

        # 10b. Auto-generate Fee Ledger for enrolled student
        try:
            from app.services.fee_ledger_service import FeeLedgerService
            await FeeLedgerService.auto_sync_enrollments_to_ledgers(
                session=session,
                tenant_id=school_id,
                academic_year_id=payload.academic_session_id,
                class_id=payload.class_id,
            )
        except Exception:
            pass

        # 11. Record Audit Log
        await record_audit_log(
            session=session,
            actor_user_id=actor_user_id,
            action="student.admitted",
            target_type="student_profile",
            target_id=student_prof.id,
            details={
                "admission_number": admission_num,
                "full_name": payload.full_name,
                "academic_year_id": payload.academic_session_id,
                "class_id": payload.class_id,
                "section_id": payload.section_id,
            },
            request_id=request_id,
        )

        response = DirectAdmissionResponse(
            student_id=student_prof.id,
            admission_number=admission_num,
            enrollment_id=enrollment.id,
            account_status="ACTIVE",
            temporary_activation_token=temp_pw,
            guardian_relationships=guardian_responses,
            request_id=request_id,
        )

        # 12. Record Idempotency (Mask plaintext password)
        if payload.idempotency_key:
            idemp_data = response.model_dump(mode="json")
            idemp_data["temporary_activation_token"] = "[REDACTED_AFTER_PROVISIONING]"
            await session.execute(
                text("""
                    INSERT INTO idempotency_records (
                        id, school_id, actor_user_id, operation, idempotency_key, result_reference, status, expires_at
                    ) VALUES (
                        :id, :sid, :aid, 'direct_admit', :ikey, CAST(:res AS JSONB), 'COMPLETED', NOW() + INTERVAL '24 hours'
                    ) ON CONFLICT (school_id, operation, idempotency_key) DO NOTHING;
                """),
                {
                    "id": f"idemp-{uuid.uuid4().hex[:16]}",
                    "sid": school_id,
                    "aid": actor_user_id,
                    "ikey": payload.idempotency_key,
                    "res": json.dumps(idemp_data),
                },
            )

        return response
