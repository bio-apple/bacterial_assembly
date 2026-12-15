# API 契约

权威实现：`web/http/api_contract.py`（唯一真源）。浏览器常量由 `scripts/generate_frontend_assets.py` 写入 `web/static/job_status.js`；最小 OpenAPI 片段见 [api_contract.openapi.yaml](api_contract.openapi.yaml)（状态枚举由同一脚本同步）。

## 原则

- 禁止前端猜测后端字段或状态；任务列表、详情、历史、报告共用同一套**任务状态**定义。
- **部分完成**（`partial_success`）不得显示为失败。
- 成功体：资源顶层键（`job` / `upload` / `jobs` 等），**不**强制 `data` 包裹。
- 错误体：`{ "code": "<string>", "message": "...", "error": "..." }`，可含 `meta.request_id`。
- `/api/*` 错误一律 JSON（包括框架 `abort()` 产生的错误）。
- 时间：UTC ISO-8601，毫秒 + `Z`（`web.infra.pg.json_safe`）。
- UUID：字符串形式。

## 请求关联

- 服务端为每请求生成 `request_id`（UUID）。
- 若请求头 `X-Request-Id` 合法（8–128，字母数字与 `._-`），则采用该值。
- 响应头回显 `X-Request-Id`；JSON 体可含 `meta.request_id`。

## 任务状态

| 值 | 中文 |
| --- | --- |
| `queued` | 排队中 |
| `running` | 分析中 |
| `cancelling` | 取消中 |
| `succeeded` | 已完成 |
| `partial_success` | 部分完成 |
| `failed` | 失败 |
| `cancelled` | 已取消 |

## 上传状态

| 值 | 中文 |
| --- | --- |
| `pending` | 待上传 |
| `uploading` | 上传中 |
| `completed` | 已完成 |
| `failed` | 失败 |
| `consumed` | 已用于分析 |

## 任务受理（`POST /api/jobs` → 202）

```json
{
  "job": { "id": "<uuid>", "status": "queued" },
  "admission": "admitted|deferred",
  "delivery": "delivered|pending",
  "message": "可选说明",
  "meta": { "request_id": "<uuid>" }
}
```

## 业务错误码（字符串）

见 `web.http.api_contract.ERROR_CODES`（与 `fail()` / intake 对齐，不使用数字码）。常用：`authentication_required`、`must_change_password`、`parameter_invalid`、`not_found`、`forbidden`、`conflict`、`fastq_invalid`、`checksum_mismatch`、`upload_failed`、`resource_unavailable`、`cancel_rejected`、`cancel_incomplete`、`internal_error` 等。

## 任务受理来源与重新分析

`POST /api/jobs` 只接受已完成的上传会话（`r1_session` / `r2_session`），不接受 `multipart/form-data` 直传。重新分析 `POST /api/jobs/<id>/rerun` 的错误体与创建任务一致：磁盘写入失败 `disk_full`，源文件缺失 `not_found`，非本人任务 `forbidden`。受理模块的内部码（`storage_error`、`upload_value`）由路由翻译成上述线上码，不出现在响应里。
