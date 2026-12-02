(() => {
  const sampleToggle = document.querySelector("#sample-data-toggle");
  if (!sampleToggle) return;
  sampleToggle.addEventListener("click", () => {
    const panel = document.querySelector("#sample-data-panel");
    if (!panel) return;
    const open = panel.hidden;
    panel.hidden = !open;
    sampleToggle.setAttribute("aria-expanded", String(open));
    const hint = sampleToggle.querySelector(".stage-fold-hint");
    if (hint) hint.textContent = open ? "收起" : "展开";
  });
})();
