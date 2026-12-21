/* 批量操作 for the 任务列表: sequential 重新分析 / 任务取消 over the per-job APIs. */
(function (global) {
  const ACTIONS = {
    rerun: { flag: "canRerun", label: "重新分析", progress: "顺序重新分析" },
    cancel: { flag: "canCancel", label: "取消", progress: "逐条取消" },
  };

  // items: [{ id, checked, canRerun, canCancel }] in list order (top to bottom).
  function selectionSummary(items) {
    const checked = items.filter((item) => item.checked);
    return {
      selected: checked.length,
      rerun: checked.filter((item) => item.canRerun).length,
      cancel: checked.filter((item) => item.canCancel).length,
    };
  }

  // Ids a button acts on: checked rows for which this action is available.
  function eligibleIds(items, action) {
    const flag = ACTIONS[action].flag;
    return items.filter((item) => item.checked && item[flag]).map((item) => item.id);
  }

  function errorText(payload, fallback) {
    return (payload && (payload.error || payload.message)) || fallback;
  }

  const shortId = (id) => String(id).slice(0, 8);

  function callFetch(deps, url, init) {
    // Native fetch throws Illegal invocation when called as deps.fetchImpl(...).
    const fetchImpl = deps.fetchImpl;
    return fetchImpl(url, init);
  }

  async function waitTerminal(jobId, deps, onTick) {
    const terminal = new Set(deps.terminalStatuses);
    for (;;) {
      const response = await callFetch(deps, `/api/jobs/${encodeURIComponent(jobId)}`, {
        credentials: "same-origin",
        headers: { Accept: "application/json" },
      });
      if (response.status === 401) return null;
      const payload = await response.json().catch(() => ({}));
      const status = payload.job && payload.job.status;
      if (onTick) onTick((payload.job && payload.job.status_label) || status || "");
      if (terminal.has(status)) return status;
      await deps.sleep(deps.pollMs === undefined ? 2500 : deps.pollMs);
    }
  }

  function post(deps, id, verb) {
    return callFetch(deps, `/api/jobs/${encodeURIComponent(id)}/${verb}`, {
      method: "POST",
      credentials: "same-origin",
      headers: { "X-CSRF-Token": deps.csrf || "", Accept: "application/json" },
    });
  }

  // One id at a time; a failure never stops the ones after it.
  // deps: { fetchImpl, csrf, sleep, terminalStatuses, pollMs?, onProgress? }
  // -> { succeeded, failures: [{ id, message }], unauthorized }
  async function run(action, ids, deps) {
    const spec = ACTIONS[action];
    const say = deps.onProgress || (() => {});
    const total = ids.length;
    const result = { succeeded: 0, failures: [], unauthorized: false };
    for (let index = 0; index < total; index += 1) {
      const id = ids[index];
      const prefix = `${spec.progress} ${index + 1}/${total}`;
      try {
        say(`${prefix}：${action === "rerun" ? "正在创建…" : "正在取消…"}`);
        const response = await post(deps, id, action);
        if (response.status === 401) {
          result.unauthorized = true;
          return result;
        }
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) {
          result.failures.push({
            id,
            message: errorText(payload, action === "rerun" ? "不能重新分析。请刷新列表后重试。" : "不能取消。请刷新列表后重试。"),
          });
          continue;
        }
        if (action === "rerun") {
          const newId = payload.job && payload.job.id;
          if (!newId) {
            result.failures.push({ id, message: "没有返回新任务。" });
            continue;
          }
          say(`${prefix}：等待 ${shortId(newId)} 结束…`);
          const finalStatus = await waitTerminal(newId, deps, (label) => {
            say(`${prefix}：${shortId(newId)} ${label || "排队中"}…`);
          });
          if (finalStatus === null) {
            result.unauthorized = true;
            return result;
          }
        }
        result.succeeded += 1;
      } catch (error) {
        result.failures.push({ id, message: "网络错误，请稍后再试。" });
      }
    }
    return result;
  }

  function summarize(action, result) {
    const label = ACTIONS[action].label;
    const head = `${label}：成功 ${result.succeeded} 条，失败 ${result.failures.length} 条。`;
    if (!result.failures.length) return head;
    const detail = result.failures.map((item) => `${shortId(item.id)}：${item.message}`);
    return `${head}${detail.join(" ")}`;
  }

  global.HistoryBatch = { ACTIONS, selectionSummary, eligibleIds, run, summarize };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = global.HistoryBatch;
  }
})(typeof window !== "undefined" ? window : globalThis);
