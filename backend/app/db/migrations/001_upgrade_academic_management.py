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
        print("1. Creating enum academic_lifecycle_status_enum...")
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'academic_lifecycle_status_enum') THEN
                    CREATE TYPE academic_lifecycle_status_enum AS ENUM ('PLANNED', 'ACTIVE', 'CLOSED', 'ARCHIVED');
                END IF;
            END$$;
        """)

        print("2. Upgrading academic_years table...")
        # Add school_id if not present
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'academic_years' AND column_name = 'school_id'
                ) THEN
                    ALTER TABLE academic_years ADD COLUMN school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE;
                END IF;
            END$$;
        """)

        # Backfill school_id with primary school 'sch-main'
        await conn.execute("""
            UPDATE academic_years 
            SET school_id = 'sch-main' 
            WHERE school_id IS NULL;
        """)

        # Make school_id NOT NULL
        await conn.execute("""
            ALTER TABLE academic_years ALTER COLUMN school_id SET NOT NULL;
        """)

        # Convert start_date and end_date from VARCHAR to DATE if needed
        await conn.execute("""
            DO $$
            BEGIN
                IF (SELECT data_type FROM information_schema.columns 
                    WHERE table_name = 'academic_years' AND column_name = 'start_date') != 'date' THEN
                    ALTER TABLE academic_years 
                        ALTER COLUMN start_date TYPE DATE USING start_date::date,
                        ALTER COLUMN end_date TYPE DATE USING end_date::date;
                END IF;
            END$$;
        """)

        # Loosen legacy is_current and is_active not-null
        await conn.execute("""
            ALTER TABLE academic_years ALTER COLUMN is_current DROP NOT NULL;
            ALTER TABLE academic_years ALTER COLUMN is_current SET DEFAULT false;
            ALTER TABLE academic_years ALTER COLUMN is_active DROP NOT NULL;
            ALTER TABLE academic_years ALTER COLUMN is_active SET DEFAULT true;
        """)

        # Add status enum column if not present
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'academic_years' AND column_name = 'status'
                ) THEN
                    ALTER TABLE academic_years ADD COLUMN status academic_lifecycle_status_enum;
                END IF;
            END$$;
        """)

        # Backfill status from is_current and is_active
        await conn.execute("""
            UPDATE academic_years 
            SET status = 'ACTIVE' 
            WHERE is_current = true AND status IS NULL;
            
            UPDATE academic_years 
            SET status = 'CLOSED' 
            WHERE (is_active = false OR is_current = false) AND status IS NULL;
            
            UPDATE academic_years
            SET status = 'PLANNED'
            WHERE status IS NULL;
        """)

        await conn.execute("""
            ALTER TABLE academic_years ALTER COLUMN status SET NOT NULL;
        """)

        # Add audit and concurrency fields
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'academic_years' AND column_name = 'activated_at') THEN
                    ALTER TABLE academic_years ADD COLUMN activated_at TIMESTAMPTZ;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'academic_years' AND column_name = 'activated_by') THEN
                    ALTER TABLE academic_years ADD COLUMN activated_by VARCHAR(50) REFERENCES users(id) ON DELETE SET NULL;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'academic_years' AND column_name = 'closed_at') THEN
                    ALTER TABLE academic_years ADD COLUMN closed_at TIMESTAMPTZ;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'academic_years' AND column_name = 'closed_by') THEN
                    ALTER TABLE academic_years ADD COLUMN closed_by VARCHAR(50) REFERENCES users(id) ON DELETE SET NULL;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'academic_years' AND column_name = 'close_reason') THEN
                    ALTER TABLE academic_years ADD COLUMN close_reason VARCHAR(500);
                END IF;
                IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'academic_years' AND column_name = 'created_by') THEN
                    ALTER TABLE academic_years ADD COLUMN created_by VARCHAR(50) REFERENCES users(id) ON DELETE SET NULL;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'academic_years' AND column_name = 'updated_by') THEN
                    ALTER TABLE academic_years ADD COLUMN updated_by VARCHAR(50) REFERENCES users(id) ON DELETE SET NULL;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'academic_years' AND column_name = 'version') THEN
                    ALTER TABLE academic_years ADD COLUMN version INTEGER NOT NULL DEFAULT 1;
                END IF;
            END$$;
        """)

        # Drop old global unique indexes & constraints
        await conn.execute("""
            DROP INDEX IF EXISTS uq_single_active_academic_year;
            ALTER TABLE academic_years DROP CONSTRAINT IF EXISTS academic_years_code_key;
            ALTER TABLE academic_years DROP CONSTRAINT IF EXISTS academic_years_name_key;
        """)

        # Add tenant-scoped constraints & indexes
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'uq_academic_years_school_code') THEN
                    ALTER TABLE academic_years ADD CONSTRAINT uq_academic_years_school_code UNIQUE (school_id, code);
                END IF;
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'uq_academic_years_school_name') THEN
                    ALTER TABLE academic_years ADD CONSTRAINT uq_academic_years_school_name UNIQUE (school_id, name);
                END IF;
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_academic_year_dates') THEN
                    ALTER TABLE academic_years ADD CONSTRAINT ck_academic_year_dates CHECK (start_date < end_date);
                END IF;
            END$$;
        """)

        await conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS uq_one_active_academic_year_per_school
            ON academic_years (school_id)
            WHERE status = 'ACTIVE';

            CREATE INDEX IF NOT EXISTS ix_academic_years_school_start
            ON academic_years (school_id, start_date DESC);

            CREATE INDEX IF NOT EXISTS ix_academic_years_school_status
            ON academic_years (school_id, status);
        """)

        print("3. Upgrading academic_terms table...")
        # Add school_id to academic_terms if missing
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'academic_terms' AND column_name = 'school_id'
                ) THEN
                    ALTER TABLE academic_terms ADD COLUMN school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'academic_terms' AND column_name = 'status'
                ) THEN
                    ALTER TABLE academic_terms ADD COLUMN status academic_lifecycle_status_enum NOT NULL DEFAULT 'PLANNED';
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'academic_terms' AND column_name = 'description'
                ) THEN
                    ALTER TABLE academic_terms ADD COLUMN description VARCHAR(500);
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'academic_terms' AND column_name = 'activated_at'
                ) THEN
                    ALTER TABLE academic_terms ADD COLUMN activated_at TIMESTAMPTZ;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'academic_terms' AND column_name = 'closed_at'
                ) THEN
                    ALTER TABLE academic_terms ADD COLUMN closed_at TIMESTAMPTZ;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'academic_terms' AND column_name = 'updated_by_user_id'
                ) THEN
                    ALTER TABLE academic_terms ADD COLUMN updated_by_user_id VARCHAR(50) REFERENCES users(id) ON DELETE SET NULL;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'academic_terms' AND column_name = 'version'
                ) THEN
                    ALTER TABLE academic_terms ADD COLUMN version INTEGER NOT NULL DEFAULT 1;
                END IF;
            END$$;
        """)

        # Add constraints to academic_terms
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_academic_term_dates') THEN
                    ALTER TABLE academic_terms ADD CONSTRAINT ck_academic_term_dates CHECK (start_date <= end_date);
                END IF;
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_academic_term_periods') THEN
                    ALTER TABLE academic_terms ADD CONSTRAINT ck_academic_term_periods CHECK (periods_per_day BETWEEN 1 AND 20);
                END IF;
            END$$;

            CREATE UNIQUE INDEX IF NOT EXISTS uq_one_active_term_per_year
            ON academic_terms (academic_year_id)
            WHERE status = 'ACTIVE';

            CREATE INDEX IF NOT EXISTS ix_academic_terms_school_year
            ON academic_terms (school_id, academic_year_id);
        """)

        await tr.commit()
        print("Migration committed successfully!")
    except Exception as e:
        await tr.rollback()
        print("Migration failed and rolled back:", e)
        raise e
    finally:
        await conn.close()

if __name__ == "__main__":
    asyncio.run(run_migration())
