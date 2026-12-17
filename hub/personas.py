"""(Stage 90) «Персонажи»: a character with a name, a nature, a greeting, a voice and a portrait - and a memory of its
own.

A persona's chat tells the model its nature and greeting in the system prompt (the greeting is no message of the
history: some services take no answer before the person's first words, risk 4) and, at a new chat's start, the last
facts of its memory - personal ones to a local model only (decision В2: on a cloud model it remembers only what is
open to the cloud; it is said in its card). Its facts carry its id: `remember` and `recall` in its chat are its own,
another persona and a plain chat do not find them (90.3). With «Помнить наши разговоры» on (В1, on when made), a chat
of it that stood quiet PAUSE_S is put into its memory: a local model is asked for 3-5 facts, kept as personal and seen
in «Память» (90.4); at most MOST_FACTS, the oldest go. It never writes first (В4). A card of the common format - a
PNG with its text in a `chara`/`ccv3` chunk, or its JSON - is read with the standard library, shown whole before it is
kept, its invisible characters warned of (90.6); its «book of knowledge» is not read (В3)."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import struct
import time
import uuid
import zlib
from pathlib import Path
from typing import Any

from common.i18n import N_, tr

from . import memory, store
from .db import Database, utc_now

log = logging.getLogger("hub.personas")

PAUSE_S = 600.0  # a persona's chat quiet this long: put into its memory
CHECK_S = 60.0
MOST_FACTS = 200  # a persona's memory at most: the oldest go
PROMPT_FACTS = 12  # its last facts told at a new chat's start
NATURE_CHARS = 8000
CLOUD_NOTE = N_("На облачной модели персонаж помнит только то, что разрешено облаку")
INVISIBLE = re.compile("[​-‏‪-‮⁠-⁤﻿\U000e0000-\U000e007f]")
SUM_SYSTEM = (
    "You keep the memory of a character the user talks with. From this conversation write 3-5 short facts worth "
    "remembering about the user and what you talked about - one fact a line, in the conversation's language. Answer "
    'with JSON only: {"facts": ["...", "..."]}. Nothing worth keeping: {"facts": []}.'
)
now = time.time  # the tests' clock


class PersonaError(ValueError):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _row(row: Any) -> dict[str, Any]:
    out = dict(row)
    out["remember"], out["portrait"] = bool(out["remember"]), bool(out["portrait"])
    return out


def get(conn: Any, persona_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM personas WHERE id = ?", (persona_id,)).fetchone()
    return _row(row) if row else None


def of_chat(conn: Any, conversation_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT persona_id FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
    return get(conn, row[0]) if row is not None and row[0] else None


def prompt(conn: Any, conversation_id: str, *, cloud: bool, first: bool) -> str:
    """(90.2, 90.3) What the model is told of the chat's persona: who it is and how it greeted; at a new chat's start
    the last facts of its memory - personal ones not to a cloud model."""
    persona = of_chat(conn, conversation_id)
    if persona is None:
        return ""
    parts = [f"You are {persona['name']}. Stay in character.\n{persona['nature']}".strip()]
    if persona["greeting"]:
        parts.append(f"You began the conversation by saying: {persona['greeting']}")
    if first:  # the facts kept before the chat began: the same at each of its requests (the cache, D15)
        began = conn.execute("SELECT created_at FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        found = memory.facts(conn, cloud=cloud, limit=PROMPT_FACTS, persona=persona["id"],
                             before=began[0] if began else "")  # fmt: skip
        if found:
            parts.append("What you remember from earlier conversations with the user:\n"
                         + "\n".join(f"- {f['text']}" for f in reversed(found)))  # fmt: skip
    return "\n\n".join(parts)


def chara(data: bytes) -> dict[str, Any] | None:
    """(90.6) The card's JSON in a PNG: its tEXt (or zTXt / iTXt) chunk `ccv3` (the newer) or `chara`, base64."""
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    found: dict[str, bytes] = {}
    at = 8
    while at + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[at : at + 8])
        body = data[at + 8 : at + 8 + length]
        at += 12 + length
        if kind == b"tEXt" and b"\x00" in body:
            key, _, text = body.partition(b"\x00")
            found[key.decode("latin-1")] = text
        elif kind == b"zTXt" and b"\x00" in body:
            key, _, rest = body.partition(b"\x00")
            try:
                found[key.decode("latin-1")] = zlib.decompress(rest[1:])
            except zlib.error:
                continue
        elif kind == b"iTXt" and b"\x00" in body:
            key, _, rest = body.partition(b"\x00")
            compressed, rest = rest[0], rest[2:]
            _lang, _, rest = rest.partition(b"\x00")
            _translated, _, text = rest.partition(b"\x00")
            try:
                found[key.decode("latin-1")] = zlib.decompress(text) if compressed else text
            except zlib.error:
                continue
        elif kind == b"IEND":
            break
    for key in ("ccv3", "chara"):
        if key in found:
            try:
                return json.loads(base64.b64decode(found[key]).decode("utf-8"))
            except ValueError, UnicodeDecodeError:
                return None
    return None


def from_card(card: dict[str, Any], user: str = "") -> dict[str, Any]:
    """A card's fields - v1 flat, v2/v3 under `data` - as a persona: its description, personality, scenario and
    examples its nature; its first message its greeting; {{char}} and {{user}} put in."""
    data = card.get("data") if isinstance(card.get("data"), dict) else card
    name = " ".join(str(data.get("name") or "").split())[:80] or tr("Персонаж")
    pieces = [str(data.get(k) or "").strip() for k in ("description", "personality", "scenario", "mes_example",
                                                         "system_prompt")]  # fmt: skip
    nature = "\n\n".join(p for p in pieces if p)

    def put(text: str) -> str:
        return re.sub(r"\{\{user\}\}|<USER>", user or "you", re.sub(r"\{\{char\}\}|<BOT>", name, text,
                                                                     flags=re.I), flags=re.I)  # fmt: skip

    return {
        "name": name,
        "nature": put(nature)[:NATURE_CHARS],
        "greeting": put(str(data.get("first_mes") or ""))[:2000],
    }


def preview(data: bytes, name: str) -> dict[str, Any]:
    """(90.6) What a card would make, whole, before it is kept; warnings: invisible characters, a book of knowledge."""
    card = chara(data) if name.lower().endswith(".png") or data.startswith(b"\x89PNG") else None
    if card is None and not data.startswith(b"\x89PNG"):
        try:
            card = json.loads(data.decode("utf-8-sig"))
        except ValueError, UnicodeDecodeError:
            card = None
    if not isinstance(card, dict):
        raise PersonaError(tr("в файле нет карточки персонажа"))
    made = from_card(card)
    warns = []
    if any(INVISIBLE.search(made[k]) for k in ("name", "nature", "greeting")):
        warns.append(tr("в карточке невидимые знаки — посмотрите её текст"))
        made = {k: INVISIBLE.sub("", v) for k, v in made.items()}
    data_part = card.get("data") if isinstance(card.get("data"), dict) else card
    if data_part.get("character_book"):
        warns.append(tr("книга знаний карточки не загружается"))
    return {**made, "warnings": warns, "portrait": data.startswith(b"\x89PNG")}


class Personas:
    def __init__(self, db: Database, bus: Any, folder: Path, judge: Any = None):
        self._db = db
        self._bus = bus
        self.folder = folder
        self.judge = judge
        self._watch: asyncio.Task | None = None

    async def all(self) -> list[dict[str, Any]]:
        return await self._db.acall(lambda conn: [_row(r) for r in conn.execute(
            "SELECT * FROM personas ORDER BY name")])  # fmt: skip

    async def one(self, persona_id: str) -> dict[str, Any]:
        found = await self._db.acall(lambda conn: get(conn, persona_id))
        if found is None:
            raise PersonaError(tr("нет такого персонажа"), 404)
        return found

    async def save(self, persona_id: str | None, fields: dict[str, Any]) -> dict[str, Any]:
        name = " ".join(str(fields.get("name") or "").split())[:80]
        if persona_id is None and not name:
            raise PersonaError(tr("у персонажа должно быть имя"))
        persona_id = persona_id or uuid.uuid4().hex[:10]
        stamp = utc_now()

        def write(conn):
            had = get(conn, persona_id)
            merged = {**(had or {"nature": "", "greeting": "", "voice": "", "remember": True}),
                      **{k: v for k, v in fields.items() if v is not None}}  # fmt: skip
            values = (merged.get("name") or name, str(merged["nature"])[:NATURE_CHARS],
                      str(merged["greeting"])[:2000], str(merged["voice"])[:80],
                      int(bool(merged["remember"])))  # fmt: skip
            if had is None:
                conn.execute("INSERT INTO personas (id, name, nature, greeting, voice, remember, created_at,"
                             " updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                             (persona_id, *values, stamp, stamp))  # fmt: skip
            else:
                conn.execute("UPDATE personas SET name = ?, nature = ?, greeting = ?, voice = ?, remember = ?,"
                             " updated_at = ? WHERE id = ?", (*values, stamp, persona_id))  # fmt: skip
            return get(conn, persona_id)

        found = await self._db.acall(write)
        await self._bus.publish("persona.changed", {"id": persona_id}, persist=False)
        return found

    async def set_portrait(self, persona_id: str, data: bytes) -> None:
        if not data.startswith((b"\x89PNG", b"\xff\xd8\xff")):
            raise PersonaError(tr("портрет — картинка PNG или JPEG"))
        await self.one(persona_id)
        await asyncio.to_thread(self.folder.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread((self.folder / f"{persona_id}.png").write_bytes, data)
        await self._db.acall(lambda conn: conn.execute("UPDATE personas SET portrait = 1 WHERE id = ?", (persona_id,)))
        await self._bus.publish("persona.changed", {"id": persona_id}, persist=False)

    def portrait(self, persona_id: str) -> Path:
        found = self.folder / f"{persona_id}.png"
        if not found.is_file():
            raise PersonaError(tr("у персонажа нет портрета"), 404)
        return found

    async def remove(self, persona_id: str, *, memory_too: bool) -> dict[str, Any]:
        """Its chats stay, plain chats now; its memory - deleted or kept as the person's own (asked first)."""
        await self.one(persona_id)

        def drop(conn):
            chats = conn.execute(
                "UPDATE conversations SET persona_id = NULL WHERE persona_id = ?", (persona_id,)
            ).rowcount
            if memory_too:
                facts = conn.execute("UPDATE memory_facts SET deleted = 1, updated_at = ? WHERE persona_id = ? AND"
                                     " deleted = 0", (utc_now(), persona_id)).rowcount  # fmt: skip
            else:
                facts = conn.execute("UPDATE memory_facts SET persona_id = NULL WHERE persona_id = ?",
                                     (persona_id,)).rowcount  # fmt: skip
            conn.execute("DELETE FROM personas WHERE id = ?", (persona_id,))
            return chats, facts

        chats, facts = await self._db.acall(drop)
        (self.folder / f"{persona_id}.png").unlink(missing_ok=True)
        await self._bus.publish("persona.changed", {"id": persona_id}, persist=False)
        return {"removed": True, "chats": chats, "facts": facts}

    async def start_chat(self, persona_id: str) -> str:
        """A new chat with the persona: its greeting is the window's opening, not a message (risk 4)."""
        persona = await self.one(persona_id)

        def make(conn):
            cid = store.create_conversation(conn, title=persona["name"])
            conn.execute("UPDATE conversations SET persona_id = ? WHERE id = ?", (persona_id, cid))
            return cid

        return await self._db.acall(make)

    # ---------------------------------------------------------------- (90.4) a chat put into its persona's memory

    async def start(self) -> None:
        if self._watch is None or self._watch.done():
            self._watch = asyncio.create_task(self._watching())

    async def close(self) -> None:
        if self._watch is not None:
            self._watch.cancel()

    async def _watching(self) -> None:
        while True:
            await asyncio.sleep(CHECK_S)
            try:
                await self.sum_quiet()
            except Exception:  # the next round tries again
                log.warning("personas' memory not summed", exc_info=True)

    async def sum_quiet(self) -> int:
        """The personas' chats quiet PAUSE_S since their last words, not summed so far: 3-5 facts each."""
        quiet_since = now() - PAUSE_S

        def find(conn):
            rows = conn.execute(
                "SELECT c.id, c.persona_id, MAX(m.seq) AS upto, MAX(m.created_at) AS last FROM conversations c"
                " JOIN personas p ON p.id = c.persona_id AND p.remember = 1 JOIN messages m ON m.conversation_id = c.id"
                " LEFT JOIN persona_summed s ON s.conversation_id = c.id GROUP BY c.id"
                " HAVING MAX(m.seq) > COALESCE(MAX(s.upto_seq), -1)").fetchall()  # fmt: skip
            return [dict(r) for r in rows]

        done = 0
        for chat in await self._db.acall(find):
            if _seconds(chat["last"]) > quiet_since:
                continue
            await self.sum_chat(chat["id"], chat["persona_id"], chat["upto"])
            done += 1
        return done

    async def sum_chat(self, conversation_id: str, persona_id: str, upto: int) -> list[str]:
        """3-5 facts of the chat from a local model - personal: never asked of the cloud - into the persona's memory."""

        def read(conn):
            from . import model_settings

            roles = model_settings.current(conn, model_settings.ALL)[1].get("roles") or {}
            local = [m for m in store.list_models(conn) if m["locality"] == "local" and m["enabled"]]
            chosen = roles.get("personal") or roles.get("chat")
            model = chosen if any(m["id"] == chosen for m in local) else (local[0]["id"] if local else None)
            said = []
            for m in store.get_messages(conn, conversation_id):
                text = "\n".join(b.get("text", "") for b in m.content if b.get("type") == "text").strip()
                if m.role in ("user", "assistant") and text:
                    said.append(f"{'User' if m.role == 'user' else 'You'}: {text}")
            return model, "\n".join(said)[-12_000:]

        model, talk = await self._db.acall(read)
        facts: list[str] = []
        if model and talk and self.judge is not None:
            found = await self.judge.complete(model, SUM_SYSTEM, talk, read_facts, conversation_id=None,
                                              meta={"kind": "persona", "persona": persona_id},
                                              form='{"facts": ["..."]}', max_tokens=600)  # fmt: skip
            facts = found["facts"]

        def keep(conn):
            for fact in facts:
                memory.add_fact(conn, fact, about=tr("разговор"), source=f"persona:{conversation_id}", personal=True,
                                cloud_ok=False, persona=persona_id)  # fmt: skip
            extra = conn.execute("SELECT id FROM memory_facts WHERE persona_id = ? AND deleted = 0 ORDER BY id DESC"
                                 " LIMIT -1 OFFSET ?", (persona_id, MOST_FACTS)).fetchall()  # fmt: skip
            for row in extra:  # (risk 3) its memory grows no further: the oldest go
                memory.delete_fact(conn, row[0])
            conn.execute("INSERT INTO persona_summed (conversation_id, upto_seq, at) VALUES (?, ?, ?) ON CONFLICT"
                         " (conversation_id) DO UPDATE SET upto_seq = excluded.upto_seq, at = excluded.at",
                         (conversation_id, upto, utc_now()))  # fmt: skip

        await self._db.acall(keep)
        if facts:
            await self._bus.publish("memory.changed", {"persona": persona_id}, persist=False)
        return facts


def _seconds(stamp: str) -> float:
    from datetime import datetime

    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except TypeError, ValueError:
        return now()


def read_facts(text: str) -> dict[str, Any] | None:
    found = re.search(r"\{.*\}", text or "", re.S)
    if not found:
        return None
    try:
        data = json.loads(found.group())
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("facts"), list):
        return None
    return {"facts": [" ".join(str(f).split())[:300] for f in data["facts"] if str(f).strip()][:5]}
