/* Multi-sample pair-row helpers (ordered admit / merge). */
(function (global) {
  // Field lists come from the generated 提交契约 (web/submission_contract.py).
  const contract = global.SubmissionContract;
  if (!contract) {
    throw new Error("submission_contract.js must load before batch_rows.js");
  }
  const SAMPLE_OVERRIDE_FIELDS = contract.SAMPLE_PROFILE_FIELDS;
  const SHARED_BATCH_FIELDS = contract.BATCH_FIELDS;

  function emptyOverrides() {
    const out = {};
    for (const name of SAMPLE_OVERRIDE_FIELDS) out[name] = "";
    return out;
  }

  function ensureOverrides(row) {
    if (!row.overrides || typeof row.overrides !== "object") {
      row.overrides = emptyOverrides();
    } else {
      for (const name of SAMPLE_OVERRIDE_FIELDS) {
        if (typeof row.overrides[name] !== "string") row.overrides[name] = "";
      }
    }
    return row.overrides;
  }

  /**
   * Merge 本批默认 with 行覆盖. Blank override inherits default; blank does not clear.
   * Shared batch fields are taken only from defaults.
   */
  function mergeInheritedProfile(defaults, overrides) {
    const srcDefaults = defaults || {};
    const srcOverrides = overrides || {};
    const out = {};
    for (const name of SAMPLE_OVERRIDE_FIELDS) {
      const over = String(srcOverrides[name] || "").trim();
      const base = String(srcDefaults[name] || "").trim();
      const value = over || base;
      if (value) out[name] = value;
    }
    for (const name of SHARED_BATCH_FIELDS) {
      const value = String(srcDefaults[name] || "").trim();
      if (value) out[name] = value;
    }
    return out;
  }

  /**
   * Form body for one row's POST /api/jobs. Pure: everything comes from `ctx`
   * ({defaults, assemblerOrder, r1Id, r2Id, spadesKmers, spadesCareful}).
   */
  function buildSubmissionBody(row, ctx) {
    const body = new URLSearchParams();
    body.set("sample", row.sampleId);
    const profile = mergeInheritedProfile(ctx.defaults, ensureOverrides(row));
    for (const [name, value] of Object.entries(profile)) {
      body.set(name, value);
    }
    const order = ctx.assemblerOrder || [];
    body.set("assembler_order", JSON.stringify(order));
    for (const name of order) body.append("assembler", name);
    body.set("r1_session", ctx.r1Id);
    body.set("r2_session", ctx.r2Id);
    if (order.includes("spades")) {
      const kmers = String(ctx.spadesKmers || "").trim();
      if (kmers) body.set("spades_kmers", kmers);
      if (ctx.spadesCareful) body.set("spades_careful", "on");
    }
    return body;
  }

  function compareAsciiLower(left, right) {
    const a = String(left || "").toLowerCase();
    const b = String(right || "").toLowerCase();
    if (a < b) return -1;
    if (a > b) return 1;
    return 0;
  }

  function sortBySampleId(rows) {
    rows.sort((left, right) => {
      const bySample = compareAsciiLower(left.sampleId, right.sampleId);
      return bySample || compareAsciiLower(left.r1Name, right.r1Name);
    });
    return rows;
  }

  function rowKey(row) {
    return `${row.stem}::${row.r1Name}::${row.r2Name}`;
  }

  function mergePreservingAdmitted(previousRows, nextRows) {
    const previous = new Map((previousRows || []).map((row) => [rowKey(row), row]));
    return nextRows.map((row) => {
      const prior = previous.get(rowKey(row));
      if (!prior) {
        ensureOverrides(row);
        return row;
      }
      if (prior.jobId) {
        return {
          ...row,
          sampleId: prior.sampleId,
          jobId: prior.jobId,
          idempotencyKey: prior.idempotencyKey,
          status: prior.status,
          message: prior.message,
          overrides: { ...emptyOverrides(), ...(prior.overrides || {}) },
        };
      }
      return {
        ...row,
        sampleId: prior.sampleId || row.sampleId,
        idempotencyKey: prior.idempotencyKey || row.idempotencyKey,
        status: prior.status || row.status,
        message: prior.message || row.message,
        overrides: { ...emptyOverrides(), ...(prior.overrides || {}) },
      };
    });
  }

  function submittable(rows, sampleIdValid) {
    return (rows || []).filter(
      (row) => !row.jobId && sampleIdValid(row.sampleId) && row.r1File && row.r2File
    );
  }

  /**
   * Ordered 任务受理 for submittable rows (upload R1/R2 then POST /api/jobs).
   * Caller supplies I/O adapters; this module owns order, skip-admitted, and counts.
   */
  async function admitOrderedRows(rows, hooks) {
    const ensureIdempotencyKey = hooks.ensureIdempotencyKey;
    const setRowStatus = hooks.setRowStatus;
    const uploadFile = hooks.uploadFile;
    const buildBody = hooks.buildBody;
    const postJob = hooks.postJob;
    let admitted = 0;
    let failed = 0;
    for (const row of rows) {
      if (!row.idempotencyKey) row.idempotencyKey = ensureIdempotencyKey(row);
      setRowStatus(row, "uploading", "上传中…");
      try {
        const r1Id = await uploadFile("r1", row.r1File);
        setRowStatus(row, "uploading", "R1 完成，上传 R2…");
        const r2Id = await uploadFile("r2", row.r2File);
        setRowStatus(row, "uploading", "正在受理…");
        const data = await postJob(row, buildBody(row, r1Id, r2Id));
        row.jobId = data.job.id;
        const note = data.admission === "deferred" ? "已受理（延后准入）" : "已受理";
        setRowStatus(row, "admitted", note);
        admitted += 1;
      } catch (error) {
        if (error && error.aborted) {
          return { admitted, failed, aborted: true };
        }
        failed += 1;
        setRowStatus(row, "failed", (error && error.message) || "失败");
      }
    }
    return { admitted, failed, aborted: false };
  }

  function opensHistoryAfterAdmit(result) {
    return Boolean(result && !result.aborted && result.failed === 0 && result.admitted > 0);
  }

  global.BatchRows = {
    SAMPLE_OVERRIDE_FIELDS,
    SHARED_BATCH_FIELDS,
    emptyOverrides,
    ensureOverrides,
    mergeInheritedProfile,
    buildSubmissionBody,
    compareAsciiLower,
    sortBySampleId,
    rowKey,
    mergePreservingAdmitted,
    submittable,
    admitOrderedRows,
    opensHistoryAfterAdmit,
  };
})(window);
