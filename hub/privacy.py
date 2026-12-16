"""(67.0) «Только локальные модели» - the shared decision О1 (В1 of stage 67): with it on, no request of the hub goes to
a cloud model - a chat and its spare model, the judge and the goals, agents, the project cards, the editor, Ctrl+I,
the outside programs over the hub's OpenAI-like address, the Studio's director, Claude Code in a chat. One switch for
the whole hub, kept in the settings table; the gateway holds it (`Gateway.local_only`, read at the hub's start) and
refuses at its one gate, `Gateway.resolve`, which every request to a model passes - none is missed by being forgotten
in its own place. A llama-swap at another address counts as the cloud here, as everywhere (D46).

(69.8) Telegram's servers are a cloud too: what a chat or a task over a project closed to the cloud (D10) says - an
answer, an agent's question or notice, its plan, its report, a goal's detail - does not go there; nor anything's words
while «В Telegram только уведомления» is on (`telegram.notices_only`, В4 of stage 69): the phone hears that something
is ready or waits, and the words stay in the window. That switch is the Telegram's own, apart from «Только локальные
модели»: a local model's answer is not a request to a cloud model, but its words on the phone are on Telegram's
servers - the person decides each."""

from __future__ import annotations

import json
import sqlite3

from common.i18n import tr

from .db import utc_now

KEY = "privacy.local_only"
NOTICES_KEY = "telegram.notices_only"  # (69.8) «В Telegram только уведомления»


def _get(conn: sqlite3.Connection, key: str) -> bool:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return bool(json.loads(row[0])) if row else False


def _put(conn: sqlite3.Connection, key: str, on: bool) -> bool:
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET"
        " value = excluded.value, updated_at = excluded.updated_at",
        (key, json.dumps(bool(on)), utc_now()),
    )
    return bool(on)


def saved(conn: sqlite3.Connection) -> bool:
    return _get(conn, KEY)


def store(conn: sqlite3.Connection, on: bool) -> bool:
    return _put(conn, KEY, on)


def notices_only(conn: sqlite3.Connection) -> bool:
    """(69.8) «В Telegram только уведомления» is on."""
    return _get(conn, NOTICES_KEY)


def store_notices_only(conn: sqlite3.Connection, on: bool) -> bool:
    return _put(conn, NOTICES_KEY, on)


def closed(conn: sqlite3.Connection, conversation_id: str | None) -> bool:
    """(69.8) Whether a chat or a task works over a project closed to the cloud (D10)."""
    if not conversation_id:
        return False
    query = ("SELECT 1 FROM conversation_projects cp JOIN projects p ON p.id = cp.project_id"
             " WHERE cp.conversation_id = ? AND p.cloud_ok = 0 LIMIT 1")  # fmt: skip
    return conn.execute(query, (conversation_id,)).fetchone() is not None


def outward(conn: sqlite3.Connection, conversation_id: str | None) -> bool:
    """(69.8) Whether the words of a chat or a task may go to Telegram: the switch «В Telegram только уведомления» is
    off and no project it works over is closed to the cloud."""
    return not notices_only(conn) and not closed(conn, conversation_id)


def refusal(model: str) -> str:
    """The words of a cloud model not asked: `model` - its name, or its id where the name is not at hand."""
    return tr("Включено «Только локальные модели»: облачная модель {model} не используется", model=model)
