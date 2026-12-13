# Technical Architecture: Component 4 — Advanced Filters, Data Export, UDISE+ Compliance & Bulk Actions

> **Source**: Reverse-Engineered from [Schoolites Student Information System](https://schoolites.com/services/student-information-system)  
> **Scope**: Admin Panel Multi-Criteria Query Engine, Bulk Field Updater & Government UDISE+ Exporter

---

## 1. Business Logic & User Flow

```mermaid
flowchart TD
    A[Admin Opens Student Directory] --> B[Apply Multi-Dimensional Filters]
    B --> C[Filter By: Session, Class, Section, Stream, Gender, Caste Category, Admission Quota RTE/EWS, Blood Group, Transport/Hostel, Lifecycle Status]
    C --> D[Instant Debounced Search: Name, Admission No, Roll No, Father Phone, Aadhaar, PEN, APAAR ID]
    
    D --> E{Select Action Type}
    
    E -->|Bulk Update Selected Students| F[Open Bulk Field Updater Modal]
    F --> G[Modify Section, House, Medium, Transport Route, or Lifecycle Status in 1 Click]
    G --> H[Write Audit Log & Commit Atomic Batch Update]
    
    E -->|Standard Export| I[Select Format: Excel .XLSX, CSV, or Printable Class Roster PDF]
    I --> J[Customize Columns to Include & Generate File]
    
    E -->|UDISE+ Government Export| K[Run Pre-Export UDISE+ Compliance Validator]
    K --> L{Missing Mandatory UDISE+ Fields?}
    L -->|Yes e.g. Missing PEN/Aadhaar/Mother Tongue| M[Show Pre-Export Error Report with Direct Fix Links]
    L -->|All Valid| N[Download Government-Compliant UDISE+ Spreadsheet & Category Summary]
```

### Key Capabilities:
1. **12-Dimension Filter Engine**:
   - Combine any filters simultaneously (`class_id`, `section_id`, `stream_id`, `gender`, `caste_category`, `admission_category`, `blood_group`, `is_bpl`, `is_cwsn`, `transport_availed`, `hostel_availed`, `lifecycle_status`).
2. **Bulk Multi-Record Update**:
   - Select 10, 50, or 500 students across checkboxes and update common attributes (`section_id`, `house_name`, `bus_route_id`, `medium_of_instruction`, `second_language`, `lifecycle_status`) in a single atomic transaction.
3. **UDISE+ Compliance Pre-Validator & Exporter**:
   - Checks all 32 mandatory UDISE+ fields per student before generating the government upload sheet.
   - Outputs a pre-export compliance score (e.g., `94.2% UDISE+ Ready`) and lists exact students missing PEN, APAAR ID, Aadhaar, Mother Tongue, or Caste Category.

---

## 2. Database Indexes for High-Speed Filtering

```sql
-- Composite & Partial Indexes for Sub-50ms Multi-Criteria Filtering on 10,000+ Students
CREATE INDEX idx_students_filter_matrix ON student_profiles (
    school_id,
    lifecycle_status,
    gender,
    caste_category,
    admission_category,
    blood_group,
    is_bpl,
    is_cwsn
);

-- Trigram Index for Instant Omni-Search across Name, Admission No, PEN, APAAR
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE INDEX idx_students_trgm_search ON student_profiles USING gin (
    (LOWER(full_name) || ' ' || LOWER(admission_number) || ' ' || COALESCE(LOWER(pen_number), '') || ' ' || COALESCE(LOWER(apaar_id), '')) gin_trgm_ops
);
```

---

## 3. RESTful API Specification

### 3.1 Advanced Filtered Query Endpoint
- **Method**: `GET`
- **Route**: `/api/v1/students?academic_year_id={ay}&class_id={cls}&section_id={sec}&gender=FEMALE&caste_category=OBC&admission_category=RTE&is_bpl=true&blood_group=O%2B&transport_availed=true&sort_by=roll_number&sort_dir=asc`
- **Response**: `200 OK` (Paginated student records + category breakdown facet counts).

### 3.2 Bulk Update Multiple Student Records
- **Method**: `PATCH`
- **Route**: `/api/v1/students/bulk-update`
- **Request Payload**:
```json
{
  "student_ids": [
    "sp-101a2b3c4d5e",
    "sp-102b3c4d5e6f",
    "sp-103c4d5e6f7a"
  ],
  "updates": {
    "section_id": "sec-9b",
    "house_name": "Emerald",
    "medium_of_instruction": "English",
    "transport_availed": true,
    "bus_route_id": "ROUTE-07"
  },
  "reason": "Re-balancing Section A and B strength for Term 2"
}
```
- **Response**: `200 OK`
```json
{
  "updated_count": 3,
  "audit_batch_id": "aud-bulk-99812"
}
```

### 3.3 UDISE+ Compliance Audit & Pre-Export Check
- **Method**: `GET`
- **Route**: `/api/v1/students/udise-compliance-check?academic_year_id={id}&class_id={optional}`
- **Response**: `200 OK`
```json
{
  "total_students": 450,
  "fully_compliant_count": 438,
  "non_compliant_count": 12,
  "compliance_percentage": 97.33,
  "category_breakdown": {
    "GENERAL": { "boys": 140, "girls": 135, "total": 275 },
    "OBC": { "boys": 55, "girls": 50, "total": 105 },
    "SC": { "boys": 25, "girls": 25, "total": 50 },
    "ST": { "boys": 10, "girls": 10, "total": 20 }
  },
  "discrepancies": [
    {
      "student_id": "sp-109x8y7z",
      "admission_number": "SCH-2026-0199",
      "full_name": "Kabir Khan",
      "class_name": "Class 6-A",
      "missing_fields": ["pen_number", "mother_tongue", "aadhar_number"]
    }
  ]
}
```

### 3.4 Multi-Format Data Export (Excel, CSV, PDF, UDISE+)
- **Method**: `POST`
- **Route**: `/api/v1/students/export`
- **Request Payload**:
```json
{
  "format": "UDISE_EXCEL",
  "filters": {
    "academic_year_id": "ay-2026-27",
    "class_id": "cls-9"
  },
  "selected_columns": [
    "admission_number", "full_name", "date_of_birth", "gender", "pen_number",
    "apaar_id", "aadhar_number", "caste_category", "father_name", "mother_name", "guardian_phone"
  ]
}
```
- **Response**: Streamed `.xlsx`, `.csv`, or `.pdf` download.

---

## 4. Admin Panel Frontend Architecture

### Component Structure
```
frontend/src/app/(dashboard)/students/
├── _components/filters-and-bulk/
│   ├── AdvancedFilterDrawer.tsx       # 12-Criterion filter panel with active filter pills
│   ├── FloatingBulkActionBar.tsx      # Appears when >=1 student selected (Bulk Edit, Export, Promote)
│   ├── BulkFieldUpdateModal.tsx       # Safe multi-student attribute editor with confirmation
│   ├── CustomExportModal.tsx          # Format selector (Excel, PDF, CSV) + Column checklist
│   └── UdiseComplianceModal.tsx       # UDISE+ readiness score, category matrix & 1-click export
```
