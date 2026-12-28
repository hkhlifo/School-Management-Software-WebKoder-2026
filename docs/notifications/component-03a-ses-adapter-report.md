# 03A · Amazon SES provider adapter

[Implementation plan](component-03-amazon-ses-implementation-plan.md)

03A adds an offline SES v2 adapter behind the existing 04A provider boundary. No route, migration, worker wiring, AWS credential or live send was added. SES stays disabled unless `SES_ENABLED=1`, and the 04A `require_configured_provider` guard still blocks every non-simulation run.

## What changed

- `backend/app/services/ses_provider.py` adds `SesEmailDeliveryProvider`, which implements `EmailDeliveryProvider.submit`. The 03 plan names the older `EmailVerificationTransport`, but 04A replaced that path with this protocol.
- Each request carries one `ToAddresses`, `FromEmailAddress`, an optional `ReplyToAddresses`, UTF-8 `Content.Simple` (HTML only when supplied), `ConfigurationSetName`, `TenantName` and one `attempt_ref` tag. The tag holds only the opaque delivery attempt ID.
- The send client uses standard retries with `total_max_attempts=1`, explicit connect and read timeouts, and a bounded thread semaphore. The timeouts total less than the processor's 20-second send limit.
- Outcome mapping. 04A turns any raised exception into UNKNOWN_OUTCOME, so the adapter reports definite failures as explicit statuses:

  | Failure | Status |
  | --- | --- |
  | Throttling and quota errors | RATE_LIMITED |
  | Rejected messages, unverified MAIL FROM, account suspension, paused sending, missing resources, bad requests and denied access | PERMANENT_FAILURE |
  | Other 4xx errors, connection failures before any request was sent, and credential lookup failures | TEMPORARY_FAILURE |
  | 5xx responses, read timeouts, dropped connections, a missing `MessageId` and unexpected errors | UNKNOWN_OUTCOME |
  | An invalid tenant, tag or destination | PERMANENT_FAILURE, without a request |

- `load_ses_settings(env)` returns `None` when SES is disabled and fails closed when it is enabled but incomplete. It validates the region, the 12-digit account and the configuration set name. It follows the `load_settings(env)` pattern in `app/workers/settings.py` rather than adding globals to `app/core/config.py`.
- `check_readiness` makes read-only STS `GetCallerIdentity` and SES `GetAccount` calls through separate clients. It reports whether the account matches, plus production access, sending enablement and quota. Failures are sanitized.
- `EmailSubmission` gains an optional `provider_tenant` field. Existing callers are unchanged.
- `backend/requirements.txt` pins the tested boto3 1.44.23 and botocore 1.44.23 pair. The installed SES v2 service model confirms `TenantName` and the modelled `SendEmail` errors.

## Verification

All 46 tests in `tests/test_ses_provider.py` passed on Python 3.14 with no AWS access:

- Botocore Stubber checks of the exact payload, error mapping, readiness and sanitized failures.
- Settings validation.
- The concurrency bound.
- A local HTTP endpoint that accepts, returns 500, hangs past the read timeout or drops the connection. Each case received exactly one request, and every lost response returned UNKNOWN_OUTCOME.

The full backend suite passed 199 tests, with 2 skipped and none failed, on disposable PostgreSQL 17 on 14 December 2026. That run includes the 46 new tests and the 04A outbox tests that share the changed `EmailSubmission`. The first run failed 9 tests for environment reasons only. The local `.env` disabled Cloudflare trust, and `lupa` and `pydantic-settings` were not installed.

From `backend`, run `python -m pytest -q tests/test_ses_provider.py`. The full suite needs a disposable `TEST_POSTGRES_ADMIN_URL`, `TRUST_CLOUDFLARE=true` and the test-only packages `pytest`, `pytest-asyncio`, `fakeredis`, `lupa` and `pydantic-settings`. The repository pins none of these.

## Limitations and next stage

- The adapter is not wired into the outbox processor yet. The processor still records `SIMULATED` provenance and a `simulated:` message ID. 03C changes this.
- No tenant, identity or configuration set provisioning exists. 03B adds these.
- The controlled endpoint uses plain HTTP. TLS behaviour and real AWS error bodies are unverified until an approved simulator send.
- Live use remains behind [02E](02e-staging-cutover.md) and separate approval.
