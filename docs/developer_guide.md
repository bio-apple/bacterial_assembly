# 开发者指南

## `TASK_BACKEND`

唯一值：`postgres_rq`（默认）。须配置 `DATABASE_URL`、`REDIS_URL`。

可选本地依赖：仓库根 `docker compose up -d`（见 `docker-compose.yml`）。

## 包布局

`web/` 按混合方案分包。依赖方向：`http → {tasks, intake, accounts, read_models} → infra`；`read_models` 不依赖写侧。`tests/test_package_boundaries.py` 用 AST 锁住该方向。

| 包 | 职责 |
| --- | --- |
| `web/infra/` | PostgreSQL、RQ、路径、主机指标、启动环境校验 |
| `web/tasks/` | 任务生命周期、调度、投递、恢复、编排、执行、取消 |
| `web/intake/` | 任务受理、上传、FASTQ 校验、配对、分析模块表 |
| `web/accounts/` | 账号、查看者、通知、恢复出厂 |
| `web/read_models/` | 列表、overview、步骤进度、展示 DTO |
| `web/http/` | 认证、安全头、JSON 错误、契约常量、`routes/{pages,api}/` |

顶层入口（部署与 `python -m` 保持不变）：`web/app.py`、`web/rq_worker.py`、`web/migrate_pg.py`、`web/migrate_users_json.py`、`web/password_hash.py`。

## 关键模块

| 模块 | 作用 |
| --- | --- |
| `web/tasks/task_lifecycle.py` | 任务/工作项合法状态转移、状态转换记录、租约、待投递 outbox、提交幂等键 |
| `web/intake/task_acceptance.py` | 任务受理出口：`AnalysisAcceptResult` / `build_accept_result`（PG 真源） |
| `web/tasks/task_scheduler.py` | 全局任务排队：准入、终态放槽（投递交给 `work_item_delivery`） |
| `web/tasks/work_item_delivery.py` | 工作项投递：`deliver_step` / `pump` / `compensate_failed_enqueue` / `ensure_active_deliveries` |
| `web/tasks/job_recovery.py` | 断点续跑编排：取消收尾 → PG 整项重置 → `ensure_active_deliveries` / 准入（单进程抢锁） |
| `web/tasks/step_store.py` | 工作项薄封装：领取、可投递、续跑重置、超时遗弃（状态转移走 lifecycle） |
| `web/infra/rq_adapter.py` | Redis/RQ adapter（含无主 STARTED 作废） |
| `web/tasks/work_item_layout.py` | 工作项输出路径（整项重做时清理） |
| `web/tasks/job_plan.py` | 分析任务步骤计划（intake 事务内写入） |
| `web/tasks/task_cancel.py` | `request_cancel` / `job_is_cancelling`（PostgreSQL 权威） |
| `web/accounts/viewer.py` | 查看者：管理员判定、任务可见范围、重新分析资格、改密门禁；`ViewerDirectory` 有 PostgreSQL / 内存两个 adapter，由 `create_app` 选定 |
| `web/tasks/orchestrator.py` | 步骤依赖、终态、发布触发（后继投递失败不回写已终态步骤） |
| `web/tasks/step_runners.py` | 按步调用 `scripts/run_*.py` |
| `web/tasks/rq_jobs.py` | RQ 领取、租约心跳、超时遗弃、资源环境变量 |
| `web/infra/pg.py` | 唯一 PostgreSQL 适配器：连接池、`execute`、`DatabaseError` / `IntegrityError`、`json_safe` |
| `web/read_models/step_read_model.py` | 步骤读模型：任务页步骤列表；`aggregate_step_progress` 供跨账号进度；`batch_step_progress` 为任务列表页批量加载步骤进度 |
| `web/read_models/job_list_read.py` | 任务列表与 overview 读模型；筛选参数 `q` / `assembler` / `sort` / `dir` / `size`；`GET /history/export.csv` 任务导出（非 `/api/` JSON） |
| `web/read_models/overview_read.py` | 首页只读聚合：近 14 天提交柱图、状态分布、流水线站点（`job_steps` 中 status=running 的聚合） |
| `web/read_models/queue_wait_read.py` | 队列位次、等待原因、本机排队深度计数、任务最近恢复通知（只读） |
| `web/read_models/job_presentation.py` | 分析结果与任务监视器 payload |
| `web/accounts/users_store.py` | 账号读写 PostgreSQL |
| `web/intake/upload_access.py` | 上传归属与可分析上传校验 |
| `web/intake/task_staging.py` | 暂存：任务受理期间的磁盘动作，失败整体回滚 |
| `web/http/api_contract.py` | JOB/UPLOAD 状态字面量、错误码表、`request_id` / `meta`（[api_contract.md](api_contract.md)） |
| `web/intake/fastq_pairing.py` | 文件名 **配对推断** 真源；浏览器经 `POST /api/pairing/infer` 消费 |
| `scripts/generate_frontend_assets.py` | 从 `api_contract.py` 生成 `job_status.js`、同步 OpenAPI 状态枚举，并生成薄 `fastq_pairing.js` 客户端 |
| `web/intake/submission_contract.py` | 提交契约：样本编号、k-mer、样本档案字段的唯一来源；由生成脚本写入 `web/static/submission_contract.js` |
| `web/static/upload_client.js` | 可续传上传客户端（分块 PUT、SHA-256、上传会话）；用 `node --test tests/js/*.test.js` 测试 |
| `web/static/batch_rows.js` | 多样本有序任务受理客户端 module（合并已受理行、字典序、`admitOrderedRows`） |
| `web/http/errors.py` | JSON 错误助手（`fail` + `meta`） |
| `web/http/auth.py` | 登录、CSRF、`login_required`；`ViewerDirectory.verify` |
| `web/http/routes/pages/` | HTML 页面路由（endpoint 名保持平） |
| `web/http/routes/api/` | `/api/*` JSON 路由 |
| `web/infra/runtime_config.py` | 启动期环境校验 |
| `web/tasks/runtime_hooks.py` | 工具运行时 cancel/container 钩子 |
| `web/tasks/job_publish.py` | work→output 发布与 tar 归档 |
| `web/infra/job_paths.py` | work / stages / outcome 路径 |
| `scripts/pipeline_core.py` | 组装方法名、contig 文件名、QUAST 目标 |
| `scripts/docker_executor.py` | 白名单工具容器 |
| `config/software_registry.yaml` | 镜像与可执行文件 |

## 扩展步骤类型

1. 改 `migrations/` 并应用（含 `0007_task_lifecycle_consistency.sql`：转换审计、幂等键、outbox、租约列）  
2. 在 `web/tasks/step_runners.py` 实现执行  
3. 在 `web/tasks/rq_jobs.py` 分支调用  
4. 在 `web/tasks/orchestrator.py` 定义依赖与入队  

## 测试

```bash
python3 -m pip install -r requirements.txt
PYTHONPATH=. python -m unittest discover -s tests -p 'test_*.py'
bash tests/smoke.sh
```

未设置 `DATABASE_URL` 时，依赖 PostgreSQL 的测试会跳过。运行完整集成测试前，先启动仓库根目录的 Compose 服务并设置 `DATABASE_URL`、`REDIS_URL`，再运行同一条 unittest 命令。PostgreSQL 集成覆盖见 `tests/test_pg_catalog.py`。
