# Technical Architecture: 1.1 Fee Head & Category Catalog

## 1. Business Logic & User Flow

```mermaid
flowchart TD
    A[Admin Opens Fee Heads UI] --> B[Enter Name, Category, Code]
    B --> C{Select Frequency}
    C -->|One-Time| D[Mark e.g. Admission / Deposit]
    C -->|Recurring| E[Mark e.g. Tuition / Transport]
    D --> F{Refundable?}
    E --> F
    F -->|Yes| G[Flag Caution/Deposit Ledger]
    F -->|No| H[Flag Income Ledger]
    G --> I{Taxable under GST?}
    H --> I
    I -->|Yes| J[Assign HSN/SAC + GST Rate %]
    I -->|No Exempt| K[Mark GST 0% / Exempt HSN 9992]
    J --> L[Assign Double-Entry Credit Account]
    K --> L
    L --> M[Validate Unique Code & Name per Tenant]
    M --> N[Save to DB with Audit Log]
```

### Execution Flow:
1. **Tenant Context Resolution**: All requests validate `tenant_id` from JWT auth token.
2. **Category Selection / Creation**: Master categories group heads (e.g., `ACADEMIC`, `FACILITY`, `SECURITY_DEPOSIT`).
3. **Head Specification**: Admin configures:
   - `name`: Display label (e.g., "Term Tuition Fee", "Hostel Lodging").
   - `code`: Unique system identifier per tenant (e.g., `TUIT_TERM`, `HOSTEL_MTH`).
   - `frequency_type`: `ONE_TIME` (Admission), `RECURRING` (Monthly/Term), `OPTIONAL` (Transport/Club).
   - `is_refundable`: Determines if amount goes to liability account or income ledger.
   - `is_taxable`: If true, requires `hsn_sac_code` and `gst_rate_pct` (CGST/SGST or IGST split).
   - `ledger_account_code`: Accounting code mapped to General Ledger (Chart of Accounts).
4. **Validation**: Enforce unique `(tenant_id, code)` and active status integrity before assignment.

---

## 2. Database Schema

```sql
-- Fee Categories Table
CREATE TABLE fee_categories (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    name VARCHAR(100) NOT NULL,
    code VARCHAR(50) NOT NULL,
    description TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_fee_category_tenant_code UNIQUE (tenant_id, code)
);

CREATE INDEX idx_fee_categories_tenant ON fee_categories (tenant_id, is_active);

-- Fee Heads Table
CREATE TYPE fee_frequency_type AS ENUM ('ONE_TIME', 'RECURRING', 'OPTIONAL');

CREATE TABLE fee_heads (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    category_id UUID NOT NULL REFERENCES fee_categories(id) ON DELETE RESTRICT,
    name VARCHAR(150) NOT NULL,
    code VARCHAR(50) NOT NULL,
    frequency_type fee_frequency_type NOT NULL DEFAULT 'RECURRING',
    is_refundable BOOLEAN NOT NULL DEFAULT FALSE,
    is_taxable BOOLEAN NOT NULL DEFAULT FALSE,
    hsn_sac_code VARCHAR(20),
    gst_rate_pct NUMERIC(5, 2) DEFAULT 0.00,
    ledger_account_code VARCHAR(50) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_fee_head_tenant_code UNIQUE (tenant_id, code),
    CONSTRAINT chk_tax_fields CHECK (
        (is_taxable = FALSE) OR 
        (is_taxable = TRUE AND hsn_sac_code IS NOT NULL AND gst_rate_pct >= 0)
    )
);

CREATE INDEX idx_fee_heads_tenant_cat ON fee_heads (tenant_id, category_id, is_active);
```

---

## 3. API Design

### 3.1 Create Fee Head
- **Method**: `POST`
- **Route**: `/api/v1/fee-heads`
- **Request Payload**:
```json
{
  "category_id": "7f9c8d20-1a2b-4c3d-8e4f-5a6b7c8d9e0f",
  "name": "Composite Tuition Fee",
  "code": "TUIT_COMP",
  "frequency_type": "RECURRING",
  "is_refundable": false,
  "is_taxable": false,
  "hsn_sac_code": "999293",
  "gst_rate_pct": 0.00,
  "ledger_account_code": "INC_FEES_TUIT"
}
```
- **Response**: `201 Created`
```json
{
  "id": "e2b3c4d5-6a7b-8c9d-0e1f-2a3b4c5d6e7f",
  "tenant_id": "9a1b2c3d-4e5f-6a7b-8c9d-0e1f2a3b4c5d",
  "category_id": "7f9c8d20-1a2b-4c3d-8e4f-5a6b7c8d9e0f",
  "name": "Composite Tuition Fee",
  "code": "TUIT_COMP",
  "frequency_type": "RECURRING",
  "is_refundable": false,
  "is_taxable": false,
  "hsn_sac_code": "999293",
  "gst_rate_pct": 0.00,
  "ledger_account_code": "INC_FEES_TUIT",
  "is_active": true,
  "created_at": "2026-11-04T10:00:00Z"
}
```

### 3.2 List Fee Heads
- **Method**: `GET`
- **Route**: `/api/v1/fee-heads?category_id={id}&is_active=true`
- **Response**: `200 OK`
```json
{
  "items": [
    {
      "id": "e2b3c4d5-6a7b-8c9d-0e1f-2a3b4c5d6e7f",
      "name": "Composite Tuition Fee",
      "code": "TUIT_COMP",
      "category_name": "Academic Fees",
      "frequency_type": "RECURRING",
      "is_refundable": false,
      "is_taxable": false,
      "ledger_account_code": "INC_FEES_TUIT",
      "is_active": true
    }
  ],
  "total": 1
}
```

---

## 4. Frontend Architecture

### Component Hierarchy
```
src/app/(dashboard)/fees/heads/
├── page.tsx                     # Main layout & container
├── _components/
│   ├── FeeHeadHeader.tsx        # Action bar & "New Fee Head" trigger
│   ├── FeeHeadFilters.tsx       # Search by name/code, filter by category/tax status
│   ├── FeeHeadTable.tsx         # Data table with status toggle & edit actions
│   ├── FeeHeadFormDialog.tsx    # Modal form with dynamic validation
│   └── TaxConfigSection.tsx     # Conditional HSN/SAC + GST rate inputs
```

### State Management & Data Fetching
- **Server Cache**: TanStack React Query (`queryKey: ['fee-heads', tenantId, filters]`).
- **Form State**: `react-hook-form` + `zod` schema enforcing conditional validation:
  ```typescript
  const feeHeadSchema = z.object({
    category_id: z.string().uuid(),
    name: z.string().min(2).max(150),
    code: z.string().regex(/^[A-Z0-9_]+$/),
    frequency_type: z.enum(['ONE_TIME', 'RECURRING', 'OPTIONAL']),
    is_refundable: z.boolean(),
    is_taxable: z.boolean(),
    hsn_sac_code: z.string().optional(),
    gst_rate_pct: z.number().min(0).max(28).optional(),
    ledger_account_code: z.string().min(2),
  }).refine((data) => !data.is_taxable || (data.hsn_sac_code && data.gst_rate_pct !== undefined), {
    message: "HSN code and GST rate required when taxable",
    path: ["hsn_sac_code"]
  });
  ```
