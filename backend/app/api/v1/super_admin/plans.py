from typing import List
import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.super_admin.schemas import (
    SubscriptionPlanCreate,
    SubscriptionPlanResponse,
    SubscriptionPlanUpdate,
)
from app.core.cache import get_cached, set_cached
from app.core.super_admin_deps import require_super_admin
from app.db.session import get_platform_db_session
from app.models.tenant import SubscriptionPlan
from app.models.user import User

router = APIRouter(prefix="/plans", tags=["Super Admin Plans"])


@router.get("", response_model=List[SubscriptionPlanResponse])
async def list_subscription_plans(
    _super_admin: User = Depends(require_super_admin),
    session: AsyncSession = Depends(get_platform_db_session),
):
    cache_key = "super_admin:plans:list"
    cached = await get_cached(cache_key)
    if cached is not None:
        return cached
    plans = (
        await session.scalars(
            select(SubscriptionPlan)
            .order_by(SubscriptionPlan.annual_price_inr.asc())
            .execution_options(ignore_tenant=True)
        )
    ).all()
    data = [
        SubscriptionPlanResponse(
            id=p.id,
            code=p.code,
            name=p.name,
            max_students=p.max_students,
            max_staff=p.max_staff,
            annual_price_inr=p.annual_price_inr,
            features_json=p.features_json or {},
            is_active=p.is_active,
            created_at=p.created_at,
        ).model_dump(mode="json")
        for p in plans
    ]
    await set_cached(cache_key, data, ttl_seconds=120)
    return data


@router.post("", response_model=SubscriptionPlanResponse, status_code=status.HTTP_201_CREATED)
async def create_subscription_plan(
    payload: SubscriptionPlanCreate,
    _super_admin: User = Depends(require_super_admin),
    session: AsyncSession = Depends(get_platform_db_session),
):
    code = payload.code.strip().upper()
    existing = await session.scalar(
        select(SubscriptionPlan)
        .where(SubscriptionPlan.code == code)
        .execution_options(ignore_tenant=True)
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Subscription plan code '{code}' already exists.",
        )

    plan = SubscriptionPlan(
        code=code,
        name=payload.name.strip(),
        max_students=payload.max_students,
        max_staff=payload.max_staff,
        annual_price_inr=payload.annual_price_inr,
        features_json=payload.features_json,
        is_active=payload.is_active,
    )
    session.add(plan)
    await session.flush()
    await session.refresh(plan)

    return SubscriptionPlanResponse(
        id=plan.id,
        code=plan.code,
        name=plan.name,
        max_students=plan.max_students,
        max_staff=plan.max_staff,
        annual_price_inr=plan.annual_price_inr,
        features_json=plan.features_json or {},
        is_active=plan.is_active,
        created_at=plan.created_at,
    )


@router.patch("/{plan_id}", response_model=SubscriptionPlanResponse)
async def update_subscription_plan(
    plan_id: uuid.UUID,
    payload: SubscriptionPlanUpdate,
    _super_admin: User = Depends(require_super_admin),
    session: AsyncSession = Depends(get_platform_db_session),
):
    plan = await session.scalar(
        select(SubscriptionPlan)
        .where(SubscriptionPlan.id == plan_id)
        .execution_options(ignore_tenant=True)
    )
    if not plan:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Subscription plan not found.",
        )

    if payload.code is not None:
        new_code = payload.code.strip().upper()
        if new_code != plan.code:
            dup = await session.scalar(
                select(SubscriptionPlan)
                .where(SubscriptionPlan.code == new_code, SubscriptionPlan.id != plan.id)
                .execution_options(ignore_tenant=True)
            )
            if dup:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Subscription plan code '{new_code}' already exists.",
                )
            plan.code = new_code

    if payload.name is not None:
        plan.name = payload.name.strip()
    if payload.max_students is not None:
        plan.max_students = payload.max_students
    if payload.max_staff is not None:
        plan.max_staff = payload.max_staff
    if payload.annual_price_inr is not None:
        plan.annual_price_inr = payload.annual_price_inr
    if payload.features_json is not None:
        plan.features_json = payload.features_json
    if payload.is_active is not None:
        plan.is_active = payload.is_active

    await session.flush()
    await session.refresh(plan)

    return SubscriptionPlanResponse(
        id=plan.id,
        code=plan.code,
        name=plan.name,
        max_students=plan.max_students,
        max_staff=plan.max_staff,
        annual_price_inr=plan.annual_price_inr,
        features_json=plan.features_json or {},
        is_active=plan.is_active,
        created_at=plan.created_at,
    )
