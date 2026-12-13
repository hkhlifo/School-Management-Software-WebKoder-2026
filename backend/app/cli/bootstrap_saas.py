"""
Production Super-Admin Bootstrap CLI & Default Subscription Plans Seeder (Gate MT-8).

Usage:
    SUPER_ADMIN_EMAIL=owner@example.com SUPER_ADMIN_INITIAL_PASSWORD=... python -m app.cli.bootstrap_saas
"""
from __future__ import annotations

import asyncio
from decimal import Decimal
import json
import os
import sys
from typing import Any, Dict, List, Optional
import uuid

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant_context import bind_tenant_context, reset_tenant_context
from app.db.runtime_security import resolve_migration_database_url
from app.models.audit import AuditLog
from app.models.tenant import SubscriptionPlan
from app.models.user import User
from app.services.credential import CredentialService


DEFAULT_SUBSCRIPTION_PLANS: List[Dict[str, Any]] = [
    {
        "code": "STARTER_500",
        "name": "Starter 500",
        "max_students": 500,
        "max_staff": 50,
        "annual_price_inr": Decimal("24000.00"),
        "features_json": {
            "pos_cashier": True,
            "parent_portal": True,
            "student_portal": True,
            "analytics": False,
            "custom_domain": False,
        },
    },
    {
        "code": "PRO_1500",
        "name": "Pro 1500",
        "max_students": 1500,
        "max_staff": 150,
        "annual_price_inr": Decimal("54000.00"),
        "features_json": {
            "pos_cashier": True,
            "parent_portal": True,
            "student_portal": True,
            "analytics": True,
            "custom_domain": False,
        },
    },
    {
        "code": "ENTERPRISE_UNLIMITED",
        "name": "Enterprise Unlimited",
        "max_students": 100000,
        "max_staff": 10000,
        "annual_price_inr": Decimal("120000.00"),
        "features_json": {
            "pos_cashier": True,
            "parent_portal": True,
            "student_portal": True,
            "analytics": True,
            "custom_domain": True,
            "dedicated_support": True,
        },
    },
]


def _validate_bootstrap_inputs(
    super_admin_email: Optional[str],
    super_admin_password: Optional[str],
) -> tuple[str, str]:
    email = (super_admin_email if super_admin_email is not None else os.getenv("SUPER_ADMIN_EMAIL", "")).strip()
    password = super_admin_password if super_admin_password is not None else os.getenv("SUPER_ADMIN_INITIAL_PASSWORD", "")

    if not email or "@" not in email or "." not in email.split("@")[-1]:
        raise ValueError("SUPER_ADMIN_EMAIL environment variable must be a valid email address.")
    if not password or len(password) < 12:
        raise ValueError("SUPER_ADMIN_INITIAL_PASSWORD must be provided and at least 12 characters long.")

    return email, password


async def bootstrap_saas(
    session: AsyncSession,
    *,
    super_admin_email: Optional[str] = None,
    super_admin_password: Optional[str] = None,
    super_admin_name: str = "Platform Owner",
) -> Dict[str, Any]:
    """
    Idempotently seed default SaaS SubscriptionPlans and the Platform Super-Admin user.
    Safe to run repeatedly on deployments without raising duplicate-key errors.
    """
    email, password = _validate_bootstrap_inputs(super_admin_email, super_admin_password)
    normalized_email = email.lower()

    tokens = bind_tenant_context(None, None)
    try:
        plans_created: List[str] = []
        plans_existing: List[str] = []

        for plan_spec in DEFAULT_SUBSCRIPTION_PLANS:
            existing_plan = await session.scalar(
                select(SubscriptionPlan)
                .where(SubscriptionPlan.code == plan_spec["code"])
                .execution_options(ignore_tenant=True)
                .limit(1)
            )
            if existing_plan is not None:
                plans_existing.append(plan_spec["code"])
                continue

            plan = SubscriptionPlan(
                id=uuid.uuid4(),
                code=plan_spec["code"],
                name=plan_spec["name"],
                max_students=plan_spec["max_students"],
                max_staff=plan_spec["max_staff"],
                annual_price_inr=plan_spec["annual_price_inr"],
                features_json=dict(plan_spec["features_json"]),
                is_active=True,
            )
            session.add(plan)
            plans_created.append(plan_spec["code"])

        existing_admin = await session.scalar(
            select(User)
            .where(
                User.user_type == "super_admin",
                User.school_id.is_(None),
                or_(
                    User.normalized_email == normalized_email,
                    User.email == email,
                ),
            )
            .execution_options(ignore_tenant=True)
            .limit(1)
        )

        super_admin_created = False
        audit_logged = False

        if existing_admin is not None:
            sa_user = existing_admin
            sa_user.password_hash = CredentialService.hash_password(password)
            sa_user.name = super_admin_name.strip() or "Platform Owner"
            sa_user.is_active = True
            sa_user.account_status = "ACTIVE"
        else:
            sa_user = User(
                id=f"usr-sa-{uuid.uuid4().hex[:12]}",
                school_id=None,
                user_type="super_admin",
                name=super_admin_name.strip() or "Platform Owner",
                email=email,
                normalized_email=normalized_email,
                username=normalized_email,
                password_hash=CredentialService.hash_password(password),
                is_active=True,
                must_change_password=False,
                account_status="ACTIVE",
                credential_version=1,
            )
            session.add(sa_user)
            await session.flush()

            session.add(
                AuditLog(
                    school_id=None,
                    actor_user_id=sa_user.id,
                    action="PLATFORM_BOOTSTRAPPED",
                    target_type="platform",
                    target_id=sa_user.id,
                    details=json.dumps(
                        {
                            "super_admin_email": email,
                            "plans_seeded": plans_created,
                            "plans_existing": plans_existing,
                        }
                    ),
                )
            )
            super_admin_created = True
            audit_logged = True

        await session.flush()
        return {
            "plans_created": plans_created,
            "plans_existing": plans_existing,
            "super_admin_created": super_admin_created,
            "super_admin_user_id": sa_user.id,
            "super_admin_email": sa_user.email,
            "audit_logged": audit_logged,
        }
    finally:
        reset_tenant_context(tokens)


async def run_bootstrap_cli() -> Dict[str, Any]:
    """Execute bootstrap_saas inside a transactional async DB session."""
    os.environ["DATABASE_URL"] = resolve_migration_database_url()
    from app.db.session import AsyncSessionLocal, apply_pg_tenant_gucs

    async with AsyncSessionLocal() as session:
        async with session.begin():
            await apply_pg_tenant_gucs(session, None, None, bypass_rls=True)
            result = await bootstrap_saas(session)
        return result


def main() -> int:
    try:
        summary = asyncio.run(run_bootstrap_cli())
        print(json.dumps({key: value for key, value in summary.items() if key != "super_admin_email"}, indent=2))
        return 0
    except Exception as exc:
        print(f"Bootstrap failed ({type(exc).__name__}).", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
