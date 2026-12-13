import asyncio
from app.db.session import engine
from sqlalchemy import text

STATEMENTS = [
    """
    DO $$ BEGIN
        CREATE TYPE periodslottype AS ENUM ('ACADEMIC', 'BREAK', 'ASSEMBLY', 'ACTIVITY', 'OTHER');
    EXCEPTION
        WHEN duplicate_object THEN null;
    END $$;
    """,
    """
    CREATE TABLE IF NOT EXISTS bell_schedule_templates (
        id VARCHAR(64) PRIMARY KEY,
        school_id VARCHAR(64) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
        session_id VARCHAR(64) NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
        name VARCHAR(120) NOT NULL,
        description TEXT,
        is_active BOOLEAN NOT NULL DEFAULT true,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_bell_schedule_templates_school_session 
        ON bell_schedule_templates (school_id, session_id);
    """,
    """
    CREATE TABLE IF NOT EXISTS bell_schedule_slots (
        id VARCHAR(64) PRIMARY KEY,
        school_id VARCHAR(64) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
        template_id VARCHAR(64) NOT NULL REFERENCES bell_schedule_templates(id) ON DELETE CASCADE,
        name VARCHAR(64) NOT NULL,
        slot_type periodslottype NOT NULL DEFAULT 'ACADEMIC',
        start_time VARCHAR(5) NOT NULL,
        end_time VARCHAR(5) NOT NULL,
        order_index INTEGER NOT NULL DEFAULT 1,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_bell_schedule_slots_template 
        ON bell_schedule_slots (template_id, order_index);
    """,
    """
    CREATE TABLE IF NOT EXISTS class_bell_schedules (
        id VARCHAR(64) PRIMARY KEY,
        school_id VARCHAR(64) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
        session_id VARCHAR(64) NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
        class_id VARCHAR(64) NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
        template_id VARCHAR(64) NOT NULL REFERENCES bell_schedule_templates(id) ON DELETE CASCADE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_class_bell_schedule UNIQUE (school_id, session_id, class_id)
    );
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_class_bell_schedules_class 
        ON class_bell_schedules (class_id);
    """,
    """
    ALTER TABLE timetable_slots ADD COLUMN IF NOT EXISTS slot_id VARCHAR(64) REFERENCES bell_schedule_slots(id) ON DELETE SET NULL;
    """,
    """
    ALTER TABLE timetable_slots DROP CONSTRAINT IF EXISTS chk_timetable_period_number;
    """,
    """
    ALTER TABLE timetable_slots ADD CONSTRAINT chk_timetable_period_number CHECK (period_number >= 1);
    """,
    """
    DO $$ 
    DECLARE
        tbl text;
    BEGIN
        FOR tbl IN SELECT unnest(ARRAY['bell_schedule_templates', 'bell_schedule_slots', 'class_bell_schedules'])
        LOOP
            EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY;', tbl);
            EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY;', tbl);
            EXECUTE format('DROP POLICY IF EXISTS rls_tenant_isolation ON %I;', tbl);
            EXECUTE format('CREATE POLICY rls_tenant_isolation ON %I AS PERMISSIVE FOR ALL USING (school_id = NULLIF(current_setting(''app.current_school_id'', true), '''') OR current_setting(''app.bypass_rls'', true) = ''true'') WITH CHECK (school_id = NULLIF(current_setting(''app.current_school_id'', true), '''') OR current_setting(''app.bypass_rls'', true) = ''true'');', tbl);
        END LOOP;
    END $$;
    """
]

async def run_migration():
    async with engine.begin() as conn:
        print("Executing DDL statements...")
        for stmt in STATEMENTS:
            if stmt.strip():
                await conn.execute(text(stmt.strip()))
        print("All DDL statements executed successfully.")
        
        res = await conn.execute(text("""
            SELECT table_name FROM information_schema.tables 
            WHERE table_name IN ('bell_schedule_templates', 'bell_schedule_slots', 'class_bell_schedules');
        """))
        print("Tables created/present:", [row[0] for row in res.fetchall()])

if __name__ == "__main__":
    asyncio.run(run_migration())
