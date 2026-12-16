"""Database helpers for the model catalog, conversations, messages and usage (schema in db/migrations)."""

from __future__ import annotations

import contextlib
import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any

from . import fit, model_settings
from .db import utc_now
from .gateway import Model
from .gateway.base import on_day

# --- models catalog ---


def today() -> date:
    """The day a catalog row's dated prices are read on (tests set it)."""
    return date.today()


def upsert_model(conn: sqlite3.Connection, model: Model) -> None:
    conn.execute(
        """
        INSERT INTO models (id, provider, model_ref, name, locality, capabilities, prices, enabled, updated_at)
        VALUES (:id, :provider, :model_ref, :name, :locality, :caps, :prices, 1, :now)
        ON CONFLICT (id) DO UPDATE SET
            provider = excluded.provider, model_ref = excluded.model_ref, name = excluded.name,
            locality = excluded.locality, capabilities = excluded.capabilities,
            prices = excluded.prices, enabled = 1, updated_at = excluded.updated_at
        """,
        {
            "id": model.id,
            "provider": model.provider,
            "model_ref": model.model_ref,
            "name": model.name,
            "locality": model.locality,
            "caps": json.dumps(model.capabilities, ensure_ascii=False),
            "prices": json.dumps(model.prices),
            "now": utc_now(),
        },
    )


def disable_models_except(conn: sqlite3.Connection, provider: str, keep_ids: list[str]) -> int:
    """The provider's models it no longer lists stay in the table (old messages and usage name them) but are
    no longer offered."""
    marks = ",".join("?" * len(keep_ids))
    where = f"provider = ? AND enabled = 1 AND id NOT IN ({marks})" if keep_ids else "provider = ? AND enabled = 1"
    return conn.execute(
        f"UPDATE models SET enabled = 0, updated_at = ? WHERE {where}", (utc_now(), provider, *keep_ids)
    ).rowcount


def list_models(conn: sqlite3.Connection, *, enabled_only: bool = True) -> list[dict[str, Any]]:
    """The catalog as the user set it (D39): their names, prices and capabilities over the provider's, `hidden` for
    the ones not to offer in the picker (still listed: the window's model settings show them all)."""
    where = "WHERE enabled = 1" if enabled_only else ""
    rows = conn.execute(f"SELECT * FROM models {where} ORDER BY locality, id").fetchall()
    found = model_settings.all_current(conn)
    out = []
    for row in rows:
        number, settings = found.get(row["id"], (0, {}))
        out.append(model_settings.overlay(_model_row(row), settings, number))
    return out


def get_model(conn: sqlite3.Connection, model_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM models WHERE id = ?", (model_id,)).fetchone()
    if row is None:
        return None
    number, settings = model_settings.current(conn, model_id)
    return model_settings.overlay(_model_row(row), settings, number)


def rename_model_references(conn: sqlite3.Connection, model_id: str, new_id: str) -> None:
    """A model under a new id (36.1): every column that names a model - its settings, usage, messages, agents, goals -
    follows it. The catalog's own row is replaced by the next sync."""
    tables = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall()
    for (table,) in tables:
        for column in (c[1] for c in conn.execute(f'PRAGMA table_info("{table}")').fetchall()):
            if column.endswith("model_id"):
                conn.execute(f'UPDATE "{table}" SET "{column}" = ? WHERE "{column}" = ?', (new_id, model_id))


def _model_row(row: sqlite3.Row) -> dict[str, Any]:
    """A stored row - its price as of today: a dated change it carries switches on its day (stage 20.1)."""
    return on_day({
        "id": row["id"],
        "provider": row["provider"],
        "model_ref": row["model_ref"],
        "name": row["name"],
        "locality": row["locality"],
        "capabilities": json.loads(row["capabilities"]),
        "prices": json.loads(row["prices"]),
        "enabled": bool(row["enabled"]),
    }, today())  # fmt: skip


# --- conversations and messages ---


@dataclass(frozen=True)
class MessageRow:
    id: int
    seq: int
    role: str
    model_id: str | None
    content: list[dict[str, Any]]
    created_at: str
    provider_raw: dict[str, Any] | None = None  # for the gateway only; clients get `content`

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "seq": self.seq,
            "role": self.role,
            "model_id": self.model_id,
            "content": self.content,
            "created_at": self.created_at,
        }


def create_conversation(conn: sqlite3.Connection, *, kind: str = "chat", title: str = "",
                        home_project: str | None = None, client_id: str | None = None) -> str:  # fmt: skip
    """`home_project`: a session of that project (begun in «Проекты», 2026-10-28) - it lives there, not in «Чаты».
    `client_id`: a client other than the window that began it - it sees and continues only its own (D46)."""
    cid = uuid.uuid4().hex
    conn.execute("INSERT INTO conversations (id, kind, title, home_project, client_id) VALUES (?, ?, ?, ?, ?)",
                 (cid, kind, title, home_project or None, client_id))  # fmt: skip
    if home_project:  # its project is attached from the start
        conn.execute("INSERT OR IGNORE INTO conversation_projects (conversation_id, project_id) VALUES (?, ?)",
                     (cid, home_project))  # fmt: skip
    return cid


def conversation_exists(conn: sqlite3.Connection, conversation_id: str) -> bool:
    return conn.execute("SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)).fetchone() is not None


def conversation_owner(conn: sqlite3.Connection, conversation_id: str) -> str | None:
    """The client that began it, other than the window; None for the window's (and the hub's) own."""
    row = conn.execute("SELECT client_id FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
    return row["client_id"] if row else None


def owned_conversations(conn: sqlite3.Connection, client_id: str) -> set[str]:
    return {r["id"] for r in conn.execute("SELECT id FROM conversations WHERE client_id = ?", (client_id,))}


def get_title(conn: sqlite3.Connection, conversation_id: str) -> str | None:
    row = conn.execute("SELECT title FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
    return row["title"] if row else None


def last_error(conn: sqlite3.Connection, conversation_id: str) -> dict[str, Any] | None:
    """The error the chat's last answer ended with, while nothing is stored in the chat after it (the «Чаты» audit,
    Ч2). An error is kept as an event only (`chat.error`) - a chat read after it had a question with nothing under
    it. Only the errors' own events are looked through (the index by type), from the chat's last message on."""
    since = conn.execute(
        "SELECT max(created_at) FROM messages WHERE conversation_id = ?", (conversation_id,)
    ).fetchone()
    found = conn.execute(
        "SELECT ts, payload FROM events WHERE type = 'chat.error' AND ts >= ? AND instr(payload, ?) > 0"
        " ORDER BY id DESC",
        (since[0] or "", conversation_id),
    )
    for row in found:
        payload = json.loads(row["payload"])
        if payload.get("conversation_id") == conversation_id:
            return {"detail": payload.get("detail") or "", "refusal": bool(payload.get("refusal")),
                    "cost_usd": payload.get("cost_usd") or 0, "ts": row["ts"]}  # fmt: skip
    return None


def list_conversations(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Newest first; each with the model of its last answer (the app marks local and cloud chats)."""
    rows = conn.execute(
        """
        SELECT c.id, c.kind, c.title, c.created_at, c.updated_at, c.home_project,
               (SELECT m.model_id FROM messages m WHERE m.conversation_id = c.id AND m.role = 'assistant'
                ORDER BY m.seq DESC LIMIT 1) AS last_model_id
        FROM conversations c WHERE c.archived = 0 ORDER BY c.updated_at DESC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def set_title(conn: sqlite3.Connection, conversation_id: str, title: str) -> bool:
    """The chat's name. Its place in the list is its last message's: a renamed chat went to the top (Ч60)."""
    return bool(conn.execute("UPDATE conversations SET title = ? WHERE id = ?", (title, conversation_id)).rowcount)


def conversation_projects(conn: sqlite3.Connection, conversation_id: str) -> list[str]:
    """The ids of the projects attached to a conversation (its focus, D27), in the order they were attached."""
    rows = conn.execute(
        "SELECT project_id FROM conversation_projects WHERE conversation_id = ? ORDER BY rowid", (conversation_id,)
    ).fetchall()
    return [r["project_id"] for r in rows]


def set_conversation_projects(conn: sqlite3.Connection, conversation_id: str, project_ids: list[str]) -> list[str]:
    """Attaches exactly these projects (unknown ids are skipped); returns what is attached now."""
    known = {r["id"] for r in conn.execute("SELECT id FROM projects").fetchall()}
    wanted = list(dict.fromkeys(pid for pid in project_ids if pid in known))
    conn.execute("DELETE FROM conversation_projects WHERE conversation_id = ?", (conversation_id,))
    conn.executemany(
        "INSERT INTO conversation_projects (conversation_id, project_id) VALUES (?, ?)",
        [(conversation_id, pid) for pid in wanted],
    )
    return wanted


def conversation_tools(
    conn: sqlite3.Connection, conversation_id: str, current: list[dict[str, Any]], first: tuple[str, ...]
) -> list[dict[str, Any]]:
    """The tool definitions this conversation gets, the same in every request of it (migration 010): what it was
    first sent, else `current` from now on - or, for a conversation marked 'v1', the `first` tools of `current`."""
    row = conn.execute("SELECT tools FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
    if row is not None and row["tools"] not in (None, "v1"):
        return json.loads(row["tools"])
    chosen = [t for t in current if t["name"] in first] if row is not None and row["tools"] == "v1" else current
    conn.execute(
        "UPDATE conversations SET tools = ? WHERE id = ?", (json.dumps(chosen, ensure_ascii=False), conversation_id)
    )
    return chosen


CONTEXT_DEFAULTS = {"map": True, "live": True, "pinned": [], "instructions": "", "preset": "", "refusal_vector": "",
                    "map_projects": None}  # fmt: skip
VECTOR_WORDS = {None: "", 1: "on", 0: "off"}  # a chat's Strata refusal vector: '' - as the model is set
MAX_PINNED = 10
MODES = ("read_only", "ask", "sandbox", "trusted")  # a chat's rights (D17); sandbox: a git worktree (9.4b)


def context_settings(conn: sqlite3.Connection, conversation_id: str) -> dict[str, Any]:
    """What this chat's context includes: the map, the live state, pinned files [{project_id, path}]; its rights
    mode (D17): read_only, ask (the default) or trusted; its own instructions and preset of the answer's parameters
    (D39, '' - as the model has them); Strata's refusal vector for it ('' / on / off, 2026-10-28); the projects of its
    map the user ticked (None - as by default: `links.chat_map`; «Стабилизация», portion 5)."""
    row = conn.execute("SELECT * FROM conversation_context WHERE conversation_id = ?", (conversation_id,)).fetchone()
    if row is None:
        return {**CONTEXT_DEFAULTS, "pinned": [], "mode": "ask"}
    return {"map": bool(row["map"]), "live": bool(row["live"]), "pinned": json.loads(row["pinned"]),
            "mode": row["mode"], "instructions": row["instructions"], "preset": row["preset"],
            "refusal_vector": VECTOR_WORDS.get(row["refusal_vector"], ""),
            "map_projects": json.loads(row["map_projects"]) if row["map_projects"] is not None else None}  # fmt: skip


def set_context_settings(conn: sqlite3.Connection, conversation_id: str, *, map_default: bool = False,
                         **changes: Any) -> dict[str, Any]:  # fmt: skip
    """`map_default`: the map's projects as by default again (its ticks forgotten)."""
    settings = {**context_settings(conn, conversation_id), **{k: v for k, v in changes.items() if v is not None}}
    if map_default:
        settings["map_projects"] = None
    elif settings["map_projects"] is not None:
        settings["map_projects"] = list(dict.fromkeys(str(p) for p in settings["map_projects"]))
    pinned = []
    for item in settings["pinned"]:
        entry = {"project_id": str(item["project_id"]), "path": str(item["path"]).replace("\\", "/").strip("/")}
        if entry["path"] and entry not in pinned:
            pinned.append(entry)
    settings["pinned"] = pinned[:MAX_PINNED]
    if settings["mode"] not in MODES:
        raise ValueError(f"unknown mode {settings['mode']!r}: {', '.join(MODES)}")
    if settings["preset"] and settings["preset"] not in model_settings.PRESETS:
        raise ValueError(f"unknown preset {settings['preset']!r}: {', '.join(model_settings.PRESETS)}")
    if settings["refusal_vector"] not in ("", "on", "off"):
        raise ValueError(f"unknown refusal vector choice {settings['refusal_vector']!r}: '', on or off")
    settings["instructions"] = str(settings["instructions"]).strip()[: model_settings.SYSTEM_PROMPT_MAX]
    vector = {"": None, "on": 1, "off": 0}[settings["refusal_vector"]]
    chosen = json.dumps(settings["map_projects"]) if settings["map_projects"] is not None else None
    conn.execute(
        "INSERT INTO conversation_context (conversation_id, map, live, pinned, mode, instructions, preset,"
        " refusal_vector, map_projects) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (conversation_id) DO UPDATE SET"
        " map = excluded.map, live = excluded.live, pinned = excluded.pinned, mode = excluded.mode,"
        " instructions = excluded.instructions, preset = excluded.preset, refusal_vector = excluded.refusal_vector,"
        " map_projects = excluded.map_projects",
        (conversation_id, int(settings["map"]), int(settings["live"]), json.dumps(settings["pinned"]),
         settings["mode"], settings["instructions"], settings["preset"], vector, chosen),
    )  # fmt: skip
    return settings


def delete_conversation(conn: sqlite3.Connection, conversation_id: str) -> bool:
    """The chat goes, its messages with it - and the events that name it (the «Чаты» audit, Ч7): `chat.message`
    holds each message whole, so a deleted chat stayed in the base, and in «Лента», word for word. The one thing
    events are not kept always for (D30). What was spent in it stays counted, with no chat to its name. Both at once
    (Ч71): AFO stopped between them left the chat's words in the events, with no chat to delete them by."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        gone = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,)).rowcount
        if gone:
            conn.execute("DELETE FROM events WHERE instr(payload, ?) > 0", (conversation_id,))
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
    return bool(gone)


def blobs_of(conn: sqlite3.Connection, conversation_id: str | None = None) -> set[str]:
    """The names of the files kept in data/blobs that a chat's messages name - every chat's without one."""
    asked, values = "SELECT content FROM messages WHERE content LIKE '%\"blob\"%'", ()
    if conversation_id is not None:
        asked, values = f"{asked} AND conversation_id = ?", (conversation_id,)
    named: set[str] = set()
    for (content,) in conn.execute(asked, values).fetchall():
        with contextlib.suppress(ValueError, TypeError):
            found = [b for b in json.loads(content) if isinstance(b, dict)]
            blocks = [b for b in found if b.get("blob")]
            named |= {b["blob"] for b in blocks} | {f"{b['blob']}.mp4" for b in blocks if b.get("sound")}
            named |= {b["file"]["blob"] for b in found  # (73.3) a made PDF's first page
                      if isinstance(b.get("file"), dict) and b["file"].get("blob")}  # fmt: skip
    return named


def add_message(
    conn: sqlite3.Connection,
    conversation_id: str,
    role: str,
    content: list[dict[str, Any]],
    *,
    model_id: str | None = None,
    provider_raw: dict | None = None,
) -> MessageRow:
    now = utc_now()
    seq = conn.execute(
        "SELECT COALESCE(MAX(seq), 0) + 1 FROM messages WHERE conversation_id = ?", (conversation_id,)
    ).fetchone()[0]
    raw = json.dumps(provider_raw, ensure_ascii=False) if provider_raw is not None else None
    row_id = conn.execute(
        """
        INSERT INTO messages (conversation_id, seq, role, model_id, content, provider_raw, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (conversation_id, seq, role, model_id, json.dumps(content, ensure_ascii=False), raw, now),
    ).lastrowid
    conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conversation_id))
    return MessageRow(row_id, seq, role, model_id, content, now, provider_raw)


def get_messages(conn: sqlite3.Connection, conversation_id: str) -> list[MessageRow]:
    rows = conn.execute(
        "SELECT id, seq, role, model_id, content, provider_raw, created_at FROM messages "
        "WHERE conversation_id = ? ORDER BY seq",
        (conversation_id,),
    ).fetchall()
    return [
        MessageRow(
            r["id"],
            r["seq"],
            r["role"],
            r["model_id"],
            json.loads(r["content"]),
            r["created_at"],
            json.loads(r["provider_raw"]) if r["provider_raw"] is not None else None,
        )
        for r in rows
    ]


def record_usage(
    conn: sqlite3.Connection,
    *,
    client_id: str | None,
    conversation_id: str | None,
    message_id: int | None,
    model_id: str,
    usage: dict[str, int],
    cost_usd: float,
    estimated: bool = False,
    meta: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO usage (client_id, conversation_id, message_id, model_id, input_tokens, cached_input_tokens,
                           cache_write_tokens, output_tokens, cost_usd, estimated, meta)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            client_id,
            conversation_id,
            message_id,
            model_id,
            usage.get("input_tokens", 0),
            usage.get("cached_input_tokens", 0),
            usage.get("cache_write_tokens", 0),
            usage.get("output_tokens", 0),
            cost_usd,
            int(estimated),
            json.dumps(meta or {}, ensure_ascii=False),
        ),
    )


def keep_draft(conn: sqlite3.Connection, conversation_id: str, model_id: str, text: str, reasoning: str,
               goes_on: int | None) -> None:  # fmt: skip
    """(П4) What the model has written of the chat's answer so far, over what was kept before (one per chat); a chat
    deleted meanwhile keeps none."""
    conn.execute(
        """
        INSERT INTO answer_drafts (conversation_id, model_id, text, reasoning, goes_on, updated_at)
        SELECT ?, ?, ?, ?, ?, ? WHERE EXISTS (SELECT 1 FROM conversations WHERE id = ?)
        ON CONFLICT (conversation_id) DO UPDATE SET model_id = excluded.model_id, text = excluded.text,
            reasoning = excluded.reasoning, goes_on = excluded.goes_on, updated_at = excluded.updated_at
        """,
        (conversation_id, model_id, text, reasoning, goes_on, utc_now(), conversation_id),
    )


def drop_draft(conn: sqlite3.Connection, conversation_id: str) -> None:
    """(П4) The chat's answer is stored, or its turn ended with none: what was kept of it as it came goes."""
    conn.execute("DELETE FROM answer_drafts WHERE conversation_id = ?", (conversation_id,))


def left_drafts(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """(П4) The answers a hub was writing when it stopped all at once: what each had written, oldest first."""
    rows = conn.execute(
        "SELECT conversation_id, model_id, text, reasoning, goes_on FROM answer_drafts ORDER BY updated_at"
    ).fetchall()
    return [dict(r) for r in rows]


def usage_by_message(conn: sqlite3.Connection, conversation_id: str) -> dict[int, dict[str, Any]]:
    """message id -> what producing it cost: tokens, USD, and the run's stats (speed, stop reason)."""
    rows = conn.execute(
        "SELECT message_id, input_tokens, cached_input_tokens, output_tokens, cost_usd, estimated, meta "
        "FROM usage WHERE conversation_id = ? AND message_id IS NOT NULL",
        (conversation_id,),
    ).fetchall()
    return {
        r["message_id"]: {
            "input_tokens": r["input_tokens"],
            "cached_input_tokens": r["cached_input_tokens"],
            "output_tokens": r["output_tokens"],
            "cost_usd": r["cost_usd"],
            "estimated": bool(r["estimated"]),
            **json.loads(r["meta"]),
        }
        for r in rows
    }


def context_fill(conn: sqlite3.Connection, conversation_id: str) -> dict[str, Any] | None:
    """How full the model's window is in a chat opened again (stage 40): its last model call that made a message of
    it, with the window of the model that answered - a goal's judge and a declined request make none, they are not
    the chat's. None before the first answer."""
    row = conn.execute(
        "SELECT model_id, input_tokens, output_tokens, estimated, meta FROM usage"
        " WHERE conversation_id = ? AND message_id IS NOT NULL AND input_tokens > 0 ORDER BY id DESC LIMIT 1",
        (conversation_id,),
    ).fetchone()
    if row is None:
        return None
    model = get_model(conn, row["model_id"]) or {}
    usage = {"input_tokens": row["input_tokens"], "output_tokens": row["output_tokens"], "estimated": row["estimated"]}
    return fit.filled(usage, (model.get("capabilities") or {}).get("context"), json.loads(row["meta"]).get("shortened"))


def usage_totals(conn: sqlite3.Connection, *, today_since: str | None = None) -> dict[str, Any]:
    """Totals over all time, by model, and since `today_since` (UTC ISO time of the local midnight)."""
    row = conn.execute(
        "SELECT COALESCE(SUM(cost_usd), 0) AS cost, COALESCE(SUM(output_tokens), 0) AS out, COUNT(*) AS n FROM usage"
    ).fetchone()
    today = conn.execute(
        "SELECT COALESCE(SUM(cost_usd), 0) AS cost, COUNT(*) AS n FROM usage WHERE ts >= ?", (today_since or "",)
    ).fetchone()
    by_model = conn.execute(
        "SELECT model_id, ROUND(SUM(cost_usd), 6) AS cost, SUM(output_tokens) AS out, COUNT(*) AS n "
        "FROM usage GROUP BY model_id ORDER BY cost DESC"
    ).fetchall()
    return {
        "total_cost_usd": round(row["cost"], 6),
        "total_output_tokens": row["out"],
        "requests": row["n"],
        "today_cost_usd": round(today["cost"], 6),
        "today_requests": today["n"],
        "by_model": [dict(r) for r in by_model],
    }
