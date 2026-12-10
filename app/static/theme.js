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
    const control = document.querySelector(".theme-control");
    if (!control) return;
    const buttons = control.querySelectorAll("[data-theme-choice]");

    function selectTheme(theme) {
      root.dataset.theme = theme;
      for (const button of buttons) {
        button.setAttribute("aria-pressed", String(button.dataset.themeChoice === theme));
      }
    }

    selectTheme(root.dataset.theme || "dark");
    control.hidden = false;
    for (const button of buttons) {
      button.addEventListener("click", () => {
        const theme = button.dataset.themeChoice;
        selectTheme(theme);
        try {
          localStorage.setItem(key, theme);
        } catch {
          // Переключение сохраняется на текущей странице, даже без хранилища.
        }
      });
    }
  });
})();
