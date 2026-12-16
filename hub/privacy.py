"""(67.0) «Только локальные модели» - the shared decision О1 (В1 of stage 67): with it on, no request of the hub goes to
a cloud model - a chat and its spare model, the judge and the goals, agents, the project cards, the editor, Ctrl+I,
the outside programs over the hub's OpenAI-like address, the Studio's director, Claude Code in a chat. One switch for
the whole hub, kept in the settings table; the gateway holds it (`Gateway.local_only`, read at the hub's start) and
refuses at its one gate, `Gateway.resolve`, which every request to a model passes - none is missed by being forgotten
in its own place. A llama-swap at another address counts as the cloud here, as everywhere (D46)."""

from __future__ import annotations

import json
import sqlite3

from common.i18n import tr

from .db import utc_now

KEY = "privacy.local_only"


def saved(conn: sqlite3.Connection) -> bool:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (KEY,)).fetchone()
    return bool(json.loads(row[0])) if row else False


def store(conn: sqlite3.Connection, on: bool) -> bool:
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET"
        " value = excluded.value, updated_at = excluded.updated_at",
        (KEY, json.dumps(bool(on)), utc_now()),
    )
    return bool(on)


def refusal(model: str) -> str:
    """The words of a cloud model not asked: `model` - its name, or its id where the name is not at hand."""
    return tr("Включено «Только локальные модели»: облачная модель {model} не используется", model=model)
