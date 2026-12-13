# Notification development handoff

Component 04A implements bounded, single-school processing for verification invitations and reminders. Disposable PostgreSQL and Redis verification covered the restricted-role claim path, interrupted submissions, simulation and migration 018. See the [04A report](04a-transactional-outbox-implementation-report.md).

Component 04B adds separate worker and Beat processes for disposable verification. See the [04B report and startup guide](04b-worker-scheduler-implementation-report.md). Components 05A and 05B add explicit attendance finalization and in-app guardian absence alerts. See the [05A and 05B report](components-05a-05b-attendance-report.md). Components 06A and 06B add reliable manual reminders and opt-in automatic monthly scans in simulation. See the [06A report](component-06a-fee-reminder-reliability-report.md) and [06B report](component-06b-automatic-fee-reminders-report.md). The next roadmap component is 07A Payment Workflow Reliability.

The approved 02E identity boundary is implemented locally. Representative staging grants, credential rotation and legacy-token proxy log protections remain open. Follow the [staging cutover runbook](02e-staging-cutover.md) before enabling operational processing. See the [02E report](02e-database-security-and-deployment.md).

Component 03 Amazon SES remains DEFERRED until after 09. Follow the [implementation tracker](implementation-tracker.md) one component at a time.

Add pending verification for each new module to the [final module verification checklist](../final-verification-checklist.md). The final QA pass will rerun the implemented modules and close the recorded checks.

07A adds shared payment posting with verified capture checks. 07B adds in-app guardian payment confirmations and receipt links. See the [07A report](component-07a-payment-workflow-reliability-report.md) and [07B report](component-07b-payment-confirmation-report.md). 08 adds the push simulation foundation. Browser enrollment, live Firebase integration and end-to-end verification remain open in the [08 plan](component-08-firebase-push-plan.md).

09 adds a read-only Communications page for school admins. See the [09 plan](component-09-communication-dashboard-plan.md) and the final QA checklist for pending browser and staging verification.
