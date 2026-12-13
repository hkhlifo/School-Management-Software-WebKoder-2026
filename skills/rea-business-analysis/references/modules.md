# Module analysis method

## Inventory
Create a module register with ID, actual label, source, entry point, role, status and dependencies. Separate observed menus from candidate modules. Do not invent an inventory from domain knowledge. Record hidden/unvisited areas as unknown.

## Per-module sequence
1. Map screens, navigation, entry/exit points, tabs, filters, sorting, pagination, fields, labels, buttons, visible actions and read-only states. Record empty/error/loading states only when observed. Record actions without executing writes.
2. Map each flow: actor, trigger, prerequisites, steps, visible validation, outcomes, state transitions, alternatives, cancellation and downstream effects. Mark unobserved steps unknown. Separate action visibility from successful execution.
3. Trace available source or passive records from UI to request/response to service/storage only where evidence reaches. Record the last verified boundary.
4. Extract business rules: inputs, units, rounding, formula, constraints, output, effective date, exceptional cases. Use observed examples or code; do not infer a full formula from one result. Never create transactions in the target to test rules.
5. Map dependencies and data movement: producer, consumer, identifier, sync timing, failure/retry and reconciliation only as evidenced. Note integrations, reports, imports/exports, audit and notifications.
6. Capture role visibility and known permission checks. Do not test unauthorized role access. Record unresolved cases.
7. Save evidence, module report and run.json; set status COMPLETE, PARTIAL or BLOCKED. Review against evidence before continuing.

## Cross-module review
Check identity and tenant boundaries, master-data dependencies, duplicate records, lifecycle consistency, totals reconciliation, reporting periods, deletion/archival and integration failure. Distinguish questions from facts. Produce a dependency map with evidence IDs on observed edges. Maintain a checkpoint: completed modules, next module, blocked items, evidence references and last action. On resume, read the checkpoint and ledger; do not silently redo completed work.
