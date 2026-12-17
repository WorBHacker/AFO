"""The autonomous agent's memory (stage 9.3, D40, Q24): what a run notes for itself, what the hub keeps for good, and
the ways that worked before.

    working   - a run's notes (`note`): what it found and decided, read back when it needs them; they live with the run.
    long-term - facts with their source and date (`remember`): kept locally, every one visible in the window, where the
                user corrects or deletes it. Personal data - contacts, addresses, phones, documents - is kept only when
                the user approves it, and is never given to a cloud model; any other fact a cloud model gets only when
                it is marked as allowed (by default: what a cloud model told itself, it may read again).
    skills    - a finished task's plan, saved when the user agrees: the next similar goal gets it as a hint.

Search is SQLite's full text (FTS5, no embeddings - D26): the words of a query, cut to their stems and matched by their
beginnings, so «Ташкенте» finds «Ташкент».
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from .db import utc_now

FACT_CHARS = 1000
NOTE_CHARS = 2000
FOUND = 8  # at most this many matches go back to a model
# what looks like personal data: an e-mail, a phone number, a card or document number, a street address
PERSONAL = re.compile(
    r"[\w.+-]+@[\w-]+\.[\w.]+"  # the Russian words below match what people write  # i18n: keep
    r"|(?:\+\d[\d\s()-]{8,}\d)|\b\d{3}[\s-]?\d{2}[\s-]?\d{2}\b"
    r"|\b(?:\d{4}[\s-]?){3}\d{4}\b"
    r"|\b(?:ул(?:ица)?|улиц[аы]|просп(?:ект)?|пер(?:еулок)?|дом|кв(?:артира)?|street|st\.|avenue|apt)\.?\s+\S+",
    re.IGNORECASE,
)

TOOLS: list[dict[str, Any]] = [
    {
        "name": "note",
        "description": "Write down something for yourself in this task - a finding, a decision, a value you will "
        "need later. Your notes come back with recall.",
        "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
    },
    {
        "name": "remember",
        "description": "Keep a fact for good - for later tasks too: a preference of the user, how something in their "
        "setup works. One fact, short, true. Personal data (contacts, addresses, phones) is kept only if the user "
        "approves it. Do not keep secrets.",
        "parameters": {
            "type": "object",
            "properties": {
                "fact": {"type": "string", "description": "The fact, complete in itself."},
                "about": {"type": "string", "description": "What it is about, in a word or two."},
                "personal": {"type": "boolean", "description": "Whether it is personal data."},
            },
            "required": ["fact"],
        },
    },
    {
        "name": "recall",
        "description": "Search your notes of this task and the facts kept for good.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    },
]
TOOL_NAMES = frozenset(t["name"] for t in TOOLS)
# (К4, the live check of 2026-12-07) a plain chat's: the facts kept for good - no notes, its history is its own. The
# same names as a run's: a chat's and a run's are one memory
CHAT_TOOLS: list[dict[str, Any]] = [
    {
        "name": "remember",
        "description": "Keep a fact for good, for later chats too - when the user asks you to remember something, "
        "or a lasting wish of theirs: how they want answers, how their setup works. One fact, short, true. Personal "
        "data (contacts, addresses, phones) is kept only if the user approves it. Do not keep secrets. Never say you "
        "remembered something without this tool.",
        "parameters": TOOLS[1]["parameters"],
    },
    {
        "name": "recall",
        "description": "Search the facts kept for good - in earlier chats and by the user's agents - before you ask "
        "the user something they may have told you already.",
        "parameters": TOOLS[2]["parameters"],
    },
]
CHAT_NAMES = frozenset(t["name"] for t in CHAT_TOOLS)


class MemoryError_(ValueError):
    pass


def match_query(text: str) -> str:
    """Words to an FTS5 query: each cut to its stem and matched by its beginning, any of them."""
    words = [w for w in re.findall(r"\w+", text.lower()) if len(w) >= 3][:12]
    stems = {w if len(w) <= 5 else w[: max(5, len(w) - 2)] for w in words}
    return " OR ".join(f'"{s}"*' for s in sorted(stems))


def looks_personal(text: str) -> bool:
    return bool(PERSONAL.search(text))


# ---------------------------------------------------------------- working memory


def add_note(conn: sqlite3.Connection, run_id: str, text: str) -> int:
    text = " ".join(text.split())[:NOTE_CHARS]
    if not text:
        raise MemoryError_("a note needs text")
    cursor = conn.execute("INSERT INTO run_notes (conversation_id, text) VALUES (?, ?)", (run_id, text))
    return int(cursor.lastrowid)


def notes(conn: sqlite3.Connection, run_id: str) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT id, text, created_at FROM run_notes WHERE conversation_id = ? ORDER BY id",
                        (run_id,)).fetchall()  # fmt: skip
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- long-term facts


def _fact(row: sqlite3.Row) -> dict[str, Any]:
    out = dict(row)
    out["personal"], out["cloud_ok"] = bool(row["personal"]), bool(row["cloud_ok"])
    return out


def add_fact(conn: sqlite3.Connection, fact: str, *, about: str = "", source: str, personal: bool,
             cloud_ok: bool, persona: str | None = None) -> dict[str, Any]:  # fmt: skip
    """(90.3) `persona` - the fact is that persona's own: found in its chats alone."""
    text = " ".join(fact.split())[:FACT_CHARS]
    if not text:
        raise MemoryError_("a fact needs text")
    same = conn.execute("SELECT * FROM memory_facts WHERE text = ? AND deleted = 0 AND persona_id IS ?",
                        (text, persona)).fetchone()  # fmt: skip
    if same is not None:  # known already: not twice
        return _fact(same)
    cursor = conn.execute(
        "INSERT INTO memory_facts (text, about, source, personal, cloud_ok, persona_id) VALUES (?, ?, ?, ?, ?, ?)",
        (text, " ".join(about.split())[:80], source, int(personal), int(cloud_ok and not personal), persona),
    )
    return _fact(conn.execute("SELECT * FROM memory_facts WHERE id = ?", (cursor.lastrowid,)).fetchone())


ALL = object()  # (90.3) every fact, whoever's: what «Память» lists


def facts(conn: sqlite3.Connection, query: str = "", *, cloud: bool = False, limit: int = 500,
          persona: Any = ALL, before: str = "") -> list[dict]:  # fmt: skip
    """The kept facts - all of them, newest first, or those a query finds, best first. `cloud`: only those a cloud
    model may read (never personal ones). (90.3) `persona`: ALL - whoever's; None - the person's own (no persona's);
    an id - that persona's alone. `before` - kept before this time (a chat's start)."""
    allowed = " AND f.cloud_ok = 1 AND f.personal = 0" if cloud else ""
    args: list[Any] = []
    if persona is None:
        allowed += " AND f.persona_id IS NULL"
    elif persona is not ALL:
        allowed += " AND f.persona_id = ?"
        args.append(persona)
    if before:
        allowed += " AND f.created_at < ?"
        args.append(before)
    if query.strip():
        match = match_query(query)
        if not match:
            return []
        rows = conn.execute(
            "SELECT f.* FROM memory_facts_fts JOIN memory_facts f ON f.id = memory_facts_fts.rowid"
            f" WHERE memory_facts_fts MATCH ? AND f.deleted = 0{allowed} ORDER BY bm25(memory_facts_fts) LIMIT ?",
            (match, *args, limit),
        ).fetchall()
    else:
        rows = conn.execute(f"SELECT f.* FROM memory_facts f WHERE f.deleted = 0{allowed} ORDER BY f.id DESC LIMIT ?",
                            (*args, limit)).fetchall()  # fmt: skip
    return [_fact(r) for r in rows]


def change_fact(conn: sqlite3.Connection, fact_id: int, **changes: Any) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM memory_facts WHERE id = ? AND deleted = 0", (fact_id,)).fetchone()
    if row is None:
        return None
    text = " ".join(str(changes.get("text", row["text"])).split())[:FACT_CHARS]
    if not text:
        raise MemoryError_("a fact needs text")
    personal = bool(changes.get("personal", row["personal"]))
    cloud_ok = bool(changes.get("cloud_ok", row["cloud_ok"])) and not personal
    conn.execute("UPDATE memory_facts SET text = ?, about = ?, personal = ?, cloud_ok = ?, updated_at = ? WHERE id = ?",
                 (text, str(changes.get("about", row["about"]))[:80], int(personal), int(cloud_ok), utc_now(),
                  fact_id))  # fmt: skip
    return _fact(conn.execute("SELECT * FROM memory_facts WHERE id = ?", (fact_id,)).fetchone())


def delete_fact(conn: sqlite3.Connection, fact_id: int) -> bool:
    """Gone from every search and list; the row stays marked (the journal is never rewritten, D14)."""
    return bool(conn.execute("UPDATE memory_facts SET deleted = 1, updated_at = ? WHERE id = ? AND deleted = 0",
                             (utc_now(), fact_id)).rowcount)  # fmt: skip


def recall(conn: sqlite3.Connection, run_id: str, query: str, *, cloud: bool, persona: Any = ALL) -> str:
    """What a model gets back from recall: its notes of this run that share a word with the query, and the kept
    facts the search finds. (90.3) `persona` - as `facts`: a persona's chat finds its own."""
    words = {w for w in re.findall(r"\w+", query.lower()) if len(w) >= 3}
    stems = {w[: max(5, len(w) - 2)] if len(w) > 5 else w for w in words}
    mine = [n for n in notes(conn, run_id) if any(s in n["text"].lower() for s in stems)] or notes(conn, run_id)[-3:]
    found = facts(conn, query, cloud=cloud, limit=FOUND, persona=persona)
    parts = []
    if mine:
        parts.append("Your notes in this task:\n" + "\n".join(f"- {n['text']}" for n in mine[-FOUND:]))
    if found:
        parts.append("Kept facts:\n" + "\n".join(f"- {f['text']} ({f['about'] or 'fact'}, {f['created_at'][:10]})"
                                                  for f in found))  # fmt: skip
    return "\n\n".join(parts) or "nothing found in your notes or the kept facts"


# (75.1) the skills - plans kept from tasks and folders with SKILL.md - live in hub/skills.py
