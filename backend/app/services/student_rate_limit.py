"""
Policy-based, tenant-isolated sliding-window rate limiter backed by atomic Redis Lua.

- Single-round-trip Lua script executes ZREMRANGEBYSCORE + ZCARD + ZADD/EXPIRE
  atomically using unique per-request members (`<ts>:<random_hex>`).
- Separate `check()`, `record()`, `check_and_increment()`, and `reset()` operations
  so login routes count failures only and clear counters on success.
- Keys are HMAC-SHA256 hashed with RATE_LIMIT_HMAC_SECRET from env so raw emails,
  phones, and IP addresses are never stored in Redis keys.
- Production outage behavior:
    * fail_mode="closed" (login / OTP): fail closed with HTTP 503 + CRITICAL log.
    * fail_mode="open" (public school lookup): fail open + WARNING log.
- Development mode only: logged in-memory sliding-window fallback when Redis is down.
"""
from __future__ import annotations

import asyncio
from collections import OrderedDict
import hashlib
import hmac
import logging
import math
import os
import secrets
import time
from typing import Dict, List, Optional, Tuple

from fastapi import HTTPException, status
import redis.asyncio as aioredis

from app.core import config as app_config
from app.core.tenant_context import current_tenant_ctx, resolve_active_school_id

logger = logging.getLogger("app.rate_limit")

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
MAX_MEMORY_KEYS = 4096

_redis_client: Optional[aioredis.Redis] = None
_redis_clients_by_loop: Dict[int, aioredis.Redis] = {}
# In-memory dev-only fallback store: redis_key -> [(timestamp, unique_member), ...]
_mem_windows: "OrderedDict[str, List[Tuple[float, str]]]" = OrderedDict()

# Atomic sliding-window Lua script:
# KEYS[1] = sorted set key
# ARGV[1] = now (float seconds)
# ARGV[2] = window_seconds (int)
# ARGV[3] = max_requests (int)
# ARGV[4] = unique member
# ARGV[5] = mode ("check" | "record" | "check_and_increment")
# Returns {allowed (0|1), current_count, retry_after_seconds}
SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local max_req = tonumber(ARGV[3])
local member = ARGV[4]
local mode = ARGV[5]
local cutoff = now - window

redis.call("ZREMRANGEBYSCORE", key, "-inf", cutoff)
local count = tonumber(redis.call("ZCARD", key))

local function calc_retry_after()
    local oldest = redis.call("ZRANGE", key, 0, 0, "WITHSCORES")
    if oldest and #oldest >= 2 then
        local oldest_ts = tonumber(oldest[2])
        local ra = math.ceil((oldest_ts + window) - now)
        if ra < 1 then
            ra = 1
        end
        return ra
    end
    return window
end

if mode == "check" then
    if count >= max_req then
        return {0, count, calc_retry_after()}
    end
    return {1, count, 0}
elseif mode == "record" then
    redis.call("ZADD", key, now, member)
    redis.call("EXPIRE", key, window + 60)
    local new_count = count + 1
    if new_count > max_req then
        return {0, new_count, calc_retry_after()}
    end
    return {1, new_count, 0}
else
    if count >= max_req then
        return {0, count, calc_retry_after()}
    end
    redis.call("ZADD", key, now, member)
    redis.call("EXPIRE", key, window + 60)
    return {1, count + 1, 0}
end
"""


class RateLimitExceededError(HTTPException):
    """HTTP 429 error serialized with Retry-After header and structured JSON body."""

    def __init__(
        self,
        retry_after: int,
        message: str = "Too many requests. Please try again later.",
    ) -> None:
        self.retry_after = max(1, int(retry_after))
        self.message = message
        super().__init__(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "error": "RATE_LIMITED",
                "retry_after": self.retry_after,
                "message": self.message,
            },
            headers={"Retry-After": str(self.retry_after)},
        )


def get_redis_client() -> aioredis.Redis:
    """Return an async Redis client bound to the active event loop."""
    global _redis_client
    try:
        loop = asyncio.get_running_loop()
        loop_id = id(loop)
        client = _redis_clients_by_loop.get(loop_id)
        if client is None:
            client = aioredis.from_url(
                REDIS_URL,
                decode_responses=True,
                socket_connect_timeout=1.0,
                socket_timeout=1.0,
            )
            _redis_clients_by_loop[loop_id] = client
        return client
    except RuntimeError:
        if _redis_client is None:
            _redis_client = aioredis.from_url(
                REDIS_URL,
                decode_responses=True,
                socket_connect_timeout=1.0,
                socket_timeout=1.0,
            )
        return _redis_client


def _is_dev_environment() -> bool:
    return (
        app_config.ENVIRONMENT in {"dev", "development", "local", "test", "testing"}
        and not app_config.IS_PRODUCTION
    )


def _get_policy(policy_name: str) -> app_config.RateLimitPolicy:
    policy = app_config.RATE_LIMIT_POLICIES.get(policy_name)
    if policy is None:
        raise ValueError(f"Unknown rate limit policy: {policy_name}")
    return policy


def _mem_sliding_window(
    key: str,
    now: float,
    window_seconds: int,
    max_requests: int,
    member: str,
    mode: str,
) -> Tuple[bool, int, int]:
    cutoff = now - window_seconds
    entries = [item for item in _mem_windows.get(key, []) if item[0] > cutoff]

    def calc_retry_after() -> int:
        if entries:
            oldest_ts = entries[0][0]
            return max(1, int(math.ceil((oldest_ts + window_seconds) - now)))
        return window_seconds

    count = len(entries)
    if mode == "check":
        _mem_windows[key] = entries
        _mem_windows.move_to_end(key)
        if count >= max_requests:
            return (False, count, calc_retry_after())
        return (True, count, 0)

    if mode == "record":
        entries.append((now, member))
        _mem_windows[key] = entries
        _mem_windows.move_to_end(key)
        while len(_mem_windows) > MAX_MEMORY_KEYS:
            _mem_windows.popitem(last=False)
        new_count = count + 1
        if new_count > max_requests:
            return (False, new_count, calc_retry_after())
        return (True, new_count, 0)

    # check_and_increment
    if count >= max_requests:
        _mem_windows[key] = entries
        _mem_windows.move_to_end(key)
        return (False, count, calc_retry_after())

    entries.append((now, member))
    _mem_windows[key] = entries
    _mem_windows.move_to_end(key)
    while len(_mem_windows) > MAX_MEMORY_KEYS:
        _mem_windows.popitem(last=False)
    return (True, count + 1, 0)


class StudentRateLimitService:
    @staticmethod
    def resolve_rate_limit_scope(
        tenant_code: Optional[str] = None,
        tenant_id: Optional[str] = None,
    ) -> str:
        active_ctx = current_tenant_ctx.get()
        raw_scope = (
            tenant_id
            or (str(active_ctx) if active_ctx else None)
            or (tenant_code.strip() if tenant_code and tenant_code.strip() else None)
            or resolve_active_school_id()
            or "global"
        )
        return str(raw_scope).strip().lower()

    @staticmethod
    def derive_rate_limit_key(
        tenant_code: str,
        identifier_type: str,
        raw_identifier: str,
        tenant_id: Optional[str] = None,
    ) -> str:
        scope = StudentRateLimitService.resolve_rate_limit_scope(tenant_code, tenant_id)
        norm_id = raw_identifier.strip().lower()
        msg = f"{scope}:{tenant_code.strip().lower()}:{identifier_type.strip().upper()}:{norm_id}".encode("utf-8")
        secret = app_config.get_rate_limit_hmac_secret()
        h = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
        return f"{scope}:rl:auth:{h[:32]}"

    @staticmethod
    def derive_policy_key(policy_name: str, **key_parts: Any) -> str:
        policy = _get_policy(policy_name)
        normalized = {
            k: str(v).strip().lower() if v is not None else ""
            for k, v in key_parts.items()
        }
        rendered = policy.key_template.format(**normalized)
        msg = f"{policy.name}:{rendered}".encode("utf-8")
        secret = app_config.get_rate_limit_hmac_secret()
        digest = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
        return f"rl:{policy.name}:{digest[:32]}"

    @staticmethod
    async def _run_lua_mode(
        policy: app_config.RateLimitPolicy,
        redis_key: str,
        mode: str,
    ) -> Tuple[bool, int, int]:
        now = time.time()
        member = f"{now:.6f}:{secrets.token_hex(8)}"

        try:
            r = get_redis_client()
            raw_res = await r.eval(
                SLIDING_WINDOW_LUA,
                1,
                redis_key,
                f"{now:.6f}",
                str(policy.window_seconds),
                str(policy.max_requests),
                member,
                mode,
            )
            allowed = bool(int(raw_res[0]))
            current_count = int(raw_res[1])
            retry_after = int(raw_res[2])
            return (allowed, current_count, retry_after)
        except (aioredis.RedisError, ConnectionError, TimeoutError, OSError) as exc:
            if _is_dev_environment():
                logger.warning(
                    "Redis unavailable for rate limiting (policy=%s, mode=%s, err=%s); using dev in-memory fallback.",
                    policy.name,
                    mode,
                    type(exc).__name__,
                )
                return _mem_sliding_window(
                    redis_key,
                    now,
                    policy.window_seconds,
                    policy.max_requests,
                    member,
                    mode,
                )

            if policy.fail_mode == "closed":
                logger.critical(
                    "CRITICAL: Redis rate-limit store unavailable in non-dev environment for policy=%s (%s); failing CLOSED with 503.",
                    policy.name,
                    type(exc).__name__,
                )
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Authentication service temporarily unavailable. Please try again shortly.",
                )

            logger.warning(
                "Redis rate-limit store unavailable for policy=%s (%s); failing OPEN.",
                policy.name,
                type(exc).__name__,
            )
            return (True, 0, 0)

    @staticmethod
    async def check(policy_name: str, **key_parts: Any) -> Tuple[bool, int, int]:
        """Read-only check: returns (allowed, current_count, retry_after_seconds)."""
        policy = _get_policy(policy_name)
        redis_key = StudentRateLimitService.derive_policy_key(policy_name, **key_parts)
        return await StudentRateLimitService._run_lua_mode(policy, redis_key, "check")

    @staticmethod
    async def record(policy_name: str, **key_parts: Any) -> Tuple[bool, int, int]:
        """Increment sliding window (e.g. failed login / 404 lookup)."""
        policy = _get_policy(policy_name)
        redis_key = StudentRateLimitService.derive_policy_key(policy_name, **key_parts)
        return await StudentRateLimitService._run_lua_mode(policy, redis_key, "record")

    @staticmethod
    async def check_and_increment_policy(
        policy_name: str,
        **key_parts: Any,
    ) -> Tuple[bool, int, int]:
        """Atomic Lua check-and-increment: returns (allowed, current_count, retry_after_seconds)."""
        policy = _get_policy(policy_name)
        redis_key = StudentRateLimitService.derive_policy_key(policy_name, **key_parts)
        return await StudentRateLimitService._run_lua_mode(
            policy, redis_key, "check_and_increment"
        )

    @staticmethod
    async def enforce_check(
        policy_name: str,
        *,
        message: str = "Too many attempts. Please try again later.",
        **key_parts: Any,
    ) -> Tuple[bool, int, int]:
        """Read-only check that raises RateLimitExceededError (429) if exhausted."""
        allowed, count, retry_after = await StudentRateLimitService.check(
            policy_name, **key_parts
        )
        if not allowed:
            raise RateLimitExceededError(retry_after=retry_after, message=message)
        return (allowed, count, retry_after)

    @staticmethod
    async def enforce_and_increment(
        policy_name: str,
        *,
        message: str = "Too many requests. Please try again later.",
        **key_parts: Any,
    ) -> Tuple[bool, int, int]:
        """Atomic check-and-increment that raises RateLimitExceededError (429) if exhausted."""
        allowed, count, retry_after = await StudentRateLimitService.check_and_increment_policy(
            policy_name, **key_parts
        )
        if not allowed:
            raise RateLimitExceededError(retry_after=retry_after, message=message)
        return (allowed, count, retry_after)

    @staticmethod
    async def reset(key_or_policy: str, **key_parts: Any) -> None:
        """Delete a rate-limit counter by raw Redis key or by (policy_name, **key_parts)."""
        redis_key = (
            StudentRateLimitService.derive_policy_key(key_or_policy, **key_parts)
            if key_parts
            else key_or_policy
        )
        _mem_windows.pop(redis_key, None)
        try:
            r = get_redis_client()
            await r.delete(redis_key)
        except (aioredis.RedisError, ConnectionError, TimeoutError, OSError) as exc:
            logger.warning(
                "Failed to reset rate-limit key (%s): %s",
                type(exc).__name__,
                redis_key,
            )

    @staticmethod
    async def check_and_increment(
        tenant_code: str,
        identifier_type: str,
        raw_identifier: str,
        tenant_id: Optional[str] = None,
        *,
        policy: Optional[str] = None,
        **key_parts: Any,
    ) -> Tuple[bool, int, int]:
        """
        Backward-compatible atomic check-and-increment entrypoint.
        Raises RateLimitExceededError (429) when limit is exceeded.
        """
        if policy is not None:
            return await StudentRateLimitService.enforce_and_increment(policy, **key_parts)

        legacy_policy = app_config.RateLimitPolicy(
            name="LEGACY_AUTH",
            max_requests=10,
            window_seconds=3600,
            key_template="{tenant}:{identifier}",
            fail_mode="closed",
        )
        redis_key = StudentRateLimitService.derive_rate_limit_key(
            tenant_code,
            identifier_type,
            raw_identifier,
            tenant_id=tenant_id,
        )
        allowed, count, retry_after = await StudentRateLimitService._run_lua_mode(
            legacy_policy,
            redis_key,
            "check_and_increment",
        )
        if not allowed:
            raise RateLimitExceededError(
                retry_after=retry_after,
                message="Too many attempts. Please try again later.",
            )
        return (allowed, count, retry_after)
