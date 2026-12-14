# 任务受理只接受已完成的上传会话，错误码并入 ERROR_CODES

`POST /api/jobs` 删除 `multipart/form-data` 直传 r1/r2 的路径：任务受理的暂存来源只有已完成的上传会话（`r1_session` / `r2_session`）与重新分析两种。该路径没有文档、没有前端调用、没有测试，仅为历史遗留。

受理产生的错误码（`storage_error`、`upload_value`、`storage_full` 等）并入 `web/api_contract.py` 的 `ERROR_CODES`，重新分析的错误体补上 `code`，与 ADR-0006 对齐。错误体只增 `code`，不删原字段。

缺表时不再静默返回：`task_lifecycle` 中的 `UndefinedTable` 吞错一律移除，迁移在应用启动时已强制执行，缺表即部署损坏，应立即报错。

**Considered Options**: 保留 multipart 作为第三个暂存来源（无调用方，维持成本高）；缺表时继续静默跳过（会让提交幂等键与待投递记录无声失效）。
