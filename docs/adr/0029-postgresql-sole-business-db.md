---
status: accepted
---

# PostgreSQL 为唯一业务数据库

业务表 `users`、`samples`、`sequencing_batches`、`uploads`、`jobs`、`job_steps`、`notices` 均以 PostgreSQL 为权威存储。Redis 只负责任务队列与短期协调。

`TASK_BACKEND` 默认且唯一为 `postgres_rq`。未配置 `DATABASE_URL` / `REDIS_URL` 时进程启动失败。Web 与 RQ Worker 经连接池访问同一库；作业列表排序为 `created_at DESC, id DESC`。

可选 `docker-compose.yml` 提供带持久化卷的 PostgreSQL 与 Redis；宿主机 systemd 部署可使用外部或本机实例。账号可从 `users.json` 导入（`python -m web.migrate_users_json`）。若需把已有 `jobs.sqlite3` 文件写入本库，使用 `python -m web.migrate_sqlite_to_postgres`（导入前自动备份）。

集成测试以 PostgreSQL 为准。取消路径以 PostgreSQL 为准：`cancelling` → 停工具容器 → `cancelled`；`TOOL_RUNTIME=docker` 下停容器失败时保持 `cancelling`。
