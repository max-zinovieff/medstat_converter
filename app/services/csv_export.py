"""Экспорт заполненных книг в CSV с полями A1–A850."""

import csv
import json
import re
import sys
from pathlib import Path

from openpyxl import load_workbook

COLUMN_COUNT = 50
HEADER = ["A1", "A2", "A4", "A5", "A6"] + [
    f"A8{number}" for number in range(1, COLUMN_COUNT + 1)
]


def organization_code(name: str) -> str:
    name = name.strip()
    if match := re.match(r"^([0-9]{7})(?![0-9-])", name):
        return match[1]
    if match := re.match(r"^([0-9]{2})-([0-9]{2})-([0-9]{2})-0([0-9])(?![0-9-])", name):
        return "".join(match.groups())
    raise ValueError(f"Файл «{name}». Для CSV имя должно начинаться с семизначного кода или кода вида 26-01-00-00.")


def export_codes(a1: str, a4: str, preset_name: str) -> tuple[str, str]:
    if not re.fullmatch(r"[0-9]{2}", a1):
        raise ValueError("Для CSV укажите две цифры в поле A1.")
    if not a4:
        found = re.search(r"\bформа\s*№?\s*([0-9]{1,3})(?![0-9])", preset_name, re.IGNORECASE)
        if found:
            a4 = found[1] + "00"
    if not re.fullmatch(r"[0-9]{1,5}", a4):
        raise ValueError("Для CSV укажите код формы A4, например 01200.")
    return a1, a4.zfill(5)


def table_layout(sheet):
    from .medstat import find_start, get_template_table_size, normalize_code

    start = find_start(sheet)
    height, width = get_template_table_size(sheet, start)
    sheet_number = int(sheet.title)
    if not 0 <= sheet_number <= 999999:
        raise ValueError(f"Лист «{sheet.title}». Номер таблицы должен занимать до шести цифр.")
    codes = [
        normalize_code(sheet.cell(start.row - 1, column).value)
        for column in range(start.column, start.column + width)
    ]
    if any(code is None or code != int(code) or not 1 <= code <= COLUMN_COUNT for code in codes):
        raise ValueError(f"Лист «{sheet.title}». В CSV поддерживаются целые коды граф от 1 до 50.")
    if len(set(codes)) != len(codes):
        raise ValueError(f"Лист «{sheet.title}». Коды граф повторяются.")

    if start.column == 1 and height == 1:
        row_codes = ["001"]
    else:
        code_column = next(
            (
                column for column in range(1, start.column)
                if normalize_code(sheet.cell(start.row - 1, column).value) == 1
            ),
            None,
        )
        if code_column is None:
            raise ValueError(f"Лист «{sheet.title}». Не найдена графа 01 с кодами строк.")
        row_codes = []
        for row in range(start.row, start.row + height):
            code = str(sheet.cell(row, code_column).value).strip()
            if not re.fullmatch(r"[0-9]{1,3}", code):
                raise ValueError(f"Лист «{sheet.title}», строка Excel {row}. Нужен код из 1–3 цифр.")
            row_codes.append(code.zfill(3))
        if len(set(row_codes)) != len(row_codes):
            raise ValueError(f"Лист «{sheet.title}». Коды строк повторяются.")

    return start, height, width, [int(code) - 1 for code in codes], row_codes


def export_batch(template: Path, destination: Path, a1: str, a4: str, books: list) -> None:
    from .medstat import get_template_sheets, normalize_code

    workbook = load_workbook(template)
    try:
        layouts = {
            name: table_layout(workbook[name])
            for name in get_template_sheets(workbook).values()
        }
    finally:
        workbook.close()

    with destination.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(HEADER)
        for code, path in books:
            filled = load_workbook(path, read_only=True, data_only=True)
            try:
                for name, (start, height, width, positions, row_codes) in layouts.items():
                    rows = filled[name].iter_rows(
                        min_row=start.row, max_row=start.row + height - 1,
                        min_col=start.column, max_col=start.column + width - 1, values_only=True,
                    )
                    for row_code, values in zip(row_codes, rows, strict=True):
                        fields = [""] * COLUMN_COUNT
                        for position, value in zip(positions, values, strict=True):
                            if value is not None:
                                number = normalize_code(value)
                                if number is None:
                                    raise ValueError(f"Лист «{name}», строка {row_code}. В графе {position + 1} ожидалось число.")
                                if number:
                                    fields[position] = f"{number:.2f}"
                        writer.writerow([a1, code, a4, name.strip().zfill(6), row_code, *fields])
            finally:
                filled.close()


if __name__ == "__main__":
    template, destination, manifest = map(Path, sys.argv[1:])
    try:
        export_batch(template, destination, **json.loads(manifest.read_text(encoding="utf-8")))
    except ValueError as error:
        print(error)
        sys.exit(2)
