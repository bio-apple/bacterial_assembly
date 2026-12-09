# HTTP JSON 契约采用资源顶层键与字符串业务错误码

前后端 API 契约不以 `{code:0,data,request_id}` 为强制成功包络：成功响应保持资源顶层键（`job` / `upload` / `jobs` 等），可选 `meta.request_id`；业务错误使用字符串 `code`（与现有 `fail()` 一致），不用数字业务码。任务状态与上传状态枚举及标签以 `web/api_contract.py` 为唯一真源；`scripts/generate_frontend_assets.py` 生成 `web/static/job_status.js` 并同步 `docs/api_contract.openapi.yaml` 中的状态枚举。`partial_success` 必须展示为「部分完成」，不得当作失败。`/api/*` 上的 HTTP 错误一律 JSON。分页与 progress 形状统一留待后续。

**Considered Options**: 全量 data envelope；数字错误码。因破坏现前端解析且收益不足以抵迁移成本而拒绝。
