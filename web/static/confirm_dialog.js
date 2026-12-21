(() => {
  const dialog = document.querySelector("#confirm-dialog");
  if (!dialog) return;

  const title = dialog.querySelector("#confirm-dialog-title");
  const copy = dialog.querySelector("#confirm-dialog-copy");
  const accept = dialog.querySelector("#confirm-dialog-accept");

  window.confirmAction = function confirmAction(actionLabel) {
    const label = actionLabel || "取消任务";
    if (typeof dialog.showModal !== "function") return Promise.resolve(true);
    if (dialog.open) return Promise.resolve(false);
    title.textContent = label;
    accept.textContent = label;
    accept.className = label === "重新分析" ? "button button-primary" : "button button-cancel";
    copy.textContent = label === "删除任务"
      ? "确认后将删除这条任务。结果、日志和记录都会去掉，不能恢复。"
      : label === "删除账号"
        ? "确认后将删除这个账号及其样本、测序数据、任务和文件。此操作不能恢复。"
        : label === "禁用账号"
          ? "确认后该账号将无法登录。既有任务归属仍保留。"
          : label === "启用账号"
            ? "确认后该账号可以重新登录。"
            : `确认后将${label}。`;
    return new Promise((resolve) => {
      const finish = () => {
        dialog.removeEventListener("close", finish);
        resolve(dialog.returnValue === "confirm");
      };
      dialog.addEventListener("close", finish);
      dialog.showModal();
    });
  };
})();
