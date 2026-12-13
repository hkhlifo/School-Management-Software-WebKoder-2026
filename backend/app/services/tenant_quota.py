from typing import Literal
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tenant import SubscriptionPlan, Tenant


async def _enforce_and_increment_quota(
    session: AsyncSession,
    school_id: str,
    kind: Literal["student", "staff"],
    count: int = 1,
) -> None:
    """
    Row-locks the Tenant record and enforces SubscriptionPlan student/staff quotas
    before atomically incrementing current_student_count or current_staff_count.
    """
    if count <= 0:
        return

    tenant = await session.scalar(
        select(Tenant)
        .where(Tenant.school_id == school_id)
        .with_for_update()
        .execution_options(ignore_tenant=True)
    )
    if tenant is None:
        return

    count_attr = "current_student_count" if kind == "student" else "current_staff_count"
    plan_attr = "max_students" if kind == "student" else "max_staff"

    current = int(getattr(tenant, count_attr) or 0)
    if tenant.plan_id is not None:
        plan = await session.get(SubscriptionPlan, tenant.plan_id)
        if plan is not None:
            max_limit = int(getattr(plan, plan_attr))
            if current + count > max_limit:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=(
                        f"Plan {kind} quota exceeded ({current}/{max_limit}). "
                        "Upgrade subscription plan to onboard more users."
                    ),
                )

    setattr(tenant, count_attr, current + count)
    await session.flush()


async def enforce_and_increment_student_quota(
    session: AsyncSession,
    school_id: str,
    count: int = 1,
) -> None:
    await _enforce_and_increment_quota(session, school_id, "student", count)


async def enforce_and_increment_staff_quota(
    session: AsyncSession,
    school_id: str,
    count: int = 1,
) -> None:
    await _enforce_and_increment_quota(session, school_id, "staff", count)
