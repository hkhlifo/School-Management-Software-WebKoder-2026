import re
from typing import Optional
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.student_lifecycle import AdmissionNumberCounter, AdmissionNumberFormat
from app.models.tenant import Tenant
from app.services.tenant_sequence import next_tenant_sequence


class AdmissionNumberService:
    @staticmethod
    async def generate_admission_number(
        session: AsyncSession,
        school_id: str,
        academic_year_code: str,
        class_name: Optional[str] = None,
    ) -> str:
        # Load active format for school
        stmt = (
            select(AdmissionNumberFormat)
            .where(
                AdmissionNumberFormat.school_id == school_id,
                AdmissionNumberFormat.is_active == True,
            )
            .order_by(AdmissionNumberFormat.created_at.desc())
            .limit(1)
        )
        res = await session.execute(stmt)
        fmt = res.scalar_one_or_none()

        if not fmt:
            t_res = await session.execute(
                select(Tenant)
                .where((Tenant.school_id == school_id) | (Tenant.slug == school_id))
                .limit(1)
            )
            tenant_row = t_res.scalar_one_or_none()
            prefix_code = (
                tenant_row.admission_seq_prefix
                if tenant_row and tenant_row.admission_seq_prefix
                else "SCH"
            )
            prefix_template = f"{prefix_code}/{{YEAR}}/"
            width = 4
            reset_policy = "PER_ACADEMIC_YEAR"
            fmt_id = f"anf-{school_id}-default"[:64]
            await session.execute(
                text(
                    """
                    INSERT INTO admission_number_formats (
                        id, school_id, prefix_template, include_academic_year,
                        sequence_width, reset_policy, is_active, created_at, updated_at
                    ) VALUES (
                        :fid, :sid, :tpl, true, :width, :policy, true, NOW(), NOW()
                    )
                    ON CONFLICT (id) DO NOTHING
                    """
                ),
                {
                    "fid": fmt_id,
                    "sid": school_id,
                    "tpl": prefix_template,
                    "width": width,
                    "policy": reset_policy,
                },
            )
        else:
            prefix_template = fmt.prefix_template
            width = fmt.sequence_width
            reset_policy = fmt.reset_policy
            fmt_id = fmt.id

        scope_key = academic_year_code if reset_policy == "PER_ACADEMIC_YEAR" else "GLOBAL"

        legacy_floor_res = await session.execute(
            text(
                """
                SELECT COALESCE(MAX(next_sequence - 1), 0)
                FROM admission_number_counters
                WHERE school_id = :sid AND sequence_scope_key = :skey
                """
            ),
            {"sid": school_id, "skey": scope_key},
        )
        legacy_floor = int(legacy_floor_res.scalar() or 0)

        # Prefer TenantSequence scoped by tenant_id so each school starts at 0001 cleanly
        seq_val, _tenant = await next_tenant_sequence(
            session=session,
            school_id=school_id,
            sequence_type="ADMISSION",
            academic_year_label=scope_key,
            initial_floor=legacy_floor,
        )

        if seq_val > 0:
            assigned_seq = seq_val
        else:
            # Legacy fallback when school has no Tenant record
            counter_stmt = text("""
                INSERT INTO admission_number_counters (
                    id, school_id, format_config_id, sequence_scope_key, next_sequence, version
                ) VALUES (
                    'anc-' || SUBSTRING(MD5(:sid || :fid || :skey) FROM 1 FOR 16),
                    :sid, :fid, :skey, 2, 1
                )
                ON CONFLICT (school_id, format_config_id, sequence_scope_key)
                DO UPDATE SET 
                    next_sequence = admission_number_counters.next_sequence + 1,
                    version = admission_number_counters.version + 1
                RETURNING next_sequence - 1 AS assigned_seq;
            """)

            seq_res = await session.execute(
                counter_stmt,
                {"sid": school_id, "fid": fmt_id, "skey": scope_key},
            )
            assigned_seq = seq_res.scalar() or 1

        seq_str = str(assigned_seq).zfill(width)
        formatted = prefix_template.replace("{YEAR}", academic_year_code)
        if class_name:
            clean_class = re.sub(r"[^A-Za-z0-9]", "", class_name).upper()
            formatted = formatted.replace("{CLASS}", clean_class)
        else:
            formatted = formatted.replace("{CLASS}/", "").replace("{CLASS}", "")

        return f"{formatted}{seq_str}"
