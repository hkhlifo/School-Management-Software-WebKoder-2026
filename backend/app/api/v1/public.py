import asyncio
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import get_cached, set_cached
from app.core.client_ip import get_client_ip
from app.db.session import get_login_db_session
from app.services.school_branding import (
    get_public_school_branding,
    sanitize_public_branding,
)
from app.services.student_rate_limit import StudentRateLimitService

router = APIRouter(prefix="/public", tags=["Public School Branding"])

CACHE_CONTROL_PUBLIC_300 = "public, max-age=300"
_NOT_FOUND_MIN_LATENCY_SECONDS = 0.015


@router.get("/schools/{code_or_slug}")
async def get_public_school_by_code_or_slug(
    code_or_slug: str,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_login_db_session),
):
    """
    Unauthenticated login-screen branding lookup returning ONLY non-sensitive public metadata.
    Enforces dual IP-based rate limiting and Cloudflare-friendly Cache-Control.
    """
    client_ip = get_client_ip(request)

    await StudentRateLimitService.enforce_and_increment(
        "SCHOOL_LOOKUP_OK",
        ip=client_ip,
        message="Too many school lookup requests. Please try again later.",
    )
    await StudentRateLimitService.enforce_check(
        "SCHOOL_LOOKUP_NOT_FOUND",
        ip=client_ip,
        message="Too many invalid school code lookups. Please try again later.",
    )

    started_at = time.monotonic()
    cache_key = f"public:branding:{code_or_slug.strip().lower()}"
    branding = await get_cached(cache_key)
    if branding is None:
        branding = await get_public_school_branding(session, code_or_slug)
        if branding is None:
            await StudentRateLimitService.record("SCHOOL_LOOKUP_NOT_FOUND", ip=client_ip)
            elapsed = time.monotonic() - started_at
            if elapsed < _NOT_FOUND_MIN_LATENCY_SECONDS:
                await asyncio.sleep(_NOT_FOUND_MIN_LATENCY_SECONDS - elapsed)
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="School not found.",
            )
        branding = sanitize_public_branding(branding)
        await set_cached(cache_key, branding, ttl_seconds=300)
    else:
        branding = sanitize_public_branding(branding)

    response.headers["Cache-Control"] = CACHE_CONTROL_PUBLIC_300
    return branding
