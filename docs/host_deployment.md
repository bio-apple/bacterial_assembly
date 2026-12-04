# 宿主机部署

Flask / Gunicorn / RQ Worker 跑在 Linux 宿主机；PostgreSQL 与 Redis 用系统包、外部实例，或仓库根目录 `docker compose up -d`（持久化卷）；生信工具使用 Docker 镜像 `bacterial:latest`。

## 系统要求

- Linux（x86_64 或 aarch64）
- Python ≥ 3.10
- Docker Engine（构建与运行工具镜像）
- PostgreSQL 16+（或兼容）
- Redis 7+（或兼容）
- Nginx（对外 HTTPS）

## 1. 安装系统依赖

发行版示例（或使用 `./deploy/install_host.sh --install-deps`）：

```bash
# Debian/Ubuntu 示意
sudo apt-get update
sudo apt-get install -y python3 python3-venv postgresql redis-server nginx
# 另按官方文档安装 Docker Engine
```

创建数据库角色与库（名称须与 `DATABASE_URL` 一致），并启用 Redis。

## 2. 构建生信工具镜像

```bash
cd /path/to/bacterial_assembly
./docker/build.sh
docker images bacterial
```

平台解析：`--platform` > `PLATFORM` > 宿主机。

## 3. Python 虚拟环境

```bash
python3 -m venv /opt/bacterial-assembly/.venv
/opt/bacterial-assembly/.venv/bin/pip install -r requirements-host.txt
```

## 4. 环境变量

```bash
sudo mkdir -p /etc/bacterial-assembly
sudo cp deploy/assembly.env.example /etc/bacterial-assembly/assembly.env
sudo chmod 600 /etc/bacterial-assembly/assembly.env
# 编辑：ASSEMBLY_WEB_SECRET、DATABASE_URL、REDIS_URL、ASSEMBLY_DATA_ROOT 等
```

变量名与代码一致（`ASSEMBLY_WEB_SECRET`、`ASSEMBLY_DATA_ROOT`、`TASK_BACKEND=postgres_rq`、`TOOL_RUNTIME=docker` 等）。`ASSEMBLY_DATA_ROOT` 须为宿主机绝对路径（工具容器同路径 bind）。

账号在 PostgreSQL `users`。空库导入示例：

```bash
sudo cp deploy/users.json.example /etc/bacterial-assembly/users.json
sudo chmod 600 /etc/bacterial-assembly/users.json
/opt/bacterial-assembly/.venv/bin/python web/password_hash.py   # 填入哈希
```

可选用 Compose 提供 PostgreSQL / Redis（默认宿主机端口 55432 / 56379）：

```bash
POSTGRES_PASSWORD='...' docker compose up -d
# DATABASE_URL=postgresql://assembly:...@127.0.0.1:55432/assembly
# REDIS_URL=redis://127.0.0.1:56379/0
```

## 5. 数据目录

默认示例：`/srv/bacterial-assembly/data`（与 env 一致）。布局见 [architecture.md](architecture.md)。属主应为服务用户 `bacterial`。

## 6. 数据库迁移

```bash
export $(sudo grep -v '^#' /etc/bacterial-assembly/assembly.env | xargs)
export PYTHONPATH=/opt/bacterial-assembly
/opt/bacterial-assembly/.venv/bin/python -m web.migrate_pg
/opt/bacterial-assembly/.venv/bin/python -m web.migrate_users_json --users /etc/bacterial-assembly/users.json
```

应用运行要求 `DATABASE_URL` 指向 PostgreSQL；Web 与 Worker 共用该业务数据库。

## 7. Systemd

单元模板在 `deploy/systemd/`。安装脚本会按实际路径写入 `/etc/systemd/system/`：

- `bacterial-web.service` — Gunicorn `127.0.0.1:8000` / `web.app:app`
- `bacterial-worker-qc.service` — `python -m web.rq_worker qc`
- `bacterial-worker-assembly.service` — `python -m web.rq_worker assembly`

```bash
sudo ./deploy/install_host.sh --repo /opt/bacterial-assembly --data-root /srv/bacterial-assembly/data
# 填好 assembly.env 中的密钥与 DATABASE_URL 后可立刻拉起：
sudo ./deploy/install_host.sh --start
```

安装脚本在写入三个 unit 之后总会执行 `systemctl enable`，宿主机重启后会自动拉起 Web 与两个 Worker（见 CONTEXT **开机自启**）。`--start` 只表示装完当即 `start`，与是否登记开机无关。若 unit 是手工拷贝的、未走过安装脚本，可单独登记：

```bash
sudo ./deploy/enable_boot.sh
```

`install_host.sh` 还会安装一个 root 所有、无参数的应用服务重启 helper，并只授权服务用户（默认 `bacterial`）调用该 helper。`/device` 上的平台管理员可请求重启 Web 与两个 Worker（有活动任务亦可）；启动后按断点续跑恢复分析。helper 将请求交给 systemd 异步执行，PostgreSQL、Redis、Docker 和 Nginx 不会被重启。既有部署在启用页面操作前需重新运行安装脚本以安装此 helper 和 sudoers 规则。

管理：

```bash
sudo ./deploy/start.sh
sudo ./deploy/status.sh
sudo ./deploy/logs.sh
sudo ./deploy/stop.sh
```

上述脚本**不会**启动、停止或登记 PostgreSQL、Redis、Docker 或 Nginx 的开机自启；这三类依赖须由运维在系统里自行 `enable`，且应先于应用运行时起来（unit 里 `After=` 仅表达顺序，不保证依赖已 enable）。

### Docker 组安全

服务用户加入 `docker` 组后方能调用 Engine（Worker 跑工具；Web 取消任务时也可能停容器）。docker 组成员实质上可取得宿主机高权限；仅授可信运维账户，并限制 socket 暴露。

## 8. Nginx

```bash
sudo cp deploy/nginx/bacterial-assembly.conf /etc/nginx/conf.d/
# 修改 server_name 与证书路径
sudo nginx -t && sudo systemctl reload nginx
```

反代至 `127.0.0.1:8000`；勿对公网开放 Gunicorn、PostgreSQL、Redis 或 Docker socket。正式环境使用 HTTPS，并保持 `ASSEMBLY_SESSION_COOKIE_SECURE=true`。

## 9. 访问与检查

- Web：`https://<你的域名>/`（经 Nginx）
- Worker：`systemctl status bacterial-worker-qc bacterial-worker-assembly`
- 工具是否走容器：任务日志 / `docker ps` 应出现镜像 `bacterial:latest` 的容器；宿主机 PATH 上不应依赖同名生信二进制

## 10. 升级

1. `git pull`（或同步代码）
2. `pip install -r requirements-host.txt`
3. 如有 SQL：`python -m web.migrate_pg`
4. 工具版本变更：`./docker/build.sh` 后重启 Worker
5. `./deploy/restart.sh`

## 11. 备份与恢复

备份：`ASSEMBLY_DATA_ROOT` 全树、PostgreSQL dump、`/etc/bacterial-assembly/`（env + users）。恢复后先起 PG/Redis，再 `migrate_pg`（若需要），再 start 服务。

## 12. 常见问题

| 现象 | 排查 |
| --- | --- |
| 上传记录校验失败 | 多为 gzip 损坏；核对分片拼接与 SHA-256 |
| 任务 FASTQ 记录检查失败 | 镜像 `bacterial:latest` 是否含 ValidateFastq，QC Worker 能否访问 Docker Engine |
| 工具容器起不来 | `docker info`；用户是否在 `docker` 组；镜像是否已 build |
| 容器写权限错误 | 数据目录属主与容器内 `uid:gid`（与 Worker 进程一致） |
| 取消不停容器 | Web 与 Worker 均需 `TOOL_RUNTIME=docker` 且能访问 Docker API |
| 会话 cookie 异常 | HTTPS 反代头；`ASSEMBLY_SESSION_COOKIE_SECURE` |

账号与任务状态见 [web_deployment.md](web_deployment.md)。安全见 [security.md](security.md)。
