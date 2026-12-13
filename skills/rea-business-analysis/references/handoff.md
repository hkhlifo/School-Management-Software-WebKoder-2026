# Reconstruction handoff

Only create design plans if requested. Use an independent implementation and avoid copying protected assets or proprietary code. Never treat a design suggestion as an observed target fact.

For each module deliver:
- Verified requirement IDs linked to C-IDs and E-IDs.
- Inferred behavior requiring confirmation and unknowns that block parity.
- Proposed components, data model, API contracts, business rules, migrations, permissions and integration boundaries, explicitly labeled DESIGN.
- Acceptance tests: normal flow, invalid input, edge cases, role boundaries, tenant isolation, money/rounding, state transitions, concurrency/idempotency, rollback and regressions as applicable. Tests run against the new local system or an explicitly authorized sandbox, never the reference production target.
- Dependency order, incremental implementation phases, done checklist and open decisions. No automatic implementation during an analysis-only task.

A parity test should cite a verified expected behavior or be labeled as a proposed requirement. Unknown behavior remains a product decision, not a reconstructed fact. Record actual test results, not assumed passes. For GST, confirm current statutory requirements independently before production use.
