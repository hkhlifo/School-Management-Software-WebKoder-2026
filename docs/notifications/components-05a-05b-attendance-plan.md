# 05A and 05B · Attendance finalization and absence notifications

## 05A · Finalize a daily register

- Keep the teacher save endpoint and compatibility bulk route. Serialize both writes and finalization by school, section and date in one database transaction.
- Allow the assigned class teacher to finalize explicitly after saving. Check the current academic year, verify the saved register matches the active roster and reject a stale register revision. Repeated finalization returns the finalized state. Subsequent writes through either teacher endpoint return a conflict.
- Keep existing submitted registers editable. Expose the register state in the daily sheet and show a separate finalize action with an explicit confirmation.

## 05B · Notify eligible guardians

- In the finalization transaction, enqueue one outbox event per absent student. Use the existing school-scoped idempotency key. Store only the IDs needed to reload attendance and resolve guardians.
- In the gated 04B worker, consume a bounded batch of absence events. Recheck the finalized register and absent status. Resolve eligible guardians through the existing IN_APP channel policy. Write one logical alert per guardian account and complete the outbox item in the same transaction.
- Show those alerts in the parent's attendance overview for the selected child. Recheck the current guardian link, attendance permission and recipient identity when reading the alerts.

## Scope and verification

This first release uses explicit finalization and in-app notifications. An automatic grace period, audited principal reopening and external channels need separate behavior decisions. Existing registers are not finalized retroactively. The 02E operational scheduling gate remains in effect.

Verify that incomplete or stale registers and unauthorized callers cannot finalize. Verify that an absence corrected before finalization generates no event, retries do not duplicate events or notifications, saved attendance cannot be edited after finalization, and a restricted guardian cannot receive or retrieve an alert.
