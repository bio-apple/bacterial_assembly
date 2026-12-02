#!/usr/bin/env bash
# Build the unified bioinformatics image tagged bacterial:latest.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PLATFORM="${PLATFORM:-}"
if [[ -z "$PLATFORM" ]]; then
  case "$(uname -m)" in
    x86_64|amd64) PLATFORM=linux/amd64 ;;
    arm64|aarch64) PLATFORM=linux/arm64 ;;
    *)
      echo "cannot map host arch $(uname -m) to a Docker platform; set PLATFORM" >&2
      exit 1
      ;;
  esac
fi
while [[ $# -gt 0 ]]; do
  case "$1" in
    --platform)
      PLATFORM="${2:?}"
      shift 2
      ;;
    *)
      echo "unknown argument: $1" >&2
      exit 1
      ;;
  esac
done
case "$PLATFORM" in
  linux/amd64|linux/arm64) ;;
  *)
    echo "unsupported PLATFORM: $PLATFORM (want linux/amd64 or linux/arm64)" >&2
    exit 1
    ;;
esac
exec docker build --platform "$PLATFORM" -t bacterial:latest -f "$ROOT/docker/Dockerfile" "$ROOT/docker"
