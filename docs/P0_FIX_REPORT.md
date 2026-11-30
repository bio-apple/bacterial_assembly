# P0 验收快照（现状）

日期：2026-11-30  
依据：`docs/P0_AUDIT.md`、`docs/P0_FIX_PLAN.md`、ADR 0029

## 现行能力对照

| ID | 现状 | 证据要点 |
|----|------|----------|
| P0-01 | Web catalog 与步骤均在 PostgreSQL | `web/app.py`、`web/db_pg_compat.py`、`test_pg_catalog` |
| P0-02 | 默认 `postgres_rq`；非法/sqlite 值启动失败 | `web/task_backend.py`、`web/runtime_config.py` |
| P0-03 | 状态机在 PostgreSQL；取消走 `request_cancel` | `web/cancel.py`、`routes/jobs.py` |
| P0-04 | `psycopg_pool` 连接池 | `web/pg.py`、`requirements-web.txt` |
| P0-05 | `users` 表 + 导入命令 | `migrations/0002_users.sql`、`web/users_store.py` |
| P0-06 | PostgreSQL 集成测可用；无库时跳过 | `tests/test_pg_catalog.py` |
| P0-07 | 取消读写 PostgreSQL 快照；`cancelling` 可重试 | `web/cancel.py` |
| P0-08 | Docker 停容器失败 → `cancelling` + 503 `cancel_incomplete` | `web/cancel.py`、`routes/jobs.py` |
| P0-09 | `docker-compose.yml` + 宿主机 systemd 文档 | 仓库根 compose、`docs/host_deployment.md` |

## 关键路径

- 运行时：`web/pg.py`、`web/db_pg_compat.py`、`web/users_store.py`、`web/cancel.py`、`web/task_backend.py`
- Schema：`migrations/0001_initial.sql`、`migrations/0002_users.sql`
- 导入：`python -m web.migrate_pg`、`python -m web.migrate_users_json`、`python -m web.migrate_sqlite_to_postgres`
- 部署：`docker-compose.yml`、`deploy/assembly.env.example`、`deploy/install_host.sh`

## 数据库

- Schema 由 `migrate_pg` / Web 启动应用。
- 账号：`migrate_users_json`。
- 可选从 `jobs.sqlite3` 文件导入业务行（含 `job_steps`）；导入前脚本自动备份。

## 测试快照

环境示例：`.venv` + Compose（端口 55432/56379）。

```text
DATABASE_URL=postgresql://assembly:…@127.0.0.1:55432/assembly \
REDIS_URL=redis://127.0.0.1:56379/0 \
PYTHONPATH=. .venv/bin/python -m unittest discover -s tests -p 'test_*.py' -q

Ran 93 tests
OK (skipped=1)
```

跳过：`tests/test_web.py`（夹具未接 PostgreSQL）。  
未纳入本快照：真实 Redis/RQ 端到端、真实工具镜像集成。

## Compose 快照

- 服务：`postgres:16`、`redis:7-alpine`；卷持久化
- 默认宿主机端口：55432 / 56379

## 已知缺口

1. `tests/test_web.py` 未接 PostgreSQL。  
2. 默认门禁不含真实 RQ + 工具容器 E2E。  
3. 各环境待导入的 `jobs.sqlite3` / `users.json` 须在该环境执行导入并抽样核对。
