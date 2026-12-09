# 开发者指南

## `TASK_BACKEND`

唯一值：`postgres_rq`（默认）。须配置 `DATABASE_URL`、`REDIS_URL`。

可选本地依赖：仓库根 `docker compose up -d`（见 `docker-compose.yml`）。

## 关键模块

| 模块 | 作用 |
| --- | --- |
| `web/task_scheduler.py` | 全局任务排队：准入、步骤计划、终态放槽；另有投递补偿 |
| `web/job_recovery.py` | 断点续跑编排：取消收尾 → PG 整项重置 → `ensure_active_deliveries` / 准入（单进程抢锁） |
| `web/step_store.py` | 工作项状态机：领取、可投递、续跑重置、超时遗弃 |
| `web/queueing.py` | 工作项投递门面 |
| `web/rq_adapter.py` | Redis/RQ adapter（含无主 STARTED 作废） |
| `web/work_item_layout.py` | 工作项输出路径（整项重做时清理） |
| `web/job_submit.py` | 兼容别名（转发到 intake / scheduler） |
| `web/cancel.py` | `request_cancel`（PostgreSQL 权威；停容器失败则保持 `cancelling`） |
| `web/orchestrator.py` | 步骤依赖、终态、发布触发（后继投递失败不回写已终态步骤） |
| `web/step_runners.py` | 按步调用 `scripts/run_*.py` |
| `web/rq_jobs.py` | RQ 领取、超时遗弃、投递补偿、资源环境变量 |
| `web/pg.py` | 唯一 PostgreSQL 适配器：连接池、`execute`、`DatabaseError` / `IntegrityError`、`json_safe` |
| `web/step_read_model.py` | 任务页步骤列表；`aggregate_step_progress` 供跨账号进度 |
| `web/job_list_read.py` | 任务列表与 overview 读模型 |
| `web/job_presentation.py` | 分析结果与任务监视器 payload |
| `web/users_store.py` | 账号读写 PostgreSQL |
| `web/ownership.py` | 任务归属与可分析上传校验 |
| `web/http_errors.py` | JSON 错误助手 |
| `web/runtime_config.py` | 启动期环境校验与 Docker 钩子 |
| `web/job_publish.py` | work→output 发布与 tar 归档 |
| `web/job_paths.py` | work / stages / outcome 路径 |
| `scripts/pipeline_core.py` | 组装方法名、contig 文件名、QUAST 目标 |
| `scripts/docker_executor.py` | 白名单工具容器 |
| `config/software_registry.yaml` | 镜像与可执行文件 |

## 扩展步骤类型

1. 改 `migrations/` 并应用  
2. 在 `web/step_runners.py` 实现执行  
3. 在 `web/rq_jobs.py` 分支调用  
4. 在 `web/orchestrator.py` 定义依赖与入队  

## 测试

```bash
python3 -m pip install -r requirements-web.txt
PYTHONPATH=. python -m unittest discover -s tests -p 'test_*.py'
bash tests/smoke.sh
```

未设置 `DATABASE_URL` 时，依赖 PostgreSQL 的测试会跳过。运行完整集成测试前，先启动仓库根目录的 Compose 服务并设置 `DATABASE_URL`、`REDIS_URL`，再运行同一条 unittest 命令。PostgreSQL 集成覆盖见 `tests/test_pg_catalog.py`。
