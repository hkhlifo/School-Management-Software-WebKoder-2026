# Technical Architecture: 6. Invoicing, Receipts & Tax Compliance (GST)

## 1. Business Logic & User Flow

```mermaid
flowchart TD
    A[Payment Confirmed: Online or Cash] --> B[Trigger Tax & Invoice Generation Engine]
    B --> C{Evaluate Fee Heads in Transaction}
    C -->|Tuition & Academic Heads| D[HSN Code: 9992 / GST: NIL / EXEMPT]
    C -->|Hostel / Transport / Coaching| E[HSN Code: 9991 / 9964 / 9983 -> Calculate CGST 9% + SGST 9% OR IGST 18%]
    D --> F[Build Itemized Tax Invoice / Receipt]
    E --> F
    F --> G[Assign Sequential Fiscal Invoice Number e.g. INV/2026-27/01290]
    G --> H[Render Multi-Copy Vector PDF: Student Copy, School Copy, Bank Copy]
    H --> I[Store in S3/Cloud Storage + Compute SHA256 Integrity Hash]
    I --> J[Dispatch PDF Download Link via WhatsApp & Email]
    J --> K[Aggregate Tax Records into Monthly GSTR-1 / GSTR-3B B2C Register]
```

### Key Compliance Rules:
1. **GST Exemption for Educational Institutions**:
   - Primary and secondary education (up to Higher Secondary) core services (Tuition, Admission, Examination) are exempt under Notification No. 12/2017-Central Tax (Rate).
   - Non-core services (Third-party transport, commercial coaching, boarding hostels exceeding statutory thresholds) carry applicable GST. The engine enforces automated segregation per fee head.
2. **Sequential Multi-Copy Invoicing**:
   - Invoices carry school GSTIN, student state of supply (Place of Supply - POS code), and breakdown of Taxable Value, CGST, SGST, IGST.
   - Customizable print layouts: Single-page 3-part voucher (Student / Accounts / Bank), compact A5, or 80mm ESC/POS thermal slip.

---

## 2. Database Schema

```sql
-- Tax & Invoicing Configuration
CREATE TABLE school_tax_profiles (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL UNIQUE,
    school_legal_name VARCHAR(200) NOT NULL,
    trade_name VARCHAR(200),
    gstin VARCHAR(15), -- 15-digit Indian GST Identification Number
    state_code VARCHAR(2) NOT NULL, -- e.g. "07" for Delhi, "27" for Maharashtra
    pan_number VARCHAR(10) NOT NULL,
    invoice_prefix VARCHAR(20) NOT NULL DEFAULT 'INV/2026-27/',
    next_invoice_number INT NOT NULL DEFAULT 1,
    invoice_terms TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- GST Invoices & Receipts
CREATE TABLE tax_invoices (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    receipt_id UUID NOT NULL REFERENCES fee_receipts(id),
    student_id UUID NOT NULL,
    invoice_number VARCHAR(50) NOT NULL UNIQUE,
    invoice_date DATE NOT NULL DEFAULT CURRENT_DATE,
    place_of_supply VARCHAR(2) NOT NULL, -- State code
    is_interstate BOOLEAN NOT NULL DEFAULT FALSE,
    total_exempt_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    total_taxable_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    total_cgst_amount NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
    total_sgst_amount NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
    total_igst_amount NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
    grand_total NUMERIC(12, 2) NOT NULL,
    pdf_s3_url TEXT NOT NULL,
    pdf_sha256 VARCHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Line Item Tax Details
CREATE TABLE tax_invoice_items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    invoice_id UUID NOT NULL REFERENCES tax_invoices(id) ON DELETE CASCADE,
    fee_head_id UUID NOT NULL REFERENCES fee_heads(id),
    hsn_sac_code VARCHAR(20) NOT NULL,
    item_description VARCHAR(200) NOT NULL,
    base_amount NUMERIC(12, 2) NOT NULL,
    discount_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    taxable_value NUMERIC(12, 2) NOT NULL,
    gst_rate_pct NUMERIC(5, 2) NOT NULL DEFAULT 0.00,
    cgst_rate_pct NUMERIC(5, 2) NOT NULL DEFAULT 0.00,
    cgst_amount NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
    sgst_rate_pct NUMERIC(5, 2) NOT NULL DEFAULT 0.00,
    sgst_amount NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
    igst_rate_pct NUMERIC(5, 2) NOT NULL DEFAULT 0.00,
    igst_amount NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
    total_item_amount NUMERIC(12, 2) NOT NULL
);
```

---

## 3. API Design

### 3.1 Fetch Full GST Invoice / Receipt
- **Method**: `GET`
- **Route**: `/api/v1/invoices/{invoice_number}`
- **Response**: `200 OK`
```json
{
  "invoice_number": "INV/2026-27/00492",
  "invoice_date": "2026-11-04",
  "school_gstin": "07AAAAA0000A1Z5",
  "student": {
    "name": "Aarav Sharma",
    "grade": "10-A",
    "roll_no": "10-A-04"
  },
  "summary": {
    "exempt_value": 25000.00,
    "taxable_value": 5000.00,
    "cgst": 450.00,
    "sgst": 450.00,
    "igst": 0.00,
    "grand_total": 30900.00
  },
  "items": [
    {
      "fee_head": "Tuition Fee Q1",
      "hsn": "999293",
      "taxable_val": 25000.00,
      "gst_pct": 0.0
    },
    {
      "fee_head": "AC Hostel Lodging",
      "hsn": "9963",
      "taxable_val": 5000.00,
      "gst_pct": 18.0,
      "cgst": 450.00,
      "sgst": 450.00
    }
  ],
  "pdf_download_url": "https://cdn.schoolites.com/invoices/2026/INV_2026_00492.pdf"
}
```

### 3.2 Export GSTR-1 Monthly Summary (CSV / JSON)
- **Method**: `GET`
- **Route**: `/api/v1/reports/gst/gstr-1?year=2026&month=11`
- **Response**: Formatted B2C (Small) and Nil-Rated/Exempted tables ready for GST Portal upload.

---

## 4. Frontend Architecture

### Component Hierarchy
```
src/app/(dashboard)/fees/invoices/
├── page.tsx
├── _components/
│   ├── InvoiceTemplateDesigner.tsx # Visual layout editor (Logo, header, custom signatures)
│   ├── TaxBreakupTable.tsx         # Clear demarcation of Exempt vs Taxable heads
│   ├── MultiPartReceiptRenderer.tsx# 3-in-1 print preview (Student / Office / Bank Copy)
│   └── GSTRReportExporter.tsx      # Export tool for monthly tax filing
```
