/* Static Pages demos: local chrome only. No API calls. */
(function () {
  const noticeRoot = document.querySelector("[data-notice-root]");
  if (noticeRoot) {
    const toggle = noticeRoot.querySelector(".notice-slip-toggle");
    const sheet = noticeRoot.querySelector(".notice-sheet");
    const items = noticeRoot.querySelector("[data-notice-items]");
    if (items && !items.children.length) {
      const empty = document.createElement("li");
      empty.className = "notice-empty";
      empty.textContent = "没有通知";
      items.append(empty);
    }
    if (toggle && sheet) {
      toggle.addEventListener("click", () => {
        const open = sheet.hidden;
        sheet.hidden = !open;
        toggle.setAttribute("aria-expanded", String(open));
      });
    }
  }

  const wizardTabs = [...document.querySelectorAll("[data-wizard-tab]")];
  const wizardPanels = [...document.querySelectorAll("[data-wizard-panel]")];
  function showWizardStep(step) {
    wizardTabs.forEach((tab) => {
      const active = Number(tab.dataset.wizardTab) === step;
      tab.classList.toggle("is-active", active);
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active ? 0 : -1;
    });
    wizardPanels.forEach((panel) => {
      panel.hidden = Number(panel.dataset.wizardPanel) !== step;
    });
  }
  wizardTabs.forEach((tab) => {
    tab.addEventListener("click", () => showWizardStep(Number(tab.dataset.wizardTab)));
  });
  document.querySelectorAll("[data-wizard-next]").forEach((button) => {
    button.addEventListener("click", () => {
      const panel = button.closest("[data-wizard-panel]");
      const step = panel ? Number(panel.dataset.wizardPanel) : 1;
      showWizardStep(Math.min(4, step + 1));
    });
  });
  document.querySelectorAll("[data-wizard-prev]").forEach((button) => {
    button.addEventListener("click", () => {
      const panel = button.closest("[data-wizard-panel]");
      const step = panel ? Number(panel.dataset.wizardPanel) : 1;
      showWizardStep(Math.max(1, step - 1));
    });
  });

  const jobTabs = [...document.querySelectorAll("[data-job-tab-target]")];
  function showJobTab(name) {
    jobTabs.forEach((tab) => {
      const active = tab.dataset.jobTabTarget === name;
      tab.classList.toggle("is-active", active);
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active ? 0 : -1;
    });
    const results = document.querySelector("#panel-results");
    const details = document.querySelector("#panel-details");
    if (results) results.hidden = name !== "results";
    if (details) details.hidden = name !== "details";
  }
  jobTabs.forEach((tab) => {
    tab.addEventListener("click", () => showJobTab(tab.dataset.jobTabTarget));
  });

  document.querySelectorAll(".stage-fold, .section-fold.is-toggle").forEach((button) => {
    button.addEventListener("click", () => {
      const panelId = button.getAttribute("aria-controls");
      const panel = panelId ? document.getElementById(panelId) : null;
      if (!panel) return;
      const open = button.getAttribute("aria-expanded") !== "true";
      button.setAttribute("aria-expanded", String(open));
      panel.hidden = !open;
      const hint = button.querySelector(".stage-fold-hint");
      if (hint) hint.textContent = open ? "收起" : "展开";
    });
  });
})();
