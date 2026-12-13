from datetime import datetime, timedelta, timezone
from decimal import Decimal
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.super_admin.schemas import ExpiringTenantItem, TelemetryResponse
from app.core.super_admin_deps import require_super_admin
from app.db.session import get_platform_db_session
from app.models.student_lifecycle import StudentProfile
from app.models.teacher_lifecycle import TeacherEmployment
from app.models.tenant import Tenant, TenantBillingInvoice, TenantStatus
from app.models.user import User

router = APIRouter(prefix="/dashboard", tags=["Super Admin Telemetry"])


@router.get("/telemetry", response_model=TelemetryResponse)
async def get_platform_telemetry(
    expiring_within_days: int = Query(default=30, ge=1, le=365),
    _super_admin: User = Depends(require_super_admin),
    session: AsyncSession = Depends(get_platform_db_session),
):
    tenants = (
        await session.scalars(select(Tenant).execution_options(ignore_tenant=True))
    ).all()

    active_schools = sum(1 for t in tenants if t.status == TenantStatus.ACTIVE.value)
    grace_schools = sum(1 for t in tenants if t.status == TenantStatus.GRACE_PERIOD.value)
    suspended_schools = sum(1 for t in tenants if t.status == TenantStatus.SUSPENDED.value)

    total_students = int(
        await session.scalar(
            select(func.count(StudentProfile.id)).execution_options(ignore_tenant=True)
        )
        or 0
    )
    total_faculty = int(
        await session.scalar(
            select(func.count(TeacherEmployment.id)).execution_options(ignore_tenant=True)
        )
        or 0
    )
    total_revenue = await session.scalar(
        select(func.coalesce(func.sum(TenantBillingInvoice.total_amount_inr), 0))
        .where(TenantBillingInvoice.payment_status == "PAID")
        .execution_options(ignore_tenant=True)
    )

    cutoff = datetime.now(timezone.utc) + timedelta(days=expiring_within_days)
    expiring = [
        ExpiringTenantItem(
            id=t.id,
            school_code=t.school_code,
            name=t.name,
            status=t.status,
            subscription_expires_at=t.subscription_expires_at,
        )
        for t in tenants
        if t.status != TenantStatus.ARCHIVED.value
        and t.subscription_expires_at is not None
        and t.subscription_expires_at <= cutoff
    ]
    expiring.sort(key=lambda item: item.subscription_expires_at or cutoff)

    return TelemetryResponse(
        active_schools=active_schools,
        grace_period_schools=grace_schools,
        suspended_schools=suspended_schools,
        total_schools=len(tenants),
        total_students=total_students,
        total_faculty=total_faculty,
        total_revenue_inr=Decimal(total_revenue or 0),
        expiring_soon_count=len(expiring),
        expiring_soon=expiring,
    )
