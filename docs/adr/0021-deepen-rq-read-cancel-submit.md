---
status: accepted
---

# 步骤读模型、任务入队、取消与运行时配置

Web 步骤展示以 PostgreSQL 为真源（`web.step_read_model.load_recorded_steps`）。`stages.json` 可写入供排障，不作 Web 读路径真源。任务入队经 `submit_analysis_task`：写入 PostgreSQL catalog 与步骤并投递 RQ，失败统一补偿。取消经 `web.cancel.request_cancel`：`cancelling` → 停工具容器 → `cancelled`；Docker 下停容器失败则保持 `cancelling`。`scripts.docker_executor` 经注入的 CancelPoll / set_container 与 Web 协作。启动期 `web.runtime_config` 校验 `DATABASE_URL` / `REDIS_URL`。`TASK_BACKEND` 默认为 `postgres_rq`；`TOOL_RUNTIME` 未设置时为 `local`，生产 EnvironmentFile 设为 `docker`。
