"""Numbered SQL migrations: hub/db/migrations/NNN_name.sql, each applied once, in its own transaction."""

from __future__ import annotations

import re
import sqlite3
from importlib import resources

from common.i18n import N_, tr

_FILE_NAME = re.compile(r"^(\d{3})_([a-z0-9_]+)\.sql$")

_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version    INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
)
"""


def available_migrations() -> list[tuple[int, str, str]]:
    """(version, name, sql) for every migration file, in order."""
    found = []
    for entry in (resources.files("hub.db") / "migrations").iterdir():
        match = _FILE_NAME.match(entry.name)
        if match:
            found.append((int(match.group(1)), match.group(2), entry.read_text(encoding="utf-8")))
    found.sort()
    versions = [version for version, _, _ in found]
    if len(set(versions)) != len(versions):
        raise RuntimeError(f"two migration files share a number: {versions}")
    return found


def current_version(conn: sqlite3.Connection) -> int:
    conn.execute(_CREATE_TABLE)
    return conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()[0]


class SchemaMismatch(RuntimeError):
    """The database is not this program's (the audit of internal errors, ВО110): a newer AFO brought it up, or
    another build of AFO did - old code on a new schema writes wrong data silently. Said in the person's words, with
    the way back."""


NEWER = N_("база данных новее этой программы: в ней схема {have}, а программа знает только до {top} — её обновила "
           "более новая AFO. Запустите ту AFO или верните копию базы, сделанную до обновления: python -m hub db "
           "restore (копии «before-v…»)")  # fmt: skip
OTHER = N_("база данных обновлена другой сборкой AFO: обновление {version} в ней — «{theirs}», а у этой программы — "
           "«{ours}». Запустите ту сборку или верните копию базы: python -m hub db restore")  # fmt: skip


def check(conn: sqlite3.Connection) -> None:
    """SchemaMismatch when the database is ahead of the program, or a migration it has went by another name than
    the program's of that number (two builds each with their own 070): the numbers alone said nothing of it."""
    known = available_migrations()
    have = current_version(conn)
    if have > known[-1][0]:
        raise SchemaMismatch(tr(NEWER, have=have, top=known[-1][0]))
    names = dict(conn.execute("SELECT version, name FROM schema_migrations").fetchall())
    for version, name, _sql in known:
        if names.get(version, name) != name:
            raise SchemaMismatch(tr(OTHER, version=f"{version:03d}", theirs=names[version], ours=name))


def migrate(conn: sqlite3.Connection) -> list[int]:
    """Applies the migrations the database does not have yet; returns their versions. A database that is not this
    program's is refused first (`check`). Not only those past its last one: two branches may number theirs at the same
    time, and a database that had the later number first (a trial copy's) would never get the earlier ones."""
    check(conn)
    has = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}
    applied = []
    for version, name, sql in available_migrations():
        if version in has:
            continue
        # name matches [a-z0-9_]+, so it is safe inside the script
        record = f"INSERT INTO schema_migrations (version, name) VALUES ({version}, '{name}');"
        script = f"BEGIN IMMEDIATE;\n{sql}\n{record}\nCOMMIT;"
        try:
            conn.executescript(script)
        except sqlite3.Error:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        applied.append(version)
    return applied
