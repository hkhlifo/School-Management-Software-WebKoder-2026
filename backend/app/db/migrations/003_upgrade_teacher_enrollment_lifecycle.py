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
        teacher_user_cnt = await conn.fetchval("SELECT COUNT(*) FROM users WHERE user_type = 'teacher';")
        teacher_prof_cnt = await conn.fetchval("SELECT COUNT(*) FROM teacher_profiles;")
        assignment_cnt = await conn.fetchval("SELECT COUNT(*) FROM teacher_assignments;")
        print(f"Baseline rows: teacher_users={teacher_user_cnt}, teacher_profiles={teacher_prof_cnt}, assignments={assignment_cnt}")

        print("1. Expanding users table for lifecycle & global identity...")
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'users' AND column_name = 'account_status'
                ) THEN
                    ALTER TABLE users ADD COLUMN account_status VARCHAR(24) DEFAULT 'ACTIVE' NOT NULL;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'users' AND column_name = 'credential_version'
                ) THEN
                    ALTER TABLE users ADD COLUMN credential_version INTEGER DEFAULT 1 NOT NULL;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'users' AND column_name = 'normalized_email'
                ) THEN
                    ALTER TABLE users ADD COLUMN normalized_email VARCHAR(254);
                END IF;
            END$$;
        """)

        await conn.execute("UPDATE users SET normalized_email = LOWER(TRIM(email)) WHERE normalized_email IS NULL;")
        await conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_normalized_email ON users (normalized_email);")

        print("2. Creating school_memberships table...")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS school_memberships (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                user_id VARCHAR(64) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                role VARCHAR(32) NOT NULL,
                membership_status VARCHAR(24) NOT NULL DEFAULT 'ACTIVE',
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                row_version INTEGER NOT NULL DEFAULT 1,
                CONSTRAINT uq_school_user_role UNIQUE (school_id, user_id, role)
            );
            CREATE INDEX IF NOT EXISTS idx_memberships_lookup ON school_memberships (school_id, role, membership_status);
            CREATE INDEX IF NOT EXISTS idx_memberships_user ON school_memberships (user_id);
        """)

        print("3. Creating teacher_employments table...")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS teacher_employments (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                membership_id VARCHAR(64) NOT NULL REFERENCES school_memberships(id) ON DELETE RESTRICT,
                user_id VARCHAR(64) NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                employee_code VARCHAR(40) NOT NULL,
                designation VARCHAR(100),
                department VARCHAR(100),
                employment_type VARCHAR(32) NOT NULL DEFAULT 'PERMANENT',
                specialization VARCHAR(120),
                joining_date DATE NOT NULL,
                probation_start_date DATE,
                probation_end_date DATE,
                contract_start_date DATE,
                contract_end_date DATE,
                reporting_manager_membership_id VARCHAR(64) REFERENCES school_memberships(id) ON DELETE SET NULL,
                employment_status VARCHAR(32) NOT NULL DEFAULT 'PENDING_VERIFICATION',
                separation_effective_date DATE,
                archived_at TIMESTAMPTZ,
                archive_reason VARCHAR(500),
                created_by_user_id VARCHAR(64) REFERENCES users(id) ON DELETE SET NULL,
                updated_by_user_id VARCHAR(64) REFERENCES users(id) ON DELETE SET NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                row_version INTEGER NOT NULL DEFAULT 1,
                CONSTRAINT uq_teacher_school_code UNIQUE (school_id, employee_code),
                CONSTRAINT ck_teacher_probation_dates CHECK (probation_end_date IS NULL OR probation_start_date IS NULL OR probation_end_date >= probation_start_date),
                CONSTRAINT ck_teacher_contract_dates CHECK (contract_end_date IS NULL OR contract_start_date IS NULL OR contract_end_date >= contract_start_date)
            );
            CREATE INDEX IF NOT EXISTS idx_teacher_employments_search ON teacher_employments (school_id, employment_status, joining_date DESC);
            CREATE INDEX IF NOT EXISTS idx_teacher_employments_user ON teacher_employments (user_id);
            CREATE INDEX IF NOT EXISTS idx_teacher_employments_code ON teacher_employments (school_id, employee_code);
        """)

        print("4. Creating qualifications & experiences tables...")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS teacher_qualifications (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                teacher_employment_id VARCHAR(64) NOT NULL REFERENCES teacher_employments(id) ON DELETE CASCADE,
                qualification_name VARCHAR(160) NOT NULL,
                field_of_study VARCHAR(160),
                institution_name VARCHAR(200),
                awarding_body VARCHAR(200),
                completion_year SMALLINT,
                grade_or_classification VARCHAR(80),
                verification_status VARCHAR(24) NOT NULL DEFAULT 'NOT_SUBMITTED',
                verified_by_user_id VARCHAR(64) REFERENCES users(id) ON DELETE SET NULL,
                verified_at TIMESTAMPTZ,
                verification_note VARCHAR(1000),
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_teacher_qualifications_employment ON teacher_qualifications (teacher_employment_id, verification_status);

            CREATE TABLE IF NOT EXISTS teacher_experiences (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                teacher_employment_id VARCHAR(64) NOT NULL REFERENCES teacher_employments(id) ON DELETE CASCADE,
                organization_name VARCHAR(200) NOT NULL,
                designation VARCHAR(120),
                start_date DATE,
                end_date DATE,
                description VARCHAR(1000),
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT ck_experience_dates CHECK (end_date IS NULL OR start_date IS NULL OR end_date >= start_date)
            );
            CREATE INDEX IF NOT EXISTS idx_teacher_experiences_employment ON teacher_experiences (teacher_employment_id);
        """)

        print("5. Creating documents & onboarding tasks tables...")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS teacher_documents (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                teacher_employment_id VARCHAR(64) NOT NULL REFERENCES teacher_employments(id) ON DELETE CASCADE,
                document_type VARCHAR(48) NOT NULL,
                original_file_name VARCHAR(255) NOT NULL,
                storage_object_key VARCHAR(500) NOT NULL,
                mime_type_detected VARCHAR(120) NOT NULL,
                file_size_bytes BIGINT NOT NULL,
                sha256_checksum CHAR(64) NOT NULL,
                scan_status VARCHAR(24) NOT NULL DEFAULT 'CLEAN',
                verification_status VARCHAR(24) NOT NULL DEFAULT 'PENDING',
                uploaded_by_user_id VARCHAR(64) NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                verified_by_user_id VARCHAR(64) REFERENCES users(id) ON DELETE SET NULL,
                verified_at TIMESTAMPTZ,
                verification_note VARCHAR(1000),
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_teacher_documents_lookup ON teacher_documents (teacher_employment_id, document_type, scan_status);

            CREATE TABLE IF NOT EXISTS teacher_onboarding_tasks (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                teacher_employment_id VARCHAR(64) NOT NULL REFERENCES teacher_employments(id) ON DELETE CASCADE,
                task_code VARCHAR(64) NOT NULL,
                task_name VARCHAR(160) NOT NULL,
                is_required BOOLEAN NOT NULL DEFAULT TRUE,
                task_status VARCHAR(24) NOT NULL DEFAULT 'PENDING',
                completed_by_user_id VARCHAR(64) REFERENCES users(id) ON DELETE SET NULL,
                completed_at TIMESTAMPTZ,
                waived_by_user_id VARCHAR(64) REFERENCES users(id) ON DELETE SET NULL,
                waived_at TIMESTAMPTZ,
                waiver_reason VARCHAR(1000),
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT uq_teacher_task_code UNIQUE (teacher_employment_id, task_code)
            );
        """)

        print("6. Creating handover cases & items tables...")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS teacher_handover_cases (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                teacher_employment_id VARCHAR(64) NOT NULL REFERENCES teacher_employments(id) ON DELETE RESTRICT,
                initiated_by_user_id VARCHAR(64) NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                effective_date DATE NOT NULL,
                handover_status VARCHAR(24) NOT NULL DEFAULT 'OPEN',
                reason VARCHAR(1000) NOT NULL,
                completed_by_user_id VARCHAR(64) REFERENCES users(id) ON DELETE SET NULL,
                completed_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS teacher_handover_items (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                handover_case_id VARCHAR(64) NOT NULL REFERENCES teacher_handover_cases(id) ON DELETE CASCADE,
                dependency_type VARCHAR(32) NOT NULL,
                source_record_id VARCHAR(64) NOT NULL,
                title VARCHAR(255) NOT NULL,
                description TEXT,
                replacement_membership_id VARCHAR(64) REFERENCES school_memberships(id) ON DELETE SET NULL,
                resolution_status VARCHAR(24) NOT NULL DEFAULT 'PENDING',
                resolution_note VARCHAR(1000),
                resolved_by_user_id VARCHAR(64) REFERENCES users(id) ON DELETE SET NULL,
                resolved_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_handover_items_case ON teacher_handover_items (handover_case_id, resolution_status);
        """)

        print("7. Creating bulk import tables...")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS teacher_import_jobs (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                created_by_user_id VARCHAR(64) NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                file_object_key VARCHAR(500) NOT NULL,
                file_checksum CHAR(64) NOT NULL,
                job_status VARCHAR(24) NOT NULL DEFAULT 'UPLOADED',
                total_rows INTEGER NOT NULL DEFAULT 0,
                valid_rows INTEGER NOT NULL DEFAULT 0,
                invalid_rows INTEGER NOT NULL DEFAULT 0,
                committed_rows INTEGER NOT NULL DEFAULT 0,
                failed_rows INTEGER NOT NULL DEFAULT 0,
                expires_at TIMESTAMPTZ NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS teacher_import_rows (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                import_job_id VARCHAR(64) NOT NULL REFERENCES teacher_import_jobs(id) ON DELETE CASCADE,
                row_number INTEGER NOT NULL,
                normalized_payload JSONB NOT NULL,
                row_status VARCHAR(24) NOT NULL DEFAULT 'VALID',
                error_codes JSONB,
                created_employment_id VARCHAR(64) REFERENCES teacher_employments(id) ON DELETE SET NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT uq_import_job_row UNIQUE (import_job_id, row_number)
            );
            CREATE INDEX IF NOT EXISTS idx_import_rows_job ON teacher_import_rows (import_job_id, row_status);
        """)

        print("8. Expanding teacher_profiles table with employment_id bridge...")
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'teacher_profiles' AND column_name = 'employment_id'
                ) THEN
                    ALTER TABLE teacher_profiles ADD COLUMN employment_id VARCHAR(64) REFERENCES teacher_employments(id) ON DELETE SET NULL;
                END IF;
            END$$;
        """)

        print("9. Backfilling memberships & employments for existing 24 teachers...")
        # 9a. Insert school_memberships
        await conn.execute("""
            INSERT INTO school_memberships (id, school_id, user_id, role, membership_status, created_at, updated_at, row_version)
            SELECT 
                'mem-' || u.id,
                COALESCE(u.school_id, 'sch-main'),
                u.id,
                'TEACHER',
                'ACTIVE',
                CURRENT_TIMESTAMP,
                CURRENT_TIMESTAMP,
                1
            FROM users u
            WHERE u.user_type = 'teacher'
            ON CONFLICT (school_id, user_id, role) DO NOTHING;
        """)

        # 9b. Insert teacher_employments
        await conn.execute("""
            INSERT INTO teacher_employments (
                id, school_id, membership_id, user_id, employee_code,
                designation, department, employment_type, specialization,
                joining_date, employment_status, created_at, updated_at, row_version
            )
            SELECT
                'emp-' || tp.id,
                COALESCE(u.school_id, 'sch-main'),
                'mem-' || u.id,
                u.id,
                tp.employee_code,
                COALESCE(tp.designation, 'Teacher'),
                tp.department,
                'PERMANENT',
                tp.specialization,
                '2026-06-01'::date,
                'ACTIVE',
                CURRENT_TIMESTAMP,
                CURRENT_TIMESTAMP,
                1
            FROM teacher_profiles tp
            JOIN users u ON tp.user_id = u.id
            ON CONFLICT (school_id, employee_code) DO NOTHING;
        """)

        # 9c. Bridge linkage
        await conn.execute("""
            UPDATE teacher_profiles tp
            SET employment_id = 'emp-' || tp.id
            WHERE employment_id IS NULL;
        """)

        print("--- POST-MIGRATION VERIFICATION ---")
        mem_cnt = await conn.fetchval("SELECT COUNT(*) FROM school_memberships WHERE role = 'TEACHER';")
        emp_cnt = await conn.fetchval("SELECT COUNT(*) FROM teacher_employments;")
        bridged_cnt = await conn.fetchval("SELECT COUNT(*) FROM teacher_profiles WHERE employment_id IS NOT NULL;")
        assignment_check = await conn.fetchval("SELECT COUNT(*) FROM teacher_assignments;")
        
        print(f"Post-migration counts: memberships={mem_cnt}, employments={emp_cnt}, bridged_profiles={bridged_cnt}, assignments={assignment_check}")
        assert mem_cnt >= teacher_user_cnt, f"Expected at least {teacher_user_cnt} memberships, got {mem_cnt}"
        assert emp_cnt >= teacher_prof_cnt, f"Expected at least {teacher_prof_cnt} employments, got {emp_cnt}"
        assert bridged_cnt == teacher_prof_cnt, f"Expected {teacher_prof_cnt} bridged profiles, got {bridged_cnt}"
        assert assignment_check == assignment_cnt, f"Expected {assignment_cnt} assignments, got {assignment_check}"

        await tr.commit()
        print("MIGRATION 003 COMPLETED SUCCESSFULLY WITH ZERO DATA LOSS!")
    except Exception as e:
        await tr.rollback()
        print(f"MIGRATION FAILED: {e}")
        raise e
    finally:
        await conn.close()

if __name__ == "__main__":
    asyncio.run(run_migration())
