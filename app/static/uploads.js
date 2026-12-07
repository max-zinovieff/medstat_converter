{
  const input = document.querySelector("#file");
  const fileList = document.querySelector("#selected-files");
  const clearButton = document.querySelector("#clear-files");
  const selectedFiles = new DataTransfer();

  input.addEventListener("change", () => {
    // Каждый выбор добавляет файлы. Одноимённые файлы из разных папок
    // остаются отдельными элементами и загружаются вместе.
    for (const file of input.files) {
      selectedFiles.items.add(file);
      const item = document.createElement("li");
      item.textContent = file.name;
      fileList.append(item);
    }
    input.files = selectedFiles.files;
    fileList.hidden = clearButton.hidden = selectedFiles.files.length === 0;
  });

  clearButton.addEventListener("click", () => {
    selectedFiles.items.clear();
    input.value = "";
    fileList.replaceChildren();
    fileList.hidden = clearButton.hidden = true;
  });
}
