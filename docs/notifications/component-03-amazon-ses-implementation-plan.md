# Component 03 · Amazon SES implementation plan

Planning date: 8 December 2026. Audience: the engineer implementing WebKoder's notification provider. VERIFIED denotes a repository or AWS documentation finding. DESIGN denotes a proposed contract. UNKNOWN denotes missing deployment evidence. INFERRED denotes a consequence of the inspected code.

## 1. Executive summary

Plan one SES tenant per school in one approved AWS account and region. Send one email per eligible destination using the school's active verified identity. Keep PostgreSQL authoritative for authorization, invitation state and delivery attempts. Component 03 supplies provider operations callable by later workers. **BLOCKED:** connecting the ERP to real identities, ingesting live events or enabling provider dispatch depends on closing 02E. Offline adapter design and synthetic contract tests are feasible after implementation approval.

## 2. Existing code and boundaries

Paths below are relative to `backend/app/`. VERIFIED from the current source:

| Existing integration | Contract to preserve | Missing link |
|---|---|---|
| `models/notifications.py`, SchoolNotificationSetting and SchoolSenderIdentity | Per-school channel settings. Sender includes channel, from_email, reply_to_email, domain, verification_status, verified_at, is_default, is_active and provider_identity_ref. States UNVERIFIED, PENDING, VERIFIED, FAILED, REVOKED. | Account/region and exclusive SES tenant association. The existing school-local uniqueness permits identical addresses in different schools. |
| Same file, NotificationOutbox, Notification and NotificationDelivery | Independent school/idempotency keys. Delivery binds sender by composite FK and records provider_name, provider_message_id, provider_accepted_at and lifecycle state. Outbox PENDING/PROCESSING/PROCESSED/FAILED/CANCELLED. | Connect actual provider evidence to a durable attempt. Keep UNKNOWN_OUTCOME distinct from FAILED and ACCEPTED_BY_PROVIDER distinct from DELIVERED. |
| `services/email_verification_service.py`, EmailVerificationTransport.send_verification_link | Keyword arguments school_id, recipient_email, verification_link, expires_at, verification_id, challenge_id. Returns EmailVerificationDispatchResult(dispatched, status, provider, message_id, error_code). Default transport unavailable. | No selected sender or attempt correlation argument. Direct create_challenge invokes transport before the request transaction commits. |
| `services/bulk_email_verification_service.py`, EmailVerificationDispatcher.dispatch_invitation | Takes session, school_id, invitation_id, optional transport/base_url, enforce_school_dispatch_setting and commit_before_send. Revalidates invitation and selects sender. | Wire the exact selected sender into transport. Exception handling must distinguish uncertain submission. An optional pre-send commit cannot protect a real send inside a caller-owned nested transaction. |
| `services/notification_recipient_resolver.py`, resolve_recipients(session, school_id, student_id, event_type, channel) and `services/notification_eligibility_engine.py`, evaluate | Ordinary student events require school scope, guardian permissions, preferences and suitable channel. Engine also checks sender, suppression and prior delivery. | Ownership invitations need the separate existing invitation eligibility path so an unverified guardian can receive the verification request. |
| `services/email_verification_quota_service.py`, SchoolQuotaService.reserve_quota and commit_and_release_unused | Reserves a school/day quota under a database lock. Bulk/admission prepare durable intents. | Provider account rate and rolling daily limits apply independently. Sending an already reserved intent must not consume school quota twice. |
| `services/bulk_email_verification_service.py`, DeliveryOutcomeReconciler.reconcile_provider_event(session, *, school_id, delivery_correlation_ref, event_type, provider_name, reason) | Locks the invitation, records acceptance/delivery/failure and upserts school-scoped EmailSuppression for permanent bounce or complaint. Models in `models/email_verification.py`. | No authenticated webhook, event receipt ledger or monotonic transition guard. INFERRED: delayed acceptance after suppression can overwrite the delivery outcome. |

## 3. Component 02E security gate

| Control | Implemented evidence | Gate result |
|---|---|---|
| Restricted runtime and migration separation | `db/runtime_security.py` checks roles, inheritance, ownership and schema creation. Production migration requires separate credentials. `db/run_migrations.py` distinguishes the async engine URL from the native driver URL. | VERIFIED in source. 02E reports isolated revision 017 CLI coverage. Fresh install of 001–012 and deployed grants UNKNOWN. |
| Tenant isolation and platform access | `db/session.py` binds transaction-local settings and resets pooled connections. `core/super_admin_deps.py` checks signed platform claims, active account and credential version. Migrations 012–016 still trust mutable school/bypass settings. | BLOCKED. Require distinct privilege boundaries for school, platform and scoped event lookup. Correct application filters alone cannot establish that boundary. |
| Definer functions, secrets and link protection | Migration 017 narrows public execution and search paths. New links use fragments, confirmation requires POST, Uvicorn filters legacy URL queries and SQLAlchemy hides parameters. | UNKNOWN for deployed function owners, secret separation, reverse proxy, tracing and request-body logs. No AWS credentials inspected. |
| Backend dependencies | `backend/requirements.txt` pins the current backend. No SES SDK pin. | Select and test a compatible Boto3/Botocore pair during 03A. Existing report records 83 passing backend tests; this planning pass ran none. |

Source history: `docs/notifications/{implementation-tracker,architecture-decisions,session-handoff}.md`, the 02D.3A, 02D.4 and 02E reports there, and the seven root notification reports. Earlier claims that generic notification tables or verification pages are missing were superseded by migrations 013–016 and the 02D.4 UI.

## 4. Official AWS research

VERIFIED in official documentation on the planning date. SES tenants and their resources are regional. AWS announced tenant management across SES regions, and AWS lists Mumbai as an SES region. **DESIGN:** recommend Mumbai (`ap-south-1`) for this India-focused ERP. Account selection, data residency approval, actual tenant access, regional sandbox status and granted quotas are UNKNOWN. Read-only preflight in the selected account must confirm these before provisioning. [Regional endpoints](https://docs.aws.amazon.com/general/latest/gr/ses.html) · [Tenant availability](https://aws.amazon.com/about-aws/whats-new/2025/08/amazon-ses-tenant-isolation-automated-reputation-policies/) · [Tenant scope and associations](https://docs.aws.amazon.com/ses/latest/dg/tenants.html)

Domain verification requires DNS control. Use Easy DKIM records returned for the identity. For a custom MAIL FROM subdomain publish the SES-specified MX and SPF TXT records and select rejection on MX failure. DMARC needs aligned passing DKIM or SPF. Individual email verification requires mailbox confirmation, which cannot give the school control of a public provider's DNS. [Identities](https://docs.aws.amazon.com/ses/latest/dg/creating-identities.html) · [MAIL FROM](https://docs.aws.amazon.com/ses/latest/dg/mail-from.html) · [DMARC](https://docs.aws.amazon.com/ses/latest/dg/send-email-authentication-dmarc.html)

Sandbox accounts have verified-recipient restrictions, a 200-recipient rolling daily quota and one message per second. Production access and quotas are regional. Use GetAccount for sending enablement, production access and SendQuota. Count recipients, include reminders, and allocate capacity across schools. Backpressure belongs at the dispatch boundary. [Sandbox exit](https://docs.aws.amazon.com/ses/latest/dg/request-production-access.html) · [GetAccount](https://docs.aws.amazon.com/ses/latest/APIReference-V2/API_GetAccount.html)

## 5. Architecture decisions

Use SES v2 through a backend-only Boto3 client. Mock mode is the default in development. Use short-lived workload credentials in deployed environments. Separate sending, provisioning and SNS publishing identities. Set the region explicitly and validate the expected AWS account. Run synchronous SDK calls through a bounded thread executor. Use separate clients for administrative reads and submission. For submission configure standard retries with total_max_attempts=1 and explicit connect/read timeouts. A lost response can follow acceptance. SendEmail exposes no client idempotency token. Local uniqueness prevents duplicate preparation but cannot resolve that ambiguity. [SDK request](https://boto3.amazonaws.com/v1/documentation/api/latest/reference/services/sesv2/client/send_email.html) · [SDK retries](https://boto3.amazonaws.com/v1/documentation/api/latest/guide/retries.html)

## 6. School sender workflow

1. Authenticated school admin registers an exact From address. Derive school from the session. Require verified ownership of Reply-To or leave it unset. Reserve the canonical provider identity exclusively for that school. Reject cross-school domain or subdomain overlaps unless separately reviewed.
2. Provision one deterministic opaque tenant per school, a verified identity and a configuration set with the approved SNS destination. Associate resources with that tenant. Persist provider references only after confirming account, region and ownership. Reconcile partially provisioned resources by stable name.
3. Return DNS instructions for custom domains. For public mailbox providers, offer mailbox verification only where sending policy and aligned authentication can be met. Otherwise offer that verified mailbox as Reply-To with a separately authorized school-controlled From domain. Keep sending disabled until the school supplies a usable identity. Never substitute a WebKoder address.
4. Synchronize identity status and DKIM readiness, tenant sending status and resource associations. Set default under the existing school/channel constraint. Revocation disables the local sender immediately and invalidates cached readiness. Recheck immediately before submission. Pause and reconcile any in-flight attempt.

## 7. Proposed database and API contracts

DESIGN. Use the next available numbered migration after rechecking the head. Add a school-to-provider binding with unique (account, region, tenant name) and one active binding per school. Associate identity ARN and configuration set with the binding through same-school composite keys. Enforce exclusive provider identity assignment. Add readiness_checked_at and revocation metadata. Existing rows default to inactive for SES until validated. Use existing delivery attempts for correlation where possible. Require an opaque globally unique attempt reference, a durable link to the originating invitation or reminder and school-scoped composite FKs. Store acceptance message ID separately. Add a minimized SNS receipt table with unique (topic ARN, SNS message ID), resolved school and attempt, event kind, event time and processing result. Apply forced RLS and verify same-school references. Store neither raw email bodies nor tokens.

Proposed admin endpoints under `/api/v1/email-senders`: POST register, GET list/status, POST /{id}/sync, POST /{id}/default and POST /{id}/revoke. Inputs are school-owned address/display name and optional Reply-To. Provider tenant, ARN and account are server derived. Return local ID, status, required DNS records and last check. Return 404 for inaccessible IDs, 409 for conflicting claims, 422 for invalid input and a bounded unavailable response for AWS outages. Provisioning that sends verification mail requires separate real-world approval.

## 8. Dependency-ordered implementation plan

All file names below are proposals unless listed in section 2. Each stage has a separate review and test gate.

### 03A · Configuration and provider adapter

- **Objective and dependencies.** Establish a mockable boundary using `core/config.py`, the backend manifest and the existing transport result. Depends on region/account decisions for deployment only.
- **Files, steps and contract.** Add `services/ses_provider.py`, update config and requirements, add `tests/test_ses_provider.py`. Validate enabled flag, region, account and deadlines. Expose typed health/readiness and send operations. Construct one ToAddress, explicit FromEmailAddress, ReplyToAddresses if approved, Content.Simple with UTF-8 text and escaped HTML, ConfigurationSetName, TenantName and EmailTags containing opaque correlation. Map MessageId to acceptance. No migration or public route.
- **Test and acceptance.** With Botocore Stubber verify exact payload and disabled behavior. Test explicit rejection, throttling, invalid identity, account pause, access denied, timeout and ambiguous 5xx. Confirm only one submission wire attempt under lost response. Mark ambiguous transport failures UNKNOWN_OUTCOME. Return retry eligibility only for definite nonacceptance; caller owns scheduling.
- **Rollback and exclusions.** Disable adapter and retain attempt history. No credentials in frontend, live sends, provisioning or queue consumer.

### 03B · Sender and tenant management

- **Objective and dependencies.** Build on 03A, SchoolSenderIdentity and SchoolNotificationSetting. Enforce exclusive ownership and regional readiness. Add `services/ses_sender_service.py`, `api/v1/email_senders.py`, router mount in `main.py`, model/migration from section 7 and sender API/DB tests.
- **Steps and contract.** Implement section 6 and admin endpoints. Use CreateTenant/GetTenant, CreateEmailIdentity/GetEmailIdentity and CreateTenantResourceAssociation. List associations to verify state; use separate approved provisioning authority for configuration sets and destinations. Owner proof must link the requesting school to the claimed identity even if SES has already verified it in the account. A verified shared AWS resource alone is insufficient proof.
- **Test and acceptance.** Two-school ownership conflict, concurrent default selection, pending DKIM, stale status, paused tenant, public-mailbox limitation, unauthorized sync, partial AWS success followed by DB rollback and repeated registration. Each attempt resolves only resources belonging to the authenticated school.
- **Rollback and exclusions.** Disable local binding first. Retain DNS and cloud resources for operator inspection. No automatic deletion or live DNS mutation.

### 03C · Verification email transport

- **Objective and dependencies.** Connect 03A and 03B to direct, bulk, admission and reminder verification intents. Modify `services/email_verification_service.py`, `services/bulk_email_verification_service.py`, `api/v1/email_verification.py` and relevant tests. Reuse reminder records and idempotency keys.
- **Steps and contract.** Bind a transport instance to an immutable server-selected school, sender, tenant, configuration set and attempt reference; enforce school equality on send_verification_link. Preserve the mock protocol. Generate a fresh challenge only after eligibility, sender readiness and suppression checks. Commit digest, attempt, correlation and claimed state before external I/O. Keep raw link only in memory. Require an owned transaction boundary. Direct challenge creation must follow the same durable prepare/dispatch contract before enabling the real adapter. Reminder dispatch must recheck invitation acceptance, reminder number, cancellation and ownership immediately before send.
- **Failure handling and tests.** If the process dies across the send boundary, retain uncertainty. An expired challenge can be replaced by an explicitly authorized new invitation after reconciliation. Test rollback before commit, crash before/after provider response, stale sender, changed guardian email, suppressed recipient, disabled school, HTML escaping and cross-school sender swaps. Acceptance requires one attempt binding, no tokens in persisted payloads and no automatic uncertain resend.
- **Rollback and exclusions.** Switch transport to unavailable and preserve queued work. No generic retry daemon, attendance, fees or payments.

### 03D · SNS event authentication and reconciliation

- **Objective and dependencies.** Extend DeliveryOutcomeReconciler and EmailSuppression after the attempt binding exists. Add `api/v1/ses_events.py`, `services/sns_verification.py`, receipt migration and tests. Proposed public POST /api/v1/providers/ses/events accepts the signed SNS envelope with raw delivery disabled.
- **Steps.** Bound message size, accept only the configured account, region and exact topic ARN. Use the documented canonical SNS signature validation for each supported message type, verify trusted signing certificate chain and HTTPS SNS host, reject redirects and untrusted certificate URLs. Require signature version 2 on the configured topic. Confirm subscriptions only through an approved authenticated control-plane step. Never follow a supplied subscription URL blindly.
- **Correlation and transaction.** After signature verification, resolve opaque correlation through a narrowly privileged lookup under the approved 02E model. Match SES mail.messageId if recorded and check tenant, configuration set, destination and sender against the stored attempt. A tag alone never authorizes school context. Lock the attempt, insert the deduplicated receipt and update invitation, delivery, reminder and suppression atomically. Respond 2xx after commit or duplicate recognition; return transient failure on database outage. Quarantine authenticated unmatched events for bounded replay, including events arriving before send response persistence.
- **Mapping and tests.** Send → accepted; Delivery → delivered; DeliveryDelay → record delayed, no resend; transient bounce → record failed attempt without permanent suppression; permanent bounce/complaint → school suppression and reminder cancellation. Preserve email ownership separately. Terminal suppression dominates later acceptance; delivery dominates earlier acceptance; missing events leave uncertainty. Use allowlisted reason codes. Test invalid signatures, spoofed topic, duplicate envelopes, repeated semantic events with different IDs, out-of-order delivery/complaint, and cross-school mismatch. Acceptance requires replay-safe state and no suppression spillover.
- **Rollback and exclusions.** Pause consumer intake with a retryable response and retain receipt evidence; coordinate SNS retention/redrive separately. No public unverified event fallback.

### 03E · Integration and security review

- **Objective and dependencies.** Exercise 03A–D with the existing verification suites, isolated PostgreSQL/Redis, SDK stubs and synthetic signed SNS fixtures. Add `tests/test_ses_integration.py`. No new production API or migration.
- **Steps and acceptance.** Test migrations on existing sender/invitation data, forced RLS and composite keys with two school roles, credentials denied across privilege boundaries, provider-disabled boots, DNS rotation/revocation, admission transaction rollback and webhook replay. Cover a synthetic 50-school run with multiple guardians and skewed demand. Record actual counts and timings. Include portal regression tests and inspect application/proxy logs for synthetic token leakage.
- **Rollback and exclusions.** Run the disable-and-reconcile rehearsal. Approve staging only after signature, tenant isolation, SDK single-attempt behavior and 02E evidence pass. No customer data, actual mail, paid resource or production load test.

## 9. Security requirements

Give runtime only required read and send permissions. Scope ses:SendEmail to the authorized identity resources and applicable From conditions. Validate IAM action/resource/condition support per operation. Use separate provisioning authority and restrict SNS topic publication to SES with source account and source ARN constraints. Disable tracking of opens/clicks for verification links. Keep addresses, link bodies and tokens out of tags, API diagnostics and metric labels. Use tenant-level SES suppression where approved and retain local school suppression as the mandatory pre-send guard. [IAM actions](https://docs.aws.amazon.com/service-authorization/latest/reference/list_amazonses.html) · [Tenant suppression](https://docs.aws.amazon.com/ses/latest/dg/sending-email-suppression-list-tenant-level.html)

## 10. Testing strategy

Use SDK request stubs for API shapes, a controlled HTTP transport for transmission ambiguity and real isolated PostgreSQL for locking and RLS. Signed SNS fixtures must exercise certificate trust and canonicalization; mocking the verifier alone cannot validate authenticity. Approval for any later live simulator send is separate. This document contains planned checks and historical evidence only.

## 11. Estimated operational costs

DESIGN example in USD, à la carte, 50 tenant-months, 60,000 recipient emails/month, no attachments. Base outbound $6.00, tenant fee $0.25 and tenant volume $0.30: approximately **$6.55/month** before SNS, compute, logs, transfer, taxes or optional services. At 180,000 recipient emails the same assumptions give **$19.15**. Count guardian recipients and reminders, not enrolled students. Free allowances and bundled pricing plans excluded. Confirm selected account plan, region and sending mix before budgeting. [AWS SES pricing](https://aws.amazon.com/ses/pricing/)

## 12. Infrastructure prerequisites

Approved AWS account and region, scoped workload and provisioning roles, account sending enabled, sufficient daily/rate quota, school-controlled DNS, verified identity and tenant associations, regional configuration set, SNS event destination with topic policy, authenticated HTTPS subscriber, monitoring and operator access for quarantine. Verify eligibility for production access separately from identity verification. Resource creation, subscription confirmation, DNS mutation and live sends require authorization.

## 13. Overall acceptance

With one disabled and one enabled school, only the approved sender can submit for the enabled school. A changed address or revoked guardian stops submission. A timeout cannot cause an automatic duplicate. Valid SNS delivery evidence resolves the correct attempt even after a lost response. A complaint suppresses only the affected school's contact. Every state change is attributable to a school, attempt and authenticated source.

## 14. Operational rollback

Disable new SES submissions, preserve eligible intents and continue verified event ingestion for outstanding attempts. Reconcile uncertain submissions before re-enabling. Keep new tables readable during rollback, retain provider correlations and never reset uncertain attempts to pending as part of a downgrade.

## 15. Instructions for the coding model

Read the tracker and 02E gate again at implementation time. Follow 03A–E in order. Confirm names against the installed SDK service model, record dependency versions actually tested and implement additive migrations under the next available number. Report tests and limitations after each stage. Leave general outbox consumption, workers, Beat, scheduling, business event hooks, push, SMS and WhatsApp to their assigned components.

## 16. Decisions and blockers

Owner decisions: AWS account and region, à la carte versus bundled pricing, DNS ownership policy, school Reply-To policy, event retention period and who approves provisioning. Engineering blockers: representative 02E role and proxy validation, trustworthy global correlation lookup and consistent commit-before-send semantics. UNKNOWN: actual account sandbox status, SES limits, DNS records, IAM grants, deployed suppression settings and provider delivery. No AWS account was contacted for these facts.

## 17. Official API and event references

Reviewed 8 December 2026. The links above support regional, identity, authentication, pricing, suppression and retry decisions. Use these contracts for the implementation:

- [SES v2 API operations](https://docs.aws.amazon.com/ses/latest/APIReference-V2/API_Operations.html) and [Boto3 SESv2 client](https://boto3.amazonaws.com/v1/documentation/api/latest/reference/services/sesv2.html).
- [CreateTenantResourceAssociation](https://docs.aws.amazon.com/ses/latest/APIReference-V2/API_CreateTenantResourceAssociation.html) and [SendEmail fields, errors and result](https://docs.aws.amazon.com/ses/latest/APIReference-V2/API_SendEmail.html).
- [Configuration-set SNS event destination and publishing permissions](https://docs.aws.amazon.com/ses/latest/dg/event-publishing-add-event-destination-sns.html) and [SES event record contents](https://docs.aws.amazon.com/ses/latest/dg/event-publishing-retrieving-sns-contents.html).
- [SNS message signature verification](https://docs.aws.amazon.com/sns/latest/dg/sns-verify-signature-of-message.html) and [SNS pricing](https://aws.amazon.com/sns/pricing/).
