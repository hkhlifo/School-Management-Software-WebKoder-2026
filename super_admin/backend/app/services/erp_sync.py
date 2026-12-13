from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import uuid

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.erp_bridge import get_erp_tx
from app.models import School, SchoolAdminCredential

_STATUS_MAP: dict[str, tuple[bool, str, str]] = {
    "ACTIVE": (True, "ACTIVE", "ACTIVE"),
    "SUSPENDED": (False, "SUSPENDED", "SUSPENDED"),
    "DEBOARDED": (False, "ARCHIVED", "SUSPENDED"),
}

_DEFAULT_CLASSES: list[tuple[int, str, str]] = [
    (1, "Class 1", "ct-primary"),
    (2, "Class 2", "ct-primary"),
    (3, "Class 3", "ct-primary"),
    (4, "Class 4", "ct-primary"),
    (5, "Class 5", "ct-primary"),
    (6, "Class 6", "ct-middle"),
    (7, "Class 7", "ct-middle"),
    (8, "Class 8", "ct-middle"),
    (9, "Class 9", "ct-secondary"),
    (10, "Class 10", "ct-secondary"),
]

_DEFAULT_FEE_CATEGORIES: list[tuple[str, str, str]] = [
    ("TUITION", "Tuition Fees", "Core academic tuition charges"),
    ("TRANSPORT", "Transport Fees", "School bus and transport charges"),
    ("EXAM", "Examination Fees", "Term and board examination fees"),
]


def derive_erp_school_id(school_id: uuid.UUID) -> str:
    return f"sch-{school_id.hex[:12]}"


def derive_erp_user_id(admin_id: uuid.UUID) -> str:
    return f"usr-{admin_id.hex[:16]}"


def _map_status(status_str: str) -> tuple[bool, str, str]:
    return _STATUS_MAP.get(status_str.upper(), (False, "SUSPENDED", "SUSPENDED"))


_SCHOOLS_OPTIONAL_COLUMNS: tuple[str, ...] = ("board", "city", "email", "phone")


async def _get_schools_optional_columns(erp_session: AsyncSession) -> set[str]:
    """Return which optional historical columns exist on sms_db.schools."""
    res = await erp_session.execute(
        text(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = 'schools'
              AND column_name IN ('board', 'city', 'email', 'phone')
            """
        )
    )
    return {row[0] for row in res.all()}


async def _ensure_default_plan_id(erp_session: AsyncSession) -> uuid.UUID:
    plan_id = uuid.uuid4()
    now = datetime.now(timezone.utc)
    features = json.dumps(
        {
            "pos_cashier": True,
            "parent_portal": True,
            "student_portal": True,
            "analytics": True,
        }
    )
    await erp_session.execute(
        text(
            """
            INSERT INTO subscription_plans (
                id, code, name, max_students, max_staff,
                annual_price_inr, features_json, is_active, created_at, updated_at
            )
            VALUES (
                :id, 'STANDARD', 'Standard Plan', 1500, 150,
                36000.00, CAST(:features AS jsonb), TRUE, :now, :now
            )
            ON CONFLICT (code) DO NOTHING
            """
        ),
        {"id": plan_id, "features": features, "now": now},
    )
    res = await erp_session.execute(
        text("SELECT id FROM subscription_plans WHERE code = 'STANDARD' LIMIT 1")
    )
    return res.scalar_one()


async def _seed_baseline_school_data(
    erp_session: AsyncSession,
    school_uuid: uuid.UUID,
    erp_school_id: str,
    now: datetime,
) -> None:
    resolved_class_type_ids: dict[str, str] = {}
    for ct_id, ct_name, ct_code, ct_cat in [
        ("ct-primary", "Primary Wing", "PRI", "PRIMARY"),
        ("ct-middle", "Middle Wing", "MID", "MIDDLE"),
        ("ct-secondary", "Secondary Wing", "SEC", "SECONDARY"),
    ]:
        await erp_session.execute(
            text(
                """
                INSERT INTO class_types (id, name, code, category, created_at, updated_at)
                VALUES (:id, :name, :code, :category, :now, :now)
                ON CONFLICT (code) DO NOTHING
                """
            ),
            {"id": ct_id, "name": ct_name, "code": ct_code, "category": ct_cat, "now": now},
        )
        ct_res = await erp_session.execute(
            text("SELECT id FROM class_types WHERE code = :code LIMIT 1"),
            {"code": ct_code},
        )
        resolved_class_type_ids[ct_id] = ct_res.scalar_one()

    for order_idx, cls_name, ct_id in _DEFAULT_CLASSES:
        await erp_session.execute(
            text(
                """
                INSERT INTO classes (
                    id, school_id, class_type_id, name, order_index,
                    has_streams, status, is_active, version, created_at, updated_at
                )
                VALUES (
                    :id, :school_id, :class_type_id, :name, :order_index,
                    FALSE, 'ACTIVE', TRUE, 1, :now, :now
                )
                ON CONFLICT DO NOTHING
                """
            ),
            {
                "id": f"cls-{school_uuid.hex[:8]}-{order_idx:02d}",
                "school_id": erp_school_id,
                "class_type_id": resolved_class_type_ids[ct_id],
                "name": cls_name,
                "order_index": order_idx,
                "now": now,
            },
        )

    for code, name, desc in _DEFAULT_FEE_CATEGORIES:
        await erp_session.execute(
            text(
                """
                INSERT INTO fee_categories (
                    id, tenant_id, name, code, description, is_active, created_at, updated_at
                )
                VALUES (
                    :id, :tenant_id, :name, :code, :description, TRUE, :now, :now
                )
                ON CONFLICT DO NOTHING
                """
            ),
            {
                "id": f"fc-{school_uuid.hex[:8]}-{code.lower()}",
                "tenant_id": erp_school_id,
                "name": name,
                "code": code,
                "description": desc,
                "now": now,
            },
        )

    existing_anf = (
        await erp_session.execute(
            text(
                "SELECT id FROM admission_number_formats WHERE school_id = :sid LIMIT 1"
            ),
            {"sid": erp_school_id},
        )
    ).scalar_one_or_none()
    if existing_anf is None:
        anf_id = f"anf-{school_uuid.hex[:10]}"
        await erp_session.execute(
            text(
                """
                INSERT INTO admission_number_formats (
                    id, school_id, prefix_template, include_academic_year,
                    sequence_width, reset_policy, effective_from, is_active,
                    created_at, updated_at
                )
                VALUES (
                    :id, :school_id, 'ADM/{YEAR}/', TRUE,
                    4, 'PER_ACADEMIC_YEAR', :today, TRUE,
                    :now, :now
                )
                """
            ),
            {
                "id": anf_id,
                "school_id": erp_school_id,
                "today": now.date(),
                "now": now,
            },
        )
        await erp_session.execute(
            text(
                """
                INSERT INTO admission_number_counters (
                    id, school_id, format_config_id, sequence_scope_key,
                    next_sequence, version, created_at, updated_at
                )
                VALUES (
                    :id, :school_id, :fmt_id, 'GLOBAL',
                    1, 1, :now, :now
                )
                ON CONFLICT (school_id, format_config_id, sequence_scope_key) DO NOTHING
                """
            ),
            {
                "id": f"anc-{school_uuid.hex[:10]}",
                "school_id": erp_school_id,
                "fmt_id": anf_id,
                "now": now,
            },
        )


async def _protected_school(session: AsyncSession, school_id: uuid.UUID) -> bool:
    # Check the deletion audit after waiting for any in-flight ERP purge.
    state = await session.scalar(text(
        "SELECT status FROM tenants WHERE id = :id OR school_id = :sid FOR UPDATE"
    ), {"id": school_id, "sid": derive_erp_school_id(school_id)})
    if state:
        return state == "ARCHIVED"
    return bool(await session.scalar(text(
        "SELECT EXISTS (SELECT FROM audit_logs WHERE action = 'SUPER_ADMIN_DELETED_TENANT' "
        "AND target_type = 'tenant' AND target_id = :id)"
    ), {"id": str(school_id)}))


async def sync_onboard_school_to_erp(
    school: School,
    admin_cred: SchoolAdminCredential | None,
) -> None:
    """Provision or upsert a school, tenant, initial admin user, and baseline data in sms_db."""
    erp_school_id = derive_erp_school_id(school.id)
    now = datetime.now(timezone.utc)
    is_active, tenant_status, account_status = _map_status(school.status)
    school_code_upper = school.school_code.strip().upper()
    slug = school.school_code.strip().lower()
    district = (school.city or "").strip() or "Headquarters"
    contact_email = (
        school.contact_email
        or (admin_cred.admin_email if admin_cred else "")
        or f"admin@{slug}.webkoder.in"
    ).strip().lower()
    contact_phone = (school.contact_phone or "").strip() or "0000000000"
    expires_at = (
        datetime.combine(school.due_date, datetime.min.time(), tzinfo=timezone.utc)
        if school.due_date
        else now + timedelta(days=365)
    )

    async with get_erp_tx() as erp_session:
        if await _protected_school(erp_session, school.id):
            return
        plan_id = await _ensure_default_plan_id(erp_session)
        optional_cols = await _get_schools_optional_columns(erp_session)

        school_params: dict[str, object] = {
            "id": erp_school_id,
            "name": school.name,
            "code": school_code_upper,
            "district": district,
            "is_active": is_active,
            "now": now,
        }
        optional_values: dict[str, object] = {
            "board": (school.board or "").strip() or "CBSE",
            "city": (school.city or "").strip() or district,
            "email": contact_email,
            "phone": contact_phone,
        }
        present_optional = [col for col in _SCHOOLS_OPTIONAL_COLUMNS if col in optional_cols]

        insert_cols = ["id", "name", "code", *present_optional, "state", "district", "is_active", "created_at", "updated_at"]
        value_exprs = [":id", ":name", ":code", *(f":{col}" for col in present_optional), "'Karnataka'", ":district", ":is_active", ":now", ":now"]
        update_exprs = [
            "name = EXCLUDED.name",
            "code = EXCLUDED.code",
            *(f"{col} = EXCLUDED.{col}" for col in present_optional),
            "state = EXCLUDED.state",
            "district = EXCLUDED.district",
            "is_active = EXCLUDED.is_active",
            "updated_at = EXCLUDED.updated_at",
        ]
        for col in present_optional:
            school_params[col] = optional_values[col]

        await erp_session.execute(
            text(
                f"""
                INSERT INTO schools (
                    {", ".join(insert_cols)}
                )
                VALUES (
                    {", ".join(value_exprs)}
                )
                ON CONFLICT (id) DO UPDATE SET
                    {", ".join(update_exprs)}
                """
            ),
            school_params,
        )

        await erp_session.execute(
            text(
                """
                INSERT INTO tenants (
                    id, school_code, slug, name, school_id,
                    affiliation_board, city, state, contact_email, contact_phone,
                    plan_id, status, subscription_starts_at, subscription_expires_at,
                    grace_period_days, suspension_reason,
                    admission_seq_prefix, receipt_seq_prefix,
                    current_student_count, current_staff_count,
                    created_at, updated_at
                )
                VALUES (
                    :id, :school_code, :slug, :name, :school_id,
                    :board, :city, 'Karnataka', :contact_email, :contact_phone,
                    :plan_id, :status, :starts_at, :expires_at,
                    7, :suspension_reason,
                    'ADM', 'RCP',
                    0, 0,
                    :now, :now
                )
                ON CONFLICT (id) DO UPDATE SET
                    school_code = EXCLUDED.school_code,
                    slug = EXCLUDED.slug,
                    name = EXCLUDED.name,
                    affiliation_board = EXCLUDED.affiliation_board,
                    city = EXCLUDED.city,
                    contact_email = EXCLUDED.contact_email,
                    contact_phone = EXCLUDED.contact_phone,
                    status = EXCLUDED.status,
                    suspension_reason = EXCLUDED.suspension_reason,
                    subscription_expires_at = EXCLUDED.subscription_expires_at,
                    updated_at = EXCLUDED.updated_at
                """
            ),
            {
                "id": school.id,
                "school_code": school_code_upper,
                "slug": slug,
                "name": school.name,
                "school_id": erp_school_id,
                "board": school.board,
                "city": school.city,
                "contact_email": contact_email,
                "contact_phone": contact_phone,
                "plan_id": plan_id,
                "status": tenant_status,
                "starts_at": now,
                "expires_at": expires_at,
                "suspension_reason": school.suspension_reason,
                "now": now,
            },
        )

        if admin_cred is not None:
            erp_user_id = derive_erp_user_id(admin_cred.id)
            norm_email = admin_cred.admin_email.strip().lower()
            user_active = is_active and admin_cred.is_active
            user_acct_status = "ACTIVE" if user_active else "SUSPENDED"
            await erp_session.execute(
                text(
                    """
                    INSERT INTO users (
                        id, school_id, user_type, name, email,
                        normalized_email, username, password_hash,
                        is_active, must_change_password, account_status,
                        credential_version, created_at, updated_at
                    )
                    VALUES (
                        :id, :school_id, 'admin', :name, :email,
                        :normalized_email, :username, :password_hash,
                        :is_active, :must_change_password, :account_status,
                        1, :now, :now
                    )
                    ON CONFLICT (id) DO UPDATE SET
                        name = EXCLUDED.name,
                        email = EXCLUDED.email,
                        normalized_email = EXCLUDED.normalized_email,
                        username = EXCLUDED.username,
                        is_active = EXCLUDED.is_active,
                        account_status = EXCLUDED.account_status,
                        updated_at = EXCLUDED.updated_at
                    """
                ),
                {
                    "id": erp_user_id,
                    "school_id": erp_school_id,
                    "name": admin_cred.admin_name,
                    "email": norm_email,
                    "normalized_email": norm_email,
                    "username": norm_email[:64],
                    "password_hash": admin_cred.password_hash,
                    "is_active": user_active,
                    "must_change_password": admin_cred.must_change_password,
                    "account_status": user_acct_status,
                    "now": now,
                },
            )

        await _seed_baseline_school_data(erp_session, school.id, erp_school_id, now)


async def sync_rescue_credentials_to_erp(
    school: School,
    admin_cred: SchoolAdminCredential,
) -> None:
    """Sync rescued School Admin credentials into sms_db.users while preserving suspension state."""
    erp_school_id = derive_erp_school_id(school.id)
    erp_user_id = derive_erp_user_id(admin_cred.id)
    norm_email = admin_cred.admin_email.strip().lower()
    now = datetime.now(timezone.utc)

    # Respect school status when setting user active state
    is_school_active = (school.status or "").upper() == "ACTIVE"
    user_active = is_school_active and bool(admin_cred.is_active)
    user_acct_status = "ACTIVE" if user_active else "SUSPENDED"

    async with get_erp_tx() as erp_session:
        if await _protected_school(erp_session, school.id):
            raise HTTPException(409, "Manage this protected school in ERP Super Admin.")
        await erp_session.execute(
            text(
                """
                UPDATE users
                SET
                    name = :name,
                    email = :email,
                    normalized_email = :normalized_email,
                    username = :username,
                    password_hash = :password_hash,
                    must_change_password = TRUE,
                    is_active = :is_active,
                    account_status = :account_status,
                    credential_version = COALESCE(credential_version, 1) + 1,
                    updated_at = :now
                WHERE id = :erp_user_id
                   OR (school_id = :erp_school_id AND user_type = 'admin')
                """
            ),
            {
                "name": admin_cred.admin_name,
                "email": norm_email,
                "normalized_email": norm_email,
                "username": norm_email[:64],
                "password_hash": admin_cred.password_hash,
                "is_active": user_active,
                "account_status": user_acct_status,
                "erp_user_id": erp_user_id,
                "erp_school_id": erp_school_id,
                "now": now,
            },
        )


async def sync_school_status_to_erp(school: School) -> None:
    """Sync school ACTIVE / SUSPENDED / DEBOARDED lifecycle status to sms_db."""
    erp_school_id = derive_erp_school_id(school.id)
    is_active, tenant_status, account_status = _map_status(school.status)
    reason = None if school.status.upper() == "ACTIVE" else school.suspension_reason
    now = datetime.now(timezone.utc)

    async with get_erp_tx() as erp_session:
        if await _protected_school(erp_session, school.id):
            raise HTTPException(409, "Manage this protected school in ERP Super Admin.")
        await erp_session.execute(
            text(
                """
                UPDATE schools
                SET is_active = :is_active, updated_at = :now
                WHERE id = :erp_school_id
                """
            ),
            {"is_active": is_active, "erp_school_id": erp_school_id, "now": now},
        )
        await erp_session.execute(
            text(
                """
                UPDATE tenants
                SET status = :status, suspension_reason = :reason, updated_at = :now
                WHERE id = :tenant_id OR school_id = :erp_school_id
                """
            ),
            {
                "status": tenant_status,
                "reason": reason,
                "tenant_id": school.id,
                "erp_school_id": erp_school_id,
                "now": now,
            },
        )
        await erp_session.execute(
            text(
                """
                UPDATE users
                SET is_active = :is_active, account_status = :account_status, updated_at = :now
                WHERE school_id = :erp_school_id AND user_type = 'admin'
                """
            ),
            {
                "is_active": is_active,
                "account_status": account_status,
                "erp_school_id": erp_school_id,
                "now": now,
            },
        )


async def backfill_existing_schools_to_erp(sa_session: AsyncSession) -> int:
    """Idempotently sync all existing super_admin_db schools into sms_db."""
    schools = (
        await sa_session.execute(
            select(School).options(selectinload(School.admin_credential))
        )
    ).scalars().all()
    for school in schools:
        await sync_onboard_school_to_erp(school, school.admin_credential)
    return len(schools)
