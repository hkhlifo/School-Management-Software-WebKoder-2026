# Integration Bridge Audit: Super-Admin Panel ↔ 5-Panel EduCore School ERP

**Status:** Read-Only Audit (No application code modified)  
**Scope:** `super_admin/backend/` vs. `backend/app/models/`, `backend/app/core/`, `backend/app/db/`, and `backend/app/api/v1/auth.py`  
**Note:** `backend/tests/conftest.py` does not exist in the current workspace (`backend/tests/` directory is absent).

---

## 1. Database Connection Comparison

| Aspect | Super-Admin Backend | Main 5-Panel School ERP |
| :--- | :--- | :--- |
| **Config Source** | [super_admin/backend/.env](file:///d:/school_managemtn_antigravity/super_admin/backend/.env#L2), [super_admin/backend/app/core/config.py](file:///d:/school_managemtn_antigravity/super_admin/backend/app/core/config.py#L24-L26) | [backend/.env](file:///d:/school_managemtn_antigravity/backend/.env#L2), [backend/app/db/session.py](file:///d:/school_managemtn_antigravity/backend/app/db/session.py#L21-L26) |
| **`DATABASE_URL`** | `postgresql+asyncpg://postgres@localhost:5432/super_admin_db` | `postgresql+asyncpg://postgres@localhost:5432/sms_db` |
| **Target Database** | `super_admin_db` (standalone) | `sms_db` (main ERP) |
| **Driver / Engine** | SQLAlchemy Async (`asyncpg`), `NullPool` when `is_testing` | SQLAlchemy Async (`asyncpg`), `NullPool` when `IS_TESTING` |
| **Session Lifecycle** | Plain `AsyncSession` ([super_admin/backend/app/db/session.py](file:///d:/school_managemtn_antigravity/super_admin/backend/app/db/session.py#L25-L28)) | `AsyncSession` + `session.begin()` + PostgreSQL RLS GUCs (`app.current_school_id`, `app.current_tenant_id`, `app.bypass_rls`) ([backend/app/db/session.py](file:///d:/school_managemtn_antigravity/backend/app/db/session.py#L43-L85)) |
| **JWT Secret** | `JWT_SECRET_KEY` in `super_admin/backend/.env` | `JWT_SECRET_KEY` in `backend/.env` (different secret) |

### Key Integration Finding
1. **Separate Databases:** `super_admin_db` and `sms_db` are currently two isolated PostgreSQL databases on `localhost:5432`.
2. **Table Name Collision (`schools`):** Both databases define a table named `schools` with incompatible schemas:
   - `super_admin_db.schools` ([super_admin/backend/app/models.py](file:///d:/school_managemtn_antigravity/super_admin/backend/app/models.py#L35-L82)): `id` is `UUID`, holds onboarding metadata (`school_code`, `board`, `city`, `contact_*`, `status`, `suspension_reason`) and billing balance sheet (`total_agreed_fee`, `amount_paid`, `remaining_balance`, `payment_status`, `due_date`).
   - `sms_db.schools` ([backend/app/models/school.py](file:///d:/school_managemtn_antigravity/backend/app/models/school.py#L11-L24)): `id` is `String(50)` (e.g. `"sch-main"`), holds `name`, `code`, `state`, `district`, `is_active`.
   - `sms_db.tenants` ([backend/app/models/tenant.py](file:///d:/school_managemtn_antigravity/backend/app/models/tenant.py#L108-L180)): `id` is `UUID`, holds `school_code`, `slug`, `name`, `school_id` (`String(50)` FK → `schools.id`), `affiliation_board`, `city`, `state`, `contact_email`, `contact_phone`, `status`, `suspension_reason`, etc.
3. **Bridge Options:** Either (a) point `super_admin` to `sms_db` with renamed/prefixed control-plane tables or direct provisioning into `sms_db` (`schools` + `tenants` + `users`), or (b) keep `super_admin_db` as the billing/control-plane DB and execute an async provisioning/sync bridge (or dual-engine writer) into `sms_db` on onboard, status change, credential rescue, and delete.

---

## 2. Tenant Column Name Mapping in Main ERP (`sms_db`)

The main ERP uses **two physical tenant column names** (`school_id` and `tenant_id`), unified at the ORM layer by two SQLAlchemy `synonym` mixins in [backend/app/models/tenant.py](file:///d:/school_managemtn_antigravity/backend/app/models/tenant.py#L24-L38) and enforced at query/flush time by [backend/app/core/tenant_context.py](file:///d:/school_managemtn_antigravity/backend/app/core/tenant_context.py#L285-L428) and PostgreSQL RLS policies in [backend/app/db/migrations/011_composite_indexes_and_rls.py](file:///d:/school_managemtn_antigravity/backend/app/db/migrations/011_composite_indexes_and_rls.py#L42-L147).

| Table(s) | Physical Column | Column Type | FK Target | Nullable | Mixin / RLS Group |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `users` | `school_id` | `VARCHAR(50)` | `schools.id` (`CASCADE`) | `True` (`NULL` for `super_admin`) | `SchoolTenantAliasMixin` / `NULLABLE_SCHOOL_ID_RLS_TABLES` |
| `audit_logs` | `school_id` | `VARCHAR(50)` | `schools.id` (`SET NULL`) | `True` (platform events) | `SchoolTenantAliasMixin` / `NULLABLE_SCHOOL_ID_RLS_TABLES` |
| `subjects` | `school_id` | `VARCHAR(50)` | `schools.id` (`CASCADE`) | `True` (global or school) | `SchoolTenantAliasMixin` / `NULLABLE_SCHOOL_ID_RLS_TABLES` |
| `academic_years`, `academic_terms`, `classes`, `academic_class_offerings`, `streams`, `sections`, `grade_scales`, `grade_scale_versions`, `grade_scale_rules`, `class_subjects` | `school_id` | `VARCHAR(50)` | `schools.id` (`CASCADE`) *(except `class_subjects` has no FK)* | `False` | `SchoolTenantAliasMixin` / `SCHOOL_ID_RLS_TABLES` |
| `student_profiles`, `student_enrollments`, `student_placement_history`, `guardian_profiles`, `guardian_relationships`, `guardian_permissions`, `student_guardians`, `admission_number_formats`, `admission_number_counters`, `age_eligibility_rules`, `age_override_requests`, `stream_progression_rules`, `promotion_runs`, `promotion_run_items` | `school_id` | `VARCHAR(50)` | `schools.id` (`CASCADE`) | `False` | `SchoolTenantAliasMixin` / `SCHOOL_ID_RLS_TABLES` |
| `school_memberships`, `teacher_employments`, `teacher_qualifications`, `teacher_experiences`, `teacher_documents`, `teacher_onboarding_tasks`, `teacher_handover_cases`, `teacher_handover_items`, `teacher_import_jobs`, `teacher_import_rows` | `school_id` | `VARCHAR(50)` | `schools.id` (`CASCADE`) | `False` | `SchoolTenantAliasMixin` / `SCHOOL_ID_RLS_TABLES` |
| `class_teacher_assignments`, `subject_teacher_assignments`, `timetable_slots`, `bell_schedule_templates`, `bell_schedule_slots`, `class_bell_schedules`, `attendance_sessions`, `student_attendance_records`, `student_assessment_marks`, `student_term_remarks` | `school_id` | `VARCHAR(50)` | `schools.id` (`CASCADE`) | `False` | `SchoolTenantAliasMixin` / `SCHOOL_ID_RLS_TABLES` |
| `homework_assignments`, `homework_submissions`, `syllabus_lesson_logs`, `parent_leave_notes`, `user_dashboard_preferences`, `teacher_proxy_allocations`, `student_medical_records`, `school_notices`, `staff_leave_requests`, `staff_leave_balances`, `student_leave_applications`, `student_assignment_submissions`, `student_syllabus_revision_states`, `student_academic_queries`, `parent_teacher_inquiries` | `school_id` | `VARCHAR(50)` | `schools.id` (`CASCADE`) | `False` | `SchoolTenantAliasMixin` / `SCHOOL_ID_RLS_TABLES` |
| `fee_categories`, `fee_heads`, `fee_structures`, `fee_structure_items`, `student_fee_assignments`, `student_fee_ledgers`, `fee_payments`, `fee_reminder_logs`, `cashier_sessions`, `pos_cash_transactions` | `tenant_id` | `VARCHAR(50)` | `schools.id` (`CASCADE`) | `False` | `TenantSchoolAliasMixin` / `STRING_TENANT_ID_RLS_TABLES` *(stores `schools.id` string, matched against `app.current_school_id`)* |
| `tenant_billing_invoices`, `tenant_sequences` | `tenant_id` | `UUID` | `tenants.id` (`CASCADE`) | `False` | `UUID_TENANT_ID_RLS_TABLES` *(matched against `app.current_tenant_id`)* |

**Critical Takeaway:** In `sms_db`, **all operational tables** (including `student_fee_ledgers` whose physical column is `tenant_id`) store the **`VARCHAR(50)` `schools.id`** string (e.g., `"sch-main"` or `"sch-<uuid_hex>"`), NOT the `tenants.id` UUID. Only `tenant_billing_invoices` and `tenant_sequences` store `tenants.id` (`UUID`).

---

## 3. User & School Table Sync Mapping

When a school is onboarded, status-updated, credential-rescued, or deleted in the Super-Admin backend ([super_admin/backend/app/api/schools.py](file:///d:/school_managemtn_antigravity/super_admin/backend/app/api/schools.py#L177-L385)), the following records must be synchronized into `sms_db`:

### 3.1 `super_admin_db.schools` → `sms_db.schools` + `sms_db.tenants`

| Super-Admin (`schools`) | Main ERP `schools` | Main ERP `tenants` | Notes / Transformation |
| :--- | :--- | :--- | :--- |
| `id` (`UUID`) | `id` (`String(50)`) *(derived)* | `id` (`UUID`) | Use `tenants.id = super_admin.schools.id`; generate `schools.id` as `f"sch-{school.id.hex[:12]}"` (or `school_code.lower()`) |
| `school_code` (`String(50)`) | `code` (`String(50)`) | `school_code` (`String(50)`), `slug` (`String(100)`) | `slug = school_code.lower()` (unique) |
| `name` (`String(255)`) | `name` (`String(255)`) | `name` (`String(255)`) | Direct copy |
| `board` (`CBSE`/`ICSE`/`STATE`) | — | `affiliation_board` (`String(100)`) | Direct copy |
| `city` (`String(100)`) | `district` (`String(100)`), `state` (`String(100)`) | `city` (`String(100)`), `state` (`String(100)`) | `sms_db.schools` requires `NOT NULL` `state` & `district`; default `state` if not collected or add `state` to onboard payload |
| `contact_phone` / `contact_email` | — | `contact_phone` / `contact_email` | Direct copy |
| `status` (`ACTIVE`/`SUSPENDED`/`DEBOARDED`) | `is_active` (`bool`) | `status` (`String(24)`) | `ACTIVE` → `is_active=True, status="ACTIVE"`; `SUSPENDED` → `is_active=False, status="SUSPENDED"` (ERP returns HTTP `402`); `DEBOARDED` → `is_active=False, status="ARCHIVED"` (ERP returns HTTP `403`) |
| `suspension_reason` (`Text`) | — | `suspension_reason` (`Text`) | Direct copy |

### 3.2 `super_admin_db.school_admins` → `sms_db.users`

| Super-Admin (`school_admins`) | Main ERP (`users`) | Notes / Compatibility |
| :--- | :--- | :--- |
| `id` (`UUID`) | `id` (`String(50)`) | Format: `f"usr-{admin_cred.id.hex[:16]}"` (or `generate_id("usr")`) |
| `school_id` (`UUID` → `schools.id`) | `school_id` (`String(50)` → `sms_db.schools.id`) | Must reference the synced `sms_db.schools.id`, NOT `super_admin_db.schools.id` |
| `role` (`"admin"`) | `user_type` (`"admin"`) | Exact match (`UserType.ADMIN.value == "admin"`) |
| `admin_name` (`String(150)`) | `name` (`String(255)`) | Direct copy |
| `admin_email` (`String(255)`) | `email`, `normalized_email`, `username` | `email = normalized_email = username = admin_email.strip().lower()` |
| `password_hash` (`String(255)`) | `password_hash` (`String(255)`) | **100% compatible:** both backends use `argon2.PasswordHasher()` (Argon2id) ([super_admin security](file:///d:/school_managemtn_antigravity/super_admin/backend/app/core/security.py#L12-L25) vs. [ERP CredentialService](file:///d:/school_managemtn_antigravity/backend/app/services/credential.py#L4-L50)) |
| `must_change_password` (`bool`) | `must_change_password` (`bool`) | Default `True` on onboard & rescue-credentials; returned by `POST /api/v1/auth/login` ([auth.py](file:///d:/school_managemtn_antigravity/backend/app/api/v1/auth.py#L145)) |
| `is_active` (`bool`) | `is_active` (`bool`), `account_status` (`"ACTIVE"` / `"SUSPENDED"`) | Synced on `PATCH /{school_id}/status` |

### 3.3 Authentication Flow Verification
In [backend/app/api/v1/auth.py](file:///d:/school_managemtn_antigravity/backend/app/api/v1/auth.py#L57-L148), `POST /api/v1/auth/login` resolves `Tenant` via `school_code`, checks `Tenant.status in {"ACTIVE", "GRACE_PERIOD"}`, looks up `User` scoped by `User.school_id == tenant.school_id`, verifies `user.password_hash` with `CredentialService.verify_password`, and returns `must_change_password` in the response.

---

## 4. Global Unique Constraints Audit

Migration 010 ([010_multi_tenancy_schema.py](file:///d:/school_managemtn_antigravity/backend/app/db/migrations/010_multi_tenancy_schema.py#L224-L333)) already converted the operational single-column `UNIQUE` constraints (`users`, `fee_payments.receipt_number`, `fee_categories`, `fee_heads.code`, `student_profiles.admission_number`, `student_profiles.sats_id_hash`, `streams.code`, `streams.name`) to composite tenant-scoped constraints.

### Remaining Single-Column `UNIQUE` Constraints in `backend/app/models/`

| Table | Column | Definition | Multi-Tenant Impact | Action Needed |
| :--- | :--- | :--- | :--- | :--- |
| `schools` | `code` | `unique=True` ([school.py](file:///d:/school_managemtn_antigravity/backend/app/models/school.py#L15)) | Intentional global school code | **None** |
| `tenants` | `school_code`, `slug`, `school_id` | `unique=True` ([tenant.py](file:///d:/school_managemtn_antigravity/backend/app/models/tenant.py#L119-L128)) | Intentional control-plane uniques | **None** |
| `subscription_plans` | `code` | `unique=True` ([tenant.py](file:///d:/school_managemtn_antigravity/backend/app/models/tenant.py#L93)) | Global SaaS plan catalog | **None** |
| `tenant_billing_invoices` | `invoice_number` | `unique=True` ([tenant.py](file:///d:/school_managemtn_antigravity/backend/app/models/tenant.py#L199)) | Platform-wide invoice numbering | **None** (or scope by `tenant_id` if per-school invoice prefixes are used) |
| `class_types` | `code` | `unique=True` ([academic.py](file:///d:/school_managemtn_antigravity/backend/app/models/academic.py#L246)) | Global reference lookup table (no `school_id`) | **None** |
| `student_profiles` | `user_id` | `unique=True` ([student_lifecycle.py](file:///d:/school_managemtn_antigravity/backend/app/models/student_lifecycle.py#L155)) | 1-to-1 with `users.id` PK | **None** |
| `pos_cash_transactions` | `payment_id` | `unique=True` ([cashier_pos.py](file:///d:/school_managemtn_antigravity/backend/app/models/cashier_pos.py#L119)) | 1-to-1 with `fee_payments.id` PK | **None** |
| `user_dashboard_preferences` | `user_id` | `UniqueConstraint("user_id")` ([portal_extensions.py](file:///d:/school_managemtn_antigravity/backend/app/models/portal_extensions.py#L311)) | 1-to-1 with `users.id` PK | **None** |
| `student_medical_records` | `student_id` | `UniqueConstraint("student_id")` ([portal_extensions.py](file:///d:/school_managemtn_antigravity/backend/app/models/portal_extensions.py#L388)) | 1-to-1 with `student_profiles.id` PK | **None** |
| `users` | `email`, `normalized_email`, `username` | Partial unique indexes `WHERE school_id IS NULL` ([user.py](file:///d:/school_managemtn_antigravity/backend/app/models/user.py#L34-L58)) | Applies only to platform `super_admin` rows; school users use `(school_id, ...)` | **None** |

**Result:** No colliding single-column `UNIQUE` constraints remain on operational multi-tenant columns in `backend/app/models/`. Multiple onboarded schools can run concurrently in `sms_db` without unique-key collisions.

