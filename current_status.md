# Current status

Last updated: 28 December 2026. Update this file at the end of each work session.

## Repository

- Branch `main` tracks `origin` (`hkhlifo/School-Management-Software-WebKoder-2026`). `upstream` is `webkoder2026-del/school-management-sofftware`.
- Component 03 work and the later fixes are on `feature/component-03-ses`, pushed to `origin`. [PR #1](https://github.com/hkhlifo/School-Management-Software-WebKoder-2026/pull/1) in the fork targets `main` and is open.
- The later fixes are listed under "Changes after `8f2ec31`".
- [PR #1](https://github.com/webkoder2026-del/school-management-sofftware/pull/1) in `upstream` targets `main` from the branch `component-03-ses-email`. Commits on `feature/component-03-ses` reach it only when that branch is updated too.
- Work on feature branches and commit after each major change, but only with explicit approval.
- No CI/CD workflows exist. `backend/scripts/start_prod.sh` runs the migrations, the bootstrap and Uvicorn. `backend/scripts/start_ses_worker.sh` runs the SES worker.

## Component status

The detailed tracker is [docs/notifications/implementation-tracker.md](docs/notifications/implementation-tracker.md).

| Component | State |
| --- | --- |
| ERP core: academics, fees, POS, portals, multi-tenancy (migrations 001–012) | Implemented |
| 02A–02D notification database, recipients, email verification, bulk invitations, reminders, dashboard | Implemented and verified |
| 02E database security (migration 019 principal-per-school) | Implemented locally. Staging validation, credential rotation and proxy log checks are open |
| 04A/04B outbox processor and worker | Verified in simulation |
| 05–09 attendance, fee reminders, payments, push, communications dashboard | Simulation or first slice |
| 03 Amazon SES | Code complete. AWS provisioned. SES production access denied. Live sending off |
| 10 Integration and security testing | Not started |

## Component 03 SES

- 03A–03C: SES v2 adapter, per-school tenant and domain registration (migration 022), and outbox dispatch with sender readiness checks.
- 03D: SNS signature v2 verification, `ses_event_receipts` (migration 023), event reconciliation, webhook `POST /api/v1/providers/ses/events` and SQS intake.
- 03E: live worker `python -m app.workers.ses_dispatch`, From display names, HTML bodies, live DNS ownership checks, the `/communications/email-senders` admin page, and release of stale uncertain sends after 6 hours with proof that events were arriving.
- The direct `POST /email-verification/challenges` endpoint queues through the outbox when `SES_ENABLED=1`. It never sends inside the request.
- Dependencies: `cryptography==51.0.1` and `dnspython==2.9.2`.

### Sending safeguards

Real email needs all of these at once:

1. `SES_LIVE_SENDING=1`. It is `0` now. Only the dispatch worker builds the SES adapter, and it is the only code path that calls `SendEmail`.
2. `SES_DISPATCH_SCHOOLS` lists the school. It is empty now.
3. In production, 02E routing (`DATABASE_PRINCIPAL_ROUTING=1`).
4. Each pass, the SES account check: expected account, sending enabled, production access (or `SES_ALLOW_SANDBOX=1` for verified test recipients), and unused 24-hour quota. A pass never claims more messages than the remaining quota.
5. Per message: a verified sender (SES identity, DKIM, ownership TXT, tenant association, tenant enabled) and no suppression, rechecked just before the send.

With live sending off, the outbox only runs against a marked disposable simulation database.

### Failure handling

- Throttling and account-level SES errors (`SendingPausedException`, `AccountSuspendedException`, `AccessDeniedException`, `NotFoundException`, `MailFromDomainNotVerifiedException`) are retried later. The school's pass stops after the first one, so the rest of the batch stays queued. SES returned a definite rejection, so a retry cannot duplicate a send.
- `MessageRejected` and `BadRequestException` fail the message. A lost response is held as unknown and never resent.
- Permanent bounces and complaints suppress the address for that school and cancel its reminders. Transient bounces mark the attempt failed. Events are deduplicated by SNS message ID and matched to one school through `ses_event_resolve_attempt`, then checked against the stored sender, recipient and configuration set.
- The SES account suppression list (bounce, complaint) is also on in the configuration set.

## AWS (us-east-1)

- Admin profile `vasii` (SSO, expires often: run `aws sso login --profile vasii`). Do not use the `default` profile.
- Resources, checked 23 December 2026 and matching `backend/.env`:
  - configuration set `webkoder-notifications`: TLS required, reputation metrics on, suppression for bounce and complaint
  - SNS topic `webkoder-ses-events` (signature v2), subscribed by SQS with raw delivery off
  - event destination `webkoder-sns` for send, reject, bounce, complaint, delivery, delay and rendering failure
  - SQS `webkoder-ses-events` (encrypted, 5 receives then DLQ) and DLQ `webkoder-ses-events-dlq`
  - IAM user `webkoder-ses-app` with three inline policies and one active key
- `webkoder.in` is a verified SES domain identity with DKIM. Its default configuration set is `my-first-configuration-set`; the app always names `webkoder-notifications`.
- No SES tenants exist yet. They are created when a school registers a sender.
- Not yet created: CloudWatch alarms. Run with approval: `python -m app.cli.provision_ses_infrastructure --profile vasii --region us-east-1 --account <id> --alarms [--alarm-email <address>]` from `backend/`. It adds bounce rate ≥ 5%, complaint rate ≥ 0.1% and any DLQ message alarms, plus topic `webkoder-ses-alarms`. Everything else it touches is idempotent.

### SES production access

- 28 December 2026: `ProductionAccessEnabled` is false and the review status is still `DENIED` under case `179804760600158`. The case shows Resolved in Support Center, which means closed, not approved.
- Quota: 200 messages per 24 hours, 1 per second, verified recipients only. Sending enabled, enforcement `HEALTHY`.
- The case reply can only be read in the console. The Support API needs a paid support plan.
- Once approved, the worker detects it on its next pass. No code change is needed.

## Database

- `backend/.env` points to `127.0.0.1:5433/sms_db`. That database does not exist on this machine.
- Intended target (per `backend/.env.example`): Supabase. Runtime role `sms_app_runtime` through the transaction pooler (6543). Migration role `sms_migrator` through the session pooler (5432).
- The engines turn off asyncpg prepared statement caching on a transaction pooler (`DATABASE_TRANSACTION_POOLER=auto` detects Supabase 6543).
- Migrations 022 and 023 need 010, 013 and 018 first. The runner applies pending migrations in order. `sms_migrator` must own the public tables, and `sms_app_runtime` must exist so the grants apply.
- Read-only check before migrating: `python -m app.cli.migration_preflight` from `backend/`.
- Applied on the target: unknown. Not applied by any agent.

## DNS

- `_dmarc.webkoder.in` (GoDaddy) still has two DMARC records, so receivers ignore both. Delete `v=DMARC1; p=none;` and keep `v=DMARC1; p=quarantine; adkim=r; aspf=r; rua=mailto:dmarc_rua@onsecureserver.net;`. SES DKIM for `webkoder.in` is aligned, so SES mail passes.
- Each school publishes one ownership TXT (`_webkoder-ses.<domain>`) and three DKIM CNAME records shown on its sender page before its sender is ready.

## Security

- No `.env` file or credential is tracked or in Git history (all commits scanned 27 December 2026). `.gitignore` covers `.env`, keys, `.aws/` and `.claude/settings.local.json`.
- The repository sits inside a OneDrive-redirected Desktop folder. Keep it out of cloud sync, or move it, so `backend/.env` is never uploaded.
- Routed (02E) school and worker sessions set the school context, so sender registration works under `DATABASE_PRINCIPAL_ROUTING=1`. School logins need `EXECUTE` on `ses_identity_claim_conflicts(text)`.

## Changes after `8f2ec31`

- `backend/app/api/v1/super_admin/tenants.py`: in-app school onboarding failed with a 500 on databases without the old `schools` columns (`board`, `city`, `address`, `phone`, `email`, `affiliation_no`). It now writes only the columns that exist, and sets `effective_from` on the admission number format.
- `backend/app/api/v1/principal/timetable.py`: the section timetable failed in any school with no bell schedule. It now creates the default one.
- `backend/app/services/student_lifecycle.py`: `GET /students/{id}` failed for any student with a guardian.
- `backend/app/api/v1/teacher/routes.py`: `POST /teacher/homework` failed because its audit entry had no homework ID. Not retested since the fix. The teacher screen uses `/teacher/assignments`, which works.
- `backend/app/db/session.py`: every API session now commits before the reply is sent. Before this, the next request could miss a record that was just created, and a failed save still returned success. New `backend/tests/test_session_commit_order.py`.
- New `backend/tests/test_tenant_onboarding_schema.py`: onboarding with and without the old columns.
- New `backend/tests/test_new_school_first_use.py`: the first timetable view and student details.
- New `backend/tests/conftest.py`: tests no longer pick up `TRUST_CLOUDFLARE`, `SES_ENABLED` and `SES_LIVE_SENDING` from a developer's `backend/.env`.
- `super_admin/backend/tests/test_erp_sync_schools_schema.py`: the fake session was missing `scalar`, so two tests failed.
- The `next-env.d.ts` files change on every Next.js build. Leave them out of commits.

## Parent logins

- Where: the admin Students page. Open a student, then "Parents & Portal Logins". Actions: create login, reset password, remove access, add another parent.
- The login ID is an email or a phone number. The password is shown once and must be changed at first sign-in. No email is sent, so the school hands it over.
- One parent account covers all of the parent's children in a school. Removing access to the last child closes the account.
- API: `POST /api/v1/students/{id}/parent-logins`, `POST .../{relationship_id}/reset-password` and `DELETE .../{relationship_id}`, for principals and admins. Code in `backend/app/services/parent_login.py`, tests in `backend/tests/test_parent_login.py`. No migration is needed.
- Fixed on the way, because no parent could sign in before:
  - The attendance, homework, syllabus and fees pages crashed for every parent.
  - The family fee view returned a 500.
  - A saved child from another account caused a sign-in loop.
  - A fee record with no breakdown was split into three invented terms with fixed dates, which showed false overdue notices to parents and students. Both now see the real amount and due date. Test: `backend/tests/test_fee_ledger_without_breakdown.py` (no database needed).
  - The admission form dropped the guardian's phone number. It now saves the phone and email.

## Verification (28 December 2026)

- Locally tested without a database: SES adapter, error mapping, pass halting, account and quota gate, alarm definitions and pooler options (57 tests).
- Locally tested on disposable PostgreSQL 17, 28 December 2026: migrations 001–023 through the real runner with a separate migration role, 02E principals, runtime role security, outbox dispatch including the account-pause case, sender management and SES events (53 tests passed).
- `migration_preflight` run against a reachable empty PostgreSQL 17: it reported pending migrations and flagged a shared superuser role and a missing `sms_app_runtime`.
- Verified against real AWS (read-only): account state, quota, identities, configuration set, event destination, SNS, SQS, IAM and `.env` match.
- Verified against the target database: nothing. It is not reachable.
- Whole project on the laptop, with test databases and email off:
  - full backend suite: 253 passed, 2 skipped. It ran before the timetable, student details, homework and save-order fixes.
  - super admin backend: 9 passed. Both web apps build.
  - live check of all four servers: 25 of 25
  - 136 readable API endpoints returned 200 across all six roles, with no server errors
- Parent logins: 3 end-to-end API tests passed. In a real browser: create login, sign in, forced password change, remove access and add by phone all worked, and all 8 parent pages opened. The student fee fix was tested through its API code and a type check, not in a browser. The full backend suite was not rerun after this work.
- Not tested: the other roles' screens in a real browser, file storage, push notifications, online payments and real email.

## Known gaps

- Parent logins are created one at a time. There is no bulk creation, and the panel is only on the admin Students page.
- The parent fee API still returns a Section 80C figure that is a fixed 75% of any payment. The parent page no longer shows it.
- The banner on the student queries and results pages is white text on white (`bg-linear-to-r` is Tailwind 4 syntax; the project uses 3.4).
- A new database cannot be built from the migrations alone. Migration 001 needs existing tables, and none creates `cashier_sessions` or `pos_cash_transactions`.
- `backend/app/services/admission_number.py` leaves out `effective_from`. It fails only for a school with no number format, on a database where that column has no default.
- `frontend` uses Next.js 16.4.4, which has 7 moderate security advisories.

## Production activation steps

1. AWS approves SES production access. Confirm `ProductionAccessEnabled` is true.
2. Fix the DMARC record.
3. Put the target `DATABASE_URL` and `MIGRATION_DATABASE_URL` in `backend/.env` (or the deployment secret store). Run `python -m app.cli.migration_preflight` until it passes.
4. With approval, run `python -m app.db.run_migrations` against the target.
5. With approval, create the CloudWatch alarms.
6. Complete 02E staging and enable `DATABASE_PRINCIPAL_ROUTING=1` in production.
7. Each school registers its sender and publishes its DNS records until the sender shows verified.
8. Deploy the API and `backend/scripts/start_ses_worker.sh` with HTTPS.
9. With explicit authorization, set `SES_DISPATCH_SCHOOLS` and `SES_LIVE_SENDING=1`, starting with one school.
