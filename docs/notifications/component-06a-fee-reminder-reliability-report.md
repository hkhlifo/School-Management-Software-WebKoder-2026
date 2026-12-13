# 06A · Fee reminder reliability

[Implementation plan](component-06a-fee-reminder-reliability-plan.md)

The manual batch scans overdue fee ledgers within one school in stable 100-row pages. Each candidate is rechecked under a ledger row lock before a reminder is recorded. Fully paid or future-due ledgers are excluded from the batch. The staff-triggered single route still supports an upcoming due date when a balance remains.

Single and batch requests share the reminder logic and deduplicate against the ledger's existing SMS records for the school-local date. A single-request replay returns the existing record. Missing and invalid contact numbers and restricted primary guardians are skipped in the batch. Fee reminders use the registered primary contact or an eligible primary guardian phone.

The fee screens report simulated SMS records and the number skipped. New fee reminder logs use `SIMULATED`. Historical log statuses and the existing routes remain available. This component uses the ledger due date and does not introduce installment scheduling, a new transport or new migrations.

## Local verification

Eight tests passed on disposable PostgreSQL, including the two fee reminder HTTP routes under concurrent requests. The run exercised 102 overdue rows across two pages, missing and restricted contacts, school isolation, fully paid ledgers, and a balance updated before a new reminder. Attendance and guardian recipient regressions passed in the same run. The ERP frontend TypeScript check passed.

From `backend`, run `python -m pytest -q tests/test_fee_reminder_reliability.py tests/test_attendance_finalization_and_absences.py tests/test_notification_recipient_resolver.py` against a disposable `TEST_POSTGRES_ADMIN_URL`. From `frontend`, run `node node_modules/typescript/bin/tsc --noEmit --incremental false`.

The pending finance browser flow and production-like role checks are in the [final verification checklist](../final-verification-checklist.md). Automatic scheduling remains a separate 06B component.
