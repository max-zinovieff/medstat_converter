"""Хранение наборов правил в SQLite."""

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from .rules import initial_rules_payload, load_rules


DEFAULT_PRESET_NAME = "Форма 12"
DEFAULT_TEMPLATE = (
    Path(__file__).resolve().parents[1] / "workbook_templates"
    / "Сведения о числе заболеваний, зарег. у пациентов, прож. в районе обслуживания.xlsx"
)


@contextmanager
def open_presets(database: Path):
    """Создаёт хранилище и добавляет «Форму 12», если её ещё нет в базе."""
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS rule_presets (
                name TEXT PRIMARY KEY,
                rules TEXT NOT NULL
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS preset_templates (
                preset_name TEXT PRIMARY KEY REFERENCES rule_presets(name) ON DELETE CASCADE,
                filename TEXT NOT NULL,
                workbook BLOB NOT NULL
            )
        """)
        if not connection.execute(
            "SELECT 1 FROM rule_presets WHERE name = ?", (DEFAULT_PRESET_NAME,),
        ).fetchone():
            connection.execute(
                "INSERT OR IGNORE INTO rule_presets (name, rules) VALUES (?, ?)",
                (DEFAULT_PRESET_NAME, initial_rules_payload()),
            )
        yield connection


def get_preset(database: Path, name: str, *, include_template: bool = True):
    """Читает согласованную пару правил и шаблона."""
    with open_presets(database) as connection:
        template_field = "t.workbook" if include_template else "NULL"
        row = connection.execute(
            f"""SELECT p.rules, {template_field} FROM rule_presets p
                LEFT JOIN preset_templates t ON t.preset_name = p.name
                WHERE p.name = ?""",
            (name,),
        ).fetchone()
        if row is None:
            raise ValueError("Набор правил не найден.")
        rules, workbook = row
        if include_template and workbook is None and name == DEFAULT_PRESET_NAME:
            workbook = DEFAULT_TEMPLATE.read_bytes()
        return rules, workbook


def manage_presets(database: Path, method: str, data=None, template=None):
    if method != "GET":
        if not isinstance(data, dict) or not isinstance(data.get("name"), str):
            raise ValueError("Укажите название набора.")
        name = data["name"].strip()
        if not name or len(name) > 80:
            raise ValueError("Название должно содержать от 1 до 80 символов.")
        if name.casefold() == DEFAULT_PRESET_NAME.casefold():
            if method == "DELETE":
                raise ValueError("Набор «Форма 12» используется по умолчанию и не удаляется.")
            name = DEFAULT_PRESET_NAME
        if method == "POST":
            rules = json.dumps(data.get("rules"), ensure_ascii=False)
            load_rules(rules)

    with open_presets(database) as connection:
        if method == "GET":
            rows = connection.execute("""
                SELECT p.name, p.rules, t.filename FROM rule_presets p
                LEFT JOIN preset_templates t ON t.preset_name = p.name ORDER BY p.name
            """)
            return [
                {
                    "name": name,
                    "rules": json.loads(rules),
                    "template_name": filename or (DEFAULT_TEMPLATE.name if name == DEFAULT_PRESET_NAME else None),
                }
                for name, rules, filename in rows
            ]
        if method == "POST":
            connection.execute(
                """
                INSERT INTO rule_presets (name, rules) VALUES (?, ?)
                ON CONFLICT(name) DO UPDATE SET rules = excluded.rules
                """,
                (name, rules),
            )
            if template:
                connection.execute("""
                    INSERT INTO preset_templates (preset_name, filename, workbook) VALUES (?, ?, ?)
                    ON CONFLICT(preset_name) DO UPDATE SET
                        filename = excluded.filename, workbook = excluded.workbook
                """, (name, *template))
            else:
                source = data.get("source_name")
                if isinstance(source, str) and source != name:
                    connection.execute("""
                        INSERT OR IGNORE INTO preset_templates (preset_name, filename, workbook)
                        SELECT ?, filename, workbook FROM preset_templates WHERE preset_name = ?
                    """, (name, source))
                    if source == DEFAULT_PRESET_NAME and not connection.execute(
                        "SELECT 1 FROM preset_templates WHERE preset_name = ?", (name,),
                    ).fetchone():
                        connection.execute(
                            "INSERT INTO preset_templates VALUES (?, ?, ?)",
                            (name, DEFAULT_TEMPLATE.name, DEFAULT_TEMPLATE.read_bytes()),
                        )
        else:
            connection.execute("DELETE FROM rule_presets WHERE name = ?", (name,))
    return None
