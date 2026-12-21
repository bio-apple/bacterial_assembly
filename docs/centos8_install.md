# CentOS 8 安装说明

本文给出在 **CentOS Linux 8** 上按「实验室固定机部署」安装本系统的步骤。项目代码目录固定为：

```text
/staging/fanyucai/bacterial_assembly
```

通用部署约定见 [host_deployment.md](host_deployment.md)，防火墙与会话见 [security.md](security.md)，账号与任务见 [web_deployment.md](web_deployment.md)。`deploy/install_host.sh` **不**安装系统软件包，也 **不**修改 firewalld。

CentOS Linux 8 已于 2021-12-31 停止维护。下文软件源按归档源 `vault.centos.org` 编写，仅用于仍在运行的实验室固定机。

## 本机路径

| 用途 | 路径 |
| --- | --- |
| 项目代码（`paths.install_dir`） | `/staging/fanyucai/bacterial_assembly` |
| Python 虚拟环境 | `/staging/fanyucai/bacterial_assembly/.venv` |
| 分析数据根（默认） | `/srv/bacterial-assembly/data` |
| 现场配置 | `/etc/bacterial-assembly/host-deployment.yaml` |
| 运行时秘密 | `/etc/bacterial-assembly/assembly.env` |
| 服务用户 | `bacterial` |
| Web 端口（默认） | `8000` |

若 `/staging` 才是大容量盘，可在首次安装时把数据根改到例如 `/staging/fanyucai/bacterial_assembly_data`，见下文 `--data-root`。

## 系统要求

与仓库部署文档一致：

- Linux x86_64 或 aarch64
- Python ≥ 3.10（`install_host.sh` 检查的是 `python3`）
- 系统包 PostgreSQL 16+、Redis 7+
- Docker Engine；生信工具只在镜像 `bacterial:latest` 中运行
- 数据根建议预留 ≥ 20 GiB；构建工具镜像还需要额外磁盘与外网

CentOS 8 默认软件 **达不到** 上述版本，不能直接用 AppStream 里的 `python3`（3.6）、`python39`（3.9）、发行版 PostgreSQL 模块或 Redis 5/6：

| 组件 | CentOS 8 默认情况 | 本说明采用 |
| --- | --- | --- |
| Python | `python3` 为 3.6；AppStream 最高 `python39` | 源码安装 Python 3.11，并让 `python3` 指向它 |
| PostgreSQL | AppStream 模块为 10/12/13 | PGDG 的 PostgreSQL 16 |
| Redis | AppStream 为 5/6 | Remi 的 Redis 7.2 |
| Docker | 无官方持续更新的 CentOS 8 源 | Docker 的 RHEL 8 软件源 |

不要改 `/usr/libexec/platform-python`。`dnf` 依赖它。

建议硬件（细菌基因组组装，含 SPAdes / Unicycler）：8 核以上 CPU、32 GiB 以上内存。具体线程与内存由程序按主机有效资源的 90% 分配。

## 1. 准备软件源与基础工具

确认系统版本：

```bash
cat /etc/centos-release
uname -m
```

把已失效的镜像列表改到 Vault（仅当 `dnf` 无法下载时需要）：

```bash
sudo sed -i 's/^mirrorlist=/#mirrorlist=/' /etc/yum.repos.d/CentOS-Linux-*.repo
sudo sed -i 's|^#baseurl=http://mirror.centos.org|baseurl=http://vault.centos.org|' /etc/yum.repos.d/CentOS-Linux-*.repo
sudo dnf clean all
sudo dnf makecache
```

启用 PowerTools（Remi / 部分依赖需要），并安装编译与下载工具：

```bash
sudo dnf install -y dnf-plugins-core
sudo dnf config-manager --set-enabled powertools || \
  sudo dnf config-manager --set-enabled PowerTools
sudo dnf install -y \
  gcc gcc-c++ make \
  openssl-devel bzip2-devel libffi-devel zlib-devel \
  readline-devel sqlite-devel xz-devel \
  curl ca-certificates tar gzip \
  policycoreutils-python-utils
```

确认 `/staging/fanyucai` 存在，且服务用户稍后能进入该路径：

```bash
sudo mkdir -p /staging/fanyucai
sudo chmod 755 /staging /staging/fanyucai
```

把本仓库放到指定目录（已在该路径则跳过复制）：

```bash
# 示例：从已有拷贝同步
sudo mkdir -p /staging/fanyucai/bacterial_assembly
sudo rsync -a --delete /path/to/bacterial_assembly/ /staging/fanyucai/bacterial_assembly/
# 或：
# sudo git clone <仓库地址> /staging/fanyucai/bacterial_assembly

test -f /staging/fanyucai/bacterial_assembly/web/app.py
sudo chmod -R a+rX /staging/fanyucai/bacterial_assembly
```

## 2. 安装 Python 3.11

CentOS Linux 8 没有可用的 Python 3.10+ RPM，从源码安装。版本号可换成当前 3.11 或 3.12 的稳定发行包。

```bash
cd /tmp
curl -fsSLO https://www.python.org/ftp/python/3.11.11/Python-3.11.11.tgz
tar -xf Python-3.11.11.tgz
cd Python-3.11.11
./configure --prefix=/usr/local --enable-optimizations --with-ensurepip=install
make -j"$(nproc)"
sudo make altinstall
```

`altinstall` 会安装 `python3.11`，不会覆盖系统 Python。然后让 `python3` 指向 3.11，并确认 **sudo 环境下** 也是 3.11（`install_host.sh` 必须以 root 运行）：

```bash
sudo alternatives --install /usr/bin/python3 python3 /usr/local/bin/python3.11 311
sudo alternatives --set python3 /usr/local/bin/python3.11
python3 -V
sudo python3 -V
python3 -m venv -h >/dev/null
python3 -m pip -V
```

两条 `-V` 都必须显示 `Python 3.11.x`（或你安装的 ≥ 3.10 版本）。若 `sudo python3 -V` 仍是 3.6，安装脚本会直接退出。

## 3. 安装 PostgreSQL 16

禁用发行版 PostgreSQL 模块，改用 PGDG：

```bash
sudo dnf install -y https://download.postgresql.org/pub/repos/yum/reporpms/EL-8-x86_64/pgdg-redhat-repo-latest.noarch.rpm
sudo dnf -qy module disable postgresql
sudo dnf clean all
sudo dnf install -y postgresql16-server postgresql16 postgresql16-contrib
sudo /usr/pgsql-16/bin/postgresql-16-setup initdb
sudo systemctl enable --now postgresql-16
```

项目 systemd 单元写的是 `postgresql.service`，且 `ExecStartPre` 在精简 `PATH` 里查找 `pg_isready`。PGDG 的服务名和二进制路径与此不同，需要做兼容：

```bash
sudo ln -sfn /usr/lib/systemd/system/postgresql-16.service /etc/systemd/system/postgresql.service
sudo ln -sfn /usr/pgsql-16/bin/pg_isready /usr/local/bin/pg_isready
sudo ln -sfn /usr/pgsql-16/bin/psql /usr/local/bin/psql
sudo systemctl daemon-reload
sudo systemctl enable --now postgresql
command -v pg_isready
pg_isready
```

允许本机用密码连接。编辑 `/var/lib/pgsql/16/data/pg_hba.conf`，保证有类似一行（已有则不必重复）：

```text
host    assembly    assembly    127.0.0.1/32    scram-sha-256
```

如修改了 `pg_hba.conf`：

```bash
sudo systemctl reload postgresql-16
```

创建与默认 YAML 一致的角色和数据库。把下面的密码换成强随机值，稍后写入 `DATABASE_URL`：

```bash
sudo -u postgres psql -c "CREATE USER assembly WITH PASSWORD '换成强密码';"
sudo -u postgres psql -c "CREATE DATABASE assembly OWNER assembly;"
PGPASSWORD='换成强密码' psql -h 127.0.0.1 -U assembly -d assembly -c 'SELECT 1;'
```

## 4. 安装 Redis 7

```bash
sudo dnf install -y https://dl.fedoraproject.org/pub/epel/epel-release-latest-8.noarch.rpm
sudo dnf install -y https://rpms.remirepo.net/enterprise/remi-release-8.rpm
sudo dnf module reset -y redis
sudo dnf module enable -y redis:remi-7.2
sudo dnf module install -y redis:remi-7.2
sudo systemctl enable --now redis
redis-server --version
redis-cli ping
```

`redis-cli ping` 应返回 `PONG`。确认 Redis 只监听本机（`bind 127.0.0.1` 或等价配置）。

## 5. 安装 Docker Engine

CentOS 8 的 Docker 官方源已停止更新。使用 RHEL 8 源，并把 `$releasever` 固定为 `8`，避免 CentOS 8.5 去请求不存在的 `8.5` 目录：

```bash
sudo dnf install -y dnf-plugins-core
sudo dnf config-manager --add-repo https://download.docker.com/linux/rhel/docker-ce.repo
sudo sed -i 's/\$releasever/8/g' /etc/yum.repos.d/docker-ce.repo
sudo dnf install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin
sudo systemctl enable --now docker
sudo docker info
sudo docker run --rm hello-world
```

若 `hello-world` 因 SELinux 失败，先查看 `sudo ausearch -m avc -ts recent`，再按现场策略处理；不要把 Docker socket 暴露到网络。

## 6. 构建生信工具镜像

在项目目录构建。镜像较大，需要外网访问 Alpine、GitHub 与 conda 频道：

```bash
cd /staging/fanyucai/bacterial_assembly
sudo ./docker/build.sh
sudo docker image inspect bacterial:latest >/dev/null
```

平台由脚本按宿主机架构选择 `linux/amd64` 或 `linux/arm64`。说明见 [docker_tools.md](docker_tools.md)。

## 7. 准备数据目录与 SELinux

默认数据根：

```bash
sudo mkdir -p /srv/bacterial-assembly/data
```

CentOS 8 默认 SELinux Enforcing。工具容器按宿主机原路径 bind 数据目录，且不附加 `:z`。给数据根打上容器可写标签：

```bash
sudo semanage fcontext -a -t container_file_t '/srv/bacterial-assembly(/.*)?' 2>/dev/null || \
  sudo semanage fcontext -m -t container_file_t '/srv/bacterial-assembly(/.*)?'
sudo restorecon -Rv /srv/bacterial-assembly
```

若数据根改到 `/staging/...`，把上面路径换成实际 `data_dir`。

项目代码目录需要服务用户能读、能执行：

```bash
sudo chmod 755 /staging /staging/fanyucai
sudo chmod -R a+rX /staging/fanyucai/bacterial_assembly
```

## 8. 首次运行安装程序（写入现场配置）

确认 PostgreSQL、Redis、Docker 已监听，且 `bacterial:latest` 已存在：

```bash
pg_isready
redis-cli ping
sudo docker info >/dev/null
sudo docker image inspect bacterial:latest >/dev/null
```

首次安装时指定项目目录。数据根若保持默认，可省略 `--data-root`：

```bash
cd /staging/fanyucai/bacterial_assembly
sudo ./deploy/install_host.sh \
  --repo /staging/fanyucai/bacterial_assembly
```

若数据放在 `/staging`：

```bash
sudo ./deploy/install_host.sh \
  --repo /staging/fanyucai/bacterial_assembly \
  --data-root /staging/fanyucai/bacterial_assembly_data
```

这一步会创建 `.venv`、安装 `requirements.txt`、创建用户 `bacterial`、写入现场 YAML 和 `assembly.env`。因为秘密尚未填写，脚本会在类似下面的位置停下，这是预期行为：

```text
error: /etc/bacterial-assembly/assembly.env: set ASSEMBLY_WEB_SECRET
error: /etc/bacterial-assembly/assembly.env: replace CHANGE_ME in DATABASE_URL
```

`--repo` 会同时把 `paths.venv_dir` 设为 `/staging/fanyucai/bacterial_assembly/.venv`。升级时不要改现场 YAML 里已经写好的路径，除非你有意搬迁。

## 9. 编辑现场 YAML 与秘密

查看合并后的配置：

```bash
cd /staging/fanyucai/bacterial_assembly
sudo PYTHONPATH=. .venv/bin/python deploy/configure_host.py summary
```

确认至少包含：

```text
install_dir=/staging/fanyucai/bacterial_assembly
venv_dir=/staging/fanyucai/bacterial_assembly/.venv
```

按需编辑 `/etc/bacterial-assembly/host-deployment.yaml`（端口、数据根、数据库名等）。`workers.qc.concurrency` 与 `workers.assembly.concurrency` 必须为 `1`。

```bash
sudo PYTHONPATH=. .venv/bin/python deploy/configure_host.py validate
sudo PYTHONPATH=. .venv/bin/python deploy/configure_host.py summary
```

再编辑 `/etc/bacterial-assembly/assembly.env`：

```bash
sudo grep -E 'ASSEMBLY_REPO|ASSEMBLY_DATA_ROOT|ASSEMBLY_VENV|DATABASE_URL|REDIS_URL' \
  /etc/bacterial-assembly/assembly.env
```

必须改两处：

1. `ASSEMBLY_WEB_SECRET`：填入 `openssl rand -hex 32` 的输出  
2. `DATABASE_URL`：把 `CHANGE_ME` 换成第 3 步的数据库密码  

`DATABASE_URL` / `REDIS_URL` 的主机、端口、库名、用户必须与 YAML 一致。`ASSEMBLY_REPO` 应为 `/staging/fanyucai/bacterial_assembly`。

```bash
sudo chmod 600 /etc/bacterial-assembly/assembly.env
```

若改过 YAML 中的连接目标，需要保留密码并重建 URL：

```bash
cd /staging/fanyucai/bacterial_assembly
sudo PYTHONPATH=. .venv/bin/python deploy/configure_host.py write-env --sync-connection-urls
```

然后再把 `DATABASE_URL` 中的密码补回去（若被占位符覆盖）。

## 10. 完成安装并做就绪检查

```bash
cd /staging/fanyucai/bacterial_assembly
sudo ./deploy/install_host.sh \
  --repo /staging/fanyucai/bacterial_assembly
```

成功时会跑数据库迁移、安装三个 systemd 单元，并登记开机自启。然后检查：

```bash
cd /staging/fanyucai/bacterial_assembly
sudo PYTHONPATH=. .venv/bin/python deploy/check_host.py --phase infra
sudo PYTHONPATH=. .venv/bin/python deploy/check_host.py --phase env
sudo PYTHONPATH=. .venv/bin/python deploy/check_host.py
```

结果为 `PASS` / `WARNING` / `FAIL`。存在 `FAIL` 时不要启动。`WARNING` 需要人工确认，例如数据盘剩余空间。

## 11. 配置防火墙并启动

安装脚本不改 firewalld。把网段换成实验室实际 CIDR 后再放行，细节见 [security.md](security.md)：

```bash
# 示例：实验室网段 192.168.10.0/24，管理网 192.168.1.0/24
sudo firewall-cmd --permanent --add-rich-rule='rule family=ipv4 source address=192.168.10.0/24 port port=8000 protocol=tcp accept'
sudo firewall-cmd --permanent --add-rich-rule='rule family=ipv4 source address=127.0.0.1 port port=5432 protocol=tcp accept'
sudo firewall-cmd --permanent --add-rich-rule='rule family=ipv4 source address=127.0.0.1 port port=6379 protocol=tcp accept'
sudo firewall-cmd --permanent --add-rich-rule='rule family=ipv4 source address=192.168.1.0/24 port port=22 protocol=tcp accept'
sudo firewall-cmd --reload
```

不要把 8000、5432、6379 或 Docker socket 暴露到公网。本剖面使用内网 HTTP，`ASSEMBLY_SESSION_COOKIE_SECURE=false`。

启动应用服务：

```bash
cd /staging/fanyucai/bacterial_assembly
sudo ./deploy/install_host.sh --start
# 或
sudo ./deploy/start.sh
sudo ./deploy/status.sh
```

浏览器访问 `http://<主机内网地址>:8000`。首次部署若还没有 `admin`，应用会创建内置管理员，初始口令 `123456`，登录后必须改密。之后在「用户管理」中开通其他账号。

本机快速确认：

```bash
curl -I http://127.0.0.1:8000/login
sudo journalctl -u bacterial-web -u bacterial-worker-qc -u bacterial-worker-assembly -n 50 --no-pager
```

## 日常命令

均在项目目录执行：

```bash
cd /staging/fanyucai/bacterial_assembly
sudo ./deploy/status.sh
sudo ./deploy/logs.sh
sudo ./deploy/restart.sh
sudo ./deploy/stop.sh
```

`stop.sh` / `restart.sh` 只操作 Web 与两个 Worker，不停止 PostgreSQL、Redis 或 Docker。

## 升级

```bash
# 1. 同步代码到 /staging/fanyucai/bacterial_assembly
# 2. 若 docker/Dockerfile 有变：
cd /staging/fanyucai/bacterial_assembly
sudo ./docker/build.sh

# 3. 更新 Python 依赖
sudo /staging/fanyucai/bacterial_assembly/.venv/bin/pip install -r requirements.txt

# 4. 只补现场 YAML 缺失键，再同步 ENV、重装 unit
sudo PYTHONPATH=. .venv/bin/python deploy/configure_host.py upgrade-site
sudo PYTHONPATH=. .venv/bin/python deploy/configure_host.py write-env
sudo ./deploy/install_host.sh --repo /staging/fanyucai/bacterial_assembly
sudo PYTHONPATH=. .venv/bin/python deploy/check_host.py
sudo ./deploy/restart.sh
```

现场 `/etc/bacterial-assembly/host-deployment.yaml` 与 `assembly.env` 中的秘密在升级时保留。

## 备份

至少备份：

- `/staging/fanyucai/bacterial_assembly`（代码；`.venv` 可重建）
- 数据根（默认 `/srv/bacterial-assembly/data`）
- PostgreSQL 库 `assembly` 的 dump
- `/etc/bacterial-assembly/`（`host-deployment.yaml`、`assembly.env`、可选 `users.json`）

## 常见问题

| 现象 | 处理 |
| --- | --- |
| `dnf` 报错找不到镜像 | 按第 1 步改到 `vault.centos.org` |
| `Python >= 3.10 required` | `sudo python3 -V` 仍指向 3.6/3.9；重做第 2 步 alternatives |
| `postgresql_port` 失败 | `systemctl status postgresql-16`；`pg_isready` |
| unit 起不来，提示找不到 `pg_isready` | 确认 `/usr/local/bin/pg_isready` 软链，且 unit 的 `PATH` 含 `/usr/local/bin` |
| `After=postgresql.service` 但服务名是 `postgresql-16` | 按第 3 步建立 `postgresql.service` 软链 |
| `password authentication failed` | `pg_hba.conf` 是否允许 `127.0.0.1` 密码登录；`DATABASE_URL` 密码是否正确 |
| `docker info failed` | `systemctl status docker`；当前用户是否在 `docker` 组 |
| 工具容器 Permission denied | 数据根 SELinux 标签；`ausearch -m avc -ts recent` |
| 局域网打不开 8000 | firewalld 是否放行实验室网段；`ss -lntp \| grep 8000` |
| 无法登录 | `ASSEMBLY_SESSION_COOKIE_SECURE` 应为 `false` |
| `check_host.py` 报 `install_dir` 缺失 | 代码不在 `/staging/fanyucai/bacterial_assembly`，或现场 YAML 路径被改过 |
| 服务用户读不到代码 | `/staging`、`/staging/fanyucai` 需 `755`，项目目录需对其他用户可读可执行 |

更多部署与安全说明见 [host_deployment.md](host_deployment.md)、[security.md](security.md)。
