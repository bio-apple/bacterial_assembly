# 宿主机部署（实验室固定机部署）

默认部署剖面：**实验室固定机部署**（术语见 [CONTEXT.md](../CONTEXT.md)）。

- Flask / Gunicorn / RQ Worker 跑在 Linux 宿主机
- PostgreSQL、Redis 使用系统包服务
- 生信工具仅在 Docker 镜像中运行（默认 `bacterial:latest`；容器无网络）
- 统一配置中心优先：先改 YAML，再由安装程序生成 ENV 与 systemd
- 实验室内网访问、无反向代理、会话 cookie / 代理信任与防火墙规则：见 [security.md](security.md)；`install_host.sh` 不修改 firewalld / ufw

CentOS Linux 8 的软件源、版本缺口与指定项目目录 `/staging/fanyucai/bacterial_assembly` 见 [centos8_install.md](centos8_install.md)。

## 系统要求

- Linux（x86_64 或 aarch64）、Python ≥ 3.10（`install_host.sh` 检查 `python3`）、`python3-venv` / `pip`、curl
- Docker Engine
- 系统包 PostgreSQL 与 Redis。安装程序只检查端口连通，不检查主版本。本地 Compose 与集成测试使用 PostgreSQL 16 与 Redis 7
- 不部署反向代理（`security.reverse_proxy_enabled: false`）
- 数据根建议预留 ≥ 20 GiB；`check_host.py` 在剩余空间低于 5 GiB 时记 `FAIL`，低于 20 GiB 时记 `WARNING`

`install_host.sh` 不执行 `apt` / `dnf` / `yum`。请先装好依赖，再启用并启动 PostgreSQL / Redis / Docker。

### Ubuntu（示例）

```bash
sudo apt-get update -y
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
  python3 python3-venv python3-pip \
  postgresql postgresql-contrib redis-server \
  curl ca-certificates

sudo apt-get install -y docker.io
# 或按 https://docs.docker.com/engine/install/ubuntu/ 安装 docker-ce

sudo systemctl enable --now postgresql redis-server docker
```

### Oracle Linux（示例）

```bash
sudo dnf install -y \
  python3 python3-pip \
  postgresql-server postgresql \
  redis \
  curl

sudo postgresql-setup --initdb 2>/dev/null || sudo postgresql-setup initdb 2>/dev/null || true

sudo dnf install -y docker-engine
# 或按 https://docs.docker.com/engine/install/ 对应 RHEL/Oracle 文档安装

sudo systemctl enable --now postgresql redis docker
```

业务库与角色（名称须与稍后 YAML 中 `postgresql.*` 一致）：

```bash
sudo -u postgres psql -c "CREATE USER assembly WITH PASSWORD '…';"
sudo -u postgres psql -c "CREATE DATABASE assembly OWNER assembly;"
```

systemd 单元的 `After=` 与 `ExecStartPre` 查找 `postgresql.service`、`pg_isready`、`redis-cli`。若发行版服务名或路径不同，须先做兼容，见 [centos8_install.md](centos8_install.md)。

## 推荐流程

### 1. 构建生信工具镜像

```bash
./docker/build.sh
```

要求：Docker Engine 可用；镜像 `bacterial:latest`（或 YAML 中的 `docker.tool_image`）已存在。构建说明见 [docker_tools.md](docker_tools.md)。

### 2. 写入现场 YAML

```bash
sudo ./deploy/install_host.sh \
  --repo /opt/bacterial-assembly \
  --data-root /srv/bacterial-assembly/data
```

首次安装会创建 `.venv`、安装 `requirements.txt`、创建服务用户，并写入现场 YAML 与 `assembly.env`。秘密尚未填写时，脚本会在类似位置停下：

```text
error: /etc/bacterial-assembly/assembly.env: set ASSEMBLY_WEB_SECRET
error: /etc/bacterial-assembly/assembly.env: replace CHANGE_ME in DATABASE_URL
```

也可分步：

```bash
PYTHONPATH=. python3 deploy/configure_host.py init-site \
  --force-path /etc/bacterial-assembly/host-deployment.yaml
PYTHONPATH=. python3 deploy/configure_host.py validate
PYTHONPATH=. python3 deploy/configure_host.py summary
```

现场文件：`/etc/bacterial-assembly/host-deployment.yaml`（升级不覆盖整文件）。

### 3. 修改 YAML 中的现场参数

编辑 `/etc/bacterial-assembly/host-deployment.yaml`，按需覆盖端口、路径、服务用户、`postgresql.*` / `redis.*` 连接目标等。

```bash
PYTHONPATH=. python3 deploy/configure_host.py validate
PYTHONPATH=. python3 deploy/configure_host.py summary
```

`workers.qc.concurrency` / `workers.assembly.concurrency` 必须为 1；该约束由 `deploy/config/host-deployment.schema.yaml` 与 `tests/test_host_config.py` 锁定。

### 4. 生成 ENV 和 systemd

```bash
sudo ./deploy/install_host.sh
```

安装程序会：校验并打印摘要 → 配置升级（只补 YAML 缺失键）→ `write-env`（非秘密键始终以 YAML 为准）→ 渲染并安装 systemd unit → 按配置登记开机自启。不部署反向代理，不修改防火墙。

也可分步：

```bash
PYTHONPATH=. python3 deploy/configure_host.py write-env
PYTHONPATH=. python3 deploy/configure_host.py render-units --output-dir /tmp/ba-units
```

### 5. 填写秘密和数据库凭据

编辑 `/etc/bacterial-assembly/assembly.env`：

- `ASSEMBLY_WEB_SECRET`：至少 32 个字符，可用 `openssl rand -hex 32`（已有值不会被 `write-env` 覆盖）
- `DATABASE_URL`：填入真实密码（去掉 `CHANGE_ME`）；host/user/port/database 必须与 YAML 一致
- `REDIS_URL`：连接目标须与 YAML 一致

若 YAML 中改了连接目标、需保留密码并重建 URL：

```bash
PYTHONPATH=. python3 deploy/configure_host.py write-env --sync-connection-urls
```

然后再跑一次安装或 `daemon-reload` + 重启服务。

### 6. 就绪检查并启动

```bash
PYTHONPATH=. python3 deploy/check_host.py                 # full
PYTHONPATH=. python3 deploy/check_host.py --phase infra   # PG/Redis/Docker/镜像
PYTHONPATH=. python3 deploy/check_host.py --phase env     # 秘密与 URL↔YAML
```

结果为 `PASS` / `WARNING` / `FAIL`。存在 `FAIL` 时退出码为 1。仅有 `WARNING` 时退出码为 0，仍须人工确认（例如数据盘剩余空间、unit 尚未安装）。`install_host.sh` 在安装过程中分别跑 `infra` 与 `env` 阶段。检查程序不修改防火墙。

通过后再启动：

```bash
sudo ./deploy/install_host.sh --start
# 或
sudo ./deploy/start.sh
```

并按 [security.md](security.md) 配置主机防火墙后再对实验室网段开放 Web 端口。

## 统一配置文件

| 文件 | 角色 |
| --- | --- |
| `deploy/config/host-deployment.defaults.yaml` | 仓库默认 |
| `deploy/config/profiles/lab-fixed-host.yaml` | 部署剖面 |
| `/etc/bacterial-assembly/host-deployment.yaml` | 现场覆盖配置（升级不覆盖） |
| `deploy/config/host-deployment.schema.yaml` | JSON Schema（Draft 2020-12） |
| `/etc/bacterial-assembly/assembly.env` | 运行时 ENV + 秘密 |
| `/etc/bacterial-assembly/users.json` | 可选账号导入文件；登录权威在 PostgreSQL `users` |

优先级（低→高）：仓库默认 → 部署剖面 → 现场覆盖 → 安装 CLI 覆盖（仅首次写入现场前）。

默认路径与端口以 `deploy/config/host-deployment.defaults.yaml` 为准，例如 `paths.install_dir=/opt/bacterial-assembly`、`paths.data_dir=/srv/bacterial-assembly/data`、`web.port=8000`。ENV 键由 `write-env` 从 YAML 投影，示例见 `deploy/assembly.env.example`。密码与 `ASSEMBLY_WEB_SECRET` 只写在 `assembly.env`。

Python 是唯一 YAML 解析器。Shell 不得用 grep/sed/awk 解析 YAML。

```bash
PYTHONPATH=. python3 deploy/configure_host.py validate
PYTHONPATH=. python3 deploy/configure_host.py summary
PYTHONPATH=. python3 deploy/configure_host.py get web.port
PYTHONPATH=. python3 deploy/configure_host.py write-env
PYTHONPATH=. python3 deploy/check_host.py
```

## 日常改配置

1. 编辑现场 YAML
2. `validate` + `summary`
3. `write-env`（非秘密强制同步；URL 与 YAML 不一致则失败）
4. 需要时 `write-env --sync-connection-urls`
5. `install_host.sh` 或 `render-units` + 安装 unit
6. `systemctl daemon-reload && ./deploy/restart.sh`
7. `check_host.py`

## Systemd 与日常命令

| Unit | 角色 |
| --- | --- |
| `bacterial-web.service` | Gunicorn（bind/workers/timeout 来自 YAML） |
| `bacterial-worker-qc.service` | `python -m web.rq_worker qc` |
| `bacterial-worker-assembly.service` | `python -m web.rq_worker assembly` |

`ExecStartPre` 检查 PostgreSQL / Redis（及 Worker 侧 Docker）可用性。`After=` 只表示顺序。

```bash
sudo ./deploy/status.sh
sudo ./deploy/logs.sh
sudo ./deploy/restart.sh
sudo ./deploy/stop.sh
sudo ./deploy/start.sh
```

`stop.sh` / `restart.sh` / `start.sh` 只操作 Web 与两个 Worker，不停止 PostgreSQL、Redis 或 Docker。管理员也可在硬件信息页提交应用服务重启，效果相同，见 [web_deployment.md](web_deployment.md)。

## 升级

1. 同步代码；工具镜像有变则 `./docker/build.sh`
2. 使用现场 venv：`.venv/bin/pip install -r requirements.txt`
3. `configure_host.py upgrade-site`（只补 YAML 缺失键）
4. `write-env` → 必要时 `install_host.sh` / `render-units`
5. 以服务用户执行 `python -m web.migrate_pg`（Web 启动时也会应用迁移）
6. `check_host.py`
7. `./deploy/restart.sh`

## 备份与恢复

备份：

- `ASSEMBLY_DATA_ROOT`（默认 `/srv/bacterial-assembly/data`）
- PostgreSQL 库 dump（默认库名 `assembly`）
- `/etc/bacterial-assembly/`（`host-deployment.yaml`、`assembly.env`，以及可选的 `users.json`）

恢复：

1. `sudo ./deploy/stop.sh`
2. 还原数据根、数据库 dump 与 `/etc/bacterial-assembly/`
3. 确认 `assembly.env` 权限为 `600`，且 `DATABASE_URL` / `REDIS_URL` 与 YAML 一致
4. 如有迁移，执行 `python -m web.migrate_pg`
5. `PYTHONPATH=. python3 deploy/check_host.py`
6. `sudo ./deploy/start.sh`

仓库没有单独的恢复脚本。恢复后活动任务按断点续跑处理，见 [architecture.md](architecture.md)。

## 常见问题

| 现象 | 排查 |
| --- | --- |
| 配置校验失败 | `configure_host.py validate` 输出的字段路径 |
| ENV 写入失败 / URL 不一致 | YAML 与 `DATABASE_URL`/`REDIS_URL` 连接字段；或 `--sync-connection-urls` |
| 局域网打不开 | 防火墙是否放行实验室网段→`web.port`；unit bind |
| 无法登录 | `ASSEMBLY_SESSION_COOKIE_SECURE` 是否为 false |
| unit 起不来 | `journalctl -u bacterial-web`；就绪检查；`check_host.py` |

账号与任务见 [web_deployment.md](web_deployment.md)。
