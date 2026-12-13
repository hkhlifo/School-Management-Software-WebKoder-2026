# Component 02D.1: Secure Email Verification Foundation — Implementation Report

> [!NOTE]
> Classifications follow `rea-business-analysis` standards: **VERIFIED** (observed directly in repository source, database execution, or test output), **INFERRED** (deduced from observed schema/behavior), **UNKNOWN** (not observable in current local environment), and **DESIGN** (architectural pattern implemented in Component 02D.1).

---

## 1. Executive Summary

Component 02D.1 replaces the previously proposed OTP-based email verification concept with a **secure, single-use, token-based email ownership confirmation link foundation** for the multi-tenant WebKoder School ERP (`schools.id` operational tenant key).

Key implemented capabilities:
- **Schema & Migration (`014_email_verification_foundation.py`)**: Added `guardian_email_verifications` and `email_verification_challenges` with PostgreSQL `ENABLE` + `FORCE ROW LEVEL SECURITY`, composite same-school foreign keys, immutable `school_id` triggers, same-school reference validation triggers, automatic email-change revocation trigger on `guardian_profiles`, and narrowly scoped `SECURITY DEFINER` preview/consume functions.
- **Cryptographic Token Security**: Tokens use `secrets.token_urlsafe(32)` (>= 256 bits entropy); only lowercase SHA-256 hex digests (`token_digest`) are persisted; raw tokens are never stored in PostgreSQL or returned in API/DTO responses; confirmation links are always built from configured `EMAIL_VERIFICATION_BASE_URL` (never HTTP `Host` headers).
- **Minimal API Endpoints**: Authenticated challenge issuance (`POST /api/v1/email-verification/challenges`), public read-only link preview (`GET /api/v1/email-verification/confirm`, never mutates state), and public atomic single-use confirmation (`POST /api/v1/email-verification/confirm`, works for accountless guardians without portal login).
- **Resolver Enforcement**: Updated `NotificationRecipientResolver` to remove the Component 02B `ADMIN_APPROVED` email-ownership shortcut and require an active `VERIFIED`, non-revoked `GuardianEmailVerification` record matching the exact current normalized email address in the same school.
- **Verification Coverage**: All **20/20** isolated PostgreSQL 16 tests (executed under a `NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE` runtime role across Components 02D.1, 02B, 02C, and 02A) and all **49/49** existing backend regression tests passed after final edits.

---

## 2. Inspection Findings

| Subject | Finding | Classification | Source Reference |
| --- | --- | --- | --- |
| Prior 02D artifacts | Zero prior `email_verification` or `EmailVerification` implementations existed in the repository. | **VERIFIED** | Repository search across `backend/` |
| Latest migration baseline | Latest existing migration before 02D.1 was `013_notification_database_foundation.py`. | **VERIFIED** | [013_notification_database_foundation.py](file:///d:/school_managemtn_antigravity/backend/app/db/migrations/013_notification_database_foundation.py) |
| Operational tenant ID | `schools.id` (`VARCHAR(50)`) is the operational tenant key; `GuardianProfile.id` is `VARCHAR(64)` and `User.id` is `VARCHAR(50)`. | **VERIFIED** | [student_lifecycle.py](file:///d:/school_managemtn_antigravity/backend/app/models/student_lifecycle.py#L265-L276), [user.py](file:///d:/school_managemtn_antigravity/backend/app/models/user.py#L62-L68) |
| Guardian email mutation paths | `relationship_contact_email` is currently written only at student admission; no self-service email update API endpoint exists yet. | **VERIFIED** | [student_admission.py](file:///d:/school_managemtn_antigravity/backend/app/services/student_admission.py#L370) |
| Rate limiter infrastructure | `StudentRateLimitService` uses an atomic Redis Lua sliding window with HMAC-SHA256 hashed keys (`RATE_LIMIT_HMAC_SECRET`), `fail_mode="closed"` (HTTP 503 in non-dev), and dev-only in-memory fallback. | **VERIFIED** | [student_rate_limit.py](file:///d:/school_managemtn_antigravity/backend/app/services/student_rate_limit.py#L213-L371) |
| Testing mode RBAC fallback | `require_roles` in `dependencies.py` permits test headers in `IS_TESTING`; `email_verification` router explicitly rejects empty `caller_user_id` with HTTP 401. | **VERIFIED** | [dependencies.py](file:///d:/school_managemtn_antigravity/backend/app/core/dependencies.py#L72-L135), [email_verification.py](file:///d:/school_managemtn_antigravity/backend/app/api/v1/email_verification.py#L97-L106) |
| Local PostgreSQL & Redis | Local PostgreSQL 16 and Redis are available in the workspace environment when TCP tests run with `BypassSandbox: true`; production runtime topology may differ. | **VERIFIED** (local) / **UNKNOWN** (live prod) | Test execution output |

---

## 3. Database Schema and Migration Design

Created [email_verification.py](file:///d:/school_managemtn_antigravity/backend/app/models/email_verification.py) (exported via [__init__.py](file:///d:/school_managemtn_antigravity/backend/app/models/__init__.py)) and idempotent migration [014_email_verification_foundation.py](file:///d:/school_managemtn_antigravity/backend/app/db/migrations/014_email_verification_foundation.py).

### 3.1 `guardian_email_verifications` (`gev-*`)
- **Columns**: `id` (`VARCHAR(50)` PK), `school_id` (`VARCHAR(50)` NOT NULL FK -> `schools.id`), `guardian_profile_id` (`VARCHAR(64)` nullable FK -> `guardian_profiles.id`), `user_id` (`VARCHAR(50)` nullable FK -> `users.id`), `normalized_email` (`VARCHAR(254)` NOT NULL), `status` (`UNVERIFIED` | `PENDING` | `VERIFIED` | `REVOKED`), `verified_at`, `revoked_at`, `revoked_reason`, `verified_by_challenge_id`, `created_at`, `updated_at`.
- **Constraints & Indexes**:
  - `ck_guardian_email_verifications_identity_present`: `guardian_profile_id IS NOT NULL OR user_id IS NOT NULL`.
  - `uq_gev_school_profile_email`: partial unique index on `(school_id, guardian_profile_id, normalized_email) WHERE guardian_profile_id IS NOT NULL`. (Allows one guardian linked to multiple students in the same school to verify once without merging unrelated profiles or sharing across schools.)
  - `uq_gev_school_user_email`: partial unique index on `(school_id, user_id, normalized_email) WHERE user_id IS NOT NULL AND guardian_profile_id IS NULL`.
  - `uq_gev_school_id`: `UNIQUE (school_id, id)` supporting composite FK from challenges.
- **PII-safe `__repr__`**: Excludes `normalized_email`.

### 3.2 `email_verification_challenges` (`evc-*`)
- **Columns**: `id` (`VARCHAR(50)` PK), `school_id` (`VARCHAR(50)` NOT NULL FK -> `schools.id`), `verification_id` (`VARCHAR(50)` NOT NULL), `guardian_profile_id` (`VARCHAR(64)` nullable FK -> `guardian_profiles.id`), `user_id` (`VARCHAR(50)` nullable FK -> `users.id`), `normalized_email` (`VARCHAR(254)` NOT NULL), `purpose` (`GUARDIAN_EMAIL_OWNERSHIP`), `token_digest` (`VARCHAR(64)` UNIQUE NOT NULL, checked `char_length(token_digest) = 64`), `expires_at` (`TIMESTAMPTZ` NOT NULL), `consumed_at`, `revoked_at`, `replaced_by_challenge_id`, `issued_by_user_id`, `issued_via`, `created_at`, `updated_at`.
- **Same-School Composite FK**: `(school_id, verification_id)` -> `guardian_email_verifications(school_id, id)`.
- **PII-safe `__repr__`**: Excludes `normalized_email` and `token_digest`.

---

## 4. Tenant Isolation and RLS Enforcement

- **Application ORM Guard (`before_flush`)**: `_validate_email_verification_tenant_guard` lazily imports `app.core.tenant_context` (preventing circular imports), enforces non-empty `school_id`, explicitly rejects `"sch-main"` both as a fallback and as a direct target, rejects cross-tenant writes against active tenant context, and rejects `school_id` updates.
- **PostgreSQL RLS & Triggers**:
  - Both tables enforce `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` with `rls_tenant_isolation` (`app.bypass_rls = 'true' OR school_id = NULLIF(app.current_school_id, '')`).
  - `prevent_notification_school_id_change` prevents `school_id` mutation on `UPDATE`.
  - `enforce_email_verification_same_school_refs` verifies `guardian_profiles.school_id`, `users.school_id`, and `issued_by_user_id` match `NEW.school_id` (allowing platform `super_admin` as issuer only when `user_type = 'super_admin'` and `school_id IS NULL`).
- **Narrow Public Confirmation Resolution without Unrestricted `app.bypass_rls`**:
  - `get_email_verification_challenge_by_digest(p_token_digest)` and `consume_email_verification_challenge_by_digest(p_token_digest)` are `SECURITY DEFINER` (`SET search_path = pg_catalog, public`, `REVOKE ALL FROM PUBLIC`, granted only to `sms_app_runtime` and owner).
  - Each function looks up only the single matching challenge row by 64-char hex `token_digest`, immediately switches `app.bypass_rls` back to `'false'` and scopes `app.current_school_id` to `v_challenge.school_id` before validating/updating `guardian_email_verifications` and `guardian_profiles`/`users`, and restores previous GUC values before returning.

---

## 5. Token Generation, Storage, Expiration, and Single-Use Security

- **Entropy**: `EmailVerificationService.generate_raw_token()` uses `secrets.token_urlsafe(32)` (256 bits).
- **Digest-Only Persistence**: `hash_token()` computes SHA-256 (`token_digest`); raw tokens are never stored in DB tables, API responses, DTOs, or logs.
- **Expiration**: Default TTL is 48 hours (`EMAIL_VERIFICATION_TTL_HOURS=48`).
- **Resend Invalidation**: Issuing a new challenge revokes all prior unconsumed, unrevoked challenges for that `verification_id` and records `replaced_by_challenge_id`.
- **Concurrency & Single-Use**: `consume_email_verification_challenge_by_digest` acquires `SELECT ... FOR UPDATE` on the challenge row and `FOR UPDATE` on `guardian_email_verifications`, checks `consumed_at IS NULL AND revoked_at IS NULL AND expires_at > NOW()`, atomically sets `consumed_at = NOW()`, revokes sibling active challenges, and marks the verification record `VERIFIED`. Concurrent `POST` requests serialize cleanly so only one succeeds.

---

## 6. Verification Endpoints and Accountless Guardian Flow

Mounted in [main.py](file:///d:/school_managemtn_antigravity/backend/app/main.py) from [email_verification.py](file:///d:/school_managemtn_antigravity/backend/app/api/v1/email_verification.py):

1. `POST /api/v1/email-verification/challenges`
   - Authenticated (`admin`, `super_admin`, `principal`, `parent`). Rejects missing user identity (`401`), cross-school attempts (`403`), or parents targeting another user/profile (`403`).
   - Validates email syntax (rejects `@school.internal`) and verifies the email is currently registered on the target `guardian_profile` or `user` in that school.
   - Builds confirmation links exclusively from `EMAIL_VERIFICATION_BASE_URL` (HTTPS enforced when `ENVIRONMENT=production`; HTTP `Host` / `X-Forwarded-Host` ignored).
   - Returns safe creation/delivery metadata only (no raw token or link).
2. `GET /api/v1/email-verification/confirm?token=...`
   - Public (no login required; supports accountless guardians).
   - **Read-only**: Calls `preview_challenge`; never verifies or mutates DB state.
   - Returns generic `{valid: false, status: "INVALID_OR_EXPIRED", ...}` identically for invalid, unknown, expired, consumed, or revoked tokens, with zero student/fee/attendance/parent PII.
3. `POST /api/v1/email-verification/confirm`
   - Public (no login required; supports accountless guardians).
   - Consumes the token atomically via `confirm_challenge`.
   - Returns HTTP `200` on verification or generic HTTP `400` (`INVALID_OR_EXPIRED`) for invalid, expired, revoked, changed-email, or already-used tokens.

---

## 7. Email Change Handling and Token Invalidation

Implemented at two layers for defense-in-depth:
1. **Service Hook**: `EmailVerificationService.handle_guardian_email_change(...)` revokes non-revoked `GuardianEmailVerification` records for the old email (`status = 'REVOKED'`, `revoked_reason = 'EMAIL_CHANGED'`), revokes all unconsumed challenges (`revoked_at = NOW()`), and initializes any valid new email as `UNVERIFIED` (resetting prior state so changing emails always requires fresh ownership verification).
2. **Database Trigger**: `revoke_guardian_email_verification_on_change` (`AFTER UPDATE OF relationship_contact_email ON guardian_profiles`) automatically revokes verifications and open challenges even if a guardian email is modified via raw SQL.
3. **Confirmation Re-check**: `consume_email_verification_challenge_by_digest` compares `normalized_email` against the current `guardian_profiles.relationship_contact_email` (or `users.email`) before confirming, preventing any pre-change token from verifying a changed email.

---

## 8. Rate Limiting, Cooldown, and Abuse Protection

Configured in [config.py](file:///d:/school_managemtn_antigravity/backend/app/core/config.py) and [.env.example](file:///d:/school_managemtn_antigravity/backend/.env.example):
- **Resend Cooldown**: 60 seconds (`EMAIL_VERIFICATION_RESEND_COOLDOWN_SECONDS=60`), DB-backed per `(school_id, verification_id)` returning HTTP `429` (`RESEND_COOLDOWN_ACTIVE`) with `Retry-After`.
- **Fail-Closed Rate-Limit Policies** (`StudentRateLimitService`):
  - `EMAIL_VERIFY_GUARDIAN`: 5 / 3600s (`{school_id}:{identity}`, `fail_mode="closed"`).
  - `EMAIL_VERIFY_IP`: 20 / 3600s (`{ip}`, `fail_mode="closed"`).
  - `EMAIL_VERIFY_SCHOOL`: 200 / 3600s (`{school_id}`, `fail_mode="closed"`).
  - `EMAIL_VERIFY_CONFIRM_IP`: 30 / 300s (`{ip}`, `fail_mode="closed"`).
- Client IP is resolved via `get_client_ip(request)` (trusted-proxy-aware, normalizing IPv6 `/64`). When Redis is unavailable in non-dev mode, policies fail closed with HTTP `503`.

---

## 9. Recipient Resolver Updates

Updated [notification_recipient_resolver.py](file:///d:/school_managemtn_antigravity/backend/app/services/notification_recipient_resolver.py):
- **Removed `ADMIN_APPROVED` shortcut**: Relationship approval, phone `OTP_VERIFIED`, user account existence, and legacy `student_guardians` / `student_profiles.parent_id` links no longer satisfy email ownership verification.
- **Added bulk verified-email lookup**: Queries `GuardianEmailVerification` for `(school_id, normalized_email, status='VERIFIED', revoked_at IS NULL)` matching the guardian's `guardian_profile_id` or `user_id` against the exact selected normalized email. Unverified or email-changed guardians are suppressed with `EMAIL_NOT_VERIFIED`.
- **SQL `NULL` Preference Handling**: Verified `NotificationPreference.student_id.is_(None)` evaluates school-wide preferences properly alongside student-specific rows (`NULLS NOT DISTINCT` unique indexes in `013`).
- **Non-Email Channels Preserved**: `IN_APP`, `SMS`, and `PUSH` resolution paths skip email ownership gating so unverified email addresses never block non-email channels.

---

## 10. Future Transport Interface

Defined in [email_verification_service.py](file:///d:/school_managemtn_antigravity/backend/app/services/email_verification_service.py):
- `EmailVerificationTransport` (`Protocol`) with `send_verification_link(...) -> EmailVerificationDispatchResult`.
- `UnconfiguredEmailVerificationTransport`: default implementation when Amazon SES is not yet integrated. It returns `dispatched=False, status="DELIVERY_UNAVAILABLE", provider="unconfigured", error_code="EMAIL_DELIVERY_NOT_CONFIGURED"` and never pretends delivery succeeded or leaks tokens/URLs.

---

## 11. Files Created and Modified

| Action | File | Purpose |
| --- | --- | --- |
| Created | [email_verification.py](file:///d:/school_managemtn_antigravity/backend/app/models/email_verification.py) | `GuardianEmailVerification`, `EmailVerificationChallenge`, PII-safe `__repr__`, `before_flush` tenant guard |
| Modified | [__init__.py](file:///d:/school_managemtn_antigravity/backend/app/models/__init__.py) | Export email verification models/enums |
| Created | [014_email_verification_foundation.py](file:///d:/school_managemtn_antigravity/backend/app/db/migrations/014_email_verification_foundation.py) | Idempotent DDL, RLS policies, same-school & email-change triggers, `SECURITY DEFINER` preview/consume functions |
| Modified | [config.py](file:///d:/school_managemtn_antigravity/backend/app/core/config.py) | `EMAIL_VERIFICATION_*` settings and fail-closed `RATE_LIMIT_POLICIES` |
| Modified | [.env.example](file:///d:/school_managemtn_antigravity/backend/.env.example) | Document `EMAIL_VERIFICATION_BASE_URL`, TTL, and resend cooldown env vars |
| Created | [email_verification_service.py](file:///d:/school_managemtn_antigravity/backend/app/services/email_verification_service.py) | Token/digest lifecycle, trusted URL builder, transport interface, email-change revocation, status queries |
| Created | [email_verification.py](file:///d:/school_managemtn_antigravity/backend/app/api/v1/email_verification.py) | `POST /challenges`, read-only `GET /confirm`, explicit single-use `POST /confirm` |
| Modified | [main.py](file:///d:/school_managemtn_antigravity/backend/app/main.py) | Mount `email_verification_router` under `/api/v1` |
| Modified | [notification_recipient_resolver.py](file:///d:/school_managemtn_antigravity/backend/app/services/notification_recipient_resolver.py) | Require `GuardianEmailVerification` `VERIFIED` record for exact current email; remove `ADMIN_APPROVED` shortcut |
| Modified | [test_notification_recipient_resolver.py](file:///d:/school_managemtn_antigravity/backend/tests/test_notification_recipient_resolver.py) | Run migration 014, seed `guardian_email_verifications`, assert `ADMIN_APPROVED` without verified email fails as `EMAIL_NOT_VERIFIED` |
| Created | [test_email_verification_foundation.py](file:///d:/school_managemtn_antigravity/backend/tests/test_email_verification_foundation.py) | Isolated PostgreSQL 16 test suite with `NOSUPERUSER NOBYPASSRLS` runtime role |
| Created | [notification-email-verification-foundation-report.md](file:///d:/school_managemtn_antigravity/notification-email-verification-foundation-report.md) | This Component 02D.1 engineering report |

---

## 12. Test Environment and Results

### 12.1 Component 02B Test Updates
In [test_notification_recipient_resolver.py](file:///d:/school_managemtn_antigravity/backend/tests/test_notification_recipient_resolver.py):
- Updated `pg_env` to apply `014_email_verification_foundation.py` and grant runtime role access to the new tables and `SECURITY DEFINER` functions.
- Seeded `VERIFIED` `guardian_email_verifications` rows for previously eligible guardians (`gp-a-verified`, `gp-a-noacct`, `gp-a-dup`, `gp-a-nopay`, `gp-b-verified`, `gp-ns-verified`).
- Added `gp-a-admnover` (`ADMIN_APPROVED` relationship + `RECEIVE_NOTIFICATIONS` + `VIEW_ATTENDANCE`, **without** a `guardian_email_verifications` row) and verified it is suppressed with `EMAIL_NOT_VERIFIED`.

### 12.2 Executed Verification Runs
All runs were executed from workspace root `d:\school_managemtn_antigravity` with `PYTHONPATH=backend` using `python -m pytest`:

1. **Notification PostgreSQL Suites (`BypassSandbox: true`, local PostgreSQL 16 + Redis)**:
   - Command: `$env:PYTHONPATH="backend"; python -m pytest backend/tests/test_email_verification_foundation.py backend/tests/test_notification_recipient_resolver.py backend/tests/test_database_runtime_security.py backend/tests/test_notification_database_foundation.py -v`
   - Result: **20 passed, 0 failed** in 7.25s:
     - `test_email_verification_foundation.py`: **6/6 passed** (RLS/role privilege checks, >=256-bit entropy, digest-only storage, PII-safe `__repr__`, unconfigured transport non-dispatch, `Host` header immunity, `GET` non-mutation/zero-PII/generic invalid response, `POST` accountless confirmation, concurrent single-use `asyncio.gather` serialization, expired token rejection, 60s cooldown, resend invalidation, 5/hr rate limit & fail-closed HTTP 503 on Redis outage, email-change service & SQL trigger revocation, multi-ward single verification, cross-school RLS isolation, `sch-main` rejection, non-email channel independence, SQL `NULL` school-wide preference handling).
     - `test_notification_recipient_resolver.py`: **4/4 passed**.
     - `test_database_runtime_security.py`: **4/4 passed**.
     - `test_notification_database_foundation.py`: **6/6 passed**.

2. **Existing Backend Regression Suite (`BypassSandbox: true`)**:
   - Command: `$env:PYTHONPATH="backend"; python -m pytest backend/tests/test_client_ip.py backend/tests/test_login_throttle.py backend/tests/test_otp_hardening.py backend/tests/test_public_school_lookup.py backend/tests/test_rate_limiter.py backend/tests/test_security_suite_fakeredis.py backend/tests/test_turnstile_adaptive.py backend/tests/test_verify_password_order.py -v`
   - Result: **49 passed, 0 failed** in 20.41s.

---

## 13. Strict Scope Boundaries and What Remains Out of Scope

Per Component 02D.1 scope, the following remain **unimplemented**:
- Amazon SES email provider adapter and actual email sending.
- Bulk verification invitations, admission-triggered automatic invitations, scheduled reminders, and admin verification dashboards.
- Parent portal confirmation UI routes/screens and guardian self-service email edit endpoints (only the backend change hook + DB trigger are implemented).
- Cross-school identity sharing, Google Sign-In linking, Firebase FCM push delivery, SMS/WhatsApp adapters, Celery/background workers, and attendance/fee/payment notification dispatchers.
- Live `sms_db` schema changes or live database credential modifications (isolated temporary test databases were created and dropped cleanly).

---

## 14. Handoff / Next Component Readiness

Component 02D.1 establishes the verified email ownership store, digest-only challenge lifecycle, confirmation endpoints, email-change revocation guarantees, and resolver enforcement required before wiring real Amazon SES delivery, outbox/worker pipelines, or self-service guardian email management endpoints in subsequent components.
