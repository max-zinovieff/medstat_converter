const form = document.querySelector("#convert-form");
const bar = form.querySelector("progress");
const status = form.querySelector("#progress [role=status]");
let polling;

form.addEventListener("htmx:configRequest", ({ detail }) => {
  // getRandomValues работает и при открытии сайта по HTTP в локальной сети.
  detail.headers["X-Conversion-Progress"] = Array.from(
    crypto.getRandomValues(new Uint8Array(16)),
    byte => byte.toString(16).padStart(2, "0"),
  ).join("");
});

form.addEventListener("htmx:beforeSend", ({ detail }) => {
  const token = detail.requestConfig.headers["X-Conversion-Progress"];
  const url = form.dataset.progressUrl.replace("TOKEN", token);
  const controller = new AbortController();
  polling = controller;
  bar.removeAttribute("value");
  status.textContent = "Отправляем файлы…";

  async function refresh() {
    try {
      const response = await fetch(url, { signal: controller.signal });
      if (response.status === 200) {
        const { completed, total } = await response.json();
        if (controller.signal.aborted) return;
        bar.max = total;
        bar.value = completed;
        status.textContent = completed < total
          ? `Обрабатываем файл ${completed + 1} из ${total}. Завершено: ${completed}.`
          : `Завершено файлов: ${completed} из ${total}.`;
      }
    } catch {
      // Временный сбой опроса не прерывает конвертацию.
    }
    if (!controller.signal.aborted) setTimeout(refresh, 750);
  }

  setTimeout(refresh, 750);
});

form.addEventListener("htmx:afterRequest", () => polling?.abort());
