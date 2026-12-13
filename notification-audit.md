# Notification Module Architecture & Security Audit

**Audit Target:** `d:\school_managemtn_antigravity` (WebKoder School ERP Software)  
**Audit Date:** 2026-12-08  
**Audit Mode:** Read-only static source-code analysis (per `reverse-engineer-anything` and `skills/rea-business-analysis` read-only guidelines). No application code was modified, and no live requests, emails, SMS messages, payments, or background jobs were executed.

## Classification Legend

- **VERIFIED**: Directly observed in repository source files, schemas, models, migrations, or scripts.
- **INFERRED**: Plausible architectural implication or runtime behavior derived from observed code and configuration; explicitly marked with reasoning.
- **UNKNOWN**: Not determinable from static repository files alone (e.g., live production database contents, external host cron configuration, or omitted dependency manifests).

---

## 1. Existing Architecture & Technology Stack

- **[VERIFIED] Backend ERP API**: Python FastAPI application (`backend/app/main.py`, `title="WebKoder School ERP Software Admin API"`, `version="2.0.0"`), served in production via Uvicorn with 4 worker processes (`exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --workers 4` in `backend/scripts/start_prod.sh:22`).
- **[VERIFIED] Database & ORM**: PostgreSQL accessed via async SQLAlchemy (`sqlalchemy.ext.asyncio`) and `asyncpg` (`backend/app/db/session.py:5-43`). Schema migrations are executed via a custom Python runner (`python -m app.db.run_migrations` in `backend/scripts/start_prod.sh:15`, with migration scripts `001` through `012` under `backend/app/db/migrations/`); no `alembic.ini` was found in the repository.
- **[VERIFIED] Cache, Rate Limiting & Ephemeral State**: Redis via `redis.asyncio` (`REDIS_URL` in `backend/app/core/cache.py:19-44`, `backend/.env.example:12`) with an automatic in-memory LRU fallback and a 60-second circuit breaker (`backend/app/core/cache.py:24-30`). Redis is also used for login throttling and OTP challenge storage/verification (`backend/app/services/guardian_service.py:13-26,89-225`).
- **[VERIFIED] Object Storage**: Cloudflare R2 (`R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET_NAME`) with local filesystem fallback (`STORAGE_ROOT`) and HMAC-signed download URLs (`STORAGE_PRESIGN_SECRET`) (`backend/app/core/config.py:165-177`, `backend/.env.example:18,37-41`).
- **[VERIFIED] Bot Protection**: Optional Cloudflare Turnstile integration (`TURNSTILE_SECRET_KEY`, `TURNSTILE_SITE_KEY`, `TURNSTILE_HOSTNAMES` in `backend/app/core/config.py:298-304`).
- **[VERIFIED] Frontend ERP**: Next.js `^16.4.4`, React `^19.3.1`, TypeScript `7.0.2`, Tailwind CSS `^3.4.19`, `lucide-react` `^1.66.0` (`frontend/package.json`). App Router groups include `(auth)`, `(dashboard)`, `(parent)`, `(principal)`, `(student)`, `(super-admin)`, and `(teacher)` (`frontend/src/app/`).
- **[VERIFIED] Super-Admin Control Plane**: Separate `super_admin/backend` (FastAPI) and `super_admin/frontend` (Next.js) applications exist alongside `/api/v1/super-admin` routers mounted directly inside `backend/app/main.py:174`.
- **[UNKNOWN] Main Backend Python Package Pins**: No `requirements.txt` or `pyproject.toml` exists under `backend/` (only `super_admin/backend/requirements.txt` was found in the repository). Exact installed versions of FastAPI, SQLAlchemy, Pydantic, `redis`, and `PyJWT` in the main backend runtime environment are therefore unknown from repo manifests.

---

## 2. Multi-Tenant Isolation & School Identification

- **[VERIFIED] Dual Tenant Identifier Design**:
  - `schools` (`backend/app/models/school.py:11-24`): `id` (`String(50)`, operational tenant key, e.g., `"sch-main"` in dev), `name`, `code`, `state`, `district`, `is_active`.
  - `tenants` (`backend/app/models/tenant.py:108-179`): `id` (`PgUUID` primary key), `school_code` (unique `String(50)`), `slug` (unique `String(100)`), `name`, `school_id` (`String(50)` FK -> `schools.id`, unique, nullable), `status` (`ONBOARDING`, `ACTIVE`, `GRACE_PERIOD`, `SUSPENDED`, `ARCHIVED`), `contact_email`, `contact_phone`, and billing/sequence counters.
  - **Column Naming Split Across Operational Tables**:
    - Most academic/lifecycle models inherit `SchoolTenantAliasMixin` (`backend/app/models/tenant.py:24-29`), storing `school_id: String(50)` -> `schools.id` with SQLAlchemy `synonym("tenant_id")`.
    - Fee and POS models (`student_fee_ledgers`, `fee_payments`, `fee_reminder_logs`, `fee_structures`, `fee_structure_items`, `student_fee_assignments`, `cashier_sessions`, `pos_cash_transactions`) inherit `TenantSchoolAliasMixin` (`backend/app/models/tenant.py:32-37`), storing `tenant_id: String(50)` -> `schools.id` (string school ID, **not** `tenants.id` UUID) with SQLAlchemy `synonym("school_id")`.
    - Platform billing/sequence models (`tenant_billing_invoices`, `tenant_sequences`) store `tenant_id: PgUUID` -> `tenants.id`.
- **[VERIFIED] Three-Layer Isolation Enforcement**:
  1. **HTTP Middleware**: `TenantContextMiddleware` (`backend/app/middleware/tenant.py:42-94`) extracts `school_id`, `user_id`, and `user_role` from Bearer JWT or cookies (or `X-School-Id`/`X-User-*` headers when `IS_TESTING` is true) into `ContextVar`s (`current_school_id`, `current_user_id`, `current_user_role`).
  2. **Dependency Guards & Status Gate**: `require_roles` (`backend/app/core/dependencies.py:72-141`) and portal guards (`require_parent`, `require_teacher`, `require_student`, `require_principal`) invoke `verify_tenant_active` (`backend/app/core/tenant_context.py:223-294`), which rejects tenants whose `status` is not in `ALLOWED_OPERATIONAL_TENANT_STATUSES = {"ACTIVE", "GRACE_PERIOD"}` (`enforce_tenant_status`, lines 97-113), binds `current_tenant_ctx` (UUID) and `current_tenant_school_id_ctx` (str), and sets transaction-local PostgreSQL session GUCs via `apply_pg_tenant_gucs` (`backend/app/db/session.py:53-70`: `app.current_school_id`, `app.current_tenant_id`, `app.bypass_rls`).
  3. **ORM Event Listeners & PostgreSQL RLS**: `register_tenant_listeners` (`backend/app/core/tenant_context.py:372-462`) intercepts `Session.do_orm_execute` to inject `with_loader_criteria` on `SELECT` and `WHERE` predicates on `UPDATE`/`DELETE`, and intercepts `before_flush` to auto-populate `tenant_id`/`school_id` on new objects. At the DB layer, Migrations `011` and `012` enable `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` across operational tables (`backend/app/db/migrations/011_composite_indexes_and_rls.py:42-196`, `012_harden_rls_policies.py:45-56`).
- **[VERIFIED] Tenant Name & Contact Resolution**: `NotificationService._resolve_tenant_name` (`backend/app/services/notification_service.py:55-67`) queries `Tenant.name` using `.execution_options(ignore_tenant=True)` matching either `Tenant.school_id` or `cast(Tenant.id, String)`.

---

## 3. Student, Parent & Guardian Relationships

- **[VERIFIED] Three Co-Existing Parent-Student Link Paths**:
  Defined in `backend/app/models/student_lifecycle.py` and resolved sequentially by `verify_guardian_student_link` (`backend/app/api/v1/parent/deps.py:140-240`):
  1. **`student_guardians` (`StudentGuardian`, `student_lifecycle.py:341-360`)**: Direct user-to-student join table (`guardian_user_id` -> `users.id`, `student_id` -> `student_profiles.id`, unique per `(school_id, guardian_user_id, student_id)`), with `relationship_type`, `is_primary_guardian`, `has_pickup_permission`, `is_financial_payer`, and `access_status`.
  2. **`guardian_profiles` + `guardian_relationships` + `guardian_permissions` (`student_lifecycle.py:265-338`)**:
     - `GuardianProfile` stores `user_id` (**nullable** FK -> `users.id`), `display_name`, `relationship_contact_email`, `relationship_contact_phone`.
     - `GuardianRelationship` links `(school_id, guardian_profile_id, student_id)` with `relationship_type`, `is_primary_contact`, `verification_status` (`PENDING`, `OTP_VERIFIED`, `ADMIN_APPROVED`, `REJECTED`, `REVOKED`), `status` (default `"ACTIVE"`), `access_status` (default `"ACTIVE"`), `is_primary_guardian`, `has_pickup_permission`, `is_financial_payer`.
     - `GuardianPermission` stores granular permission codes per `guardian_relationship_id` with `granted_at` and `revoked_at` (e.g., `GuardianInput.requested_permissions` in `backend/app/schemas/student_enrollment.py:22-24` defaults to `["VIEW_PROFILE", "VIEW_ATTENDANCE", "VIEW_MARKS", "VIEW_FEES", "VIEW_TIMETABLE", "RECEIVE_NOTIFICATIONS"]`).
  3. **Legacy Direct FK (`student_profiles.parent_id`, `student_lifecycle.py:170`)**: Nullable FK -> `users.id`.
- **[VERIFIED] Admission Behaviour**: `StudentAdmissionService.direct_admit` (`backend/app/services/student_admission.py:361-416`) creates `GuardianProfile` (with `user_id=None`), `GuardianRelationship`, and `GuardianPermission` records only; it does **not** provision a parent `User` account or `StudentGuardian` row.
- **[VERIFIED] Notification Recipient Resolution Gap**: `NotificationService.get_student_notification_recipient` (`backend/app/services/notification_service.py:97-183`) resolves only phone contacts (`StudentProfile.primary_contact_number` -> `GuardianProfile.relationship_contact_phone` -> `StudentProfile.student_mobile`). It queries `GuardianRelationship` where `is_primary_contact == True`, `access_status` is `NULL` or `"ACTIVE"`, and `verification_status` is `NULL` or in `["OTP_VERIFIED", "ADMIN_APPROVED"]`, but does **not** check `GuardianRelationship.status == "ACTIVE"`, `GuardianPermission` (`RECEIVE_NOTIFICATIONS` / revocations), `StudentGuardian`, or `StudentProfile.parent_id`.

---

## 4. Registered Parent Email Addresses

- **[VERIFIED] Email Storage Locations**:
  - `guardian_profiles.relationship_contact_email` (`String(255)`, nullable, `backend/app/models/student_lifecycle.py:272`): Populated at admission from `GuardianInput.email: Optional[str]` (`backend/app/schemas/student_enrollment.py:19`, `student_admission.py:370`) with no email format (`EmailStr`) or deliverability validation.
  - `users.email` (`String(255)`, NOT NULL) and `users.normalized_email` (`String(254)`, nullable, `backend/app/models/user.py:75,82`): Available when a parent has a `User` account linked via `guardian_profiles.user_id`, `student_guardians.guardian_user_id`, or `student_profiles.parent_id`.
  - `student_profiles.student_email` (`String(255)`, nullable, `student_lifecycle.py:164`): Student's own email. Note that when `payload.student_email` is omitted at admission, `direct_admit` generates a non-routable placeholder `{admission_num}@school.internal` for `User.email` (`student_admission.py:288`).
  - `tenants.contact_email` (`String(255)`, nullable, `backend/app/models/tenant.py:140`): School-level contact/reply-to email.
- **[VERIFIED] Email Not Used by Notification Service**: `StudentNotificationRecipient` and `NotificationService.get_student_notification_recipient` (`backend/app/services/notification_service.py:33-43,97-183`) contain zero email fields and never select `relationship_contact_email` or `User.email`.
- **[VERIFIED] Parent Profile Self-Service**: Parents cannot directly update registered email or phone details; `POST /api/v1/parent/profile/correction-request` (`backend/app/api/v1/parent/profile.py:27-79`) only appends an `AuditLog` (`PARENT_REQUESTED_PROFILE_CORRECTION`) for administrative review.
- **[UNKNOWN] Live Data Quality**: Whether existing records in production databases have populated `guardian_profiles.relationship_contact_email` or real vs. placeholder `users.email` values cannot be determined from source code alone.

---

## 5. Attendance Finalization Workflow

- **[VERIFIED] Database Schema (`backend/app/models/principal.py:337-432`)**:
  - `attendance_sessions` (`AttendanceSession`): Deterministic primary key `asess-{section_id}-{YYYYMMDD}`, `school_id`, `academic_year_id`, `class_id`, `section_id`, `attendance_date` (`String(32)`), `session_mode` (default `"DAILY"`), `total_enrolled`, `present_count`, `absent_count`, `late_count`, `half_day_count`, `excused_leave_count`, `status` (default `"SUBMITTED"`), `marked_by_user_id`, `submitted_at`, and lock/unlock columns (`lock_expires_at`, `unlocked_by_principal_id`, `unlock_reason`, `unlocked_until`).
  - `student_attendance_records` (`StudentAttendanceRecord`): `school_id`, `session_id`, `academic_year_id`, `class_id`, `section_id`, `student_id`, `attendance_date` (`String(64)`), `date` (`Date`), `status` (`PRESENT`, `ABSENT`, `LATE`, `EXCUSED`), `attendance_credit`, `version`, `remarks`, `recorded_by_user_id`.
- **[VERIFIED] Active Submission Paths**:
  - `POST /api/v1/teacher/attendance/submit` (`submit_daily_attendance` in `backend/app/api/v1/teacher/attendance.py:328-545`): Enforces `_verify_homeroom_authority` (Class Teacher assignment check), rejects future dates, upserts `AttendanceSession` (`status="SUBMITTED"`) and `StudentAttendanceRecord` rows, writes `AuditLog` (`TEACHER_SUBMITTED_ATTENDANCE` or `TEACHER_UPDATED_ATTENDANCE`), commits, and returns summary stats. **Does not call `NotificationService.dispatch_attendance_absence_alert`.**
  - `POST /api/v1/teacher/attendance/bulk` (`save_bulk_attendance` in `backend/app/api/v1/teacher/routes.py:1009-1130+`): Second reachable attendance write endpoint; also enforces homeroom access and upserts `AttendanceSession` + `StudentAttendanceRecord` without calling `NotificationService`.
  - Duplicate route `POST /api/v1/teacher/attendance/submit` (`submit_fast_attendance` in `backend/app/api/v1/teacher/routes.py:862-1006`): Shadowed because `attendance_router` is registered before `operations_router` in `backend/app/api/v1/teacher/__init__.py:19,22`.
- **[VERIFIED] Missing Finalization / Locking State Machine**: No endpoint or service reads or writes `AttendanceSession.lock_expires_at`, `unlocked_by_principal_id`, `unlock_reason`, or `unlocked_until`. Attendance `status` remains `"SUBMITTED"` across initial submission and subsequent edits (`TEACHER_UPDATED_ATTENDANCE`). There is no explicit "finalize/lock" transition or grace-window cutoff before parent absence alerts fire.

---

## 6. Fee Management & Outstanding Balances

- **[VERIFIED] Fee Schema (`backend/app/models/fee_head.py`, `fee_structure.py`, `fee_ledger.py`, `cashier_pos.py`)**:
  - `fee_categories`, `fee_heads`: Categorized fee items per tenant.
  - `fee_structures`, `fee_structure_items`, `student_fee_assignments`: Class/session fee definitions and custom per-student adjustments.
  - `student_fee_ledgers` (`StudentFeeLedger`, `fee_ledger.py:24-95`): Unique per `(tenant_id, student_id, academic_year_id)`. Stores `total_amount`, `paid_amount`, DB-computed `balance_amount` (`FetchedValue()`), `status` (`UNPAID`, `PARTIALLY_PAID`, `PAID`), `due_date`, `last_payment_date`. Service logic computes `total_amount - paid_amount` (`fee_ledger_service.py:277,347,433`).
  - `fee_payments` (`FeePayment`, `fee_ledger.py:97-152`): Payment settlement records with `receipt_number` (unique per `tenant_id`), `amount`, `payment_mode`, `transaction_ref`, `paid_at`, `collected_by_user_id`.
  - `fee_reminder_logs` (`FeeReminderLog`, `fee_ledger.py:155-193`): Reminder history with `recipient_phone` (`String(20)`, NOT NULL), `recipient_name`, `notified_balance`, `channel` (default `"SMS"`), `message_body`, `delivery_status`, `sent_at`.
  - `cashier_sessions`, `pos_cash_transactions` (`cashier_pos.py:21-155`): Counter cash POS drawer tracking and dual-signoff handover.
- **[VERIFIED] Existing Fee Reminder Workflows (`backend/app/api/v1/fee_ledgers.py:105-147`)**:
  - `POST /api/v1/fee-ledgers/{ledger_id}/send-reminder` -> `FeeLedgerService.send_single_reminder` -> `NotificationService.dispatch_fee_payment_reminder` (dispatches mock SMS, inserts `FeeReminderLog`, logs `AuditLog`).
  - `POST /api/v1/fee-reminders/run-cron` -> `FeeLedgerService.run_reminder_cron` (manual HTTP-triggered batch for current tenant's defaulters where `total_amount - paid_amount > 0`, dispatches mock SMS).
  - `GET /api/v1/fee-reminders/logs` -> `FeeLedgerService.list_reminder_logs`.
  - `FeeLedgerService.run_active_tenants_reminder_cron` (`fee_ledger_service.py:690-757`): Iterates all `Tenant.status == "ACTIVE"` rows, binds `current_tenant_ctx` / `current_tenant_school_id_ctx` and PostgreSQL RLS GUCs, and calls `run_reminder_cron`. **Currently unreferenced by any router, CLI, or scheduler.**

---

## 7. Payment Confirmation Workflow

- **[VERIFIED] Four Distinct Payment Write Paths (None Send Notifications)**:
  1. **Admin/Accountant Ledger Payment**: `POST /api/v1/fee-ledgers/{ledger_id}/payments` (`backend/app/api/v1/fee_ledgers.py:78-102`) -> `FeeLedgerService.record_payment` (`fee_ledger_service.py:410-507`). Locks `StudentFeeLedger`, generates per-tenant receipt via `next_fee_receipt_number`, inserts `FeePayment`, updates `paid_amount` and `status`, writes `AuditLog` (`RECORD_PARTIAL_FEE_PAYMENT`). Returns receipt JSON; **no notification dispatched**.
  2. **Counter Cash POS**: `POST /api/v1/fees/pos/collect` (`backend/app/api/v1/fee_pos.py:73-86`) -> `PosCashService.collect_fee_cash` (`pos_service.py:95-213`) -> delegates to `FeeLedgerService.record_payment` and inserts `PosCashTransaction`. **No notification dispatched.**
  3. **Parent Portal Online Payment**:
     - `POST /api/v1/parent/fees/installments/{installment_id}/create-order` (`parent/fees.py:486-540`) -> `PaymentGatewayService.create_payment_order`.
     - `POST /api/v1/parent/fees/installments/{installment_id}/pay` (`parent/fees.py:543-686`) and `POST /api/v1/parent/fees/pay-batch` (`parent/fees.py:689-800+`). Verifies HMAC-SHA256 signature and replay via `PaymentGatewayService.verify_gateway_payment`, then inserts `FeePayment` and updates `StudentFeeLedger` **directly** (bypassing `FeeLedgerService.record_payment`), writes `AuditLog` (`PARENT_PAID_FEE_INSTALLMENT`), and returns JSON receipt with `verification_hash`. **No notification dispatched.**
  4. **Student Portal Online Payment**:
     - `POST /api/v1/student/fees/installments/{installment_id}/create-order` (`student/fees.py:309-356`).
     - `POST /api/v1/student/fees/installments/{installment_id}/pay` (`student/fees.py:359-493`). Verifies via `PaymentGatewayService.verify_gateway_payment`, inserts `FeePayment` and updates `StudentFeeLedger` **directly** (bypassing `FeeLedgerService.record_payment`), writes `AuditLog` (`STUDENT_PAID_FEE_INSTALLMENT`). **No notification dispatched.**
- **[VERIFIED] No Async Payment Webhook Endpoint**: `PaymentGatewayService` (`backend/app/services/payment_gateway_service.py:16-131`) performs synchronous HMAC-SHA256 verification during `/pay` requests using `PAYMENT_GATEWAY_SECRET`; no inbound gateway webhook router exists.

---

## 8. Existing Notification Services, Background Workers & Schedulers

- **[VERIFIED] `NotificationService` (`backend/app/services/notification_service.py:90-373`)**:
  - `get_student_notification_recipient`: Phone-only resolver (`primary_contact_number` -> `GuardianProfile.relationship_contact_phone` -> `StudentProfile.student_mobile`).
  - `dispatch_sms`: **Mock/stub implementation** — logs payload metadata to Python logger `"notifications"` and returns synthetic `SMS-...` ID and `DELIV_ACK_GATEWAY_...` acknowledgement; no Twilio/SNS/Gupshup/Fast2SMS client exists.
  - `dispatch_fee_payment_reminder`: Active caller is `FeeLedgerService.send_single_reminder`.
  - `dispatch_attendance_absence_alert`: Defined at lines 302–373, **unused across the entire codebase (0 callers)**.
- **[VERIFIED] In-App Notice & Inquiry Models**: `school_notices` (`Notice`, `backend/app/models/portal_extensions.py:423-448`) and `parent_teacher_inquiries` (`ParentTeacherInquiry`, `portal_extensions.py:754-800+`, `/api/v1/parent/communications`) exist, but there is no generic per-user notification table, delivery attempt table, or user notification preference/opt-out table.
- **[VERIFIED] No Background Workers or Schedulers in Repo**: Search across `backend/app` found zero references to `BackgroundTasks`, `celery`, `apscheduler`, `dramatiq`, `arq`, `rq`, or async worker entrypoints. `backend/scripts/start_prod.sh` only runs migrations, SaaS bootstrap, and `uvicorn`.
- **[VERIFIED] No Email Transport**: Search across `backend/app` and `backend/.env.example` found zero references to `smtplib`, `aiosmtplib`, `resend`, `sendgrid`, `boto3`/SES, `postmark`, or SMTP configuration variables (`SMTP_HOST`, etc.).
- **[UNKNOWN] External Host Schedulers**: Whether an external cron/orchestrator outside the repository periodically calls `POST /api/v1/fee-reminders/run-cron` is unknown from repository contents.

---

## 9. Authentication & Role Permissions

- **[VERIFIED] Defined Roles**:
  - `UserType` enum (`backend/app/models/user.py:14-20`): `admin`, `super_admin`, `principal`, `teacher`, `student`, `parent`.
  - Router-level role checks also accept `"accountant"` (`backend/app/api/v1/fee_ledgers.py:21`, `fee_pos.py:20`) and `"cashier"` (`fee_pos.py:20`), stored in `User.user_type: String(50)` even though not listed in `UserType`.
- **[VERIFIED] Token & Session Enforcement**:
  - JWTs signed with `JWT_SECRET_KEY` (`HS256`) and validated for `credential_version` against the `users` table (`backend/app/core/dependencies.py:124-129`). Tokens are accepted via `Authorization: Bearer` or HTTP-only cookies (`access_token`, `auth_token`, `parent_session_token`, `student_session_token`).
  - `require_teacher` (`teacher/deps.py:105-120`) additionally requires an `ACTIVE` `TeacherEmployment` row.
  - `require_student` (`student/deps.py:110-122`) additionally requires an `ACTIVE` `StudentProfile`.
  - `require_parent` + `validate_parent_of_student` (`parent/deps.py:33-290`) enforce guardian linkage, `access_status == "ACTIVE"`, `verification_status` (`OTP_VERIFIED`/`ADMIN_APPROVED`), and `GuardianPermission` flags (`PICKUP`/`NO_PICKUP`, `FINANCIAL_PAYER`/`NO_PAYER`).
  - `require_super_admin` (`core/super_admin_deps.py:35-116`) uses an isolated secret (`SUPER_ADMIN_JWT_SECRET`), enforces `iss="school-erp"`, `aud="super-admin"`, `tenant_id=None`, `school_id=None`, and sets `bypass_rls=True`.

---

## 10. Summary Matrix & Architectural Findings

### 10.1 Existing File Paths & Relevant Functions

| File Path | Key Classes / Functions | Verification |
|---|---|---|
| `backend/app/main.py` | `app`, `security_headers_guard`, `super_admin_cors_security_guard` | VERIFIED |
| `backend/app/core/config.py` | `ENVIRONMENT`, `IS_PRODUCTION`, `IS_TESTING`, `RATE_LIMIT_POLICIES`, `get_rate_limit_hmac_secret` | VERIFIED |
| `backend/app/core/tenant_context.py` | `bind_tenant_context`, `reset_tenant_context`, `verify_tenant_active`, `enforce_tenant_status`, `register_tenant_listeners` | VERIFIED |
| `backend/app/middleware/tenant.py` | `TenantContextMiddleware`, `get_current_school_id`, `get_current_user_id`, `get_current_user_role` | VERIFIED |
| `backend/app/db/session.py` | `get_db_session`, `apply_pg_tenant_gucs`, `AsyncSessionLocal` | VERIFIED |
| `backend/app/core/dependencies.py` | `extract_token_and_context`, `require_roles`, `require_admin`, `require_principal`, `require_authenticated_user` | VERIFIED |
| `backend/app/core/super_admin_deps.py` | `require_super_admin` | VERIFIED |
| `backend/app/core/cache.py` | `get_cached`, `_get_redis`, Redis + LRU fallback | VERIFIED |
| `backend/app/services/notification_service.py` | `NotificationService.get_student_notification_recipient`, `dispatch_sms`, `dispatch_fee_payment_reminder`, `dispatch_attendance_absence_alert` | VERIFIED |
| `backend/app/services/fee_ledger_service.py` | `FeeLedgerService.record_payment`, `run_reminder_cron`, `send_single_reminder`, `list_reminder_logs`, `run_active_tenants_reminder_cron` | VERIFIED |
| `backend/app/services/pos_service.py` | `PosCashService.collect_fee_cash`, `close_and_handover_session` | VERIFIED |
| `backend/app/services/payment_gateway_service.py` | `PaymentGatewayService.create_payment_order`, `verify_gateway_payment` | VERIFIED |
| `backend/app/services/student_admission.py` | `StudentAdmissionService.direct_admit` | VERIFIED |
| `backend/app/services/guardian_service.py` | `GuardianService.create_otp_challenge`, `verify_otp_challenge`, `approve_guardian_relationship`, `check_guardian_permission` | VERIFIED |
| `backend/app/api/v1/teacher/attendance.py` | `get_daily_attendance_sheet`, `submit_daily_attendance` | VERIFIED |
| `backend/app/api/v1/teacher/routes.py` | `submit_fast_attendance` (shadowed), `save_bulk_attendance` | VERIFIED |
| `backend/app/api/v1/fee_ledgers.py` | `record_ledger_payment`, `send_single_ledger_reminder`, `trigger_fee_reminders_cron`, `list_reminder_logs` | VERIFIED |
| `backend/app/api/v1/fee_pos.py` | `collect_counter_cash` | VERIFIED |
| `backend/app/api/v1/parent/fees.py` | `get_parent_fee_ledger`, `create_parent_payment_order`, `pay_parent_fee_installment`, `pay_parent_batch_fee_installments` | VERIFIED |
| `backend/app/api/v1/student/fees.py` | `get_student_fee_ledger`, `create_payment_order`, `pay_fee_installment`, `get_fee_receipt_detail` | VERIFIED |
| `backend/app/api/v1/parent/deps.py` | `require_parent`, `verify_guardian_student_link`, `validate_parent_of_student` | VERIFIED |
| `backend/app/api/v1/parent/profile.py` | `submit_profile_correction_request` | VERIFIED |
| `backend/app/api/v1/parent/communications.py` | `get_parent_communications`, `create_parent_communication`, `close_parent_communication` | VERIFIED |

### 10.2 Actual Database Tables & Relationships

| Table | Model (`backend/app/models/`) | Tenant Column & Key Relationships | Verification |
|---|---|---|---|
| `schools` | `School` (`school.py`) | PK `id` (`String(50)`); parent of operational tenant records | VERIFIED |
| `tenants` | `Tenant` (`tenant.py`) | PK `id` (`UUID`), unique `school_code`, `slug`, FK `school_id -> schools.id` | VERIFIED |
| `users` | `User` (`user.py`) | Nullable FK `school_id -> schools.id`; unique indexes scoped by `school_id` | VERIFIED |
| `student_profiles` | `StudentProfile` (`student_lifecycle.py`) | `school_id -> schools.id`, `user_id -> users.id`, nullable `parent_id -> users.id` | VERIFIED |
| `student_enrollments` | `StudentEnrollment` (`student_lifecycle.py`) | `school_id`, `student_id -> student_profiles.id`, `academic_year_id`, `class_id`, `section_id` | VERIFIED |
| `guardian_profiles` | `GuardianProfile` (`student_lifecycle.py`) | `school_id`, nullable `user_id -> users.id`, `relationship_contact_email`, `relationship_contact_phone` | VERIFIED |
| `guardian_relationships` | `GuardianRelationship` (`student_lifecycle.py`) | `school_id`, `guardian_profile_id -> guardian_profiles.id`, `student_id -> student_profiles.id` | VERIFIED |
| `guardian_permissions` | `GuardianPermission` (`student_lifecycle.py`) | `school_id`, `guardian_relationship_id -> guardian_relationships.id`, `permission_code`, `revoked_at` | VERIFIED |
| `student_guardians` | `StudentGuardian` (`student_lifecycle.py`) | `school_id`, `guardian_user_id -> users.id`, `student_id -> student_profiles.id` | VERIFIED |
| `attendance_sessions` | `AttendanceSession` (`principal.py`) | `school_id -> schools.id`, `academic_year_id`, `class_id`, `section_id`, `attendance_date`, `status` | VERIFIED |
| `student_attendance_records` | `StudentAttendanceRecord` (`principal.py`) | `school_id`, `session_id -> academic_years.id` (see conflict), `section_id`, `student_id`, `status` | VERIFIED |
| `student_fee_ledgers` | `StudentFeeLedger` (`fee_ledger.py`) | `tenant_id -> schools.id`, `student_id -> student_profiles.id`, `academic_year_id`, `fee_structure_id` | VERIFIED |
| `fee_payments` | `FeePayment` (`fee_ledger.py`) | `tenant_id -> schools.id`, `ledger_id -> student_fee_ledgers.id`, `student_id`, `receipt_number` | VERIFIED |
| `fee_reminder_logs` | `FeeReminderLog` (`fee_ledger.py`) | `tenant_id -> schools.id`, `ledger_id -> student_fee_ledgers.id`, `student_id`, `recipient_phone` | VERIFIED |
| `cashier_sessions`, `pos_cash_transactions` | `CashierSession`, `PosCashTransaction` (`cashier_pos.py`) | `tenant_id -> schools.id`, `payment_id -> fee_payments.id`, `ledger_id`, `student_id` | VERIFIED |
| `school_notices`, `parent_teacher_inquiries` | `Notice`, `ParentTeacherInquiry` (`portal_extensions.py`) | `school_id -> schools.id`; `ParentTeacherInquiry` links `student_id`, `parent_user_id`, `teacher_id` | VERIFIED |
| `audit_logs` | `AuditLog` (`audit.py`) | Nullable `school_id -> schools.id`, `actor_user_id -> users.id`, `action`, `target_type`, `target_id` | VERIFIED |

### 10.3 Available Integration Points

- **[VERIFIED] Recipient Resolution**: `NotificationService.get_student_notification_recipient` (`backend/app/services/notification_service.py:97`) provides the centralized seam to extend with parent/guardian email resolution and permission checks.
- **[VERIFIED] Attendance Submission Hooks**: `submit_daily_attendance` (`backend/app/api/v1/teacher/attendance.py:328`) and `save_bulk_attendance` (`backend/app/api/v1/teacher/routes.py:1009`) are the two active attendance persistence endpoints, and `NotificationService.dispatch_attendance_absence_alert` (`notification_service.py:302`) is already stubbed as the intended target method.
- **[VERIFIED] Fee Reminder & Multi-Tenant Cron Hooks**: `FeeLedgerService.send_single_reminder`, `FeeLedgerService.run_reminder_cron`, and the unwired `FeeLedgerService.run_active_tenants_reminder_cron` (`backend/app/services/fee_ledger_service.py:510-757`) already implement per-tenant context switching (`current_tenant_ctx`, `apply_pg_tenant_gucs`) for `Tenant.status == "ACTIVE"`.
- **[VERIFIED] Payment Settlement Hooks**: `FeeLedgerService.record_payment` (covers manual admin + POS collections), `pay_parent_fee_installment`, `pay_parent_batch_fee_installments` (`parent/fees.py`), and `pay_fee_installment` (`student/fees.py`) are the exact post-commit integration points for receipt/confirmation notifications.
- **[VERIFIED] Audit & Cache Infrastructure**: `AuditLog` (`backend/app/models/audit.py`) and `redis.asyncio` (`backend/app/core/cache.py` / `student_rate_limit.py`) are already integrated across the application.

### 10.4 Missing Components

- **[VERIFIED] Email Provider & Transport Layer**: No SMTP client, transactional email SDK (Resend/SendGrid/SES/Postmark), template engine, or sender configuration (`FROM` address, DKIM/SPF domain config, bounce handling) exists.
- **[VERIFIED] Durable Job Queue & Scheduler**: No background task queue (ARQ/Celery/Dramatiq/DB outbox worker) and no scheduled job runner exist to execute daily attendance digests, monthly/overdue fee reminders (`run_active_tenants_reminder_cron`), or retries with backoff.
- **[VERIFIED] Unified Notification Persistence Tables**: No `notifications`, `notification_deliveries` (email/SMS tracking, idempotency keys, provider message IDs, retry counts), `notification_templates`, or `notification_preferences` (opt-out/channel preferences) tables exist (`fee_reminder_logs` only tracks SMS fee reminders with a non-nullable `recipient_phone`).
- **[VERIFIED] Email Resolution & Deliverability Guard**: No helper resolves all eligible guardian emails across `GuardianProfile.relationship_contact_email`, linked `User.email`, and `StudentGuardian`, nor filters out placeholder `@school.internal` addresses or revoked `RECEIVE_NOTIFICATIONS` permissions.
- **[VERIFIED] Attendance Finalization Workflow**: No locking/finalization state transition (`SUBMITTED` -> `FINALIZED` / grace window expiry) exists to prevent premature or duplicate absence alerts when teachers update roll-call records.
- **[VERIFIED] Payment Confirmation Dispatchers**: None of the 4 payment paths trigger email/SMS confirmation receipts, and online portal payments duplicate ledger mutation logic instead of calling a shared service.

### 10.5 Potential Conflicts & Security Risks

- **[VERIFIED] Bug — Overwritten `FeePayment.__table_args__`**: In `backend/app/models/fee_ledger.py:99-111`, `__table_args__` is assigned twice, silently discarding the partial unique index `uq_fee_payments_tx_ref_ledger` from SQLAlchemy model metadata.
- **[VERIFIED] Bug — `FeeLedgerService.run_reminder_cron` Tenant & Null-Phone Bugs**: `run_reminder_cron` (`backend/app/services/fee_ledger_service.py:534-578`) calls `list_ledgers(...)` with default `limit=100` (silently skipping defaulters beyond 100), omits `tenant_id` in `NotificationService.get_student_notification_recipient(session, d.student_id)`, and does not guard against `phone is None` before calling `dispatch_sms` and inserting `FeeReminderLog(recipient_phone=phone)` (`nullable=False`, `String(20)`).
- **[VERIFIED] Bug — Attendance Schema & Route Conflicts**:
  - `StudentAttendanceRecord.session_id` defines `ForeignKey("academic_years.id")` (`backend/app/models/principal.py:395`), yet `teacher/attendance.py:481` and `teacher/routes.py:973` store `asess-...` (`AttendanceSession.id`) in `session_id` (**[INFERRED]** this succeeds only if the DB FK constraint was altered/omitted in migrations or will fail on strict FK enforcement).
  - Duplicate `POST /api/v1/teacher/attendance/submit` in `teacher/routes.py:862` is shadowed by `teacher/attendance.py:328`, while `POST /api/v1/teacher/attendance/bulk` (`teacher/routes.py:1009`) remains active and would bypass hooks added only to `teacher/attendance.py`.
  - `AttendanceSession` creation in `teacher/attendance.py:415` omits `school_id`, relying on `before_flush` (or `"sch-main"` column default if tenant context is missing).
- **[VERIFIED] Bug — Parent Fee Queries & JSON Serialization**: `backend/app/api/v1/parent/fees.py:209` references nonexistent `GuardianRelationship.guardian_id` (actual column is `guardian_profile_id`), and `parent/fees.py:666` & `student/fees.py:476` pass `Decimal` `remaining_balance` to `json.dumps(...)` without converting to `str` or `float`.
- **[VERIFIED] Security Risk — Cross-Tenant Leakage in Async Workers / Schedulers**: Because tenant isolation relies on `ContextVar`s (`current_tenant_ctx`, `current_tenant_school_id_ctx`) and transaction-local PostgreSQL GUCs (`apply_pg_tenant_gucs`), any background worker or scheduled job that omits explicit context binding/reset per tenant—or any new notification table created without `ENABLE/FORCE ROW LEVEL SECURITY` in migrations—risks cross-school data exposure.
- **[VERIFIED] Security Risk — Multi-Worker Duplicate Execution**: `backend/scripts/start_prod.sh:22` launches Uvicorn with `--workers 4`. An in-process scheduler (e.g., APScheduler inside FastAPI lifespan) would execute 4x duplicate reminder/attendance jobs unless isolated into a dedicated worker process or protected by a distributed Redis lock and DB idempotency keys.
- **[VERIFIED] Security Risk — Unverified Emails & Stale Guardian Authorization**:
  - `GuardianInput.email` has no validation, and `StudentProfile`/`User` records can contain `@school.internal` synthetic emails (`student_admission.py:288`). Sending sensitive fee/attendance PII to unverified or placeholder addresses risks misdirected PII disclosure or domain bounce-reputation damage.
  - `NotificationService.get_student_notification_recipient` does not check `GuardianRelationship.status == "ACTIVE"` or `GuardianPermission` revocations (`RECEIVE_NOTIFICATIONS`), creating a risk that a revoked or custody-restricted guardian still receives notifications.
- **[VERIFIED] Security Risk — PII Exposure in Logs & Audit Details**: `NotificationService.dispatch_sms` (`notification_service.py:201`) logs raw recipient phone numbers at `INFO` level. Logging raw parent emails or message bodies in application logs or unredacted `AuditLog.details` increases PII exposure.
- **[VERIFIED] Security Risk — Dev Secret Fallback in Payment Gateway**: `PaymentGatewayService._get_signing_secret` (`payment_gateway_service.py:26-33`) falls back to a hardcoded HMAC secret whenever `IS_PRODUCTION` is false; if deployed with `ENVIRONMENT!=production`, payment confirmations could be forged.
- **[VERIFIED] Operational Risk — Notification Flooding & Missing Idempotency**: Without an `AttendanceSession` finalization lock and a per-event idempotency key (`(tenant_id, event_type, target_id, date/receipt)`), repeated attendance edits, cron retries, or batch payment loops will send duplicate notifications to parents.
