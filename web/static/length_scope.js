(() => {
  const root = document.querySelector("#assembly-comparison");
  if (!root) return;
  root.querySelectorAll('input[name="length-scope"]').forEach((input) => {
    input.addEventListener("change", () => {
      if (!input.checked) return;
      const url = new URL(window.location.href);
      url.searchParams.set("scope", input.value);
      window.history.replaceState({}, "", url);
    });
  });
})();
