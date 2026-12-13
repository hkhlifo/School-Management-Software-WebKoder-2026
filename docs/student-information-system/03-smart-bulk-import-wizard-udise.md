# Technical Architecture: Component 3 — Smart Bulk Import Wizard (Excel/CSV & UDISE+ Compliant)

> **Source**: Reverse-Engineered from [Schoolites Student Information System](https://schoolites.com/services/student-information-system)  
> **Scope**: Admin Panel Bulk Student Ingestion Engine

---

## 1. Business Logic & User Flow

```mermaid
flowchart TD
    A[Admin Clicks 'Bulk Import Students'] --> B[Download Sample Template: Minimum 5-Field CSV OR Full 50+ Field UDISE+ Excel]
    B --> C[Upload .CSV or .XLSX Spreadsheet]
    C --> D[Smart Column Auto-Mapper Engine]
    D --> E[Fuzzy Match Headers e.g. 'Student Name' -> full_name, 'DOB' -> date_of_birth, 'Father' -> father_name]
    E --> F[Admin Reviews & Adjusts Column Mappings]
    F --> G[Run Dry-Run Validation & Duplicate Detection]
    
    G --> H{Row Classification}
    H -->|Valid Row| I[Ready for Import + Auto-Generate Admission Number]
    H -->|Duplicate Candidate| J[Flagged: Matches Existing Student by Name + DOB + Guardian Phone]
    H -->|Schema / Class Error| K[Flagged: Invalid Date, Missing Class, or Age Cutoff Violation]
    
    I --> L[Admin Reviews Interactive Staging Table]
    J --> L
    K --> L
    
    L --> M[Execute Batch Commit for Valid & Approved Rows]
    M --> N[Download Post-Import Credentials Sheet & Error Report CSV]
```

### Key Capabilities:
1. **Minimum Field Fast-Track Mode**:
   - Allows schools to go live in minutes with just **5 Minimum Required Fields**: `Student Name`, `Father's Name` (or Guardian Name + Phone), `Date of Birth`, `Gender`, and `Class`.
   - System automatically generates `admission_number` using tenant sequence counters (`SCH-2026-XXXX`).
2. **Full 50+ Field & UDISE+ Mode**:
   - Supports importing all UDISE+ fields (`PEN`, `APAAR ID`, `Aadhaar`, `Caste Category`, `Religion`, `BPL`, `CWSN`, `Mother Tongue`, `Previous School TC`, `Blood Group`, `Address`).
3. **Intelligent Column Auto-Mapping**:
   - Heuristic dictionary matching 120+ common school spreadsheet header aliases (`stu_name`, `pupil name`, `candidate_name` $\to$ `full_name`; `f_name`, `father` $\to$ `father_name`).
4. **Fuzzy Duplicate Prevention**:
   - Checks both intra-file duplicates and existing database records using normalized `(LOWER(full_name), date_of_birth, RIGHT(guardian_phone, 10), aadhar_number, pen_number)`.

---

## 2. Database Schema for Import Staging & Audit

```sql
CREATE TYPE bulk_import_status AS ENUM (
    'UPLOADED', 'MAPPED', 'VALIDATING', 'PREVIEW_READY', 'PROCESSING', 'COMPLETED', 'PARTIAL_FAILURE', 'FAILED'
);

CREATE TYPE import_row_status AS ENUM (
    'VALID', 'WARNING_DUPLICATE', 'ERROR_VALIDATION', 'IMPORTED', 'SKIPPED'
);

-- Master Bulk Import Job Table
CREATE TABLE student_import_jobs (
    id VARCHAR(64) PRIMARY KEY,
    school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
    academic_year_id VARCHAR(50) NOT NULL REFERENCES academic_years(id),
    uploaded_by VARCHAR(64) NOT NULL,
    file_name VARCHAR(255) NOT NULL,
    total_rows INT NOT NULL DEFAULT 0,
    valid_rows INT NOT NULL DEFAULT 0,
    duplicate_rows INT NOT NULL DEFAULT 0,
    error_rows INT NOT NULL DEFAULT 0,
    imported_rows INT NOT NULL DEFAULT 0,
    column_mapping JSONB NOT NULL DEFAULT '{}'::jsonb,
    auto_generate_admission_no BOOLEAN NOT NULL DEFAULT TRUE,
    skip_duplicates BOOLEAN NOT NULL DEFAULT TRUE,
    status VARCHAR(32) NOT NULL DEFAULT 'UPLOADED',
    error_report_url TEXT,
    credentials_export_url TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ
);

-- Staging Rows for Interactive Preview & Editing Before Commit
CREATE TABLE student_import_staging_rows (
    id VARCHAR(64) PRIMARY KEY,
    job_id VARCHAR(64) NOT NULL REFERENCES student_import_jobs(id) ON DELETE CASCADE,
    school_id VARCHAR(50) NOT NULL,
    row_number INT NOT NULL,
    raw_data JSONB NOT NULL,
    normalized_payload JSONB NOT NULL,
    row_status VARCHAR(32) NOT NULL DEFAULT 'VALID',
    validation_errors JSONB NOT NULL DEFAULT '[]'::jsonb, 
    -- [{"field": "date_of_birth", "message": "Invalid date format YYYY-MM-DD"}]
    duplicate_match_student_id VARCHAR(64),
    duplicate_similarity_score NUMERIC(4, 2),
    assigned_admission_number VARCHAR(64),
    created_student_id VARCHAR(64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_import_staging_job ON student_import_staging_rows (job_id, row_status, row_number);
```

---

## 3. RESTful API Specification

### 3.1 Download Official Import Templates
- **Method**: `GET`
- **Route**: `/api/v1/students/import/template?mode=MINIMAL|FULL_UDISE&format=CSV|XLSX`
- **Response**: Binary stream (`students_import_template_udise.xlsx`) pre-populated with valid dropdown values for the school's active classes and sections.

### 3.2 Upload & Auto-Map Columns (Step 1)
- **Method**: `POST`
- **Route**: `/api/v1/students/import/upload`
- **Content-Type**: `multipart/form-data`
- **Response**: `200 OK`
```json
{
  "job_id": "imp-8a9b0c1d2e3f",
  "file_name": "class_1_to_10_admissions_2026.csv",
  "total_rows": 340,
  "detected_headers": ["Student Name", "DOB", "Sex", "Class", "Section", "Father Name", "Mobile No", "Aadhaar"],
  "suggested_mapping": {
    "Student Name": "full_name",
    "DOB": "date_of_birth",
    "Sex": "gender",
    "Class": "class_name",
    "Section": "section_name",
    "Father Name": "father_name",
    "Mobile No": "guardian_phone",
    "Aadhaar": "aadhar_number"
  }
}
```

### 3.3 Run Dry-Run Validation & Duplicate Check (Step 2)
- **Method**: `POST`
- **Route**: `/api/v1/students/import/{job_id}/validate`
- **Request Payload**:
```json
{
  "academic_year_id": "ay-2026-27",
  "auto_generate_admission_no": true,
  "column_mapping": {
    "Student Name": "full_name",
    "DOB": "date_of_birth",
    "Sex": "gender",
    "Class": "class_name",
    "Section": "section_name",
    "Father Name": "father_name",
    "Mobile No": "guardian_phone"
  }
}
```
- **Response**: `200 OK`
```json
{
  "job_id": "imp-8a9b0c1d2e3f",
  "summary": {
    "total_rows": 340,
    "valid_rows": 328,
    "duplicate_rows": 7,
    "error_rows": 5
  },
  "staging_preview": [
    {
      "row_number": 14,
      "row_status": "WARNING_DUPLICATE",
      "normalized_payload": { "full_name": "Rohan Verma", "date_of_birth": "2015-08-12", "class_name": "Class 5" },
      "duplicate_match": { "admission_number": "SCH-2025-0089", "similarity_score": 0.96 }
    },
    {
      "row_number": 29,
      "row_status": "ERROR_VALIDATION",
      "validation_errors": [{ "field": "class_name", "message": "Class 'Grade 13' does not exist in school structure." }]
    }
  ]
}
```

### 3.4 Execute Atomic Batch Import (Step 3)
- **Method**: `POST`
- **Route**: `/api/v1/students/import/{job_id}/commit`
- **Request Payload**:
```json
{
  "skip_duplicates": true,
  "skip_errors": true,
  "override_row_numbers": []
}
```
- **Response**: `200 OK`
```json
{
  "job_id": "imp-8a9b0c1d2e3f",
  "status": "COMPLETED",
  "imported_count": 328,
  "skipped_duplicates_count": 7,
  "failed_count": 5,
  "error_report_csv_url": "/api/v1/students/import/imp-8a9b0c1d2e3f/error-report.csv",
  "generated_credentials_csv_url": "/api/v1/students/import/imp-8a9b0c1d2e3f/credentials.csv"
}
```

---

## 4. Admin Panel Frontend Architecture

### Component Structure
```
frontend/src/app/(dashboard)/students/
├── _components/import-wizard/
│   ├── BulkImportWizardModal.tsx      # 4-Step Stepper (Upload -> Map -> Validate -> Summary)
│   ├── TemplateDownloadBanner.tsx     # Minimal CSV vs UDISE+ Full Template buttons
│   ├── ColumnMappingTable.tsx         # Interactive source header -> target SIS field mapper
│   ├── StagingValidationGrid.tsx      # Filterable preview (All / Valid / Duplicates / Errors) with inline cell fix
│   └── ImportCompletionReport.tsx     # Download Credentials CSV & Failed Rows Error CSV
```
