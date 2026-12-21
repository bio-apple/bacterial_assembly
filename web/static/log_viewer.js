window.createLogViewer = function createLogViewer(log, options) {
  const getJobId = options.getJobId;
  const onUnauthorized = options.onUnauthorized || null;
  let logOffset = 0;
  let stick = true;

  const toolbar = log && log.parentElement
    ? log.parentElement.querySelector("[data-log-toolbar]")
    : null;
  const followToggle = toolbar ? toolbar.querySelector("[data-log-follow]") : null;
  const copyButton = toolbar ? toolbar.querySelector("[data-log-copy]") : null;
  const downloadLink = toolbar ? toolbar.querySelector("[data-log-download]") : null;
  const statusNode = toolbar ? toolbar.querySelector("[data-log-status]") : null;

  function setLogStatus(text) {
    if (!statusNode) return;
    statusNode.hidden = !text;
    statusNode.textContent = text || "";
  }

  // 下载完整运行日志，与日志面板读取的是同一个文件。没有任务编号时不显示。
  function syncDownloadLink() {
    if (!downloadLink) return;
    const jobId = getJobId();
    if (!jobId) {
      downloadLink.hidden = true;
      downloadLink.removeAttribute("href");
      return;
    }
    downloadLink.href = `/api/jobs/${encodeURIComponent(jobId)}/log/download`;
    downloadLink.hidden = false;
  }

  syncDownloadLink();

  if (followToggle) {
    followToggle.checked = true;
    followToggle.addEventListener("change", () => {
      stick = followToggle.checked;
      if (stick && log) log.scrollTop = log.scrollHeight;
    });
  }

  if (log) {
    log.addEventListener("scroll", () => {
      const nearBottom = log.scrollHeight - log.scrollTop - log.clientHeight <= 12;
      stick = nearBottom;
      if (followToggle) followToggle.checked = nearBottom;
    });
  }

  if (copyButton && log) {
    copyButton.addEventListener("click", async () => {
      const text = log.textContent || "";
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(text);
        } else {
          const area = document.createElement("textarea");
          area.value = text;
          document.body.appendChild(area);
          area.select();
          document.execCommand("copy");
          area.remove();
        }
        copyButton.textContent = "已复制";
        setTimeout(() => {
          copyButton.textContent = "复制日志";
        }, 1200);
      } catch (error) {
        copyButton.textContent = "复制失败。请手动选择日志后复制。";
        setTimeout(() => {
          copyButton.textContent = "复制日志";
        }, 1200);
      }
    });
  }

  async function refresh() {
    syncDownloadLink();
    const jobId = getJobId();
    if (!log || !jobId) return;
    try {
      const response = await fetch(
        `/api/jobs/${encodeURIComponent(jobId)}/log?offset=${logOffset}`,
        { credentials: "same-origin" }
      );
      if (response.status === 401) {
        if (onUnauthorized) onUnauthorized();
        return;
      }
      if (!response.ok) {
        setLogStatus("日志没有取到。请稍后重试。");
        return;
      }
      const data = await response.json();
      setLogStatus("");
      if (data.offset < logOffset) {
        log.textContent = "";
        logOffset = 0;
      }
      if (!data.text) return;
      const follow = stick;
      log.textContent += data.text;
      logOffset = data.offset;
      if (follow) log.scrollTop = log.scrollHeight;
    } catch (_error) {
      setLogStatus("日志没有取到。请稍后重试。");
    }
  }

  function reset() {
    logOffset = 0;
    stick = true;
    if (followToggle) followToggle.checked = true;
    if (log) log.textContent = "";
    syncDownloadLink();
  }

  return { refresh, reset };
};
