from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
import secrets
import string
from typing import Literal, Optional
import uuid

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.auth import get_current_super_admin
from app.core.security import hash_password
from app.db.session import get_db_session
from app.models import School, SchoolAdminCredential, SchoolPaymentTransaction
from app.services.erp_sync import (
    sync_onboard_school_to_erp,
    sync_rescue_credentials_to_erp,
    sync_school_status_to_erp,
)

router = APIRouter(
    prefix="/api/v1/super-admin/schools",
    tags=["Super-Admin Schools"],
    dependencies=[Depends(get_current_super_admin)],
)

BoardType = Literal["CBSE", "ICSE", "STATE"]
SchoolStatusType = Literal["ACTIVE", "SUSPENDED", "DEBOARDED"]
PaymentStatusType = Literal["FULLY_PAID", "PARTIALLY_PAID", "UNPAID"]
PaymentModeType = Literal["UPI", "BANK_TRANSFER", "CASH", "CHEQUE"]


class SchoolCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=255)
    school_code: Optional[str] = Field(default=None, max_length=50)
    board: BoardType
    city: str = Field(min_length=2, max_length=100)
    contact_person: str = Field(min_length=2, max_length=150)
    contact_phone: str = Field(min_length=5, max_length=30)
    contact_email: str = Field(min_length=3, max_length=255)
    admin_name: str = Field(min_length=2, max_length=150)
    admin_email: str = Field(min_length=3, max_length=255)
    total_agreed_fee: Decimal = Field(ge=Decimal("0.00"), decimal_places=2)
    initial_paid_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"), decimal_places=2)
    payment_mode: Optional[PaymentModeType] = None
    due_date: Optional[date] = None


class SchoolSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    school_code: str
    name: str
    board: str
    city: str
    contact_person: str
    contact_phone: str
    contact_email: str
    status: str
    suspension_reason: Optional[str]
    admin_name: Optional[str] = None
    admin_email: Optional[str] = None
    admin_is_active: Optional[bool] = None
    total_agreed_fee: Decimal
    amount_paid: Decimal
    remaining_balance: Decimal
    payment_status: str
    due_date: Optional[date]
    created_at: datetime
    updated_at: datetime


class OneTimeCredentials(BaseModel):
    school_code: str
    admin_email: str
    generated_password: str


class SchoolOnboardResponse(BaseModel):
    school: SchoolSummary
    credentials: OneTimeCredentials


class RescueCredentialsRequest(BaseModel):
    admin_email: Optional[str] = Field(default=None, min_length=3, max_length=255)
    admin_name: Optional[str] = Field(default=None, min_length=2, max_length=150)


class RescueCredentialsResponse(BaseModel):
    school_code: str
    admin_email: str
    new_password: str


class SchoolStatusUpdateRequest(BaseModel):
    status: SchoolStatusType
    suspension_reason: Optional[str] = None


def _generate_temp_password(length: int = 10) -> str:
    """Generate a CSPRNG temporary password with upper, lower, digit, and symbol."""
    upper = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    lower = "abcdefghijkmnopqrstuvwxyz"
    digits = "23456789"
    symbols = "@#$%&*!"
    all_chars = upper + lower + digits + symbols

    chars = [
        secrets.choice(upper),
        secrets.choice(lower),
        secrets.choice(digits),
        secrets.choice(symbols),
    ]
    chars.extend(secrets.choice(all_chars) for _ in range(max(0, length - 4)))
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


async def _generate_next_school_code(session: AsyncSession) -> str:
    """Generate next sequential school_code like EDU-001."""
    codes = (
        await session.execute(
            select(School.school_code).where(School.school_code.like("EDU-%"))
        )
    ).scalars().all()
    max_num = 0
    for code in codes:
        suffix = code.removeprefix("EDU-")
        if suffix.isdigit():
            max_num = max(max_num, int(suffix))
    return f"EDU-{max_num + 1:03d}"


def _to_school_summary(school: School) -> SchoolSummary:
    cred = school.admin_credential
    return SchoolSummary(
        id=school.id,
        school_code=school.school_code,
        name=school.name,
        board=school.board,
        city=school.city,
        contact_person=school.contact_person,
        contact_phone=school.contact_phone,
        contact_email=school.contact_email,
        status=school.status,
        suspension_reason=school.suspension_reason,
        admin_name=cred.admin_name if cred else None,
        admin_email=cred.admin_email if cred else None,
        admin_is_active=cred.is_active if cred else None,
        total_agreed_fee=school.total_agreed_fee,
        amount_paid=school.amount_paid,
        remaining_balance=school.remaining_balance,
        payment_status=school.payment_status,
        due_date=school.due_date,
        created_at=school.created_at,
        updated_at=school.updated_at,
    )


async def _get_school_or_404(session: AsyncSession, school_id: uuid.UUID) -> School:
    school = (
        await session.execute(
            select(School)
            .options(selectinload(School.admin_credential))
            .where(School.id == school_id)
        )
    ).scalar_one_or_none()
    if school is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="School not found",
        )
    return school


@router.post("", response_model=SchoolOnboardResponse, status_code=status.HTTP_201_CREATED)
async def onboard_school(
    body: SchoolCreateRequest,
    session: AsyncSession = Depends(get_db_session),
) -> SchoolOnboardResponse:
    """Onboard a new school, compute fee balance, and generate 1-time admin credentials."""
    if body.initial_paid_amount > body.total_agreed_fee:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="initial_paid_amount cannot exceed total_agreed_fee",
        )
    if body.initial_paid_amount > 0 and body.payment_mode is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="payment_mode is required when initial_paid_amount > 0",
        )

    normalized_admin_email = body.admin_email.strip().lower()
    existing_admin = (
        await session.execute(
            select(SchoolAdminCredential).where(
                SchoolAdminCredential.admin_email == normalized_admin_email
            )
        )
    ).scalar_one_or_none()
    if existing_admin is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Admin email is already assigned to another school",
        )

    raw_code = (body.school_code or "").strip().upper()
    school_code = raw_code if raw_code else await _generate_next_school_code(session)

    existing_school = (
        await session.execute(
            select(School).where(School.school_code == school_code)
        )
    ).scalar_one_or_none()
    if existing_school is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"School code '{school_code}' already exists",
        )

    school = School(
        school_code=school_code,
        name=body.name.strip(),
        board=body.board,
        city=body.city.strip(),
        contact_person=body.contact_person.strip(),
        contact_phone=body.contact_phone.strip(),
        contact_email=body.contact_email.strip().lower(),
        status="ACTIVE",
        total_agreed_fee=body.total_agreed_fee,
        amount_paid=body.initial_paid_amount,
        due_date=body.due_date,
    )
    school.recalculate_balance()
    session.add(school)
    await session.flush()

    if body.initial_paid_amount > 0 and body.payment_mode is not None:
        session.add(
            SchoolPaymentTransaction(
                school_id=school.id,
                amount_paid=body.initial_paid_amount,
                payment_mode=body.payment_mode,
                remarks="Initial payment on onboarding",
            )
        )

    temp_password = _generate_temp_password(10)
    admin_cred = SchoolAdminCredential(
        school_id=school.id,
        admin_name=body.admin_name.strip(),
        admin_email=normalized_admin_email,
        password_hash=hash_password(temp_password),
        role="admin",
        must_change_password=True,
        is_active=True,
    )
    session.add(admin_cred)
    try:
        await session.flush()
        await sync_onboard_school_to_erp(school, admin_cred)
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        orig = getattr(exc, "orig", None)
        sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
        constraint = str(getattr(orig, "constraint_name", "") or exc)
        if (
            sqlstate == "23505"
            or "UniqueViolation" in type(orig).__name__
            or "duplicate key value" in str(exc)
        ):
            if "schools_code" in constraint or "school_code" in constraint or "slug" in constraint:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"School code '{school_code}' already exists in the ERP database. Please choose a different school code.",
                ) from exc
            if "email" in constraint or "username" in constraint:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Admin email '{normalized_admin_email}' already exists in the ERP database. Please use a different email.",
                ) from exc
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A conflicting school or admin record already exists in the ERP database.",
            ) from exc
        raise
    except Exception:
        await session.rollback()
        raise

    refreshed = await _get_school_or_404(session, school.id)
    return SchoolOnboardResponse(
        school=_to_school_summary(refreshed),
        credentials=OneTimeCredentials(
            school_code=refreshed.school_code,
            admin_email=normalized_admin_email,
            generated_password=temp_password,
        ),
    )


@router.get("", response_model=list[SchoolSummary])
async def list_schools(
    search: Optional[str] = Query(default=None),
    status_filter: Optional[SchoolStatusType] = Query(default=None, alias="status"),
    payment_status: Optional[PaymentStatusType] = Query(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> list[SchoolSummary]:
    """List schools with optional search and status/payment_status filters."""
    stmt = (
        select(School)
        .options(selectinload(School.admin_credential))
        .order_by(School.created_at.desc())
    )
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                School.name.ilike(pattern),
                School.school_code.ilike(pattern),
                School.city.ilike(pattern),
            )
        )
    if status_filter is not None:
        stmt = stmt.where(School.status == status_filter)
    if payment_status is not None:
        stmt = stmt.where(School.payment_status == payment_status)

    schools = (await session.execute(stmt)).scalars().all()
    return [_to_school_summary(s) for s in schools]


@router.post("/{school_id}/rescue-credentials", response_model=RescueCredentialsResponse)
async def rescue_school_credentials(
    school_id: uuid.UUID,
    body: RescueCredentialsRequest = Body(default_factory=RescueCredentialsRequest),
    session: AsyncSession = Depends(get_db_session),
) -> RescueCredentialsResponse:
    """Reset School Admin password (and optionally update clerk email/name)."""
    school = await _get_school_or_404(session, school_id)
    cred = school.admin_credential
    if cred is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="School admin credential record not found",
        )

    if body.admin_email is not None:
        new_email = body.admin_email.strip().lower()
        if new_email != cred.admin_email:
            conflict = (
                await session.execute(
                    select(SchoolAdminCredential).where(
                        SchoolAdminCredential.admin_email == new_email,
                        SchoolAdminCredential.id != cred.id,
                    )
                )
            ).scalar_one_or_none()
            if conflict is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Admin email is already assigned to another school",
                )
            cred.admin_email = new_email

    if body.admin_name is not None:
        cred.admin_name = body.admin_name.strip()

    new_password = _generate_temp_password(10)
    cred.password_hash = hash_password(new_password)
    cred.must_change_password = True
    try:
        await sync_rescue_credentials_to_erp(school, cred)
        await session.commit()
    except Exception:
        await session.rollback()
        raise

    return RescueCredentialsResponse(
        school_code=school.school_code,
        admin_email=cred.admin_email,
        new_password=new_password,
    )


@router.patch("/{school_id}/status", response_model=SchoolSummary)
async def update_school_status(
    school_id: uuid.UUID,
    body: SchoolStatusUpdateRequest,
    session: AsyncSession = Depends(get_db_session),
) -> SchoolSummary:
    """Suspend, reactivate, or deboard a school and sync admin login active state."""
    school = await _get_school_or_404(session, school_id)
    school.status = body.status

    if body.status == "ACTIVE":
        school.suspension_reason = None
        if school.admin_credential is not None:
            school.admin_credential.is_active = True
    else:
        school.suspension_reason = body.suspension_reason
        if school.admin_credential is not None:
            school.admin_credential.is_active = False

    try:
        await sync_school_status_to_erp(school)
        await session.commit()
    except Exception:
        await session.rollback()
        raise

    refreshed = await _get_school_or_404(session, school.id)
    return _to_school_summary(refreshed)


@router.delete("/{school_id}", status_code=status.HTTP_409_CONFLICT)
async def delete_school(school_id: uuid.UUID):
    raise HTTPException(409, "Use the ERP Super Admin archive and recovery flow.")
