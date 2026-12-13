"""Opt in a parent browser installation to the local push simulation."""

import os
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Response
from pydantic import BaseModel, ConfigDict, StrictBool, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.parent.deps import require_parent
from app.db.principal_sessions import principal_routing_enabled
from app.db.session import get_db_session
from app.services.email_delivery_provider import validate_provider_database
from app.services.push_notifications import register_push_device, revoke_push_device


router = APIRouter(prefix="/push-devices", tags=["Parent Push Devices"])


class PushDeviceEnrollment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: Annotated[str, StringConstraints(min_length=1, max_length=4096, pattern=r"^[!-~]+$")]
    consent: StrictBool


class PushDeviceRegistration(BaseModel):
    id: str


async def _simulation_parent(
    parent: Annotated[dict, Depends(require_parent)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> tuple[str, str]:
    if (
        os.getenv("NOTIFICATION_SCHEDULER_ENABLED") != "1"
        or os.getenv("NOTIFICATION_PUSH_SIMULATION_ENABLED") != "1"
        or os.getenv("ENVIRONMENT", "").strip().lower() not in {"dev", "development", "local", "test", "testing"}
        or principal_routing_enabled()
    ):
        raise HTTPException(404, "Push registration is unavailable")
    if parent.get("role") != "parent" or not parent.get("school_id") or not parent.get("user_id"):
        raise HTTPException(403, "A school parent account is required")
    try:
        await validate_provider_database(session, os.getenv("NOTIFICATION_SIMULATION_DATABASE", ""))
    except RuntimeError:
        raise HTTPException(404, "Push registration is unavailable") from None
    return parent["school_id"], parent["user_id"]


@router.post("", response_model=PushDeviceRegistration)
async def enroll(
    payload: PushDeviceEnrollment,
    owner: Annotated[tuple[str, str], Depends(_simulation_parent)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> PushDeviceRegistration:
    if not payload.consent:
        raise HTTPException(400, "Push consent is required")
    device_id = await register_push_device(session, *owner, payload.token)
    if device_id is None:
        raise HTTPException(409, "Use a new device token or revoke its existing registration")
    await session.commit()
    return PushDeviceRegistration(id=device_id)


@router.delete("/{device_id}", status_code=204)
async def revoke(
    device_id: Annotated[str, Path(pattern="^[0-9a-f]{32}$")],
    owner: Annotated[tuple[str, str], Depends(_simulation_parent)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Response:
    await revoke_push_device(session, *owner, device_id)
    await session.commit()
    return Response(status_code=204)
