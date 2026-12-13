# 02E staging cutover and verification

## State

The approved principal-per-school design has a local implementation. Keep operational 02E marked BLOCKED until representative staging closes the evidence gaps in this runbook. The application supports staging the code and the additive migration before switching traffic.

## Provision and register

Use separate PostgreSQL login roles for each school API and school worker, plus distinct logins for ordinary login lookup, platform login, platform operations and public token operations. The Super Admin provisioning bridge can use a separate login registered for platform operations with provisioning-only grants. Keep schema and database ownership with the migration identity. Runtime logins must have independent membership, with shared grants only through restricted non-login groups. Use a separate secret for every login.

Run the numbered migration runner under the migration identity. Migration 019 creates the protected registry and lookup functions. It does not change existing tenant policies. Connectors read their credentials from deployment secrets. Keep the principal registry list separate from credentials. Each registration includes role and purpose. School and worker registrations also include school_id and tenant_id matching a tenant record.

Run `python -m app.cli.configure_database_principals` with `DATABASE_PRINCIPAL_REGISTRY` and `MIGRATION_DATABASE_URL` in the migration job. Before cutover, inventory and apply explicitly reviewed API, worker, platform and bridge table and sequence grants. Check existing default privileges, legacy role memberships, shared catalog access, foreign keys across tenant-owned tables, view ownership and executable definer functions. Confirm every active school has the required registrations. Preserve the existing per-tenant constraints and verify school ownership on references for each supported write path.

## Staging cutover

Pause affected traffic and workers. Back up the staging database and record the previous configuration. Run the registration command with `--enable-policies`. This installs per-operation RLS, enforces the authenticated database login as school identity and limits access to the token functions. Apply afterward only from the migration identity. Confirm the scope and readiness checks for each login before reopening staging traffic.

Enable `DATABASE_PRINCIPAL_ROUTING=1` in both ERP and the Super Admin bridge. Configure `DATABASE_SCHOOL_URLS` and `DATABASE_WORKER_URLS` as school-ID-to-URL JSON maps. Provide `DATABASE_LOGIN_URL`, `DATABASE_PLATFORM_LOGIN_URL`, `DATABASE_PLATFORM_URL`, and `DATABASE_TOKEN_URL`. Configure the bridge with its registered `ERP_DATABASE_URL`. Keep migration credentials out of long-running processes. Make sure any external pooler preserves the authenticated database role. The reference implementation opens connections on demand and caps concurrent database sessions at 20 per API process. Measure that limit with the deployed worker count before rollout.

## Evidence to close the gate

- Verify the actual historical baseline schema and execute a clean numbered migration run from it. The repo test fixture builds the model schema and applies notification migrations. Revision 001 assumes existing academic and school tables. A representative pre-migration schema has not been established by that fixture.
- Exercise role assignment, login with and without school code, school A/B reads and writes including fees, cross-school references, portal operations, platform admin, the provisioning bridge, 04A and public token preview and consume. Include nonmatching tenant claims, inactive schools, stale credentials and pooled connection reuse. Audit all qualified grants and catalog policy coverage before sign-off.
- Rehearse credential rotation with replacement logins and registration, secret rollout, retirement of old sessions and verification of old access removal. Test provisioning and deactivation for a new school.
- At the reverse proxy, configure verification route access logs to record only the normalized path plus safe status and timing fields. Exclude raw URI, full request line, arguments, request body and Referer on verification paths. Disable request capture on those paths in tracing and error reporting. Run synthetic token canaries through preview, confirmation, legacy query links and errors. Check edge, application, error, tracing and retained logs.
- If staging fails, stop the affected traffic. Restore a compatible staging snapshot and matching app configuration for diagnosis. Keep operational traffic gated until a secure cutover is verified. Record the revision, redacted grants, run outcomes and any restored state in the 02E report.
