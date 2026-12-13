import argparse
import asyncio
import os
import sys
from sqlalchemy import text
from app.core.config import IS_PRODUCTION
from app.db.session import AsyncSessionLocal
from app.services.credential import CredentialService

async def create_or_reset_admin(
    email: str | None = None,
    password: str | None = None,
    name: str = "System Administrator",
    school_id: str = "sch-main",
):
    email = email or os.getenv("INITIAL_ADMIN_EMAIL") or os.getenv("ADMIN_EMAIL")
    password = password or os.getenv("INITIAL_ADMIN_PASSWORD") or os.getenv("ADMIN_PASSWORD")

    if not email:
        if IS_PRODUCTION:
            raise RuntimeError("ADMIN_EMAIL or INITIAL_ADMIN_EMAIL environment variable must be set in production.")
        email = "admin@school.edu"

    if not password:
        if IS_PRODUCTION:
            raise RuntimeError("ADMIN_PASSWORD or INITIAL_ADMIN_PASSWORD environment variable must be set in production.")
        password = "DevAdminChangeMe!2025"

    if IS_PRODUCTION:
        if password in {"admin123", "Admin@12345", "password", "DevAdminChangeMe!2025"} or len(password) < 12:
            raise RuntimeError("Weak or default admin password is strictly prohibited in production. Minimum 12 characters required.")

    async with AsyncSessionLocal() as session:
        # Check school exists
        sch_res = await session.execute(
            text("SELECT id FROM schools WHERE id = :sid"),
            {"sid": school_id}
        )
        if not sch_res.fetchone():
            await session.execute(
                text("""
                    INSERT INTO schools (id, name, code, is_active, created_at, updated_at)
                    VALUES (:id, 'Main Academic Campus', 'SCH-MAIN', true, NOW(), NOW())
                    ON CONFLICT (id) DO NOTHING;
                """),
                {"id": school_id}
            )

        pw_hash = CredentialService.hash_password(password)
        await session.execute(
            text("""
                INSERT INTO users (
                    id, school_id, user_type, name, email, username,
                    password_hash, is_active, must_change_password,
                    account_status, credential_version, created_at, updated_at
                ) VALUES (
                    'usr-admin-root', :school_id, 'admin', :name, :email, 'admin',
                    :pw_hash, true, true, 'ACTIVE', 1, NOW(), NOW()
                )
                ON CONFLICT (id) DO UPDATE SET
                    email = EXCLUDED.email,
                    password_hash = EXCLUDED.password_hash,
                    is_active = true,
                    must_change_password = true,
                    credential_version = users.credential_version + 1,
                    updated_at = NOW();
            """),
            {
                "school_id": school_id,
                "name": name,
                "email": email,
                "pw_hash": pw_hash,
            }
        )
        await session.commit()
        print(f"Admin account configured:")
        print(f"  Email: {email}")
        print(f"  Role:  admin")
        print(f"  Must change password on first login: true")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Bootstrap or reset system administrator account.")
    parser.add_argument("--email", help="Administrator email address")
    parser.add_argument("--password", help="Administrator password")
    parser.add_argument("--school-id", default="sch-main", help="Tenant school ID")
    parser.add_argument("--name", default="System Administrator", help="Administrator display name")
    args = parser.parse_args()
    asyncio.run(create_or_reset_admin(
        email=args.email,
        password=args.password,
        name=args.name,
        school_id=args.school_id,
    ))
