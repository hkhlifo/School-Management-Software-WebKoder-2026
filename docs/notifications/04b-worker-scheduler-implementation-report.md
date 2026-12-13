# Component 04B · Background worker and scheduler

Component 04B adds separate Celery worker and Beat processes for disposable notification verification. The FastAPI startup path does not load or start them.

## Implemented

- Beat publishes outbox, verification reminder and bulk recovery ticks for explicit synthetic school and tenant pairs. The default cadences are 60 seconds, five minutes and five minutes.
- Each worker checks the registered pair against PostgreSQL under transaction-local tenant scope. It requires the simulation database marker, a restricted runtime role and an active school. The outbox uses the existing claim, lease and hold rules with a network-free simulated provider.
- Reminder ticks use bounded ID-ordered pages. The dedicated Redis broker stores each school's scan cursor after PostgreSQL commits. A lost checkpoint causes a repeat scan. PostgreSQL idempotency protects previously created reminders. A full sweep resets the cursor so future eligibility and quota changes can be seen.
- Bulk recovery selects bounded, due jobs and resumes interrupted items through the existing service. Per-school transaction advisory locks serialize producer scans. Outbox processors continue to use row claims.
- Worker logs include task name, school identifier, tick completion time, duration, counts and outbox due age. The queue carries tenant UUID and school ID. Results are disabled.

## Run the isolated worker

Use a disposable PostgreSQL database with migration 018 and the database comment `sms:notification-outbox:synthetic-only` applied by its owner. Configure `DATABASE_URL` with a restricted simulation role and use a dedicated Redis instance with an explicit broker database number. The current simulation uses transaction-local RLS with `DATABASE_PRINCIPAL_ROUTING=0` in the worker environment. Keep the operational ERP connection and queue separate.

From `backend`, install dependencies with `python -m pip install -r requirements.txt`. Set these values in each worker and Beat environment. Replace the example database name and school identity with actual disposable fixtures.

```bash
export ENVIRONMENT=testing
export DATABASE_PRINCIPAL_ROUTING=0
export NOTIFICATION_SCHEDULER_ENABLED=1
export NOTIFICATION_SIMULATION_DATABASE=school_management_04b_test
export NOTIFICATION_BROKER_URL=redis://127.0.0.1:6379/9
export NOTIFICATION_SIMULATION_SCHOOLS='{"11111111-1111-1111-1111-111111111111":"synthetic-school"}'
```

Start the worker and Beat in separate Linux terminals with the same fixture environment and the restricted `DATABASE_URL`.

```bash
python -m celery -A app.workers.notifications worker --loglevel=INFO --concurrency=2
```

```bash
python -m celery -A app.workers.notifications beat --loglevel=INFO --schedule /tmp/notification-04b-beat
```

`NOTIFICATION_OUTBOX_INTERVAL_SECONDS`, `NOTIFICATION_REMINDERS_INTERVAL_SECONDS`, `NOTIFICATION_BULK_INTERVAL_SECONDS`, `NOTIFICATION_WORKER_BATCH_SIZE` and `NOTIFICATION_BULK_JOBS_PER_TICK` override the defaults. Stop Beat first when ending a run, then let workers finish their in-flight tasks. PostgreSQL retains due and held work. The next periodic scan can pick up recoverable work.

## Verification

The focused run passed 27 tests on Python 3.12, PostgreSQL 16 and Redis 7 using Celery 5.6.3, Kombu 5.6.2 and redis-py 5.3.1. Two real workers and Beat processed two synthetic schools with one item per batch. Each school drained three reminder pages and resumed one interrupted bulk item. The run also checked database and tenant mismatches, lease recovery and held outbox attempts. The complete reminder and eligibility suite passed separately with 7 tests and 16 SQLAlchemy deprecation warnings.

Run `python -m pytest -q tests/test_notification_scheduler.py tests/test_notification_outbox_processing.py tests/test_outbox_unit_fixes.py tests/test_verification_reminders_and_eligibility.py` from `backend`. Set `TEST_POSTGRES_ADMIN_URL` to an isolated test cluster and `NOTIFICATION_04B_TEST_BROKER_URL` to a dedicated test Redis database to include the integration test. The integration test launches two worker processes and one Beat and creates disposable fixtures. Allow both services to be reached only within the test environment.

Broker restart and abrupt Celery worker loss during a submission remain open fault-injection checks. The outbox tests verify the same lease and hold transitions using controlled database state.

Operational scheduling remains gated by [02E staging verification](02e-staging-cutover.md). Amazon SES remains deferred.
