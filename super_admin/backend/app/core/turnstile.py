from __future__ import annotations

from collections import OrderedDict
import hashlib
import logging
import os
import time
from typing import Optional

import httpx

from app.core.config import settings

logger = logging.getLogger("super_admin.turnstile")

TURNSTILE_SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
TURNSTILE_TIMEOUT_SECONDS = 3.0
TURNSTILE_REPLAY_TTL_SECONDS = 600
MAX_MEMORY_TOKENS = 4096

_mem_seen_tokens: "OrderedDict[str, float]" = OrderedDict()


class CaptchaRequiredError(Exception):
    def __init__(self, error_code: str = "CAPTCHA_REQUIRED") -> None:
        self.error_code = error_code
        super().__init__(error_code)


def _prune_expired(now: float) -> None:
    expired = [k for k, exp in _mem_seen_tokens.items() if exp <= now]
    for k in expired:
        _mem_seen_tokens.pop(k, None)


async def verify_turnstile_token(
    token: Optional[str],
    *,
    remote_ip: Optional[str] = None,
    expected_action: Optional[str] = None,
) -> bool:
    """Verify Cloudflare Turnstile token for super-admin routes (always fail closed)."""
    cleaned = (token or "").strip()
    if not cleaned or len(cleaned) > 2048:
        return False

    digest = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()
    now = time.time()
    _prune_expired(now)
    if _mem_seen_tokens.get(digest, 0.0) > now:
        logger.warning("Super-admin Turnstile token replay rejected.")
        return False

    secret = os.getenv("TURNSTILE_SECRET_KEY", "").strip() or settings.TURNSTILE_SECRET_KEY.strip()
    if not secret:
        logger.warning("Turnstile verification required but TURNSTILE_SECRET_KEY is not configured; failing closed.")
        return False

    form_data = {
        "secret": secret,
        "response": cleaned,
    }
    if remote_ip and remote_ip != "unknown":
        form_data["remoteip"] = remote_ip

    try:
        async with httpx.AsyncClient(timeout=TURNSTILE_TIMEOUT_SECONDS) as client:
            resp = await client.post(TURNSTILE_SITEVERIFY_URL, data=form_data)
            if resp.status_code != 200:
                logger.warning("Super-admin Turnstile siteverify returned status=%s; failing CLOSED.", resp.status_code)
                return False
            data = resp.json()
    except (httpx.TimeoutException, httpx.RequestError, ValueError) as exc:
        logger.warning("Super-admin Turnstile siteverify unreachable (%s); failing CLOSED.", type(exc).__name__)
        return False

    if not isinstance(data, dict) or not data.get("success"):
        return False

    if expected_action and data.get("action") and data.get("action") != expected_action:
        return False

    allowed_hosts = settings.turnstile_hostnames_list
    if allowed_hosts:
        resp_host = (data.get("hostname") or "").strip().lower()
        if resp_host not in allowed_hosts:
            return False

    _mem_seen_tokens[digest] = now + TURNSTILE_REPLAY_TTL_SECONDS
    _mem_seen_tokens.move_to_end(digest)
    while len(_mem_seen_tokens) > MAX_MEMORY_TOKENS:
        _mem_seen_tokens.popitem(last=False)
    return True


async def require_turnstile(
    token: Optional[str],
    *,
    remote_ip: Optional[str] = None,
    expected_action: Optional[str] = None,
) -> None:
    ok = await verify_turnstile_token(
        token,
        remote_ip=remote_ip,
        expected_action=expected_action,
    )
    if not ok:
        raise CaptchaRequiredError()
