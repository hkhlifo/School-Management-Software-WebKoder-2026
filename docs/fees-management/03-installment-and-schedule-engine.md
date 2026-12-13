# Technical Architecture: 1.3 Installment & Schedule Engine

## 1. Business Logic & User Flow

```mermaid
flowchart TD
    A[Admin Selects Fee Structure] --> B[Choose Installment Template: Monthly, Quarterly, Term-Wise, Custom]
    B --> C[Define Breakdown Percentages / Fixed Allocations]
    C --> D[Set Schedule: Due Dates & Grace Periods]
    D --> E[Configure Late Fee Calculation Rules]
    E --> F{Late Fee Model}
    F -->|Daily Compound| G[Base + (Days Overdue * Rate)]
    F -->|Flat Tiered Slabs| H[Days 1-7: ₹100, Days 8-15: ₹250, Days 16+: ₹500]
    F -->|Percentage| I[X% of Unpaid Balance per Month]
    G --> J[Validate Installment Sum == Total Fee Head Amount]
    H --> J
    I --> J
    J --> K[Generate Student Installment Vouchers]
```

### Execution Flow:
1. **Splitting Model**: Split parent `fee_structure_items` across `N` installments. Sum of installment percentages must strictly equal 100.00%.
2. **Timeline Definition**: Each installment is assigned:
   - `due_date`: Standard payment deadline.
   - `grace_period_days`: Window past due date with zero penalty.
   - `penalty_start_date`: `due_date + grace_period_days`.
3. **Late Fee Rule Engine**: Automated nightly cron evaluates overdue installments. Calculates penalty amount based on configured rule and generates ledger debit entry.
4. **Demand Generation**: Creates individual student installment records (`student_fee_installments`) linked to billing periods.

---

## 2. Database Schema

```sql
CREATE TYPE installment_frequency AS ENUM ('ANNUAL', 'BI_ANNUAL', 'TERM', 'QUARTERLY', 'MONTHLY', 'CUSTOM');
CREATE TYPE late_fee_calculation_type AS ENUM ('NONE', 'DAILY_FLAT', 'SLAB_FLAT', 'PERCENTAGE_PER_MONTH');

-- Installment Schedules
CREATE TABLE fee_installment_templates (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    fee_structure_id UUID NOT NULL REFERENCES fee_structures(id) ON DELETE CASCADE,
    name VARCHAR(100) NOT NULL,
    frequency installment_frequency NOT NULL DEFAULT 'QUARTERLY',
    total_installments INT NOT NULL CHECK (total_installments > 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Individual Installment Definitions
CREATE TABLE fee_installment_definitions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    template_id UUID NOT NULL REFERENCES fee_installment_templates(id) ON DELETE CASCADE,
    sequence_order INT NOT NULL,
    title VARCHAR(100) NOT NULL, -- e.g. "Q1 - April to June"
    due_date DATE NOT NULL,
    grace_period_days INT NOT NULL DEFAULT 5,
    late_fee_type late_fee_calculation_type NOT NULL DEFAULT 'SLAB_FLAT',
    late_fee_config JSONB NOT NULL DEFAULT '{}'::jsonb, 
    -- e.g. {"daily_rate": 20} or {"slabs": [{"days": 7, "fee": 100}, {"days": 15, "fee": 250}, {"days": 999, "fee": 500}]}
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_template_sequence UNIQUE (template_id, sequence_order)
);

-- Installment Line Item Shares
CREATE TABLE fee_installment_items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    installment_def_id UUID NOT NULL REFERENCES fee_installment_definitions(id) ON DELETE CASCADE,
    fee_head_id UUID NOT NULL REFERENCES fee_heads(id) ON DELETE RESTRICT,
    percentage_share NUMERIC(5, 2) NOT NULL CHECK (percentage_share >= 0 AND percentage_share <= 100),
    fixed_amount NUMERIC(12, 2),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Actual Student Installment Billing Records
CREATE TYPE installment_status AS ENUM ('UNPAID', 'PARTIALLY_PAID', 'PAID', 'OVERDUE', 'WAIVED');

CREATE TABLE student_fee_installments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    student_id UUID NOT NULL,
    installment_def_id UUID NOT NULL REFERENCES fee_installment_definitions(id) ON DELETE RESTRICT,
    base_amount NUMERIC(12, 2) NOT NULL,
    concession_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    fine_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    paid_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    balance_amount NUMERIC(12, 2) GENERATED ALWAYS AS (base_amount + fine_amount - concession_amount - paid_amount) STORED,
    status installment_status NOT NULL DEFAULT 'UNPAID',
    due_date DATE NOT NULL,
    last_payment_date TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_student_installment UNIQUE (tenant_id, student_id, installment_def_id)
);

CREATE INDEX idx_student_inst_status ON student_fee_installments (tenant_id, status, due_date);
```

---

## 3. API Design

### 3.1 Configure Installment Schedule
- **Method**: `POST`
- **Route**: `/api/v1/fee-structures/{id}/installments`
- **Request Payload**:
```json
{
  "name": "Standard 4-Quarter Plan",
  "frequency": "QUARTERLY",
  "installments": [
    {
      "sequence_order": 1,
      "title": "Quarter 1 (Apr-Jun)",
      "due_date": "2026-04-10",
      "grace_period_days": 5,
      "late_fee_type": "SLAB_FLAT",
      "late_fee_config": {
        "slabs": [
          { "max_days": 7, "fee": 100 },
          { "max_days": 15, "fee": 250 },
          { "max_days": 9999, "fee": 500 }
        ]
      },
      "percentage_split": 25.00
    }
  ]
}
```
- **Response**: `201 Created`

### 3.2 Nightly Late Fee Evaluation Job
- **Trigger**: Cron (00:00 Daily)
- **Service Route**: `POST /api/v1/jobs/evaluate-late-fees`
- **Payload**: `{ "tenant_id": "optional-tenant-uuid", "evaluation_date": "2026-11-04" }`
- **Logic**: Selects all `student_fee_installments` where `status IN ('UNPAID', 'PARTIALLY_PAID') AND (CURRENT_DATE > due_date + grace_period_days)`, recalculates `fine_amount`, posts journal debit entry.

---

## 4. Frontend Architecture

### Component Hierarchy
```
src/app/(dashboard)/fees/schedules/
├── page.tsx
├── _components/
│   ├── InstallmentTimelineView.tsx  # Interactive visual timeline of due dates
│   ├── SplitPercentageSliders.tsx   # Linked sliders guaranteeing 100% total
│   ├── LateFeeConfigCard.tsx        # Dynamic slab configurator
│   └── StudentInstallmentDrawer.tsx # Inspect individual student voucher breakdowns
```

### State Management
- Slider validation: Custom validator ensuring `Σ(installment.percentage) === 100.0`.
- Late fee rule builder dynamic JSON schema generator based on selected `late_fee_type`.
