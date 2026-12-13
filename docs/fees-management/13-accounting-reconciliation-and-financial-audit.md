# Technical Architecture: 7. Accounting, Reconciliation & Financial Audit

## 1. Business Logic & User Flow

```mermaid
flowchart TD
    A[Daily Collections Across All Channels: Cash, UPI, Cards, Cheques] --> B[Real-Time General Ledger Posting Engine]
    B --> C[Post Double-Entry Journal Entries]
    
    C --> D{Channel Type}
    D -->|Counter Cash| E[Daybook Reconciliation: Physical Cash vs Cashier Shift Logs]
    D -->|Online Gateways PhonePe/Razorpay| F[Bank Gateway Settlement Reconciliation]
    D -->|Cheques / DDs| G[Cheque Clearing / Bounce Register]
    
    E --> H[Flag Discrepancies: Shortage / Excess]
    F --> I[Download Gateway Settlement UTR Batch Files]
    I --> J[Match Gross Collection - MDR Fees - GST = Net Bank Credit]
    
    H --> K[Generate Audit-Ready Daybook & Cashbook Registers]
    J --> K
    G --> K
    
    K --> L[One-Click Export to Tally ERP 9 / Prime XML, Busy, Excel]
```

### Key Financial Controls:
1. **Strict Double-Entry Bookkeeping**:
   - Every transaction generates matched `DEBIT` and `CREDIT` line items.
   - Example 1 (Cash Collection): `Dr. Cashier Drawer (Asset) ₹15,000` / `Cr. Student Accounts Receivable (Asset) ₹15,000`.
   - Example 2 (PhonePe Settlement): `Dr. Bank Account (Asset) ₹24,528` + `Dr. Payment Gateway MDR Expense ₹400` + `Dr. Input GST on MDR ₹72` / `Cr. Payment Gateway Clearing Account ₹25,000`.
2. **Gateway Settlement Reconciliation (MDR & UTR Tracking)**:
   - Automated ingestion of PhonePe/Razorpay daily settlement reports matching gateway transaction fees and TDS/TCS with net bank credit.
3. **Tally Prime & ERP Integration**:
   - Generates schema-compliant Tally XML vouchers (`Receipt Vouchers`, `Contra Vouchers`, `Journal Vouchers`) for seamless ingestion into school accounting software without manual data entry.

---

## 2. Database Schema

```sql
-- Chart of Accounts Master
CREATE TYPE account_type AS ENUM ('ASSET', 'LIABILITY', 'EQUITY', 'REVENUE', 'EXPENSE');

CREATE TABLE chart_of_accounts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    account_code VARCHAR(50) NOT NULL, -- e.g. "1010-CASH-DRAWER", "4010-FEE-TUITION"
    account_name VARCHAR(150) NOT NULL,
    account_type account_type NOT NULL,
    parent_account_id UUID REFERENCES chart_of_accounts(id),
    is_system_account BOOLEAN NOT NULL DEFAULT FALSE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_chart_account_code UNIQUE (tenant_id, account_code)
);

-- Immutable General Ledger Journal Entries
CREATE TABLE journal_entries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    entry_number VARCHAR(50) NOT NULL, -- e.g. JRN-202611-00891
    entry_date DATE NOT NULL DEFAULT CURRENT_DATE,
    reference_type VARCHAR(50) NOT NULL, -- 'FEE_RECEIPT', 'REFUND_VOUCHER', 'GATEWAY_SETTLEMENT'
    reference_id UUID NOT NULL,
    narration TEXT NOT NULL,
    is_reversal BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_journal_entry_no UNIQUE (tenant_id, entry_number)
);

-- Journal Line Items (Balanced Debit / Credit)
CREATE TABLE journal_entry_lines (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    journal_entry_id UUID NOT NULL REFERENCES journal_entries(id) ON DELETE CASCADE,
    account_id UUID NOT NULL REFERENCES chart_of_accounts(id),
    debit_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.00 CHECK (debit_amount >= 0),
    credit_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.00 CHECK (credit_amount >= 0),
    CONSTRAINT chk_debit_or_credit CHECK (
        (debit_amount > 0 AND credit_amount = 0) OR 
        (credit_amount > 0 AND debit_amount = 0)
    )
);

-- Bank & Gateway Settlement Batches
CREATE TABLE gateway_settlement_batches (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    gateway_config_id UUID NOT NULL REFERENCES payment_gateway_configs(id),
    settlement_utr_ref VARCHAR(100) NOT NULL UNIQUE,
    settlement_date DATE NOT NULL,
    gross_amount NUMERIC(12, 2) NOT NULL,
    mdr_fee_amount NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
    gst_fee_amount NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
    net_credited_amount NUMERIC(12, 2) NOT NULL,
    transaction_count INT NOT NULL,
    is_reconciled BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

---

## 3. API Design

### 3.1 Get Daybook Register
- **Method**: `GET`
- **Route**: `/api/v1/accounting/daybook?date=2026-11-04`
- **Response**: `200 OK`
```json
{
  "date": "2026-11-04",
  "opening_cash": 12500.00,
  "collections": {
    "cash": 45000.00,
    "upi_phonepe": 182000.00,
    "pos_card": 35000.00,
    "cheque": 28000.00
  },
  "refunds_paid": 5000.00,
  "bank_deposits": 40000.00,
  "closing_cash_in_hand": 12500.00,
  "discrepancy": 0.00
}
```

### 3.2 Export Tally Prime XML
- **Method**: `GET`
- **Route**: `/api/v1/accounting/export/tally?start_date=2026-11-01&end_date=2026-11-04`
- **Response**: XML stream formatted for `<TALLYMESSAGE xmlns:UDF="TallyUDF">` importing into Tally Prime.

---

## 4. Frontend Architecture

### Component Hierarchy
```
src/app/(dashboard)/fees/accounting/
├── page.tsx
├── _components/
│   ├── DaybookReconciliationCard.tsx # Real-time drawer balance vs system tally
│   ├── GatewaySettlementBatchList.tsx# UTR tracking with fee breakdown (MDR, GST)
│   ├── GeneralLedgerViewer.tsx       # Drill-down journal entry viewer
│   └── TallyExportModal.tsx          # Export vouchers by date range with ledger mapping
```
