#!/usr/bin/env python3
"""Host deployment checks (ADR-0004). Sole readiness policy; does not modify firewalls.

Phases:
  infra — schema, PostgreSQL/Redis ports, Docker, tool image, security flags
  env   — assembly.env secrets + URL↔YAML consistency (+ optional dirs/disk)
  full  — infra + env + systemd units + web listen
"""

from __future__ import annotations

import argparse
import shutil
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from deploy.lib.host_config import (  # noqa: E402
    HostConfigError,
    assert_database_url_matches_yaml,
    assert_redis_url_matches_yaml,
    load_merged_config,
    parse_env_file,
)


class CheckResult:
    def __init__(self) -> None:
        self.rows: list[tuple[str, str, str]] = []

    def add(self, status: str, name: str, detail: str) -> None:
        self.rows.append((status, name, detail))

    @property
    def failed(self) -> bool:
        return any(status == "FAIL" for status, _, _ in self.rows)

    def print_report(self) -> None:
        for status, name, detail in self.rows:
            print("[{}] {}: {}".format(status, name, detail))


def _tcp_open(host: str, port: int, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _check_schema(result: CheckResult, data: dict) -> bool:
    site = Path(data["paths"]["site_config_file"])
    if site.is_file():
        result.add("PASS", "site_config", str(site))
    else:
        result.add(
            "WARNING",
            "site_config",
            "missing {}; using defaults+profile only".format(site),
        )
    try:
        load_merged_config(site_config=site if site.is_file() else None)
        result.add("PASS", "schema", "merged configuration valid")
        return True
    except HostConfigError as error:
        result.add("FAIL", "schema", str(error))
        return False


def _check_infra(result: CheckResult, data: dict) -> None:
    pg_host, pg_port = data["postgresql"]["host"], int(data["postgresql"]["port"])
    if _tcp_open(pg_host, pg_port):
        result.add("PASS", "postgresql_port", "{}:{}".format(pg_host, pg_port))
    else:
        result.add("FAIL", "postgresql_port", "cannot connect {}:{}".format(pg_host, pg_port))

    rd_host, rd_port = data["redis"]["host"], int(data["redis"]["port"])
    if _tcp_open(rd_host, rd_port):
        result.add("PASS", "redis_port", "{}:{}".format(rd_host, rd_port))
    else:
        result.add("FAIL", "redis_port", "cannot connect {}:{}".format(rd_host, rd_port))

    if shutil.which("docker"):
        ping = subprocess.run(
            ["docker", "info"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if ping.returncode == 0:
            result.add("PASS", "docker_engine", "docker info ok")
        else:
            result.add("FAIL", "docker_engine", "docker info failed")
        image = data["docker"]["tool_image"]
        inspect = subprocess.run(
            ["docker", "image", "inspect", image],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if inspect.returncode == 0:
            result.add("PASS", "tool_image", image)
        else:
            result.add("FAIL", "tool_image", "missing image {}".format(image))
    else:
        result.add("FAIL", "docker_engine", "docker CLI not found")

    if data["security"]["firewall_management"] != "manual":
        result.add("FAIL", "firewall_policy", "firewall_management must be manual")
    else:
        result.add("PASS", "firewall_policy", "manual (install scripts must not change firewall)")

    if data["security"]["reverse_proxy_enabled"]:
        result.add(
            "FAIL",
            "reverse_proxy",
            "reverse_proxy_enabled must be false for Lab Fixed-Host",
        )
    else:
        result.add("PASS", "reverse_proxy", "disabled")


def _check_env(result: CheckResult, data: dict, *, env_file: Path | None) -> None:
    for key, label in (
        ("install_dir", "install_dir"),
        ("data_dir", "data_dir"),
        ("venv_dir", "venv_dir"),
        ("config_dir", "config_dir"),
    ):
        path = Path(data["paths"][key])
        if path.is_dir():
            result.add("PASS", label, str(path))
        else:
            result.add("FAIL", label, "missing directory {}".format(path))

    env_path = env_file or Path(data["paths"]["env_file"])
    if env_path.is_file():
        result.add("PASS", "env_file", str(env_path))
        mode = env_path.stat().st_mode & 0o777
        if mode & 0o077:
            result.add(
                "WARNING",
                "env_permissions",
                "mode {:o} is group/world readable".format(mode),
            )
        env = parse_env_file(env_path)
        if not env.get("ASSEMBLY_WEB_SECRET"):
            result.add("FAIL", "web_secret", "ASSEMBLY_WEB_SECRET empty")
        else:
            result.add("PASS", "web_secret", "set")
        expected_image = str(data["docker"]["tool_image"])
        actual_image = env.get("ASSEMBLY_TOOL_IMAGE", "").strip()
        if not actual_image:
            result.add("FAIL", "tool_image_env", "ASSEMBLY_TOOL_IMAGE missing from env")
        elif actual_image != expected_image:
            result.add(
                "FAIL",
                "tool_image_env",
                "ASSEMBLY_TOOL_IMAGE={!r} but YAML docker.tool_image={!r}".format(
                    actual_image, expected_image
                ),
            )
        else:
            result.add("PASS", "tool_image_env", actual_image)
        db_url = env.get("DATABASE_URL", "")
        if not db_url:
            result.add("FAIL", "database_url", "DATABASE_URL empty")
        elif "CHANGE_ME" in db_url:
            result.add("FAIL", "database_url", "DATABASE_URL still contains CHANGE_ME")
        else:
            try:
                assert_database_url_matches_yaml(db_url, data)
                result.add(
                    "PASS",
                    "database_url",
                    "credentials present; host/user/db match YAML",
                )
            except HostConfigError as error:
                result.add("FAIL", "database_url", str(error).split("\n", 1)[0])
        redis_url = env.get("REDIS_URL", "")
        if not redis_url:
            result.add("FAIL", "redis_url", "REDIS_URL empty")
        else:
            try:
                assert_redis_url_matches_yaml(redis_url, data)
                result.add("PASS", "redis_url", "connection fields match YAML")
            except HostConfigError as error:
                result.add("FAIL", "redis_url", str(error).split("\n", 1)[0])
    else:
        result.add("FAIL", "env_file", "missing {}".format(env_path))

    data_dir = Path(data["paths"]["data_dir"])
    if data_dir.is_dir():
        usage = shutil.disk_usage(data_dir)
        free_gib = usage.free / (1024**3)
        if free_gib < 5:
            result.add(
                "FAIL",
                "disk_space",
                "{:.1f} GiB free under {}".format(free_gib, data_dir),
            )
        elif free_gib < 20:
            result.add(
                "WARNING",
                "disk_space",
                "{:.1f} GiB free under {} (recommend >= 20 GiB)".format(free_gib, data_dir),
            )
        else:
            result.add("PASS", "disk_space", "{:.1f} GiB free".format(free_gib))


def _check_runtime(result: CheckResult, data: dict) -> None:
    for unit in (
        "bacterial-web.service",
        "bacterial-worker-qc.service",
        "bacterial-worker-assembly.service",
    ):
        path = Path("/etc/systemd/system") / unit
        if path.is_file():
            result.add("PASS", "unit:{}".format(unit), str(path))
        else:
            result.add("WARNING", "unit:{}".format(unit), "not installed on this host")

    bind_host = data["web"]["host"]
    bind_port = int(data["web"]["port"])
    probe_host = "127.0.0.1" if bind_host in {"0.0.0.0", "::"} else bind_host
    if _tcp_open(probe_host, bind_port):
        result.add("PASS", "web_listen", "{}:{} reachable".format(probe_host, bind_port))
    else:
        result.add(
            "WARNING",
            "web_listen",
            "nothing listening on {}:{}".format(probe_host, bind_port),
        )


def run_checks(
    data: dict,
    *,
    env_file: Path | None = None,
    phase: str = "full",
) -> CheckResult:
    result = CheckResult()
    if not _check_schema(result, data):
        return result
    if phase in {"infra", "full"}:
        _check_infra(result, data)
    if phase in {"env", "full"}:
        _check_env(result, data, env_file=env_file)
    if phase == "full":
        _check_runtime(result, data)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check Lab Fixed-Host deployment")
    parser.add_argument("--site-config", type=Path, default=None)
    parser.add_argument("--env-file", type=Path, default=None)
    parser.add_argument(
        "--phase",
        choices=("infra", "env", "full"),
        default="full",
        help="infra: datastores/docker; env: secrets/dirs; full: everything",
    )
    args = parser.parse_args(argv)
    try:
        data = load_merged_config(site_config=args.site_config)
    except HostConfigError as error:
        print("error: {}".format(error), file=sys.stderr)
        return 1
    report = run_checks(data, env_file=args.env_file, phase=args.phase)
    report.print_report()
    return 1 if report.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
