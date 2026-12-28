# 03B · SES sender and tenant management

[Implementation plan](component-03-amazon-ses-implementation-plan.md) · [03A report](component-03a-ses-adapter-report.md)

03B lets a school admin register a From address on a domain the school controls. The address is backed by one SES tenant per school. The work is offline: tests use a stateful fake and the botocore Stubber, and no AWS account, DNS record or mail was touched. Provisioning runs only when `SES_ENABLED=1` and the 03A settings are valid. Otherwise register and sync return 503, and list and revoke still work.

## Data model (migration 022)

- `school_ses_bindings` holds one active binding per school, unique on (account, region, tenant name). The tenant name is a stable, opaque hash of account, region and school.
- `school_ses_identities` holds one domain identity. A global partial unique index allows only one active claim per domain across all schools. Each identity stores its ARN, the SES and DKIM status, DKIM tokens, a per-school ownership token and the association, readiness and revocation fields.
- `school_sender_identities.ses_identity_id` links each From address to its identity through a same-school composite foreign key. Existing senders keep a null link, so SES treats them as not ready.
- Both new tables use forced RLS with the 013 school predicate and the immutable `school_id` trigger. Runtime roles get SELECT, INSERT and UPDATE, but no DELETE.
- `ses_identity_claim_conflicts(text)` is a SECURITY DEFINER function with a fixed search path, and PUBLIC cannot execute it. It reports only whether another school holds the same domain, a parent domain or a subdomain. It reads the school from `app.current_school_id`, not from a parameter.
- The migration is idempotent, because the test fixture may already have created these tables from the models.

## Service and API

- `backend/app/services/ses_sender_service.py` contains `SesProvisioner` and `SenderService`.
  - `SesProvisioner` creates or reuses the tenant and identity by stable name, and associates the identity and configuration set with the tenant. It confirms the result with `ListTenantResources`.
  - It rejects any tenant ARN outside the configured account and region. Provider errors are sanitized.
  - It never deletes cloud resources and never changes DNS.
- **Register:**
  - Validates the display name (no quotes, angle brackets or control characters) and the domain, and rejects 27 public mailbox domains.
  - Reply-To must use the same domain or a subdomain.
  - Takes a transaction advisory lock, checks cross-school conflicts, then creates or reuses the binding and identity. AWS calls run last.
  - If AWS fails, the whole transaction rolls back. A retry reuses the partly created cloud resources by name.
- **Sync:** a sender becomes VERIFIED only when all of these hold:
  - SES reports the identity verified for sending.
  - DKIM is SUCCESS.
  - The school's own TXT ownership record (`_webkoder-ses.<domain>`) is published.
  - The identity and configuration set are associated with the tenant.
  - The tenant's sending status is ENABLED or REINSTATED.

  An identity SES verified earlier in the shared account does not satisfy the ownership check. Losing any condition clears the default. A failed DKIM or identity check sets FAILED.
- **Default and revoke:** only an active verified sender can be the default. Default changes lock the school's senders, and the partial unique index remains as a backstop. Revoke disables the sender at once and releases the domain claim when no other sender uses it.
- **Routes:** `backend/app/api/v1/admin/email_senders.py` is mounted at `/api/v1/admin/email-senders`, following the existing admin prefix rather than the plan's `/api/v1/email-senders`.
  - Endpoints: `GET`, `POST`, `POST /{id}/sync`, `POST /{id}/default` and `POST /{id}/revoke`.
  - Only school admins may call them. The school always comes from the session, and unknown request fields are rejected.
  - Responses: 404 for another school's sender, 409 for conflicts, 422 for invalid input, and a fixed 503 message for provider outages.
  - Responses are `private, no-store`.

## Verification

All 20 tests in `tests/test_ses_sender_management.py` passed on disposable PostgreSQL 17, with the restricted non-bypass runtime role and RLS forced. The API tests use signed JWTs through the full FastAPI dependency chain. The tests cover:

- **Claims:** exact, parent and subdomain claims across two schools, repeated registration, and reuse of a domain shared by one school.
- **Input and isolation:** public mailbox and Reply-To rejection, header-unsafe display names, and RLS hiding the other school's rows and IDs.
- **AWS failures:** partial AWS success followed by a database rollback and a reconciling retry, a wrong account in the tenant ARN, and a disabled provider failing before any claim.
- **Exact requests:** the AWS request sequence for a fresh identity, checked with the Stubber.
- **Readiness:** pending DKIM, missing TXT ownership, a paused tenant and failed DKIM.
- **Default and revoke:** concurrent default selection leaving one default, readiness loss clearing the default, and revocation releasing the claim with no cloud deletion.
- **API:** teacher access (403), another school's admin (404), extra `school_id` and `tenant_name` fields (422), conflicts (409), the disabled provider (503 for register, 200 for list and revoke) and a provider outage (503).

The full backend suite passed 219 tests, with 2 skipped and none failed, on 14 December 2026. The first full run failed 4 older tests. Their fixtures build the notification schema from migrations 013 and 018, so `school_sender_identities` lacked the new column. Following the precedent 04A set for 018, the fixtures in `test_notification_database_foundation.py` and `test_bulk_email_verification.py` now apply 022 in the same migration session.

Migration 022 also applied to the local development database. With SES unset there, the live route returned 403 without a session.

## Limitations and decisions for later stages

- **No live DNS:** the default `OfflineDnsResolver` performs no lookups, so ownership stays unproven outside tests. Going live needs an approved resolver, for example a pinned `dnspython`, and a decision on which DNS servers to trust.
- **Configuration set:** the SES configuration set and its SNS destination must already exist. They are created by the separate provisioning authority, not by this code.
- **Not included:** custom MAIL FROM records, mailbox-only identities and a sender management page in the frontend.
- **Public mailbox list:** the list is static. Other free-mail domains pass validation, but they cannot become VERIFIED without DNS control.
- **Session settings:** the conflict function relies on the same mutable session settings as migrations 012 to 016. It therefore shares the open [02E](02e-staging-cutover.md) privilege-boundary blocker.
- **Not wired to sending yet:** nothing sends mail from these senders until 03C wires the adapter into the outbox processor.
