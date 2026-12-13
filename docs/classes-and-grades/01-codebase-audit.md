# Codebase Audit: Classes & Grades Module

**Date:** 2026-11-03  
**Status:** Complete  
**Scope:** Architecture, Database, Security, API, and UI Inspection for Multi-Tenant School ERP  

---

## 1. Executive Summary

A comprehensive architectural reconnaissance of the existing repository was conducted to assess readiness for implementing the **Classes & Grades** production module in accordance with `classes-and-grades-spec.md`.

### Key Findings
1. **Existing Relational Legacy:**
   - Active production/seed database: PostgreSQL 16 (`sms_db`) running on localhost:5432.
   - 13 Classes (`classes`), 26 Sections (`sections`), 5 Class Types (`class_types`), 0 Streams (`streams`), and 0 Grade Scales (`grade_scales`).
   - Deep operational dependencies already rely on `classes.id` and `sections.id`: **1,591 attendance records**, **105 student enrollments**, **86 subjects**, **57 student profiles**, **24 teacher profiles**, **6 teacher assignments**, **19 assignments**, and **4 fee structures**.
2. **Critical Architectural Mismatches:**
   - **No School Isolation on Classes & Sections:** Currently, `classes` and `sections` do NOT have a `school_id` foreign key. They only reference `academic_year_id`. This is a severe tenant-isolation vulnerability.
   - **Coupling of Class to Academic Year:** `classes` has an `academic_year_id` column. Under the target specification, a Class must be a permanent grade definition (e.g., "Class 10") independent of time, while delivery during a specific academic year is modeled through `academic_class_offerings`.
   - **Missing Core Entities:** `academic_class_offerings`, `grade_scale_versions`, and `grade_scale_rules` do not exist in the database or ORM models.
   - **Unversioned Float Grade Scales:** Legacy `grade_scales` table uses unversioned floating-point numbers (`double precision` for `mark_from`, `mark_to`, `grade_point`), violating specification requirements for immutable versions and `NUMERIC(6,2)` precision.
   - **Missing APIs and UI:** No routes or UI exist for Class Types, Permanent Classes, Offerings, Streams, Sections, or Grade Scale version management.

---

## 2. Technology Stack & Runtime Environment

| Layer | Technology | Details |
|---|---|---|
| **Backend Framework** | FastAPI 0.115+ | Python 3.13, ASGI (Uvicorn), Starlette |
| **Database & ORM** | PostgreSQL 16 + SQLAlchemy 2.0 | Async engine (`asyncpg`), connection pooling, RLS context variable (`app.current_school_id`) |
| **Authentication & Tenancy** | JWT (Cookie / Bearer) | `TenantContextMiddleware`, ContextVars for `current_school_id`, `current_user_id`, `current_user_role` |
| **Primary Key Convention** | `VARCHAR(50)` Prefixed Strings | e.g., `cls-class1`, `sec-lkga`, `ct-primary`, `ay-2026-2027`, `sch-main` |
| **Frontend Framework** | Next.js 16.4.4 (App Router) | React 19, Tailwind CSS v4, Lucide React icons, Turbopack |
| **Testing Harness** | Pytest 9.1.1 + `pytest-asyncio` | Async HTTP client (`httpx.AsyncClient` with `ASGITransport`) |

---

## 3. Database Schema & Dependency Analysis

### 3.1 Existing Tables vs. Target Specification

#### `class_types`
- **Current Columns:** `id` (VARCHAR), `name` (VARCHAR), `code` (VARCHAR), `category` (VARCHAR), `created_at`, `updated_at`.
- **Existing Records (5 rows):**
  - `ct-nursery`: Nursery Wing (`NUR`)
  - `ct-primary`: Primary Wing (`PRI`)
  - `ct-middle`: Middle Wing (`MID`)
  - `ct-secondary`: Secondary Wing (`SEC`)
  - `ct-higher_secondary`: Higher_Secondary Wing (`HIG`)
- **Gap:** Currently shared reference data without `school_id`. Specification OI-01 requires explicit ownership. Can remain shared baseline or add optional `school_id` with NULL for platform defaults.

#### `classes`
- **Current Columns:** `id`, `name`, `class_type_id`, `order_index`, `is_active`, `academic_year_id`, `has_streams`, `created_at`, `updated_at`.
- **Existing Records (13 rows):** `cls-nursery`, `cls-lkg`, `cls-ukg`, `cls-class1` through `cls-class10`.
- **Gap:** Missing `school_id`. Directly bound to `academic_year_id`. Missing normalized name uniqueness per school. Needs separation into permanent class definitions.

#### `sections`
- **Current Columns:** `id`, `class_id`, `name`, `code`, `is_active`, `capacity`, `room_number`, `academic_year_id`, `stream_id`, `created_at`, `updated_at`.
- **Existing Records (26 rows):** 2 sections (A and B) per class.
- **Gap:** Missing `school_id`. Directly references `class_id` and `academic_year_id` instead of `class_offering_id`.

#### `streams`
- **Current Columns:** `id`, `name`, `code`, `description`, `is_active`, `created_at`, `updated_at`.
- **Existing Records:** 0 rows.
- **Gap:** Missing `school_id`. No tenant-scoped uniqueness.

#### `grade_scales`
- **Current Columns:** `id`, `class_type_id`, `name`, `mark_from` (`double precision`), `mark_to` (`double precision`), `grade_point` (`double precision`), `remark`, `created_at`, `updated_at`.
- **Existing Records:** 0 rows.
- **Gap:** Lacks `school_id`, versioning (`grade_scale_versions`), rule sub-entity (`grade_scale_rules`), immutable publication lifecycle, and numeric precision.

### 3.2 Dependent Tables Requiring Preservation

The expand-and-contract migration must preserve all foreign key integrity across:
- `attendance_records` (1,591 rows) -> `class_id`, `section_id`, `academic_year_id`
- `student_enrollments` (105 rows) -> `class_id`, `section_id`, `academic_year_id`
- `student_profiles` (57 rows) -> `current_academic_year_id`
- `teacher_assignments` (6 rows) -> `class_id`, `section_id`, `academic_year_id`
- `assignments` (19 rows) & `assignment_targets` (19 rows) -> `section_id`
- `fee_structures` (4 rows) -> `class_id`, `academic_year_id`
- `subjects` (86 rows) -> `class_id`
- `exams` (3 rows) -> `academic_year_id`

**Zero data loss constraint:** Existing `class_id` and `section_id` values must be preserved.

---

## 4. Backend Architecture & API Audit

### 4.1 Current Endpoints
The existing API only covers:
- `/api/v1/admin/academic-years/*` (CRUD, activate, close, reopen, archive, restore, delete)
- `/api/v1/admin/academic-years/{year_id}/terms/*` (CRUD, activate, close, archive, restore)
- `/api/v1/academic-context/current` (Shared context)

### 4.2 Missing Endpoints (to be implemented under `/api/v1/academic-structure`):
1. **Class Types:** `GET`, `POST`, `GET /{id}`, `PATCH /{id}`, `DELETE /{id}`
2. **Permanent Classes:** `GET`, `POST`, `GET /{id}`, `PATCH /{id}`, `DELETE /{id}`
3. **Academic Class Offerings:** `GET`, `POST`, `GET /{id}`, `PATCH /{id}`, `POST /{id}/archive`
4. **Streams:** `GET`, `POST`, `GET /{id}`, `PATCH /{id}`, `DELETE /{id}`
5. **Sections:** `GET`, `POST`, `GET /{id}`, `PATCH /{id}`, `DELETE /{id}`
6. **Grade Scales & Versions:**
   - `GET /grade-scales`, `POST /grade-scales`, `GET /grade-scales/{id}`, `PATCH /grade-scales/{id}`
   - `POST /grade-scales/{id}/versions` (Draft version creation)
   - `GET /grade-scales/{id}/versions` (Version list)
   - `GET /grade-scale-versions/{version_id}` (Version rules detail)
   - `PATCH /grade-scale-versions/{version_id}` (Edit draft)
   - `POST /grade-scale-versions/{version_id}/publish` (Publish version)
   - `POST /grade-scale-versions/{version_id}/retire` (Retire version)
7. **Internal Service Contract:** `resolve_grade(school_id, grade_scale_version_id, mark)`

---

## 5. Security & Multi-Tenancy Audit

1. **Context Resolution:**
   - `TenantContextMiddleware` extracts tenant from JWT (`school_id`), fallback to `X-School-Id` header in development, defaulting to `sch-main`.
   - In production, request bodies must NEVER override the authenticated school.
2. **Current Tenant Isolation Gap:**
   - Because `classes` and `sections` currently lack `school_id`, querying by `classes.id` cannot filter by tenant without joining `academic_years`.
   - **Remediation:** Add `school_id` foreign key directly to `classes`, `sections`, `academic_class_offerings`, `streams`, and `grade_scales`.
3. **Role-Based Access Control:**
   - Current middleware sets `request.state.user_role`.
   - `ADMIN`: Full management of school academic structure.
   - `PRINCIPAL`: Read-only access to all academic structure endpoints (mutations return 403).
   - `TEACHER`, `STUDENT`, `PARENT`: Scoped read-only access to assigned/enrolled sections.
   - `SUPER_ADMIN`: Platform-level governance; denied direct school-level mutation without explicit school context.

---

## 6. Frontend Architecture & Design System Audit

1. **Location:** `frontend/src/app/(dashboard)/`
2. **Active Page:** `academics/page.tsx` currently manages Academic Years and Terms.
3. **Design System Elements:**
   - Clean, light enterprise styling with Tailwind CSS.
   - Consistent slate color palette (`bg-slate-50`, `border-slate-200/90`, `text-slate-900`).
   - Cards with KPI stat boxes (`bg-white p-5 rounded-2xl border shadow-2xs`).
   - Action buttons with rounded-xl styling and clear icon indicators (`lucide-react`).
   - Modal overlays with `backdrop-blur-xs` and animated spinners (`Loader2`).
4. **Required Frontend Structure:**
   - Add navigation tabs or dedicated routes:
     - `/academics/classes` (Classes, Offerings, Sections)
     - `/academics/streams` (Stream Specializations)
     - `/academics/grade-scales` (Grade Scales & Rule Versioning)
   - Connect Next.js rewrites in `next.config.mjs` for `/api/v1/academic-structure/*`.

---

## 7. Architectural Decisions & Remediation Strategy

1. **Expand-and-Contract Migration:**
   - Step 1: Add `school_id` to `classes`, `sections`, `streams`. Backfill `school_id = 'sch-main'`.
   - Step 2: Create `academic_class_offerings` table.
   - Step 3: Backfill an offering record for each existing `(class_id, academic_year_id)` pair.
   - Step 4: Add `class_offering_id` to `sections` and backfill from existing relationships.
   - Step 5: Create `grade_scale_versions` and `grade_scale_rules` tables with `NUMERIC(6,2)` precision.
2. **Grade Resolution Intervals:**
   - Adopt deterministic interval rules: `[mark_from, mark_to)` for non-final rules, and `[mark_from, mark_to]` for the top rule.
3. **Concurrency & Safe Capacity:**
   - Implement `SELECT ... FOR UPDATE` locking during student enrollment checks to prevent race condition overbooking.
