# 宿主机部署（实验室固定机部署）

默认部署剖面：**实验室固定机部署**（CONTEXT；[ADR-0003](adr/0003-lab-lan-http-without-reverse-proxy.md)、[ADR-0004](adr/0004-centralized-host-deployment-config.md)）。

- Flask / Gunicorn / RQ Worker 跑在 Linux 宿主机
- PostgreSQL、Redis 使用**系统包**服务
- 生信工具仅在 Docker 镜像中运行（默认 `bacterial:latest`；容器无网络）
- **实验室内网访问**：Gunicorn 监听配置中的 `web.host`/`web.port`（默认 `0.0.0.0:8000`），**不安装 Nginx**
- **统一配置中心**：非敏感默认值在 YAML；秘密只在 `assembly.env`
- 防火墙由运维手动配置；`install_host.sh` **不**修改 firewalld / ufw

## 统一配置文件

| 文件 | 角色 |
| --- | --- |
| `deploy/config/host-deployment.defaults.yaml` | 仓库默认 |
| `deploy/config/profiles/lab-fixed-host.yaml` | 部署剖面 |
| `/etc/bacterial-assembly/host-deployment.yaml` | **现场覆盖配置**（升级不覆盖） |
| `deploy/config/host-deployment.schema.yaml` | JSON Schema（Draft 2020-12） |
| `/etc/bacterial-assembly/assembly.env` | 运行时 ENV + 秘密 |

优先级（低→高）：仓库默认 → 部署剖面 → 现场覆盖 → 安装 CLI 覆盖（仅首次写入现场前）。

Python 是唯一 YAML 解析器：

```bash
PYTHONPATH=. python3 deploy/configure_host.py validate
PYTHONPATH=. python3 deploy/configure_host.py summary
PYTHONPATH=. python3 deploy/configure_host.py get web.port
PYTHONPATH=. python3 deploy/configure_host.py write-env
PYTHONPATH=. python3 deploy/check_host.py
```

Shell **不得**用 grep/sed/awk 解析 YAML。

## 系统要求

- Linux（x86_64 或 aarch64）、Python ≥ 3.10、Docker Engine
- 系统包 PostgreSQL 16+、Redis 7+
- 不要求 Nginx

## 安装

```bash
./docker/build.sh
sudo ./deploy/install_host.sh \
  --repo /opt/bacterial-assembly \
  --data-root /srv/bacterial-assembly/data \
  --install-deps   # 可选：系统包 PG/Redis；不装 Nginx、不改防火墙
```

安装脚本会：

1. 校验合并后的配置并打印摘要  
2. 若无现场 YAML 则生成；若有则做 **配置升级**（只补缺失字段）  
3. 生成或补全 `assembly.env`（**不覆盖**已有 `ASSEMBLY_WEB_SECRET` / `DATABASE_URL` 密码）  
4. 按模板渲染 systemd unit  
5. 登记 **开机自启**（当 `systemd.enable_on_boot=true`）

首次生成 env 后须手工设置：

- `ASSEMBLY_WEB_SECRET`（`openssl rand -hex 32`）  
- `DATABASE_URL` 中的密码（去掉 `CHANGE_ME`）

然后再：

```bash
sudo ./deploy/install_host.sh --start
```

## 修改配置

1. 编辑 `/etc/bacterial-assembly/host-deployment.yaml`（端口、路径、worker 开关等）  
2. `python3 deploy/configure_host.py validate && … summary`  
3. `write-env`（补全非秘密项）  
4. 重新 `render-units` / 运行 `install_host.sh`（不会冲掉秘密）  
5. `systemctl daemon-reload && ./deploy/restart.sh`

第一期 `workers.qc.concurrency` / `workers.assembly.concurrency` **必须为 1**；`>1` 校验失败。

## 部署检查

```bash
PYTHONPATH=. python3 deploy/check_host.py
```

结果为 `PASS` / `WARNING` / `FAIL`；存在 `FAIL` 时退出码非 0。`WARNING` 不算通过。检查程序不修改防火墙。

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

1. 同步代码  
2. `pip install -r requirements-host.txt`  
3. `configure_host.py upgrade-site`（或再跑 install；不覆盖现场 YAML/秘密）  
4. `migrate_pg`（如有）  
5. 工具镜像变更则 `./docker/build.sh`  
6. `./deploy/restart.sh`

## 备份

备份：`ASSEMBLY_DATA_ROOT`、PostgreSQL dump、`/etc/bacterial-assembly/`（`host-deployment.yaml` + `assembly.env` + 可选 `users.json`）。

## 常见问题

| 现象 | 排查 |
| --- | --- |
| 配置校验失败 | `configure_host.py validate` 输出的字段路径 |
| 局域网打不开 | 防火墙是否放行实验室网段→`web.port`；unit bind |
| 无法登录 | `ASSEMBLY_SESSION_COOKIE_SECURE` 是否为 false |
| unit 起不来 | `journalctl -u bacterial-web`；就绪检查 |

账号与任务见 [web_deployment.md](web_deployment.md)。
