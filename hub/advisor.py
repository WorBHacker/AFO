"""Which model for this chat or task (stage 6, D11), and what a task may cost before it runs (D12).

The hub ranks the models it has by what matters to the user - quality, speed and price, weighed by their priority -
from what it saw them do here (hub/stats.py): speed, errors, how agent tasks ended, money per answer; a local model
already in video memory answers without the minute-long swap. What rules a model out is said, not hidden: a chat
holding a project only local models may see (D10), a budget used up with no way past it (D12), Claude Code without
a project. Nothing is switched silently (D11): the window shows the advice, the user picks. A model the user marked
as writing Russian with errors (25.5, its settings) comes after every unmarked one and is advised only when no
other may answer.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from common.i18n import tr

from . import budgets, model_settings, stats, store
from .gateway.chatgpt_provider import NAME as CHATGPT

PRIORITIES = {  # weights of quality, speed, price
    "balanced": (0.4, 0.3, 0.3),
    "quality": (0.7, 0.15, 0.15),
    "speed": (0.2, 0.6, 0.2),
    "price": (0.2, 0.2, 0.6),
}
TYPICAL = {"input_tokens": 4000, "output_tokens": 600}  # an answer's tokens when the hub has not seen the model yet
QUALITY = (("opus", 0.95), ("fable", 0.95), ("sonnet", 0.8), ("haiku", 0.55))  # a prior by family, before stats
LOCAL_QUALITY = 0.55
DEFAULT_STEPS = 6


def _prior(model: dict[str, Any]) -> float:
    name = f"{model['id']} {model['name']}".lower()
    return next((q for word, q in QUALITY if word in name), LOCAL_QUALITY if model["locality"] == "local" else 0.7)


def answer_cost(model: dict[str, Any], seen: dict[str, Any] | None) -> float:
    """Money per answer: what it cost here on average, else its prices at a typical answer's tokens."""
    if seen and seen["requests"] and seen["cost_usd"]:
        return seen["cost_usd"] / seen["requests"]
    prices = model.get("prices") or {}
    million = 1_000_000
    return (
        TYPICAL["input_tokens"] * prices.get("input", 0) + TYPICAL["output_tokens"] * prices.get("output", 0)
    ) / million


def advise(
    conn: sqlite3.Connection,
    *,
    conversation_id: str | None = None,
    project_ids: list[str] | None = None,
    priority: str = "balanced",
    loaded: set[str] | None = None,
    unified: bool = False,
) -> dict[str, Any]:
    """{recommended, priority, options: [{model_id, name, score, reasons, blocked, estimate_usd}]} - best first,
    the blocked ones last with why. `unified` - a Mac's chip (M2.2): a local model is in its one memory, not in video
    memory."""
    weights = PRIORITIES.get(priority, PRIORITIES["balanced"])
    seen = {m["model_id"]: m for m in stats.model_stats(conn)}
    projects: list[dict[str, Any]] = []
    if conversation_id or project_ids:  # a new chat has its projects before it exists
        ids = store.conversation_projects(conn, conversation_id) if conversation_id else project_ids or []
        for pid in ids:
            row = conn.execute("SELECT name, cloud_ok FROM projects WHERE id = ?", (pid,)).fetchone()
            if row is not None:
                projects.append(dict(row))
    local_only = [p["name"] for p in projects if not p["cloud_ok"]]
    loaded = loaded or set()
    options = []
    roles = model_settings.current(conn, model_settings.ALL)[1].get("roles") or {}
    for model in store.list_models(conn):
        if model["hidden"]:  # the user took it out of the picker (D39)
            continue
        mine = seen.get(model["id"])
        reasons: list[str] = []
        blocked = None
        cloud = model["locality"] == "cloud"
        if cloud and local_only:
            blocked = tr("«{projects}» — только для локальных моделей (D10)", projects=", ".join(local_only))
        elif model["prices"]:
            over = budgets.reached(conn, model["id"])
            if over and not all(b["hard_action"] == "ask" for b in over):
                blocked = tr("бюджет исчерпан")
            elif over:
                reasons.append(tr("бюджет исчерпан — только с подтверждением"))
        quality = _prior(model)
        if mine and mine.get("runs"):
            quality = 0.5 * quality + 0.5 * (mine["run_success"] or 0)
            reasons.append(tr("задачи агентов: {done} из {runs}", done=mine["runs_done"], runs=mine["runs"]))
        if mine and mine["error_rate"]:
            quality *= 1 - min(mine["error_rate"], 0.9)
            reasons.append(tr("ошибки {percent:.0f}%", percent=mine["error_rate"] * 100))
        speed = min((mine or {}).get("tok_s") or (80 if cloud else 60), 120) / 120
        ref = model["model_ref"]
        if not cloud:
            if ref in loaded:
                speed = min(speed + 0.3, 1.0)
                reasons.insert(0, tr("уже в памяти") if unified else tr("уже в видеопамяти"))
            else:
                speed *= 0.7  # a swap first
                reasons.insert(0, tr("загрузится в память (до пары минут)") if unified
                               else tr("загрузится в видеопамять (до пары минут)"))  # fmt: skip
        if mine and mine.get("tok_s"):
            reasons.append(tr("{speed:g} т/с здесь", speed=mine["tok_s"]))
        cost = answer_cost(model, mine)
        subscription = (model.get("capabilities") or {}).get("subscription")
        if subscription:
            price = 0.9
            reasons.append(tr("платит подписка ChatGPT") if model["provider"] == CHATGPT
                           else tr("платит подписка Claude Code"))  # fmt: skip
        elif cost:
            price = 1 / (1 + cost * 40)
            if mine and mine["cost_usd"]:
                reasons.append(tr("≈ ${cost:.4f} за ответ по прошлым ответам", cost=cost))
            else:
                reasons.append(tr("≈ ${cost:.4f} за ответ", cost=cost))
        else:
            price = 1.0
            reasons.append(tr("бесплатно"))
        score = weights[0] * quality + weights[1] * speed + weights[2] * price
        if roles.get("chat") == model["id"]:  # the user's choice for chats counts a little (D39); never alone
            score += 0.05
            reasons.append(tr("ваша модель для чатов"))
        weak = bool(model.get("weak_russian"))  # the user's own mark (25.5)
        if weak:
            reasons.append(tr("пишет по-русски с ошибками"))
        score = round(score, 3)
        options.append({"model_id": model["id"], "name": model["name"], "score": score, "reasons": reasons,
                        "blocked": blocked, "weak": weak, "estimate_usd": round(cost, 6)})  # fmt: skip
    options.sort(key=lambda o: (o["blocked"] is not None, o["weak"], -o["score"], o["name"]))
    best = next((o["model_id"] for o in options if o["blocked"] is None), None)
    return {"recommended": best, "priority": priority if priority in PRIORITIES else "balanced", "options": options}


def run_estimate(conn: sqlite3.Connection, profile: dict[str, Any]) -> dict[str, Any]:
    """What a task of this agent may cost, before it runs (D12): its past tasks, else its model's answers."""
    rows = conn.execute(
        "SELECT cost_usd, steps FROM agent_runs WHERE profile_id = ? AND status = 'done'", (profile["id"],)
    ).fetchall()
    if rows:
        cost = sum(r["cost_usd"] for r in rows) / len(rows)
        return {"estimate_usd": round(cost, 6), "basis": tr("по {count} прошлым задачам этого агента", count=len(rows))}
    model = store.get_model(conn, profile["model_id"])
    if model is None:
        return {"estimate_usd": None, "basis": tr("модель недоступна")}
    seen = {m["model_id"]: m for m in stats.model_stats(conn)}.get(model["id"])
    steps = (seen or {}).get("run_steps") or DEFAULT_STEPS
    cost = answer_cost(model, seen) * steps
    return {"estimate_usd": round(cost, 6), "basis": tr("≈ {steps:g} шагов по цене ответа модели", steps=steps)}


# ---------------------------------------------------------------- (82) «Авто»: the hub picks, and says why

AUTO = "auto"  # the chat's model «Авто»: the hub picks one by its rules for each message
AUTO_DAY = "auto.day_usd"  # what «Авто» may spend a day on paid cloud models; unset - no paid cloud (decision В3)
MARGIN = 1024  # tokens of an answer's room past the question


class AutoError(ValueError):
    pass


def auto_day(conn: sqlite3.Connection) -> float | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (AUTO_DAY,)).fetchone()
    try:
        value = float(json.loads(row["value"])) if row is not None else None
    except TypeError, ValueError:
        return None
    return value if value is not None and value >= 0 else None


def set_auto_day(conn: sqlite3.Connection, usd: float | None) -> None:
    if usd is None:
        conn.execute("DELETE FROM settings WHERE key = ?", (AUTO_DAY,))
        return
    conn.execute("INSERT INTO settings (key, value, updated_at) VALUES (?, ?, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))"
                 " ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                 (AUTO_DAY, json.dumps(round(float(usd), 4))))  # fmt: skip


def auto_spent(conn: sqlite3.Connection) -> float:
    """What «Авто»'s answers cost today: their usage carries its mark."""
    since = budgets.period_start("day")
    row = conn.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM usage WHERE ts >= ? AND json_extract(meta, '$.auto')"
                       " IS NOT NULL", (since,)).fetchone()  # fmt: skip
    return float(row[0])


def pick(
    conn: sqlite3.Connection,
    *,
    conversation_id: str | None = None,
    project_ids: list[str] | None = None,
    loaded: set[str] | None = None,
    unified: bool = False,
    pictures: bool = False,
    prompt_tokens: int = 0,
    local_only: bool = False,
) -> dict[str, Any]:
    """(82.1) The model «Авто» takes, by its rules in order: 1) privacy - a project closed to the cloud and the switch
    «Только локальные модели» take the cloud away; 2) fit - it sees pictures when one goes, the question fits its
    window; 3) a model already in memory; 4) «Авто»'s day budget - a paid cloud model only once the person set it,
    and while it lasts; 5) the advisor's score. A weaker model is never taken silently: the reason says why. AutoError
    when none may answer."""
    advice = advise(conn, conversation_id=conversation_id, project_ids=project_ids, loaded=loaded, unified=unified)
    day, notes, said, fits = auto_day(conn), [], [], []  # notes - why each was set aside; said - what the reason names
    left = None if day is None else max(day - auto_spent(conn), 0.0)
    loaded, cut = loaded or set(), False
    for option in advice["options"]:
        model = store.get_model(conn, option["model_id"])
        if model is None or not model["enabled"]:
            continue
        caps = model.get("capabilities") or {}
        cloud = model["locality"] == "cloud"
        if option["blocked"]:
            if cloud and "D10" in option["blocked"]:
                said.append(tr("проект закрыт от облака"))
            notes.append(option["blocked"])
            continue
        if cloud and local_only:
            said.append(tr("включено «Только локальные модели»"))
            continue
        sees = caps.get("vision")
        if pictures and (sees is False or (sees is None and not cloud)):  # a local one not known to see: it does not
            notes.append(tr("не все модели видят картинки"))
            continue
        window = caps.get("context")
        if prompt_tokens and isinstance(window, int) and 0 < window < prompt_tokens + MARGIN:
            notes.append(tr("вопрос не помещается в окно модели"))
            cut = True
            continue
        paid = cloud and bool(model["prices"]) and not caps.get("subscription")
        if paid and (left is None or left < option["estimate_usd"]):
            if left is not None:
                said.append(tr("бюджет «Авто» на сегодня исчерпан"))
            notes.append(tr("платное облако — только в пределах дня «Авто»"))
            continue
        in_memory = not cloud and model["model_ref"] in loaded
        fits.append((not in_memory, bool(pictures and sees is not True), option, model))
    if not fits:
        why = "; ".join(dict.fromkeys(said + notes)) or tr("нет доступной модели")
        raise AutoError(tr("«Авто» не нашло модели для этого вопроса: {why}", why=why))
    fits.sort(key=lambda f: (f[0], f[1]))  # stable: the advisor's order (weak last, by score) stays within
    option, model = fits[0][2], fits[0][3]
    local = model["locality"] != "cloud"
    reasons = option["reasons"][:1] if local else []  # in memory, or how long its loading may take (risk 3)
    if pictures:
        reasons.append(tr("видит картинки"))
    if cut:
        reasons.append(tr("вопрос помещается"))
    reasons += list(dict.fromkeys(said))
    reasons += [r for r in option["reasons"][1 if local else 0 :] if r not in reasons][:2]
    if option["weak"] and tr("пишет по-русски с ошибками") not in reasons:
        reasons.append(tr("пишет по-русски с ошибками"))
    return {"model_id": model["id"], "name": model["name"], "reasons": reasons, "reason": " · ".join(reasons)}
