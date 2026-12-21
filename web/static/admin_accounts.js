(() => {
  document.querySelectorAll("form[data-confirm-action]").forEach((form) => {
    form.addEventListener("submit", async (event) => {
      if (form.dataset.confirmed === "1") return;
      event.preventDefault();
      const label = form.dataset.confirmAction || "确认";
      const accepted = window.confirmAction ? await window.confirmAction(label) : true;
      if (!accepted) return;
      form.dataset.confirmed = "1";
      form.requestSubmit();
    });
  });
})();
