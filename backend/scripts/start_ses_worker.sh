#!/usr/bin/env bash
set -euo pipefail

# SES worker: drains signed SES events from SQS into PostgreSQL and, only when
# SES_LIVE_SENDING=1, dispatches queued verification emails. Run one instance.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${BACKEND_DIR}"

export PYTHONPATH="${BACKEND_DIR}"

# The worker never needs privileged migration credentials.
unset MIGRATION_DATABASE_URL

exec python -m app.workers.ses_dispatch
