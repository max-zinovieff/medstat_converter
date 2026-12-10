#!/usr/bin/env python3
"""Back up the running converter's presets before deploying an update."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from hashlib import sha256


SNAPSHOT = """
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile

source = "file:/app/instance/presets/rules.sqlite3?mode=ro"
with tempfile.TemporaryDirectory() as directory:
    snapshot = Path(directory) / "rules.sqlite3"
    with closing(sqlite3.connect(source, uri=True)) as live:
        with closing(sqlite3.connect(snapshot)) as backup:
            live.backup(backup)
    sys.stdout.buffer.write(snapshot.read_bytes())
"""


def read_presets(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as database:
        if database.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise RuntimeError(f"Повреждена база SQLite: {path}")
        rules = {
            name: json.loads(rules)
            for name, rules in database.execute("SELECT name, rules FROM rule_presets")
        }
        templates = {}
        if database.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'preset_templates'"
        ).fetchone():
            templates = {
                name: (filename, sha256(workbook).digest())
                for name, filename, workbook in database.execute(
                    "SELECT preset_name, filename, workbook FROM preset_templates"
                )
            }
        return rules, templates


def back_up(directory):
    latest = directory / "rules.sqlite3"
    with tempfile.TemporaryDirectory(dir=directory) as temporary:
        candidate = Path(temporary) / "rules.sqlite3"
        with candidate.open("wb") as output:
            subprocess.run(
                ["docker", "compose", "exec", "-T", "converter", "python", "-c", SNAPSHOT],
                stdout=output,
                check=True,
            )
        presets = read_presets(candidate)
        if latest.exists() and presets == read_presets(latest):
            print(f"Правила не изменились, копия сохранена: {latest}", flush=True)
            return
        with candidate.open("rb") as snapshot:
            os.fsync(snapshot.fileno())
        candidate.replace(latest)
        print(f"Копия обновлена: {latest}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup-only", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    directory = Path.home() / "backups" / "medstat_converter"
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".deploy.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        back_up(directory)
        if not args.backup_only:
            subprocess.run(["docker", "compose", "up", "-d", "--build"], check=True)


if __name__ == "__main__":
    main()
