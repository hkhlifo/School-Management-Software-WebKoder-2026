from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
import jwt
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.student.deps import require_student
from app.db.session import get_db_session
from app.middleware.tenant import JWT_ALGORITHM, JWT_SECRET_KEY
from app.models.academic import AcademicYear, Class, ClassSubject, Section
from app.models.principal import ClassTeacherAssignment
from sqlalchemy.orm import selectinload
from app.models.student_lifecycle import (
    GuardianProfile,
    GuardianRelationship,
    StudentEnrollment,
    StudentProfile,
)
from app.models.user import User
from app.services.school_branding import get_school_profile

router = APIRouter(tags=["Student Scope & Context"])


@router.get("/context")
async def get_student_context(
    caller: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
):
    user_id = caller["user_id"]
    user = await session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Student user not found.")

    stmt_sp = select(StudentProfile).where(StudentProfile.user_id == user_id).limit(1)
    sp = (await session.execute(stmt_sp)).scalar_one_or_none()
    if not sp:
        raise HTTPException(status_code=404, detail="Student profile not found.")

    # 1. Resolve Active Academic Session
    active_session_obj = None
    if sp.current_academic_year_id:
        active_session_obj = await session.get(AcademicYear, sp.current_academic_year_id)
    if not active_session_obj:
        stmt_ay = (
            select(AcademicYear)
            .where(
                AcademicYear.school_id == user.school_id,
                AcademicYear.status == "ACTIVE",
            )
            .limit(1)
        )
        active_session_obj = (await session.execute(stmt_ay)).scalar_one_or_none()

    if not active_session_obj:
        # Fallback to latest academic year
        stmt_latest_ay = (
            select(AcademicYear)
            .where(AcademicYear.school_id == user.school_id)
            .order_by(AcademicYear.start_date.desc())
            .limit(1)
        )
        active_session_obj = (await session.execute(stmt_latest_ay)).scalar_one_or_none()

    active_session_id = active_session_obj.id if active_session_obj else ""
    active_session_name = active_session_obj.name if active_session_obj else "Active Session"
    is_current = active_session_obj.is_current if active_session_obj else True

    # 2. Fetch all enrollments for student
    stmt_enr = (
        select(StudentEnrollment, AcademicYear, Class, Section)
        .join(AcademicYear, StudentEnrollment.academic_year_id == AcademicYear.id)
        .join(Class, StudentEnrollment.class_id == Class.id)
        .outerjoin(Section, StudentEnrollment.section_id == Section.id)
        .where(StudentEnrollment.student_id == sp.id)
        .order_by(AcademicYear.start_date.desc())
    )
    enr_results = (await session.execute(stmt_enr)).all()

    active_enr = None
    historical_enrollments: List[Dict[str, Any]] = []

    for enr, ay, cls, sec in enr_results:
        if enr.academic_year_id == active_session_id and enr.status == "ACTIVE":
            active_enr = (enr, ay, cls, sec)
        else:
            historical_enrollments.append({
                "session_id": ay.id,
                "session_name": ay.name,
                "class_id": cls.id,
                "class_name": cls.name,
                "section_id": sec.id if sec else "",
                "section_name": sec.name if sec else "",
                "enrollment_status": enr.status,
            })

    # If active_enr not matched by active_session_id, pick the first ACTIVE enrollment
    if not active_enr and enr_results:
        for item in enr_results:
            if item[0].status == "ACTIVE":
                active_enr = item
                active_session_id = item[1].id
                active_session_name = item[1].name
                is_current = item[1].is_current
                # Remove it from historical if it was added
                historical_enrollments = [
                    h for h in historical_enrollments if h["session_id"] != active_session_id
                ]
                break

    # 3. Placement & Class Teacher resolution
    class_id = ""
    class_name = ""
    section_id = ""
    section_name = ""
    roll_number_int: Optional[int] = None
    inherited_subjects_count = 0
    class_teacher_info: Dict[str, Optional[str]] = {
        "teacher_id": None,
        "full_name": None,
        "email": None,
    }

    if active_enr:
        enr, ay, cls, sec = active_enr
        class_id = cls.id
        class_name = cls.name
        section_id = sec.id if sec else ""
        section_name = sec.name if sec else ""

        if enr.roll_number:
            try:
                roll_number_int = int(str(enr.roll_number).strip())
            except ValueError:
                roll_number_int = None

        # Inherited subjects count via class_subjects
        stmt_sub_cnt = select(func.count(ClassSubject.id)).where(ClassSubject.class_id == class_id)
        inherited_subjects_count = (await session.scalar(stmt_sub_cnt)) or 0

        # Section Class Teacher via class_teacher_assignments
        if section_id:
            stmt_cta = (
                select(ClassTeacherAssignment, User)
                .join(User, ClassTeacherAssignment.teacher_id == User.id)
                .where(
                    ClassTeacherAssignment.session_id == active_session_id,
                    ClassTeacherAssignment.section_id == section_id,
                )
                .limit(1)
            )
            cta_res = (await session.execute(stmt_cta)).first()
            if cta_res:
                cta, teacher_user = cta_res
                class_teacher_info = {
                    "teacher_id": teacher_user.id,
                    "full_name": teacher_user.name,
                    "email": teacher_user.email,
                }

    school_profile = await get_school_profile(session, user.school_id or "sch-main")

    return {
        "user_id": user.id,
        "school_profile": school_profile,
        "student_id": sp.id,
        "admission_number": sp.admission_number,
        "full_name": sp.full_name or user.name or "",
        "email": user.email,
        "must_change_password": bool(user.must_change_password),
        "roll_number": roll_number_int,
        "account_status": user.account_status or "ACTIVE",
        "active_session": {
            "session_id": active_session_id,
            "session_name": active_session_name,
            "is_current": bool(is_current),
        },
        "historical_enrollments": historical_enrollments,
        "placement": {
            "class_id": class_id,
            "class_name": class_name,
            "section_id": section_id,
            "section_name": section_name,
            "inherited_subjects_count": inherited_subjects_count,
            "class_teacher": class_teacher_info,
        },
    }


@router.get("/profile/digital-id")
async def get_student_digital_id(
    caller: Dict[str, Any] = Depends(require_student),
    session: AsyncSession = Depends(get_db_session),
):
    user_id = caller["user_id"]
    user = await session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Student user not found.")

    stmt_sp = select(StudentProfile).where(StudentProfile.user_id == user_id).limit(1)
    sp = (await session.execute(stmt_sp)).scalar_one_or_none()
    if not sp:
        raise HTTPException(status_code=404, detail="Student profile not found.")

    # Active session and enrollment
    stmt_enr = (
        select(StudentEnrollment, AcademicYear, Class, Section)
        .join(AcademicYear, StudentEnrollment.academic_year_id == AcademicYear.id)
        .join(Class, StudentEnrollment.class_id == Class.id)
        .outerjoin(Section, StudentEnrollment.section_id == Section.id)
        .where(
            StudentEnrollment.student_id == sp.id,
            StudentEnrollment.status == "ACTIVE",
        )
        .order_by(AcademicYear.start_date.desc())
        .limit(1)
    )
    enr_row = (await session.execute(stmt_enr)).first()

    class_name = "Unassigned"
    section_name = "Unassigned"
    session_name = "2026-2027"
    roll_number: Optional[int] = None

    if enr_row:
        enr, ay, cls, sec = enr_row
        class_name = cls.name
        section_name = sec.name if sec else "Unassigned"
        session_name = ay.name
        if enr.roll_number:
            try:
                roll_number = int(str(enr.roll_number).strip())
            except ValueError:
                roll_number = None

    # Primary Guardian Resolution
    primary_guardian_data = {
        "full_name": None,
        "phone": None,
        "pickup_authorized": False,
    }

    stmt_gr = (
        select(GuardianRelationship, GuardianProfile)
        .join(GuardianProfile, GuardianRelationship.guardian_profile_id == GuardianProfile.id)
        .options(selectinload(GuardianRelationship.permissions))
        .where(GuardianRelationship.student_id == sp.id)
        .order_by(GuardianRelationship.is_primary_contact.desc())
    )
    gr_res = (await session.execute(stmt_gr)).first()

    if gr_res:
        rel, gp = gr_res
        perm_codes = {p.permission_code for p in (rel.permissions or []) if p.revoked_at is None}
        pickup_auth = (
            "PICKUP" in perm_codes
            or "PICKUP_AUTHORIZATION" in perm_codes
            or rel.is_primary_contact
        ) and (rel.verification_status != "REJECTED")

        primary_guardian_data = {
            "full_name": gp.display_name if gp else None,
            "phone": gp.relationship_contact_phone if gp else None,
            "pickup_authorized": bool(pickup_auth),
        }

    school_profile = await get_school_profile(session, sp.school_id)

    # Short-lived signed verification token (1 hour)
    now = datetime.now(timezone.utc)
    token_claims = {
        "sub": sp.id,
        "user_id": user.id,
        "admission_number": sp.admission_number,
        "school_id": sp.school_id,
        "tenant_id": school_profile["tenant_id"] or sp.school_id,
        "purpose": "digital_id_verification",
        "exp": now + timedelta(hours=1),
        "iat": now,
    }
    verification_token = jwt.encode(token_claims, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)

    return {
        "admission_number": sp.admission_number,
        "full_name": sp.full_name or user.name or "",
        "date_of_birth": sp.date_of_birth.isoformat() if sp.date_of_birth else None,
        "class_name": class_name,
        "section_name": section_name,
        "roll_number": roll_number,
        "session_name": session_name,
        "school_profile": school_profile,
        "primary_guardian": primary_guardian_data,
        "verification_token": verification_token,
    }
