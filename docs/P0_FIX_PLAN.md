# P0 运维与验收基线（现状）

日期：2026-11-30  
依据：`docs/P0_AUDIT.md`、ADR 0029

## 产品配置（现行）

| 项 | 现行选择 |
|----|----------|
| 业务库 | PostgreSQL |
| 用户账号 | PostgreSQL `users`；空库可从 `users.json` 导入 |
| 部署 | 宿主机 systemd；可选 `docker-compose.yml` 提供 PG/Redis 持久化卷 |
| 任务后端 | `TASK_BACKEND=postgres_rq`（唯一） |

## 现行验收标准

| ID | 验收标准 |
|----|----------|
| P0-01 | 运行时业务数据只在 PostgreSQL；功能回归通过 |
| P0-02 | 缺省配置为 `postgres_rq`；缺 `DATABASE_URL`/`REDIS_URL` 时启动失败信息明确 |
| P0-03 | 单一任务状态机与 schema；取消一条路径 |
| P0-04 | 连接池可用；失败可观测 |
| P0-05 | 登录账号来自 PostgreSQL `users` |
| P0-06 | 有可声明的 PostgreSQL 集成测；Mock 与集成可区分 |
| P0-07 | 取消 API 与权威库状态一致或契约锁定 |
| P0-08 | 停容器失败不可伪造成功（保持 `cancelling`） |
| P0-09 | 选定部署基线可启动，且数据库卷可持久化 |

## 约束

- 磁盘上若存在待导入的 `jobs.sqlite3`，导入前须备份并核对（AGENTS §3.2）
- 不新增生信工具；不伪造分析结果或任务状态
