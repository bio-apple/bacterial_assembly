#!/usr/bin/env bash
set -Eeuo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
ENV_FILE="${ROOT}/deploy/.env"
QUEUE="${1:?queue name required}"
export PATH="/opt/miniconda3/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
export PYTHONPATH="${ROOT}:${ROOT}/.pydeps${PYTHONPATH:+:${PYTHONPATH}}"
set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a
if [[ -S /Users/yfan/.docker/run/docker.sock ]]; then
  export DOCKER_HOST=unix:///Users/yfan/.docker/run/docker.sock
fi
cd "$ROOT"
exec /opt/miniconda3/bin/python -m web.rq_worker "$QUEUE"
