#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
PY="${PAYREVIVE_PYTHON:-$HOME/.venvs/ai-payment-recovery/bin/python}"
if [[ ! -x "$PY" ]]; then
  if [[ -x .venv/bin/python ]]; then PY=.venv/bin/python
  else echo "Set PAYREVIVE_PYTHON to the Ubuntu Python executable. See README.md."; exit 1; fi
fi
export PYTHONUTF8=1
"$PY" -c 'import sys; sys.exit(0 if sys.version_info[:2]==(3,13) else "Use the WSL Python 3.13 environment for the saved ML model.")' 
case "${1:-web}" in
  web) exec "$PY" -m uvicorn app.web:app --host "${PAYREVIVE_BIND:-127.0.0.1}" --port 8001 --workers 1 --no-proxy-headers ;;
  setup) "$PY" -m scripts.configure_ai; exec "$PY" -m scripts.check_providers ;;
  providers) exec "$PY" -m scripts.check_providers ;;
  status) exec "$PY" -m scripts.check_status ;;
  check) "$PY" scripts/verify_artifact_integrity.py
    "$PY" -m scripts.check_assistant
    "$PY" -m scripts.check_evidence
    "$PY" -m scripts.check_connections
    "$PY" -m scripts.check_release
    "$PY" -m scripts.check_settlement
    "$PY" -m scripts.check_diagnosis_matrix
    if command -v node >/dev/null; then node scripts/check_reports.mjs; node scripts/check_display.mjs; fi
    "$PY" -m scripts.check_workspace --model ;;
  worker) exec "$PY" -m celery -A app.workers.celery_app:celery_app worker -P solo -l INFO ;;
  automatic) exec "$PY" -m scripts.run_automatic_recovery ;;
  publisher) exec "$PY" -m scripts.run_outbox_publisher ;;
  stack) exec "$PY" -m scripts.run_workspace ;;
  tests) exec "$PY" -m pytest -q --tb=short ;;
  *) echo 'Usage: bash start.sh [web|stack|setup|providers|status|check|worker|publisher|automatic|tests]'; exit 2 ;;
esac
