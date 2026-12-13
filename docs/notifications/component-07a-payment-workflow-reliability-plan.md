# 07A · Payment workflow reliability

## Scope

Keep the existing admin, POS, student and parent payment entry points. Harden money validation, scoped posting and online capture verification. Payment confirmation notifications belong to 07B. A real payment provider callback and provider reconciliation require a separately verified integration.

## Implementation

1. Validate positive INR amounts with exact paise precision. Use Decimal for balance checks, posting and batch totals. Preserve existing receipt response shapes.
2. Share the locked payment posting operation across admin, POS, student and parent checkout. Keep payment, receipt sequence, ledger balance and audit changes within the caller's transaction. Scope ledger writes and audit rows to the authenticated school.
3. Require configured, fully scoped online capture verification. Serialize verified references within a school before checking the recorded payment history. Keep duplicate online requests as conflicts and preserve atomic family checkout across sorted ledger locks.
4. Verify actual route behavior, ledger and receipt consistency, rejects for invalid amounts or proof, and concurrent duplicate prevention. Record provider, browser and remaining staging checks in the final QA checklist.
