"""Параметры переноса, общие для формы загрузки и модуля конвертации."""

import json
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path


def initial_rules_payload() -> str:
    """Читает исходные настройки «Форма 12» для заполнения новой базы."""
    return Path(__file__).with_name("form12_rules.json").read_text(encoding="utf-8")


@dataclass(frozen=True)
class ConversionRules:
    # None означает, что форма целиком содержится в одном файле.
    second_section_start: int | None
    rows_to_remove: dict[int, set[str]]
    columns_to_remove: dict[int, set[Decimal]]
    keep_blank_tables: set[int]


def load_rules(payload: str | None = None) -> ConversionRules:
    """Проверяет пользовательский набор или возвращает стандартные правила."""
    if payload is None:
        payload = initial_rules_payload()
    if len(payload) > 16_000:
        raise ValueError("Набор настроек слишком большой.")
    try:
        data = json.loads(payload)
    except (ValueError, RecursionError) as error:
        raise ValueError("Не удалось прочитать настройки конвертации.") from error
    if not isinstance(data, dict) or set(data) != {"second_section_start", "tables"}:
        raise ValueError("Неверный формат настроек конвертации.")

    second_section_start = data["second_section_start"]
    if second_section_start is not None and (
        type(second_section_start) is not int or not 1 <= second_section_start <= 99999
    ):
        raise ValueError("Начало второго раздела должно быть целым числом от 1 до 99999.")

    tables = data["tables"]
    if not isinstance(tables, list) or len(tables) > 100:
        raise ValueError("Можно задать настройки максимум для 100 таблиц.")

    rows_to_remove = {}
    columns_to_remove = {}
    keep_blank_tables = set()
    for table in tables:
        if not isinstance(table, dict) or set(table) - {"keep_blank"} != {"number", "rows", "columns"}:
            raise ValueError("Неверный формат настроек таблицы.")
        number = table["number"]
        if type(number) is not int or not 1 <= number <= 99999 or number in rows_to_remove:
            raise ValueError("Номера таблиц должны быть уникальными целыми числами от 1 до 99999.")
        keep_blank = table.get("keep_blank", False)
        if type(keep_blank) is not bool:
            raise ValueError(f"Таблица {number}. Неверная настройка пропусков.")
        if keep_blank:
            keep_blank_tables.add(number)
        for field, label, pattern in (
            ("rows", "строк", r"[0-9]+(?:\.[0-9]+)*"),
            ("columns", "столбцов", r"[0-9]+(?:\.[0-9]+)?"),
        ):
            codes = table[field]
            if not isinstance(codes, list) or any(
                not isinstance(code, str) or len(code) > 32 or not re.fullmatch(pattern, code)
                for code in codes
            ):
                raise ValueError(f"Таблица {number}. Проверьте коды {label}.")
        rows_to_remove[number] = set(table["rows"])
        columns_to_remove[number] = {Decimal(code) for code in table["columns"]}
    return ConversionRules(second_section_start, rows_to_remove, columns_to_remove, keep_blank_tables)
