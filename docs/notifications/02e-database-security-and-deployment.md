# 02E Database security and deployment prerequisites

## Implemented

- The numbered migration runner uses the SQLAlchemy async driver for migration tracking and the native asyncpg URL for legacy scripts. Migration tracking errors now stop the runner. Production migration and bootstrap commands require a separate migration database role.
- Runtime startup rejects application table ownership in addition to its existing checks for privileged roles and public schema creation. Pooled connections retain the existing checkout reset and transaction-local tenant settings. SQLAlchemy hides bound parameters in its error output.
- The platform guard now checks the signed platform token and its scope before establishing platform context and querying the school-less account. It checks account activity and credential version before the protected handler runs.
- Migration 017 restricts public access to notification definer functions and places the temporary schema last in their search paths. The two token functions retain their explicit runtime grants.
- Uvicorn access logging omits query strings on the verification routes. Mock SMS telemetry and notification audit details omit raw phone numbers. The authorized fee reminder record still stores the recipient phone as part of its business workflow.
- The backend dependency manifest pins direct dependencies to the versions present in the verification environment.

## Files

- Runtime and migration code: `backend/app/db/runtime_security.py`, `backend/app/db/session.py`, `backend/app/db/run_migrations.py`, `backend/app/db/migrations/017_notification_definer_hardening.py`.
- Startup and bootstrap: `backend/scripts/start_prod.sh`, `backend/app/cli/bootstrap_saas.py`, `backend/requirements.txt`.
- Auth and logging: `backend/app/core/super_admin_deps.py`, `backend/app/core/access_logging.py`, `backend/app/main.py`, `backend/app/services/notification_service.py`.
- Tests: `backend/tests/test_database_runtime_security.py`, `backend/tests/test_verification_reminders_and_eligibility.py`, `backend/tests/test_verification_access_logging.py`.

## Verification

The full backend suite passed on disposable PostgreSQL 16 and Redis 7: 83 passed, 0 failed, 78 existing deprecation warnings in 72.69 seconds. The test suite exercised migration 017 through the CLI with distinct migration and runtime identities, restricted function privileges, platform account access under RLS, stale-token rejection, connection reuse and access-log redaction. The migration fixture marks earlier revisions as applied, so this run did not exercise a fresh deployment of migrations 001–012 or identify the deployed role grants.

## Deployment gate

Tenant and platform paths still share a database role, and existing row policies trust connection settings that the role can change. Moving the authenticated platform lookup restores compatibility under RLS while leaving that trust boundary in place. Cross-tenant authentication, platform administration, migration/bootstrap and token definer paths need a separately tested privilege model before hardening the policies globally.

**Status: BLOCKED at the deployment gate.** The principal-per-school design was approved and implemented locally. Complete the [staging cutover and verification runbook](02e-staging-cutover.md) against an isolated environment with representative roles, data, connection pooling and ingress. Reverse proxy logging, deployed secret separation and credential rotation remain unverified.

## Approved remediation implementation

Migration 019 introduces an owner-controlled identity registry. Cutover uses the authenticated PostgreSQL session identity and restrictive row policies for school, tenant UUID and school-less rows. The registration command checks role attributes, school and tenant consistency and service-role independence. It narrows public verification function grants. Configuration can stage the registry before installing the policies and enabling application routing. The router verifies the registered connection against the authenticated school and fails closed when its policy cutover is inactive.

The new routing separates school API, worker, ordinary lookup, platform lookup, platform operations, public verification and migration traffic. The two login lookup roles use fixed functions to retrieve credential rows. The Super Admin bridge validates its platform registration in principal-routing mode. The verification HTTP layer strips token-bearing query strings and omits supplied token values from validation responses and unhandled error logs.

The staging runbook specifies secret routing, grant review, cutover, credential rotation and proxy log canaries. The implementation opens connections on demand with a per-process cap to avoid allocating pools per school. Staging must measure the connection budget and prove compatibility if a pooler is used.

The regression run exposed an existing login backoff boundary error. Redis had stored a rounded timestamp that could produce a Retry-After value one second above the configured tier. It now stores the full-precision timestamp. Lockout tiers and Redis expiry are unchanged.

### Local remediation verification

The final full ERP backend suite passed 95 tests with 78 existing deprecation warnings on disposable PostgreSQL 16 and Redis 7. The new integration coverage exercised activation through the cutover helper, actual school API, worker, login, platform and public verification database logins, school A/B read and write isolation, signed tenant-to-connection routing and token response redaction. The existing verification and 04A suites passed. Databases and Redis were removed with the test containers.

The final suite did not exercise the separate Super Admin bridge end to end under cutover. It also did not use the deployed reverse proxy, deployed credentials, or the historical pre-001 baseline. Those are staging closure checks.
