# 08 Firebase Push implementation plan

## Scope

Build the first backend slice for optional guardian push notifications. Source events are new 05B attendance alerts and 07B payment confirmations. The existing in-app feed remains the place to view details. This slice uses the restricted 04B simulation worker and an FCM validation-only adapter. Browser enrollment, deployed Firebase credentials and live delivery require a subsequent verification pass.

## Implementation sequence

1. Add a school-scoped device registry and authenticated parent enrollment and revocation endpoints. Require explicit opt-in, prevent a token from being reused across accounts, and restrict access with PostgreSQL RLS. Store only a token fingerprint in the simulation.
2. Queue one durable push intent per registered device and new in-app notification when the simulation flag is enabled. Recheck device ownership, revocation and current in-app and push preferences before recording a simulated outcome.
3. Build an FCM HTTP v1 adapter that validates a fixed, generic payload. Exercise that adapter independently with a fake HTTP transport. The simulation worker records local eligibility outcomes without contacting the provider.
4. Verify the feature flag, token ownership and revocation, retry-safe intent creation, tenant policies, and provider payload. Record remaining browser and staging scenarios in the final verification checklist.

## First implementation and verification

- Migration 020 adds the device registry. The isolated parent API uses `POST /api/v1/parent/push-devices` with an explicit consent field and returns a device ID for later revocation through `DELETE /api/v1/parent/push-devices/{device_id}`.
- The local API and the 04B worker require `NOTIFICATION_PUSH_SIMULATION_ENABLED=1` in the existing simulation configuration. Apply migration 020 before enabling it. The API role needs select, insert and delete on the device registry. The worker only needs select for that table.
- The worker records simulation results in the outbox. Pending work carries an internal device ID, and revoking and reenrolling the same installation creates a new ID. The provider adapter runs independently and always requests validation-only.
- Twenty-three offline tests passed across push, scheduler and outbox suites. The device schema compiled for PostgreSQL. Migration execution, worker and broker integration, browser opt-in, device delivery and representative staging checks remain open in the [final QA checklist](../final-verification-checklist.md).

## References

- [Firebase Cloud Messaging HTTP v1](https://firebase.google.com/docs/cloud-messaging/send/v1-api)
- [Firebase message validation API](https://firebase.google.com/docs/reference/fcm/rest/v1/projects.messages/send)
- [Firebase web SDK and VAPID setup](https://firebase.google.com/docs/cloud-messaging/web/get-started)
