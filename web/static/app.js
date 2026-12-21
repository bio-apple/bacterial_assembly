(() => {
  const form = document.querySelector("#job-form");
  if (!form) return;
  const pairing = window.FastqPairing;
  const batchRows = window.BatchRows;
  const uploader = window.UploadClient;
  if (!pairing || !batchRows || !uploader) {
    console.error("fastq_pairing.js, batch_rows.js or upload_client.js failed to load");
    return;
  }
  if (!window.JOB_STATUS_LABELS || !window.FINISHED_JOB_STATUSES) {
    console.error("job_status.js failed to load");
    return;
  }

  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  const client = uploader.create({ csrf });
  const { api, postJson } = client;
  const list = document.querySelector("#job-list");
  const count = document.querySelector("#queue-count");
  const message = document.querySelector("#form-message");
  const log = document.querySelector("#job-log");
  const detail = document.querySelector("#detail-summary");
  const status = document.querySelector("#detail-status");
  const download = document.querySelector("#download-link");
  const monitor = document.querySelector("#monitor-link");
  const start = document.querySelector("#start-button");
  const spadesOptions = document.querySelector("#spades-options");
  const assemblerOrderField = document.querySelector("#assembler-order");
  const selectionOrderLabel = document.querySelector("#selection-order");
  const batchInput = document.querySelector("#batch-files");
  const batchDrop = document.querySelector("#batch-drop");
  const pairTable = document.querySelector("#pair-table");
  const pairTableBody = document.querySelector("#pair-table-body");
  const unpairedPanel = document.querySelector("#unpaired-panel");
  const unpairedList = document.querySelector("#unpaired-list");
  const batchHint = document.querySelector("#batch-upload-hint");
  const batchResult = document.querySelector("#batch-result");
  const overrideTableWrap = document.querySelector("#override-table-wrap");
  const overrideTableBody = document.querySelector("#override-table-body");
  const overrideEmptyHint = document.querySelector("#override-empty-hint");
  let selected = new URLSearchParams(window.location.search).get("job");
  let jobsById = new Map();
  let assemblerOrder = [];
  /** @type {Array<{key:string,sampleId:string,stem:string,r1File:File,r2File:File,r1Name:string,r2Name:string,status:string,message:string,jobId:?string,overrides?:Record<string,string>}>} */
  let pairRows = [];
  let submitting = false;
  let leavingAfterAdmit = false;

  const jobTimeFormatter = new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
  const logViewer = window.createLogViewer(log, {
    getJobId: () => selected,
  });
  const kmerMessage = "参数校验错误。SPAdes k-mer 必须是不超过 127 的奇数，并用逗号分隔。";
  const needPairsMessage = "请先拖入并核对至少一对有效的 FASTQ（样本编号合法）。";
  const needAssemblerMessage = "请至少选择一种组装方法。";

  function showMessage(text, isError = true) {
    message.textContent = text;
    message.classList.toggle("message-success", !isError);
  }

  function formatBytes(bytes) {
    const units = ["B", "KB", "MB", "GB", "TB"];
    let value = bytes;
    let unit = 0;
    while (value >= 1024 && unit < units.length - 1) {
      value /= 1024;
      unit += 1;
    }
    return `${new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 1 }).format(value)} ${units[unit]}`;
  }

  function validPairs() {
    return pairRows.filter((row) => pairing.sampleIdValid(row.sampleId) && row.r1File && row.r2File);
  }

  function submittablePairs() {
    return batchRows.submittable(pairRows, pairing.sampleIdValid);
  }

  function sortPairRowsBySampleId() {
    batchRows.sortBySampleId(pairRows);
  }

  const OVERRIDE_FIELD_LABELS = {
    display_name: "样本名称",
    species_name: "菌种名称",
    strain_code: "菌株编号",
    sample_type: "样本类型",
    submitter: "送检单位",
    collected_on: "采样日期",
    notes: "备注",
  };

  function updateReady() {
    start.disabled = submitting;
    start.setAttribute("aria-busy", submitting ? "true" : "false");
    if (submitting) {
      start.title = "正在提交…";
    } else {
      start.title = "";
    }
  }

  function readBatchDefaults() {
    const defaults = {};
    for (const name of [
      ...batchRows.SAMPLE_OVERRIDE_FIELDS,
      ...batchRows.SHARED_BATCH_FIELDS,
    ]) {
      const field = form.elements[name];
      defaults[name] = field && typeof field.value === "string" ? field.value : "";
    }
    return defaults;
  }

  function renderOverrideTable() {
    if (!overrideTableBody || !overrideTableWrap) return;
    overrideTableBody.replaceChildren();
    const hasRows = pairRows.length > 0;
    overrideTableWrap.hidden = !hasRows;
    if (overrideEmptyHint) {
      overrideEmptyHint.hidden = hasRows;
      if (!hasRows) {
        overrideEmptyHint.textContent = "完成上一步配对后，将按样本编号列出可覆盖字段。";
      }
    }
    pairRows.forEach((row) => {
      const overrides = batchRows.ensureOverrides(row);
      const locked = Boolean(row.jobId);
      const tr = document.createElement("tr");
      tr.dataset.pairKey = row.key;
      const sampleCell = document.createElement("td");
      sampleCell.className = "override-sample-id";
      sampleCell.textContent = row.sampleId || "—";
      tr.append(sampleCell);
      for (const name of batchRows.SAMPLE_OVERRIDE_FIELDS) {
        const td = document.createElement("td");
        const input = document.createElement("input");
        input.className = "override-input";
        input.dataset.overrideField = name;
        input.autocomplete = "off";
        input.spellcheck = false;
        if (name === "collected_on") input.type = "date";
        else input.type = "text";
        if (name === "notes") input.maxLength = 500;
        else if (name !== "collected_on") input.maxLength = 200;
        input.value = overrides[name] || "";
        input.disabled = locked;
        input.title = locked ? "已受理行不可修改" : "留空则继承本批默认";
        input.setAttribute(
          "aria-label",
          `${row.sampleId || "未编号样本"} 的${OVERRIDE_FIELD_LABELS[name] || name}`
        );
        input.addEventListener("input", () => {
          overrides[name] = input.value;
        });
        td.append(input);
        tr.append(td);
      }
      tr.classList.toggle("is-admitted", locked);
      overrideTableBody.append(tr);
    });
  }

  function renderPairTable() {
    pairTableBody.replaceChildren();
    pairTable.hidden = pairRows.length === 0;
    pairRows.forEach((row, index) => {
      batchRows.ensureOverrides(row);
      const tr = document.createElement("tr");
      tr.dataset.pairKey = row.key;
      const sampleCell = document.createElement("td");
      const input = document.createElement("input");
      input.className = "pair-sample-input";
      input.value = row.sampleId;
      input.autocomplete = "off";
      input.spellcheck = false;
      input.setAttribute("aria-label", `第 ${index + 1} 行样本编号`);
      input.addEventListener("input", () => {
        row.sampleId = input.value.trim();
        const valid = pairing.sampleIdValid(row.sampleId);
        input.classList.toggle("is-invalid", !valid);
        input.setAttribute("aria-invalid", valid ? "false" : "true");
        updateReady();
        updateReviewSummary();
        renderOverrideTable();
      });
      input.addEventListener("change", () => {
        row.sampleId = input.value.trim();
        sortPairRowsBySampleId();
        renderPairTable();
        updateReviewSummary();
      });
      input.disabled = Boolean(row.jobId);
      const sampleValid = pairing.sampleIdValid(row.sampleId);
      input.classList.toggle("is-invalid", !sampleValid);
      input.setAttribute("aria-invalid", sampleValid ? "false" : "true");
      sampleCell.append(input);
      const r1 = document.createElement("td");
      r1.textContent = `${row.r1Name} · ${formatBytes(row.r1File.size)}`;
      const r2 = document.createElement("td");
      r2.textContent = `${row.r2Name} · ${formatBytes(row.r2File.size)}`;
      const state = document.createElement("td");
      state.className = "pair-status";
      state.dataset.pairStatus = row.key;
      state.textContent = row.message || row.status || "待提交";
      tr.append(sampleCell, r1, r2, state);
      pairTableBody.append(tr);
      void index;
    });
    renderOverrideTable();
    updateReady();
  }

  function renderUnpaired(unpaired, ambiguous) {
    const items = [
      ...unpaired.map((name) => ({ name, reason: "未能推断成对" })),
      ...ambiguous.map((name) => ({ name, reason: "文件名歧义" })),
    ];
    unpairedList.replaceChildren();
    unpairedPanel.hidden = items.length === 0;
    for (const item of items) {
      const li = document.createElement("li");
      li.textContent = `${item.reason}：${item.name}`;
      unpairedList.append(li);
    }
  }

  async function ingestFiles(fileList) {
    const files = [...fileList].filter((file) => pairing.isFastqFilename(file.name) && file.size > 0);
    if (![...fileList].length) return;
    if (!files.length) {
      showMessage("只接受 .fastq、.fq、.fastq.gz 或 .fq.gz。请改选双端 FASTQ 后再上传。");
      return;
    }
    const byName = new Map();
    for (const file of files) byName.set(file.name, file);
    showMessage("正在做配对推断…", false);
    let inferred;
    try {
      inferred = await pairing.inferPairs([...byName.keys()], postJson);
    } catch (error) {
      showMessage(error.message || "配对推断失败。请检查文件名后重新上传。");
      return;
    }
    const nextRows = inferred.pairs.map((pair, index) => ({
      key: `${pair.stem}::${index}`,
      sampleId: pair.sampleId,
      stem: pair.stem,
      r1File: byName.get(pair.r1Name),
      r2File: byName.get(pair.r2Name),
      r1Name: pair.r1Name,
      r2Name: pair.r2Name,
      status: "pending",
      message: "待提交",
      jobId: null,
      idempotencyKey: client.newIdempotencyKey(`${pair.stem}-${index}`),
      overrides: batchRows.emptyOverrides(),
    })).filter((row) => row.r1File && row.r2File);
    pairRows = batchRows.mergePreservingAdmitted(pairRows, nextRows);
    sortPairRowsBySampleId();
    renderPairTable();
    renderUnpaired(inferred.unpaired, inferred.ambiguous);
    const skipped = [...fileList].length - files.length;
    batchHint.textContent = pairRows.length
      ? `配对推断得到 ${pairRows.length} 行（按样本编号字典序）。请核对后继续。`
      : "没有可提交的行；请检查文件名是否符合配对推断规则。";
    if (skipped) showMessage(`已忽略 ${skipped} 个非 FASTQ 或空文件。`);
    else showMessage("", false);
    if (batchResult) {
      batchResult.hidden = true;
      batchResult.replaceChildren();
    }
    updateReviewSummary();
  }

  batchInput.addEventListener("change", () => {
    if (batchInput.files && batchInput.files.length) ingestFiles(batchInput.files);
  });
  ["dragenter", "dragover"].forEach((type) => {
    batchDrop.addEventListener(type, (event) => {
      event.preventDefault();
      batchDrop.classList.add("is-drop-target");
    });
  });
  ["dragleave", "drop"].forEach((type) => {
    batchDrop.addEventListener(type, (event) => {
      event.preventDefault();
      batchDrop.classList.remove("is-drop-target");
    });
  });
  batchDrop.addEventListener("drop", (event) => {
    const files = event.dataTransfer && event.dataTransfer.files;
    if (files && files.length) ingestFiles(files);
  });

  function setRowStatus(row, statusText, messageText) {
    row.status = statusText;
    row.message = messageText;
    const cell = pairTableBody.querySelector(`[data-pair-status="${row.key}"]`);
    if (cell) cell.textContent = messageText;
    if (statusText === "admitted") renderOverrideTable();
  }

  function renderJobs(jobs) {
    jobsById = new Map(jobs.map((job) => [job.id, job]));
    count.textContent = String(jobs.length);
    list.replaceChildren();
    if (!jobs.length) {
      const empty = document.createElement("p");
      empty.className = "empty-state";
      empty.textContent = "还没有分析任务。提交一个 FASTQ 样本开始。";
      list.append(empty);
      return;
    }
    for (const job of jobs) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = `job-item${job.id === selected ? " selected" : ""}`;
      button.dataset.jobId = job.id;
      const top = document.createElement("span");
      top.className = "job-topline";
      const title = document.createElement("span");
      title.className = "job-name";
      title.textContent = `${job.sample} · ${job.id.slice(0, 8)}`;
      const state = document.createElement("span");
      state.className = `status-pill status-${job.status}`;
      const labels = window.JOB_STATUS_LABELS || {};
      state.textContent = job.status_label || labels[job.status] || job.status;
      top.append(title, state);
      const bottom = document.createElement("span");
      bottom.className = "job-subline";
      const tools = document.createElement("span");
      tools.className = "job-assemblers";
      for (const assembler of job.assemblers) {
        const chip = document.createElement("span");
        chip.textContent = assembler;
        tools.append(chip);
      }
      const time = document.createElement("span");
      time.className = "job-time";
      let createdLabel = "";
      if (job.created_at) {
        const created = new Date(job.created_at);
        createdLabel = Number.isNaN(created.getTime())
          ? ""
          : ` · ${jobTimeFormatter.format(created)}`;
      }
      time.textContent = `${job.threads} 线程 / 组装方法${createdLabel}`;
      bottom.append(tools, time);
      button.append(top, bottom);
      button.addEventListener("click", () => selectJob(job.id));
      const row = document.createElement("div");
      row.className = "job-row";
      const monitorLink = document.createElement("a");
      monitorLink.className = "job-monitor-link";
      monitorLink.href = `/jobs/${encodeURIComponent(job.id)}`;
      monitorLink.textContent = "查看进度";
      row.append(button, monitorLink);
      list.append(row);
    }
  }

  async function refreshJobs() {
    const response = await fetch("/api/jobs", { credentials: "same-origin" });
    if (response.status === 401) {
      window.location.assign("/login");
      return;
    }
    if (!response.ok) {
      list.replaceChildren();
      const failed = document.createElement("p");
      failed.className = "empty-state";
      failed.textContent = "任务列表没有取到。请刷新页面重试。";
      list.append(failed);
      return;
    }
    const data = await response.json().catch(() => ({}));
    renderJobs(data.jobs || []);
    if (selected && jobsById.has(selected)) renderDetail(jobsById.get(selected));
  }

  function renderDetail(job) {
    status.className = `status-pill status-${job.status}`;
    const labels = window.JOB_STATUS_LABELS;
    status.textContent = job.status_label || labels[job.status] || job.status;
    detail.textContent = `${job.assemblers.join(" / ")} · 每种方法 ${job.threads} 线程`;
    if (job.error) detail.textContent += ` · ${job.error}`;
    download.hidden = !job.archive_available;
    const failed = window.JOB_STATUS.FAILED;
    const cancelled = window.JOB_STATUS.CANCELLED;
    download.textContent = job.status === failed || job.status === cancelled
      ? "下载部分结果 ↓"
      : "下载分析结果 ↓";
    if (job.status === cancelled && !job.archive_available) {
      detail.textContent += " · 运行日志已保留，结果不完整。";
    }
    download.href = `/api/jobs/${encodeURIComponent(job.id)}/download`;
    if (monitor) {
      monitor.hidden = false;
      monitor.href = `/jobs/${encodeURIComponent(job.id)}`;
    }
  }

  async function refreshLog() {
    await logViewer.refresh();
  }

  function selectJob(jobId) {
    selected = jobId;
    const url = new URL(window.location.href);
    if (jobId) url.searchParams.set("job", jobId);
    else url.searchParams.delete("job");
    window.history.replaceState({}, "", url);
    logViewer.reset();
    const job = jobsById.get(jobId);
    if (job) renderDetail(job);
    refreshJobs();
    refreshLog();
  }

  function wizardHasUnsavedWork() {
    if (submitting) return true;
    if (pairRows.some((row) => !row.jobId)) return true;
    const defaults = readBatchDefaults();
    return Object.values(defaults).some((value) => String(value || "").trim());
  }

  window.addEventListener("beforeunload", (event) => {
    if (leavingAfterAdmit) return;
    if (!wizardHasUnsavedWork()) return;
    event.preventDefault();
    event.returnValue = "";
  });

  function syncAssemblerCards() {
    assemblerOrderField.value = JSON.stringify(assemblerOrder);
    selectionOrderLabel.textContent = assemblerOrder.length
      ? `执行顺序：${assemblerOrder.join(" → ")}`
      : "选择顺序即执行顺序。";
    document.querySelectorAll("[data-assembler-card]").forEach((card) => {
      const name = card.dataset.assemblerCard;
      const isSelected = assemblerOrder.includes(name);
      card.classList.toggle("is-selected", isSelected);
      const orderLabel = card.querySelector("[data-order-label]");
      if (orderLabel) {
        if (isSelected) {
          orderLabel.hidden = false;
          orderLabel.textContent = `顺序 ${assemblerOrder.indexOf(name) + 1}`;
        } else {
          orderLabel.hidden = true;
          orderLabel.textContent = "";
        }
      }
      const up = card.querySelector("[data-assembler-up]");
      const down = card.querySelector("[data-assembler-down]");
      const index = assemblerOrder.indexOf(name);
      if (up) up.disabled = !isSelected || index <= 0;
      if (down) down.disabled = !isSelected || index < 0 || index >= assemblerOrder.length - 1;
    });
    const spades = form.querySelector('input[name="assembler"][value="spades"]');
    spadesOptions.hidden = !(spades && spades.checked);
    updateReady();
  }

  function moveAssembler(name, delta) {
    const index = assemblerOrder.indexOf(name);
    if (index < 0) return;
    const next = index + delta;
    if (next < 0 || next >= assemblerOrder.length) return;
    const copy = assemblerOrder.slice();
    const [item] = copy.splice(index, 1);
    copy.splice(next, 0, item);
    assemblerOrder = copy;
    syncAssemblerCards();
    updateReviewSummary();
  }

  form.querySelectorAll('input[name="assembler"]').forEach((input) => {
    input.addEventListener("change", () => {
      if (input.checked) {
        assemblerOrder = assemblerOrder.filter((item) => item !== input.value);
        assemblerOrder.push(input.value);
      } else {
        assemblerOrder = assemblerOrder.filter((item) => item !== input.value);
      }
      syncAssemblerCards();
      updateReviewSummary();
    });
  });
  document.querySelectorAll("[data-assembler-up]").forEach((button) => {
    button.addEventListener("click", () => moveAssembler(button.dataset.assemblerUp, -1));
  });
  document.querySelectorAll("[data-assembler-down]").forEach((button) => {
    button.addEventListener("click", () => moveAssembler(button.dataset.assemblerDown, 1));
  });
  syncAssemblerCards();

  function updateReviewSummary() {
    const samplesNode = document.querySelector('[data-review="samples"]');
    const assemblersNode = document.querySelector('[data-review="assemblers"]');
    if (!samplesNode) return;
    const rows = validPairs();
    samplesNode.textContent = rows.length
      ? rows.map((row) => row.sampleId).join(" → ")
      : "尚无通过配对推断的行";
    assemblersNode.textContent = assemblerOrder.length
      ? assemblerOrder.join(" → ")
      : "尚未选择";
  }

  function renderBatchResult() {
    if (!batchResult) return;
    batchResult.hidden = false;
    batchResult.replaceChildren();
    const heading = document.createElement("p");
    heading.className = "batch-result-title";
    heading.textContent = "提交结果";
    batchResult.append(heading);
    const ul = document.createElement("ul");
    ul.className = "batch-result-list";
    for (const row of pairRows) {
      const li = document.createElement("li");
      if (row.jobId) {
        const link = document.createElement("a");
        link.href = `/jobs/${encodeURIComponent(row.jobId)}`;
        link.textContent = `${row.sampleId} · 已受理 ${row.jobId.slice(0, 8)}`;
        li.append(link);
        if (row.message) {
          const note = document.createElement("span");
          note.textContent = ` — ${row.message}`;
          li.append(note);
        }
      } else {
        li.textContent = `${row.sampleId} · ${row.message || row.status}`;
      }
      ul.append(li);
    }
    batchResult.append(ul);
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (wizardStep !== 4) {
      showMessage("请先完成审查步骤，再提交。");
      showWizardStep(4);
      return;
    }
    sortPairRowsBySampleId();
    renderPairTable();
    const rows = submittablePairs();
    if (!validPairs().length) {
      showMessage(needPairsMessage);
      showWizardStep(1);
      batchInput.focus();
      return;
    }
    if (!rows.length) {
      showMessage("没有待受理的行（已受理行不会重复提交）。请核对表格中的失败行后重试。", false);
      renderBatchResult();
      return;
    }
    if (!assemblerOrder.length) {
      showMessage(needAssemblerMessage);
      showWizardStep(3);
      const firstAssembler = form.querySelector('input[name="assembler"]');
      if (firstAssembler) firstAssembler.focus();
      return;
    }
    if (assemblerOrder.includes("spades")) {
      const kmers = form.spades_kmers.value.trim();
      if (kmers && !window.SubmissionContract.kmerTextValid(kmers)) {
        showMessage(kmerMessage);
        showWizardStep(3);
        form.spades_kmers.setAttribute("aria-invalid", "true");
        form.spades_kmers.focus();
        return;
      }
      form.spades_kmers.removeAttribute("aria-invalid");
    }

    submitting = true;
    client.cancelUploads();
    updateReady();
    start.textContent = "正在提交…";
    showMessage("正在按行上传并受理分析任务…", false);
    let skipped = 0;
    for (const row of validPairs()) {
      if (row.jobId) skipped += 1;
    }

    const batchDefaults = readBatchDefaults();
    const result = await batchRows.admitOrderedRows(rows, {
      ensureIdempotencyKey: (row) => client.newIdempotencyKey(row.key),
      setRowStatus,
      uploadFile: (role, file) => client.uploadFile(role, file),
      buildBody: (row, r1Id, r2Id) =>
        batchRows.buildSubmissionBody(row, {
          defaults: batchDefaults,
          assemblerOrder,
          r1Id,
          r2Id,
          spadesKmers: form.spades_kmers.value,
          spadesCareful: form.spades_careful.checked,
        }),
      postJob: async (row, body) => {
        const data = await api("/api/jobs", {
          method: "POST",
          headers: {
            "Content-Type": "application/x-www-form-urlencoded",
            "Idempotency-Key": row.idempotencyKey,
          },
          body,
        });
        client.forgetSession("r1", row.r1File);
        client.forgetSession("r2", row.r2File);
        return data;
      },
    });

    if (batchRows.opensHistoryAfterAdmit(result)) {
      leavingAfterAdmit = true;
      window.location.assign("/history");
      return;
    }

    renderBatchResult();
    await refreshJobs();
    const skipNote = skipped ? `，跳过 ${skipped} 个已受理行` : "";
    showMessage(
      result.failed
        ? `完成：${result.admitted} 个已受理，${result.failed} 个失败${skipNote}（已受理任务保留在队列中）。`
        : `全部 ${result.admitted} 个样本已受理${skipNote}，按样本编号字典序进入全局排队。`,
      Boolean(result.failed)
    );
    submitting = false;
    start.replaceChildren();
    start.append("运行组装 ");
    const arrow = document.createElement("span");
    arrow.setAttribute("aria-hidden", "true");
    arrow.textContent = "→";
    start.append(arrow);
    updateReady();
  });

  let wizardStep = 1;
  const wizardTabs = [...document.querySelectorAll("[data-wizard-tab]")];
  const wizardPanels = [...document.querySelectorAll("[data-wizard-panel]")];

  function showWizardStep(step) {
    if (step >= 2 && !validPairs().length) {
      showMessage(needPairsMessage);
      return;
    }
    if (step >= 4 && !assemblerOrder.length) {
      showMessage(needAssemblerMessage);
      step = 3;
    }
    wizardStep = step;
    wizardTabs.forEach((tab) => {
      const active = Number(tab.dataset.wizardTab) === step;
      tab.classList.toggle("is-active", active);
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active ? 0 : -1;
    });
    const url = new URL(window.location.href);
    url.searchParams.set("step", String(step));
    window.history.replaceState({}, "", url);
    wizardPanels.forEach((panel) => {
      panel.hidden = Number(panel.dataset.wizardPanel) !== step;
    });
    if (step === 2) renderOverrideTable();
    if (step === 4) updateReviewSummary();
  }

  wizardTabs.forEach((tab) => {
    tab.addEventListener("click", () => showWizardStep(Number(tab.dataset.wizardTab)));
  });
  document.querySelector(".wizard-tabs")?.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
    event.preventDefault();
    const delta = event.key === "ArrowRight" ? 1 : -1;
    showWizardStep(Math.min(4, Math.max(1, wizardStep + delta)));
    const active = document.querySelector(`#wizard-tab-${wizardStep}`);
    if (active) active.focus();
  });
  document.querySelectorAll("[data-wizard-next]").forEach((button) => {
    button.addEventListener("click", () => showWizardStep(Math.min(4, wizardStep + 1)));
  });
  document.querySelectorAll("[data-wizard-prev]").forEach((button) => {
    button.addEventListener("click", () => showWizardStep(Math.max(1, wizardStep - 1)));
  });

  updateReady();
  const requestedStep = Number(new URLSearchParams(window.location.search).get("step"));
  showWizardStep(requestedStep >= 1 && requestedStep <= 4 ? requestedStep : 1);
  refreshJobs();
  window.setInterval(() => {
    refreshJobs();
    refreshLog();
  }, 2500);
})();
