"""
Migration 010: Multi-Tenancy Control Plane Schema, Scoping Backfill & Composite Uniques
"""
import asyncio
import os
import asyncpg

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres@localhost:5432/sms_db",
).replace("postgresql+asyncpg://", "postgresql://")


async def run_migration():
    print("Connecting to database for Migration 010...")
    conn = await asyncpg.connect(DATABASE_URL)
    tr = conn.transaction()
    await tr.start()
    try:
        # 1. Create SaaS Control Plane tables
        print("1. Creating subscription_plans, tenants, tenant_billing_invoices, tenant_sequences...")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS subscription_plans (
                id UUID PRIMARY KEY,
                code VARCHAR(50) NOT NULL UNIQUE,
                name VARCHAR(150) NOT NULL,
                max_students INTEGER NOT NULL DEFAULT 500,
                max_staff INTEGER NOT NULL DEFAULT 50,
                annual_price_inr NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
                features_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE INDEX IF NOT EXISTS ix_subscription_plans_code ON subscription_plans (code);
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS tenants (
                id UUID PRIMARY KEY,
                school_code VARCHAR(50) NOT NULL UNIQUE,
                slug VARCHAR(100) NOT NULL UNIQUE,
                name VARCHAR(255) NOT NULL,
                school_id VARCHAR(50) UNIQUE REFERENCES schools(id) ON DELETE RESTRICT,
                affiliation_board VARCHAR(100),
                affiliation_number VARCHAR(100),
                udise_code VARCHAR(50),
                logo_url VARCHAR(500),
                primary_color_hex VARCHAR(16),
                address_line VARCHAR(255),
                city VARCHAR(100),
                state VARCHAR(100),
                pincode VARCHAR(20),
                contact_email VARCHAR(255),
                contact_phone VARCHAR(32),
                plan_id UUID REFERENCES subscription_plans(id) ON DELETE RESTRICT,
                status VARCHAR(24) NOT NULL DEFAULT 'ONBOARDING',
                subscription_starts_at TIMESTAMPTZ,
                subscription_expires_at TIMESTAMPTZ,
                grace_period_days INTEGER NOT NULL DEFAULT 7,
                suspension_reason TEXT,
                school_pan VARCHAR(20),
                school_gstin VARCHAR(20),
                section_80c_registration_no VARCHAR(100),
                admission_seq_prefix VARCHAR(20) NOT NULL DEFAULT 'ADM',
                receipt_seq_prefix VARCHAR(20) NOT NULL DEFAULT 'RCP',
                current_student_count INTEGER NOT NULL DEFAULT 0,
                current_staff_count INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE INDEX IF NOT EXISTS ix_tenants_school_code ON tenants (school_code);
            CREATE INDEX IF NOT EXISTS ix_tenants_slug ON tenants (slug);
            CREATE INDEX IF NOT EXISTS ix_tenants_school_id ON tenants (school_id);
            CREATE INDEX IF NOT EXISTS ix_tenants_plan_id ON tenants (plan_id);
            CREATE INDEX IF NOT EXISTS ix_tenants_status ON tenants (status);
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS tenant_billing_invoices (
                id UUID PRIMARY KEY,
                tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
                invoice_number VARCHAR(64) NOT NULL UNIQUE,
                plan_id UUID REFERENCES subscription_plans(id) ON DELETE RESTRICT,
                billing_period_start DATE NOT NULL,
                billing_period_end DATE NOT NULL,
                base_amount_inr NUMERIC(12, 2) NOT NULL,
                gst_amount_inr NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
                total_amount_inr NUMERIC(12, 2) NOT NULL,
                payment_status VARCHAR(24) NOT NULL DEFAULT 'PENDING',
                payment_mode VARCHAR(32),
                transaction_reference VARCHAR(128),
                notes TEXT,
                recorded_by_user_id VARCHAR(50) REFERENCES users(id) ON DELETE SET NULL,
                paid_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE INDEX IF NOT EXISTS ix_tenant_billing_invoices_tenant_id ON tenant_billing_invoices (tenant_id);
            CREATE INDEX IF NOT EXISTS ix_tenant_billing_invoices_invoice_number ON tenant_billing_invoices (invoice_number);
            CREATE INDEX IF NOT EXISTS ix_tenant_billing_invoices_payment_status ON tenant_billing_invoices (payment_status);
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS tenant_sequences (
                tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
                sequence_type VARCHAR(32) NOT NULL,
                academic_year_label VARCHAR(32) NOT NULL DEFAULT 'GLOBAL',
                current_value BIGINT NOT NULL DEFAULT 0,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (tenant_id, sequence_type, academic_year_label)
            );
        """)

        # 2. Seed default SubscriptionPlan
        print("2. Seeding default SubscriptionPlan...")
        await conn.execute("""
            INSERT INTO subscription_plans (id, code, name, max_students, max_staff, annual_price_inr, features_json, is_active)
            VALUES (
                '00000000-0000-4000-8000-000000000001'::uuid,
                'ENTERPRISE',
                'Enterprise Annual Plan',
                5000,
                500,
                120000.00,
                '{"pos_cashier": true, "parent_portal": true, "analytics": true}'::jsonb,
                TRUE
            )
            ON CONFLICT (code) DO NOTHING;
        """)

        # 3. Add school_id & backfill on global operational tables
        print("3. Adding school_id column & backfilling global tables...")
        await conn.execute("""
            ALTER TABLE audit_logs
                ADD COLUMN IF NOT EXISTS school_id VARCHAR(50) REFERENCES schools(id) ON DELETE SET NULL;
            CREATE INDEX IF NOT EXISTS ix_audit_logs_school_id ON audit_logs (school_id);
        """)

        await conn.execute("""
            ALTER TABLE attendance_sessions
                ADD COLUMN IF NOT EXISTS school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE;
            UPDATE attendance_sessions a
            SET school_id = COALESCE(
                (SELECT s.school_id FROM sections s WHERE s.id = a.section_id LIMIT 1),
                'sch-main'
            )
            WHERE a.school_id IS NULL;
            ALTER TABLE attendance_sessions ALTER COLUMN school_id SET NOT NULL;
            CREATE INDEX IF NOT EXISTS ix_attendance_sessions_school_id ON attendance_sessions (school_id);
        """)

        await conn.execute("""
            ALTER TABLE user_dashboard_preferences
                ADD COLUMN IF NOT EXISTS school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE;
            UPDATE user_dashboard_preferences u
            SET school_id = COALESCE(
                (SELECT usr.school_id FROM users usr WHERE usr.id = u.user_id LIMIT 1),
                'sch-main'
            )
            WHERE u.school_id IS NULL;
            ALTER TABLE user_dashboard_preferences ALTER COLUMN school_id SET NOT NULL;
            CREATE INDEX IF NOT EXISTS ix_user_dashboard_preferences_school_id ON user_dashboard_preferences (school_id);
        """)

        await conn.execute("""
            ALTER TABLE grade_scale_versions
                ADD COLUMN IF NOT EXISTS school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE;
            UPDATE grade_scale_versions gsv
            SET school_id = COALESCE(
                (SELECT gs.school_id FROM grade_scales gs WHERE gs.id = gsv.grade_scale_id LIMIT 1),
                'sch-main'
            )
            WHERE gsv.school_id IS NULL;
            ALTER TABLE grade_scale_versions ALTER COLUMN school_id SET NOT NULL;
            CREATE INDEX IF NOT EXISTS ix_grade_scale_versions_school_id ON grade_scale_versions (school_id);
        """)

        await conn.execute("""
            ALTER TABLE grade_scale_rules
                ADD COLUMN IF NOT EXISTS school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE;
            UPDATE grade_scale_rules gsr
            SET school_id = COALESCE(
                (SELECT gsv.school_id FROM grade_scale_versions gsv WHERE gsv.id = gsr.grade_scale_version_id LIMIT 1),
                'sch-main'
            )
            WHERE gsr.school_id IS NULL;
            ALTER TABLE grade_scale_rules ALTER COLUMN school_id SET NOT NULL;
            CREATE INDEX IF NOT EXISTS ix_grade_scale_rules_school_id ON grade_scale_rules (school_id);
        """)

        # 4. Convert global single-column uniques to tenant-scoped composite uniques
        print("4. Converting global unique constraints to tenant-scoped composite constraints...")
        # 4a. users
        await conn.execute("""
            ALTER TABLE users DROP CONSTRAINT IF EXISTS users_code_key;
            DROP INDEX IF EXISTS ix_users_email;
            DROP INDEX IF EXISTS ix_users_normalized_email;
            DROP INDEX IF EXISTS ix_users_username;
            DROP INDEX IF EXISTS users_code_key;

            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint WHERE conname = 'uq_users_school_id_email'
                ) THEN
                    ALTER TABLE users ADD CONSTRAINT uq_users_school_id_email UNIQUE (school_id, email);
                END IF;
            END$$;

            CREATE INDEX IF NOT EXISTS ix_users_email ON users (email);
            CREATE INDEX IF NOT EXISTS ix_users_normalized_email ON users (normalized_email);
            CREATE INDEX IF NOT EXISTS ix_users_username ON users (username);

            CREATE UNIQUE INDEX IF NOT EXISTS uq_users_school_normalized_email
                ON users (school_id, normalized_email)
                WHERE school_id IS NOT NULL AND normalized_email IS NOT NULL;
            CREATE UNIQUE INDEX IF NOT EXISTS uq_users_superadmin_normalized_email
                ON users (normalized_email)
                WHERE school_id IS NULL AND normalized_email IS NOT NULL;
            CREATE UNIQUE INDEX IF NOT EXISTS uq_users_superadmin_email
                ON users (email)
                WHERE school_id IS NULL;
            CREATE UNIQUE INDEX IF NOT EXISTS uq_users_school_username
                ON users (school_id, username)
                WHERE school_id IS NOT NULL AND username IS NOT NULL;
            CREATE UNIQUE INDEX IF NOT EXISTS uq_users_superadmin_username
                ON users (username)
                WHERE school_id IS NULL AND username IS NOT NULL;
            CREATE UNIQUE INDEX IF NOT EXISTS uq_users_school_code
                ON users (school_id, code)
                WHERE school_id IS NOT NULL AND code IS NOT NULL;
        """)

        # 4b. fee_payments
        await conn.execute("""
            ALTER TABLE fee_payments DROP CONSTRAINT IF EXISTS fee_payments_receipt_number_key;
            DROP INDEX IF EXISTS fee_payments_receipt_number_key;
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint WHERE conname = 'uq_fee_payments_tenant_receipt'
                ) THEN
                    ALTER TABLE fee_payments ADD CONSTRAINT uq_fee_payments_tenant_receipt UNIQUE (tenant_id, receipt_number);
                END IF;
            END$$;
            CREATE INDEX IF NOT EXISTS ix_fee_payments_receipt_number ON fee_payments (receipt_number);
        """)

        # 4c. fee_categories & fee_heads
        await conn.execute("""
            ALTER TABLE fee_categories DROP CONSTRAINT IF EXISTS fee_categories_name_key;
            DROP INDEX IF EXISTS fee_categories_name_key;
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint WHERE conname = 'uq_fee_categories_tenant_code'
                ) THEN
                    ALTER TABLE fee_categories ADD CONSTRAINT uq_fee_categories_tenant_code UNIQUE (tenant_id, code);
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint WHERE conname = 'uq_fee_categories_tenant_name'
                ) THEN
                    ALTER TABLE fee_categories ADD CONSTRAINT uq_fee_categories_tenant_name UNIQUE (tenant_id, name);
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint WHERE conname = 'uq_fee_heads_tenant_code'
                ) THEN
                    ALTER TABLE fee_heads ADD CONSTRAINT uq_fee_heads_tenant_code UNIQUE (tenant_id, code);
                END IF;
            END$$;
        """)

        # 4d. student_profiles
        await conn.execute("""
            ALTER TABLE student_profiles DROP CONSTRAINT IF EXISTS student_profiles_admission_number_key;
            DROP INDEX IF EXISTS ix_student_profiles_admission_number;
            CREATE INDEX IF NOT EXISTS ix_student_profiles_admission_number ON student_profiles (admission_number);

            ALTER TABLE student_profiles DROP CONSTRAINT IF EXISTS student_profiles_sats_id_hash_key;
            DROP INDEX IF EXISTS ix_student_profiles_sats_id_hash;
            CREATE INDEX IF NOT EXISTS ix_student_profiles_sats_id_hash ON student_profiles (sats_id_hash);
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint WHERE conname = 'uq_student_profiles_school_sats_hash'
                ) THEN
                    ALTER TABLE student_profiles ADD CONSTRAINT uq_student_profiles_school_sats_hash UNIQUE (school_id, sats_id_hash);
                END IF;
            END$$;
        """)

        # 4e. streams
        await conn.execute("""
            ALTER TABLE streams DROP CONSTRAINT IF EXISTS streams_code_key;
            ALTER TABLE streams DROP CONSTRAINT IF EXISTS streams_name_key;
            DROP INDEX IF EXISTS streams_code_key;
            DROP INDEX IF EXISTS streams_name_key;
            CREATE UNIQUE INDEX IF NOT EXISTS uq_streams_school_code ON streams (school_id, code);
            CREATE UNIQUE INDEX IF NOT EXISTS uq_streams_school_name ON streams (school_id, name);
        """)

        await tr.commit()
        print("Migration 010_multi_tenancy_schema executed successfully!")
    except Exception as e:
        await tr.rollback()
        print(f"Migration 010 failed: {e}")
        raise e
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(run_migration())
