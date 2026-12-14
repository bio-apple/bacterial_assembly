# 任务受理只接受已完成的上传会话

任务受理的暂存来源只有两种：已完成的上传会话（`POST /api/jobs` 的 `r1_session` / `r2_session`）与重新分析；不接受 `multipart/form-data` 直传 FASTQ。受理期间的磁盘动作统一由 `web/task_staging.py` 的 `Staging` 持有，失败时整体回滚。

重新分析（`POST /api/jobs/<id>/rerun`）的 JSON 错误体与创建任务一致，带 `code`、`message`、`error`，错误码取自 `web/api_contract.py` 的 `ERROR_CODES`：磁盘写入失败 `disk_full`，源文件缺失 `not_found`，非本人任务 `forbidden`。`AnalysisIntakeError` 中的 `storage_error` 与 `upload_value` 是受理 module 的内部码，由创建任务路由翻译为 `disk_full` / `upload_failed` / `fastq_invalid` / `upload_invalid` 等线上码，不出现在响应里。

任务生命周期的表缺失时直接报错，不静默跳过：迁移在应用启动时强制执行，缺表即部署损坏。

**Considered Options**: 保留 multipart 作为第三个暂存来源（无调用方，维持成本高）；把内部码并入 `ERROR_CODES`（线上不会出现，只会污染契约）；缺表时静默跳过（会让提交幂等键与待投递记录无声失效）。
