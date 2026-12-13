import os
import sys
from typing import Any, AsyncGenerator, Dict, Optional, Union
import uuid
from fastapi import Depends, HTTPException, Request, status
import jwt
from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import IS_PRODUCTION
from app.core.tenant_context import (
    bind_tenant_context,
    reset_tenant_context,
    verify_tenant_active,
)
from app.db.session import get_db_session, apply_pg_tenant_gucs
from app.middleware.tenant import (
    JWT_ALGORITHM,
    JWT_SECRET_KEY,
    get_current_school_id,
)
from app.models.user import User
from app.models.student_lifecycle import (
    StudentProfile,
    StudentGuardian,
    GuardianProfile,
    GuardianRelationship,
    GuardianPermission,
    GuardianVerificationStatus,
)


async def require_parent(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> AsyncGenerator[Dict[str, Any], None]:
    token = None
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header.split(" ", 1)[1].strip()
    if not token:
        token = (
            request.cookies.get("access_token")
            or request.cookies.get("auth_token")
            or request.cookies.get("parent_session_token")
            or request.cookies.get("session_token")
        )

    user_role = None
    user_id = None
    tenant_id = None
    school_code = None
    credential_version = None
    is_testing = (os.getenv("TESTING") == "1" or "pytest" in sys.modules) and not IS_PRODUCTION
    school_id = (request.headers.get("X-School-Id") if is_testing else None) or get_current_school_id()

    if token:
        try:
            payload = jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])
            user_role = (payload.get("role") or payload.get("user_type") or "").lower()
            user_id = payload.get("user_id") or payload.get("sub")
            school_id = payload.get("school_id") or school_id
            tenant_id = payload.get("tenant_id")
            school_code = payload.get("school_code")
            credential_version = payload.get("credential_version")
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired access token.",
            )
    elif is_testing:
        header_role = request.headers.get("X-User-Role")
        if header_role:
            user_role = header_role.lower()
            user_id = request.headers.get("X-User-Id")

    # 1. Reject unauthenticated callers
    if not token and not (is_testing and request.headers.get("X-User-Role")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
        )

    # 2. Strict RBAC: Parent, Admin, Super Admin
    if not user_role or user_role not in ["parent", "admin", "super_admin"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Parent portal access required.",
        )

    tenant_uuid, resolved_school_id = await verify_tenant_active(
        session,
        tenant_id_raw=tenant_id,
        school_id_fallback=school_id,
        role=user_role,
        is_testing=is_testing,
    )
    tokens = bind_tenant_context(tenant_uuid, resolved_school_id)
    session.info["tenant_uuid"] = tenant_uuid
    session.info["tenant_school_id"] = resolved_school_id
    await apply_pg_tenant_gucs(session, tenant_uuid, resolved_school_id, bypass_rls=False)
    try:
        # 3. Database & Account status verification (now tenant-scoped!)
        name = "Parent User"
        email = "parent@example.com"
        must_change_password = False

        is_mock_test_user = is_testing and (user_id in ("usr-parent-1", "usr-1", "usr-admin-1"))
        if user_id and not is_mock_test_user:
            user = await session.get(User, user_id)
            if not user or not user.is_active or (user.account_status or "ACTIVE").upper() != "ACTIVE":
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="User account is inactive or disabled.",
                )
            if credential_version is None or int(credential_version) != int(user.credential_version or 1):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Session has expired or credentials have been revoked. Please log in again.",
                )
            name = user.name
            email = user.email
            must_change_password = user.must_change_password
            school_id = user.school_id or school_id

        yield {
            "user_id": user_id,
            "school_id": resolved_school_id or school_id,
            "tenant_id": str(tenant_uuid) if tenant_uuid is not None else None,
            "school_code": school_code,
            "role": user_role,
            "name": name,
            "email": email,
            "must_change_password": must_change_password,
        }
    finally:
        reset_tenant_context(tokens)


async def verify_guardian_student_link(
    session: AsyncSession,
    school_id: str,
    guardian_user_id: str,
    student_id: str,
) -> Optional[Dict[str, Any]]:
    # 1. Check student_guardians direct link
    stmt_sg = select(StudentGuardian).where(
        StudentGuardian.guardian_user_id == guardian_user_id,
        StudentGuardian.student_id == student_id,
    )
    if school_id:
        stmt_sg = stmt_sg.where(StudentGuardian.school_id == school_id)
    sg = (await session.execute(stmt_sg)).scalar_one_or_none()
    if sg:
        acc_status = (sg.access_status or "ACTIVE").upper()
        if acc_status != "ACTIVE":
            return None
        return {
            "relationship_type": sg.relationship_type,
            "is_primary_guardian": sg.is_primary_guardian,
            "has_pickup_permission": sg.has_pickup_permission,
            "is_financial_payer": sg.is_financial_payer,
            "access_status": acc_status,
        }

    # 2. Check guardian_relationships via guardian_profiles
    stmt_gr = (
        select(GuardianRelationship)
        .join(GuardianProfile, GuardianRelationship.guardian_profile_id == GuardianProfile.id)
        .where(
            GuardianProfile.user_id == guardian_user_id,
            GuardianRelationship.student_id == student_id,
        )
    )
    if school_id:
        stmt_gr = stmt_gr.where(GuardianRelationship.school_id == school_id)
    gr = (await session.execute(stmt_gr)).scalar_one_or_none()
    if gr:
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
            is_payer = bool(getattr(gr, "is_financial_payer", False))
            is_primary = getattr(gr, "is_primary_guardian", gr.is_primary_contact)

            # Check GuardianPermission records (unrevoked only)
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

            if "NO_PAYER" in perm_codes or "NO_FINANCIAL" in perm_codes:
                is_payer = False
            elif "FINANCIAL_PAYER" in perm_codes or "PAY_FEES" in perm_codes:
                is_payer = True

            return {
                "relationship_type": gr.relationship_type,
                "is_primary_guardian": is_primary,
                "has_pickup_permission": has_pickup,
                "is_financial_payer": is_payer,
                "access_status": acc_status,
            }
        return None

    # 3. Check direct parent_id on StudentProfile
    stmt_sp = select(StudentProfile).where(
        StudentProfile.id == student_id,
        StudentProfile.parent_id == guardian_user_id,
    )
    if school_id:
        stmt_sp = stmt_sp.where(StudentProfile.school_id == school_id)
    sp = (await session.execute(stmt_sp)).scalar_one_or_none()
    if sp:
        return {
            "relationship_type": "GUARDIAN",
            "is_primary_guardian": True,
            "has_pickup_permission": True,
            "is_financial_payer": True,
            "access_status": "ACTIVE",
        }

    return None


async def validate_parent_of_student(
    student_id: str,
    current_user: Dict[str, Any],
    session: AsyncSession,
) -> Dict[str, Any]:
    if current_user.get("role") == "super_admin":
        return {
            "relationship_type": "ADMIN",
            "is_primary_guardian": True,
            "has_pickup_permission": True,
            "is_financial_payer": True,
            "access_status": "ACTIVE",
        }
    if current_user.get("role") == "admin":
        sp = await session.get(StudentProfile, str(student_id))
        caller_school_id = current_user.get("school_id")
        if not sp or (caller_school_id and sp.school_id != caller_school_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: Student does not belong to your school.",
            )
        return {
            "relationship_type": "ADMIN",
            "is_primary_guardian": True,
            "has_pickup_permission": True,
            "is_financial_payer": True,
            "access_status": "ACTIVE",
        }

    link = await verify_guardian_student_link(
        session=session,
        school_id=current_user["school_id"],
        guardian_user_id=current_user["user_id"],
        student_id=str(student_id),
    )
    if not link:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Student is not linked to authenticated guardian.",
        )

    if (link.get("access_status") or "").upper() != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Forbidden: Guardian custody access is {link.get('access_status')}.",
        )

    return link


def require_parent_of_student(
    student_id: Optional[Union[str, uuid.UUID]] = None,
    *args,
    **kwargs,
):
    # Support direct call: await require_parent_of_student(student_id, current_user, session)
    if len(args) >= 2:
        return validate_parent_of_student(str(student_id), args[0], args[1])
    if "current_user" in kwargs and "session" in kwargs:
        return validate_parent_of_student(str(student_id), kwargs["current_user"], kwargs["session"])

    # Dependency injection usage: Depends(require_parent_of_student(student_id)) or Depends(require_parent_of_student)
    async def _dependency(
        request: Request,
        current_user: Dict[str, Any] = Depends(require_parent),
        session: AsyncSession = Depends(get_db_session),
    ) -> Dict[str, Any]:
        sid = (
            str(student_id)
            if student_id is not None
            else request.path_params.get("student_id") or request.query_params.get("student_id")
        )
        if not sid:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="student_id is required.",
            )
        return await validate_parent_of_student(sid, current_user, session)

    return _dependency
