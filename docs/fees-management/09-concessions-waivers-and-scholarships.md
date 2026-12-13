# Technical Architecture: 3. Concessions, Waivers & Scholarships

## 1. Business Logic & User Flow

```mermaid
flowchart TD
    A[Admin Configures Concession Scheme] --> B{Concession Type}
    B -->|Automated Rule| C[Sibling Discount / Staff Ward / EWS]
    B -->|Scholarship Scheme| D[Merit / Government Pre-Matric / NSP]
    B -->|Discretionary Waiver| E[Principal One-Off Waiver Request]
    
    C --> F[System Detects Qualifying Criteria e.g. Sibling Enrolled]
    D --> G[Submit Application + Upload Income/Caste Certificate]
    E --> H[Submit Waiver with Reason Justification]
    
    G --> I{Approval Workflow}
    H --> I
    I -->|Level 1: Accountant Check| J[Verify Documents & Sanctioned Quota]
    J -->|Level 2: Principal Approval| K[Final Signature / Approval]
    
    K --> L[Generate Formal Award Letter PDF]
    L --> M[Auto Deduct Approved Amount from Future Installments]
    M --> N[Debit Scholarship/Concession Expense Ledger]
```

### Key Business Rules:
1. **Concession vs Scholarship vs Waiver**:
   - `Concession`: Rule-based discount defined globally (e.g. 2nd sibling gets 20% off Tuition, 3rd gets 50%).
   - `Scholarship`: External or internal sponsored grant requiring application, document verification, quota allocation, and sanction letters.
   - `Waiver`: Discretionary relief (e.g., medical emergency, hardship) requiring multi-level approval.
2. **Impact on Installments**: Approved amounts are amortized across unpaid future installments, reducing the parent's net payable balance.
3. **Audit Trail**: Any manual waiver requires reason logging, attachment upload, and immutable audit recording.

---

## 2. Database Schema

```sql
CREATE TYPE concession_discount_type AS ENUM ('PERCENTAGE', 'FLAT_AMOUNT');
CREATE TYPE concession_category AS ENUM ('SIBLING', 'STAFF_WARD', 'EWS', 'MERIT', 'DEFENSE', 'MANAGEMENT_QUOTA', 'SPORTS');
CREATE TYPE approval_status AS ENUM ('DRAFT', 'PENDING_APPROVAL', 'APPROVED', 'REJECTED', 'REVOKED');

-- Concession Schemes Catalog
CREATE TABLE fee_concession_schemes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    academic_year_id UUID NOT NULL,
    name VARCHAR(150) NOT NULL,
    code VARCHAR(50) NOT NULL,
    category concession_category NOT NULL,
    discount_type concession_discount_type NOT NULL,
    discount_value NUMERIC(10, 2) NOT NULL CHECK (discount_value > 0),
    applicable_fee_head_ids UUID[] NOT NULL, -- e.g. applies only to Tuition, not Transport
    max_recipients INT,                      -- Quota limit if applicable
    requires_approval BOOLEAN NOT NULL DEFAULT FALSE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_concession_code UNIQUE (tenant_id, academic_year_id, code)
);

-- Student Concession Applications & Awards
CREATE TABLE student_concession_awards (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    student_id UUID NOT NULL,
    academic_year_id UUID NOT NULL,
    scheme_id UUID NOT NULL REFERENCES fee_concession_schemes(id),
    sanctioned_amount NUMERIC(12, 2) NOT NULL,
    disbursed_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    status approval_status NOT NULL DEFAULT 'PENDING_APPROVAL',
    award_letter_number VARCHAR(100),
    document_proof_urls TEXT[],
    requested_by UUID NOT NULL,
    approved_by UUID,
    approved_at TIMESTAMPTZ,
    rejection_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_student_scheme UNIQUE (tenant_id, student_id, scheme_id, academic_year_id)
);

CREATE INDEX idx_concession_student ON student_concession_awards (tenant_id, student_id, status);

-- Installment Level Concession Adjustments
CREATE TABLE installment_concession_deductions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    award_id UUID NOT NULL REFERENCES student_concession_awards(id),
    student_installment_id UUID NOT NULL REFERENCES student_fee_installments(id),
    deducted_amount NUMERIC(12, 2) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

---

## 3. API Design

### 3.1 Create Concession Scheme
- **Method**: `POST`
- **Route**: `/api/v1/concessions/schemes`
- **Request Payload**:
```json
{
  "academic_year_id": "3a110000-0000-0000-0000-000000000001",
  "name": "Second Sibling Tuition Discount",
  "code": "SIBLING_2ND_20",
  "category": "SIBLING",
  "discount_type": "PERCENTAGE",
  "discount_value": 20.00,
  "applicable_fee_head_ids": ["e2b3c4d5-6a7b-8c9d-0e1f-2a3b4c5d6e7f"],
  "requires_approval": false
}
```
- **Response**: `201 Created`

### 3.2 Approve Scholarship Application & Issue Award Letter
- **Method**: `POST`
- **Route**: `/api/v1/concessions/awards/{id}/approve`
- **Request Payload**:
```json
{
  "sanctioned_amount": 20000.00,
  "generate_award_letter": true,
  "approval_notes": "Verified Income Certificate under EWS guidelines"
}
```
- **Response**: `200 OK`
```json
{
  "award_id": "9d8e7f6a-5b4c-3d2e-1f0a-9b8c7d6e5f4a",
  "status": "APPROVED",
  "award_letter_url": "https://cdn.schoolites.com/awards/2026/AWD-SCH-2026-092.pdf",
  "installments_updated_count": 3
}
```

---

## 4. Frontend Architecture

### Component Hierarchy
```
src/app/(dashboard)/fees/concessions/
├── page.tsx
├── _components/
│   ├── SchemesCatalogTable.tsx  # Master listing with usage counts
│   ├── ConcessionApplicationForm.tsx # Student picker, rule selector, certificate upload
│   ├── ApprovalQueueDrawer.tsx  # Principal quick review with side-by-side document preview
│   └── AwardLetterViewer.tsx    # Printable PDF certificate modal
```
