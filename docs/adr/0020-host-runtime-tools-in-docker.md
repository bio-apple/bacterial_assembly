---
status: accepted
---

# 宿主机运行 Web/Worker；仅生信工具使用 Docker

Flask、Gunicorn、RQ Worker 以及 PostgreSQL / Redis 客户端跑在 Linux 宿主机（systemd；PG/Redis 为系统实例或外部 URL）。`TOOL_RUNTIME=docker` 时 ValidateFastq、fastp、组装器与 QUAST 使用统一白名单镜像 `bacterial:latest`（ADR 0031）；`local` 时可在宿主机 micromamba 提供 ValidateFastq / OpenJDK。服务账户 `bacterial` 加入 `docker` 组以调用 Engine（含 Web 取消路径停容器）；docker 组成员权限接近 root，部署文档须写明。
