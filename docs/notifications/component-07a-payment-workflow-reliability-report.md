# 07A · Payment workflow reliability

[Implementation plan](component-07a-payment-workflow-reliability-plan.md)

Admin payments, cash POS, student checkout and parent checkout share one payment posting operation. Each caller locks the school-scoped ledger before posting. The payment, receipt sequence, ledger changes and audit entries share the transaction. INR amounts use Decimal and reject fractional paise. Parent family checkout locks ledgers in ID order and commits all receipts together.

Online settlement requires a configured capture attestation bound to the order, reference, amount, school, student and ledger target. Verified references are serialized within a school before the replay check. The browser shows that online checkout is unavailable while the provider integration is pending. Staff collection and existing receipt views remain available.

POS serializes opening a cashier's drawer and requires the stated tender to match the denomination total. Manual cash requests still lack a durable client retry key, so repeated requests after an uncertain response remain a reliability gap.

## Verification

Six tests passed on disposable PostgreSQL. The run checked student capture, concurrent replay rejection, exact ledger balances, admin collection, POS change, parent family rollback and retry, and the manual and automatic reminder regressions. The ERP TypeScript check also passed.

From `backend`, run `python -m pytest -q tests/test_payment_workflow_reliability.py tests/test_fee_reminder_reliability.py tests/test_automatic_fee_reminders.py` with a disposable `TEST_POSTGRES_ADMIN_URL`. The payment tests use synthetic capture attestations. From `frontend`, run `node node_modules/typescript/bin/tsc --noEmit --incremental false`.

The [final QA checklist](../final-verification-checklist.md) tracks the browser, provider, replay and staging checks. Payment confirmation notifications belong to 07B.
