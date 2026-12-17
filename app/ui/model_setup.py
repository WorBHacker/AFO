"""The models' settings in the window (stage 8, D39): the panel «Модели» - for each model of the hub, shown in the
picker or not, its own name, what it can do, its prices, the answer's parameters (only those its provider takes) with
the presets «Точно / Баланс / Творчески», the default reasoning depth and a system prompt; the general row holds the
system prompt for every model. A save is a new version; an earlier one can be taken back. «Проверить» asks the model
one short question with these settings: its words, how soon, how fast, what it cost.
"""

from __future__ import annotations

import json
import math
import re
import time
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from common.i18n import N_, decimal, tr
from common.llama_memory import RESERVE_GIB, draft_load, estimate, moe_load, quantized_cache
from common.plain_errors import plain
from hub.gateway.base import PRICES_FRESH_DAYS

from .. import presenter
from . import rows
from .mac_window import keys
from .project_rows import local_time

if TYPE_CHECKING:
    from .controller import Controller

GENERAL = "*"  # the general row in the window ('' at the hub)
UNREAD = N_("Настройки не прочитаны: {error} — сохранять нечего, откройте модель снова")
# («Стабилизация» portion 9, step 5) what the tools probe found (hub/tool_probe.py), in the model's sheet
TOOLS_TRIED = {
    "native": N_("Проба: модель вызывает инструменты сама."),
    "text": N_("Проба: модель пишет вызовы текстом — хаб их читает, но с проектом надёжнее модель, что вызывает сама."),
    "none": N_("Проба: модель не вызвала инструмент — для работы с проектом возьмите другую."),
}
# the local models' provider is the engine: said «Локальные», not by the program's name (DirectorIssues 193)
PROVIDERS = {"llama-swap": N_("Локальные"), "anthropic": "Claude", "claude-code": "Claude Code",
             "chatgpt": "ChatGPT", "openai": "OpenAI", "gemini": "Gemini", "vertex": "Vertex AI",
             "deepseek": "DeepSeek", "openrouter": "OpenRouter"}  # fmt: skip
NUMBERS = ("temperature", "top_p", "top_k", "min_p", "repeat_penalty", "max_tokens")
INTEGERS = ("top_k", "max_tokens")
LABELS = {"temperature": (N_("Температура"), N_("0–2, выше — разнообразнее")), "top_p": ("top_p", "0–1"),
          "top_k": ("top_k", "1–1000"), "min_p": ("min_p", "0–1"),
          "repeat_penalty": (N_("Штраф за повтор"), N_("0,5–2")),
          "max_tokens": (N_("Предел ответа"), N_("токенов"))}  # fmt: skip
PRESETS = [("precise", N_("Точно")), ("balanced", N_("Баланс")), ("creative", N_("Творчески"))]
PRICES = [("input", N_("Вход")), ("output", N_("Выход")), ("cache_read", N_("Чтение кэша")),
          ("cache_write", N_("Запись кэша"))]  # fmt: skip
TRISTATE = ("", "yes", "no")  # as the provider says / yes / no
# «для опытных»: the context's budgets and the tools' portions (D22, hub/limits.py)
BUDGETS = [("map", N_("Карта проектов, токенов")), ("project", N_("Карточка проекта, токенов")),
           ("linked", N_("Связанный проект, токенов")), ("live", N_("Что происходит, токенов")),
           ("notes", N_("Заметки, токенов")), ("file_lines", N_("read_file, строк")),
           ("search_matches", N_("Поиск, совпадений")), ("terminal_lines", N_("Терминал, строк"))]  # fmt: skip
# which model does what (the general row): the role, its name, what it is for
ROLES = [("chat", N_("Модель нового чата"), N_("выбирается сама в каждом новом чате")),
         ("cards", N_("Карточки проектов"), N_("лучше локальная: карточка видит код проекта")),
         ("agents", N_("Новые агенты"), N_("модель нового профиля агента")),
         ("coordinator", N_("Координатор"), N_("раздаёт подзадачи другим агентам")),
         ("planner", N_("Автономный агент: планировщик"), N_("делит задачу агента на шаги")),
         ("executor", N_("Автономный агент: исполнитель"), N_("выполняет шаги задачи")),
         ("vision", N_("Зрение"), N_("модель с картинками — смотрит на экран")),
         ("judge", N_("Проверка цели"), N_("судья режима «Цель»: только читает и сверяет сделанное с договором; "
                                           "лучше не та же модель, что работает")),
         ("director", N_("Режиссёр"), N_("пишет сценарий ролика в «Студии» по идее и фото товара; нужна модель, "
                                         "которая видит картинки. Облачной модели фото уходит в облако")),
         ("fallback", N_("Запасная"), N_("отвечает, если модель упала с ошибкой или отказала")),
         ("complete", N_("Дописывание кода"), N_("серый текст в редакторе; лучше маленькая локальная, загруженная "
                                                 "рядом с моделью чата — иначе дописывание на паузе")),
         ("edit", N_("Правка в редакторе"), N_("Ctrl+I над выделенным: модель предлагает замену, вы её принимаете "
                                               "или нет")),
         ("quick", N_("Быстрый ответ"), N_("окно по клавише поверх любой программы, когда никакая локальная модель "
                                           "не загружена; загруженная отвечает без ожидания")),
         ("research", N_("Исследование"), N_("читает страницы режима «Исследование» и выписывает факты с цитатами; "
                                             "лучше быстрая локальная — страницы не уходят в облако")),
         ("personal", N_("Фильтр личного"), N_("находит имена и адреса перед отправкой облачной модели; только "
                                               "локальная — текст не уходит в облако")),
         ("review", N_("Проверка изменений"), N_("читает изменения проекта перед коммитом: замечания по строкам и "
                                                 "текст коммита; не выбрана — модель чата"))]  # fmt: skip
FILL_ROLE = "complete"  # its model is asked of the hub: is it trained to fill code in (Н4)
BLANK: dict[str, Any] = {"name": "", "hidden": False, "weak_russian": False, "context": "", "tools": "", "vision": "",
                         "price_input": "",
                         "price_output": "", "price_cache_read": "", "price_cache_write": "", "temperature": "",
                         "top_p": "", "top_k": "", "min_p": "", "repeat_penalty": "", "max_tokens": "", "stop": "",
                         "thinking": "", "refusal_vector": "", "preset": "", "effort": "", "system_prompt": "",
                         "roles": {},
                         **{f"budget_{name}": "" for name, _label in BUDGETS}}  # fmt: skip


def number(text: str, label: str, *, whole: bool = False) -> float | int | None:
    """A field's number: '' is "not set", a comma is a decimal point; anything else is said back - «inf», «nan» and
    1e999 too (the settings' audit, Н25: `int(inf)` escaped `save`, and JSON refused them as a library's English)."""
    text = text.strip().replace(",", ".").replace(" ", "")
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        raise ValueError(tr("{label}: «{text}» — не число", label=label, text=text))
    if whole:
        if value != int(value):
            raise ValueError(tr("{label}: нужно целое число", label=label))
        return int(value)
    return value


def shown(value: Any) -> str:
    """A number as a field shows it: no ".0" on whole ones."""
    if value is None:
        return ""
    if isinstance(value, float) and value == int(value):
        return str(int(value))
    return str(value)


def price_words(caps: dict[str, Any], today: date) -> list[str]:
    """What the sheet says of a cloud model's prices (stage 20.1): when they were checked, and old ones marked; a
    promotion and when it ends, an announced change, a promotion that ended since - compare."""
    words = []
    asof = caps.get("prices_asof")
    if asof:
        old = (today - date.fromisoformat(asof)).days > PRICES_FRESH_DAYS
        words.append(tr("цены на {date}", date=asof) + (tr(" — старше {days} дней, сверьте", days=PRICES_FRESH_DAYS)
                                                       if old else ""))  # fmt: skip
    ahead = (caps.get("prices_ahead") or [None])[0]
    if ahead:
        then = tr("${input}/${output} за 1M", input=presenter.price(ahead["prices"].get("input", 0)),
                  output=presenter.price(ahead["prices"].get("output", 0)))  # fmt: skip
        words.append(tr("акция до {date}, потом {then}", date=ahead["since"], then=then) if ahead.get("promo_end")
                     else tr("с {date} — {then}", date=ahead["since"], then=then))  # fmt: skip
    if caps.get("promo_ended"):
        words.append(tr("акция кончилась {date} — сверьте цену", date=caps["promo_ended"]))
    return words


def draft_of(settings: dict[str, Any]) -> dict[str, Any]:
    """The hub's settings as the panel's fields (text, flags, choices)."""
    caps = settings.get("capabilities") or {}
    prices = settings.get("prices") or {}
    params = settings.get("params") or {}
    out = dict(BLANK)
    out.update({
        "name": settings.get("name", ""),
        "hidden": bool(settings.get("hidden")),
        "weak_russian": bool(settings.get("weak_russian")),
        "context": shown(caps.get("context")),
        "tools": "" if "tools" not in caps else "yes" if caps["tools"] else "no",
        "vision": "" if "vision" not in caps else "yes" if caps["vision"] else "no",
        "stop": "\n".join(params.get("stop") or []),
        "thinking": "" if "thinking" not in params else "on" if params["thinking"] else "off",
        "refusal_vector": "" if "refusal_vector" not in params else "on" if params["refusal_vector"] else "off",
        "preset": settings.get("preset", ""),
        "effort": settings.get("effort", ""),
        "system_prompt": settings.get("system_prompt", ""),
        "roles": dict(settings.get("roles") or {}),
    })  # fmt: skip
    for part, _label in PRICES:
        out[f"price_{part}"] = shown(prices.get(part))
    for name, _label in BUDGETS:
        out[f"budget_{name}"] = shown((settings.get("context_budget") or {}).get(name))
    for name in NUMBERS:
        out[name] = shown(params.get(name))
    return out


def settings_of(draft: dict[str, Any], accepts: list[str], *, general: bool = False) -> dict[str, Any]:
    """The fields back as the hub's settings; a field the hub would refuse is said here first (ValueError)."""
    if general:
        out = {"system_prompt": draft["system_prompt"].strip()} if draft["system_prompt"].strip() else {}
        roles = {role: model_id for role, model_id in (draft.get("roles") or {}).items() if model_id}
        return {**out, "roles": roles} if roles else out
    out: dict[str, Any] = {}
    if draft["hidden"]:
        out["hidden"] = True
    if draft["weak_russian"]:
        out["weak_russian"] = True
    if draft["name"].strip():
        out["name"] = draft["name"].strip()
    caps: dict[str, Any] = {}
    context = number(draft["context"], tr("Контекст"), whole=True)
    if context is not None:
        caps["context"] = context
    for cap in ("tools", "vision"):
        if draft[cap] in ("yes", "no"):
            caps[cap] = draft[cap] == "yes"
    if caps:
        out["capabilities"] = caps
    prices = {}
    for part, label in PRICES:
        value = number(draft[f"price_{part}"], tr("Цена «{label}»", label=tr(label)))
        if value is not None:
            prices[part] = value
    if prices:
        out["prices"] = prices
    params: dict[str, Any] = {}
    for name in NUMBERS:
        if name in accepts:
            value = number(draft[name], tr(LABELS[name][0]), whole=name in INTEGERS)
            if value is not None:
                params[name] = value
    stops = [line for line in draft["stop"].splitlines() if line]
    if stops and "stop" in accepts:
        params["stop"] = stops
    if draft["thinking"] in ("on", "off") and "thinking" in accepts:
        params["thinking"] = draft["thinking"] == "on"
    if draft["refusal_vector"] in ("on", "off") and "refusal_vector" in accepts:
        params["refusal_vector"] = draft["refusal_vector"] == "on"
    if params:
        out["params"] = params
    budget = {}
    for name, label in BUDGETS:
        value = number(draft[f"budget_{name}"], tr(label), whole=True)
        if value is not None:
            budget[name] = value
    if budget:
        out["context_budget"] = budget
    for key in ("preset", "effort"):
        if draft[key]:
            out[key] = draft[key]
    if draft["system_prompt"].strip():
        out["system_prompt"] = draft["system_prompt"].strip()
    return out


def provider_name(ref: str) -> str:
    return tr(PROVIDERS[ref]) if ref in PROVIDERS else ref


def choices(models: list[dict[str, Any]], current: str) -> list[dict[str, Any]]:
    """The panel's model menu: the general row, then the models by provider (hidden ones say so)."""
    items: list[dict[str, Any]] = [{"id": GENERAL, "name": tr("Все модели — общий системный промпт"), "icon": "layers",
                                    "selected": current == GENERAL}]  # fmt: skip
    by_provider: dict[str, list[dict[str, Any]]] = {}
    for model in presenter.sorted_models(models):
        by_provider.setdefault(model.get("provider") or model["id"].partition("/")[0], []).append(model)
    for provider, group in by_provider.items():
        items.append({"section": provider_name(provider), "id": ""})
        for model in group:
            note = " · ".join(s for s in (
                tr("скрыта в выборе") if model.get("hidden") else "",
                tr("пишет по-русски с ошибками") if model.get("weak_russian") else "",
                tr("своё имя, у поставщика «{name}»", name=model.get("provider_name")) if model.get("provider_name")
                and model.get("provider_name") != model["name"] else "",
                tr("настройки v{version}", version=model["settings_version"]) if model.get("settings_version") else "",
            ) if s)  # fmt: skip
            items.append({"id": model["id"], "name": model["name"], "note": note, "selected": model["id"] == current,
                          "icon": "cpu" if model.get("locality") == "local" else "cloud"})  # fmt: skip
    return items


def history_rows(history: list[dict[str, Any]], current: int) -> list[dict[str, Any]]:
    return [{"version": h["version"], "when": local_time(h.get("created_at", "")), "current": h["version"] == current,
             "what": ", ".join(k for k in h.get("settings") or {}) or tr("всё как у поставщика")}
            for h in history]  # fmt: skip


CACHE_CHOICES = ("f16", "q8_0", "q4_0")
# «Быстрее ↔ Качественнее» (10.6): the launch settings in plain words - how much the model remembers of a
# conversation and how exactly; the layers - all on the graphics card when the model fits it so, else as many as fit
# (0.1.15); the line under the presets says whether it fits. «Быстрее» - 16K («Стабилизация», portion 6: with 8K a
# project's tool definitions took 2.1K before the first message)
LAUNCH_PRESETS = {"fast": {"context": 16384, "cache_type": "q8_0"},
                  "balanced": {"context": 32768, "cache_type": "q8_0"},
                  "quality": {"context": 65536, "cache_type": "f16"}}  # fmt: skip


def preset_draft(preset: str, draft: dict[str, str], view: dict[str, Any], vram_total_mib: int | None,
                 reserve_gib: float | None = None) -> dict[str, str]:  # fmt: skip
    """The launch fields for a preset: its context (no longer than the model was trained for), its cache - f16 for a
    model a quantized cache does not fit (0.1.12, quantized_cache) - and all the layers on the graphics card only when
    the model fits it so, else as many as fit, as the installer does (0.1.15: all of a 12 GB model on a laptop's 6 GB
    card answered many times slower). A card or a model file not known - as many as fit."""
    info = view.get("info") or {}
    chosen, trained = LAUNCH_PRESETS[preset], info.get("context_trained")
    context = min(chosen["context"], trained) if trained else chosen["context"]
    cache = chosen["cache_type"] if quantized_cache(info) else "f16"
    out = {**draft, "context": str(context), "cache_type": cache, "gpu_mode": "all", "gpu_n": ""}
    return out if _whole(out, view, vram_total_mib, reserve_gib) else {**out, "gpu_mode": "auto"}


def preset_of(draft: dict[str, str], view: dict[str, Any], vram_total_mib: int | None,
              reserve_gib: float | None = None) -> str:  # fmt: skip
    return next((p for p in LAUNCH_PRESETS
                 if draft and preset_draft(p, draft, view, vram_total_mib, reserve_gib) == draft), "")  # fmt: skip


OLD_FAST = {"context": 8192, "cache_type": "q8_0"}  # «Быстрее» before «Стабилизация» portion 6 (16 thousand since)


def old_fast(draft: dict[str, str], view: dict[str, Any], vram_total_mib: int | None,
             reserve_gib: float | None = None) -> bool:  # fmt: skip
    """The launch fields are the old «Быстрее»'s (portion 8, step 7; DirectorIssues 49): as preset_draft made them
    then - 8 thousand, or the model's own trained context when that was less."""
    if not draft:
        return False
    info = view.get("info") or {}
    trained = info.get("context_trained")
    context = min(OLD_FAST["context"], trained) if trained else OLD_FAST["context"]
    cache = OLD_FAST["cache_type"] if quantized_cache(info) else "f16"
    out = {**draft, "context": str(context), "cache_type": cache, "gpu_mode": "all", "gpu_n": ""}
    if not _whole(out, view, vram_total_mib, reserve_gib):
        out = {**out, "gpu_mode": "auto"}
    return out == draft and preset_of(draft, view, vram_total_mib, reserve_gib) == ""


# (45.1в) a model AFO installed through its Strata: Strata's own settings (hub/strata.py's checked) as the panel's
# choices - "0" requests at once: Strata's own, fit to the card
STRATA_CHOICES = {
    "context": [("32768", N_("32 тыс.")), ("65536", N_("64 тыс.")), ("131072", N_("128 тыс.")),
                ("262144", N_("256 тыс."))],
    "kv": [("int8", N_("обычная (int8)")), ("q4_0", N_("вдвое меньше (q4_0)")), ("k8v4", "k8v4"),
           ("fp16", N_("без сжатия (fp16)"))],
    "parallel": [("0", N_("сама")), ("1", "1"), ("2", "2"), ("4", "4")],
    "drafting": [("auto", N_("сама")), ("mtp", "MTP"), ("dflash2", N_("DFlash2 (+1,2 ГБ)")), ("off", N_("выкл"))],
}  # fmt: skip


def launch_problem(view: dict[str, Any], whole: str = "") -> str:
    """What the sheet says is wrong beside a model's launch settings: its block's own problem (a one-line
    command, a block the hub cannot read), the numbers of its command the hub did not read (ВО16: `unread`, as
    the command says them), and what is wrong with the whole file (`whole`: saved not in UTF-8) - the hub's words
    in plain ones (DirectorIssues 193б: «…правьте config.yaml вручную»)."""
    said = [plain(view.get("problem") or "")]
    if view.get("unread"):
        said.append(tr("AFO не разобрала в команде модели: {words}. В поле показано обычное значение, а в файле "
                       "написанное остаётся, пока вы не поменяете это поле.", words=view["unread"]))  # fmt: skip
    return " ".join(s for s in (*said, plain(whole)) if s)


def launch_problem_more(view: dict[str, Any], whole: str = "", path: str = "") -> str:
    """«Подробнее» under that problem (193б): the engine's settings file by its name and place, the hub's own words
    where the line says them otherwise."""
    if not (view.get("problem") or view.get("unread") or whole):
        return ""
    own = [s for s in (view.get("problem") or "", whole) if s and plain(s) != s]
    return "\n".join([*own, tr("Файл настроек движка: {path}", path=path) if path else ""]).strip()


def hub_words(text: str) -> str:
    """A hub's refusal as it said it, for «Подробнее» (193б) - when the line says it in other words; else ''."""
    return text if text and plain(text) != text else ""


def strata_draft(view: dict[str, Any]) -> dict[str, str]:
    """(45.1в) Its Strata settings as the panel's choices; {} - not a model of AFO's Strata."""
    found = view.get("strata") or {}
    return {key: str(found.get(key, "")) for key in STRATA_CHOICES} if found else {}


def strata_changes(draft: dict[str, str], view: dict[str, Any]) -> dict[str, Any]:
    """What of the choices differs from the model's, as the hub takes it (numbers as numbers)."""
    was = strata_draft(view)
    return {key: int(value) if key in ("context", "parallel") else value for key, value in draft.items()
            if was and value != was.get(key)}  # fmt: skip


def ttl_shown(view: dict[str, Any]) -> str:
    """A model's `ttl` - seconds in the file - as the field's minutes: to a tenth, finer where a tenth would show a
    ttl that is not zero as «0» (0 is «never»)."""
    minutes = view.get("ttl", 0) / 60
    return shown(round(minutes, 1) or round(minutes, 2) or minutes)


def launch_draft(view: dict[str, Any]) -> dict[str, str]:
    """A llama-swap model's launch settings as the panel's fields; a Mixture-of-Experts model's - where its experts
    are too (44.5: `moe_mode` card / n / ram, `moe_n` layers, `moe_cache` MB)."""
    layers = view.get("gpu_layers", "all")
    out = {"context": str(view.get("context") or ""), "gpu_mode": layers if layers in ("all", "auto") else "n",
           "gpu_n": "" if layers in ("all", "auto") else str(layers), "flash_attn": view.get("flash_attn", "auto"),
           "cache_type": view.get("cache_type", "f16"), "parallel": str(view.get("parallel") or 1),
           "ttl_min": ttl_shown(view)}  # fmt: skip
    if (view.get("info") or {}).get("experts"):
        out.update(moe_mode="ram" if view.get("cpu_moe") else "n" if view.get("n_cpu_moe") else "card",
                   moe_n=str(view.get("n_cpu_moe") or ""), moe_cache=str(view.get("moe_cache_mib") or ""))  # fmt: skip
    return out


def _experts(draft: dict[str, str]) -> dict[str, Any]:
    """Where the fields keep the experts, as the hub's settings (ValueError when unreadable)."""
    mode = draft["moe_mode"]
    layers = number(draft["moe_n"], tr("Эксперты скольких первых слоёв в ОЗУ"), whole=True) if mode == "n" else 0
    cache = number(draft["moe_cache"], tr("Кэш экспертов, МБ"), whole=True) if mode == "ram" else 0
    return {"cpu_moe": mode == "ram", "n_cpu_moe": layers or 0, "moe_cache_mib": cache or 0}


def placement(view: dict[str, Any]) -> dict[str, Any]:
    """Where a command keeps a Mixture-of-Experts model's experts - as the tuning keeps it (`placed`, 44.2)."""
    return {"gpu_layers": view.get("gpu_layers"), "cpu_moe": bool(view.get("cpu_moe")),
            "n_cpu_moe": int(view.get("n_cpu_moe") or 0),
            "moe_cache_mib": int(view.get("moe_cache_mib") or 0)}  # fmt: skip


def experts_words(view: dict[str, Any]) -> str:
    """Where a command keeps the experts, in words (44.5)."""
    if view.get("cpu_moe"):
        cache = view.get("moe_cache_mib") or 0
        return tr("все в ОЗУ, их кэш {gb} ГБ на видеокарте", gb=decimal(f"{cache / 1024:.1f}")) if cache else \
            tr("все в ОЗУ")  # fmt: skip
    if view.get("n_cpu_moe"):
        n = int(view["n_cpu_moe"])
        return tr("{n} {layers} в ОЗУ", n=n, layers=presenter.plural(n, "первый слой", "первых слоя", "первых слоёв"))
    if view.get("gpu_layers") == "auto":
        return tr("как раскладывает движок")
    return tr("все на видеокарте")


def moe_text(state: dict[str, Any], model_id: str, launch: dict[str, Any]) -> tuple[str, str]:
    """The models view's line about a Mixture-of-Experts model's experts (44.5) and its tone: what the tuning found,
    while the command keeps them as it left them; else where the command keeps them. ('', '') - no experts, or a Mac's
    chip (M2.2): its experts are not kept apart."""
    if not (launch.get("info") or {}).get("experts") or launch.get("unified"):
        return "", ""
    result = ((state.get("results") or {}).get(model_id) or {}).get("moe") or {}
    where = experts_words(launch)
    if result.get("status") == "failed":
        return tr("Эксперты MoE не подобраны: {error}", error=plain(result.get("error") or "")), "error"
    if result.get("status") in ("better", "same") and result.get("placed") == placement(launch):
        before, after = result.get("before") or {}, result.get("after") or {}
        if result.get("kind") == "now":
            return tr("Эксперты MoE: быстрее всего как сейчас — {where} (ответ {speed} ток/с).", where=where,
                      speed=f"{after.get('tg', 0):.0f}"), ""  # fmt: skip
        text = tr("Эксперты MoE: {where} — ответ {before} → {after} ток/с", where=where,
                  before=f"{before.get('tg', 0):.0f}", after=f"{after.get('tg', 0):.0f}")  # fmt: skip
        if before.get("pp") and after.get("pp"):
            text += tr(", чтение подсказки {before} → {after} ток/с", before=f"{before['pp']:.0f}",
                       after=f"{after['pp']:.0f}")  # fmt: skip
        return text + ".", "ok"
    return tr("Эксперты MoE: {where}.", where=where), ""


def launch_changes(draft: dict[str, str], view: dict[str, Any]) -> dict[str, Any]:
    """The fields back as the hub's changes - only what differs from the config now (ValueError when unreadable)."""
    out: dict[str, Any] = {}
    ttl = number(draft["ttl_min"], tr("Выгружать через"), whole=False) or 0
    # the field is minutes, the file keeps seconds: only a field the person changed is written - 100 s shows as 1.7,
    # and read back from the field it was 102 at any save of another setting
    if ttl != float(ttl_shown(view)):
        ttl_s = round(ttl * 60)
        if ttl_s != view.get("ttl", 0):
            out["ttl"] = ttl_s
    if not view.get("editable"):
        return out
    context = number(draft["context"], tr("Контекст"), whole=True)
    if context and context != view.get("context"):
        out["context"] = context
    layers: str | int = draft["gpu_mode"]
    if layers == "n":
        layers = number(draft["gpu_n"], tr("Слои на видеокарте"), whole=True) or 0
    if layers != view.get("gpu_layers"):
        out["gpu_layers"] = layers
    for key in ("flash_attn", "cache_type"):
        if draft[key] != view.get(key):
            out[key] = draft[key]
    parallel = number(draft["parallel"], tr("Параллельных запросов"), whole=True)
    if parallel and parallel != view.get("parallel"):
        out["parallel"] = parallel
    if "moe_mode" in draft:  # 44.5: the experts, where the fields keep them
        now = placement(view)
        out.update({key: value for key, value in _experts(draft).items() if value != now[key]})
    return out


ESTIMATE_TONES = {"over": "error", "split": "warn", "auto": "warn"}  # the estimate's verdict: the text's colour
# the line under the presets (0.1.15): the estimate's verdict in plain words, and its colour
SLOWER = N_("Поместится не вся: часть ляжет в обычную память — в несколько раз медленнее.")
VERDICTS = {"fits": (N_("Поместится в видеокарту целиком — быстро."), "ok"), "split": (SLOWER, "warn"),
            "auto": (SLOWER, "warn"),
            "over": (N_("Не поместится: с этими настройками модель больше видеокарты. Выберите „сколько поместится“ "
                        "или модель меньше."), "error")}  # fmt: skip
# a Mac's chip (M2.2): its graphics and the processor in the same RAM - the «card» is what Metal lets the graphics have
MAC_SLOWER = N_("Поместится не вся: часть будет считать процессор — в несколько раз медленнее.")
MAC_OVER = N_("Не поместится: с этими настройками модели мало памяти, что Metal даёт графике. Выберите „сколько "
              "поместится“ или модель меньше.")  # fmt: skip
MAC_VERDICTS = {"fits": (N_("Поместится на графику чипа целиком — быстро."), "ok"), "split": (MAC_SLOWER, "warn"),
                "auto": (MAC_SLOWER, "warn"), "over": (MAC_OVER, "error")}  # fmt: skip
# a Mixture-of-Experts model whose experts the fields keep in RAM, the rest on the card - the fastest for it (44)
EXPERTS_FIT = N_("Поместится: часть модели в обычной памяти — так она быстрее всего.")
# the actions of the tuning part of the sheet: their word goes under its rows (0.1.15 step 8б)
TUNE_ACTIONS = ("speedUp", "speedOff", "tune", "tuneAll", "tuneCancel", "tuneAuto")
# «Ускорить» for a model not whole on the card asks first (0.1.15 step 7), by the line's tone
SPEED_UP_ASKS = {"warn": N_("Поместится не вся: часть ляжет в обычную память — в несколько раз медленнее. Черновой "
                            "модели для ускорения тоже нужно место в видеокарте, поэтому быстрее, скорее всего, не "
                            "станет, а скачать придётся несколько сотен мегабайт. Надёжнее взять модель меньше. Всё "
                            "равно ускорить?"),
                 "error": N_("Не поместится: с этими настройками модель больше видеокарты. Сначала выберите „сколько "
                             "поместится“ или модель меньше — черновой модели для ускорения тоже нужно место в "
                             "видеокарте. Всё равно ускорить?")}  # fmt: skip
MAC_SPEED_UP_ASKS = {"warn": N_("Поместится не вся: часть будет считать процессор — в несколько раз медленнее. "
                                "Черновой модели для ускорения тоже нужно место на графике, поэтому быстрее, скорее "
                                "всего, не станет, а скачать придётся несколько сотен мегабайт. Надёжнее взять модель "
                                "меньше. Всё равно ускорить?"),
                     "error": N_("Не поместится: с этими настройками модели мало памяти, что Metal даёт графике. "
                                 "Сначала выберите „сколько поместится“ или модель меньше — черновой модели для "
                                 "ускорения тоже нужно место на графике. Всё равно ускорить?")}  # fmt: skip


def _cache_refused(draft: dict[str, str], info: dict[str, Any]) -> bool:
    """A quantized KV cache this model's attention head does not take - llama.cpp will not start it (0.1.12)."""
    return draft["cache_type"] not in ("f16", "bf16", "f32") and not quantized_cache(info)


def _found(draft: dict[str, str], view: dict[str, Any], vram_total_mib: int | None,
           reserve_gib: float | None) -> dict[str, Any]:  # fmt: skip
    """estimate() for the fields of a model whose file was read (ValueError when a field is unreadable)."""
    context = number(draft["context"], tr("Контекст"), whole=True) or view.get("context") or 4096
    layers: str | int = draft["gpu_mode"]
    if layers == "n":
        layers = number(draft["gpu_n"], tr("Слои"), whole=True) or 0
    moe = moe_load(_experts(draft)) if "moe_mode" in draft else moe_load(view)  # the fields' experts (44.5)
    return estimate(view["info"], context=int(context), cache_type=draft["cache_type"], gpu_layers=layers,
                    mmproj_bytes=view.get("mmproj_bytes") or 0, mmproj_on_gpu=bool(view.get("mmproj_on_gpu")),
                    vram_total_mib=vram_total_mib, reserve_gib=RESERVE_GIB if reserve_gib is None else reserve_gib,
                    draft=draft_load(view), moe=moe,  # the draft (42.2), experts in RAM (44.1)
                    unified=bool(view.get("unified")))  # a Mac's chip (M2.2)  # fmt: skip


def _whole(draft: dict[str, str], view: dict[str, Any], vram_total_mib: int | None, reserve_gib: float | None) -> bool:
    """Whether all of the model's layers with these fields fit the video memory - a draft model partly in RAM
    («split» with all the layers) does not change where the model's own go; a card or a file not known - no."""
    if not view.get("info"):
        return False
    try:
        return _found(draft, view, vram_total_mib, reserve_gib)["verdict"] in ("fits", "split")
    except ValueError:
        return False


def launch_judged(draft: dict[str, str], view: dict[str, Any], vram_total_mib: int | None,
                  reserve_gib: float | None = None) -> tuple[str, str]:  # fmt: skip
    """What the fields would take of the video memory and RAM, said before anything is written - and its tone
    ('error': it does not fit, 'warn': slower, '': fine or unknown)."""
    info = view.get("info")
    if not view.get("editable"):
        return "", ""
    if not info:
        return tr("Оценки памяти нет: {reason}", reason=view.get("file_error") or tr("файл модели не прочитан")), ""
    try:
        found = _found(draft, view, vram_total_mib, reserve_gib)
    except ValueError as exc:
        return str(exc), ""
    if _cache_refused(draft, info):  # 0.1.12
        head = next(n for n in (info.get("value_length"), info.get("key_length")) if n and n % 32)
        return tr("Сжатие KV-кэша {type} этой модели не подходит: её голова внимания — {head} значений, а {type} "
                  "хранит их блоками по 32. Движок её так не запустит — выберите f16.", type=draft["cache_type"],
                  head=head), "error"  # fmt: skip
    return found["text"], ESTIMATE_TONES.get(found["verdict"], "")


def launch_verdict(draft: dict[str, str], view: dict[str, Any], vram_total_mib: int | None,
                   reserve_gib: float | None = None) -> tuple[str, str]:  # fmt: skip
    """The line under the presets (0.1.15): whether the model with these fields fits the graphics card, in plain
    words, and its tone ('ok', 'warn', 'error'); ('', '') - not known, or the estimate below says what is wrong."""
    info = view.get("info")
    if not view.get("editable") or not info or _cache_refused(draft, info):
        return "", ""
    try:
        found = _found(draft, view, vram_total_mib, reserve_gib)
    except ValueError:
        return "", ""
    if found["verdict"] == "fits" and found.get("experts_gb"):
        return tr(EXPERTS_FIT), "ok"
    text, tone = (MAC_VERDICTS if view.get("unified") else VERDICTS).get(found["verdict"], ("", ""))
    return (tr(text), tone) if text else ("", "")


def launch_estimate(draft: dict[str, str], view: dict[str, Any], vram_total_mib: int | None,
                    reserve_gib: float | None = None) -> str:  # fmt: skip
    return launch_judged(draft, view, vram_total_mib, reserve_gib)[0]


def check_text(result: dict[str, Any]) -> str:
    if not result.get("ok"):
        return tr("Не ответила: {error}", error=plain(result.get("error") or result.get("text") or tr("нет ответа")))
    parts = [tr("«{text}»", text=result.get("text") or "…")]
    if result.get("ttft_s") is not None:
        parts.append(tr("первое слово через {seconds} с", seconds=result["ttft_s"]))
    if result.get("tok_s"):
        parts.append(tr("{speed} ток/с", speed=result["tok_s"]))
    parts.append(tr("всего {seconds} с", seconds=result.get("seconds", 0)))
    cost = result.get("cost_usd") or 0
    parts.append(tr("бесплатно") if not cost else presenter.money(cost))
    return " · ".join(parts)


def speed(measured: dict[str, Any] | None, key: str) -> str:
    value = (measured or {}).get(key)
    return f"{value:.0f}" if isinstance(value, int | float) else "?"


def settings_words(settings: dict[str, Any]) -> str:
    """What the tuning wrote, in words: flash attention, the KV cache, ubatch, threads."""
    parts = []
    if settings.get("flash_attn"):
        parts.append(tr("flash attention вкл") if settings["flash_attn"] == "on" else tr("flash attention выкл"))
    if settings.get("cache_type"):
        parts.append(tr("KV-кэш {type}", type=settings["cache_type"]))
    if settings.get("ubatch"):
        parts.append(f"ubatch {settings['ubatch']}")
    if settings.get("threads"):
        parts.append(f"{settings['threads']} {presenter.plural(settings['threads'], 'поток', 'потока', 'потоков')}")
    return ", ".join(parts)


# what guessing ahead the tuning chose (hub/tuning.py spec_variants), in words
SPEC_KINDS = {"draft": N_("черновая модель {draft}"),
              "draft_fewer": N_("черновая модель {draft}, часть слоёв модели в ОЗУ"),
              "draft_experts": N_("черновая модель {draft}, ещё часть экспертов MoE в ОЗУ"),
              "mtp": N_("слой MTP самой модели"),
              "ngram": N_("ngram (повторы уже написанного)")}  # fmt: skip
# a draft made for one model (44.4; 44.7: an MTP head of its own file), by the kind of guessing it takes
DRAFT_WORDS = {"draft-dflash": N_("черновик DFlash {draft}"), "draft-eagle3": N_("черновик EAGLE-3 {draft}"),
               "draft-mtp": N_("слой MTP из файла {draft}")}  # fmt: skip


def draft_on_its_way(state: dict[str, Any], model_id: str) -> dict[str, Any]:
    """This model's draft on its way, from the hub's answer or event: each model's own (`draftings`, portion 2, step
    6: one `drafting` made the first one's download write over the second's «Ищу…»); an older hub - its one
    `drafting`, when it is this model's."""
    if isinstance(state.get("draftings"), dict):
        return state["draftings"].get(model_id) or {}
    drafting = state.get("drafting") or {}
    return drafting if drafting.get("model_id") == model_id else {}


def spec_text(state: dict[str, Any], model_id: str, launch: dict[str, Any], drafting: dict[str, Any]
              ) -> tuple[str, str]:  # fmt: skip
    """The models view's line about guessing ahead (42.6) and its tone: the draft model on its way (the hub's
    `drafting`), what the tuning found - while the model's command is as it left it - or what the command has."""
    if drafting.get("model_id") == model_id:
        if drafting.get("looking"):  # 0.1.15 step 6: from the first second of «Ускорить»
            return tr("Ищу черновую модель для ускорения на Hugging Face…"), ""
        if drafting.get("error"):
            return tr("Черновая модель не скачалась: {error}", error=plain(drafting["error"])), "error"
        if drafting.get("total"):
            return tr("Качаю черновую модель {name}: {done} из {total}…", name=drafting.get("name") or "",
                      done=rows.mb(drafting.get("done") or 0), total=rows.mb(drafting["total"])), ""  # fmt: skip
    spec = ((state.get("results") or {}).get(model_id) or {}).get("spec") or {}
    current = launch.get("spec") or {}
    kinds = current.get("type") or ""
    if spec.get("status") == "unsupported":  # 12д: the hub says where a build that can is got, by the one running
        if spec.get("advice"):
            return tr("Эта версия движка не умеет угадывать вперёд — {advice}.", advice=spec["advice"]), ""
        return tr("Эта версия движка не умеет угадывать вперёд — обновите движок в «Первом запуске»."), ""
    if spec.get("status") == "failed":
        return tr("Ускорение не подобрано: {error}", error=plain(spec.get("error") or "")), "error"
    if spec.get("status") in ("better", "same") and (spec.get("kind") == "none") == (not kinds):
        if spec["kind"] == "none":
            text = tr("Угадывание вперёд не дало выигрыша — выключено (ответ {speed} ток/с).",
                      speed=f"{spec['before']:.0f}")  # fmt: skip
            short = spec.get("short") or {}
            if short.get("short_gb") and short.get("context"):
                text += " " + tr("Черновой модели не хватило {gb} ГБ видеопамяти; с контекстом {context} она "
                                 "поместится — его можно уменьшить выше.", gb=decimal(f"{short['short_gb']:.1f}"),
                                 context=presenter.tokens_words(short["context"]))  # fmt: skip
            elif short.get("short_gb"):
                text += " " + tr("Черновой модели не хватило {gb} ГБ видеопамяти.",
                                 gb=decimal(f"{short['short_gb']:.1f}"))  # fmt: skip
            return text, ""
        what = tr(SPEC_KINDS[spec["kind"]], draft=spec.get("draft") or "")
        if spec["kind"] in ("draft", "draft_fewer", "draft_experts") and spec.get("spec_type") in DRAFT_WORDS:
            what = tr(DRAFT_WORDS[spec["spec_type"]], draft=spec.get("draft") or "")
            what += tr(", часть слоёв модели в ОЗУ") if spec["kind"] == "draft_fewer" else ""
            what += tr(", ещё часть экспертов MoE в ОЗУ") if spec["kind"] == "draft_experts" else ""
        text = tr("Ускорение — {what}: ответ {before} → {after} ток/с", what=what, before=f"{spec['before']:.0f}",
                  after=f"{spec['after']:.0f}")  # fmt: skip
        if spec.get("accepted") is not None and spec["kind"] != "ngram":
            text += tr(", угадано {share} %", share=round(spec["accepted"] * 100))
        return text + ".", "ok"
    if kinds:
        draft = re.split(r"[\\/]", current.get("draft") or "")[-1]
        own = next((k for k in kinds.split(",") if k in DRAFT_WORDS), None)
        if draft and own:
            return tr("Сейчас: {what}.", what=tr(DRAFT_WORDS[own], draft=draft)), ""
        if draft:
            return tr("Сейчас: черновая модель {draft}.", draft=draft), ""
        if "draft-mtp" in kinds.split(","):
            return tr("Сейчас: {what}.", what=tr(SPEC_KINDS["mtp"])), ""
        return tr("Сейчас: {kinds}.", kinds="ngram" if kinds.startswith("ngram") else kinds), ""
    return tr("Угадывание вперёд не настроено. «Ускорить» скачает черновую модель, если она есть для этой модели, и "
              "замерит, что быстрее."), ""  # fmt: skip


# the tuning's measurings (hub/tuning.py): llama-bench's settings, where a MoE model's experts go (44.2), guessing ahead
TUNE_STEPS = {"bench": N_("Замер настроек: {done} из {total}"),
              "moe": N_("Замер, какую часть модели держать в обычной памяти: {done} из {total}"),
              "spec": N_("Замер ускорения (угадывание вперёд): {done} из {total}")}  # fmt: skip


def elapsed_words(since: float | None, now: float | None = None) -> str:
    """How long a measuring has gone (0.1.15 step 4), from its start by the hub's clock - the hub and the window are on
    one computer: «меньше минуты», «N мин»; no start known - ''."""
    if not since:
        return ""
    seconds = (time.time() if now is None else now) - since
    return tr("меньше минуты") if seconds < 60 else tr("{minutes} мин", minutes=int(seconds // 60))


def measuring_words(job: dict[str, Any]) -> str:
    """What is measured, how many measurements and how long this measuring has gone (0.1.15 step 4: not «0 из ?»);
    nothing measured yet - the model loads first, minutes to the first result."""
    if not job.get("total"):
        return tr("Готовлю замер…")
    line = tr(TUNE_STEPS.get(job.get("step") or "", TUNE_STEPS["bench"]), done=job.get("done") or 0,
              total=job["total"])  # fmt: skip
    if going := elapsed_words(job.get("since")):
        line += tr(", идёт {time}", time=going)
    if job.get("done"):
        return line + "…"
    return line + ". " + tr("Сначала модель загружается в память — первый результат бывает через несколько минут…")


def tune_text(state: dict[str, Any], model_id: str, *, unified: bool = False) -> str:
    """The models view's line about the tuning of this model: going on, waiting, or what it found. `unified` - a
    Mac's chip (M2.3): its graphics, not a card, waited for."""
    job = state.get("job") or {}
    mine = job.get("model_id") == model_id
    if mine and job.get("status") == "measuring":  # under it, the user's word: the models come back by themselves
        unloaded = tr("Модели на это время выгружены из памяти, после замера вернутся сами.") if unified else tr(
            "Модели на это время выгружены из видеопамяти, после замера вернутся сами.")  # fmt: skip
        return measuring_words(job) + "\n" + unloaded
    if mine and job.get("status") == "checking":
        return tr("Проверяю, встаёт ли модель с новыми настройками и всем контекстом…")
    if mine and job.get("status") == "waiting" and job.get("why") == "given":  # 48.9д
        if unified:
            return tr("Жду: графика отдана вам после «Выгрузить» — „Продолжить“ в капсуле наверху.")
        return tr("Жду: видеокарта отдана вам после «Выгрузить» — „Продолжить“ в капсуле наверху.")
    held = job.get("card") or {}  # what holds the card, by name: a game, another program's model (after 45.5)
    if mine and job.get("status") == "waiting" and held.get("kind") == "game":
        return tr("Жду: на видеокарте игра {name} — замер начнётся, когда её закроют.", name=held.get("name") or "")
    if mine and job.get("status") == "waiting" and held.get("kind") == "drawing":  # no game (portion 11)
        return tr("Жду: {name} сейчас нагружает видеокарту — замер начнётся, когда нагрузка спадёт.",
                  name=held.get("name") or "")  # fmt: skip
    if mine and job.get("status") == "waiting" and held:
        return tr("Жду: видеокарту занимает {name} ({gib} ГБ) — замер начнётся, когда она её отпустит.",
                  name=held.get("name") or "", gib=decimal(f"{held.get('gib') or 0:g}"))  # fmt: skip
    if mine and job.get("status") == "waiting" and job.get("why") == "quiet":
        if unified:
            return tr("Жду тишины на графике чипа: три минуты без разговоров, Студии и игры.")
        return tr("Жду тишины на видеокарте: три минуты без разговоров, Студии и игры.")
    if mine and job.get("status") == "waiting":
        if unified:
            return tr("Жду, пока графика чипа освободится: идёт разговор, Студия или другая программа.")
        return tr("Жду, пока видеокарта освободится: идёт разговор, Студия или другая программа.")
    if model_id in (job.get("queue") or []):
        return tr("В очереди на замер.")
    result = (state.get("results") or {}).get(model_id)
    if not result:
        return tr("AFO замерит скорость модели на этом компьютере с разными настройками и запишет самые быстрые. "
                  "Модель на это время выгружается — несколько минут.")  # fmt: skip
    when = local_time(result.get("at", ""))
    if result.get("status") == "better":
        return tr("Подобрано {when}: ответ {before} → {after} ток/с, чтение подсказки {pp_before} → {pp_after} ток/с "
                  "({settings}).", when=when, before=speed(result.get("before"), "tg"),
                  after=speed(result.get("after"), "tg"), pp_before=speed(result.get("before"), "pp"),
                  pp_after=speed(result.get("after"), "pp"),
                  settings=settings_words(result.get("settings") or {}))  # fmt: skip
    if result.get("status") == "same":
        return tr("Замерено {when}: эти настройки и так самые быстрые — ответ {speed} ток/с.", when=when,
                  speed=speed(result.get("after"), "tg"))  # fmt: skip
    return tr("Не подобрано ({when}): {error}", when=when, error=plain(result.get("error") or ""))


class ModelSetup(QObject):
    changed = Signal()  # the open model, its draft, its versions, the check
    choicesChanged = Signal()
    # the tuning's line alone (0.1.15 step 4): how far a measuring got, every TICK_S - `changed` redraws the sheet, and
    # a number being typed in a launch field went back to the saved one
    tuneChanged = Signal()
    pendingChanged = Signal()  # an action asked of the hub (0.1.15 step 8б): its button and its word alone, as above
    draftingChanged = Signal()  # the draft on its way (portion 2, step 5): its line and «Ускорить» alone, as above
    # the fields' draft alone (the settings' audit, beside Н28): bound to `changed` - a check, a probe, the tuning, the
    # launch read - each took back a name or a number being typed. `whole`: the draft replaced (another model,
    # «Отменить», a preset, a version brought back) - the field being typed in takes it too
    fieldsChanged = Signal(bool)
    # (step О7 а) the launch draft's fields alone, as `fieldsChanged`: bound to `changed`, a launch field took back a
    # number being typed at a check, a probe, the tuning; `whole` - the launch draft replaced (read, a preset)
    launchFieldsChanged = Signal(bool)

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self.changed.connect(self.tuneChanged)
        self.changed.connect(self.draftingChanged)
        self._model = GENERAL
        self._info: dict[str, Any] = {}
        self._draft: dict[str, Any] = dict(BLANK)
        self._saved: dict[str, Any] = dict(BLANK)
        self._error = ""
        self._unread = ""  # why the open model's settings were not read (Н24): nothing is saved then
        self._check = ""
        self._check_failed = False  # the check said no: the sheet shows it red
        self._checking = False
        self._loading = False
        self._launch: dict[str, Any] = {}  # this model in llama-swap's config (local models), and the memory it has
        self._config_problem = ""  # what is wrong with the whole config.yaml, in the hub's words (ВО16)
        self._strata_draft: dict[str, str] = {}  # (45.1в) a model of AFO's Strata: its settings as chosen
        self._tune: dict[str, Any] = {}  # launch settings by measurement (15.2): the job, each model's result, auto
        # the drafts on their way (42.5): the hub's answer or event - each model's own (portion 2, step 6), `_drafting`
        self._draft_state: dict[str, Any] = {}
        self._told: set[str] = set()  # the results already said in the status line
        self._pending: dict[str, str] = {}  # an action asked of the hub, not answered yet -> its word (0.1.15 step 8б)
        self._launch_draft: dict[str, str] = {}
        self._vram_mib: int | None = None
        self._reserve_gib: float | None = None  # the video memory a model may not count on, the hub's (38.3)
        self._launch_status = ""
        # (193б) a line said in plain words -> the hub's own, for its «Подробнее»: shown while that line is
        self._launch_more: tuple[str, str] = ("", "")
        self._check_more: tuple[str, str] = ("", "")
        self._config_path = ""  # the engine's settings file, as the hub's listing names it: «Подробнее» of a problem
        self._launch_failed = False  # the launch's status says it went wrong: red
        self._launch_asked = False  # llama-swap's config is being read for this model (stage 40: where its context is)
        self._launch_busy = False
        self._unanswered: str | None = None  # «Записано, но не проверено…» shown (the engine did not answer)
        self._seen_down = False  # llama-swap seen not answering since that line
        # (portion 9, step 5) the tools probe: of which model, its words now, whether they say it failed, going on
        self._probe: tuple[str, str, bool] = ("", "", False)
        self._probing = False
        self._unfit: dict[str, str] = {}  # (Н4) model id -> the hub's words of it in the role «Дописывание кода»
        app.modelChanged.connect(self.choicesChanged)

    # ================= for QML =================

    @Property(list, notify=choicesChanged)
    def choices(self) -> list:
        return choices(self.app.model_list, self._model)

    @Property(str, notify=changed)
    def modelId(self) -> str:
        return self._model

    @Property(bool, notify=changed)
    def general(self) -> bool:
        return self._model == GENERAL

    @Property(str, notify=changed)
    def title(self) -> str:
        if self._model == GENERAL:
            return tr("Все модели")
        model = self._info.get("model") or self.app.models.get(self._model) or {}
        return model.get("name") or self._model

    @Property(str, notify=changed)
    def subtitle(self) -> str:
        if self._model == GENERAL:
            return tr("Общий системный промпт — перед промптом модели и чата")
        model = self._info.get("model") or self.app.models.get(self._model) or {}
        caps = model.get("capabilities") or {}
        # the model's id («llama-swap/big») under «Подробнее» (DirectorIssues 193), not in the line
        parts = [provider_name(model.get("provider", "") or self._model.partition("/")[0])]
        if caps.get("context"):
            parts.append(tr("контекст {size}K", size=caps["context"] // 1000))
        if model.get("locality") == "cloud":
            parts += price_words(caps, date.today())
        return " · ".join(p for p in parts if p)

    @Property(str, notify=changed)
    def subtitleMore(self) -> str:
        """«Подробнее» of the model's row: the name the hub and the programs through its proxy know it by."""
        return "" if self._model == GENERAL else tr("Полное имя модели: {id}", id=self._model)

    @Property(bool, notify=changed)
    def local(self) -> bool:
        model = self._info.get("model") or {}
        return model.get("locality") == "local"

    @Property(list, notify=changed)
    def accepts(self) -> list:
        return list(self._info.get("accepts") or [])

    @Property(list, notify=changed)
    def numberFields(self) -> list:
        """The answer's numbers this model takes, with their labels and hints."""
        taken = set(self._info.get("accepts") or [])
        return [{"id": n, "name": tr(LABELS[n][0]), "hint": tr(LABELS[n][1])} for n in NUMBERS if n in taken]

    @Property(list, notify=changed)
    def priceFields(self) -> list:
        model = self._info.get("model") or {}
        if (model.get("capabilities") or {}).get("subscription"):
            return []  # its subscription pays: a price of one's own would count money nobody takes
        prices = model.get("prices") or {}
        return [{"id": f"price_{part}", "name": tr(label),
                 "hint": tr("у поставщика ${price:g}", price=prices.get(part, 0))}
                for part, label in PRICES]  # fmt: skip

    # ---------- a local model's launch in llama-swap (8.5) ----------

    @Property("QVariantMap", notify=changed)
    def launch(self) -> dict:
        view = self._launch
        return {"engine": view.get("engine", ""), "editable": bool(view.get("editable")),
                "profile": view.get("profile", ""), "file": view.get("file", ""), "mmproj": view.get("mmproj", ""),
                "problem": launch_problem(view, self._config_problem),
                "problemMore": launch_problem_more(view, self._config_problem, self._config_path),
                "strata": bool(view.get("strata")),
                "unified": bool(view.get("unified"))} if view else {}  # a Mac's chip (M2.2)  # fmt: skip

    @Property("QVariantMap", notify=changed)
    def strataDraft(self) -> dict:
        """(45.1в) A model AFO installed through its Strata: its settings as chosen in the panel."""
        return self._strata_draft

    @Property("QVariantMap", notify=changed)
    def strataChoices(self) -> dict:
        return {key: [{"id": i, "name": tr(name)} for i, name in rows] for key, rows in STRATA_CHOICES.items()}

    @Property(bool, notify=changed)
    def strataDirty(self) -> bool:
        return bool(self._launch and strata_changes(self._strata_draft, self._launch))

    @Slot(str, str)
    def setStrata(self, name: str, value: str) -> None:
        if self._strata_draft and name in self._strata_draft:
            self._strata_draft = {**self._strata_draft, name: value}
            self._launch_status, self._launch_failed = "", False
            self.changed.emit()

    @Slot()
    def saveStrata(self) -> None:
        """(45.1в) Strata prepares the model again with these: an install's job in «Установки» shows how; ones that
        do not start - the hub brings the earlier back and says so there."""
        changes = strata_changes(self._strata_draft, self._launch)
        if not changes or self._launch_busy:
            return
        self._mind_answers(self._model, lambda: self._save_strata(self._launch["id"], changes))

    def _save_strata(self, ref: str, changes: dict[str, Any]) -> None:
        self._launch_busy, self._launch_failed = True, False
        self._launch_status = tr("Прошу Strata подготовить модель заново…")
        self.changed.emit()

        def done(result: dict[str, Any]) -> None:
            self._launch_busy = False
            self._launch_status = tr("Strata готовит модель с новыми настройками, потом пробный запуск — ход на "
                                     "вкладке «Установки». Если не запустится, вернутся прежние.")  # fmt: skip
            self._launch = {**self._launch, "strata": {**(self._launch.get("strata") or {}), **changes}}
            self.changed.emit()

        def failed(error: Exception) -> None:
            self._launch_busy = False
            self._launch_status, self._launch_failed = tr("Не изменено: {error}", error=plain(str(error))), True
            self._launch_more = (self._launch_status, hub_words(str(error)))
            self.changed.emit()

        self.app.call_or_fail(lambda: self.app.client.strata_settings(ref, changes), done, failed)

    @Property("QVariantMap", notify=changed)
    def launchDraft(self) -> dict:
        return self._launch_draft

    @Property(str, notify=changed)
    def launchPreset(self) -> str:
        return preset_of(self._launch_draft, self._launch, self._vram_mib, self._reserve_gib)

    def llama_seen(self, reachable: bool | None) -> None:
        """The window's look at llama-swap (system.status): the line «Записано, но не проверено: …» stood till the
        next click even once it answered again (portion 8, step 7; DirectorIssues 47). Now, while the line is still
        that, llama-swap down and then up says so - as the engine (193), the copy's path left to the hub's log."""
        if self._unanswered is None:
            return
        if self._launch_status != self._unanswered:  # something else was said meanwhile
            self._unanswered = None
        elif reachable is False:
            self._seen_down = True
        elif reachable and self._seen_down:
            self._unanswered = None
            self._launch_status = tr("Записано, движок снова отвечает. «Проверить запуск» загрузит модель с новыми "
                                     "настройками.")  # fmt: skip
            self.changed.emit()

    @Property(bool, notify=changed)
    def launchOldFast(self) -> bool:
        """The model is set by the old «Быстрее» (8 thousand): the sheet says so and offers the new one."""
        return bool(self._launch) and old_fast(self._launch_draft, self._launch, self._vram_mib, self._reserve_gib)

    @Slot()
    def takeNewFast(self) -> None:
        """«Поставить новое»: the new «Быстрее» written at one click (asked first as any write: a model answering
        now, one that would not fit)."""
        self.applyLaunchPreset("fast")
        self.saveLaunch()

    @Slot(str)
    def applyLaunchPreset(self, preset: str) -> None:
        if self._launch_draft and preset in LAUNCH_PRESETS:
            self._launch_draft = preset_draft(preset, self._launch_draft, self._launch, self._vram_mib,
                                              self._reserve_gib)  # fmt: skip
            self._launch_status, self._launch_failed = "", False
            self.changed.emit()
            self.launchFieldsChanged.emit(True)

    @Property(str, notify=changed)
    def launchVerdict(self) -> str:
        """The line under the presets: whether the model fits the graphics card (0.1.15)."""
        return launch_verdict(self._launch_draft, self._launch, self._vram_mib, self._reserve_gib)[0] if \
            self._launch else ""  # fmt: skip

    @Property(str, notify=changed)
    def launchVerdictTone(self) -> str:
        return launch_verdict(self._launch_draft, self._launch, self._vram_mib, self._reserve_gib)[1] if \
            self._launch else ""  # fmt: skip

    @Property(bool, notify=changed)
    def launchDirty(self) -> bool:
        if not self._launch:
            return False
        try:
            return bool(launch_changes(self._launch_draft, self._launch))
        except ValueError:
            return True

    @Property(str, notify=changed)
    def launchEstimate(self) -> str:
        return (
            launch_estimate(self._launch_draft, self._launch, self._vram_mib, self._reserve_gib) if self._launch else ""
        )

    @Property(str, notify=changed)
    def launchEstimateTone(self) -> str:
        """'error': it does not fit, 'warn': slower, '' - the sheet colours the estimate by it, not by its words."""
        return (
            launch_judged(self._launch_draft, self._launch, self._vram_mib, self._reserve_gib)[1]
            if self._launch
            else ""
        )

    @Property(str, notify=changed)
    def launchStatus(self) -> str:
        return self._launch_status

    @Property(str, notify=changed)
    def launchMore(self) -> str:
        """«Подробнее» of the launch's line (193б): the hub's refusal as it said it - while that line stands."""
        line, more = self._launch_more
        return more if line == self._launch_status else ""

    @Property(bool, notify=changed)
    def launchFailed(self) -> bool:
        return self._launch_failed

    @Property(bool, notify=changed)
    def launchBusy(self) -> bool:
        return self._launch_busy

    @Property(list, constant=True)
    def cacheChoices(self) -> list:
        return [{"id": c, "name": c} for c in CACHE_CHOICES]

    def _load_launch(self, model_id: str) -> None:
        model = self.app.models.get(model_id) or {}
        self._launch, self._launch_draft, self._launch_status, self._launch_failed = {}, {}, "", False
        self._strata_draft, self._config_problem = {}, ""
        self.launchFieldsChanged.emit(True)  # another model: the fields empty till its launch is read
        self._launch_asked = model.get("provider", model_id.partition("/")[0]) == "llama-swap"
        if not self._launch_asked:
            return
        ref = model_id.partition("/")[2]

        def show(listing: dict[str, Any]) -> None:
            if self._model != model_id:
                return
            self._launch = next((m for m in listing.get("models") or [] if m["id"] == ref), {})
            self._launch_draft = launch_draft(self._launch) if self._launch else {}
            self._strata_draft = strata_draft(self._launch)  # 45.1в
            self._vram_mib = listing.get("vram_total_mib")
            self._reserve_gib = listing.get("vram_reserve_gib")
            self._config_problem = listing.get("problem") or ""
            self._config_path = listing.get("path") or ""
            self._launch_asked = False
            self.changed.emit()
            self.launchFieldsChanged.emit(True)

        def failed(_error: Exception) -> None:
            if self._model == model_id:
                self._launch_asked = False
                self.changed.emit()

        self.app._call(lambda: self.app.client.llama_models(), show, failed)

    @Slot(str, str)
    def setLaunch(self, name: str, value: str) -> None:
        if self._launch_draft and name in self._launch_draft:
            self._launch_draft = {**self._launch_draft, name: value}
            self._launch_status, self._launch_failed = "", False
            self.changed.emit()

    @Slot()
    def saveLaunch(self) -> None:
        try:
            changes = launch_changes(self._launch_draft, self._launch)
        except ValueError as exc:
            self._launch_status, self._launch_failed = str(exc), False
            self.changed.emit()
            return
        if not changes:
            return
        model_id, ref = self._model, self._launch["id"]
        self._mind_answers(model_id, lambda: self._save_launch(model_id, ref, changes))

    def _mind_answers(self, model_id: str, then) -> None:
        """A launch setting written while the model answers cuts the answer midway: llama-swap stops the model to read
        its config again (portion 8, step 3). Asked first when a chat answers with it now; then `then`."""
        chats = self.app.answering_with(model_id)
        if not chats:
            then()
            return

        def decide(yes: bool | None) -> None:
            if yes:
                then()
            else:
                self._launch_status, self._launch_failed = tr("Не записано."), False
                self.changed.emit()

        self.app._ask(tr("Модель сейчас отвечает"),
                      tr("Она отвечает в чате «{chats}». Если записать сейчас, движок перезапустит модель, и ответ "
                         "оборвётся на полуслове. Можно дождаться конца ответа и записать потом.",
                         chats="», «".join(chats)),
                      tr("Записать сейчас"), decide)  # fmt: skip

    def _save_launch(self, model_id: str, ref: str, changes: dict[str, Any]) -> None:
        if launch_verdict(self._launch_draft, self._launch, self._vram_mib, self._reserve_gib)[1] != "error":
            self._write_launch(model_id, ref, changes)
            return

        def decide(yes: bool | None) -> None:  # the fields as they were when asked are written
            if yes:
                self._write_launch(model_id, ref, changes)
            else:
                self._launch_status, self._launch_failed = tr("Не записано."), False
                self.changed.emit()

        # the line under the presets says «Не поместится» (0.1.15 step 2): written only on the person's «да»
        if self._launch.get("unified"):  # a Mac's chip (M2.2)
            self.app._ask(tr("Модель не поместится на графику чипа"),
                          tr("С этими настройками модели мало памяти, что Metal даёт графике: она будет работать в "
                             "разы медленнее или не запустится. Надёжнее выбрать „сколько поместится“ или модель "
                             "меньше. Записать всё равно?"), tr("Записать всё равно"), decide)  # fmt: skip
            return
        self.app._ask(tr("Модель не поместится в видеокарту"),
                      tr("С этими настройками модель больше видеокарты: она будет работать в разы медленнее или не "
                         "запустится. Надёжнее выбрать „сколько поместится“ или модель меньше. Записать всё равно?"),
                      tr("Записать всё равно"), decide)  # fmt: skip

    def _write_launch(self, model_id: str, ref: str, changes: dict[str, Any]) -> None:
        self._launch_busy, self._launch_failed = True, False
        self._launch_status = tr("Записываю настройки запуска и жду, что движок их перечитает…")
        self.changed.emit()

        def done(result: dict[str, Any]) -> None:
            self._launch_busy = False
            if self._model == model_id:
                self._launch = next((m for m in result.get("models") or [] if m["id"] == ref), self._launch)
                self._launch_draft = launch_draft(self._launch)
            # (193) the engine in AFO's words; the copy of the file before - its path - is the hub's log's: the row
            # «Записать настройки запуска» says the earlier ones stay as a copy
            if result.get("verified"):
                self._launch_status = tr("Записано, движок перечитал настройки. «Проверить запуск» загрузит модель с "
                                         "новыми настройками.")  # fmt: skip
            else:  # the hub says «not verified» only when llama-swap does not answer (hub/api/llama.py); else 502
                self._launch_status = tr("Записано, но не проверено: движок не отвечает. «Проверить запуск» загрузит "
                                         "модель с новыми настройками.")  # fmt: skip
                # the line goes once llama-swap answers again (portion 8, step 7) - from a «не отвечает» seen
                # after it, not from a look older than the write
                self._unanswered = self._launch_status
                self._seen_down = self.app.llama_reachable is False
            self._launch_failed = False
            self.changed.emit()
            self.launchFieldsChanged.emit(False)  # as written; the field typed in meanwhile keeps what it has
            self.app.load_models()

        def failed(error: Exception) -> None:  # the hub's refusal in plain words, as it said it under «Подробнее»
            self._launch_busy = False
            self._launch_status, self._launch_failed = tr("Не записано: {error}", error=plain(str(error))), True
            self._launch_more = (self._launch_status, hub_words(str(error)))
            self.changed.emit()

        self.app.call_or_fail(lambda: self.app.client.change_llama_model(ref, changes), done, failed)

    @Slot()
    def trialLaunch(self) -> None:
        if not self._launch or self._launch_busy:
            return
        model_id, ref = self._model, self._launch["id"]
        self._launch_busy, self._launch_failed = True, False
        self._launch_status = tr("Загружаю модель с этими настройками и задаю короткий вопрос — может занять минуты…")
        self.changed.emit()

        def done(result: dict[str, Any]) -> None:
            self._launch_busy = False
            said = check_text(result)
            if result.get("over"):  # it answered from the shared memory the video card's driver lent it (stage 28)
                said += tr(". Не поместилась в видеопамять и ответила из общей памяти — в разы медленнее. Оценка: "
                           "{estimate}", estimate=result["over"])  # fmt: skip
            if result.get("restored"):  # (193) the copy it came back from - its path - is the hub's log's; that it
                # did not start the line has said already, in plain words (193б)
                said += tr(". Прежние настройки запуска возвращены")
                if self._model == model_id:
                    self._load_launch(model_id)
            if result.get("not_restored"):  # ВО15: nothing was put back, and the hub says why - shown, not dropped
                said += ". " + tr("Прежние настройки не вернулись: {why}", why=plain(result["not_restored"]))
            self._launch_status = said
            own = (hub_words(result.get(key) or "") for key in ("error", "not_restored"))
            self._launch_more = (said, "\n".join(filter(None, own)))
            self._launch_failed = not result.get("ok") or bool(result.get("restored") or result.get("over"))
            self.changed.emit()

        def failed(error: Exception) -> None:
            self._launch_busy = False
            self._launch_status, self._launch_failed = tr("Не проверено: {error}", error=plain(str(error))), True
            self._launch_more = (self._launch_status, hub_words(str(error)))
            self.changed.emit()

        self.app.call_or_fail(lambda: self.app.client.trial_llama_model(ref), done, failed)

    @Property(list, notify=changed)
    def roleRows(self) -> list:
        roles = self._draft.get("roles") or {}
        out = []
        for role, name, hint in ROLES:
            model_id = roles.get(role, "")
            model = self.app.models.get(model_id)
            shown = model["name"] if model else (tr("{model} — сейчас нет", model=model_id) if model_id
                                                 else tr("не задана"))  # fmt: skip
            warning = self._unfit.get(model_id, "") if role == FILL_ROLE and model_id else ""
            out.append({"id": role, "name": tr(name), "hint": keys(tr(hint)), "model": model_id, "modelName": shown,
                        "warning": warning})  # fmt: skip
        return out

    def _ask_fit(self) -> None:
        """(Н4) The model of «Дописывание кода» as the roles have it now - asked of the hub (its file's header): one
        not trained to fill code in is said under the role, the choice stays. Silent when the hub does not answer."""
        model_id = (self._draft.get("roles") or {}).get(FILL_ROLE, "")
        if not model_id or self.app.client is None:
            return

        def done(result: dict[str, Any]) -> None:
            self._unfit[model_id] = str(result.get("warning") or "")
            self.changed.emit()

        self.app.bg.run(lambda: self.app.client.fill_check(model_id), done, lambda _e: None)

    @Property(list, notify=choicesChanged)
    def roleChoices(self) -> list:
        """The models a role may have (Claude Code is an agent of its own: not a role's model)."""
        models = [m for m in presenter.sorted_models(self.app.model_list)
                  if not m["id"].startswith("claude-code/")]  # fmt: skip
        return [{"id": "", "name": tr("не задана"), "icon": "close"}] + [
            {"id": m["id"], "name": m["name"], "icon": "cpu" if m.get("locality") == "local" else "cloud"}
            for m in models]  # fmt: skip

    @Slot(str, str)
    def setRole(self, role: str, model_id: str) -> None:
        if role in dict((r, n) for r, n, _h in ROLES):
            self._draft = {**self._draft, "roles": {**(self._draft.get("roles") or {}), role: model_id}}
            if not model_id:
                self._draft["roles"].pop(role, None)
            self._drafted()
            if role == FILL_ROLE:
                self._ask_fit()

    @Property(list, notify=changed)
    def budgetFields(self) -> list:
        """The context's budgets with the hub's defaults as hints."""
        limits = self._info.get("limits") or {}
        return [{"id": f"budget_{name}", "name": tr(label),
                 "hint": tr("{value} по умолчанию", value=limits[name]["default"]) if name in limits else ""}
                for name, label in BUDGETS]  # fmt: skip

    @Slot(str)
    def exportTo(self, url: str) -> None:
        """Every model's settings into a JSON file (the window writes it)."""
        path = Path(QUrl(url).toLocalFile() or url)

        def write(data: dict[str, Any]) -> None:
            try:
                path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            except OSError as exc:
                self.app.show_error(tr("Файл не записан: {error}", error=exc))
                return
            count = len(data.get("models") or {})
            whose = presenter.plural(count, "модели", "моделей", "моделей")
            self.app.flash(tr("Настройки {count} {models} записаны в {file}", count=count, models=whose,
                              file=path.name))  # fmt: skip

        self._asked("exportTo", tr("Выгружаю настройки…"), lambda: self.app.client.export_model_settings(), write,
                    lambda e: self.app.show_error(tr("Не выгружено: {error}", error=e)))  # fmt: skip

    @Slot(str)
    def importFrom(self, url: str) -> None:
        path = Path(QUrl(url).toLocalFile() or url)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            self.app.show_error(tr("Файл не прочитан: {error}", error=exc))
            return

        def done(report: dict[str, Any]) -> None:
            said = tr("Загружено: {count}", count=len(report.get("saved") or []))
            if report.get("skipped"):
                said += tr("; пропущено (нет в этом хабе): {models}", models=", ".join(report["skipped"]))
            if report.get("errors"):
                said += tr("; ошибки: {errors}", errors="; ".join(f"{k} — {v}" for k, v in report["errors"].items()))
            self.app.flash(said, error=bool(report.get("errors")), ms=15000)
            self.app.load_models()
            self.open(self._model)

        self._asked("importFrom", tr("Загружаю настройки…"), lambda: self.app.client.import_model_settings(data), done,
                    lambda e: self.app.show_error(tr("Не загружено: {error}", error=e)))  # fmt: skip

    # --- what the sheet has asked of the hub (0.1.15 step 8б) ---

    def _asked(self, action: str, words: str, fn, done, failed) -> None:
        """`fn` asked of the hub as `action`: its button goes off and its word shows at once - with a slow hub, or the
        window's four threads busy, nothing was seen for seconds; a second click while it is on its way sends nothing
        (three «Ускорить» - three downloads). The answer or the failure lets it go."""
        if action in self._pending:
            return
        self._pending[action] = words
        self.pendingChanged.emit()

        def end() -> None:
            if self._pending.pop(action, None) is not None:
                self.pendingChanged.emit()

        self.app.call_or_fail(fn, lambda result: (end(), done(result)), lambda error: (end(), failed(error)))

    @Property("QVariantMap", notify=pendingChanged)
    def pending(self) -> dict:
        """The actions on their way -> their words: QML turns their buttons off."""
        return dict(self._pending)

    @Property(str, notify=pendingChanged)
    def pendingText(self) -> str:
        """The line under the tuning part's rows: the word of the last of its actions on its way."""
        return next((words for action, words in reversed(self._pending.items()) if action in TUNE_ACTIONS), "")

    # --- launch settings by measurement (15.2) ---

    def _tune_id(self) -> str:
        return self._launch.get("id") or ""

    @Property(str, notify=tuneChanged)
    def tuneText(self) -> str:
        return tune_text(self._tune, self._tune_id(), unified=bool(self.app.status.get("unified")))

    def _result(self) -> dict[str, Any]:
        return (self._tune.get("results") or {}).get(self._tune_id()) or {}

    @Property(str, notify=tuneChanged)
    def tuneMore(self) -> str:
        """«Подробнее» of the tuning's line (193б): a failure as the hub said it («llama-bench не смог: …»)."""
        result = self._result()
        return hub_words(result.get("error") or "") if result.get("status") == "failed" else ""

    @Property(str, notify=changed)
    def tuneTone(self) -> str:
        result = (self._tune.get("results") or {}).get(self._tune_id()) or {}
        return {"better": "ok", "failed": "error"}.get(result.get("status", ""), "")

    @Property(bool, notify=changed)
    def tuneBusy(self) -> bool:
        job = self._tune.get("job") or {}
        return job.get("status", "idle") != "idle" or bool(job.get("queue"))

    @Property(bool, notify=changed)
    def tuneAuto(self) -> bool:
        return self._tune.get("auto", True) is not False

    # --- guessing ahead (42.6) ---

    @Property(str, notify=draftingChanged)
    def specText(self) -> str:
        return spec_text(self._tune, self._tune_id(), self._launch, self._drafting)[0]

    @Property(str, notify=draftingChanged)
    def specTone(self) -> str:
        return spec_text(self._tune, self._tune_id(), self._launch, self._drafting)[1]

    @Property(str, notify=draftingChanged)
    def specMore(self) -> str:
        """«Подробнее» of the guessing ahead's line (193б): its draft's or its measure's failure as the hub said it."""
        drafting = self._drafting
        if drafting.get("model_id") == self._tune_id() and drafting.get("error"):
            return hub_words(drafting["error"])
        spec = self._result().get("spec") or {}
        return hub_words(spec.get("error") or "") if spec.get("status") == "failed" else ""

    @Property(str, notify=changed)
    def moeText(self) -> str:
        return moe_text(self._tune, self._tune_id(), self._launch)[0]

    @Property(str, notify=changed)
    def moeTone(self) -> str:
        return moe_text(self._tune, self._tune_id(), self._launch)[1]

    @Property(str, notify=changed)
    def moeMore(self) -> str:
        """«Подробнее» of the experts' line (193б): their measure's failure as the hub said it."""
        moe = self._result().get("moe") or {}
        return hub_words(moe.get("error") or "") if moe.get("status") == "failed" else ""

    @Property(bool, notify=changed)
    def specOn(self) -> bool:
        """The model's command guesses ahead: «Снять ускорение» shows."""
        return bool((self._launch.get("spec") or {}).get("type"))

    @Property(bool, notify=draftingChanged)
    def speedBusy(self) -> bool:
        """Its draft model looked for (0.1.15 step 6: a second click starts nothing) or on its way."""
        drafting = self._drafting
        return bool(drafting.get("looking") or drafting.get("total"))

    @property
    def _drafting(self) -> dict[str, Any]:
        """The open model's draft on its way (portion 2, step 6: its own, not the latest of the hub's)."""
        return draft_on_its_way(self._draft_state, self._tune_id())

    def _set_drafting(self, state: dict[str, Any] | None) -> None:
        self._draft_state = state or {}
        self.draftingChanged.emit()  # not `changed` (portion 2, step 5): a number being typed stays

    def _load_drafting(self) -> None:
        if self.app.client is not None:
            self.app._call(lambda: self.app.client.speedup_state(), self._set_drafting, lambda _e: None)

    @Slot()
    def speedUp(self) -> None:
        """«Ускорить»: the hub downloads the draft model paired with this one, if any, then measures at once. A model
        not whole on the graphics card by the line under the presets (the fields are the config's: the button is off
        with changes not written) asks first (0.1.15 step 7): the draft needs room there too - hundreds of megabytes
        for a speed-up that most likely is none; nothing goes to the hub without «Ускорить всё равно»."""
        model_id = self._tune_id()
        if not model_id or self.app.client is None:
            return

        def go() -> None:  # after the «да», if it asked (0.1.15 step 8б)
            self._asked("speedUp", tr("Ускорить: спрашиваю хаб…"), lambda: self.app.client.speed_up(model_id),
                        self._set_drafting,
                        lambda e: self.app.show_error(tr("Ускорить: {error}", error=e)))  # fmt: skip

        tone = launch_verdict(self._launch_draft, self._launch, self._vram_mib, self._reserve_gib)[1] if \
            self._launch else ""  # fmt: skip
        if tone not in ("warn", "error"):
            go()
            return
        if self._launch.get("unified"):  # a Mac's chip (M2.2)
            title, asks = tr("Модель не помещается на графику чипа целиком"), MAC_SPEED_UP_ASKS
        else:
            title, asks = tr("Модель не помещается в видеокарту целиком"), SPEED_UP_ASKS
        self.app._ask(title, tr(asks[tone]), tr("Ускорить всё равно"), lambda yes: go() if yes else None)

    @Slot()
    def speedOff(self) -> None:
        """«Снять ускорение»: guessing ahead off the model's command (its draft's file stays while another uses it)."""
        model_id, hub_id = self._tune_id(), self._model
        if model_id and self.app.client is not None:
            self._asked("speedOff", tr("Снимаю ускорение…"),
                        lambda: self.app.client.change_llama_model(model_id, {"spec_type": "none"}),
                        lambda _answer: self._load_launch(hub_id),
                        lambda e: self.app.show_error(tr("Снять ускорение: {error}", error=e)))  # fmt: skip

    def _set_tune(self, state: dict[str, Any]) -> None:
        first = not self._tune
        self._tune = state
        for model_id, result in (state.get("results") or {}).items():
            key = f"{model_id} {result.get('at', '')}"
            if key in self._told:
                continue
            self._told.add(key)
            if not first and result.get("status") == "better":
                before, after = speed(result.get("before"), "tg"), speed(result.get("after"), "tg")
                self.app.flash(tr("«{model}» подобрана по замерам: ответ {before} → {after} ток/с", model=model_id,
                                  before=before, after=after))  # fmt: skip
        self.changed.emit()

    def _load_tune(self) -> None:
        if self.app.client is not None:
            self.app._call(lambda: self.app.client.tune_state(), self._set_tune, lambda _e: None)

    def _ask_tune(self, action: str, words: str, call) -> None:
        if self.app.client is not None:
            self._asked(action, words, call, self._set_tune,
                        lambda e: self.app.show_error(tr("Подбор по замерам: {error}", error=e)))  # fmt: skip

    @Slot()
    def tune(self) -> None:
        model_id = self._tune_id()
        if model_id:
            self._ask_tune("tune", tr("Подбор: спрашиваю хаб…"), lambda: self.app.client.tune(model_id))

    @Slot()
    def tuneAll(self) -> None:
        self._ask_tune("tuneAll", tr("Подбор для всех моделей: спрашиваю хаб…"), lambda: self.app.client.tune_all())

    @Slot()
    def tuneCancel(self) -> None:
        """«Остановить» (0.1.15 3а): not a failure - what was found before stays; the window says it stopped."""
        if self.app.client is not None:
            self._asked("tuneCancel", tr("Останавливаю замер…"), lambda: self.app.client.tune_cancel(),
                        lambda state: (self._set_tune(state), self.app.flash(tr("Замер остановлен."))),
                        lambda e: self.app.show_error(tr("Подбор по замерам: {error}", error=e)))  # fmt: skip

    @Slot(bool)
    def setTuneAuto(self, on: bool) -> None:
        self._ask_tune("tuneAuto", tr("Сохраняю…"), lambda: self.app.client.set_tune_auto(on))

    @Property(list, constant=True)
    def presets(self) -> list:
        return [{"id": i, "name": tr(n)} for i, n in PRESETS]

    @Property(list, notify=changed)
    def efforts(self) -> list:
        """«As in the chat» and the depths this model takes (0.1.13)."""
        model = None if self._model == GENERAL else self._info.get("model") or self.app.models.get(self._model)
        own = [{"id": v, "name": label} for v, label in presenter.efforts(presenter.model_efforts(model))]
        return [{"id": "", "name": tr("как в чате")}, *own]

    @Property("QVariantMap", notify=fieldsChanged)
    def draft(self) -> dict:
        return self._draft

    def _drafted(self, *, whole: bool = False) -> None:
        """The draft changed: the sheet redrawn, its fields set (`fieldsChanged`)."""
        self.changed.emit()
        self.fieldsChanged.emit(whole)

    @Property(bool, notify=changed)
    def dirty(self) -> bool:
        return self._draft != self._saved

    @Property(int, notify=changed)
    def version(self) -> int:
        return int(self._info.get("version") or 0)

    @Property(list, notify=changed)
    def history(self) -> list:
        return history_rows(self._info.get("history") or [], self.version)

    @Property(str, notify=changed)
    def error(self) -> str:
        return self._error

    @Property(str, notify=changed)
    def checkText(self) -> str:
        return self._check

    @Property(str, notify=changed)
    def checkMore(self) -> str:
        """«Подробнее» of the check's line (193б): the hub's refusal as it said it, while that line stands."""
        line, more = self._check_more
        return more if line == self._check else ""

    @Property(bool, notify=changed)
    def checkFailed(self) -> bool:
        return self._check_failed

    @Property(bool, notify=changed)
    def checking(self) -> bool:
        return self._checking

    @Property(str, notify=changed)
    def toolsProbe(self) -> str:
        """(portion 9, step 5) The probe's words: going on, just found, or what the catalog keeps of an earlier one."""
        model_id, words, _failed = self._probe
        if model_id == self._model and words:
            return words
        caps = (self.app.models.get(self._model) or {}).get("capabilities") or {}
        tried = caps.get("tools_tried")
        return tr(TOOLS_TRIED[tried]) if tried in TOOLS_TRIED else ""

    @Property(bool, notify=changed)
    def probeFailed(self) -> bool:
        return self._probe[0] == self._model and self._probe[2]

    @Property(bool, notify=changed)
    def probing(self) -> bool:
        return self._probing

    @Slot()
    def probeTools(self) -> None:
        """One short request with one tool: whether the model calls it, writes the call as text, or neither."""
        if self._model == GENERAL or self._probing:
            return
        model_id = self._model
        self._probing = True
        self._probe = (model_id, tr("Прошу модель вызвать инструмент… Локальная может загружаться минуту-другую."),
                       False)  # fmt: skip
        self.changed.emit()

        def done(result: dict[str, Any]) -> None:
            self._probing = False
            self._probe = (model_id, tr(TOOLS_TRIED.get(result.get("result"), TOOLS_TRIED["none"])), False)
            self.changed.emit()
            self.app.load_models()  # the picker's mark says it now

        def failed(error: Exception) -> None:
            self._probing = False
            self._probe = (model_id, tr("Не проверено: {error}", error=plain(str(error))), True)
            self.changed.emit()

        self.app.call_or_fail(lambda: self.app.client.probe_tools(model_id), done, failed)

    @Property(bool, notify=changed)
    def loading(self) -> bool:
        return self._loading

    @Property(str, notify=changed)
    def contextPlace(self) -> str:
        """Where this model's context is set (stage 40: the line under the input leads there): «launch» - llama-swap's
        `-c` of a local model, «capabilities» - the window the hub takes the provider's for; '' - not known yet."""
        if self._loading or self._launch_asked:
            return ""
        return "launch" if self._launch else "capabilities"

    # ================= the hub =================

    def _hub_id(self) -> str:
        return "" if self._model == GENERAL else self._model

    def _show(self, info: dict[str, Any], *, whole: bool = True, keep: dict[str, Any] | None = None) -> None:
        """The hub's settings of the open model as its draft; `keep` - fields changed since they were sent, over them
        (the settings' audit, Н28); `whole` - see `fieldsChanged`."""
        self._info = info
        self._saved = draft_of(info.get("settings") or {})
        self._draft = {**self._saved, **(keep or {})}
        self._error, self._unread = "", ""
        self._loading = False
        self._drafted(whole=whole)
        self.choicesChanged.emit()
        if self._model == GENERAL:  # the roles shown: their completion model's words (Н4)
            self._ask_fit()

    @Property(bool, notify=changed)
    def unread(self) -> bool:
        """The open model's settings were not read: nothing to save (the settings' audit, Н24)."""
        return bool(self._unread)

    @Slot(str)
    def open(self, model_id: str) -> None:
        """A model's settings (GENERAL: the general row; '': the chat's model). Another model than the one shown: its
        fields are emptied at once - the other's draft stayed when the hub did not answer, and «Сохранить» wrote it
        into this model (the settings' audit, Н24)."""
        wanted = model_id or self.app.pane.modelId or GENERAL
        if wanted != GENERAL and wanted not in self.app.models:
            wanted = GENERAL
        another = wanted != self._model  # the same model read again (changed elsewhere): what is typed stays
        if another:
            self._info, self._saved = {}, draft_of({})
            self._draft = dict(self._saved)
        self._model, self._check, self._check_failed, self._loading = wanted, "", False, True
        self._unread = ""
        hub_id = self._hub_id()
        self._load_launch(wanted)
        self._load_tune()
        self._load_drafting()
        self._drafted(whole=another)

        def show(info: dict[str, Any]) -> None:
            if self._hub_id() == hub_id:
                self._show(info, whole=another)

        def failed(error: Exception) -> None:
            if self._hub_id() != hub_id:  # another model opened since: its own answer says
                return
            self._loading, self._unread = False, str(error)
            self._error = tr(UNREAD, error=error)
            self.changed.emit()

        self.app.call_or_fail(lambda: self.app.client.model_settings(hub_id), show, failed)

    @Slot(str, str)
    def setField(self, name: str, value: str) -> None:
        if name not in BLANK or isinstance(BLANK[name], bool):
            return
        self._draft = {**self._draft, name: value}
        if name in NUMBERS:
            self._draft["preset"] = ""  # a number of one's own: no longer the preset
        self._error = ""
        self._drafted()

    @Slot(str, bool)
    def setFlag(self, name: str, value: bool) -> None:
        if isinstance(BLANK.get(name), bool):
            self._draft = {**self._draft, name: value}
            self._drafted()

    @Slot(str)
    def applyPreset(self, preset: str) -> None:
        values = (self._info.get("presets") or {}).get(preset)
        if not values:
            return
        taken = set(self._info.get("accepts") or [])
        self._draft = {**self._draft, **{k: shown(v) for k, v in values.items() if k in taken}, "preset": preset}
        self._drafted(whole=True)

    @Slot()
    def discard(self) -> None:
        self._draft = dict(self._saved)
        self._error = ""
        self._drafted(whole=True)

    @Slot()
    def save(self) -> None:
        if self._unread:  # what the fields hold is not this model's settings: nothing is written over them (Н24)
            self._error = tr(UNREAD, error=self._unread)
            self.changed.emit()
            return
        try:
            settings = settings_of(self._draft, self.accepts, general=self._model == GENERAL)
        except (ValueError, OverflowError) as exc:  # a number too big for an integer is a refusal too, not silence
            self._error = str(exc)
            self.changed.emit()
            return
        hub_id, sent = self._hub_id(), dict(self._draft)

        def done(info: dict[str, Any]) -> None:
            if self._hub_id() == hub_id:
                # what was changed while the save went stays, unsaved: the answer put the draft back to what had been
                # sent (the settings' audit, Н28); a field being typed in keeps its words (`whole` False)
                later = {key: value for key, value in self._draft.items() if value != sent.get(key)}
                self._show(info, whole=False, keep=later)
            self.app.flash(tr("Сохранено: «{name}», версия {version}", name=self.title, version=info.get("version")))
            self.app.load_models()  # the picker shows the new name, hides a hidden one; the roles come again

        def failed(error: Exception) -> None:
            self._error = str(error)
            self.changed.emit()

        self._asked("save", tr("Сохраняю…"), lambda: self.app.client.save_model_settings(hub_id, settings), done,
                    failed)  # fmt: skip

    @Slot(int)
    def revert(self, number: int) -> None:
        hub_id = self._hub_id()

        def done(info: dict[str, Any]) -> None:
            if self._hub_id() == hub_id:
                self._show(info)
            self.app.flash(tr("Возвращена версия {old} — теперь это версия {new}", old=number,
                              new=info.get("version")))  # fmt: skip
            self.app.load_models()

        self._asked("revert", tr("Возвращаю версию…"), lambda: self.app.client.revert_model_settings(hub_id, number),
                    done, lambda e: self.app.show_error(tr("Не возвращена: {error}", error=e)))  # fmt: skip

    @Slot()
    def check(self) -> None:
        if self._model == GENERAL or self._checking:
            return
        model_id = self._model
        self._checking, self._check_failed = True, False
        self._check = (tr("Спрашиваю модель… Локальная может загружаться минуту-другую.") if self.local
                       else tr("Спрашиваю модель…"))  # fmt: skip
        self.changed.emit()

        def done(result: dict[str, Any]) -> None:
            self._checking = False
            if self._model == model_id:
                self._check, self._check_failed = check_text(result), not result.get("ok")
                self._check_more = (self._check, hub_words(result.get("error") or ""))
            self.changed.emit()

        def failed(error: Exception) -> None:
            self._checking = False
            self._check, self._check_failed = tr("Не проверено: {error}", error=plain(str(error))), True
            self._check_more = (self._check, hub_words(str(error)))
            self.changed.emit()

        self.app.call_or_fail(lambda: self.app.client.check_model(model_id), done, failed)

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "install.draft":  # the draft model on its way (42.5): each model's own (portion 2, step 6)
            self._set_drafting(payload)
            return
        if kind == "tune.changed":
            job = payload.get("job") or {}
            if job.get("status") == "measuring" and self._tune:  # how far the measuring got: no call for it
                was = (self._tune.get("job") or {}).get("status")
                self._tune = {**self._tune, "job": job}
                # measuring on: the line alone (0.1.15 step 4) - the sheet redrawn takes back a number being typed
                (self.tuneChanged if was == "measuring" else self.changed).emit()
            else:
                self._load_tune()
            return
        if kind == "llama.config" and not self._launch_busy and not self.launchDirty:
            self._load_launch(self._model)  # changed or restored elsewhere: show the file as it is now
        if kind == "model.settings":
            self.app.load_models()
            mine = (payload.get("model_id") or "") in (self._hub_id(), "*")
            if mine and not self.dirty and payload.get("version") != self.version and not self._loading:
                self.open(self._model)  # changed elsewhere (another window): show it, unless being edited here
