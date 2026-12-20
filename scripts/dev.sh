#!/usr/bin/env bash
# One-command local stack: Postgres + Mailpit (Docker/Colima, or NATIVE=1), migrations,
# API on :8000 and web app on :5173. Ctrl+C stops the API and web app.
set -euo pipefail
source "$(dirname "$0")/lib.sh"
cd "$ROOT"

ensure_env
ensure_services
[ -d backend/.venv ] || (cd backend && uv sync)
[ -d frontend/node_modules ] || (cd frontend && npm ci)
(cd backend && uv run alembic upgrade head)

echo
echo "  Web app     http://localhost:5173"
echo "  API docs    http://localhost:8000/docs"
echo "  Mail inbox  http://localhost:8025"
echo

trap 'trap - INT TERM EXIT; kill 0' INT TERM EXIT
(cd backend && exec uv run uvicorn app.main:app --reload --port 8000 --no-access-log) &
(cd frontend && exec npm run dev -- --clearScreen false) &
wait
