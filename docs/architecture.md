# 系统架构

包布局见 [developer_guide.md](developer_guide.md)。安装与进程见 [host_deployment.md](host_deployment.md)。任务状态字面量见 [api_contract.md](api_contract.md)。本文只写运行时拓扑、调度与数据存储。

## 拓扑

```text
Flask / API
    |
    +---- PostgreSQL（业务数据：账号、样本、上传、任务、步骤、通知）
    |
    +---- Redis / RQ
              |
     +--------+--------+
     |                 |
     v                 v
  组装队列            QC 队列
  worker-assembly     worker-qc
  SPAdes/…            ValidateFastq / fastp / QUAST / summary
     |                 |
     +--------+--------+
              |
              v
     ASSEMBLY_DATA_ROOT 共享卷
     + Docker Engine（生信工具容器）
```

- API 不执行生信软件，不等待容器结束。
- 默认部署各运行一个 QC Worker 与一个组装 Worker；`workers.*.concurrency` 必须为 1（见 `deploy/config/host-deployment.schema.yaml`）。
- Flask / Worker 在宿主机运行；生信软件仅在白名单工具镜像中运行（见 [docker_tools.md](docker_tools.md)）。
- PostgreSQL 是唯一业务数据源。Redis 只承担 RQ 队列和短期协调，不保存任务成败。文件产物在共享数据根。

## 全局任务调度

- 所有账号共享一个 FIFO 分析队列；同一时刻至多有一个 Web 分析任务处于 `running`。存在 `cancelling` 任务时也不准入下一任务。
- 顺序以任务写入 PostgreSQL 的 `created_at` 为准；同时提交时由数据库串行化入队，并以任务 ID 打破并列。
- 一个任务从 ValidateFastq 开始。任务写入终态（`succeeded` / `partial_success` / `failed` / `cancelled`）后释放运行槽并准入下一排队任务。发布到 `output/` 与归档在放槽之后执行。取消未能确认停止容器时保持 `cancelling`，不放槽。
- 新任务的任务记录、初始步骤计划和上传文件消费状态在同一 PostgreSQL 事务中提交；准备失败时整体回滚。
- 应用服务重启后按断点续跑恢复（`web/tasks/job_recovery.py`）。恢复顺序：收尾「取消中」→ 中断的「进行中」工作项整项重做 → 投递补偿 → 按 FIFO 准入「排队中」。
- 工作项领取后持有租约 `LEASE_TTL_SECONDS`（180 秒），心跳间隔为 `max(15, LEASE_TTL_SECONDS // 6)` 秒，即 30 秒。租约过期且任务仍为 `running`、未请求取消时，按断点续跑整项回收为 `queued` 并退回 attempt。取消中禁止回收。超时遗弃 `ABANDON_BACKSTOP_SECONDS`（7200 秒）是最终保底：超长仍 `running` 的工作项标 `failed` 并消耗重试额度。
- 仅一个进程通过顾问锁执行恢复策略。任务/工作项合法状态转移由 `web/tasks/task_lifecycle.py` 约束。待投递记录与关键状态变更同事务写入。
- `POST /api/jobs` 在任务受理后返回 202，并带 `admission`（`admitted` | `deferred`）与 `delivery`（`delivered` | `pending`）。提交幂等键默认 24 小时。
- 任务受理来源只有已完成的上传会话（`r1_session` / `r2_session`）与重新分析。磁盘动作由 `web/intake/task_staging.py` 持有，失败整体回滚。
- fastp 成功后，所选组装方法都投递到组装队列。默认组装 Worker concurrency 为 1，同一时刻只跑一种方法。

调度入口：`web/tasks/task_scheduler` 负责准入与放槽；`web/tasks/work_item_delivery` 负责投递与租约回收；`web/tasks/orchestrator` 推进单任务步骤依赖。模块表见 [developer_guide.md](developer_guide.md)。

## 工作项

| 类型 | 队列 | 入口 |
| --- | --- | --- |
| ValidateFastq | qc | `web/tasks/step_runners.py` |
| fastp | qc | `scripts/run_fastp.py` |
| assembly | assembly | `scripts/run_<method>.py` + `filter_contigs.py` |
| quast | qc | 同一工作项内按长度口径调用 `run_quast.py` |
| summary | qc | `summarize_quast.py` + `assembly_outcome.json` |

Redis 消息只带 `step_id` 等调度元数据。`TASK_BACKEND=postgres_rq`。启动须配置 `DATABASE_URL` 与 `REDIS_URL`。

分析步骤与 CLI 退出码见 [usage.md](usage.md)。资源预算见同一文档。

## 状态

分析任务：`queued` | `running` | `cancelling` | `cancelled` | `succeeded` | `partial_success` | `failed`

- ValidateFastq 或 fastp 失败，或全部所选组装失败 → `failed`
- 至少一种组装成功且至少一种失败 → `partial_success`
- 全部组装成功 → `succeeded`（QUAST 失败不改变该终态）
- 取消保留已完成产物；停容器失败时保持 `cancelling`

工作项：`pending` | `queued` | `running` | `succeeded` | `failed` | `cancelled` | `skipped`

中文标签以 `web/http/api_contract.py` 为准。自动重试仅限基础设施类错误，`job_steps.max_attempts` 默认为 3。

合法任务转移：新建 → `queued`；`queued` → `running` / `cancelling` / `failed`；`running` → `cancelling` / `succeeded` / `partial_success` / `failed` / `queued`；`cancelling` → `cancelled` 或保持 `cancelling`。

## 数据存储

| 存储 | 内容 |
| --- | --- |
| PostgreSQL | `users`、`samples`、`sequencing_batches`、`uploads`、`jobs`、`job_steps`、`notices`、`status_transitions`、`job_idempotency_keys`、`step_delivery_outbox` |
| Redis | RQ 队列与短期协调 |
| 磁盘 `ASSEMBLY_DATA_ROOT` | FASTQ、结果、日志、报告、归档；库中只存路径 |
| `users.json`（可选） | 空库时导入账号；登录权威在 PostgreSQL `users` |

Schema 在 `migrations/*.sql`，由 `python -m web.migrate_pg` 应用（Web 启动时也会执行）。列定义以迁移文件为准。

- `samples.name` 是样本编号，同一账号下唯一
- `jobs.module_id` 默认 `genome-assembly`
- `job_steps.step_type`：`validatefastq` | `fastp` | `assembly` | `quast` | `summary` | `noop`（`noop` 仅本地 smoke）
- 访问经 `web/infra/pg.py`；时间为 UTC ISO-8601

```text
uploads/{chunks,incoming,validated}/
jobs/<id>/{input,work,output,logs}/
reports/<id>/
archive/
temp/
```
