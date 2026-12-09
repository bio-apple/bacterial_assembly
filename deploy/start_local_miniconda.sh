#!/usr/bin/env bash
# Local macOS helper: run web + RQ workers with /opt/miniconda3/bin.
set -Eeuo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
ENV_FILE="${ROOT}/deploy/.env"
PY=/opt/miniconda3/bin/python
GUNICORN=/opt/miniconda3/bin/gunicorn
export PATH="/opt/miniconda3/bin:/opt/homebrew/bin:/usr/local/bin:${PATH}"
export PYTHONPATH="${ROOT}:${ROOT}/.pydeps${PYTHONPATH:+:${PYTHONPATH}}"

[[ -x "$PY" ]] || { echo "error: missing $PY" >&2; exit 1; }
[[ -f "$ENV_FILE" ]] || { echo "error: missing $ENV_FILE" >&2; exit 1; }

set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a

DATA_ROOT="${ASSEMBLY_DATA_ROOT:-$ROOT/data/local_dev}"
mkdir -p "$DATA_ROOT" "$DATA_ROOT/logs"

info() { echo "==> $*"; }
info "Applying database migrations (if any)"
"$PY" -m web.migrate_pg

if ! curl -sf --unix-socket "${DOCKER_HOST#unix://}" http://localhost/_ping >/dev/null 2>&1 \
  && ! docker info >/dev/null 2>&1; then
  echo "error: Docker Engine unreachable (workers require TOOL_RUNTIME=docker)" >&2
  exit 1
fi

lsof -nP -iTCP:8000 -sTCP:LISTEN -t 2>/dev/null | xargs kill 2>/dev/null || true
pkill -f 'web.rq_worker qc' 2>/dev/null || true
pkill -f 'web.rq_worker assembly' 2>/dev/null || true
sleep 0.3

nohup "$GUNICORN" --workers 2 --timeout 3600 --bind 127.0.0.1:8000 \
  --access-logfile "$DATA_ROOT/logs/web-access.log" \
  --error-logfile "$DATA_ROOT/logs/web-error.log" \
  web.app:app >"$DATA_ROOT/logs/web.out" 2>&1 &
echo "web pid=$! -> http://127.0.0.1:8000"

nohup "$PY" -m web.rq_worker qc >"$DATA_ROOT/logs/qc-worker.log" 2>&1 &
echo "qc worker pid=$!"

nohup "$PY" -m web.rq_worker assembly >"$DATA_ROOT/logs/assembly-worker.log" 2>&1 &
echo "assembly worker pid=$!"

sleep 1.5
echo "--- web ---"; tail -n 5 "$DATA_ROOT/logs/web.out" || true
echo "--- qc ---"; tail -n 8 "$DATA_ROOT/logs/qc-worker.log" || true
echo "--- assembly ---"; tail -n 8 "$DATA_ROOT/logs/assembly-worker.log" || true
