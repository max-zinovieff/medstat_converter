{
  const input = document.querySelector("#file");
  const filePicker = document.querySelector("#file-picker");
  const folderPicker = document.querySelector("#folder-picker");
  const picker = document.querySelector("#upload-picker");
  const chooseFiles = document.querySelector("#choose-files");
  const chooseFolder = document.querySelector("#choose-folder");
  const fileCount = document.querySelector("#selected-file-count");
  const fileList = document.querySelector("#selected-files");
  const clearButton = document.querySelector("#clear-files");
  const selectedFiles = new DataTransfer();
  const supportsFolders = "webkitdirectory" in folderPicker;

  function addFiles(files) {
    // Одноимённые файлы из разных папок загружаются отдельными элементами.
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

  for (const chooser of [filePicker, folderPicker]) {
    chooser.addEventListener("change", () => {
      const files = Array.from(chooser.files).filter(file => /\.xls$/i.test(file.name));
      if (files.length) addFiles(files);
      else fileCount.textContent = "Файлы .xls не найдены.";
      chooser.value = "";
    });
  }

  chooseFiles.addEventListener("click", () => filePicker.click());
  chooseFolder.addEventListener("click", () => folderPicker.click());
  input.addEventListener("invalid", event => {
    event.preventDefault();
    fileCount.textContent = "Добавьте хотя бы один файл .xls.";
    chooseFiles.focus();
  });
  clearButton.addEventListener("click", () => {
    selectedFiles.items.clear();
    input.value = "";
    fileCount.textContent = "";
    fileList.replaceChildren();
    fileList.hidden = clearButton.hidden = true;
    chooseFiles.focus();
  });

  chooseFolder.hidden = !supportsFolders;
  if (input.files.length) addFiles(input.files);
  input.hidden = true;
  picker.hidden = false;
}
