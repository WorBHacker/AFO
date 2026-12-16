"""(69.6) Files to the phone: the pictures and videos of a chat's answer in the chat «Telegram», the files of a report
of a task begun from Telegram. A picture goes as a photo (Bot API: 10 MB at most), a bigger one as a file; a video
filmed with sound as a video (its MP4 beside the copy, hub/retention.py), a silent one as its WebP file; a file -
50 MB at most. What Telegram does not take is said in words: «заберите в окне».

The pictures of an answer are its tool results that kept one (generate_image, generate_video, page_snapshot,
page_check: `blob` in data/blobs, hub/chat.py)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from common.i18n import N_, tr

from . import store

PHOTO_MOST = 10 * 1024 * 1024  # Bot API's sendPhoto
FILE_MOST = 50 * 1024 * 1024  # Bot API's sendDocument, sendVideo
TOO_BIG = N_("Файл «{name}» ({size} МБ) больше, чем принимает Telegram, — заберите его в окне AFO")
SUFFIXES = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif"}


def of_answer(conn: sqlite3.Connection, blobs: Path | None, conversation_id: str, after: int) -> list[dict[str, Any]]:
    """The pictures and videos the chat's answer made after the message `after` (the question): each {kind: photo,
    video or document, path, name}, in the order made."""
    if blobs is None:
        return []
    out: list[dict[str, Any]] = []
    for message in store.get_messages(conn, conversation_id):
        if message.id <= after or message.role != "tool":
            continue
        for block in message.content:
            name = str(block.get("blob") or "")
            if block.get("type") != "tool_result" or block.get("error") or len(name) != 64 or not name.isalnum():
                continue
            kind, path = str(block.get("media_type") or "image/png"), blobs / name
            if kind == "image/webp" and block.get("sound") and (blobs / f"{name}.mp4").exists():  # a film with sound
                out.append({"kind": "video", "path": blobs / f"{name}.mp4", "name": "video.mp4"})
            elif kind == "image/webp" and str(block.get("name") or "").endswith("video"):  # a silent film: its WebP
                out.append({"kind": "document", "path": path, "name": "video.webp"})
            elif path.exists():
                out.append({"kind": "photo", "path": path, "name": f"picture{SUFFIXES.get(kind, '.png')}"})
    return out


def of_report(report: dict[str, Any] | None) -> tuple[list[dict[str, Any]], list[str]]:
    """The files a task's report names: those there to send as files, and the names of those not found (the window
    shows them)."""
    sent, left = [], []
    for item in (report or {}).get("files") or []:
        path = Path(str(item))
        if path.is_absolute() and path.is_file():
            sent.append({"kind": "document", "path": path, "name": path.name})
        else:
            left.append(str(item))
    return sent, left


def fits(item: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """How the file goes: the item as sent (a photo too big for a photo goes as a file), or None and the words why
    it does not."""
    try:
        size = item["path"].stat().st_size
    except OSError:
        return None, tr("Файл «{name}» не найден — он в окне AFO", name=item["name"])
    if item["kind"] == "photo" and size > PHOTO_MOST:
        item = {**item, "kind": "document"}
    if size > FILE_MOST:
        return None, tr(TOO_BIG, name=item["name"], size=f"{size / 1024 / 1024:.1f}")
    return item, ""


FIELDS = {"photo": ("sendPhoto", "photo"), "video": ("sendVideo", "video"), "document": ("sendDocument", "document")}
