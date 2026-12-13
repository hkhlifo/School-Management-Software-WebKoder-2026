# Technical Architecture: 9. Analytics, Audit & Reporting Hub

## 1. Business Logic & User Flow

```mermaid
flowchart TD
    A[Transactional Events: Payments, Receipts, Voids, Handovers] --> B[Real-Time Analytical Materialized Views / ClickHouse / PG Read Replica]
    B --> C[Executive Dashboard Engine]
    C --> D[KPIs: Real-time Collection Today, MTD, YTD, Collection % vs Target]
    C --> E[Payment Mode Breakup: PhonePe UPI vs Cash vs POS vs Cheque]
    C --> F[Class-Wise & Head-Wise Realization Percentages]
    
    B --> G[100+ Operational Reports Generator]
    G --> H[Defaulter Register with Contact Details & Overdue Days]
    G --> I[Concession & Scholarship Utilization Ledger]
    G --> J[Cheque Bounce & Return Register]
    G --> K[Cashier Shift Discrepancy & Handover Audit]
    G --> L[Daily Principal Morning Digest Automation]
    
    L --> M[Automated Scheduled Cron: 07:00 AM Email & WhatsApp PDF Digest]
```

### Key Reporting Capabilities:
1. **Executive Collection KPIs**:
   - `Collection Efficiency Rate = (Collected Fees / Total Demand Due to Date) * 100`.
   - Real-time today's collection counter updated via WebSockets.
2. **Comprehensive Report Matrix (100+ Custom & Standard Reports)**:
   - *Class & Section-Wise Collections*
   - *Fee Head Realization (Tuition vs Transport vs Hostel)*
   - *Payment Mode Breakdown (Cash vs UPI vs Card vs DD)*
   - *Defaulter Aging Summary (30 / 60 / 90+ days)*
   - *Daybook & Cashbook Register*
   - *Receipt Audit Register & Cancelled/Voided Receipts*
   - *Concession & Scholarship Beneficiaries Audit*
   - *GST Tax Summary (Exempt vs Taxable)*
   - *Advance Fees Carried Forward Register*
3. **Automated Principal & Management Email Digests**:
   - Daily 07:00 AM and 07:00 PM scheduled executive briefing delivered as password-protected PDF and WhatsApp summary.

---

## 2. Analytical Database Schema & Materialized Views

```sql
-- Materialized View for High-Performance Daily Collection Aggregates
CREATE MATERIALIZED VIEW mv_daily_collection_summary AS
SELECT 
    r.tenant_id,
    DATE(r.created_at) AS collection_date,
    r.payment_channel,
    COUNT(r.id) AS total_transactions,
    SUM(r.amount_paid) AS total_amount_collected,
    COUNT(DISTINCT r.student_id) AS distinct_students_paid
FROM fee_receipts r
WHERE r.is_voided = FALSE
GROUP BY r.tenant_id, DATE(r.created_at), r.payment_channel;

CREATE UNIQUE INDEX idx_mv_daily_summary ON mv_daily_collection_summary (tenant_id, collection_date, payment_channel);

-- Scheduled Email Digest Configurations
CREATE TABLE executive_report_schedules (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    report_type VARCHAR(50) NOT NULL, -- 'DAILY_COLLECTION_DIGEST', 'WEEKLY_DEFAULTER_SUMMARY'
    recipients_emails TEXT[] NOT NULL,
    recipients_whatsapp TEXT[],
    cron_expression VARCHAR(50) NOT NULL DEFAULT '0 19 * * *', -- 7 PM daily
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    last_dispatched_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

---

## 3. API Design

### 3.1 Get Executive Fees KPI Dashboard
- **Method**: `GET`
- **Route**: `/api/v1/analytics/fees/dashboard?academic_year_id={id}`
- **Response**: `200 OK`
```json
{
  "academic_year": "2026-27",
  "total_fee_demand": 45000000.00,
  "total_collected": 34200000.00,
  "collection_efficiency_pct": 76.0,
  "total_outstanding": 10800000.00,
  "today_collection": {
    "total": 384500.00,
    "cash": 42000.00,
    "upi_phonepe": 268000.00,
    "pos_card": 44500.00,
    "cheque": 30000.00
  },
  "top_overdue_grades": [
    { "grade": "Class 12-Science", "overdue": 1850000.00 },
    { "grade": "Class 10-A", "overdue": 1240000.00 }
  ]
}
```

### 3.2 Dynamic Report Generator (Export to Excel / PDF)
- **Method**: `POST`
- **Route**: `/api/v1/reports/export`
- **Request Payload**:
```json
{
  "report_slug": "class_wise_head_wise_collection",
  "format": "EXCEL",
  "filters": {
    "start_date": "2026-04-01",
    "end_date": "2026-11-04",
    "grade_ids": ["4b220000-0000-0000-0000-000000000010"]
  }
}
```
- **Response**: `200 OK` (`{"job_id": "job_9921", "download_url": "https://cdn.schoolites.com/exports/class_collection_20261104.xlsx"}`)

---

## 4. Frontend Architecture

### Component Hierarchy
```
src/app/(dashboard)/fees/analytics/
├── page.tsx
├── _components/
│   ├── CollectionKpiCards.tsx       # Live counters (Today, MTD, YTD)
│   ├── PaymentModeDonutChart.tsx    # Interactive mode share (PhonePe, Cash, POS, Cheque)
│   ├── GradeCollectionBarChart.tsx  # Target vs Collected by Class
│   ├── ReportBuilderModal.tsx       # 100+ report selector with column customizer
│   └── ScheduleDigestDialog.tsx     # Auto-email setup for Principal / Trustee
```
