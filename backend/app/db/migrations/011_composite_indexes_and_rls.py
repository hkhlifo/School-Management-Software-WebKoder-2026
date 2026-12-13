"""
Migration 011: Composite Performance Indexes (Tenant Leading) & PostgreSQL RLS Defense-in-Depth
"""
import asyncio
import os
import asyncpg

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres@localhost:5432/sms_db",
).replace("postgresql+asyncpg://", "postgresql://")


COMPOSITE_INDEX_STATEMENTS = [
    # Core 7 explicitly required tenant-leading composite indexes
    "CREATE INDEX IF NOT EXISTS idx_users_tenant_role_active ON users (school_id, user_type, is_active);",
    "CREATE INDEX IF NOT EXISTS idx_student_enrollments_tenant_year_section ON student_enrollments (school_id, academic_year_id, section_id);",
    "CREATE INDEX IF NOT EXISTS idx_attendance_tenant_student ON student_attendance_records (school_id, student_id);",
    "CREATE INDEX IF NOT EXISTS idx_marks_tenant_section_offering ON student_assessment_marks (school_id, section_id, offering_id);",
    "CREATE INDEX IF NOT EXISTS idx_timetable_tenant_section_day_period ON timetable_slots (school_id, section_id, day_of_week, period_number);",
    "CREATE INDEX IF NOT EXISTS idx_fee_ledgers_tenant_student_status ON student_fee_ledgers (tenant_id, student_id, status);",
    "CREATE INDEX IF NOT EXISTS idx_audit_logs_tenant_created_at ON audit_logs (school_id, created_at);",
    # Additional high-frequency tenant-leading operational composite indexes
    "CREATE INDEX IF NOT EXISTS idx_attendance_tenant_section_date ON student_attendance_records (school_id, section_id, attendance_date);",
    "CREATE INDEX IF NOT EXISTS idx_attendance_sessions_tenant_section_date ON attendance_sessions (school_id, section_id, attendance_date);",
    "CREATE INDEX IF NOT EXISTS idx_timetable_tenant_teacher_day_period ON timetable_slots (school_id, teacher_id, day_of_week, period_number);",
    "CREATE INDEX IF NOT EXISTS idx_sta_tenant_section_offering ON subject_teacher_assignments (school_id, section_id, offering_id);",
    "CREATE INDEX IF NOT EXISTS idx_audit_logs_tenant_action_created ON audit_logs (school_id, action, created_at);",
    "CREATE INDEX IF NOT EXISTS idx_sections_tenant_year_class ON sections (school_id, academic_year_id, class_id);",
    "CREATE INDEX IF NOT EXISTS idx_student_profiles_tenant_status_name ON student_profiles (school_id, lifecycle_status, full_name);",
    "CREATE INDEX IF NOT EXISTS idx_fee_ledgers_tenant_status_due ON student_fee_ledgers (tenant_id, status, due_date);",
    "CREATE INDEX IF NOT EXISTS idx_fee_payments_tenant_student_paid_at ON fee_payments (tenant_id, student_id, paid_at);",
    "CREATE INDEX IF NOT EXISTS idx_hw_tenant_section_offering ON homework_assignments (school_id, section_id, offering_id);",
    "CREATE INDEX IF NOT EXISTS idx_sas_tenant_student_assignment ON student_assignment_submissions (school_id, student_id, assignment_id);",
    "CREATE INDEX IF NOT EXISTS idx_sla_tenant_student_status ON student_leave_applications (school_id, student_id, status);",
    "CREATE INDEX IF NOT EXISTS idx_memberships_tenant_role_status ON school_memberships (school_id, role, membership_status);",
    "CREATE INDEX IF NOT EXISTS idx_teacher_emp_tenant_status_user ON teacher_employments (school_id, employment_status, user_id);",
    "CREATE INDEX IF NOT EXISTS idx_cashier_sessions_tenant_status ON cashier_sessions (tenant_id, status, opened_at);",
    "CREATE INDEX IF NOT EXISTS idx_pos_tx_tenant_session_student ON pos_cash_transactions (tenant_id, session_id, student_id);",
]

SCHOOL_ID_RLS_TABLES = [
    "academic_class_offerings",
    "academic_terms",
    "academic_years",
    "admission_number_counters",
    "admission_number_formats",
    "age_eligibility_rules",
    "age_override_requests",
    "attendance_sessions",
    "bell_schedule_slots",
    "bell_schedule_templates",
    "class_bell_schedules",
    "class_subjects",
    "class_teacher_assignments",
    "classes",
    "grade_scale_rules",
    "grade_scale_versions",
    "grade_scales",
    "guardian_permissions",
    "guardian_profiles",
    "guardian_relationships",
    "homework_assignments",
    "homework_submissions",
    "parent_leave_notes",
    "parent_teacher_inquiries",
    "promotion_run_items",
    "promotion_runs",
    "school_memberships",
    "school_notices",
    "sections",
    "staff_leave_balances",
    "staff_leave_requests",
    "stream_progression_rules",
    "streams",
    "student_academic_queries",
    "student_assessment_marks",
    "student_assignment_submissions",
    "student_attendance_records",
    "student_enrollments",
    "student_guardians",
    "student_leave_applications",
    "student_medical_records",
    "student_placement_history",
    "student_profiles",
    "student_syllabus_revision_states",
    "student_term_remarks",
    "subject_teacher_assignments",
    "syllabus_lesson_logs",
    "teacher_documents",
    "teacher_employments",
    "teacher_experiences",
    "teacher_handover_cases",
    "teacher_handover_items",
    "teacher_import_jobs",
    "teacher_import_rows",
    "teacher_onboarding_tasks",
    "teacher_proxy_allocations",
    "teacher_qualifications",
    "timetable_slots",
    "user_dashboard_preferences",
    "users",
    "audit_logs",
]

NULLABLE_SCHOOL_ID_RLS_TABLES = [
    "subjects",
]

STRING_TENANT_ID_RLS_TABLES = [
    "fee_categories",
    "fee_heads",
    "fee_structures",
    "fee_structure_items",
    "student_fee_assignments",
    "student_fee_ledgers",
    "fee_payments",
    "fee_reminder_logs",
    "cashier_sessions",
    "pos_cash_transactions",
]

UUID_TENANT_ID_RLS_TABLES = [
    "tenant_billing_invoices",
    "tenant_sequences",
]


async def _enable_rls_policy(
    conn: asyncpg.Connection,
    table_name: str,
    using_predicate: str,
    check_predicate: str = None,
) -> None:
    check_clause = check_predicate or using_predicate
    await conn.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_tables WHERE schemaname = 'public' AND tablename = '{table_name}'
            ) THEN
                ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY;
                ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY;
                DROP POLICY IF EXISTS rls_tenant_isolation ON {table_name};
                CREATE POLICY rls_tenant_isolation ON {table_name}
                    USING ({using_predicate})
                    WITH CHECK ({check_clause});
            END IF;
        END$$;
        """
    )


async def run_migration():
    print("Connecting to database for Migration 011...")
    conn = await asyncpg.connect(DATABASE_URL)
    tr = conn.transaction()
    await tr.start()
    try:
        print("1. Creating tenant-leading composite performance indexes...")
        for stmt in COMPOSITE_INDEX_STATEMENTS:
            await conn.execute(stmt)

        print("2. Enabling PostgreSQL Row Level Security defense-in-depth policies...")
        school_pred = (
            "current_setting('app.bypass_rls', true) = 'true' "
            "OR school_id = NULLIF(current_setting('app.current_school_id', true), '')"
        )
        nullable_school_using_pred = (
            "current_setting('app.bypass_rls', true) = 'true' "
            "OR school_id IS NULL "
            "OR school_id = NULLIF(current_setting('app.current_school_id', true), '')"
        )
        nullable_school_check_pred = (
            "current_setting('app.bypass_rls', true) = 'true' "
            "OR (school_id IS NOT NULL AND school_id = NULLIF(current_setting('app.current_school_id', true), ''))"
        )
        str_tenant_pred = (
            "current_setting('app.bypass_rls', true) = 'true' "
            "OR tenant_id = NULLIF(current_setting('app.current_school_id', true), '')"
        )
        uuid_tenant_pred = (
            "current_setting('app.bypass_rls', true) = 'true' "
            "OR tenant_id::text = NULLIF(current_setting('app.current_tenant_id', true), '')"
        )

        for tbl in SCHOOL_ID_RLS_TABLES:
            await _enable_rls_policy(conn, tbl, school_pred)
        for tbl in NULLABLE_SCHOOL_ID_RLS_TABLES:
            await _enable_rls_policy(conn, tbl, nullable_school_using_pred, nullable_school_check_pred)
        for tbl in STRING_TENANT_ID_RLS_TABLES:
            await _enable_rls_policy(conn, tbl, str_tenant_pred)
        for tbl in UUID_TENANT_ID_RLS_TABLES:
            await _enable_rls_policy(conn, tbl, uuid_tenant_pred)

        await tr.commit()
        print("Migration 011_composite_indexes_and_rls executed successfully!")
    except Exception as e:
        await tr.rollback()
        print(f"Migration 011 failed: {e}")
        raise e
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(run_migration())
