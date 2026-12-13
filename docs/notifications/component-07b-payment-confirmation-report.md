# 07B · Payment confirmation notifications

[Implementation plan](component-07b-payment-confirmation-plan.md)

The shared 07A payment posting operation queues one `PAYMENT_CONFIRMATION` event per new receipt. The event carries the payment ID and schema version. Payment, receipt, ledger update and event commit together. Staff, POS, student, parent and family checkout all use this path. A family checkout creates one event for each committed receipt.

The 04B worker processes a bounded payment-only batch with row locks. It reloads the payment and uses the existing notification resolver to check the active guardian account, school settings, preferences, notification permission, fee access and payer eligibility. The worker records one in-app confirmation per eligible parent account and completes the outbox event in the same transaction. Missing payments and events without eligible guardians are cancelled. The payment batch commits separately from attendance alerts.

The Parent Fees page has a recent confirmations feed with receipt links. The API filters by recipient and school and rechecks eligibility each time it returns a confirmation. Responses use private, no-store caching.

## Verification

The final run passed 32 tests on disposable PostgreSQL and Redis, including the existing Beat and two-worker suite. Payment regressions covered staff, cash POS, student checkout and family checkout, including rollback and one event per receipt. The confirmation test covered concurrent consumption, committed-event replay, missing payments, guardian isolation, receipt access and revoked fee permissions. The ERP TypeScript check passed.

From `backend`, run `python -m pytest -q tests/test_payment_confirmation_notifications.py tests/test_payment_workflow_reliability.py tests/test_attendance_finalization_and_absences.py tests/test_notification_recipient_resolver.py tests/test_notification_outbox_processing.py tests/test_notification_scheduler.py` with a disposable `TEST_POSTGRES_ADMIN_URL` and `NOTIFICATION_04B_TEST_BROKER_URL`. Run `node node_modules/typescript/bin/tsc --noEmit --incremental false` from `frontend`.

The first release covers in-app delivery. The [final QA checklist](../final-verification-checklist.md) tracks browser receipt verification, staging role checks and live worker recovery. Operational scheduling remains behind [02E](02e-staging-cutover.md).
