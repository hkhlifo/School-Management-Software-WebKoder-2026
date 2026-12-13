import asyncio
import asyncpg
import os

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres@localhost:5432/sms_db"
)

async def run_migration():
    print("Connecting to database...")
    conn = await asyncpg.connect(DATABASE_URL)
    tr = conn.transaction()
    await tr.start()
    try:
        print("1. Creating student_enrollment_type enum...")
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'student_enrollment_type') THEN
                    CREATE TYPE student_enrollment_type AS ENUM ('NEW_ADMISSION', 'EXISTING', 'TRANSFER_IN', 'RTE');
                END IF;
            END$$;
        """)

        print("2. Upgrading fee_structures table...")
        await conn.execute("""
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'fee_structures' AND column_name = 'title'
                ) THEN
                    ALTER TABLE fee_structures ALTER COLUMN title DROP NOT NULL;
                END IF;
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'fee_structures' AND column_name = 'amount'
                ) THEN
                    ALTER TABLE fee_structures ALTER COLUMN amount DROP NOT NULL;
                END IF;
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'fee_structures' AND column_name = 'term'
                ) THEN
                    ALTER TABLE fee_structures ALTER COLUMN term DROP NOT NULL;
                END IF;
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'fee_structures' AND column_name = 'due_date'
                ) THEN
                    ALTER TABLE fee_structures ALTER COLUMN due_date DROP NOT NULL;
                END IF;
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'fee_structures' AND column_name = 'version'
                ) THEN
                    ALTER TABLE fee_structures ALTER COLUMN version DROP NOT NULL;
                END IF;

                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'fee_structures' AND column_name = 'tenant_id'
                ) THEN
                    ALTER TABLE fee_structures ADD COLUMN tenant_id VARCHAR(50);
                END IF;

                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'fee_structures' AND column_name = 'name'
                ) THEN
                    ALTER TABLE fee_structures ADD COLUMN name VARCHAR(150);
                END IF;

                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'fee_structures' AND column_name = 'code'
                ) THEN
                    ALTER TABLE fee_structures ADD COLUMN code VARCHAR(50);
                END IF;

                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'fee_structures' AND column_name = 'enrollment_type'
                ) THEN
                    ALTER TABLE fee_structures ADD COLUMN enrollment_type VARCHAR(32) NOT NULL DEFAULT 'EXISTING';
                END IF;

                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'fee_structures' AND column_name = 'version_number'
                ) THEN
                    ALTER TABLE fee_structures ADD COLUMN version_number INT NOT NULL DEFAULT 1;
                END IF;

                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'fee_structures' AND column_name = 'is_locked'
                ) THEN
                    ALTER TABLE fee_structures ADD COLUMN is_locked BOOLEAN NOT NULL DEFAULT FALSE;
                END IF;
            END$$;
        """)

        # Backfill existing fee_structures
        await conn.execute("""
            UPDATE fee_structures 
            SET tenant_id = 'sch-main' 
            WHERE tenant_id IS NULL;

            UPDATE fee_structures 
            SET name = COALESCE(title, 'Consolidated Fee Structure') 
            WHERE name IS NULL OR name = '';

            UPDATE fee_structures 
            SET code = UPPER(REPLACE(SUBSTRING(COALESCE(name, 'FS') FROM 1 FOR 15), ' ', '_')) || '_' || SUBSTRING(id FROM 1 FOR 6)
            WHERE code IS NULL OR code = '';

            UPDATE fee_structures 
            SET version_number = COALESCE(version, 1) 
            WHERE version_number IS NULL;

            ALTER TABLE fee_structures ALTER COLUMN tenant_id SET NOT NULL;
            ALTER TABLE fee_structures ALTER COLUMN name SET NOT NULL;
            ALTER TABLE fee_structures ALTER COLUMN code SET NOT NULL;
        """)

        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_fee_structures_cohort 
            ON fee_structures (tenant_id, academic_year_id, class_id, is_active);
        """)

        print("3. Creating fee_structure_items table...")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS fee_structure_items (
                id VARCHAR(50) PRIMARY KEY DEFAULT gen_random_uuid()::varchar,
                tenant_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                fee_structure_id VARCHAR(50) NOT NULL REFERENCES fee_structures(id) ON DELETE CASCADE,
                fee_head_id VARCHAR(50) NOT NULL REFERENCES fee_heads(id) ON DELETE CASCADE,
                amount NUMERIC(12, 2) NOT NULL CHECK (amount >= 0),
                is_mandatory BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                CONSTRAINT uq_fee_structure_head UNIQUE (fee_structure_id, fee_head_id)
            );

            CREATE INDEX IF NOT EXISTS idx_fee_structure_items_struct 
            ON fee_structure_items (fee_structure_id, fee_head_id);
        """)

        print("4. Creating student_fee_assignments table...")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS student_fee_assignments (
                id VARCHAR(50) PRIMARY KEY DEFAULT gen_random_uuid()::varchar,
                tenant_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                student_id VARCHAR(50) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
                academic_year_id VARCHAR(50) NOT NULL REFERENCES academic_years(id) ON DELETE RESTRICT,
                fee_structure_id VARCHAR(50) NOT NULL REFERENCES fee_structures(id) ON DELETE CASCADE,
                custom_adjustment_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                assigned_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                CONSTRAINT uq_student_academic_structure UNIQUE (tenant_id, student_id, academic_year_id)
            );

            CREATE INDEX IF NOT EXISTS idx_student_fee_assign 
            ON student_fee_assignments (tenant_id, student_id, academic_year_id);
        """)

        # Clean legacy fee_structures with null category or dummy rows
        await conn.execute("""
            DELETE FROM fee_structures 
            WHERE fee_category_id IS NULL AND is_active = false;
        """)

        await tr.commit()
        print("Migration 006_fee_structures_and_assignments executed successfully!")
    except Exception as e:
        await tr.rollback()
        print(f"Migration failed: {e}")
        raise e
    finally:
        await conn.close()

if __name__ == "__main__":
    asyncio.run(run_migration())
