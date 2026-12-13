# School Fee Management System - Complete Reverse Engineered Architecture

> **Source**: Reverse-Engineered from [Schoolites Fee Management Platform](https://schoolites.com/services/fees-management)  
> **Author**: Lead SaaS Software Architect & Reverse Engineer  
> **Target Stack**: FastAPI (Python) / PostgreSQL / Next.js / TypeScript / React Native  
> **Date**: 2026-11-04  

---

## Executive Summary

This document presents the complete production-grade SaaS architecture for an Indian School Fee Management System. It addresses multi-tenant school operations, complex fee structures, automated defaulter recovery, multi-gateway routing (with deep PhonePe Dynamic UPI support), offline counter operations (staff cashier wallets and daybook reconciliation), GST compliance, and double-entry accounting.

---

## Table of Contents

1. [System High-Level Architecture](#1-system-high-level-architecture)
2. [Module Index & Specifications](#2-module-index--specifications)
3. [Master Entity-Relationship (ER) Data Model](#3-master-entity-relationship-er-data-model)
4. [Mandatory Architectural Focus 1: PhonePe / Dynamic UPI Integration](#4-mandatory-architectural-focus-1-phonepe--dynamic-upi-integration)
5. [Mandatory Architectural Focus 2: Counter Cash, Staff Wallets & Daybook](#5-mandatory-architectural-focus-2-counter-cash-staff-wallets--daybook)
6. [Concessions, Scholarships & Waivers Engine](#6-concessions-scholarships--waivers-engine)
7. [Refunds, Caution Money & Zero-Deletion Voiding](#7-refunds-caution-money--zero-deletion-voiding)
8. [Automated Defaulter Tracking & Omnichannel Recovery](#8-automated-defaulter-tracking--omnichannel-recovery)
9. [GST Compliance & Invoicing Engine](#9-gst-compliance--invoicing-engine)
10. [Accounting, Daybook & Tally Prime Integration](#10-accounting-daybook--tally-prime-integration)
11. [Mobile Applications (Parent & Staff)](#11-mobile-applications-parent--staff)
12. [Analytics & 100+ Operational Reports](#12-analytics--100-operational-reports)
13. [Step-by-Step Implementation Roadmap](#13-step-by-step-implementation-roadmap)

---

## 1. System High-Level Architecture

```mermaid
flowchart TB
    subgraph Clients["Clients Layer"]
        ParentWeb["Parent Portal (Next.js)"]
        ParentApp["Parent Mobile App (iOS / Android)"]
        AdminWeb["Admin & Accountant Console (Next.js)"]
        StaffApp["Cashier POS Mobile App (Thermal Bluetooth)"]
    end

    subgraph API_Gateway["API Gateway & Auth"]
        Gateway["FastAPI Gateway / Reverse Proxy"]
        AuthService["JWT Multi-Tenant RBAC Auth"]
    end

    subgraph CoreServices["Core Domain Services"]
        FeeStructureSvc["Fee Structure & Installment Engine"]
        CollectionRouter["Multi-Gateway Payment Router"]
        CashDeskSvc["Counter Cashier Wallet & Shift Svc"]
        ConcessionSvc["Scholarship & Concession Engine"]
        DefaulterSvc["Defaulter Scanner & WhatsApp Reminder Svc"]
        TaxInvoiceSvc["GST Invoicing & PDF Receipt Svc"]
        AccountingSvc["Double-Entry General Ledger Svc"]
        AnalyticsSvc["Reporting & BI Engine"]
    end

    subgraph ExternalProviders["External Integrations"]
        PhonePe["PhonePe Payment Gateway (Dynamic UPI/QR)"]
        OtherPGs["Razorpay / Easebuzz / Cashfree / HDFC"]
        WhatsAppAPI["WhatsApp Business API (Gupshup/Interakt)"]
        TallyPrime["Tally Prime / ERP XML Sync"]
    end

    subgraph DataStore["Data & Persistence Layer"]
        PG_DB[(PostgreSQL 16 Primary DB)]
        RedisCache[(Redis Cache / Idempotency Locks)]
        S3Storage[(S3 / MinIO - Encrypted Receipts Vault)]
    end

    Clients --> Gateway
    Gateway --> AuthService
    Gateway --> CoreServices
    CollectionRouter --> PhonePe
    CollectionRouter --> OtherPGs
    DefaulterSvc --> WhatsAppAPI
    AccountingSvc --> TallyPrime
    CoreServices --> PG_DB
    CoreServices --> RedisCache
    TaxInvoiceSvc --> S3Storage
```

---

## 2. Module Index & Specifications

The architecture is decomposed into dedicated technical specifications:

| Module Code | Specification Document | Key Capabilities |
| :--- | :--- | :--- |
| **01** | [01-fee-head-and-category-catalog.md](file:///d:/school_managemtn_antigravity/docs/fees-management/01-fee-head-and-category-catalog.md) | Fee heads, tax categories, refundability flags, chart of accounts codes |
| **02** | [02-class-and-cohort-fee-allocation.md](file:///d:/school_managemtn_antigravity/docs/fees-management/02-class-and-cohort-fee-allocation.md) | Class, stream, quota allocations, immutable versioning, bulk assignment |
| **03** | [03-installment-and-schedule-engine.md](file:///d:/school_managemtn_antigravity/docs/fees-management/03-installment-and-schedule-engine.md) | Term/Quarter/Monthly plans, grace periods, daily/slab late fee crons |
| **04** | [04-multi-gateway-routing-engine.md](file:///d:/school_managemtn_antigravity/docs/fees-management/04-multi-gateway-routing-engine.md) | Multi-merchant credentials, routing by class/head, failover management |
| **05** | [05-online-collection-and-dynamic-upi.md](file:///d:/school_managemtn_antigravity/docs/fees-management/05-online-collection-and-dynamic-upi.md) | PhonePe dynamic QR, UPI intent deeplinks, secure webhook validation |
| **06** | [06-counter-cash-and-offline-collection.md](file:///d:/school_managemtn_antigravity/docs/fees-management/06-counter-cash-and-offline-collection.md) | Cashier drawers, currency note denomination counter, thermal receipts |
| **07** | [07-cashier-staff-wallets-and-shift-management.md](file:///d:/school_managemtn_antigravity/docs/fees-management/07-cashier-staff-wallets-and-shift-management.md) | Staff wallet limits, midday cash drops, waterfall partial amortizations |
| **08** | [09-concessions-waivers-and-scholarships.md](file:///d:/school_managemtn_antigravity/docs/fees-management/09-concessions-waivers-and-scholarships.md) | Sibling, merit, EWS discounts, multi-level approvals, award letters |
| **09** | [10-refunds-and-security-deposits.md](file:///d:/school_managemtn_antigravity/docs/fees-management/10-refunds-and-security-deposits.md) | Caution money lifecycle, clearance gates, non-destructive ledger voids |
| **10** | [11-defaulter-tracking-and-automated-recovery.md](file:///d:/school_managemtn_antigravity/docs/fees-management/11-defaulter-tracking-and-automated-recovery.md) | Aging brackets (30/60/90+ days), WhatsApp alerts, tele-calling register |
| **11** | [12-invoicing-receipts-and-tax-compliance.md](file:///d:/school_managemtn_antigravity/docs/fees-management/12-invoicing-receipts-and-tax-compliance.md) | GSTIN, HSN 9992 (exempt) vs taxable heads, GSTR-1 monthly exports |
| **12** | [13-accounting-reconciliation-and-financial-audit.md](file:///d:/school_managemtn_antigravity/docs/fees-management/13-accounting-reconciliation-and-financial-audit.md) | Double-entry journals, daybook reconciliations, Tally Prime XML export |
| **13** | [14-mobile-app-endpoints-and-ux.md](file:///d:/school_managemtn_antigravity/docs/fees-management/14-mobile-app-endpoints-and-ux.md) | Parent multi-child payments, accountant Bluetooth thermal POS app |
| **14** | [15-analytics-and-reporting-hub.md](file:///d:/school_managemtn_antigravity/docs/fees-management/15-analytics-and-reporting-hub.md) | Real-time KPI dashboards, 100+ reports, automated Principal digests |

---

## 3. Master Entity-Relationship (ER) Data Model

```mermaid
erDiagram
    TENANTS ||--o{ FEE_CATEGORIES : defines
    FEE_CATEGORIES ||--o{ FEE_HEADS : categorizes
    TENANTS ||--o{ FEE_STRUCTURES : configures
    FEE_STRUCTURES ||--o{ FEE_STRUCTURE_ITEMS : contains
    FEE_HEADS ||--o{ FEE_STRUCTURE_ITEMS : attaches
    
    FEE_STRUCTURES ||--o{ FEE_INSTALLMENT_TEMPLATES : defines
    FEE_INSTALLMENT_TEMPLATES ||--o{ FEE_INSTALLMENT_DEFINITIONS : contains
    
    STUDENTS ||--o{ STUDENT_FEE_ASSIGNMENTS : receives
    STUDENT_FEE_ASSIGNMENTS ||--o{ STUDENT_FEE_INSTALLMENTS : generates
    FEE_INSTALLMENT_DEFINITIONS ||--o{ STUDENT_FEE_INSTALLMENTS : instantiates
    
    STUDENTS ||--o{ FEE_RECEIPTS : issues
    STAFF_USERS ||--o{ FEE_RECEIPTS : collects
    CASHIER_SHIFTS ||--o{ FEE_RECEIPTS : groups
    STAFF_USERS ||--o{ STAFF_CASH_WALLETS : owns
    
    FEE_RECEIPTS ||--o{ INSTALLMENT_PAYMENT_ALLOCATIONS : liquidates
    STUDENT_FEE_INSTALLMENTS ||--o{ INSTALLMENT_PAYMENT_ALLOCATIONS : balances
    
    FEE_RECEIPTS ||--|| TAX_INVOICES : generates
    TAX_INVOICES ||--o{ TAX_INVOICE_ITEMS : details
    
    FEE_RECEIPTS ||--o{ JOURNAL_ENTRIES : creates
    JOURNAL_ENTRIES ||--o{ JOURNAL_ENTRY_LINES : records
    CHART_OF_ACCOUNTS ||--o{ JOURNAL_ENTRY_LINES : categorizes
```

---

## 4. Mandatory Architectural Focus 1: PhonePe / Dynamic UPI Integration

### Core Components:
1. **Dynamic QR Generation**:
   - Generates unique UPI payload: `upi://pay?pa={vpa}&pn={school_name}&am={exact_amount}&tr={transaction_ref}&cu=INR&tn={narration}`.
   - Non-editable amount lock prevents under/over payment.
   - 15-minute expiration window enforced via Redis TTL.
2. **UPI Intent Switch**:
   - Android & iOS direct deep-link triggers (`phonepe://pay?...`, `gpay://upi/pay?...`).
3. **Cryptographic Webhook Verification**:
   - Every incoming event validates signature against the shared Salt Key and Salt Index:
   $$\text{Signature} = \text{SHA256}(\text{Base64EncodedPayload} + \text{SaltKey}) + \text{"\#\#\#"} + \text{SaltIndex}$$
4. **Resilient Re-verification Worker**:
   - In case of network drops or lost webhooks, a Celery/cron task polls PhonePe Status API `/pg/v1/status/{merchantId}/{transactionId}` every 3 minutes.

---

## 5. Mandatory Architectural Focus 2: Counter Cash, Staff Wallets & Daybook

### Cash Safeguard Architecture:
1. **Staff Cashier Wallets**:
   - Every staff member operating a collection counter is assigned an internal wallet ledger.
   - Cash collected increments the cashier's wallet:
     $$\text{Wallet Balance} = \text{Opening Float} + \sum \text{Cash Collected} - \sum \text{Handed Over}$$
2. **Denomination Tracking**:
   - Cashiers record currency notes received (₹500, ₹200, ₹100, ₹50, ₹20, ₹10).
3. **Dual-Signoff Handover & Daybook Reconciliation**:
   - At shift end, cashier submits a handover request with physical cash count.
   - Head Accountant verifies count and approves handover in system.
   - Approving the handover flushes the cashier's wallet and credits the Central Vault Cash / Daybook ledger.
4. **Thermal Receipt Printing**:
   - Direct integration with 80mm and 58mm ESC/POS thermal printers via Web Bluetooth API and desktop USB raw print drivers.

---

## 6. Concessions, Scholarships & Waivers Engine

- **Categorized Concessions**: Sibling (2nd child, 3rd child), Staff Ward, EWS, Merit, Sports, Defense quota.
- **Rule Flexibility**: Supports percentage-based deductions (e.g. 25% off Tuition) or fixed monetary waivers (e.g. ₹10,000 off Total).
- **Scholarship Pipeline**: Application submission $\to$ Document verification (Income/Caste certificate) $\to$ Principal sanction $\to$ Formal PDF Award Letter generation $\to$ Automated installment balance reduction.

---

## 7. Refunds, Caution Money & Zero-Deletion Voiding

- **Caution Money Lifecycle**: Collected at admission as a current liability, held in trust, and cleared upon student exit via a Multi-Department Clearance Gate (Library, Lab, Hostel, Sports).
- **Strict Non-Destructive Policy**:
  - The database user lacks `DELETE` permissions on financial tables.
  - Inadvertent or erroneous cashier entries are voided using `is_voided = TRUE` accompanied by an authorized supervisor PIN and automated reversal journal entry.

---

## 8. Automated Defaulter Tracking & Omnichannel Recovery

- **Aging Buckets**: Automated grouping into `0-15 days`, `16-30 days`, `31-60 days`, and `60+ days overdue`.
- **Automated Communication Cadence**:
  - *Due Date -3 Days*: Gentle reminder via WhatsApp.
  - *Due Date*: "Due Today" alert with direct PhonePe UPI payment link.
  - *Overdue +7 Days*: Overdue notice with late fine breakdown.
  - *Overdue +30 Days*: Automated parent portal restriction (report card lock) and escalation to school tele-calling queue.

---

## 9. GST Compliance & Invoicing Engine

- **Automated Tax Segregation**:
  - Educational fees (Tuition, Admission, Examinations) mapped to **HSN 9992** (Exempt / 0% GST).
  - Commercial / ancillary heads (Hostel, Transport, Coaching) mapped to **HSN 9963 / 9964 / 9983** with automated CGST (9%) + SGST (9%) or IGST (18%) computation.
- **Monthly Tax Filing**: One-click GSTR-1 and GSTR-3B B2C summary generation.

---

## 10. Accounting, Daybook & Tally Prime Integration

- **Real-Time Double Entry**: Every transaction records balanced debit and credit entries in the General Ledger.
- **Payment Gateway MDR Reconciliation**: Matches gross collection against payment gateway settlement UTRs, automatically recording payment gateway merchant discount rates (MDR) and GST on transaction fees.
- **Tally XML Engine**: Direct export to Tally Prime standard XML format for zero-manual-entry accounting synchronization.

---

## 11. Mobile Applications (Parent & Staff)

- **Parent App**: Multi-sibling dashboard, instant fee payment via UPI Intent, real-time push notifications, and tamper-proof digital receipt PDF vault.
- **Staff / Cashier App**: Portable counter mode for events and field collection, Bluetooth thermal printing, and quick tele-calling logger with call outcomes.

---

## 12. Analytics & 100+ Operational Reports

- **Executive KPI Dashboard**: Live today's collection counter, payment mode share pie chart, collection efficiency percentage, and class-wise realization.
- **100+ Operational Reports**: Class-wise registers, head-wise collections, defaulter aging lists, concession utilization audit, cashier handover reconciliations, and automated daily email digests to the Principal.

---

## 13. Step-by-Step Implementation Roadmap

```mermaid
gantt
    title School Fee Management Implementation Roadmap
    dateFormat  YYYY-MM-DD
    section Phase 1: Core Setup
    Fee Heads & Category Schema          :p1_1, 2026-11-05, 5d
    Fee Structures & Cohort Allocation   :p1_2, after p1_1, 7d
    Installment & Late Fee Engine        :p1_3, after p1_2, 7d
    section Phase 2: Payments Engine
    Multi-Gateway Routing Engine         :p2_1, after p1_3, 6d
    PhonePe Dynamic UPI & Webhooks       :p2_2, after p2_1, 8d
    Counter Cash & Staff Wallets         :p2_3, after p2_2, 8d
    section Phase 3: Financial Controls
    Concessions & Scholarships           :p3_1, after p2_3, 6d
    Refunds & Security Deposits          :p3_2, after p3_1, 6d
    Daybook & Tally Export               :p3_3, after p3_2, 7d
    GST Invoicing & Receipts             :p3_4, after p3_3, 5d
    section Phase 4: Recovery & Portals
    Defaulter Scanner & WhatsApp Alerts  :p4_1, after p3_4, 7d
    Parent Portal & Mobile Checkout      :p4_2, after p4_1, 8d
    Staff Bluetooth POS App              :p4_3, after p4_2, 8d
    Analytics & Executive Reports        :p4_4, after p4_3, 7d
```

### Component Build Order:
1. **Week 1-2**: Master data models (`fee_heads`, `fee_categories`, `fee_structures`, `student_fee_installments`).
2. **Week 3-4**: Payment execution pipelines (PhonePe Dynamic QR, Webhook verification, Cash desk wallets).
3. **Week 5-6**: Adjustments and compliance (Concessions, Waivers, Refunds, GST invoices, Daybook reconciliation).
4. **Week 7-8**: Defaulter automation, parent mobile checkout, staff POS Bluetooth printing, and executive BI dashboards.

---
*End of Master Architecture Specification.*
