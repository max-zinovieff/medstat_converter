{
  const panel = document.querySelector("#rules-panel");
  const controls = document.querySelector("#preset-controls");
  const defaultName = controls.dataset.defaultName;
  const csrf = document.querySelector("#editor-csrf").value;
  const activePreset = document.querySelector("#active-preset");
  const template = document.querySelector("#template");
  const templateStatus = document.querySelector("#template-status");
  const templateFileName = document.querySelector("#template-file-name");
  const templateField = document.querySelector("#template-field");
  const replaceTemplate = document.querySelector("#replace-template");
  const resetTemplate = document.querySelector("#reset-template");
  const saveTemplate = document.querySelector("#save-template");
  const editor = document.querySelector("#table-rules");
  const rowTemplate = document.querySelector("#table-rule-template");
  const payload = document.querySelector("#conversion-rules");
  const presetSelect = document.querySelector("#preset-select");
  const addPreset = document.querySelector("#add-preset");
  const editName = document.querySelector("#edit-preset-name");
  const nameEditor = document.querySelector("#preset-name-editor");
  const presetName = document.querySelector("#preset-name");
  const deleteButton = document.querySelector("#delete-rules");
  const message = document.querySelector("#rules-status");
  const saveButton = document.querySelector("#save-rules");
  const addButton = document.querySelector("#add-table-rule");
  const editRules = document.querySelector("#edit-table-rules");
  const rulesHint = document.querySelector("#rules-edit-hint");
  const presets = new Map();
  const nativeFieldSizing = CSS.supports("field-sizing", "content");
  let replacingTemplate = false;
  let editingRules = false;
  let lastSavedPreset = defaultName;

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
    if (data instanceof FormData) {
      options.headers = { "X-Editor-CSRF": csrf };
      options.body = data;
    } else if (data) {
      options.headers = { "Content-Type": "application/json", "X-Editor-CSRF": csrf };
      options.body = JSON.stringify(data);
    }
    const response = await fetch(controls.dataset.presetsUrl, options);
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || "Не удалось выполнить операцию с набором.");
    return result;
  }

  function refreshPresets() {
    presetSelect.replaceChildren(...[...presets.keys()].map(name => new Option(name, name)));
    if (!activePreset.value) presetSelect.add(new Option("Новый набор", ""), 0);
    presetSelect.value = activePreset.value;
  }

  function syncTemplate() {
    const saved = presets.get(activePreset.value)?.template_name;
    const pending = template.files[0];
    const showPicker = Boolean(csrf) && (!saved || replacingTemplate);
    template.dataset.saved = saved ? "true" : "";
    replaceTemplate.hidden = !csrf || showPicker;
    templateField.hidden = !showPicker;
    templateStatus.hidden = !showPicker && Boolean(saved);
    templateFileName.textContent = pending?.name || "Файл не выбран";
    templateFileName.title = pending?.name || "";
    resetTemplate.hidden = !replacingTemplate && !pending;
    saveTemplate.hidden = !pending;
    const name = activePreset.value;
    templateStatus.textContent = pending
      ? (name ? `Новый шаблон для набора «${name}».` : "Шаблон для нового набора.")
      : saved ? `Текущий файл: ${saved}` : "У этого набора пока нет шаблона.";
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
    if (!csrf || addButton.disabled) return;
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
    payload.value = JSON.stringify({ tables });
  }

  function loadPreset(name) {
    const preset = name ? presets.get(name) : { rules: { tables: [] } };
    if (!preset) return;
    activePreset.value = name;
    if (name) lastSavedPreset = name;
    refreshPresets();
    presetName.value = name;
    setNameEditing(!name);
    editName.disabled = !name;
    replacingTemplate = false;
    template.value = "";
    syncTemplate();
    template.dispatchEvent(new Event("change"));
    editor.replaceChildren();
    preset.rules.tables.forEach(rule => addRow(rule));
    setRulesEditing(false);
    deleteButton.disabled = !name || name === defaultName;
    updatePayload();
    resizeCodeFields();
  }

  function setRulesEditing(editing) {
    editingRules = editing;
    const label = editing ? "Завершить редактирование" : "Редактировать настройки переноса";
    editRules.setAttribute("aria-label", label);
    editRules.title = label;
    editRules.setAttribute("aria-pressed", String(editing));
    addButton.hidden = rulesHint.hidden = !editing;
    for (const button of editor.querySelectorAll("[data-remove]")) button.hidden = !editing;
    for (const field of editor.querySelectorAll("input, textarea")) {
      if (field.type === "checkbox") field.disabled = !editing;
      else field.readOnly = !editing;
    }
  }

  function validateTableFields() {
    updatePayload();
    const invalid = editor.querySelector("input:invalid, textarea:invalid");
    if (!invalid) return true;
    panel.open = true;
    invalid.reportValidity();
    return false;
  }

  function setNameEditing(editing) {
    nameEditor.hidden = !editing;
    editName.setAttribute("aria-expanded", String(editing));
    if (!editing) presetName.value = activePreset.value;
  }

  panel.addEventListener("input", updatePayload);
  panel.addEventListener("toggle", resizeCodeFields);
  panel.addEventListener("invalid", () => { panel.open = true; }, true);
  window.addEventListener("resize", resizeCodeFields);
  editor.addEventListener("input", event => {
    if (event.target.matches("textarea")) resizeCodeFields();
  });
  presetSelect.addEventListener("change", () => {
    loadPreset(presetSelect.value);
    message.textContent = "";
  });
  addPreset.addEventListener("click", () => {
    if (activePreset.value) loadPreset("");
    message.textContent = "";
    presetName.focus();
  });
  editName.addEventListener("click", () => {
    const editing = nameEditor.hidden;
    setNameEditing(editing);
    if (editing) {
      presetName.focus();
      presetName.select();
    }
  });
  presetName.addEventListener("keydown", event => {
    if (event.key === "Escape") {
      if (activePreset.value) {
        setNameEditing(false);
        editName.focus();
      } else {
        loadPreset(lastSavedPreset);
        addPreset.focus();
      }
    }
    if (event.key === "Enter") {
      event.preventDefault();
      saveButton.click();
    }
  });
  template.addEventListener("change", syncTemplate);
  replaceTemplate.addEventListener("click", () => {
    replacingTemplate = true;
    syncTemplate();
    template.focus();
  });
  resetTemplate.addEventListener("click", () => {
    replacingTemplate = false;
    template.value = "";
    template.dispatchEvent(new Event("change"));
    (replaceTemplate.hidden ? template : replaceTemplate).focus();
  });
  saveTemplate.addEventListener("click", () => saveButton.click());
  editRules.addEventListener("click", () => {
    if (editingRules && !validateTableFields()) return;
    if (!editingRules) panel.open = true;
    setRulesEditing(!editingRules);
  });
  addButton.addEventListener("click", () => {
    if (!editingRules) return;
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
    if (!editingRules || !button) return;
    const row = button.closest("fieldset");
    const nextRow = row.nextElementSibling || row.previousElementSibling;
    row.remove();
    (nextRow?.querySelector("[data-remove]") || addButton).focus();
    updatePayload();
  });
  saveButton.addEventListener("click", async () => {
    if (!validateTableFields()) return;
    if (payload.value.length > 16000) {
      message.textContent = "Набор настроек слишком большой.";
      return;
    }
    const enteredName = presetName.value.trim();
    const name = enteredName.toLocaleLowerCase("ru") === defaultName.toLocaleLowerCase("ru")
      ? defaultName : enteredName;
    if (!name) {
      message.textContent = "Введите название набора правил.";
      presetName.focus();
      return;
    }
    if (presets.has(name) && (activePreset.value !== name || name === defaultName) &&
        !window.confirm(`Заменить набор «${name}»?`)) return;

    const file = template.files[0];
    const source = presets.get(activePreset.value);
    const data = new FormData();
    data.set("name", name);
    data.set("rules", payload.value);
    data.set("source_name", activePreset.value);
    if (file) data.set("template", file);
    saveTemplate.disabled = resetTemplate.disabled = addPreset.disabled = true;
    saveButton.disabled = deleteButton.disabled = presetSelect.disabled = editName.disabled = presetName.disabled = template.disabled = true;
    try {
      await requestPresets("POST", data);
      presets.set(name, {
        name,
        rules: JSON.parse(data.get("rules")),
        template_name: file?.name || presets.get(name)?.template_name || source?.template_name,
      });
      loadPreset(name);
      message.textContent = "Набор сохранён на сервере.";
    } catch (error) {
      message.textContent = error.message;
    } finally {
      saveTemplate.disabled = resetTemplate.disabled = addPreset.disabled = false;
      saveButton.disabled = presetSelect.disabled = presetName.disabled = template.disabled = false;
      editName.disabled = !activePreset.value;
      deleteButton.disabled = !activePreset.value || activePreset.value === defaultName;
    }
  });
  deleteButton.addEventListener("click", async () => {
    const name = activePreset.value;
    if (!name || name === defaultName || !window.confirm(`Удалить набор «${name}»?`)) return;
    deleteButton.disabled = true;
    try {
      await requestPresets("DELETE", { name });
      presets.delete(name);
      loadPreset(defaultName);
      message.textContent = "Набор удалён.";
    } catch (error) {
      message.textContent = error.message;
      deleteButton.disabled = activePreset.value === defaultName;
    }
  });

  controls.hidden = false;
  requestPresets("GET")
    .then(({ presets: storedPresets }) => {
      for (const preset of storedPresets) presets.set(preset.name, preset);
      presetSelect.disabled = false;
      addButton.disabled = editRules.disabled = addPreset.disabled = !csrf;
      loadPreset(defaultName);
      saveButton.disabled = !csrf;
    })
    .catch(error => {
      message.textContent = error.message;
      templateStatus.textContent = "Не удалось получить сведения о шаблоне.";
    });
}
