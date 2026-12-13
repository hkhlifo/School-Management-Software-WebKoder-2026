# School Management System audit

## Scope and verification

The current checkout consolidates Super Admin in ERP at `/super-admin`. The old frontend on port 3001 redirects to ERP. The backend on port 8001 and its database still support historical standalone records and the compatibility bridge. The two services have different owner identities and session cookies. The account used by the operator and the reported silent click could not be independently verified with a live session.

The current frontend directories have no matching tracked history in the available branches. The audit traced the dark appearance to explicit Tailwind surface and foreground classes in the earlier standalone dashboard. Playwright rendered both static dashboards with a dark OS preference. The baseline surface computed to `#020617`. The current ERP surface computed to `#f4f6f8` with `color-scheme: light`. The previews use synthetic session state. The exact date and commit of the earlier theme change are unverified.

[Frontend and API inventory](school-management-audit-inventory.md) · [Super Admin consolidation and data ownership](super-admin-panel-reconciliation.md)

## Findings and patched files

Verified means an automated check covered the behavior with the stated fixtures. Partially verified means source or fixture evidence exists with runtime coverage still pending. Severity below is repair priority for functional regressions. Security impact remains unrated where deployment behavior is unverified.

| ID | Area | Severity | Root cause and change | Files | Status |
| --- | --- | --- | --- | --- | --- |
| A01 | Owner login | High | The API can request a Turnstile challenge after failed sign-in. The form now renders it and forwards its response. Login checks the session before navigating and reports a missing session or timeout. The canonical owner account is the ERP account. | `frontend/src/app/(super-admin)/super-admin/login/page.tsx`, `frontend/src/components/LoginChallenge.tsx`, `frontend/tests/test_super_admin_browser.py` | Partially verified. ERP API fixtures pass. Live account and final browser check pending. |
| A02 | Legacy student and guardian login | High | The legacy route could continue when no tenant resolved. It now requires the shared tenant policy before returning success. | `backend/app/api/v1/students.py`, `backend/tests/test_challenger_regressions.py` | Verified with synthetic login and tenant fixtures. Live RLS pending. |
| A03 | Standalone provisioning | High | The new credential used an insert-time UUID. The bridge was called before the ORM assigned it. The route flushes first. | `super_admin/backend/app/api/schools.py`, `super_admin/backend/tests/test_erp_sync_schools_schema.py`, `super_admin/backend/tests/test_erp_bridge_sync.py` | Verified with mocked sessions. Live bridge pending. |
| A04 | Standalone bridge consistency | High | An ERP transaction can commit before its control-plane transaction fails. Source shows separate commit boundaries and a replay path for provisioning. | `super_admin/backend/app/api/schools.py`, `super_admin/backend/app/services/erp_sync.py` | Partially verified. Cross-database recovery still pending. |
| A05 | Teacher sign-out | Medium | The teacher UI posted to an unregistered route and redirected even after failure. The route now expires ERP session cookies and the UI surfaces failures. | `backend/app/api/v1/auth.py`, `frontend/src/app/(teacher)/teacher/layout.tsx`, `backend/tests/test_portal_route_contracts.py` | Verified for cookie expiry in ASGI. Browser verification pending. |
| A06 | Attendance routing | Medium | Teacher submission and student telemetry were registered twice. Dispatch used the first handler and OpenAPI could describe the later one. The colliding registrations were removed while retaining the dispatched contracts. | `backend/app/api/v1/teacher/attendance.py`, `backend/app/api/v1/student/attendance.py`, `backend/tests/test_portal_route_contracts.py` | Verified for OpenAPI operation IDs. Live attendance flows pending. |
| A07 | Theme | Medium | Hardcoded dark surfaces caused the legacy appearance. The ERP console now uses the soft-white palette and both entry points declare a light color scheme. | `frontend/src/app/globals.css`, `frontend/src/app/(super-admin)/super-admin/layout.tsx`, `super_admin/frontend/src/app/globals.css`, `frontend/tests/test_super_admin_browser.py` | Verified in dark-preference Chromium previews. Authenticated live browser run pending. |
| A08 | Admin navigation | Low | The sidebar pointed to missing `/users`. Teacher setup and credential handover now link to `/teachers`. The consolidated console also redirects former tenants, plans and audit URLs. | `frontend/src/app/(dashboard)/layout.tsx`, `frontend/next.config.mjs`, `backend/tests/test_portal_route_contracts.py` | Verified for sidebar route existence. Final browser redirects pending. |
| A09 | Owner sign-out feedback | Medium | The consolidated console redirected on logout request failure, masking whether the session had cleared. It now shows an error and supports retry. | `frontend/src/app/(super-admin)/super-admin/layout.tsx`, `frontend/tests/test_super_admin_browser.py` | Partially verified. Final browser run pending. |

## Gemini's 14 fixes

| # | Change | Independent evidence | Status |
| --- | --- | --- | --- |
| 1 | Super Admin cookie flags | Standalone auth tests cover HTTP loopback cookie login, session lookup, logout and Secure in production with a mocked database. | Verified with fixtures. Real owner and production TLS pending. |
| 2 | HSTS and error parsing | Standalone frontend is now a redirect service. ERP login handles API error codes. ERP frontend still sets HSTS for all environments. | Partially verified. Deployment headers and complete parser behavior pending. |
| 3 | Portable subprocess test paths | Throttle and Turnstile tests use source-relative roots. The selected modules pass under the test environment. | Partially verified. Fakeredis suite unavailable in its required Lua/TCP configuration. |
| 4 | Loopback fallback and validation errors | The old standalone form and fallback are retired in the current frontend. ERP is the owner sign-in path. | Superseded. Browser redirect and ERP error paths pending. |
| 5 | ERP bridge insert and seed fields | Schema fixtures cover school fields, class type lookup and username constraints. The additional credential flush is included. | Verified in mocked sessions. PostgreSQL pending. |
| 6 | Public branding E2E assertions | The test checks public branding fields separately from authenticated school profile. Its fixture requires distinct disposable databases. | Partially verified from source. Live E2E pending. |
| 7 | Legacy student login database principal | Login dependencies and legacy RLS context are covered by fixtures. | Verified with fixtures. Live principal grants pending. |
| 8 | Four portal login GUCs | Admin, teacher, student and parent are covered by context assertions. | Verified with fixtures. Live RLS pending. |
| 9 | Suspended and archived tenants | Fixture regressions exercise the rejection path. Missing tenant now also fails closed. | Verified with fixtures. Live DB pending. |
| 10 | Teacher account status | Teacher handler checks both active flag and account status. | Verified with fixtures. |
| 11 | Platform owners on school portals | Teacher and parent handlers restrict the accepted roles. | Verified with fixtures. |
| 12 | Student identifier normalization | Student login uses the normalized throttling identifier. | Verified with fixtures. |
| 13 | Notification eligibility by school ID | Outbox tests cover school lookup by ID and code. | Verified with fixtures. Live DB pending. |
| 14 | Outbox exhausted head and continued processing | Outbox tests cover marking exhausted work, flushing before another claim and continuing the batch. | Verified with fixtures. Concurrent DB processing pending. |

## Security and deployment checks

| Boundary | Confirmed from source or fixtures | Remaining verification |
| --- | --- | --- |
| Authentication and credentials | Argon2 verifies the stored hash against the submitted password. The standalone seed creates an absent owner. Existing DB credentials depend on the stored account and are separate from the ERP platform owner. | Real account login, current seed data, password reset and first-login rotation. |
| Cookies and session | Standalone tests cover issuance and expiry. ERP guards use a distinct owner token and verify role and credential version. | Secure and SameSite behavior through the configured TLS proxy and actual cookie store. |
| Authorization and isolation | Login principals and tenant-context fixtures cover the changed auth paths. Platform and tenant checks use scoped dependencies. | PostgreSQL role grants, RLS policies and feature-by-feature authorization across two tenants. |
| Origin and CSRF | The ERP platform prefix checks supplied origins against its configured allowlist. The Next.js app rewrites ERP API requests to its backend. | Confirm the effective production allowlist and deployment behavior for authenticated writes. |
| Throttle and CAPTCHA | Mocked provider and throttle tests cover adaptive requirements. ERP login renders the widget when requested. | Real site and secret key configuration, Redis Lua/TCP verification across workers and provider reachability. |
| Headers and secret handling | The ERP frontend emits frame, MIME-sniffing, referrer, CSP and HSTS headers. Config examples use blank Turnstile secrets. | Headers at ingress, deployment secrets and dependency advisory audit remain unverified. |
| Input validation and errors | Selected source paths use SQLAlchemy bound values and schema validation. Auth responses were checked through fixtures. | Route-wide injection and error-leakage review is incomplete. |

## Feature integration matrix

| Portal or integration | Implemented features | Verification |
| --- | --- | --- |
| Super Admin | Sign-in, school directory, onboarding, credential handover and reset, status and deletion, plans and renewals, invoices and audit | Auth and route contracts partially verified. UI writes and live DB are unverified. |
| School admin | Login, school context, student and staff management, academic structure, class assignments, grading scales, fees and POS, email verification | Login and sidebar fixtures verified. Live UI-to-DB workflows unverified. |
| Teacher | Login, classes and timetable, student roster, attendance submission, assignments and marks | Login policy, cookie expiry and attendance contract verified with fixtures. Live write flows unverified. |
| Student | Login, assignments and attachments, attendance, results, fees, syllabus, timetable and queries | Login policy and attendance contract verified with fixtures. Live writes and file storage unverified. |
| Parent | Login, children, assignments, attendance, fees, results, syllabus, timetable and communications | Login policy verified with fixtures. Live guardian links and UI flows unverified. |
| Principal | Directory, teacher allocations, subjects, attendance, leave, performance and timetable | Registered routes inventoried. Live authorization, reads and writes unverified. |
| Public branding and credential links | School-code and slug lookup, public branding, email verification and remembered tenant selection | Source and test contracts inspected. Final browser and DB checks unverified. |
| Standalone-to-ERP sync | School and tenant provisioning, credential handover, state sync and historical ledger | Mocked schema and bridge sequencing verified. Live dual-store recovery, ERP signup and record reconciliation unverified. |
| Notifications and outbox | Email verification and reminders, eligibility, dispatch and retry | Outbox and eligibility fixtures pass. Provider delivery and concurrent DB claim behavior unverified. |
| PostgreSQL, Redis and proxy | Database principals and RLS, counters and lockout, TLS/CORS, API routing | Isolated unit coverage only. Real services and production configuration unverified. |

## Tests and local checklist

- ERP offline run passed 48 checks across `test_challenger_regressions.py`, `test_login_principal_and_rls_gucs.py`, `test_outbox_unit_fixes.py`, `test_verify_password_order.py`, `test_login_throttle.py`, `test_turnstile_adaptive.py`, `test_portal_route_contracts.py` and `test_rate_limiter.py`. Run with `python -m pytest -q` and the listed paths under `backend/tests` from the ERP backend directory.
- Standalone offline run passed 7 checks. Run `python -m pytest -q tests/test_super_admin_auth_cookies.py tests/test_erp_sync_schools_schema.py` from `super_admin/backend`.
- TypeScript checks passed for both frontends. From each frontend directory run `node node_modules/typescript/bin/tsc --noEmit --incremental false`.
- For database roles, migrations and tenant isolation, point `TEST_POSTGRES_ADMIN_URL` at a disposable PostgreSQL instance. From `backend`, run `python -m pytest -q tests/test_database_principals.py tests/test_database_runtime_security.py tests/test_notification_outbox_processing.py`. These fixtures create database state and roles.
- For provisioning, set standalone `DATABASE_URL` and `ERP_DATABASE_URL` to distinct migrated disposable databases whose names end in `_test`. From `super_admin/backend`, run `python -m pytest -q tests/test_erp_bridge_sync.py tests/test_e2e_super_admin_to_erp_login.py`.
- For Redis, use a disposable Redis endpoint and the test dependencies with Fakeredis Lua support. From `backend`, run `python -m pytest -q tests/test_security_suite_fakeredis.py`. The isolated audit run lacked Lua support and a TCP Redis fixture. Its Redis-dependent checks did not all pass.
- For the browser regression, start the ERP and redirect frontends with the synthetic settings documented in `frontend/tests/test_super_admin_browser.py`. Run `python frontend/tests/test_super_admin_browser.py` from the root. Set `DASHBOARD_SCREENSHOT_PATH` to save the authenticated fixture rendering with dark OS preference. Run `python frontend/tests/test_school_login_link_browser.py` to verify that the provided school link takes precedence over remembered branding.
- Use a disposable school and owner for the live checklist. Confirm sign-in at `http://localhost:3000/super-admin/login`, sign-out, onboarding, tenant admin first-login password change, and public branding. Validate teacher, student, parent and principal flows using one fixture account per role. Verify notifications through a test provider and inspect outbox completion.
