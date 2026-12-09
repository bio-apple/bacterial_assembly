# 安全与数据管理

默认剖面为 **实验室固定机部署**（[ADR-0003](adr/0003-lab-lan-http-without-reverse-proxy.md)、[ADR-0004](adr/0004-centralized-host-deployment-config.md)）：应用服务在内网 HTTP 直出，无反向代理。部署非敏感默认值由 **统一配置中心** YAML 管理；密码与 `ASSEMBLY_WEB_SECRET` 只存在于 `assembly.env`，不得写入仓库 YAML。

## 实验室内网访问与会话

Gunicorn 监听配置中的 `web.host`/`web.port`（默认 `0.0.0.0:8000`），**不部署反向代理**。登录使用 HttpOnly、SameSite=Lax 的会话 cookie，并校验 CSRF。

- `ASSEMBLY_SESSION_COOKIE_SECURE=false`（本剖面默认）：允许浏览器在 HTTP 下保存会话 cookie  
- `ASSEMBLY_TRUST_PROXY=false`（本剖面默认）：**不**启用 Werkzeug `ProxyFix`，不信任客户端传入的 `X-Forwarded-*`  
- 仅当确有可信反向代理时才设 `ASSEMBLY_TRUST_PROXY=true`，并由代理覆盖转发头  

不要把 Web 端口、PostgreSQL、Redis 或 Docker socket 暴露到公网或未授权网段。生产密码：用强随机 `ASSEMBLY_WEB_SECRET`，数据库密码只放在 `DATABASE_URL`，安装/升级不得覆盖已有秘密。

账号开通、须修改密码与改密门禁、禁用、删除与恢复出厂设置见 [web_deployment.md](web_deployment.md)。

## 双层网络隔离

两者同时需要，不是二选一：

1. **物理交换机 / VLAN**：外部网络无法直接路由到分析机  
2. **主机防火墙**：即使 VLAN 配置变化，主机也不向其他网段敞开服务  

`deploy/install_host.sh` **不会**修改 firewalld 或 ufw；由运维手动落实。

### 建议规则

| 端口 | 允许来源 |
| --- | --- |
| TCP 8000 | 实验室指定内网网段 |
| TCP 5432（PostgreSQL） | 本机或指定内部服务 |
| TCP 6379（Redis） | 本机或指定内部服务 |
| TCP 22（SSH） | 管理员指定网段 |

将下面示例中的网段换成实际实验室 / 管理网 CIDR。

### firewalld 示例

```bash
# 示例：实验室网段 192.168.10.0/24，管理网 192.168.1.0/24
sudo firewall-cmd --permanent --add-rich-rule='rule family=ipv4 source address=192.168.10.0/24 port port=8000 protocol=tcp accept'
sudo firewall-cmd --permanent --add-rich-rule='rule family=ipv4 source address=127.0.0.1 port port=5432 protocol=tcp accept'
sudo firewall-cmd --permanent --add-rich-rule='rule family=ipv4 source address=127.0.0.1 port port=6379 protocol=tcp accept'
sudo firewall-cmd --permanent --add-rich-rule='rule family=ipv4 source address=192.168.1.0/24 port port=22 protocol=tcp accept'
sudo firewall-cmd --reload
```

若发行版默认对局域网过宽，请先收紧默认 zone，再按上表放行。

### ufw 示例

```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow from 192.168.10.0/24 to any port 8000 proto tcp
sudo ufw allow from 127.0.0.1 to any port 5432 proto tcp
sudo ufw allow from 127.0.0.1 to any port 6379 proto tcp
sudo ufw allow from 192.168.1.0/24 to any port 22 proto tcp
sudo ufw enable
```

## 生信工具容器

工具只在 `bacterial:latest` 中运行，使用 `network_mode=none`，不把 Web、PostgreSQL 或 Redis 端口映射到容器网络。Docker Engine socket 仅宿主机上的应用服务用户可访问。

## Docker 组

服务用户加入 `docker` 组后方能启动/停止工具容器。docker 组成员可取得宿主机高权限；仅授可信账户，并监控 socket 访问。

## 上传路径

会话编号和暂存路径由服务器生成。请求若携带路径字段或试图穿越目录，会被拒绝。未完成或校验失败的文件不会进入 `validated` 或任务 `input`。

## 结果保留与清理

提交者可以在任务列表删除自己的分析任务。删除会先停掉尚未结束的工具容器；容器停不下来时任务保留。成功后去掉该任务在 PostgreSQL 中的记录，以及数据根里只属于这条任务的结果、日志和归档。别人的任务、样本台账和上传暂存不受影响。任务取消只停止运行并保留已有输出，不是删除。
