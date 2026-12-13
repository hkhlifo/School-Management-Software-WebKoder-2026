# Technical Architecture: 2.4 & 2.5 Cashier Staff Wallets, Shifts & Partial Payment Tracking

## 1. Business Logic & User Flow

```mermaid
flowchart TD
    A[Parent Initiates Partial Payment] --> B{Check Minimum Threshold}
    B -->|Below Min % e.g. < 40%| C[Reject / Prompt Minimum Allowed]
    B -->|Meets Threshold| D[Select Installment & Amount]
    D --> E[Amortization Engine: Waterfall Priority Allocation]
    E --> F[Priority 1: Oldest Overdue Late Fines]
    F --> G[Priority 2: Tuition / Mandatory Heads]
    G --> H[Priority 3: Optional Facilities Transport/Hostel]
    H --> I[Update Student Installment: Status = PARTIALLY_PAID]
    I --> J[Carry Forward Remaining Balance to Next Cycle]
    J --> K[Update Cashier Wallet Ledger (Cash) OR Gateway (UPI)]
```

### Business Rules:
1. **Configurable Minimum Payment Threshold**: Schools can enforce rules such as "Must pay at least ₹5,000 or 50% of the active installment to proceed".
2. **Waterfall Liquidation Algorithm**:
   - Step 1: Outstanding penalties & fines accrued to date are settled first.
   - Step 2: Essential educational fee heads are amortized.
   - Step 3: Optional heads (Transport, Meals) are settled.
3. **Staff Wallet Custody Rules**:
   - If a cashier's wallet exceeds `max_holding_limit` (e.g. ₹1,00,000), further cash collections are blocked until a mid-day cash drop (partial handover) to the main safe occurs.
4. **Daybook Journaling**:
   - Every collection generates balanced journal entries:
     `Dr. Staff Cashier Wallet (Asset)` / `Cr. Student Accounts Receivable (Asset)`.
   - On handover approval:
     `Dr. Main Vault Cash (Asset)` / `Cr. Staff Cashier Wallet (Asset)`.

---

## 2. Database Schema

```sql
-- Wallet Transaction Log (Double-entry internal ledger)
CREATE TYPE wallet_txn_type AS ENUM ('COLLECTION', 'HANDOVER_DEPOSIT', 'CORRECTION_DEBIT', 'FLOAT_ISSUED');

CREATE TABLE staff_wallet_transactions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    wallet_id UUID NOT NULL REFERENCES staff_cash_wallets(id),
    shift_id UUID REFERENCES cashier_shifts(id),
    receipt_id UUID REFERENCES fee_receipts(id),
    txn_type wallet_txn_type NOT NULL,
    amount NUMERIC(12, 2) NOT NULL, -- Positive for incoming, negative for handover
    running_balance NUMERIC(12, 2) NOT NULL,
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_wallet_txns ON staff_wallet_transactions (tenant_id, wallet_id, created_at);

-- Partial Payment Amortization Ledger
CREATE TABLE installment_payment_allocations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    receipt_id UUID NOT NULL REFERENCES fee_receipts(id) ON DELETE CASCADE,
    student_installment_id UUID NOT NULL REFERENCES student_fee_installments(id),
    fee_head_id UUID NOT NULL REFERENCES fee_heads(id),
    allocated_fine_amount NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
    allocated_base_amount NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
    total_allocated NUMERIC(12, 2) GENERATED ALWAYS AS (allocated_fine_amount + allocated_base_amount) STORED,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_alloc_receipt ON installment_payment_allocations (receipt_id);
```

---

## 3. API Design

### 3.1 Partial Payment Allocation Endpoint
- **Method**: `POST`
- **Route**: `/api/v1/payments/partial-allocate`
- **Request Payload**:
```json
{
  "student_id": "8a9b0c1d-2e3f-4a5b-6c7d-8e9f0a1b2c3d",
  "tendered_amount": 10000.00,
  "installment_id": "c1d2e3f4-a5b6-7c8d-9e0f-1a2b3c4d5e6f"
}
```
- **Response**: `200 OK`
```json
{
  "allocated_to_fines": 500.00,
  "allocated_to_heads": [
    { "fee_head_code": "TUIT_TERM", "amount": 9500.00 }
  ],
  "previous_balance": 25500.00,
  "new_remaining_balance": 15500.00,
  "installment_status": "PARTIALLY_PAID"
}
```

### 3.2 Mid-Day Cash Drop (Partial Handover)
- **Method**: `POST`
- **Route**: `/api/v1/counter/wallets/midday-drop`
- **Payload**:
```json
{
  "drop_amount": 50000.00,
  "to_vault_accountant_id": "2e3f4a5b-6c7d-8e9f-0a1b-2c3d4e5f6a7b"
}
```
- **Response**: `201 Created`

---

## 4. Frontend Architecture

### Component Hierarchy
```
src/app/(dashboard)/fees/counter/
├── _components/
│   ├── PartialAmountInput.tsx   # Slider / number input with minimum threshold alert
│   ├── AmortizationPreview.tsx  # Dynamic bar breakdown showing which heads are getting cleared
│   └── WalletLimitAlert.tsx     # Warning badge when drawer cash exceeds threshold (e.g. ₹90,000 / ₹1,00,000)
```
