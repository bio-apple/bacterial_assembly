#!/usr/bin/env bash
set -Eeuo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
ENV_FILE="${ROOT}/deploy/.env"
export PATH="/opt/miniconda3/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
export PYTHONPATH="${ROOT}:${ROOT}/.pydeps${PYTHONPATH:+:${PYTHONPATH}}"
set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a
if [[ -S /Users/yfan/.docker/run/docker.sock ]]; then
  export DOCKER_HOST=unix:///Users/yfan/.docker/run/docker.sock
fi
DATA_ROOT="${ASSEMBLY_DATA_ROOT:-$ROOT/data/local_dev}"
mkdir -p "$DATA_ROOT/logs"
exec /opt/miniconda3/bin/gunicorn --workers 2 --timeout 3600 --bind 127.0.0.1:8000 \
  --access-logfile "$DATA_ROOT/logs/web-access.log" \
  --error-logfile "$DATA_ROOT/logs/web-error.log" \
  web.app:app
