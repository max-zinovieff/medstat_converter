import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


class ConversionError(RuntimeError):
    """LibreOffice could not produce a workbook."""


class ConversionTimeout(ConversionError):
    """The conversion exceeded its time limit."""


def convert_xls_to_xlsx(
    source: str | Path, output_dir: str | Path, *, timeout: float = 120
) -> Path:
    """Конвертирует .xls через LibreOffice и возвращает абсолютный путь к .xlsx.

    timeout задаёт предельное время работы LibreOffice в секундах.
    Если файл результата уже существует, функция выбрасывает FileExistsError.
    """
    # LibreOffice получает абсолютные пути к исходнику и выходной папке.
    source = Path(source).resolve(strict=True)
    if not source.is_file() or source.suffix.lower() != ".xls":
        raise ValueError("Expected an .xls file")
    # Расширение проверяем вместе с сигнатурой файла. Книги .xls обычно
    # хранятся в контейнере OLE, а ранние версии могут начинаться с записи BIFF.
    # Заголовок служит предварительной проверкой, остальное проверяет LibreOffice.
    with source.open("rb") as workbook:
        signature = workbook.read(8)
    compound_file = signature == bytes.fromhex("D0 CF 11 E0 A1 B1 1A E1")
    legacy_biff = signature[:2] in (b"\x09\x00", b"\x09\x02", b"\x09\x04", b"\x09\x08")
    if not (compound_file or legacy_biff):
        raise ConversionError("The file does not have an XLS signature")
    destination = Path(output_dir).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    result = destination / f"{source.stem}.xlsx"
    # Если место уже занято, можно завершиться до запуска LibreOffice.
    if result.exists():
        raise FileExistsError(result)

    # Временная папка находится на той же файловой системе, что и результат.
    # В ней хранятся профиль LibreOffice и промежуточный .xlsx до конца вызова.
    with TemporaryDirectory(dir=destination) as directory:
        work = Path(directory)
        try:
            process = subprocess.run(
                [
                    # Dockerfile устанавливает soffice в PATH контейнера.
                    "soffice",
                    # Отдельный профиль изолирует параллельные запуски
                    # и позволяет работать при открытом LibreOffice.
                    f"-env:UserInstallation={(work / 'profile').as_uri()}",
                    "--headless",
                    # Явно выбираем фильтр экспорта Calc для формата .xlsx.
                    "--convert-to", "xlsx:Calc MS Excel 2007 XML",
                    "--outdir", str(work),
                    str(source),
                ],
                capture_output=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise ConversionTimeout(f"LibreOffice exceeded {timeout:.1f} seconds") from exc

        # Даже при нулевом коде возврата LibreOffice может не создать файл.
        generated = work / result.name
        if process.returncode or not generated.is_file() or not generated.stat().st_size:
            raise ConversionError(f"LibreOffice failed (exit status {process.returncode})")
        # Жёсткая ссылка публикует готовый файл атомарно. Если другой процесс
        # уже занял это имя, операция завершится ошибкой. При очистке
        # временной папки итоговый файл останется доступен по пути result.
        result.hardlink_to(generated)

    return result
