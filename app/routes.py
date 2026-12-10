import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import unicodedata
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from uuid import uuid4
from zipfile import ZipFile

from flask import (
    Blueprint, abort, current_app, render_template, request, send_file, url_for,
)

from .editor import may_write
from .services.conversion import ConversionError, ConversionTimeout, convert_xls_to_xlsx
from .services.csv_export import export_codes, organization_code
from .services.preview import open_preview_book, preview_sheet
from .services.presets import DEFAULT_PRESET_NAME, get_preset, manage_presets
from .services.rules import load_rules

bp = Blueprint("converter", __name__)
TOKEN_PATTERN = re.compile(r"[0-9a-f]{32}")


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
    response = current_app.make_response(render_template("index.html", default_preset_name=DEFAULT_PRESET_NAME))
    response.cache_control.no_store = True
    return response


@bp.route("/rule-presets", methods=["GET", "POST", "DELETE"])
def rule_presets():
    if request.method != "GET" and not may_write(request.headers.get("X-Editor-CSRF")):
        return {"error": "Войдите в редактор, чтобы изменить набор."}, 403
    multipart = request.method == "POST" and request.mimetype == "multipart/form-data"
    if not multipart:
        request.max_content_length = 64_000
    database = Path(current_app.config["PRESET_DATABASE"])
    try:
        template = None
        if multipart:
            rules_data = request.form.get("rules", "")
            load_rules(rules_data)
            data = {
                "name": request.form.get("name"),
                "rules": current_app.json.loads(rules_data),
                "source_name": request.form.get("source_name"),
            }
            upload = request.files.get("template")
            if upload:
                filename = upload_basename(upload)
                with open_preview_book(upload.stream) as book:
                    validate_template(book)
                upload.stream.seek(0)
                template = (filename, upload.read())
                if Path(filename).suffix.lower() != ".xlsx":
                    raise ValueError("Выберите шаблон в формате .xlsx.")
        else:
            data = request.get_json(silent=True) if request.method != "GET" else None
        presets = manage_presets(database, request.method, data, template)
    except (ValueError, RecursionError) as error:
        return {"error": str(error)}, 400
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Could not access conversion presets")
        return {"error": "Хранилище наборов временно недоступно."}, 503
    response = current_app.json.response({"presets": presets} if request.method == "GET" else {})
    response.cache_control.no_store = True
    return response


def preview_response(source):
    row = max(1, request.args.get("row", 1, type=int))
    try:
        data = preview_sheet(source, request.args.get("sheet"), row)
    except ValueError as error:
        data = {"error": str(error)}
    response = current_app.json.response(data)
    if "error" in data:
        response.status_code = 422
    response.cache_control.no_store = True
    return response


def validate_template(book):
    if not any(re.fullmatch(r"[0-9]+", sheet.title.strip()) for sheet in book.worksheets):
        raise ValueError("В шаблоне нет листов с числовыми именами.")


@bp.route("/preview/template", methods=["GET", "POST"])
def template_preview():
    if request.method == "POST":
        if not may_write(request.headers.get("X-Editor-CSRF")):
            return {"error": "Войдите в редактор, чтобы загрузить шаблон."}, 403
        template = request.files.get("template")
        if not template or Path(upload_basename(template)).suffix.lower() != ".xlsx":
            return {"error": "Выберите шаблон в формате .xlsx."}, 400
        return preview_response(template.stream)
    try:
        _, workbook = get_preset(
            Path(current_app.config["PRESET_DATABASE"]),
            request.args.get("preset", DEFAULT_PRESET_NAME),
        )
    except ValueError as error:
        return {"error": str(error)}, 404
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Could not read preset template")
        return {"error": "Не удалось загрузить шаблон набора."}, 503
    if workbook is None:
        return {"error": "У этого набора нет шаблона."}, 404
    return preview_response(BytesIO(workbook))


@bp.get("/preview/result/<token>")
def result_preview(token):
    return preview_response(find_download(token))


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
    template = request.files.get("template")
    selected_preset = request.form.get("preset_name", DEFAULT_PRESET_NAME)
    edited_rules = request.form.get("conversion_rules")
    if (template or edited_rules or not selected_preset) and not may_write(request.form.get("editor_csrf")):
        return render_result(403, error="Войдите в редактор, чтобы использовать изменённые правила или шаблон.")
    if template and Path(upload_basename(template)).suffix.lower() != ".xlsx":
        return render_result(400, error="Загрузите шаблон в формате .xlsx.")
    max_files = current_app.config["MAX_UPLOAD_FILES"]
    if len(uploads) > max_files:
        return render_result(400, error=f"За один запрос можно загрузить до {max_files} файлов.")
    try:
        preset_name = selected_preset or "Новый набор"
        csv_codes = None
        if request.form.get("format") == "csv":
            csv_codes = export_codes(
                request.form.get("csv_a1", "").strip(), request.form.get("csv_a4", "").strip(), preset_name,
            )
        if selected_preset:
            stored_rules, stored_template = get_preset(
                Path(current_app.config["PRESET_DATABASE"]),
                selected_preset,
                include_template=not template,
            )
        else:
            stored_rules, stored_template = '{"tables":[]}', None
        if not template and stored_template is None:
            return render_result(400, error="У выбранного набора нет шаблона. Загрузите файл .xlsx.")
        rules_payload = edited_rules or stored_rules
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
        with TemporaryDirectory() as temporary:
            template_path = Path(temporary) / "template.xlsx"
            if template:
                template.save(template_path)
            else:
                template_path.write_bytes(stored_template)
            try:
                with open_preview_book(template_path) as book:
                    validate_template(book)
            except ValueError as error:
                return render_result(422, error=str(error))
            return convert_batch(uploads, template_path, progress, rules_payload, csv_codes, preset_name)
    except OSError:
        current_app.logger.exception("Could not save uploaded template")
        return render_result(500, error="Не удалось сохранить загруженный шаблон.")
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


def convert_batch(uploads, template, progress, rules_payload, csv_codes, preset_name):
    directory = current_app.config["RESULT_DIRECTORY"]
    try:
        remove_expired_results(directory)
    except OSError:
        current_app.logger.exception("Could not remove expired downloads")
        return render_result(500, error="Конвертация временно недоступна.")

    # Один лимит на всю загрузку, чтобы воркер успел вернуть готовые результаты.
    deadline = time.monotonic() + current_app.config["CONVERSION_TIMEOUT"]
    groups = {}
    for upload in uploads:
        stem = Path(upload_basename(upload)).stem
        group_key = unicodedata.normalize("NFC", stem).strip().casefold()
        groups.setdefault(group_key, []).append(upload)

    outcomes = []
    for group in groups.values():
        completed_after_group = progress["completed"] + len(group)
        outcomes.append(convert_uploads(group, directory, deadline, template, progress, rules_payload))
        progress["completed"] = completed_after_group

    status = outcomes[0][0] if len(outcomes) == 1 else 200
    results = [result for _, result in outcomes]
    tokens = [result["token"] for result in results if "token" in result]
    archive_url = url_for(".download_archive", token=tokens) if tokens and csv_codes is None else None
    csv_url = csv_error = None
    if csv_codes:
        if len(tokens) != len(results):
            csv_error = "Общий CSV доступен, когда обработаны все группы файлов."
        else:
            try:
                csv_url = export_batch_csv(results, template, directory, deadline, csv_codes)
            except ValueError as error:
                csv_error = str(error)
            except (OSError, subprocess.SubprocessError):
                current_app.logger.exception("Could not export batch CSV")
                csv_error = "Не удалось сформировать общий CSV."
    return render_result(
        status, results=results, archive_url=archive_url, csv_url=csv_url, csv_error=csv_error,
        result_preset_name=preset_name,
    )


def export_batch_csv(results, template, directory, deadline, csv_codes):
    a1, a4 = csv_codes
    books = [
        (organization_code(result["group_name"]), str(find_download(result["token"])))
        for result in results
    ]
    token = uuid4().hex
    with TemporaryDirectory(prefix=".publish-", dir=directory) as staging:
        work = Path(staging)
        manifest = work / "csv.json"
        manifest.write_text(json.dumps({"a1": a1, "a4": a4, "books": books}), encoding="utf-8")
        ready = work / token
        ready.mkdir()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError("Лимит времени на формирование общего CSV исчерпан.")
        process = subprocess.run(
            [sys.executable, "-m", f"{__package__}.services.csv_export",
             template, ready / "results.csv", manifest],
            capture_output=True, text=True, timeout=remaining,
        )
        if process.returncode == 2:
            raise ValueError(process.stdout.strip())
        process.check_returncode()
        ready.rename(directory / token)
    return url_for(".download_csv", token=token)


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
        "preview_url": url_for(".result_preview", token=token),
        "group_name": Path(filenames[0]).stem,
        "warnings": process.stdout.splitlines(),
    }


def find_download(token: str, extension: str = ".xlsx") -> Path:
    if not TOKEN_PATTERN.fullmatch(token):
        abort(404)
    directory = current_app.config["RESULT_DIRECTORY"] / token
    try:
        if expired(directory):
            shutil.rmtree(directory, ignore_errors=True)
            abort(404)
        return next(path for path in directory.iterdir() if path.suffix == extension)
    except (FileNotFoundError, StopIteration):
        abort(404)
@bp.get("/downloads/csv/<token>")
def download_csv(token):
    response = send_file(find_download(token, ".csv"), as_attachment=True, mimetype="text/csv")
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
