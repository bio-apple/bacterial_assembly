#!/usr/bin/env bash
# Register Web + RQ workers to start at boot (systemd only).
set -Eeuo pipefail
systemctl enable bacterial-web.service bacterial-worker-qc.service bacterial-worker-assembly.service