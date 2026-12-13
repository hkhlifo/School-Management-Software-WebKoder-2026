# Component 02A: Notification Database Foundation Report

**Date:** 2026-12-08  
**Component:** 02A — Notification Database Foundation  
**Scope:** Multi-tenant PostgreSQL schema, SQLAlchemy ORM models, custom migration `013`, isolated PostgreSQL verification tests, and rollback documentation. (No SES, email sending, Celery/workers, schedulers, Firebase, SMS, attendance/payment logic changes, or frontend changes were implemented.)

---

## 1. Verified Existing Architecture

All findings from `notification-audit.md` were re-verified against the repository source files and local PostgreSQL runtime prior to implementation:

- **Backend Framework & Runtime (`VERIFIED`)**: FastAPI (`backend/app/main.py`) served via `uvicorn app.main:app --workers 4` (`backend/scripts/start_prod.sh:22`).
- **Database Driver & ORM (`VERIFIED`)**: PostgreSQL 16.15 via async SQLAlchemy (`sqlalchemy.ext.asyncio`) and `asyncpg` (`backend/app/db/session.py:5-43`). Shared `Base` (`backend/app/db/base.py:22-41`) provides `id` (`String(50)`), `created_at` (`TIMESTAMPTZ`), `updated_at` (`TIMESTAMPTZ`), and `POSTGRES_NAMING_CONVENTION`.
- **Migration System (`VERIFIED`)**: Custom Python runner (`backend/app/db/run_migrations.py`) executes ordered `[0-9][0-9][0-9]_*.py` modules via `run_migration()` or `upgrade(session)` and records applied versions in `schema_migrations`. Latest existing migration prior to Component 02A was `012_harden_rls_policies.py`. No Alembic configuration exists.
- **Tenant Identification (`VERIFIED`)**:
  - `schools.id` (`String(50)`, `backend/app/models/school.py`) is the operational tenant identifier across `users`, `student_profiles`, `guardian_profiles`, `attendance_sessions`, `student_attendance_records`, `fee_reminder_logs`, and `student_fee_ledgers`.
  - `tenants.id` (`PgUUID`, `backend/app/models/tenant.py`) is the billing/control-plane UUID linked to `schools.id` via `tenants.school_id`.
  - Operational models use `SchoolTenantAliasMixin` (`school_id` column + `tenant_id` synonym) or `TenantSchoolAliasMixin` (`tenant_id` String(50) column + `school_id` synonym).
- **Multi-Tenant Context & RLS (`VERIFIED`)**:
  - `backend/app/core/tenant_context.py` binds `current_tenant_ctx` and `current_tenant_school_id_ctx`, registers `Session` `do_orm_execute` (`with_loader_criteria` / `UPDATE` / `DELETE` filters) and `before_flush` listeners (`register_tenant_listeners`).
  - `backend/app/db/session.py:53-70` (`apply_pg_tenant_gucs`) sets transaction-local GUCs: `app.current_school_id`, `app.current_tenant_id`, and `app.bypass_rls`.
  - Migrations `011` and `012` apply `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` with predicate `current_setting('app.bypass_rls', true) = 'true' OR school_id = NULLIF(current_setting('app.current_school_id', true), '')`.
- **Guardian & Recipient Linkages (`VERIFIED`)**:
  - `guardian_profiles.user_id` is nullable (`backend/app/models/student_lifecycle.py:270`), and `StudentAdmissionService.direct_admit` creates `guardian_profiles` + `guardian_relationships` + `guardian_permissions` without creating a `users` row (`backend/app/services/student_admission.py:361-416`).
  - `student_guardians` (`student_lifecycle.py:341-360`) and `student_profiles.parent_id` (`student_lifecycle.py:170`) also exist.
- **Database Role Observation (`VERIFIED`)**: Querying the configured local `backend/.env` PostgreSQL instance (`localhost:5432/sms_db`) showed the configured login role `postgres` has `rolsuper=True` and `rolbypassrls=True`. Because PostgreSQL `SUPERUSER` / `BYPASSRLS` roles bypass RLS policies, isolated testing in Component 02A created a dedicated `NOSUPERUSER NOBYPASSRLS` application role to prove RLS enforcement at the database engine level.
- **Existing Naming Check (`VERIFIED`)**: None of the 7 proposed notification tables existed in `backend/app/models/` or `backend/app/db/migrations/`; `fee_reminder_logs` (`backend/app/models/fee_ledger.py`) was preserved untouched.

---

## 2. Actual Files Created and Modified

| Action | Path | Purpose |
|---|---|---|
| **Created** | [notifications.py](file:///d:/school_managemtn_antigravity/backend/app/models/notifications.py) | 7 SQLAlchemy ORM models, lifecycle/channel enums, PII-safe `__repr__`, and strict `before_flush` tenant guard |
| **Modified** | [__init__.py](file:///d:/school_managemtn_antigravity/backend/app/models/__init__.py) | Imports and exports the 7 notification models and enums |
| **Created** | [013_notification_database_foundation.py](file:///d:/school_managemtn_antigravity/backend/app/db/migrations/013_notification_database_foundation.py) | Idempotent `asyncpg` migration creating tables, constraints, indexes, triggers, and `FORCE ROW LEVEL SECURITY` policies, plus `rollback_migration()` |
| **Created** | [test_notification_database_foundation.py](file:///d:/school_managemtn_antigravity/backend/tests/test_notification_database_foundation.py) | Isolated PostgreSQL 16 integration tests (schema, RLS with `NOBYPASSRLS` role, FKs, cross-school rejection, idempotency, concurrency) |
| **Created** | [notification-database-report.md](file:///d:/school_managemtn_antigravity/notification-database-report.md) | Component 02A architecture, schema, verification, and rollback report |

*(No existing application services, routes, frontend files, or `sms_db` production database state were modified.)*

---

## 3. Final Database Schema

All 7 tables use `school_id VARCHAR(50) NOT NULL REFERENCES schools(id) ON DELETE CASCADE` (no `"sch-main"` fallback, `CHECK (btrim(school_id) <> '')`), `Base.id` (`VARCHAR(50)` prefixed IDs), and `TIMESTAMPTZ` `created_at` / `updated_at`.

### Enums (`backend/app/models/notifications.py`)
- `NotificationChannel`: `EMAIL`, `SMS`, `IN_APP`, `PUSH`
- `SenderVerificationStatus`: `UNVERIFIED`, `PENDING`, `VERIFIED`, `FAILED`, `REVOKED`
- `RecipientType`: `GUARDIAN_PROFILE`, `USER`, `STUDENT_PROFILE`
- `OutboxStatus`: `PENDING`, `PROCESSING`, `PROCESSED`, `FAILED`, `CANCELLED`
- `NotificationLifecycleStatus` (aliased as `NotificationStatus` and `DeliveryStatus`): `PENDING`, `PROCESSING`, `ACCEPTED_BY_PROVIDER`, `DELIVERED`, `FAILED`, `SUPPRESSED`, `CANCELLED`, `UNKNOWN_OUTCOME`

### Table Definitions

1. **`school_notification_settings`** (`SchoolNotificationSetting`, prefix `sns-`)
   - Columns: `id` (PK), `school_id` (UNIQUE, FK -> `schools.id`), `email_enabled` (`FALSE`), `sms_enabled` (`FALSE`), `in_app_enabled` (`TRUE`), `attendance_alerts_enabled` (`FALSE`), `fee_reminders_enabled` (`FALSE`), `payment_confirmations_enabled` (`TRUE`), `quiet_hours_start` (`VARCHAR(5)`), `quiet_hours_end` (`VARCHAR(5)`), `timezone` (`VARCHAR(64)`, default `'Asia/Kolkata'`), `max_retries` (`INTEGER`, default `3`), `metadata_json` (`JSONB`), `updated_by_user_id` (`VARCHAR(50)` FK -> `users.id` ON DELETE SET NULL), `created_at`, `updated_at`.
   - Constraints: `uq_school_notification_settings_school_id`, `max_retries >= 0 AND max_retries <= 20`, `btrim(school_id) <> ''`.

2. **`school_sender_identities`** (`SchoolSenderIdentity`, prefix `ssi-`)
   - Columns: `id` (PK), `school_id` (FK -> `schools.id`), `channel` (`'EMAIL'`/`'SMS'`), `display_name` (`VARCHAR(150)`), `from_email` (`VARCHAR(255)`), `reply_to_email` (`VARCHAR(255)`), `domain` (`VARCHAR(255)`), `verification_status` (`UNVERIFIED`..`REVOKED`), `verification_token` (`VARCHAR(255)`), `verified_at` (`TIMESTAMPTZ`), `is_default` (`BOOLEAN`), `is_active` (`BOOLEAN`), `provider_identity_ref` (`VARCHAR(255)`), `created_by_user_id` (FK -> `users.id` ON DELETE SET NULL), `created_at`, `updated_at`.
   - Constraints & Indexes: `UNIQUE (school_id, id)`, `UNIQUE (school_id, channel, from_email)`, partial unique index `uq_school_sender_identities_default_active` on `(school_id, channel) WHERE is_default IS TRUE AND is_active IS TRUE`, `idx_ssi_school_channel_status`.

3. **`notification_templates`** (`NotificationTemplate`, prefix `ntpl-`)
   - Columns: `id` (PK), `school_id` (FK -> `schools.id`), `code` (`VARCHAR(80)`), `name` (`VARCHAR(150)`), `event_type` (`VARCHAR(64)`), `channel` (`EMAIL`/`SMS`/`IN_APP`/`PUSH`), `locale` (`VARCHAR(16)`, default `'en'`), `version` (`INTEGER`, default `1`), `subject_template` (`VARCHAR(255)`), `body_text_template` (`TEXT`), `body_html_template` (`TEXT`), `variables_schema` (`JSONB`), `is_active` (`BOOLEAN`), `created_by_user_id` (FK -> `users.id` ON DELETE SET NULL), `created_at`, `updated_at`.
   - Constraints & Indexes: `UNIQUE (school_id, id)`, `UNIQUE (school_id, code, channel, locale, version)`, `version >= 1`, `idx_ntpl_school_event_channel_active`.

4. **`notification_preferences`** (`NotificationPreference`, prefix `npref-`)
   - Columns: `id` (PK), `school_id` (FK -> `schools.id`), `recipient_user_id` (nullable FK -> `users.id` ON DELETE CASCADE), `guardian_profile_id` (nullable FK -> `guardian_profiles.id` ON DELETE CASCADE), `student_id` (nullable FK -> `student_profiles.id` ON DELETE CASCADE), `event_type` (`VARCHAR(64)`), `channel` (`EMAIL`/`SMS`/`IN_APP`/`PUSH`), `is_enabled` (`BOOLEAN`, default `TRUE`), `suppressed_reason` (`VARCHAR(128)`), `suppressed_at` (`TIMESTAMPTZ`), `created_at`, `updated_at`.
   - Constraints & Indexes: `CHECK (recipient_user_id IS NOT NULL OR guardian_profile_id IS NOT NULL)`, partial unique indexes `uq_npref_user_scope` (`WHERE recipient_user_id IS NOT NULL`, `NULLS NOT DISTINCT`) and `uq_npref_guardian_scope` (`WHERE guardian_profile_id IS NOT NULL`, `NULLS NOT DISTINCT`), `idx_npref_school_user`, `idx_npref_school_guardian`.

5. **`notification_outbox`** (`NotificationOutbox`, prefix `nout-`)
   - Columns: `id` (PK), `school_id` (FK -> `schools.id`), `event_type` (`VARCHAR(64)`), `aggregate_type` (`VARCHAR(64)`), `aggregate_id` (`VARCHAR(64)`), `idempotency_key` (`VARCHAR(255)`), `payload_json` (`JSONB`), `status` (`PENDING`, `PROCESSING`, `PROCESSED`, `FAILED`, `CANCELLED`), `attempt_count` (`INTEGER`), `max_attempts` (`INTEGER`), `available_at` (`TIMESTAMPTZ`), `locked_at` (`TIMESTAMPTZ`), `locked_by` (`VARCHAR(128)`), `processed_at` (`TIMESTAMPTZ`), `last_error_code` (`VARCHAR(64)`), `last_error_message` (`TEXT`), `created_by_user_id` (FK -> `users.id` ON DELETE SET NULL), `created_at`, `updated_at`.
   - Constraints & Indexes: `UNIQUE (school_id, id)`, `UNIQUE (school_id, idempotency_key)`, `attempt_count >= 0`, `max_attempts >= 1`, `idx_nout_school_status_available`, `idx_nout_school_aggregate`.

6. **`notifications`** (`Notification`, prefix `ntf-`)
   - Columns: `id` (PK), `school_id` (FK -> `schools.id`), `outbox_id` (nullable), `template_id` (nullable), `event_type` (`VARCHAR(64)`), `recipient_type` (`GUARDIAN_PROFILE`, `USER`, `STUDENT_PROFILE`), `recipient_user_id` (nullable FK -> `users.id` ON DELETE SET NULL), `guardian_profile_id` (nullable FK -> `guardian_profiles.id` ON DELETE SET NULL), `student_id` (nullable FK -> `student_profiles.id` ON DELETE SET NULL), `recipient_contact_snapshot` (`VARCHAR(255)`), `idempotency_key` (`VARCHAR(255)`), `subject` (`VARCHAR(255)`), `body_text` (`TEXT`), `body_html` (`TEXT`), `metadata_json` (`JSONB`), `status` (8 lifecycle states), `suppression_reason` (`VARCHAR(128)`), `read_at` (`TIMESTAMPTZ`), `scheduled_for` (`TIMESTAMPTZ`), `finalized_at` (`TIMESTAMPTZ`), `created_at`, `updated_at`.
   - Constraints & Indexes: `UNIQUE (school_id, id)`, `UNIQUE (school_id, idempotency_key)`, composite FKs `(school_id, outbox_id) -> notification_outbox(school_id, id)` and `(school_id, template_id) -> notification_templates(school_id, id)`, `CHECK (recipient_user_id IS NOT NULL OR guardian_profile_id IS NOT NULL OR student_id IS NOT NULL)`, `idx_ntf_school_user_read_created`, `idx_ntf_school_guardian_created`, `idx_ntf_school_student_event_created`, `idx_ntf_school_status_created`.

7. **`notification_deliveries`** (`NotificationDelivery`, prefix `ndel-`)
   - Columns: `id` (PK), `school_id` (FK -> `schools.id`), `notification_id` (`VARCHAR(50)` NOT NULL), `sender_identity_id` (nullable `VARCHAR(50)`), `channel` (`EMAIL`/`SMS`/`IN_APP`/`PUSH`), `attempt_number` (`INTEGER`, default `1`), `idempotency_key` (`VARCHAR(255)`), `destination_address` (`VARCHAR(255)`), `provider_name` (`VARCHAR(64)`), `provider_message_id` (`VARCHAR(255)`), `status` (8 lifecycle states), `retry_count` (`INTEGER`, default `0`), `next_retry_at`, `dispatched_at`, `provider_accepted_at`, `delivered_at`, `failed_at`, `suppressed_at`, `cancelled_at`, `error_code` (`VARCHAR(64)`), `error_message` (`TEXT`), `provider_response_json` (`JSONB`), `created_at`, `updated_at`.
   - Constraints & Indexes: composite FKs `(school_id, notification_id) -> notifications(school_id, id) ON DELETE CASCADE` and `(school_id, sender_identity_id) -> school_sender_identities(school_id, id) ON DELETE RESTRICT`, `UNIQUE (school_id, idempotency_key)`, `UNIQUE (school_id, notification_id, channel, attempt_number)`, partial unique index `uq_ndel_school_provider_msg` on `(school_id, provider_name, provider_message_id) WHERE provider_name IS NOT NULL AND provider_message_id IS NOT NULL`, `attempt_number >= 1`, `retry_count >= 0`, `idx_ndel_school_status_retry`, `idx_ndel_school_notification_channel`.

---

## 4. Table Relationships

- **Tenant Root**: Every table references `schools(id)` via `school_id` (`ON DELETE CASCADE`) and uses `SchoolTenantAliasMixin` (`tenant_id` ORM synonym).
- **Internal Same-School Composite FKs**:
  - `notifications.(school_id, outbox_id)` -> `notification_outbox.(school_id, id)` (`ON DELETE RESTRICT`)
  - `notifications.(school_id, template_id)` -> `notification_templates.(school_id, id)` (`ON DELETE RESTRICT`)
  - `notification_deliveries.(school_id, notification_id)` -> `notifications.(school_id, id)` (`ON DELETE CASCADE`)
  - `notification_deliveries.(school_id, sender_identity_id)` -> `school_sender_identities.(school_id, id)` (`ON DELETE RESTRICT`)
- **Recipient & Actor FKs (Accountless Guardian Compatible)**:
  - `notifications` and `notification_preferences` support `guardian_profile_id -> guardian_profiles.id` with `recipient_user_id IS NULL`, enabling notification history, delivery tracking, and opt-out/suppression for guardians admitted without a portal `users` account.
  - `student_id -> student_profiles.id` ties notifications/preferences to the relevant ward without duplicating student or guardian tables.
  - `updated_by_user_id` / `created_by_user_id` -> `users.id` (`ON DELETE SET NULL`).

---

## 5. Migration Details

- **Migration File**: [013_notification_database_foundation.py](file:///d:/school_managemtn_antigravity/backend/app/db/migrations/013_notification_database_foundation.py)
- **Runner Compatibility**: Implements `async def run_migration(database_url: Optional[str] = None)` matching `backend/app/db/run_migrations.py` (`[0-9][0-9][0-9]_*.py` discovery).
- **Idempotency & Data Safety**:
  - Wraps all DDL, trigger function definitions, trigger bindings, and RLS statements inside a single `asyncpg` transaction (`conn.transaction()`).
  - Uses `CREATE TABLE IF NOT EXISTS`, `CREATE [UNIQUE] INDEX IF NOT EXISTS`, `CREATE OR REPLACE FUNCTION`, `DROP TRIGGER IF EXISTS ... CREATE TRIGGER`, and `DROP POLICY IF EXISTS ... CREATE POLICY`.
  - Verified by executing `run_migration()` twice sequentially against the isolated PostgreSQL test DB with existing `fee_reminder_logs` data preserved untouched.
  - Production `sms_db` was **not** modified.

---

## 6. RLS Policies and Constraints

1. **Row Level Security (`ENABLE` + `FORCE ROW LEVEL SECURITY`)**:
   - Applied to all 7 tables (`school_notification_settings`, `school_sender_identities`, `notification_templates`, `notification_preferences`, `notification_outbox`, `notifications`, `notification_deliveries`) via `rls_tenant_isolation`:
     ```sql
     USING (
         current_setting('app.bypass_rls', true) = 'true'
         OR school_id = NULLIF(current_setting('app.current_school_id', true), '')
     )
     WITH CHECK (
         current_setting('app.bypass_rls', true) = 'true'
         OR school_id = NULLIF(current_setting('app.current_school_id', true), '')
     )
     ```
2. **Tenant Immutability Trigger (`prevent_notification_school_id_change`)**:
   - `BEFORE UPDATE` trigger on all 7 tables rejects `NEW.school_id IS DISTINCT FROM OLD.school_id` (`ERRCODE = 'check_violation'`), even if `bypass_rls` is active.
3. **Cross-School Reference Trigger (`enforce_notification_same_school_refs`)**:
   - `BEFORE INSERT OR UPDATE` `SECURITY DEFINER` trigger on all 7 tables verifies that any non-null `recipient_user_id`, `created_by_user_id`, `updated_by_user_id` belongs to `users.school_id = NEW.school_id`, any non-null `guardian_profile_id` belongs to `guardian_profiles.school_id = NEW.school_id`, and any non-null `student_id` belongs to `student_profiles.school_id = NEW.school_id` (`ERRCODE = 'foreign_key_violation'`).
4. **ORM `before_flush` Guard (`_validate_notification_tenant_guard`)**:
   - Rejects missing/whitespace `school_id` when no tenant context is active (never falls back to `"sch-main"`), rejects mismatched `school_id` against active `resolve_active_school_id()`, and rejects `school_id` updates on dirty instances.
5. **PII Protection in Logs**:
   - Custom `__repr__` methods on all 7 models omit `from_email`, `reply_to_email`, `recipient_contact_snapshot`, `destination_address`, `body_text`, `body_html`, and `payload_json`.

---

## 7. Actual Executed Test Results

### A. Component 02A Isolated PostgreSQL Test Suite
Command executed:
```powershell
Set-Location "d:\school_managemtn_antigravity\backend"; python -m pytest tests/test_notification_database_foundation.py -v
```
Result: **`6 passed in 2.10s`** (PostgreSQL 16.15 isolated database `sms_test_notif_02a_<uuid>`, tested with both migration admin connection and a freshly provisioned `NOSUPERUSER NOBYPASSRLS` application role `sms_notif_rls_<uuid>`):
1. `test_migration_preserves_existing_data_and_schema` — **PASSED** (all 7 tables created, `relrowsecurity=True` and `relforcerowsecurity=True`, existing `fee_reminder_logs` row preserved across double migration execution).
2. `test_model_creation_lifecycle_and_accountless_guardian` — **PASSED** (all 7 models created, accountless `guardian_profile_id` persisted with `recipient_user_id=None`, all 8 lifecycle states accepted, sequential retry attempts `1` and `2` persisted, `__repr__` verified PII-free).
3. `test_missing_or_invalid_tenant_context_rejected` — **PASSED** (`school_id=None` and `school_id="   "` rejected by ORM guard without `"sch-main"` fallback; `NOBYPASSRLS` role without `app.current_school_id` sees 0 rows and fails `INSERT` via RLS).
4. `test_foreign_key_and_cross_school_reference_rejection` — **PASSED** (invalid `school_id` rejected; cross-school composite FK `outbox_id` rejected; cross-school `guardian_profile_id` and `student_id` rejected by DB trigger).
5. `test_rls_enforcement_and_school_immutability_with_app_role` — **PASSED** (`NOBYPASSRLS` role scoped to `sch-beta` cannot read `sch-alpha` rows, cannot insert `sch-alpha` rows, and cannot mutate `school_id` via ORM or raw SQL).
6. `test_duplicate_event_prevention_and_concurrent_insertions` — **PASSED** (duplicate `(school_id, idempotency_key)` rejected, distinct cycle keys accepted, concurrent two-connection `asyncio.gather` insert yields `['OK', 'UNIQUE_VIOLATION']`).

### B. Existing Backend Regression Suite
Command executed from workspace root `d:\school_managemtn_antigravity`:
```powershell
Set-Location "d:\school_managemtn_antigravity"; $env:PYTHONPATH="backend"; python -m pytest backend/tests --ignore=backend/tests/test_notification_database_foundation.py -v
```
Result: **`49 passed, 3 warnings in 22.94s`** across `test_client_ip.py`, `test_login_throttle.py`, `test_otp_hardening.py`, `test_public_school_lookup.py`, `test_rate_limiter.py`, `test_security_suite_fakeredis.py`, `test_turnstile_adaptive.py`, and `test_verify_password_order.py`.

---

## 8. Unresolved Issues

1. **Application DB Role Privilege (`VERIFIED`)**: `backend/.env` currently connects as `postgres` (`rolsuper=True`, `rolbypassrls=True`), which bypasses PostgreSQL RLS policies even with `FORCE ROW LEVEL SECURITY`. Production deployments should use a dedicated `NOSUPERUSER NOBYPASSRLS` PostgreSQL role for runtime API and worker connections so DB-level RLS acts as true defense-in-depth.
2. **Deferred Capabilities (Out of Component 02A Scope)**:
   - Guardian/parent email resolution and `RECEIVE_NOTIFICATIONS` permission checks (Component 02B+).
   - Amazon SES / SMTP sender verification and email transport.
   - Transactional outbox worker, retry scheduling, and cron orchestration (`run_active_tenants_reminder_cron`).
   - Attendance finalization locking and payment confirmation outbox emission hooks.

---

## 9. Rollback Instructions

### Programmatic Rollback (Isolated / Non-Production DB)
```powershell
Set-Location "d:\school_managemtn_antigravity\backend"
python -c "import asyncio; from app.db.migrations import _013; ..."
```
Using `importlib` (due to leading numeric module name):
```powershell
Set-Location "d:\school_managemtn_antigravity\backend"
python -c "import asyncio, importlib; m = importlib.import_module('app.db.migrations.013_notification_database_foundation'); asyncio.run(m.rollback_migration())"
```
And remove the migration tracking row if applied via `run_migrations.py`:
```sql
DELETE FROM schema_migrations WHERE version = '013_notification_database_foundation';
```

### Manual SQL Rollback
```sql
BEGIN;
DROP TABLE IF EXISTS notification_deliveries CASCADE;
DROP TABLE IF EXISTS notifications CASCADE;
DROP TABLE IF EXISTS notification_outbox CASCADE;
DROP TABLE IF EXISTS notification_preferences CASCADE;
DROP TABLE IF EXISTS notification_templates CASCADE;
DROP TABLE IF EXISTS school_sender_identities CASCADE;
DROP TABLE IF EXISTS school_notification_settings CASCADE;
DROP FUNCTION IF EXISTS enforce_notification_same_school_refs() CASCADE;
DROP FUNCTION IF EXISTS prevent_notification_school_id_change() CASCADE;
DELETE FROM schema_migrations WHERE version = '013_notification_database_foundation';
COMMIT;
```

---

## 10. Readiness for Component 02B

**Status: READY.**
- All 7 notification tables, enums, composite same-school FKs, idempotency constraints, lifecycle states, triggers, and `FORCE ROW LEVEL SECURITY` policies are implemented, registered in `app.models`, and verified against PostgreSQL 16.15 with zero regressions across the 49 existing backend tests.
- Component 02B can safely build recipient resolution, preference evaluation, and transactional outbox event emission directly on top of `notification_outbox`, `notifications`, `notification_deliveries`, `notification_preferences`, `notification_templates`, `school_sender_identities`, and `school_notification_settings`.
