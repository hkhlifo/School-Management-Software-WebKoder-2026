# Component 02D.3: Verification Reminders and Notification Eligibility Engine Report

## 1. Executive Summary

Component 02D.3 implements durable, PostgreSQL-backed **verification reminder scheduling**, a **11-dimension Notification Eligibility Engine**, **keyset bulk verification pagination with durable job-item snapshots**, **atomic row-locked school quota enforcement**, and **uncertain delivery outcome handling with a provider-independent reconciler**.

- **Classification**: `VERIFIED` (code, schema migration `016`, RLS enforcement, and isolated PostgreSQL 16 integration tests executed and passing).
- **Strict Scope Compliance**: No actual email sending, no Celery/background schedulers, no Amazon SES/SNS integration, no Firebase/SMS/WhatsApp providers, no frontend UI, no attendance/fee/payment notifications, no production database credential modifications, and no automatic sibling guardian merging.

---

## 2. Database Schema & Migration (`016_verification_reminders_quotas_and_snapshots.py`)

All new schema objects are implemented in [016_verification_reminders_quotas_and_snapshots.py](file:///d:/school_managemtn_antigravity/backend/app/db/migrations/016_verification_reminders_quotas_and_snapshots.py) and modeled in [email_verification.py](file:///d:/school_managemtn_antigravity/backend/app/models/email_verification.py) (`VERIFIED`):

1. **Altered `email_verification_invitations`**:
   - Added `provider_accepted_at` (`TIMESTAMPTZ NULL`), `delivery_correlation_ref` (`VARCHAR(128) NULL`), `delivery_outcome` (`VARCHAR(32) NULL`), and `deferred_until` (`TIMESTAMPTZ NULL`).
   - Added composite unique index `uq_evinv_school_id` (`school_id`, `id`) for tenant-safe foreign keys.
   - Updated active partial unique indexes (`uq_evinv_active_profile_email` and `uq_evinv_active_user_email`) to include `'SENT'` alongside `'PENDING'` and `'PROCESSING'`, preventing duplicate active invitations after dispatch.
   - Extended `ck_email_verification_invitations_status_valid` to include `'DEFERRED'`.
2. **Created `email_verification_bulk_job_items`** (`ENABLE` + `FORCE ROW LEVEL SECURITY`):
   - Durable per-guardian snapshot of eligible candidates for a `bulk_job_id`, keyed by `(school_id, bulk_job_id, guardian_profile_id)` (`uq_evbji_job_guardian`) and indexed for keyset traversal (`idx_evbji_job_status_cursor`).
3. **Created `school_email_verification_quotas`** (`ENABLE` + `FORCE ROW LEVEL SECURITY`):
   - Daily school quota ledger keyed by `(school_id, quota_date)` (`uq_sevq_school_date`) with `daily_limit`, `reserved_count`, `consumed_count`, and non-negativity constraints.
4. **Created `email_verification_reminders`** (`ENABLE` + `FORCE ROW LEVEL SECURITY`):
   - Stores automatic verification reminders (`reminder_number` in `{1, 2}`), `scheduled_for`, `status` (`PENDING`, `QUEUED`, `SENT`, `CANCELLED`, `SKIPPED`), `idempotency_key`, `outbox_id`, and `cancel_reason`.
   - Enforces DB-level idempotency via `(school_id, invitation_id, reminder_number)` and `(school_id, idempotency_key)`.
5. **Created `email_suppressions`** (`ENABLE` + `FORCE ROW LEVEL SECURITY`):
   - Tracks permanently bounced or complained destinations per school (`uq_esup_school_email_active` partial unique index on active suppressions).
6. **Database Triggers & Stored Procedures**:
   - Updated `revoke_guardian_email_verification_on_change` and `revoke_user_email_verification_on_change` to automatically cancel open `email_verification_reminders` when a guardian's or user's email changes.
   - Updated `consume_email_verification_challenge_by_digest` so successful single-use token confirmation cancels open `email_verification_reminders` (`EMAIL_VERIFIED`).
   - Added `cancel_reminders_on_relationship_revoke` trigger on `guardian_relationships` so revoking guardian access (`status` / `verification_status` / `access_status`) cancels open reminders automatically.
   - Implemented `rollback_migration()` to cleanly reverse all `016` changes (`DESIGN` / `VERIFIED` via migration structure; forward idempotency executed twice in tests).

---

## 3. Verification Reminder Service

Implemented in [verification_reminder_service.py](file:///d:/school_managemtn_antigravity/backend/app/services/verification_reminder_service.py) (`VERIFIED`):

- **Controlled Timing**: First reminder (`reminder_number=1`) at `+3 days` and final reminder (`reminder_number=2`) at `+7 days` after `provider_accepted_at` (maximum `2` automatic reminders per invitation). Accepts an explicit `now` parameter for deterministic testing without clocks/sleep.
- **Provider Acceptance Gate**: Invitations with `provider_accepted_at IS NULL` or `delivery_outcome = 'UNKNOWN_OUTCOME'` never receive reminders.
- **Durable Outbox Intents**: Enqueues `EMAIL_VERIFICATION_REMINDER` events into `notification_outbox` without sending external email.
- **Automatic Cancellation & Suppression**:
  - Cancelled automatically on verification, guardian access revocation, or email change (via both DB triggers and `cancel_reminders_for_invitation` / `cancel_reminders_for_guardian`).
  - Permanently bounced/complained addresses in `email_suppressions` are skipped (`reminders_skipped_suppressed`).
- **Idempotency & Quota**: Enforces DB unique constraints on `(school_id, invitation_id, reminder_number)` and `(school_id, idempotency_key)` and reserves school quota atomically via `SchoolQuotaService`.

---

## 4. 11-Dimension Notification Eligibility Engine

Implemented in [notification_eligibility_engine.py](file:///d:/school_managemtn_antigravity/backend/app/services/notification_eligibility_engine.py) (`VERIFIED`):

`NotificationEligibilityEngine.evaluate(...)` wraps and extends [NotificationRecipientResolver.resolve_recipients](file:///d:/school_managemtn_antigravity/backend/app/services/notification_recipient_resolver.py) to evaluate all 11 dimensions and return a structured `NotificationEligibilityReport` containing per-guardian `RecipientEligibilityDecision` records (`eligible`, `decision_code`, `reason_codes`, `checks`, `sender_identity_id`):

1. **School operational status**: `Tenant.status` in `{'ACTIVE', 'GRACE_PERIOD'}` and `School.is_active IS TRUE` (`SCHOOL_TENANT_NOT_OPERATIONAL` / `SCHOOL_INACTIVE`).
2. **School notification settings**: `SchoolNotificationSetting` channel and event toggles (`BLOCKED_BY_SCHOOL_SETTINGS`).
3. **Student active status**: `StudentProfile.lifecycle_status == 'ACTIVE'` (`STUDENT_INACTIVE`).
4. **Guardian authorization**: Active, non-revoked `GuardianRelationship` (`GUARDIAN_NOT_AUTHORIZED`).
5. **Event-specific permissions**: `GuardianPermission` check (`EVENT_PERMISSION_DENIED` / `MISSING_NOTIFICATION_PERMISSION`).
6. **Email ownership verification**: Enforced for `EMAIL` (`EMAIL_NOT_VERIFIED`); **explicitly does NOT block `IN_APP` or non-email channels** (`PASS` verified in tests).
7. **Recipient preferences**: `NotificationPreference` opt-out evaluation (`OPTED_OUT_BY_PREFERENCE`).
8. **Verified sender identity**: Active `SchoolSenderIdentity` with `verification_status = 'VERIFIED'` required for external channels (`EMAIL`, `SMS`), returning `SENDER_IDENTITY_UNVERIFIED` when absent.
9. **Channel availability**: Verifies reachable destination / active user account for the target channel (`CHANNEL_DESTINATION_MISSING`).
10. **Bounce / complaint suppression**: Checks active `EmailSuppression` rows (`EMAIL_SUPPRESSED_BOUNCE_OR_COMPLAINT`).
11. **Duplicate delivery prevention**: Checks `Notification` + non-failed `NotificationDelivery` records when `idempotency_key` is supplied (`DUPLICATE_DELIVERY_PREVENTED`).

---

## 5. Keyset Bulk Pagination & Snapshot Recovery

Implemented in [bulk_email_verification_service.py](file:///d:/school_managemtn_antigravity/backend/app/services/bulk_email_verification_service.py) (`VERIFIED`):

- **Root Cause Fixed**: Previously, `offset`-based slicing re-queried remaining eligible guardians after earlier batches moved into `PENDING`, shifting indices and skipping batches.
- **Snapshot + Keyset Design**:
  - `confirm_and_enqueue` materializes all eligible candidates once into `email_verification_bulk_job_items` ordered deterministically by `guardian_profile_id`.
  - Subsequent batches traverse `EmailVerificationBulkJobItem.guardian_profile_id > cursor_guardian_profile_id` with `LIMIT batch_size` (`next_cursor` returned in API and service responses alongside legacy `offset`/`next_offset` compatibility fields).
  - Supports `recover_interrupted=True` via `process_bulk_job_batch` and performs **live revalidation** before creating each invitation so guardians verified or suppressed mid-job are skipped without error or duplication.
  - Verified across a **1,000-student school** (5 batches of 200 -> 1,000 invited, 0 skipped, 0 duplicated).

---

## 6. Atomic School Quota Management

Implemented in [email_verification_quota_service.py](file:///d:/school_managemtn_antigravity/backend/app/services/email_verification_quota_service.py) and integrated into [bulk_email_verification_service.py](file:///d:/school_managemtn_antigravity/backend/app/services/bulk_email_verification_service.py) and [verification_reminder_service.py](file:///d:/school_managemtn_antigravity/backend/app/services/verification_reminder_service.py) (`VERIFIED`):

- Uses PostgreSQL `SELECT ... FOR UPDATE` on `school_email_verification_quotas` (`uq_sevq_school_date`).
- Supports partial grants (`allow_partial=True`), `commit_and_release_unused`, and full reservation release on rollback/error.
- Concurrent `asyncio.gather` reservation test (`daily_limit=3`, two concurrent requests of `2`) confirmed strict serialization (`[1, 2]`, never exceeding `3`).
- **Non-Blocking Admission**: When quota is exhausted during `StudentAdmissionService.direct_admit`, admission commits normally (`student_id` created) and the invitation is recorded with `status = 'DEFERRED'` and `deferred_until` set to the next UTC cycle.

---

## 7. Uncertain Delivery Outcome Handling & Reconciler

Implemented in [bulk_email_verification_service.py](file:///d:/school_managemtn_antigravity/backend/app/services/bulk_email_verification_service.py) (`VERIFIED`):

- `EmailVerificationDispatcher.dispatch_invitation` records `delivery_outcome` (`PENDING`, `ACCEPTED_BY_PROVIDER`, `DELIVERED`, `FAILED`, `SUPPRESSED`, `UNKNOWN_OUTCOME`), `delivery_correlation_ref`, and `provider_accepted_at`, committing before external transport calls by default (`commit_before_send=True`) so DB locks are never held across network I/O.
- `UNKNOWN_OUTCOME` **never auto-retries** (`error_code='UNKNOWN_OUTCOME_REQUIRES_RECONCILIATION'`), preserves `delivery_correlation_ref`, and keeps existing confirmation tokens valid.
- `DeliveryOutcomeReconciler.reconcile_provider_event` handles future provider webhook events (`ACCEPTED_BY_PROVIDER`, `DELIVERED`, `PERMANENT_BOUNCE`, `COMPLAINT`), updating `provider_accepted_at` on acceptance/delivery or creating active `EmailSuppression` entries and cancelling open reminders on bounce/complaint.

---

## 8. Additional Security Fixes

- **Bound `sch-main` Handling** (`VERIFIED`): `_require_explicit_school_id` in [email_verification_service.py](file:///d:/school_managemtn_antigravity/backend/app/services/email_verification_service.py), `_validate_email_verification_tenant_guard` in [email_verification.py](file:///d:/school_managemtn_antigravity/backend/app/models/email_verification.py), and `_resolve_admin_target_school` in [email_verification.py (router)](file:///d:/school_managemtn_antigravity/backend/app/api/v1/email_verification.py) now allow `sch-main` **only** when `current_tenant_ctx.get()` holds a bound tenant UUID, while still rejecting unbound `sch-main` fallback (`INVALID_TENANT_CONTEXT` / HTTP 400).
- **Post-`SENT` Duplicate Prevention** (`VERIFIED`): Added `'SENT'` to `uq_evinv_active_profile_email` and `uq_evinv_active_user_email` partial unique indexes.
- **No Sibling Profile Merging** (`VERIFIED`): Distinct `guardian_profile_id` records remain separate; RLS (`ENABLE` + `FORCE ROW LEVEL SECURITY`) remains enforced under `NOSUPERUSER NOBYPASSRLS` runtime roles.

---

## 9. Files Created / Modified

| File | Action | Purpose |
| :--- | :--- | :--- |
| [email_verification.py](file:///d:/school_managemtn_antigravity/backend/app/models/email_verification.py) | Modified | Added `BulkJobItemStatus`, `ReminderStatus`, `EmailSuppressionType`, `DeliveryOutcomeState`, 4 ORM models, new invitation columns/indexes, bound `sch-main` guard |
| [__init__.py](file:///d:/school_managemtn_antigravity/backend/app/models/__init__.py) | Modified | Exported all new Component 02D.3 ORM models and enums |
| [016_verification_reminders_quotas_and_snapshots.py](file:///d:/school_managemtn_antigravity/backend/app/db/migrations/016_verification_reminders_quotas_and_snapshots.py) | Created | Idempotent forward migration, RLS policies, DB triggers, `rollback_migration()` |
| [email_verification_quota_service.py](file:///d:/school_managemtn_antigravity/backend/app/services/email_verification_quota_service.py) | Created | `SchoolQuotaService` row-locked PostgreSQL quota reservation and release |
| [verification_reminder_service.py](file:///d:/school_managemtn_antigravity/backend/app/services/verification_reminder_service.py) | Created | `VerificationReminderService` (+3d/+7d max 2, outbox intents, cancellations, suppression skip) |
| [notification_eligibility_engine.py](file:///d:/school_managemtn_antigravity/backend/app/services/notification_eligibility_engine.py) | Created | `NotificationEligibilityEngine` evaluating all 11 eligibility dimensions |
| [bulk_email_verification_service.py](file:///d:/school_managemtn_antigravity/backend/app/services/bulk_email_verification_service.py) | Modified | Keyset snapshot pagination, interrupted recovery, live revalidation, quota integration, `DeliveryOutcomeReconciler` |
| [email_verification_service.py](file:///d:/school_managemtn_antigravity/backend/app/services/email_verification_service.py) | Modified | Bound `sch-main` tenant context check |
| [email_verification.py (API)](file:///d:/school_managemtn_antigravity/backend/app/api/v1/email_verification.py) | Modified | `cursor_guardian_profile_id`/`bulk_job_id`/`next_cursor`/`deferred_count` fields and bound `sch-main` check |
| [test_email_verification_foundation.py](file:///d:/school_managemtn_antigravity/backend/tests/test_email_verification_foundation.py) | Modified | Added `mig_016` to isolated PostgreSQL fixture |
| [test_bulk_email_verification.py](file:///d:/school_managemtn_antigravity/backend/tests/test_bulk_email_verification.py) | Modified | Added `mig_016` to fixture and cleared `UNKNOWN_OUTCOME` before simulated manual re-dispatch |
| [test_verification_reminders_and_eligibility.py](file:///d:/school_managemtn_antigravity/backend/tests/test_verification_reminders_and_eligibility.py) | Created | Isolated PostgreSQL 16 verification suite for Component 02D.3 (6 tests including 50-school / 30,000-student benchmark) |

---

## 10. Test Execution & Scale Benchmark Results (`VERIFIED`)

All tests executed on Windows (`Python 3.13.11`, PostgreSQL 16, `NOSUPERUSER NOBYPASSRLS` runtime role, Redis):

1. **Component 02D.3 Suite** (`python -m pytest backend/tests/test_verification_reminders_and_eligibility.py -v -s`): **6 passed in 23.61s**
   - `test_016_schema_rls_and_controlled_clock_reminders`: PASSED
   - `test_reminder_cancellations_and_suppression_skip`: PASSED
   - `test_notification_eligibility_engine_all_11_dimensions`: PASSED
   - `test_keyset_pagination_1000_students_and_interrupted_recovery`: PASSED
   - `test_concurrent_atomic_quota_deferral_and_non_blocking_admission`: PASSED
   - `test_uncertain_delivery_reconciler_bound_sch_main_and_50_school_30k_scale`: PASSED
   - **Measured 50-school / 30,000-student benchmark**:
     - Seed (50 schools, 30,000 students, 30,000 guardians): `11.07s`
     - 600-student `dry_run`: `39.9ms`
     - 600-student keyset bulk enqueue (3 batches of 200): `2052.5ms`
     - `NotificationEligibilityEngine.evaluate`: `43.9ms`
2. **Prior Notification Suites (02A–02D.2)** (`test_notification_database_foundation.py`, `test_notification_recipient_resolver.py`, `test_database_runtime_security.py`, `test_email_verification_foundation.py`, `test_bulk_email_verification.py`): **25 passed in 18.80s**
3. **Existing Backend Regression Suite** (`test_client_ip.py`, `test_login_throttle.py`, `test_otp_hardening.py`, `test_public_school_lookup.py`, `test_rate_limiter.py`, `test_security_suite_fakeredis.py`, `test_turnstile_adaptive.py`, `test_verify_password_order.py`): **49 passed in 38.46s**.

---

## 11. Known Constraints & Remaining Unknowns

- **External Email Provider (`UNKNOWN`)**: Real Amazon SES/SNS integration is intentionally out of scope for Component 02D.3; `DeliveryOutcomeReconciler.reconcile_provider_event` provides the contract ready for future webhook wiring.
- **Background Scheduler (`UNKNOWN`)**: `VerificationReminderService.schedule_due_reminders` is a deterministic, transaction-safe service ready to be invoked by a future worker/scheduler.
- **SQLAlchemy `datetime.utcnow()` Deprecation Warnings (`VERIFIED`)**: Existing `Base` model defaults in legacy models emit Python 3.13 `DeprecationWarning` messages during test runs; untouched per surgical-change scope.

---

## 12. Readiness for Next Component

Component 02D.3 is complete and verified. The notification foundation now provides tenant-isolated schema (`013`–`016`), least-privilege runtime DB security, single-use email verification links, keyset bulk invitation snapshots, atomic quotas, automatic verification reminders, uncertain-outcome reconciliation, and an 11-dimension Notification Eligibility Engine ready for future transport/worker integration.
