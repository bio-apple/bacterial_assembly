/* Shared status constants — keep in sync with web/api_contract.py (P0-03). */
(function (global) {
  const JOB_STATUS = {
    QUEUED: "queued",
    RUNNING: "running",
    CANCELLING: "cancelling",
    SUCCEEDED: "succeeded",
    PARTIAL_SUCCESS: "partial_success",
    FAILED: "failed",
    CANCELLED: "cancelled",
  };

  const JOB_STATUS_LABELS = {
    queued: "排队中",
    running: "分析中",
    cancelling: "取消中",
    cancelled: "已取消",
    succeeded: "已完成",
    partial_success: "部分完成",
    failed: "失败",
  };

  const FINISHED_JOB_STATUSES = [
    JOB_STATUS.SUCCEEDED,
    JOB_STATUS.PARTIAL_SUCCESS,
    JOB_STATUS.FAILED,
    JOB_STATUS.CANCELLED,
  ];

  const UPLOAD_STATUS = {
    PENDING: "pending",
    UPLOADING: "uploading",
    COMPLETED: "completed",
    FAILED: "failed",
    CONSUMED: "consumed",
  };

  global.JOB_STATUS = JOB_STATUS;
  global.JOB_STATUS_LABELS = JOB_STATUS_LABELS;
  global.FINISHED_JOB_STATUSES = FINISHED_JOB_STATUSES;
  global.UPLOAD_STATUS = UPLOAD_STATUS;
})(window);
