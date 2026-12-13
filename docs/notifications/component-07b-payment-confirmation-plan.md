# 07B · Payment confirmation notifications

## Scope

Send in-app confirmations to eligible guardian accounts for committed fee payments. Cover staff, cash POS, student, parent and family checkout through the shared 07A posting function. A family checkout creates one confirmation event per committed ledger receipt. External messaging and historical backfill remain separate.

## Implementation

1. Add one outbox event per posted payment in the same transaction as the receipt and ledger update. Use a school-scoped idempotency key. Store only the payment identifier and event schema version.
2. Extend the existing 04B worker to process a bounded payment-only batch. Reload the payment, evaluate current school settings, verified guardian relationship, fee access, notification preference and payer eligibility. Store one in-app confirmation per eligible parent account and complete the outbox row in the same transaction.
3. Add a recent confirmations feed to Parent Fees with receipt links. The feed filters by the authenticated guardian and school, checks eligibility again at read time, and withholds confirmations for revoked access or removed payments.
4. Verify rollback, concurrent worker ticks, repeated delivery, missing payments, school and guardian isolation, and receipt access using disposable fixtures. Record pending browser and deployment checks in the final QA checklist.

Operational worker rollout remains behind 02E. The existing 07A provider and manual retry gaps remain tracked separately.
