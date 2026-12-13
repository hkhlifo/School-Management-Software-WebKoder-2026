# Technical Architecture: 2.3 Counter Cash & Offline Collection (Cashier Wallets & Daybook)

## 1. Business Logic & User Flow

```mermaid
flowchart TD
    A[Cashier Starts Shift] --> B[Open Counter Register: Input Opening Float e.g. ₹2,000]
    B --> C[Parent Approaches Counter with Student Roll No / ID]
    C --> D[Fetch Student Ledger & Active Installments]
    D --> E[Select Fee Heads / Installments to Pay]
    E --> F[Select Payment Mode: Cash, Cheque, DD, POS Card]
    F -->|Cash Mode| G[Input Tendered Cash & Denomination Breakdown]
    G --> H[Calculate Change Return]
    H --> I[Post Cashier Wallet Balance Increment]
    I --> J[Generate Serialized Manual/Digital Receipt]
    J --> K[Print Receipt: Desktop Laser or Bluetooth Thermal]
    K --> L[End of Shift: Cashier Reconciles Physical Cash]
    L --> M[Initiate Handover to Head Accountant]
    M --> N[Head Accountant Approves Handover]
    N --> O[Post Daybook Journal Entry]
```

### Execution Flow & Mandatory Controls:
1. **Cashier Wallet (Internal Staff Custody)**:
   - Cash collected at counter is NOT immediately deposited to bank.
   - It increases the collecting staff member's ledger balance (`staff_cash_wallets`).
   - The cashier is personally accountable for the physical currency in their drawer.
2. **Denomination Logging**: Records counts of currency notes (₹500, ₹200, ₹100, ₹50, ₹20, ₹10, coins) to prevent counting disputes.
3. **Receipt Generation**:
   - Sequential, tamper-evident receipt numbering with custom prefix (e.g., `SCH-RCPT-2026-00451`).
   - Simultaneous print routing to standard 80mm ESC/POS Bluetooth/USB thermal printers or full A4/A5 duplicate vouchers (Student Copy + Office Copy).
4. **Daybook Reconciliation**:
   - At shift end, cashier runs "Z-Report" (End-of-day summary).
   - Cashier physically transfers money to Head Accountant with handover request.
   - Head Accountant counts notes and clicks "Accept Handover", clearing cashier wallet and debiting Central School Cashbook / Bank Deposit In-Transit.

---

## 2. Database Schema

```sql
CREATE TYPE cash_shift_status AS ENUM ('OPEN', 'CLOSING_PENDING_AUDIT', 'CLOSED', 'DISCREPANCY_FLAGGED');
CREATE TYPE handover_status AS ENUM ('PENDING_APPROVAL', 'ACCEPTED', 'REJECTED');

-- Staff Cashier Wallet
CREATE TABLE staff_cash_wallets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    staff_user_id UUID NOT NULL,
    current_cash_balance NUMERIC(12, 2) NOT NULL DEFAULT 0.00 CHECK (current_cash_balance >= 0),
    max_holding_limit NUMERIC(12, 2) NOT NULL DEFAULT 100000.00, -- alert threshold
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_staff_wallet UNIQUE (tenant_id, staff_user_id)
);

-- Daily Counter Shifts (Daybook Sessions)
CREATE TABLE cashier_shifts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    staff_user_id UUID NOT NULL,
    shift_number VARCHAR(50) NOT NULL, -- e.g. SHIFT-20261104-01
    opening_time TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    closing_time TIMESTAMPTZ,
    opening_cash_float NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
    expected_cash_balance NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    actual_physical_cash NUMERIC(12, 2),
    cash_variance NUMERIC(10, 2) GENERATED ALWAYS AS (actual_physical_cash - expected_cash_balance) STORED,
    closing_denominations JSONB, -- {"500": 20, "200": 10, "100": 35}
    status cash_shift_status NOT NULL DEFAULT 'OPEN',
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_shift_number UNIQUE (tenant_id, shift_number)
);

CREATE INDEX idx_shifts_staff ON cashier_shifts (tenant_id, staff_user_id, status);

-- Offline / Cash Receipts
CREATE TABLE fee_receipts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    receipt_number VARCHAR(50) NOT NULL, -- Serialized: REC/26-27/00102
    student_id UUID NOT NULL,
    cashier_user_id UUID NOT NULL,
    shift_id UUID REFERENCES cashier_shifts(id),
    payment_channel payment_channel NOT NULL,
    amount_paid NUMERIC(12, 2) NOT NULL CHECK (amount_paid > 0),
    cash_tendered NUMERIC(12, 2),
    change_returned NUMERIC(12, 2) DEFAULT 0.00,
    cheque_or_dd_number VARCHAR(50),
    cheque_bank_name VARCHAR(100),
    cheque_date DATE,
    pos_rrn_reference VARCHAR(50),
    is_voided BOOLEAN NOT NULL DEFAULT FALSE,
    void_reason TEXT,
    voided_by UUID,
    voided_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tenant_receipt_no UNIQUE (tenant_id, receipt_number)
);

CREATE INDEX idx_receipt_student ON fee_receipts (tenant_id, student_id, created_at);
CREATE INDEX idx_receipt_cashier ON fee_receipts (tenant_id, cashier_user_id, created_at);

-- Cash Handover & Daybook Reconciliation Records
CREATE TABLE cash_handovers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    shift_id UUID NOT NULL REFERENCES cashier_shifts(id),
    from_cashier_id UUID NOT NULL,
    to_accountant_id UUID NOT NULL,
    declared_amount NUMERIC(12, 2) NOT NULL,
    accepted_amount NUMERIC(12, 2),
    discrepancy_amount NUMERIC(10, 2),
    status handover_status NOT NULL DEFAULT 'PENDING_APPROVAL',
    denominations JSONB NOT NULL,
    handover_timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reconciled_timestamp TIMESTAMPTZ,
    accountant_notes TEXT
);
```

---

## 3. API Design

### 3.1 Start Counter Shift
- **Method**: `POST`
- **Route**: `/api/v1/counter/shifts/start`
- **Request Payload**:
```json
{
  "opening_cash_float": 2000.00,
  "notes": "Morning Counter 1"
}
```
- **Response**: `201 Created` (`{"shift_id": "8f1a...", "shift_number": "SHIFT-20261104-01"}`)

### 3.2 Collect Counter Fee & Issue Manual Receipt
- **Method**: `POST`
- **Route**: `/api/v1/counter/collect-fee`
- **Request Payload**:
```json
{
  "student_id": "8a9b0c1d-2e3f-4a5b-6c7d-8e9f0a1b2c3d",
  "shift_id": "8f1a2b3c-4d5e-6f7a-8b9c-0d1e2f3a4b5c",
  "payment_channel": "CASH",
  "amount_paid": 15000.00,
  "cash_tendered": 15000.00,
  "denominations": { "500": 30 },
  "allocations": [
    { "installment_id": "c1d2e3f4-a5b6-7c8d-9e0f-1a2b3c4d5e6f", "amount": 15000.00 }
  ]
}
```
- **Response**: `201 Created`
```json
{
  "receipt_id": "7b8c9d0e-1f2a-3b4c-5d6e-7f8a9b0c1d2e",
  "receipt_number": "SCH-REC-26-00492",
  "amount_paid": 15000.00,
  "cashier_current_wallet": 17000.00,
  "thermal_print_command_base64": "G1RAWXBvczgw..."
}
```

### 3.3 Close Shift & Submit Daybook Handover
- **Method**: `POST`
- **Route**: `/api/v1/counter/shifts/{id}/submit-handover`
- **Request Payload**:
```json
{
  "to_accountant_id": "2e3f4a5b-6c7d-8e9f-0a1b-2c3d4e5f6a7b",
  "declared_cash_amount": 17000.00,
  "denominations": {
    "500": 32,
    "200": 4,
    "100": 2
  },
  "closing_notes": "All counter cash balanced with physical drawer"
}
```
- **Response**: `200 OK`

### 3.4 Accountant Approve Daybook Handover
- **Method**: `POST`
- **Route**: `/api/v1/counter/handovers/{id}/approve`
- **Request Payload**:
```json
{
  "accepted_amount": 17000.00,
  "deposit_to_ledger": "MAIN_CASH_ACCOUNT"
}
```
- **Response**: `200 OK`

---

## 4. Frontend Architecture

### Component Hierarchy
```
src/app/(dashboard)/fees/counter/
├── page.tsx                     # Cashier Point-of-Sale (POS) View
├── _components/
│   ├── StudentLookupBar.tsx     # Instant search by Roll No, Name, Father's Phone
│   ├── OutstandingFeeTable.tsx  # Multi-select checkable installment line items
│   ├── CashTenderCalculator.tsx # Currency note counter & change return calculator
│   ├── ThermalReceiptPreview.tsx# Thermal 80mm preview & Web Bluetooth printer connector
│   ├── CashierWalletPill.tsx    # Live badge showing active drawer balance (₹17,000)
│   └── ShiftHandoverModal.tsx   # Shift closure and denominations verification
```

### State Management
- Local persistent drawer state in IndexedDB (offline-resilient queue if connection drops).
- Web Bluetooth API integration (`navigator.bluetooth.requestDevice`) for direct ESC/POS wireless printing.
