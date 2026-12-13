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
        print("1. Upgrading fee_categories table...")
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'fee_categories' AND column_name = 'tenant_id'
                ) THEN
                    ALTER TABLE fee_categories ADD COLUMN tenant_id VARCHAR(50);
                END IF;

                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'fee_categories' AND column_name = 'code'
                ) THEN
                    ALTER TABLE fee_categories ADD COLUMN code VARCHAR(50);
                END IF;

                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'fee_categories' AND column_name = 'is_active'
                ) THEN
                    ALTER TABLE fee_categories ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT TRUE;
                END IF;

                ALTER TABLE fee_categories ALTER COLUMN created_at SET DEFAULT NOW();
                ALTER TABLE fee_categories ALTER COLUMN updated_at SET DEFAULT NOW();
            END$$;
        """)

        # Backfill existing fee_categories rows
        await conn.execute("""
            UPDATE fee_categories 
            SET tenant_id = 'sch-main' 
            WHERE tenant_id IS NULL;

            UPDATE fee_categories 
            SET code = 'GEN_ACAD' 
            WHERE id = 'fc-general' AND (code IS NULL OR code = '');

            UPDATE fee_categories 
            SET code = UPPER(REPLACE(SUBSTRING(name FROM 1 FOR 20), ' ', '_'))
            WHERE code IS NULL OR code = '';

            UPDATE fee_categories 
            SET created_at = NOW() WHERE created_at IS NULL;

            UPDATE fee_categories 
            SET updated_at = NOW() WHERE updated_at IS NULL;
        """)

        await conn.execute("""
            DO $$
            BEGIN
                ALTER TABLE fee_categories ALTER COLUMN tenant_id SET NOT NULL;
                ALTER TABLE fee_categories ALTER COLUMN code SET NOT NULL;

                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint WHERE conname = 'uq_fee_category_tenant_code'
                ) THEN
                    ALTER TABLE fee_categories 
                    ADD CONSTRAINT uq_fee_category_tenant_code UNIQUE (tenant_id, code);
                END IF;
            END$$;
        """)

        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_fee_categories_tenant ON fee_categories (tenant_id, is_active);

            -- Decouple legacy fee_structures FK constraint to allow safe category deletions
            ALTER TABLE fee_structures ALTER COLUMN fee_category_id DROP NOT NULL;
            ALTER TABLE fee_structures DROP CONSTRAINT IF EXISTS fee_structures_fee_category_id_fkey;
            ALTER TABLE fee_structures ADD CONSTRAINT fee_structures_fee_category_id_fkey 
                FOREIGN KEY (fee_category_id) REFERENCES fee_categories(id) ON DELETE SET NULL;
        """)

        print("2. Creating enum fee_frequency_type...")
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'fee_frequency_type') THEN
                    CREATE TYPE fee_frequency_type AS ENUM ('ONE_TIME', 'RECURRING', 'OPTIONAL');
                END IF;
            END$$;
        """)

        print("3. Creating fee_heads table...")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS fee_heads (
                id VARCHAR(50) PRIMARY KEY DEFAULT gen_random_uuid()::varchar,
                tenant_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                category_id VARCHAR(50) NOT NULL REFERENCES fee_categories(id) ON DELETE RESTRICT,
                name VARCHAR(150) NOT NULL,
                code VARCHAR(50) NOT NULL,
                frequency_type fee_frequency_type NOT NULL DEFAULT 'RECURRING',
                is_refundable BOOLEAN NOT NULL DEFAULT FALSE,
                is_taxable BOOLEAN NOT NULL DEFAULT FALSE,
                hsn_sac_code VARCHAR(20),
                gst_rate_pct NUMERIC(5, 2) DEFAULT 0.00,
                ledger_account_code VARCHAR(50) NOT NULL,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                CONSTRAINT uq_fee_head_tenant_code UNIQUE (tenant_id, code),
                CONSTRAINT chk_tax_fields CHECK (
                    (is_taxable = FALSE) OR 
                    (is_taxable = TRUE AND hsn_sac_code IS NOT NULL AND gst_rate_pct >= 0)
                )
            );

            CREATE INDEX IF NOT EXISTS idx_fee_heads_tenant_cat ON fee_heads (tenant_id, category_id, is_active);
        """)

        print("4. Seeding master fee categories and heads for sch-main...")
        await conn.execute("""
            INSERT INTO fee_categories (id, tenant_id, name, code, description, is_active, created_at, updated_at)
            VALUES 
                ('fc-academic', 'sch-main', 'Academic & Tuition Fees', 'ACADEMIC', 'Direct tuition, curriculum, and exam fees', true, NOW(), NOW()),
                ('fc-facility', 'sch-main', 'Facilities & Amenities', 'FACILITY', 'Transport, hostel, library, and campus amenities', true, NOW(), NOW()),
                ('fc-deposit', 'sch-main', 'Deposits & Caution Money', 'DEPOSIT', 'Refundable security and laboratory caution deposits', true, NOW(), NOW()),
                ('fc-activities', 'sch-main', 'Extracurricular & Activities', 'ACTIVITIES', 'Sports, clubs, arts, and cultural event fees', true, NOW(), NOW())
            ON CONFLICT (tenant_id, code) DO NOTHING;
        """)

        # Fetch category IDs
        cat_academic = await conn.fetchval("SELECT id FROM fee_categories WHERE tenant_id = 'sch-main' AND code = 'ACADEMIC'")
        cat_facility = await conn.fetchval("SELECT id FROM fee_categories WHERE tenant_id = 'sch-main' AND code = 'FACILITY'")
        cat_deposit = await conn.fetchval("SELECT id FROM fee_categories WHERE tenant_id = 'sch-main' AND code = 'DEPOSIT'")

        if cat_academic:
            await conn.execute(f"""
                INSERT INTO fee_heads (tenant_id, category_id, name, code, frequency_type, is_refundable, is_taxable, hsn_sac_code, gst_rate_pct, ledger_account_code, is_active)
                VALUES 
                    ('sch-main', '{cat_academic}', 'Composite Tuition Fee', 'TUIT_COMP', 'RECURRING', false, false, '999293', 0.00, 'INC_FEES_TUIT', true),
                    ('sch-main', '{cat_academic}', 'Admission & Registration Fee', 'ADM_ONETIME', 'ONE_TIME', false, false, '999293', 0.00, 'INC_FEES_ADM', true),
                    ('sch-main', '{cat_academic}', 'Examination Fee', 'EXAM_TERM', 'RECURRING', false, false, '999293', 0.00, 'INC_FEES_EXAM', true)
                ON CONFLICT (tenant_id, code) DO NOTHING;
            """)

        if cat_deposit:
            await conn.execute(f"""
                INSERT INTO fee_heads (tenant_id, category_id, name, code, frequency_type, is_refundable, is_taxable, hsn_sac_code, gst_rate_pct, ledger_account_code, is_active)
                VALUES 
                    ('sch-main', '{cat_deposit}', 'Caution Money (Security Deposit)', 'SEC_CAUTION', 'ONE_TIME', true, false, NULL, 0.00, 'LIAB_CAUTION_DEP', true)
                ON CONFLICT (tenant_id, code) DO NOTHING;
            """)

        if cat_facility:
            await conn.execute(f"""
                INSERT INTO fee_heads (tenant_id, category_id, name, code, frequency_type, is_refundable, is_taxable, hsn_sac_code, gst_rate_pct, ledger_account_code, is_active)
                VALUES 
                    ('sch-main', '{cat_facility}', 'School Bus Transport Fee', 'TRANS_BUS', 'OPTIONAL', false, true, '9964', 5.00, 'INC_FEES_TRANS', true),
                    ('sch-main', '{cat_facility}', 'Hostel Boarding Fee', 'HOSTEL_BOARD', 'OPTIONAL', false, true, '9963', 12.00, 'INC_FEES_HOSTEL', true)
                ON CONFLICT (tenant_id, code) DO NOTHING;
            """)

        await tr.commit()
        print("Migration 005_fee_categories_and_heads executed successfully!")
    except Exception as e:
        await tr.rollback()
        print(f"Migration failed: {e}")
        raise e
    finally:
        await conn.close()

if __name__ == "__main__":
    asyncio.run(run_migration())
