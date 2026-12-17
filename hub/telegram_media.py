"""(69.6) Files to the phone, (69.7) files and voice from it.

From the phone (69.7): a document or a photo becomes a file of the question to the chat «Telegram» (hub/attachments.py
reads it - 20 MB at most, Telegram gives a bot no bigger), its caption the question; a voice message is heard on this
computer (Sound.transcribe, 68.2, after ffmpeg makes its OGG a WAV) and the bot says back what it heard before it asks.

To the phone (69.6): the pictures and videos of a chat's answer in the chat «Telegram», the files of a report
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


def of_report(report: dict[str, Any] | None, made_root: Path | None = None,
              run_id: str = "") -> tuple[list[dict[str, Any]], list[str]]:  # fmt: skip
    """The files a task's report names: those there to send as files, and the names of those not found (the window
    shows them). (73.7) The files it made (`made`, kept in data/files/<task>) go first."""
    sent, left = [], []
    for made in (report or {}).get("made") or []:
        path = made_root / run_id / str(made.get("name") or "") if made_root is not None and run_id else None
        if path is not None and made.get("name") and path.is_file():
            sent.append({"kind": "document", "path": path, "name": path.name})
        elif made.get("name"):
            left.append(str(made["name"]))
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

# (69.7) files from the phone
TAKEN_MOST = 20 * 1024 * 1024  # Bot API's getFile: a bot is given no bigger file
TOO_BIG_IN = N_("Файл больше 20 МБ — Telegram не отдаёт ботам такие файлы; откройте его в окне AFO")


def incoming(message: dict[str, Any]) -> dict[str, Any] | None:
    """(69.7) The file in the person's message: {kind: voice, document or photo; file_id, name, size, seconds}; None -
    there is none. A photo comes in several sizes: the biggest is taken."""
    if voice := message.get("voice"):
        return {"kind": "voice", "file_id": voice["file_id"], "name": "voice.ogg",
                "size": int(voice.get("file_size") or 0), "seconds": float(voice.get("duration") or 0)}  # fmt: skip
    if document := message.get("document") or message.get("audio"):
        return {"kind": "document", "file_id": document["file_id"], "name": str(document.get("file_name") or "file"),
                "size": int(document.get("file_size") or 0)}  # fmt: skip
    if photos := message.get("photo"):
        best = max(photos, key=lambda p: int(p.get("file_size") or 0) or p.get("width", 0) * p.get("height", 0))
        return {"kind": "photo", "file_id": best["file_id"], "name": "photo.jpg",
                "size": int(best.get("file_size") or 0)}  # fmt: skip
    return None
