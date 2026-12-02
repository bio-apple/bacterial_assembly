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

  const formatDuration = (seconds) => {
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    const remainder = seconds % 60;
    if (hours) return `${hours}小时 ${minutes}分`;
    if (minutes) return `${minutes}分 ${remainder}秒`;
    return `${remainder}秒`;
  };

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

  const batchRerun = document.querySelector("#history-batch-rerun");
  const batchRerunError = document.querySelector("#history-batch-rerun-error");
  const rerunSelects = () => Array.from(document.querySelectorAll(".history-rerun-select"));

  function syncBatchRerun() {
    if (!batchRerun) return;
    batchRerun.disabled = !rerunSelects().some((box) => box.checked);
  }

  rerunSelects().forEach((box) => {
    box.addEventListener("change", syncBatchRerun);
  });
  syncBatchRerun();

  if (batchRerun) {
    const terminalStatuses = new Set([
      "succeeded",
      "partial_success",
      "failed",
      "cancelled",
    ]);
    const sleep = (ms) => new Promise((resolve) => window.setTimeout(resolve, ms));

    async function waitJobTerminal(jobId, onTick) {
      for (;;) {
        const response = await fetch(`/api/jobs/${encodeURIComponent(jobId)}`, {
          credentials: "same-origin",
          headers: { Accept: "application/json" },
        });
        if (response.status === 401) {
          window.location.assign("/login");
          return null;
        }
        const payload = await response.json().catch(() => ({}));
        const status = payload.job && payload.job.status;
        if (onTick) onTick(status || "");
        if (terminalStatuses.has(status)) return status;
        await sleep(2500);
      }
    }

    batchRerun.addEventListener("click", async () => {
      // querySelectorAll order = list top → bottom
      const ids = rerunSelects().filter((box) => box.checked).map((box) => box.value);
      if (!ids.length) return;
      if (window.confirmAction) {
        const accepted = await window.confirmAction("重新分析");
        if (!accepted) return;
      }
      batchRerun.disabled = true;
      if (batchRerunError) batchRerunError.textContent = "";
      const failures = [];
      let succeeded = 0;
      const total = ids.length;
      for (let index = 0; index < ids.length; index += 1) {
        const id = ids[index];
        const step = index + 1;
        if (batchRerunError) {
          batchRerunError.textContent = `顺序重新分析 ${step}/${total}：正在创建…`;
        }
        const response = await fetch(`/api/jobs/${encodeURIComponent(id)}/rerun`, {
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
          failures.push(`${id.slice(0, 8)}：${payload.error || "不能重新分析。"}`);
          continue;
        }
        const newId = payload.job && payload.job.id;
        if (!newId) {
          failures.push(`${id.slice(0, 8)}：没有返回新任务。`);
          continue;
        }
        if (batchRerunError) {
          batchRerunError.textContent = `顺序重新分析 ${step}/${total}：等待 ${newId.slice(0, 8)} 结束…`;
        }
        const finalStatus = await waitJobTerminal(newId, (status) => {
          if (!batchRerunError) return;
          batchRerunError.textContent = `顺序重新分析 ${step}/${total}：${newId.slice(0, 8)} ${status || "排队中"}…`;
        });
        if (finalStatus === null) return;
        succeeded += 1;
      }
      if (succeeded > 0) {
        window.location.reload();
        return;
      }
      if (batchRerunError) batchRerunError.textContent = failures.join(" ");
      syncBatchRerun();
    });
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
        if (note) note.textContent = payload.error || "任务没有删除。";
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
      duration.textContent = formatDuration(elapsed);
    };
    update();
    window.setInterval(update, 1000);
  });

  const filterForm = document.querySelector("form.history-filters");
  if (filterForm) {
    let sampleTimer = null;
    let lastSubmitted = new URLSearchParams(new FormData(filterForm)).toString();
    const submitFilters = () => {
      const next = new URLSearchParams(new FormData(filterForm)).toString();
      if (next === lastSubmitted) return;
      lastSubmitted = next;
      filterForm.submit();
    };
    filterForm.querySelectorAll("select, input[type='date']").forEach((field) => {
      field.addEventListener("change", submitFilters);
    });
    const sampleInput = filterForm.querySelector("input[name='sample']");
    if (sampleInput) {
      sampleInput.addEventListener("input", () => {
        window.clearTimeout(sampleTimer);
        sampleTimer = window.setTimeout(submitFilters, 400);
      });
      sampleInput.addEventListener("blur", () => {
        window.clearTimeout(sampleTimer);
        submitFilters();
      });
    }
  }
})();
