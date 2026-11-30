---
status: accepted
---

# 统一 PostgreSQL 访问

`web/pg.py` 是唯一的 PostgreSQL 适配器。Web 请求路径与 RQ Worker 都使用 `%s` 占位符的 SQL，经同一个连接池取得连接：

- `pg.connection()`：池化连接，正常退出提交，异常回滚。
- `pg.execute(conn, sql, params)`：在该连接上执行 SQL 并返回游标；行为 `dict`，标量已转为 JSON 安全值（UUID→字符串，时间→UTC ISO-8601 字符串，Decimal→数字）。
- `pg.DatabaseError`、`pg.IntegrityError`、`pg.UniqueViolation`：异常别名，调用方不直接导入 `psycopg`。
- `pg.json_safe`：单个值的 JSON 安全转换，`serialize_job` 复用它。

SQL 不做方言翻译：不存在 `?` 占位符、`strftime`、`instr`、`BEGIN IMMEDIATE`。需要在同一事务里做存在性检查与插入时使用 `INSERT ... ON CONFLICT DO NOTHING`，不依赖捕获 `IntegrityError` 后继续使用事务。

任务执行只由 RQ 步骤 Worker 承担（`web/rq_worker.py`、`web/rq_jobs.py`、`web/step_runners.py`）。不存在读写 SQLite 的进程内 Worker；`web/db_sqlite.py` 只提供旧 `jobs.sqlite3` 的结构定义，供 `web.migrate_sqlite_to_postgres` 读取旧文件。

步骤状态词汇（`STEP_STATUSES`、文件状态到步骤状态的映射、`step_status`）定义在 `web/step_read_model.py`；`job_steps` 写入由 `web/orchestrator.py` 与 `web/step_store.py` 负责。

分析任务创建与入队保持两个独立事务（ADR 0028）：`insert_new_job_catalog` / `insert_rerun_job_catalog` 在调用方的 `pg.connection()` 内提交，随后 `submit_analysis_task` 单独规划步骤并入队，入队失败时由 `compensate_failed_enqueue` 标记失败。

## 任务归属与取消通知

任务与可分析上传的账号校验在 `web/ownership.py`（`owned_job`、`load_owned_upload`、`require_completed_upload`）。HTTP JSON 错误助手在 `web/http_errors.py`。

`request_cancel` 返回 `CancelOutcome`，在任务进入 `cancelled` 时带上 `notice_kind` / `owner` / `sample`；`routes/jobs.py` 据此调用 `note_job`，并映射 HTTP 状态。
