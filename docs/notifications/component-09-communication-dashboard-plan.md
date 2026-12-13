# 09 Communication Dashboard implementation plan

## Scope

Add a read-only Communication Dashboard to the school admin portal. Use the existing outbox and delivery attempts to show which workflows need attention and which provider outcomes were recorded. Keep fee reminder history and email verification actions in their current screens.

## Implementation sequence

1. Add a school-admin GET endpoint deriving the school from the authenticated session. Query queue status counts, recent workflow records, and recent delivery attempts. Include event and status filters for workflow records. Cap both lists, use deterministic ordering, and keep recipient data, message bodies, tokens, payloads and provider details out of the response.
2. Add the dashboard route and sidebar item in the existing admin layout. Show pending, processing, held and failed counts, recent workflow activity, and delivery attempts with their stored provenance. Label simulated push activity, automatic fee scans, and email delivery attempts accurately.
3. Verify the endpoint and UI contract, including authorization, explicit school predicates, response fields, loading and empty states, and compilation. Record deferred two-school database checks, browser checks and staging grant checks in the final QA checklist.

Reuse existing notification tables and the admin session dependency. This component introduces no database migration and makes no changes to notification processing.

## Implementation and verification

- The admin sidebar opens `/communications`. Its read-only API is `GET /api/v1/admin/communications/dashboard`.
- Queue counts and delivery attempts cover the authenticated school. Event and status filters apply to recent workflows. The API defaults to 20 entries per list and accepts a limit up to 50.
- Sixteen offline tests passed across the communications API, Firebase and outbox suites. Frontend TypeScript checking and an isolated production build passed, including the `/communications` route. Browser, two-school database and staged grant scenarios are listed in the [final QA checklist](../final-verification-checklist.md).
