"""Хранение наборов правил в SQLite."""

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from .rules import initial_rules_payload, load_rules


DEFAULT_PRESET_NAME = "Форма 12"


@contextmanager
def open_presets(database: Path):
    """Создаёт хранилище и добавляет «Форму 12», если её ещё нет в базе."""
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS rule_presets (
                name TEXT PRIMARY KEY,
                rules TEXT NOT NULL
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


def get_default_preset(database: Path) -> str:
    """Возвращает актуальные правила «Форма 12» из базы."""
    with open_presets(database) as connection:
        return connection.execute(
            "SELECT rules FROM rule_presets WHERE name = ?", (DEFAULT_PRESET_NAME,),
        ).fetchone()[0]


def manage_presets(database: Path, method: str, data=None):
    """Читает, сохраняет или удаляет наборы в SQLite."""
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
            rows = connection.execute("SELECT name, rules FROM rule_presets ORDER BY name")
            return [{"name": name, "rules": json.loads(rules)} for name, rules in rows]
        if method == "POST":
            connection.execute(
                """
                INSERT INTO rule_presets (name, rules) VALUES (?, ?)
                ON CONFLICT(name) DO UPDATE SET rules = excluded.rules
                """,
                (name, rules),
            )
        else:
            connection.execute("DELETE FROM rule_presets WHERE name = ?", (name,))
    return None
