/* Multi-sample pair-row helpers (ordered admit / merge). */
(function (global) {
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
      if (!prior) return row;
      if (prior.jobId) {
        return {
          ...row,
          sampleId: prior.sampleId,
          jobId: prior.jobId,
          idempotencyKey: prior.idempotencyKey,
          status: prior.status,
          message: prior.message,
        };
      }
      return {
        ...row,
        sampleId: prior.sampleId || row.sampleId,
        idempotencyKey: prior.idempotencyKey || row.idempotencyKey,
        status: prior.status || row.status,
        message: prior.message || row.message,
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

  global.BatchRows = {
    compareAsciiLower,
    sortBySampleId,
    rowKey,
    mergePreservingAdmitted,
    submittable,
    admitOrderedRows,
  };
})(window);
