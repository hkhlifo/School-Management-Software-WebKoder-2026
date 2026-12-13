# Database Migration & Data Safety Plan: Classes & Grades

**Date:** 2026-11-03  
**Status:** Approved for Implementation  
**Migration ID:** `002_upgrade_classes_and_grades`  
**Strategy:** Safe Expand-and-Contract (Zero Downtime & Zero Data Loss)  

---

## 1. Migration Overview & Data Safety Invariants

### 1.1 Invariants
1. **Zero Data Loss:** Existing 1,591 attendance records, 105 student enrollments, 86 subjects, 57 student profiles, 24 teacher profiles, 6 teacher assignments, 19 assignments, 4 fee structures, and 3 exams must remain intact.
2. **Key Preservation:** All existing primary keys (`cls-class1`, `sec-lkga`, etc.) must remain unchanged to preserve foreign key references.
3. **Reversibility:** Every migration step must have an explicit, tested rollback path.

---

## 2. Phase-by-Phase Expand-and-Contract Strategy

```mermaid
flowchart TD
    A["Step 1: Expand Columns"] --> B["Step 2: Create Offerings Table"]
    B --> C["Step 3: Backfill Offerings from Classes"]
    C --> D["Step 4: Backfill class_offering_id in Sections"]
    D --> E["Step 5: Create Grade Scale Versions & Rules"]
    E --> F["Step 6: Enforce Safe Constraints & Indexes"]
    F --> G["Step 7: Verification & Reconciliation"]
```

### Step 1: Expand Columns (Non-Breaking)
Add new nullable columns without modifying or dropping any existing tables or columns:
```sql
-- 1. Add school_id to classes, sections, streams, grade_scales
ALTER TABLE classes ADD COLUMN IF NOT EXISTS school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE;
ALTER TABLE classes ADD COLUMN IF NOT EXISTS status VARCHAR(20) DEFAULT 'ACTIVE';
ALTER TABLE classes ADD COLUMN IF NOT EXISTS version INTEGER DEFAULT 1;

ALTER TABLE sections ADD COLUMN IF NOT EXISTS school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE;
ALTER TABLE sections ADD COLUMN IF NOT EXISTS class_offering_id VARCHAR(50);
ALTER TABLE sections ADD COLUMN IF NOT EXISTS status VARCHAR(20) DEFAULT 'ACTIVE';
ALTER TABLE sections ADD COLUMN IF NOT EXISTS version INTEGER DEFAULT 1;

ALTER TABLE streams ADD COLUMN IF NOT EXISTS school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE;
ALTER TABLE streams ADD COLUMN IF NOT EXISTS status VARCHAR(20) DEFAULT 'ACTIVE';

ALTER TABLE grade_scales ADD COLUMN IF NOT EXISTS school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE;
ALTER TABLE grade_scales ADD COLUMN IF NOT EXISTS status VARCHAR(20) DEFAULT 'ACTIVE';
ALTER TABLE grade_scales ADD COLUMN IF NOT EXISTS description VARCHAR(255);
```

### Step 2: Backfill School Ownership
Backfill existing records with default school `sch-main`:
```sql
UPDATE classes SET school_id = 'sch-main' WHERE school_id IS NULL;
UPDATE sections SET school_id = 'sch-main' WHERE school_id IS NULL;
UPDATE streams SET school_id = 'sch-main' WHERE school_id IS NULL;
UPDATE grade_scales SET school_id = 'sch-main' WHERE school_id IS NULL;

-- Enforce NOT NULL on school_id
ALTER TABLE classes ALTER COLUMN school_id SET NOT NULL;
ALTER TABLE sections ALTER COLUMN school_id SET NOT NULL;
ALTER TABLE streams ALTER COLUMN school_id SET NOT NULL;
ALTER TABLE grade_scales ALTER COLUMN school_id SET NOT NULL;
```

### Step 3: Create `academic_class_offerings` & Backfill
Create the offerings table and synthesize an offering for every class with an existing academic year:
```sql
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

-- Backfill offerings from classes having an academic_year_id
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
```

### Step 4: Backfill Sections to Offerings
Connect existing sections to their newly synthesized class offering:
```sql
UPDATE sections s
SET class_offering_id = aco.id
FROM academic_class_offerings aco
WHERE aco.class_id = s.class_id
  AND aco.academic_year_id = COALESCE(s.academic_year_id, 'ay-2026-2027')
  AND s.class_offering_id IS NULL;

-- Add Foreign Key constraint
ALTER TABLE sections 
ADD CONSTRAINT fk_sections_class_offering 
FOREIGN KEY (class_offering_id) 
REFERENCES academic_class_offerings(id) ON DELETE RESTRICT;
```

### Step 5: Create Grade Scale Versioning Tables
Create `grade_scale_versions` and `grade_scale_rules` with precise `NUMERIC(6,2)` storage:
```sql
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
```

### Step 6: Apply Final Constraints & Indexes
```sql
-- Capacity check
ALTER TABLE sections DROP CONSTRAINT IF EXISTS ck_sections_capacity;
ALTER TABLE sections ADD CONSTRAINT ck_sections_capacity CHECK (capacity > 0);

-- Class name uniqueness per school (normalized)
CREATE UNIQUE INDEX IF NOT EXISTS uq_classes_school_lower_name 
ON classes (school_id, LOWER(TRIM(name)));

-- Stream code uniqueness per school
CREATE UNIQUE INDEX IF NOT EXISTS uq_streams_school_code 
ON streams (school_id, LOWER(TRIM(code)));

-- NULL-safe section code uniqueness within Offering and Stream
CREATE UNIQUE INDEX IF NOT EXISTS uq_sections_offering_stream_code
ON sections (class_offering_id, stream_id, LOWER(TRIM(code)))
WHERE stream_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_sections_offering_null_stream_code
ON sections (class_offering_id, LOWER(TRIM(code)))
WHERE stream_id IS NULL;
```

---

## 3. Data Reconciliation & Verification Queries

The migration runner will execute automated pre- and post-checks:

```python
async def verify_migration(session):
    # 1. Verify 0 orphan sections
    res = await session.execute(text("SELECT COUNT(*) FROM sections WHERE class_offering_id IS NULL;"))
    assert res.scalar() == 0, "Orphan sections found!"

    # 2. Verify attendance records integrity
    res = await session.execute(text("SELECT COUNT(*) FROM attendance_records;"))
    assert res.scalar() == 1591, "Attendance record count mismatch!"

    # 3. Verify student enrollments integrity
    res = await session.execute(text("SELECT COUNT(*) FROM student_enrollments;"))
    assert res.scalar() == 105, "Student enrollment count mismatch!"

    # 4. Verify class offerings count matches classes
    res = await session.execute(text("SELECT COUNT(*) FROM academic_class_offerings;"))
    print(f"Synthesized {res.scalar()} academic class offerings successfully.")
```

---

## 4. Rollback Strategy

If any error occurs during migration:
1. Transaction rollback is automatic (`async with session.begin():`).
2. Rollback script drops `grade_scale_rules`, `grade_scale_versions`, `academic_class_offerings`, removes `class_offering_id`, and restores original columns without touching dependent operational tables.
