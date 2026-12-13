# Student Information System (SIS) — Complete Reverse-Engineered Architecture

> **Source**: Reverse-Engineered from [Schoolites Student Information System](https://schoolites.com/services/student-information-system)  
> **Author**: Principal Full-Stack Architect  
> **Target Stack**: FastAPI (Python 3.13) / SQLAlchemy 2.0 Async / PostgreSQL 16 / Next.js 16 (App Router) / TypeScript / Tailwind CSS  
> **Current Phase Scope**: Admin Panel Master SIS (Reusable Data & API Layer for Future Principal, Teacher & Student/Parent Panels)

---

## Executive Summary

This specification defines the complete end-to-end architecture for the **Student Information System (SIS)** inside the EduCore Admin Panel. It covers **65+ pre-configured and UDISE+ compliant student fields**, **360° Student Profiles** (Personal, Guardians, Academics, Attendance, Fees, Health/Medical, Cloud Documents), **3 Directory View Modes** (Profile Card View, Sortable List View, Detailed 360° View), **Smart Bulk Excel/CSV Import Wizard**, **Multi-Criteria Filtering & UDISE+ Exporter**, and the **1-Click Bulk Class Promotion Engine**.

---

## 1. Multi-Panel Architecture & Role Boundaries

```mermaid
flowchart TB
    subgraph Panels["Multi-Panel SaaS Presentation Layer"]
        AdminPanel["1. Admin Panel (ACTIVE SCOPE)\nFull CRUD, Bulk Import, UDISE+ Export,\nDocument Verification, Bulk Promotion"]
        PrincipalPanel["2. Principal Panel (Phase Next)\nExecutive Analytics, Age Override Approvals,\nConcession Signoffs, TC Authorization"]
        TeacherPanel["3. Teacher Panel (Phase Later)\nAssigned Class Roster, Daily Attendance,\nExam Marks Entry, Medical Alerts"]
        ParentStudentPanel["4. Student & Parent Panel (Phase Later)\nRead-Only 360° Profile, Fee Payment,\nReport Card & Receipt Downloads"]
    end

    subgraph CoreAPI["Unified FastAPI Backend (/api/v1/students)"]
        SISService["Student Lifecycle & 360° Service"]
        ImportEngine["Smart CSV/Excel & UDISE+ Import Engine"]
        ExportEngine["Multi-Format & UDISE+ Compliance Exporter"]
        RolloverEngine["Bulk Class Promotion & Rollover Engine"]
    end

    subgraph Database["PostgreSQL 16 Multi-Tenant Storage (RLS + school_id)"]
        Profiles[(student_profiles - 45 cols)]
        Enrollments[(student_enrollments & history)]
        Guardians[(guardian_profiles & relationships)]
        Medical[(student_medical_records - 20 cols)]
        Documents[(student_documents - Cloud Vault)]
    end

    Panels --> CoreAPI
    CoreAPI --> Database
```

---

## 2. Component Specifications Index

| Component # | Specification Document | Key Deliverables |
| :--- | :--- | :--- |
| **Component 1** | [01-core-student-database-and-50plus-schema.md](file:///d:/school_managemtn_antigravity/docs/student-information-system/01-core-student-database-and-50plus-schema.md) | 65+ fields across `student_profiles`, `guardian_profiles`, `student_medical_records`, `student_documents`, and 6-tab onboarding/edit form |
| **Component 2** | [02-admin-panel-profile-views-360.md](file:///d:/school_managemtn_antigravity/docs/student-information-system/02-admin-panel-profile-views-360.md) | Profile Card View, Sortable List View, and 7-Tab 360° Detailed Student Profile Drawer + ID Card Generator |
| **Component 3** | [03-smart-bulk-import-wizard-udise.md](file:///d:/school_managemtn_antigravity/docs/student-information-system/03-smart-bulk-import-wizard-udise.md) | 5-field minimal & 50+ field UDISE+ Excel/CSV import, smart column auto-mapper, duplicate detector, auto-admission numbering |
| **Component 4** | [04-advanced-filters-export-and-bulk-actions.md](file:///d:/school_managemtn_antigravity/docs/student-information-system/04-advanced-filters-export-and-bulk-actions.md) | 12-dimension filter bar, bulk multi-student field updater, Excel/PDF/CSV exporter, and UDISE+ pre-validation checker |
| **Component 5** | [05-academic-history-and-bulk-class-promotion.md](file:///d:/school_managemtn_antigravity/docs/student-information-system/05-academic-history-and-bulk-class-promotion.md) | Multi-year immutable academic timeline, 1-click bulk class promotion, stream mapping, detention toggles, TC generator |

---

## 3. Master Entity-Relationship (ER) Diagram

```mermaid
erDiagram
    SCHOOLS ||--o{ STUDENT_PROFILES : owns
    USERS ||--|| STUDENT_PROFILES : authenticates
    STUDENT_PROFILES ||--o{ STUDENT_ENROLLMENTS : enrolls_per_year
    STUDENT_ENROLLMENTS ||--o{ STUDENT_PLACEMENT_HISTORY : tracks_changes
    STUDENT_PROFILES ||--o| STUDENT_MEDICAL_RECORDS : maintains_health
    STUDENT_PROFILES ||--o{ STUDENT_DOCUMENTS : stores_cloud_docs
    STUDENT_PROFILES ||--o{ GUARDIAN_RELATIONSHIPS : links_family
    GUARDIAN_PROFILES ||--o{ GUARDIAN_RELATIONSHIPS : represents
    GUARDIAN_RELATIONSHIPS ||--o{ GUARDIAN_PERMISSIONS : authorizes
    PROMOTION_RUNS ||--o{ PROMOTION_RUN_ITEMS : audits_rollover
    STUDENT_PROFILES ||--o{ PROMOTION_RUN_ITEMS : transitions
```

---

## 4. Complete 65+ Field Coverage Matrix

| Category | Fields Included | Count |
| :--- | :--- | :--- |
| **1. Personal & Demographics** | `first_name`, `middle_name`, `last_name`, `full_name`, `date_of_birth`, `gender`, `blood_group`, `nationality`, `religion`, `caste`, `sub_caste`, `caste_category`, `minority_status`, `mother_tongue`, `birth_place`, `profile_photo_url`, `identification_mark_1`, `identification_mark_2` | **18** |
| **2. Government & UDISE+ IDs** | `admission_number`, `admission_date`, `aadhar_number`, `name_as_per_aadhar`, `apaar_id` (ABC ID), `pen_number` (UDISE+ PEN), `sats_id`, `passport_number` | **8** |
| **3. Contact & Address** | `student_mobile`, `whatsapp_number`, `student_email`, `current_address` (Line 1, Line 2, City, District, State, Pincode), `permanent_address`, `emergency_contact_name`, `emergency_contact_relation`, `emergency_contact_phone` | **13** |
| **4. Socio-Economic & Previous School** | `admission_category` (RTE/EWS/Gen), `is_bpl`, `bpl_card_number`, `is_cwsn`, `cwsn_impairment_type`, `is_single_girl_child`, `is_orphan`, `previous_school_name`, `previous_school_udise_code`, `previous_school_board`, `previous_class_studied`, `tc_number`, `tc_issue_date` | **13** |
| **5. Academic & Facilities** | `medium_of_instruction`, `second_language`, `third_language`, `house_name`, `transport_availed`, `bus_route_id`, `pickup_stop_name`, `hostel_availed`, `hostel_room_number`, `custom_fields` | **10** |
| **6. Parents & Guardians** | `display_name`, `relationship_type`, `relationship_contact_phone`, `whatsapp_number`, `relationship_contact_email`, `occupation`, `organization_name`, `designation`, `qualification`, `annual_income`, `aadhar_number`, `pan_number`, `office_address`, `is_primary_contact`, `can_pickup`, `verification_status` | **16** |
| **7. Health & Medical Info** | `height_cm`, `weight_kg`, `bmi`, `vision_left`, `vision_right`, `uses_spectacles`, `dental_hygiene`, `hearing_status`, `allergies`, `chronic_conditions`, `regular_medications`, `vaccination_records`, `disability_type`, `disability_percentage`, `family_doctor_name`, `family_doctor_phone`, `preferred_hospital`, `health_insurance_policy_no`, `emergency_medical_notes` | **19** |
| **8. Cloud Document Vault** | `document_type` (Birth Cert, TC, Aadhaar, Medical, Character, Caste, Income, Marksheet, Photo), `document_number`, `issued_by`, `issue_date`, `file_url`, `verification_status`, `verified_by` | **10** |
| **Total Structured Fields** | | **107 Fields** |

---

## 5. Step-by-Step Build Execution Order

1. **Step 1 (Component 1)**: Run migration `006_upgrade_sis_50plus_fields.py`, extend SQLAlchemy models & Pydantic schemas, add Medical & Document endpoints, and upgrade the Admin Student Onboarding/Edit Modal.
2. **Step 2 (Component 2)**: Build the Card/List View switcher and the 7-Tab 360° Student Profile Drawer (`/api/v1/students/{id}/360`) + Printable ID Card modal.
3. **Step 3 (Component 3)**: Build the 4-Step Smart Bulk Import Wizard (Template download, Column Auto-Mapper, Duplicate/Validation staging preview, Batch commit).
4. **Step 4 (Component 4)**: Build the 12-Criterion Advanced Filter Bar, Floating Bulk Update Bar (`PATCH /api/v1/students/bulk-update`), and UDISE+ Compliance Exporter.
5. **Step 5 (Component 5)**: Upgrade the Bulk Class Promotion Console with Stream Progression rules, Section Capacity meters, Multi-Year Academic Timeline, and Transfer Certificate generator.
