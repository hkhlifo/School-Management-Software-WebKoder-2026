# Component 04A · Transactional outbox implementation report

## Scope

The bounded processor handles existing verification invitation and reminder events for a school already bound by a trusted caller. Migration 018 adds expiring claims, the HELD outbox state and immutable delivery provenance. Existing producer transactions, school quota reservations, guardian checks and the verification transport contract remain in use.

Claiming uses PostgreSQL row locks with SKIP LOCKED. A unique token fences normal completion. The durable attempt is committed before the provider call. Expired work can be retried before submission starts. Work with ambiguous submission evidence stays held until correlated evidence resolves the outcome. Explicit temporary rejection and rate limiting schedule a bounded retry. Permanent rejection and exhausted retries leave a terminal FAILED outbox row for review.

## Simulation

Use an explicitly injected provider in a configured local or test environment. The caller must name a disposable database containing synthetic data. Its owner must mark it with the PostgreSQL database comment `sms:notification-outbox:synthetic-only`. The processing role must be restricted and must lack database ownership privileges. The test fixture provisions these conditions automatically.

The mock exercises all eight outcomes without using the network. Persisted attempts carry SIMULATED provenance. Processing keeps acceptance distinct from delivery and keeps simulation evidence within the marked database. Eligibility reads exclude simulated delivery evidence from operational deduplication.

## Verification and limitations

The baseline suite passed 83 tests on disposable PostgreSQL 16 and Redis 7. The full regression run passed 93 tests with 78 existing deprecation warnings. An earlier run stopped on the existing Fakeredis login-throttle boundary assertion when it returned 1,801 seconds against a 1,800-second bound. The assertion passed on the fresh full run. After generalizing the provider message envelope to subject and body fields, all 10 focused 04A tests passed on another disposable database. Coverage includes the worker claim race, expired leases, late evidence, reminder rate limits, complaint suppression, production rejection and migration of populated outbox rows. The test suite uses an existing schema fixture and applies the numbered notification migrations. It provides no evidence about production role grants, production proxy logging, or fresh application of the pre-notification revisions.

A database transaction cannot guarantee exactly-once delivery across a provider call. A process interruption after committing a submission marker can hold an attempt even when the provider never received it. Recovery favors preventing duplicate submissions. Operational processing remains behind the 02E deployment gate, and Component 03 remains deferred. Component 04B requires its own approved plan before scheduler and worker wiring.
