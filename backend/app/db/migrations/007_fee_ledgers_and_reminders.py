"""Migration 007: Student fee ledgers, payments, and reminder logs
Creates student_fee_ledgers, fee_payments, and fee_reminder_logs.
"""
import asyncio
from sqlalchemy import text
from app.db.session import AsyncSessionLocal


async def run_migration():
    statements = [
        # 1. student_fee_ledgers table
        """
        CREATE TABLE IF NOT EXISTS student_fee_ledgers (
            id VARCHAR(50) PRIMARY KEY,
            tenant_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
            student_id VARCHAR(64) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
            academic_year_id VARCHAR(50) NOT NULL REFERENCES academic_years(id),
            fee_structure_id VARCHAR(50) REFERENCES fee_structures(id) ON DELETE SET NULL,
            total_amount NUMERIC(12, 2) NOT NULL CHECK (total_amount >= 0),
            paid_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.00 CHECK (paid_amount >= 0),
            balance_amount NUMERIC(12, 2) GENERATED ALWAYS AS (total_amount - paid_amount) STORED,
            status VARCHAR(30) NOT NULL DEFAULT 'UNPAID',
            due_date DATE NOT NULL,
            last_payment_date TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CONSTRAINT uq_student_year_ledger UNIQUE (tenant_id, student_id, academic_year_id)
        );
        """,
        "CREATE INDEX IF NOT EXISTS idx_student_fee_ledgers_tenant_student ON student_fee_ledgers(tenant_id, student_id);",
        "CREATE INDEX IF NOT EXISTS idx_student_fee_ledgers_balance ON student_fee_ledgers(tenant_id, balance_amount);",

        # 2. Drop empty legacy fee_payments if exists without ledger_id
        "DROP TABLE IF EXISTS fee_payments CASCADE;",

        # 3. Recreate fee_payments table
        """
        CREATE TABLE fee_payments (
            id VARCHAR(50) PRIMARY KEY,
            tenant_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
            ledger_id VARCHAR(50) NOT NULL REFERENCES student_fee_ledgers(id) ON DELETE CASCADE,
            student_id VARCHAR(64) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
            receipt_number VARCHAR(50) NOT NULL UNIQUE,
            amount NUMERIC(12, 2) NOT NULL CHECK (amount > 0),
            payment_mode VARCHAR(30) NOT NULL DEFAULT 'CASH',
            transaction_ref VARCHAR(100),
            paid_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            collected_by_user_id VARCHAR(64) REFERENCES users(id) ON DELETE SET NULL,
            notes TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """,
        "CREATE INDEX IF NOT EXISTS idx_fee_payments_ledger ON fee_payments(ledger_id);",
        "CREATE INDEX IF NOT EXISTS idx_fee_payments_student ON fee_payments(student_id);",

        # 4. fee_reminder_logs table
        """
        CREATE TABLE IF NOT EXISTS fee_reminder_logs (
            id VARCHAR(50) PRIMARY KEY,
            tenant_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
            ledger_id VARCHAR(50) NOT NULL REFERENCES student_fee_ledgers(id) ON DELETE CASCADE,
            student_id VARCHAR(64) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
            recipient_phone VARCHAR(20) NOT NULL,
            recipient_name VARCHAR(150),
            notified_balance NUMERIC(12, 2) NOT NULL,
            channel VARCHAR(20) NOT NULL DEFAULT 'SMS',
            message_body TEXT NOT NULL,
            delivery_status VARCHAR(30) NOT NULL DEFAULT 'SENT',
            sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """,
        "CREATE INDEX IF NOT EXISTS idx_fee_reminder_logs_ledger ON fee_reminder_logs(ledger_id);",
        "CREATE INDEX IF NOT EXISTS idx_fee_reminder_logs_sent ON fee_reminder_logs(tenant_id, sent_at DESC);",
    ]

    async with AsyncSessionLocal() as session:
        for stmt in statements:
            await session.execute(text(stmt))
        await session.commit()
        print("Migration 007 completed successfully.")


if __name__ == "__main__":
    asyncio.run(run_migration())
