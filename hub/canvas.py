"""(72.1) A chat's canvas: a document beside the talk - Markdown text, a table (CSV), later a picture (SVG) or a page
(HTML) - changed piece by piece, each change a version with who made it and why: the person's hand, a selection
rewritten (72.5), the model's own edit (72.7), an older version brought back.

Every change names the version it was made from (`base`): a change from a version that is no longer the live one is
refused - «Текст уже изменился — перечитайте» - and overwrites nothing (the person and the model at once, two
windows). The text of every version is in the base (migration 093): the chat's deletion takes the canvas with it,
and the cleanup of data/snapshots has nothing of it to miss; past KEPT versions the oldest go, never the live one. A
canvas is MOST_CHARS at most, as the editor's file is."""

from __future__ import annotations

import sqlite3
import uuid
from typing import Any

from common.i18n import N_, tr

from .db import utc_now

KINDS = ("text", "table", "svg", "html")
MOST_CHARS = 1_000_000
KEPT = 100  # versions of a canvas: the oldest past it go
TITLE_CHARS = 80
STALE = N_("Текст уже изменился — перечитайте")


class CanvasError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


class Stale(CanvasError):
    """A change from a version that is no longer the live one."""

    def __init__(self, live: int):
        super().__init__(tr(STALE), 409)
        self.live = live


def title_of(content: str, kind: str = "text") -> str:
    """A canvas's name when none is given: its first heading or line, cut."""
    for line in content.splitlines():
        words = " ".join(line.strip().lstrip("#").strip(" *_`>-").split())
        if words and not (kind == "svg" and words.startswith("<")):
            return words if len(words) <= TITLE_CHARS else words[: TITLE_CHARS - 1].rstrip() + "…"
    return tr("Холст")


def _checked(content: str, kind: str) -> str:
    if kind not in KINDS:
        raise CanvasError(tr("нет такого вида холста: {kind}", kind=kind))
    if len(content) > MOST_CHARS:
        raise CanvasError(tr("холст длиннее {count} знаков — разделите его", count=f"{MOST_CHARS:,}".replace(",", " ")),
                          413)  # fmt: skip
    return content


def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def get(conn: sqlite3.Connection, canvas_id: str) -> dict[str, Any] | None:
    """The canvas with its live version's text."""
    return _row(conn.execute(
        "SELECT c.*, v.content, v.by, v.note FROM canvases c JOIN canvas_versions v ON v.canvas_id = c.id AND"
        " v.number = c.version WHERE c.id = ?", (canvas_id,)).fetchone())  # fmt: skip


def of_conversation(conn: sqlite3.Connection, conversation_id: str) -> list[dict[str, Any]]:
    """A chat's canvases, the last changed first - without their text."""
    query = ("SELECT id, conversation_id, kind, title, version, created_at, updated_at FROM canvases"
             " WHERE conversation_id = ? ORDER BY updated_at DESC, rowid DESC")  # fmt: skip
    rows = conn.execute(query, (conversation_id,))
    return [dict(r) for r in rows.fetchall()]


def create(conn: sqlite3.Connection, conversation_id: str, content: str, *, title: str = "", kind: str = "text",
           by: str = "person", note: str = "") -> dict[str, Any]:  # fmt: skip
    _checked(content, kind)
    if conn.execute("SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)).fetchone() is None:
        raise CanvasError(tr("нет такого чата"), 404)
    canvas_id = uuid.uuid4().hex[:12]
    name = " ".join(title.split())[:TITLE_CHARS] or title_of(content, kind)
    now = utc_now()
    conn.execute("INSERT INTO canvases (id, conversation_id, kind, title, version, created_at, updated_at) VALUES"
                 " (?, ?, ?, ?, 1, ?, ?)", (canvas_id, conversation_id, kind, name, now, now))  # fmt: skip
    conn.execute("INSERT INTO canvas_versions (canvas_id, number, content, by, note, created_at) VALUES"
                 " (?, 1, ?, ?, ?, ?)", (canvas_id, content, by, note[:300], now))  # fmt: skip
    return get(conn, canvas_id)  # type: ignore[return-value]


def save(conn: sqlite3.Connection, canvas_id: str, content: str, base: int, *, by: str = "person",
         note: str = "") -> dict[str, Any]:  # fmt: skip
    """A new version from `base`, the live one; Stale when another came meanwhile. The same text again - no new
    version."""
    canvas = get(conn, canvas_id)
    if canvas is None:
        raise CanvasError(tr("нет такого холста"), 404)
    if int(base) != canvas["version"]:
        raise Stale(canvas["version"])
    _checked(content, canvas["kind"])
    if content == canvas["content"]:
        return canvas
    number, now = canvas["version"] + 1, utc_now()
    conn.execute("INSERT INTO canvas_versions (canvas_id, number, content, by, note, created_at) VALUES"
                 " (?, ?, ?, ?, ?, ?)", (canvas_id, number, content, by, note[:300], now))  # fmt: skip
    conn.execute("UPDATE canvases SET version = ?, updated_at = ? WHERE id = ?", (number, now, canvas_id))
    conn.execute("DELETE FROM canvas_versions WHERE canvas_id = ? AND number <= ?", (canvas_id, number - KEPT))
    return get(conn, canvas_id)  # type: ignore[return-value]


def rename(conn: sqlite3.Connection, canvas_id: str, title: str) -> dict[str, Any]:
    name = " ".join(title.split())[:TITLE_CHARS]
    if not name:
        raise CanvasError(tr("у холста должно быть имя"))
    if not conn.execute("UPDATE canvases SET title = ? WHERE id = ?", (name, canvas_id)).rowcount:
        raise CanvasError(tr("нет такого холста"), 404)
    return get(conn, canvas_id)  # type: ignore[return-value]


def versions(conn: sqlite3.Connection, canvas_id: str) -> list[dict[str, Any]]:
    """Its versions, the newest first: number, who, why, when, how long."""
    rows = conn.execute("SELECT number, by, note, created_at, length(content) AS chars FROM canvas_versions"
                        " WHERE canvas_id = ? ORDER BY number DESC", (canvas_id,))  # fmt: skip
    return [dict(r) for r in rows.fetchall()]


def version(conn: sqlite3.Connection, canvas_id: str, number: int) -> str:
    row = conn.execute("SELECT content FROM canvas_versions WHERE canvas_id = ? AND number = ?",
                       (canvas_id, int(number))).fetchone()  # fmt: skip
    if row is None:
        raise CanvasError(tr("нет такой версии холста"), 404)
    return row["content"]


def restore(conn: sqlite3.Connection, canvas_id: str, number: int, base: int) -> dict[str, Any]:
    """An older version brought back - as a new version: the ones after it stay."""
    content = version(conn, canvas_id, number)
    return save(conn, canvas_id, content, base, by="restore", note=tr("возвращена версия {number}", number=number))


def delete(conn: sqlite3.Connection, canvas_id: str) -> dict[str, Any] | None:
    canvas = get(conn, canvas_id)
    if canvas is not None:
        conn.execute("DELETE FROM canvases WHERE id = ?", (canvas_id,))
    return canvas


def replaced(content: str, old: str, new: str) -> str:
    """(72.7) The text with one piece put in another's place - the model's edit without the whole text sent back;
    CanvasError when the piece is not there, or is there more than once (then it says more of it)."""
    if not old:
        raise CanvasError("`old_text` is empty: say the piece to replace")
    found = content.count(old)
    if found == 0:
        raise CanvasError("the piece is not in the canvas as written: read it again (canvas_read) and copy it exactly")
    if found > 1:
        raise CanvasError(f"the piece is in the canvas {found} times: give more of the text around it")
    return content.replace(old, new, 1)
