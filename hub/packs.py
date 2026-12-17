"""(Stage 80) Packs of settings: a ready set - skills, errands, instruction presets, the connections they need - as one
settings file (hub/portable.py) with a pack's head: its id, name, version and what it needs. No secret goes in; the
other computer asks only for what it lacks (connections, models). A newer version of a pack changes its own records,
it does not add them twice (their `pack` column). A pack from someone else installs as «чужой»: everything off, its
scripts and commands shown first (decision В3: no signature, no shop). Three packs come with AFO (hub/packs/)."""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from common.i18n import N_, tr

from . import calendar as cal
from . import connectors, mail, portable, schedule, skills, store, telegram, websearch

FOLDER = Path(__file__).with_name("packs")
# the built-in packs' names and words, for the catalog of the window's languages (they live in hub/packs/*.json)
SAID = (N_("Разработчик"), N_("Ролики"), N_("Документы"),
        N_("Обзор изменений, поиск причины ошибки, недельный отчёт по проекту; ответы кодом и коротко."),
        N_("Сценарий ролика из идеи, идеи роликов на неделю по свежим новостям темы; сценарист коротких роликов."),
        N_("Выписка в таблицу, разбор «Загрузок», разбор почты; деловое письмо и краткое изложение документа."),
        )  # fmt: skip
VERSION_RE = re.compile(r"^[0-9][0-9A-Za-z.\-]{0,19}$")


class PackError(ValueError):
    pass


RUSSIAN = "абвгдеёжзийклмнопрстуфхцчшщъыьэюя"  # i18n: keep - the letters a pack's name is written in Latin by
LATIN = "abvgdeejziiklmnoprstufhccss_y_eua"


def _slug(name: str) -> str:
    made = re.sub(r"[^a-z0-9]+", "-", name.lower().translate(str.maketrans(RUSSIAN, LATIN))).strip("-")
    return portable.PACK_ID.sub("", made)[:40] or "pack"


def builtin() -> list[dict[str, Any]]:
    """AFO's own packs: what each is and holds."""
    out = []
    for path in sorted(FOLDER.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        head = data["pack"]
        counts = {k: len(data.get(part) or []) for k, part in (("skills", "skills"), ("errands", "schedules"),
                                                                  ("presets", "presets"))}  # fmt: skip
        out.append({"id": head["id"], "name": tr(head["name"]), "about": tr(head.get("about", "")),
                    "version": head["version"], **counts})  # fmt: skip
    return out


def builtin_data(pack_id: str) -> dict[str, Any] | None:
    for path in FOLDER.glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("pack", {}).get("id") == pack_id:
            return data
    return None


def build(conn: sqlite3.Connection, body: dict[str, Any]) -> dict[str, Any]:
    """(80.2) A pack of the chosen skills, errands and presets: their blanks empty, the projects left out, every text
    that looks like a key cut out; what it needs - the connections its errands and the person name, their models."""
    name = " ".join(str(body.get("name") or "").split())[:80]
    if not name:
        raise PackError(tr("у пакета должно быть имя"))
    version = str(body.get("version") or "1.0").strip()
    if not VERSION_RE.match(version):
        raise PackError(tr("версия пакета — например 1.0 или 2.1"))
    paths = {p.id: p.path for p in portable.list_projects(conn)}
    found = {
        "skills": portable._skills_out(conn, paths, only={int(i) for i in body.get("skills") or []}),
        "schedules": portable._schedules_out(
            conn, paths, only={str(i) for i in body.get("schedules") or []}, blank=True
        ),
        "presets": portable._presets_out(conn, paths, only={str(n) for n in body.get("presets") or []}),
    }
    if not any(found.values()):
        raise PackError(tr("в пакете ничего нет — выберите дела, навыки или заготовки"))
    for entry in found["schedules"]:  # a pack's errand: no model of this computer, no folder of its own
        entry["goal"].pop("model_id", None)
        if entry["trigger"].get("kind") == "file":
            entry["trigger"] = {"kind": "button"}
    needs = sorted({c for c in body.get("connectors") or [] if connectors.get(c)} | {
        n for e in found["schedules"] for n in _errand_needs(e)})  # fmt: skip
    parts, redacted = portable._scrubbed(found)
    head = {"id": _slug(name), "name": name, "version": version, "about": str(body.get("about") or "")[:300],
            "needs": {"connectors": needs, "models": []}}  # fmt: skip
    return {"kind": portable.KIND, "version": portable.VERSION, "exported_at": portable.utc_now(),
            "redacted": redacted, "pack": head, **parts}  # fmt: skip


def _errand_needs(entry: dict[str, Any]) -> set[str]:
    """The connections a ready errand needs (hub/errands.py's NEEDS) by the catalog's names."""
    from . import errands

    found = errands.get(str(entry.get("builtin") or ""))
    words = {"mail": "mail", "web": "web"}
    return {words[n] for n in (found or {}).get("needs", ()) if n in words}


async def missing(state: Any, pack: dict[str, Any]) -> dict[str, list[str]]:
    """(80.2) What this computer lacks of what the pack needs: connections (by name) and models."""
    needs = pack.get("needs") or {}
    lacking = []
    for connector_id in needs.get("connectors") or []:
        entry = connectors.get(str(connector_id))
        if entry is None:
            continue
        if connector_id == "mail":
            ok = await state.db.acall(mail.account) is not None and bool(state.secrets.get(mail.PASSWORD))
        elif connector_id == "calendar":
            ok = bool(state.secrets.get(cal.LINK))
        elif connector_id == "web":
            ok = await websearch.engine(state.secrets, state.db) is not None
        elif connector_id == "telegram":
            ok = bool(state.secrets.get(telegram.TOKEN)) and await state.db.acall(telegram.linked_chat) is not None
        else:
            ok = any(s.get("catalog") == connector_id for s in await state.db.acall(
                lambda conn: __import__("hub.mcp_client", fromlist=["servers"]).servers(conn)))  # fmt: skip
        if not ok:
            lacking.append(tr(entry["name"]))
    models = [m for m in needs.get("models") or [] if await state.db.acall(
        lambda conn, m=m: store.get_model(conn, str(m))) is None]  # fmt: skip
    return {"connectors": lacking, "models": models}


def shown(pack: dict[str, Any], lacking: dict[str, list[str]], builtin_pack: bool) -> dict[str, Any]:
    return {"id": pack.get("id", ""), "name": str(pack.get("name") or ""), "version": str(pack.get("version") or ""),
            "about": str(pack.get("about") or ""), "missing": lacking, "builtin": builtin_pack,
            "foreign": not builtin_pack}  # fmt: skip


__all__ = ["PackError", "build", "builtin", "builtin_data", "missing", "schedule", "shown", "skills"]
