# Teacher Panel Dashboard & Operational Workspace — Technical Specification

> **Module:** Teacher Panel Dashboard & Classroom Workspace  
> **System Context:** Downstream Consumer of Principal & Administrator Allocations  
> **Document:** `teacher-panel-spec.md`  
> **Version:** 1.0.0 (Production-Ready)  
> **Target Stack:** FastAPI (Python 3.13) / PostgreSQL 16 / Redis 7 / Next.js 16 (App Router) / Tailwind CSS  

---

## 1. Executive Overview

The **Teacher Panel Dashboard** serves as the primary operational daily workspace for educators. Unlike administrative interfaces that provide macro institutional metrics, the Teacher Dashboard is strictly **action-oriented, pedagogical, and context-bounded**.

### Core Architectural Principles:
1. **Dynamic Downstream Synchronization:** The Teacher Panel does not maintain hardcoded or manually configured class allocations. It dynamically reflects assignments made upstream by the Principal and Administrator (`class_teacher_allocations`, `subject_teacher_allocations`, `timetable_slots`, and `teacher_proxy_allocations`). Reallocations made by the Principal at 08:00 AM immediately reflect on the teacher's dashboard on the next query.
2. **Deterministic Role Scoping (Zero Data Leakage):** Enforces strict isolation boundaries. A teacher can only inspect student profiles, academic rosters, medical alerts, and attendance histories for students enrolled in classes or sections to which they are officially assigned.
3. **High-Concurrency Morning Performance:** Optimized for peak simultaneous logins between 08:00 AM and 08:45 AM (when faculty mark attendance and check schedules). Delivers sub-300ms p95 API response times through covering indexes, composite primary keys, and Redis caching.
4. **Least-Privilege Execution:** Teachers consume schedule data in read-only mode and can only mutate operational data within their designated windows (e.g., attendance roll call, homework assignments, student diaries).

---

## 2. Widget Dictionary

| Widget ID | Widget Name | Description | Visualization Type | Data Source & Upstream Dependencies |
| :--- | :--- | :--- | :--- | :--- |
| `W-QUICK-ACT` | **Quick Actions Bar** | 1-tap shortcuts for primary morning actions (*Take Attendance*, *Assign Homework*, *Post Class Diary*, *Apply Leave*). | Pinned Action Bar | Dynamically enabled based on homeroom vs subject teacher permissions |
| `W-ATT-DUTY` | **Homeroom Attendance Duty Card** | Immediate status card for designated Class Teachers: indicates if morning attendance is *Pending*, *In Progress*, or *Submitted*. | Action Card with Dynamic Status Badge | `class_teacher_allocations`, `student_attendance_records` |
| `W-SCH-TODAY` | **Today's Active Schedule & Timeline** | Chronological timeline of periods for today, highlighting ongoing active slot, room number, subject, and countdown timer. | Interactive Timeline with Pulse Indicator | `timetable_slots`, `teacher_proxy_allocations`, `classes`, `sections`, `subjects` |
| `W-ROSTER-GRID` | **Assigned Classes Roster** | Grid cards of all classes/sections assigned to this educator for the current term with student headcount shortcuts. | 3-Column Responsive Grid Card | `subject_teacher_allocations`, `student_enrollments` |
| `W-PROXY-ALERT` | **Substitute & Proxy Cover Alerts** | Alerts teacher to proxy/cover periods assigned by the Principal due to absent colleagues. | High-Priority Amber Alert Card | `teacher_proxy_allocations` for `CURRENT_DATE` |
| `W-HW-TRACK` | **Homework Tracker** | Active homework tasks created by the teacher: total submissions received, pending evaluation count. | Task List with Progress Bars | `assignments`, `assignment_submissions` |
| `W-EXAM-ENTRY` | **Exam Marks Entry Status** | During examination windows: alerts the teacher to grade submission deadlines for their assigned subjects. | Progress Meter Card | `exam_schedules`, `exam_marks`, `subject_teacher_allocations` |
| `W-MED-WATCH` | **Student Medical Watchlist** | Critical safety list of students in the teacher's classes with severe allergies or emergency medical conditions. | Compact Card with Alert Badges | `student_medical_records`, `student_profiles` scoped to allocated classes |
| `W-COMM-PARENT` | **Parent Direct Messages** | Unread message count and latest inquiries from parents of students in allocated classes. | Message Thread Snippets | `communication_threads`, `messages` where recipient = teacher |
| `W-CIRCULAR-FEED` | **Staff Circulars & Notices** | Official announcements published by Principal/Admin targeted to faculty. | Expandable Bulletin List | `notices` where `target_audience IN ('TEACHERS', 'ALL')` |
| `W-BDAY-PULSE` | **Classroom Birthdays Today** | Birthdays of students belonging strictly to the teacher's assigned classes for today. | Avatar Carousel | `student_profiles.date_of_birth` matched to `CURRENT_DATE` |
| `W-LEAVE-BAL` | **My Leave Balance & Status** | Personal casual, sick, and earned leave balances with one-click requisition launcher. | Metric Stat Pill | `staff_leave_balances`, `staff_leave_requests` |

---

## 3. Daily Workflow UX: Fast Attendance Execution

Morning attendance marking is the single most time-sensitive action performed by teachers. The UX is optimized for completion in **under 15 seconds** with minimal cognitive overhead:

```mermaid
sequenceDiagram
    autonumber
    actor Teacher as Authenticated Teacher
    participant UI as Teacher Dashboard (Next.js)
    participant API as FastAPI Backend
    participant Cache as Redis 7 Cache
    participant DB as PostgreSQL 16 DB
    participant Msg as Notification Queue (WhatsApp/SMS)

    Teacher->>UI: Logs in at 08:20 AM
    UI->>API: GET /api/v1/teacher/dashboard/attendance-duty
    API->>Cache: Check duty cache for teacher_id
    Cache-->>API: Cache hit: Homeroom = "Class 9-A", Status = "PENDING"
    API-->>UI: Return duty payload
    Note over UI: Widget flashes Amber/Red: "Morning Attendance Pending for Class 9-A"
    
    Teacher->>UI: Clicks "Take Attendance"
    UI->>API: GET /api/v1/teacher/classes/sec-9a/roster
    API->>DB: Query enrolled students in Section 9-A
    DB-->>API: 40 Students (Roll No, Name, Photo)
    API-->>UI: Pre-fills Roster (Default: ALL PRESENT)
    
    Note over UI: Teacher scans classroom: 2 students absent (Roll 04, Roll 18)
    Teacher->>UI: Unchecks Roll 04 & Roll 18 (flips to ABSENT)
    Teacher->>UI: Taps "Confirm & Submit Attendance"
    
    UI->>API: POST /api/v1/teacher/attendance/submit
    API->>DB: Atomic Batch Upsert (38 Present, 2 Absent)
    API->>Cache: Invalidate section attendance cache
    API->>Msg: Enqueue absentee alerts for parents of Roll 04 and 18
    API-->>UI: HTTP 201 Created (Attendance Locked)
    
    Note over UI: Attendance Card turns Vibrant Green: "Class 9-A: 38/40 Present (Recorded at 08:22 AM)"
```

### UI State Machine for Attendance Widget:
- **State 1: PENDING (08:00 AM – Cutoff Window)**: Glowing Amber border, prominent "Take Attendance" CTA button.
- **State 2: IN_PROGRESS**: Modal active with fast multi-select toggles (Present / Absent / Late / Excused).
- **State 3: COMPLETED**: Static Green confirmation with edit lock (modifications after cutoff require Admin override).
- **State 4: NOT_APPLICABLE**: For teachers without homeroom duties; widget gracefully swaps with *Today's Schedule*.

---

## 4. Data Aggregation & API Contracts

All endpoints enforce multi-tenant isolation via `school_id` derived from the verified JWT cookie/header and validate that the active user possesses the `TEACHER` role.

### 4.1 Today's Schedule & Timeline
- **Route:** `GET /api/v1/teacher/dashboard/schedule-today`
- **Method:** `GET`
- **Request Parameters:**
  - `date` (ISO Date, Query, optional, defaults to server `CURRENT_DATE`)
- **Cache Strategy:** Redis TTL `300s` (`cache:teacher:sched:{school_id}:{teacher_id}:{date}`). Invalidated on timetable or proxy modifications.
- **Response Schema:**
```json
{
  "status": "success",
  "data": {
    "date": "2026-11-06",
    "day_of_week": "FRIDAY",
    "total_periods_today": 4,
    "active_period_number": 2,
    "periods": [
      {
        "slot_id": "slot-101",
        "period_number": 1,
        "time_slot": "08:30 - 09:15",
        "start_time": "08:30:00",
        "end_time": "09:15:00",
        "class_id": "cls-9",
        "class_name": "Class 9",
        "section_id": "sec-9a",
        "section_name": "Section A",
        "subject_name": "Physics",
        "room_number": "Lab 2",
        "is_active_now": false,
        "is_proxy": false,
        "attendance_status": "SUBMITTED"
      },
      {
        "slot_id": "slot-102",
        "period_number": 2,
        "time_slot": "09:20 - 10:05",
        "start_time": "09:20:00",
        "end_time": "10:05:00",
        "class_id": "cls-10",
        "class_name": "Class 10",
        "section_id": "sec-10b",
        "section_name": "Section B",
        "subject_name": "General Science",
        "room_number": "Room 304",
        "is_active_now": true,
        "is_proxy": true,
        "proxy_note": "Covering for Mr. Sharma (On Leave)",
        "attendance_status": "PENDING"
      }
    ]
  }
}
```

---

### 4.2 Morning Homeroom Duty Card
- **Route:** `GET /api/v1/teacher/dashboard/attendance-duty`
- **Method:** `GET`
- **Request Parameters:** None
- **Cache Strategy:** Redis TTL `30s`.
- **Response Schema:**
```json
{
  "status": "success",
  "data": {
    "is_homeroom_teacher": true,
    "homeroom_section": {
      "class_id": "cls-9",
      "class_name": "Class 9",
      "section_id": "sec-9a",
      "section_name": "Section A",
      "total_students": 40
    },
    "attendance_status": "PENDING",
    "submission_details": null
  }
}
```

---

### 4.3 Assigned Classes Master Roster
- **Route:** `GET /api/v1/teacher/dashboard/assigned-classes`
- **Method:** `GET`
- **Request Parameters:** None (resolves to active academic session)
- **Cache Strategy:** Redis TTL `1h`. Invalidated upon academic rollover or reallocation.
- **Response Schema:**
```json
{
  "status": "success",
  "data": {
    "total_assigned_classes": 2,
    "classes": [
      {
        "class_id": "cls-9",
        "class_name": "Class 9",
        "section_id": "sec-9a",
        "section_name": "Section A",
        "subject_id": "sub-phy",
        "subject_name": "Physics",
        "is_homeroom": true,
        "student_count": 40,
        "periods_per_week": 5
      },
      {
        "class_id": "cls-10",
        "class_name": "Class 10",
        "section_id": "sec-10b",
        "section_name": "Section B",
        "subject_id": "sub-phy",
        "subject_name": "Physics",
        "is_homeroom": false,
        "student_count": 38,
        "periods_per_week": 4
      }
    ]
  }
}
```

---

### 4.4 Homeroom Attendance Batch Submission
- **Route:** `POST /api/v1/teacher/attendance/submit`
- **Method:** `POST`
- **Request Payload:**
```json
{
  "class_id": "cls-9",
  "section_id": "sec-9a",
  "date": "2026-11-06",
  "attendance_mode": "DAILY_HOMEROOM",
  "absent_student_ids": [
    "sp-9a8b7c6d5e04",
    "sp-9a8b7c6d5e18"
  ],
  "late_student_ids": [
    "sp-9a8b7c6d5e22"
  ],
  "remarks": {
    "sp-9a8b7c6d5e04": "Parent reported flu symptoms"
  }
}
```
- **Response Schema (HTTP 201 Created):**
```json
{
  "status": "success",
  "message": "Attendance successfully recorded for Class 9-A.",
  "data": {
    "total_students": 40,
    "present_count": 37,
    "absent_count": 2,
    "late_count": 1,
    "recorded_at": "2026-11-06T08:35:12Z"
  }
}
```

---

### 4.5 Student Medical Alerts Watchlist
- **Route:** `GET /api/v1/teacher/dashboard/medical-alerts`
- **Method:** `GET`
- **Security Scope:** Bounded strictly to students enrolled in teacher's assigned classes.
- **Cache Strategy:** Redis TTL `1h`.
- **Response Schema:**
```json
{
  "status": "success",
  "data": {
    "total_alerts": 1,
    "students": [
      {
        "student_id": "sp-9a8b7c6d5e04",
        "student_name": "Rohan Gupta",
        "class_name": "Class 9-A",
        "blood_group": "B+",
        "allergies": ["Peanuts", "Dust"],
        "critical_notes": "Carries emergency EpiPen in backpack",
        "emergency_contact": "+919876543210"
      }
    ]
  }
}
```

---

## 5. Security & Data Isolation Enforcement

Multi-tenant security and zero-leakage RBAC are enforced through server-side authorization guards rather than client-side filters.

### 5.1 Verification Pipeline (`verify_teacher_class_access`)
Every controller processing student or class data executes a validation pipeline:

```python
from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

async def verify_teacher_class_access(
    teacher_id: str,
    school_id: str,
    section_id: str,
    session: AsyncSession
) -> bool:
    """
    Enforces that teacher is EITHER:
    1. The designated Homeroom Teacher for section_id, OR
    2. An allocated Subject Teacher for section_id, OR
    3. An approved Proxy Teacher for section_id on CURRENT_DATE.
    """
    stmt = text("""
        SELECT 1 FROM (
            SELECT section_id FROM class_teacher_allocations 
            WHERE school_id = :school_id 
              AND teacher_id = :tid 
              AND section_id = :sec_id 
              AND is_active = TRUE
            UNION
            SELECT section_id FROM subject_teacher_allocations 
            WHERE school_id = :school_id 
              AND teacher_id = :tid 
              AND section_id = :sec_id 
              AND is_active = TRUE
            UNION
            SELECT section_id FROM teacher_proxy_allocations 
            WHERE school_id = :school_id 
              AND substitute_teacher_id = :tid 
              AND section_id = :sec_id 
              AND proxy_date = CURRENT_DATE
        ) AS valid_allocations LIMIT 1;
    """)
    res = await session.scalar(stmt, {
        "school_id": school_id,
        "tid": teacher_id,
        "sec_id": section_id
    })
    
    if not res:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Teacher is not allocated to this class/section."
        )
    return True
```

If a teacher attempts to inspect or mutate records for a non-allocated class, the system raises an immediate `HTTP 403 Forbidden` and records a security audit log.

---

## 6. Database Query Optimization & Indexing Blueprint

To guarantee sub-300ms dashboard load times across 200+ simultaneous teachers during peak morning registration, database queries avoid table scans and N+1 joins:

```sql
-- 1. Composite Index for Instant Daily Schedule Resolution
CREATE INDEX idx_timetable_teacher_lookup ON timetable_slots (
    school_id,
    academic_year_id,
    teacher_id,
    day_of_week
);

-- 2. Index for Rapid Homeroom Verification
CREATE INDEX idx_class_teacher_alloc ON class_teacher_allocations (
    school_id,
    teacher_id,
    academic_year_id,
    is_active
);

-- 3. Index for Today's Substitute Periods
CREATE INDEX idx_teacher_proxy_lookup ON teacher_proxy_allocations (
    school_id,
    substitute_teacher_id,
    proxy_date
);

-- 4. Composite Index for Morning Attendance Check
CREATE INDEX idx_attendance_daily_check ON student_attendance_records (
    school_id,
    section_id,
    date
);

-- 5. Covering Index for Assigned Subject Roster
CREATE INDEX idx_subject_teacher_covering ON subject_teacher_allocations (
    school_id,
    teacher_id,
    academic_year_id
) INCLUDE (class_id, section_id, subject_id);
```

### Morning Peak Aggregation Query:
Loads the entire timetable schedule, section metadata, and attendance status in **a single indexed roundtrip**:

```sql
SELECT 
    ts.id AS slot_id,
    ts.period_number,
    ts.start_time,
    ts.end_time,
    c.name AS class_name,
    s.id AS section_id,
    s.name AS section_name,
    sub.name AS subject_name,
    ts.room_number,
    CASE 
        WHEN ar.id IS NOT NULL THEN 'SUBMITTED'
        ELSE 'PENDING'
    END AS attendance_status
FROM timetable_slots ts
JOIN classes c ON ts.class_id = c.id
JOIN sections s ON ts.section_id = s.id
JOIN subjects sub ON ts.subject_id = sub.id
LEFT JOIN student_attendance_records ar 
    ON ar.section_id = s.id 
   AND ar.date = CURRENT_DATE
WHERE ts.school_id = :school_id
  AND ts.academic_year_id = :active_year_id
  AND ts.teacher_id = :teacher_id
  AND ts.day_of_week = TRIM(TO_CHAR(CURRENT_DATE, 'DAY'))
GROUP BY ts.id, ts.period_number, ts.start_time, ts.end_time, c.name, s.id, s.name, sub.name, ts.room_number, ar.id
ORDER BY ts.period_number ASC;
```

---
*End of Technical Specification: `teacher-panel-spec.md`.*
