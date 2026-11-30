# 数据模型

## 职责划分

| 存储 | 内容 |
| --- | --- |
| PostgreSQL | 业务库：`users`、`samples`、`sequencing_batches`、`uploads`、`jobs`、`job_steps`、`notices`（ADR 0029） |
| Redis | RQ 队列与短期协调 |
| 磁盘 `ASSEMBLY_DATA_ROOT` | FASTQ、结果、日志、归档；库中只存路径 |
| `users.json`（可选） | 空库时导入账号的源文件；登录权威在 PostgreSQL `users` |

任务页步骤列表：以 PostgreSQL `job_steps` 为真源（`web/step_read_model`）。

## PostgreSQL

Schema：`migrations/*.sql`，应用：`python -m web.migrate_pg`（Web 启动时也会执行）。

主要表：

- `users`：username、password_hash（scrypt/pbkdf2）、时间戳
- `jobs`：id、owner、status、assemblers、threads、sample、SPAdes 选项、input/output/log 路径、取消与时间戳等
- `job_steps`：id、job_id、step_name、step_type（`fastp`|`assembly`|`quast`|`summary`|`noop`）、software、status、worker_type、container_id、attempt、日志与错误
- `samples`、`sequencing_batches`、`uploads`、`notices`

访问：`psycopg` + `psycopg_pool`（`web/pg.py`）；Web catalog SQL 经 `web/db_pg_compat.py` 使用 `?` 占位符。无 ORM。连接时区为 UTC。作业列表排序：`created_at DESC, id DESC`。

## 导入命令

```bash
python -m web.migrate_pg
python -m web.migrate_users_json --users /path/to/users.json
python -m web.migrate_sqlite_to_postgres --sqlite /path/to/jobs.sqlite3
```

`migrate_sqlite_to_postgres` 在导入前写入带时间戳的备份，并导入 `samples`、`sequencing_batches`、`uploads`、`jobs`、`job_steps`、`notices`。
