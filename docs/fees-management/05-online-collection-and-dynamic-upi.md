# Technical Architecture: 2.2 Online Collection & Dynamic UPI Integration (PhonePe Focused)

## 1. Business Logic & User Flow

```mermaid
sequenceDiagram
    autonumber
    actor Parent as Parent / Student
    participant UI as Mobile App / Web Portal
    participant API as School Backend Service
    participant PhonePe as PhonePe Gateway API
    participant Webhook as Secure Webhook Consumer
    participant Ledger as Fee Ledger & Receipts

    Parent->>UI: Select Outstanding Fee Installment
    UI->>API: POST /api/v1/payments/initiate (Installment IDs, Method=UPI)
    API->>API: Lock Installment State (Idempotency Key)
    API->>PhonePe: Create PG Order (Dynamic QR & Intent URL)
    PhonePe-->>API: Return paymentUrl, upiIntentUrl, qrPayload, txnId
    API-->>UI: Dynamic QR Code + UPI Deeplink (PhonePe, GPay, Paytm)
    
    alt Parent Scans Dynamic QR or Clicks Intent
        Parent->>PhonePe: Complete UPI MPIN Authorization
        PhonePe->>Webhook: POST /api/v1/payments/webhooks/phonepe (Encrypted Payload + X-VERIFY)
        Webhook->>Webhook: Validate SHA256(Base64Payload + "/pg/v1/status" + SaltKey) === X-VERIFY
        Webhook->>API: Process Verified Event (PAYMENT_SUCCESS)
        API->>Ledger: Settle Installment, Credit Bank, Debit Accounts Receivable
        API->>Ledger: Generate Cryptographically Signed Digital Receipt PDF
        API->>Parent: Push WhatsApp/SMS Confirmation + PDF Link
    else User Aborts or Timeout
        PhonePe->>Webhook: POST /webhooks/phonepe (PAYMENT_ERROR / EXPIRED)
        Webhook->>API: Release Installment Lock
    end
```

### Key Architectural Pillars:
1. **Dynamic UPI QR Code**: Built per transaction with encoded Merchant VPA, Exact Amount (strictly non-editable by parent), Expiry Timestamp (typically 10-15 minutes), and Unique Transaction Reference (`order_id`).
2. **UPI Intent Link**: Direct app switches on mobile devices (`phonepe://pay?...`, `upi://pay?...`) eliminating manual VPA typing.
3. **Double Verification (Webhook + Server-to-Server Fallback)**:
   - Webhook processing with strict `X-VERIFY` header calculation: `SHA256(base64_response + salt_key) + "###" + salt_index`.
   - Active status poller cron / worker checks pending orders every 3 minutes against PhonePe Status API `/pg/v1/status/{merchantId}/{transactionId}` to handle lost webhooks.
4. **Idempotency & Concurrency Locks**: Database level row-level locking (`SELECT ... FOR UPDATE`) prevents double payments.

---

## 2. Database Schema

```sql
CREATE TYPE payment_transaction_status AS ENUM (
    'INITIATED', 'PENDING_QR_SCAN', 'AUTHORIZED', 'SUCCESS', 'FAILED', 'BOUNCED', 'REFUNDED'
);

CREATE TYPE payment_channel AS ENUM ('PHONEPE_UPI_QR', 'PHONEPE_INTENT', 'NETBANKING', 'CARD', 'CASH', 'POS_SWIPE', 'CHEQUE');

-- Master Transactions Log
CREATE TABLE payment_transactions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    student_id UUID NOT NULL,
    gateway_config_id UUID REFERENCES payment_gateway_configs(id),
    transaction_ref VARCHAR(100) NOT NULL UNIQUE, -- Internal ID: SCH-TXN-202611-00192
    gateway_order_id VARCHAR(150),                -- PhonePe Merchant Transaction ID
    gateway_payment_id VARCHAR(150),              -- PhonePe Bank Reference Number (UTR)
    channel payment_channel NOT NULL,
    currency VARCHAR(3) NOT NULL DEFAULT 'INR',
    amount NUMERIC(12, 2) NOT NULL CHECK (amount > 0),
    fee_breakup JSONB NOT NULL,                   -- [{"installment_id": "...", "amount": 25000}]
    status payment_transaction_status NOT NULL DEFAULT 'INITIATED',
    qr_data TEXT,                                 -- Raw string payload for QR generator
    intent_url TEXT,                              -- upi://pay?...
    expires_at TIMESTAMPTZ NOT NULL,
    paid_at TIMESTAMPTZ,
    payer_vpa VARCHAR(100),                       -- parent@oksbi / 9876543210@ybl
    raw_response JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_txn_status ON payment_transactions (tenant_id, status, created_at);
CREATE INDEX idx_txn_gateway_ref ON payment_transactions (gateway_order_id);

-- Webhook Audit Log (Immutable)
CREATE TABLE payment_webhook_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID,
    provider payment_gateway_provider NOT NULL,
    headers JSONB NOT NULL,
    payload JSONB NOT NULL,
    signature_header VARCHAR(500) NOT NULL,
    is_valid_signature BOOLEAN NOT NULL,
    processed_status VARCHAR(50) NOT NULL,
    error_message TEXT,
    received_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

---

## 3. API Design

### 3.1 Initiate PhonePe / Dynamic UPI Checkout
- **Method**: `POST`
- **Route**: `/api/v1/payments/initiate-upi`
- **Request Payload**:
```json
{
  "student_id": "8a9b0c1d-2e3f-4a5b-6c7d-8e9f0a1b2c3d",
  "installment_ids": ["c1d2e3f4-a5b6-7c8d-9e0f-1a2b3c4d5e6f"],
  "channel": "PHONEPE_UPI_QR",
  "amount": 28500.00
}
```
- **Response**: `200 OK`
```json
{
  "transaction_ref": "SCH-TXN-202611-00192",
  "gateway_order_id": "PP_TXN_98721345091",
  "amount": 28500.00,
  "qr_data": "upi://pay?pa=schoolfees@ybl&pn=SchoolERP&am=28500.00&tr=SCH-TXN-202611-00192&cu=INR&tn=Q1+Fees",
  "intent_url": "phonepe://pay?pa=schoolfees@ybl&pn=SchoolERP&am=28500.00&tr=SCH-TXN-202611-00192",
  "expires_at": "2026-11-04T15:35:00Z"
}
```

### 3.2 Secure PhonePe Webhook Receiver
- **Method**: `POST`
- **Route**: `/api/v1/payments/webhooks/phonepe`
- **Headers**:
  - `X-VERIFY`: `a83b2791...###1`
- **Request Payload**:
```json
{
  "response": "base64_encoded_payload_string"
}
```
- **Handler Logic**:
```python
def verify_phonepe_webhook(base64_payload: str, x_verify: str, salt_key: str, salt_index: str) -> bool:
    import hashlib
    computed_hash = hashlib.sha256((base64_payload + salt_key).encode("utf-8")).hexdigest()
    expected_verify = f"{computed_hash}###{salt_index}"
    return hmac.compare_digest(expected_verify, x_verify)
```
- **Response**: `200 OK` (`{"status": "SUCCESS"}`)

### 3.3 Check Payment Status Polling
- **Method**: `GET`
- **Route**: `/api/v1/payments/status/{transaction_ref}`
- **Response**: `200 OK`
```json
{
  "transaction_ref": "SCH-TXN-202611-00192",
  "status": "SUCCESS",
  "paid_at": "2026-11-04T15:22:10Z",
  "receipt_id": "rcpt_9a8b7c6d5e",
  "receipt_pdf_url": "https://cdn.schoolites.com/receipts/2026/rcpt_9a8b7c6d5e.pdf"
}
```

---

## 4. Frontend Architecture

### Component Hierarchy
```
src/app/(portal)/parent/fees/checkout/
├── page.tsx
├── _components/
│   ├── DynamicUPIQRCard.tsx     # High-contrast SVG QR with active countdown timer (15:00)
│   ├── UPIIntentAppButtons.tsx  # Deep links for PhonePe, GPay, Paytm, BHIM
│   ├── PaymentStatusPoller.tsx  # Long polling / WebSocket listener for instant success screen
│   └── PaymentSuccessModal.tsx  # Confetti animation + "Download Receipt" CTA
```

### State Management & Recovery
- Countdown timer with automatic QR expiry and regeneration action.
- WebSocket or 2.5s polling loop on `GET /api/v1/payments/status/{ref}`.
- Auto-redirect upon `status === 'SUCCESS'` to digital receipt preview screen.
