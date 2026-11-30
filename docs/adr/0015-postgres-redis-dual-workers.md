---
status: accepted
---

# PostgreSQL、Redis 与双 Worker

业务数据与步骤状态持久化在 PostgreSQL（ADR 0029）。Redis 仅作 RQ 任务分发（组装队列与 QC 队列），不作业务权威存储。组装 Worker 执行四种组装；QC Worker 执行 fastp、QUAST 与 summary。生信软件经 DockerExecutor 与注册表白名单镜像运行。Web catalog 与步骤展示均读 PostgreSQL。
