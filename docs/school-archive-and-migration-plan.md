# School archive, safe deletion and legacy migration

## Objective

Repair the local ERP notification schema while preserving all existing school data. Replace direct permanent deletion with a reversible archive and a separately authorized purge.

## Execution order

1. Inventory the live schema, migration ledger, legacy notification shape and row counts using read-only queries. Take a PostgreSQL custom-format backup outside the repository. Restore to an isolated database and compare the source with the restore before changing the local ERP database.
2. Upgrade the legacy notification schema and run the missing notification migrations in dependency order. Preserve original notification columns and records, fail on ambiguous ownership, and compare counts and data before commit. Rehearse on the restored copy first. Stop on an unexpected schema or failed validation.
3. Add reversible archive and restore to the platform console. Block archived access and prevent renewal from reactivating an archived school. Start a fresh 30-day recovery period on every archive. Require explicit restore before normal use.
4. Gate permanent deletion on the platform owner's current password, exact school code, a completed recovery period and verified backup evidence. Retain financial and audit records by blocking deletion of schools with retained financial data and preserving audit history. Enforce checks on the server, serialize concurrent operations and record the outcome. Review the standalone bridge for alternate deletion or reactivation paths.
5. Verify preservation, archive, restore, blocked and successful purge scenarios using disposable data, including a second school. Run frontend and backend checks. Record pending staging tests and the recovery procedure. Never test a deletion against an existing local school.

## Recovery

Abort on a failed preflight or rehearsal. Roll back the migration transaction on mismatch. Keep the verified original dump for recovery and restore it into a separate database for review before any replacement of the source.

## Operator handoff

- The local ERP migrated from 011 to 021 on 11 December 2026. A custom-format PostgreSQL dump was restored in isolation. All 152 original public tables matched before the upgrade. The rehearsal preserved the original business rows. The newly migrated local database and rehearsal matched immediately after the upgrade. A second migration run on the rehearsal applied zero changes.
- For another installation with a complete 001 through 011 history, first restore a fresh dump in isolation. From `backend`, use `python -m app.cli.upgrade_legacy_notifications` for a rollback-only check. Use `--apply` on the restored copy, compare source data and validate school ownership before applying to the intended installation. Migration 013 retains the legacy table under `notification_history` and copies mapped rows into the current schema. Unknown layouts and unmapped recipients stop the transaction.
- In Super Admin, use Manage → Archive school. An archived school can be restored through the Archived filter and Manage → Restore school. The database starts a new 30-day window each time a school is archived. There is no automatic purge at expiry.
- After the window, use Manage → Delete permanently, type the exact school code and re-enter the current owner's password. Financial, protected audit or unclassified dependencies can require continued archival. The standalone control plane rejects direct deletion. The bridge checks the archive and deletion audit during replay.
- For production, provision an absolute private `SCHOOL_PURGE_BACKUP_DIR` on durable storage with access limited to the service account. Use mode 0700 on POSIX and verify the Windows folder ACL separately. An explicit local development environment defaults to `~/.webkoder/school-backups`. The compressed files contain sensitive records including credential hashes. Restrict access, encrypt the storage and apply the approved retention policy.
- Before purge, the service writes a gzip-compressed JSON export of the selected database rows, flushes it and verifies it by reading it back. The platform audit entry holds the backup filename and SHA-256 of the decompressed bytes. Check the digest and tenant ID before recovery. Each item in the `rows` map is a list of PostgreSQL JSON row strings. Reconstruct records in an isolated matching schema in dependency order and review ownership and counts before any live recovery. External attachments require the storage backup. A purge blocked after export can leave a private backup for operator review.
- Manual browser QA, production permissions, export recovery, concurrent restore and purge, and two-store bridge replay are tracked in the [final QA checklist](final-verification-checklist.md).
