"""Process-local operational counters for admin metrics.

Web and RQ workers each report their own snapshot; JSON includes process role.
"""

from __future__ import annotations

import os
import threading
from collections import Counter

COUNTER_KEYS = (
    "recovery_runs",
    "compensate_enqueue",
    "lease_reclaims",
    "docker_stop_failures",
)

_lock = threading.Lock()
_counts: Counter[str] = Counter()
_role = os.environ.get("ASSEMBLY_OPS_ROLE", "web").strip() or "web"


def set_process_role(role: str) -> None:
    global _role
    value = (role or "").strip() or "web"
    with _lock:
        _role = value


def process_role() -> str:
    with _lock:
        return _role


def bump(name: str, n: int = 1) -> None:
    if name not in COUNTER_KEYS or n == 0:
        return
    with _lock:
        _counts[name] += int(n)


def snapshot() -> dict[str, int]:
    with _lock:
        return {key: int(_counts.get(key, 0)) for key in COUNTER_KEYS}


def reset_for_tests() -> None:
    with _lock:
        _counts.clear()
