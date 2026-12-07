import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import unicodedata
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from uuid import uuid4
from zipfile import ZipFile

from flask import (
    Blueprint, abort, current_app, render_template, request, send_file, url_for,
)

from .services.conversion import ConversionError, ConversionTimeout, convert_xls_to_xlsx
from .services.presets import DEFAULT_PRESET_NAME, get_default_preset, manage_presets
from .services.rules import load_rules

bp = Blueprint("converter", __name__)
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
TOKEN_PATTERN = re.compile(r"[0-9a-f]{32}")
ORGANIZATION_CODE = re.compile(r"^[0-9]{2}(?:-[0-9]{2}){3}(?![0-9-])")


def render_result(status=200, **context):
    template = "partials/result.html" if request.headers.get("HX-Request") == "true" else "index.html"
    response = current_app.make_response((
        render_template(template, default_preset_name=DEFAULT_PRESET_NAME, **context), status,
    ))
    response.cache_control.no_store = True
    response.vary.add("HX-Request")
    return response


@bp.get("/")
def index():
    return render_template("index.html", default_preset_name=DEFAULT_PRESET_NAME)


@bp.route("/rule-presets", methods=["GET", "POST", "DELETE"])
def rule_presets():
    request.max_content_length = 64_000
    data = request.get_json(silent=True) if request.method != "GET" else None
    database = Path(current_app.config["PRESET_DATABASE"])
    try:
        presets = manage_presets(database, request.method, data)
    except (ValueError, RecursionError) as error:
        return {"error": str(error)}, 400
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Could not access conversion presets")
        return {"error": "Хранилище наборов временно недоступно."}, 503
    response = current_app.json.response({"presets": presets} if request.method == "GET" else {})
    response.cache_control.no_store = True
    return response


@bp.app_errorhandler(413)
def request_too_large(_error):
    return render_result(413, error="Размер запроса превышает допустимый предел.")


def expired(path: Path) -> bool:
    return time.time() - path.stat().st_mtime >= current_app.config["RESULT_TTL"]


def remove_expired_results(directory: Path) -> None:
    for result in directory.iterdir():
        if not TOKEN_PATTERN.fullmatch(result.name):
            continue
        try:
            if expired(result):
                shutil.rmtree(result)
        except FileNotFoundError:
            pass


@bp.post("/convert")
def convert():
    uploads = [upload for upload in request.files.getlist("file") if upload.filename]
    if not uploads:
        return render_result(400, error="Выберите хотя бы один файл .xls.")
    max_files = current_app.config["MAX_UPLOAD_FILES"]
    if len(uploads) > max_files:
        return render_result(400, error=f"За один запрос можно загрузить до {max_files} файлов.")
    try:
        rules_payload = request.form.get("conversion_rules") or get_default_preset(
            Path(current_app.config["PRESET_DATABASE"])
        )
        load_rules(rules_payload)
    except ValueError as error:
        return render_result(400, error=str(error))
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Could not read default conversion rules")
        return render_result(503, error="Хранилище наборов временно недоступно.")

    slots = current_app.extensions["conversion_slots"]
    if not slots.acquire(blocking=False):
        return render_result(
            503,
            error="Сейчас уже выполняются две конвертации. Попробуйте ещё раз чуть позже.",
        )
    batches = current_app.extensions["conversion_progress"]
    token = request.headers.get("X-Conversion-Progress", "")
    progress = {"completed": 0, "total": len(uploads)}
    tracked = TOKEN_PATTERN.fullmatch(token) and batches.setdefault(token, progress) is progress
    try:
        return convert_batch(uploads, progress, rules_payload)
    finally:
        if tracked:
            batches.pop(token, None)
        slots.release()


@bp.get("/convert/progress/<token>")
def conversion_progress(token):
    if not TOKEN_PATTERN.fullmatch(token):
        abort(404)
    progress = current_app.extensions["conversion_progress"].get(token)
    response = current_app.make_response(progress if progress else ("", 204))
    response.cache_control.no_store = True
    return response


def convert_batch(uploads, progress, rules_payload):
    directory = current_app.config["RESULT_DIRECTORY"]
    templates = [
        path for path in Path(current_app.config["TEMPLATE_DIRECTORY"]).glob("*.xlsx")
        if path.is_file() and not path.name.startswith("~$")
    ]
    if len(templates) != 1:
        return render_result(500, error="Для конвертации требуется один шаблон .xlsx.")
    try:
        remove_expired_results(directory)
    except OSError:
        current_app.logger.exception("Could not remove expired downloads")
        return render_result(500, error="Конвертация временно недоступна.")

    # Один лимит на всю загрузку, чтобы воркер успел вернуть готовые результаты.
    deadline = time.monotonic() + current_app.config["CONVERSION_TIMEOUT"]
    groups = {}
    for upload in uploads:
        # Разделы одной организации могут называться немного по-разному.
        # Если кода нет, объединяем только файлы с одинаковым базовым именем.
        stem = Path(upload_basename(upload)).stem
        normalized_stem = unicodedata.normalize("NFC", stem).strip().casefold()
        code = ORGANIZATION_CODE.match(normalized_stem)
        group_key = ("code", code.group()) if code else ("name", normalized_stem)
        groups.setdefault(group_key, []).append(upload)

    outcomes = []
    for group in groups.values():
        completed_after_group = progress["completed"] + len(group)
        outcomes.append(convert_uploads(group, directory, deadline, templates[0], progress, rules_payload))
        progress["completed"] = completed_after_group

    status = outcomes[0][0] if len(outcomes) == 1 else 200
    results = [result for _, result in outcomes]
    tokens = [result["token"] for result in results if "token" in result]
    archive_url = url_for(".download_archive", token=tokens) if len(tokens) > 1 else None
    return render_result(status, results=results, archive_url=archive_url)


def upload_basename(upload) -> str:
    """Возвращает имя загруженного файла без пути из браузера."""
    return upload.filename.replace("\\", "/").rsplit("/", 1)[-1]


def convert_uploads(uploads, directory: Path, deadline: float, template: Path, progress, rules_payload: str):
    filenames = [upload_basename(upload) for upload in uploads]
    filename = " + ".join(dict.fromkeys(filenames))
    if any(Path(name).suffix.lower() != ".xls" for name in filenames):
        return 400, {"filename": filename, "error": "Требуется расширение .xls."}
    stem = re.sub(r"[\x00-\x1f\x7f]", "", Path(filenames[0]).stem).strip()
    download_name = f"{stem[:60] or 'converted'}.xlsx"
    token = uuid4().hex

    try:
        with TemporaryDirectory() as temporary:
            work = Path(temporary)
            converted_files = []
            for index, upload in enumerate(uploads, start=1):
                # Номер файла внутри запроса исключает коллизии между одинаковыми именами.
                source = work / f"upload-{index}.xls"
                upload.save(source)
                if not source.stat().st_size:
                    return 400, {"filename": filenames[index - 1], "error": "Файл пуст."}
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return 504, {"filename": filename, "error": "Лимит времени на пакет исчерпан."}
                converted_files.append(convert_xls_to_xlsx(source, work, timeout=remaining))
                if index < len(uploads):
                    progress["completed"] += 1
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return 504, {"filename": filename, "error": "Лимит времени на пакет исчерпан."}
            filled = work / "filled.xlsx"
            # medstat.py собирает таблицы из всех переданных XLSX в одну выходную книгу.
            # Отдельный процесс позволяет остановить заполнение по общему дедлайну.
            process = subprocess.run(
                [sys.executable, "-m", f"{__package__}.services.medstat",
                 *converted_files, template, filled],
                capture_output=True, text=True, encoding="utf-8", timeout=remaining,
                env={**os.environ, "MEDSTAT_CONVERSION_RULES": rules_payload},
            )
            if process.returncode == 2:
                return 422, {"filename": filename, "error": process.stdout.strip()}
            if process.returncode:
                current_app.logger.error("Template processing failed: %s", process.stderr)
                return 500, {"filename": filename, "error": "Не удалось заполнить шаблон."}
            with TemporaryDirectory(prefix=".publish-", dir=directory) as staging:
                ready = Path(staging) / token
                ready.mkdir()
                shutil.copyfile(filled, ready / download_name)
                ready.rename(directory / token)
    except ConversionTimeout:
        return 504, {"filename": filename, "error": "Истекло время ожидания конвертации."}
    except subprocess.TimeoutExpired:
        return 504, {"filename": filename, "error": "Истекло время заполнения шаблона."}
    except ConversionError:
        return 422, {"filename": filename, "error": "LibreOffice не смог конвертировать файл."}
    except OSError:
        current_app.logger.exception("Conversion I/O failed")
        return 500, {"filename": filename, "error": "Конвертация временно недоступна."}

    return 200, {
        "token": token,
        "download_url": url_for(".download", token=token),
        "download_name": download_name,
        "warnings": process.stdout.splitlines(),
    }


def find_download(token: str) -> Path:
    if not TOKEN_PATTERN.fullmatch(token):
        abort(404)
    directory = current_app.config["RESULT_DIRECTORY"] / token
    try:
        if expired(directory):
            shutil.rmtree(directory, ignore_errors=True)
            abort(404)
        return next(directory.iterdir())
    except (FileNotFoundError, StopIteration):
        abort(404)
    response.cache_control.no_store = True
    return response


@bp.get("/downloads/<token>")
def download(token):
    try:
        response = send_file(find_download(token), as_attachment=True, mimetype=XLSX_MIME)
    except FileNotFoundError:
        abort(404)
    response.cache_control.no_store = True
    return response


@bp.get("/downloads/archive")
def download_archive():
    tokens = request.args.getlist("token")
    if not 1 <= len(tokens) <= current_app.config["MAX_UPLOAD_FILES"]:
        abort(404)
    workbooks = [find_download(token) for token in dict.fromkeys(tokens)]
    archive = TemporaryFile()
    try:
        with ZipFile(archive, "w") as zip_file:
            names = set()
            for workbook in workbooks:
                # Имена должны подходить и для распаковки в Windows.
                stem = re.sub(r'[<>:"|?*]', "_", workbook.stem)
                name = f"{stem}.xlsx"
                suffix = 2
                while name.casefold() in names:
                    name = f"{stem} ({suffix}).xlsx"
                    suffix += 1
                names.add(name.casefold())
                zip_file.write(workbook, f"results/{name}")
        size = archive.tell()
        archive.seek(0)
        response = send_file(
            archive, as_attachment=True, download_name="results.zip", mimetype="application/zip"
        )
    except FileNotFoundError:
        archive.close()
        abort(404)
    except Exception:
        archive.close()
        raise
    response.content_length = size
    response.cache_control.no_store = True
    return response
