"""Чтение выбранного диапазона листа для предпросмотра."""

from contextlib import contextmanager
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException


PREVIEW_ROWS = 60
PREVIEW_CELLS = 2400
WORKSHEET_ERRORS = (BadZipFile, InvalidFileException, KeyError, IndexError, ParseError, ValueError, OSError)


@contextmanager
def open_preview_book(source):
    try:
        with ZipFile(source) as archive:
            if sum(member.file_size for member in archive.infolist()) > 256 * 1024 * 1024:
                raise ValueError("Размер распакованной книги превышает 256 МиБ.")
        book = load_workbook(source, read_only=True, data_only=True)
    except WORKSHEET_ERRORS as error:
        raise ValueError("Не удалось открыть книгу .xlsx. Проверьте формат и размер файла.") from error
    try:
        yield book
    finally:
        book.close()


def preview_sheet(source, sheet_name, row):
    with open_preview_book(source) as book:
        sheets = [sheet.title for sheet in book.worksheets]
        if not sheets:
            raise ValueError("В книге нет листов с ячейками.")
        sheet_name = sheet_name if sheet_name in sheets else sheets[0]
        sheet = book[sheet_name]
        if sheet.max_row is None or sheet.max_column is None:
            try:
                sheet.calculate_dimension(force=True)
            except WORKSHEET_ERRORS as error:
                raise ValueError("Не удалось прочитать лист.") from error
        row_count = sheet.max_row or 1
        column_count = sheet.max_column or 1
        page_size = min(PREVIEW_ROWS, max(1, PREVIEW_CELLS // column_count))
        last_row = min(row + page_size - 1, row_count)
        try:
            rows = [] if row > row_count else [
                ["" if value is None else str(value)[:1000] for value in values]
                for values in sheet.iter_rows(
                    min_row=row, max_row=last_row, min_col=1, max_col=column_count, values_only=True,
                )
            ]
        except WORKSHEET_ERRORS as error:
            raise ValueError("Не удалось прочитать лист.") from error
    return {
        "sheets": sheets,
        "sheet": sheet_name,
        "columns": [get_column_letter(index) for index in range(1, column_count + 1)],
        "rows": rows,
        "row": row,
        "next_row": last_row + 1 if rows and last_row < row_count else None,
    }
