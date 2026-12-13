from datetime import datetime, timezone
import hashlib
import hmac
import logging
import math
import secrets
import time
import unicodedata
from typing import Dict, List, Optional, Tuple
import uuid

from fastapi import HTTPException, status
import redis.asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import config as app_config
from app.core.tenant_context import current_tenant_ctx, resolve_active_school_id
from app.models.student_lifecycle import (
    GuardianPermission,
    GuardianProfile,
    GuardianRelationship,
    GuardianVerificationStatus,
)
from app.services import student_rate_limit as rl_mod
from app.services.student_rate_limit import get_redis_client

logger = logging.getLogger("app.otp")

OTP_TTL_SECONDS = 300          # 5 minutes
OTP_MAX_ATTEMPTS = 5           # Invalidate permanently after 5 wrong attempts
OTP_RESEND_COOLDOWN_SECONDS = 30

# Dev-only in-memory stores when Redis is unreachable in development/test
_mem_otps: Dict[str, Tuple[float, str]] = {}
_mem_otp_attempts: Dict[str, Tuple[float, int]] = {}
_mem_otp_cooldowns: Dict[str, float] = {}


def _resolve_otp_tenant_scope(tenant_id: Optional[str] = None) -> str:
    active_ctx = current_tenant_ctx.get()
    raw = (
        tenant_id
        or (str(active_ctx) if active_ctx else None)
        or resolve_active_school_id()
        or "global"
    )
    return unicodedata.normalize("NFKC", str(raw)).strip().lower() or "global"


def _normalize_contact(raw: str) -> str:
    return unicodedata.normalize("NFKC", raw or "").strip().lower()


def _hash_otp_code(code: str) -> str:
    secret = app_config.get_rate_limit_hmac_secret()
    return hmac.new(
        secret.encode("utf-8"),
        code.strip().encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


class GuardianService:
    @staticmethod
    def derive_otp_cache_key(challenge_id: str, tenant_id: Optional[str] = None) -> str:
        scope = _resolve_otp_tenant_scope(tenant_id)
        return f"{scope}:otp:challenge:{challenge_id}"

    @staticmethod
    def derive_resend_cooldown_key(phone_or_email: str, tenant_id: Optional[str] = None) -> str:
        scope = _resolve_otp_tenant_scope(tenant_id)
        norm_contact = _normalize_contact(phone_or_email)
        secret = app_config.get_rate_limit_hmac_secret()
        digest = hmac.new(
            secret.encode("utf-8"),
            f"{scope}:{norm_contact}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()[:32]
        return f"{scope}:otp:cooldown:{digest}"

    @staticmethod
    async def get_resend_cooldown_remaining(
        phone_or_email: str,
        tenant_id: Optional[str] = None,
    ) -> int:
        cd_key = GuardianService.derive_resend_cooldown_key(phone_or_email, tenant_id=tenant_id)
        try:
            r = get_redis_client()
            ttl = await r.ttl(cd_key)
            return int(ttl) if ttl and ttl > 0 else 0
        except (aioredis.RedisError, ConnectionError, TimeoutError, OSError) as exc:
            if rl_mod._is_dev_environment():
                now = time.time()
                until = _mem_otp_cooldowns.get(cd_key, 0.0)
                if until > now:
                    return max(1, int(math.ceil(until - now)))
                _mem_otp_cooldowns.pop(cd_key, None)
                return 0
            logger.critical("CRITICAL: Redis unavailable checking OTP cooldown (%s).", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Verification service temporarily unavailable. Please try again shortly.",
            )

    @staticmethod
    async def set_resend_cooldown(
        phone_or_email: str,
        tenant_id: Optional[str] = None,
        cooldown_seconds: int = OTP_RESEND_COOLDOWN_SECONDS,
    ) -> None:
        cd_key = GuardianService.derive_resend_cooldown_key(phone_or_email, tenant_id=tenant_id)
        try:
            r = get_redis_client()
            await r.setex(cd_key, cooldown_seconds, "1")
        except (aioredis.RedisError, ConnectionError, TimeoutError, OSError) as exc:
            if rl_mod._is_dev_environment():
                _mem_otp_cooldowns[cd_key] = time.time() + cooldown_seconds
                return
            logger.critical("CRITICAL: Redis unavailable setting OTP cooldown (%s).", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Verification service temporarily unavailable. Please try again shortly.",
            )

    @staticmethod
    async def create_otp_challenge(phone_or_email: str, tenant_id: Optional[str] = None) -> str:
        challenge_id = f"otp-{uuid.uuid4().hex[:16]}"
        code = f"{secrets.randbelow(900000) + 100000}"
        code_hash = _hash_otp_code(code)
        key = GuardianService.derive_otp_cache_key(challenge_id, tenant_id=tenant_id)
        payload_val = f"{phone_or_email}:{code_hash}"

        try:
            r = get_redis_client()
            await r.setex(key, OTP_TTL_SECONDS, payload_val)
        except (aioredis.RedisError, ConnectionError, TimeoutError, OSError) as exc:
            if rl_mod._is_dev_environment():
                logger.warning("Redis unavailable creating OTP challenge (%s); using dev in-memory store.", type(exc).__name__)
                _mem_otps[key] = (time.time() + OTP_TTL_SECONDS, payload_val)
            else:
                logger.critical("CRITICAL: Redis unavailable creating OTP challenge (%s); failing CLOSED.", type(exc).__name__)
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Verification service temporarily unavailable. Please try again shortly.",
                )

        return challenge_id

    @staticmethod
    async def verify_otp_challenge(
        challenge_id: str,
        submitted_code: str,
        allowed_identities: Optional[List[str]] = None,
        tenant_id: Optional[str] = None,
    ) -> bool:
        key = GuardianService.derive_otp_cache_key(challenge_id, tenant_id=tenant_id)
        attempts_key = f"{key}:attempts"

        try:
            r = get_redis_client()
            submitted_hash = _hash_otp_code(submitted_code)
            allowed_list = list(allowed_identities) if allowed_identities is not None else []
            lua_script = """
            local stored = redis.call('GET', KEYS[1])
            if not stored then return 0 end
            local attempts = redis.call('INCR', KEYS[2])
            if attempts == 1 then
                redis.call('EXPIRE', KEYS[2], tonumber(ARGV[1]))
            end
            if attempts > tonumber(ARGV[2]) then
                redis.call('DEL', KEYS[1])
                return 0
            end
            local sep = string.match(stored, '^.*():')
            if not sep then
                return 0
            end
            local identity = string.sub(stored, 1, sep - 1)
            local expected_hash = string.sub(stored, sep + 1)
            local identity_ok = (#ARGV == 3)
            if not identity_ok then
                for i = 4, #ARGV do
                    if ARGV[i] == identity then
                        identity_ok = true
                        break
                    end
                end
            end
            if identity_ok and expected_hash == ARGV[3] then
                redis.call('DEL', KEYS[1], KEYS[2])
                return 1
            end
            if attempts >= tonumber(ARGV[2]) then
                redis.call('DEL', KEYS[1])
            end
            return 0
            """
            # Fallback to Python compare if allowed_identities is None vs empty
            if allowed_identities is None:
                res = await r.eval(
                    lua_script,
                    2,
                    key,
                    attempts_key,
                    str(OTP_TTL_SECONDS),
                    str(OTP_MAX_ATTEMPTS),
                    submitted_hash,
                )
                return bool(res)
            elif len(allowed_list) == 0:
                return False
            else:
                res = await r.eval(
                    lua_script,
                    2,
                    key,
                    attempts_key,
                    str(OTP_TTL_SECONDS),
                    str(OTP_MAX_ATTEMPTS),
                    submitted_hash,
                    *allowed_list,
                )
                return bool(res)

        except (aioredis.RedisError, ConnectionError, TimeoutError, OSError) as exc:
            if not rl_mod._is_dev_environment():
                logger.critical(
                    "CRITICAL: Redis unavailable verifying OTP challenge (%s); failing CLOSED.",
                    type(exc).__name__,
                )
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Verification service temporarily unavailable. Please try again shortly.",
                )

            logger.warning(
                "Redis unavailable verifying OTP challenge (%s); using dev in-memory store.",
                type(exc).__name__,
            )
            now = time.time()
            entry = _mem_otps.get(key)
            if not entry:
                return False
            expires_at, stored = entry
            if now >= expires_at:
                _mem_otps.pop(key, None)
                _mem_otp_attempts.pop(attempts_key, None)
                return False

            att_exp, att_cnt = _mem_otp_attempts.get(attempts_key, (expires_at, 0))
            if now >= att_exp:
                att_cnt = 0
            attempts = att_cnt + 1
            _mem_otp_attempts[attempts_key] = (expires_at, attempts)

            if attempts > OTP_MAX_ATTEMPTS:
                _mem_otps.pop(key, None)
                return False

            identity, expected_hash = stored.rsplit(":", 1)
            identity_ok = allowed_identities is None or identity in allowed_identities
            submitted_hash = _hash_otp_code(submitted_code)
            code_ok = hmac.compare_digest(submitted_hash, expected_hash)

            if identity_ok and code_ok:
                _mem_otps.pop(key, None)
                _mem_otp_attempts.pop(attempts_key, None)
                return True

            if attempts >= OTP_MAX_ATTEMPTS:
                _mem_otps.pop(key, None)
            return False

    @staticmethod
    async def approve_guardian_relationship(
        session: AsyncSession,
        school_id: str,
        relationship_id: str,
        actor_user_id: str,
    ) -> GuardianRelationship:
        stmt = (
            select(GuardianRelationship)
            .where(
                GuardianRelationship.id == relationship_id,
                GuardianRelationship.school_id == school_id,
            )
        )
        res = await session.execute(stmt)
        rel = res.scalar_one_or_none()
        if not rel:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Guardian relationship not found.")

        rel.verification_status = GuardianVerificationStatus.ADMIN_APPROVED
        rel.approved_by = actor_user_id
        rel.approved_at = datetime.now(timezone.utc)
        await session.flush()
        return rel

    @staticmethod
    async def check_guardian_permission(
        session: AsyncSession,
        school_id: str,
        guardian_user_id: str,
        student_id: str,
        required_permission: str,
    ) -> bool:
        stmt = (
            select(GuardianPermission.id)
            .join(GuardianRelationship, GuardianPermission.guardian_relationship_id == GuardianRelationship.id)
            .join(GuardianProfile, GuardianRelationship.guardian_profile_id == GuardianProfile.id)
            .where(
                GuardianRelationship.school_id == school_id,
                GuardianProfile.user_id == guardian_user_id,
                GuardianRelationship.student_id == student_id,
                GuardianRelationship.status == "ACTIVE",
                GuardianRelationship.verification_status.in_([
                    GuardianVerificationStatus.OTP_VERIFIED,
                    GuardianVerificationStatus.ADMIN_APPROVED,
                ]),
                GuardianPermission.permission_code == required_permission,
                GuardianPermission.revoked_at.is_(None),
            )
        )
        res = await session.execute(stmt)
        return res.scalar_one_or_none() is not None
