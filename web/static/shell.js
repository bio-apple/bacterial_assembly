(function () {
  function refreshLucideIcons() {
    if (!window.lucide || typeof window.lucide.createIcons !== "function") return;
    try {
      window.lucide.createIcons();
    } catch (_) {
      /* Icon failure must not break navigation. */
    }
  }

  window.refreshLucideIcons = refreshLucideIcons;
  refreshLucideIcons();

  const toggle = document.querySelector("#sidebar-toggle");
  const sidebar = document.querySelector("#app-sidebar");
  const backdrop = document.querySelector("#sidebar-backdrop");
  if (toggle && sidebar) {
    function setOpen(open) {
      document.body.classList.toggle("sidebar-open", open);
      toggle.setAttribute("aria-expanded", String(open));
      if (backdrop) backdrop.hidden = !open;
    }

    toggle.addEventListener("click", () => {
      setOpen(!document.body.classList.contains("sidebar-open"));
    });
    if (backdrop) {
      backdrop.addEventListener("click", () => setOpen(false));
    }
    window.addEventListener("keydown", (event) => {
      if (event.key === "Escape") setOpen(false);
    });
  }

  const modulesGroup = document.querySelector("[data-sidebar-modules]");
  const modulesToggle = document.querySelector("#sidebar-modules-toggle");
  const modulesPanel = document.querySelector("#sidebar-modules-panel");
  if (modulesGroup && modulesToggle && modulesPanel) {
    const storageKey = "sidebar-modules-open";
    const forceOpen = modulesGroup.dataset.forceOpen === "1";

    function setModulesOpen(open) {
      modulesGroup.classList.toggle("is-collapsed", !open);
      modulesToggle.setAttribute("aria-expanded", String(open));
      modulesPanel.hidden = !open;
      try {
        window.localStorage.setItem(storageKey, open ? "1" : "0");
      } catch (_) {
        /* ignore quota / private mode */
      }
    }

    let open = true;
    if (!forceOpen) {
      try {
        const saved = window.localStorage.getItem(storageKey);
        if (saved === "0") open = false;
        if (saved === "1") open = true;
      } catch (_) {
        open = true;
      }
    }
    setModulesOpen(open);

    modulesToggle.addEventListener("click", () => {
      const expanded = modulesToggle.getAttribute("aria-expanded") === "true";
      setModulesOpen(!expanded);
    });
  }

  // Tooltips: Esc dismisses the open one (WCAG 1.4.13); leaving or refocusing re-arms it.
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    for (const tip of document.querySelectorAll(".tip")) {
      if (tip.matches(":hover, :focus-within")) tip.classList.add("is-dismissed");
    }
  });
  for (const type of ["mouseleave", "focusout"]) {
    document.addEventListener(
      type,
      (event) => {
        const tip = event.target instanceof Element ? event.target.closest(".tip") : null;
        if (tip) tip.classList.remove("is-dismissed");
      },
      true,
    );
  }
})();
