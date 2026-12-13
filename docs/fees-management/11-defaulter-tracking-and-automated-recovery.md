# Technical Architecture: 5. Defaulter Tracking & Automated Recovery

## 1. Business Logic & User Flow

```mermaid
flowchart TD
    A[Nightly Defaulter Scanner: Cron Job] --> B[Scan All student_fee_installments Where balance > 0 AND CURRENT_DATE > due_date]
    B --> C[Compute Aging Bracket: 1-15d, 16-30d, 31-60d, 61-90d, 90+d]
    C --> D[Generate Actionable Defaulter Register]
    D --> E{Automated Dues Reminder Strategy}
    E -->|Pre-Due -3 Days| F[WhatsApp / SMS Reminder: Friendly Alert + Link]
    E -->|On Due Date 0 Days| G[WhatsApp Reminder: Due Today Alert + UPI Link]
    E -->|Overdue +7 Days| H[Urgent Notice: Late Fine Warning + Intent Link]
    E -->|Severe Overdue +30 Days| I[Administrative Follow-up Call & Portal Restrict]
    
    H --> J[Parent Clicks WhatsApp Direct Payment Link]
    J --> K[Opens Pre-filled Instant UPI / PhonePe Checkout]
    K --> L[Parent Clears Dues -> Status Automatically Flips to PAID]
    L --> M[Auto Remove from Defaulters List]
```

### Key Business Capabilities:
1. **Intelligent Aging Analysis**: Categorizes outstanding amounts into customizable risk brackets (e.g. 0-15 days, 16-30 days, 31-60 days, 60+ days) with class-wise and route-wise aggregations.
2. **Omnichannel Messaging Automation**: Integrates WhatsApp Business API (e.g., via Gupshup/Interakt/Twilio) and SMS gateways with dynamic template variables (Student Name, Class, Pending Amount, Due Date, Direct TinyURL).
3. **Automated Defaulter Sanctions**: Configurable administrative toggles:
   - Temporarily suppress report card / exam admit card downloads on parent portal if dues remain unpaid past threshold.
   - Flag student profile on teacher attendance register for counseling follow-up.
4. **Accountant Call Log Register**: Allows office staff to log telephonic conversations, promised payment dates ("Will pay on 10th after salary"), and follow-up notes.

---

## 2. Database Schema

```sql
CREATE TYPE reminder_channel AS ENUM ('WHATSAPP', 'SMS', 'PUSH_NOTIFICATION', 'EMAIL');
CREATE TYPE reminder_delivery_status AS ENUM ('QUEUED', 'SENT', 'DELIVERED', 'READ', 'FAILED');

-- Omnichannel Communication Campaigns & Dues Logs
CREATE TABLE fee_reminder_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    student_id UUID NOT NULL,
    installment_id UUID NOT NULL REFERENCES student_fee_installments(id),
    channel reminder_channel NOT NULL,
    recipient_phone VARCHAR(20) NOT NULL,
    template_id VARCHAR(100) NOT NULL,
    message_content TEXT NOT NULL,
    short_payment_url TEXT NOT NULL,
    gateway_message_id VARCHAR(150),
    delivery_status reminder_delivery_status NOT NULL DEFAULT 'QUEUED',
    sent_at TIMESTAMPTZ,
    delivered_at TIMESTAMPTZ,
    read_at TIMESTAMPTZ,
    error_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_reminder_student ON fee_reminder_logs (tenant_id, student_id, created_at);

-- Manual Staff Tele-calling & Follow-up Log
CREATE TABLE fee_defaulter_followups (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    student_id UUID NOT NULL,
    caller_staff_id UUID NOT NULL,
    contacted_person VARCHAR(100) NOT NULL, -- "Father", "Mother", "Guardian"
    phone_called VARCHAR(20) NOT NULL,
    outcome VARCHAR(100) NOT NULL,          -- "PROMISED_TO_PAY", "DISPUTED_FEES", "WRONG_NUMBER", "SWITCHED_OFF"
    promised_payment_date DATE,
    staff_notes TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Defaulter Restrictions State
CREATE TABLE student_fee_restrictions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    student_id UUID NOT NULL UNIQUE,
    block_report_card BOOLEAN NOT NULL DEFAULT FALSE,
    block_hall_ticket BOOLEAN NOT NULL DEFAULT FALSE,
    block_portal_access BOOLEAN NOT NULL DEFAULT FALSE,
    last_evaluated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

---

## 3. API Design

### 3.1 Get Defaulters List with Aging Filters
- **Method**: `GET`
- **Route**: `/api/v1/defaulters?aging_bracket=31_60&grade_id={id}&min_balance=5000`
- **Response**: `200 OK`
```json
{
  "total_defaulters": 42,
  "total_overdue_amount": 684000.00,
  "items": [
    {
      "student_id": "8a9b0c1d-2e3f-4a5b-6c7d-8e9f0a1b2c3d",
      "student_name": "Aarav Sharma",
      "roll_no": "10-A-04",
      "grade_name": "Class 10-A",
      "parent_phone": "+919876543210",
      "overdue_days": 44,
      "base_overdue": 16000.00,
      "late_fines": 500.00,
      "total_due": 16500.00,
      "last_reminder_sent": "2026-10-28T09:30:00Z",
      "last_followup_status": "PROMISED_TO_PAY"
    }
  ]
}
```

### 3.2 Dispatch Bulk WhatsApp / SMS Reminders with Dynamic Links
- **Method**: `POST`
- **Route**: `/api/v1/defaulters/send-bulk-reminders`
- **Request Payload**:
```json
{
  "student_ids": ["8a9b0c1d-2e3f-4a5b-6c7d-8e9f0a1b2c3d"],
  "channels": ["WHATSAPP", "SMS"],
  "template_slug": "overdue_fee_reminder_with_upi_link"
}
```
- **Response**: `200 OK` (`{"queued_count": 42, "campaign_id": "CMP-202611-008"}`)

---

## 4. Frontend Architecture

### Component Hierarchy
```
src/app/(dashboard)/fees/defaulters/
├── page.tsx
├── _components/
│   ├── AgingSummaryCards.tsx    # Colored KPI tiles: 1-15d, 16-30d, 31-60d, 60+d
│   ├── DefaultersDataTable.tsx  # Sortable table with checkbox selections
│   ├── SendRemindersDialog.tsx  # Campaign preview with WhatsApp message mockup
│   ├── LogCallModal.tsx         # Telephonic follow-up popup with promised date picker
│   └── DefaulterActionBar.tsx   # "Send WhatsApp", "Send SMS", "Lock Admit Cards"
```
