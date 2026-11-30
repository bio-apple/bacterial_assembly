---
status: accepted
---

# 步骤读模型接管进度与报告失败阶段

Web 读路径以步骤读模型投影工作项（`work_items`）、流水线时间线（`progress.groups`）与失败阶段；状态词一律为步骤状态。`stages.json` 供 Worker 写盘排障；Web 不通过 `load_stage_record` / `build_progress` 读它。比较口径缺席由作业目录产物判断。上传字节在 `web.upload_io`，报告落盘在 `web.report_io`。HTTP 中 uploads 与 jobs 为 Blueprint；其余页面在 `create_app`。工作台 CSS 真源为 `web/static/style.css`，经 `scripts/sync_pages_style.sh` 同步到 `assets/style.css`。
