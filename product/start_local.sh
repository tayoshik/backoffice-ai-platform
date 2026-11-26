#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "$0")"
export BOAI_MODE=dev
export BOAI_DEV_SECRET="$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')"
DB_DIR="$(mktemp -d "${TMPDIR:-/tmp}/boai-t115-XXXXXXXX")"
DB="$DB_DIR/boai.sqlite3"
cleanup(){
  for pid in "${WORKER_PID:-}" "${WEB_PID:-}" "${API_PID:-}"; do
    if [[ -n "$pid" ]]; then kill "$pid" 2>/dev/null || true; fi
  done
  wait 2>/dev/null || true
  printf 'Local data preserved at: %s\n' "$DB_DIR"
}
trap cleanup EXIT
python3 run.py init --db "$DB"
python3 run.py api --db "$DB" --port 8766 & API_PID=$!
python3 run.py web --db "$DB" --port 8765 --api-port 8766 & WEB_PID=$!
python3 run.py worker --db "$DB" & WORKER_PID=$!
cat <<'MESSAGE'
Web: http://127.0.0.1:8765
Only synthetic ACT-01 to ACT-42 accounts.
Do NOT expose localhost ports, use with real company documents, or deploy to Azure.
Press Ctrl-C to stop all processes.
MESSAGE
wait -n "$API_PID" "$WEB_PID" "$WORKER_PID"
