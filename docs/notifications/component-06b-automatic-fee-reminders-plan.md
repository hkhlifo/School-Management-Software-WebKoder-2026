# 06B · Automatic fee reminders

## Scope

Extend the isolated 04B worker to run the 06A overdue-ledger simulation automatically. Use a monthly school-local cycle to match the existing monthly reminder workflow. The initial cycle starts on day 1, configurable from day 1 to 28. Beat polls every five minutes by default. A missed tick can catch up within the same month. Selection uses each ledger's due date and a positive outstanding balance.

## Implementation

1. Add a separate, default-off worker switch for fee reminders. Require the existing 04B simulation database and school registry checks, plus the school's fee reminder and SMS switches.
2. Extract the 06A overdue scan page for reuse by both manual runs and the worker. Verify the latest balance and contact under the existing ledger lock and preserve same-day deduplication with manual reminders.
3. Use one outbox event per school and month as the durable scan checkpoint. Each worker tick processes at most one page. Serialize competing ticks, then commit reminder logs and the updated cursor together. A retry resumes from the last committed cursor. An unfinished earlier cycle expires when the next cycle starts.
4. Verify disabled schedules, school-local cycle dates, missed ticks, bounded progress, partial rollback, tenant isolation, concurrent ticks and real Beat to worker delivery on disposable infrastructure. Add pending deployment checks to the final QA checklist.

Scheduled delivery remains a simulation under the existing 02E operational gate. Upcoming installment campaigns, external transport and payment workflow changes have separate scope.
