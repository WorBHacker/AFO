"""(Stage 94) «Запросы»: frequent requests kept in the hub (decision В1: they go with the settings' file, to the
overlay and the palette) - a name to call it by after «/», a title, a text with fields in braces ({язык}).

{выделенное} is the text selected in another program - the overlay's (94.5); in a chat it is asked as any other
field. Filling a request: every field must have a value, else it is refused in words. A name is lower case without
spaces (a space becomes «-»); two requests by one name - refused. The first five are AFO's own (В3, migration 109) and
may be changed or deleted like the person's."""

from __future__ import annotations

import re
import sqlite3
import uuid
from typing import Any

from common.i18n import N_, tr

from .db import utc_now

FIELD = re.compile(r"\{([^{}\n]{1,40})\}")
SELECTED = N_("выделенное")
TEXT_CHARS = 20_000


class PromptError(ValueError):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def fields(text: str) -> list[str]:
    """The fields a text asks for, in their order, each once."""
    return list(dict.fromkeys(f.strip() for f in FIELD.findall(text) if f.strip()))


def name_of(name: str) -> str:
    """The word after «/»: lower case, a space a «-», no «/» or braces."""
    found = re.sub(r"[\s]+", "-", name.strip().lower().lstrip("/"))
    return re.sub(r"[/\\{}]", "", found)[:40].strip("-")


def fill(text: str, values: dict[str, str]) -> str:
    """The request's text with its fields put in; a field with no value - refused in words."""
    wanted = fields(text)
    empty = [f for f in wanted if not str(values.get(f) or "").strip()]
    if empty:
        raise PromptError(tr("заполните поля: {fields}", fields=", ".join(empty)))
    return FIELD.sub(lambda m: str(values.get(m.group(1).strip(), m.group(0))).strip(), text)


def _row(row: Any) -> dict[str, Any]:
    out = dict(row)
    out["fields"] = fields(out["text"])
    return out


def all_of(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [_row(r) for r in conn.execute("SELECT * FROM prompts ORDER BY title")]


def get(conn: sqlite3.Connection, prompt_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM prompts WHERE id = ?", (prompt_id,)).fetchone()
    if row is None:
        raise PromptError(tr("нет такого запроса"), 404)
    return _row(row)


def save(conn: sqlite3.Connection, prompt_id: str | None, *, name: str, title: str = "", text: str) -> dict[str, Any]:
    """A request made or changed: its name fixed, a name taken by another one refused."""
    called = name_of(name)
    text = text.strip()[:TEXT_CHARS]
    if not called:
        raise PromptError(tr("у запроса должно быть имя для вызова через /"))
    if not text:
        raise PromptError(tr("у запроса должен быть текст"))
    other = conn.execute("SELECT id FROM prompts WHERE name = ? AND id IS NOT ?", (called, prompt_id)).fetchone()
    if other is not None:
        raise PromptError(tr("запрос «/{name}» уже есть", name=called), 409)
    title = " ".join((title or called).split())[:80]
    stamp = utc_now()
    if prompt_id is None:
        prompt_id = uuid.uuid4().hex[:10]
        conn.execute("INSERT INTO prompts (id, name, title, text, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                     (prompt_id, called, title, text, stamp, stamp))  # fmt: skip
    else:
        get(conn, prompt_id)
        conn.execute("UPDATE prompts SET name = ?, title = ?, text = ?, updated_at = ? WHERE id = ?",
                     (called, title, text, stamp, prompt_id))  # fmt: skip
    return get(conn, prompt_id)


def remove(conn: sqlite3.Connection, prompt_id: str) -> bool:
    return bool(conn.execute("DELETE FROM prompts WHERE id = ?", (prompt_id,)).rowcount)
