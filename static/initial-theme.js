(() => {
  const system = window.matchMedia("(prefers-color-scheme: dark)");
  let theme;
  try { theme = localStorage.getItem("ef_theme"); } catch {}
  const dark = theme === "dark" || (theme !== "light" && system.matches);
  const resolved = dark ? "dark" : "light";
  document.documentElement.dataset.theme = resolved;
  document.documentElement.style.colorScheme = resolved;
})();
