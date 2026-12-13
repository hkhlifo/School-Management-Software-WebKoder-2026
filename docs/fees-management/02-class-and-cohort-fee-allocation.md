# Technical Architecture: 1.2 Class & Cohort Fee Allocation

## 1. Business Logic & User Flow

```mermaid
flowchart TD
    A[Admin Selects Academic Year & Target Cohort] --> B[Filter: Class, Stream, Section, Admission Quota, RTE, New vs Existing]
    B --> C[Select Fee Heads to Attach]
    C --> D[Assign Base Amounts per Head]
    D --> E[Configure Frequency & Applicable Months]
    E --> F[Run Cohort Matrix Simulation]
    F --> G{Review Total Annual Commitment}
    G -->|Approved| H[Publish Fee Structure Version]
    G -->|Edit| C
    H --> I[Batch Generate Student Fee Ledgers for Enrolled Cohort]
```

### Execution Flow:
1. **Scope Definition**: Define fee plan by Academic Year (`academic_year_id`) + Class/Grade (`grade_id`) + optional Stream (Science/Commerce/Arts) + Student Type (`NEW_ADMISSION`, `EXISTING`, `RTE`).
2. **Itemized Allocation**: Attach multiple `fee_heads` with specific base amounts (e.g., Grade 10: Tuition ₹45,000, Lab ₹8,000, Computer ₹5,000).
3. **Optional Opt-Ins**: Flag heads as mandatory vs optional (e.g. Transport, Meal plan).
4. **Versioning & Immutability**: Once an allocation is locked and student fee demand notices are generated, the structure becomes immutable. Future adjustments require amendment versioning (`version_number`).
5. **Student Fee Obligation Generation**: System spawns ledger entries per student matching the cohort criteria.

---

## 2. Database Schema

```sql
CREATE TYPE student_enrollment_type AS ENUM ('NEW_ADMISSION', 'EXISTING', 'TRANSFER_IN', 'RTE');

-- Master Fee Structure / Plan
CREATE TABLE fee_structures (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    academic_year_id UUID NOT NULL,
    name VARCHAR(150) NOT NULL,
    code VARCHAR(50) NOT NULL,
    grade_id UUID NOT NULL,
    stream_id UUID,
    enrollment_type student_enrollment_type NOT NULL DEFAULT 'EXISTING',
    version_number INT NOT NULL DEFAULT 1,
    is_locked BOOLEAN NOT NULL DEFAULT FALSE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_fee_structure_version UNIQUE (tenant_id, academic_year_id, code, version_number)
);

CREATE INDEX idx_fee_structures_cohort ON fee_structures (tenant_id, academic_year_id, grade_id, is_active);

-- Fee Structure Line Items (Items per Head)
CREATE TABLE fee_structure_items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    fee_structure_id UUID NOT NULL REFERENCES fee_structures(id) ON DELETE CASCADE,
    fee_head_id UUID NOT NULL REFERENCES fee_heads(id) ON DELETE RESTRICT,
    amount NUMERIC(12, 2) NOT NULL CHECK (amount >= 0),
    is_mandatory BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_fee_structure_head UNIQUE (fee_structure_id, fee_head_id)
);

-- Student Assigned Fee Structure Mapping
CREATE TABLE student_fee_assignments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    student_id UUID NOT NULL,
    academic_year_id UUID NOT NULL,
    fee_structure_id UUID NOT NULL REFERENCES fee_structures(id) ON DELETE RESTRICT,
    custom_adjustment_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    assigned_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_student_academic_structure UNIQUE (tenant_id, student_id, academic_year_id)
);

CREATE INDEX idx_student_fee_assign ON student_fee_assignments (tenant_id, student_id, academic_year_id);
```

---

## 3. API Design

### 3.1 Create Fee Structure
- **Method**: `POST`
- **Route**: `/api/v1/fee-structures`
- **Request Payload**:
```json
{
  "academic_year_id": "3a110000-0000-0000-0000-000000000001",
  "name": "Grade 10 - General Science Plan 2026-27",
  "code": "G10_SCI_2026",
  "grade_id": "4b220000-0000-0000-0000-000000000010",
  "stream_id": "5c330000-0000-0000-0000-000000000101",
  "enrollment_type": "EXISTING",
  "items": [
    { "fee_head_id": "e2b3c4d5-6a7b-8c9d-0e1f-2a3b4c5d6e7f", "amount": 60000.00, "is_mandatory": true },
    { "fee_head_id": "f3c4d5e6-7b8c-9d0e-1f2a-3b4c5d6e7f8a", "amount": 8000.00, "is_mandatory": true },
    { "fee_head_id": "a4b5c6d7-8e9f-0a1b-2c3d-4e5f6a7b8c9d", "amount": 12000.00, "is_mandatory": false }
  ]
}
```
- **Response**: `201 Created`

### 3.2 Bulk Assign to Enrolled Students
- **Method**: `POST`
- **Route**: `/api/v1/fee-structures/{id}/bulk-assign`
- **Request Payload**:
```json
{
  "class_section_ids": ["6d440000-0000-0000-0000-000000000001", "6d440000-0000-0000-0000-000000000002"],
  "overwrite_custom": false
}
```
- **Response**: `200 OK` (`{"assigned_count": 84, "skipped_count": 0}`)

---

## 4. Frontend Architecture

### Component Hierarchy
```
src/app/(dashboard)/fees/structures/
├── page.tsx                     # Structure matrix & cohort grid
├── _components/
│   ├── StructureMatrixTable.tsx # Class vs Head fee comparison matrix
│   ├── FeeStructureWizard.tsx   # Multi-step wizard (Cohort -> Heads -> Amounts -> Review)
│   ├── CohortFilterBar.tsx      # Academic Year, Grade, Stream, Quota dropdowns
│   └── BulkAssignModal.tsx      # Student selection modal with live count previews
```

### State Management
- React Hook Form `useFieldArray` for dynamic fee head amounts table.
- Calculation engine: Reactive selector computing `totalAnnualAmount = items.reduce((sum, item) => sum + item.amount, 0)`.
