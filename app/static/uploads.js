{
  const input = document.querySelector("#file");
  const folderInput = document.querySelector("#folder");
  const folderPicker = document.querySelector("#folder-picker");
  const folderStatus = document.querySelector("#folder-status");
  const fileCount = document.querySelector("#selected-file-count");
  const fileList = document.querySelector("#selected-files");
  const clearButton = document.querySelector("#clear-files");
  const selectedFiles = new DataTransfer();

  function addFiles(files) {
    // Каждый выбор добавляет файлы. Одноимённые файлы из разных папок
    // остаются отдельными элементами и загружаются вместе.
    for (const file of files) {
      selectedFiles.items.add(file);
      const item = document.createElement("li");
      item.textContent = file.webkitRelativePath || file.name;
      fileList.append(item);
    }
    input.files = selectedFiles.files;
    fileCount.textContent = `Выбрано файлов: ${selectedFiles.files.length}`;
    fileList.hidden = clearButton.hidden = selectedFiles.files.length === 0;
  }

  input.addEventListener("change", () => addFiles(input.files));

  if ("webkitdirectory" in folderInput) {
    folderPicker.hidden = false;
    folderInput.addEventListener("change", () => {
      const files = Array.from(folderInput.files).filter(file => /\.xls$/i.test(file.name));
      folderStatus.hidden = files.length > 0;
      folderStatus.textContent = files.length ? "" : "В выбранной папке нет файлов .xls.";
      if (files.length) addFiles(files);
      folderInput.value = "";
    });
  }

  clearButton.addEventListener("click", () => {
    selectedFiles.items.clear();
    input.value = "";
    folderStatus.textContent = "";
    folderStatus.hidden = true;
    fileCount.textContent = "";
    fileList.replaceChildren();
    fileList.hidden = clearButton.hidden = true;
  });
}
