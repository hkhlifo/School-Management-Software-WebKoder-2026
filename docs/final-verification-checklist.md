# Final module verification checklist

**Updated 10 December 2026 · Coverage through 09**

This document tracks checks still pending for the final QA pass. Use the [pre-SES manual QA runbook](pre-ses-manual-qa-runbook.md) for step-by-step panel, workflow and recording instructions. In the final pass, rerun each implemented module's automated suite against the same release candidate, then execute the pending checks in dependency order. Record the revision, environment, fixture accounts, result and evidence for each check. Use synthetic school and guardian data in staging and omit credentials, tokens and personal information from evidence.

## Baseline already verified

| Area | Recorded evidence |
| --- | --- |
| Application audit fixes | 48 ERP backend and 7 standalone backend tests passed offline. Both frontend TypeScript checks passed. Chromium static previews confirmed the soft-white dashboard with dark OS preference. |
| 04A and 04B | Outbox lease recovery and held outcomes were exercised using controlled database state. Two real Celery workers and Beat processed reminder pages and recovered interrupted bulk jobs for two synthetic schools on disposable PostgreSQL and Redis. |
| 05A and 05B | 39 backend regression tests passed on disposable PostgreSQL and Redis. The ERP TypeScript check passed. Tests covered save and finalize races, proxy compatibility, rollback, eligibility, duplicate prevention and parent alert retrieval. |
| 06A | Eight backend tests passed on disposable PostgreSQL, including the manual reminder routes, a batch over 100 ledgers, duplicate suppression and contact checks. The ERP TypeScript check passed. |
| 06B | 29 backend tests passed on disposable PostgreSQL and Redis. The run checked monthly scan continuation, manual overlap, school flags and real Beat and worker execution. |
| 07A | Six backend tests passed on disposable PostgreSQL, covering exact posting, concurrent capture replay, POS change and family checkout rollback. ERP TypeScript passed. |
| 07B | 32 backend tests passed on disposable PostgreSQL and Redis. Checks covered payment rollback, repeat delivery, parent and receipt access, and regression of Beat and the workers. ERP TypeScript passed. |

## 1. Database roles, Redis and ingress

- [ ] **02E migration and role cutover.** Apply the numbered migrations to a representative historical staging schema. Verify restricted API, login, worker, platform, token and bridge credentials, role grants and RLS. Check school A/B reads and writes, cross-school references, credential rotation and connection reuse through the configured pooler. Run `tests/test_database_principals.py` and `tests/test_database_runtime_security.py` from `backend` with an isolated `TEST_POSTGRES_ADMIN_URL`.
- [ ] **Ingress and sessions.** Verify production-like TLS headers, HSTS, cookie issuance and expiry, allowed origins and ERP API rewrites. Confirm that verification URLs and tokens are excluded from edge, application, tracing and error logs. Follow the synthetic canary procedure in the [02E staging runbook](notifications/02e-staging-cutover.md).
- [ ] **Shared throttling.** Run `backend/tests/test_security_suite_fakeredis.py` with Lua support and the dedicated TCP Redis fixture. Verify counters and lockouts across multiple API workers, including the configured outage behavior. Exercise Turnstile with staging configuration and verify success, timeout and rejected-challenge feedback.

## 2. Super Admin and portal workflows

- [ ] **Super Admin browser and account.** Run `python frontend/tests/test_super_admin_browser.py` with the documented synthetic frontend settings. Then check the canonical ERP owner sign-in using a staging account, session persistence and sign-out. Verify the port 3001 redirects and old tenants, plans and audit links. Confirm the authenticated dashboard stays soft-white when the browser emulates a dark OS setting.
- [ ] **Super Admin actions.** Exercise school onboarding, credential handover and reset, status transitions, plans, invoices, renewals and audit entries in the ERP console. Verify the provisioned school admin can sign in and complete the first-login password change.
- [ ] **Archive and recovery.** Run SA-09 in the [manual QA guide](pre-ses-manual-qa-runbook.md) with disposable schools. Verify both billing entry points, concurrent restore and purge, production backup directory permissions, export recovery and audit preservation. Exercise archived and purged bridge-linked fixtures against a separate standalone test store and verify replay cannot recreate or reactivate the school.
- [ ] **Branding and verification links.** Run `python frontend/tests/test_school_login_link_browser.py`. Verify the selected school takes precedence over remembered branding, the public branding response exposes only its allowed fields, and valid verification links reach the correct school flow.
- [ ] **School admin.** Check sign-in, navigation, student and staff records, academic structure, class allocations, grading scales, fees and POS, and the email verification dashboard with browser-to-database checks.
- [ ] **Teacher.** Check sign-in and sign-out, roster, timetable, assignments, marks and attendance. Confirm sign-out clears the browser session and server errors are visible. Use section 5 for the finalization and absence alert flow.
- [ ] **Student.** Check sign-in, assignments and attachments, attendance telemetry, results, fees, syllabus, timetable and queries. Confirm records and files stay within the student's scope.
- [ ] **Parent.** Check sign-in, child selection, assignment, attendance, fees, results, syllabus, timetable and communications. Verify guardian access after switching children and after a link or permission is revoked.
- [ ] **Principal.** Check the directory, teacher allocation, subject assignments, attendance, leave, performance and timetable using representative allowed and denied operations.

## 3. Standalone bridge compatibility

- [ ] Run `tests/test_erp_bridge_sync.py` and `tests/test_e2e_super_admin_to_erp_login.py` from `super_admin/backend`. Configure distinct, migrated, disposable `DATABASE_URL` and `ERP_DATABASE_URL` database names ending in `_test`. Verify initial provisioning, baseline academic data, branding and school-admin sign-in through ERP.
- [ ] Reconcile school, tenant, credential and ledger records after a controlled partial commit. The cross-database consistency finding remains open. Record the resulting state and verify recovery after the recovery behavior is implemented.

## 4. Notifications 02D through 04B

- [ ] **02D browser checks.** Cover admission and bulk invitations, the school admin verification dashboard, parent confirmation and the resulting verification status. Check expired or invalid links and ensure the UI reports each outcome.
- [ ] **04A and 04B with staging roles.** Recheck eligibility, suppression, quota resets, pending work and held outcomes using the actual staged grants and worker configuration. Existing disposable outbox, pagination and bulk recovery results are the regression baseline.
- [ ] **04B broker restart.** Restart the dedicated test Redis broker during processing. Verify worker reconnect and later discovery of committed due work with no duplicate deliveries.
- [ ] **04B forced worker loss.** Terminate a test worker before and after the durable submission marker in separate scenarios. Verify expired leases recover eligible work, ambiguous attempts remain held and no automatic resend occurs.
- [ ] **Provider verification when implemented.** Add provider delivery, callback and reconciliation checks when Component 03 is built. SES delivery is deferred work.

## 5. Attendance 05A and 05B browser flow

- [ ] **05A teacher UI.** As the assigned teacher, save a register containing present, absent, late and excused statuses. Correct one absence before finalizing. Verify the button reflects saved changes, a stale register reports a conflict, and a finalized register stays read-only after reload. Confirm both save endpoints reject later edits.
- [ ] **05B teacher-to-parent UI.** Process the finalized events with the isolated 04B worker. Open Parent Attendance as an eligible guardian and confirm exactly one in-app alert for the finalized absence. Verify the corrected absence, non-absence statuses and repeated finalization produce no extra alerts.
- [ ] **05B guardian access.** Sign in as an unrelated, opted-out or restricted guardian. Verify the absence alert is hidden. Revoke attendance permission after an eligible guardian receives an alert and verify that it is no longer returned on reload.
- [ ] **05B operational scheduling.** Verify the attendance event and recipient-scoped delivery under the representative worker configuration after the 02E gate closes.

## 6. Fee reminders 06A

- [ ] **Finance browser workflow.** From Fee Schedules and Fee Structures, simulate single reminders and run the overdue batch. Check the recorded/skipped counts, the simulated history status, repeat-click feedback and missing-contact feedback. Verify future-due and paid ledgers are excluded from the batch.
- [ ] **Staging grants and school timezone.** Check school-scoped finance access with two representative schools and the staged database grants. Verify the day boundary uses the school's configured timezone and that reminder record visibility respects school scope. Use [the 06A report](notifications/component-06a-fee-reminder-reliability-report.md) for the disposable regression setup.

## 7. Automatic fee reminders 06B

- [ ] **Representative scheduled run.** After 02E staging verification, verify worker grants, configured school timezones, due-date cutoffs and school fee/SMS switches. Review the only eligible simulated records in the school-scoped finance history. See the [06B report](notifications/component-06b-automatic-fee-reminders-report.md).
- [ ] **Process and broker recovery.** Restart the dedicated test broker and interrupt an automatic fee scan after a page commits. Verify later ticks resume from the PostgreSQL checkpoint, completed cycles remain closed and existing manual reminders are deduplicated.

## 8. Payment workflow reliability 07A

- [ ] **Finance browser workflows.** Verify admin collection, POS denominations and change, cashier drawer totals, ledger balances and receipts. Confirm student and parent payment screens communicate checkout availability and show existing receipts.
- [ ] **Provider staging.** Once a real provider is integrated, verify order and capture binding, cancellation, duplicate and delayed callbacks, family allocation and exact receipt reconciliation using sandbox credentials. Confirm a rejected or unpaid capture leaves ledger and receipt state unchanged.
- [ ] **Lost responses and cash retries.** After a durable client retry key is implemented, verify that repeated admin and POS submissions after a lost response return the original result and leave one payment, receipt and drawer posting. Verify legitimate second instalments still post independently.
- [ ] **Representative grants and concurrency.** Under the staged roles, exercise finance writes across two schools, receipt access, concurrent captures for different ledgers, drawer open/close races and failed family checkout recovery. See the [07A report](notifications/component-07a-payment-workflow-reliability-report.md).

## 9. Payment confirmations 07B

- [ ] **Finance-to-parent browser flow.** Record a staff or POS payment in staging. After the worker consumes the event, confirm the eligible guardian sees the amount and receipt link on Parent Fees and can open the correct receipt. Check family checkout produces one confirmation per committed receipt when provider staging is available.
- [ ] **Settings and staged grants.** Use two schools and representative guardian roles to check no receipt or confirmation leaks across accounts. Disable school confirmation settings or opt the guardian out, then revoke fee access after delivery and verify visibility through the browser.
- [ ] **Worker recovery.** Under staged worker grants, interrupt a payment confirmation batch and verify resumed processing creates no duplicate guardian confirmations. Follow the [07B report](notifications/component-07b-payment-confirmation-report.md).

## 10. Firebase Push 08

- [ ] **Migration and role isolation.** Apply migration 020 in disposable PostgreSQL and verify the registry rejects access without a matching school scope or the simulation database marker. Check repeated enrollment, token conflict across accounts and schools, cross-account revocation, and new registration after revocation.
- [ ] **Attendance and payment workflow.** With 04B and push simulation enabled in two schools, process newly finalized absences and committed receipts. Verify one simulation intent per opted-in device and notification, no intents for earlier in-app history or when disabled, correct school scope, and no duplicates after retry or worker loss.
- [ ] **Eligibility changes.** Revoke the device or guardian access after enqueue and before processing. Exercise school event settings, in-app opt-out and push opt-out. Verify affected intents are cancelled while the existing in-app feeds retain their own visibility rules.
- [ ] **Browser and devices after SDK integration.** Check explicit opt-in, denial, foreground and background delivery, browser restart, token rotation, opt-out and logout on a shared device. Verify stale devices cannot receive later alerts and payloads and logs contain no personal details.
- [ ] **Firebase staging after integration and 02E verification.** Use a dedicated Firebase project and staged worker grants. Verify credentials, VAPID, validation-only requests, real delivery to approved test devices, invalid token cleanup, bounded retries and ambiguous outcomes. Confirm a successful validation is recorded separately from a delivered message.

## 11. Communication Dashboard 09

- [ ] **School-admin browser flow.** Open Communications from the desktop and mobile admin navigation. Verify loading, refresh, empty and error states. Change event and status filters in quick succession and confirm the workflow table follows the current selection. Check the email verification and fee links.
- [ ] **Two-school data and grants.** With representative PostgreSQL grants and RLS, seed distinct workflows and attempts for two schools in an isolated environment. Verify that each school admin sees only their own counts and history. Exercise signed-out, expired-session, parent, teacher, principal and platform-admin requests against the direct endpoint, and verify that request parameters cannot switch schools.
- [ ] **Workflow and delivery evidence.** Reconcile pending, processing, held and failed counts with the worker records. Include tied timestamps, more than 20 records, and combined filters to confirm ordering and list limits. Check that processed in-app workflows, completed fee scans and push simulations are displayed as workflow records. Verify that simulated, real and legacy delivery attempts retain their provenance and that no recipient, message, token or provider payload crosses the API boundary.
- [ ] **Representative query volume.** Check response time and query plans using staging-like school history. Verify that browsing and refreshing the dashboard causes no queue transitions or outbound calls.

## 12. Amazon SES 03A adapter

- [ ] **Simulator send after approval.** In the approved account and region, with 02E closed and a scoped send role, submit one message to the SES mailbox simulator. Confirm the adapter records the real message ID, TLS works, and real AWS error bodies map to the same statuses as the stubs. Follow the [03A report](notifications/component-03a-ses-adapter-report.md).
- [ ] **Readiness against the real account.** Run the read-only readiness check. Confirm the account matches, and record sandbox or production access, sending enablement and quota.
- [ ] **03B sender onboarding after approval.** With 02E closed, register one pilot school domain in the approved account. Publish the returned DKIM and ownership TXT records, sync with an approved DNS resolver and confirm VERIFIED. Check that a second school cannot claim the domain or a subdomain, that revocation stops the sender, and that no cloud resource is deleted. Follow the [03B report](notifications/component-03b-ses-sender-management-report.md).
- [ ] **03C staged dispatch.** With worker wiring and staged grants approved, send one invitation through the outbox for the pilot school to the SES mailbox simulator. Confirm REAL provenance, the stored message ID, no token in logs or rows, and that revoking the sender mid-batch stops further submissions. Follow the [03C report](notifications/component-03c-ses-outbox-dispatch-report.md).

## Final test record

| Module | Revision and environment | Status | Evidence or blocker |
| --- | --- | --- | --- |
| Add one row per implemented module at final QA | | Pending | |

## Source reports

[Application audit](school-management-audit.md) · [Super Admin reconciliation](super-admin-panel-reconciliation.md) · [Notification tracker](notifications/implementation-tracker.md) · [04B report](notifications/04b-worker-scheduler-implementation-report.md) · [05A and 05B report](notifications/components-05a-05b-attendance-report.md)
