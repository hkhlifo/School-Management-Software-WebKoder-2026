# Notification implementation tracker

| Component | Status | Dependency or next action |
| --- | --- | --- |
| 01 Codebase audit | IMPLEMENTED | Independent static audit completed |
| 02A Database foundation | IMPLEMENTED | Migration 013 |
| 02B Guardian recipient resolution | IMPLEMENTED | Migration 013 and guardian records |
| 02C Runtime security foundation | IMPLEMENTED | Deployment hardening is tracked under 02E |
| 02D.1 Secure email verification | IMPLEMENTED | Migration 014 and delivery transport |
| 02D.2 Bulk and admission invitations | IMPLEMENTED | Migration 015 |
| 02D.3 Reminders and eligibility | IMPLEMENTED | Migration 016 and future scheduler |
| 02D.3A Bulk verification reliability | VERIFIED | Full backend suite passed in isolated PostgreSQL and Redis |
| 02D.4 Verification dashboard and parent UI | VERIFIED | 81 backend tests passed, frontend build and HTTP smoke passed |
| 02E Database security and deployment prerequisites | BLOCKED | Approved controls implemented locally. [Representative staging verification](02e-staging-cutover.md) remains open |
| 04A Transactional outbox processing | VERIFIED | Verified on isolated synthetic data. Operational use remains gated by 02E. See the [04A report](04a-transactional-outbox-implementation-report.md). |
| 04B Background worker and scheduler | IMPLEMENTED FOR SIMULATION | [04B report and startup guide](04b-worker-scheduler-implementation-report.md). Operational scheduling requires 02E closure. |
| 05A Attendance finalization | VERIFIED IN ISOLATION | Explicit teacher finalization and edit locking. See the [05A and 05B report](components-05a-05b-attendance-report.md). |
| 05B Absence notifications | VERIFIED IN ISOLATION | In-app guardian alerts. Operational scheduling requires 02E closure. See the [05A and 05B report](components-05a-05b-attendance-report.md). |
| 06A Fee reminder reliability | VERIFIED IN ISOLATION | Manual single and batch simulation, school-local deduplication and overdue selection. See the [06A report](component-06a-fee-reminder-reliability-report.md). |
| 06B Automatic fee reminders | VERIFIED IN ISOLATION | Opt-in monthly overdue simulation with bounded PostgreSQL checkpoints. See the [06B report](component-06b-automatic-fee-reminders-report.md). Operational rollout requires 02E closure. |
| 07A Payment workflow reliability | FIRST SLICE VERIFIED | Shared payment posting and synthetic capture checks. Provider integration, cash retry keys and staged QA remain open. See the [07A report](component-07a-payment-workflow-reliability-report.md). |
| 07B Payment confirmation notifications | VERIFIED IN ISOLATION | Transactional in-app guardian confirmations and receipt links. See the [07B report](component-07b-payment-confirmation-report.md). Operational rollout requires 02E closure. |
| 08 Firebase push | SIMULATION FOUNDATION IMPLEMENTED | Parent device enrollment and revocation, attendance and payment push intents, and a validation-only FCM adapter. Browser enrollment, delivery integration and staged QA remain open. See the [08 plan](component-08-firebase-push-plan.md). |
| 09 Communication dashboard | FIRST SLICE IMPLEMENTED | Read-only school admin queue and delivery visibility. Browser, two-school and staged grant checks remain open. See the [09 plan](component-09-communication-dashboard-plan.md). |
| 03 Amazon SES | 03A TO 03E IMPLEMENTED, AWS PROVISIONED, PRODUCTION ACCESS DENIED | 03D: SNS v2 signature verification, migration 023 receipts, webhook `/api/v1/providers/ses/events`, SQS intake, monotonic reconciliation. 03E: live dispatch worker (`app.workers.ses_dispatch`) with a per-pass account, production-access and daily-quota gate, display names, HTML body, stale-uncertainty release, live DNS ownership checks, admin sender page, idempotent AWS provisioning CLI with opt-in alarms. Account-level SES errors are retried and halt the pass. Live sending stays off until SES production access, the target database and 02E close. See [current_status.md](../../current_status.md). |
| 10 Integration and security testing | NOT_STARTED | 03 |

Historical component statuses reflect source inspection. The previous reports describe historical test runs. Current verification results belong in each component report.

## 02D.3A work

- Changed `backend/app/services/bulk_email_verification_service.py` and `backend/tests/test_verification_reminders_and_eligibility.py`.
- Full regression suite: 81 passed, 0 failed, 78 existing deprecation warnings. See [02D.3A report](02d-3a-bulk-verification-reliability.md).
- Scheduler-driven recovery will be wired in 04B.

## 02D.4 work

- Dashboard, parent banner and confirmation UI implemented. Full backend regression, TypeScript, Next.js production build and HTTP smoke checks passed.
- See [02D.4 report](02d-4-verification-dashboard-and-parent-ui.md) for changed files and remaining verification.

## 02E work

- Local changes cover migration roles, runtime ownership checks, definer grants, platform auth compatibility and access-log filtering. Full regression: 83 passed, 0 failed, 78 existing warnings.
- See [02E report](02e-database-security-and-deployment.md) for changed files, test results and deployment dependencies.
