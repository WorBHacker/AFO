"""(70.1) What a person can do here right now: the cards of the empty chat (stage 70). Each scenario says what it
needs - a chat model, one that sees pictures, one that works with tools, a picture model, the narrator's voice, a
video model - and whether that is here: «Готово», «Скачать» (with its size, when the hub knows it), «Через облако»
(a cloud model with a key does it - not while «Только локальные модели» is on), «На этом компьютере нельзя».

Only what the hub already knows is used - the models' catalog, what is installed, the sound engine's parts, the sizes
the first-run wizard was given (`Setup.last_offers`): no request goes to the network for the cards. (70.4) The time:
measured where there are measurements (the chat's answers of 30 days, the pictures drawn), else words by the kind of
work - seconds, minutes, tens of minutes."""

from __future__ import annotations

import sqlite3
import statistics
import sys
from datetime import UTC, datetime, timedelta
from typing import Any

from common.i18n import N_, tr

from . import privacy, store
from .stats import model_stats

SCENARIOS: tuple[dict[str, str], ...] = (
    {"id": "ask", "title": N_("Спросить что угодно"), "hint": N_("Вопрос, письмо, перевод — ответ за секунды"),
     "needs": "chat", "kind": "seconds", "icon": "chat"},
    {"id": "file", "title": N_("Вопрос по файлу"), "hint": N_("PDF, Word или Excel: ответ с номером страницы"),
     "needs": "chat", "kind": "seconds", "icon": "file", "sample": "pdf"},
    {"id": "picture", "title": N_("Объяснить картинку"), "hint": N_("Что на фото, скриншоте или схеме"),
     "needs": "vision", "kind": "seconds", "icon": "image", "sample": "image"},
    {"id": "draw", "title": N_("Нарисовать"), "hint": N_("Картинка по описанию, на этом компьютере"),
     "needs": "image", "kind": "seconds", "icon": "sparkle"},
    {"id": "speak", "title": N_("Озвучить текст"), "hint": N_("Голос диктора читает ваш текст"),
     "needs": "voice", "kind": "seconds", "icon": "sound"},
    {"id": "agent", "title": N_("Поручить агенту"), "hint": N_("Задача по шагам: план, работа, отчёт"),
     "needs": "tools", "kind": "minutes", "icon": "agent"},
    {"id": "goal", "title": N_("Цель в проекте"), "hint": N_("Работа до результата в папке проекта"),
     "needs": "tools", "kind": "tens", "icon": "target"},
    {"id": "film", "title": N_("Снять ролик"), "hint": N_("Короткий фильм по вашей идее и фото"),
     "needs": "video", "kind": "tens", "icon": "video"},
)  # fmt: skip
KIND_WORDS = {"seconds": N_("секунды"), "minutes": N_("минуты"), "tens": N_("десятки минут")}
NEED_WORDS = {
    "chat": N_("нужна модель для чата"),
    "vision": N_("нужна модель, видящая картинки"),
    "tools": N_("нужна модель, которая работает с инструментами"),
    "image": N_("нужна модель картинок"),
    "voice": N_("нужен голос диктора"),
    "video": N_("нужна модель видео"),
}
ANSWER_TOKENS = 400  # a typical first answer, for its time from the measured speed


def gigabytes(size: int) -> str:
    """A download's size as the cards say it: «4,7 ГБ», «850 МБ»."""
    if size >= 2**30:
        return tr("{size} ГБ", size=f"{size / 2**30:.1f}".replace(".", ","))
    return tr("{size} МБ", size=max(1, round(size / 2**20)))


def _models(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [m for m in store.list_models(conn) if m["enabled"] and not str(m["id"]).startswith("claude-code/")]


def _fits(model: dict[str, Any], need: str) -> bool:
    caps = model.get("capabilities") or {}
    if need == "vision":
        return bool(caps.get("vision"))
    if need == "tools":
        return caps.get("tools") is not False and caps.get("tools_tried") != "text"
    return True


def _said(seconds: float) -> str:
    if seconds < 90:
        return tr("около {count} с", count=max(1, round(seconds)))
    return tr("около {count} мин", count=max(2, round(seconds / 60)))


def _measured(conn: sqlite3.Connection, scenario: dict[str, str], local: list[dict[str, Any]]) -> str:
    """(70.4) The time from what was measured here: a chat's answers, the pictures drawn; '' - nothing measured."""
    if scenario["needs"] in ("chat", "vision") and local:
        ids = {m["id"] for m in local}
        speeds = [e for e in model_stats(conn) if e["model_id"] in ids and e.get("tok_s")]
        if speeds:
            best = max(speeds, key=lambda e: e["tok_s"])
            return _said(float(best.get("ttft_s") or 0) + ANSWER_TOKENS / float(best["tok_s"]))
    if scenario["needs"] == "image":
        since = (datetime.now(UTC) - timedelta(days=30)).isoformat().replace("+00:00", "Z")
        rows = conn.execute("SELECT seconds FROM visual_jobs WHERE kind = 'image' AND status = 'done' AND seconds > 0"
                            " AND created_at >= ? ORDER BY created_at DESC LIMIT 20", (since,)).fetchall()  # fmt: skip
        if rows:
            return _said(statistics.median(r["seconds"] for r in rows))
    return ""


def offer(scenario: dict[str, str], state: str, *, size: int = 0, time: str = "", why: str = "") -> dict[str, Any]:
    words = {"ready": tr("Готово"), "cloud": tr("Через облако"), "impossible": tr("На этом компьютере нельзя"),
             "download": tr("Скачать {size}", size=gigabytes(size)) if size else tr("Скачать")}[state]  # fmt: skip
    return {"id": scenario["id"], "title": tr(scenario["title"]), "hint": tr(scenario["hint"]),
            "icon": scenario["icon"], "needs": scenario["needs"], "state": state, "words": words, "size": size,
            "why": why, "time": time or tr(KIND_WORDS[scenario["kind"]]),
            "sample": scenario.get("sample", "")}  # fmt: skip


def judged(conn: sqlite3.Connection, scenario: dict[str, str], *, have: dict[str, Any], mac: bool) -> dict[str, Any]:
    """One scenario as the card shows it. `have` - what the hub knows outside the base: pictures and videos
    installed, the voice's part, the sizes the wizard was offered."""
    need = scenario["needs"]
    sizes = have.get("sizes") or {}
    if need in ("chat", "vision", "tools"):
        models = [m for m in _models(conn) if _fits(m, need)]
        local = [m for m in models if m["locality"] == "local"]
        if local:
            return offer(scenario, "ready", time=_measured(conn, scenario, local))
        if models and not privacy.saved(conn):
            return offer(scenario, "cloud")
        return offer(scenario, "download", size=int(sizes.get("vision" if need == "vision" else "chat") or 0),
                     why=tr(NEED_WORDS[need]))  # fmt: skip
    if need == "image":
        if have.get("pictures"):
            return offer(scenario, "ready", time=_measured(conn, scenario, []))
        if have.get("no_pictures"):
            return offer(scenario, "impossible", why=tr(NEED_WORDS[need]))
        return offer(scenario, "download", size=int(sizes.get("image") or 0), why=tr(NEED_WORDS[need]))
    if need == "voice":
        voice = have.get("voice") or {}
        if voice.get("state") == "ready":
            return offer(scenario, "ready")
        return offer(scenario, "download", size=int(voice.get("size") or 0), why=tr(NEED_WORDS[need]))
    if mac:  # a film: the director's models run on Windows with an NVIDIA card (the Mac plan, M3.1)
        return offer(scenario, "impossible", why=tr("ролики снимаются на Windows с видеокартой NVIDIA"))
    if have.get("videos"):
        return offer(scenario, "ready")
    return offer(scenario, "download", size=int(sizes.get("video") or 0), why=tr(NEED_WORDS[need]))


async def offers(state: Any) -> list[dict[str, Any]]:
    """Every scenario, from the hub's state (app.state): what is here, as known now."""
    db = state.db
    have: dict[str, Any] = {"sizes": {}}
    last = getattr(getattr(state, "setup", None), "last_offers", None) or {}
    for purpose in ("chat", "vision"):
        found = last.get(purpose) or {}
        have["sizes"][purpose] = int((found.get("recommended") or {}).get("size") or 0)
    have["sizes"]["image"] = int(((last.get("image") or {}).get("recommended") or {}).get("size") or 0)
    visual = getattr(state, "visual", None)
    if visual is not None:
        try:
            pictures = await visual.models()
            have["pictures"], have["videos"] = bool(pictures.get("models")), bool(pictures.get("videos"))
        except Exception:  # the pictures' engine not set up: nothing installed
            have["pictures"] = have["videos"] = False
    sound = getattr(state, "sound", None)
    if sound is not None:
        try:
            parts = (await sound.state()).get("parts") or []
            have["voice"] = next((p for p in parts if p.get("id") == "voice"), {})
        except Exception:
            have["voice"] = {}
    mac = sys.platform == "darwin"
    return await db.acall(lambda conn: [judged(conn, s, have=have, mac=mac) for s in SCENARIOS])
