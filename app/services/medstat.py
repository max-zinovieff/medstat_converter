"""Перенос данных из отчёта Ленмедстата в шаблон Медстата."""

import math
import os
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook
from openpyxl.cell.cell import Cell, MergedCell
from openpyxl.utils.cell import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from .rules import ConversionRules, load_rules


# Поиск таблиц в книге ЛМС. Метка вида (1000) занимает отдельную
# ячейку. Таблицы с номерами от 3000 относятся ко второму разделу.
TABLE_MARKER = re.compile(r"\(\s*([0-9]+)\s*\)")
DEFAULT_RULES = load_rules()


def get_sheet_table_numbers(sheet_name: str) -> list[int]:
    """Возвращает номера таблиц из одиночного имени, интервала или пары."""
    sheet_name = sheet_name.strip()
    single = re.fullmatch(r"т\.\s*([0-9]+)", sheet_name, flags=re.IGNORECASE)
    if single:
        return [int(single.group(1))]

    pair = re.fullmatch(r"([0-9]+)\s*([-,])\s*([0-9]+)", sheet_name)
    if not pair:
        # Служебные листы с другими именами пропускаем.
        return []

    first_number, separator, last_number = pair.groups()
    first_number, last_number = int(first_number), int(last_number)
    if separator == ",":
        return [first_number, last_number]
    if first_number > last_number:
        raise ValueError(f"В названии листа «{sheet_name}» указан обратный интервал.")
    return list(range(first_number, last_number + 1))


def extract_table(sheet_values: pd.DataFrame, first_row: int, first_column: int) -> pd.DataFrame:
    """Возвращает блок с шапкой до первой полностью пустой строки и колонки.

    first_row и first_column — индексы от нуля для среза pandas.
    sheet_values — значения в пределах участка листа, где ищем блок.
    """
    candidate = sheet_values.iloc[first_row:, first_column:]
    # При чтении пустые ячейки представлены пустыми строками. Пробелы тоже
    # считаем пустотой, а ноль — заполненным значением.
    filled_cells = candidate.map(lambda value: pd.notna(value) and str(value).strip() != "")

    # Сначала ограничиваем блок по строкам, чтобы данные ниже пустого
    # разделителя не влияли на определение ширины.
    row_count = next(
        (index for index, row_filled in enumerate(filled_cells.any(axis=1)) if not row_filled),
        len(candidate),
    )
    column_count = next(
        (index for index, column_filled in enumerate(filled_cells.iloc[:row_count].any(axis=0))
         if not column_filled),
        candidate.shape[1],
    )

    # Повторно проверяем высоту в пределах найденной ширины. Данные правее
    # пустой колонки могли скрыть пустую строку нашего блока.
    rows_in_table = filled_cells.iloc[:row_count, :column_count].any(axis=1)
    row_count = next((index for index, row_filled in enumerate(rows_in_table) if not row_filled), row_count)
    return candidate.iloc[:row_count, :column_count]


def read_tables(source: Path, *, skip_7000: bool = False) -> dict[int, pd.DataFrame]:
    """Собирает таблицы из всех подходящих листов исходного XLSX.

    Ключ словаря — номер таблицы, значение — блок с шапкой и нумерацией.
    В каждой ячейке ищем отдельную метку вида (1000). Номер метки должен
    входить в список разрешённых номеров из названия её листа.
    """
    tables = {}
    # Считываем сохранённые результаты формул из целой книги до отбора
    # строк и столбцов. Дальше работаем со значениями в DataFrame.
    with pd.ExcelFile(source, engine="openpyxl", engine_kwargs={"data_only": True}) as source_file:
        for sheet_name in source_file.sheet_names:
            table_numbers = set(get_sheet_table_numbers(sheet_name))
            if skip_7000:
                table_numbers.discard(7000)
            if not table_numbers:
                continue

            # header=None оставляет шапку частью таблицы. dtype=object
            # сохраняет текстовые коды с ведущими нулями. na_filter=False
            # позволяет отличать пустые ячейки от текстовых обозначений.
            sheet_values = pd.read_excel(
                source_file, sheet_name=sheet_name, header=None, dtype=object, na_filter=False,
            )
            markers = []
            for row_index, row_values in enumerate(sheet_values.itertuples(index=False, name=None)):
                for column_index, value in enumerate(row_values):
                    marker = TABLE_MARKER.fullmatch(value.strip()) if isinstance(value, str) else None
                    if marker and int(marker.group(1)) in table_numbers:
                        markers.append((row_index, column_index, int(marker.group(1))))

            for marker_row, marker_column, table_number in markers:
                if table_number in tables:
                    raise ValueError(f"В исходной книге найдено несколько таблиц ({table_number}).")

                # Соседняя метка в той же строке или столбце ограничивает
                # поиск, чтобы соседние таблицы не влияли на пустые границы.
                end_row = min(
                    (row for row, column, _ in markers if row > marker_row and column == marker_column),
                    default=sheet_values.shape[0],
                )
                end_column = min(
                    (column for row, column, _ in markers if row == marker_row and column > marker_column),
                    default=sheet_values.shape[1],
                )
                # Высота шапки меняется от формы к форме. Ищем первую строку
                # с соседними кодами 2 и 3: это нумерация столбцов, а не строка данных.
                header = next(
                    (
                        (row, column)
                        for row in range(marker_row + 2, end_row)
                        for column in (marker_column + 1, marker_column + 2)
                        if column + 1 < end_column
                        and normalize_code(sheet_values.iat[row, column]) == 2
                        and normalize_code(sheet_values.iat[row, column + 1]) == 3
                    ),
                    None,
                )
                if header is None:
                    marker_address = f"{get_column_letter(marker_column + 1)}{marker_row + 1}"
                    raise ValueError(
                        f"Лист «{sheet_name}», метка ({table_number}) в {marker_address}: "
                        "под меткой не найдена строка с соседними кодами столбцов 2 и 3."
                    )
                first_row, first_column = header
                table = extract_table(
                    sheet_values.iloc[:end_row, :end_column], first_row, first_column,
                )
                if table.empty:
                    raise ValueError(f"На листе «{sheet_name}» под меткой ({table_number}) нет данных.")
                tables[table_number] = table

    if not tables:
        raise ValueError("В исходной книге не найдено ни одной таблицы с номером в скобках.")
    return tables


def normalize_code(value: object) -> Decimal | None:
    """Читает числовой код из ячейки с числом или текстом."""
    try:
        code = Decimal(str(value).strip().replace(",", "."))
    except InvalidOperation:
        return None
    return code if code.is_finite() else None


def row_code(value: object) -> str:
    """Уравнивает 1 и 1.0, сохраняя различие между кодами 2.1 и 2.10."""
    code = str(value).strip().replace(",", ".")
    return re.sub(r"^([0-9]+)\.0$", r"\1", code)


def prepare_table(
    table_number: int, source_table: pd.DataFrame, template_sheet: Worksheet, first_cell: Cell,
    rules: ConversionRules = DEFAULT_RULES,
) -> tuple[pd.DataFrame, list[str]]:
    """Возвращает блок в исходном порядке и сообщения о различиях кодов."""
    row_count, column_count = get_template_table_size(template_sheet, first_cell)
    template_codes = [
        template_sheet.cell(first_cell.row - 1, column).value
        for column in range(first_cell.column, first_cell.column + column_count)
    ]
    excluded_rows = {row_code(code) for code in rules.rows_to_remove.get(table_number, ())}
    source_row_indexes = [
        row_index
        for row_index, code in enumerate(source_table.iloc[1:, 0], start=1)
        if row_code(code) not in excluded_rows
    ]
    source_row_codes = source_table.iloc[source_row_indexes, 0].tolist()

    # В компактной форме значения из исходного столбца с кодом 3
    # разворачиваются в одну строку, сохраняя порядок исходных строк.
    horizontal = first_cell.column == 1 and row_count == 1
    if horizontal:
        report_table = source_table.iloc[source_row_indexes, [1]].T
        comparisons = [("строка → столбец", source_row_codes, template_codes, normalize_code)]
    else:
        # Первые два столбца исходного блока — номер строки и код МКБ.
        # Убираем служебные и дополнительные графы, порядок остальных сохраняем.
        excluded_columns = rules.columns_to_remove.get(table_number, ())
        source_column_indexes = [
            column_index
            for column_index, value in enumerate(source_table.iloc[0, 2:], start=2)
            if (code := normalize_code(value)) is not None and code not in excluded_columns
        ]
        report_table = source_table.iloc[source_row_indexes, source_column_indexes]
        source_column_codes = source_table.iloc[0, source_column_indexes].tolist()
        template_row_codes = [
            template_sheet.cell(row, first_cell.column - 2).value
            for row in range(first_cell.row, first_cell.row + row_count)
        ]
        comparisons = [
            ("строки", source_row_codes, template_row_codes, row_code),
            ("столбцы", source_column_codes, template_codes, normalize_code),
        ]

    if report_table.shape != (row_count, column_count):
        raise ValueError(
            f"Таблица ({table_number}): размер блока {report_table.shape}, "
            f"шаблон ожидает {(row_count, column_count)} (строки, столбцы)."
        )

    # Коды нужны для диагностики. Значения уже отобраны по позиции,
    # поэтому различия показываем пользователю в направлении ЛМС → шаблон.
    warnings = []
    for axis, source_codes, target_codes, normalize in comparisons:
        differences = [
            f"{source_code} → {target_code}"
            for source_code, target_code in zip(source_codes, target_codes, strict=True)
            if normalize(source_code) != normalize(target_code)
        ]
        if differences:
            warnings.append(f"Таблица ({table_number}), {axis}: ЛМС → шаблон — {', '.join(differences)}.")
    return report_table, warnings


def get_template_sheets(workbook, source_numbers: set[int]) -> dict[int, str]:
    """Сверяет найденные номера с числовыми именами листов шаблона."""
    template_sheets = {}
    for sheet_name in workbook.sheetnames:
        # Служебные листы с текстовыми именами не требуют исходной таблицы.
        if not re.fullmatch(r"[0-9]+", sheet_name.strip()):
            continue
        table_number = int(sheet_name)
        if table_number in template_sheets:
            raise ValueError(f"В шаблоне несколько листов для таблицы ({table_number}).")
        template_sheets[table_number] = sheet_name

    if not template_sheets:
        raise ValueError("В шаблоне нет листов с числовыми именами.")

    extra_numbers = source_numbers - template_sheets.keys()
    if extra_numbers:
        numbers = ", ".join(map(str, sorted(extra_numbers)))
        raise ValueError(f"В шаблоне нет листов для таблиц: {numbers}.")

    return template_sheets


def is_blank(cell: Cell | MergedCell) -> bool:
    """Возвращает True, если значение ячейки равно None или пустой строке."""
    return cell.value in (None, "")


def find_start(sheet: Worksheet) -> Cell:
    """Находит верхнюю левую ячейку блока данных в листе шаблона.

    Поиск идёт со второй строки, сверху вниз и слева направо.
    Подходит пустая необъединённая ячейка с заполненными соседями
    сверху и слева. В столбце A достаточно соседа сверху.
    Возвращает объект Cell с атрибутами row, column и coordinate.
    Если такой ячейки нет, выбрасывает ValueError.
    """
    for row in sheet.iter_rows(min_row=2, max_row=sheet.max_row + 1):
        for cell in row:
            if isinstance(cell, MergedCell) or not is_blank(cell):
                continue
            cell_above = sheet.cell(cell.row - 1, cell.column)
            if is_blank(cell_above):
                continue
            if cell.column == 1:
                return cell
            cell_to_left = sheet.cell(cell.row, cell.column - 1)
            if not is_blank(cell_to_left):
                return cell
    raise ValueError(f"На листе шаблона «{sheet.title}» не найдено начало блока данных.")


def get_template_table_size(sheet: Worksheet, first_cell: Cell) -> tuple[int, int]:
    """Возвращает размер блока данных в шаблоне в порядке (строки, столбцы).

    sheet — объект листа шаблона, например workbook["1000"].
    first_cell — объект верхней левой ячейки этого листа, например
    sheet["D7"]. В fill_template эту ячейку находит find_start(sheet).
    first_row и first_column — её координаты в Excel, начиная с единицы.
    column — номер столбца, чей заголовок проверяем над блоком.
    row — номер строки, чью подпись проверяем слева от блока.
    column_count и row_count — число последовательных заголовков и подписей.
    Для блока в столбце A высота считается до последней строки листа.
    Выбрасывает ValueError, если ширина или высота меньше единицы.
    """
    first_row, first_column = first_cell.row, first_cell.column

    # Заголовки столбцов идут над блоком подряд до первой пустой ячейки.
    column_count = 0
    for column in range(first_column, sheet.max_column + 1):
        if is_blank(sheet.cell(first_row - 1, column)):
            break
        column_count += 1

    # Если блок начинается в A, слева нет подписей. Берём высоту до конца листа.
    if first_column == 1:
        row_count = sheet.max_row - first_row + 1
    else:
        row_count = 0
        for row in range(first_row, sheet.max_row + 1):
            if is_blank(sheet.cell(row, first_column - 1)):
                break
            row_count += 1

    if row_count < 1 or column_count < 1:
        raise ValueError("Не удалось определить размер блока данных в шаблоне.")
    return row_count, column_count


def write_table(
    template_sheet: Worksheet, first_cell: Cell, report_table: pd.DataFrame,
    rules: ConversionRules = DEFAULT_RULES,
) -> None:
    """Проверяет блок назначения и переносит в него значения таблицы."""
    table_number = int(template_sheet.title)
    keep_blanks = table_number in rules.keep_blank_tables
    first_row, first_column = first_cell.row, first_cell.column
    report_rows, report_columns = report_table.shape

    # Сначала проверяем весь прямоугольник, чтобы не затереть заголовки,
    # служебные значения и формулы или не попасть в объединённую ячейку.
    target_rows = template_sheet.iter_rows(
        min_row=first_row, max_row=first_row + report_rows - 1,
        min_col=first_column, max_col=first_column + report_columns - 1,
    )
    for row in target_rows:
        for cell in row:
            if isinstance(cell, MergedCell) or not is_blank(cell):
                raise ValueError(
                    f"Лист шаблона «{template_sheet.title}»: блок данных пересекает "
                    f"занятую или объединённую ячейку {cell.coordinate}."
                )

    # Верхняя левая ячейка отчёта соответствует first_cell в шаблоне.
    # Остальные ячейки сохраняют положение относительно неё.
    report_values = report_table.itertuples(index=False, name=None)
    for row_number, row_values in enumerate(report_values, start=first_row):
        for column_number, value in enumerate(row_values, start=first_column):
            text = "" if pd.isna(value) else str(value).strip()
            if text == "Х":
                # Служебная метка всегда оставляет ячейку пустой.
                continue
            if not text:
                if not keep_blanks:
                    template_sheet.cell(row_number, column_number, 0)
                continue

            # Числовой текст тоже записываем как число, чтобы Excel
            # обрабатывал его так же, как обычные числовые ячейки.
            number = normalize_code(value)
            if number is None or not math.isfinite(float(number)):
                address = f"{get_column_letter(column_number)}{row_number}"
                raise ValueError(
                    f"Таблица ({template_sheet.title}), ячейка назначения {address}: "
                    f"ожидалось число, получено {text[:80]!r}."
                )
            template_sheet.cell(row_number, column_number, number)


def fill_template(
    source: Path, template: Path, output: Path, *, additional_sources: tuple[Path, ...] = (),
    rules: ConversionRules = DEFAULT_RULES,
) -> list[str]:
    """Заполняет одноимённые листы шаблона таблицами из исходной книги.

    source — промежуточный XLSX после конвертации загруженного XLS.
    template — исходная книга с шаблоном отчёта.
    output — путь, по которому будет сохранена заполненная книга.
    additional_sources — другие разделы того же отчёта.
    rules — правила переноса, выбранные для текущей загрузки.
    Возвращает предупреждения о данных, которых не хватило для заполнения.
    """
    template_workbook = load_workbook(template)
    try:
        # Форма 7000 из второго раздела переносится, если у неё есть лист назначения.
        skip_7000 = not any(
            re.fullmatch(r"0*7000", name.strip()) for name in template_workbook.sheetnames
        )
        source_tables = {}
        for source_path in (source, *additional_sources):
            tables = read_tables(source_path, skip_7000=skip_7000)
            repeated_numbers = sorted(source_tables.keys() & tables.keys())
            if repeated_numbers:
                numbers = ", ".join(map(str, repeated_numbers))
                raise ValueError(f"В загруженных файлах повторяются таблицы: {numbers}.")
            source_tables.update(tables)

        # Сверяем все номера до записи. Заполняем листы в порядке шаблона.
        template_sheets = get_template_sheets(template_workbook, set(source_tables))
        missing_numbers = template_sheets.keys() - source_tables.keys()
        warnings = []
        if rules.second_section_start is not None:
            second_section = {number for number in template_sheets if number >= rules.second_section_start}
            if second_section and second_section <= missing_numbers:
                warnings.append("В загруженных файлах не найден раздел 2.")
        if missing_numbers:
            numbers = ", ".join(map(str, sorted(missing_numbers)))
            warnings.append(f"В исходных файлах отсутствуют таблицы: {numbers}. Эти листы не заполнены.")

        for table_number, sheet_name in template_sheets.items():
            if table_number in missing_numbers:
                continue
            source_table = source_tables[table_number]
            template_sheet = template_workbook[sheet_name]
            first_cell = find_start(template_sheet)
            report_table, table_warnings = prepare_table(
                table_number, source_table, template_sheet, first_cell, rules,
            )
            warnings.extend(table_warnings)
            write_table(template_sheet, first_cell, report_table, rules)

        # Сохраняем книгу только после проверки и переноса всех таблиц.
        template_workbook.save(output)
        return warnings
    finally:
        template_workbook.close()


if __name__ == "__main__":
    try:
        # После имени скрипта идут исходные XLSX, затем шаблон и результат.
        source_path, *additional_paths, template_path, output_path = sys.argv[1:]
        warnings = fill_template(
            source=Path(source_path),
            template=Path(template_path),
            output=Path(output_path),
            additional_sources=tuple(Path(path) for path in additional_paths),
            rules=load_rules(os.environ.get("MEDSTAT_CONVERSION_RULES")),
        )
        for warning in warnings:
            print(warning)
    except ValueError as error:
        print(error)
        sys.exit(2)
