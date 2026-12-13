"""
Migration 009: Principal Panel Foundation
"""
import asyncio
from datetime import date, datetime, timedelta
import random
from sqlalchemy import text
from app.db.session import AsyncSessionLocal


async def run_migration():
    async with AsyncSessionLocal() as session:
        # 1. users table: ensure must_change_password exists
        await session.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS must_change_password BOOLEAN NOT NULL DEFAULT FALSE;"))

        # 2. class_teacher_assignments table
        await session.execute(text("""
            CREATE TABLE IF NOT EXISTS class_teacher_assignments (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                session_id VARCHAR(50) NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
                section_id VARCHAR(50) NOT NULL REFERENCES sections(id) ON DELETE CASCADE,
                teacher_id VARCHAR(50) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                assigned_by VARCHAR(50) REFERENCES users(id) ON DELETE SET NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                CONSTRAINT uq_class_teacher_section_session UNIQUE (school_id, session_id, section_id)
            );
        """))
        await session.execute(text("CREATE INDEX IF NOT EXISTS idx_cta_school_session ON class_teacher_assignments(school_id, session_id);"))
        await session.execute(text("CREATE INDEX IF NOT EXISTS idx_cta_teacher ON class_teacher_assignments(teacher_id);"))

        # 3. subject_teacher_assignments table
        await session.execute(text("""
            CREATE TABLE IF NOT EXISTS subject_teacher_assignments (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                session_id VARCHAR(50) NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
                section_id VARCHAR(50) NOT NULL REFERENCES sections(id) ON DELETE CASCADE,
                offering_id VARCHAR(64) NOT NULL,
                teacher_id VARCHAR(50) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                assigned_by VARCHAR(50) REFERENCES users(id) ON DELETE SET NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                CONSTRAINT uq_subject_teacher_section_offering UNIQUE (school_id, session_id, section_id, offering_id)
            );
        """))
        await session.execute(text("CREATE INDEX IF NOT EXISTS idx_sta_school_session ON subject_teacher_assignments(school_id, session_id);"))
        await session.execute(text("CREATE INDEX IF NOT EXISTS idx_sta_teacher ON subject_teacher_assignments(teacher_id);"))

        # 4. timetable_slots table (with conflict prevention constraints)
        await session.execute(text("""
            CREATE TABLE IF NOT EXISTS timetable_slots (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                session_id VARCHAR(50) NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
                section_id VARCHAR(50) NOT NULL REFERENCES sections(id) ON DELETE CASCADE,
                day_of_week INTEGER NOT NULL CHECK (day_of_week BETWEEN 1 AND 6),
                period_number INTEGER NOT NULL CHECK (period_number BETWEEN 1 AND 8),
                start_time VARCHAR(16),
                end_time VARCHAR(16),
                offering_id VARCHAR(64) NOT NULL,
                teacher_id VARCHAR(50) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                room VARCHAR(50),
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                CONSTRAINT uq_timetable_section_slot UNIQUE (school_id, session_id, section_id, day_of_week, period_number),
                CONSTRAINT uq_timetable_teacher_slot UNIQUE (school_id, session_id, day_of_week, period_number, teacher_id)
            );
        """))
        await session.execute(text("CREATE INDEX IF NOT EXISTS idx_tts_section ON timetable_slots(section_id, day_of_week);"))
        await session.execute(text("CREATE INDEX IF NOT EXISTS idx_tts_teacher ON timetable_slots(teacher_id, day_of_week);"))

        # 5. student_attendance_records updates
        await session.execute(text("ALTER TABLE student_attendance_records ADD COLUMN IF NOT EXISTS school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE;"))
        await session.execute(text("ALTER TABLE student_attendance_records ADD COLUMN IF NOT EXISTS date DATE;"))
        await session.execute(text("ALTER TABLE student_attendance_records ADD COLUMN IF NOT EXISTS session_id VARCHAR(50);"))
        await session.execute(text("CREATE INDEX IF NOT EXISTS idx_att_sec_date ON student_attendance_records(section_id, date);"))
        await session.execute(text("CREATE INDEX IF NOT EXISTS idx_att_stu_date ON student_attendance_records(student_id, date);"))

        # 6. student_assessment_marks table
        await session.execute(text("""
            CREATE TABLE IF NOT EXISTS student_assessment_marks (
                id VARCHAR(64) PRIMARY KEY,
                school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
                session_id VARCHAR(50) NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
                section_id VARCHAR(50) NOT NULL REFERENCES sections(id) ON DELETE CASCADE,
                student_id VARCHAR(64) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
                offering_id VARCHAR(64) NOT NULL,
                term_name VARCHAR(50) NOT NULL DEFAULT 'Term 1',
                marks_obtained NUMERIC(6, 2) NOT NULL CHECK (marks_obtained >= 0),
                max_marks NUMERIC(6, 2) NOT NULL DEFAULT 100.00 CHECK (max_marks > 0),
                grade_letter VARCHAR(8),
                grade_point NUMERIC(4, 2),
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                CONSTRAINT uq_student_assessment_offering_term UNIQUE (school_id, session_id, student_id, offering_id, term_name)
            );
        """))
        await session.execute(text("CREATE INDEX IF NOT EXISTS idx_sam_section ON student_assessment_marks(section_id, term_name);"))
        await session.execute(text("CREATE INDEX IF NOT EXISTS idx_sam_student ON student_assessment_marks(student_id);"))

        await session.commit()
        print("Schema tables and constraints created successfully.")


if __name__ == "__main__":
    asyncio.run(run_migration())
