# Email operations runbook

For the person who deploys and runs WebKoder. It covers the database, the email worker, go-live, monitoring and recovery. Run the Python commands from `backend/` on the server. DNS steps for schools are in the [school sender DNS guide](school-sender-dns-guide.md).

## How an email is sent

1. Someone changes a record, such as an attendance register. The API saves an event in `notification_outbox` in the same transaction.
2. The worker turns the event into one message per parent. It checks consent, permissions, preferences and the verified address.
3. Just before sending, the worker reads the record again, writes the email and gives it to Amazon SES. A message that is out of date is dropped.
4. SES reports deliveries, bounces and complaints through SNS to an SQS queue. The worker reads the queue and updates each email.

The API never sends email. The worker is the only process that does.

## 1. Database

### Logins

| Variable | Used by | Login and port |
| --- | --- | --- |
| `MIGRATION_DATABASE_URL` | Migrations only | `sms_migrator`, owner of the tables. Session pooler, port 5432 |
| `DATABASE_URL` | API and worker | `sms_app_runtime`, restricted. Transaction pooler, port 6543 |
| `DATABASE_SCHOOL_URLS` | API | One login per school |
| `DATABASE_WORKER_URLS` | Worker | One login per school, separate from the API's |
| `DATABASE_TOKEN_URL` | API and worker | Verification links and SES events |
| `DATABASE_LOGIN_URL`, `DATABASE_PLATFORM_LOGIN_URL`, `DATABASE_PLATFORM_URL` | API | Sign-in and platform administration |

The last four rows apply when `DATABASE_PRINCIPAL_ROUTING=1`, which live email needs in production. Setup is in the [02E cutover guide](02e-staging-cutover.md).

Supabase pooler:

- Every user name ends with the project reference: `<role>.<project ref>`.
- A transaction pooler cannot keep prepared statements, so WebKoder turns that cache off. `DATABASE_TRANSACTION_POOLER=auto` detects Supabase port 6543. Set it to `1` for any other transaction pooler.
- Never run migrations through port 6543.

### Apply the migrations

`scripts/start_prod.sh` applies pending migrations every time the API starts. Do steps 1 to 3 before you deploy new code.

1. Stop the worker.
2. Back up the database.
3. Run `python -m app.cli.migration_preflight`. It only reads. Fix every blocker it prints.
4. Run `python -m app.db.run_migrations`, or start the API.
5. With principal routing, run `python -m app.cli.configure_database_principals --enable-policies` again, with `DATABASE_PRINCIPAL_REGISTRY` set. New tables have no login policies until you do.
6. Give the per-school logins their rights on the new tables:
   - worker logins: the full list in `WORKER_ROLE_SQL_TEMPLATE` in `backend/app/db/runtime_security.py`
   - school logins: select, insert, update and delete on `exam_schedules` and `exam_schedule_papers`; select, insert and update on `result_publications`; select and insert on `fee_payment_reversals`
7. Start the worker.

The numbered migrations change an existing WebKoder database. They cannot build an empty one. For a new environment, restore the schema of an existing database first.

### Migration 024

It adds four tables (`exam_schedules`, `exam_schedule_papers`, `result_publications`, `fee_payment_reversals`) and new columns on settings, fee ledgers, homework and notices. It deletes nothing. Each new table has forced row-level security, the immutable-school trigger and composite school keys.

It marks every fee due date as confirmed except 31 December. WebKoder used to fill in that date by itself, so nobody may be reminded about it until an administrator confirms the real date on the fee page.

To undo it: `python -m app.db.run_migrations --revert 024_school_communications`. This works only while 024 is the latest migration and no school has used its features. After that, restore the backup.

## 2. Worker server

Run one worker for the whole platform. Two workers cannot send the same email twice, but together they can exceed the SES send rate.

### Settings

Put these in `/etc/webkoder/ses-worker.env`, owned by root with mode 0600:

```
ENVIRONMENT=production
DATABASE_URL=...
DATABASE_TRANSACTION_POOLER=auto
DATABASE_PRINCIPAL_ROUTING=1
DATABASE_WORKER_URLS='{"<school id>": "<url>"}'
DATABASE_TOKEN_URL=...
JWT_SECRET_KEY=...
STORAGE_PRESIGN_SECRET=...
EMAIL_VERIFICATION_BASE_URL=https://<portal address>

SES_ENABLED=1
SES_REGION=...
SES_EXPECTED_ACCOUNT_ID=...
SES_CONFIGURATION_SET=...
SES_EVENTS_TOPIC_ARN=...
SES_EVENTS_QUEUE_URL=...
SES_ALLOW_SANDBOX=0
SES_LIVE_SENDING=0
SES_DISPATCH_SCHOOLS='{"<tenant uuid>": "<school id>"}'
SES_SCHOOL_DAILY_LIMIT=2000
SES_METRICS_NAMESPACE=WebKoder/Email
AWS_DEFAULT_REGION=...
```

- Use the API's values for `JWT_SECRET_KEY` and `STORAGE_PRESIGN_SECRET`. The application does not start without them.
- For AWS access, prefer an instance role with the policies in `app_policies()` in `backend/app/cli/provision_ses_infrastructure.py`. Otherwise add the application user's access key to this file.
- Do not keep a `backend/.env` on the server. The application reads it for any variable that is missing, including the migration login.

### Install

```
sudo install -d /etc/webkoder
sudo install -m 0600 -o root ses-worker.env /etc/webkoder/ses-worker.env
sudo cp /opt/webkoder/backend/scripts/webkoder-ses-worker.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now webkoder-ses-worker
```

The unit expects the code in `/opt/webkoder`, a virtual environment in `backend/.venv` and a `webkoder` user. Change it if yours differ.

In containers, run `bash scripts/start_ses_worker.sh` as a separate service with one replica. Set the same variables, without the single quotes around the JSON values. Use the health command below as its health check.

| Command | Purpose |
| --- | --- |
| `python -m app.workers.ses_dispatch` | Run the worker |
| `python -m app.workers.ses_dispatch --once` | One pass, then stop. Exits non-zero if a step failed |
| `python -m app.workers.ses_dispatch --health` | Exits 0 while the worker is alive. Run it with the worker's own settings |
| `python -m app.cli.email_go_live_check` | Reads the setup and prints what still blocks sending |

### Stopping and restarting

A normal stop (SIGTERM) finishes the current email first. If the worker is killed, the next one recovers its work after 60 seconds. An email that SES may already have accepted is held for checking, not sent again.

## 3. Go-live

Start with one school.

1. AWS grants SES production access. See the [draft request](ses-production-access-response.md).
2. Finish section 1, with principal routing on for the API and the worker.
3. Create the alarms, with the AWS account owner's approval:
   `python -m app.cli.provision_ses_infrastructure --profile <profile> --region <region> --account <id> --alarms --alarm-email <address>`
   Then confirm the subscription email that AWS sends. This command also gives the application user the right to publish worker metrics.
4. Start the worker with `SES_LIVE_SENDING=0`. It reads SES events and sends nothing.
5. Prepare the school:
   - its sender shows "verified" on the Email senders page
   - its email choices are set in School communication, under Settings
   - its real fee due dates are confirmed on the fee page
   - its two activation switches are on: `email_enabled`, and `auto_external_dispatch_enabled` inside the `email_verification` part of `metadata_json`. Both are in `school_notification_settings` and are off by default. They have no screen yet.
6. Put the school in `SES_DISPATCH_SCHOOLS` and run `python -m app.cli.email_go_live_check`. Continue only when it prints "Ready for go-live".
7. With written authorization, set `SES_LIVE_SENDING=1` and restart the worker.
8. Check the "Sent emails" tab and the alarms for a day before you add another school.

WebKoder queues no email for a school until both switches are on and a sender is verified. After that it does, so do steps 5 to 7 close together. On its first run the worker also turns old absence and payment events into notices in the parent portal. Events older than two days make no email.

## 4. Monitoring

Worker metrics are counts only. They name no school or person.

| Alarm | Meaning | First step |
| --- | --- | --- |
| `webkoder-worker-silent` | No sign of life for 30 minutes | Check the service and its log. Check AWS access |
| `webkoder-worker-failures` | A step failed in three 5-minute periods in a row | Search the log for "failed" |
| `webkoder-email-backlog` | An email has been due for over an hour | Check the SES quota, school limits and sender status |
| `webkoder-emails-held` | 10 or more emails have an unknown result | Check that SES events are arriving |
| `webkoder-ses-quota` | 80% of the 24-hour quota is used | Ask AWS for more quota, or lower the school limits |
| `webkoder-ses-events-age` | An SES event has waited over 30 minutes | Check that the worker runs and can reach the database |
| `webkoder-ses-events-dlq` | An event failed 5 times | See "Events in the dead-letter queue" |
| `webkoder-ses-bounce-rate` | Bounces reached 5% | Stop sending. Find the school with bad addresses |
| `webkoder-ses-complaint-rate` | Complaints reached 0.1% | Stop sending. Find the emails that parents reported |

Read the log with `journalctl -u webkoder-ses-worker`. It holds counts, IDs and error types, and never email addresses, message text or keys. Useful lines:

- `SES dispatch skipped`: the account check failed. The line shows which part.
- `School … reached its 24-hour email limit`: the rest goes out when the limit allows.
- `Sender status changed`: a domain gained or lost its verification.
- `Worker step failed`: the step, the school and the place in the code.

## 5. Fixing problems

**An email failed.** Open School communication, then "Sent emails". The reason is shown. Fix the cause and choose Retry. Retry is offered only where a second try can work. A retried email is checked again, so old news is still dropped.

**An email shows "Being checked".** SES did not answer, so the email may have been sent. The worker decides from SES events. After 6 hours without a trace, and with proof that events were arriving, it sends the email again. Do not change these rows by hand.

**Events in the dead-letter queue.** Find the cause in the log, usually the database or a wrong topic setting. Fix it, then use "Start DLQ redrive" on the dead-letter queue in the SQS console. Repeated events are ignored, so a redrive is safe. Messages are kept for 14 days.

**A sender lost its verification.** The worker checks verified domains every day and the others every hour. If a school removes its DNS records, its sending stops. Once the records are back, "Check status" on the Email senders page restores it. Then retry the failed emails.

**A parent's address is blocked.** After a permanent bounce or a complaint, WebKoder never writes to that address again for that school. There is no screen to lift this. Ask the parent for another address.

**AWS paused sending.** The worker notices and waits. Emails stay in the queue. Fix the cause with AWS. Sending resumes without a restart.

## 6. Stop sending

| Goal | Action |
| --- | --- |
| Stop everything | Set `SES_LIVE_SENDING=0` and restart the worker. SES events are still read |
| Stop one school | Remove it from `SES_DISPATCH_SCHOOLS` and restart the worker |
| Stop at once | `sudo systemctl stop webkoder-ses-worker` |

Queued emails wait, and the ones that become too old are dropped when sending resumes.

## 7. Limits that protect the account

- The worker sends only from the expected AWS account and region, with production access.
- It never goes above the SES 24-hour quota or send rate.
- Each school has a 24-hour limit, `SES_SCHOOL_DAILY_LIMIT`. A school can lower its own limit but not raise it.
- Only a sender with proven DNS ownership and active DKIM can send. Its saved status is checked again just before each email.
- In quiet hours only payment receipts and address verification emails go out.
