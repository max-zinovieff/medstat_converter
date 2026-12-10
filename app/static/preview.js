{
  const panel = document.querySelector("#workbook-preview");
  const template = document.querySelector("#template");
  const activePreset = document.querySelector("#active-preset");
  const csrf = document.querySelector("#editor-csrf").value;
  const modes = document.querySelector("#preview-modes");
  const sheets = document.querySelector("#preview-sheet");
  const status = document.querySelector("#preview-status");
  const grid = document.querySelector("#preview-grid");
  const retry = document.querySelector("#preview-retry");
  const result = document.querySelector("#result");
  let view;
  let source = "";

  function hasTemplate() {
    return Boolean(template.files.length || template.dataset.saved);
  }

  function refreshModes(previewResult = false) {
    const results = [...result.querySelectorAll("[data-preview-url]")];
    const resultPreset = result.querySelector("[data-preset-name]")?.dataset.presetName;
    source = previewResult ? results[0]?.dataset.previewUrl || "" : "";
    modes.replaceChildren();
    modes.hidden = !results.length;
    if (!results.length) return;
    if (hasTemplate()) addMode("Шаблон", "");
    for (const entry of results) {
      const group = entry.dataset.groupName;
      const label = resultPreset && resultPreset !== activePreset.value ? `${resultPreset} · ${group}` : group;
      addMode(label, entry.dataset.previewUrl);
    }
  }

  function addMode(label, url) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.dataset.source = url;
    button.setAttribute("aria-pressed", String(url === source));
    modes.append(button);
  }

  function createSheet(data) {
    sheets.replaceChildren(...data.sheets.map(name => new Option(name, name)));
    sheets.value = data.sheet;
    const table = document.createElement("table");
    table.setAttribute("aria-label", `Лист ${data.sheet}`);
    const labels = table.createTHead().insertRow();
    labels.append(document.createElement("th"));
    for (const name of data.columns) {
      const header = document.createElement("th");
      header.scope = "col";
      header.textContent = name;
      labels.append(header);
    }
    table.createTBody();
    grid.replaceChildren(table);
    grid.hidden = false;
    grid.scrollTo(0, 0);
    sheets.disabled = false;
  }

  function appendRows(data) {
    const body = grid.querySelector("tbody");
    const rows = document.createDocumentFragment();
    for (const [index, values] of data.rows.entries()) {
      const row = document.createElement("tr");
      const header = document.createElement("th");
      header.scope = "row";
      header.textContent = data.row + index;
      row.append(header);
      for (const value of values) {
        const cell = row.insertCell();
        cell.textContent = value;
      }
      rows.append(row);
    }
    body.append(rows);
  }

  function loadSheet(sheet = "") {
    view?.controller.abort();
    grid.hidden = retry.hidden = sheets.disabled = true;
    grid.replaceChildren();
    view = undefined;
    if (!source && !hasTemplate()) {
      sheets.replaceChildren();
      status.textContent = "";
      return;
    }
    view = { sheet, nextRow: 1, controller: new AbortController(), loading: false };
    loadRows(view);
  }

  function loadNearBottom() {
    const distance = grid.scrollHeight - grid.scrollTop - grid.clientHeight;
    if (!grid.hidden && distance < 240 && retry.hidden && view?.nextRow && !view.loading) {
      loadRows(view);
    }
  }

  async function loadRows(state) {
    const { signal } = state.controller;
    const row = state.nextRow;
    state.loading = true;
    retry.hidden = true;
    const query = new URLSearchParams({ sheet: state.sheet, row });
    let url = source;
    const options = { signal, cache: "no-store" };
    if (!url) {
      url = panel.dataset.templateUrl;
      if (template.files[0]) {
        options.method = "POST";
        options.headers = { "X-Editor-CSRF": csrf };
        options.body = new FormData();
        options.body.append("template", template.files[0]);
      } else {
        query.set("preset", activePreset.value);
      }
    }
    status.textContent = row === 1 ? "Читаем лист…" : "Загружаем строки…";
    try {
      const response = await fetch(`${url}?${query}`, options);
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.error || (response.status === 404
          ? "Ссылка на результат истекла. Запустите конвертацию снова."
          : "Не удалось открыть предпросмотр."));
      }
      if (signal.aborted) return;
      if (row === 1) createSheet(data);
      appendRows(data);
      state.sheet = data.sheet;
      state.nextRow = data.next_row;
      status.textContent = "";
      requestAnimationFrame(loadNearBottom);
    } catch (error) {
      if (!signal.aborted) {
        status.textContent = error.message;
        retry.hidden = false;
      }
    } finally {
      state.loading = false;
    }
  }

  template.addEventListener("change", () => {
    refreshModes();
    loadSheet();
  });
  modes.addEventListener("click", event => {
    const button = event.target.closest("[data-source]");
    if (!button || button.dataset.source === source) return;
    source = button.dataset.source;
    for (const option of modes.children) {
      option.setAttribute("aria-pressed", String(option === button));
    }
    loadSheet(sheets.value);
  });
  sheets.addEventListener("change", () => loadSheet(sheets.value));
  grid.addEventListener("scroll", loadNearBottom, { passive: true });
  retry.addEventListener("click", () => loadRows(view));
  document.body.addEventListener("htmx:afterSwap", event => {
    if (event.detail.target !== result) return;
    const sheet = sheets.value;
    refreshModes(true);
    loadSheet(sheet);
  });

  refreshModes(true);
  loadSheet();
}
