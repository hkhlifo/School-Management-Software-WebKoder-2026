# CLAUDE.md

Guidance for Claude Code sessions in this repository. Read [AGENTS.md](AGENTS.md) first: its GSD Core and Karpathy rules are mandatory. Read [current_status.md](current_status.md) for the live project state.

@AGENTS.md

## Project

WebKoder School Management Software is a multi-school (multi-tenant) SaaS ERP. Each school is a tenant identified by `school_id` (string) and `tenant_id` (UUID).

| Area | Path | Stack |
|---|---|---|
| School ERP API | `backend/` | FastAPI, SQLAlchemy 2 async, asyncpg, PostgreSQL with forced RLS, Redis, Celery |
| School ERP UI | `frontend/` | Next.js 16, React 19, TypeScript, Tailwind |
| Platform (super admin) | `super_admin/backend`, `super_admin/frontend` | Separate FastAPI and Next.js apps |
| Design and component docs | `docs/`, `docs/notifications/` | Plans, reports, tracker |
| Rules and skills | `rules/`, `skills/` | Agent rules |
| Old ad-hoc scripts | `scratch/` | Not part of the product |

## Backend layout

- `app/api/v1/<role>/` holds the routers for admin, principal, teacher, student, parent, super_admin and public. They are mounted in `app/main.py`.
- `app/models/` holds the SQLAlchemy models. Tenant tables carry `school_id` and use composite `(school_id, id)` foreign keys.
- `app/services/` holds the business logic. Notification code lives in the `notification_*`, `email_*`, `ses_*` and `bulk_email_*` modules.
- `app/db/migrations/NNN_*.py` holds numbered, additive migrations. They are run by `python -m app.db.run_migrations` under a separate migration role (`MIGRATION_DATABASE_URL`).
- `app/db/session.py` and `app/db/principal_sessions.py` handle tenant isolation. Legacy mode sets the `app.current_school_id` and `app.bypass_rls` GUCs. 02E principal routing (`DATABASE_PRINCIPAL_ROUTING=1`) uses one PostgreSQL login per school and per purpose (`school`, `worker`, `login`, `platform_login`, `platform`, `token`).
- `app/workers/` holds the Celery worker and Beat. The existing tasks run in simulation only.

## Hard rules

- Never commit, push or trigger CI without an explicit instruction. No GitHub Actions workflows exist. Any workflow must finish in under 3 minutes.
- Never hardcode or print secrets. `.env` files are gitignored, and AWS credentials come from the environment or the AWS profile.
- No destructive database operations. Migrations are additive and idempotent.
- Preserve uncommitted work. Never reset or discard it.
- Never send real email without go-live authorization.
- Every new tenant table needs forced RLS, the immutable-school trigger and composite school foreign keys. Cross-school lookups go through narrow `SECURITY DEFINER` functions.

## Testing

- Tests need a disposable PostgreSQL. Set `TEST_POSTGRES_ADMIN_URL`, for example a `postgres:17` Docker container. The fixture `rem_pg_env` in `backend/tests/test_verification_reminders_and_eligibility.py` creates a marked synthetic database with separate migration and runtime roles.
- Run only the targeted tests: `cd backend && .venv/Scripts/python -m pytest tests/<file> -q`. Do not run the full suite unless asked.
