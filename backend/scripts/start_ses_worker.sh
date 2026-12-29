#!/usr/bin/env bash
set -euo pipefail

# SES worker: applies signed SES events from SQS to PostgreSQL and, only when
# SES_LIVE_SENDING=1, writes and sends school email. It is separate from the API. Run one instance.
# Health check: python -m app.workers.ses_dispatch --health
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${BACKEND_DIR}"

export PYTHONPATH="${BACKEND_DIR}"

# The worker never needs privileged migration credentials.
unset MIGRATION_DATABASE_URL

exec python -m app.workers.ses_dispatch
