(() => {
  const form = document.querySelector("#job-form");
  if (!form) return;
  const pairing = window.FastqPairing;
  const batchRows = window.BatchRows;
  if (!pairing || !batchRows) {
    console.error("fastq_pairing.js or batch_rows.js failed to load");
    return;
  }
  if (!window.JOB_STATUS_LABELS || !window.FINISHED_JOB_STATUSES) {
    console.error("job_status.js failed to load");
    return;
  }

  const csrf = document.querySelector('meta[name="csrf-token"]').content;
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
  let uploadGeneration = 0;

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

  function rotr(value, bits) {
    return ((value >>> bits) | (value << (32 - bits))) >>> 0;
  }

  function Sha256() {
    this.h = new Uint32Array([
      0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
      0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
    ]);
    this.k = new Uint32Array([
      0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
      0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
      0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
      0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
      0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
      0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
      0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
      0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
    ]);
    this.block = new Uint8Array(64);
    this.blockLength = 0;
    this.bytes = 0;
  }

  Sha256.prototype.compress = function compress(block) {
    const w = new Uint32Array(64);
    for (let i = 0; i < 16; i += 1) {
      const j = i * 4;
      w[i] = ((block[j] << 24) | (block[j + 1] << 16) | (block[j + 2] << 8) | block[j + 3]) >>> 0;
    }
    for (let i = 16; i < 64; i += 1) {
      const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let a = this.h[0];
    let b = this.h[1];
    let c = this.h[2];
    let d = this.h[3];
    let e = this.h[4];
    let f = this.h[5];
    let g = this.h[6];
    let h = this.h[7];
    for (let i = 0; i < 64; i += 1) {
      const s1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      const ch = ((e & f) ^ (~e & g)) >>> 0;
      const temp1 = (h + s1 + ch + this.k[i] + w[i]) >>> 0;
      const s0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      const maj = ((a & b) ^ (a & c) ^ (b & c)) >>> 0;
      const temp2 = (s0 + maj) >>> 0;
      h = g;
      g = f;
      f = e;
      e = (d + temp1) >>> 0;
      d = c;
      c = b;
      b = a;
      a = (temp1 + temp2) >>> 0;
    }
    this.h[0] = (this.h[0] + a) >>> 0;
    this.h[1] = (this.h[1] + b) >>> 0;
    this.h[2] = (this.h[2] + c) >>> 0;
    this.h[3] = (this.h[3] + d) >>> 0;
    this.h[4] = (this.h[4] + e) >>> 0;
    this.h[5] = (this.h[5] + f) >>> 0;
    this.h[6] = (this.h[6] + g) >>> 0;
    this.h[7] = (this.h[7] + h) >>> 0;
  };

  Sha256.prototype.update = function update(data) {
    let offset = 0;
    while (offset < data.length) {
      const take = Math.min(64 - this.blockLength, data.length - offset);
      this.block.set(data.subarray(offset, offset + take), this.blockLength);
      this.blockLength += take;
      offset += take;
      if (this.blockLength === 64) {
        this.compress(this.block);
        this.bytes += 64;
        this.blockLength = 0;
      }
    }
  };

  Sha256.prototype.hex = function hex() {
    const totalBits = (this.bytes + this.blockLength) * 8;
    const padded = new Uint8Array(this.blockLength < 56 ? 64 : 128);
    padded.set(this.block.subarray(0, this.blockLength));
    padded[this.blockLength] = 0x80;
    const view = new DataView(padded.buffer);
    view.setUint32(padded.length - 8, Math.floor(totalBits / 0x100000000));
    view.setUint32(padded.length - 4, totalBits >>> 0);
    this.compress(padded.subarray(0, 64));
    if (padded.length === 128) this.compress(padded.subarray(64));
    return Array.from(this.h, (word) => word.toString(16).padStart(8, "0")).join("");
  };

  function storageKey(role, file) {
    return `genome-assembly-upload:${role}:${file.name}:${file.size}:${file.lastModified}`;
  }

  function newIdempotencyKey(seed) {
    if (typeof crypto !== "undefined" && crypto.randomUUID) return crypto.randomUUID();
    return `idem-${Date.now()}-${seed}`;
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

  function updateReady() {
    const ready = validPairs().length > 0 && assemblerOrder.length > 0;
    const pending = submittablePairs().length;
    start.disabled = submitting || !ready || pending === 0;
    if (!ready) {
      start.title = validPairs().length ? needAssemblerMessage : needPairsMessage;
    } else if (pending === 0) {
      start.title = "本批行均已受理；失败行可直接重试提交（不更换幂等键）。";
    } else {
      start.title = "";
    }
  }

  async function postJson(url, body) {
    return api(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  }

  async function api(url, options = {}) {
    const response = await fetch(url, {
      credentials: "same-origin",
      ...options,
      headers: { "X-CSRF-Token": csrf, ...(options.headers || {}) },
    });
    if (response.status === 401) {
      window.location.assign("/login");
      throw new Error("登录状态已失效，请重新登录。");
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.error || data.message || `请求失败（HTTP ${response.status}）。`);
    }
    return data;
  }

  function putChunk(uploadId, index, bytes, generation, onProgress) {
    return new Promise((resolve, reject) => {
      const request = new XMLHttpRequest();
      request.open("PUT", `/api/uploads/${encodeURIComponent(uploadId)}/chunks/${index}`);
      request.withCredentials = true;
      request.setRequestHeader("X-CSRF-Token", csrf);
      request.setRequestHeader("Content-Type", "application/octet-stream");
      request.upload.addEventListener("progress", (event) => {
        if (generation === uploadGeneration) onProgress(event.loaded || 0);
      });
      request.addEventListener("load", () => {
        if (generation !== uploadGeneration) {
          reject(Object.assign(new Error("aborted"), { aborted: true }));
          return;
        }
        if (request.status === 401) {
          window.location.assign("/login");
          reject(new Error("登录状态已失效，请重新登录。"));
          return;
        }
        let data = {};
        try {
          data = JSON.parse(request.responseText);
        } catch (_error) {
          data = {};
        }
        if (request.status < 200 || request.status >= 300) {
          reject(new Error(data.error || `分片上传失败（HTTP ${request.status}）。`));
          return;
        }
        resolve(data);
      });
      request.addEventListener("error", () => reject(new Error("网络中断，请重试上传。")));
      request.addEventListener("abort", () => reject(Object.assign(new Error("aborted"), { aborted: true })));
      request.send(bytes);
    });
  }

  async function ensureSession(role, file) {
    const key = storageKey(role, file);
    const existing = sessionStorage.getItem(key);
    if (existing) {
      const response = await fetch(`/api/uploads/${encodeURIComponent(existing)}`, { credentials: "same-origin" });
      if (response.status === 401) {
        window.location.assign("/login");
        throw new Error("登录状态已失效，请重新登录。");
      }
      if (response.ok) {
        const data = await response.json();
        const upload = data.upload;
        if (upload && upload.filename === file.name && upload.size === file.size && upload.status !== "consumed") {
          return upload;
        }
      }
      sessionStorage.removeItem(key);
    }
    const created = await api("/api/uploads", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ filename: file.name, size: file.size, role }),
    });
    sessionStorage.setItem(key, created.upload.id);
    return created.upload;
  }

  async function uploadFile(role, file, onProgress) {
    const generation = uploadGeneration;
    const upload = await ensureSession(role, file);
    if (generation !== uploadGeneration) throw Object.assign(new Error("aborted"), { aborted: true });
    if (upload.status === "completed") return upload.id;
    const received = new Set(upload.received || []);
    const chunkSize = upload.chunk_size;
    const hasher = new Sha256();
    for (let index = 0; index < upload.chunk_count; index += 1) {
      if (generation !== uploadGeneration) throw Object.assign(new Error("aborted"), { aborted: true });
      const startByte = index * chunkSize;
      const endByte = Math.min(file.size, startByte + chunkSize);
      const bytes = new Uint8Array(await file.slice(startByte, endByte).arrayBuffer());
      hasher.update(bytes);
      if (received.has(index)) {
        onProgress(endByte);
        continue;
      }
      await putChunk(upload.id, index, bytes, generation, (loaded) => onProgress(startByte + loaded));
    }
    const completed = await api(`/api/uploads/${encodeURIComponent(upload.id)}/complete`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sha256: hasher.hex() }),
    });
    return completed.upload.id;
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
      input.addEventListener("input", () => {
        row.sampleId = input.value.trim();
        input.classList.toggle("is-invalid", !pairing.sampleIdValid(row.sampleId));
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
      input.classList.toggle("is-invalid", !pairing.sampleIdValid(row.sampleId));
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
      showMessage("只接受 .fastq、.fq、.fastq.gz 或 .fq.gz。");
      return;
    }
    const byName = new Map();
    for (const file of files) byName.set(file.name, file);
    showMessage("正在做配对推断…", false);
    let inferred;
    try {
      inferred = await pairing.inferPairs([...byName.keys()], postJson);
    } catch (error) {
      showMessage(error.message || "配对推断失败。");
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
      idempotencyKey: newIdempotencyKey(`${pair.stem}-${index}`),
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
    if (!response.ok) return;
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

  window.addEventListener("beforeunload", (event) => {
    if (!submitting) return;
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
      return;
    }
    if (!rows.length) {
      showMessage("没有待受理的行（已受理行不会重复提交）。", false);
      renderBatchResult();
      return;
    }
    if (!assemblerOrder.length) {
      showMessage(needAssemblerMessage);
      return;
    }
    if (assemblerOrder.includes("spades")) {
      const kmers = form.spades_kmers.value.trim();
      if (kmers && !/^[1-9]\d*(,[1-9]\d*)*$/.test(kmers)) {
        showMessage(kmerMessage);
        return;
      }
      if (kmers && kmers.split(",").some((part) => Number(part) > 127 || Number(part) % 2 === 0)) {
        showMessage(kmerMessage);
        return;
      }
    }

    submitting = true;
    uploadGeneration += 1;
    updateReady();
    showMessage("正在按行上传并受理分析任务…", false);
    let skipped = 0;
    for (const row of validPairs()) {
      if (row.jobId) skipped += 1;
    }

    const batchDefaults = readBatchDefaults();
    const result = await batchRows.admitOrderedRows(rows, {
      ensureIdempotencyKey: (row) => newIdempotencyKey(row.key),
      setRowStatus,
      uploadFile: (role, file) => uploadFile(role, file, () => {}),
      buildBody: (row, r1Id, r2Id) => {
        const body = new URLSearchParams();
        body.set("sample", row.sampleId);
        const profile = batchRows.mergeInheritedProfile(
          batchDefaults,
          batchRows.ensureOverrides(row)
        );
        for (const [name, value] of Object.entries(profile)) {
          body.set(name, value);
        }
        body.set("assembler_order", JSON.stringify(assemblerOrder));
        for (const name of assemblerOrder) body.append("assembler", name);
        body.set("r1_session", r1Id);
        body.set("r2_session", r2Id);
        if (assemblerOrder.includes("spades")) {
          const kmers = form.spades_kmers.value.trim();
          if (kmers) body.set("spades_kmers", kmers);
          if (form.spades_careful.checked) body.set("spades_careful", "on");
        }
        return body;
      },
      postJob: async (row, body) => {
        const data = await api("/api/jobs", {
          method: "POST",
          headers: {
            "Content-Type": "application/x-www-form-urlencoded",
            "Idempotency-Key": row.idempotencyKey,
          },
          body,
        });
        sessionStorage.removeItem(storageKey("r1", row.r1File));
        sessionStorage.removeItem(storageKey("r2", row.r2File));
        return data;
      },
    });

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
    });
    wizardPanels.forEach((panel) => {
      panel.hidden = Number(panel.dataset.wizardPanel) !== step;
    });
    if (step === 2) renderOverrideTable();
    if (step === 4) updateReviewSummary();
  }

  wizardTabs.forEach((tab) => {
    tab.addEventListener("click", () => showWizardStep(Number(tab.dataset.wizardTab)));
  });
  document.querySelectorAll("[data-wizard-next]").forEach((button) => {
    button.addEventListener("click", () => showWizardStep(Math.min(4, wizardStep + 1)));
  });
  document.querySelectorAll("[data-wizard-prev]").forEach((button) => {
    button.addEventListener("click", () => showWizardStep(Math.max(1, wizardStep - 1)));
  });

  updateReady();
  showWizardStep(1);
  refreshJobs();
  window.setInterval(() => {
    refreshJobs();
    refreshLog();
  }, 2500);
})();
