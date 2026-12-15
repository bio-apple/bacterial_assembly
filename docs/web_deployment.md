# Web

系统名称是「微生物 NGS 数据分析系统」。用户登录后进入首页 `/overview`。侧栏还有分析模块 `/modules`、任务列表 `/history`、用户管理 `/admin/accounts`、硬件信息 `/device`。当前可进入的分析入口为基因组 de novo 组装（`/`）；侧栏其他分析模块入口不可进入。安装与进程配置见 [host_deployment.md](host_deployment.md)。会话 cookie / 代理信任默认见 [security.md](security.md)。

## 样本

新建任务必填样本编号。选填的样本名称、菌种名称、菌株编号、样本类型、送检单位、采样日期和备注记在样本上。测序批次和测序平台记在这一对 FASTQ 上。再次使用同一编号沿用该样本；留空的选填项不覆盖已有内容。

## 账号与密钥

账号与密码哈希保存在 PostgreSQL `users` 表（scrypt/pbkdf2）。空库可用 `ASSEMBLY_USERS_FILE`（示例 `/etc/bacterial-assembly/users.json`）导入：`python -m web.migrate_users_json`。密钥在 `assembly.env` 的 `ASSEMBLY_WEB_SECRET`。不提供公开注册或自助删号。

生成密码哈希：

```bash
/opt/bacterial-assembly/.venv/bin/python /opt/bacterial-assembly/web/password_hash.py
```

账号分两种**角色**：普通用户（`user`）和管理员（`admin`），存于 `users.role`，开通时在「用户管理」表单中选择（默认普通用户），之后不可更改。内置管理员是用户名 `admin` 的账号：应用启动时若还没有这个账号，写入初始口令 `123456` 的哈希、角色 `admin` 并标记**须修改密码**；账号已存在则不改密码、不改该标记（仅在角色缺失时补为 `admin`）。所有管理员权限相同，都可以开通预配置账号、重置他人密码、禁用、启用或删除其他账号；不能禁用或删除 `admin`，也不能禁用或删除当前登录账号。开通账号与管理员重置密码后均标记须修改密码；`users.json` 导入不标记。密码至少 12 个字符，且不能等于用户名或初始口令 `123456`。处于须修改密码时，登录后建立完整会话，但**改密门禁**只允许改密页与退出：其余页面重定向到改密，同源 `/api/*` 返回 `403`（`code=must_change_password`）；须修改密码期间改密不必再填当前密码。成功改密后清除标记。登录与改密每次校验 PostgreSQL 中的哈希；已禁用账号无法登录，已登录会话在后续请求中会被强制退出。

删除账号会去掉该账号名下的样本、测序数据、上传、分析任务、通知和数据目录中的对应文件；有分析任务停不下来时账号保持原样。`users.json` 不因单账号删除或恢复出厂设置而改写。

硬件信息页提供仅管理员可用的「恢复出厂设置」：清除内置 `admin` 以外的所有账号（含其他管理员）及所有账号的数据、分析记录和数据根下的上传/任务/报告/临时文件；执行前要求输入确认文字，并先停止活动任务。操作保留 `admin` 账号及其密码与是否须修改密码、数据库结构、**部署配置**和 `users.json`；若任务无法停止则不删除。

硬件信息页还提供仅管理员可用的 **应用服务重启**：可在有活动任务时重启 Web 与两个 Worker，启动后按断点续跑恢复；不重启 PostgreSQL、Redis 或 Docker；此操作需由部署脚本安装的受限 helper 执行。

普通用户的侧栏不显示「用户管理」；直接访问该页面也只能前往修改自己的密码。任务、日志和结果只对提交该任务的账号开放；管理员可打开全部任务，但重新分析仅限任务所有者。

首页 `/overview` 展示：任务数量、流水线现状（五个站点上正在运行的步骤数）、近 14 天每日提交、任务状态分布、本机 CPU/内存/磁盘仪表（每几秒刷新）和最近任务；图表只用数据库与主机的真实数据。时间在浏览器中按本地时区显示。管理员另见「调度运维」区块：当前取消中任务与最近恢复事件；机读接口为 `GET /api/admin/metrics`（仅管理员，含队列深度、各状态计数、本进程恢复/补偿/租约回收/Docker 停容器失败计数）。

首页的「本机运行任务」面板列出所有账号的排队中、分析中和取消中任务（跨账号活动任务可见性，见 [CONTEXT.md](../CONTEXT.md)）。接口 `GET /api/machine/active-jobs` 只返回 `label`、`username`、`status`、`queued_at`、`started_at` 与汇总 `progress`，不含样本名、文件名、日志或结果链接，也不提供跨账号的详情或操作。

应用启动时断点续跑失败默认**宽松**：只记日志，不阻止 Web 进程启动（见 `web/http/bootstrap.py`）。严格失败即退出尚未提供；运维应靠日志与 `/api/admin/metrics` 发现恢复异常。

## 上传与校验

浏览器按 8 MiB 分片上传 R1/R2。上传库表状态为 `pending` / `uploading` / `completed` / `failed` / `consumed`：

1. **字节校验**：SHA-256 与浏览器提交值一致  
2. **记录校验**：`.gz` 完整 gzip → `completed`（不含 ValidateFastq）  
3. **配对检查**：创建或重新分析前核对 R1/R2  
4. **FASTQ 记录检查**：任务入队后、fastp 之前对任务输入 R1/R2 各运行 ValidateFastq（退出码 0，且输出含 `no errors found`）  

任一步失败都不能启动组装。数据目录布局见 [architecture.md](architecture.md)。

## 任务状态

| 英文 | 中文 |
| --- | --- |
| `queued` | 排队中 |
| `running` | 分析中 |
| `succeeded` | 已完成 |
| `partial_success` | 部分完成 |
| `failed` | 失败 |
| `cancelling` | 取消中 |
| `cancelled` | 已取消 |

所有账号共享全局 FIFO 队列，一次只运行一个完整分析任务。任务按提交顺序启动；成功、失败或确认取消后再启动下一项。若取消时未能确认停止容器，任务保持 `cancelling`，不会提前释放运行槽。

全部组装方法成功为已完成；至少一种成功且至少一种失败为部分完成（可下载已有结果）。可取消 `queued` 或 `running`。任务状态描述整次分析；单方法成败见 `assembly_outcome.json` 与步骤记录（步骤读模型见 [architecture.md](architecture.md) / CONTEXT）。

`/history` 是唯一的任务列表页（含历史任务）：普通账号按归属隔离；管理员可看全部任务并按「所属用户」筛选。支持搜索（样本编号任意位置、任务 ID 开头）、分析模块、组装方法、任务状态、提交日期范围筛选与排序，分页。每行显示**步骤进度**（已完成步骤数 / 总步骤数及当前步骤，不显示百分比）。操作列为查看结果（`/jobs/<id>?tab=results`）、下载日志、删除；可批量重新分析、批量取消（仅自己的任务）；`/history/export.csv` 按当前筛选导出全部符合条件的任务（最多 10000 条）。`/jobs/<id>` 单页内切换「分析结果 / 任务详情」；默认分析结果；顶栏取消（进行中）。HTML/TSV 附件下载走 `/api/jobs/<id>/reports/*`，TSV 带 UTF-8 BOM 便于 Excel。重新分析新建任务；创建与重新分析经 intake 写入后由 `web/task_scheduler` 按全局 FIFO 准入。

## 模块扩展

`/modules` 由 `web/http/modules.py` 中的 `ANALYSIS_MODULES` 驱动。网络与会话安全见 [security.md](security.md)。术语见 [CONTEXT.md](../CONTEXT.md)。
