"""
Migration 008: Dual contact numbers for students
Adds primary_contact_number and secondary_contact_number to student_profiles
for centralized outgoing communications (SMS/WhatsApp).
"""
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def upgrade(session: AsyncSession) -> None:
    await session.execute(text("""
        ALTER TABLE student_profiles 
        ADD COLUMN IF NOT EXISTS primary_contact_number VARCHAR(32);
    """))
    await session.execute(text("""
        ALTER TABLE student_profiles 
        ADD COLUMN IF NOT EXISTS secondary_contact_number VARCHAR(32);
    """))
    await session.execute(text("""
        UPDATE student_profiles
        SET primary_contact_number = COALESCE(student_mobile, '+919876543210'),
            secondary_contact_number = '+919876543211'
        WHERE primary_contact_number IS NULL;
    """))
    await session.commit()


async def downgrade(session: AsyncSession) -> None:
    await session.execute(text("""
        ALTER TABLE student_profiles 
        DROP COLUMN IF EXISTS primary_contact_number;
    """))
    await session.execute(text("""
        ALTER TABLE student_profiles 
        DROP COLUMN IF EXISTS secondary_contact_number;
    """))
    await session.commit()
