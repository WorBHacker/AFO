"""(73.3) Files a model makes in a chat - `make_file`: a Word document, a PDF, an Excel table, Markdown. The model gives
the words (Markdown; a table for Excel), the hub writes the file (hub/exporters.py): no code of the model's runs.

A file is kept with its chat in data/files/<chat>/ under its own name - two alike told apart («отчёт (2).docx») - and
goes with the chat (hub/retention.py `drop_chats_files`). Its record rides on the call's result in the message
(`{"file": {...}}`): the name, the kind, the size, the first lines - and for a PDF its first page as a picture, kept
as the chat's pictures are (data/blobs, `blob`). The window shows a card under the call (73.4): «Открыть»,
«Показать в папке», «Сохранить как…»."""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from . import attachments, documents, exporters

MAKE_FILE: dict[str, Any] = {
    "name": "make_file",
    "description": (
        "Make a file the person opens and saves: a Word document (docx), a PDF (pdf), an Excel table (xlsx) or "
        "Markdown (md). Use it when the person asks for a document, a report, a letter or a table as a file. Give the "
        "whole text in Markdown - headings (#), paragraphs, lists, tables (| a | b |); for xlsx - one Markdown table "
        "or CSV. The hub writes the file: nothing runs. The person sees it under your answer with buttons to open and "
        "save it - do not paste its text into the answer again."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "the file's name, without its ending, in the person's language"},
            "kind": {"type": "string", "enum": list(exporters.KINDS)},
            "content": {"type": "string", "description": "the file's whole text in Markdown (for xlsx: a table)"},
        },
        "required": ["name", "kind", "content"],
    },
}
TOOL_NAMES = frozenset({MAKE_FILE["name"]})
MEDIA = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "md": "text/markdown; charset=utf-8",
}
CHAT_ID = re.compile(r"[0-9A-Za-z_-]{1,64}")
LINES, LINE_CHARS = 4, 90  # the card's first lines


def made_in(conn: sqlite3.Connection, conversation_id: str) -> list[dict[str, Any]]:
    """(73.7) The files the model made in a chat or a task, in order: their records."""
    rows = conn.execute("SELECT content FROM messages WHERE conversation_id = ? AND role = 'tool'"
                        " AND content LIKE '%\"file\"%' ORDER BY seq", (conversation_id,)).fetchall()  # fmt: skip
    made = []
    for (content,) in rows:
        with contextlib.suppress(ValueError, TypeError):
            results = [b for b in json.loads(content) if isinstance(b, dict) and b.get("type") == "tool_result"]
            made += [b["file"] for b in results if isinstance(b.get("file"), dict)]
    return made


def folder_of(root: Path, conversation_id: str) -> Path:
    if not CHAT_ID.fullmatch(conversation_id or ""):
        raise ValueError(f"not a chat's id: {conversation_id!r}")
    return root / conversation_id


def path_of(root: Path, conversation_id: str, name: str) -> Path | None:
    """A chat's file by its name - only a name of that folder (no way out of it), and only one that is there."""
    if not CHAT_ID.fullmatch(conversation_id or "") or not name or name != Path(name).name or name.startswith("."):
        return None
    path = root / conversation_id / name
    return path if path.is_file() else None


def _free(folder: Path, name: str) -> Path:
    path, n = folder / name, 1
    stem, ending = Path(name).stem, Path(name).suffix
    while path.exists():
        n += 1
        path = folder / f"{stem} ({n}){ending}"
    return path


def first_lines(name: str, data: bytes) -> list[str]:
    """What the card shows of a file: its first lines, as stage 71 reads the file."""
    try:
        found = documents.read(name, data)
    except documents.DocumentError:
        return []
    text = found.text() if found is not None else data[:4000].decode("utf-8", "replace")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return [line if len(line) <= LINE_CHARS else line[: LINE_CHARS - 1] + "…" for line in lines[:LINES]]


def write(root: Path, blobs: Path | None, conversation_id: str, title: str, kind: str, data: bytes) -> dict[str, Any]:
    """The file in its chat's folder; its record for the message (`file`)."""
    folder = folder_of(root, conversation_id)
    folder.mkdir(parents=True, exist_ok=True)
    path = _free(folder, exporters.safe_name(title, kind))
    path.write_bytes(data)
    made: dict[str, Any] = {"name": path.name, "kind": kind, "size": len(data), "media_type": MEDIA[kind],
                            "lines": first_lines(path.name, data)}  # fmt: skip
    if kind == "pdf" and blobs is not None:
        with contextlib.suppress(documents.DocumentError):  # no picture of its first page: the card shows its lines
            made["blob"] = attachments.keep(blobs, documents.picture(data, 1))
    return made


async def make(root: Path | None, blobs: Path | None, conversation_id: str,
               call: dict[str, Any]) -> tuple[str, bool, dict[str, Any]]:  # fmt: skip
    """make_file's call: the file written, words for the model, the record for the message."""
    args = call.get("input") if isinstance(call.get("input"), dict) else {}
    kind = str(args.get("kind") or "").strip().lower().lstrip(".")
    content, name = args.get("content"), args.get("name")
    if root is None:
        return "not done: files are not kept in this hub", True, {}
    if kind not in exporters.KINDS:
        return f"not done: kind must be one of {', '.join(exporters.KINDS)} - not {kind!r}", True, {}
    if not isinstance(content, str) or not content.strip():
        return "not done: content is empty - give the file's whole text in Markdown", True, {}
    title = (name if isinstance(name, str) else "").strip() or exporters.title_of(content)
    try:
        data = await asyncio.to_thread(exporters.export, content, kind, title)
    except exporters.ExportError as exc:
        return f"not done: {exc}", True, {}
    made = await asyncio.to_thread(write, root, blobs, conversation_id, title, kind, data)
    size = f"{made['size'] / 1024:.0f} KB" if made["size"] >= 1024 else f"{made['size']} bytes"
    said = (f"file made: {made['name']} ({kind}, {size}). The person sees it under your answer with buttons to open "
            "and save it - say in a line what is in it; do not paste its text again.")  # fmt: skip
    return said, False, {"file": made}
