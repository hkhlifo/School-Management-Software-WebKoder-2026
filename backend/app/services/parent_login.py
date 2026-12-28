"""Parent portal logins: a school creates one for a student's guardian, resets its password or removes it.

One account can serve several guardians of the same school, so a parent with two children signs in once.
"""

import re
from typing import Optional, Set, Tuple
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select, union_all, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.student_lifecycle import (
    GuardianPermission,
    GuardianProfile,
    GuardianRelationship,
    GuardianVerificationStatus,
    StudentGuardian,
    StudentProfile,
)
from app.models.user import User, UserType
from app.schemas.student_enrollment import GuardianInput, ParentLoginCreateRequest, ParentLoginResponse
from app.services.audit import record_audit_log
from app.services.credential import CredentialService
from app.services.guardian_service import GuardianService
from app.services.notification_recipient_resolver import SYNTHETIC_EMAIL_SUFFIX, validate_email_address
from app.services.school_branding import get_school_profile

PARENT = UserType.PARENT.value


def login_id_of(user: User) -> str:
    """What the parent types to sign in: the phone number when the account has no real email."""
    return user.username if user.username and user.email.endswith(SYNTHETIC_EMAIL_SUFFIX) else user.email


def _parse_login_id(raw: str) -> Tuple[Optional[str], Optional[str]]:
    """Return (email, phone); exactly one of them is set."""
    if "@" in raw:
        email, _ = validate_email_address(raw)
        if email:
            return email, None
    elif re.fullmatch(r"[0-9\s+().-]+", raw):
        phone = re.sub(r"[^0-9]", "", raw)
        # Indian numbers are often written with +91 or a leading 0.
        if len(phone) == 12 and phone.startswith("91"):
            phone = phone[2:]
        elif len(phone) == 11 and phone.startswith("0"):
            phone = phone[1:]
        if 10 <= len(phone) <= 15:
            return None, phone
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail="Enter a valid email address or phone number as the login ID.",
    )


def _conflict(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


async def _get_guardian(
    session: AsyncSession, school_id: str, student_id: str, relationship_id: str
) -> Tuple[GuardianRelationship, GuardianProfile]:
    row = (
        await session.execute(
            select(GuardianRelationship, GuardianProfile)
            .join(GuardianProfile, GuardianRelationship.guardian_profile_id == GuardianProfile.id)
            .where(
                GuardianRelationship.id == relationship_id,
                GuardianRelationship.student_id == student_id,
                GuardianRelationship.school_id == school_id,
            )
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parent not found for this student.")
    return row[0], row[1]


async def _add_guardian(
    session: AsyncSession,
    school_id: str,
    student_id: str,
    payload: ParentLoginCreateRequest,
    actor_user_id: Optional[str],
) -> Tuple[GuardianRelationship, GuardianProfile]:
    name = (payload.full_name or "").strip()
    if len(name) < 2:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Enter the parent's name.")
    student = await session.scalar(
        select(StudentProfile.id).where(StudentProfile.id == student_id, StudentProfile.school_id == school_id)
    )
    if student is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student profile not found.")

    details = GuardianInput(full_name=name, relationship_type=payload.relationship_type)
    has_guardian = await session.scalar(
        select(GuardianRelationship.id)
        .where(GuardianRelationship.student_id == student_id, GuardianRelationship.school_id == school_id)
        .limit(1)
    )
    guardian = GuardianProfile(id=f"gp-{uuid.uuid4().hex[:12]}", school_id=school_id, display_name=name)
    session.add(guardian)
    await session.flush()
    relationship = GuardianRelationship(
        id=f"gr-{uuid.uuid4().hex[:12]}",
        school_id=school_id,
        guardian_profile_id=guardian.id,
        student_id=student_id,
        relationship_type=details.relationship_type,
        is_primary_contact=has_guardian is None,
        verification_status=GuardianVerificationStatus.PENDING,
        status="ACTIVE",
        access_status="ACTIVE",
    )
    session.add(relationship)
    await session.flush()
    session.add_all(
        GuardianPermission(
            school_id=school_id,
            guardian_relationship_id=relationship.id,
            permission_code=code,
            granted_by=actor_user_id,
        )
        for code in details.requested_permissions
    )
    return relationship, guardian


async def _find_account(session: AsyncSession, school_id: str, login_id: str) -> Optional[User]:
    """The parent account that signs in with this ID, matched the same way as the login routes."""
    users = (
        await session.scalars(
            select(User).where(
                User.school_id == school_id,
                or_(
                    func.lower(User.email) == login_id,
                    func.lower(User.username) == login_id,
                    func.lower(User.normalized_email) == login_id,
                ),
            )
        )
    ).all()
    for user in users:
        if (user.user_type or "").lower() != PARENT:
            raise _conflict(
                f"This login ID already belongs to a {user.user_type} account. Use a different email or phone number."
            )
    return users[0] if users else None


async def _get_account(session: AsyncSession, school_id: str, guardian: GuardianProfile) -> User:
    user = None
    if guardian.user_id:
        user = await session.scalar(select(User).where(User.id == guardian.user_id, User.school_id == school_id))
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This parent has no login yet.")
    if (user.user_type or "").lower() != PARENT:
        raise _conflict(f"This parent signs in with a {user.user_type} account, which cannot be changed here.")
    return user


async def _linked_student_ids(session: AsyncSession, school_id: str, user_id: str) -> Set[str]:
    """Students this account can open, from the three places the parent portal looks (parent/deps.py)."""
    return set(
        await session.scalars(
            union_all(
                select(GuardianRelationship.student_id)
                .join(GuardianProfile, GuardianRelationship.guardian_profile_id == GuardianProfile.id)
                .where(GuardianProfile.school_id == school_id, GuardianProfile.user_id == user_id),
                select(StudentGuardian.student_id).where(
                    StudentGuardian.school_id == school_id,
                    StudentGuardian.guardian_user_id == user_id,
                    StudentGuardian.access_status == "ACTIVE",
                ),
                select(StudentProfile.id).where(
                    StudentProfile.school_id == school_id, StudentProfile.parent_id == user_id
                ),
            )
        )
    )


async def _set_direct_link_status(
    session: AsyncSession, school_id: str, student_id: str, user_id: str, access_status: str
) -> None:
    """Keep an older student_guardians row in step; the portal reads it before the guardian record."""
    await session.execute(
        update(StudentGuardian)
        .where(
            StudentGuardian.school_id == school_id,
            StudentGuardian.student_id == student_id,
            StudentGuardian.guardian_user_id == user_id,
        )
        .values(access_status=access_status)
    )


async def _set_temporary_password(user: User) -> str:
    password = CredentialService.generate_temporary_password()
    user.password_hash = await CredentialService.hash_password_async(password)
    user.must_change_password = True
    user.credential_version = (user.credential_version or 0) + 1  # signs out existing sessions
    return password


async def _response(
    session: AsyncSession,
    school_id: str,
    relationship: GuardianRelationship,
    guardian: GuardianProfile,
    user: User,
    temporary_password: Optional[str],
) -> ParentLoginResponse:
    school = await get_school_profile(session, school_id)
    return ParentLoginResponse(
        guardian_relationship_id=relationship.id,
        name=guardian.display_name,
        login_id=login_id_of(user),
        temporary_password=temporary_password,
        school_code=school.get("school_code"),
    )


class ParentLoginService:
    @staticmethod
    async def create(
        session: AsyncSession,
        school_id: str,
        student_id: str,
        payload: ParentLoginCreateRequest,
        actor_user_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> ParentLoginResponse:
        email, phone = _parse_login_id(payload.login_id)
        if payload.guardian_relationship_id:
            relationship, guardian = await _get_guardian(
                session, school_id, student_id, payload.guardian_relationship_id
            )
        else:
            relationship, guardian = await _add_guardian(session, school_id, student_id, payload, actor_user_id)

        if guardian.user_id:
            raise _conflict("This parent already has a login. Reset its password instead.")
        if (
            relationship.status != "ACTIVE"
            or relationship.access_status != "ACTIVE"
            or relationship.verification_status
            in (GuardianVerificationStatus.REJECTED, GuardianVerificationStatus.REVOKED)
        ):
            raise _conflict("This parent's access to the student was withdrawn, so a login cannot be created.")

        user = await _find_account(session, school_id, email or phone)
        if user and student_id in await _linked_student_ids(session, school_id, user.id):
            raise _conflict("This login ID is already used by another parent of this student.")

        temporary_password = None
        if user is None or not user.is_active or (user.account_status or "ACTIVE").upper() != "ACTIVE":
            if user is None:
                account_email = email or f"parent-{phone}{SYNTHETIC_EMAIL_SUFFIX}"
                user = User(
                    id=f"usr-{uuid.uuid4().hex[:12]}",
                    school_id=school_id,
                    user_type=PARENT,
                    name=guardian.display_name,
                    email=account_email,
                    normalized_email=account_email,
                    username=phone,
                    phone=phone or guardian.relationship_contact_phone,
                )
                session.add(user)
            user.is_active = True
            user.account_status = "ACTIVE"
            temporary_password = await _set_temporary_password(user)

        try:
            await session.flush()
        except IntegrityError:
            raise _conflict("This login ID was just taken. Refresh the page and try again.") from None

        guardian.user_id = user.id
        guardian.relationship_contact_email = guardian.relationship_contact_email or email
        guardian.relationship_contact_phone = guardian.relationship_contact_phone or phone
        await GuardianService.approve_guardian_relationship(session, school_id, relationship.id, actor_user_id)
        await _set_direct_link_status(session, school_id, student_id, user.id, "ACTIVE")

        await record_audit_log(
            session,
            actor_user_id,
            action="parent_login.created" if temporary_password else "parent_login.linked",
            target_type="user",
            target_id=user.id,
            details={"student_id": student_id, "guardian_relationship_id": relationship.id},
            request_id=request_id,
            school_id=school_id,
        )
        return await _response(session, school_id, relationship, guardian, user, temporary_password)

    @staticmethod
    async def reset_password(
        session: AsyncSession,
        school_id: str,
        student_id: str,
        relationship_id: str,
        actor_user_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> ParentLoginResponse:
        relationship, guardian = await _get_guardian(session, school_id, student_id, relationship_id)
        user = await _get_account(session, school_id, guardian)
        temporary_password = await _set_temporary_password(user)
        await record_audit_log(
            session,
            actor_user_id,
            action="parent_login.password_reset",
            target_type="user",
            target_id=user.id,
            details={"student_id": student_id, "guardian_relationship_id": relationship.id},
            request_id=request_id,
            school_id=school_id,
        )
        return await _response(session, school_id, relationship, guardian, user, temporary_password)

    @staticmethod
    async def remove(
        session: AsyncSession,
        school_id: str,
        student_id: str,
        relationship_id: str,
        actor_user_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> bool:
        """Stop this parent opening this student. Returns True if that also closed the account."""
        relationship, guardian = await _get_guardian(session, school_id, student_id, relationship_id)
        user = await _get_account(session, school_id, guardian)

        guardian.user_id = None
        await _set_direct_link_status(session, school_id, student_id, user.id, "REVOKED")
        await session.execute(
            update(StudentProfile)
            .where(
                StudentProfile.id == student_id,
                StudentProfile.school_id == school_id,
                StudentProfile.parent_id == user.id,
            )
            .values(parent_id=None)
        )
        await session.flush()

        # The account stays open while it still serves another child of this parent.
        account_closed = not await _linked_student_ids(session, school_id, user.id)
        if account_closed:
            user.is_active = False
            user.account_status = "SUSPENDED"
            user.credential_version = (user.credential_version or 0) + 1

        await record_audit_log(
            session,
            actor_user_id,
            action="parent_login.removed",
            target_type="user",
            target_id=user.id,
            details={
                "student_id": student_id,
                "guardian_relationship_id": relationship.id,
                "account_closed": account_closed,
            },
            request_id=request_id,
            school_id=school_id,
        )
        return account_closed
