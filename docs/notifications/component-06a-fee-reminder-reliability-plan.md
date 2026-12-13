# 06A · Fee reminder reliability

## Scope

Harden the existing admin-triggered single and batch fee reminders. The batch uses the ledger due date, a positive outstanding balance and the school's calendar date. Staff can still request a single reminder for an outstanding ledger before it is overdue. The existing SMS adapter is a simulation. Automatic scheduling belongs to 06B.

## Implementation

1. Replace the batch's capped ledger listing with an ordered keyset scan across overdue school ledgers. Recheck the latest balance and due date under a row lock before recording a reminder. Keep optional academic-year filtering.
2. Share reminder construction and logging between the single and batch routes. Keep the existing registered-contact priority, use school-scoped lookups, reject malformed destinations and skip missing contacts without interrupting the batch. Exclude student mobile as a fee-balance destination.
3. Use the locked ledger and school-local date window to suppress duplicate reminder records across concurrent single and batch requests. Return the existing same-day record on single-request replay. Report why rows were skipped in the batch.
4. Label newly simulated SMS records and the finance interface accordingly. Preserve historical reminder records and route response fields.

## Acceptance checks

Verify overdue selection beyond 100 rows, exclusion of fully paid and future-due ledgers from the batch, missing-contact handling, cross-school isolation, a fresh balance after payment, and duplicate suppression across concurrent requests. Record pending browser and deployment checks in the final verification checklist.
