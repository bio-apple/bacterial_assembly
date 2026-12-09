# 实验室固定机部署：应用服务直出 HTTP，系统包 PG/Redis

默认部署剖面为 **实验室固定机部署**。面向实验室固定 Linux 机：**实验室内网访问**下由 Gunicorn 监听 `0.0.0.0:8000` 提供 HTTP，不安装 Nginx 等反向代理；`ASSEMBLY_SESSION_COOKIE_SECURE=false`，且默认不启用 `ProxyFix`（`ASSEMBLY_TRUST_PROXY=false`），避免客户端伪造 `X-Forwarded-*`。PostgreSQL 与 Redis 使用系统包服务；Docker 仅运行生信工具镜像（工具容器 `network_mode=none`，不发布 Web/数据库/队列端口）。网络隔离要求物理/VLAN 与主机防火墙同时生效；防火墙由运维手动配置，仓库只提供规则示例，`install_host.sh` 不修改 firewalld/ufw。应用服务 unit 在启动前用 `pg_isready` / `redis-cli ping`（及 Worker 侧 `docker info`）做就绪检查，并以 systemd enable 实现 **开机自启**。拒绝了「本机回环 + HTTPS 反代」作为默认路径、「Compose 托管 PG/Redis」、以及「安装脚本自动改防火墙」。
