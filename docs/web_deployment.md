# Web 使用

安装与进程见 [host_deployment.md](host_deployment.md)。会话与防火墙见 [security.md](security.md)。任务状态字面量见 [api_contract.md](api_contract.md)。调度见 [architecture.md](architecture.md)。

用户登录后进入首页 `/overview`。侧栏还有分析模块 `/modules`、任务列表 `/history`、用户管理 `/admin/accounts`、硬件信息 `/device`。当前可进入的分析入口为基因组 de novo 组装（`/`）。

## 样本

新建任务必填样本编号。选填的样本名称、菌种名称、菌株编号、样本类型、送检单位、采样日期和备注记在样本上。测序批次和测序平台记在这一对 FASTQ 上。再次使用同一编号沿用该样本；留空的选填项不覆盖已有内容。

## 登录与账号

账号保存在 PostgreSQL `users`。空库可用 `ASSEMBLY_USERS_FILE`（示例 `/etc/bacterial-assembly/users.json`）导入：`python -m web.migrate_users_json`。密钥在 `assembly.env` 的 `ASSEMBLY_WEB_SECRET`。系统不提供公开注册或自助删号。

生成密码哈希：

```bash
/opt/bacterial-assembly/.venv/bin/python /opt/bacterial-assembly/web/password_hash.py
```

角色为普通用户（`user`）或管理员（`admin`），开通后不可更改。内置管理员用户名为 `admin`：库中还没有该账号时，写入初始口令 `123456` 并标记须修改密码。所有管理员权限相同。不能禁用或删除 `admin`，也不能禁用或删除当前登录账号。

密码至少 12 个字符，且不能等于用户名或初始口令 `123456`。处于须修改密码时，只能改密或退出；同源 `/api/*` 返回 `403`（`code=must_change_password`）。

删除账号会去掉该账号名下的样本、测序数据、上传、分析任务、通知和对应文件；有分析任务停不下来时账号保持原样。

硬件信息页上，管理员可执行恢复出厂设置和应用服务重启。恢复出厂设置清除内置 `admin` 以外的账号及用户数据，保留 `admin` 的口令与是否须修改密码、数据库结构和部署配置。应用服务重启只重启 Web 与两个 Worker。

普通用户不能打开用户管理。任务、日志和结果只对提交该任务的账号开放；管理员可打开全部任务，重新分析仅限任务所有者。

首页展示任务数量、流水线现状、近 14 天提交、任务状态分布、本机仪表和最近任务。管理员另见「调度运维」，机读接口为 `GET /api/admin/metrics`。「本机运行任务」列出所有账号的活动任务，接口 `GET /api/machine/active-jobs` 只返回 `label`、`username`、`status`、`queued_at`、`started_at` 与汇总 `progress`。

启动时断点续跑失败只记日志，Web 进程继续启动。异常见日志与 `/api/admin/metrics`。

## 上传与校验

浏览器按 8 MiB 分片上传 R1/R2。上传状态为 `pending` / `uploading` / `completed` / `failed` / `consumed`。

1. 字节校验：SHA-256 与浏览器提交值一致
2. 记录校验：`.gz` 须为完整 gzip
3. 配对检查：创建或重新分析前核对 R1/R2
4. FASTQ 记录检查：任务入队后、fastp 之前运行 ValidateFastq

任一步失败都不能启动组装。

## 任务列表与结果

`/history` 支持搜索、筛选、排序和分页。普通账号只看自己的任务；管理员可看全部任务。每行显示步骤进度（已完成步骤数 / 总步骤数及当前步骤）。可查看结果、下载日志、删除；可批量重新分析、批量取消自己的任务。`/history/export.csv` 按当前筛选导出，最多 10000 条。

`/jobs/<id>` 可切换「分析结果 / 任务详情」。报告下载走 `/api/jobs/<id>/reports/*`。重新分析会新建任务。

`/modules` 由 `web/intake/modules.py` 中的 `ANALYSIS_MODULES` 驱动。
