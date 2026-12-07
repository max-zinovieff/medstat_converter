(() => {
  const key = "lo_2_kremlin_medstat.theme";
  const root = document.documentElement;

  // Восстанавливаем тему до загрузки стилей, чтобы страница сразу отрисовалась в ней.
  try {
    const savedTheme = localStorage.getItem(key);
    if (savedTheme === "light" || savedTheme === "dark") {
      root.dataset.theme = savedTheme;
    }
  } catch {
    // Если хранилище заблокировано, CSS применит тему по умолчанию.
  }

  document.addEventListener("DOMContentLoaded", () => {
    const select = document.getElementById("theme");
    select.value = root.dataset.theme || "dark";
    select.closest("label").hidden = false;
    select.addEventListener("change", () => {
      root.dataset.theme = select.value;
      try {
        localStorage.setItem(key, select.value);
      } catch {
        // Переключение сохраняется на текущей странице, даже без хранилища.
      }
    });
  });
})();
