from datetime import datetime, timedelta, timezone
import hashlib
from typing import Any, Dict, List, Optional
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, status
import jwt
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.parent.deps import require_parent, validate_parent_of_student
from app.db.session import get_db_session
from app.middleware.tenant import JWT_ALGORITHM, JWT_SECRET_KEY
from app.models.academic import AcademicYear, Class, Section
from app.models.principal import ClassTeacherAssignment
from app.models.student_lifecycle import (
    GuardianPermission,
    GuardianProfile,
    GuardianRelationship,
    GuardianVerificationStatus,
    StudentEnrollment,
    StudentGuardian,
    StudentProfile,
)
from app.models.user import User
from app.services.school_branding import get_school_profile

router = APIRouter(tags=["Parent Portal Context"])


@router.get("/context")
async def get_parent_context(
    student_id: Optional[str] = Query(None, description="Optional active ward student_id to switch context"),
    current_user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
):
    guardian_user_id = str(current_user["user_id"])
    school_id = str(current_user["school_id"] or "")

    # 1. Resolve all guardian-student relationships across tables
    # Map student_id -> dict of {sp, permissions}
    candidates: Dict[str, Dict[str, Any]] = {}

    # 1a. StudentGuardian
    stmt_sg = (
        select(StudentGuardian, StudentProfile)
        .join(StudentProfile, StudentGuardian.student_id == StudentProfile.id)
        .where(StudentGuardian.guardian_user_id == guardian_user_id)
    )
    if school_id:
        stmt_sg = stmt_sg.where(StudentGuardian.school_id == school_id)
    sg_rows = (await session.execute(stmt_sg)).all()
    for sg, sp in sg_rows:
        acc_status = (sg.access_status or "ACTIVE").upper()
        if acc_status == "ACTIVE":
            candidates[sp.id] = {
                "sp": sp,
                "relationship_type": sg.relationship_type or "GUARDIAN",
                "is_primary_guardian": sg.is_primary_guardian,
                "has_pickup_permission": sg.has_pickup_permission,
                "is_financial_payer": sg.is_financial_payer,
                "access_status": acc_status,
            }

    # 1b. GuardianRelationship via GuardianProfile
    stmt_gr = (
        select(GuardianRelationship, StudentProfile)
        .join(GuardianProfile, GuardianRelationship.guardian_profile_id == GuardianProfile.id)
        .join(StudentProfile, GuardianRelationship.student_id == StudentProfile.id)
        .where(GuardianProfile.user_id == guardian_user_id)
    )
    if school_id:
        stmt_gr = stmt_gr.where(GuardianRelationship.school_id == school_id)
    gr_rows = (await session.execute(stmt_gr)).all()
    for gr, sp in gr_rows:
        if sp.id not in candidates:
            ver_status = str(getattr(gr, "verification_status", "") or "").upper()
            if "VERIFIED" in ver_status:
                ver_status = GuardianVerificationStatus.OTP_VERIFIED.value
            elif "APPROVED" in ver_status:
                ver_status = GuardianVerificationStatus.ADMIN_APPROVED.value
            acc_status = (getattr(gr, "access_status", gr.status) or "ACTIVE").upper()
            status_field = (getattr(gr, "status", "ACTIVE") or "ACTIVE").upper()

            if (
                ver_status in (GuardianVerificationStatus.OTP_VERIFIED.value, GuardianVerificationStatus.ADMIN_APPROVED.value)
                and acc_status == "ACTIVE"
                and status_field == "ACTIVE"
            ):
                has_pickup = getattr(gr, "has_pickup_permission", True)
                is_payer = getattr(gr, "is_financial_payer", True)
                is_primary = getattr(gr, "is_primary_guardian", gr.is_primary_contact)

                stmt_perms = select(GuardianPermission).where(
                    GuardianPermission.guardian_relationship_id == gr.id,
                    GuardianPermission.revoked_at.is_(None),
                )
                perms = (await session.execute(stmt_perms)).scalars().all()
                perm_codes = {p.permission_code.upper() for p in perms}
                if "NO_PICKUP" in perm_codes:
                    has_pickup = False
                elif "PICKUP" in perm_codes:
                    has_pickup = True

                candidates[sp.id] = {
                    "sp": sp,
                    "relationship_type": gr.relationship_type or "GUARDIAN",
                    "is_primary_guardian": is_primary,
                    "has_pickup_permission": has_pickup,
                    "is_financial_payer": is_payer,
                    "access_status": acc_status,
                }

    # 1c. StudentProfile.parent_id fallback
    stmt_sp = select(StudentProfile).where(StudentProfile.parent_id == guardian_user_id)
    if school_id:
        stmt_sp = stmt_sp.where(StudentProfile.school_id == school_id)
    sp_rows = (await session.execute(stmt_sp)).scalars().all()
    for sp in sp_rows:
        if sp.id not in candidates:
            candidates[sp.id] = {
                "sp": sp,
                "relationship_type": "GUARDIAN",
                "is_primary_guardian": True,
                "has_pickup_permission": True,
                "is_financial_payer": True,
                "access_status": "ACTIVE",
            }

    # 2. Check if student_id is requested and validate custody/status
    if student_id:
        requested_sid = str(student_id)
        # Validate custody & access_status != REVOKED
        await validate_parent_of_student(requested_sid, current_user, session)
        active_ward_id = requested_sid
    else:
        active_ward_id = None

    # 3. Filter to ACTIVE wards for context presentation
    active_wards_list: List[Dict[str, Any]] = []

    for sid, meta in candidates.items():
        if meta["access_status"] != "ACTIVE":
            continue

        sp: StudentProfile = meta["sp"]

        # Fetch active 2026-2027 enrollment
        stmt_enr = (
            select(StudentEnrollment, Class, Section, AcademicYear)
            .join(AcademicYear, StudentEnrollment.academic_year_id == AcademicYear.id)
            .outerjoin(Class, StudentEnrollment.class_id == Class.id)
            .outerjoin(Section, StudentEnrollment.section_id == Section.id)
            .where(
                StudentEnrollment.student_id == sp.id,
                or_(
                    AcademicYear.status == "ACTIVE",
                    AcademicYear.name == "2026-2027",
                    AcademicYear.code.ilike("%26-27%"),
                ),
            )
            .order_by(StudentEnrollment.created_at.desc())
            .limit(1)
        )
        enr_row = (await session.execute(stmt_enr)).first()

        if not enr_row:
            stmt_fallback_enr = (
                select(StudentEnrollment, Class, Section, AcademicYear)
                .join(AcademicYear, StudentEnrollment.academic_year_id == AcademicYear.id)
                .outerjoin(Class, StudentEnrollment.class_id == Class.id)
                .outerjoin(Section, StudentEnrollment.section_id == Section.id)
                .where(StudentEnrollment.student_id == sp.id)
                .order_by(StudentEnrollment.created_at.desc())
                .limit(1)
            )
            enr_row = (await session.execute(stmt_fallback_enr)).first()

        enr_obj: Optional[StudentEnrollment] = enr_row[0] if enr_row else None
        cls_obj: Optional[Class] = enr_row[1] if enr_row else None
        sec_obj: Optional[Section] = enr_row[2] if enr_row else None
        ay_obj: Optional[AcademicYear] = enr_row[3] if enr_row else None

        # Resolve Class Teacher
        teacher_id = None
        teacher_name = None
        teacher_email = None

        if enr_obj and enr_obj.section_id and ay_obj:
            stmt_cta = (
                select(ClassTeacherAssignment, User)
                .join(User, ClassTeacherAssignment.teacher_id == User.id)
                .where(
                    ClassTeacherAssignment.session_id == ay_obj.id,
                    ClassTeacherAssignment.section_id == enr_obj.section_id,
                )
                .limit(1)
            )
            cta_row = (await session.execute(stmt_cta)).first()
            if cta_row:
                teacher_id = str(cta_row[1].id)
                teacher_name = cta_row[1].name
                teacher_email = cta_row[1].email

        enrollment_status = None
        if enr_obj:
            enrollment_status = (
                enr_obj.enrollment_status.value
                if hasattr(enr_obj.enrollment_status, "value")
                else str(enr_obj.enrollment_status or enr_obj.status or "ACTIVE")
            )

        active_wards_list.append({
            "student_id": str(sp.id),
            "admission_number": sp.admission_number,
            "full_name": sp.full_name,
            "gender": sp.gender,
            "date_of_birth": sp.date_of_birth.isoformat() if sp.date_of_birth else None,
            "relationship_type": meta["relationship_type"],
            "is_primary_guardian": meta["is_primary_guardian"],
            "has_pickup_permission": meta["has_pickup_permission"],
            "is_financial_payer": meta["is_financial_payer"],
            "access_status": meta["access_status"],
            "enrollment": {
                "enrollment_id": str(enr_obj.id) if enr_obj else None,
                "academic_year_id": str(ay_obj.id) if ay_obj else None,
                "academic_year_name": ay_obj.name if ay_obj else "2026-2027",
                "class_id": str(cls_obj.id) if cls_obj else None,
                "class_name": cls_obj.name if cls_obj else None,
                "section_id": str(sec_obj.id) if sec_obj else None,
                "section_name": sec_obj.name if sec_obj else None,
                "roll_number": enr_obj.roll_number if enr_obj else None,
                "enrollment_status": enrollment_status,
            } if enr_obj else None,
            "class_id": str(cls_obj.id) if cls_obj else None,
            "class_name": cls_obj.name if cls_obj else None,
            "section_id": str(sec_obj.id) if sec_obj else None,
            "section_name": sec_obj.name if sec_obj else None,
            "roll_number": enr_obj.roll_number if enr_obj else None,
            "enrollment_status": enrollment_status,
            "class_teacher": {
                "id": teacher_id,
                "name": teacher_name,
                "email": teacher_email,
            } if teacher_name else None,
        })

    # 4. If no active_ward_id specified, pick the first active ward
    if not active_ward_id and active_wards_list:
        active_ward_id = active_wards_list[0]["student_id"]

    # 5. Locate active ward details & generate pickup QR payload
    school_profile = await get_school_profile(session, school_id or "sch-main")
    active_ward_data = next((w for w in active_wards_list if w["student_id"] == active_ward_id), None)
    pickup_qr_payload = None
    pickup_qr_token = None

    if active_ward_data and active_ward_data.get("has_pickup_permission") is True:
        tenant_scope_id = school_id or "sch-main"
        token_source = f"{tenant_scope_id}:{active_ward_id}:{guardian_user_id}:{JWT_SECRET_KEY}"
        sha256_hash = hashlib.sha256(token_source.encode("utf-8")).hexdigest()
        pickup_qr_payload = f"WEBKODER-PICKUP|{tenant_scope_id}|{active_ward_id}|{guardian_user_id}|{sha256_hash}"
        now_utc = datetime.now(timezone.utc)
        pickup_qr_token = jwt.encode(
            {
                "sub": active_ward_id,
                "guardian_user_id": guardian_user_id,
                "tenant_id": school_profile["tenant_id"] or tenant_scope_id,
                "school_id": tenant_scope_id,
                "purpose": "parent_pickup_gate_pass",
                "sig": sha256_hash,
                "iat": now_utc,
                "exp": now_utc + timedelta(hours=1),
            },
            JWT_SECRET_KEY,
            algorithm=JWT_ALGORITHM,
        )

    guardian_payload = {
        "id": current_user["user_id"],
        "name": current_user["name"],
        "email": current_user["email"],
        "role": current_user["role"],
        "must_change_password": current_user["must_change_password"],
    }

    result = {
        "status": "success",
        "school_profile": school_profile,
        "guardian": guardian_payload,
        "active_ward_id": active_ward_id,
        "active_ward": active_ward_data,
        "wards": active_wards_list,
        "pickup_qr_payload": pickup_qr_payload,
        "pickup_qr_token": pickup_qr_token,
        "data": {
            "school_profile": school_profile,
            "guardian": guardian_payload,
            "active_ward_id": active_ward_id,
            "active_ward": active_ward_data,
            "wards": active_wards_list,
            "pickup_qr_payload": pickup_qr_payload,
            "pickup_qr_token": pickup_qr_token,
        },
    }
    return result
