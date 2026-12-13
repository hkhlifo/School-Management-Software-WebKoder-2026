"""
Tenant-isolated hybrid TTL cache (Redis with automatic fast in-memory LRU fallback).

- Every school-scoped key MUST be prefixed with `school:{school_id}:` so tenants
  can never read each other's cached payloads.
- If Redis is unreachable, a 60-second circuit breaker routes lookups directly to
  the bounded in-memory LRU cache (< 0.1 ms) without connection timeout stalls.
- Mutating HTTP requests automatically invalidate affected prefixes via middleware
  in `app.main` so users never see stale data after create/update/delete.
"""
from __future__ import annotations

from collections import OrderedDict
import json
import os
import time
from typing import Any, Optional, Tuple

import redis.asyncio as aioredis

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
CACHE_ENABLED = os.getenv("DISABLE_CACHE", "0") != "1"
MAX_MEMORY_ENTRIES = 2048
REDIS_CIRCUIT_COOLDOWN_SEC = 60.0

_redis_client: Optional[aioredis.Redis] = None
_redis_down_until: float = 0.0

# key -> (expires_at_monotonic, json_str)
_mem_cache: "OrderedDict[str, Tuple[float, str]]" = OrderedDict()


def _get_redis() -> Optional[aioredis.Redis]:
    global _redis_client
    if time.monotonic() < _redis_down_until:
        return None
    if _redis_client is None:
        _redis_client = aioredis.from_url(
            REDIS_URL,
            decode_responses=True,
            socket_connect_timeout=0.3,
            socket_timeout=0.3,
        )
    return _redis_client


def _trip_redis_circuit() -> None:
    global _redis_down_until
    _redis_down_until = time.monotonic() + REDIS_CIRCUIT_COOLDOWN_SEC


def _mem_get(key: str) -> Optional[Any]:
    entry = _mem_cache.get(key)
    if entry is None:
        return None
    expires_at, raw = entry
    if time.monotonic() >= expires_at:
        _mem_cache.pop(key, None)
        return None
    _mem_cache.move_to_end(key)
    return json.loads(raw)


def _mem_set(key: str, raw: str, ttl_seconds: int) -> None:
    _mem_cache[key] = (time.monotonic() + ttl_seconds, raw)
    _mem_cache.move_to_end(key)
    while len(_mem_cache) > MAX_MEMORY_ENTRIES:
        _mem_cache.popitem(last=False)


def _mem_invalidate_prefix(prefix: str) -> None:
    keys_to_delete = [k for k in _mem_cache.keys() if k.startswith(prefix)]
    for k in keys_to_delete:
        _mem_cache.pop(k, None)


async def get_cached(key: str) -> Optional[Any]:
    """Fetch a JSON-deserialized value from Redis (or in-memory fallback)."""
    if not CACHE_ENABLED:
        return None

    r = _get_redis()
    if r is not None:
        try:
            raw = await r.get(f"erp_cache:{key}")
            if raw is not None:
                return json.loads(raw)
        except Exception:
            _trip_redis_circuit()

    return _mem_get(key)


async def set_cached(key: str, value: Any, ttl_seconds: int = 60) -> None:
    """Store a JSON-serializable value in Redis (when available) and in-memory LRU."""
    if not CACHE_ENABLED or ttl_seconds <= 0:
        return

    raw = json.dumps(value, default=str)
    _mem_set(key, raw, ttl_seconds)

    r = _get_redis()
    if r is not None:
        try:
            await r.setex(f"erp_cache:{key}", ttl_seconds, raw)
        except Exception:
            _trip_redis_circuit()


async def invalidate_prefix(prefix: str) -> None:
    """Invalidate all cached keys starting with `prefix`."""
    _mem_invalidate_prefix(prefix)

    r = _get_redis()
    if r is not None:
        try:
            cursor = 0
            pattern = f"erp_cache:{prefix}*"
            while True:
                cursor, keys = await r.scan(cursor=cursor, match=pattern, count=100)
                if keys:
                    await r.delete(*keys)
                if cursor == 0:
                    break
        except Exception:
            _trip_redis_circuit()


async def invalidate_school_cache(school_id: str) -> None:
    """Invalidate all cached read payloads belonging to a single school tenant."""
    if school_id:
        await invalidate_prefix(f"school:{school_id}:")


async def clear_all_cache() -> None:
    """Clear all ERP cache entries (used when super-admin modifies tenants)."""
    _mem_cache.clear()
    await invalidate_prefix("")
