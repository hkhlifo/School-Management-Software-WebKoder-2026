# Component 02C: Database Runtime Security Report

**Date:** 2026-12-08  
**Component:** 02C — Database Runtime Security  
**Scope:** PostgreSQL role separation (`MIGRATION_DATABASE_URL` vs. `DATABASE_URL`), fail-closed runtime role validation, connection pool GUC clearing, RLS / `app.bypass_rls` / `SECURITY DEFINER` assessment, isolated PostgreSQL 16 verification, and regression checks. (No SES, email sending, email OTP, Firebase, SMS, Celery, background workers, notification hooks, frontend changes, or live production credential changes were performed.)

---

## 1. Previous Security Configuration

- **Single Shared Connection String (`VERIFIED`)**: Prior to Component 02C, `backend/app/db/session.py`, `backend/app/db/run_migrations.py`, `backend/app/cli/bootstrap_saas.py`, and `backend/scripts/start_prod.sh` all shared a single `DATABASE_URL`.
- **`.env.example` Template (`VERIFIED`)**: `backend/.env.example` previously demonstrated a `postgres` login role (`postgresql+asyncpg://postgres.PROJECT_REF:STRONG_DB_PASSWORD@...`).
- **Silent Dev Fallback in `session.py` (`VERIFIED`)**: `get_db_session()` previously called `get_current_school_id()` without checking `IS_PRODUCTION`, and the pooled `AsyncEngine` had no `checkout`/`reset` GUC reset hook.
- **No Runtime Privilege Check (`VERIFIED`)**: `backend/app/main.py` had no startup validation to reject `SUPERUSER`, `BYPASSRLS`, inherited privileged roles, or schema DDL privileges on the runtime API connection.

---

## 2. Verified Database Role Privileges

- **Local Development PostgreSQL Instance (`VERIFIED`)**:
  - Host: `localhost:5432`, Database: `sms_db`, PostgreSQL `16.15` (`x86_64-pc-linux-musl`).
  - Configured login role in `backend/.env`: `postgres` (`rolsuper=True`, `rolbypassrls=True`, `rolcreatedb=True`).
  - Only login role present in local PostgreSQL instance: `postgres`.
- **Production Configuration (`UNKNOWN`)**: Live production database credentials and role privileges are outside the repository and were not inspected or modified. Do not assume local `backend/.env` represents production.

---

## 3. Proposed and Implemented Role Architecture

Defined in [runtime_security.py](file:///d:/school_managemtn_antigravity/backend/app/db/runtime_security.py) (`MIGRATION_ROLE_SQL_TEMPLATE`, `RUNTIME_ROLE_SQL_TEMPLATE`, `WORKER_ROLE_SQL_TEMPLATE`):

1. **Migration Role (`sms_migrator`, `MIGRATION_DATABASE_URL`)**:
   - `NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`, owns schema `public` and ERP tables, holds `USAGE, CREATE ON SCHEMA public`.
   - Used exclusively by `python -m app.db.run_migrations` and `python -m app.cli.bootstrap_saas`.
   - Unset (`unset MIGRATION_DATABASE_URL`) in `backend/scripts/start_prod.sh` before `exec uvicorn ... --workers 4`.
2. **Application Runtime Role (`sms_app_runtime`, `DATABASE_URL`)**:
   - `NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`, zero membership in `sms_migrator` or privileged PostgreSQL built-in roles.
   - `REVOKE CREATE ON SCHEMA public`, `GRANT USAGE ON SCHEMA public`, `GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public`, `GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public`.
3. **Future Notification Worker Role (`sms_notification_worker`)**:
   - Prepared template only (no worker implemented/started).
   - `NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`, `SELECT`-only on tenant/guardian/template/settings/preference tables, `SELECT, INSERT, UPDATE` on `notification_outbox`, `notifications`, `notification_deliveries`, and `INSERT`-only on `audit_logs` (no `DELETE`, no DDL).

---

## 4. Actual Files Created and Modified

| Action | Path | Purpose |
|---|---|---|
| **Created** | [runtime_security.py](file:///d:/school_managemtn_antigravity/backend/app/db/runtime_security.py) | Connection URL resolvers, recursive `pg_roles`/`pg_auth_members`/`has_schema_privilege` inspector, fail-closed `verify_runtime_database_security`, and SQL role templates |
| **Modified** | [session.py](file:///d:/school_managemtn_antigravity/backend/app/db/session.py) | Uses `resolve_runtime_database_url()`, attaches `attach_pool_tenant_reset_listener` (`checkout` GUC reset), adds `clear_pg_tenant_gucs`, prevents `"sch-main"` fallback in `IS_PRODUCTION` |
| **Modified** | [main.py](file:///d:/school_managemtn_antigravity/backend/app/main.py) | Adds FastAPI `lifespan` startup call to `verify_runtime_database_security(engine)` when not `IS_TESTING` |
| **Modified** | [run_migrations.py](file:///d:/school_managemtn_antigravity/backend/app/db/run_migrations.py) | Resolves `MIGRATION_DATABASE_URL` before running migrations `001`–`013` |
| **Modified** | [.env.example](file:///d:/school_managemtn_antigravity/backend/.env.example) | Documents separated `DATABASE_URL` (`sms_app_runtime`), `MIGRATION_DATABASE_URL` (`sms_migrator`), and `ENFORCE_DB_RUNTIME_SECURITY=true` |
| **Modified** | [start_prod.sh](file:///d:/school_managemtn_antigravity/backend/scripts/start_prod.sh) | Uses `MIGRATION_DATABASE_URL` for migrations + `bootstrap_saas` and `unset MIGRATION_DATABASE_URL` prior to `exec uvicorn` |
| **Created** | [test_database_runtime_security.py](file:///d:/school_managemtn_antigravity/backend/tests/test_database_runtime_security.py) | Isolated PostgreSQL 16 security & pooling test suite across 5 dedicated roles |
| **Created** | [notification-runtime-security-report.md](file:///d:/school_managemtn_antigravity/notification-runtime-security-report.md) | Component 02C report |

---

## 5. Runtime Security Validation

- **Fail-Closed Startup Check (`VERIFIED`)**: `verify_runtime_database_security(engine)` runs in FastAPI `lifespan` (`backend/app/main.py:42-46`) whenever `not IS_TESTING` and enforces strict mode when `IS_PRODUCTION` is True or `ENFORCE_DB_RUNTIME_SECURITY` is enabled.
- **Rejected Conditions**:
  - `rolsuper = True`
  - `rolbypassrls = True`
  - `rolcreatedb = True` or `rolcreaterole = True`
  - Recursive membership (`pg_auth_members`) in any role with `rolsuper`, `rolbypassrls`, `rolcreatedb`, `rolcreaterole`, or built-in `pg_read_all_data` / `pg_write_all_data` / `pg_execute_server_program` / `pg_read_server_files` / `pg_write_server_files`
  - `has_schema_privilege(current_user, 'public', 'CREATE') = True`
- **Credential Safety**: Raised `RuntimeError` reports only the role name and violated privilege flags—never database URLs or passwords.

---

## 6. RLS Bypass Vulnerability Assessment

- **RLS Coverage (`VERIFIED`)**: Migrations `011`, `012`, and `013` apply `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` across all tenant-scoped tables, including the 7 new notification tables. Migration `013` additionally enforces `prevent_notification_school_id_change()` (immutability trigger) and `enforce_notification_same_school_refs()` (cross-school FK trigger).
- **Assessment of `app.bypass_rls` GUC (`VERIFIED` Limitation)**:
  - All existing RLS policies allow bypass when `current_setting('app.bypass_rls', true) = 'true'`.
  - Legitimate callers of `bypass_rls=True`: `require_super_admin` (`super_admin_deps.py:112`), `auth.py:91` (login lookup), and `super_admin/auth.py:67`.
  - **Threat Model Limitation**: In PostgreSQL, any session connected as `sms_app_runtime` can execute `SELECT set_config('app.bypass_rls', 'true', true)` if an application bug allows arbitrary raw SQL execution (SQL injection). Therefore, `app.bypass_rls` is **not** a standalone authorization boundary against SQL injection—it relies on parameterized SQLAlchemy/asyncpg queries and strict dependency guards (`require_roles`, `require_super_admin`).
- **Assessment of `SECURITY DEFINER` Functions (`VERIFIED`)**:
  - `enforce_notification_same_school_refs()` (`013_notification_database_foundation.py:344`) uses `SECURITY DEFINER` with an explicit `SET search_path = public` (safe against search-path hijacking) so it can verify same-school rows in `users`, `guardian_profiles`, and `student_profiles` during trigger execution. It returns `NEW` or raises `foreign_key_violation` and exposes no data or arbitrary SQL execution.

---

## 7. Tenant Context and Connection Pool Verification

- **Per-Transaction GUC Binding (`VERIFIED`)**: `apply_pg_tenant_gucs` (`session.py`) binds `app.current_school_id`, `app.current_tenant_id`, and `app.bypass_rls` using `set_config(..., true)` (transaction-local, automatically cleared on `COMMIT` and `ROLLBACK`).
- **Pool Reuse Hardening (`VERIFIED`)**: `attach_pool_tenant_reset_listener` (`session.py:41-55`) runs on `sync_engine` `checkout` and clears `app.current_school_id = ''`, `app.current_tenant_id = ''`, and `app.bypass_rls = 'false'` at session scope (`is_local = false`), preventing any leaked session GUC from surviving across pooled connections.
- **4-Worker Uvicorn Architecture (`VERIFIED`)**: Each Uvicorn worker maintains an independent async SQLAlchemy connection pool (`pool_size=20`, `max_overflow=10`), and async request isolation uses Python `ContextVar`s (`current_tenant_ctx`, `current_tenant_school_id_ctx`) + per-connection transaction-local GUCs, verified under concurrent `asyncio.gather` execution.

---

## 8. Actual Executed Test Results

### A. Component 02C + 02A + 02B Isolated PostgreSQL 16 Test Suites
Executed against isolated PostgreSQL 16.15 test databases with dedicated `NOSUPERUSER NOBYPASSRLS` roles:
```powershell
Set-Location "d:\school_managemtn_antigravity\backend"; python -m pytest tests/test_database_runtime_security.py tests/test_notification_database_foundation.py tests/test_notification_recipient_resolver.py -v
```
Result: **`14 passed in 5.32s`** (`0` failures, `0` warnings):
- `test_role_separation_validation_and_privileged_rejections` — **PASSED** (compliant `sms_runtime` passes; `postgres` superuser, `BYPASSRLS`, and inherited `BYPASSRLS` role all rejected; `resolve_runtime_database_url` never falls back to `MIGRATION_DATABASE_URL`).
- `test_runtime_role_cannot_modify_schema_and_worker_is_least_privilege` — **PASSED** (`CREATE TABLE` rejected for `sms_runtime` and `sms_worker`; `DELETE FROM notifications` rejected for `sms_worker`).
- `test_rls_isolation_cross_school_dml_missing_context_and_super_admin` — **PASSED** (`sch-a` vs `sch-b` read isolation, cross-school `INSERT` blocked, cross-school `UPDATE`/`DELETE` affect `0` rows, missing context returns `0` rows & blocks `INSERT`, authorized `bypass_rls=True` reads across schools).
- `test_connection_pool_leakage_commit_rollback_and_concurrency` — **PASSED** (`pool_size=1, max_overflow=0` pool checkout clears even a simulated `is_local=false` GUC leak; rollback clears transaction GUCs; 4 concurrent School A/B queries stay isolated).
- All 6 Component 02A tests — **PASSED**.
- All 4 Component 02B tests — **PASSED**.

### B. Existing Backend Regression Suite
Executed from workspace root `d:\school_managemtn_antigravity` after final code edits:
```powershell
Set-Location "d:\school_managemtn_antigravity"; $env:PYTHONPATH="backend"; python -m pytest backend/tests --ignore=backend/tests/test_database_runtime_security.py --ignore=backend/tests/test_notification_database_foundation.py --ignore=backend/tests/test_notification_recipient_resolver.py -v
```
Result: **`49 passed, 3 warnings in 61.09s`**.

---

## 9. Existing Module Compatibility

- **Verified via Code Inspection & Regression Suite (`VERIFIED`)**:
  - `require_roles` (Admin, Principal, Accountant, Cashier), `require_principal`, `require_teacher`, `require_student`, `require_parent`, and `require_super_admin` continue to bind `current_tenant_ctx` and call `apply_pg_tenant_gucs` identically.
  - All 49 existing auth, throttle, Turnstile, OTP, IP extraction, and public lookup tests pass without modification.
  - Note: Full end-to-end HTTP integration tests against a live `sms_db` seeded with all 12+ migrations for every portal endpoint were not executed against `sms_db` to avoid mutating the local database; compatibility is verified by role privilege analysis (`SELECT/INSERT/UPDATE/DELETE` + sequence `USAGE/SELECT`) and the 49-test regression suite.

---

## 10. Deployment and Credential Rotation Instructions

1. Provision `sms_migrator`, `sms_app_runtime`, and (when ready for Component 02D+) `sms_notification_worker` using the SQL templates in `backend/app/db/runtime_security.py`.
2. Ensure `sms_migrator` owns schema `public` and all tables (`ALTER SCHEMA public OWNER TO sms_migrator;`).
3. Set `MIGRATION_DATABASE_URL` to `sms_migrator` and `DATABASE_URL` to `sms_app_runtime` with `ENFORCE_DB_RUNTIME_SECURITY=true`.
4. Run `backend/scripts/start_prod.sh` (which runs `run_migrations` and `bootstrap_saas` under `MIGRATION_DATABASE_URL`, then executes `unset MIGRATION_DATABASE_URL` before starting `uvicorn`).
5. Rotate and retire any legacy `postgres` superuser password previously used by application runtime containers.

---

## 11. Rollback Instructions

- Application code rollback: revert commits to `backend/app/db/runtime_security.py`, `backend/app/db/session.py`, `backend/app/main.py`, `backend/app/db/run_migrations.py`, `backend/.env.example`, and `backend/scripts/start_prod.sh`.
- Emergency flag override (if deploying before DB role migration completes): set `ENFORCE_DB_RUNTIME_SECURITY=false` only in non-production environments (`IS_PRODUCTION=True` always enforces strict role validation).

---

## 12. Remaining Security Risks

1. **Local `.env` Still Uses `postgres` (`VERIFIED`)**: Local `backend/.env` was intentionally not modified; `ENVIRONMENT=production` will now fail closed on startup if pointed at a `postgres` superuser role.
2. **Production DB State (`UNKNOWN`)**: Live production PostgreSQL role privileges must be rotated/verified by operations during deployment.
3. **`app.bypass_rls` Session GUC Limitation (`VERIFIED`)**: A session GUC remains mutable from SQL within the same connection if SQL injection ever occurred; parameterized queries and strict `require_super_admin` isolation remain mandatory.

---

## 13. Readiness for Component 02D

**Status: READY.**
- Runtime role separation, fail-closed startup privilege validation, pool-safe GUC resetting, and least-privilege worker role specifications are implemented and verified under PostgreSQL 16.15.
