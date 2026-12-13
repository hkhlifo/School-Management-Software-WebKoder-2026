# Technical Architecture: Component 1 — Core Student Database & 50+ Multi-Field Schema

> **Source**: Reverse-Engineered from [Schoolites Student Information System](https://schoolites.com/services/student-information-system)  
> **Scope**: Admin Panel Master Data Layer (Reusable across Principal, Teacher, and Student/Parent Panels)

---

## 1. Business Logic & User Flow

```mermaid
flowchart TD
    A[Admin Opens Student Admission / Edit Form] --> B[Tab 1: Personal, Demographics & UDISE+ Identity]
    B --> C[Tab 2: Contact, Current & Permanent Address]
    C --> D[Tab 3: Parents, Guardians & Pickup Authorization]
    D --> E[Tab 4: Academic Placement, Previous School & Facilities]
    E --> F[Tab 5: Health, Medical & Emergency Profile]
    F --> G[Tab 6: Cloud Document Vault Uploads]
    G --> H{Run Pre-Commit Checks}
    H -->|Duplicate Detected| I[Prompt Admin with Similarity Match Modal]
    H -->|Age Rule Violation| J[Trigger Principal Age Override Request]
    H -->|Valid| K[Atomic DB Transaction: User + Profile + Enrollment + Guardians + Medical + Docs]
    K --> L[Generate Admission Number + CSPRNG One-Time Activation Credentials]
```

### Multi-Panel Boundary Architecture
- **Admin Panel (Current Scope)**: Full read/write authority over all 65+ student fields, document verification, guardian approval, medical updates, and lifecycle transitions.
- **Principal Panel (Future)**: Read-only 360° inspection, age-override approvals, scholarship approvals, TC counter-signature.
- **Teacher Panel (Future)**: Scoped read access to assigned class/section students (Roll No, Attendance, Marks, Emergency Medical Notes).
- **Student / Parent Panel (Future)**: Self-service read view of profile, attendance, marks, fee dues, and document downloads.

---

## 2. Complete 65+ Field Data Dictionary & Database Schema

### 2.1 Extended `student_profiles` Table (45 Fields)

```sql
CREATE TYPE caste_category_enum AS ENUM ('GENERAL', 'OBC', 'SC', 'ST', 'EWS', 'OTHER');
CREATE TYPE admission_quota_enum AS ENUM ('GENERAL', 'RTE', 'EWS', 'MANAGEMENT', 'STAFF_WARD', 'SPORTS', 'DEFENSE');
CREATE TYPE blood_group_enum AS ENUM ('A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-', 'UNKNOWN');

CREATE TABLE student_profiles (
    -- 1. Core Identity & Tenancy
    id VARCHAR(64) PRIMARY KEY,
    school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
    user_id VARCHAR(64) NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    admission_number VARCHAR(64) NOT NULL,
    admission_date DATE NOT NULL DEFAULT CURRENT_DATE,
    lifecycle_status VARCHAR(32) NOT NULL DEFAULT 'ACTIVE', -- ACTIVE, INACTIVE, TRANSFERRED, WITHDRAWN, PASSED_OUT, ALUMNI

    -- 2. Personal & Demographic Details (16 Fields)
    first_name VARCHAR(60) NOT NULL,
    middle_name VARCHAR(60),
    last_name VARCHAR(60),
    full_name VARCHAR(180) NOT NULL,
    date_of_birth DATE NOT NULL,
    gender VARCHAR(24) NOT NULL, -- MALE, FEMALE, OTHER
    blood_group VARCHAR(12),
    nationality VARCHAR(60) NOT NULL DEFAULT 'Indian',
    religion VARCHAR(60),
    caste VARCHAR(80),
    sub_caste VARCHAR(80),
    caste_category VARCHAR(32) DEFAULT 'GENERAL',
    minority_status BOOLEAN NOT NULL DEFAULT FALSE,
    mother_tongue VARCHAR(60),
    birth_place VARCHAR(120),
    profile_photo_url TEXT,
    identification_mark_1 VARCHAR(255),
    identification_mark_2 VARCHAR(255),

    -- 3. Government & UDISE+ Compliance IDs (7 Fields)
    aadhar_number VARCHAR(16),           -- 12-digit UIDAI (masked/encrypted at rest)
    name_as_per_aadhar VARCHAR(180),
    apaar_id VARCHAR(32),                -- 12-digit Automated Permanent Academic Account Registry (ABC ID)
    pen_number VARCHAR(32),              -- UDISE+ Permanent Education Number
    sats_id VARCHAR(64),                 -- State Achievement Tracking System ID
    sats_id_hash VARCHAR(64) UNIQUE,
    passport_number VARCHAR(32),

    -- 4. Contact & Residential Address (10 Fields)
    student_mobile VARCHAR(32),
    whatsapp_number VARCHAR(32),
    student_email VARCHAR(255),
    current_address JSONB NOT NULL DEFAULT '{}'::jsonb,
    -- {"line1": "", "line2": "", "city": "", "district": "", "state": "", "pincode": "", "country": "India"}
    permanent_address JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_permanent_same_as_current BOOLEAN NOT NULL DEFAULT TRUE,
    emergency_contact_name VARCHAR(150),
    emergency_contact_relation VARCHAR(60),
    emergency_contact_phone VARCHAR(32),

    -- 5. Admission Category, Socio-Economic & Previous School (12 Fields)
    admission_category VARCHAR(32) NOT NULL DEFAULT 'GENERAL', -- RTE, EWS, GENERAL, MANAGEMENT, STAFF_WARD
    is_bpl BOOLEAN NOT NULL DEFAULT FALSE,
    bpl_card_number VARCHAR(64),
    is_cwsn BOOLEAN NOT NULL DEFAULT FALSE, -- Child With Special Needs (UDISE+)
    cwsn_impairment_type VARCHAR(100),
    is_single_girl_child BOOLEAN NOT NULL DEFAULT FALSE,
    is_orphan BOOLEAN NOT NULL DEFAULT FALSE,
    previous_school_name VARCHAR(200),
    previous_school_udise_code VARCHAR(32),
    previous_school_board VARCHAR(64),      -- CBSE, ICSE, STATE_BOARD, IB, IGCSE
    previous_class_studied VARCHAR(32),
    tc_number VARCHAR(64),
    tc_issue_date DATE,

    -- 6. Academic Preferences & School Facilities (8 Fields)
    medium_of_instruction VARCHAR(32) DEFAULT 'English',
    second_language VARCHAR(32),
    third_language VARCHAR(32),
    house_name VARCHAR(50),                 -- Red, Blue, Green, Yellow
    transport_availed BOOLEAN NOT NULL DEFAULT FALSE,
    bus_route_id VARCHAR(64),
    pickup_stop_name VARCHAR(120),
    hostel_availed BOOLEAN NOT NULL DEFAULT FALSE,
    hostel_room_number VARCHAR(32),
    custom_fields JSONB NOT NULL DEFAULT '{}'::jsonb, -- School-defined dynamic fields

    -- 7. System & Audit Metadata
    current_academic_year_id VARCHAR(50) REFERENCES academic_years(id),
    is_graduated BOOLEAN NOT NULL DEFAULT FALSE,
    graduated_at VARCHAR(32),
    row_version INT NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_student_profiles_school_admission UNIQUE (school_id, admission_number)
);

CREATE INDEX idx_student_profiles_udise ON student_profiles (school_id, pen_number, apaar_id);
CREATE INDEX idx_student_profiles_demographics ON student_profiles (school_id, gender, caste_category, admission_category);
```

---

### 2.2 Extended `guardian_profiles` & `guardian_relationships` Tables (16 Fields)

```sql
CREATE TABLE guardian_profiles (
    id VARCHAR(64) PRIMARY KEY,
    school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
    user_id VARCHAR(64) REFERENCES users(id) ON DELETE SET NULL,
    display_name VARCHAR(150) NOT NULL,
    relationship_contact_phone VARCHAR(32) NOT NULL,
    whatsapp_number VARCHAR(32),
    relationship_contact_email VARCHAR(255),
    occupation VARCHAR(100),
    organization_name VARCHAR(150),
    designation VARCHAR(100),
    qualification VARCHAR(100),
    annual_income NUMERIC(14, 2),
    aadhar_number VARCHAR(16),
    pan_number VARCHAR(16),
    office_address TEXT,
    photo_url TEXT,
    is_alumni BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE guardian_relationships (
    id VARCHAR(64) PRIMARY KEY,
    school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
    guardian_profile_id VARCHAR(64) NOT NULL REFERENCES guardian_profiles(id) ON DELETE CASCADE,
    student_id VARCHAR(64) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
    relationship_type VARCHAR(32) NOT NULL DEFAULT 'FATHER', -- FATHER, MOTHER, LEGAL_GUARDIAN, GRANDPARENT
    is_primary_contact BOOLEAN NOT NULL DEFAULT FALSE,
    is_fee_payer BOOLEAN NOT NULL DEFAULT FALSE,
    can_pickup BOOLEAN NOT NULL DEFAULT TRUE,
    is_emergency_contact BOOLEAN NOT NULL DEFAULT TRUE,
    verification_status VARCHAR(32) NOT NULL DEFAULT 'PENDING', -- PENDING, OTP_VERIFIED, ADMIN_APPROVED, REJECTED, REVOKED
    verified_at TIMESTAMPTZ,
    approved_by VARCHAR(64),
    approved_at TIMESTAMPTZ,
    status VARCHAR(24) NOT NULL DEFAULT 'ACTIVE',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_guardian_student_link UNIQUE (school_id, guardian_profile_id, student_id)
);
```

---

### 2.3 New `student_medical_records` Table (20 Fields)

```sql
CREATE TABLE student_medical_records (
    id VARCHAR(64) PRIMARY KEY,
    school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
    student_id VARCHAR(64) NOT NULL UNIQUE REFERENCES student_profiles(id) ON DELETE CASCADE,
    blood_group VARCHAR(12),
    height_cm NUMERIC(5, 2),
    weight_kg NUMERIC(5, 2),
    bmi NUMERIC(4, 2) GENERATED ALWAYS AS (
        CASE WHEN height_cm > 0 THEN ROUND((weight_kg / ((height_cm / 100.0) * (height_cm / 100.0)))::numeric, 2) ELSE NULL END
    ) STORED,
    vision_left VARCHAR(20),            -- e.g. "6/6", "6/9"
    vision_right VARCHAR(20),
    uses_spectacles BOOLEAN NOT NULL DEFAULT FALSE,
    dental_hygiene VARCHAR(64),         -- NORMAL, CAVITIES, BRACES_REQUIRED
    hearing_status VARCHAR(64),         -- NORMAL, MILD_LOSS, AID_REQUIRED
    allergies JSONB NOT NULL DEFAULT '[]'::jsonb,           -- ["Peanuts", "Penicillin", "Dust"]
    chronic_conditions JSONB NOT NULL DEFAULT '[]'::jsonb,  -- ["Asthma", "Type 1 Diabetes"]
    regular_medications TEXT,
    vaccination_records JSONB NOT NULL DEFAULT '[]'::jsonb, -- [{"vaccine": "Tetanus", "date": "2025-06-10", "status": "COMPLETED"}]
    disability_type VARCHAR(100),
    disability_percentage NUMERIC(5, 2),
    family_doctor_name VARCHAR(150),
    family_doctor_phone VARCHAR(32),
    preferred_hospital VARCHAR(200),
    health_insurance_provider VARCHAR(150),
    health_insurance_policy_no VARCHAR(80),
    emergency_medical_notes TEXT,
    last_checkup_date DATE,
    updated_by VARCHAR(64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_student_medical_school ON student_medical_records (school_id, blood_group);
```

---

### 2.4 New `student_documents` Table (Cloud Document Vault - 16 Fields)

```sql
CREATE TYPE student_doc_type_enum AS ENUM (
    'BIRTH_CERTIFICATE',
    'TRANSFER_CERTIFICATE',
    'AADHAR_CARD',
    'MEDICAL_RECORD',
    'CHARACTER_CERTIFICATE',
    'CASTE_CERTIFICATE',
    'INCOME_CERTIFICATE',
    'PREVIOUS_MARKSHEET',
    'PASSPORT_PHOTO',
    'BPL_CARD',
    'DISABILITY_CERTIFICATE',
    'OTHER'
);

CREATE TYPE doc_verification_status AS ENUM ('PENDING', 'VERIFIED', 'REJECTED');

CREATE TABLE student_documents (
    id VARCHAR(64) PRIMARY KEY,
    school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
    student_id VARCHAR(64) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
    document_type VARCHAR(64) NOT NULL,
    document_title VARCHAR(150) NOT NULL,
    document_number VARCHAR(80),         -- Certificate No / Serial No
    issued_by VARCHAR(150),              -- Issuing Authority / Board
    issue_date DATE,
    file_name VARCHAR(255) NOT NULL,
    file_url TEXT NOT NULL,              -- Cloud Storage / S3 URL
    file_size_bytes BIGINT NOT NULL DEFAULT 0,
    mime_type VARCHAR(100) NOT NULL DEFAULT 'application/pdf',
    checksum_sha256 VARCHAR(64),
    verification_status VARCHAR(32) NOT NULL DEFAULT 'PENDING',
    verified_by VARCHAR(64),
    verified_at TIMESTAMPTZ,
    rejection_reason TEXT,
    uploaded_by VARCHAR(64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_student_docs_lookup ON student_documents (school_id, student_id, document_type, verification_status);
```

---

## 3. RESTful API Specification

### 3.1 Admit / Create Student with Full 50+ Fields
- **Method**: `POST`
- **Route**: `/api/v1/students`
- **Request Payload**:
```json
{
  "first_name": "Aarav",
  "middle_name": "Rajesh",
  "last_name": "Sharma",
  "full_name": "Aarav Rajesh Sharma",
  "date_of_birth": "2012-05-14",
  "gender": "MALE",
  "blood_group": "O+",
  "nationality": "Indian",
  "religion": "Hinduism",
  "caste": "Brahmin",
  "caste_category": "GENERAL",
  "mother_tongue": "Hindi",
  "birth_place": "New Delhi",
  "aadhar_number": "XXXX-XXXX-8912",
  "apaar_id": "ABC102938475",
  "pen_number": "PEN202699182",
  "student_mobile": "+919876543210",
  "student_email": "aarav.sharma@student.edu",
  "current_address": {
    "line1": "B-402, Green Valley Apartments",
    "city": "Noida",
    "district": "Gautam Buddha Nagar",
    "state": "Uttar Pradesh",
    "pincode": "201301"
  },
  "admission_category": "GENERAL",
  "is_bpl": false,
  "is_cwsn": false,
  "previous_school_name": "Lotus Valley Junior School",
  "previous_school_board": "CBSE",
  "previous_class_studied": "Class 8",
  "tc_number": "TC/2025/0912",
  "tc_issue_date": "2026-03-25",
  "medium_of_instruction": "English",
  "second_language": "Hindi",
  "third_language": "Sanskrit",
  "house_name": "Sapphire",
  "transport_availed": true,
  "bus_route_id": "ROUTE-04",
  "academic_session_id": "ay-2026-27",
  "class_id": "cls-9",
  "section_id": "sec-9a",
  "guardians": [
    {
      "full_name": "Rajesh Sharma",
      "relationship_type": "FATHER",
      "phone": "+919876543210",
      "email": "rajesh.sharma@example.com",
      "occupation": "Software Architect",
      "organization_name": "Infosys Ltd",
      "qualification": "M.Tech",
      "annual_income": 2400000,
      "is_primary_contact": true,
      "is_fee_payer": true,
      "can_pickup": true
    },
    {
      "full_name": "Neha Sharma",
      "relationship_type": "MOTHER",
      "phone": "+919876543211",
      "occupation": "Pediatrician",
      "qualification": "MD",
      "is_primary_contact": false,
      "can_pickup": true
    }
  ],
  "medical_info": {
    "blood_group": "O+",
    "height_cm": 154.0,
    "weight_kg": 46.5,
    "vision_left": "6/6",
    "vision_right": "6/6",
    "allergies": ["Dust", "Pollen"],
    "family_doctor_name": "Dr. V. K. Singh",
    "family_doctor_phone": "+919811122233"
  }
}
```

### 3.2 Update Student Full Profile
- **Method**: `PUT`
- **Route**: `/api/v1/students/{student_id}`

### 3.3 Upsert Student Health & Medical Record
- **Method**: `PUT`
- **Route**: `/api/v1/students/{student_id}/medical`

### 3.4 Upload & Verify Cloud Documents
- **Method**: `POST`
- **Route**: `/api/v1/students/{student_id}/documents`
- **Method**: `PATCH`
- **Route**: `/api/v1/students/{student_id}/documents/{document_id}/verify`

---

## 4. Admin Panel Frontend Architecture

### Component Structure
```
frontend/src/app/(dashboard)/students/
├── _components/
│   ├── StudentMasterFormModal.tsx     # 6-Tab 65+ Field Wizard / Edit Modal
│   ├── tabs/
│   │   ├── PersonalAndUdiseTab.tsx    # Name, DOB, Gender, Aadhaar, APAAR, PEN, Caste
│   │   ├── AddressAndContactTab.tsx   # Current vs Permanent Address auto-copy
│   │   ├── GuardiansManagerTab.tsx    # Father, Mother, Local Guardian cards
│   │   ├── PreviousSchoolTab.tsx      # TC No, Board, Medium, Transport, Hostel
│   │   ├── HealthAndMedicalTab.tsx    # BMI auto-calc, Allergies tag input, Vaccinations
│   │   └── CloudDocumentsTab.tsx      # Drag-drop uploader + Verification status badges
```
