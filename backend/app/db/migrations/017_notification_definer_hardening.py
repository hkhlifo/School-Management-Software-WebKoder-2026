"""Restrict notification definer functions and resolve temp objects last."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


TRIGGER_FUNCTIONS = (
    "enforce_notification_same_school_refs()",
    "enforce_email_verification_same_school_refs()",
    "revoke_guardian_email_verification_on_change()",
    "revoke_user_email_verification_on_change()",
    "cancel_reminders_on_relationship_revoke()",
)
TOKEN_FUNCTIONS = (
    "get_email_verification_challenge_by_digest(text)",
    "consume_email_verification_challenge_by_digest(text)",
)


async def upgrade(session: AsyncSession) -> None:
    for signature in TRIGGER_FUNCTIONS + TOKEN_FUNCTIONS:
        await session.execute(text(
            f"ALTER FUNCTION public.{signature} SET search_path TO pg_catalog, public, pg_temp"
        ))
        await session.execute(text(f"REVOKE ALL ON FUNCTION public.{signature} FROM PUBLIC"))
