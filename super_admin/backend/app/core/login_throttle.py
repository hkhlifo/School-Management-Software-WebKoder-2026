from __future__ import annotations

from collections import OrderedDict
import hashlib
import hmac
import logging
import math
import os
import time
import unicodedata
from typing import Dict, List, Optional, Tuple

from fastapi import HTTPException, Request, status

from app.core.client_ip import get_client_ip
from app.core.config import settings
from app.core.security import hash_password, verify_password
from app.core.turnstile import require_turnstile

logger = logging.getLogger("super_admin.auth.throttle")

ADMIN_MAX_FAILS = int(os.getenv("RATE_LIMIT_ADMIN_LOGIN_FAIL_MAX", "3"))
ADMIN_WINDOW_SEC = int(os.getenv("RATE_LIMIT_ADMIN_LOGIN_FAIL_WINDOW", "900"))
IP_MAX_FAILS = int(os.getenv("RATE_LIMIT_LOGIN_FAIL_IP_MAX", "60"))
IP_WINDOW_SEC = int(os.getenv("RATE_LIMIT_LOGIN_FAIL_IP_WINDOW", "900"))
ACCOUNT_CAPTCHA_THRESHOLD = int(os.getenv("RATE_LIMIT_LOGIN_FAIL_ACCOUNT_MAX", "20"))
ACCOUNT_WINDOW_SEC = int(os.getenv("RATE_LIMIT_LOGIN_FAIL_ACCOUNT_WINDOW", "3600"))
ACCOUNT_HARD_CEILING = int(os.getenv("RATE_LIMIT_LOGIN_FAIL_ACCOUNT_CEILING", "100"))

BACKOFF_STEPS_SECONDS: Tuple[int, ...] = (60, 300, 900, 1800)
GENERIC_LOGIN_ERROR = "Invalid credentials"

_DUMMY_PASSWORD_HASH: Optional[str] = None
_mem_windows: "OrderedDict[str, List[float]]" = OrderedDict()
_mem_lockouts: Dict[str, float] = {}


class RateLimitExceededError(HTTPException):
    def __init__(
        self,
        retry_after: int,
        message: str = "Too many failed login attempts. Please try again later.",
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


def normalize_account_identifier(raw: Optional[str]) -> str:
    return unicodedata.normalize("NFKC", raw or "").strip().lower()


def _hmac_key(policy_name: str, raw_part: str) -> str:
    msg = f"{policy_name}:{raw_part}".encode("utf-8")
    digest = hmac.new(
        settings.RATE_LIMIT_HMAC_SECRET.encode("utf-8"),
        msg,
        hashlib.sha256,
    ).hexdigest()
    return f"sa:rl:{policy_name}:{digest[:32]}"


def _get_dummy_hash() -> str:
    global _DUMMY_PASSWORD_HASH
    if _DUMMY_PASSWORD_HASH is None:
        _DUMMY_PASSWORD_HASH = hash_password("dummy-timing-guard-never-matches-!@#2026")
    return _DUMMY_PASSWORD_HASH


def _window_check(key: str, window_sec: int, max_req: int) -> Tuple[bool, int, int]:
    now = time.time()
    cutoff = now - window_sec
    entries = [ts for ts in _mem_windows.get(key, []) if ts > cutoff]
    _mem_windows[key] = entries
    count = len(entries)
    if count >= max_req:
        ra = max(1, int(math.ceil((entries[0] + window_sec) - now))) if entries else window_sec
        return (False, count, ra)
    return (True, count, 0)


def _window_record(key: str, window_sec: int, max_req: int) -> Tuple[bool, int, int]:
    now = time.time()
    cutoff = now - window_sec
    entries = [ts for ts in _mem_windows.get(key, []) if ts > cutoff]
    entries.append(now)
    _mem_windows[key] = entries
    _mem_windows.move_to_end(key)
    while len(_mem_windows) > 4096:
        _mem_windows.popitem(last=False)
    count = len(entries)
    if count > max_req:
        ra = max(1, int(math.ceil((entries[0] + window_sec) - now)))
        return (False, count, ra)
    return (True, count, 0)


class LoginThrottle:
    def __init__(self, request: Request, *, identifier: str) -> None:
        self.request = request
        self.client_ip = get_client_ip(request)
        self.norm_account = normalize_account_identifier(identifier)
        self.identifier_hash = hmac.new(
            settings.RATE_LIMIT_HMAC_SECRET.encode("utf-8"),
            self.norm_account.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()[:16]
        self.captcha_required = False

        self._acct_ip_key = _hmac_key("ADMIN_LOGIN_FAIL", f"{self.norm_account}:{self.client_ip}")
        self._acct_key = _hmac_key("LOGIN_FAIL_ACCOUNT", f"platform:{self.norm_account}")
        self._ip_key = _hmac_key("LOGIN_FAIL_IP", self.client_ip)
        self._lock_key = f"lock:{self._acct_ip_key}"

    def _log_event(self, outcome: str) -> None:
        logger.warning(
            "login_throttle tenant=platform identifier_hash=%s ip=%s outcome=%s",
            self.identifier_hash,
            self.client_ip,
            outcome,
        )

    async def check_before_login(self, turnstile_token: Optional[str] = None) -> None:
        now = time.time()
        generic_msg = "Too many failed login attempts. Please try again later."

        until = _mem_lockouts.get(self._lock_key, 0.0)
        if until > now:
            self._log_event("THROTTLED")
            raise RateLimitExceededError(retry_after=max(1, int(math.ceil(until - now))), message=generic_msg)
        _mem_lockouts.pop(self._lock_key, None)

        acct_ip_ok, acct_ip_count, acct_ip_ra = _window_check(self._acct_ip_key, ADMIN_WINDOW_SEC, ADMIN_MAX_FAILS)
        _, acct_count, acct_ra = _window_check(self._acct_key, ACCOUNT_WINDOW_SEC, ACCOUNT_CAPTCHA_THRESHOLD)
        ip_ok, ip_count, ip_ra = _window_check(self._ip_key, IP_WINDOW_SEC, IP_MAX_FAILS)

        if not acct_ip_ok:
            self._log_event("THROTTLED")
            raise RateLimitExceededError(retry_after=max(1, acct_ip_ra or BACKOFF_STEPS_SECONDS[0]), message=generic_msg)
        if not ip_ok:
            self._log_event("THROTTLED")
            raise RateLimitExceededError(retry_after=max(1, ip_ra), message=generic_msg)
        if acct_count >= ACCOUNT_HARD_CEILING:
            self._log_event("THROTTLED")
            raise RateLimitExceededError(retry_after=max(1, acct_ra or ACCOUNT_WINDOW_SEC), message=generic_msg)

        # Super-admin requires Turnstile after the first failure (>= 1) or >50% IP budget
        self.captcha_required = (
            (acct_ip_count >= 1)
            or (acct_count >= 1)
            or (ip_count > (IP_MAX_FAILS / 2))
        )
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
                )
            except Exception:
                self._log_event("CAPTCHA_REQUIRED")
                raise

    @staticmethod
    def verify_or_dummy(password_hash: Optional[str], plaintext_password: str) -> bool:
        if not password_hash:
            verify_password(plaintext_password, _get_dummy_hash())
            return False
        return verify_password(plaintext_password, password_hash)

    async def record_failure(self, outcome: str = "INVALID_CREDENTIALS") -> None:
        _, acct_ip_count, _ = _window_record(self._acct_ip_key, ADMIN_WINDOW_SEC, ADMIN_MAX_FAILS)
        _window_record(self._acct_key, ACCOUNT_WINDOW_SEC, ACCOUNT_CAPTCHA_THRESHOLD)
        _window_record(self._ip_key, IP_WINDOW_SEC, IP_MAX_FAILS)
        if acct_ip_count >= ADMIN_MAX_FAILS:
            tier = min(acct_ip_count - ADMIN_MAX_FAILS, len(BACKOFF_STEPS_SECONDS) - 1)
            _mem_lockouts[self._lock_key] = time.time() + BACKOFF_STEPS_SECONDS[tier]
        self._log_event(outcome)

    async def record_success(self) -> None:
        _mem_windows.pop(self._acct_ip_key, None)
        _mem_lockouts.pop(self._lock_key, None)

    async def fail_invalid_credentials(self, outcome: str = "INVALID_CREDENTIALS") -> None:
        await self.record_failure(outcome=outcome)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=GENERIC_LOGIN_ERROR,
        )
