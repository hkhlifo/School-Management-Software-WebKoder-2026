#!/usr/bin/env bash
set -euo pipefail

# Run from backend/ root regardless of caller working directory
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${BACKEND_DIR}"

export PYTHONPATH="${BACKEND_DIR}"

echo "[start_prod] Running database migrations..."
python -m app.db.run_migrations

echo "[start_prod] Running idempotent SaaS bootstrap..."
python -m app.cli.bootstrap_saas

# Strip privileged migration credentials before launching API worker processes
unset MIGRATION_DATABASE_URL

echo "[start_prod] Launching FastAPI with Uvicorn on port ${PORT:-8000}..."
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --workers 4
