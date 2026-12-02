# 开发者指南

## `TASK_BACKEND`

唯一值：`postgres_rq`（默认）。须配置 `DATABASE_URL`、`REDIS_URL`。

可选本地依赖：仓库根 `docker compose up -d`（见 `docker-compose.yml`）。

## 关键模块

| 模块 | 作用 |
| --- | --- |
| `web/job_submit.py` | `submit_analysis_task` 入队与失败补偿 |
| `web/cancel.py` | `request_cancel`（PostgreSQL 权威；停容器失败则保持 `cancelling`） |
| `web/orchestrator.py` | 步骤依赖、终态、发布触发 |
| `web/step_runners.py` | 按步调用 `scripts/run_*.py` |
| `web/rq_jobs.py` | RQ 领取、资源环境变量 |
| `web/pg.py` | 唯一 PostgreSQL 适配器：连接池、`execute`、`DatabaseError` / `IntegrityError`、`json_safe` |
| `web/step_read_model.py` | 任务页步骤列表 |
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

export DATABASE_URL=postgresql://assembly:CHANGE_ME@127.0.0.1:55432/assembly
export REDIS_URL=redis://127.0.0.1:56379/0
PYTHONPATH=. python -m unittest discover -s tests -p 'test_*.py'
```

未设置 `DATABASE_URL` 时，依赖真实库的用例跳过。PostgreSQL 集成覆盖见 `tests/test_pg_catalog.py`。
