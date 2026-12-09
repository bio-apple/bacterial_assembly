#!/usr/bin/env bash
# Lab Fixed-Host Profile installer (ADR-0003 / ADR-0004).
# Non-secret defaults come from deploy/config/*.yaml via configure_host.py.
# Does not install a reverse proxy or modify firewalld/ufw.
set -Eeuo pipefail

DEPLOY=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$DEPLOY/.." && pwd)

CLI_INSTALL_DIR=""
CLI_DATA_DIR=""
CLI_CONFIG_DIR=""
CLI_SERVICE_USER=""
INSTALL_DEPS=0
START_SERVICES=0
SKIP_MIGRATE=0

usage() {
  cat <<EOF
usage: $0 [options]
  Lab Fixed-Host Profile — configuration center: deploy/config/ (ADR-0004)
  --repo PATH           Override paths.install_dir for first-time site config
  --data-root PATH      Override paths.data_dir for first-time site config
  --config-dir PATH     Override paths.config_dir for first-time site config
  --service-user NAME   Override service.user/group for first-time site config
  --install-deps        Attempt apt/dnf install of python3, venv, postgresql, redis (no reverse proxy)
  --start               Start web + workers after install (boot enable is always applied)
  --skip-migrate        Do not run python -m web.migrate_pg
  -h, --help            Show help

  Does not modify firewalld/ufw. Configure host firewall manually (docs/security.md).
EOF
  exit 1
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --repo) CLI_INSTALL_DIR=$2; shift 2 ;;
    --data-root) CLI_DATA_DIR=$2; shift 2 ;;
    --config-dir) CLI_CONFIG_DIR=$2; shift 2 ;;
    --service-user) CLI_SERVICE_USER=$2; shift 2 ;;
    --install-deps) INSTALL_DEPS=1; shift ;;
    --start) START_SERVICES=1; shift ;;
    --skip-migrate) SKIP_MIGRATE=1; shift ;;
    -h|--help) usage ;;
    *) echo "error: unknown argument: $1" >&2; usage ;;
  esac
done

die() { echo "error: $*" >&2; exit 1; }
info() { echo "==> $*"; }

require_root() {
  [[ "$(id -u)" -eq 0 ]] || die "run as root (needed for user, /etc, systemd)"
}

os_id() {
  if [[ -r /etc/os-release ]]; then
    # shellcheck disable=SC1091
    . /etc/os-release
    echo "${ID:-unknown}"
  else
    echo unknown
  fi
}

enable_system_datastores() {
  info "Enabling system PostgreSQL and Redis (no firewall changes)"
  if systemctl list-unit-files postgresql.service >/dev/null 2>&1; then
    systemctl enable --now postgresql.service || true
  elif systemctl list-unit-files postgresql@.service >/dev/null 2>&1; then
    echo "warn: enable the appropriate postgresql@ cluster unit for this distro" >&2
  fi
  if systemctl list-unit-files redis-server.service >/dev/null 2>&1; then
    systemctl enable --now redis-server.service || true
  elif systemctl list-unit-files redis.service >/dev/null 2>&1; then
    systemctl enable --now redis.service || true
  fi
}

install_deps() {
  local id
  id=$(os_id)
  info "Installing OS packages (--install-deps) for ${id} (Lab Fixed-Host: no reverse proxy)"
  case "$id" in
    ubuntu|debian)
      apt-get update -y
      DEBIAN_FRONTEND=noninteractive apt-get install -y \
        python3 python3-venv python3-pip \
        postgresql postgresql-contrib redis-server curl ca-certificates
      ;;
    rhel|centos|rocky|almalinux|fedora)
      if command -v dnf >/dev/null 2>&1; then
        dnf install -y python3 python3-pip postgresql-server redis curl
      else
        yum install -y python3 python3-pip postgresql-server redis curl
      fi
      if command -v postgresql-setup >/dev/null 2>&1; then
        postgresql-setup --initdb 2>/dev/null || postgresql-setup initdb 2>/dev/null || true
      fi
      ;;
    *)
      die "unsupported OS for --install-deps (${id}); install Python 3.10+, PostgreSQL, Redis, Docker manually"
      ;;
  esac
  enable_system_datastores
}

check_linux() {
  [[ "$(uname -s)" == "Linux" ]] || die "host deployment targets Linux (got $(uname -s))"
}

check_python() {
  command -v python3 >/dev/null 2>&1 || die "python3 not found"
  python3 - <<'PY' || die "Python >= 3.10 required"
import sys
raise SystemExit(0 if sys.version_info[:2] >= (3, 10) else 1)
PY
  info "Python OK: $(python3 -V)"
}

# Bootstrap venv early so configure_host.py can run (PyYAML/jsonschema).
bootstrap_venv() {
  local repo="${CLI_INSTALL_DIR:-$ROOT}"
  local venv="${repo}/.venv"
  if [[ -d "$repo/.git" ]] || [[ -f "$repo/web/app.py" ]]; then
    :
  elif [[ "$ROOT" != "$repo" ]]; then
    mkdir -p "$(dirname "$repo")"
    ln -sfn "$ROOT" "$repo"
  else
    repo="$ROOT"
    venv="${ROOT}/.venv"
  fi
  if [[ ! -x "${venv}/bin/python" ]]; then
    info "Creating venv at ${venv}"
    python3 -m venv "$venv"
  fi
  info "Installing Python deps into ${venv}"
  "${venv}/bin/pip" install --upgrade pip
  "${venv}/bin/pip" install -r "${ROOT}/requirements-host.txt"
  CFG_PYTHON="${venv}/bin/python"
  CFG_REPO="$repo"
  export CFG_PYTHON CFG_REPO
}

cfg() {
  local args=()
  [[ -n "${CLI_INSTALL_DIR}" ]] && args+=(--install-dir "$CLI_INSTALL_DIR")
  [[ -n "${CLI_DATA_DIR}" ]] && args+=(--data-dir "$CLI_DATA_DIR")
  [[ -n "${CLI_CONFIG_DIR}" ]] && args+=(--config-dir "$CLI_CONFIG_DIR")
  [[ -n "${CLI_SERVICE_USER}" ]] && args+=(--service-user "$CLI_SERVICE_USER")
  PYTHONPATH="${CFG_REPO}" "${CFG_PYTHON}" "${DEPLOY}/configure_host.py" "${args[@]}" "$@"
}

load_config_vars() {
  REPO=$(cfg get paths.install_dir)
  DATA_ROOT=$(cfg get paths.data_dir)
  ETC_DIR=$(cfg get paths.config_dir)
  ENV_FILE=$(cfg get paths.env_file)
  USERS_FILE=$(cfg get paths.users_file)
  SITE_YAML=$(cfg get paths.site_config_file)
  SERVICE_USER=$(cfg get service.user)
  VENV=$(cfg get paths.venv_dir)
  TOOL_IMAGE=$(cfg get docker.tool_image)
  WEB_PORT=$(cfg get web.port)
}

check_docker() {
  command -v docker >/dev/null 2>&1 || die "docker CLI not found; install Docker Engine"
  docker info >/dev/null 2>&1 || die "cannot talk to Docker Engine (docker info failed)"
  info "Docker Engine OK"
}

check_tool_images() {
  if ! docker image inspect "$TOOL_IMAGE" >/dev/null 2>&1; then
    die "missing image: $TOOL_IMAGE — build first: cd ${ROOT} && ./docker/build.sh"
  fi
  info "Tool image OK ($TOOL_IMAGE)"
}

check_postgres() {
  if command -v pg_isready >/dev/null 2>&1; then
    pg_isready >/dev/null 2>&1 || echo "warn: pg_isready failed (ensure PostgreSQL is running and DATABASE_URL is correct)" >&2
  else
    echo "warn: pg_isready not found; ensure PostgreSQL is installed" >&2
  fi
}

check_redis() {
  if command -v redis-cli >/dev/null 2>&1; then
    redis-cli ping >/dev/null 2>&1 || echo "warn: redis-cli ping failed (ensure Redis is running and REDIS_URL is correct)" >&2
  else
    echo "warn: redis-cli not found; ensure Redis is installed" >&2
  fi
}

ensure_user() {
  if id -u "$SERVICE_USER" >/dev/null 2>&1; then
    info "User ${SERVICE_USER} exists"
  else
    info "Creating user ${SERVICE_USER}"
    useradd --system --create-home --home-dir "/var/lib/${SERVICE_USER}" --shell /usr/sbin/nologin "$SERVICE_USER"
  fi
  if getent group docker >/dev/null 2>&1; then
    usermod -aG docker "$SERVICE_USER" || true
    info "User ${SERVICE_USER} in docker group (members can control the Docker Engine — treat as privileged)"
  else
    echo "warn: group docker missing; add ${SERVICE_USER} after installing Docker" >&2
  fi
}

ensure_repo() {
  if [[ -d "$REPO/.git" ]] || [[ -f "$REPO/web/app.py" ]]; then
    info "Repository present at ${REPO}"
  elif [[ "$ROOT" != "$REPO" ]]; then
    info "Linking ${ROOT} -> ${REPO}"
    mkdir -p "$(dirname "$REPO")"
    ln -sfn "$ROOT" "$REPO"
  else
    die "repository not found at ${REPO}"
  fi
  chown -R "${SERVICE_USER}:${SERVICE_USER}" "$VENV" || true
}

ensure_data_dirs() {
  info "Ensuring data directories under ${DATA_ROOT}"
  mkdir -p \
    "${DATA_ROOT}/uploads/chunks" \
    "${DATA_ROOT}/uploads/incoming" \
    "${DATA_ROOT}/uploads/validated" \
    "${DATA_ROOT}/jobs" \
    "${DATA_ROOT}/reports" \
    "${DATA_ROOT}/database" \
    "${DATA_ROOT}/temp" \
    "${DATA_ROOT}/archive"
  chown -R "${SERVICE_USER}:${SERVICE_USER}" "$DATA_ROOT"
}

ensure_site_and_env() {
  mkdir -p "$ETC_DIR"
  chmod 755 "$ETC_DIR"
  info "Validating host deployment configuration"
  cfg validate >/dev/null
  info "Configuration summary"
  cfg summary
  local init_status upgrade_status env_status
  init_status=$(cfg init-site --force-path "$SITE_YAML")
  info "Site config ${SITE_YAML}: ${init_status}"
  if [[ -f "$SITE_YAML" ]]; then
    upgrade_status=$(cfg upgrade-site --site-config "$SITE_YAML")
    info "Site config upgrade: ${upgrade_status}"
  fi
  env_status=$(cfg write-env --env-file "$ENV_FILE")
  info "Env file ${ENV_FILE}: ${env_status}"
  chown root:"$SERVICE_USER" "$ENV_FILE" 2>/dev/null || true
  chmod 600 "$ENV_FILE" || true

  # shellcheck disable=SC1090
  set -a
  # shellcheck disable=SC1091
  source "$ENV_FILE"
  set +a
  [[ -n "${ASSEMBLY_WEB_SECRET:-}" ]] || die "${ENV_FILE}: set ASSEMBLY_WEB_SECRET (openssl rand -hex 32)"
  [[ "${DATABASE_URL:-}" != *CHANGE_ME* ]] || die "${ENV_FILE}: replace CHANGE_ME in DATABASE_URL"
  [[ -n "${DATABASE_URL:-}" && -n "${REDIS_URL:-}" ]] || die "${ENV_FILE}: DATABASE_URL and REDIS_URL are required"
}

ensure_users_file() {
  if [[ -f "$USERS_FILE" ]]; then
    info "Keeping existing ${USERS_FILE}"
  elif [[ -f "${DEPLOY}/users.json.example" ]]; then
    info "Installing ${USERS_FILE} from users.json.example (replace hashes before production use)"
    cp "${DEPLOY}/users.json.example" "$USERS_FILE"
    chmod 600 "$USERS_FILE"
    chown "$SERVICE_USER":"$SERVICE_USER" "$USERS_FILE"
  else
    die "missing ${USERS_FILE}; create from deploy/users.json.example"
  fi
}

run_migrate() {
  [[ "$SKIP_MIGRATE" -eq 1 ]] && { info "Skipping migrate_pg"; return 0; }
  info "Running database migrations"
  # shellcheck disable=SC1090
  set -a
  # shellcheck disable=SC1091
  source "$ENV_FILE"
  set +a
  export PYTHONPATH="$REPO"
  export PATH="${VENV}/bin:${PATH}"
  sudo -u "$SERVICE_USER" -E env \
    PYTHONPATH="$REPO" \
    PATH="${VENV}/bin:${PATH}" \
    ASSEMBLY_DATA_ROOT="$ASSEMBLY_DATA_ROOT" \
    ASSEMBLY_USERS_FILE="$ASSEMBLY_USERS_FILE" \
    DATABASE_URL="$DATABASE_URL" \
    REDIS_URL="$REDIS_URL" \
    TASK_BACKEND="${TASK_BACKEND:-postgres_rq}" \
    TOOL_RUNTIME="${TOOL_RUNTIME:-docker}" \
    ASSEMBLY_WEB_SECRET="$ASSEMBLY_WEB_SECRET" \
    "${VENV}/bin/python" -m web.migrate_pg
  if [[ -f "$USERS_FILE" ]]; then
    info "Importing accounts from ${USERS_FILE} into PostgreSQL"
    sudo -u "$SERVICE_USER" -E env \
      PYTHONPATH="$REPO" \
      PATH="${VENV}/bin:${PATH}" \
      ASSEMBLY_USERS_FILE="$USERS_FILE" \
      DATABASE_URL="$DATABASE_URL" \
      "${VENV}/bin/python" -m web.migrate_users_json --users "$USERS_FILE"
  fi
}

install_units() {
  info "Rendering systemd units from configuration center"
  local tmp
  tmp=$(mktemp -d)
  cfg render-units --output-dir "$tmp"
  install -m 0644 "$tmp/bacterial-web.service" /etc/systemd/system/bacterial-web.service
  install -m 0644 "$tmp/bacterial-worker-qc.service" /etc/systemd/system/bacterial-worker-qc.service
  install -m 0644 "$tmp/bacterial-worker-assembly.service" /etc/systemd/system/bacterial-worker-assembly.service
  rm -rf "$tmp"
  # Keep packaged units in the repo checkout in sync for operators reading deploy/systemd/
  cfg render-units --output-dir "${DEPLOY}/systemd"
  systemctl daemon-reload
}

install_restart_helper() {
  local helper="/usr/local/sbin/bacterial-restart-application-services"
  local sudoers="/etc/sudoers.d/bacterial-restart-application-services"
  local sudoers_tmp

  install -d -o root -g root -m 0755 /usr/local/sbin
  install -d -o root -g root -m 0750 /etc/sudoers.d
  install -o root -g root -m 0755 \
    "${DEPLOY}/restart-application-services" "$helper"

  sudoers_tmp=$(mktemp)
  printf '%s ALL=(root) NOPASSWD: %s ""\n' "$SERVICE_USER" "$helper" >"$sudoers_tmp"
  chown root:root "$sudoers_tmp"
  chmod 0440 "$sudoers_tmp"
  if ! visudo -cf "$sudoers_tmp" >/dev/null; then
    rm -f "$sudoers_tmp"
    die "invalid sudoers rule for the application service restart helper"
  fi
  install -o root -g root -m 0440 "$sudoers_tmp" "$sudoers"
  rm -f "$sudoers_tmp"
  visudo -c >/dev/null
  info "Installed restricted application service restart helper"
}

enable_boot_units() {
  local enable_boot
  enable_boot=$(cfg get systemd.enable_on_boot)
  if [[ "$enable_boot" != "true" ]]; then
    info "systemd.enable_on_boot=false; skipping systemctl enable"
    return 0
  fi
  info "Registering Web + workers for boot (systemd enable); firewall unchanged"
  systemctl enable bacterial-web.service bacterial-worker-qc.service bacterial-worker-assembly.service
}

maybe_start() {
  if [[ "$START_SERVICES" -ne 1 ]]; then
    info "Boot enabled; start now with: ${DEPLOY}/start.sh"
    info "Configure host firewall before exposing port ${WEB_PORT} (docs/security.md)"
    return 0
  fi
  systemctl start bacterial-web.service bacterial-worker-qc.service bacterial-worker-assembly.service
  systemctl --no-pager --full status bacterial-web.service bacterial-worker-qc.service bacterial-worker-assembly.service || true
}

main() {
  require_root
  check_linux
  if [[ "$INSTALL_DEPS" -eq 1 ]]; then
    install_deps
  else
    enable_system_datastores
  fi
  check_python
  bootstrap_venv
  load_config_vars
  check_docker
  check_tool_images
  check_postgres
  check_redis
  ensure_user
  ensure_repo
  ensure_data_dirs
  ensure_site_and_env
  ensure_users_file
  run_migrate
  install_units
  install_restart_helper
  enable_boot_units
  maybe_start
  info "Done (Lab Fixed-Host + configuration center). See docs/host_deployment.md"
}

main
