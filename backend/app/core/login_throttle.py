"""
Shared LoginThrottle dependency/helper for all authentication endpoints.

Guarantees uniform brute-force & account-lockout defenses:
- Normalizes account identifiers with Unicode NFKC + strip + lowercase.
- Runs read-only check() BEFORE credential verification across:
    * per-IP counter (LOGIN_FAIL_IP)
    * per-account+IP counter / exponential backoff lock (LOGIN_FAIL_ACCOUNT_IP or ADMIN_LOGIN_FAIL)
    * account-wide counter (LOGIN_FAIL_ACCOUNT: triggers CAPTCHA above threshold, blocks only at high ceiling)
- Only records FAILURES; successful logins call reset() on the account+IP bucket.
- Performs dummy Argon2id verification on unknown users/schools to prevent timing enumeration.
- Emits structured logs (tenant, HMAC-hashed identifier, IP, outcome) without secrets.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import math
import os
import time
import unicodedata
from typing import Dict, Optional, Tuple

from fastapi import HTTPException, Request, status
import redis.asyncio as aioredis

from app.core import config as app_config
from app.core.client_ip import get_client_ip
from app.core.turnstile import require_turnstile
from app.services.credential import CredentialService
from app.services import student_rate_limit as rl_mod
from app.services.student_rate_limit import (
    RateLimitExceededError,
    StudentRateLimitService,
)

logger = logging.getLogger("app.auth.throttle")

# Exponential backoff tiers after reaching failure threshold: 1m, 5m, 15m, 30m (cap 30m)
BACKOFF_STEPS_SECONDS: Tuple[int, ...] = (60, 300, 900, 1800)

# High ceiling for account-wide hard block; at or above LOGIN_CAPTCHA_ACCOUNT_FAILURES (3)
# and below ceiling, captcha_required=True enforces Turnstile instead of hard locking out across IPs.
ACCOUNT_HARD_CEILING: int = int(os.getenv("RATE_LIMIT_LOGIN_FAIL_ACCOUNT_CEILING", "100"))
LOGIN_CAPTCHA_ACCOUNT_FAILURES: int = int(os.getenv("RATE_LIMIT_LOGIN_CAPTCHA_ACCOUNT_FAILURES", "3"))

GENERIC_LOGIN_ERROR = "Invalid credentials"

_DUMMY_PASSWORD_HASH: Optional[str] = None
# Dev-only in-memory lockout timers: lock_key -> lock_until_epoch
_mem_lockouts: Dict[str, float] = {}


def normalize_account_identifier(raw: Optional[str]) -> str:
    return unicodedata.normalize("NFKC", raw or "").strip().lower()


def normalize_tenant_key(raw: Optional[str]) -> str:
    cleaned = unicodedata.normalize("NFKC", raw or "").strip().lower()
    return cleaned or "global"


def hash_identifier_for_log(norm_identifier: str) -> str:
    secret = app_config.get_rate_limit_hmac_secret()
    return hmac.new(
        secret.encode("utf-8"),
        norm_identifier.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:16]


def _get_dummy_hash() -> str:
    global _DUMMY_PASSWORD_HASH
    if _DUMMY_PASSWORD_HASH is None:
        _DUMMY_PASSWORD_HASH = CredentialService.hash_password(
            "dummy-timing-guard-never-matches-!@#2026"
        )
    return _DUMMY_PASSWORD_HASH


class LoginThrottle:
    def __init__(
        self,
        request: Request,
        *,
        identifier: str,
        tenant_code: Optional[str] = None,
        is_admin: bool = False,
        fail_open_on_captcha_outage: bool = False,
    ) -> None:
        self.request = request
        self.client_ip = get_client_ip(request)
        self.norm_account = normalize_account_identifier(identifier)
        self.norm_tenant = normalize_tenant_key(tenant_code)
        self.identifier_hash = hash_identifier_for_log(self.norm_account)
        self.is_admin = is_admin
        self.fail_open_on_captcha_outage = False if is_admin else fail_open_on_captcha_outage
        self.captcha_required = False
        self.account_ip_policy = "ADMIN_LOGIN_FAIL" if is_admin else "LOGIN_FAIL_ACCOUNT_IP"

    def _account_ip_key_parts(self) -> Dict[str, str]:
        if self.is_admin:
            return {"account": self.norm_account, "ip": self.client_ip}
        return {
            "tenant": self.norm_tenant,
            "account": self.norm_account,
            "ip": self.client_ip,
        }

    def _lockout_redis_key(self) -> str:
        base_key = StudentRateLimitService.derive_policy_key(
            self.account_ip_policy, **self._account_ip_key_parts()
        )
        return f"lock:{base_key}"

    async def _get_active_lock_retry_after(self) -> int:
        lock_key = self._lockout_redis_key()
        now = time.time()
        try:
            r = rl_mod.get_redis_client()
            raw_until = await r.get(lock_key)
            if raw_until is not None:
                lock_until = float(raw_until)
                if lock_until > now:
                    return max(1, int(math.ceil(lock_until - now)))
            return 0
        except (aioredis.RedisError, ConnectionError, TimeoutError, OSError, ValueError):
            if rl_mod._is_dev_environment():
                until = _mem_lockouts.get(lock_key, 0.0)
                if until > now:
                    return max(1, int(math.ceil(until - now)))
                _mem_lockouts.pop(lock_key, None)
                return 0
            logger.critical(
                "CRITICAL: Redis lockout store unavailable in non-dev environment; failing CLOSED."
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication service temporarily unavailable. Please try again shortly.",
            )

    async def _set_lockout(self, backoff_seconds: int) -> None:
        lock_key = self._lockout_redis_key()
        lock_until = time.time() + backoff_seconds
        try:
            r = rl_mod.get_redis_client()
            # Millisecond rounding can push the stored deadline past the configured tier.
            await r.setex(lock_key, backoff_seconds, repr(lock_until))
        except (aioredis.RedisError, ConnectionError, TimeoutError, OSError):
            if rl_mod._is_dev_environment():
                _mem_lockouts[lock_key] = lock_until
            else:
                logger.critical(
                    "CRITICAL: Redis lockout store unavailable when recording lockout; failing CLOSED."
                )
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Authentication service temporarily unavailable. Please try again shortly.",
                )

    async def _clear_lockout(self) -> None:
        lock_key = self._lockout_redis_key()
        _mem_lockouts.pop(lock_key, None)
        try:
            r = rl_mod.get_redis_client()
            await r.delete(lock_key)
        except (aioredis.RedisError, ConnectionError, TimeoutError, OSError):
            pass

    def _log_event(self, outcome: str) -> None:
        logger.warning(
            "login_throttle tenant=%s identifier_hash=%s ip=%s outcome=%s",
            self.norm_tenant,
            self.identifier_hash,
            self.client_ip,
            outcome,
        )

    async def check_before_login(self, turnstile_token: Optional[str] = None) -> None:
        """
        Read-only pre-authentication check across account+IP, account-wide, and IP counters.
        Raises RateLimitExceededError (429) when throttled, or CaptchaRequiredError (403)
        when adaptive Turnstile verification is required and missing/invalid.
        """
        generic_429_msg = "Too many failed login attempts. Please try again later."

        # 1. Check active exponential backoff lockout on account+IP
        lock_ra = await self._get_active_lock_retry_after()
        if lock_ra > 0:
            self._log_event("THROTTLED")
            raise RateLimitExceededError(retry_after=lock_ra, message=generic_429_msg)

        # 2. Check LOGIN_FAIL_ACCOUNT_IP (or ADMIN_LOGIN_FAIL)
        acct_ip_allowed, acct_ip_count, acct_ip_ra = await StudentRateLimitService.check(
            self.account_ip_policy, **self._account_ip_key_parts()
        )

        # 3. Check LOGIN_FAIL_ACCOUNT
        _, acct_count, acct_ra = await StudentRateLimitService.check(
            "LOGIN_FAIL_ACCOUNT", tenant=self.norm_tenant, account=self.norm_account
        )
        acct_policy = app_config.RATE_LIMIT_POLICIES["LOGIN_FAIL_ACCOUNT"]

        # 4. Check LOGIN_FAIL_IP
        ip_allowed, ip_count, ip_ra = await StudentRateLimitService.check(
            "LOGIN_FAIL_IP", ip=self.client_ip
        )
        ip_policy = app_config.RATE_LIMIT_POLICIES["LOGIN_FAIL_IP"]

        # Evaluate hard rate-limit blocks without revealing which bucket tripped
        if not acct_ip_allowed:
            self._log_event("THROTTLED")
            raise RateLimitExceededError(
                retry_after=max(1, acct_ip_ra or BACKOFF_STEPS_SECONDS[0]),
                message=generic_429_msg,
            )
        if not ip_allowed:
            self._log_event("THROTTLED")
            raise RateLimitExceededError(
                retry_after=max(1, ip_ra),
                message=generic_429_msg,
            )
        if acct_count >= ACCOUNT_HARD_CEILING:
            self._log_event("THROTTLED")
            raise RateLimitExceededError(
                retry_after=max(1, acct_ra or acct_policy.window_seconds),
                message=generic_429_msg,
            )

        # 5. Adaptive Turnstile CAPTCHA check:
        # - Admin & super-admin: required after the first failure (>= 1)
        # - Non-admin: required when LOGIN_FAIL_ACCOUNT >= 3 or LOGIN_FAIL_IP > 50% budget
        ip_half_exceeded = ip_count > (ip_policy.max_requests / 2)
        if self.is_admin:
            self.captcha_required = (acct_ip_count >= 1) or (acct_count >= 1) or ip_half_exceeded
        else:
            self.captcha_required = (acct_count >= LOGIN_CAPTCHA_ACCOUNT_FAILURES) or ip_half_exceeded

        if self.captcha_required:
            headers = getattr(self.request, "headers", None) or {}
            raw_token = (
                turnstile_token
                or headers.get("cf-turnstile-response")
                or headers.get("x-turnstile-token")
            )
            try:
                await require_turnstile(
                    raw_token,
                    remote_ip=self.client_ip,
                    expected_action="login",
                    fail_open=self.fail_open_on_captcha_outage,
                )
            except Exception:
                self._log_event("CAPTCHA_REQUIRED")
                raise

    @staticmethod
    def verify_or_dummy(password_hash: Optional[str], plaintext_password: str) -> bool:
        """
        Verify password against stored Argon2id hash, or run a dummy Argon2id verification
        when the user/school is unknown so response timing does not leak account existence.
        """
        if not password_hash:
            CredentialService.verify_password(_get_dummy_hash(), plaintext_password)
            return False
        return CredentialService.verify_password(password_hash, plaintext_password)

    async def record_failure(self, outcome: str = "INVALID_CREDENTIALS") -> None:
        """Record a failed login attempt across account+IP, account, and IP buckets + backoff."""
        _, acct_ip_count, _ = await StudentRateLimitService.record(
            self.account_ip_policy, **self._account_ip_key_parts()
        )
        await StudentRateLimitService.record(
            "LOGIN_FAIL_ACCOUNT", tenant=self.norm_tenant, account=self.norm_account
        )
        await StudentRateLimitService.record("LOGIN_FAIL_IP", ip=self.client_ip)

        threshold = app_config.RATE_LIMIT_POLICIES[self.account_ip_policy].max_requests
        if acct_ip_count >= threshold:
            tier = min(acct_ip_count - threshold, len(BACKOFF_STEPS_SECONDS) - 1)
            await self._set_lockout(BACKOFF_STEPS_SECONDS[tier])

        self._log_event(outcome)

    async def record_success(self) -> None:
        """Clear per-account+IP failure counter and exponential backoff on valid login."""
        await StudentRateLimitService.reset(
            self.account_ip_policy, **self._account_ip_key_parts()
        )
        await self._clear_lockout()

    async def fail_invalid_credentials(self, outcome: str = "INVALID_CREDENTIALS") -> None:
        await self.record_failure(outcome=outcome)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=GENERIC_LOGIN_ERROR,
        )
