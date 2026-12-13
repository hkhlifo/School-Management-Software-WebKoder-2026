# 02D.4 Verification dashboard and parent UI

## What changed

The admin portal shows real school-level verification counts and recent bulk jobs. Staff can review a dry run, explicitly queue a batch, and continue a job using its saved cursor. Deferred, queued and skipped counts stay visible.

The parent portal shows a banner when the guardian's current notification email needs verification or correction. Guardians can open the public confirmation page without signing in. The page previews the link and consumes it only after the guardian clicks Confirm email. Invalid, expired and unavailable states have separate feedback.

## Implementation

- `backend/app/api/v1/email_verification.py` adds the school-scoped job list and a preview endpoint that accepts the token in the request body.
- `backend/app/api/v1/parent/profile.py` adds the authenticated parent's verification status endpoint.
- `backend/app/services/email_verification_service.py` places tokens in URL fragments for newly issued links.
- `frontend/src/app/(dashboard)/email-verification/page.tsx` and `frontend/src/app/(auth)/verify-email/page.tsx` add the dashboard and public confirmation UI.
- The admin and parent layouts, frontend middleware and Next.js headers wire the pages into existing navigation and access rules. The confirmation page clears the URL, opts out of caching and uses a no-referrer policy.
- The tests for bulk verification, verification foundations and reminders use the new fragment format. No schema migration or dependency change was needed.

## Verification

Eleven focused backend tests passed on disposable PostgreSQL and Redis. The full backend suite passed 81 tests with no failures and 78 existing deprecation warnings. API coverage includes school-isolated job listing, parent status, token preview and explicit confirmation. TypeScript and the Next.js webpack production build passed. Local HTTP checks confirmed a public 200 response with no-referrer and no-store headers, and a 307 login redirect for the unauthenticated admin dashboard. Full browser interactions and delivery through a real provider were outside the executed checks.

## Handoff

Existing query-style verification links remain compatible. Log redaction for those older URLs and deployed proxies belongs to 02E. Actual email delivery is pending SES and outbox processing.
