(() => {
  const root = document.querySelector("[data-job-monitor]");
  if (!root) return;

  const jobId = root.dataset.jobId;
  const status = document.querySelector("#job-status");
  const stageLabel = document.querySelector("#current-stage");
  const stageProgress = document.querySelector("#stage-progress");
  const stepProgressSummary = document.querySelector("#step-progress-summary");
  const stepBar = document.querySelector(".pipeline-step-progress .step-bar");
  const stepBarText = document.querySelector(".pipeline-step-progress .step-progress-text");
  const elapsed = document.querySelector("#elapsed");
  const updated = document.querySelector("#stage-updated");
  const rail = document.querySelector("#stage-rail");
  const errorNode = document.querySelector("#job-error");
  const cancellingNote = document.querySelector("#job-cancelling-note");
  const queuePositionFact = document.querySelector("#queue-position-fact");
  const queuePosition = document.querySelector("#queue-position");
  const queueWaitNote = document.querySelector("#queue-wait-note");
  const queueWaitLabel = document.querySelector("#queue-wait-label");
  const queueSlotWrap = document.querySelector("#queue-slot-elapsed-wrap");
  const queueSlotElapsed = document.querySelector("#queue-slot-elapsed");
  const resumedNote = document.querySelector("#job-resumed-note");
  const resumedAt = document.querySelector("#job-resumed-at");
  const resumedMessage = document.querySelector("#job-resumed-message");
  const cancelButton = document.querySelector("#cancel-job");
  const log = document.querySelector("#job-log");
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  const panelResults = document.querySelector("#panel-results");
  const panelDetails = document.querySelector("#panel-details");
  let activeTab = root.dataset.jobTab === "details" ? "details" : "results";

  const logViewer = window.createLogViewer(log, {
    getJobId: () => jobId,
    onUnauthorized: () => window.location.assign("/login"),
  });

  let elapsedTimer = null;
  const dateFormatter = new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });

  function formatTimestamp(value) {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return value;
    return dateFormatter.format(date);
  }

  function writeTime(node, value, emptyText) {
    if (!node) return;
    if (!value) {
      node.textContent = emptyText;
      return;
    }
    let time = node.matches("time") ? node : node.querySelector("time");
    if (!time) {
      time = document.createElement("time");
      time.className = "local-time";
      node.replaceChildren(time);
    }
    time.dateTime = value;
    time.dataset.timestamp = value;
    time.textContent = formatTimestamp(value);
  }

  function appendTimeBit(parent, prefix, value) {
    if (parent.childNodes.length) parent.append(" · ");
    parent.append(prefix);
    const time = document.createElement("time");
    time.className = "local-time";
    time.dateTime = value;
    time.dataset.timestamp = value;
    time.textContent = formatTimestamp(value);
    parent.append(time);
  }

  function appendText(parent, className, text) {
    const node = document.createElement("span");
    node.className = className;
    node.textContent = text;
    parent.append(node);
    return node;
  }

  const openGroups = new Set();
  const userFoldGroups = new Set();
  let stepsUserFold = false;
  let stepsOpen = root.dataset.jobStatus !== "succeeded";

  function groupDefaultOpen(state) {
    return state === "failed" || state === "running";
  }

  function stepsDefaultOpen(status) {
    return status !== "succeeded";
  }

  function syncGroupOpen(group) {
    if (userFoldGroups.has(group.id)) return;
    if (groupDefaultOpen(group.state)) openGroups.add(group.id);
    else openGroups.delete(group.id);
  }

  function applyStepPanel() {
    const panel = document.querySelector("#step-ledger-panel");
    const toggle = document.querySelector("#step-ledger-toggle");
    if (!stepsUserFold) stepsOpen = stepsDefaultOpen(root.dataset.jobStatus);
    const open = stepsOpen;
    if (panel) panel.hidden = !open;
    if (!toggle) return;
    toggle.classList.add("is-toggle");
    toggle.setAttribute("aria-expanded", String(open));
    const hint = toggle.querySelector(".stage-fold-hint");
    if (hint) {
      hint.hidden = false;
      hint.textContent = open ? "收起" : "展开";
    }
  }

  function noteStatus(status) {
    root.dataset.jobStatus = status;
    applyStepPanel();
  }

  function renderRail(groups) {
    rail.replaceChildren();
    groups.forEach((group) => {
      const item = document.createElement("li");
      item.className = `stage-method state-${group.state}`;
      item.dataset.method = group.id;
      const node = document.createElement("span");
      node.className = "stage-node";
      node.setAttribute("aria-hidden", "true");
      const body = document.createElement("div");
      const head = document.createElement("div");
      head.className = "stage-method-head";
      syncGroupOpen(group);
      const open = openGroups.has(group.id);
      const button = document.createElement("button");
      button.type = "button";
      button.className = "stage-fold";
      button.setAttribute("aria-expanded", String(open));
      button.setAttribute("aria-controls", `stage-${group.id}`);
      const title = document.createElement("strong");
      title.textContent = group.title;
      const meta = document.createElement("span");
      meta.className = "stage-fold-meta";
      const hint = document.createElement("span");
      hint.className = "stage-fold-hint";
      hint.textContent = open ? "收起" : "展开";
      const state = document.createElement("span");
      state.className = "stage-state";
      state.textContent = group.state_label || group.state;
      meta.append(hint, state);
      button.append(title, meta);
      head.append(button);
      const steps = document.createElement("ol");
      steps.className = "stage-substeps";
      steps.id = `stage-${group.id}`;
      steps.hidden = !open;
      for (const step of group.steps) {
        const stepItem = document.createElement("li");
        stepItem.className = `stage-step state-${step.state}`;
        stepItem.dataset.stageId = step.id;
        appendText(stepItem, "stage-step-label", step.summary || step.label || step.id);
        const meta = document.createElement("span");
        meta.className = "stage-step-meta";
        if (step.percent !== null && step.percent !== undefined) {
          appendText(meta, "stage-percent", `${step.percent}%`);
        }
        appendText(meta, "stage-state", step.state_label || step.state);
        stepItem.append(meta);
        if (step.started_at || step.finished_at) {
          const times = document.createElement("span");
          times.className = "stage-step-times";
          if (step.started_at) appendTimeBit(times, "开始 ", step.started_at);
          if (step.finished_at) appendTimeBit(times, "结束 ", step.finished_at);
          stepItem.append(times);
        }
        if (step.detail) {
          const detail = document.createElement("small");
          detail.textContent = step.detail;
          stepItem.append(detail);
        }
        steps.append(stepItem);
      }
      body.append(head, steps);
      item.append(node, body);
      rail.append(item);
    });
  }

  function bindElapsed(job) {
    if (elapsedTimer) {
      window.clearInterval(elapsedTimer);
      elapsedTimer = null;
    }
    const seconds = job.progress.elapsed_seconds;
    if (seconds === null || seconds === undefined) {
      elapsed.textContent = "等待开始";
      return;
    }
    const running = job.status === "running" || job.status === "cancelling";
    const started = performance.now();
    const draw = () => {
      const extra = running ? Math.floor((performance.now() - started) / 1000) : 0;
      elapsed.textContent = window.formatDuration(seconds + extra);
    };
    draw();
    if (running) elapsedTimer = window.setInterval(draw, 1000);
  }

  function renderPhase(job) {
    const phase = document.querySelector("#phase-times");
    const started = document.querySelector("#phase-started");
    const cancel = document.querySelector("#phase-cancel");
    const archived = document.querySelector("#phase-archived");
    const beat = document.querySelector("#worker-beat");
    if (phase && started && cancel && archived) {
      phase.hidden = !(job.started_at || job.cancel_requested_at || job.archived_at);
      writeTime(started, job.started_at, "尚未开始");
      writeTime(cancel, job.cancel_requested_at, "没有");
      writeTime(archived, job.archived_at, "尚未发布下载");
    }
    if (!beat) return;
    const live = job.status === "running" || job.status === "cancelling";
    beat.hidden = !live;
    if (!live) return;
    const attempt = job.attempt || 1;
    const group = job.process_group_id ? ` · 进程组 ${job.process_group_id}` : "";
    beat.textContent = (job.heartbeat_at
      ? `第 ${attempt} 次执行 · 最近心跳 ${formatTimestamp(job.heartbeat_at)}`
      : `第 ${attempt} 次执行`) + group;
  }

  function setActiveTab(tab, { pushUrl = true } = {}) {
    activeTab = tab === "details" ? "details" : "results";
    root.dataset.jobTab = activeTab;
    if (panelResults) panelResults.hidden = activeTab !== "results";
    if (panelDetails) panelDetails.hidden = activeTab !== "details";
    document.querySelectorAll("[data-job-tab-target]").forEach((button) => {
      const selected = button.dataset.jobTabTarget === activeTab;
      button.classList.toggle("is-active", selected);
      button.setAttribute("aria-selected", String(selected));
      button.tabIndex = selected ? 0 : -1;
    });
    if (pushUrl) {
      const url = new URL(window.location.href);
      url.searchParams.set("tab", activeTab);
      window.history.replaceState({}, "", url);
    }
    if (activeTab === "details") refreshLog();
  }

  function render(job) {
    const progress = job.progress;
    const current = progress.current || {};
    noteStatus(job.status);
    status.className = `status-pill status-${job.status}`;
    status.textContent = job.status_label || job.status;
    const live = document.querySelector("#job-status-live");
    if (live) {
      const next = `任务状态 ${job.status_label || job.status}`;
      if (live.textContent !== next) live.textContent = next;
    }
    stageLabel.textContent = current.label || (job.status === "queued" ? "等待开始" : "尚未进入阶段");
    stageProgress.textContent =
      current.percent === null || current.percent === undefined ? "未报告" : `${current.percent}%`;
    if (stepProgressSummary && progress.total_steps !== undefined) {
      stepProgressSummary.textContent = `${progress.finished_steps} / ${progress.total_steps} 步`;
    }
    if (stepBar && Array.isArray(job.work_items) && job.work_items.length) {
      stepBar.replaceChildren(
        ...job.work_items.map((step) => {
          const li = document.createElement("li");
          li.className = `step-bar-seg is-${step.status || "queued"}`;
          li.title = `${step.label || ""} · ${step.status_label || ""}`;
          return li;
        }),
      );
      if (stepBarText) {
        stepBarText.replaceChildren();
        const bold = document.createElement("b");
        bold.textContent = String(progress.finished_steps);
        stepBarText.append(bold, ` / ${progress.total_steps} 步`);
        if (current.label) stepBarText.append(` · 当前 ${current.label}`);
      }
    }
    writeTime(updated, progress.updated_at, "—");
    if (errorNode) {
      errorNode.hidden = !job.error;
      errorNode.textContent = job.error || "";
    }
    if (cancellingNote) {
      cancellingNote.hidden = job.status !== "cancelling";
    }
    const queueWait = job.queue_wait || {};
    if (queuePositionFact && queuePosition) {
      const showPosition = queueWait.queue_position !== null && queueWait.queue_position !== undefined;
      queuePositionFact.hidden = !showPosition;
      if (showPosition) {
        queuePosition.textContent = `第 ${queueWait.queue_position} 位（前方 ${queueWait.ahead_count} 个）`;
      }
    }
    if (queueWaitNote && queueWaitLabel) {
      const label = queueWait.wait_reason_label || "";
      queueWaitNote.hidden = !label;
      queueWaitLabel.textContent = label;
      const slotLabel = queueWait.slot_elapsed_label || "";
      if (queueSlotWrap && queueSlotElapsed) {
        queueSlotWrap.hidden = !slotLabel;
        queueSlotElapsed.textContent = slotLabel;
      }
    }
    if (resumedNote && resumedAt && resumedMessage) {
      const notice = queueWait.resumed_notice;
      resumedNote.hidden = !notice;
      if (notice) {
        resumedAt.dateTime = notice.created_at || "";
        resumedAt.dataset.timestamp = notice.created_at || "";
        resumedAt.textContent = formatTimestamp(notice.created_at);
        resumedMessage.textContent = notice.message || "";
      }
    }
    if (cancelButton) {
      if (!window.JOB_STATUS) {
        throw new Error("job_status.js 未加载：缺少 JOB_STATUS。");
      }
      cancelButton.hidden = !(
        job.status === window.JOB_STATUS.QUEUED || job.status === window.JOB_STATUS.RUNNING
      );
      cancelButton.disabled = false;
    }
    renderPhase(job);
    renderRail(progress.groups || []);
    bindElapsed(job);
    if (job.detail) {
      renderResources(job.detail.resources);
      renderSteps(job.work_items);
      refreshHost(job.status);
    }
  }

  function renderResources(resources) {
    const threads = document.querySelector("#assigned-threads");
    const memory = document.querySelector("#assigned-memory");
    if (!resources || !threads || !memory) return;
    threads.textContent = resources.threads_text || "";
    memory.textContent = resources.memory_text || "";
  }

  function append(parent, tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    parent.append(node);
    return node;
  }

  function renderSteps(steps) {
    const body = document.querySelector("#step-ledger-body");
    const empty = document.querySelector("#step-ledger-empty");
    const table = document.querySelector("#step-ledger-table");
    if (!body || !empty || !table) return;
    const rows = Array.isArray(steps) ? steps : [];
    body.replaceChildren();
    empty.hidden = rows.length > 0;
    table.hidden = rows.length === 0;
    body.hidden = rows.length === 0;
    for (const step of rows) {
      const line = document.createElement("tr");
      const name = document.createElement("th");
      name.scope = "row";
      name.textContent = step.label || step.name || "";
      if (step.error) {
        const reason = document.createElement("small");
        reason.textContent = step.error;
        name.append(reason);
      }
      if (step.exit_code !== null && step.exit_code !== undefined) {
        append(name, "span", "checksum", `退出码 ${step.exit_code}`);
      }
      const state = document.createElement("td");
      const pill = document.createElement("span");
      pill.className = `status-pill status-${step.status}`;
      pill.textContent = step.status_label || step.status;
      state.append(pill);
      const started = document.createElement("td");
      started.className = "mono";
      writeTime(started, step.started_at, "—");
      const ended = document.createElement("td");
      ended.className = "mono";
      writeTime(ended, step.completed_at, "—");
      const duration = document.createElement("td");
      duration.className = "mono";
      duration.textContent = step.duration_label || "—";
      line.append(name, state, started, ended, duration);
      body.append(line);
    }
  }

  function formatHostCpu(metric) {
    if (!metric || metric.ok !== true || typeof metric.percent !== "number") return "未能读取";
    return typeof metric.cores === "number" ? `${metric.percent}% · ${metric.cores} 核` : `${metric.percent}%`;
  }

  function formatHostMemory(metric) {
    if (!metric || metric.ok !== true || typeof metric.percent !== "number") return "未能读取";
    if (typeof metric.used === "string" && typeof metric.total === "string") {
      return `${metric.percent}% · ${metric.used} / ${metric.total}`;
    }
    return `${metric.percent}%`;
  }

  async function refreshHost(status) {
    const note = document.querySelector("#host-usage-note");
    const metrics = document.querySelector("#host-usage-metrics");
    const cpu = document.querySelector("#host-cpu");
    const memory = document.querySelector("#host-memory");
    if (!note || !metrics || !cpu || !memory) return;
    const hostBlock = document.querySelector("#host-usage");
    const live = status === "running" || status === "cancelling";
    if (!live) {
      if (hostBlock) hostBlock.hidden = true;
      metrics.hidden = true;
      cpu.textContent = "";
      memory.textContent = "";
      return;
    }
    if (hostBlock) hostBlock.hidden = false;
    note.textContent = "此刻这台机器的占用，不是本任务的历史曲线。";
    try {
      const response = await fetch("/api/host", { credentials: "same-origin" });
      if (response.status === 401) {
        window.location.assign("/login");
        return;
      }
      if (!response.ok) throw new Error("host");
      const data = await response.json();
      const host = data.host || {};
      cpu.textContent = formatHostCpu(host.cpu);
      memory.textContent = formatHostMemory(host.memory);
      metrics.hidden = false;
    } catch (error) {
      cpu.textContent = "";
      memory.textContent = "";
      metrics.hidden = true;
      note.textContent = "当前主机占用未能读取。";
    }
  }

  async function refreshJob() {
    const view = activeTab === "details" ? "details" : "results";
    try {
      const response = await fetch(
        `/api/jobs/${encodeURIComponent(jobId)}?view=${encodeURIComponent(view)}`,
        { credentials: "same-origin" }
      );
      if (response.status === 401) {
        window.location.assign("/login");
        return;
      }
      if (!response.ok) {
        if (errorNode) {
          errorNode.hidden = false;
          errorNode.textContent = "任务状态没有更新。请刷新页面重试。";
        }
        return;
      }
      const data = await response.json();
      if (data.job) render(data.job);
    } catch (_error) {
      if (errorNode) {
        errorNode.hidden = false;
        errorNode.textContent = "任务状态没有更新。请刷新页面重试。";
      }
    }
  }

  async function refreshLog() {
    await logViewer.refresh();
  }

  if (cancelButton) {
    cancelButton.addEventListener("click", async () => {
      if (window.confirmAction) {
        const accepted = await window.confirmAction("取消任务");
        if (!accepted) return;
      }
      cancelButton.disabled = true;
      const response = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, {
        method: "POST",
        credentials: "same-origin",
        headers: { "X-CSRF-Token": csrf },
      });
      if (response.status === 401) {
        window.location.assign("/login");
        return;
      }
      await refreshJob();
    });
  }

  rail.addEventListener("click", (event) => {
    const button = event.target.closest(".stage-fold");
    if (!button) return;
    const item = button.closest(".stage-method");
    if (!item) return;
    const id = item.dataset.method;
    userFoldGroups.add(id);
    if (openGroups.has(id)) openGroups.delete(id);
    else openGroups.add(id);
    const nowOpen = openGroups.has(id);
    const steps = item.querySelector(".stage-substeps");
    if (steps) steps.hidden = !nowOpen;
    button.setAttribute("aria-expanded", String(nowOpen));
    const hint = button.querySelector(".stage-fold-hint");
    if (hint) hint.textContent = nowOpen ? "收起" : "展开";
  });

  const stepToggle = document.querySelector("#step-ledger-toggle");
  if (stepToggle) {
    stepToggle.addEventListener("click", () => {
      stepsUserFold = true;
      stepsOpen = !stepsOpen;
      applyStepPanel();
    });
  }
  applyStepPanel();

  const sampleToggle = document.querySelector("#sample-data-toggle");
  if (sampleToggle) {
    sampleToggle.addEventListener("click", () => {
      const panel = document.querySelector("#sample-data-panel");
      if (!panel) return;
      const open = panel.hidden;
      panel.hidden = !open;
      sampleToggle.setAttribute("aria-expanded", String(open));
      const hint = sampleToggle.querySelector(".stage-fold-hint");
      if (hint) hint.textContent = open ? "收起" : "展开";
    });
  }

  document.querySelectorAll("[data-job-tab-target]").forEach((button) => {
    button.addEventListener("click", () => setActiveTab(button.dataset.jobTabTarget));
  });
  document.querySelector(".job-view-tabs")?.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
    event.preventDefault();
    const next = activeTab === "results" ? "details" : "results";
    setActiveTab(next);
    const selected = document.querySelector(`[data-job-tab-target="${next}"]`);
    if (selected) selected.focus();
  });
  setActiveTab(activeTab, { pushUrl: false });

  refreshJob();
  if (activeTab === "details") refreshLog();
  window.setInterval(() => {
    refreshJob();
    if (activeTab === "details") refreshLog();
  }, 2500);
})();
