# 06B · Automatic fee reminders

[Implementation plan](component-06b-automatic-fee-reminders-plan.md)

06B adds an opt-in Celery task to the 04B simulation worker. It processes one bounded page of a school's monthly overdue fee scan per tick. The monthly cutoff is the configured day in the school's timezone. A ledger must be overdue before that cutoff and still have a positive balance when locked. Staff-triggered reminders use the same recipient checks and same-day deduplication.

Each school and month has one PostgreSQL outbox checkpoint. Reminder history and the cursor commit together. A failed or missed tick can be retried. A completed cycle stays closed and an unfinished older cycle is marked expired when a new one begins. The checkpoint contains the cutoff date and ledger cursor. Existing email verification and attendance workers continue to consume their own event types.

## Isolated startup

Use the [04B startup guide](04b-worker-scheduler-implementation-report.md) for the disposable database, restricted runtime role, Redis broker and worker commands. Set these additional variables in both the worker and Beat environments.

```bash
export NOTIFICATION_FEE_REMINDERS_ENABLED=1
export NOTIFICATION_FEE_REMINDER_DAY=1
export NOTIFICATION_FEE_REMINDERS_INTERVAL_SECONDS=300
```

The day and interval are optional overrides. Day accepts 1 to 28. The worker uses `NOTIFICATION_WORKER_BATCH_SIZE` for the page size. Each enrolled synthetic school also needs its `fee_reminders_enabled` and `sms_enabled` settings enabled and an active tenant. Reminder history uses `SIMULATED`.

## Verification

The final run passed 29 tests on disposable PostgreSQL and Redis. It exercised disabled scheduling, the school-local cutoff, page rollback and resume, same-day deduplication with manual reminders, expired and completed cycles, and delivery from real Beat to two worker processes. The existing email outbox and attendance alert regressions passed in the same run.

Run `python -m pytest -q tests/test_automatic_fee_reminders.py tests/test_fee_reminder_reliability.py tests/test_notification_scheduler.py tests/test_notification_outbox_processing.py tests/test_attendance_finalization_and_absences.py` from `backend`. Set `TEST_POSTGRES_ADMIN_URL` and `NOTIFICATION_04B_TEST_BROKER_URL` to disposable PostgreSQL and Redis fixtures for the integration runs.

Operational rollout remains behind [02E staging verification](02e-staging-cutover.md). The [final QA checklist](../final-verification-checklist.md) tracks deployment, scheduler recovery and finance browser checks.
