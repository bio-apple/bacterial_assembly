(() => {
  const instruments = document.querySelectorAll("[data-host-meters]");
  if (!instruments.length) return;

  function level(percent) {
    if (percent >= 90) return "is-danger";
    if (percent >= 75) return "is-warn";
    return "";
  }

  function paint(host) {
    for (const instrument of instruments) {
      for (const meter of instrument.querySelectorAll("[data-meter]")) {
        const metric = host[meter.dataset.meter];
        const percent = meter.querySelector("[data-percent]");
        const detail = meter.querySelector("[data-detail]");
        const bar = meter.querySelector("progress");
        if (bar) bar.classList.remove("is-warn", "is-danger");
        if (!metric || !metric.ok) {
          percent.textContent = "—";
          detail.textContent = "无法读取";
          if (bar) {
            bar.value = 0;
            bar.setAttribute("aria-disabled", "true");
          }
          continue;
        }
        percent.textContent = `${metric.percent}%`;
        if (bar) {
          bar.value = metric.percent;
          bar.removeAttribute("aria-disabled");
          const tone = level(metric.percent);
          if (tone) bar.classList.add(tone);
        }
        if (meter.dataset.meter === "cpu") {
          detail.textContent = `${metric.cores} 个逻辑 CPU`;
        } else if (meter.dataset.meter === "disk") {
          detail.textContent = `${metric.used} / ${metric.total} · ${metric.path}`;
        } else {
          detail.textContent = `${metric.used} / ${metric.total}`;
        }
      }
    }
  }

  async function refresh() {
    const response = await fetch("/api/host", { credentials: "same-origin" });
    if (response.status === 401) {
      window.location.assign("/login");
      return;
    }
    if (!response.ok) {
      for (const instrument of instruments) {
        for (const meter of instrument.querySelectorAll("[data-meter]")) {
          const detail = meter.querySelector("[data-detail]");
          if (detail) detail.textContent = "无法读取。请稍后刷新。";
        }
      }
      return;
    }
    const data = await response.json();
    if (data.host) paint(data.host);
  }

  window.setInterval(refresh, 8000);
})();

(() => {
  const rack = document.querySelector(".deploy-tickets");
  if (!rack) return;
  rack.addEventListener("click", async (event) => {
    const button = event.target.closest(".deploy-copy");
    if (!button) return;
    const text = button.dataset.copy || "";
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      button.classList.add("is-copied");
      button.textContent = "已复制";
      window.setTimeout(() => {
        button.classList.remove("is-copied");
        button.textContent = "复制";
      }, 1400);
    } catch (_) {
      button.textContent = "复制失败。请手动选择路径复制。";
      window.setTimeout(() => {
        button.textContent = "复制";
      }, 1400);
    }
  });
})();

(() => {
  const form = document.querySelector("[data-restart-services-form]");
  const trigger = form?.querySelector("[data-restart-services-trigger]");
  if (!form || !trigger) return;

  trigger.addEventListener("click", async () => {
    if (trigger.disabled) return;
    trigger.disabled = true;
    try {
      const accepted = await window.confirmAction?.("重启服务");
      if (accepted) form.requestSubmit();
    } finally {
      trigger.disabled = false;
    }
  });
})();
