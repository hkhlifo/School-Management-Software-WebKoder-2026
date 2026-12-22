# 03C · SES dispatch through the outbox processor

[Implementation plan](component-03-amazon-ses-implementation-plan.md) · [03A report](component-03a-ses-adapter-report.md) · [03B report](component-03b-ses-sender-management-report.md)

The 03 plan's 03C stage asked for a new durable prepare-and-dispatch path. 04A already provides one: claims, leases, commit before send, a single submission and holds on uncertain outcomes. 03C therefore makes that processor correct for a real provider rather than adding a second path. The work is offline: tests use a fake SES client on disposable PostgreSQL.

## What changed

`backend/app/services/notification_outbox_processor.py`:

- **Provenance.** The processor sets provenance once. It is `REAL` only for `SesEmailDeliveryProvider` and `SIMULATED` for every other provider, including test mocks, so an unknown provider can never be recorded as real.
  - The five hard-coded `SIMULATED` checks now use the processor's provenance: the retry gate, attempt creation, `finalize` and the two `reconcile` checks.
- **Real message IDs.** A real accepted attempt stores the SES `MessageId`. A late `reconcile` on a real attempt leaves an unknown message ID empty instead of writing a `simulated:` value. Simulated behaviour is unchanged.
- **Readiness before preparation (real provider only).** After the existing eligibility, suppression and sender checks, `_ses_tenant` requires all of the following:
  - The sender is linked to an unrevoked identity with proven DNS ownership and a tenant association.
  - The school's binding is active and its tenant sending status is ENABLED or REINSTATED.
  - The binding's account, region and configuration set match the adapter settings.

  Otherwise the event fails with `SENDER_NOT_READY`, before any verification challenge is created. The tenant name travels to the adapter in `EmailSubmission.provider_tenant`.
- **Recheck immediately before submission (real provider only).** `_still_ready` runs in the ownership-check transaction just before the network call. It confirms the attempt's sender is still active and VERIFIED, still maps to the same tenant, and that the recipient is not suppressed. If any check fails, nothing is sent. The attempt is recorded as `TEMPORARY_FAILURE` and the event returns to PENDING with backoff, so the next preparation reapplies every check. This is how 03C pauses in-flight work after a revocation.
- **Unchanged:**
  - Both guards still limit the processor to local or test environments and a marked synthetic database: `require_configured_provider` and `validate_provider_database`.
  - The Celery worker still constructs `MockEmailProvider`.
  - No live mode was added. A live mode now would be untested code ahead of 02E, so enabling one belongs to the go-live stage.
- **Direct path:** `EmailVerificationService.create_challenge` sends before commit through the older `EmailVerificationTransport` interface. The SES adapter does not implement that interface, so real mail can only go through the outbox. A test pins this.

## Verification

All 12 tests in `tests/test_ses_outbox_dispatch.py` passed on disposable PostgreSQL 17, with the restricted runtime role and RLS forced:

- **Accepted send:**
  - One SES request with the school's tenant, configuration set, From address, a single recipient and the opaque attempt tag.
  - The attempt records `REAL` provenance, the `ses` provider and the real message ID.
  - The event is processed and the invitation is correlated to the attempt.
  - Neither the verification link nor its secret appears in any outbox, notification, delivery, invitation or challenge row.
- **Never sent:** missing ownership proof, a paused tenant, a different AWS account, a revoked identity and an unlinked sender each fail with `SENDER_NOT_READY` and no SES request.
- **Changes after preparation:** a sender revocation, a new suppression or a paused tenant each stop the send. The result is a `TEMPORARY_FAILURE` attempt, a PENDING event and no request.
- **Lost response:** a lost SES response leaves the attempt `UNKNOWN_OUTCOME` with no message ID. The event is HELD and a second run sends nothing.
- **Cross-school link:** the composite foreign key rejects linking a sender to another school's identity.

The full backend suite passed 231 tests, with 2 skipped and none failed, on 14 December 2026. The 04A outbox, unit-fix and scheduler tests all ran on the simulated path, confirming that path is unchanged.

## Limitations

- The From header is the bare address. Adding the display name needs the 03B display-name rules applied to older senders first.
- The message body is plain text only. No HTML body or template exists yet.
- An uncertain outcome stays HELD until delivery evidence arrives. 03D adds the authenticated SNS intake that resolves it.
- Real sending requires the go-live stage: worker wiring, a live environment guard, 02E closure and approval.
