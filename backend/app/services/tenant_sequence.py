from datetime import datetime, timezone
from typing import Optional, Tuple
import uuid
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tenant import Tenant


async def next_tenant_sequence(
    session: AsyncSession,
    school_id: str,
    sequence_type: str,
    academic_year_label: str = "GLOBAL",
    initial_floor: int = 0,
) -> Tuple[int, Optional[Tenant]]:
    """
    Atomically increments a per-tenant, per-academic-year counter row in tenant_sequences.
    PostgreSQL ON CONFLICT DO UPDATE acquires a row-level lock and starts each tenant at 1
    (or initial_floor + 1 when legacy pre-migration counters already exist).
    Returns (0, None) only when no Tenant row exists for school_id.
    """
    tenant = await session.scalar(
        select(Tenant)
        .where(Tenant.school_id == school_id)
        .execution_options(ignore_tenant=True)
    )
    if tenant is None:
        return 0, None

    seq_type_norm = sequence_type.strip().upper()[:32]
    ay_label_norm = (academic_year_label or "GLOBAL").strip()[:32]
    floor_val = max(0, int(initial_floor))

    res = await session.execute(
        text(
            """
            INSERT INTO tenant_sequences (
                tenant_id, sequence_type, academic_year_label, current_value, created_at, updated_at
            ) VALUES (
                :tid, :seq_type, :ay_label, :seed_val, NOW(), NOW()
            )
            ON CONFLICT (tenant_id, sequence_type, academic_year_label)
            DO UPDATE SET
                current_value = GREATEST(tenant_sequences.current_value, :floor_val) + 1,
                updated_at = NOW()
            RETURNING current_value;
            """
        ),
        {
            "tid": tenant.id,
            "seq_type": seq_type_norm,
            "ay_label": ay_label_norm,
            "seed_val": floor_val + 1,
            "floor_val": floor_val,
        },
    )
    assigned = int(res.scalar() or 1)
    return assigned, tenant


async def next_fee_receipt_number(
    session: AsyncSession,
    school_id: str,
    academic_year_label: Optional[str] = None,
) -> str:
    """
    Generates an isolated, gap-resistant sequential receipt number scoped by tenant_id
    using tenant.receipt_seq_prefix (e.g. RCP-2026-0001).
    """
    now_utc = datetime.now(timezone.utc)
    year_label = (academic_year_label or str(now_utc.year)).strip()[:32]
    seq_val, tenant = await next_tenant_sequence(
        session=session,
        school_id=school_id,
        sequence_type="FEE_RECEIPT",
        academic_year_label=year_label,
    )
    if tenant is not None and seq_val > 0:
        prefix = (tenant.receipt_seq_prefix or "REC").strip().upper()
        return f"{prefix}-{year_label}-{seq_val:04d}"

    return f"REC-{now_utc.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
