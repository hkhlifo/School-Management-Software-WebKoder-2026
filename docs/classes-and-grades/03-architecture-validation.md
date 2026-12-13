# Architecture & Database Design Validation: Classes & Grades Module

**Date:** 2026-11-03  
**Status:** Approved for Implementation  
**Specification:** `classes-and-grades-spec.md`  

---

## 1. Domain Model Architecture & Separation of Concerns

The module enforces strict separation between:
1. **Permanent Academic Definitions:** Fixed across years (`classes`, `streams`, `class_types`, `grade_scales`).
2. **Temporal Academic Offerings:** Bound to a single Academic Year (`academic_class_offerings`, `sections`).
3. **Immutable Versioned Grading:** Historical results bind to an immutable version (`grade_scale_versions`, `grade_scale_rules`).

```mermaid
erDiagram
    SCHOOLS ||--o{ CLASS_TYPES : defines
    SCHOOLS ||--o{ CLASSES : owns
    SCHOOLS ||--o{ STREAMS : owns
    SCHOOLS ||--o{ GRADE_SCALES : owns

    CLASS_TYPES ||--o{ CLASSES : categorizes
    CLASSES ||--o{ ACADEMIC_CLASS_OFFERINGS : offered_in
    ACADEMIC_YEARS ||--o{ ACADEMIC_CLASS_OFFERINGS : schedules

    ACADEMIC_CLASS_OFFERINGS ||--o{ SECTIONS : divides_into
    STREAMS ||--o{ SECTIONS : specializes

    GRADE_SCALES ||--o{ GRADE_SCALE_VERSIONS : versions
    GRADE_SCALE_VERSIONS ||--|{ GRADE_SCALE_RULES : defines
    GRADE_SCALE_VERSIONS ||--o{ EXAMS : evaluates

    ACADEMIC_CLASS_OFFERINGS ||--o{ STUDENT_ENROLLMENTS : enrolls
    SECTIONS ||--o{ STUDENT_ENROLLMENTS : places
    SECTIONS ||--o{ ATTENDANCE_RECORDS : tracks
```

---

## 2. Resolved Open Items (OI-01 to OI-15)

| Open Item | Specification Question | Architectural Resolution | Technical Implementation |
|---|---|---|---|
| **OI-01** | Class Types: School-owned or platform-shared? | **Hybrid Reference Model:** 5 global system defaults (`school_id IS NULL`), with school-specific custom types allowed (`school_id = :school_id`). | Nullable `school_id VARCHAR(50)`, unique code per `COALESCE(school_id, 'GLOBAL')`. |
| **OI-02** | Academic Year schema & lifecycle? | Standardized `academic_years` table with `PLANNED`, `ACTIVE`, `CLOSED`, `ARCHIVED`. | Native `DATE` boundaries with `uq_one_active_academic_year_per_school`. |
| **OI-03** | Grade Scale applicability scope? | Scoped to `school_id` and optional `class_type_id`. | Nullable `class_type_id` on `grade_scales`. |
| **OI-04** | Maximum mark domain? | Percentage mark scale `0.00` to `100.00`. | `NUMERIC(6,2)` with `CHECK (mark_from >= 0 AND mark_to <= 100)`. |
| **OI-05** | Contiguous grade intervals? | Yes, full domain coverage `[0, 100]` validated prior to version publication. | Deterministic intervals `[from, to)` with top interval `[from, 100]`. |
| **OI-06** | PostgreSQL version deployed? | **PostgreSQL 16.4** in Docker. | Use modern partial indexes and `NULLS NOT DISTINCT` or conditional indexes. |
| **OI-07** | Primary key convention? | Repository standard `VARCHAR(50)` prefixed string IDs. | `cls-`, `off-`, `st-`, `sec-`, `gs-`, `gsv-`, `gsr-`. |
| **OI-08** | RBAC implementation? | Existing `TenantContextMiddleware` and `request.state.user_role`. | Admin = Read/Write, Principal = Read-only (403 on mutations), Teacher/Student/Parent = Scoped. |
| **OI-09** | Exam grade scale integration? | Link `grade_scale_version_id` to `exams` table. | Foreign key to `grade_scale_versions.id` with `RESTRICT`. |
| **OI-10** | Existing foreign keys to Class & Section? | 8 dependent tables (1,591 attendance, 105 enrollments, 86 subjects, 57 profiles, 24 teachers, 19 assignments, 4 fees). | Retain `classes.id` and `sections.id` as primary keys without dropping rows. |
| **OI-11** | Redis availability? | No Redis running; use transactional in-memory tenant cache. | Safe database-first architecture with cache invalidation hooks. |
| **OI-12** | UI component libraries? | Next.js 16 App Router, Tailwind CSS v4, Lucide React. | Reuse existing design tokens, modals, and KPI cards. |
| **OI-13** | Capacity override policy? | Strict rejection of over-capacity enrollment unless explicit override flag provided. | `SELECT capacity FROM sections ... FOR UPDATE` check. |
| **OI-14** | Retire published grade versions during active exams? | Prohibited while active examinations reference the version. | Status check during retirement request. |
| **OI-15** | Room number representation? | Optional `VARCHAR(32)` free text. | Preserved without foreign key requirement. |

---

## 3. Database Schema Specifications

### 3.1 Table: `classes` (Permanent Class Definitions)
```sql
ALTER TABLE classes ADD COLUMN IF NOT EXISTS school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE;
ALTER TABLE classes ALTER COLUMN academic_year_id DROP NOT NULL;
ALTER TABLE classes ADD COLUMN IF NOT EXISTS status VARCHAR(20) DEFAULT 'ACTIVE' NOT NULL;
ALTER TABLE classes ADD COLUMN IF NOT EXISTS version INTEGER DEFAULT 1 NOT NULL;

-- Case-insensitive normalized uniqueness per school
CREATE UNIQUE INDEX IF NOT EXISTS uq_classes_school_lower_name 
ON classes (school_id, LOWER(TRIM(name)));
```

### 3.2 Table: `academic_class_offerings`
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

CREATE INDEX IF NOT EXISTS ix_offerings_school_year ON academic_class_offerings (school_id, academic_year_id);
CREATE INDEX IF NOT EXISTS ix_offerings_class ON academic_class_offerings (class_id);
```

### 3.3 Table: `streams`
```sql
ALTER TABLE streams ADD COLUMN IF NOT EXISTS school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE;
ALTER TABLE streams ADD COLUMN IF NOT EXISTS status VARCHAR(20) DEFAULT 'ACTIVE' NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_streams_school_code 
ON streams (school_id, LOWER(TRIM(code)));
```

### 3.4 Table: `sections`
```sql
ALTER TABLE sections ADD COLUMN IF NOT EXISTS school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE;
ALTER TABLE sections ADD COLUMN IF NOT EXISTS class_offering_id VARCHAR(50) REFERENCES academic_class_offerings(id) ON DELETE RESTRICT;
ALTER TABLE sections ADD COLUMN IF NOT EXISTS status VARCHAR(20) DEFAULT 'ACTIVE' NOT NULL;
ALTER TABLE sections ADD COLUMN IF NOT EXISTS version INTEGER DEFAULT 1 NOT NULL;

-- Constraint: capacity must be greater than zero
ALTER TABLE sections ADD CONSTRAINT ck_sections_capacity CHECK (capacity > 0);

-- NULL-safe section code uniqueness within Offering and Stream
CREATE UNIQUE INDEX IF NOT EXISTS uq_sections_offering_stream_code
ON sections (class_offering_id, stream_id, LOWER(TRIM(code)))
WHERE stream_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_sections_offering_null_stream_code
ON sections (class_offering_id, LOWER(TRIM(code)))
WHERE stream_id IS NULL;
```

### 3.5 Table: `grade_scales`
```sql
ALTER TABLE grade_scales ADD COLUMN IF NOT EXISTS school_id VARCHAR(50) REFERENCES schools(id) ON DELETE CASCADE;
ALTER TABLE grade_scales ADD COLUMN IF NOT EXISTS status VARCHAR(20) DEFAULT 'ACTIVE' NOT NULL;
ALTER TABLE grade_scales ADD COLUMN IF NOT EXISTS description VARCHAR(255);

CREATE UNIQUE INDEX IF NOT EXISTS uq_grade_scales_school_name
ON grade_scales (school_id, LOWER(TRIM(name)));
```

### 3.6 Tables: `grade_scale_versions` & `grade_scale_rules`
```sql
CREATE TABLE IF NOT EXISTS grade_scale_versions (
    id VARCHAR(50) PRIMARY KEY,
    grade_scale_id VARCHAR(50) NOT NULL REFERENCES grade_scales(id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL,
    status VARCHAR(20) DEFAULT 'DRAFT' NOT NULL, -- DRAFT, ACTIVE, RETIRED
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

---

## 4. API Endpoints Architecture

All endpoints will be organized under the standardized router `/api/v1/academic-structure`:

| Group | Method | Path | RBAC | Function |
|---|---|---|---|---|
| **Class Types** | GET | `/academic-structure/class-types` | Authenticated | List all available class types (global + school) |
| | POST | `/academic-structure/class-types` | Admin | Create custom school class type |
| | GET | `/academic-structure/class-types/{id}` | Authenticated | Retrieve single class type details |
| | PATCH | `/academic-structure/class-types/{id}` | Admin | Update custom class type |
| | DELETE | `/academic-structure/class-types/{id}` | Admin | Safe archive/delete |
| **Classes** | GET | `/academic-structure/classes` | Authenticated | List permanent classes with filters |
| | POST | `/academic-structure/classes` | Admin | Create permanent class |
| | GET | `/academic-structure/classes/{id}` | Authenticated | Retrieve permanent class details |
| | PATCH | `/academic-structure/classes/{id}` | Admin | Update name, order, streams requirement |
| | DELETE | `/academic-structure/classes/{id}` | Admin | Safe archive (blocks if dependent records exist) |
| **Offerings** | GET | `/academic-structure/offerings` | Authenticated | List yearly offerings with section counts |
| | POST | `/academic-structure/offerings` | Admin | Connect class to academic year |
| | GET | `/academic-structure/offerings/{id}` | Authenticated | Retrieve offering details |
| | PATCH | `/academic-structure/offerings/{id}` | Admin | Update offering lifecycle |
| | POST | `/academic-structure/offerings/{id}/archive` | Admin | Archive offering |
| **Streams** | GET | `/academic-structure/streams` | Authenticated | List streams for school |
| | POST | `/academic-structure/streams` | Admin | Create stream |
| | GET | `/academic-structure/streams/{id}` | Authenticated | Retrieve stream |
| | PATCH | `/academic-structure/streams/{id}` | Admin | Update stream |
| | DELETE | `/academic-structure/streams/{id}` | Admin | Archive or safe delete |
| **Sections** | GET | `/academic-structure/sections` | Authenticated | List sections with offering and stream info |
| | POST | `/academic-structure/sections` | Admin | Create section under offering |
| | GET | `/academic-structure/sections/{id}` | Authenticated | Retrieve section |
| | PATCH | `/academic-structure/sections/{id}` | Admin | Update section capacity/room |
| | DELETE | `/academic-structure/sections/{id}` | Admin | Archive section (safeguards attendance/marks) |
| **Grade Scales** | GET | `/academic-structure/grade-scales` | Authenticated | List grade scales |
| | POST | `/academic-structure/grade-scales` | Admin | Create grade scale |
| | GET | `/academic-structure/grade-scales/{id}` | Authenticated | Get grade scale and version history |
| | POST | `/academic-structure/grade-scales/{id}/versions` | Admin | Create draft version with rules |
| | GET | `/academic-structure/grade-scale-versions/{v_id}` | Authenticated | Get version rules |
| | PATCH | `/academic-structure/grade-scale-versions/{v_id}` | Admin | Edit draft version rules |
| | POST | `/academic-structure/grade-scale-versions/{v_id}/publish` | Admin | Validate & publish version |
| | POST | `/academic-structure/grade-scale-versions/{v_id}/retire` | Admin | Retire version |
