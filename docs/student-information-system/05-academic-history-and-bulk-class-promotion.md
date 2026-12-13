# Technical Architecture: Component 5 — Academic History & Bulk Class Promotion Engine

> **Source**: Reverse-Engineered from [Schoolites Student Information System](https://schoolites.com/services/student-information-system)  
> **Scope**: Admin Panel Multi-Year Academic Timeline & 1-Click Class Promotion / Rollover Engine

---

## 1. Business Logic & User Flow

```mermaid
flowchart TD
    A[Admin Opens Bulk Class Promotion Console] --> B[Select Source Academic Year e.g. 2025-26 & Target Year e.g. 2026-27]
    B --> C[Select Source Class e.g. Class 9 or All Classes]
    C --> D[Engine Evaluates Progression Rules & Section Capacities]
    D --> E[Generate Interactive Promotion Preview Table]
    
    E --> F{Admin Reviews Student Outcomes}
    F -->|Default Action| G[PROMOTE to Next Grade e.g. Class 9-A -> Class 10-A]
    F -->|Toggle Detention| H[RETAIN in Same Grade e.g. Class 9-A -> Class 9-A in 2026-27]
    F -->|Final Class e.g. Class 12| I[PASSED_OUT / ALUMNI Transition + Generate TC / Alumni Record]
    F -->|Class 10 -> Class 11| J[Assign Target Stream: Science / Commerce / Humanities]
    
    G --> K[Execute Idempotent Batch Promotion Run]
    H --> K
    I --> K
    J --> K
    
    K --> L[Mark Source Session Enrollments as PROMOTED/RETAINED/PASSED_OUT Read-Only]
    L --> M[Create New Target Session Enrollments + Record Placement History]
```

### Key Architectural Guarantees:
1. **Zero Historical Overwrite**:
   - Promoting a student NEVER overwrites their `student_enrollments` row for the previous academic year.
   - Instead, the source year enrollment transitions to `PROMOTED` (or `RETAINED` / `PASSED_OUT`), and a brand-new `student_enrollments` row is inserted for the target academic year.
   - This preserves complete historical attendance, exam marks, and fee records per academic session from admission to graduation.
2. **5-Minute 800+ Student Promotion**:
   - Batch SQL execution with row-level section capacity locks (`SELECT ... FOR UPDATE`) and idempotency keys (`promotion_runs`, `promotion_run_items`) so network retries never duplicate enrollments.
3. **Stream Allocation Gate (Grade 10 $\to$ Grade 11)**:
   - Supports per-student stream selection (`Science`, `Commerce`, `Arts`) when promoting from secondary to senior secondary classes.

---

## 2. Database Schema for Promotion Engine & Academic History

```sql
-- Progression Mapping Between Classes (e.g. Class 1 -> Class 2, ..., Class 12 -> PASSED_OUT)
CREATE TABLE stream_progression_rules (
    id VARCHAR(64) PRIMARY KEY,
    school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
    source_class_id VARCHAR(50) NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    source_stream_id VARCHAR(50) REFERENCES streams(id) ON DELETE SET NULL,
    target_class_id VARCHAR(50) REFERENCES classes(id) ON DELETE SET NULL,
    target_stream_id VARCHAR(50) REFERENCES streams(id) ON DELETE SET NULL,
    is_terminal_class BOOLEAN NOT NULL DEFAULT FALSE, -- TRUE for Class 12 / Final Grade
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Durable Batch Promotion Execution Run
CREATE TABLE promotion_runs (
    id VARCHAR(64) PRIMARY KEY,
    school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
    source_academic_year_id VARCHAR(50) NOT NULL REFERENCES academic_years(id),
    target_academic_year_id VARCHAR(50) NOT NULL REFERENCES academic_years(id),
    idempotency_key VARCHAR(128) NOT NULL,
    run_status VARCHAR(32) NOT NULL DEFAULT 'PREVIEW', -- PREVIEW, RUNNING, COMPLETED, PARTIAL, FAILED
    initiated_by VARCHAR(64) NOT NULL,
    total_candidates INT NOT NULL DEFAULT 0,
    promoted_count INT NOT NULL DEFAULT 0,
    retained_count INT NOT NULL DEFAULT 0,
    passed_out_count INT NOT NULL DEFAULT 0,
    failed_count INT NOT NULL DEFAULT 0,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    CONSTRAINT uq_promotion_run_idempotency UNIQUE (school_id, idempotency_key)
);

-- Individual Student Promotion Decisions & Audit Trail
CREATE TABLE promotion_run_items (
    id VARCHAR(64) PRIMARY KEY,
    promotion_run_id VARCHAR(64) NOT NULL REFERENCES promotion_runs(id) ON DELETE CASCADE,
    school_id VARCHAR(50) NOT NULL,
    student_id VARCHAR(64) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
    source_enrollment_id VARCHAR(64) NOT NULL REFERENCES student_enrollments(id),
    target_enrollment_id VARCHAR(64) REFERENCES student_enrollments(id),
    outcome VARCHAR(32) NOT NULL DEFAULT 'PROMOTE', -- PROMOTE, RETAIN, PASSED_OUT, BLOCKED
    target_class_id VARCHAR(50) REFERENCES classes(id),
    target_stream_id VARCHAR(50) REFERENCES streams(id),
    target_section_id VARCHAR(50) REFERENCES sections(id),
    new_roll_number VARCHAR(32),
    item_status VARCHAR(32) NOT NULL DEFAULT 'PENDING', -- PENDING, COMPLETED, FAILED
    failure_reason TEXT,
    processed_at TIMESTAMPTZ,
    CONSTRAINT uq_promotion_run_student UNIQUE (promotion_run_id, student_id)
);
```

---

## 3. RESTful API Specification

### 3.1 Generate Class Promotion Preview
- **Method**: `POST`
- **Route**: `/api/v1/students/rollover/preview?source_session_id={src}&target_session_id={tgt}&source_class_id={optional_cls}`
- **Response**: `200 OK`
```json
{
  "source_session_id": "ay-2025-26",
  "source_session_name": "2025-2026",
  "target_session_id": "ay-2026-27",
  "target_session_name": "2026-2027",
  "total_candidates": 120,
  "promoted_count": 116,
  "retained_count": 4,
  "passed_out_count": 0,
  "blocked_count": 0,
  "items": [
    {
      "student_id": "sp-9a8b7c6d5e4f",
      "admission_number": "SCH-2025-0104",
      "full_name": "Aarav Rajesh Sharma",
      "current_class_name": "Class 8",
      "current_section_name": "Section A",
      "outcome": "PROMOTE",
      "target_class_id": "cls-9",
      "target_class_name": "Class 9",
      "target_section_id": "sec-9a",
      "target_section_name": "Section A",
      "is_blocked": false
    }
  ]
}
```

### 3.2 Execute Bulk Class Promotion
- **Method**: `POST`
- **Route**: `/api/v1/students/rollover/execute?source_session_id={src}`
- **Request Payload**:
```json
{
  "target_session_id": "ay-2026-27",
  "idempotency_key": "promo-2025-to-2026-cls8-batch01",
  "retention_exceptions": ["sp-112233445566"],
  "custom_section_overrides": {
    "sp-9a8b7c6d5e4f": {
      "target_section_id": "sec-9b",
      "target_stream_id": null
    }
  }
}
```
- **Response**: `200 OK`
```json
{
  "run_id": "prun-778899aabbcc",
  "run_status": "COMPLETED",
  "total_processed": 120,
  "promoted_count": 116,
  "retained_count": 4,
  "passed_out_count": 0,
  "failed_count": 0,
  "completed_at": "2026-11-04T16:45:00Z"
}
```

### 3.3 Get Student Complete Multi-Year Academic Timeline
- **Method**: `GET`
- **Route**: `/api/v1/students/{student_id}/academic-history`
- **Response**: `200 OK`
```json
{
  "student_id": "sp-9a8b7c6d5e4f",
  "admission_date": "2022-04-01",
  "sessions": [
    {
      "academic_year": "2026-2027",
      "class_name": "Class 9",
      "section_name": "Section B",
      "roll_number": "04",
      "enrollment_status": "ACTIVE",
      "attendance_pct": 95.7,
      "final_grade": "In Progress"
    },
    {
      "academic_year": "2025-2026",
      "class_name": "Class 8",
      "section_name": "Section A",
      "roll_number": "11",
      "enrollment_status": "PROMOTED",
      "attendance_pct": 94.2,
      "final_grade": "A1 (93.4%)",
      "report_card_url": "/reports/2025-26/sp-9a8b7c6d5e4f.pdf"
    }
  ]
}
```

---

## 4. Admin Panel Frontend Architecture

### Component Structure
```
frontend/src/app/(dashboard)/students/
├── _components/promotion-engine/
│   ├── BulkPromotionModal.tsx         # Source/Target Year & Class selector + Preview Runner
│   ├── PromotionCandidateTable.tsx    # Interactive Promote / Retain toggle + Target Section/Stream dropdown
│   ├── SectionCapacityMeter.tsx       # Live progress bar showing target section seat availability
│   ├── AcademicTimelineStepper.tsx    # Visual multi-year history from admission to current grade
│   └── TransferCertificateGenerator.tsx# Official TC PDF generator for TRANSFERRED / PASSED_OUT students
```
