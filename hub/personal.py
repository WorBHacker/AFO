"""(Stage 83) «Фильтр личного»: before a cloud model is asked, people's names, addresses, phones, e-mail addresses,
documents' and accounts' numbers are put out of the request as labels - [PHONE_1], [NAME_2] - and the table of what
each stands for stays on this computer, one label for one value in the whole chat; the answer comes back with the
real values in their places, as it streams too (a label cut between two pieces is held till it is whole); a tool the
model calls with a label gets the real value (risk 5). Amounts stay: without numbers a model cannot count (В2).

Two layers: rules without a model (this file) and a local model of the role «Фильтр личного» for names and addresses,
asked once for each text (`found` - kept by the text's hash). No local model - the rules alone, and the window says
so. The person's own words are always hidden, the words they let go never are. Full protection is not promised: the
window says to look at what went (`sent` - the copy of each of the last messages' requests). Pictures are not
looked at. Off by default (В1): one switch for all chats and one for each chat."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .db import utc_now

SETTING = "personal.filter"  # on for every chat (a chat's own word stands over it)
WORDS = "personal.words"  # the person's own words: always hidden
KEEP = "personal.keep"  # words never hidden: a product's name the rules took for a person's
ROLE = "personal"  # the local model that finds names and addresses (model_settings.ROLES)
SENT_KEPT = 20  # copies of what went to the cloud kept for each chat
MODEL_CHARS = 8000  # a text longer than this is looked at by the rules alone: the local model's question stays short
KINDS = ("EMAIL", "PHONE", "NUMBER", "NAME", "ADDRESS", "WORD")
LABEL = re.compile(r"\[(?:EMAIL|PHONE|NUMBER|NAME|ADDRESS|WORD)_\d{1,4}\]")
PARTIAL = re.compile(r"\[(?:[A-Z]{0,7}(?:_\d{0,4})?)?$")  # the start of a label at a piece's end

EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63})+(?![\w-])")
PHONE = re.compile(
    r"(?<![\w+])(?:\+\d{1,3}[\s.-]?|\d{1,3}[\s.-])?(?:\(\d{2,5}\)[\s.-]?)?\d{2,4}(?:[\s.-]\d{2,8}){1,4}"
    r"(?!\w)"
)
PLAIN_PHONE = re.compile(r"(?<![\w+])\+\d{10,14}(?!\w)")
CARD = re.compile(r"(?<![\d-])\d(?:[ -]?\d){12,18}(?![\d-])")
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]){11,30}\b")
LONG = re.compile(r"(?<![\d,])(?<!\d\.)\d{9,}(?![\d,]|\.\d)")  # a sentence's dot after it is no decimal
GROUPED = re.compile(r"(?<!\d)(?:\d{3}-\d{3}-\d{3}[ -]\d{2}|\d{2} ?\d{2} \d{6})(?!\d)")  # SNILS, a passport's
DATE = re.compile(r"\d{4}[./-]\d{1,2}[./-]\d{1,2}|\d{1,2}[./-]\d{1,2}[./-]\d{4}")  # a date is no phone
CYRILLIC = re.compile(r"^[А-ЯЁа-яё-]+$")  # i18n: keep
ENDINGS = "(?:а|у|ом|ой|ем|ей|е|ы|и|ю|я|ою|ею|ым|ым|ого|ему|ая|ую)?"  # i18n: keep - a Russian name's cases (risk 2)

FIND_SYSTEM = (
    "Find personal data in the text: people's names (first names, surnames, patronymics, nicknames of real people) "
    "and postal or street addresses. Not companies, products, places without a street, or the names of famous "
    'public figures. Answer with JSON only: {"names": ["..."], "addresses": ["..."]} - each copied exactly as it '
    'stands in the text. Nothing found: {"names": [], "addresses": []}.'
)


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def _luhn(digits: str) -> bool:
    total, odd = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if odd:
            d = d * 2 - 9 if d > 4 else d * 2
        total, odd = total + d, not odd
    return total % 10 == 0


def _amount(found: str) -> bool:
    """«100 000 000» - an amount, groups of three: not a phone."""
    groups = re.split(r"[\s.]", found)
    return len(groups) > 1 and all(len(g) == 3 for g in groups[1:]) and len(groups[0]) <= 3 and "-" not in found


def by_rules(text: str, words: list[str] | None = None, keep: set[str] | None = None) -> list[tuple[str, str]]:
    """(kind, value) of what the rules find - e-mail addresses, phones, numbers - and the person's own words."""
    keep = {k.casefold() for k in keep or ()}
    found: list[tuple[str, str]] = []
    taken: list[tuple[int, int]] = []

    def add(kind: str, start: int, end: int) -> None:
        value = text[start:end].strip()
        if not value or value.casefold() in keep or any(s < end and start < e for s, e in taken):
            return
        taken.append((start, end))
        found.append((kind, value))

    for match in EMAIL.finditer(text):
        add("EMAIL", *match.span())
    for match in IBAN.finditer(text):
        add("NUMBER", *match.span())
    for match in CARD.finditer(text):
        digits = _digits(match.group())
        grouped = re.fullmatch(r"\d{4}(?:[ -]\d{4}){3}", match.group()) is not None  # a card as it is written
        if 13 <= len(digits) <= 19 and (grouped or _luhn(digits)):
            add("NUMBER", *match.span())
    for match in GROUPED.finditer(text):
        add("NUMBER", *match.span())
    for match in PLAIN_PHONE.finditer(text):
        add("PHONE", *match.span())
    for match in PHONE.finditer(text):
        value = match.group()
        digits = _digits(value)
        if 10 <= len(digits) <= 15 and not _amount(value) and not DATE.search(value) and re.search(r"[\s().+-]", value):
            add("PHONE", *match.span())
    for match in LONG.finditer(text):
        digits = match.group()
        kind = "PHONE" if (len(digits) == 11 and digits[0] in "78") or (len(digits) == 10 and digits[0] == "9") \
            else "NUMBER"  # fmt: skip
        add(kind, *match.span())
    for word in words or ():
        word = " ".join(word.split())
        if not word:
            continue
        for match in re.finditer(_pattern(word, "WORD"), text, flags=re.IGNORECASE):
            start, end = match.span()
            if word.casefold() not in keep and not any(s < end and start < e for s, e in taken):
                taken.append((start, end))
                found.append(("WORD", word))  # the word itself: its every case one label
    return found


def _pattern(value: str, kind: str) -> str:
    """A value as it may stand in a text: a name or a word in Russian with its case endings too (risk 2)."""
    if kind not in ("NAME", "WORD"):
        return r"(?<!\w)" + re.escape(value) + r"(?!\w)"
    parts = []
    for word in value.split():
        if CYRILLIC.match(word) and len(word) >= 4:
            stem = word[:-1] if word[-1].lower() in "аяоеыийьу" else word  # i18n: keep
            parts.append(re.escape(stem) + ENDINGS)
        else:
            parts.append(re.escape(word))
    return r"(?<!\w)" + r"\s+".join(parts) + r"(?!\w)"


@dataclass
class Table:
    """One chat's labels: label -> (value, kind); new ones are kept once the request is made (`save`)."""

    conversation_id: str | None
    labels: dict[str, tuple[str, str]] = field(default_factory=dict)
    new: list[tuple[str, str, str]] = field(default_factory=list)

    def label_of(self, kind: str, value: str) -> str:
        for label, (known, _kind) in self.labels.items():
            if known == value:
                return label
        if kind in ("NAME", "WORD"):  # «Ивану» and «Иван»: one name, one label (risk 2)
            for label, (known, other) in self.labels.items():
                if other not in ("NAME", "WORD"):
                    continue
                ours = re.fullmatch(_pattern(known, other), value, re.I)
                if ours or re.fullmatch(_pattern(value, kind), known, re.I):
                    return label
        number = 1 + max((int(lb.rsplit("_", 1)[1][:-1]) for lb, (_v, k) in self.labels.items() if k == kind),
                         default=0)  # fmt: skip
        label = f"[{kind}_{number}]"
        self.labels[label] = (value, kind)
        self.new.append((label, value, kind))
        return label

    def mask(self, text: str) -> str:
        """Every value of the table out of `text`: the longest first, a label never touched again."""
        if not text or not self.labels:
            return text
        for label, (value, kind) in sorted(self.labels.items(), key=lambda item: -len(item[1][0])):
            pattern = re.compile(_pattern(value, kind), re.IGNORECASE if kind == "WORD" else 0)
            pieces = LABEL.split(text)
            labels = LABEL.findall(text)
            out = [pattern.sub(label, piece) for piece in pieces]
            text = "".join(p + (labels[i] if i < len(labels) else "") for i, p in enumerate(out))
        return text

    def unmask(self, text: str) -> str:
        if not text or "[" not in text:
            return text
        return LABEL.sub(lambda m: self.labels.get(m.group(), (m.group(), ""))[0], text)

    def unmask_value(self, value: Any) -> Any:
        """A tool's arguments: each string with its real values (risk 5)."""
        if isinstance(value, str):
            return self.unmask(value)
        if isinstance(value, list):
            return [self.unmask_value(v) for v in value]
        if isinstance(value, dict):
            return {k: self.unmask_value(v) for k, v in value.items()}
        return value

    def used_in(self, text: str) -> list[dict[str, str]]:
        return [{"label": lb, "value": self.labels[lb][0], "kind": self.labels[lb][1]}
                for lb in dict.fromkeys(LABEL.findall(text)) if lb in self.labels]  # fmt: skip


class Unmasker:
    """The answer as it streams: each piece with its labels' values; a label cut at a piece's end is held till its
    end comes (`flush` gives what is held when the answer ends)."""

    def __init__(self, table: Table):
        self.table = table
        self.held = ""

    def feed(self, piece: str) -> str:
        text = self.held + piece
        cut = PARTIAL.search(text[-16:]) if "[" in text[-16:] else None
        if cut is not None:
            at = len(text) - 16 + cut.start() if len(text) > 16 else cut.start()
            self.held, text = text[at:], text[:at]
        else:
            self.held = ""
        return self.table.unmask(text)

    def flush(self) -> str:
        held, self.held = self.held, ""
        return self.table.unmask(held)


# ---------------------------------------------------------------- the base: settings, the table, the copies


def _setting(conn: sqlite3.Connection, key: str, default: Any) -> Any:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    try:
        return json.loads(row["value"]) if row is not None else default
    except ValueError:
        return default


def _set(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute("INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET"
                 " value = excluded.value, updated_at = excluded.updated_at",
                 (key, json.dumps(value, ensure_ascii=False), utc_now()))  # fmt: skip


def words(conn: sqlite3.Connection) -> dict[str, list[str]]:
    return {"words": list(_setting(conn, WORDS, [])), "keep": list(_setting(conn, KEEP, []))}


def set_words(conn: sqlite3.Connection, hidden: list[str] | None = None, kept: list[str] | None = None) -> dict:
    def clean(items: list[str]) -> list[str]:
        return list(dict.fromkeys(" ".join(str(i).split())[:200] for i in items if str(i).strip()))[:500]

    if hidden is not None:
        _set(conn, WORDS, clean(hidden))
    if kept is not None:
        _set(conn, KEEP, clean(kept))
    return words(conn)


def on_for(conn: sqlite3.Connection, conversation_id: str | None) -> bool:
    """The chat's own word, else the switch for all chats."""
    if conversation_id:
        row = conn.execute("SELECT filter FROM personal_chats WHERE conversation_id = ?", (conversation_id,)).fetchone()
        if row is not None and row["filter"] is not None:
            return bool(row["filter"])
    return bool(_setting(conn, SETTING, False))


def chat_state(conn: sqlite3.Connection, conversation_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT filter FROM personal_chats WHERE conversation_id = ?", (conversation_id,)).fetchone()
    own = None if row is None or row["filter"] is None else bool(row["filter"])
    return {"own": own, "all": bool(_setting(conn, SETTING, False)), "on": on_for(conn, conversation_id)}


def set_chat(conn: sqlite3.Connection, conversation_id: str, value: bool | None) -> None:
    conn.execute("INSERT INTO personal_chats (conversation_id, filter) VALUES (?, ?) ON CONFLICT (conversation_id)"
                 " DO UPDATE SET filter = excluded.filter",
                 (conversation_id, None if value is None else int(value)))  # fmt: skip


def set_all(conn: sqlite3.Connection, value: bool) -> None:
    _set(conn, SETTING, bool(value))


def load(conn: sqlite3.Connection, conversation_id: str | None) -> Table:
    table = Table(conversation_id)
    if conversation_id:
        for row in conn.execute("SELECT label, value, kind FROM personal_labels WHERE conversation_id = ?",
                                (conversation_id,)):  # fmt: skip
            table.labels[row["label"]] = (row["value"], row["kind"])
    return table


def save(conn: sqlite3.Connection, table: Table) -> None:
    if table.conversation_id:
        conn.executemany("INSERT OR IGNORE INTO personal_labels (conversation_id, label, value, kind) VALUES"
                         " (?, ?, ?, ?)", [(table.conversation_id, *n) for n in table.new])  # fmt: skip
    table.new = []


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def known(conn: sqlite3.Connection, text: str) -> dict[str, list[str]] | None:
    row = conn.execute("SELECT found FROM personal_found WHERE hash = ?", (text_hash(text),)).fetchone()
    return json.loads(row["found"]) if row is not None else None


def remember(conn: sqlite3.Connection, text: str, found: dict[str, list[str]]) -> None:
    conn.execute("INSERT OR REPLACE INTO personal_found (hash, found, created_at) VALUES (?, ?, ?)",
                 (text_hash(text), json.dumps(found, ensure_ascii=False), utc_now()))  # fmt: skip


def keep_sent(conn: sqlite3.Connection, conversation_id: str, message_id: int, model_id: str, text: str,
              labels: list[dict[str, str]]) -> None:  # fmt: skip
    """(83.4) What went to the cloud for this message - the copy of the last SENT_KEPT messages' requests."""
    conn.execute("INSERT INTO personal_sent (conversation_id, message_id, model_id, text, labels, created_at) VALUES"
                 " (?, ?, ?, ?, ?, ?) ON CONFLICT (conversation_id, message_id) DO UPDATE SET model_id ="
                 " excluded.model_id, text = excluded.text, labels = excluded.labels, created_at = excluded.created_at",
                 (conversation_id, message_id, model_id, text, json.dumps(labels, ensure_ascii=False),
                  utc_now()))  # fmt: skip
    conn.execute("DELETE FROM personal_sent WHERE conversation_id = ? AND message_id NOT IN (SELECT message_id FROM"
                 " personal_sent WHERE conversation_id = ? ORDER BY message_id DESC LIMIT ?)",
                 (conversation_id, conversation_id, SENT_KEPT))  # fmt: skip


def sent(conn: sqlite3.Connection, conversation_id: str, message_id: int | None = None) -> Any:
    if message_id is None:
        return [r["message_id"] for r in conn.execute("SELECT message_id FROM personal_sent WHERE conversation_id = ?"
                                                      " ORDER BY message_id", (conversation_id,))]  # fmt: skip
    row = conn.execute("SELECT * FROM personal_sent WHERE conversation_id = ? AND message_id = ?",
                       (conversation_id, message_id)).fetchone()  # fmt: skip
    if row is None:
        return None
    return {"message_id": row["message_id"], "model_id": row["model_id"], "text": row["text"],
            "labels": json.loads(row["labels"]), "created_at": row["created_at"]}  # fmt: skip


# ---------------------------------------------------------------- a request masked


def read_found(text: str) -> Callable[[str], dict[str, list[str]] | None]:
    """The local model's answer read: only what stands in the text word for word (a name it made up is no find)."""

    def read(answer: str) -> dict[str, list[str]] | None:
        match = re.search(r"\{.*\}", answer or "", re.S)
        if not match:
            return None
        try:
            data = json.loads(match.group())
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None
        out: dict[str, list[str]] = {}
        for key in ("names", "addresses"):
            items = data.get(key) if isinstance(data.get(key), list) else []
            out[key] = [s for s in dict.fromkeys(" ".join(str(i).split()) for i in items) if 2 <= len(s) <= 200
                        and s in " ".join(text.split())]  # fmt: skip
        return out

    return read


def texts_of(prompt: list[dict[str, Any]]) -> list[str]:
    return [e["content"] for e in prompt if isinstance(e.get("content"), str) and e["content"]]


SKIP_RAW = frozenset({"signature", "data", "id", "tool_use_id", "type", "model", "role", "stop_reason"})


def _mask_raw(value: Any, table: Table) -> Any:
    if isinstance(value, str):
        return table.mask(value)
    if isinstance(value, list):
        return [_mask_raw(v, table) for v in value]
    if isinstance(value, dict):
        return {k: (v if k in SKIP_RAW else _mask_raw(v, table)) for k, v in value.items()}
    return value


def mask_prompt(prompt: list[dict[str, Any]], table: Table) -> list[dict[str, Any]]:
    """The request with every value of the table out of it: the texts, the calls' arguments, a service's own blocks
    (not their signatures). Pictures go as they are - they are not looked at."""
    out = []
    for entry in prompt:
        entry = dict(entry)
        if isinstance(entry.get("content"), str):
            entry["content"] = table.mask(entry["content"])
        if entry.get("tool_calls"):
            entry["tool_calls"] = [{**c, "input": _mask_raw(c.get("input", {}), table)} for c in entry["tool_calls"]]
        if entry.get("provider_raw") is not None:
            entry["provider_raw"] = _mask_raw(entry["provider_raw"], table)
        out.append(entry)
    return out


def found_in(table: Table, texts: list[str], hidden: dict[str, list[str]], model_found: list[dict]) -> None:
    """The table filled from what the rules and the local model found in the request's texts."""
    keep = set(hidden.get("keep") or [])
    for text in texts:
        for kind, value in by_rules(text, hidden.get("words"), keep):
            table.label_of(kind, value)
    kept = {k.casefold() for k in keep}
    for found in model_found:
        for name in found.get("names") or []:
            if name.casefold() not in kept:
                table.label_of("NAME", name)
        for address in found.get("addresses") or []:
            if address.casefold() not in kept:
                table.label_of("ADDRESS", address)


def prepare(conn: sqlite3.Connection, conversation_id: str | None,
            messages: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], Table | None]:  # fmt: skip
    """(83.6) A question outside the chat's turns to a cloud model - the judge's, the council's, the quick answer's:
    the rules and the person's words with the chat's own table (no local model is asked here: the chat's names
    found before are in its table). (messages, None) when the filter is off."""
    if not on_for(conn, conversation_id):
        return messages, None
    table = load(conn, conversation_id)
    found_in(table, texts_of(messages), words(conn), [])
    masked = mask_prompt(messages, table)
    save(conn, table)
    return masked, table


def finder(conn: sqlite3.Connection, roles: dict[str, str], models: list[dict[str, Any]]) -> str | None:
    """(83.3) The local model that looks for names and addresses: the role's, else any local one; None - none here."""
    chosen = roles.get(ROLE)
    local = [m for m in models if m["locality"] == "local" and m["enabled"]]
    if chosen and any(m["id"] == chosen for m in local):
        return chosen
    return local[0]["id"] if local else None
