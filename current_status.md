# Current status

Last updated: 22 December 2026. Update this file at the end of each work session.

## Repository

- Branch `main` tracks `origin` (`hkhlifo/School-Management-Software-WebKoder-2026`). `upstream` is `webkoder2026-del/school-management-sofftware`.
- Component 03 work is committed on the local branch `feature/component-03-ses`. It is not pushed. Merge it into `main` when ready.
- Work on feature branches and commit after each major change.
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
| 03 Amazon SES | Code complete and AWS provisioned. Live sending off |
| 10 Integration and security testing | Not started |

## Component 03 SES

- 03A–03C: SES v2 adapter, per-school tenant and domain registration (migration 022), and outbox dispatch with readiness gates.
- 03D: SNS signature v2 verification, `ses_event_receipts` (migration 023), event reconciliation, webhook `POST /api/v1/providers/ses/events` and SQS intake.
- 03E:
  - Live worker `python -m app.workers.ses_dispatch`, gated by `SES_LIVE_SENDING=1`. Production also requires 02E routing.
  - From display names, HTML bodies, live DNS ownership checks and the `/communications/email-senders` admin page.
  - Stale uncertain sends are released after 6 hours, but only with proof that SES events were arriving.
- The direct `POST /email-verification/challenges` endpoint queues through the outbox when `SES_ENABLED=1`. It never sends inside the request.
- New dependencies: `cryptography==51.0.1` and `dnspython==2.9.2`.

## AWS (us-east-1)

- Provisioned with the `vasii` profile (assumed role). Do not use the `default` profile.
- Resources:
  - configuration set `webkoder-notifications`
  - SNS topic `webkoder-ses-events`
  - event destination `webkoder-sns`
  - SQS `webkoder-ses-events` with DLQ `webkoder-ses-events-dlq`
  - IAM user `webkoder-ses-app` with three inline policies
- App keys and SES settings are in `backend/.env` (gitignored, owner-only ACL). `SES_LIVE_SENDING=0`.
- Verified: the app user is limited to its own actions, and a real SNS message through SQS passed signature verification.
- Re-run provisioning (idempotent): `python -m app.cli.provision_ses_infrastructure --profile vasii --region us-east-1 --account <id> --write-env .env` from `backend/`.

## Known blockers

- SES is in sandbox: 200 emails per day, verified recipients only. Production access needs an AWS request by the account owner.
- Each school must publish its ownership TXT and DKIM records before its sender is ready.
- Migrations 022 and 023 must run on the target database with the migration role. `backend/.env` has no `MIGRATION_DATABASE_URL`.
- 02E staging closure is outstanding.
- No public HTTPS deployment yet. The SQS intake covers events, so the webhook is optional.
- Go-live needs explicit authorization: set `SES_LIVE_SENDING=1` and `SES_DISPATCH_SCHOOLS`.
