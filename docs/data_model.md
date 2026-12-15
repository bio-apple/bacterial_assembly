# 数据模型

## 职责划分

| 存储 | 内容 |
| --- | --- |
| PostgreSQL | 唯一运行时业务数据源：`users`、`samples`、`sequencing_batches`、`uploads`、`jobs`、`job_steps`、`notices`；Web 与 Worker 读写同一数据库 |
| Redis | RQ 队列与短期协调 |
| 磁盘 `ASSEMBLY_DATA_ROOT` | FASTQ、结果、日志、归档；库中只存路径 |
| `users.json`（可选） | 空库时导入账号的源文件；登录权威在 PostgreSQL `users` |

账号、样本、测序数据、上传、任务、步骤和通知的唯一业务真源均为 PostgreSQL；任务列表、上传状态和任务详情读模型从 PostgreSQL 组装。任务页步骤列表以 PostgreSQL `job_steps` 为真源（`web/step_read_model`）。

## PostgreSQL

Schema：`migrations/*.sql`，应用：`python -m web.migrate_pg`（Web 启动时也会执行）。

主要表：

- `users`：username、password_hash（scrypt/pbkdf2）、disabled、must_change_password、role（`user`/`admin`，默认 `user`，开通后不可更改；内置 `admin` 恒为 `admin`）、时间戳
- `samples`：`name` 是样本编号，同一账号下唯一。选填列为 display_name、species_name、strain_code、sample_type、submitter、collected_on、notes
- `sequencing_batches`：一对 R1/R2 的文件名与 SHA-256，以及选填的 batch_label（测序批次）、platform（测序平台）
- `jobs`：id、owner、status、assemblers、threads、sample（样本编号）、SPAdes 选项、input/output/log 路径、sample_id、sequencing_batch_id、取消与时间戳等
- `job_steps`：id、job_id、step_name、step_type（`validatefastq`|`fastp`|`assembly`|`quast`|`summary`|`noop`）、software、status、worker_type、container_id、attempt、日志与错误
- `uploads`、`notices`

访问：`psycopg` + `psycopg_pool`（`web/infra/pg.py`）；Web 与 Worker 的 SQL 均使用 `%s` 占位符，Web 请求路径经 `web.infra.pg.execute(conn, sql, params)` 取得行为 `dict`、标量已转为 JSON 安全值（UUID→字符串、时间→UTC ISO-8601）的游标。无 ORM。连接时区为 UTC。作业列表排序：`created_at DESC, id DESC`。

## 部署命令

```bash
python -m web.migrate_pg
python -m web.migrate_users_json --users /path/to/users.json
```

生产环境统一配置 PostgreSQL `DATABASE_URL`。Web 启动时应用迁移，RQ Worker 与 Web 共用同一业务数据库。
