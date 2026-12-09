# 安全与数据管理

默认剖面为 **实验室固定机部署**（[ADR-0003](adr/0003-lab-lan-http-without-reverse-proxy.md)、[ADR-0004](adr/0004-centralized-host-deployment-config.md)）：应用服务在内网 HTTP 直出，无反向代理。部署非敏感默认值由 **统一配置中心** YAML 管理；密码与 `ASSEMBLY_WEB_SECRET` 只存在于 `assembly.env`，不得写入仓库 YAML。

## 实验室内网访问与会话

Gunicorn 监听配置中的 `web.host`/`web.port`（默认 `0.0.0.0:8000`）。登录使用 HttpOnly、SameSite=Lax 的会话 cookie，并校验 CSRF。

- `ASSEMBLY_SESSION_COOKIE_SECURE=false`（本剖面默认）：允许浏览器在 HTTP 下保存会话 cookie  
- `ASSEMBLY_TRUST_PROXY=false`（本剖面默认）：**不**启用 Werkzeug `ProxyFix`，不信任客户端传入的 `X-Forwarded-*`  
- 仅当确有可信反向代理时才设 `ASSEMBLY_TRUST_PROXY=true`，并由代理覆盖转发头  

不要把 Web 端口、PostgreSQL、Redis 或 Docker socket 暴露到公网或未授权网段。生产密码：用强随机 `ASSEMBLY_WEB_SECRET`，数据库密码只放在 `DATABASE_URL`，安装/升级不得覆盖已有秘密。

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

## 账号

账号与密码哈希保存在 PostgreSQL `users` 表（scrypt/pbkdf2）。空库可用 `ASSEMBLY_USERS_FILE`（示例 `/etc/bacterial-assembly/users.json`）导入：`python -m web.migrate_users_json`。密钥在 `assembly.env` 的 `ASSEMBLY_WEB_SECRET`。不提供公开注册或自助删号。平台管理员是用户名 `admin` 的账号。应用启动时若还没有这个账号，写入初始密码 `123456` 的哈希；账号已存在则不改密码。只有 `admin` 可以开通预配置账号、重置他人密码、禁用、启用或删除其他账号，且不能禁用或删除 `admin`。删除账号会去掉该账号名下的样本、测序数据、上传、分析任务、通知和数据目录中的对应文件；有分析任务停不下来时账号保持原样。硬件信息页还提供仅 `admin` 可用的「恢复出厂设置」：清除所有非管理员账号及所有账号的数据、分析记录和数据根下的上传/任务/报告/临时文件；执行前要求输入确认文字，并先停止活动任务。操作保留 `admin` 账号及其密码、数据库结构、**部署配置**和 `users.json`；若任务无法停止则不删除。`users.json` 不因单账号删除或恢复出厂设置而改写。硬件信息页还提供仅 `admin` 可用的 **应用服务重启**：可在有活动任务时重启 Web 与两个 Worker，启动后按断点续跑恢复；不重启 PostgreSQL、Redis 或 Docker；此操作需由部署脚本安装的受限 helper 执行。其他登录用户也能看见「用户管理」，但只能前往修改自己的密码。`admin` 开通的账号密码至少 12 个字符。登录与改密每次校验 PostgreSQL 中的哈希；已禁用账号无法登录，已登录会话在后续请求中会被强制退出。任务、日志和结果只对提交该任务的账号开放。

## Docker 组

服务用户加入 `docker` 组后方能启动/停止工具容器。docker 组成员可取得宿主机高权限；仅授可信账户，并监控 socket 访问。

## 上传路径

会话编号和暂存路径由服务器生成。请求若携带路径字段或试图穿越目录，会被拒绝。未完成或校验失败的文件不会进入 `validated` 或任务 `input`。

## 结果保留与清理

提交者可以在任务列表删除自己的分析任务。删除会先停掉尚未结束的工具容器；容器停不下来时任务保留。成功后去掉该任务在 PostgreSQL 中的记录，以及数据根里只属于这条任务的结果、日志和归档。别人的任务、样本台账和上传暂存不受影响。任务取消只停止运行并保留已有输出，不是删除。
