# 05A and 05B · Implementation report

[Scope and implementation plan](components-05a-05b-attendance-plan.md)

## 05A

The assigned class teacher saves daily attendance and then chooses **Finalize Register**. Finalization requires a complete roster and the current saved revision. Both save endpoints share a school, section and date transaction lock. Finalization records an audit entry, and both save routes reject subsequent edits. The compatibility bulk route supports the approved proxy for the current day. Existing history remains readable and submitted registers remain editable until finalized.

## 05B

Finalization and one outbox event per absent student commit together. A corrected absence produces no event. The 04B worker processes in-app absence events separately from email verification, with row locks, current guardian eligibility checks and a unique notification per guardian account. The parent attendance overview only returns alerts addressed to the signed-in account for the selected child. It revalidates permissions before showing saved alerts.

No schema migration is required for this slice. New daily detail rows reference the academic year in the existing foreign-key column. School notification settings and recipient preferences apply to in-app delivery. Live schedule activation remains gated by 02E.

## Follow-up scope

Automatic grace-period finalization, principal reopening and external notifications are outside this first slice. Choosing a grace period or a correction workflow requires deciding how schools want to handle already-published attendance.

## Verification

The final run passed 39 backend tests with disposable PostgreSQL 16 and Redis 7. It covered simultaneous saves and finalization, the same-day proxy save, stale and incomplete registers, rollback after enqueue, worker concurrency, permission revocation and parent visibility. The existing email outbox and the real 04B Beat and worker test also passed. The ERP frontend TypeScript check passed. An interactive teacher-to-parent browser run and operational deployment verification remain open.

Run `python -m pytest -q tests/test_attendance_finalization_and_absences.py tests/test_portal_route_contracts.py tests/test_notification_outbox_processing.py tests/test_outbox_unit_fixes.py tests/test_verification_reminders_and_eligibility.py tests/test_notification_scheduler.py` from `backend`. Set `TEST_POSTGRES_ADMIN_URL` and `NOTIFICATION_04B_TEST_BROKER_URL` to disposable services for the integration fixtures. Frontend type-check from `frontend` with `node node_modules/typescript/bin/tsc --noEmit --incremental false`.
