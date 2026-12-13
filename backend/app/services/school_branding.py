from typing import Any, Dict, Optional
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant_context import ALLOWED_OPERATIONAL_TENANT_STATUSES
from app.models.school import School
from app.models.tenant import Tenant

PUBLIC_BRANDING_FIELDS = (
    "name",
    "school_code",
    "logo_url",
    "primary_color_hex",
)


def sanitize_public_branding(data: Dict[str, Any]) -> Dict[str, Any]:
    """Project strictly public branding fields (name, code, logo, theme) with zero leaks."""
    return {field: data[field] for field in PUBLIC_BRANDING_FIELDS if field in data}


def serialize_school_profile(
    tenant: Optional[Tenant],
    school: Optional[School],
    school_id: str,
) -> Dict[str, Any]:
    return {
        "tenant_id": str(tenant.id) if tenant else None,
        "school_id": school_id,
        "name": tenant.name if tenant else (school.name if school else "WebKoder School ERP Software"),
        "school_code": tenant.school_code if tenant else (school.code if school else "SCH"),
        "slug": tenant.slug if tenant else school_id,
        "logo_url": tenant.logo_url if tenant else None,
        "primary_color_hex": tenant.primary_color_hex if tenant else None,
        "affiliation_board": tenant.affiliation_board if tenant else "CBSE",
        "affiliation_number": tenant.affiliation_number if tenant else None,
        "udise_code": tenant.udise_code if tenant else None,
        "address_line": tenant.address_line if tenant else None,
        "city": tenant.city if tenant else None,
        "state": tenant.state if tenant else (school.state if school else None),
        "pincode": tenant.pincode if tenant else None,
        "contact_phone": tenant.contact_phone if tenant else None,
        "contact_email": tenant.contact_email if tenant else None,
        "school_pan": tenant.school_pan if tenant else None,
        "school_gstin": tenant.school_gstin if tenant else None,
        "section_80c_registration_no": tenant.section_80c_registration_no if tenant else None,
    }


async def get_school_profile(session: AsyncSession, school_id: str) -> Dict[str, Any]:
    tenant = await session.scalar(
        select(Tenant)
        .where(Tenant.school_id == school_id)
        .execution_options(ignore_tenant=True)
    )
    school = await session.get(School, school_id) if tenant is None else None
    return serialize_school_profile(tenant, school, school_id)


async def get_public_school_branding(
    session: AsyncSession, code_or_slug: str
) -> Optional[Dict[str, Any]]:
    raw = (code_or_slug or "").strip()
    if not raw:
        return None
    matches_code = func.upper(Tenant.school_code) == raw.upper()
    tenant = await session.scalar(
        select(Tenant)
        .where(matches_code | (func.lower(Tenant.slug) == raw.lower()))
        .order_by(matches_code.desc())
        .limit(1)
        .execution_options(ignore_tenant=True)
    )
    if tenant is None:
        return None

    # Treat any non-operational school (SUSPENDED, ARCHIVED, DEBOARDED, ONBOARDING, etc.)
    # identically to not-found on unauthenticated branding lookups.
    if (tenant.status or "").upper() not in ALLOWED_OPERATIONAL_TENANT_STATUSES:
        return None

    return sanitize_public_branding(
        {
            "name": tenant.name,
            "school_code": tenant.school_code,
            "logo_url": tenant.logo_url,
            "primary_color_hex": tenant.primary_color_hex,
        }
    )
