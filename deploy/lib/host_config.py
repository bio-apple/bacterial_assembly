"""Centralized host deployment configuration (ADR-0004).

Python is the only YAML parser. Shell must call configure_host.py.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import quote, unquote, urlparse, urlunparse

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

    # One-shot rename from retired nginx_enabled → reverse_proxy_enabled.
    security = merged.get("security")
    if isinstance(security, dict) and "nginx_enabled" in security:
        if "reverse_proxy_enabled" not in security:
            security["reverse_proxy_enabled"] = security["nginx_enabled"]
        del security["nginx_enabled"]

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
        "reverse_proxy_enabled={}".format(data["security"]["reverse_proxy_enabled"]),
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
        # Projected so software_registry / docker_executor honor 统一配置中心.
        "ASSEMBLY_TOOL_IMAGE": str(data["docker"]["tool_image"]),
    }


def database_url_placeholder(data: Mapping[str, Any]) -> str:
    pg = data["postgresql"]
    return "postgresql://{}:CHANGE_ME@{}:{}/{}".format(
        pg["user"], pg["host"], pg["port"], pg["database"]
    )


def redis_url_placeholder(data: Mapping[str, Any]) -> str:
    rd = data["redis"]
    return "redis://{}:{}/{}".format(rd["host"], rd["port"], rd["db"])


def _split_database_url(url: str) -> dict[str, str]:
    parsed = urlparse(url)
    if parsed.scheme not in {"postgresql", "postgres"}:
        raise HostConfigError(
            "DATABASE_URL must use postgresql:// scheme (got {!r})".format(parsed.scheme)
        )
    if not parsed.hostname:
        raise HostConfigError("DATABASE_URL is missing host")
    database = (parsed.path or "").lstrip("/")
    if not database:
        raise HostConfigError("DATABASE_URL is missing database name")
    port = parsed.port if parsed.port is not None else 5432
    return {
        "user": unquote(parsed.username or ""),
        "password": unquote(parsed.password) if parsed.password is not None else "",
        "host": parsed.hostname,
        "port": str(port),
        "database": database,
    }


def _split_redis_url(url: str) -> dict[str, str]:
    parsed = urlparse(url)
    if parsed.scheme != "redis":
        raise HostConfigError(
            "REDIS_URL must use redis:// scheme (got {!r})".format(parsed.scheme)
        )
    if not parsed.hostname:
        raise HostConfigError("REDIS_URL is missing host")
    port = parsed.port if parsed.port is not None else 6379
    db = (parsed.path or "/0").lstrip("/") or "0"
    return {
        "password": unquote(parsed.password) if parsed.password is not None else "",
        "host": parsed.hostname,
        "port": str(port),
        "db": db,
    }


def _build_database_url(parts: Mapping[str, str]) -> str:
    password = quote(parts.get("password", ""), safe="")
    user = quote(parts["user"], safe="")
    auth = "{}:{}".format(user, password) if password or user else ""
    netloc = "{}@{}:{}".format(auth, parts["host"], parts["port"]) if auth else "{}:{}".format(
        parts["host"], parts["port"]
    )
    return urlunparse(("postgresql", netloc, "/" + parts["database"], "", "", ""))


def _build_redis_url(parts: Mapping[str, str]) -> str:
    if parts.get("password"):
        netloc = ":{}@{}:{}".format(
            quote(parts["password"], safe=""), parts["host"], parts["port"]
        )
    else:
        netloc = "{}:{}".format(parts["host"], parts["port"])
    return urlunparse(("redis", netloc, "/" + parts["db"], "", "", ""))


def yaml_database_connection(data: Mapping[str, Any]) -> dict[str, str]:
    pg = data["postgresql"]
    return {
        "user": str(pg["user"]),
        "host": str(pg["host"]),
        "port": str(pg["port"]),
        "database": str(pg["database"]),
    }


def yaml_redis_connection(data: Mapping[str, Any]) -> dict[str, str]:
    rd = data["redis"]
    return {
        "host": str(rd["host"]),
        "port": str(rd["port"]),
        "db": str(rd["db"]),
    }


def assert_database_url_matches_yaml(url: str, data: Mapping[str, Any]) -> None:
    """Fail when DATABASE_URL host/user/port/database disagree with YAML (password ignored)."""
    actual = _split_database_url(url)
    expected = yaml_database_connection(data)
    mismatches = []
    for key in ("user", "host", "port", "database"):
        if actual[key] != expected[key]:
            mismatches.append(
                "DATABASE_URL {0}={1!r} but YAML postgresql.{0}={2!r}".format(
                    key, actual[key], expected[key]
                )
            )
    if mismatches:
        raise HostConfigError(
            "DATABASE_URL connection parameters disagree with YAML:\n- {}\n"
            "Keep the password in assembly.env; align YAML or DATABASE_URL, "
            "or pass --sync-connection-urls to rebuild the URL while preserving the password.".format(
                "\n- ".join(mismatches)
            )
        )


def assert_redis_url_matches_yaml(url: str, data: Mapping[str, Any]) -> None:
    """Fail when REDIS_URL host/port/db disagree with YAML (password ignored)."""
    actual = _split_redis_url(url)
    expected = yaml_redis_connection(data)
    mismatches = []
    for key in ("host", "port", "db"):
        if actual[key] != expected[key]:
            mismatches.append(
                "REDIS_URL {0}={1!r} but YAML redis.{0}={2!r}".format(
                    key, actual[key], expected[key]
                )
            )
    if mismatches:
        raise HostConfigError(
            "REDIS_URL connection parameters disagree with YAML:\n- {}\n"
            "Align YAML or REDIS_URL, or pass --sync-connection-urls to rebuild "
            "the URL while preserving any password.".format("\n- ".join(mismatches))
        )


def sync_database_url_with_yaml(url: str, data: Mapping[str, Any]) -> str:
    """Rebuild DATABASE_URL from YAML connection fields; keep existing password."""
    actual = _split_database_url(url)
    expected = yaml_database_connection(data)
    expected["password"] = actual["password"] or "CHANGE_ME"
    return _build_database_url(expected)


def sync_redis_url_with_yaml(url: str, data: Mapping[str, Any]) -> str:
    """Rebuild REDIS_URL from YAML connection fields; keep existing password."""
    actual = _split_redis_url(url)
    expected = yaml_redis_connection(data)
    expected["password"] = actual.get("password", "")
    return _build_redis_url(expected)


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
    sync_connection_urls: bool = False,
) -> str:
    """Write assembly.env: non-secrets always from YAML; secrets preserved with URL checks.

    - Non-secret keys are always overwritten from YAML (sole source).
    - ASSEMBLY_WEB_SECRET is never overwritten when already set.
    - DATABASE_URL / REDIS_URL keep credentials; connection fields must match YAML
      unless sync_connection_urls=True (rebuild URL, preserve password).
    """
    existed = path.is_file()
    current = dict(existing) if existing is not None else {}
    if existing is None and existed:
        current = parse_env_file(path)

    non_secrets = render_env_non_secrets(data)
    for key, value in non_secrets.items():
        current[key] = value

    # Never overwrite an existing web secret; only create the key if missing.
    if "ASSEMBLY_WEB_SECRET" not in current:
        current["ASSEMBLY_WEB_SECRET"] = ""

    db_url = (current.get("DATABASE_URL") or "").strip()
    if not db_url:
        current["DATABASE_URL"] = database_url_placeholder(data)
    elif sync_connection_urls:
        current["DATABASE_URL"] = sync_database_url_with_yaml(db_url, data)
    else:
        assert_database_url_matches_yaml(db_url, data)
        current["DATABASE_URL"] = db_url

    redis_url = (current.get("REDIS_URL") or "").strip()
    if not redis_url:
        current["REDIS_URL"] = redis_url_placeholder(data)
    elif sync_connection_urls:
        current["REDIS_URL"] = sync_redis_url_with_yaml(redis_url, data)
    else:
        assert_redis_url_matches_yaml(redis_url, data)
        current["REDIS_URL"] = redis_url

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
        "ASSEMBLY_TOOL_IMAGE",
        "DATABASE_URL",
        "REDIS_URL",
    ]
    lines = [
        "# Generated/maintained by deploy/configure_host.py (ADR-0004).",
        "# Non-secret keys are synced from YAML on every write-env.",
        "# ASSEMBLY_WEB_SECRET and URL passwords are preserved; URL hosts must match YAML.",
        "",
    ]
    seen: set[str] = set()
    for key in order:
        if key in current:
            lines.append("{}={}".format(key, current[key]))
            seen.add(key)
    for key, value in sorted(current.items()):
        if key not in seen:
            lines.append("{}={}".format(key, value))

    path.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(lines) + "\n"
    if existed and path.read_text(encoding="utf-8") == text:
        return "unchanged"
    path.write_text(text, encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return "created" if not existed else "updated"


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
