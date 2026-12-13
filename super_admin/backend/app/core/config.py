from __future__ import annotations

import os
from pathlib import Path
import secrets
import sys
from typing import List, Optional

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parents[2]
load_dotenv(_BACKEND_DIR / ".env", override=False)


def parse_bool_env(raw: Optional[str], default: bool = False) -> bool:
    if raw is None or not str(raw).strip():
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(_BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    ENVIRONMENT: str = Field(default="development")
    DATABASE_URL: str = Field(
        default="postgresql+asyncpg://postgres@localhost:5432/super_admin_db"
    )
    ERP_DATABASE_URL: str = Field(
        default="postgresql+asyncpg://postgres@localhost:5432/sms_db"
    )
    JWT_SECRET_KEY: str = Field(default="")
    JWT_ALGORITHM: str = Field(default="HS256")
    JWT_EXPIRE_MINUTES: int = Field(default=480)

    SUPER_ADMIN_EMAIL: str = Field(default="")
    SUPER_ADMIN_PASSWORD: str = Field(default="")
    SUPER_ADMIN_NAME: str = Field(default="Platform Owner")

    FRONTEND_CORS_ORIGINS: str = Field(
        default="http://localhost:3001,http://127.0.0.1:3001"
    )
    TRUST_CLOUDFLARE: bool = Field(default=True)
    TRUSTED_PROXY_CIDRS: str = Field(
        default=(
            "173.245.48.0/20,103.21.244.0/22,103.22.200.0/22,103.31.4.0/22,"
            "141.101.64.0/18,108.162.192.0/18,190.93.240.0/20,188.114.96.0/20,"
            "197.234.240.0/22,198.41.128.0/17,162.158.0.0/15,104.16.0.0/13,"
            "104.24.0.0/14,172.64.0.0/13,131.0.72.0/22,"
            "2400:cb00::/32,2606:4700::/32,2803:f800::/32,2405:b500::/32,"
            "2405:8100::/32,2a06:98c0::/29,2c0f:f248::/32"
        )
    )
    RATE_LIMIT_HMAC_SECRET: str = Field(default="")
    TURNSTILE_SECRET_KEY: str = Field(default="")
    TURNSTILE_SITE_KEY: str = Field(default="")
    TURNSTILE_HOSTNAMES: str = Field(default="")
    COOKIE_SECURE: Optional[str] = Field(default=None)

    @property
    def turnstile_hostnames_list(self) -> List[str]:
        raw = os.getenv("TURNSTILE_HOSTNAMES", "").strip() or self.TURNSTILE_HOSTNAMES.strip()
        if not raw:
            return []
        return [h.strip().lower() for h in raw.split(",") if h.strip()]

    @property
    def trusted_proxy_cidrs_list(self) -> List[str]:
        if not self.TRUSTED_PROXY_CIDRS.strip():
            return []
        return [c.strip() for c in self.TRUSTED_PROXY_CIDRS.split(",") if c.strip()]

    @property
    def is_testing(self) -> bool:
        return os.getenv("TESTING") == "1" or "pytest" in sys.modules

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.strip().lower() == "production"

    @property
    def cookie_secure(self) -> bool:
        if self.is_production:
            return True
        raw = self.COOKIE_SECURE if self.COOKIE_SECURE is not None else os.getenv("COOKIE_SECURE")
        return parse_bool_env(raw, False)

    @property
    def cors_origins_list(self) -> List[str]:
        return [
            origin.strip().rstrip("/")
            for origin in self.FRONTEND_CORS_ORIGINS.split(",")
            if origin.strip()
        ]


settings = Settings()

if settings.is_production:
    if not settings.JWT_SECRET_KEY or len(settings.JWT_SECRET_KEY) < 32 or settings.JWT_SECRET_KEY in (
        "sa_test_secret_key_32_bytes_minimum_length_hex",
        "sa_dev_secret_key_32_bytes_minimum_length_hex",
    ):
        raise RuntimeError("FATAL: JWT_SECRET_KEY must be configured with a strong secret (at least 32 characters) in production.")
    if not settings.SUPER_ADMIN_EMAIL.strip():
        raise RuntimeError("FATAL: SUPER_ADMIN_EMAIL must be configured in production.")
    if (
        settings.SUPER_ADMIN_PASSWORD in ("", "Admin@12345")
        or len(settings.SUPER_ADMIN_PASSWORD) < 13
    ):
        raise RuntimeError("FATAL: SUPER_ADMIN_PASSWORD must be configured with a secure non-default password (at least 13 characters) in production.")
elif not settings.JWT_SECRET_KEY:
    if settings.is_testing:
        settings.JWT_SECRET_KEY = "sa_test_secret_key_32_bytes_minimum_length_hex"
    else:
        settings.JWT_SECRET_KEY = "sa_dev_secret_key_32_bytes_minimum_length_hex"

if not settings.RATE_LIMIT_HMAC_SECRET.strip():
    if settings.is_production:
        raise RuntimeError("FATAL: RATE_LIMIT_HMAC_SECRET must be configured in production.")
    settings.RATE_LIMIT_HMAC_SECRET = secrets.token_hex(32)

