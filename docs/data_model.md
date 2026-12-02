# 数据模型

## 职责划分

| 存储 | 内容 |
| --- | --- |
| PostgreSQL | 业务库：`users`、`samples`、`sequencing_batches`、`uploads`、`jobs`、`job_steps`、`notices` |
| Redis | RQ 队列与短期协调 |
| 磁盘 `ASSEMBLY_DATA_ROOT` | FASTQ、结果、日志、归档；库中只存路径 |
| `users.json`（可选） | 空库时导入账号的源文件；登录权威在 PostgreSQL `users` |

任务页步骤列表：以 PostgreSQL `job_steps` 为真源（`web/step_read_model`）。

## PostgreSQL

Schema：`migrations/*.sql`，应用：`python -m web.migrate_pg`（Web 启动时也会执行）。

主要表：

- `users`：username、password_hash（scrypt/pbkdf2）、disabled、时间戳
- `samples`：`name` 是样本编号，同一账号下唯一。选填列为 display_name、species_name、strain_code、sample_type、submitter、collected_on、notes
- `sequencing_batches`：一对 R1/R2 的文件名与 SHA-256，以及选填的 batch_label（测序批次）、platform（测序平台）
- `jobs`：id、owner、status、assemblers、threads、sample（样本编号）、SPAdes 选项、input/output/log 路径、sample_id、sequencing_batch_id、取消与时间戳等
- `job_steps`：id、job_id、step_name、step_type（`fastp`|`assembly`|`quast`|`summary`|`noop`）、software、status、worker_type、container_id、attempt、日志与错误
- `uploads`、`notices`

访问：`psycopg` + `psycopg_pool`（`web/pg.py`）；Web 与 Worker 的 SQL 均使用 `%s` 占位符，Web 请求路径经 `web.pg.execute(conn, sql, params)` 取得行为 `dict`、标量已转为 JSON 安全值（UUID→字符串、时间→UTC ISO-8601）的游标。无 ORM。连接时区为 UTC。作业列表排序：`created_at DESC, id DESC`。

## 导入命令

```bash
python -m web.migrate_pg
python -m web.migrate_users_json --users /path/to/users.json
python -m web.migrate_sqlite_to_postgres --sqlite /path/to/jobs.sqlite3
```

`migrate_sqlite_to_postgres` 在导入前写入带时间戳的备份，并导入 `samples`、`sequencing_batches`、`uploads`、`jobs`、`job_steps`、`notices`。
