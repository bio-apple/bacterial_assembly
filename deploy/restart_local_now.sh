#!/usr/bin/env bash
# One-shot local restart for macOS miniconda stack (web + RQ workers).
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

# Prefer Docker Desktop socket when present.
if [[ -S /Users/yfan/.docker/run/docker.sock ]]; then
  export DOCKER_HOST=unix:///Users/yfan/.docker/run/docker.sock
fi

DATA_ROOT="${ASSEMBLY_DATA_ROOT:-$ROOT/data/local_dev}"
mkdir -p "$DATA_ROOT/logs"

echo "==> Redis"
redis-cli ping

echo "==> Docker"
"$PY" -c 'import docker; print(docker.from_env().ping())'

echo "==> migrate"
"$PY" -m web.migrate_pg

echo "==> stop old processes"
lsof -nP -iTCP:8000 -sTCP:LISTEN -t 2>/dev/null | xargs kill 2>/dev/null || true
pkill -f 'web.rq_worker qc' 2>/dev/null || true
pkill -f 'web.rq_worker assembly' 2>/dev/null || true
pkill -f 'gunicorn.*web.app:app' 2>/dev/null || true
sleep 1

# Double-fork helpers so children outlive agent/tool shells (PPID=1).
daemonize() {
  local out="$1"; shift
  "$PY" - "$out" "$@" <<'PY'
import os, sys
out, cmd = sys.argv[1], sys.argv[2:]
if os.fork() > 0:
    raise SystemExit(0)
os.setsid()
if os.fork() > 0:
    raise SystemExit(0)
os.chdir(os.environ.get("ASSEMBLY_REPO") or os.getcwd())
devnull = os.open("/dev/null", os.O_RDONLY)
os.dup2(devnull, 0)
os.close(devnull)
fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
os.dup2(fd, 1); os.dup2(fd, 2); os.close(fd)
os.execvpe(cmd[0], cmd, os.environ)
PY
}

echo "==> start web"
daemonize "$DATA_ROOT/logs/web.out" \
  "$GUNICORN" --workers 2 --timeout 3600 --bind 127.0.0.1:8000 \
  --access-logfile "$DATA_ROOT/logs/web-access.log" \
  --error-logfile "$DATA_ROOT/logs/web-error.log" \
  web.app:app
sleep 0.3
web_pid=$(pgrep -nf 'gunicorn.*web.app:app' || true)
echo "web pid=${web_pid:-unknown}"

echo "==> start qc worker"
daemonize "$DATA_ROOT/logs/qc-worker.log" "$PY" -m web.rq_worker qc
sleep 0.2
echo "qc pid=$(pgrep -nf 'web.rq_worker qc' || true)"

echo "==> start assembly worker"
daemonize "$DATA_ROOT/logs/assembly-worker.log" "$PY" -m web.rq_worker assembly
sleep 0.2
echo "assembly pid=$(pgrep -nf 'web.rq_worker assembly' || true)"

sleep 2
echo "--- processes ---"
ps aux | grep -E 'gunicorn.*web.app|web.rq_worker' | grep -v grep || true
echo "--- qc log ---"
tail -n 6 "$DATA_ROOT/logs/qc-worker.log" || true
echo "--- assembly log ---"
tail -n 6 "$DATA_ROOT/logs/assembly-worker.log" || true
curl -sf -o /dev/null -w 'login:%{http_code}\n' http://127.0.0.1:8000/login
echo "DONE"
