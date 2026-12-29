from dataclasses import dataclass
import os
from pathlib import Path
import re
import secrets
import sys
from typing import Any, Dict, List, Literal, Optional, Tuple, cast

from fastapi import Response

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)
except ImportError:
    pass

ENVIRONMENT: str = os.getenv("ENVIRONMENT", "development").strip().lower()
IS_PRODUCTION: bool = ENVIRONMENT == "production"

raw_testing = os.getenv("TESTING") == "1" or "pytest" in sys.modules
if IS_PRODUCTION and raw_testing:
    raise RuntimeError(
        "FATAL SECURITY CONFIGURATION: TESTING mode cannot be enabled when ENVIRONMENT=production. "
        "Unset TESTING or change ENVIRONMENT to development/testing."
    )
IS_TESTING: bool = False if IS_PRODUCTION else raw_testing


def parse_bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


# Session Cookie Hardening
COOKIE_NAME: str = os.getenv("COOKIE_NAME", "access_token").strip() or "access_token"
COOKIE_SECURE: bool = True if IS_PRODUCTION else parse_bool_env("COOKIE_SECURE", False)


def resolve_cookie_samesite(raw: Optional[str] = None) -> Literal["lax", "strict", "none"]:
    val = (raw if raw is not None else os.getenv("COOKIE_SAMESITE", "lax")).strip().lower()
    if val in {"lax", "strict", "none"}:
        return cast(Literal["lax", "strict", "none"], val)
    return "lax"


def resolve_cookie_domain(raw: Optional[str] = None) -> Optional[str]:
    if IS_TESTING and raw is None:
        return None
    val = (raw if raw is not None else os.getenv("COOKIE_DOMAIN", "")).strip()
    if not val or val.lower() in {"localhost", "127.0.0.1", "none", "null"}:
        return None
    return val


COOKIE_SAMESITE: Literal["lax", "strict", "none"] = resolve_cookie_samesite()
COOKIE_DOMAIN: Optional[str] = resolve_cookie_domain()


def get_cookie_settings(
    *,
    secure_override: Optional[bool] = None,
    samesite_override: Optional[str] = None,
    domain_override: Optional[str] = None,
) -> Dict[str, Any]:
    secure = COOKIE_SECURE if secure_override is None else secure_override
    samesite = resolve_cookie_samesite(samesite_override)
    if samesite == "none" and secure_override is None and IS_PRODUCTION:
        secure = True
    domain = resolve_cookie_domain(domain_override) if domain_override is not None else COOKIE_DOMAIN

    settings: Dict[str, Any] = {
        "httponly": True,
        "secure": secure,
        "samesite": samesite,
    }
    if domain:
        settings["domain"] = domain
    return settings


def set_session_cookie(
    response: Response,
    *,
    key: str,
    value: str,
    max_age: int,
    path: str = "/",
    domain_override: Optional[str] = None,
) -> None:
    response.set_cookie(
        key=key,
        value=value,
        max_age=max_age,
        path=path,
        **get_cookie_settings(domain_override=domain_override),
    )


def clear_session_cookie(
    response: Response,
    *,
    key: str,
    path: str = "/",
    domain_override: Optional[str] = None,
) -> None:
    cfg = get_cookie_settings(domain_override=domain_override)
    kwargs: Dict[str, Any] = {
        "key": key,
        "path": path,
        "httponly": cfg["httponly"],
        "secure": cfg["secure"],
        "samesite": cfg["samesite"],
    }
    if "domain" in cfg:
        kwargs["domain"] = cfg["domain"]
    response.delete_cookie(**kwargs)


# Dynamic CORS Validation (supports primary domains + wildcard school subdomains)
def _wildcard_origin_to_regex(origin_pattern: str) -> str:
    scheme, rest = origin_pattern.split("://", 1)
    host = rest.removeprefix("*.")
    return rf"^{re.escape(scheme)}://[a-zA-Z0-9-]+\.{re.escape(host)}$"


def parse_cors_settings(
    raw_origins: Optional[str] = None,
    raw_regex: Optional[str] = None,
) -> Tuple[List[str], Optional[str]]:
    source = (
        raw_origins
        if raw_origins is not None
        else (
            os.getenv("FRONTEND_CORS_ORIGINS")
            or os.getenv("CORS_ORIGINS")
            or "http://localhost:3000,http://127.0.0.1:3000"
        )
    )
    exact_origins: List[str] = []
    regex_parts: List[str] = []

    for item in source.split(","):
        origin = item.strip().rstrip("/")
        if not origin:
            continue
        if "://*." in origin:
            regex_parts.append(_wildcard_origin_to_regex(origin))
        else:
            exact_origins.append(origin)

    explicit_regex = (
        raw_regex if raw_regex is not None else os.getenv("CORS_ALLOW_ORIGIN_REGEX", "")
    ).strip()
    if explicit_regex:
        regex_parts.append(explicit_regex)

    combined_regex = "|".join(f"(?:{p})" for p in regex_parts) if regex_parts else None
    return exact_origins, combined_regex


# Dedicated secret for HMAC signing of presigned storage download URLs (separate from JWT auth)
STORAGE_PRESIGN_SECRET: str = os.getenv("STORAGE_PRESIGN_SECRET", "").strip()
if not STORAGE_PRESIGN_SECRET:
    if IS_PRODUCTION:
        raise RuntimeError(
            "FATAL SECURITY CONFIGURATION: STORAGE_PRESIGN_SECRET must be set in production."
        )
    STORAGE_PRESIGN_SECRET = secrets.token_hex(32)

# Cloudflare R2 Object Storage settings (optional in local sandbox mode)
R2_ACCOUNT_ID: Optional[str] = os.getenv("R2_ACCOUNT_ID") or None
R2_ACCESS_KEY_ID: Optional[str] = os.getenv("R2_ACCESS_KEY_ID") or None
R2_SECRET_ACCESS_KEY: Optional[str] = os.getenv("R2_SECRET_ACCESS_KEY") or None
R2_BUCKET_NAME: Optional[str] = os.getenv("R2_BUCKET_NAME") or None

# Trusted Reverse-Proxy & Cloudflare Client IP Resolution
# Official Cloudflare IP lists (keep synchronized from):
#   IPv4: https://www.cloudflare.com/ips-v4
#   IPv6: https://www.cloudflare.com/ips-v6
# Override at runtime via CLOUDFLARE_IP_CIDRS or TRUSTED_PROXY_CIDRS env vars.
DEFAULT_CLOUDFLARE_IP_CIDRS: List[str] = [
    # IPv4 (https://www.cloudflare.com/ips-v4)
    "173.245.48.0/20",
    "103.21.244.0/22",
    "103.22.200.0/22",
    "103.31.4.0/22",
    "141.101.64.0/18",
    "108.162.192.0/18",
    "190.93.240.0/20",
    "188.114.96.0/20",
    "197.234.240.0/22",
    "198.41.128.0/17",
    "162.158.0.0/15",
    "104.16.0.0/13",
    "104.24.0.0/14",
    "172.64.0.0/13",
    "131.0.72.0/22",
    # IPv6 (https://www.cloudflare.com/ips-v6)
    "2400:cb00::/32",
    "2606:4700::/32",
    "2803:f800::/32",
    "2405:b500::/32",
    "2405:8100::/32",
    "2a06:98c0::/29",
    "2c0f:f248::/32",
]


def parse_cidr_list_env(name: str, default: List[str]) -> List[str]:
    raw = os.getenv(name)
    if raw is None:
        return list(default)
    return [item.strip() for item in raw.split(",") if item.strip()]


TRUST_CLOUDFLARE: bool = parse_bool_env("TRUST_CLOUDFLARE", True)
CLOUDFLARE_IP_CIDRS: List[str] = parse_cidr_list_env(
    "CLOUDFLARE_IP_CIDRS",
    DEFAULT_CLOUDFLARE_IP_CIDRS,
)
TRUSTED_PROXY_CIDRS: List[str] = parse_cidr_list_env(
    "TRUSTED_PROXY_CIDRS",
    CLOUDFLARE_IP_CIDRS if TRUST_CLOUDFLARE else [],
)


# Policy-Based Rate Limiting Configuration
@dataclass(frozen=True)
class RateLimitPolicy:
    name: str
    max_requests: int
    window_seconds: int
    key_template: str
    fail_mode: Literal["closed", "open"] = "closed"


def _parse_int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        val = int(raw.strip())
        return val if val > 0 else default
    except ValueError:
        return default


def _build_policy(
    name: str,
    default_max: int,
    default_window: int,
    key_template: str,
    fail_mode: Literal["closed", "open"] = "closed",
) -> RateLimitPolicy:
    return RateLimitPolicy(
        name=name,
        max_requests=_parse_int_env(f"RATE_LIMIT_{name}_MAX", default_max),
        window_seconds=_parse_int_env(f"RATE_LIMIT_{name}_WINDOW", default_window),
        key_template=key_template,
        fail_mode=fail_mode,
    )


RATE_LIMIT_POLICIES: Dict[str, RateLimitPolicy] = {
    "SCHOOL_LOOKUP_OK": _build_policy("SCHOOL_LOOKUP_OK", 200, 3600, "{ip}", fail_mode="open"),
    "SCHOOL_LOOKUP_NOT_FOUND": _build_policy("SCHOOL_LOOKUP_NOT_FOUND", 15, 3600, "{ip}", fail_mode="open"),
    "LOGIN_FAIL_ACCOUNT_IP": _build_policy("LOGIN_FAIL_ACCOUNT_IP", 5, 900, "{tenant}:{account}:{ip}", fail_mode="closed"),
    "LOGIN_FAIL_ACCOUNT": _build_policy("LOGIN_FAIL_ACCOUNT", 20, 3600, "{tenant}:{account}", fail_mode="closed"),
    "LOGIN_FAIL_IP": _build_policy("LOGIN_FAIL_IP", 60, 900, "{ip}", fail_mode="closed"),
    "OTP_VERIFY_ATTEMPTS": _build_policy("OTP_VERIFY_ATTEMPTS", 5, 600, "{tenant}:{challenge_id}", fail_mode="closed"),
    "OTP_CHALLENGE_PHONE": _build_policy("OTP_CHALLENGE_PHONE", 3, 3600, "{tenant}:{phone}", fail_mode="closed"),
    "OTP_CHALLENGE_IP": _build_policy("OTP_CHALLENGE_IP", 20, 3600, "{ip}", fail_mode="closed"),
    "ADMIN_LOGIN_FAIL": _build_policy("ADMIN_LOGIN_FAIL", 3, 900, "{account}:{ip}", fail_mode="closed"),
    "EMAIL_VERIFY_GUARDIAN": _build_policy("EMAIL_VERIFY_GUARDIAN", 5, 3600, "{school_id}:{identity}", fail_mode="closed"),
    "EMAIL_VERIFY_IP": _build_policy("EMAIL_VERIFY_IP", 20, 3600, "{ip}", fail_mode="closed"),
    "EMAIL_VERIFY_SCHOOL": _build_policy("EMAIL_VERIFY_SCHOOL", 200, 3600, "{school_id}", fail_mode="closed"),
    "EMAIL_VERIFY_CONFIRM_IP": _build_policy("EMAIL_VERIFY_CONFIRM_IP", 30, 300, "{ip}", fail_mode="closed"),
    "EMAIL_VERIFY_BULK_SCHOOL": _build_policy("EMAIL_VERIFY_BULK_SCHOOL", 20, 3600, "{school_id}", fail_mode="closed"),
    "EMAIL_VERIFY_BULK_ADMIN": _build_policy("EMAIL_VERIFY_BULK_ADMIN", 10, 3600, "{school_id}:{user_id}", fail_mode="closed"),
}

_DEV_EPHEMERAL_RL_SECRET: Optional[str] = None


def get_rate_limit_hmac_secret() -> str:
    """Return HMAC secret from RATE_LIMIT_HMAC_SECRET env; fail fast in non-dev if missing."""
    global _DEV_EPHEMERAL_RL_SECRET
    env_secret = os.getenv("RATE_LIMIT_HMAC_SECRET", "").strip()
    if env_secret:
        return env_secret
    if ENVIRONMENT not in {"dev", "development", "local", "test", "testing"} or IS_PRODUCTION:
        raise RuntimeError(
            "FATAL SECURITY CONFIGURATION: RATE_LIMIT_HMAC_SECRET environment variable must be set in production."
        )
    if _DEV_EPHEMERAL_RL_SECRET is None:
        _DEV_EPHEMERAL_RL_SECRET = secrets.token_hex(32)
    return _DEV_EPHEMERAL_RL_SECRET


# Cloudflare Turnstile Bot Verification Settings
TURNSTILE_SECRET_KEY: str = os.getenv("TURNSTILE_SECRET_KEY", "").strip()
TURNSTILE_SITE_KEY: str = os.getenv("TURNSTILE_SITE_KEY", "").strip()
TURNSTILE_HOSTNAMES: List[str] = [
    h.strip().lower()
    for h in os.getenv("TURNSTILE_HOSTNAMES", "").split(",")
    if h.strip()
]

# Email Ownership Verification Settings (trusted base URL; never derived from HTTP Host header)
EMAIL_VERIFICATION_BASE_URL: str = (
    os.getenv("EMAIL_VERIFICATION_BASE_URL", "http://localhost:3000").strip()
    or "http://localhost:3000"
)
EMAIL_VERIFICATION_TTL_HOURS: int = _parse_int_env("EMAIL_VERIFICATION_TTL_HOURS", 48)
EMAIL_VERIFICATION_RESEND_COOLDOWN_SECONDS: int = _parse_int_env(
    "EMAIL_VERIFICATION_RESEND_COOLDOWN_SECONDS", 60
)
EMAIL_VERIFICATION_BULK_BATCH_SIZE: int = _parse_int_env(
    "EMAIL_VERIFICATION_BULK_BATCH_SIZE", 100
)
# Most real emails one school may send in 24 hours. A school can lower it for itself, not raise it.
SES_SCHOOL_DAILY_LIMIT: int = _parse_int_env("SES_SCHOOL_DAILY_LIMIT", 2000)
# Optional WebKoder domain for schools without their own. Each school sends from <slug>.<this domain>.
SES_MANAGED_DOMAIN: str = os.getenv("SES_MANAGED_DOMAIN", "").strip().lower().strip(".")
