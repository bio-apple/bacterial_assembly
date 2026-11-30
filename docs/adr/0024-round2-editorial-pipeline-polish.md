---
status: accepted
---

# Job / Dashboard 展示与提交流

Job 页用真实 `progress.groups` 展示流水线时间线（有起止时间才显示时长，不硬编码全工具清单）。工作台含四步流、分片上传 drag-drop 与组装方法上移/下移。比较页含 KPI 摘要与前端导出当前表。标题字体可声明 Sora（外链不可用时回退系统字体）。品牌主色以 ADR 0027 为准。不扩展 API、DB 与任务状态机；History 不含组装器筛选控件。
