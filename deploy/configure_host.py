#!/usr/bin/env python3
"""CLI for the host deployment configuration center (ADR-0004)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from deploy.lib.host_config import (  # noqa: E402
    HostConfigError,
    config_summary,
    fill_missing_defaults,
    get_path,
    load_merged_config,
    render_all_units,
    to_json,
    write_env_file,
    write_site_config_if_missing,
)


def _cli_overlay(args: argparse.Namespace) -> dict:
    overlay: dict = {}
    if args.install_dir:
        overlay.setdefault("paths", {})["install_dir"] = args.install_dir
        overlay["paths"]["venv_dir"] = str(Path(args.install_dir) / ".venv")
    if args.data_dir:
        overlay.setdefault("paths", {})["data_dir"] = args.data_dir
    if args.config_dir:
        overlay.setdefault("paths", {})["config_dir"] = args.config_dir
        overlay["paths"]["env_file"] = str(Path(args.config_dir) / "assembly.env")
        overlay["paths"]["users_file"] = str(Path(args.config_dir) / "users.json")
        overlay["paths"]["site_config_file"] = str(
            Path(args.config_dir) / "host-deployment.yaml"
        )
    if args.service_user:
        overlay.setdefault("service", {})["user"] = args.service_user
        overlay["service"]["group"] = args.service_user
    return overlay


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Host deployment configuration center")
    parser.add_argument(
        "--site-config",
        type=Path,
        default=None,
        help="Path to site host-deployment.yaml (default: from merged paths)",
    )
    parser.add_argument("--install-dir", default=None)
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--config-dir", default=None)
    parser.add_argument("--service-user", default=None)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("validate", help="Validate merged configuration")
    sub.add_parser("summary", help="Print configuration summary")
    get_p = sub.add_parser("get", help="Print one dotted config value")
    get_p.add_argument("path")
    sub.add_parser("json", help="Dump merged config as JSON")

    init_p = sub.add_parser("init-site", help="Create site YAML if missing")
    init_p.add_argument(
        "--force-path",
        type=Path,
        default=None,
        help="Write site config to this path",
    )

    sub.add_parser("upgrade-site", help="Fill missing keys into existing site YAML")

    env_p = sub.add_parser(
        "write-env",
        help="Sync non-secret env from YAML; preserve secrets; check DB/Redis URL vs YAML",
    )
    env_p.add_argument("--env-file", type=Path, default=None)
    env_p.add_argument(
        "--sync-connection-urls",
        action="store_true",
        help=(
            "When DATABASE_URL/REDIS_URL connection fields disagree with YAML, "
            "rebuild those URLs from YAML while preserving passwords"
        ),
    )

    units_p = sub.add_parser("render-units", help="Render systemd units into a directory")
    units_p.add_argument("--output-dir", type=Path, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    overlay = _cli_overlay(args)
    try:
        data = load_merged_config(
            site_config=args.site_config,
            cli_overlay=overlay or None,
        )
        if args.command == "validate":
            print("OK")
            return 0
        if args.command == "summary":
            print(config_summary(data))
            return 0
        if args.command == "get":
            value = get_path(data, args.path)
            if isinstance(value, (dict, list)):
                print(json.dumps(value))
            elif isinstance(value, bool):
                print("true" if value else "false")
            else:
                print(value)
            return 0
        if args.command == "json":
            print(to_json(data))
            return 0
        if args.command == "init-site":
            path = args.force_path or Path(data["paths"]["site_config_file"])
            created = write_site_config_if_missing(path, data)
            print("created" if created else "exists")
            return 0
        if args.command == "upgrade-site":
            path = args.site_config or Path(data["paths"]["site_config_file"])
            # Re-load defaults+profile without site for fill source
            from deploy.lib.host_config import DEFAULTS_PATH, PROFILE_FILES, _read_yaml, deep_merge

            defaults = deep_merge(
                _read_yaml(DEFAULTS_PATH),
                _read_yaml(PROFILE_FILES[data["deployment"]["profile"]]),
            )
            added = fill_missing_defaults(path, defaults)
            print("added={}".format(",".join(added) if added else ""))
            return 0
        if args.command == "write-env":
            env_path = args.env_file or Path(data["paths"]["env_file"])
            status = write_env_file(
                env_path,
                data,
                sync_connection_urls=args.sync_connection_urls,
            )
            print(status)
            return 0
        if args.command == "render-units":
            args.output_dir.mkdir(parents=True, exist_ok=True)
            rendered = render_all_units(data)
            for name, text in rendered.items():
                (args.output_dir / name).write_text(text, encoding="utf-8")
            print("rendered={}".format(",".join(sorted(rendered))))
            return 0
    except HostConfigError as error:
        print("error: {}".format(error), file=sys.stderr)
        return 1
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
