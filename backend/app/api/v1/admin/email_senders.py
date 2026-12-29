"""School admin management of SES sending addresses (Component 03B)."""

from datetime import datetime
from functools import lru_cache
import os
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_roles
from app.db.session import get_db_session
from app.services.audit import record_audit_log
from app.services.ses_provider import SesSettings, SesUnavailableError, build_admin_clients, load_ses_settings
from app.services.ses_sender_service import (
    DnsTxtResolver,
    OfflineDnsResolver,
    PublicDnsResolver,
    SenderError,
    SenderService,
    SenderView,
    SesProvisioner,
)

router = APIRouter(prefix="/email-senders", tags=["Admin Email Senders"])
_require_school_admin = require_roles(["admin"])


class RegisterSenderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(min_length=1, max_length=150)
    from_email: EmailStr
    reply_to_email: EmailStr | None = None


class RegisterManagedSenderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(min_length=1, max_length=150)
    local_part: str = Field(min_length=1, max_length=40)


class ManagedOptionResponse(BaseModel):
    domain: str | None
    reply_to: str | None


class DnsRecordResponse(BaseModel):
    type: str
    name: str
    value: str


class SenderResponse(BaseModel):
    id: str
    display_name: str
    from_email: str
    reply_to_email: str | None
    status: str
    is_default: bool
    is_active: bool
    domain: str | None
    ses_verified: bool
    dkim_status: str | None
    ownership_verified: bool
    tenant_sending_status: str | None
    associated: bool
    readiness_checked_at: datetime | None
    dns_records: list[DnsRecordResponse]
    managed: bool = False


@lru_cache(maxsize=4)
def _provisioner_for(settings: SesSettings) -> SesProvisioner:
    ses_client, _ = build_admin_clients(settings)
    return SesProvisioner(settings, ses_client)


def get_ses_provisioner() -> SesProvisioner | None:
    """None when SES is disabled or misconfigured; register and sync then return 503."""
    try:
        settings = load_ses_settings(os.environ)
    except ValueError:
        return None
    return _provisioner_for(settings) if settings else None


def get_dns_resolver() -> DnsTxtResolver:
    """Live DNS when SES is enabled; otherwise offline, so ownership stays unproven."""
    return PublicDnsResolver() if os.environ.get("SES_ENABLED", "").strip() == "1" else OfflineDnsResolver()


def _response(view: SenderView) -> SenderResponse:
    return SenderResponse.model_validate(
        {**view.__dict__, "dns_records": [record.__dict__ for record in view.dns_records]}
    )


async def _run(
    response: Response,
    ctx: dict,
    session: AsyncSession,
    provisioner: SesProvisioner | None,
    resolver: DnsTxtResolver,
    operation,
    action: str | None = None,
):
    school = ctx.get("school_id")
    if not ctx.get("user_id") or not school or session.info.get("tenant_school_id") != school:
        raise HTTPException(403, "A school admin session is required.")
    response.headers["Cache-Control"] = "private, no-store"
    service = SenderService(
        session, school_id=school, user_id=ctx["user_id"], provisioner=provisioner, resolver=resolver
    )
    try:
        result = await operation(service)
        if action:
            await record_audit_log(
                session, ctx["user_id"], action, "SCHOOL_SENDER", result.id, school_id=school,
                details={"from_email": result.from_email, "status": result.status, "is_default": result.is_default},
            )
        await session.commit()
    except SenderError as exc:
        await session.rollback()
        raise HTTPException(exc.status_code, exc.detail) from None
    except SesUnavailableError:
        await session.rollback()
        raise HTTPException(503, "The email provider is temporarily unavailable.") from None
    return result


Admin = Annotated[dict, Depends(_require_school_admin)]
Session = Annotated[AsyncSession, Depends(get_db_session)]
Provisioner = Annotated[SesProvisioner | None, Depends(get_ses_provisioner)]
Resolver = Annotated[DnsTxtResolver, Depends(get_dns_resolver)]


@router.get("", response_model=list[SenderResponse])
async def list_senders(response: Response, ctx: Admin, session: Session, provisioner: Provisioner, resolver: Resolver):
    async def operation(service: SenderService):
        return [_response(view) for view in await service.list()]

    return await _run(response, ctx, session, provisioner, resolver, operation)


@router.post("", response_model=SenderResponse, status_code=201)
async def register_sender(
    body: RegisterSenderRequest, response: Response, ctx: Admin, session: Session,
    provisioner: Provisioner, resolver: Resolver,
):
    async def operation(service: SenderService):
        return _response(await service.register(body.display_name, body.from_email, body.reply_to_email))

    return await _run(response, ctx, session, provisioner, resolver, operation, "REGISTER_EMAIL_SENDER")


@router.get("/managed", response_model=ManagedOptionResponse)
async def get_managed_option(
    response: Response, ctx: Admin, session: Session, provisioner: Provisioner, resolver: Resolver
):
    """The WebKoder address this school can use when it has no domain of its own."""
    async def operation(service: SenderService):
        domain, reply_to = await service.managed_option()
        return ManagedOptionResponse(domain=domain, reply_to=reply_to)

    return await _run(response, ctx, session, provisioner, resolver, operation)


@router.post("/managed", response_model=SenderResponse, status_code=201)
async def register_managed_sender(
    body: RegisterManagedSenderRequest, response: Response, ctx: Admin, session: Session,
    provisioner: Provisioner, resolver: Resolver,
):
    async def operation(service: SenderService):
        return _response(await service.register_managed(body.display_name, body.local_part))

    return await _run(response, ctx, session, provisioner, resolver, operation, "REGISTER_MANAGED_EMAIL_SENDER")


@router.post("/{sender_id}/sync", response_model=SenderResponse)
async def sync_sender(
    sender_id: str, response: Response, ctx: Admin, session: Session, provisioner: Provisioner, resolver: Resolver
):
    async def operation(service: SenderService):
        return _response(await service.sync(sender_id))

    return await _run(response, ctx, session, provisioner, resolver, operation)


@router.post("/{sender_id}/default", response_model=SenderResponse)
async def set_default_sender(
    sender_id: str, response: Response, ctx: Admin, session: Session, provisioner: Provisioner, resolver: Resolver
):
    async def operation(service: SenderService):
        return _response(await service.set_default(sender_id))

    return await _run(response, ctx, session, provisioner, resolver, operation, "SET_DEFAULT_EMAIL_SENDER")


@router.post("/{sender_id}/revoke", response_model=SenderResponse)
async def revoke_sender(
    sender_id: str, response: Response, ctx: Admin, session: Session, provisioner: Provisioner, resolver: Resolver
):
    async def operation(service: SenderService):
        return _response(await service.revoke(sender_id))

    return await _run(response, ctx, session, provisioner, resolver, operation, "REVOKE_EMAIL_SENDER")
