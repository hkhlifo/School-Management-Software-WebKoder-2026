# Technical Architecture: 2.1 Multi-Gateway Routing Engine

## 1. Business Logic & User Flow

```mermaid
flowchart TD
    A[Admin Adds Merchant Credentials] --> B[Supported Providers: PhonePe, Razorpay, Easebuzz, Cashfree, HDFC, SabPaisa, Stripe]
    B --> C[Configure Webhook Secrets & Salt Keys]
    C --> D[Define Gateway Routing Rules]
    D --> E{Routing Criteria}
    E -->|By Fee Head / Type| F[e.g. Tuition -> HDFC, Transport -> PhonePe]
    E -->|By Class / Cohort| G[e.g. Primary School -> Razorpay, High School -> Easebuzz]
    E -->|By Amount Threshold| H[e.g. UPI/Small Amount -> PhonePe, > ₹50K -> HDFC Netbanking]
    F --> I[Run Gateway Ping & Health Check]
    G --> I
    H --> I
    I -->|Active| J[Production Routing Engine Live]
```

### Execution Flow:
1. **Multi-Tenant Gateway Vault**: Credentials stored securely in KMS-encrypted database table (`api_key`, `merchant_id`, `salt_key`, `salt_index`, `webhook_secret`).
2. **Rule Matrix Evaluator**: When student/parent initiates checkout, order metadata is passed to the Router:
   - Target Grade / Section.
   - Target Fee Heads (Tuition vs Hostel vs Bus).
   - Expected transaction amount.
   - Payment method preference (UPI vs Card vs Netbanking).
3. **Failover & Load Distribution**: If preferred gateway reports error or latency > threshold, traffic automatically falls back to secondary merchant account.
4. **Isolated Settlements**: Payouts settle directly to the school's configured bank account tied to that gateway merchant ID.

---

## 2. Database Schema

```sql
CREATE TYPE payment_gateway_provider AS ENUM (
    'PHONEPE', 'RAZORPAY', 'EASEBUZZ', 'CASHFREE', 'HDFC_SMARTGATEWAY', 'SABPAISA', 'STRIPE'
);

-- Gateway Credentials Vault
CREATE TABLE payment_gateway_configs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    provider payment_gateway_provider NOT NULL,
    account_label VARCHAR(100) NOT NULL, -- e.g. "Primary Tuition HDFC Account"
    merchant_id VARCHAR(255) NOT NULL,
    credentials_encrypted JSONB NOT NULL, -- KMS encrypted {api_key, salt_key, salt_index, secret}
    webhook_secret VARCHAR(255) NOT NULL,
    is_test_mode BOOLEAN NOT NULL DEFAULT FALSE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tenant_provider_label UNIQUE (tenant_id, provider, account_label)
);

-- Routing Rules Table
CREATE TABLE payment_routing_rules (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    gateway_config_id UUID NOT NULL REFERENCES payment_gateway_configs(id) ON DELETE CASCADE,
    priority INT NOT NULL DEFAULT 1,
    grade_ids UUID[] DEFAULT '{}', -- empty means all grades
    fee_head_ids UUID[] DEFAULT '{}', -- empty means all heads
    min_amount NUMERIC(12, 2) DEFAULT 0.00,
    max_amount NUMERIC(12, 2),
    supported_methods VARCHAR(50)[] DEFAULT ARRAY['UPI', 'CARD', 'NETBANKING'],
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_routing_rules_tenant ON payment_routing_rules (tenant_id, priority, is_active);
```

---

## 3. API Design

### 3.1 Register Gateway Credentials
- **Method**: `POST`
- **Route**: `/api/v1/payment-gateways`
- **Request Payload**:
```json
{
  "provider": "PHONEPE",
  "account_label": "PhonePe School Collections",
  "merchant_id": "M22N6XXXXX",
  "credentials": {
    "salt_key": "4c3d-8e4f-5a6b7c8d9e0f",
    "salt_index": "1"
  },
  "webhook_secret": "whsec_99382173192",
  "is_test_mode": false
}
```
- **Response**: `201 Created`

### 3.2 Resolve Gateway for Checkout
- **Method**: `POST`
- **Route**: `/api/v1/payments/resolve-gateway`
- **Request Payload**:
```json
{
  "student_id": "8a9b0c1d-2e3f-4a5b-6c7d-8e9f0a1b2c3d",
  "fee_head_ids": ["e2b3c4d5-6a7b-8c9d-0e1f-2a3b4c5d6e7f"],
  "amount": 25000.00,
  "preferred_method": "UPI"
}
```
- **Response**: `200 OK`
```json
{
  "gateway_config_id": "99bb1100-0000-0000-0000-000000000001",
  "provider": "PHONEPE",
  "merchant_id": "M22N6XXXXX"
}
```

---

## 4. Frontend Architecture

### Component Hierarchy
```
src/app/(dashboard)/fees/gateways/
├── page.tsx
├── _components/
│   ├── GatewayCardsGrid.tsx     # Status cards for PhonePe, Razorpay, HDFC, etc.
│   ├── GatewayConfigModal.tsx   # Secured input for Merchant IDs and API/Salt Keys
│   ├── RoutingRulesBuilder.tsx  # Drag-and-drop rule precedence ordering
│   └── GatewayTestTerminal.tsx  # Sandboxed ₹1 transaction verification tool
```

### State Management
- Obfuscated credential masking: Never display stored API salts in plain text.
- Form verification: Live ping test button triggers server-side handshake before allowing rule activation.
