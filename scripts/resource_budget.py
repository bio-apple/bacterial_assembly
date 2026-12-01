"""分析任务方法级 CPU/内存预算：主机与 cgroup 取紧后 90%。

TOOL_RUNTIME=docker 时再与 Docker Engine 可见内存取更小值。工具参数按这个配额写，
容器上限是配额加 1 GiB。这样不会向只有数 GiB 的 Docker Desktop 要二十多 GiB。
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from scripts.common import (
    cpu_share,
    logical_cpu_count,
    memory_share_gib,
    physical_memory_bytes,
)
from scripts.resource_limits import allocation_log, combine_cpu, combine_memory, read_cgroup


def docker_engine_memory_bytes() -> int | None:
    """Bytes Docker can give a container, or None when not using the docker runtime."""
    if os.environ.get("TOOL_RUNTIME", "").strip().lower() != "docker":
        return None
    try:
        result = subprocess.run(
            ["docker", "info", "--format", "{{.MemTotal}}"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    try:
        total = int(result.stdout.strip())
    except ValueError:
        return None
    if total < 1:
        return None
    return total


def read_runtime_limits(
    cgroup_proc: Path | None = None,
    cgroup_root: Path | None = None,
) -> dict:
    cpu_count = logical_cpu_count()
    proc = cgroup_proc or Path("/proc/self/cgroup")
    root = cgroup_root or Path("/sys/fs/cgroup")
    try:
        detected = read_cgroup(
            proc.read_text(encoding="utf-8", errors="replace"),
            root,
        )
    except OSError:
        detected = {
            "quota_cpus": None,
            "cpuset_cpus": None,
            "memory_bytes": None,
            "generation": None,
        }
    cpu_limit, cpu_source = combine_cpu(
        cpu_count, detected["quota_cpus"], detected["cpuset_cpus"]
    )
    if detected["generation"] and cpu_source == "cgroup":
        cpu_source = detected["generation"]
    memory_limit, memory_source = combine_memory(
        physical_memory_bytes(), detected["memory_bytes"]
    )
    if detected["generation"] and memory_source == "cgroup":
        memory_source = detected["generation"]
    engine_memory = docker_engine_memory_bytes()
    if engine_memory is not None and engine_memory < memory_limit:
        memory_limit = engine_memory
        memory_source = "docker"
    threads = cpu_share(cpu_limit)
    memory_gib = memory_share_gib(memory_limit)
    return {
        "host_cpus": cpu_count,
        "cpu_limit": cpu_limit,
        "cpu_source": cpu_source,
        "memory_limit_bytes": memory_limit,
        "memory_source": memory_source,
        "method_threads": threads,
        "method_memory_gib": memory_gib,
        "allocation_message": allocation_log(
            cpu_count,
            cpu_limit,
            cpu_source,
            memory_limit,
            memory_source,
            threads,
            memory_gib,
        ),
    }
