# 02D.3A Bulk verification reliability

## What changed

Bulk jobs remain in progress while deferred or interrupted items exist. The API reports the current deferred count separately from whether another batch is ready. A job with remaining deferred items can be resumed through the existing bulk service or confirmation endpoint after the next quota window.

The batch processor locks the school-scoped job, checks live guardian eligibility, and reserves school quota in PostgreSQL. On recovery, it promotes the existing deferred invitation and creates its outbox event in the same transaction. It cancels a deferred invitation if the guardian becomes ineligible. Database uniqueness and the quota lock protect concurrent processing. This component required no schema or route changes.

## Files

- `backend/app/services/bulk_email_verification_service.py` implements completion and recovery.
- `backend/tests/test_verification_reminders_and_eligibility.py` covers deferred completion, retry before the quota window, concurrent recovery, revoked access and invitation/outbox identity.

## Verification

The full `backend/tests` suite passed against disposable PostgreSQL 16 and Redis 7 with synthetic data: 81 passed, 0 failed, 78 warnings in 199.70 seconds. The warnings were existing `datetime.utcnow()` deprecations. Coverage included restricted-role tenant isolation, the concurrent deferred recovery regression and the existing synthetic 50-school scale test. Scheduler-driven recovery and provider delivery remain untested.

## Handoff

02D.4 can display current job status and deferred recipients from the backend. Automatic periodic recovery is part of 04B.
