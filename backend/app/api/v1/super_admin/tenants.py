from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import re
from typing import Dict, List, Optional
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.super_admin.schemas import (
    ProvisionedAdminCredentials,
    SchoolPurgeRequest,
    TenantInvoiceCreateRequest,
    TenantInvoiceResponse,
    TenantOnboardRequest,
    TenantOnboardResponse,
    TenantStatusUpdateRequest,
    TenantSummary,
)
from app.core.super_admin_deps import require_super_admin
from app.core.login_throttle import LoginThrottle
from app.services.school_purge import purge_school, purge_available_at
from app.db.session import get_platform_db_session
from app.models.academic import Subject
from app.models.audit import AuditLog
from app.models.student_lifecycle import StudentProfile
from app.models.teacher_lifecycle import TeacherEmployment
from app.models.tenant import (
    SubscriptionPlan,
    Tenant,
    TenantBillingInvoice,
    TenantStatus,
)
from app.models.user import User, UserType
from app.services.credential import CredentialService

router = APIRouter(prefix="/tenants", tags=["Super Admin Tenants"])

DEFAULT_CLASS_TYPES = [
    ("ct-nursery", "Nursery Wing", "NUR", "NURSERY"),
    ("ct-primary", "Primary Wing", "PRI", "PRIMARY"),
    ("ct-middle", "Middle Wing", "MID", "MIDDLE"),
    ("ct-secondary", "Secondary Wing", "SEC", "SECONDARY"),
    ("ct-higher_secondary", "Higher_Secondary Wing", "HIG", "HIGHER_SECONDARY"),
]

DEFAULT_SUBJECT_TEMPLATES = [
    ("Mathematics", "MATH", "Mathematics", True),
    ("Science", "SCI", "Science", True),
    ("English", "ENG", "Languages", True),
    ("Hindi", "HIN", "Languages", False),
    ("Kannada", "KAN", "Languages", False),
    ("Social Science", "SOC", "Humanities", True),
]


# Historical schools columns that only older databases have. They are not in the School model
# or the numbered migrations, and the tenant row holds the same data. Each one is written only
# when it exists, so onboarding works on both schemas.
SCHOOLS_LEGACY_COLUMNS = ("board", "city", "address", "phone", "email", "affiliation_no")


async def _present_schools_legacy_columns(session: AsyncSession) -> list[str]:
    present = set((await session.scalars(text(
        """
        SELECT column_name::text FROM information_schema.columns
        WHERE table_schema = current_schema() AND table_name = 'schools'
          AND column_name IN ('board', 'city', 'address', 'phone', 'email', 'affiliation_no')
        """
    ))).all())
    return [column for column in SCHOOLS_LEGACY_COLUMNS if column in present]


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return (cleaned or f"school-{uuid.uuid4().hex[:6]}")[:64]


def _build_tenant_summary(
    tenant: Tenant,
    plan: Optional[SubscriptionPlan],
    live_students: Optional[int] = None,
    live_staff: Optional[int] = None,
) -> TenantSummary:
    student_count = (
        live_students if live_students is not None else int(tenant.current_student_count or 0)
    )
    staff_count = (
        live_staff if live_staff is not None else int(tenant.current_staff_count or 0)
    )
    return TenantSummary(
        id=tenant.id,
        school_id=tenant.school_id,
        school_code=tenant.school_code,
        slug=tenant.slug,
        name=tenant.name,
        status=tenant.status,
        purge_available_at=purge_available_at(tenant),
        affiliation_board=tenant.affiliation_board,
        plan_id=tenant.plan_id,
        plan_code=plan.code if plan else None,
        plan_name=plan.name if plan else None,
        max_students=plan.max_students if plan else None,
        max_staff=plan.max_staff if plan else None,
        current_student_count=student_count,
        current_staff_count=staff_count,
        subscription_starts_at=tenant.subscription_starts_at,
        subscription_expires_at=tenant.subscription_expires_at,
        suspension_reason=tenant.suspension_reason,
        contact_email=tenant.contact_email,
        contact_phone=tenant.contact_phone,
        city=tenant.city,
        state=tenant.state,
        created_at=tenant.created_at,
    )


async def _resolve_tenant_or_404(
    session: AsyncSession, tenant_id: uuid.UUID, *, lock: bool = False,
) -> Tenant:
    stmt = select(Tenant).where(Tenant.id == tenant_id).execution_options(ignore_tenant=True)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    tenant = await session.scalar(stmt)
    if not tenant:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tenant not found.",
        )
    return tenant


async def _resolve_plan(
    session: AsyncSession,
    plan_id: Optional[uuid.UUID],
    plan_code: Optional[str],
) -> SubscriptionPlan:
    if plan_id is not None:
        plan = await session.scalar(
            select(SubscriptionPlan)
            .where(SubscriptionPlan.id == plan_id)
            .execution_options(ignore_tenant=True)
        )
    elif plan_code:
        plan = await session.scalar(
            select(SubscriptionPlan)
            .where(SubscriptionPlan.code == plan_code.strip().upper())
            .execution_options(ignore_tenant=True)
        )
    else:
        plan = await session.scalar(
            select(SubscriptionPlan)
            .where(SubscriptionPlan.is_active.is_(True))
            .order_by(SubscriptionPlan.annual_price_inr.asc())
            .execution_options(ignore_tenant=True)
        )

    if not plan:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Subscription plan not found.",
        )
    return plan


@router.post("/onboard", response_model=TenantOnboardResponse, status_code=status.HTTP_201_CREATED)
async def onboard_tenant(
    payload: TenantOnboardRequest,
    super_admin: User = Depends(require_super_admin),
    session: AsyncSession = Depends(get_platform_db_session),
):
    school_code = payload.school_code.strip().upper()
    slug = _slugify(payload.slug or school_code)
    admin_email = payload.admin_email.strip()
    normalized_admin_email = admin_email.lower()
    now = datetime.now(timezone.utc)

    dup_tenant = await session.scalar(
        select(Tenant)
        .where((Tenant.school_code == school_code) | (Tenant.slug == slug))
        .execution_options(ignore_tenant=True)
    )
    if dup_tenant:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"School code '{school_code}' or slug '{slug}' already exists.",
        )

    dup_school = (
        await session.execute(
            text("SELECT id FROM schools WHERE code = :code"),
            {"code": school_code},
        )
    ).scalar()
    if dup_school:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"School code '{school_code}' already exists in schools registry.",
        )

    plan = await _resolve_plan(session, payload.plan_id, payload.plan_code)

    school_id = f"sch-{uuid.uuid4().hex[:12]}"
    board = (payload.affiliation_board or "CBSE").strip()
    state = (payload.state or "Karnataka").strip()
    district = (payload.city or "Bengaluru").strip()

    legacy = await _present_schools_legacy_columns(session)
    legacy_values = {
        "board": board,
        "city": payload.city,
        "address": payload.address_line,
        "phone": payload.contact_phone or payload.admin_phone,
        "email": payload.contact_email or admin_email,
        "affiliation_no": payload.affiliation_number,
    }
    # Column names come only from the fixed lists above; every value is a bound parameter.
    columns = ["id", "name", "code", "state", "district", "is_active", "created_at", "updated_at", *legacy]
    values = [":id", ":name", ":code", ":state", ":district", "true", ":now", ":now", *(f":{c}" for c in legacy)]
    await session.execute(
        text(f"INSERT INTO schools ({', '.join(columns)}) VALUES ({', '.join(values)})"),
        {
            "id": school_id,
            "name": payload.name.strip(),
            "code": school_code,
            "state": state,
            "district": district,
            "now": now,
            **{column: legacy_values[column] for column in legacy},
        },
    )

    tenant = Tenant(
        id=uuid.uuid4(),
        school_code=school_code,
        slug=slug,
        name=payload.name.strip(),
        school_id=school_id,
        affiliation_board=board,
        affiliation_number=payload.affiliation_number,
        udise_code=payload.udise_code,
        logo_url=payload.logo_url,
        primary_color_hex=payload.primary_color_hex,
        address_line=payload.address_line,
        city=payload.city,
        state=state,
        pincode=payload.pincode,
        contact_email=payload.contact_email or admin_email,
        contact_phone=payload.contact_phone or payload.admin_phone,
        plan_id=plan.id,
        status=TenantStatus.ACTIVE.value,
        subscription_starts_at=now,
        subscription_expires_at=now + timedelta(days=payload.subscription_days),
        grace_period_days=payload.grace_period_days,
        school_pan=payload.school_pan,
        school_gstin=payload.school_gstin,
        section_80c_registration_no=payload.section_80c_registration_no,
        admission_seq_prefix=payload.admission_seq_prefix.strip().upper(),
        receipt_seq_prefix=payload.receipt_seq_prefix.strip().upper(),
        current_student_count=0,
        current_staff_count=0,
    )
    session.add(tenant)
    await session.flush()

    for ct_id, ct_name, ct_code, ct_cat in DEFAULT_CLASS_TYPES:
        await session.execute(
            text(
                """
                INSERT INTO class_types (id, name, code, category, created_at, updated_at)
                VALUES (:id, :name, :code, :category, :now, :now)
                ON CONFLICT (code) DO NOTHING
                """
            ),
            {
                "id": ct_id,
                "name": ct_name,
                "code": ct_code,
                "category": ct_cat,
                "now": now,
            },
        )

    for sub_name, sub_code, dept, is_core in DEFAULT_SUBJECT_TEMPLATES:
        session.add(
            Subject(
                id=f"sub-{uuid.uuid4().hex[:16]}",
                school_id=school_id,
                class_id=None,
                name=sub_name,
                slug=f"{slug[:40]}-{sub_code.lower()}",
                code=sub_code,
                department=dept,
                is_core=is_core,
                is_active=True,
            )
        )

    await session.execute(
        text(
            """
            INSERT INTO admission_number_formats (
                id, school_id, prefix_template, include_academic_year,
                sequence_width, reset_policy, effective_from, is_active, created_at, updated_at
            ) VALUES (
                :id, :sid, :prefix_template, true,
                4, 'PER_ACADEMIC_YEAR', :today, true, :now, :now
            )
            ON CONFLICT (id) DO NOTHING
            """
        ),
        {
            "id": f"anf-{school_id}-default"[:64],
            "sid": school_id,
            "prefix_template": f"{tenant.admission_seq_prefix}/{{YEAR}}/",
            "today": now.date(),
            "now": now,
        },
    )

    temp_password = CredentialService.generate_temporary_password(16)
    admin_user = User(
        id=f"usr-{uuid.uuid4().hex[:16]}",
        school_id=school_id,
        user_type=UserType.ADMIN.value,
        name=(payload.admin_name or f"{payload.name.strip()} Admin").strip(),
        email=admin_email,
        normalized_email=normalized_admin_email,
        username=normalized_admin_email,
        phone=payload.admin_phone or payload.contact_phone,
        password_hash=CredentialService.hash_password(temp_password),
        is_active=True,
        must_change_password=True,
        account_status="ACTIVE",
        credential_version=1,
    )
    session.add(admin_user)
    await session.flush()

    session.add(
        AuditLog(
            id=f"aud-{uuid.uuid4().hex[:16]}",
            school_id=None,
            actor_user_id=super_admin.id,
            action="SUPER_ADMIN_ONBOARDED_TENANT",
            target_type="tenant",
            target_id=str(tenant.id),
            details=json.dumps(
                {
                    "school_id": school_id,
                    "school_code": school_code,
                    "plan_code": plan.code,
                    "admin_user_id": admin_user.id,
                    "admin_email": admin_email,
                }
            ),
        )
    )
    await session.flush()
    await session.refresh(tenant)

    return TenantOnboardResponse(
        tenant=_build_tenant_summary(tenant, plan, live_students=0, live_staff=0),
        credentials=ProvisionedAdminCredentials(
            school_code=school_code,
            admin_user_id=admin_user.id,
            admin_email=admin_email,
            temporary_password=temp_password,
            must_change_password=True,
        ),
        seeded_subjects_count=len(DEFAULT_SUBJECT_TEMPLATES),
    )


@router.get("", response_model=List[TenantSummary])
async def list_tenants(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    search: Optional[str] = Query(default=None),
    _super_admin: User = Depends(require_super_admin),
    session: AsyncSession = Depends(get_platform_db_session),
):
    stmt = select(Tenant).order_by(Tenant.created_at.desc())
    if status_filter:
        stmt = stmt.where(Tenant.status == status_filter.strip().upper())
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            Tenant.name.ilike(term)
            | Tenant.school_code.ilike(term)
            | Tenant.city.ilike(term)
            | Tenant.slug.ilike(term)
        )

    tenants = (
        await session.scalars(stmt.execution_options(ignore_tenant=True))
    ).all()

    plans = (
        await session.scalars(
            select(SubscriptionPlan).execution_options(ignore_tenant=True)
        )
    ).all()
    plans_by_id = {p.id: p for p in plans}

    student_counts: Dict[str, int] = dict(
        (
            await session.execute(
                select(StudentProfile.school_id, func.count(StudentProfile.id))
                .group_by(StudentProfile.school_id)
                .execution_options(ignore_tenant=True)
            )
        ).all()
    )
    staff_counts: Dict[str, int] = dict(
        (
            await session.execute(
                select(TeacherEmployment.school_id, func.count(TeacherEmployment.id))
                .group_by(TeacherEmployment.school_id)
                .execution_options(ignore_tenant=True)
            )
        ).all()
    )

    return [
        _build_tenant_summary(
            t,
            plans_by_id.get(t.plan_id) if t.plan_id else None,
            live_students=max(
                int(student_counts.get(t.school_id or "", 0)),
                int(t.current_student_count or 0),
            ),
            live_staff=max(
                int(staff_counts.get(t.school_id or "", 0)),
                int(t.current_staff_count or 0),
            ),
        )
        for t in tenants
    ]


@router.get("/{tenant_id}", response_model=TenantSummary)
async def get_tenant_detail(
    tenant_id: uuid.UUID,
    _super_admin: User = Depends(require_super_admin),
    session: AsyncSession = Depends(get_platform_db_session),
):
    tenant = await _resolve_tenant_or_404(session, tenant_id)
    plan = (
        await session.get(SubscriptionPlan, tenant.plan_id)
        if tenant.plan_id
        else None
    )

    live_students = int(
        await session.scalar(
            select(func.count(StudentProfile.id))
            .where(StudentProfile.school_id == tenant.school_id)
            .execution_options(ignore_tenant=True)
        )
        or 0
    )
    live_staff = int(
        await session.scalar(
            select(func.count(TeacherEmployment.id))
            .where(TeacherEmployment.school_id == tenant.school_id)
            .execution_options(ignore_tenant=True)
        )
        or 0
    )

    return _build_tenant_summary(
        tenant,
        plan,
        live_students=max(live_students, int(tenant.current_student_count or 0)),
        live_staff=max(live_staff, int(tenant.current_staff_count or 0)),
    )


@router.patch("/{tenant_id}/status", response_model=TenantSummary)
async def update_tenant_status(
    tenant_id: uuid.UUID,
    payload: TenantStatusUpdateRequest,
    super_admin: User = Depends(require_super_admin),
    session: AsyncSession = Depends(get_platform_db_session),
):
    tenant = await _resolve_tenant_or_404(session, tenant_id, lock=True)
    if tenant.status == TenantStatus.ARCHIVED.value and payload.status != TenantStatus.ACTIVE.value:
        raise HTTPException(409, "Restore the archived school before changing its status.")
    tenant.archived_at = datetime.now(timezone.utc) if payload.status == TenantStatus.ARCHIVED.value else None
    previous_status = tenant.status
    tenant.status = payload.status
    if payload.suspension_reason is not None:
        tenant.suspension_reason = payload.suspension_reason.strip()
    elif payload.status == TenantStatus.ACTIVE.value:
        tenant.suspension_reason = None

    if payload.grace_period_days is not None:
        tenant.grace_period_days = payload.grace_period_days

    if tenant.school_id:
        await session.execute(
            text("UPDATE schools SET is_active = :active, updated_at = :now WHERE id = :sid"),
            {
                "active": payload.status in (TenantStatus.ACTIVE.value, TenantStatus.GRACE_PERIOD.value),
                "now": datetime.now(timezone.utc),
                "sid": tenant.school_id,
            },
        )

    session.add(
        AuditLog(
            id=f"aud-{uuid.uuid4().hex[:16]}",
            school_id=None,
            actor_user_id=super_admin.id,
            action="SUPER_ADMIN_CHANGED_TENANT_STATUS",
            target_type="tenant",
            target_id=str(tenant.id),
            details=json.dumps(
                {
                    "school_id": tenant.school_id,
                    "school_code": tenant.school_code,
                    "previous_status": previous_status,
                    "new_status": payload.status,
                    "suspension_reason": tenant.suspension_reason,
                }
            ),
        )
    )
    await session.flush()
    await session.refresh(tenant)

    plan = (
        await session.get(SubscriptionPlan, tenant.plan_id)
        if tenant.plan_id
        else None
    )
    return _build_tenant_summary(tenant, plan)


@router.post("/{tenant_id}/reset-admin-password", response_model=ProvisionedAdminCredentials)
async def reset_school_admin_password(
    tenant_id: uuid.UUID,
    super_admin: User = Depends(require_super_admin),
    session: AsyncSession = Depends(get_platform_db_session),
):
    tenant = await _resolve_tenant_or_404(session, tenant_id, lock=True)
    if tenant.status == TenantStatus.ARCHIVED.value:
        raise HTTPException(409, "Restore the school before resetting credentials.")
    admin_user = await session.scalar(
        select(User)
        .where(
            User.school_id == tenant.school_id,
            User.user_type == UserType.ADMIN.value,
            User.is_active.is_(True),
        )
        .order_by(User.created_at.asc())
        .execution_options(ignore_tenant=True)
    )
    if not admin_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active school admin account not found for this tenant.",
        )

    temp_password = CredentialService.generate_temporary_password(16)
    admin_user.password_hash = CredentialService.hash_password(temp_password)
    admin_user.must_change_password = True
    admin_user.credential_version = int(admin_user.credential_version or 1) + 1
    await session.flush()

    session.add(
        AuditLog(
            id=f"aud-{uuid.uuid4().hex[:16]}",
            school_id=None,
            actor_user_id=super_admin.id,
            action="SUPER_ADMIN_RESET_SCHOOL_ADMIN_PASSWORD",
            target_type="user",
            target_id=admin_user.id,
            details=json.dumps(
                {
                    "tenant_id": str(tenant.id),
                    "school_id": tenant.school_id,
                    "school_code": tenant.school_code,
                    "admin_email": admin_user.email,
                }
            ),
        )
    )
    await session.flush()

    return ProvisionedAdminCredentials(
        school_code=tenant.school_code,
        admin_user_id=admin_user.id,
        admin_email=admin_user.email,
        temporary_password=temp_password,
        must_change_password=True,
    )


@router.post("/{tenant_id}/invoices", response_model=TenantInvoiceResponse, status_code=status.HTTP_201_CREATED)
async def record_tenant_invoice(
    tenant_id: uuid.UUID,
    payload: TenantInvoiceCreateRequest,
    super_admin: User = Depends(require_super_admin),
    session: AsyncSession = Depends(get_platform_db_session),
):
    tenant = await _resolve_tenant_or_404(session, tenant_id, lock=True)
    if tenant.status == TenantStatus.ARCHIVED.value:
        raise HTTPException(409, "Restore the school before renewing its subscription.")
    plan = (
        await session.get(SubscriptionPlan, tenant.plan_id)
        if tenant.plan_id
        else None
    )

    base_amount = payload.base_amount_inr
    if base_amount is None:
        if plan is not None and plan.annual_price_inr > 0:
            base_amount = Decimal(plan.annual_price_inr)
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="base_amount_inr is required when plan price is not configured.",
            )

    gst_amount = (base_amount * payload.gst_rate_pct / Decimal("100")).quantize(Decimal("0.01"))
    total_amount = (base_amount + gst_amount).quantize(Decimal("0.01"))

    now = datetime.now(timezone.utc)
    anchor = (
        tenant.subscription_expires_at
        if tenant.subscription_expires_at and tenant.subscription_expires_at > now
        else now
    )
    new_expiry = anchor + timedelta(days=payload.extend_days)

    invoice_number = (
        payload.invoice_number.strip().upper()
        if payload.invoice_number
        else f"INV-{tenant.school_code}-{uuid.uuid4().hex[:6].upper()}"
    )

    invoice = TenantBillingInvoice(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        invoice_number=invoice_number,
        plan_id=tenant.plan_id,
        billing_period_start=anchor.date(),
        billing_period_end=new_expiry.date(),
        base_amount_inr=base_amount,
        gst_amount_inr=gst_amount,
        total_amount_inr=total_amount,
        payment_status="PAID",
        payment_mode=payload.payment_mode,
        transaction_reference=payload.transaction_reference,
        notes=payload.notes,
        recorded_by_user_id=super_admin.id,
        paid_at=now,
    )
    session.add(invoice)

    tenant.subscription_expires_at = new_expiry
    if payload.reactivate and tenant.status != TenantStatus.ACTIVE.value:
        tenant.status = TenantStatus.ACTIVE.value
        tenant.suspension_reason = None
        if tenant.school_id:
            await session.execute(
                text("UPDATE schools SET is_active = true, updated_at = :now WHERE id = :sid"),
                {"now": now, "sid": tenant.school_id},
            )

    session.add(
        AuditLog(
            id=f"aud-{uuid.uuid4().hex[:16]}",
            school_id=None,
            actor_user_id=super_admin.id,
            action="SUPER_ADMIN_RECORDED_INVOICE",
            target_type="tenant_billing_invoice",
            target_id=str(invoice.id),
            details=json.dumps(
                {
                    "tenant_id": str(tenant.id),
                    "school_code": tenant.school_code,
                    "invoice_number": invoice_number,
                    "total_amount_inr": str(total_amount),
                    "payment_mode": payload.payment_mode,
                    "new_expiry": new_expiry.isoformat(),
                }
            ),
        )
    )
    await session.flush()
    await session.refresh(invoice)

    return TenantInvoiceResponse(
        id=invoice.id,
        tenant_id=invoice.tenant_id,
        invoice_number=invoice.invoice_number,
        plan_id=invoice.plan_id,
        billing_period_start=invoice.billing_period_start.isoformat(),
        billing_period_end=invoice.billing_period_end.isoformat(),
        base_amount_inr=invoice.base_amount_inr,
        gst_amount_inr=invoice.gst_amount_inr,
        total_amount_inr=invoice.total_amount_inr,
        payment_status=invoice.payment_status,
        payment_mode=invoice.payment_mode,
        transaction_reference=invoice.transaction_reference,
        paid_at=invoice.paid_at,
        subscription_expires_at=tenant.subscription_expires_at,
        tenant_status=tenant.status,
    )


@router.delete("/{tenant_id}")
async def delete_tenant(
    tenant_id: uuid.UUID,
    payload: SchoolPurgeRequest,
    request: Request,
    super_admin: User = Depends(require_super_admin),
    session: AsyncSession = Depends(get_platform_db_session),
):
    throttle = LoginThrottle(request, identifier=super_admin.email, tenant_code="platform", is_admin=True)
    await throttle.check_before_login()
    if not LoginThrottle.verify_or_dummy(super_admin.password_hash, payload.password.get_secret_value()):
        await throttle.fail_invalid_credentials("WRONG_PASSWORD")
    tenant = await _resolve_tenant_or_404(session, tenant_id, lock=True)
    if payload.school_code != tenant.school_code:
        raise HTTPException(409, "Enter the exact school code to confirm deletion.")
    await purge_school(session, tenant, super_admin.id)
    return {"deleted": True, "tenant_id": str(tenant_id), "school_code": payload.school_code}
