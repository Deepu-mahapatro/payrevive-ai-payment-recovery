#!/usr/bin/env bash
# Disposable localhost only. Needs Playwright and Chromium.
set -euo pipefail
cd "$(dirname "$0")"
export PAYREVIVE_AUTH=local WORKSPACE_ORIGIN=http://127.0.0.1:8001 DATABASE_URL='' GROQ_API_KEY=''
export PAYREVIVE_STATE="$(mktemp -d)"
export PAYREVIVE_KEY_DIR="$PAYREVIVE_STATE/vault"
python - <<'PY'
import socket
with socket.socket() as sock:
    sock.bind(('127.0.0.1',8001))
PY
"${PAYREVIVE_PYTHON:-python}" -m uvicorn app.web:app --host 127.0.0.1 --port 8001 &
web=$!
trap 'kill "$web" 2>/dev/null || true; wait "$web" || true; rm -rf -- "$PAYREVIVE_STATE"' EXIT
for i in {1..60}; do
  kill -0 "$web"
  if curl -fs http://127.0.0.1:8001/health >/dev/null; then break; fi
  sleep .5
done
kill -0 "$web"
python browser_smoke.py
