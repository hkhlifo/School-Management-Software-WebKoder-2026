# Technical Architecture: 4. Refunds & Security Deposits

## 1. Business Logic & User Flow

```mermaid
flowchart TD
    A[Student Withdrawal / Admission Cancellation / TC Request] --> B[Clearance Department Signoffs: Library, Lab, Hostel, Sports]
    B --> C{Dues Outstanding?}
    C -->|Yes| D[Offset Dues against Caution Money Deposit]
    C -->|No| E[Calculate Full Refund Amount]
    D --> F[Compute Net Refund Payable]
    E --> F
    F --> G[Submit Refund Voucher Request]
    G --> H{Approval by Principal / Management}
    H -->|Approved| I[Disburse via Direct Bank NEFT/RTGS or Cheque]
    I --> J[Generate Official PDF Refund Voucher]
    J --> K[Post Double-Entry Ledger Debit Security Deposit Liability]
    
    subgraph Non-Destructive Voiding
        L[Wrong Receipt Entered by Cashier] --> M[Submit Void Request + Mandatory Reason]
        M --> N[Supervisor Auth & PIN]
        N --> O[Mark Receipt is_voided = TRUE]
        O --> P[Post Inverted Reversal Journal Entry]
        P --> Q[Never DELETE Database Row]
    end
```

### Business Rules & Safeguards:
1. **Zero-Deletion Policy**: Financial records (`fee_receipts`, `payment_transactions`, `student_fee_installments`) must NEVER be hard-deleted (`DELETE FROM ...`). Mistakes are remediated strictly via inverted ledger entries (`is_voided = TRUE` + reversal journal).
2. **Deposit Segregation**: Caution money deposits are booked as current liabilities (`Liability: Caution Money`), never as school revenue.
3. **No-Dues Clearance Gate**: Refund vouchers cannot be issued without verified clearance from Library (no lost books), Hostel (no property damage), and Labs.

---

## 2. Database Schema

```sql
CREATE TYPE refund_status AS ENUM ('REQUESTED', 'CLEARANCE_PENDING', 'APPROVED', 'DISBURSED', 'REJECTED');
CREATE TYPE disbursement_mode AS ENUM ('BANK_TRANSFER_NEFT', 'CHEQUE', 'ORIGINAL_PAYMENT_GATEWAY');

-- Caution Money Ledger (Per Student)
CREATE TABLE student_security_deposits (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    student_id UUID NOT NULL,
    fee_head_id UUID NOT NULL REFERENCES fee_heads(id),
    receipt_id UUID NOT NULL REFERENCES fee_receipts(id),
    original_deposit_amount NUMERIC(12, 2) NOT NULL,
    deductions_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    refunded_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    available_deposit_balance NUMERIC(12, 2) GENERATED ALWAYS AS (original_deposit_amount - deductions_amount - refunded_amount) STORED,
    status VARCHAR(50) NOT NULL DEFAULT 'HELD', -- 'HELD', 'PARTIALLY_REFUNDED', 'FULLY_REFUNDED'
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_student_deposit UNIQUE (tenant_id, student_id, fee_head_id)
);

-- Refund Vouchers
CREATE TABLE fee_refund_vouchers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    voucher_number VARCHAR(50) NOT NULL, -- e.g. REF-2026-00084
    student_id UUID NOT NULL,
    deposit_id UUID REFERENCES student_security_deposits(id),
    refund_reason TEXT NOT NULL,
    gross_refund_amount NUMERIC(12, 2) NOT NULL,
    deductions_breakup JSONB DEFAULT '{}'::jsonb, -- {"library_fine": 250, "damaged_asset": 500}
    net_payable_amount NUMERIC(12, 2) NOT NULL,
    status refund_status NOT NULL DEFAULT 'REQUESTED',
    disbursement_mode disbursement_mode,
    beneficiary_bank_name VARCHAR(100),
    beneficiary_account_no VARCHAR(50),
    beneficiary_ifsc VARCHAR(20),
    disbursement_ref_no VARCHAR(100), -- UTR or Cheque Number
    disbursed_at TIMESTAMPTZ,
    approved_by UUID,
    approved_at TIMESTAMPTZ,
    voucher_pdf_url TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_voucher_number UNIQUE (tenant_id, voucher_number)
);

-- Immutable Void / Cancellation Audit Log
CREATE TABLE receipt_void_audit_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    receipt_id UUID NOT NULL REFERENCES fee_receipts(id),
    voided_by_user_id UUID NOT NULL,
    authorized_by_supervisor_id UUID NOT NULL,
    reason TEXT NOT NULL,
    original_amount NUMERIC(12, 2) NOT NULL,
    reversal_journal_entry_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

---

## 3. API Design

### 3.1 Initiate Refund Voucher
- **Method**: `POST`
- **Route**: `/api/v1/refunds/vouchers`
- **Request Payload**:
```json
{
  "student_id": "8a9b0c1d-2e3f-4a5b-6c7d-8e9f0a1b2c3d",
  "refund_reason": "Transfer to another city due to parent relocation",
  "gross_refund_amount": 25000.00,
  "deductions": {
    "library_overdue": 300.00,
    "damaged_id_card": 200.00
  },
  "net_payable_amount": 24500.00,
  "disbursement_mode": "BANK_TRANSFER_NEFT",
  "beneficiary_details": {
    "account_name": "Rajesh Kumar Sharma",
    "account_number": "50100239129031",
    "ifsc_code": "HDFC0000128"
  }
}
```
- **Response**: `201 Created`

### 3.2 Non-Destructive Void of Duplicate / Erroneous Receipt
- **Method**: `POST`
- **Route**: `/api/v1/counter/receipts/{id}/void`
- **Request Payload**:
```json
{
  "supervisor_pin": "9812",
  "reason": "Duplicate entry - parent made online payment 5 mins prior"
}
```
- **Response**: `200 OK`
```json
{
  "receipt_id": "7b8c9d0e-1f2a-3b4c-5d6e-7f8a9b0c1d2e",
  "receipt_number": "SCH-REC-26-00492",
  "is_voided": true,
  "reversal_journal_id": "88aa1122-3344-5566-7788-99aabbccddeeff"
}
```

---

## 4. Frontend Architecture

### Component Hierarchy
```
src/app/(dashboard)/fees/refunds/
├── page.tsx
├── _components/
│   ├── ClearanceSignoffChecklist.tsx # Library, Lab, Sports, Hostel visual gates
│   ├── RefundCalculatorModal.tsx     # Gross deposit vs asset deductions vs Net
│   ├── RefundVoucherPrint.tsx        # Formal school discharge and refund voucher
│   └── VoidReceiptDialog.tsx         # Red alert supervisor PIN modal with audit warning
```
