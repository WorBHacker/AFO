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


# --- (72.7) the model's tools: a canvas made, read and changed by pieces, in a new chat (older keep theirs, D14) ---

READ_MOST = 40_000  # characters of a canvas one canvas_read gives at most - fewer to a small window's model
WHICH = {"type": "string", "description": "The canvas: its id or its name. Left out - the chat's last changed one."}
CANVAS_CREATE: dict[str, Any] = {
    "name": "canvas_create",
    "description": "Put a document beside this chat, in its canvas: the user sees it next to the talk, changes it by "
    "hand, asks to change a part. For a result meant to be kept and worked on - a plan, a letter, a report, a table "
    "- rather than told in the answer. Markdown for text; a table as CSV (kind table).",
    "parameters": {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "A short name for it."},
            "content": {"type": "string", "description": "The whole document."},
            "kind": {
                "type": "string",
                "enum": ["text", "table", "svg", "html"],
                "description": "text (Markdown, the usual), table (CSV), svg (a drawing), html (a page).",
            },
        },
        "required": ["content"],
    },
}
CANVAS_READ: dict[str, Any] = {
    "name": "canvas_read",
    "description": "Read a canvas of this chat as it is now - the user may have changed it by hand. Read it before "
    "canvas_edit.",
    "parameters": {
        "type": "object",
        "properties": {
            "canvas": WHICH,
            "from": {"type": "integer", "description": "For a long canvas: the character to read on from."},
        },
    },
}
CANVAS_EDIT: dict[str, Any] = {
    "name": "canvas_edit",
    "description": "Change a part of a canvas of this chat: the piece `old_text`, copied exactly as it stands, is "
    "replaced by `new_text` - the rest of the document stays as it is, and is not sent again. One piece a call; it "
    "must stand in the canvas once. A new version is kept: the user can bring the old one back.",
    "parameters": {
        "type": "object",
        "properties": {
            "canvas": WHICH,
            "old_text": {"type": "string", "description": "The piece to replace, exactly as in the canvas."},
            "new_text": {"type": "string", "description": "What stands there instead (empty - the piece goes)."},
            "note": {"type": "string", "description": "What was changed, in a few words, for the list of versions."},
        },
        "required": ["old_text", "new_text"],
    },
}
TOOLS = [CANVAS_CREATE, CANVAS_READ, CANVAS_EDIT]
TOOL_NAMES = frozenset(tool["name"] for tool in TOOLS)


def _which(conn: sqlite3.Connection, conversation_id: str, said: Any) -> dict[str, Any]:
    named = str(said or "").strip()
    found = of_conversation(conn, conversation_id)
    if not found:
        raise CanvasError("this chat has no canvas yet: make one with canvas_create")
    if not named:
        return get(conn, found[0]["id"])  # type: ignore[return-value]
    pick = next((c for c in found if named in (c["id"], c["title"])), None) or next(
        (c for c in found if c["title"].casefold() == named.casefold()), None)  # fmt: skip
    if pick is None:
        names = ", ".join(f"«{c['title']}» ({c['id']})" for c in found[:10])
        raise CanvasError(f"no canvas {named!r} in this chat; it has: {names}")
    return get(conn, pick["id"])  # type: ignore[return-value]


def tool_answer(conn: sqlite3.Connection, conversation_id: str, call: dict[str, Any], seen: dict[str, int],
                most: int = READ_MOST) -> tuple[str, bool, dict[str, Any] | None]:  # fmt: skip
    """A canvas tool's call: (what the model is told, an error, the canvas changed or None). `seen` - the version of
    each canvas this chat's model was last given: an edit of a canvas changed since is not done - read it again.
    `most` - the characters one canvas_read gives this model (as doc_read's, 71.4)."""
    args = call["input"] if isinstance(call["input"], dict) else {}
    try:
        if call["name"] == CANVAS_CREATE["name"]:
            made = create(conn, conversation_id, str(args.get("content") or ""), title=str(args.get("title") or ""),
                          kind=str(args.get("kind") or "text"), by="model")  # fmt: skip
            seen[made["id"]] = made["version"]
            return (f"Made the canvas «{made['title']}» (id {made['id']}, version 1): the user sees it beside the "
                    "chat.", False, made)  # fmt: skip
        found = _which(conn, conversation_id, args.get("canvas"))
        if call["name"] == CANVAS_READ["name"]:
            start = max(0, int(args.get("from") or 0)) if str(args.get("from") or "0").lstrip("-").isdigit() else 0
            text = found["content"][start : start + min(most, READ_MOST)]
            rest = len(found["content"]) - start - len(text)
            seen[found["id"]] = found["version"]
            more = f"\n\n(cut: {rest} more characters - read on with from={start + len(text)})" if rest > 0 else ""
            return (f"Canvas «{found['title']}» (id {found['id']}, version {found['version']}, {found['kind']}, "
                    f"{len(found['content'])} characters):\n\n{text}{more}", False, None)  # fmt: skip
        if seen.get(found["id"]) != found["version"]:
            said = "the user changed it since you read it" if found["id"] in seen else "you have not read it"
            return (f"not done: {said} (now version {found['version']}) - read it again with canvas_read, then make "
                    "the change in the text as it is now", True, None)  # fmt: skip
        content = replaced(found["content"], str(args.get("old_text") or ""), str(args.get("new_text") or ""))
        note = " ".join(str(args.get("note") or "").split())[:300]
        changed = save(conn, found["id"], content, found["version"], by="model", note=note)
        seen[found["id"]] = changed["version"]
        return f"Changed: canvas «{changed['title']}» is version {changed['version']} now.", False, changed
    except Stale as exc:
        return f"not done: the canvas changed meanwhile (now version {exc.live}) - read it again", True, None
    except CanvasError as exc:
        return f"not done: {exc}", True, None


# --- (72.10) a page: its picture, as Edge draws it without a window, the internet cut off ---


def snapshot_of(content: str, width: int, height: int, own_ports: set[int]) -> bytes:
    """The PNG of a page canvas (blocking): its HTML written into a folder of its own, served there and drawn by
    hub/snapshot.py - no internet, the page's scripts given their few seconds, AFO's own ports closed to it; the folder
    gone after. SnapshotError when Edge is not there or draws nothing."""
    import tempfile
    from pathlib import Path

    from . import snapshot

    with tempfile.TemporaryDirectory(prefix="afo-canvas-") as folder:
        (Path(folder) / "index.html").write_text(content, encoding="utf-8")
        return snapshot.take(snapshot.FilePage(Path(folder), "index.html"), width, height, own_ports=own_ports)
