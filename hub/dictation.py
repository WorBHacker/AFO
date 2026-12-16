"""(68.6) The person's dictation as the hub keeps it: the language it is heard in - '' while it is the window's (the
decision В3 of stage 68) - and their own words (common/own_words.py), in the settings table under one key. Read for
each recording heard (POST /v1/sound/transcribe), shown and changed by the voice's page in the window (GET/PUT
/v1/sound/dictation), carried to another computer by the settings' file (hub/portable.py)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from common import own_words, tongues
from common.i18n import tr

from . import audio_cpp
from .db import utc_now

KEY = "dictation"


def languages() -> list[str]:
    """The languages a dictation is heard in, Russian first: Russian by its own recogniser, the others by the
    recogniser of many - not one it writes in another language's letters (Lao in Thai's, 64.12)."""
    many = audio_cpp.MODELS[audio_cpp.first_of("words_all")]["languages"]
    return [code for code in tongues.NAMES if code == "ru" or (code in many and code not in audio_cpp.HEARD_AS)]


def saved(conn: sqlite3.Connection) -> dict[str, Any]:
    """{language, words} as they were kept: '' - the window's language; an entry broken in the file is left out."""
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (KEY,)).fetchone()
    found = json.loads(row[0]) if row else {}
    found = found if isinstance(found, dict) else {}
    words = [w for w in found.get("words") or [] if isinstance(w, dict) and w.get("heard") and w.get("written")]
    return {"language": str(found.get("language") or ""),
            "words": [{"heard": str(w["heard"]), "written": str(w["written"])} for w in words]}  # fmt: skip


def save(conn: sqlite3.Connection, *, language: str | None = None,
         words: list[dict[str, Any]] | None = None) -> dict[str, Any]:  # fmt: skip
    """The language, the words or both changed, checked first - a ValueError with its words for the window, and
    nothing kept; what is kept now."""
    now = saved(conn)
    if language is not None:
        if language and language not in languages():
            raise ValueError(tr("язык «{language}» диктовка не распознаёт", language=tongues.name(language)))
        now["language"] = language
    if words is not None:
        now["words"] = own_words.checked(words)
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET"
        " value = excluded.value, updated_at = excluded.updated_at",
        (KEY, json.dumps(now, ensure_ascii=False), utc_now()),
    )
    return now


def shown(conn: sqlite3.Connection) -> dict[str, Any]:
    """What the voice's page shows: the language, the words, and the languages to choose - each with the part of the
    engine of sound that hears it."""
    return {**saved(conn),
            "languages": [{"id": code, "name": tongues.name(code), "part": audio_cpp.hears(code)}
                          for code in languages()]}  # fmt: skip
