# 宿主机部署（实验室固定机部署）

默认部署剖面：**实验室固定机部署**（术语见 [CONTEXT.md](../CONTEXT.md)）。

- Flask / Gunicorn / RQ Worker 跑在 Linux 宿主机
- PostgreSQL、Redis 使用**系统包**服务
- 生信工具仅在 Docker 镜像中运行（默认 `bacterial:latest`；容器无网络）
- **统一配置中心优先**：先改 YAML，再由安装程序生成 ENV 与 systemd
- **实验室内网访问**、无反向代理、会话 cookie / 代理信任与防火墙规则：见 [security.md](security.md)；`install_host.sh` **不**修改 firewalld / ufw

## 推荐流程（配置中心优先）

### 1. 用系统命令安装依赖（不要写入 `install_host.sh`）

`install_host.sh` **不**执行 `apt`/`dnf`/`yum`。请在目标机上先装好：Python ≥ 3.10、`python3-venv`/`pip`、PostgreSQL、Redis、Docker Engine、curl。装完后启用并启动 PostgreSQL / Redis / Docker（不改防火墙）。CentOS Linux 8 的软件源、版本缺口与指定项目目录 `/staging/fanyucai/bacterial_assembly` 见 [centos8_install.md](centos8_install.md)。

#### Ubuntu（示例）

```bash
sudo apt-get update -y
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
  python3 python3-venv python3-pip \
  postgresql postgresql-contrib redis-server \
  curl ca-certificates

# Docker Engine（官方仓库示例；也可按贵司镜像源调整）
sudo apt-get install -y docker.io
# 或按 https://docs.docker.com/engine/install/ubuntu/ 安装 docker-ce

sudo systemctl enable --now postgresql redis-server docker
```

#### Oracle Linux（示例）

```bash
sudo dnf install -y \
  python3 python3-pip \
  postgresql-server postgresql \
  redis \
  curl

# 首次初始化 PostgreSQL 数据目录（仅新装）
sudo postgresql-setup --initdb 2>/dev/null || sudo postgresql-setup initdb 2>/dev/null || true

# Docker Engine（官方仓库示例；Oracle Linux 8/9 按发行版选 repo）
sudo dnf install -y docker-engine
# 或按 https://docs.docker.com/engine/install/ 对应 RHEL/Oracle 文档安装

sudo systemctl enable --now postgresql redis docker
```

业务库与角色（名称须与稍后 YAML 中 `postgresql.*` 一致）用 `psql` 手工创建，例如：

```bash
sudo -u postgres psql -c "CREATE USER assembly WITH PASSWORD '…';"
sudo -u postgres psql -c "CREATE DATABASE assembly OWNER assembly;"
```

### 2. 构建生信工具镜像

先有工具镜像，再走配置中心与 `install_host.sh`。

```bash
./docker/build.sh
```

要求：Docker Engine 可用；镜像 `bacterial:latest`（或 YAML 中的 `docker.tool_image`）已存在；PostgreSQL / Redis 已监听且可本机连接。

### 3. 使用配置中心初始化现场 YAML

```bash
# 可选 CLI 覆盖仅影响首次写入现场前的合并结果
sudo ./deploy/install_host.sh \
  --repo /opt/bacterial-assembly \
  --data-root /srv/bacterial-assembly/data
# 或显式：
PYTHONPATH=. python3 deploy/configure_host.py init-site \
  --force-path /etc/bacterial-assembly/host-deployment.yaml
PYTHONPATH=. python3 deploy/configure_host.py validate
PYTHONPATH=. python3 deploy/configure_host.py summary
```

现场文件：`/etc/bacterial-assembly/host-deployment.yaml`（升级不覆盖整文件）。

### 4. 修改 YAML 中的现场参数

编辑 `/etc/bacterial-assembly/host-deployment.yaml`，按需覆盖端口、路径、服务用户、`postgresql.*` / `redis.*` 连接目标等。

```bash
PYTHONPATH=. python3 deploy/configure_host.py validate
PYTHONPATH=. python3 deploy/configure_host.py summary
```

`workers.qc.concurrency` / `workers.assembly.concurrency` 必须为 1；该约束由 `deploy/config/host-deployment.schema.yaml` 与 `tests/test_host_config.py` 锁定。

### 5. 通过安装程序生成 ENV 和 systemd

```bash
sudo ./deploy/install_host.sh
```

安装程序会：校验并打印摘要 → 配置升级（只补 YAML 缺失键）→ `write-env`（**非秘密键始终以 YAML 为准**）→ 渲染并安装 systemd unit → 按配置登记开机自启。不部署反向代理，不修改防火墙。

也可分步：

```bash
PYTHONPATH=. python3 deploy/configure_host.py write-env
PYTHONPATH=. python3 deploy/configure_host.py render-units --output-dir /tmp/ba-units
```

### 6. 手动填写秘密和数据库凭据

编辑 `/etc/bacterial-assembly/assembly.env`：

- `ASSEMBLY_WEB_SECRET`：`openssl rand -hex 32`（已有值不会被 `write-env` 覆盖）
- `DATABASE_URL`：填入真实密码（去掉 `CHANGE_ME`）；host/user/port/database **必须与 YAML 一致**
- `REDIS_URL`：连接目标须与 YAML 一致

若 YAML 中改了连接目标、需保留密码并重建 URL：

```bash
PYTHONPATH=. python3 deploy/configure_host.py write-env --sync-connection-urls
```

然后再跑一次安装或 `daemon-reload` + 重启服务。

### 7. 运行 `check_host.py` 验证

```bash
PYTHONPATH=. python3 deploy/check_host.py              # full
PYTHONPATH=. python3 deploy/check_host.py --phase infra  # PG/Redis/Docker/镜像
PYTHONPATH=. python3 deploy/check_host.py --phase env    # 秘密与 URL↔YAML
```

结果为 `PASS` / `WARNING` / `FAIL`；存在 `FAIL` 时退出码非 0。`WARNING` 不算通过。`install_host.sh` 在安装过程中分别跑 `infra` 与 `env` 阶段，以 `check_host.py` 为唯一就绪策略。检查程序不修改防火墙。

通过后再启动：

```bash
sudo ./deploy/install_host.sh --start
# 或
sudo ./deploy/start.sh
```

并按 [security.md](security.md) 配置主机防火墙后再对实验室网段开放 Web 端口。

---

## 统一配置文件

| 文件 | 角色 |
| --- | --- |
| `deploy/config/host-deployment.defaults.yaml` | 仓库默认 |
| `deploy/config/profiles/lab-fixed-host.yaml` | 部署剖面 |
| `/etc/bacterial-assembly/host-deployment.yaml` | **现场覆盖配置**（升级不覆盖） |
| `deploy/config/host-deployment.schema.yaml` | JSON Schema（Draft 2020-12） |
| `/etc/bacterial-assembly/assembly.env` | 运行时 ENV + 秘密 |

优先级（低→高）：仓库默认 → 部署剖面 → 现场覆盖 → 安装 CLI 覆盖（仅首次写入现场前）。

Python 是唯一 YAML 解析器。Shell **不得**用 grep/sed/awk 解析 YAML。

```bash
PYTHONPATH=. python3 deploy/configure_host.py validate
PYTHONPATH=. python3 deploy/configure_host.py summary
PYTHONPATH=. python3 deploy/configure_host.py get web.port
PYTHONPATH=. python3 deploy/configure_host.py write-env
PYTHONPATH=. python3 deploy/check_host.py
```

## 系统要求

- Linux（x86_64 或 aarch64）、Python ≥ 3.10、Docker Engine
- 系统包 PostgreSQL 16+、Redis 7+（由运维用发行版命令安装，见上文 Ubuntu / Oracle Linux 示例）
- 不部署反向代理（`security.reverse_proxy_enabled: false`）

## 日常改配置

1. 编辑现场 YAML  
2. `validate` + `summary`  
3. `write-env`（非秘密强制同步；URL 与 YAML 不一致则失败）  
4. 需要时 `write-env --sync-connection-urls`  
5. `install_host.sh` 或 `render-units` + 安装 unit  
6. `systemctl daemon-reload && ./deploy/restart.sh`  
7. `check_host.py`

## Systemd

| Unit | 角色 |
| --- | --- |
| `bacterial-web.service` | Gunicorn（bind/workers/timeout 来自 YAML） |
| `bacterial-worker-qc.service` | `python -m web.rq_worker qc` |
| `bacterial-worker-assembly.service` | `python -m web.rq_worker assembly` |

`ExecStartPre` 检查 PostgreSQL / Redis（及 Worker 侧 Docker）可用性。`After=` 只表示顺序。

## 主机防火墙

见 [security.md](security.md)。安装脚本不改防火墙。

## 升级

1. 同步代码；工具镜像有变则 `./docker/build.sh`  
2. `pip install -r requirements.txt`  
3. `configure_host.py upgrade-site`（只补 YAML 缺失键）  
4. `write-env` → 必要时 `install_host.sh` / `render-units`  
5. `migrate_pg`（如有）  
6. `check_host.py`  
7. `./deploy/restart.sh`

## 备份

备份：`ASSEMBLY_DATA_ROOT`、PostgreSQL dump、`/etc/bacterial-assembly/`（`host-deployment.yaml` + `assembly.env` + 可选 `users.json`）。

## 常见问题

| 现象 | 排查 |
| --- | --- |
| 配置校验失败 | `configure_host.py validate` 输出的字段路径 |
| ENV 写入失败 / URL 不一致 | YAML 与 `DATABASE_URL`/`REDIS_URL` 连接字段；或 `--sync-connection-urls` |
| 局域网打不开 | 防火墙是否放行实验室网段→`web.port`；unit bind |
| 无法登录 | `ASSEMBLY_SESSION_COOKIE_SECURE` 是否为 false |
| unit 起不来 | `journalctl -u bacterial-web`；就绪检查；`check_host.py` |

账号与任务见 [web_deployment.md](web_deployment.md)。
