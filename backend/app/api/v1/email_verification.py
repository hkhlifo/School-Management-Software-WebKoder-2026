"""
Email Ownership Verification API Endpoints (Component 02D.1).

Provides:
  - Authenticated challenge creation (`POST /api/v1/email-verification/challenges`)
  - Public read-only link preview (`GET /api/v1/email-verification/confirm`)
  - Public explicit single-use confirmation (`POST /api/v1/email-verification/confirm`)

Security invariants:
  - `GET /confirm` MUST NEVER mutate verification state or verify an email.
  - `GET /confirm` and `POST /confirm` support accountless guardians without portal login.
  - Public confirmation endpoints never grant unrestricted `app.bypass_rls`, never leak
    student/fee/attendance/email PII, and return identical generic errors for invalid,
    expired, unknown, or already-consumed tokens.
"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.client_ip import get_client_ip
from app.core.dependencies import require_roles
from app.core.tenant_context import (
    bind_tenant_context,
    current_tenant_ctx,
    reset_tenant_context,
)
from app.db.session import apply_pg_tenant_gucs, get_db_session, get_public_token_db_session
from app.models.email_verification import EmailVerificationBulkJob
from app.models.student_lifecycle import GuardianProfile
from app.services.bulk_email_verification_service import BulkEmailVerificationService
from app.services.email_verification_service import (
    EmailVerificationService,
    EmailVerificationTransport,
    UnconfiguredEmailVerificationTransport,
)
from app.services.student_rate_limit import StudentRateLimitService

router = APIRouter(prefix="/email-verification", tags=["Email Verification"])


def get_email_verification_transport() -> EmailVerificationTransport:
    """Dependency hook returning the configured email verification transport."""
    return UnconfiguredEmailVerificationTransport()


def get_queue_verification_delivery() -> bool:
    """With SES enabled, links go through the notification outbox and the school's SES identity."""
    return os.environ.get("SES_ENABLED", "").strip() == "1"


class CreateEmailVerificationChallengeRequest(BaseModel):
    school_id: Optional[str] = Field(default=None, max_length=50)
    guardian_profile_id: Optional[str] = Field(default=None, max_length=64)
    user_id: Optional[str] = Field(default=None, max_length=50)
    email: str = Field(..., min_length=3, max_length=254)


class CreateEmailVerificationChallengeResponse(BaseModel):
    school_id: str
    verification_id: str
    challenge_id: Optional[str] = None
    status: str
    expires_at: Optional[datetime] = None
    delivery_dispatched: bool
    delivery_status: str
    delivery_provider: str


class EmailVerificationPreviewResponse(BaseModel):
    valid: bool
    status: str
    expires_at: Optional[datetime] = None
    message: str


class ConfirmEmailVerificationRequest(BaseModel):
    token: str = Field(..., min_length=1, max_length=512)


class ConfirmEmailVerificationResponse(BaseModel):
    verified: bool
    status: str
    verified_at: Optional[datetime] = None
    message: str


class BulkVerificationDryRunRequest(BaseModel):
    school_id: Optional[str] = Field(default=None, max_length=50)
    class_ids: Optional[List[str]] = None
    section_ids: Optional[List[str]] = None
    student_ids: Optional[List[str]] = None
    unverified_only: bool = True


class BulkVerificationDryRunResponse(BaseModel):
    school_id: str
    total_guardians: int
    already_verified: int
    eligible_for_invitation: int
    missing_email: int
    invalid_email: int
    existing_pending_invitation: int
    restricted_or_inactive: int
    recommended_batch_size: int
    unverified_only: bool


class BulkVerificationConfirmRequest(BaseModel):
    school_id: Optional[str] = Field(default=None, max_length=50)
    idempotency_key: str = Field(..., min_length=4, max_length=128)
    class_ids: Optional[List[str]] = None
    section_ids: Optional[List[str]] = None
    student_ids: Optional[List[str]] = None
    unverified_only: bool = True
    batch_size: Optional[int] = Field(default=None, ge=1, le=500)
    offset: int = Field(default=0, ge=0)
    cursor_guardian_profile_id: Optional[str] = Field(default=None, max_length=64)
    bulk_job_id: Optional[str] = Field(default=None, max_length=50)


class BulkVerificationConfirmResponse(BaseModel):
    school_id: str
    bulk_job_id: str
    idempotency_key: str
    status: str
    total_guardians: int
    already_verified: int
    eligible_for_invitation: int
    invited_count: int
    skipped_count: int
    batch_size: int
    offset: int
    has_more: bool
    next_offset: Optional[int] = None
    next_cursor: Optional[str] = None
    deferred_count: int = 0
    idempotent_replay: bool = False


class BulkVerificationJobSummary(BaseModel):
    id: str
    status: str
    eligible_count: int
    invited_count: int
    skipped_count: int
    deferred_count: int
    next_cursor: Optional[str]


@router.post(
    "/challenges",
    response_model=CreateEmailVerificationChallengeResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_email_verification_challenge(
    body: CreateEmailVerificationChallengeRequest,
    request: Request,
    ctx: Dict[str, Any] = Depends(require_roles(["admin", "super_admin", "principal", "parent"])),
    session: AsyncSession = Depends(get_db_session),
    transport: EmailVerificationTransport = Depends(get_email_verification_transport),
    queue_delivery: bool = Depends(get_queue_verification_delivery),
) -> CreateEmailVerificationChallengeResponse:
    """Create a single-use email ownership verification challenge for an authorized caller."""
    caller_role = str(ctx.get("role") or "").strip().lower()
    caller_user_id = str(ctx.get("user_id")) if ctx.get("user_id") else None
    caller_school_id = str(ctx.get("school_id")) if ctx.get("school_id") else None

    if not caller_user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user identity is required to issue verification challenges.",
        )

    target_school_id = (body.school_id or "").strip() or caller_school_id
    if not target_school_id or target_school_id.lower() == "sch-main":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit school_id is required.",
        )

    if caller_role != "super_admin" and caller_school_id and target_school_id != caller_school_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Cross-school email verification challenge creation is prohibited.",
        )

    extra_tokens = None
    if caller_role == "super_admin":
        extra_tokens = bind_tenant_context(None, target_school_id)
        session.info["tenant_school_id"] = target_school_id
        await apply_pg_tenant_gucs(session, None, target_school_id, bypass_rls=False)

    try:
        if caller_role == "parent":
            if not caller_user_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Parent user identity is required.",
                )
            if body.user_id and body.user_id.strip() != caller_user_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Guardians may only request email verification for their own identity.",
                )
            if body.guardian_profile_id:
                gp_owner = (
                    await session.execute(
                        select(GuardianProfile.user_id).where(
                            GuardianProfile.id == body.guardian_profile_id.strip(),
                            GuardianProfile.school_id == target_school_id,
                        )
                    )
                ).scalar_one_or_none()
                if gp_owner != caller_user_id:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Guardians may only request email verification for their own profile.",
                    )
            elif not body.user_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Either guardian_profile_id or user_id is required.",
                )

        issued_via = "GUARDIAN" if caller_role == "parent" else "ADMIN"
        service = EmailVerificationService(transport=transport)
        created = await service.create_challenge(
            session,
            school_id=target_school_id,
            guardian_profile_id=body.guardian_profile_id,
            user_id=body.user_id,
            email=body.email,
            issued_by_user_id=caller_user_id,
            issued_via=issued_via,
            client_ip=get_client_ip(request),
            queue_delivery=queue_delivery,
        )
        return CreateEmailVerificationChallengeResponse(
            school_id=created.school_id,
            verification_id=created.verification_id,
            challenge_id=created.challenge_id,
            status=created.status,
            expires_at=created.expires_at,
            delivery_dispatched=created.delivery_dispatched,
            delivery_status=created.delivery_status,
            delivery_provider=created.delivery_provider,
        )
    finally:
        if extra_tokens is not None:
            reset_tenant_context(extra_tokens)


@router.get(
    "/confirm",
    response_model=EmailVerificationPreviewResponse,
    status_code=status.HTTP_200_OK,
)
async def preview_email_verification(
    request: Request,
    token: str = Query(..., min_length=1, max_length=512),
    session: AsyncSession = Depends(get_public_token_db_session),
) -> EmailVerificationPreviewResponse:
    """Public read-only verification link preview (GET); never verifies or mutates state."""
    client_ip = get_client_ip(request)
    await StudentRateLimitService.enforce_and_increment(
        "EMAIL_VERIFY_CONFIRM_IP",
        message="Too many verification requests. Please try again later.",
        ip=client_ip,
    )

    service = EmailVerificationService()
    preview = await service.preview_challenge(session, raw_token=token)
    if not preview.valid:
        return EmailVerificationPreviewResponse(
            valid=False,
            status="INVALID_OR_EXPIRED",
            expires_at=None,
            message="Verification link is invalid or has expired.",
        )

    return EmailVerificationPreviewResponse(
        valid=True,
        status=preview.status,
        expires_at=preview.expires_at,
        message="Confirm ownership to verify this email address for school notifications.",
    )


@router.post(
    "/preview",
    response_model=EmailVerificationPreviewResponse,
)
async def preview_email_verification_from_body(
    body: ConfirmEmailVerificationRequest,
    request: Request,
    session: AsyncSession = Depends(get_public_token_db_session),
) -> EmailVerificationPreviewResponse:
    return await preview_email_verification(request=request, token=body.token, session=session)


@router.post(
    "/confirm",
    response_model=ConfirmEmailVerificationResponse,
    status_code=status.HTTP_200_OK,
)
async def confirm_email_verification(
    body: ConfirmEmailVerificationRequest,
    request: Request,
    session: AsyncSession = Depends(get_public_token_db_session),
) -> Any:
    """Public explicit single-use confirmation action (POST); supports accountless guardians."""
    client_ip = get_client_ip(request)
    await StudentRateLimitService.enforce_and_increment(
        "EMAIL_VERIFY_CONFIRM_IP",
        message="Too many verification requests. Please try again later.",
        ip=client_ip,
    )

    service = EmailVerificationService()
    result = await service.confirm_challenge(session, raw_token=body.token)
    if not result.verified:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "verified": False,
                "status": "INVALID_OR_EXPIRED",
                "verified_at": None,
                "message": "Verification link is invalid or has expired.",
            },
        )

    return ConfirmEmailVerificationResponse(
        verified=True,
        status="VERIFIED",
        verified_at=result.verified_at,
        message="Email address verified successfully.",
    )


def _resolve_admin_target_school(
    requested_school_id: Optional[str],
    ctx: Dict[str, Any],
) -> tuple[str, str, Optional[str]]:
    caller_role = str(ctx.get("role") or "").strip().lower()
    caller_user_id = str(ctx.get("user_id")) if ctx.get("user_id") else None
    caller_school_id = str(ctx.get("school_id")) if ctx.get("school_id") else None

    if not caller_user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated administrator identity is required.",
        )

    target_school_id = (requested_school_id or "").strip() or caller_school_id
    if not target_school_id or (
        target_school_id.lower() == "sch-main" and current_tenant_ctx.get() is None
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit school_id is required.",
        )

    if caller_role != "super_admin" and caller_school_id and target_school_id != caller_school_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Cross-school bulk verification is prohibited.",
        )

    return target_school_id, caller_role, caller_user_id


@router.get("/bulk/jobs", response_model=list[BulkVerificationJobSummary])
async def list_bulk_verification_jobs(
    ctx: Dict[str, Any] = Depends(require_roles(["admin", "principal"])),
    session: AsyncSession = Depends(get_db_session),
) -> list[BulkVerificationJobSummary]:
    school_id, _, _ = _resolve_admin_target_school(None, ctx)
    jobs = await session.scalars(
        select(EmailVerificationBulkJob)
        .where(EmailVerificationBulkJob.school_id == school_id)
        .order_by(EmailVerificationBulkJob.created_at.desc(), EmailVerificationBulkJob.id.desc())
        .limit(20)
    )
    return [
        BulkVerificationJobSummary(
            id=job.id,
            status=job.status,
            eligible_count=job.eligible_count,
            invited_count=job.invited_count,
            skipped_count=job.skipped_count,
            deferred_count=(job.target_filter_json or {}).get("deferred_count", 0),
            next_cursor=(job.target_filter_json or {}).get("next_cursor"),
        )
        for job in jobs
    ]


@router.post(
    "/bulk/dry-run",
    response_model=BulkVerificationDryRunResponse,
    status_code=status.HTTP_200_OK,
)
async def bulk_email_verification_dry_run(
    body: BulkVerificationDryRunRequest,
    ctx: Dict[str, Any] = Depends(require_roles(["admin", "principal", "super_admin"])),
    session: AsyncSession = Depends(get_db_session),
) -> BulkVerificationDryRunResponse:
    """Authorized read-only dry-run evaluating guardian email verification eligibility."""
    target_school_id, caller_role, _ = _resolve_admin_target_school(body.school_id, ctx)
    extra_tokens = None
    if caller_role == "super_admin":
        extra_tokens = bind_tenant_context(None, target_school_id)
        session.info["tenant_school_id"] = target_school_id
        await apply_pg_tenant_gucs(session, None, target_school_id, bypass_rls=False)

    try:
        res = await BulkEmailVerificationService.dry_run(
            session,
            school_id=target_school_id,
            class_ids=body.class_ids,
            section_ids=body.section_ids,
            student_ids=body.student_ids,
            unverified_only=body.unverified_only,
        )
        return BulkVerificationDryRunResponse(
            school_id=res.school_id,
            total_guardians=res.total_guardians,
            already_verified=res.already_verified,
            eligible_for_invitation=res.eligible_for_invitation,
            missing_email=res.missing_email,
            invalid_email=res.invalid_email,
            existing_pending_invitation=res.existing_pending_invitation,
            restricted_or_inactive=res.restricted_or_inactive,
            recommended_batch_size=res.recommended_batch_size,
            unverified_only=res.unverified_only,
        )
    finally:
        if extra_tokens is not None:
            reset_tenant_context(extra_tokens)


@router.post(
    "/bulk/confirm",
    response_model=BulkVerificationConfirmResponse,
    status_code=status.HTTP_201_CREATED,
)
async def bulk_email_verification_confirm(
    body: BulkVerificationConfirmRequest,
    ctx: Dict[str, Any] = Depends(require_roles(["admin", "principal", "super_admin"])),
    session: AsyncSession = Depends(get_db_session),
) -> BulkVerificationConfirmResponse:
    """Authorized bulk confirmation revalidating eligibility and queuing durable invitations."""
    target_school_id, caller_role, caller_user_id = _resolve_admin_target_school(
        body.school_id, ctx
    )
    extra_tokens = None
    if caller_role == "super_admin":
        extra_tokens = bind_tenant_context(None, target_school_id)
        session.info["tenant_school_id"] = target_school_id
        await apply_pg_tenant_gucs(session, None, target_school_id, bypass_rls=False)

    try:
        res = await BulkEmailVerificationService.confirm_and_enqueue(
            session,
            school_id=target_school_id,
            actor_user_id=caller_user_id,
            idempotency_key=body.idempotency_key,
            class_ids=body.class_ids,
            section_ids=body.section_ids,
            student_ids=body.student_ids,
            unverified_only=body.unverified_only,
            batch_size=body.batch_size,
            offset=body.offset,
            cursor_guardian_profile_id=body.cursor_guardian_profile_id,
            bulk_job_id=body.bulk_job_id,
        )
        return BulkVerificationConfirmResponse(
            school_id=res.school_id,
            bulk_job_id=res.bulk_job_id,
            idempotency_key=res.idempotency_key,
            status=res.status,
            total_guardians=res.total_guardians,
            already_verified=res.already_verified,
            eligible_for_invitation=res.eligible_for_invitation,
            invited_count=res.invited_count,
            skipped_count=res.skipped_count,
            batch_size=res.batch_size,
            offset=res.offset,
            has_more=res.has_more,
            next_offset=res.next_offset,
            next_cursor=res.next_cursor,
            deferred_count=res.deferred_count,
            idempotent_replay=res.idempotent_replay,
        )
    finally:
        if extra_tokens is not None:
            reset_tenant_context(extra_tokens)
