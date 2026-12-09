"""Centralized host deployment configuration (ADR-0004).

Python is the only YAML parser. Shell must call configure_host.py.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any, Mapping

import yaml
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

DEPLOY_ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = DEPLOY_ROOT / "config"
DEFAULTS_PATH = CONFIG_DIR / "host-deployment.defaults.yaml"
SCHEMA_PATH = CONFIG_DIR / "host-deployment.schema.yaml"
PROFILES_DIR = CONFIG_DIR / "profiles"

PROFILE_FILES = {
    "lab_fixed_host": PROFILES_DIR / "lab-fixed-host.yaml",
}

SECRET_ENV_KEYS = frozenset({"ASSEMBLY_WEB_SECRET", "DATABASE_URL", "REDIS_URL"})


class HostConfigError(ValueError):
    """Invalid or unreadable host deployment configuration."""


def _read_yaml(path: Path) -> Any:
    if not path.is_file():
        raise HostConfigError("config file not found: {}".format(path))
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise HostConfigError("cannot read {}: {}".format(path, error)) from error
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise HostConfigError("YAML parse error in {}: {}".format(path, error)) from error
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise HostConfigError("{} must contain a mapping at the top level".format(path))
    return data


def deep_merge(base: Mapping[str, Any], overlay: Mapping[str, Any]) -> dict[str, Any]:
    """Recursively merge overlay onto base (overlay wins)."""
    result: dict[str, Any] = copy.deepcopy(dict(base))
    for key, value in overlay.items():
        if (
            key in result
            and isinstance(result[key], dict)
            and isinstance(value, Mapping)
        ):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def load_schema() -> dict[str, Any]:
    schema = _read_yaml(SCHEMA_PATH)
    if not isinstance(schema, dict):
        raise HostConfigError("schema must be a mapping")
    return schema


def validate_config(data: Mapping[str, Any], *, schema: Mapping[str, Any] | None = None) -> None:
    schema = dict(schema or load_schema())
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(data), key=lambda err: list(err.path))
    if not errors:
        # Phase-1 explicit rule (also enforced by schema const).
        for role in ("qc", "assembly"):
            concurrency = data.get("workers", {}).get(role, {}).get("concurrency")
            if concurrency != 1:
                raise HostConfigError(
                    "workers.{}.concurrency must be 1 (got {!r})".format(role, concurrency)
                )
        return
    parts = []
    for error in errors:
        path = ".".join(str(item) for item in error.path) or "<root>"
        parts.append("{}: {}".format(path, error.message))
    raise HostConfigError("configuration invalid:\n- {}".format("\n- ".join(parts)))


def load_merged_config(
    *,
    site_config: Path | None = None,
    profile: str | None = None,
    cli_overlay: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Merge defaults → profile → site → optional CLI overlay, then validate."""
    defaults = _read_yaml(DEFAULTS_PATH)
    profile_name = profile or defaults.get("deployment", {}).get("profile") or "lab_fixed_host"
    profile_path = PROFILE_FILES.get(profile_name)
    if profile_path is None:
        raise HostConfigError("unknown deployment profile {!r}".format(profile_name))
    merged = deep_merge(defaults, _read_yaml(profile_path))

    site_path = site_config
    if site_path is None:
        candidate = Path(merged["paths"]["site_config_file"])
        if candidate.is_file():
            site_path = candidate
    if site_path is not None and site_path.is_file():
        merged = deep_merge(merged, _read_yaml(site_path))

    if cli_overlay:
        merged = deep_merge(merged, cli_overlay)

    validate_config(merged)
    return merged


def get_path(data: Mapping[str, Any], dotted: str) -> Any:
    cur: Any = data
    for part in dotted.split("."):
        if not isinstance(cur, Mapping) or part not in cur:
            raise HostConfigError("unknown config path {!r}".format(dotted))
        cur = cur[part]
    return cur


def config_summary(data: Mapping[str, Any]) -> str:
    lines = [
        "profile={}".format(data["deployment"]["profile"]),
        "install_dir={}".format(data["paths"]["install_dir"]),
        "data_dir={}".format(data["paths"]["data_dir"]),
        "config_dir={}".format(data["paths"]["config_dir"]),
        "venv_dir={}".format(data["paths"]["venv_dir"]),
        "service.user={}".format(data["service"]["user"]),
        "web.bind={}:{}".format(data["web"]["host"], data["web"]["port"]),
        "web.workers={}".format(data["web"]["workers"]),
        "web.timeout={}".format(data["web"]["timeout"]),
        "web.cookie_secure={}".format(data["web"]["cookie_secure"]),
        "web.trust_proxy={}".format(data["web"]["trust_proxy"]),
        "postgresql={}:{} db={} user={}".format(
            data["postgresql"]["host"],
            data["postgresql"]["port"],
            data["postgresql"]["database"],
            data["postgresql"]["user"],
        ),
        "redis={}:{} db={}".format(
            data["redis"]["host"], data["redis"]["port"], data["redis"]["db"]
        ),
        "tool_image={}".format(data["docker"]["tool_image"]),
        "workers.qc.concurrency={}".format(data["workers"]["qc"]["concurrency"]),
        "workers.assembly.concurrency={}".format(data["workers"]["assembly"]["concurrency"]),
        "firewall_management={}".format(data["security"]["firewall_management"]),
        "nginx_enabled={}".format(data["security"]["nginx_enabled"]),
    ]
    return "\n".join(lines)


def write_site_config_if_missing(path: Path, data: Mapping[str, Any]) -> bool:
    """Write site YAML once. Returns True if created."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return False
    # Persist a copy without inventing secrets.
    payload = copy.deepcopy(dict(data))
    text = yaml.safe_dump(payload, sort_keys=False, allow_unicode=True)
    path.write_text(
        "# Site host deployment overlay (ADR-0004). Upgrades must not overwrite this file.\n"
        + text,
        encoding="utf-8",
    )
    return True


def fill_missing_defaults(site_path: Path, defaults: Mapping[str, Any]) -> list[str]:
    """Idempotent 配置升级: add missing keys from defaults into site file."""
    if not site_path.is_file():
        raise HostConfigError("site config not found: {}".format(site_path))
    site = _read_yaml(site_path)
    added: list[str] = []

    def walk(base: Mapping[str, Any], cur: dict[str, Any], prefix: str) -> None:
        for key, value in base.items():
            path = "{}.{}".format(prefix, key) if prefix else key
            if key not in cur:
                cur[key] = copy.deepcopy(value)
                added.append(path)
            elif isinstance(value, Mapping) and isinstance(cur.get(key), dict):
                walk(value, cur[key], path)

    walk(defaults, site, "")
    if added:
        site_path.write_text(
            "# Site host deployment overlay (ADR-0004). Upgrades must not overwrite this file.\n"
            + yaml.safe_dump(site, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
        )
    return added


_ENV_BOOL = {True: "true", False: "false"}


def render_env_non_secrets(data: Mapping[str, Any]) -> dict[str, str]:
    """Non-secret runtime env derived from YAML (DATABASE_URL/REDIS_URL/SECRET excluded)."""
    return {
        "ASSEMBLY_REPO": str(data["paths"]["install_dir"]),
        "ASSEMBLY_DATA_ROOT": str(data["paths"]["data_dir"]),
        "ASSEMBLY_USERS_FILE": str(data["paths"]["users_file"]),
        "ASSEMBLY_VENV": str(data["paths"]["venv_dir"]),
        "ASSEMBLY_SESSION_COOKIE_SECURE": _ENV_BOOL[bool(data["web"]["cookie_secure"])],
        "ASSEMBLY_TRUST_PROXY": _ENV_BOOL[bool(data["web"]["trust_proxy"])],
        "TASK_BACKEND": str(data["runtime"]["task_backend"]),
        "TOOL_RUNTIME": str(data["runtime"]["tool_runtime"]),
        "DOCKER_HOST": str(data["docker"]["socket"]),
    }


def database_url_placeholder(data: Mapping[str, Any]) -> str:
    pg = data["postgresql"]
    return "postgresql://{}:CHANGE_ME@{}:{}/{}".format(
        pg["user"], pg["host"], pg["port"], pg["database"]
    )


def redis_url_placeholder(data: Mapping[str, Any]) -> str:
    rd = data["redis"]
    return "redis://{}:{}/{}".format(rd["host"], rd["port"], rd["db"])


def parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def write_env_file(
    path: Path,
    data: Mapping[str, Any],
    *,
    existing: Mapping[str, str] | None = None,
    create: bool,
) -> str:
    """Create or fill assembly.env without clobbering secrets."""
    current = dict(existing or {})
    if path.is_file() and not create:
        current = parse_env_file(path)
    non_secrets = render_env_non_secrets(data)
    changed = False
    for key, value in non_secrets.items():
        if key not in current or current[key] == "":
            current[key] = value
            changed = True
    if "ASSEMBLY_WEB_SECRET" not in current:
        current["ASSEMBLY_WEB_SECRET"] = ""
        changed = True
    if "DATABASE_URL" not in current or not current["DATABASE_URL"]:
        current["DATABASE_URL"] = database_url_placeholder(data)
        changed = True
    if "REDIS_URL" not in current or not current["REDIS_URL"]:
        current["REDIS_URL"] = redis_url_placeholder(data)
        changed = True

    if path.is_file() and not changed and not create:
        return "unchanged"

    order = [
        "ASSEMBLY_REPO",
        "ASSEMBLY_DATA_ROOT",
        "ASSEMBLY_USERS_FILE",
        "ASSEMBLY_VENV",
        "ASSEMBLY_WEB_SECRET",
        "ASSEMBLY_SESSION_COOKIE_SECURE",
        "ASSEMBLY_TRUST_PROXY",
        "TASK_BACKEND",
        "TOOL_RUNTIME",
        "DOCKER_HOST",
        "DATABASE_URL",
        "REDIS_URL",
    ]
    lines = [
        "# Generated/maintained by deploy/configure_host.py (ADR-0004).",
        "# Do not commit real secrets. ASSEMBLY_WEB_SECRET / DATABASE_URL passwords stay here.",
        "",
    ]
    seen = set()
    for key in order:
        if key in current:
            lines.append("{}={}".format(key, current[key]))
            seen.add(key)
    for key, value in sorted(current.items()):
        if key not in seen:
            lines.append("{}={}".format(key, value))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return "created" if create or not path.exists() else "updated"


def render_unit_template(template_text: str, data: Mapping[str, Any]) -> str:
    """Replace {{dotted.path}} placeholders from merged config."""

    def repl(match: re.Match[str]) -> str:
        key = match.group(1).strip()
        value = get_path(data, key)
        return str(value)

    return re.sub(r"\{\{\s*([a-zA-Z0-9_.]+)\s*\}\}", repl, template_text)


def render_all_units(data: Mapping[str, Any], templates_dir: Path | None = None) -> dict[str, str]:
    templates_dir = templates_dir or (DEPLOY_ROOT / "systemd" / "templates")
    mapping = {
        "bacterial-web.service": "bacterial-web.service.j2",
        "bacterial-worker-qc.service": "bacterial-worker-qc.service.j2",
        "bacterial-worker-assembly.service": "bacterial-worker-assembly.service.j2",
    }
    rendered: dict[str, str] = {}
    for dest, name in mapping.items():
        path = templates_dir / name
        if not path.is_file():
            raise HostConfigError("missing unit template: {}".format(path))
        rendered[dest] = render_unit_template(path.read_text(encoding="utf-8"), data)
    return rendered


def to_json(data: Mapping[str, Any]) -> str:
    return json.dumps(data, indent=2, sort_keys=True)
