from datetime import datetime, timezone
import json
from typing import Any, Dict, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.parent.deps import require_parent, validate_parent_of_student
from app.db.base import generate_id
from app.db.session import get_db_session
from app.models.audit import AuditLog
from app.models.student_lifecycle import GuardianProfile, GuardianRelationship, StudentProfile
from app.services.email_verification_service import EmailVerificationService
from app.services.notification_recipient_resolver import validate_email_address

router = APIRouter(prefix="/profile", tags=["Parent Ward Profile & Corrections"])


@router.get("/email-verification")
async def parent_email_verification_status(
    current_user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, str]:
    school_id = current_user.get("school_id")
    user_id = current_user.get("user_id")
    if current_user.get("role") != "parent" or not school_id or not user_id:
        raise HTTPException(status_code=403, detail="Parent account required.")

    active_relationship = select(GuardianRelationship.id).where(
        GuardianRelationship.school_id == school_id,
        GuardianRelationship.guardian_profile_id == GuardianProfile.id,
        GuardianRelationship.status == "ACTIVE",
        GuardianRelationship.access_status == "ACTIVE",
        GuardianRelationship.verification_status.in_(("OTP_VERIFIED", "ADMIN_APPROVED")),
    ).exists()
    profiles = (await session.scalars(select(GuardianProfile).where(
        GuardianProfile.school_id == school_id,
        GuardianProfile.user_id == user_id,
        active_relationship,
    ))).all()
    account_email = current_user.get("email") or ""
    contacts = [
        (profile.id, profile.relationship_contact_email or account_email)
        for profile in profiles
    ] or [(None, account_email)]

    service = EmailVerificationService()
    statuses = []
    for profile_id, email in contacts:
        normalized_email, _ = validate_email_address(email)
        if not normalized_email:
            statuses.append("INVALID_OR_MISSING")
            continue
        result = await service.get_verification_status(
            session, school_id=school_id, guardian_profile_id=profile_id,
            user_id=user_id, email=normalized_email,
        )
        statuses.append(result.status)
    if all(value == "VERIFIED" for value in statuses):
        return {"status": "VERIFIED"}
    if "INVALID_OR_MISSING" in statuses:
        return {"status": "INVALID_OR_MISSING"}
    return {"status": "UNVERIFIED"}


class ProfileCorrectionRequestPayload(BaseModel):
    student_id: str
    field_name: str = Field(..., description="Field name e.g. date_of_birth, address, phone, blood_group")
    current_value: Optional[str] = None
    requested_value: str = Field(..., min_length=1, description="Requested corrected value")
    reason: str = Field(..., min_length=3, description="Justification and supporting documentation rationale")


@router.post("/correction-request", status_code=status.HTTP_201_CREATED)
async def submit_profile_correction_request(
    payload: ProfileCorrectionRequestPayload,
    current_user: Dict[str, Any] = Depends(require_parent),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    MC-P12: Submit a structured student demographic correction request.
    Parents cannot mutate student records directly; writes PARENT_REQUESTED_PROFILE_CORRECTION
    to the audit trail for registrar/administrator review.
    """
    sid = str(payload.student_id)
    await validate_parent_of_student(sid, current_user, session)

    sp = await session.get(StudentProfile, sid)
    if not sp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student profile not found.",
        )

    user_id = str(current_user.get("user_id") or current_user.get("id") or current_user.get("sub"))

    audit = AuditLog(
        id=generate_id("aud"),
        actor_user_id=user_id,
        action="PARENT_REQUESTED_PROFILE_CORRECTION",
        target_type="student_profile",
        target_id=str(sp.id),
        details=json.dumps(
            {
                "student_id": str(sp.id),
                "student_name": sp.full_name,
                "admission_number": sp.admission_number,
                "field_name": payload.field_name,
                "current_value": payload.current_value,
                "requested_value": payload.requested_value,
                "reason": payload.reason,
            }
        ),
        created_at=datetime.now(timezone.utc),
    )
    session.add(audit)
    await session.commit()

    return {
        "status": "success",
        "message": "Demographic correction request submitted successfully for administrative review.",
        "request_id": audit.id,
        "audit_id": audit.id,
        "student_id": str(sp.id),
        "field_name": payload.field_name,
    }
