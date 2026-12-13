"""
Non-destructive Super-Admin Credential Manager.

Safely adds or updates a Super-Admin account (email + Argon2id password hash)
across BOTH databases without touching or deleting any school/tenant data:
  1. super_admin_db -> super_admins table (Control Plane on port 8001 / 3001)
  2. sms_db         -> users table (Main ERP Super-Admin on port 8000 / 3000)

Usage:
    python backend/scripts/set_super_admin.py --email you@example.com --password "YourStrongPassword@123"
    python backend/scripts/set_super_admin.py   # interactive prompt
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import os
from pathlib import Path
import sys
import uuid

import asyncpg
from argon2 import PasswordHasher
from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / "backend" / ".env", override=False)

_ph = PasswordHasher()


def _normalize_pg_url(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://")


def _get_db_urls() -> tuple[str, str]:
    sms_url = _normalize_pg_url(
        os.getenv(
            "DATABASE_URL",
            "postgresql://postgres@localhost:5432/sms_db",
        )
    )
    sa_env_url = os.getenv("SUPER_ADMIN_DATABASE_URL")
    if not sa_env_url:
        sa_env_file = REPO_ROOT / "super_admin" / "backend" / ".env"
        if sa_env_file.exists():
            for line in sa_env_file.read_text(encoding="utf-8").splitlines():
                if line.strip().startswith("DATABASE_URL="):
                    sa_env_url = line.split("=", 1)[1].strip()
                    break
    sa_url = _normalize_pg_url(
        sa_env_url or "postgresql://postgres@localhost:5432/super_admin_db"
    )
    return sa_url, sms_url


async def upsert_super_admin_db(url: str, email: str, pw_hash: str, full_name: str) -> bool:
    try:
        conn = await asyncpg.connect(url, timeout=5)
    except Exception as exc:
        print(f"[super_admin_db] Could not connect: {exc}")
        return False

    try:
        # Ensure token_version column exists (idempotent migration for older super_admins tables)
        await conn.execute(
            "ALTER TABLE super_admins ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 1;"
        )
        existing = await conn.fetchrow(
            "SELECT id FROM super_admins WHERE lower(email) = $1;",
            email,
        )
        if existing:
            await conn.execute(
                """
                UPDATE super_admins
                SET email = $1, password_hash = $2, full_name = $3,
                    token_version = COALESCE(token_version, 1) + 1
                WHERE id = $4;
                """,
                email,
                pw_hash,
                full_name,
                existing["id"],
            )
            print(f"[super_admin_db] Updated super-admin password for: {email}")
        else:
            await conn.execute(
                """
                INSERT INTO super_admins (id, email, full_name, password_hash, token_version, created_at)
                VALUES ($1, $2, $3, $4, 1, NOW());
                """,
                uuid.uuid4(),
                email,
                full_name,
                pw_hash,
            )
            print(f"[super_admin_db] Added new super-admin: {email}")
        return True
    finally:
        await conn.close()


async def upsert_sms_db(url: str, email: str, pw_hash: str, full_name: str) -> bool:
    try:
        conn = await asyncpg.connect(url, timeout=5)
    except Exception as exc:
        print(f"[sms_db] Could not connect: {exc}")
        return False

    try:
        existing = await conn.fetchrow(
            """
            SELECT id FROM users
            WHERE user_type = 'super_admin'
              AND school_id IS NULL
              AND (lower(email) = $1 OR normalized_email = $1);
            """,
            email,
        )
        if existing:
            await conn.execute(
                """
                UPDATE users
                SET email = $1,
                    normalized_email = $1,
                    username = $1,
                    name = $2,
                    password_hash = $3,
                    is_active = TRUE,
                    account_status = 'ACTIVE',
                    must_change_password = FALSE,
                    credential_version = COALESCE(credential_version, 1) + 1,
                    updated_at = NOW()
                WHERE id = $4;
                """,
                email,
                full_name,
                pw_hash,
                existing["id"],
            )
            print(f"[sms_db] Updated super-admin password for: {email}")
        else:
            sa_id = f"usr-sa-{uuid.uuid4().hex[:12]}"
            await conn.execute(
                """
                INSERT INTO users (
                    id, school_id, user_type, name, email, normalized_email, username,
                    password_hash, is_active, must_change_password, account_status,
                    credential_version, created_at, updated_at
                )
                VALUES (
                    $1, NULL, 'super_admin', $2, $3, $3, $3,
                    $4, TRUE, FALSE, 'ACTIVE', 1, NOW(), NOW()
                );
                """,
                sa_id,
                full_name,
                email,
                pw_hash,
            )
            print(f"[sms_db] Added new super-admin: {email}")
        return True
    finally:
        await conn.close()


async def run(email: str, password: str, full_name: str) -> int:
    normalized_email = email.strip().lower()
    if not normalized_email or "@" not in normalized_email or "." not in normalized_email.split("@")[-1]:
        print("Error: Please provide a valid email address.", file=sys.stderr)
        return 1
    if len(password) < 13 or password == "CHANGE_ME_STRONG_PASSWORD_12_CHARS_MIN":
        print("Error: Password must be at least 13 characters long and must differ from the example password.", file=sys.stderr)
        return 1

    pw_hash = _ph.hash(password)
    sa_url, sms_url = _get_db_urls()

    ok_sa = await upsert_super_admin_db(sa_url, normalized_email, pw_hash, full_name.strip() or "Platform Owner")
    ok_sms = await upsert_sms_db(sms_url, normalized_email, pw_hash, full_name.strip() or "Platform Owner")

    if not ok_sa and not ok_sms:
        print(
            "\nFailed to connect to PostgreSQL on localhost:5432. "
            "Please start PostgreSQL / Docker first and re-run this script.",
            file=sys.stderr,
        )
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Safely add or update a Super-Admin email & password across super_admin_db and sms_db."
    )
    parser.add_argument("--email", help="Super-Admin email address")
    parser.add_argument("--password", help="Super-Admin password (min 8 chars, 12+ recommended)")
    parser.add_argument("--name", default="Platform Owner", help="Super-Admin display name")
    args = parser.parse_args()

    email = args.email or input("Super-Admin Email: ").strip()
    password = args.password or getpass.getpass("Super-Admin Password: ")
    return asyncio.run(run(email, password, args.name))


if __name__ == "__main__":
    raise SystemExit(main())
