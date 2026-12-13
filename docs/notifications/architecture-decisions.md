# Notification architecture decisions

## Approved architecture

The existing FastAPI and Next.js applications use PostgreSQL and async SQLAlchemy. PostgreSQL holds durable notification intents and delivery state. Amazon SES is the approved future provider for transactional email, Firebase Cloud Messaging provides push notifications, and Celery and Redis will run background work.

Every email must use the school's verified sender identity. Recipient resolution, persistence and provider events must enforce school scope. Production notifications and external changes require explicit authorization.

## Bulk verification recovery

A bulk job completes when every snapshot item has reached a terminal state. Immediate pagination and deferred work are reported independently, so clients can stop paging while quota-deferred work remains.

Recovery reuses the existing school-scoped job lock, invitation row, quota service and outbox keys in one transaction. A retry checks live guardian eligibility before reserving quota. Reusing the deferred invitation preserves its identity across quota windows. Creating a replacement invitation would leave a stale row and split the audit history.

Scheduler wiring belongs to 04B. Existing service and API entry points can resume a bulk job using its job ID.

## Verification links and portal read models

New links carry tokens in URL fragments so incoming HTTP request URLs omit the token. The confirmation page sends the token in a request body, removes it from the address bar and requires an explicit confirmation. Existing query-form links remain accepted for compatibility. Deployment access log redaction remains a 02E requirement.

The school dashboard reuses the dry-run eligibility calculation and reads durable bulk jobs. The parent's banner derives its status from the authenticated identity and current registered contact. These reads add no migration and expose no token data.

## Database deployment boundary

Production migration and bootstrap use a separate database role. Application startup rejects a runtime role that can act as an application table owner. Migration 017 tightens definer search paths and public execute grants without changing the school policies.

The ordinary tenant runtime role should be unable to grant itself platform access. The current shared role and mutable settings do not enforce that boundary. Approve the separate privilege model and verify it on representative staging before enabling delivery integrations.

## Email provider deferral and processing boundary (9 December 2026)

Component 03 is DEFERRED until the internal workflows and communication dashboard are complete. The tracker gives the approved dependency order. Each component requires its own planning-model plan and explicit approval before the coding model implements and verifies it. Recheck applicable security gates at each handoff.

Business modules commit school-scoped intents alongside their domain changes. The processor owns claiming, policy checks, attempts and reconciliation. Only the transport adapter knows the provider. Preserve the existing verification transport contract for its callers and carry the selected school sender and attempt identity into the adapter.

Use an explicitly selected, network-free mock for isolated development and tests. Record simulation provenance and isolate simulated effects from operational history, suppression and metrics. Production delivery fails closed when a real provider is unavailable. Existing verification, sender and guardian authorization rules apply to both modes. SES configuration, credentials, resource creation and live delivery remain deferred.
