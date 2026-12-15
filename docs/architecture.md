# 系统架构

## 包布局

Web 代码按包划分：`infra`（PG/RQ/路径）、`tasks`（生命周期与执行）、`intake`（受理与上传）、`accounts`（账号与查看者）、`read_models`（只读聚合）、`http`（认证、安全头、`routes/pages` 与 `routes/api`）。依赖方向为 `http → 业务包 → infra`；只读包不依赖写侧。进程入口仍为 `web.app:app` 与 `python -m web.rq_worker`。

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
  SPAdes/…            fastp / QUAST / summary
     |                 |
     +--------+--------+
              |
              v
     ASSEMBLY_DATA_ROOT 共享卷
     + Docker Engine（生信工具容器）
```

- API 不执行生信软件，不等待容器结束。
- 组装 Worker 与 QC Worker 独立进程，共享同一数据根。
- Flask / Worker 在宿主机运行；生信软件仅在白名单工具镜像中运行（见 [docker_tools.md](docker_tools.md)）。默认部署剖面为 **实验室固定机部署**：系统包 PostgreSQL/Redis；工具容器无网络发布。安装步骤与配置中心见 [host_deployment.md](host_deployment.md)；内网 HTTP、无反向代理、会话与防火墙见 [security.md](security.md)。
- 工具镜像构建平台由宿主机判定，可被 `--platform` / `PLATFORM` 覆盖；支持 `linux/amd64` 与 `linux/arm64`。
- PostgreSQL 是唯一业务数据源：Web 与两个 Worker 都从 PostgreSQL 读写账号、样本、上传、任务、步骤和通知；任务列表、上传状态等读模型也直接查询 PostgreSQL。
- Redis 只承担 RQ 队列和短期协调；文件型分析产物存放在共享数据根，不作为业务记录的第二份真源。

## 全局任务调度

- 所有账号共享一个 FIFO 分析队列；同一时刻至多有一个 Web 分析任务处于运行中。
- 顺序以任务写入 PostgreSQL 的提交时间为准；同时提交时由数据库串行化入队，并以任务 ID 稳定打破相同时间的并列。
- 一个任务从 ValidateFastq 开始，直至结果汇总、发布/归档后才释放运行槽。成功、失败或确认取消都会推进队列；取消未能确认停止容器时仍保持 `cancelling`，后续任务不会启动。
- 新任务的任务记录、初始步骤计划和上传文件消费状态在同一 PostgreSQL 事务中提交；准备失败时整体回滚，已上传文件仍可重试。
- 更新部署或应用服务重启可不终止已有运行任务；启动时按断点续跑恢复（见 `web/tasks/job_recovery.py`）。
- 启动恢复顺序：收尾「取消中」→ 中断的「进行中」工作项整项重做（仅 PostgreSQL 重置）→ 投递补偿 → 按 FIFO 准入「排队中」。真源是 PostgreSQL，Redis 只负责重新投递。
- **断点续跑**（`resume_reset_interrupted_step` + `web/job_recovery` 编排）、**工作项租约**（领取后心跳续约；过期按断点续跑回收；取消中禁止回收）与 **超时遗弃**（`abandon_timeout_running_steps`，最终保底）分工如下：工作项领取后持约 30 秒心跳的短租约，过期（数分钟宽限）按断点续跑整项回收而不是静默标失败；超时遗弃是最终保底。Web 与 Worker 均可调用恢复入口，但仅一个进程通过顾问锁执行策略，其余跳过并仍可 `ensure_active_deliveries` / `admit_next_queued_job`。Worker 领取前也会跑超时遗弃与投递补偿；步骤已成功记账后，后继投递失败不得把该步骤改写成失败。
- 任务/工作项合法状态转移与**状态转换记录**由 `web/tasks/task_lifecycle.py` 约束；**待投递记录**与关键状态变更同事务写入，泵送与 `ensure_active_deliveries` 共同保证 Redis 丢失后可从 PostgreSQL 恢复。首次投递失败不得作为主路径把分析任务标为失败。
- **任务受理**后 `POST /api/jobs` 返回 **202**，并带机读字段 `admission`（`admitted` | `deferred`）与 `delivery`（`delivered` | `pending`）。目录已提交而 Redis 投递失败或取消门闩/槽位占用导致未准入时仍为 202（任务保持可恢复的排队中），不以「无法启动分析队列」类 503 否认已受理任务。提交向导在打开时生成一次 `Idempotency-Key`，重试复用同一键。
- 创建分析任务支持账号命名空间下的**提交幂等键**（`Idempotency-Key` / `idempotency_key`，默认 24h）。取消时尽力作废 RQ 投递，但仍以 DB `cancelling` + 停容器为权威；容器未停前不释放全局执行槽。
- 入队若撞到同一工作项的 RQ `STARTED`：仅当 PostgreSQL 侧该工作项不是 `running`、且投递持有的 Worker 已不在（以 Worker 名中的 PID 是否存活为准）时，作废并强制重新投递；仍有活持有者则保留。补偿投递与断点续跑共用这条规则。
- 任务受理的暂存来源只有已完成的上传会话（`r1_session` / `r2_session`）与重新分析，不接受 `multipart/form-data` 直传 FASTQ；受理期间的磁盘动作由 `web/intake/task_staging.py` 持有，失败整体回滚。数据库迁移在应用启动时强制执行，任务生命周期的表缺失视为部署损坏，直接报错而不跳过。
- 工作项磁盘路径由 `web/tasks/work_item_layout.py` 拥有；断点续跑只消费「可删路径」。续跑时停容器失败只记日志，仍继续整项重做（与取消路径「停不掉则保持取消中」不同）。
- QC 与组装仍由各自 Worker 负责。任务之间不并行；同一任务内部的组装方法并行度仍由组装 Worker 数量决定，默认一个 Worker 时按所选顺序执行。

## 分析流程

```text
上传并校验 FASTQ
  → QC：fastp（每个分析任务一次）
  → 组装：CLI 按选择顺序执行；Web 将所选方法作为独立工作项入队，方法失败互不影响
  → 每种成功组装：QC 上一次 QUAST 工作项（内含 original / gt500 / gt1000）
  → summary：comparison.tsv + assembly_outcome.json
  → 发布 output、可选归档
```

命令行入口：仓库根目录 `run_pipeline.py`。长度口径在 `scripts/length_scopes`，一次组装方法运行（组装、过滤、三个口径的 QUAST）在 `scripts/method_run`。CLI 与 RQ 各自记录结果。Web 的**全局任务排队**由 `web/task_scheduler` 独占准入与放槽（`admit_next_queued_job` / `release_run_slot`）；活动任务上的**工作项投递**由 `web/work_item_delivery`（`deliver_step` / `pump` / `ensure_active_deliveries`，在放槽与断点续跑路径触发，不绑在每次 Worker claim；RQ 经 `web/rq_adapter`）。`claim_step` 只领取已占运行槽的任务步骤。单任务步骤依赖由 `web/orchestrator` 推进；步骤计划写入由 `web/job_plan.attach_job_plan`（intake 事务内调用）。**任务受理**机读字段由 `web/task_acceptance.build_accept_result` 从 PostgreSQL（任务状态 + 首工作项 + 待投递记录）生成。

## 工作项

| 类型 | 队列 | 入口 |
| --- | --- | --- |
| ValidateFastq | qc | `web/tasks/step_runners.py` |
| fastp | qc | `scripts/run_fastp.py` |
| assembly | assembly | `scripts/run_<method>.py` + `filter_contigs.py` |
| quast | qc | 同一工作项内三次 `run_quast.py` |
| summary | qc | `summarize_quast.py` + `assembly_outcome.json` |

| 职责 | 路径 |
| --- | --- |
| 原子创建任务与目录（对外 create/rerun） | `web/intake/analysis_task_intake.py` |
| 暂存（受理期间磁盘动作，失败整体回滚） | `web/intake/task_staging.py` |
| 提交契约（样本编号、k-mer、样本档案字段） | `web/intake/submission_contract.py` |
| 任务受理出口（admission/delivery 真源） | `web/intake/task_acceptance.py` |
| 全局任务排队（准入、终态放槽） | `web/tasks/task_scheduler.py` |
| 分析任务步骤计划 | `web/tasks/job_plan.py` |
| 工作项投递（deliver / pump / compensate） | `web/tasks/work_item_delivery.py` |
| 断点续跑编排（启动恢复） | `web/tasks/job_recovery.py` |
| 任务生命周期（合法转移、转换记录、租约、待投递、幂等键） | `web/tasks/task_lifecycle.py` |
| 工作项薄封装（领取、可投递、续跑重置、超时遗弃、skip） | `web/tasks/step_store.py` |
| 工作项磁盘布局 | `web/tasks/work_item_layout.py` |
| RQ adapter（无主 STARTED 作废） | `web/infra/rq_adapter.py` |
| 任务内步骤图与依赖 | `web/tasks/orchestrator.py` |
| 步骤执行 | `web/tasks/step_runners.py` |
| RQ 入口 | `web/tasks/rq_jobs.py`、`web/rq_worker.py` |
| 任务取消 | `web/tasks/task_cancel.py` |
| 改密门禁 | `web/accounts/viewer.py`（`Viewer.gate`） |
| 步骤读模型（含聚合进度、任务列表批量步骤进度） | `web/read_models/step_read_model.py` |
| 任务列表 / overview 读模型 | `web/read_models/job_list_read.py` |
| 首页聚合（近 14 天提交、状态分布、流水线站点） | `web/read_models/overview_read.py` |
| 分析结果 / 监视器 payload | `web/read_models/job_presentation.py` |
| PostgreSQL 访问 | `web/infra/pg.py`（`%s` 占位符；`connection` / `execute`） |
| 任务状态词与耗时 | `web/read_models/job_serialize.py` |
| 账号 | `web/accounts/users_store.py` |
| 任务归属 / 查看者 | `web/accounts/viewer.py`；上传归属 `web/intake/upload_access.py` |
| HTTP 错误助手 | `web/http/errors.py` |
| 发布 / 归档 | `web/tasks/job_publish.py` |
| 路径解析 | `web/infra/job_paths.py` |
| 工具容器 | `scripts/docker_executor.py` |
| 运行时配置 | `web/infra/runtime_config.py` |
| 长度口径 | `scripts/length_scopes.py` |
| 组装指标行 | `scripts/assembly_metrics.py` |
| 组装方法运行 | `scripts/method_run.py` |
| 先停再删 | `web/accounts/user_data_removal.py` |
| 组装常量 | `scripts/pipeline_core.py`、`scripts/assembly_outcome.py` |

Redis 消息只带 `step_id` 等调度元数据；路径与参数以 PostgreSQL 与磁盘为准。

业务后端：`TASK_BACKEND=postgres_rq`（默认且唯一）。启动须配置 `DATABASE_URL` 与 `REDIS_URL`。

## 状态

**分析任务**（PostgreSQL `jobs`）：`queued` | `running` | `cancelling` | `cancelled` | `succeeded` | `partial_success` | `failed`

- fastp 失败 → `failed`
- 全部所选组装失败 → `failed`
- 至少一种组装成功且至少一种失败 → `partial_success`
- 全部组装成功 → `succeeded`（QUAST 失败不改变该终态；终态以 `assembly_outcome.json` + `finished_status` 裁决）
- 取消保留已完成产物；停容器失败时任务保持 `cancelling`，接口可重试，成功停容器后再到 `cancelled`

**工作项**（PostgreSQL `job_steps`）：`pending` | `queued` | `running` | `succeeded` | `failed` | `cancelled` | `skipped`

结果目录另有 `stages.json`、`assembly_outcome.json`。工具容器启动后写入 `container_id`；取消按任务标签停止容器；超时未更新的 `running` 可被回收为失败，以便基础设施类重试。

## 幂等与重试

- 以 `step_id` 领取；已成功则跳过；取消中的任务不启动。
- 自动重试仅限基础设施类错误（如 Docker Engine 暂不可用），默认最多 3 次。
- 工具非零退出、坏输入、用户取消不自动重试。

## 资源

CPU 与内存分别按宿主机、cgroup 的有效上限取 90%（至少 1 线程、1 GiB）；Docker 可用内存也纳入预算。CLI 对每个所选方法顺序执行。Web 将各方法分别入队，但跨账号一次只调度一个完整分析任务；默认部署运行一个组装 Worker，因此同一任务的方法逐个执行。运行多个组装 Worker 时，同一任务内不同方法工作项可以并行，但每项使用任务记录的线程数，不按并行数拆分。工具容器的 CPU 配额对应线程数，内存上限为分配值加 1 GiB。

## 数据根

`ASSEMBLY_DATA_ROOT`（宿主机绝对路径，EnvironmentFile 配置）：

```text
uploads/{chunks,incoming,validated}/
jobs/<id>/{input,work,output,logs}/
archive/
temp/
```

两 Worker 与工具容器均访问同一宿主机路径约定。生产及本地开发运行均通过 `DATABASE_URL` 使用 PostgreSQL；业务数据不存放在数据根目录中。
