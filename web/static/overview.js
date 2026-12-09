(() => {
  const instrument = document.querySelector("#host-instrument");
  if (!instrument) return;

  function paint(host) {
    for (const meter of instrument.querySelectorAll("[data-meter]")) {
      const metric = host[meter.dataset.meter];
      const percent = meter.querySelector("[data-percent]");
      const detail = meter.querySelector("[data-detail]");
      const track = meter.querySelector(".host-track");
      const bar = meter.querySelector(".host-track i");
      if (!metric || !metric.ok) {
        percent.textContent = "—";
        detail.textContent = "无法读取";
        bar.style.setProperty("--fill", "0%");
        if (track) {
          track.setAttribute("aria-valuenow", "0");
          track.setAttribute("aria-disabled", "true");
        }
        continue;
      }
      percent.textContent = `${metric.percent}%`;
      bar.style.setProperty("--fill", `${metric.percent}%`);
      if (track) {
        track.setAttribute("aria-valuenow", String(metric.percent));
        track.removeAttribute("aria-disabled");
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

  async function refresh() {
    const response = await fetch("/api/host", { credentials: "same-origin" });
    if (response.status === 401) {
      window.location.assign("/login");
      return;
    }
    if (!response.ok) return;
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
      button.textContent = "复制失败";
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
