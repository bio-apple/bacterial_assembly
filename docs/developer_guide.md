# 开发者指南

运行时拓扑与数据存储见 [architecture.md](architecture.md)。HTTP 字段见 [api_contract.md](api_contract.md)。

## 本地依赖

`TASK_BACKEND=postgres_rq`。须配置 `DATABASE_URL`、`REDIS_URL`。可选：仓库根启动 Compose。

```bash
POSTGRES_PASSWORD=testpw docker compose up -d
export DATABASE_URL=postgresql://assembly:testpw@127.0.0.1:55432/assembly
export REDIS_URL=redis://127.0.0.1:56379/0
python -m web.migrate_pg
python -m web.migrate_users_json --users deploy/users.json.example
```

Compose 提供 PostgreSQL 16 与 Redis 7，宿主机端口默认 `55432` / `56379`，不替代 systemd 宿主机部署。

## 包布局

依赖方向：`http → {tasks, intake, accounts, read_models} → infra`。`read_models` 不依赖写侧。`tests/test_package_boundaries.py` 锁住该方向。

| 包 | 职责 |
| --- | --- |
| `web/infra/` | PostgreSQL、RQ、路径、主机指标、启动环境校验 |
| `web/tasks/` | 任务生命周期、调度、投递、恢复、编排、执行、取消 |
| `web/intake/` | 任务受理、上传、FASTQ 校验、配对、分析模块表 |
| `web/accounts/` | 账号、查看者、通知、恢复出厂 |
| `web/read_models/` | 列表、overview、步骤进度、展示 DTO |
| `web/http/` | 认证、安全头、JSON 错误、契约常量、启动装配、路由 |

顶层入口：`web/app.py`、`web/rq_worker.py`、`web/migrate_pg.py`、`web/migrate_users_json.py`、`web/password_hash.py`。

状态字面量真源：`web/http/api_contract.py`。前端常量由 `scripts/generate_frontend_assets.py` 生成。分析模块表：`web/intake/modules.py`。工具白名单：`config/software_registry.yaml`。提交规则真源：`web/intake/submission_contract.py`。

## 扩展步骤类型

1. 新增 `migrations/*.sql`，启动或 `python -m web.migrate_pg` 时应用
2. 在 `web/tasks/step_runners.py` 实现执行
3. 在 `web/tasks/rq_jobs.py` 分支调用
4. 在 `web/tasks/orchestrator.py` 定义依赖与入队

## 测试

```bash
python3 -m pip install -r requirements.txt
PYTHONPATH=. python -m unittest discover -s tests -p 'test_*.py'
bash tests/smoke.sh
node --test tests/js/*.test.js
```

未设置 `DATABASE_URL` 时，依赖 PostgreSQL 的测试会跳过。完整集成测试前先启动 Compose 并设置 `DATABASE_URL`、`REDIS_URL`。PostgreSQL 集成覆盖见 `tests/test_pg_catalog.py`。文档索引与状态表由 `tests/test_docs.py` 核对。界面 token 由 `tests/test_design_system.py` 对照 `DESIGN.md`。
