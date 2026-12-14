# 任务受理只接受已完成的上传会话，重新分析错误体带 code

`POST /api/jobs` 删除 `multipart/form-data` 直传 r1/r2 的路径：任务受理的暂存来源只有已完成的上传会话（`r1_session` / `r2_session`）与重新分析两种。该路径没有文档、没有前端调用、没有测试，仅为历史遗留。受理期间的磁盘动作统一由 `web/task_staging.py` 的 `Staging` 持有，失败时整体回滚。

重新分析（`POST /api/jobs/<id>/rerun`）的 JSON 错误体与创建任务一致，带 `code`、`message`、`error`，原 `error` 字段保留。错误码均取自 `web/api_contract.py` 的 `ERROR_CODES`：磁盘写入失败用 `disk_full`，源文件缺失用 `not_found`，并新增 `forbidden`（非本人任务）。`AnalysisIntakeError` 里的 `storage_error` 与 `upload_value` 是受理 module 的内部码，只由创建任务路由翻译为 `disk_full`/`upload_failed`/`fastq_invalid`/`upload_invalid` 等线上码，不会出现在响应里。

缺表时不再静默返回：`task_lifecycle` 中的 `UndefinedTable` 吞错一律移除，迁移在应用启动时已强制执行，缺表即部署损坏，应立即报错。

**Considered Options**: 保留 multipart 作为第三个暂存来源（无调用方，维持成本高）；把内部码也并入 `ERROR_CODES`（线上不会出现，只会污染契约）；缺表时继续静默跳过（会让提交幂等键与待投递记录无声失效）。
