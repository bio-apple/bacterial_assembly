# P0 基线（现状）

日期：2026-11-30  
范围：仓库 `/Users/yfan/Desktop/bio-apple/bacterial_assembly`  
依据：`AGENTS.md`、ADR 0029

本文描述**当前**系统相对 P0 要求的符合情况，不记录变更过程。

## 1. 目录结构（摘要）

| 路径 | 作用 |
|------|------|
| `web/` | Flask 工作台、routes、RQ/编排、PostgreSQL 访问、templates/static |
| `scripts/` | fastp/组装/QUAST 运行脚本、`docker_executor`、`assembly_outcome`、`pipeline_plan` |
| `migrations/` | PostgreSQL schema（`0001_initial.sql`、`0002_users.sql`） |
| `deploy/` | 宿主机安装脚本、`assembly.env.example`、systemd、nginx |
| `docker/` | 统一生信工具镜像 `bacterial`（Dockerfile + `build.sh`） |
| `docker-compose.yml` | 可选 PostgreSQL + Redis（持久化卷） |
| `docs/` / `docs/adr/` | 架构与 ADR |
| `tests/` | unittest；PostgreSQL 集成见 `test_pg_catalog.py` |
| 根目录 `*.html` + `assets/` | GitHub Pages 静态演示（非 Flask 运行时） |

## 2. 技术架构

- **Web**：Flask + Jinja + Gunicorn（生产 systemd）
- **任务**：Redis + RQ（`assembly` / `qc` 双队列）
- **业务数据**：PostgreSQL（账号、样本、上传、任务、步骤、通知）
- **工具**：`TOOL_RUNTIME=docker` 时统一镜像 `bacterial:latest`；未设 env 时为 `local`
- **账号**：PostgreSQL `users`；空库可从 `users.json` 导入
- **无** SQLAlchemy / ORM

`TASK_BACKEND` 默认且唯一：`postgres_rq`。须配置 `DATABASE_URL`、`REDIS_URL`。

## 3. PostgreSQL

- Schema：`migrations/*.sql` — `users`、`samples`、`sequencing_batches`、`uploads`、`jobs`、`job_steps`、`notices`、`schema_migrations`
- 访问：`web/pg.py`（`psycopg_pool`）
- 写入：上传、样本、通知、作业目录、步骤编排与 RQ 路径均写 PostgreSQL
- 符合 AGENTS §3：业务库职责由 PostgreSQL 承担

## 4. Redis

- 仅 RQ 队列分发（`assembly` / `qc`）
- 不作业务权威存储

## 5. RQ Worker

- 入口：`python -m web.rq_worker assembly|qc`
- 领取：`web/rq_jobs.py` → `step_runners` → `scripts/run_*.py` / DockerExecutor
- 启动前：`reclaim_stale_running_steps`
- Heartbeat：`heartbeat_job` 写 PostgreSQL

## 6. 任务状态

统一任务态：`queued` / `running` / `cancelling` / `cancelled` / `succeeded` / `partial_success` / `failed`。

取消：`request_cancel` 以 PostgreSQL 为准；`TOOL_RUNTIME=docker` 下停容器失败时保持 `cancelling`，接口可重试。

## 7. 文件上传 / 生信流程

分片上传 → SHA-256 → ValidateFastq → `completed`；配对检查后创建任务。  
fastp / 组装 / QUAST：检查退出码与约定产物；终态以 `assembly_outcome.json` 等裁决。

## 8. 前端

工作台页面经真实 API 读 PostgreSQL；Pages 为静态演示。

## 9. 部署

- 宿主机 systemd + 外部/本机 PostgreSQL、Redis（主路径）
- 可选 `docker compose up -d`（默认宿主机端口 55432 / 56379，持久化卷）
- 工具镜像见 `docker/`（`bacterial:latest`）

## 10. 安全

敏感配置经环境变量；`.env` / `users.json` 不纳入版本库（见 `.gitignore`）。上传路径经 `contained_path` 约束。

## 11. 测试现状

| 范围 | 现状 |
|------|------|
| 单元 / 契约 | 无 `DATABASE_URL` 时可跑；依赖库的用例跳过 |
| PostgreSQL 集成 | `tests/test_pg_catalog.py`、`tests/test_users_store.py`（需 `DATABASE_URL`） |
| `tests/test_web.py` | 整文件跳过（夹具未接 PostgreSQL） |
| 真实工具镜像 E2E | 未作为默认门禁 |

## 12. 对照 AGENTS 14 项（现状）

| # | 项 | 现状 |
|---|----|------|
| 1 | PG 是否完整承担业务库 | 是 |
| 2 | 运行时是否依赖 SQLite 业务库 | 否 |
| 3 | 磁盘上是否可能有待导入的 `jobs.sqlite3` | 可能（部署机本地）；用 `migrate_sqlite_to_postgres` 导入，勿直接删未备份文件 |
| 4 | Flask 与 RQ 是否统一连 PG | 是 |
| 5 | Redis / RQ | 是（队列） |
| 6 | 任务状态 | 统一在 PostgreSQL |
| 7 | 取消是否终止进程/容器 | Docker：停标签容器并校验；失败则 `cancelling` |
| 8 | FASTQ 上传 | SHA-256 + ValidateFastq + 路径约束 |
| 9–11 | fastp / 组装 / QUAST | 退出码与产物检查 |
| 12 | 前端真实 API | 工作台是；Pages 为演示 |
| 13 | Docker / 持久化 | 侧车 + 宿主机；compose 可选持久化卷 |
| 14 | 数据安全硬伤 | 未见密码硬编码进库 |

## 13. 已知缺口（现状）

1. `tests/test_web.py` 未接 PostgreSQL 夹具。  
2. 默认门禁不含真实 RQ + 工具容器 E2E。  
3. 部署机若仍有待导入的 `jobs.sqlite3`，须先导入并核对，再决定是否离线归档该文件。
