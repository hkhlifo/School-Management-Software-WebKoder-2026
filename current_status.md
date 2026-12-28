# Current status

Last updated: 28 December 2026. Update this file at the end of each work session.

## Repository

- Branch `main` tracks `origin` (`hkhlifo/School-Management-Software-WebKoder-2026`). `upstream` is `webkoder2026-del/school-management-sofftware`.
- Component 03 work is on the local branch `feature/component-03-ses`. It is not pushed. Commits up to `0f1732c` hold 03A–03E. The hardening listed under "Uncommitted changes" is not committed yet.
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

## Uncommitted changes

- `principal_sessions.py`: school context on routed sessions; pooler options.
- `runtime_security.py`, `session.py`: transaction pooler options.
- `ses_provider.py`, `email_delivery_provider.py`, `notification_outbox_processor.py`: account-level errors retried, pass halts.
- `ses_dispatch.py`: per-pass account check and daily quota budget.
- `provision_ses_infrastructure.py`: opt-in CloudWatch alarms.
- New `app/cli/migration_preflight.py`.
- Tests: `test_ses_provider.py`, `test_ses_provisioning.py`, `test_ses_outbox_dispatch.py`, `test_database_principals.py`, `test_database_runtime_security.py`.
- `.env.example`, `.gitignore`, this file and the tracker.

## Verification (28 December 2026)

- Locally tested without a database: SES adapter, error mapping, pass halting, account and quota gate, alarm definitions and pooler options (57 tests).
- Locally tested on disposable PostgreSQL 17, 28 December 2026: migrations 001–023 through the real runner with a separate migration role, 02E principals, runtime role security, outbox dispatch including the account-pause case, sender management and SES events (53 tests passed).
- `migration_preflight` run against a reachable empty PostgreSQL 17: it reported pending migrations and flagged a shared superuser role and a missing `sms_app_runtime`.
- Verified against real AWS (read-only): account state, quota, identities, configuration set, event destination, SNS, SQS, IAM and `.env` match.
- Verified against the target database: nothing. It is not reachable.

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
