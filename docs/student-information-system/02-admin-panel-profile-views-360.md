# Technical Architecture: Component 2 — Admin Panel Profile Views (Card, List & 360° Profile)

> **Source**: Reverse-Engineered from [Schoolites Student Information System](https://schoolites.com/services/student-information-system)  
> **Scope**: Admin Panel Directory Views & 360° Student Inspection Hub

---

## 1. Business Logic & User Flow

```mermaid
flowchart TD
    A[Admin Navigates to /students] --> B{Select View Mode}
    B -->|List View Default| C[Sortable Data Table: Admission No, Roll No, Name, Class-Sec, Guardian Phone, Fee Status, Attendance %]
    B -->|Profile Card View| D[Responsive 4-Column Grid: Student Photo, ID Badge, Class/Roll Chip, Quick Call/WhatsApp/360° CTAs]
    
    C --> E[Click Student Row or 'View 360° Profile']
    D --> E
    
    E --> F[Open 360° Detailed Student Profile Drawer / Full Page]
    F --> G[Tab 1: Overview & Personal Identity]
    F --> H[Tab 2: Parents, Guardians & OTP Verification]
    F --> I[Tab 3: Academic History, Exam Marks & Report Cards]
    F --> J[Tab 4: Attendance Analytics & Leave Log]
    F --> K[Tab 5: Fee Ledger, Pending Dues & Receipts]
    F --> L[Tab 6: Health, BMI, Allergies & Emergency Info]
    F --> M[Tab 7: Cloud Document Vault & ID Card Generator]
```

### Key Features of the Three View Modes:
1. **Profile Card View (Visual Snapshot)**:
   - Displays high-resolution student avatar/photo (or initials fallback), Admission Number badge, Class-Section-Roll pill, Blood Group tag, Primary Guardian Name + click-to-call/WhatsApp action, Attendance %, Fee Due indicator, and 1-click "Print ID Card" or "360° View".
2. **Sortable List View (High-Density Operations)**:
   - Multi-column sorting (`full_name`, `admission_number`, `roll_number`, `date_of_birth`, `created_at`).
   - Column visibility customizer (toggle UDISE PEN, APAAR ID, Caste Category, Bus Route, Blood Group).
   - Multi-row selection checkboxes for bulk operations.
3. **360° Detailed Student Profile**:
   - Unified single-source-of-truth view aggregating data across Academics, Attendance, Fees, Medical, and Documents without leaving the student screen.

---

## 2. Database Views & Aggregation Queries

```sql
-- High-Performance 360° Student Summary View for Card & List Directory
CREATE OR REPLACE VIEW vw_student_directory_summary AS
SELECT 
    sp.id AS student_id,
    sp.school_id,
    sp.admission_number,
    sp.full_name,
    sp.profile_photo_url,
    sp.date_of_birth,
    sp.gender,
    sp.blood_group,
    sp.caste_category,
    sp.admission_category,
    sp.pen_number,
    sp.apaar_id,
    sp.lifecycle_status,
    se.academic_year_id,
    ay.name AS academic_year_name,
    se.class_id,
    c.name AS class_name,
    se.section_id,
    s.name AS section_name,
    se.roll_number,
    se.enrollment_status,
    gp.display_name AS primary_guardian_name,
    gp.relationship_contact_phone AS primary_guardian_phone,
    gr.relationship_type AS primary_guardian_relation
FROM student_profiles sp
LEFT JOIN student_enrollments se 
    ON sp.id = se.student_id AND se.status = 'ACTIVE'
LEFT JOIN academic_years ay 
    ON se.academic_year_id = ay.id
LEFT JOIN classes c 
    ON se.class_id = c.id
LEFT JOIN sections s 
    ON se.section_id = s.id
LEFT JOIN guardian_relationships gr 
    ON sp.id = gr.student_id AND gr.is_primary_contact = TRUE
LEFT JOIN guardian_profiles gp 
    ON gr.guardian_profile_id = gp.id;
```

---

## 3. RESTful API Specification

### 3.1 Get 360° Student Profile (Aggregated Endpoint)
- **Method**: `GET`
- **Route**: `/api/v1/students/{student_id}/360`
- **Response**: `200 OK`
```json
{
  "profile": {
    "id": "sp-9a8b7c6d5e4f",
    "admission_number": "SCH-2026-0104",
    "full_name": "Aarav Rajesh Sharma",
    "date_of_birth": "2012-05-14",
    "gender": "MALE",
    "blood_group": "O+",
    "aadhar_number": "XXXX-XXXX-8912",
    "apaar_id": "ABC102938475",
    "pen_number": "PEN202699182",
    "caste_category": "GENERAL",
    "admission_category": "GENERAL",
    "house_name": "Sapphire",
    "lifecycle_status": "ACTIVE"
  },
  "current_enrollment": {
    "academic_year_name": "2026-2027",
    "class_name": "Class 9",
    "section_name": "Section A",
    "roll_number": "09",
    "enrollment_status": "ACTIVE"
  },
  "guardians": [
    {
      "display_name": "Rajesh Sharma",
      "relationship_type": "FATHER",
      "contact_phone": "+919876543210",
      "occupation": "Software Architect",
      "is_primary_contact": true,
      "can_pickup": true,
      "verification_status": "ADMIN_APPROVED"
    }
  ],
  "academics_summary": {
    "overall_grade": "A1",
    "overall_percentage": 93.4,
    "exams_taken": 3,
    "placement_history": [
      { "academic_year": "2025-2026", "class_name": "Class 8", "section_name": "A", "result": "PROMOTED" }
    ]
  },
  "attendance_summary": {
    "total_working_days": 140,
    "days_present": 134,
    "days_absent": 4,
    "days_leave": 2,
    "attendance_percentage": 95.71
  },
  "fee_summary": {
    "total_annual_fee": 68000.00,
    "paid_amount": 51000.00,
    "pending_dues": 17000.00,
    "next_due_date": "2026-12-10",
    "is_defaulter": false
  },
  "medical_record": {
    "blood_group": "O+",
    "height_cm": 154.0,
    "weight_kg": 46.5,
    "bmi": 19.61,
    "allergies": ["Dust", "Pollen"],
    "family_doctor_name": "Dr. V. K. Singh",
    "family_doctor_phone": "+919811122233"
  },
  "documents": [
    {
      "id": "doc-101",
      "document_type": "BIRTH_CERTIFICATE",
      "document_title": "Municipal Birth Certificate",
      "verification_status": "VERIFIED",
      "file_url": "/uploads/students/sp-9a8b7c6d5e4f/birth_cert.pdf"
    }
  ]
}
```

---

## 4. Admin Panel Frontend Architecture

### Component Structure
```
frontend/src/app/(dashboard)/students/
├── _components/
│   ├── ViewModeToggle.tsx             # Switch between List View, Card View, Compact View
│   ├── StudentCardGrid.tsx            # Responsive grid of rich student snapshot cards
│   ├── StudentSortableTable.tsx       # Multi-sort table with column visibility selector
│   ├── Student360Drawer.tsx           # Full-screen / slide-over 360° profile inspector
│   └── profile-tabs/
│       ├── Overview360Tab.tsx         # KPIs + Personal & UDISE+ summary cards
│       ├── AcademicRecords360Tab.tsx  # Exam marks chart, subject breakdown, report card PDF
│       ├── Attendance360Tab.tsx       # Monthly heatmap calendar, % gauge, leave log
│       ├── FeesAndDues360Tab.tsx      # Installment ledger, receipts download, concession tags
│       ├── Medical360Tab.tsx          # Vitals card, allergy red-banner, vaccination log
│       ├── DocumentsVault360Tab.tsx   # Preview modal, verify/reject buttons, upload dropzone
│       └── StudentIdCardModal.tsx     # Printable PVC/PDF Student ID Card with QR Code
```
