# API 契约（P0-03）

权威实现：`web/api_contract.py`（唯一真源）。浏览器常量由 `scripts/generate_frontend_assets.py` 写入 `web/static/job_status.js`；最小 OpenAPI 片段见 [api_contract.openapi.yaml](api_contract.openapi.yaml)（状态枚举由同一脚本同步）。决策见 [ADR-0006](adr/0006-api-contract-shape.md)。

## 原则

- 禁止前端猜测后端字段或状态；任务列表、详情、历史、报告共用同一套**任务状态**定义。
- **部分完成**（`partial_success`）不得显示为失败。
- 成功体：资源顶层键（`job` / `upload` / `jobs` 等），**不**强制 `data` 包裹。
- 错误体：`{ "code": "<string>", "message": "...", "error": "..." }`，可含 `meta.request_id`。
- `/api/*` 错误一律 JSON（含原 `abort()` 路径）。
- 时间：UTC ISO-8601，毫秒 + `Z`（`web.pg.json_safe`）。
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

见 `web.api_contract.ERROR_CODES`（与现网 `fail()` / intake 对齐，不另造数字码）。常用：`authentication_required`、`must_change_password`、`parameter_invalid`、`not_found`、`forbidden`、`conflict`、`fastq_invalid`、`checksum_mismatch`、`upload_failed`、`resource_unavailable`、`cancel_rejected`、`cancel_incomplete`、`internal_error` 等。

## 明确不在本 P0

- JSON 列表标准分页结构
- 监视器与机器视图 `progress` 形状统一
