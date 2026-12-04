# 安全与数据管理

## HTTPS 反向代理

将 `deploy/nginx/bacterial-assembly.conf` 安装到 Nginx `conf.d`，替换证书路径与服务器名后重载。防火墙只开放 HTTPS；不要把应用的 8000 端口、PostgreSQL、Redis 或 Docker socket 暴露到公网。

登录使用 HttpOnly、SameSite=Lax 的会话 cookie，并验证 CSRF。`ASSEMBLY_SESSION_COOKIE_SECURE` 默认为 `true`（适合 HTTPS 反代）；浏览器若直连 `http://127.0.0.1:8000`，须在 `assembly.env` 设为 `false`。应用信任一跳 `X-Forwarded-*` 头；生产环境只应通过可信的本机反向代理访问 Gunicorn。

## 账号

账号与密码哈希保存在 PostgreSQL `users` 表（scrypt/pbkdf2）。空库可用 `ASSEMBLY_USERS_FILE`（示例 `/etc/bacterial-assembly/users.json`）导入：`python -m web.migrate_users_json`。密钥在 `assembly.env` 的 `ASSEMBLY_WEB_SECRET`。不提供公开注册或自助删号。平台管理员是用户名 `admin` 的账号。应用启动时若还没有这个账号，写入初始密码 `123456` 的哈希；账号已存在则不改密码。只有 `admin` 可以开通预配置账号、重置他人密码、禁用、启用或删除其他账号，且不能禁用或删除 `admin`。删除账号会去掉该账号名下的样本、测序数据、上传、分析任务、通知和数据目录中的对应文件；有分析任务停不下来时账号保持原样。硬件信息页还提供仅 `admin` 可用的「恢复出厂设置」：清除所有非管理员账号及所有账号的数据、分析记录和数据根下的上传/任务/报告/临时文件；执行前要求输入确认文字，并先停止活动任务。操作保留 `admin` 账号及其密码、数据库结构、部署配置和 `users.json`；若任务无法停止则不删除。`users.json` 不因单账号删除或恢复出厂设置而改写。硬件信息页还提供仅 `admin` 可用的应用服务重启：先确认没有排队中、分析中或取消中的任务，再重启 Web 与两个 Worker，不重启 PostgreSQL、Redis 或 Nginx；此操作需由部署脚本安装的受限 helper 执行。其他登录用户也能看见「用户管理」，但只能前往修改自己的密码。`admin` 开通的账号密码至少 12 个字符。登录与改密每次校验 PostgreSQL 中的哈希；已禁用账号无法登录，已登录会话在后续请求中会被强制退出。任务、日志和结果只对提交该任务的账号开放。

## Docker 组

服务用户加入 `docker` 组后方能启动/停止工具容器。docker 组成员可取得宿主机高权限；仅授可信账户，并监控 socket 访问。

## 上传路径

会话编号和暂存路径由服务器生成。请求若携带路径字段或试图穿越目录，会被拒绝。未完成或校验失败的文件不会进入 `validated` 或任务 `input`。

## 结果保留与清理

提交者可以在任务列表删除自己的分析任务。删除会先停掉尚未结束的工具容器；容器停不下来时任务保留。成功后去掉该任务在 PostgreSQL 中的记录，以及数据根里只属于这条任务的结果、日志和归档。别人的任务、样本台账和上传暂存不受影响。任务取消只停止运行并保留已有输出，不是删除。
