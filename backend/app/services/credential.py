import secrets
import string
from typing import Optional
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User

_ph = PasswordHasher()

SAFE_SYMBOLS = "!@#$%^&*-_=+"
ALPHABET = string.ascii_letters + string.digits + SAFE_SYMBOLS


class CredentialService:
    @staticmethod
    def generate_temporary_password(length: int = 16) -> str:
        """
        Generates a cryptographically strong temporary password (16+ chars)
        with guaranteed entropy across uppercase, lowercase, numbers, and symbols.
        """
        if length < 16:
            length = 16

        # Guarantee at least 2 of each character group
        chars = [
            secrets.choice(string.ascii_uppercase),
            secrets.choice(string.ascii_uppercase),
            secrets.choice(string.ascii_lowercase),
            secrets.choice(string.ascii_lowercase),
            secrets.choice(string.digits),
            secrets.choice(string.digits),
            secrets.choice(SAFE_SYMBOLS),
            secrets.choice(SAFE_SYMBOLS),
        ]
        chars += [secrets.choice(ALPHABET) for _ in range(length - len(chars))]
        # Shuffle cryptographically
        shuffled = "".join(secrets.SystemRandom().sample(chars, len(chars)))
        return shuffled

    @staticmethod
    def hash_password(plaintext: str) -> str:
        return _ph.hash(plaintext)

    @staticmethod
    async def hash_password_async(plaintext: str) -> str:
        import asyncio
        return await asyncio.to_thread(_ph.hash, plaintext)

    @staticmethod
    def verify_password(password_hash: str, plaintext: str) -> bool:
        try:
            return _ph.verify(password_hash, plaintext)
        except VerifyMismatchError:
            return False
        except Exception:
            return False

    @staticmethod
    async def revoke_sessions(session: AsyncSession, user_id: str) -> int:
        """
        Increments user credential_version to invalidate active JWTs
        and cleans up refresh_tokens table.
        """
        user = await session.get(User, user_id)
        if user:
            user.credential_version = (user.credential_version or 1) + 1
            await session.flush()

        # Delete any active refresh tokens in database
        try:
            await session.execute(
                text("DELETE FROM refresh_tokens WHERE user_id = :uid"),
                {"uid": user_id},
            )
            await session.flush()
        except Exception:
            pass

        return user.credential_version if user else 1
