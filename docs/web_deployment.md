# Web

系统名称是「微生物 NGS 数据分析系统」。用户登录后进入首页 `/overview`。侧栏还有分析模块 `/modules`、任务列表 `/history`、用户管理 `/admin/accounts`、硬件信息 `/device`。基因组 de novo 组装在 `/`。物种鉴定、耐药基因分析、毒力基因分析、分子分型在侧栏标为规划中，不能进入。安装与进程配置见 [host_deployment.md](host_deployment.md)。

## 样本

新建任务必填样本编号。选填的样本名称、菌种名称、菌株编号、样本类型、送检单位、采样日期和备注记在样本上。测序批次和测序平台记在这一对 FASTQ 上。再次使用同一编号沿用该样本；留空的选填项不覆盖已有内容。

## 账号与密钥

账号与密码哈希在 PostgreSQL `users` 表。空库可用 `ASSEMBLY_USERS_FILE`（示例 `/etc/bacterial-assembly/users.json`）导入：`python -m web.migrate_users_json`。`ASSEMBLY_WEB_SECRET` 等在 `assembly.env`。**实验室固定机部署**下浏览器经局域网 HTTP 访问 Gunicorn（`0.0.0.0:8000`）：`ASSEMBLY_SESSION_COOKIE_SECURE=false`，且 `ASSEMBLY_TRUST_PROXY=false`。生成密码哈希：

```bash
/opt/bacterial-assembly/.venv/bin/python /opt/bacterial-assembly/web/password_hash.py
```

平台管理员是账号 `admin`。应用启动时若还没有这个账号，写入初始密码 `123456` 的哈希；已存在则不改密码。只有 `admin` 可以开通账号、重置他人密码、禁用、启用或删除其他账号，且不能删除 `admin`。不提供公开注册。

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

所有账号共享全局 FIFO 队列，一次只运行一个完整分析任务。任务按提交顺序启动；成功、失败或确认取消后再启动下一项。若取消时未能确认停止容器，任务保持 `cancelling`，不会提前释放运行槽。启用该调度策略时已有运行任务会先完成，不会被强制终止。

全部组装方法成功为已完成；至少一种成功且至少一种失败为部分完成（可下载已有结果）。可取消 `queued` 或 `running`。任务状态描述整次分析；单方法成败见 `assembly_outcome.json` 与步骤记录（步骤读模型见 [architecture.md](architecture.md) / CONTEXT）。

`/history` 普通账号按归属隔离；平台管理员可看全部任务并按「所属用户」筛选。表列在分析模块后含所属用户。操作列为查看结果（`/jobs/<id>?tab=results`）、下载日志、删除；可批量重新分析（仅自己的任务）。`/jobs/<id>` 单页内切换「分析结果 / 任务详情」；默认分析结果；顶栏取消（进行中）。HTML/TSV 附件下载走 `/api/jobs/<id>/reports/*`，TSV 带 UTF-8 BOM 便于 Excel。重新分析新建任务；创建与重新分析经 intake 写入后由 `web/task_scheduler` 按全局 FIFO 准入。

## 模块扩展

`/modules` 由 `web/modules.py` 中的 `ANALYSIS_MODULES` 驱动。安全与数据清理见 [security.md](security.md)。术语见 [CONTEXT.md](../CONTEXT.md)。
