(() => {
  const dateFormatter = new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });

  document.querySelectorAll("time[data-timestamp]").forEach((time) => {
    const date = new Date(time.dataset.timestamp);
    if (!Number.isNaN(date.getTime())) time.textContent = dateFormatter.format(date);
  });

  const csrf = document.querySelector('meta[name="csrf-token"]')?.content;

  document.querySelectorAll("[data-cancel-job]").forEach((button) => {
    button.addEventListener("click", async () => {
      if (window.confirmAction) {
        const accepted = await window.confirmAction("取消任务");
        if (!accepted) return;
      }
      button.disabled = true;
      const response = await fetch(`/api/jobs/${encodeURIComponent(button.dataset.cancelJob)}/cancel`, {
        method: "POST",
        credentials: "same-origin",
        headers: { "X-CSRF-Token": csrf || "" },
      });
      if (response.status === 401) {
        window.location.assign("/login");
        return;
      }
      window.location.reload();
    });
  });

  const selectAll = document.querySelector("#history-select-all");
  const selectedLabel = document.querySelector("#history-selected");
  const batchRerunBtn = document.querySelector("#history-batch-rerun");
  const batchCancelBtn = document.querySelector("#history-batch-cancel");
  const batchStatus = document.querySelector("#history-batch-status");
  const batchRefresh = document.querySelector("#history-batch-refresh");

  function rowItems() {
    return Array.from(document.querySelectorAll(".history-select")).map((box) => ({
      id: box.value,
      checked: box.checked,
      canRerun: box.dataset.canRerun === "true",
      canCancel: box.dataset.canCancel === "true",
    }));
  }

  function syncToolbar() {
    if (!window.HistoryBatch) return;
    const boxes = Array.from(document.querySelectorAll(".history-select"));
    const summary = window.HistoryBatch.selectionSummary(rowItems());
    if (selectAll) {
      selectAll.disabled = boxes.length === 0;
      const checkable = boxes.length;
      const checkedCount = boxes.filter((box) => box.checked).length;
      selectAll.checked = checkable > 0 && checkedCount === checkable;
      selectAll.indeterminate = checkedCount > 0 && checkedCount < checkable;
    }
    if (selectedLabel) {
      selectedLabel.textContent = `已选 ${summary.selected} 项`;
    }
    if (batchRerunBtn) {
      const n = summary.rerun;
      batchRerunBtn.textContent = `重新分析（${n}）`;
      batchRerunBtn.disabled = n === 0;
    }
    if (batchCancelBtn) {
      const n = summary.cancel;
      batchCancelBtn.textContent = `取消（${n}）`;
      batchCancelBtn.disabled = n === 0;
    }
  }

  document.querySelectorAll(".history-select").forEach((box) => {
    box.addEventListener("change", syncToolbar);
  });

  if (selectAll) {
    selectAll.addEventListener("change", () => {
      const checked = selectAll.checked;
      document.querySelectorAll(".history-select").forEach((box) => {
        box.checked = checked;
      });
      syncToolbar();
    });
  }
  syncToolbar();

  async function runBatchAction(action) {
    if (!window.HistoryBatch) {
      throw new Error("history_batch.js 未加载。");
    }
    if (!window.FINISHED_JOB_STATUSES || !window.FINISHED_JOB_STATUSES.length) {
      throw new Error("job_status.js 未加载：缺少 FINISHED_JOB_STATUSES。");
    }
    const ids = window.HistoryBatch.eligibleIds(rowItems(), action);
    if (!ids.length) return;
    const label = window.HistoryBatch.ACTIONS[action].label;
    if (window.confirmAction) {
      const accepted = await window.confirmAction(`${label} ${ids.length} 条任务`);
      if (!accepted) return;
    }
    if (batchRerunBtn) batchRerunBtn.disabled = true;
    if (batchCancelBtn) batchCancelBtn.disabled = true;
    if (batchStatus) batchStatus.textContent = "";
    if (batchRefresh) batchRefresh.hidden = true;

    const sleep = (ms) => new Promise((resolve) => window.setTimeout(resolve, ms));
    const result = await window.HistoryBatch.run(action, ids, {
      fetchImpl: fetch,
      csrf,
      sleep,
      terminalStatuses: window.FINISHED_JOB_STATUSES,
      onProgress: (text) => {
        if (batchStatus) batchStatus.textContent = text;
      },
    });

    if (result.unauthorized) {
      window.location.assign("/login");
      return;
    }
    if (batchStatus) {
      batchStatus.textContent = window.HistoryBatch.summarize(action, result);
    }
    if (result.succeeded > 0) {
      if (batchRefresh) batchRefresh.hidden = false;
      window.setTimeout(() => window.location.reload(), 800);
      return;
    }
    if (batchRefresh) batchRefresh.hidden = result.failures.length === 0;
    syncToolbar();
  }

  if (batchRerunBtn) {
    batchRerunBtn.addEventListener("click", () => runBatchAction("rerun"));
  }
  if (batchCancelBtn) {
    batchCancelBtn.addEventListener("click", () => runBatchAction("cancel"));
  }
  if (batchRefresh) {
    batchRefresh.addEventListener("click", () => window.location.reload());
  }

  document.querySelectorAll("[data-delete-job]").forEach((button) => {
    button.addEventListener("click", async () => {
      if (window.confirmAction) {
        const accepted = await window.confirmAction("删除任务");
        if (!accepted) return;
      }
      button.disabled = true;
      const response = await fetch(`/api/jobs/${encodeURIComponent(button.dataset.deleteJob)}/delete`, {
        method: "POST",
        credentials: "same-origin",
        headers: { "X-CSRF-Token": csrf || "", Accept: "application/json" },
      });
      const payload = await response.json().catch(() => ({}));
      if (response.status === 401) {
        window.location.assign("/login");
        return;
      }
      if (!response.ok) {
        button.disabled = false;
        const note = button.parentElement.querySelector(".history-delete-error");
        if (note) note.textContent = payload.error || "任务没有删除。请稍后重试。";
        return;
      }
      window.location.reload();
    });
  });

  document.querySelectorAll("[data-live-duration]").forEach((duration) => {
    const initialSeconds = Number(duration.dataset.elapsedSeconds);
    const started = performance.now();
    const update = () => {
      const elapsed = initialSeconds + Math.floor((performance.now() - started) / 1000);
      duration.textContent = window.formatDuration(elapsed);
    };
    update();
    window.setInterval(update, 1000);
  });

  const filterForm = document.querySelector("form.history-filters");
  if (filterForm) {
    const restoreSearch = window.sessionStorage.getItem("history-search-focus");
    const searchToRestore = filterForm.querySelector("input[name='q']");
    if (restoreSearch && searchToRestore) {
      window.sessionStorage.removeItem("history-search-focus");
      const start = Number(window.sessionStorage.getItem("history-search-start") || searchToRestore.value.length);
      window.sessionStorage.removeItem("history-search-start");
      searchToRestore.focus();
      try {
        searchToRestore.setSelectionRange(start, start);
      } catch (_error) {
        /* some input types do not support selection */
      }
    }
    let searchTimer = null;
    let lastSubmitted = new URLSearchParams(new FormData(filterForm)).toString();
    const searchInput = filterForm.querySelector("input[name='q']");
    const submitFilters = () => {
      const next = new URLSearchParams(new FormData(filterForm)).toString();
      if (next === lastSubmitted) return;
      lastSubmitted = next;
      if (searchInput) {
        window.sessionStorage.setItem("history-search-focus", "1");
        window.sessionStorage.setItem("history-search-start", String(searchInput.selectionStart || 0));
      }
      const status = document.querySelector("#history-batch-status");
      if (status) status.textContent = "正在筛选…";
      filterForm.submit();
    };
    filterForm.querySelectorAll("select, input[type='date'], input[type='checkbox']").forEach((field) => {
      field.addEventListener("change", submitFilters);
    });
    if (searchInput) {
      searchInput.addEventListener("input", () => {
        window.clearTimeout(searchTimer);
        searchTimer = window.setTimeout(submitFilters, 400);
      });
      searchInput.addEventListener("blur", () => {
        window.clearTimeout(searchTimer);
        submitFilters();
      });
    }
  }
})();