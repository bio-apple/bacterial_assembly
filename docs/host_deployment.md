# 宿主机部署（实验室固定机部署）

默认部署剖面：**实验室固定机部署**（CONTEXT；[ADR-0003](adr/0003-lab-lan-http-without-reverse-proxy.md)）。

- Flask / Gunicorn / RQ Worker 跑在 Linux 宿主机
- PostgreSQL、Redis 使用**系统包**服务
- 生信工具仅在 Docker 镜像 `bacterial:latest` 中运行（容器无网络，不发布业务端口）
- **实验室内网访问**：Gunicorn 监听 `0.0.0.0:8000`，HTTP，**不安装 Nginx**
- 防火墙由运维手动配置；`install_host.sh` **不**修改 firewalld / ufw

## 系统要求

- Linux（x86_64 或 aarch64）
- Python ≥ 3.10
- Docker Engine（仅构建与运行工具镜像）
- PostgreSQL 16+（系统包或兼容）
- Redis 7+（系统包或兼容）

不要求 Nginx。公网 HTTPS 反代不是本剖面的一部分（参考材料见 `deploy/nginx/README.md`）。

## 1. 安装系统依赖

```bash
# Debian/Ubuntu 示意（或 ./deploy/install_host.sh --install-deps）
sudo apt-get update
sudo apt-get install -y python3 python3-venv postgresql redis-server
# 另按官方文档安装 Docker Engine（不要用脚本改防火墙）
sudo systemctl enable --now postgresql redis-server
```

创建数据库角色与库（名称须与 `DATABASE_URL` 一致），并确认 Redis 本机可 `PING`。

## 2. 构建生信工具镜像

```bash
cd /path/to/bacterial_assembly
./docker/build.sh
docker images bacterial
```

平台解析：`--platform` > `PLATFORM` > 宿主机。

## 3. 环境变量与 Python 环境

```bash
sudo mkdir -p /etc/bacterial-assembly
sudo cp deploy/assembly.env.example /etc/bacterial-assembly/assembly.env
sudo chmod 600 /etc/bacterial-assembly/assembly.env
# 必填：ASSEMBLY_WEB_SECRET、DATABASE_URL（去掉 CHANGE_ME）、REDIS_URL
# 本剖面默认：ASSEMBLY_SESSION_COOKIE_SECURE=false、ASSEMBLY_TRUST_PROXY=false
```

`ASSEMBLY_DATA_ROOT` 须为宿主机绝对路径（工具容器同路径 bind）。

空库可选导入账号：

```bash
sudo cp deploy/users.json.example /etc/bacterial-assembly/users.json
sudo chmod 600 /etc/bacterial-assembly/users.json
# 用 password_hash.py 填入哈希后再 migrate_users_json
```

## 4. 一键安装应用服务

```bash
sudo ./deploy/install_host.sh \
  --repo /opt/bacterial-assembly \
  --data-root /srv/bacterial-assembly/data \
  --install-deps   # 可选：装系统包 PG/Redis，仍不装 Nginx、不改防火墙
# 填好 assembly.env 后：
sudo ./deploy/install_host.sh --start
```

脚本会：创建服务用户、venv、数据目录、systemd unit、受限应用服务重启 helper、**开机自启**登记 Web + 两个 Worker；运行 `migrate_pg`（可用 `--skip-migrate` 跳过）。**不会**安装或配置 Nginx，**不会**调用 firewalld/ufw。

数据根布局见 [architecture.md](architecture.md)。属主为服务用户 `bacterial`。

## 5. Systemd 单元

| Unit | 角色 |
| --- | --- |
| `bacterial-web.service` | Gunicorn `0.0.0.0:8000` / `web.app:app` |
| `bacterial-worker-qc.service` | `python -m web.rq_worker qc` |
| `bacterial-worker-assembly.service` | `python -m web.rq_worker assembly` |

启动顺序与就绪：

- `After=` / `Wants=` 指向网络、PostgreSQL、Docker（Redis unit 名因发行版写 `redis-server` 与 `redis`）
- `ExecStartPre`：`pg_isready`、`redis-cli ping`；Worker 另检查 `docker info`
- 仅有 `After=` 不能保证依赖已在跑；就绪检查失败则本 unit 不进入 `ExecStart`

手工拷贝 unit 时补登记开机：

```bash
sudo ./deploy/enable_boot.sh
```

管理（只动应用服务，不动 PG/Redis/Docker）：

```bash
sudo ./deploy/start.sh
sudo ./deploy/status.sh
sudo ./deploy/logs.sh
sudo ./deploy/stop.sh
```

平台管理员可在 `/device` 请求 **应用服务重启**（有活动任务亦可，随后断点续跑）。helper 由安装脚本写入；不重启 PostgreSQL、Redis、Docker。

### Docker 组

服务用户加入 `docker` 组才能调 Engine。组成员等同高权限；仅授可信运维。

## 6. 主机防火墙（运维手配）

`install_host.sh` 不改防火墙。在 VLAN/物理隔离之外，主机上仍应限制端口。规则示例见 [security.md](security.md)。

建议意向：

| 端口 | 允许来源 |
| --- | --- |
| TCP 8000 | 实验室指定内网网段 |
| PostgreSQL 5432 | 本机（或指定内部服务） |
| Redis 6379 | 本机（或指定内部服务） |
| SSH 22 | 管理员指定网段 |

## 7. 访问与检查

- Web：`http://<分析机局域网地址>:8000/`
- Worker：`systemctl status bacterial-worker-qc bacterial-worker-assembly`
- 工具容器：任务日志 / `docker ps` 可见 `bacterial:latest`；容器无 host 网络发布
- Cookie：HTTP 下须 `ASSEMBLY_SESSION_COOKIE_SECURE=false`

## 8. 升级

1. 同步代码到 `ASSEMBLY_REPO`
2. `pip install -r requirements-host.txt`
3. 如有 SQL：`python -m web.migrate_pg`
4. 工具版本变更：`./docker/build.sh` 后重启 Worker
5. `./deploy/restart.sh`

## 9. 备份与恢复

备份：`ASSEMBLY_DATA_ROOT` 全树、PostgreSQL dump、`/etc/bacterial-assembly/`（env + 可选 users.json）。恢复后先确认系统 PG/Redis 与 Docker，再按需 `migrate_pg`，再 start 应用服务。

## 10. 常见问题

| 现象 | 排查 |
| --- | --- |
| 局域网打不开 | 主机防火墙是否放行实验室网段→8000；unit 是否 `--bind 0.0.0.0:8000` |
| 能连上但无法登录 | `ASSEMBLY_SESSION_COOKIE_SECURE` 是否仍为 true |
| unit 启动失败 | `journalctl -u bacterial-web`；`pg_isready` / `redis-cli ping` / `docker info` |
| 上传记录校验失败 | gzip / SHA-256 |
| 工具容器起不来 | Docker Engine；用户是否在 `docker` 组；镜像是否已 build |
| 取消不停容器 | Web/Worker 均 `TOOL_RUNTIME=docker` 且能访问 Docker API |

账号与任务状态见 [web_deployment.md](web_deployment.md)。安全见 [security.md](security.md)。
