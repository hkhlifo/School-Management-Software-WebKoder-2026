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
        print("--- PRE-MIGRATION VERIFICATION ---")
        att_cnt = await conn.fetchval("SELECT COUNT(*) FROM attendance_records;")
        enr_cnt = await conn.fetchval("SELECT COUNT(*) FROM student_enrollments;")
        cls_cnt = await conn.fetchval("SELECT COUNT(*) FROM classes;")
        sec_cnt = await conn.fetchval("SELECT COUNT(*) FROM sections;")
        print(f"Baseline rows: attendance={att_cnt}, enrollments={enr_cnt}, classes={cls_cnt}, sections={sec_cnt}")

        print("1. Expanding classes table...")
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'classes' AND column_name = 'school_id'
                ) THEN
                    ALTER TABLE classes ADD COLUMN school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'classes' AND column_name = 'status'
                ) THEN
                    ALTER TABLE classes ADD COLUMN status VARCHAR(20) DEFAULT 'ACTIVE' NOT NULL;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'classes' AND column_name = 'version'
                ) THEN
                    ALTER TABLE classes ADD COLUMN version INTEGER DEFAULT 1 NOT NULL;
                END IF;
            END$$;
        """)

        await conn.execute("UPDATE classes SET school_id = 'sch-main' WHERE school_id IS NULL;")
        await conn.execute("ALTER TABLE classes ALTER COLUMN school_id SET NOT NULL;")
        await conn.execute("ALTER TABLE classes ALTER COLUMN academic_year_id DROP NOT NULL;")
        await conn.execute("ALTER TABLE classes DROP CONSTRAINT IF EXISTS classes_name_key;")

        print("2. Expanding streams table...")
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'streams' AND column_name = 'school_id'
                ) THEN
                    ALTER TABLE streams ADD COLUMN school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'streams' AND column_name = 'status'
                ) THEN
                    ALTER TABLE streams ADD COLUMN status VARCHAR(20) DEFAULT 'ACTIVE' NOT NULL;
                END IF;
            END$$;
        """)
        await conn.execute("UPDATE streams SET school_id = 'sch-main' WHERE school_id IS NULL;")

        print("3. Creating academic_class_offerings table...")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS academic_class_offerings (
                id VARCHAR(50) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                class_id VARCHAR(50) NOT NULL REFERENCES classes(id) ON DELETE RESTRICT,
                academic_year_id VARCHAR(50) NOT NULL REFERENCES academic_years(id) ON DELETE RESTRICT,
                status VARCHAR(20) DEFAULT 'ACTIVE' NOT NULL,
                created_at TIMESTAMPTZ DEFAULT NOW() NOT NULL,
                updated_at TIMESTAMPTZ DEFAULT NOW() NOT NULL,
                version INTEGER DEFAULT 1 NOT NULL,
                CONSTRAINT uq_offering_school_class_year UNIQUE (school_id, class_id, academic_year_id)
            );
            CREATE INDEX IF NOT EXISTS ix_offerings_school_year ON academic_class_offerings (school_id, academic_year_id);
            CREATE INDEX IF NOT EXISTS ix_offerings_class ON academic_class_offerings (class_id);
        """)

        print("4. Backfilling academic_class_offerings from existing classes...")
        await conn.execute("""
            INSERT INTO academic_class_offerings (id, school_id, class_id, academic_year_id, status, created_at, updated_at)
            SELECT 
                'off-' || c.id || '-' || COALESCE(c.academic_year_id, 'ay-2026-2027') AS id,
                c.school_id,
                c.id AS class_id,
                COALESCE(c.academic_year_id, 'ay-2026-2027') AS academic_year_id,
                'ACTIVE' AS status,
                NOW(),
                NOW()
            FROM classes c
            ON CONFLICT (school_id, class_id, academic_year_id) DO NOTHING;
        """)
        off_cnt = await conn.fetchval("SELECT COUNT(*) FROM academic_class_offerings;")
        print(f"Created {off_cnt} academic class offerings.")

        print("5. Expanding sections table...")
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'sections' AND column_name = 'school_id'
                ) THEN
                    ALTER TABLE sections ADD COLUMN school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'sections' AND column_name = 'class_offering_id'
                ) THEN
                    ALTER TABLE sections ADD COLUMN class_offering_id VARCHAR(50);
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'sections' AND column_name = 'status'
                ) THEN
                    ALTER TABLE sections ADD COLUMN status VARCHAR(20) DEFAULT 'ACTIVE' NOT NULL;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'sections' AND column_name = 'version'
                ) THEN
                    ALTER TABLE sections ADD COLUMN version INTEGER DEFAULT 1 NOT NULL;
                END IF;
            END$$;
        """)
        await conn.execute("UPDATE sections SET school_id = 'sch-main' WHERE school_id IS NULL;")
        await conn.execute("ALTER TABLE sections ALTER COLUMN school_id SET NOT NULL;")

        # Backfill class_offering_id
        await conn.execute("""
            UPDATE sections s
            SET class_offering_id = aco.id
            FROM academic_class_offerings aco
            WHERE aco.class_id = s.class_id
              AND aco.academic_year_id = COALESCE(s.academic_year_id, 'ay-2026-2027')
              AND s.class_offering_id IS NULL;
        """)

        # Add foreign key constraint if not present
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.table_constraints 
                    WHERE constraint_name = 'fk_sections_class_offering'
                ) THEN
                    ALTER TABLE sections 
                    ADD CONSTRAINT fk_sections_class_offering 
                    FOREIGN KEY (class_offering_id) 
                    REFERENCES academic_class_offerings(id) ON DELETE RESTRICT;
                END IF;
            END$$;
        """)

        print("6. Expanding grade_scales table...")
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'grade_scales' AND column_name = 'school_id'
                ) THEN
                    ALTER TABLE grade_scales ADD COLUMN school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'grade_scales' AND column_name = 'status'
                ) THEN
                    ALTER TABLE grade_scales ADD COLUMN status VARCHAR(20) DEFAULT 'ACTIVE' NOT NULL;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'grade_scales' AND column_name = 'description'
                ) THEN
                    ALTER TABLE grade_scales ADD COLUMN description VARCHAR(255);
                END IF;
            END$$;
        """)

        # Make class_type_id optional on grade_scales
        await conn.execute("ALTER TABLE grade_scales ALTER COLUMN class_type_id DROP NOT NULL;")

        print("7. Creating grade_scale_versions and grade_scale_rules tables...")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS grade_scale_versions (
                id VARCHAR(50) PRIMARY KEY,
                grade_scale_id VARCHAR(50) NOT NULL REFERENCES grade_scales(id) ON DELETE CASCADE,
                version_number INTEGER NOT NULL,
                status VARCHAR(20) DEFAULT 'DRAFT' NOT NULL,
                effective_from DATE,
                effective_to DATE,
                created_by VARCHAR(50) REFERENCES users(id) ON DELETE SET NULL,
                change_reason VARCHAR(500),
                published_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ DEFAULT NOW() NOT NULL,
                updated_at TIMESTAMPTZ DEFAULT NOW() NOT NULL,
                CONSTRAINT uq_gsv_scale_version UNIQUE (grade_scale_id, version_number)
            );

            CREATE TABLE IF NOT EXISTS grade_scale_rules (
                id VARCHAR(50) PRIMARY KEY,
                grade_scale_version_id VARCHAR(50) NOT NULL REFERENCES grade_scale_versions(id) ON DELETE CASCADE,
                grade_label VARCHAR(16) NOT NULL,
                mark_from NUMERIC(6,2) NOT NULL,
                mark_to NUMERIC(6,2) NOT NULL,
                grade_point NUMERIC(5,2) NOT NULL,
                remark VARCHAR(128),
                sort_order INTEGER DEFAULT 0 NOT NULL,
                CONSTRAINT ck_gsr_mark_bounds CHECK (mark_from <= mark_to AND mark_from >= 0 AND mark_to <= 100),
                CONSTRAINT ck_gsr_grade_point CHECK (grade_point >= 0)
            );

            CREATE INDEX IF NOT EXISTS ix_gsr_version_sort ON grade_scale_rules (grade_scale_version_id, sort_order);
            CREATE INDEX IF NOT EXISTS ix_gsv_scale_status ON grade_scale_versions (grade_scale_id, status);
        """)

        print("8. Creating indexes and constraints...")
        # Capacity check
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.table_constraints 
                    WHERE constraint_name = 'ck_sections_capacity'
                ) THEN
                    ALTER TABLE sections ADD CONSTRAINT ck_sections_capacity CHECK (capacity > 0);
                END IF;
            END$$;
        """)

        # Normalized class name unique per school
        await conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS uq_classes_school_lower_name 
            ON classes (school_id, LOWER(TRIM(name)));
        """)

        # Stream code uniqueness per school
        await conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS uq_streams_school_code 
            ON streams (school_id, LOWER(TRIM(code)));
        """)

        # NULL-safe section code uniqueness within Offering and Stream
        await conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS uq_sections_offering_stream_code
            ON sections (class_offering_id, stream_id, LOWER(TRIM(code)))
            WHERE stream_id IS NOT NULL;

            CREATE UNIQUE INDEX IF NOT EXISTS uq_sections_offering_null_stream_code
            ON sections (class_offering_id, LOWER(TRIM(code)))
            WHERE stream_id IS NULL;
        """)

        # Grade scale name uniqueness per school
        await conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS uq_grade_scales_school_name
            ON grade_scales (school_id, LOWER(TRIM(name)));
        """)

        print("--- POST-MIGRATION RECONCILIATION ---")
        att_cnt_post = await conn.fetchval("SELECT COUNT(*) FROM attendance_records;")
        enr_cnt_post = await conn.fetchval("SELECT COUNT(*) FROM student_enrollments;")
        cls_cnt_post = await conn.fetchval("SELECT COUNT(*) FROM classes;")
        sec_cnt_post = await conn.fetchval("SELECT COUNT(*) FROM sections;")
        off_cnt_post = await conn.fetchval("SELECT COUNT(*) FROM academic_class_offerings;")
        orphan_sec = await conn.fetchval("SELECT COUNT(*) FROM sections WHERE class_offering_id IS NULL;")

        print(f"Reconciliation counts: attendance={att_cnt_post}, enrollments={enr_cnt_post}, classes={cls_cnt_post}, sections={sec_cnt_post}, offerings={off_cnt_post}")
        assert att_cnt_post == att_cnt, "Data loss detected in attendance_records!"
        assert enr_cnt_post == enr_cnt, "Data loss detected in student_enrollments!"
        assert cls_cnt_post == cls_cnt, "Class count mismatch!"
        assert sec_cnt_post == sec_cnt, "Section count mismatch!"
        assert orphan_sec == 0, f"Found {orphan_sec} orphan sections!"

        await tr.commit()
        print("MIGRATION COMPLETED SUCCESSFULLY WITH ZERO DATA LOSS!")
    except Exception as e:
        await tr.rollback()
        print(f"MIGRATION FAILED! Rolled back. Error: {e}")
        raise
    finally:
        await conn.close()

if __name__ == "__main__":
    asyncio.run(run_migration())
