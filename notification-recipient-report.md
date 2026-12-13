# Component 02B: Guardian Email Resolution and Security Report

**Date:** 2026-12-08  
**Component:** 02B — Guardian Email Resolution and Security  
**Scope:** Centralized read-only guardian recipient resolution, email normalization/validation/ownership verification, guardian permission evaluation, preference evaluation, isolated PostgreSQL 16 RLS tests, and regression verification. (No SES, SMTP, Firebase, SMS changes, Celery, Redis queues, background workers, outbox emission, attendance/fee/payment workflow changes, frontend changes, or live DB credential changes were performed.)

---

## 1. Existing Guardian Relationship Architecture

Verified directly in `backend/app/models/student_lifecycle.py`, `backend/app/services/student_admission.py`, `backend/app/services/guardian_service.py`, `backend/app/api/v1/parent/deps.py`, and `backend/app/models/user.py`:

- **Path 1 — Modern Guardian Model (`VERIFIED`)**:
  - `guardian_profiles` (`GuardianProfile`, `student_lifecycle.py:265-282`): School-scoped (`school_id` -> `schools.id`), optional portal user link (`user_id` nullable FK -> `users.id`), `display_name`, `relationship_contact_email`, `relationship_contact_phone`.
  - `guardian_relationships` (`GuardianRelationship`, `student_lifecycle.py:285-320`): Links `(school_id, guardian_profile_id, student_id)` with `is_primary_contact`, `verification_status` (`PENDING`, `OTP_VERIFIED`, `ADMIN_APPROVED`, `REJECTED`, `REVOKED`), `verified_at`, `approved_by`, `approved_at`, `status` (default `"ACTIVE"`), `is_primary_guardian`, `has_pickup_permission`, `is_financial_payer`, `access_status` (default `"ACTIVE"`).
  - `guardian_permissions` (`GuardianPermission`, `student_lifecycle.py:323-338`): Granular permission rows (`permission_code`, `granted_at`, `revoked_at`). `GuardianInput.requested_permissions` (`backend/app/schemas/student_enrollment.py:22-24`) defaults to `["VIEW_PROFILE", "VIEW_ATTENDANCE", "VIEW_MARKS", "VIEW_FEES", "VIEW_TIMETABLE", "RECEIVE_NOTIFICATIONS"]`.
  - `StudentAdmissionService.direct_admit` (`student_admission.py:361-416`) creates `GuardianProfile` (with `user_id=None`), `GuardianRelationship`, and `GuardianPermission` rows without creating a `users` or `student_guardians` row.
- **Path 2 — Direct User-to-Student Join (`VERIFIED`)**:
  - `student_guardians` (`StudentGuardian`, `student_lifecycle.py:341-360`): Links `(school_id, guardian_user_id, student_id)` directly to `users.id` with `is_primary_guardian`, `has_pickup_permission`, `is_financial_payer`, `access_status`. Has no `GuardianPermission` or `verification_status`/`approved_by`/`approved_at` columns.
- **Path 3 — Legacy Parent FK (`VERIFIED`)**:
  - `student_profiles.parent_id` (`StudentProfile`, `student_lifecycle.py:170`): Nullable FK -> `users.id` with no permission or verification metadata.
- **Multi-School Guardian Architecture (`VERIFIED`)**:
  - `users` enforces unique emails scoped per `school_id` (`uq_users_school_id_email`, `uq_users_school_normalized_email` in `user.py:26-33`), and `guardian_profiles`, `guardian_relationships`, `guardian_permissions`, and `student_guardians` are each scoped by `school_id` (`schools.id`). Thus, a parent with the same email across two schools holds separate school-scoped identities (`User` / `GuardianProfile`) per school.
  - Component 02A's tables (`notification_preferences`, `notifications`, `notification_deliveries`) are likewise scoped by `school_id`, creating **zero conflict** with legitimate multi-school guardian identities while preserving strict per-school isolation.

---

## 2. Implemented Recipient Resolution Workflow

Implemented in [notification_recipient_resolver.py](file:///d:/school_managemtn_antigravity/backend/app/services/notification_recipient_resolver.py) via `NotificationRecipientResolver.resolve_recipients(session, school_id, student_id, event_type, channel="EMAIL")`:

1. **Strict Tenant Scope Validation (`DESIGN` + `VERIFIED`)**: Validates non-empty `school_id`, requires an active bound tenant context (`resolve_active_school_id()` / `session.info["tenant_school_id"]`), rejects missing tenant context or mismatched `school_id` with `ValueError`, and never falls back to `"sch-main"`.
2. **Student Active Check (`VERIFIED`)**: Queries `StudentProfile` scoped by `(id, school_id)` under PostgreSQL RLS. Returns `EXCLUDED` (`STUDENT_NOT_FOUND` or `STUDENT_INACTIVE`) if missing or `lifecycle_status != 'ACTIVE'`.
3. **School Settings & Preferences Load (`VERIFIED`)**: Loads `SchoolNotificationSetting` and `NotificationPreference` rows for `school_id`, `channel`, `event_type IN (event_type, 'ALL')`, and `student_id IN (student_id, NULL)`.
4. **Path 1 Evaluation (`guardian_relationships` + `guardian_profiles` + `guardian_permissions` + optional `users`)**:
   - Evaluates relationship status, access status, verification status, linked `User` active status, `RECEIVE_NOTIFICATIONS`, and event-specific permissions.
   - Records any restricted `user_id` and normalized email candidates in `restricted_user_ids` / `restricted_emails`.
   - Validates and normalizes `guardian_profiles.relationship_contact_email` (primary) or same-school `users.email` (fallback), verifies email ownership evidence, and evaluates school and recipient preferences.
5. **Two-Pass Restriction Enforcement & Deduplication (`DESIGN`)**:
   - Finalizes `pending_eligible_candidates` only after scanning **all** Path 1 relationships for the student, ensuring that if any guardian record for that student and normalized email is restricted (`restricted_emails`) or opted-out/suppressed (`suppressed_email_reasons`), a duplicate `GuardianProfile` row sharing that email cannot bypass the restriction regardless of query ordering.
   - Deduplicates remaining eligible recipients by normalized `authorized_destination` within `(school_id, student_id, channel)` without merging permissions across schools or students.
6. **Legacy Paths 2 & 3 Guard (`DESIGN`)**:
   - Evaluates `student_guardians` and `student_profiles.parent_id`.
   - If the `user_id` was restricted in Path 1, emits `EXCLUDED` with `LEGACY_BYPASS_BLOCKED`.
   - If already evaluated in Path 1, skips duplication.
   - If present only in Path 2 or Path 3 (which lack `GuardianPermission` and email verification records), emits `SUPPRESSED` (`MISSING_NOTIFICATION_PERMISSION`) rather than auto-granting missing permissions.
7. **Structured PII-Safe Return (`DESIGN`)**: Returns `RecipientResolutionResult` containing `eligible_recipients`, `suppressed_recipients`, and `excluded_recipients` (`ResolvedNotificationRecipient`). Custom `__repr__` and `__str__` omit `authorized_destination` so raw emails never appear in logs or debug output.

---

## 3. Email Ownership Verification Findings

- **Absence of Dedicated Email Verification Schema (`VERIFIED`)**: Neither `guardian_profiles` nor `users` currently has an `email_verified` boolean or `email_verified_at` timestamp column (`backend/app/models/student_lifecycle.py:265-282`, `backend/app/models/user.py:62-86`).
- **Phone OTP vs. Email Ownership (`VERIFIED`)**: During `StudentAdmissionService.direct_admit` (`backend/app/services/student_admission.py:384`), `GuardianRelationship.verification_status` is set to `OTP_VERIFIED` whenever `g_input.phone` is present—even when `g_input.email` is unverified or absent. Furthermore, `GuardianService.create_otp_challenge` (`backend/app/services/guardian_service.py:127`) has no email delivery/verification workflow wired.
- **Implemented Rule (`DESIGN`)**:
  - `OTP_VERIFIED` is **not** accepted as proof of email ownership (`EMAIL_NOT_VERIFIED`).
  - Email delivery eligibility currently requires `GuardianRelationship.verification_status == 'ADMIN_APPROVED'` with non-empty `approved_by` and non-null `approved_at`.
  - Missing emails (`EMAIL_MISSING`), malformed emails (`EMAIL_INVALID`), and synthetic `@school.internal` addresses (`EMAIL_SYNTHETIC_REJECTED`) are rejected. `StudentProfile.student_email` is never used as a fallback.

---

## 4. Permission Evaluation Rules

Using **only** verified permission codes observed in `backend/app/schemas/student_enrollment.py:23` and `backend/app/api/v1/parent/deps.py:203-212`:

1. **Relationship & Custody Gate (`VERIFIED`)**:
   - `GuardianRelationship.status == 'ACTIVE'` (else `EXCLUDED`: `GUARDIAN_RELATIONSHIP_INACTIVE`)
   - `GuardianRelationship.access_status == 'ACTIVE'` (else `EXCLUDED`: `GUARDIAN_ACCESS_RESTRICTED`)
   - `GuardianRelationship.verification_status` not `REVOKED` / `REJECTED` / `PENDING` (else `EXCLUDED`)
   - If linked to `users`: `User.is_active == True` and `User.account_status == 'ACTIVE'` (else `EXCLUDED`: `RECIPIENT_USER_INACTIVE`)
2. **Base Notification Permission (`VERIFIED` + `DESIGN`)**:
   - Active (non-revoked, `revoked_at IS NULL`) `GuardianPermission.permission_code == 'RECEIVE_NOTIFICATIONS'` is mandatory; missing or revoked -> `SUPPRESSED` (`MISSING_NOTIFICATION_PERMISSION` or `NOTIFICATION_PERMISSION_REVOKED`).
3. **Attendance Events (`ATTENDANCE_*`) (`VERIFIED` + `DESIGN`)**:
   - Active `'VIEW_ATTENDANCE'` permission is mandatory -> else `SUPPRESSED` (`MISSING_ATTENDANCE_PERMISSION` or `ATTENDANCE_PERMISSION_REVOKED`).
4. **Fee & Payment Events (`FEE_*`, `PAYMENT_*`) (`VERIFIED` + `DESIGN`)**:
   - Active `'VIEW_FEES'` permission is mandatory -> else `SUPPRESSED` (`MISSING_FEE_PERMISSION` or `FEE_PERMISSION_REVOKED`).
   - Explicit restriction codes `'NO_PAYER'` or `'NO_FINANCIAL'` override `is_financial_payer` -> `SUPPRESSED` (`FINANCIAL_PAYER_RESTRICTED`).
   - Effective financial payer (`GuardianRelationship.is_financial_payer` OR `'FINANCIAL_PAYER'` OR `'PAY_FEES'`) must be `True` -> else `SUPPRESSED` (`NOT_FINANCIAL_PAYER`).

---

## 5. Notification Preference Precedence

Evaluated in strict fail-closed / restrictive-wins order (`DESIGN` over Component 02A tables):

1. **School Settings Row Missing (`school_notification_settings`)**: `SUPPRESSED` (`SCHOOL_SETTINGS_MISSING`) — missing settings never auto-enable email.
2. **School Channel Toggle**: `email_enabled` (or `sms_enabled` / `in_app_enabled`) must be `True` -> else `SUPPRESSED` (`SCHOOL_CHANNEL_DISABLED`).
3. **School Event Toggle**: `attendance_alerts_enabled` / `fee_reminders_enabled` / `payment_confirmations_enabled` must be `True` -> else `SUPPRESSED` (`SCHOOL_EVENT_DISABLED`).
4. **Recipient Explicit Suppression (`notification_preferences`)**: Any matching row for `(school_id, recipient_user_id OR guardian_profile_id, student_id OR NULL, event_type OR 'ALL', channel)` with `suppressed_at IS NOT NULL` or non-empty `suppressed_reason` -> `SUPPRESSED`.
5. **Recipient Explicit Opt-Out (`notification_preferences`)**: Any matching row with `is_enabled IS False` -> `SUPPRESSED` (`RECIPIENT_PREFERENCE_DISABLED`).
6. **Allow**: Only if all checks above pass.

---

## 6. Actual Files Created and Modified

| Action | Path | Purpose |
|---|---|---|
| **Created** | [notification_recipient_resolver.py](file:///d:/school_managemtn_antigravity/backend/app/services/notification_recipient_resolver.py) | Centralized read-only guardian recipient resolver, email validator/ownership gate, permission evaluator, and preference evaluator |
| **Created** | [test_notification_recipient_resolver.py](file:///d:/school_managemtn_antigravity/backend/tests/test_notification_recipient_resolver.py) | Isolated PostgreSQL 16 test suite using a `NOSUPERUSER NOBYPASSRLS` role covering all 18+ scenarios |
| **Created** | [notification-recipient-report.md](file:///d:/school_managemtn_antigravity/notification-recipient-report.md) | Component 02B architecture, security, and verification report |

*(No existing migrations, services, routes, models, frontend files, or live DB credentials were modified.)*

---

## 7. Executed Test Results

### A. Component 02B + 02A Isolated PostgreSQL 16 Test Suites
Executed with a dedicated `NOSUPERUSER NOBYPASSRLS` PostgreSQL role and real `FORCE ROW LEVEL SECURITY` on both notification and prerequisite tables:
```powershell
Set-Location "d:\school_managemtn_antigravity\backend"; python -m pytest tests/test_notification_recipient_resolver.py tests/test_notification_database_foundation.py -v
```
Result: **`10 passed in 2.78s`** (`0` failures, `0` warnings):
- `test_valid_multiple_accountless_dedup_and_legacy_conflict` — **PASSED** (verified parent + accountless guardian resolved, raw email absent from `repr`/`str`, duplicate email deduplicated, conflicting active `StudentGuardian` & `parent_id` blocked via `LEGACY_BYPASS_BLOCKED`).
- `test_email_validation_ownership_permissions_and_inactive_states` — **PASSED** (missing, malformed, `@school.internal`, phone `OTP_VERIFIED` without admin approval, revoked `RECEIVE_NOTIFICATIONS`, missing `VIEW_ATTENDANCE`, `INACTIVE` relationship, and `NO_PAYER` fee restriction all handled).
- `test_preferences_multi_ward_and_disabled_school_settings` — **PASSED** (missing `school_notification_settings` fails closed, disabled `email_enabled` suppresses all, student-specific opt-out on Ward 1 suppresses Ward 1 across duplicate profiles while keeping Ward 2 eligible).
- `test_cross_school_and_missing_tenant_context_rejected` — **PASSED** (missing tenant context raises `ValueError`, mismatched `school_id` raises `ValueError`, cross-school `student_id` returns `STUDENT_NOT_FOUND` via RLS).
- All 6 Component 02A database foundation tests — **PASSED**.

### B. Existing Backend Regression Suite
Executed from workspace root `d:\school_managemtn_antigravity`:
```powershell
Set-Location "d:\school_managemtn_antigravity"; $env:PYTHONPATH="backend"; python -m pytest backend/tests --ignore=backend/tests/test_notification_database_foundation.py --ignore=backend/tests/test_notification_recipient_resolver.py -v
```
Result: **`49 passed, 3 warnings in 22.81s`**.

---

## 8. Security Findings

- **Tenant & RLS Enforcement (`VERIFIED`)**: Resolver refuses missing or mismatched tenant context, executes with zero `ignore_tenant=True` / `bypass_rls=True` calls, and was verified under a `NOSUPERUSER NOBYPASSRLS` PostgreSQL role.
- **Anti-Bypass Guard Across Legacy Linkages (`VERIFIED`)**: Revoked/restricted guardians in `guardian_relationships` cannot regain notification access via `student_guardians` or `student_profiles.parent_id`, nor can duplicate `guardian_profiles` rows sharing the same email bypass an opt-out or restriction on that student.
- **PII-Free Representations (`VERIFIED`)**: `ResolvedNotificationRecipient.__repr__` and `__str__` redact `authorized_destination`.
- **Deployment Blocker Carried Forward (`VERIFIED`)**: `backend/.env` still connects to PostgreSQL as `postgres` (`rolsuper=True`, `rolbypassrls=True`), which bypasses RLS at runtime in production until switched to a `NOSUPERUSER NOBYPASSRLS` application role.

---

## 9. Unresolved Dependencies

1. **Email Ownership Verification Workflow (`UNKNOWN` / Missing)**: Adding an explicit email OTP verification flow and `email_verified_at` column on `guardian_profiles`/`users` is required before non-admin-approved guardian emails can be marked verified.
2. **Non-Privileged Production DB Role (`VERIFIED` Blocker)**: Production database connection must use a `NOSUPERUSER NOBYPASSRLS` role so PostgreSQL RLS policies execute at runtime.
3. **Delivery, Outbox, Workers & Provider Integration**: Deferred to Component 02C+ (transactional outbox emission, SES/SMTP transport, retry workers, and delivery revalidation hooks).

---

## 10. Readiness for Component 02C

**Status: READY.**
- `NotificationRecipientResolver.resolve_recipients` provides a verified, RLS-safe, tenant-isolated, PII-safe authorization and preference evaluation contract that Component 02C can call both at fan-out time and for pre-delivery revalidation.
