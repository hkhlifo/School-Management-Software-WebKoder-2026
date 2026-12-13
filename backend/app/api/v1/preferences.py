from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import json

from app.core.dependencies import require_authenticated_user
from app.db.session import get_db_session
from app.models.portal_extensions import UserDashboardPreference

router = APIRouter(prefix="/dashboard/preferences", tags=["Dashboard Preferences"])


class DashboardPreferencePayload(BaseModel):
    theme: Optional[str] = "light"
    accent_color: Optional[str] = "indigo"
    layout_config: Optional[Any] = None


@router.get("/layout")
async def get_dashboard_preferences(
    user: Dict[str, Any] = Depends(require_authenticated_user),
    session: AsyncSession = Depends(get_db_session),
):
    user_id = user["user_id"]
    stmt = select(UserDashboardPreference).where(UserDashboardPreference.user_id == user_id).limit(1)
    res = await session.execute(stmt)
    pref = res.scalar_one_or_none()
    if not pref:
        return {
            "status": "success",
            "data": {
                "theme": "light",
                "accent_color": "indigo",
                "layout_config": None,
            },
        }

    layout_parsed = None
    if pref.layout_config:
        try:
            layout_parsed = json.loads(pref.layout_config)
        except Exception:
            layout_parsed = pref.layout_config

    return {
        "status": "success",
        "data": {
            "theme": pref.theme,
            "accent_color": pref.accent_color,
            "layout_config": layout_parsed,
        },
    }


@router.put("/layout")
async def update_dashboard_preferences(
    payload: DashboardPreferencePayload,
    user: Dict[str, Any] = Depends(require_authenticated_user),
    session: AsyncSession = Depends(get_db_session),
):
    user_id = user["user_id"]
    stmt = select(UserDashboardPreference).where(UserDashboardPreference.user_id == user_id).limit(1)
    res = await session.execute(stmt)
    pref = res.scalar_one_or_none()

    layout_str = None
    if payload.layout_config is not None:
        if isinstance(payload.layout_config, (dict, list)):
            layout_str = json.dumps(payload.layout_config)
        else:
            layout_str = str(payload.layout_config)

    if not pref:
        pref = UserDashboardPreference(
            user_id=user_id,
            theme=payload.theme or "light",
            accent_color=payload.accent_color or "indigo",
            layout_config=layout_str,
        )
        session.add(pref)
    else:
        if payload.theme:
            pref.theme = payload.theme
        if payload.accent_color:
            pref.accent_color = payload.accent_color
        if payload.layout_config is not None:
            pref.layout_config = layout_str

    await session.commit()
    return {"status": "success", "message": "Dashboard preferences updated successfully."}
