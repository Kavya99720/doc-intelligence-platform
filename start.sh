#!/usr/bin/env bash
# Starts the API (private, inside the container) and the dashboard (public).
set -euo pipefail

# Refuse to start without credentials, unless local use was asked for.
if [ -z "${API_KEY:-}" ] && [ "${ALLOW_NO_AUTH:-}" != "true" ]; then
  echo "API_KEY is not set. Set it, or set ALLOW_NO_AUTH=true for local use only. Refusing to start." >&2
  exit 1
fi
if [ -z "${DASHBOARD_PASSWORD:-}" ] && [ "${ALLOW_NO_AUTH:-}" != "true" ]; then
  echo "DASHBOARD_PASSWORD is not set. Set it, or set ALLOW_NO_AUTH=true for local use only. Refusing to start." >&2
  exit 1
fi
if [ -z "${DATABASE_URL:-}" ]; then
  echo "DATABASE_URL is not set. Refusing to start." >&2
  exit 1
fi

# Bring the database schema up to date. Existing tables are kept.
alembic upgrade head

# The dashboard reaches the API over the loopback address inside the container.
export API_URL="${API_URL:-http://127.0.0.1:8000}"

# The API listens on 127.0.0.1 only: just the dashboard port is public.
uvicorn app.api.main:app --host 127.0.0.1 --port 8000 &
streamlit run app/dashboard.py \
  --server.port "${PORT:-8501}" \
  --server.address 0.0.0.0 \
  --server.headless true \
  --server.maxUploadSize "${DASHBOARD_MAX_UPLOAD_MB:-10}" &

# Stop both processes when the container is asked to stop.
trap 'kill $(jobs -p) 2>/dev/null || true' TERM INT

# If either process exits, stop the other and exit, so the container is
# restarted and never sits there "healthy" with a dead API.
status=0
wait -n || status=$?
kill $(jobs -p) 2>/dev/null || true
exit "$status"
