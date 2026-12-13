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
        student_prof_cnt = await conn.fetchval("SELECT COUNT(*) FROM student_profiles;")
        enrollment_cnt = await conn.fetchval("SELECT COUNT(*) FROM student_enrollments;")
        print(f"Baseline rows: student_profiles={student_prof_cnt}, student_enrollments={enrollment_cnt}")

        print("1. Expanding student_profiles table with school_id, lifecycle_status, demographics...")
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'student_profiles' AND column_name = 'school_id'
                ) THEN
                    ALTER TABLE student_profiles ADD COLUMN school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'student_profiles' AND column_name = 'lifecycle_status'
                ) THEN
                    ALTER TABLE student_profiles ADD COLUMN lifecycle_status VARCHAR(32) DEFAULT 'ACTIVE' NOT NULL;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'student_profiles' AND column_name = 'full_name'
                ) THEN
                    ALTER TABLE student_profiles ADD COLUMN full_name VARCHAR(150);
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'student_profiles' AND column_name = 'date_of_birth'
                ) THEN
                    ALTER TABLE student_profiles ADD COLUMN date_of_birth DATE;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'student_profiles' AND column_name = 'gender'
                ) THEN
                    ALTER TABLE student_profiles ADD COLUMN gender VARCHAR(32);
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'student_profiles' AND column_name = 'student_mobile'
                ) THEN
                    ALTER TABLE student_profiles ADD COLUMN student_mobile VARCHAR(255);
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'student_profiles' AND column_name = 'student_email'
                ) THEN
                    ALTER TABLE student_profiles ADD COLUMN student_email VARCHAR(255);
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'student_profiles' AND column_name = 'address'
                ) THEN
                    ALTER TABLE student_profiles ADD COLUMN address JSONB;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'student_profiles' AND column_name = 'row_version'
                ) THEN
                    ALTER TABLE student_profiles ADD COLUMN row_version INTEGER DEFAULT 1 NOT NULL;
                END IF;
            END$$;
        """)

        # Backfill school_id and full_name from users
        await conn.execute("""
            UPDATE student_profiles sp
            SET school_id = COALESCE(u.school_id, 'sch-main'),
                full_name = COALESCE(u.name, 'Student ' || sp.admission_number)
            FROM users u
            WHERE sp.user_id = u.id AND sp.school_id IS NULL;
        """)
        await conn.execute("UPDATE student_profiles SET school_id = 'sch-main' WHERE school_id IS NULL;")
        await conn.execute("ALTER TABLE student_profiles ALTER COLUMN school_id SET NOT NULL;")
        await conn.execute("CREATE INDEX IF NOT EXISTS ix_student_profiles_school_id ON student_profiles (school_id);")
        await conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_student_profiles_school_admission ON student_profiles (school_id, admission_number);")

        print("2. Expanding student_enrollments table with school_id, lifecycle, placement intervals...")
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'student_enrollments' AND column_name = 'school_id'
                ) THEN
                    ALTER TABLE student_enrollments ADD COLUMN school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'student_enrollments' AND column_name = 'enrollment_status'
                ) THEN
                    ALTER TABLE student_enrollments ADD COLUMN enrollment_status VARCHAR(32) DEFAULT 'ACTIVE' NOT NULL;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'student_enrollments' AND column_name = 'effective_from'
                ) THEN
                    ALTER TABLE student_enrollments ADD COLUMN effective_from DATE;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'student_enrollments' AND column_name = 'effective_to'
                ) THEN
                    ALTER TABLE student_enrollments ADD COLUMN effective_to DATE;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'student_enrollments' AND column_name = 'row_version'
                ) THEN
                    ALTER TABLE student_enrollments ADD COLUMN row_version INTEGER DEFAULT 1 NOT NULL;
                END IF;
            END$$;
        """)

        await conn.execute("""
            UPDATE student_enrollments se
            SET school_id = COALESCE(ay.school_id, 'sch-main'),
                enrollment_status = COALESCE(se.status, 'ACTIVE')
            FROM academic_years ay
            WHERE se.academic_year_id = ay.id AND se.school_id IS NULL;
        """)
        await conn.execute("UPDATE student_enrollments SET school_id = 'sch-main' WHERE school_id IS NULL;")
        await conn.execute("ALTER TABLE student_enrollments ALTER COLUMN school_id SET NOT NULL;")
        await conn.execute("CREATE INDEX IF NOT EXISTS ix_student_enrollments_school_id ON student_enrollments (school_id);")

        print("3. Creating student_placement_history table...")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS student_placement_history (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                enrollment_id VARCHAR(64) NOT NULL REFERENCES student_enrollments(id) ON DELETE CASCADE,
                student_id VARCHAR(64) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
                academic_year_id VARCHAR(50) NOT NULL REFERENCES academic_years(id) ON DELETE RESTRICT,
                class_id VARCHAR(50) NOT NULL REFERENCES classes(id) ON DELETE RESTRICT,
                stream_id VARCHAR(50) REFERENCES streams(id) ON DELETE SET NULL,
                section_id VARCHAR(50) NOT NULL REFERENCES sections(id) ON DELETE RESTRICT,
                roll_number VARCHAR(32),
                effective_from TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                effective_to TIMESTAMPTZ,
                change_reason VARCHAR(500),
                changed_by VARCHAR(64),
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_placement_history_enrollment ON student_placement_history (enrollment_id);
            CREATE INDEX IF NOT EXISTS idx_placement_history_student ON student_placement_history (student_id);
            CREATE INDEX IF NOT EXISTS idx_placement_history_section ON student_placement_history (section_id);
        """)

        # Backfill initial placement history for all existing enrollments
        await conn.execute("""
            INSERT INTO student_placement_history (
                id, school_id, enrollment_id, student_id, academic_year_id,
                class_id, stream_id, section_id, roll_number, effective_from, created_at
            )
            SELECT
                'plh-' || SUBSTRING(MD5(se.id || se.created_at::text) FROM 1 FOR 16),
                se.school_id,
                se.id,
                se.student_id,
                se.academic_year_id,
                se.class_id,
                se.stream_id,
                se.section_id,
                se.roll_number,
                se.created_at,
                se.created_at
            FROM student_enrollments se
            ON CONFLICT (id) DO NOTHING;
        """)

        print("4. Creating guardian_profiles, relationships & permissions...")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS guardian_profiles (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                user_id VARCHAR(64) REFERENCES users(id) ON DELETE SET NULL,
                display_name VARCHAR(150) NOT NULL,
                relationship_contact_email VARCHAR(255),
                relationship_contact_phone VARCHAR(255),
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_guardian_profiles_school ON guardian_profiles (school_id);
            CREATE INDEX IF NOT EXISTS idx_guardian_profiles_phone ON guardian_profiles (relationship_contact_phone);

            CREATE TABLE IF NOT EXISTS guardian_relationships (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                guardian_profile_id VARCHAR(64) NOT NULL REFERENCES guardian_profiles(id) ON DELETE CASCADE,
                student_id VARCHAR(64) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
                relationship_type VARCHAR(32) NOT NULL DEFAULT 'GUARDIAN',
                is_primary_contact BOOLEAN NOT NULL DEFAULT FALSE,
                verification_status VARCHAR(32) NOT NULL DEFAULT 'PENDING',
                verified_at TIMESTAMPTZ,
                approved_by VARCHAR(64),
                approved_at TIMESTAMPTZ,
                status VARCHAR(24) NOT NULL DEFAULT 'ACTIVE',
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT uq_guardian_student_link UNIQUE (school_id, guardian_profile_id, student_id)
            );
            CREATE INDEX IF NOT EXISTS idx_guardian_rel_student ON guardian_relationships (student_id);
            CREATE INDEX IF NOT EXISTS idx_guardian_rel_profile ON guardian_relationships (guardian_profile_id);

            CREATE TABLE IF NOT EXISTS guardian_permissions (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                guardian_relationship_id VARCHAR(64) NOT NULL REFERENCES guardian_relationships(id) ON DELETE CASCADE,
                permission_code VARCHAR(64) NOT NULL,
                granted_by VARCHAR(64),
                granted_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                revoked_by VARCHAR(64),
                revoked_at TIMESTAMPTZ,
                CONSTRAINT uq_guardian_rel_permission UNIQUE (guardian_relationship_id, permission_code)
            );
            CREATE INDEX IF NOT EXISTS idx_guardian_perm_rel ON guardian_permissions (guardian_relationship_id);
        """)

        # Backfill existing parents from parent_child_links into guardian_profiles and relationships
        await conn.execute("""
            INSERT INTO guardian_profiles (id, school_id, user_id, display_name, relationship_contact_email, relationship_contact_phone)
            SELECT 
                'gp-' || SUBSTRING(MD5(pcl.parent_user_id) FROM 1 FOR 16),
                'sch-main',
                pcl.parent_user_id,
                COALESCE(u.name, 'Parent'),
                u.email,
                u.phone
            FROM parent_child_links pcl
            JOIN users u ON pcl.parent_user_id = u.id
            ON CONFLICT (id) DO NOTHING;

            INSERT INTO guardian_relationships (
                id, school_id, guardian_profile_id, student_id, relationship_type, is_primary_contact, verification_status, status
            )
            SELECT 
                'gr-' || SUBSTRING(MD5(pcl.id) FROM 1 FOR 16),
                'sch-main',
                'gp-' || SUBSTRING(MD5(pcl.parent_user_id) FROM 1 FOR 16),
                pcl.student_profile_id,
                COALESCE(pcl.relationship_type, 'GUARDIAN'),
                pcl.is_primary_contact,
                'OTP_VERIFIED',
                'ACTIVE'
            FROM parent_child_links pcl
            ON CONFLICT (id) DO NOTHING;
        """)

        print("5. Creating admission numbering format & counter tables...")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS admission_number_formats (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                prefix_template VARCHAR(64) NOT NULL DEFAULT 'ADM/{YEAR}/',
                include_academic_year BOOLEAN NOT NULL DEFAULT TRUE,
                sequence_width INTEGER NOT NULL DEFAULT 4,
                reset_policy VARCHAR(32) NOT NULL DEFAULT 'PER_ACADEMIC_YEAR',
                effective_from DATE NOT NULL DEFAULT CURRENT_DATE,
                effective_to DATE,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                created_by VARCHAR(64),
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_admission_format_school ON admission_number_formats (school_id, is_active);

            CREATE TABLE IF NOT EXISTS admission_number_counters (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                format_config_id VARCHAR(64) NOT NULL REFERENCES admission_number_formats(id) ON DELETE CASCADE,
                sequence_scope_key VARCHAR(64) NOT NULL,
                next_sequence INTEGER NOT NULL DEFAULT 1,
                version INTEGER NOT NULL DEFAULT 1,
                CONSTRAINT uq_admission_counter_scope UNIQUE (school_id, format_config_id, sequence_scope_key)
            );

            -- Seed default format for sch-main
            INSERT INTO admission_number_formats (
                id, school_id, prefix_template, include_academic_year, sequence_width, reset_policy, is_active
            ) VALUES (
                'anf-sch-main-default', 'sch-main', 'SCH/{YEAR}/', TRUE, 4, 'PER_ACADEMIC_YEAR', TRUE
            ) ON CONFLICT (id) DO NOTHING;

            INSERT INTO admission_number_counters (
                id, school_id, format_config_id, sequence_scope_key, next_sequence
            ) VALUES (
                'anc-sch-main-2027-28', 'sch-main', 'anf-sch-main-default', '2027-28', 100
            ) ON CONFLICT (id) DO NOTHING;
        """)

        print("6. Creating age eligibility & override tables...")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS age_eligibility_rules (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                class_id VARCHAR(50) NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
                stream_id VARCHAR(50) REFERENCES streams(id) ON DELETE SET NULL,
                minimum_age NUMERIC(4, 1) NOT NULL,
                maximum_age NUMERIC(4, 1) NOT NULL,
                age_cutoff_policy VARCHAR(64) NOT NULL DEFAULT 'SESSION_START',
                effective_from_session_id VARCHAR(50) REFERENCES academic_years(id) ON DELETE SET NULL,
                effective_to_session_id VARCHAR(50) REFERENCES academic_years(id) ON DELETE SET NULL,
                created_by VARCHAR(64),
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_age_rules_school_class ON age_eligibility_rules (school_id, class_id);

            CREATE TABLE IF NOT EXISTS age_override_requests (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                student_candidate_reference VARCHAR(150) NOT NULL,
                target_session_id VARCHAR(50) NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
                class_id VARCHAR(50) NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
                calculated_age NUMERIC(4, 1),
                reason VARCHAR(1000) NOT NULL,
                requested_by VARCHAR(64) NOT NULL,
                decision VARCHAR(32) NOT NULL DEFAULT 'PENDING',
                decided_by VARCHAR(64),
                decided_at TIMESTAMPTZ,
                decision_note VARCHAR(500),
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_age_override_decision ON age_override_requests (school_id, decision);
        """)

        print("7. Creating stream progression & rollover engine tables...")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS stream_progression_rules (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                stream_id VARCHAR(50) REFERENCES streams(id) ON DELETE CASCADE,
                source_class_id VARCHAR(50) NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
                target_class_id VARCHAR(50) REFERENCES classes(id) ON DELETE SET NULL,
                is_final_class BOOLEAN NOT NULL DEFAULT FALSE,
                effective_from_session_id VARCHAR(50) REFERENCES academic_years(id) ON DELETE SET NULL,
                effective_to_session_id VARCHAR(50) REFERENCES academic_years(id) ON DELETE SET NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT uq_stream_progression UNIQUE (school_id, stream_id, source_class_id)
            );
            CREATE INDEX IF NOT EXISTS idx_stream_progression_lookup ON stream_progression_rules (school_id, source_class_id);

            CREATE TABLE IF NOT EXISTS promotion_runs (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                source_session_id VARCHAR(50) NOT NULL REFERENCES academic_years(id) ON DELETE RESTRICT,
                target_session_id VARCHAR(50) NOT NULL REFERENCES academic_years(id) ON DELETE RESTRICT,
                run_status VARCHAR(32) NOT NULL DEFAULT 'PREVIEW',
                idempotency_key VARCHAR(128) NOT NULL,
                started_by VARCHAR(64) NOT NULL,
                started_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                completed_at TIMESTAMPTZ,
                summary_json JSONB,
                CONSTRAINT uq_promotion_run_idempotency UNIQUE (school_id, idempotency_key)
            );
            CREATE INDEX IF NOT EXISTS idx_promotion_runs_sessions ON promotion_runs (school_id, source_session_id, target_session_id);

            CREATE TABLE IF NOT EXISTS promotion_run_items (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                promotion_run_id VARCHAR(64) NOT NULL REFERENCES promotion_runs(id) ON DELETE CASCADE,
                student_id VARCHAR(64) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
                source_enrollment_id VARCHAR(64) NOT NULL REFERENCES student_enrollments(id) ON DELETE RESTRICT,
                target_enrollment_id VARCHAR(64) REFERENCES student_enrollments(id) ON DELETE SET NULL,
                outcome VARCHAR(32) NOT NULL,
                item_status VARCHAR(32) NOT NULL DEFAULT 'PENDING',
                target_class_id VARCHAR(50) REFERENCES classes(id) ON DELETE SET NULL,
                target_stream_id VARCHAR(50) REFERENCES streams(id) ON DELETE SET NULL,
                target_section_id VARCHAR(50) REFERENCES sections(id) ON DELETE SET NULL,
                error_code VARCHAR(64),
                error_detail VARCHAR(500),
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT uq_run_item_student UNIQUE (promotion_run_id, student_id)
            );
            CREATE INDEX IF NOT EXISTS idx_promotion_run_items ON promotion_run_items (promotion_run_id, outcome, item_status);
        """)

        print("8. Creating id_generation_sequences fallback & idempotency records...")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS idempotency_records (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                actor_user_id VARCHAR(64),
                operation VARCHAR(64) NOT NULL,
                idempotency_key VARCHAR(128) NOT NULL,
                request_fingerprint VARCHAR(128),
                result_reference JSONB,
                status VARCHAR(24) NOT NULL DEFAULT 'COMPLETED',
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                expires_at TIMESTAMPTZ NOT NULL,
                CONSTRAINT uq_idempotency_scope UNIQUE (school_id, operation, idempotency_key)
            );
            CREATE INDEX IF NOT EXISTS idx_idempotency_lookup ON idempotency_records (school_id, operation, idempotency_key);
        """)

        # Seed default progression rules for existing classes
        print("9. Seeding default stream progression rules...")
        await conn.execute("""
            DO $$
            DECLARE
                cls RECORD;
                prev_id VARCHAR(50) := NULL;
                max_order INTEGER;
            BEGIN
                SELECT MAX(order_index) INTO max_order FROM classes WHERE school_id = 'sch-main';
                FOR cls IN SELECT id, order_index, name FROM classes WHERE school_id = 'sch-main' ORDER BY order_index ASC LOOP
                    IF prev_id IS NOT NULL THEN
                        INSERT INTO stream_progression_rules (
                            id, school_id, stream_id, source_class_id, target_class_id, is_final_class
                        ) VALUES (
                            'spr-' || SUBSTRING(MD5(prev_id || cls.id) FROM 1 FOR 16),
                            'sch-main',
                            NULL,
                            prev_id,
                            cls.id,
                            FALSE
                        ) ON CONFLICT (school_id, stream_id, source_class_id) DO NOTHING;
                    END IF;
                    prev_id := cls.id;
                END LOOP;

                -- Mark final class
                IF prev_id IS NOT NULL THEN
                    INSERT INTO stream_progression_rules (
                        id, school_id, stream_id, source_class_id, target_class_id, is_final_class
                    ) VALUES (
                        'spr-final-' || SUBSTRING(MD5(prev_id) FROM 1 FOR 16),
                        'sch-main',
                        NULL,
                        prev_id,
                        NULL,
                        TRUE
                    ) ON CONFLICT (school_id, stream_id, source_class_id) DO NOTHING;
                END IF;
            END$$;
        """)

        await tr.commit()
        print("--- POST-MIGRATION VERIFICATION ---")
        post_prof_cnt = await conn.fetchval("SELECT COUNT(*) FROM student_profiles WHERE school_id IS NOT NULL;")
        post_enr_cnt = await conn.fetchval("SELECT COUNT(*) FROM student_enrollments WHERE school_id IS NOT NULL;")
        post_plh_cnt = await conn.fetchval("SELECT COUNT(*) FROM student_placement_history;")
        post_grel_cnt = await conn.fetchval("SELECT COUNT(*) FROM guardian_relationships;")
        print(f"Verified rows: student_profiles={post_prof_cnt}, enrollments={post_enr_cnt}, placement_histories={post_plh_cnt}, guardian_relationships={post_grel_cnt}")
        print("MIGRATION 004 SUCCESSFUL!")
    except Exception as e:
        await tr.rollback()
        print(f"MIGRATION FAILED - ROLLED BACK: {e}")
        raise e
    finally:
        await conn.close()

if __name__ == "__main__":
    asyncio.run(run_migration())
