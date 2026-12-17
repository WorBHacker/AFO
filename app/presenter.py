"""What the window shows, as plain text - no Qt here, so all of it is easy to test."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from common.efforts import nearest_effort, own_efforts
from common.i18n import N_, decimal, plural, tr
from common.plain_errors import explain, plain
from hub.fit import room

__all__ = ["plural"]  # presenter.plural: the views' plural forms (common.i18n)

EFFORTS = [
    ("low", N_("низкая")),
    ("medium", N_("средняя")),
    ("high", N_("высокая")),
    ("xhigh", N_("очень высокая")),
    ("max", N_("максимальная")),
]
STATE_NAMES = {"ready": N_("готова"), "starting": N_("загружается"), "stopping": N_("выгружается"),
               "shutdown": N_("выгружается")}  # fmt: skip


def efforts(only: list[str] | None = None) -> list[tuple[str, str]]:
    """(value, label) in the window's language; `only` - those of them (a model's own, model_efforts)."""
    return [(value, tr(label)) for value, label in EFFORTS if only is None or value in only]


def model_efforts(model: dict[str, Any] | None) -> list[str]:
    """The depths a model takes, weakest first (0.1.13: the hub says them in its capabilities - a local model's chat
    template, OpenRouter's and OpenAI's lists); every one when it does not say."""
    named = ((model or {}).get("capabilities") or {}).get("efforts") or []
    return own_efforts(named) or [value for value, _label in EFFORTS]


def effort_for(model: dict[str, Any] | None, wanted: str) -> str:
    """The depth chosen, or the nearest the model takes at or below it (common.efforts, as the hub asks it)."""
    return nearest_effort(wanted, model_efforts(model))


def _state(state: str) -> str:
    return tr(STATE_NAMES[state]) if state in STATE_NAMES else state


def seconds(value: float) -> str:
    if value < 60:  # «2,5 с» in Russian: the decimal point as the language writes it (Д16.4)
        return tr("{value} с", value=decimal(f"{value:.1f}"))
    return tr("{minutes} мин {seconds} с", minutes=int(value // 60), seconds=int(value % 60))


def money(usd: float) -> str:
    """«$0,0012», «$1,50» in Russian, as «2,6 ГБ» beside it (Д16.4: «$0.0042» stood beside «14,2 ГБ»)."""
    if usd == 0:
        return "$0"
    if usd < 0.01:
        return decimal(f"${usd:.4f}")
    return decimal(f"${usd:.2f}")


def price(value: float) -> str:
    """A price per million tokens: «0,66» in Russian, as the costs beside it (Д16.4)."""
    return decimal(f"{value:g}")


_price = price


def model_label(model: dict[str, Any]) -> str:
    """'Flash-Next Coder · локальная' or 'Claude Opus 5.5 · $4/$20 за 1M'."""
    if model.get("locality") == "local":
        return tr("{name} · локальная", name=model["name"])
    prices = model.get("prices") or {}
    if prices:
        return tr("{name} · ${input}/${output} за 1M", name=model["name"], input=_price(prices.get("input", 0)),
                  output=_price(prices.get("output", 0)))  # fmt: skip
    return tr("{name} · облако", name=model["name"])


def sorted_models(models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Local models first (free, private), then cloud ones; each group by name."""
    return sorted(models, key=lambda m: (m.get("locality") != "local", m.get("name", "").lower()))


def split_blocks(content: list[dict[str, Any]]) -> tuple[str, str]:
    """A stored message's (visible text, reasoning)."""
    text = "".join(b.get("text", "") for b in content if b.get("type") == "text")
    reasoning = "".join(b.get("text", "") for b in content if b.get("type") == "reasoning")
    return text, reasoning


CUT_SHORT = ("max_tokens", "length", "model_context_window_exceeded")  # as hub/gateway/base.py says it
FILTERED = ("content_filter", "safety", "recitation", "blocklist", "prohibited_content", "spii", "language",
            "sensitive")  # fmt: skip
GAVE_UP = ("other", "error", "insufficient_system_resource")  # Gemini's, OpenRouter's, DeepSeek's


def answer_meta(usage: dict[str, Any] | None, *, stats: dict | None = None, cost: float | None = None,
                said: bool = True) -> str:  # fmt: skip
    """'46.0 т/с · 120 ток. · $0.0012' - what an answer took. Cancelled and estimated runs say so; an answer that
    `said` nothing and stopped at its limit says the model seems to have looped (portion 10, step 3: Б3)."""
    if not usage:
        return ""
    stats = stats if stats is not None else usage.get("stats") or {}
    parts = []
    if stats.get("tok_s"):
        parts.append(tr("{speed} т/с", speed=decimal(f"{stats['tok_s']:.1f}")))
    out = usage.get("output_tokens")
    if out:
        parts.append(tr("{tokens} ток.", tokens=f"{'~' if usage.get('estimated') else ''}{out}"))
    cached = usage.get("cached_input_tokens")
    if cached:
        parts.append(tr("кэш {tokens}", tokens=cached))
    cost = cost if cost is not None else usage.get("cost_usd")
    if cost:
        parts.append(money(cost))
    if stats.get("subscription"):  # Claude Code: the subscription pays; its own estimate for scale (D12)
        estimate = stats.get("cost_estimate_usd")
        parts.append(tr("подписка, по оценке ≈{cost}", cost=money(estimate)) if estimate else tr("подписка"))
    if usage.get("cancelled"):
        parts.append(tr("остановлено"))
    ended = str(usage.get("stop_reason") or "").lower()
    if ended in CUT_SHORT and not said and not usage.get("cancelled"):
        # nothing written up to the limit (gemma4-12b, the live check 2026-11-30: 13 780 tokens, an empty answer)
        parts.append(tr("ничего не написано до предела длины — модель, похоже, зациклилась; попробуйте ещё раз "
                        "или другую модель"))  # fmt: skip
    elif ended in CUT_SHORT:  # llama.cpp's and OpenAI's word: a limit or the window
        parts.append(tr("обрезано по лимиту"))
    elif ended in FILTERED:  # half a sentence with nothing under it looked like the model's whole answer (Ч66)
        parts.append(tr("ответ обрезан: сработал фильтр сервиса"))
    elif ended in GAVE_UP:
        parts.append(tr("ответ обрезан: сервис прервал его"))
    if broken_off(usage) and usage.get("hub_stopped"):  # (П4) what was kept of it as it came, AFO stopped all at once
        parts.append(tr("ответ оборван: AFO закрылось посреди ответа"))
    elif broken_off(usage) and usage.get("provider_error"):  # the service failed midway, its words (Ч56)
        usual = explain(usage["provider_error"])
        why = usual[0] if usual else cut_words(plain(usage["provider_error"]), 120)
        parts.append(tr("ответ оборван: {why}", why=why[:1].lower() + why[1:] if usual else why))
    elif broken_off(usage):
        parts.append(tr("ответ оборван: модель остановилась посреди ответа"))
    return " · ".join(parts)


def cut_words(text: str, most: int) -> str:
    """A service's words on one line, no longer than `most`."""
    line = " ".join(text.split())
    return line if len(line) <= most else line[: most - 1].rstrip() + "…"


def broken_off(usage: dict[str, Any] | None) -> bool:
    """The server stopped the answer midway - the hub's BROKE_OFF (gateway/base): «Продолжить» writes it on (Э2)."""
    return bool(usage) and usage.get("stop_reason") == "broken_off" and not usage.get("cancelled")


def claude_code_limit(info: dict[str, Any]) -> str:
    """A notice about the Claude Code subscription's limits (D12): near, or reached and until when."""
    resets = info.get("resetsAt")
    when = ""
    if isinstance(resets, int | float) and resets > 0:
        seconds = resets / 1000 if resets > 10**11 else resets  # seconds or milliseconds: the docs do not say
        when = datetime.fromtimestamp(seconds).strftime("%d.%m %H:%M")
    if info.get("status") == "rejected":
        if when:
            return tr("Claude Code: лимит подписки исчерпан до {when}", when=when)
        return tr("Claude Code: лимит подписки исчерпан")
    if when:
        return tr("Claude Code: лимит подписки близко до {when}", when=when)
    return tr("Claude Code: лимит подписки близко")


LIMIT_WINDOWS = {"five_hour": N_("5 часов"), "seven_day": N_("неделя"), "seven_day_opus": N_("неделя Opus"),
                 "seven_day_sonnet": N_("неделя Sonnet"), "overage": N_("сверх лимита"),
                 "day": N_("сутки"), "month": N_("месяц")}  # the last two: ChatGPT's  # fmt: skip


def _reset_time(seconds: float | None) -> str:
    if not seconds:
        return ""
    at = datetime.fromtimestamp(seconds)
    return at.strftime("%H:%M") if at.date() == datetime.now().date() else at.strftime("%d.%m %H:%M")


def limit_line(state: dict[str, Any]) -> str:
    """One window of the subscription's limits (20.3): «5 часов — 85 %, сброс в 15:45»; reached - «… — исчерпан»."""
    window = tr(LIMIT_WINDOWS[state["window"]]) if state.get("window") in LIMIT_WINDOWS else tr("лимит")
    when = _reset_time(state.get("resets_at"))
    if state.get("status") == "rejected":
        said = tr("исчерпан")
    elif state.get("used") is not None:
        said = f"{round(state['used'] * 100)} %"
    else:
        said = tr("близко") if state.get("status") == "allowed_warning" else tr("в норме")
    return f"{window} — {said}" + (tr(", сброс в {when}", when=when) if when else "")


def subscription(limits: list[dict[str, Any]], whose: str = "Claude Code") -> tuple[str, str, bool]:
    """A subscription - Claude Code's (20.3), ChatGPT's: the window nearest its limit in a line, the tooltip (every
    window) and whether to warn - ("", "", False) when its program has told nothing yet."""
    if not limits:
        return "", "", False
    reached = [s for s in limits if s.get("status") == "rejected"]
    worst = reached[0] if reached else max(limits, key=lambda s: (s.get("status") == "allowed_warning",
                                                                  s.get("used") or 0))  # fmt: skip
    tip = tr("Лимиты подписки {name} (по последнему сообщению):", name=whose) + "\n" + "\n".join(
        map(limit_line, limits))  # fmt: skip
    warn = bool(reached) or worst.get("status") == "allowed_warning"
    return limit_line(worst), tip, warn


def _tenths(value: float) -> str:
    """«14,7» in Russian, 14.7 in English (Д16.4): the decimal point as the window's language writes it."""
    return decimal(f"{value:.1f}")


def status_text(status: dict[str, Any] | None) -> str:
    """GPU, memory and the loaded local model in one line for the navigator's model card."""
    if not status:
        return ""
    parts = []
    gpu = status.get("gpu")
    if gpu:
        used, total = _tenths(gpu["vram_used_mib"] / 1024), _tenths(gpu["vram_total_mib"] / 1024)
        # a Mac's chip (M2.1): its graphics holds what Metal lets it of the RAM - no memory of its own; the card's line
        # says «Видеопамять», and so does its tooltip (Д16.3)
        line = tr("GPU {used}/{total} ГБ", used=used, total=total) if gpu.get("unified") else tr(
            "Видеопамять {used}/{total} ГБ", used=used, total=total)  # fmt: skip
        if gpu.get("util_pct") is not None:
            line += f" · {gpu['util_pct']}%"
        if gpu.get("temp_c") is not None:
            line += f" · {gpu['temp_c']}°C"
        parts.append(line)
    memory = status.get("memory")
    if memory and "commit_limit_gib" in memory:
        parts.append(
            # tenths: whole numbers showed 63/63 - "full" - for 62.5 of 63.4
            tr("ОЗУ {used}/{total} ГБ, выделено {committed:.0f}/{limit:.0f} ГБ", used=_tenths(memory["ram_used_gib"]),
               total=_tenths(memory["ram_total_gib"]), committed=memory["commit_used_gib"],
               limit=memory["commit_limit_gib"])
        )  # fmt: skip
    elif memory:  # a Mac (M2.1): no commit limit - its swap grows itself; said when there is one
        used, total, swap = memory["ram_used_gib"], memory["ram_total_gib"], memory.get("swap_used_gib") or 0.0
        if swap >= 0.05:
            parts.append(tr("ОЗУ {used}/{total} ГБ, подкачка {swap} ГБ", used=_tenths(used), total=_tenths(total),
                            swap=_tenths(swap)))  # fmt: skip
        else:
            parts.append(tr("ОЗУ {used}/{total} ГБ", used=_tenths(used), total=_tenths(total)))
    local = status.get("local") or {}
    if not local.get("reachable"):
        parts.append(_down(local, with_pid=True))
    elif local.get("running"):
        loaded = ", ".join(f"{r['model']} ({_state(r['state'])})" for r in local["running"])
        parts.append(tr("загружена: {models}", models=loaded))
    else:
        parts.append(tr("локальная модель не загружена"))
    power = status.get("power") or {}
    if power.get("on_battery"):  # (63.4е) a laptop unplugged: the models are slower on it
        parts.append(tr("от батареи, заряд {percent} %", percent=power.get("percent", 0)))
    return "  │  ".join(parts)


RAM_TIGHT_GIB = 2.0  # a Mac (M2.1): with less RAM free macOS swaps - a model's load pushes the rest out of it


def commit_is_tight(status: dict[str, Any] | None, margin_gib: float = 4.0) -> bool:
    """Windows is close to its commit limit (RAM + page file): loading a big model may fail. A Mac has none - its swap
    grows itself: it is close when its RAM is (RAM_TIGHT_GIB), and a model's load would be the swap's."""
    memory = (status or {}).get("memory")
    if not memory:
        return False
    if "commit_limit_gib" not in memory:
        return memory["ram_total_gib"] - memory["ram_used_gib"] < RAM_TIGHT_GIB
    return memory["commit_limit_gib"] - memory["commit_used_gib"] < margin_gib


def usage_text(totals: dict[str, Any] | None) -> str:
    if not totals:
        return ""
    return tr("Расходы: сегодня {today} · всего {total}", today=money(totals.get("today_cost_usd", 0)),
              total=money(totals.get("total_cost_usd", 0)))  # fmt: skip


def tokens_short(count: int) -> str:
    """«1,2 тыс.», «3,45 млн» - in the window's words, not the English «1.2K» among Russian ones (Д16.3)."""
    if count < 1000:
        return str(count)
    if count < 1_000_000:
        return tr("{count} тыс.", count=decimal(f"{count / 1000:.1f}"))
    return tr("{count} млн", count=decimal(f"{count / 1_000_000:.2f}"))


def tokens_words(count: int) -> str:
    """Tokens as people read them: «980», «12,4 тыс.», «200 тыс.», «1 млн» - a window of 32768 is «32 тыс.»:
    llama.cpp names its contexts by 1024s, the providers theirs by thousands."""
    if count < 1000:
        return str(count)
    unit = 1024 if count % 1024 == 0 else 1000
    value, words = (count / unit**2, N_("{count} млн")) if count >= unit * 1000 else (count / unit, N_("{count} тыс."))
    text = f"{value:.0f}" if value >= 100 else f"{value:.1f}".removesuffix(".0")
    return tr(words, count=decimal(text))


FILL_WARN = 0.8  # the line under the input turns yellow from here - or where hub/fit.py starts shortening, if lower


def context_fill(fill: dict[str, Any] | None, model: dict[str, Any] | None) -> dict[str, str]:
    """The line under the input (stage 40): how much of the chosen model's window the chat fills after its last
    answer (`fill`, the hub's) - the next request goes to that model, so another model chosen changes only «из».
    {} - no line: nothing answered yet, or Claude Code, which keeps its own context."""
    if not fill or not fill.get("used") or not model:
        return {}
    if model.get("provider", model.get("id", "").partition("/")[0]) == "claude-code":
        return {}
    used = int(fill["used"])
    about = "≈ " if fill.get("estimated") else ""
    window = int((model.get("capabilities") or {}).get("context") or 0)
    if not window:
        return {"text": tr("Контекст: {about}{used}", about=about, used=tokens_words(used)), "tone": "",
                "tip": tr("Сколько контекста модели занимает этот чат. Сколько модель вмещает, хаб не знает — "
                          "укажите это в настройках модели (щелчок).")}  # fmt: skip
    text = tr("Контекст: {about}{used} из {window}", about=about, used=tokens_words(used), window=tokens_words(window))
    if used > window:
        return {"text": text, "tone": "error",
                "tip": tr("Разговор длиннее контекста этой модели: хаб сожмёт в запросе старые результаты "
                          "инструментов и длинные старые сообщения, а если не хватит — модель откажет. Выберите "
                          "модель с большим контекстом или увеличьте его (щелчок).")}  # fmt: skip
    if fill.get("shortened"):
        return {"text": text, "tone": "warn",
                "tip": tr("Разговор не помещается целиком: старые результаты инструментов в запросе уже сжаты до "
                          "строки — сам чат остаётся целым. Больше контекста — щелчок.")}  # fmt: skip
    if used >= min(window * FILL_WARN, room(window)):
        return {"text": text, "tone": "warn",
                "tip": tr("Скоро разговор перерастёт контекст модели: хаб сожмёт в запросе старые результаты "
                          "инструментов, потом длинные старые сообщения — сам чат останется целым. Больше "
                          "контекста — щелчок.")}  # fmt: skip
    return {"text": text, "tone": "",
            "tip": tr("Сколько контекста модели занимает этот чат: последний запрос и ответ. Щелчок — настройка "
                      "контекста модели.")}  # fmt: skip


@dataclass
class Session:
    """What the models did since this window opened: tokens and money, for the capsule's list."""

    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    requests: int = 0

    def add(self, usage: dict[str, Any] | None, cost: float | None) -> None:
        usage = usage or {}
        self.input_tokens += usage.get("input_tokens", 0)
        self.cached_tokens += usage.get("cached_input_tokens", 0)
        self.output_tokens += usage.get("output_tokens", 0)
        self.cost_usd += cost or 0.0
        self.requests += 1

    def text(self) -> str:
        tokens = tokens_short(self.input_tokens + self.output_tokens)
        return tr("Сессия: {tokens} ток. · {cost}", tokens=tokens, cost=money(self.cost_usd))

    def tooltip(self, totals: dict[str, Any] | None) -> str:
        lines = [
            tr("С открытия окна: {count} запросов", count=self.requests),
            tr("вход {input} (из кэша {cached}), выход {output}", input=tokens_short(self.input_tokens),
               cached=tokens_short(self.cached_tokens), output=tokens_short(self.output_tokens)),
            tr("стоимость {cost}", cost=money(self.cost_usd)),
        ]  # fmt: skip
        if totals:
            lines.append(usage_text(totals))
        return "\n".join(lines)


def hub_port(base_url: str | None) -> str:
    return ":" + base_url.rsplit(":", 1)[-1] if base_url else ""


def vram_meter(status: dict[str, Any] | None) -> tuple[float, str] | None:
    """A card's video memory. None on a Mac's chip (M2.1): its graphics has none of its own - what it holds is in the
    RAM the memory meter shows, one memory said once (Design.md, «Правила минимализма», 1); Metal's share of it is in
    the card's tooltip (status_text)."""
    gpu = (status or {}).get("gpu")
    if not gpu or not gpu.get("vram_total_mib") or gpu.get("unified"):
        return None
    ratio = gpu["vram_used_mib"] / gpu["vram_total_mib"]
    used, total = decimal(f"{gpu['vram_used_mib'] / 1024:.1f}"), decimal(f"{gpu['vram_total_mib'] / 1024:.1f}")
    return ratio, tr("{used}/{total} ГБ", used=used, total=total)


def commit_meter(status: dict[str, Any] | None) -> tuple[float, str] | None:
    """Windows' commit (RAM + page file); a Mac's RAM - it has no commit limit (M2.1). Whole numbers, both: the
    tooltip has the tenths."""
    memory = (status or {}).get("memory")
    if memory and "commit_limit_gib" not in memory and memory.get("ram_total_gib"):
        used, total = memory["ram_used_gib"], memory["ram_total_gib"]
        return used / total, tr("{used:.0f}/{total:.0f} ГБ", used=used, total=total)
    if not memory or not memory.get("commit_limit_gib"):
        return None
    ratio = memory["commit_used_gib"] / memory["commit_limit_gib"]
    return ratio, tr("{used:.0f}/{total:.0f} ГБ", used=memory["commit_used_gib"], total=memory["commit_limit_gib"])


def gpu_load(status: dict[str, Any] | None) -> str:
    gpu = (status or {}).get("gpu") or {}
    parts = [f"{gpu['util_pct']}%"] if gpu.get("util_pct") is not None else []
    if gpu.get("temp_c") is not None:
        parts.append(f"{gpu['temp_c']}°C")
    return "GPU " + " · ".join(parts) if parts else ""


def _down(local: dict[str, Any], *, with_pid: bool = False) -> str:
    """llama-swap does not answer - or cannot: another program holds its port (23.4). Said as the engine (193): its
    place taken, by which program - short, the program's name whole in the navigator's width (193б: «место движка
    занято другой программой: strata.exe» was cut before the name); the port and the pid - in the card's tooltip."""
    taken = local.get("taken_by")
    if not taken:
        return tr("движок не отвечает")
    if with_pid:
        return tr("место движка занято другой программой: {name} (pid {pid}, порт {port})", port=taken["port"],
                  name=taken["name"], pid=taken["pid"])  # fmt: skip
    return tr("место движка занято: {name}", name=taken["name"])


def local_model(status: dict[str, Any] | None) -> str:
    local = (status or {}).get("local") or {}
    if not local.get("reachable"):
        return _down(local)
    running = local.get("running") or []
    if not running:  # a Mac's chip has no video memory of its own (M2.1)
        return tr("модель не загружена") if ((status or {}).get("gpu") or {}).get("unified") else tr(
            "видеопамять свободна")  # fmt: skip
    return ", ".join(f"{r['model']} · {_state(r['state'])}" for r in running)


# --- budgets (D12) ---

PERIODS = [("day", N_("за день")), ("week", N_("за неделю")), ("month", N_("за месяц"))]
HARD_ACTIONS = [("ask", N_("спрашивать")), ("block", N_("запрещать"))]
PROVIDER_NAMES = {
    "anthropic": "Anthropic",
    "gemini": "Google Gemini",
    "vertex": "Google Vertex AI",
    "openai": "OpenAI",
    "openrouter": "OpenRouter",
    "deepseek": "DeepSeek",
}
STATE_ORDER = {"ok": 0, "soft": 1, "hard": 2}


def periods() -> list[tuple[str, str]]:
    return [(value, tr(label)) for value, label in PERIODS]


def hard_actions() -> list[tuple[str, str]]:
    return [(value, tr(label)) for value, label in HARD_ACTIONS]


def provider_name(ref: str) -> str:
    return PROVIDER_NAMES.get(ref, ref)


def budget_title(budget: dict[str, Any]) -> str:
    """'Все платные модели за месяц' / 'Anthropic за день'."""
    who = provider_name(budget["scope_ref"]) if budget["scope"] == "provider" else tr("Все платные модели")
    return f"{who} {dict(periods()).get(budget['period'], budget['period'])}"


def budget_line(budget: dict[str, Any]) -> str:
    """'Anthropic за день: $4.10 из $10.00 (предупреждение с $5.00)'."""
    used = money(budget.get("spent_usd", 0))
    if budget.get("hard_usd") is not None:
        text = tr("{used} из {limit}", used=used, limit=money(budget["hard_usd"]))
        if budget.get("soft_usd") is not None:
            text += tr(" (предупреждение с {soft})", soft=money(budget["soft_usd"]))
    else:
        text = tr("{used}, предупреждение с {soft}", used=used, soft=money(budget["soft_usd"]))
    return f"{budget_title(budget)}: {text}"


def budgets_state(budgets: list[dict[str, Any]]) -> str:
    """The worst state among the budgets: 'ok', 'soft' or 'hard'."""
    return max((b.get("state", "ok") for b in budgets), key=STATE_ORDER.get, default="ok")


def _dear(over: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The budgets not used up that a request may still take past their limit (stage 20.2)."""
    return [b for b in over if b.get("state") != "hard" and "estimate_usd" in b]


def budget_ask_title(over: list[dict[str, Any]]) -> str:
    return tr("Бюджета может не хватить") if _dear(over) else tr("Бюджет исчерпан")


def budget_question(over: list[dict[str, Any]], *, going_on: bool = False) -> str:
    """`going_on`: asked of «Продолжить» under a broken-off answer (problem 329), not of a message."""
    dear = _dear(over)
    if not dear:
        lines = "\n".join(f"• {budget_line(b)}" for b in over)
        if going_on:
            return tr("Бюджет исчерпан:\n{lines}\n\nПродолжить ответ всё равно? Это отметится в журнале хаба.",
                      lines=lines)  # fmt: skip
        return tr("Бюджет исчерпан:\n{lines}\n\nОтправить запрос всё равно? Это отметится в журнале хаба.", lines=lines)
    lines = "\n".join(f"• {budget_line(b)}" + (tr(", осталось {left}", left=money(b["left_usd"])) if b in dear else "")
                      for b in over)  # fmt: skip
    estimate = money(max(b["estimate_usd"] for b in dear))
    if going_on:
        return tr("Продолжение может стоить до {estimate} — больше, чем осталось в бюджете:\n{lines}\n\nОценка — по "
                  "длине разговора и самому длинному ответу модели. Продолжить ответ всё равно? Это отметится в "
                  "журнале хаба.", estimate=estimate, lines=lines)  # fmt: skip
    return tr("Запрос может стоить до {estimate} — больше, чем осталось в бюджете:\n{lines}\n\nОценка — по длине "
              "разговора и самому длинному ответу модели; её уменьшит «Предел ответа» модели в «Модели». Отправить "
              "запрос всё равно? Это отметится в журнале хаба.", estimate=estimate, lines=lines)  # fmt: skip


def budget_refusal(over: list[dict[str, Any]]) -> str:
    """Why a paid request is not sent at all: a blocking budget used up, or with less left than it may cost."""
    dear = _dear(over)
    if not dear:
        return tr("Бюджет исчерпан, платные запросы запрещены: {budget}", budget=budget_line(over[0]))
    return tr("Запрос может стоить до {estimate}, а в бюджете «{title}» осталось {left} — платные запросы сверх "
              "предела запрещены", estimate=money(dear[0]["estimate_usd"]), title=budget_title(dear[0]),
              left=money(dear[0]["left_usd"]))  # fmt: skip


def budget_event_text(kind: str, budget: dict[str, Any]) -> str:
    """The status-bar line for budget.warning / budget.exceeded."""
    title, used = budget_title(budget), money(budget.get("spent_usd", 0))
    if kind == "warning":
        return tr("Бюджет «{title}»: потрачено {used}, достигнут порог предупреждения {soft}", title=title, used=used,
                  soft=money(budget["soft_usd"]))  # fmt: skip
    if budget.get("hard_action") == "block":
        return tr("Бюджет «{title}» исчерпан: {used} из {limit}. Новые платные запросы — запрещены", title=title,
                  used=used, limit=money(budget["hard_usd"]))  # fmt: skip
    return tr("Бюджет «{title}» исчерпан: {used} из {limit}. Новые платные запросы — только с подтверждением",
              title=title, used=used, limit=money(budget["hard_usd"]))  # fmt: skip
