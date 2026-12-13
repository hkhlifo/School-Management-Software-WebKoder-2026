"""
Server-side Cloudflare Turnstile siteverify helper.

- 3-second timeout to Cloudflare siteverify passing client remoteip.
- Rejects missing, invalid, expired, or replayed tokens (single-use atomic cache).
- Fails closed on admin/default routes and fails open (with logged warning)
  on student routes when Cloudflare itself is unreachable.
"""
from __future__ import annotations

from collections import OrderedDict
import hashlib
import logging
import os
import time
from typing import Optional

import httpx
import redis.asyncio as aioredis

from app.core import config as app_config
from app.services import student_rate_limit as rl_mod

logger = logging.getLogger("app.turnstile")

TURNSTILE_SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
TURNSTILE_TIMEOUT_SECONDS = 3.0
TURNSTILE_REPLAY_TTL_SECONDS = 600
MAX_MEMORY_TOKENS = 4096

_mem_seen_tokens: "OrderedDict[str, float]" = OrderedDict()


class CaptchaRequiredError(Exception):
    """Raised when adaptive CAPTCHA verification is required or fails."""

    def __init__(self, error_code: str = "CAPTCHA_REQUIRED") -> None:
        self.error_code = error_code
        super().__init__(error_code)


def _replay_cache_key(token: str) -> str:
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    return f"turnstile:used:{digest}"


def _prune_mem_tokens(now: float) -> None:
    expired = [k for k, exp in _mem_seen_tokens.items() if exp <= now]
    for k in expired:
        _mem_seen_tokens.pop(k, None)


async def _is_token_replayed(replay_key: str) -> bool:
    now = time.time()
    _prune_mem_tokens(now)
    if _mem_seen_tokens.get(replay_key, 0.0) > now:
        return True
    try:
        r = rl_mod.get_redis_client()
        exists = await r.get(replay_key)
        return exists is not None
    except (aioredis.RedisError, ConnectionError, TimeoutError, OSError):
        return False


async def _claim_token_once(replay_key: str) -> bool:
    """Atomically claim token for single use. Returns False if already used."""
    now = time.time()
    _prune_mem_tokens(now)
    if _mem_seen_tokens.get(replay_key, 0.0) > now:
        return False

    try:
        r = rl_mod.get_redis_client()
        claimed = await r.set(
            replay_key,
            "1",
            ex=TURNSTILE_REPLAY_TTL_SECONDS,
            nx=True,
        )
        if not claimed:
            return False
    except (aioredis.RedisError, ConnectionError, TimeoutError, OSError):
        # Track locally when Redis is unreachable so worker still blocks immediate replay
        pass

    _mem_seen_tokens[replay_key] = now + TURNSTILE_REPLAY_TTL_SECONDS
    _mem_seen_tokens.move_to_end(replay_key)
    while len(_mem_seen_tokens) > MAX_MEMORY_TOKENS:
        _mem_seen_tokens.popitem(last=False)
    return True


async def verify_turnstile_token(
    token: Optional[str],
    *,
    remote_ip: Optional[str] = None,
    expected_action: Optional[str] = None,
    fail_open: bool = False,
) -> bool:
    """Verify a Turnstile token against Cloudflare's siteverify endpoint."""
    cleaned = (token or "").strip()
    if not cleaned or len(cleaned) > 2048:
        return False

    replay_key = _replay_cache_key(cleaned)
    if await _is_token_replayed(replay_key):
        logger.warning("Turnstile replay rejected.")
        return False

    secret = os.getenv("TURNSTILE_SECRET_KEY", "").strip() or app_config.TURNSTILE_SECRET_KEY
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
            if resp.status_code >= 500:
                raise httpx.HTTPStatusError(
                    f"Cloudflare siteverify upstream error {resp.status_code}",
                    request=resp.request,
                    response=resp,
                )
            if resp.status_code != 200:
                logger.warning("Turnstile siteverify returned non-200 status=%s", resp.status_code)
                return False
            data = resp.json()
    except (httpx.TimeoutException, httpx.RequestError, httpx.HTTPStatusError, ValueError) as exc:
        if fail_open:
            logger.warning(
                "Cloudflare Turnstile siteverify unreachable (%s); failing OPEN for student route.",
                type(exc).__name__,
            )
            return True
        logger.warning(
            "Cloudflare Turnstile siteverify unreachable (%s); failing CLOSED.",
            type(exc).__name__,
        )
        return False

    if not isinstance(data, dict) or not data.get("success"):
        return False

    if expected_action and data.get("action") and data.get("action") != expected_action:
        return False

    raw_hosts = os.getenv("TURNSTILE_HOSTNAMES", "").strip()
    allowed_hosts = (
        [h.strip().lower() for h in raw_hosts.split(",") if h.strip()]
        if raw_hosts
        else app_config.TURNSTILE_HOSTNAMES
    )
    if allowed_hosts:
        resp_host = (data.get("hostname") or "").strip().lower()
        if resp_host not in allowed_hosts:
            return False

    if not await _claim_token_once(replay_key):
        logger.warning("Concurrent Turnstile token replay rejected.")
        return False

    return True


async def require_turnstile(
    token: Optional[str],
    *,
    remote_ip: Optional[str] = None,
    expected_action: Optional[str] = None,
    fail_open: bool = False,
) -> None:
    """Enforce Turnstile verification; raises CaptchaRequiredError (HTTP 403) on failure."""
    ok = await verify_turnstile_token(
        token,
        remote_ip=remote_ip,
        expected_action=expected_action,
        fail_open=fail_open,
    )
    if not ok:
        raise CaptchaRequiredError()
