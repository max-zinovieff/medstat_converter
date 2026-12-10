{
  const panel = document.querySelector("#rules-panel");
  const defaultName = panel.dataset.defaultName;
  const editor = document.querySelector("#table-rules");
  const rowTemplate = document.querySelector("#table-rule-template");
  const sectionStart = document.querySelector("#second-section-start");
  const sectionField = document.querySelector("#second-section-field");
  const sourceLayout = document.querySelector("#source-layout");
  const payload = document.querySelector("#conversion-rules");
  const presetSelect = document.querySelector("#rules-preset");
  const presetName = document.querySelector("#rules-preset-name");
  const deleteButton = document.querySelector("#delete-rules");
  const message = document.querySelector("#rules-status");
  const saveButton = document.querySelector("#save-rules");
  const addButton = document.querySelector("#add-table-rule");
  const presets = new Map();
  const nativeFieldSizing = CSS.supports("field-sizing", "content");

  function resizeCodeFields() {
    if (nativeFieldSizing || !panel.open) return;
    for (const field of editor.querySelectorAll("textarea")) {
      field.style.height = "auto";
      const borders = field.offsetHeight - field.clientHeight;
      field.style.height = `${field.scrollHeight + borders}px`;
    }
  }

  async function requestPresets(method, data) {
    const options = { method };
    if (data) {
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(data);
    }
    const response = await fetch(panel.dataset.presetsUrl, options);
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || "Не удалось выполнить операцию с набором.");
    return result;
  }

  function refreshPresets(selected) {
    presetSelect.replaceChildren(new Option(defaultName, defaultName));
    for (const name of presets.keys()) {
      if (name !== defaultName) presetSelect.add(new Option(name, name));
    }
    presetSelect.value = presets.has(selected) ? selected : defaultName;
    deleteButton.disabled = presetSelect.value === defaultName;
  }

  function addRow(rule = { number: "", rows: [], columns: [], keep_blank: false }) {
    const row = rowTemplate.content.firstElementChild.cloneNode(true);
    row.querySelector('[data-field="number"]').value = rule.number;
    row.querySelector('[data-field="rows"]').value = rule.rows.join(", ");
    row.querySelector('[data-field="columns"]').value = rule.columns.join(", ");
    row.querySelector('[data-field="keep_blank"]').checked = rule.keep_blank ?? false;
    editor.append(row);
    return row;
  }

  function updatePayload() {
    if (sourceLayout.disabled) return;
    const isSplit = sourceLayout.value === "split";
    sectionField.hidden = !isSplit;
    sectionStart.disabled = !isSplit;
    const tableNumbers = new Set();
    const tables = [...editor.children].map(row => {
      const numberInput = row.querySelector('[data-field="number"]');
      const number = numberInput.valueAsNumber;
      numberInput.setCustomValidity(tableNumbers.has(number) ? "Номер таблицы уже указан." : "");
      if (!Number.isNaN(number)) tableNumbers.add(number);
      const readCodes = (field, pattern) => {
        const input = row.querySelector(`[data-field="${field}"]`);
        const codes = input.value.split(",").map(code => code.trim()).filter(Boolean);
        input.setCustomValidity(codes.every(code => code.length <= 32 && pattern.test(code))
          ? "" : "Укажите коды через запятую. В дробных кодах используйте точку.");
        return codes;
      };
      const rule = {
        number,
        rows: readCodes("rows", /^[0-9]+(?:\.[0-9]+)*$/),
        columns: readCodes("columns", /^[0-9]+(?:\.[0-9]+)?$/),
      };
      if (row.querySelector('[data-field="keep_blank"]').checked) rule.keep_blank = true;
      return rule;
    });
    // null означает один файл. Пустой номер в режиме двух файлов остаётся ошибкой.
    const secondSectionStart = isSplit ? (sectionStart.value ? sectionStart.valueAsNumber : "") : null;
    payload.value = JSON.stringify({ second_section_start: secondSectionStart, tables });
  }

  function loadPreset() {
    const name = presetSelect.value;
    const rules = presets.get(name);
    if (!rules) return;
    sourceLayout.value = rules.second_section_start === null ? "single" : "split";
    sectionStart.value = rules.second_section_start ?? "";
    presetName.value = name;
    editor.replaceChildren();
    rules.tables.forEach(rule => addRow(rule));
    deleteButton.disabled = name === defaultName;
    updatePayload();
    resizeCodeFields();
  }

  panel.addEventListener("input", updatePayload);
  panel.addEventListener("toggle", resizeCodeFields);
  window.addEventListener("resize", resizeCodeFields);
  editor.addEventListener("input", event => {
    if (event.target.matches("textarea")) resizeCodeFields();
  });
  panel.addEventListener("invalid", () => { panel.open = true; }, true);
  presetSelect.addEventListener("change", () => {
    loadPreset();
    message.textContent = "";
  });
  addButton.addEventListener("click", () => {
    if (editor.children.length >= 100) {
      message.textContent = "Можно настроить максимум 100 таблиц.";
      return;
    }
    addRow().querySelector('[data-field="number"]').focus();
    updatePayload();
    resizeCodeFields();
  });
  editor.addEventListener("click", event => {
    const button = event.target.closest("[data-remove]");
    if (!button) return;
    const row = button.closest("fieldset");
    const nextRow = row.nextElementSibling || row.previousElementSibling;
    row.remove();
    (nextRow?.querySelector("[data-remove]") || addButton).focus();
    updatePayload();
  });
  saveButton.addEventListener("click", async () => {
    updatePayload();
    const invalid = panel.querySelector("input:invalid, textarea:invalid");
    if (invalid) {
      invalid.reportValidity();
      return;
    }
    if (payload.value.length > 16000) {
      message.textContent = "Набор настроек слишком большой.";
      return;
    }
    const enteredName = presetName.value.trim();
    const name = enteredName.toLocaleLowerCase("ru") === defaultName.toLocaleLowerCase("ru")
      ? defaultName : enteredName;
    if (!name) {
      message.textContent = "Введите название набора.";
      presetName.focus();
      return;
    }
    if (presets.has(name) && (presetSelect.value !== name || name === defaultName) &&
        !window.confirm(`Заменить набор «${name}»?`)) return;

    const rules = JSON.parse(payload.value);
    saveButton.disabled = true;
    try {
      await requestPresets("POST", { name, rules });
      presets.set(name, rules);
      refreshPresets(name);
      message.textContent = "Набор сохранён на сервере.";
    } catch (error) {
      message.textContent = error.message;
    } finally {
      saveButton.disabled = false;
    }
  });
  deleteButton.addEventListener("click", async () => {
    const name = presetSelect.value;
    if (!name || name === defaultName || !window.confirm(`Удалить набор «${name}»?`)) return;
    deleteButton.disabled = true;
    try {
      await requestPresets("DELETE", { name });
      presets.delete(name);
      refreshPresets(defaultName);
      loadPreset();
      message.textContent = "Набор удалён.";
    } catch (error) {
      message.textContent = error.message;
      deleteButton.disabled = presetSelect.value === defaultName;
    }
  });

  refreshPresets(defaultName);
  panel.hidden = false;
  requestPresets("GET")
    .then(({ presets: storedPresets }) => {
      for (const { name, rules } of storedPresets) presets.set(name, rules);
      refreshPresets(defaultName);
      sourceLayout.disabled = false;
      addButton.disabled = false;
      loadPreset();
      saveButton.disabled = false;
    })
    .catch(error => { message.textContent = error.message; });
}
