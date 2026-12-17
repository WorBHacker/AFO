"""Installing local models in the window (stage 10.1, D37): the sheet «Установка моделей». The curated list with the
variant this computer can run best, a search of Hugging Face, one repository's variants judged against the memory,
the drive the files go to, and the installs - their progress, pause, «Продолжить», the trial run, removal.

The hub does the work (hub/model_install.py); this only shows it and asks. Words are plain: «помещается в
видеопамять — быстро», not layers and quantization; the technical name of a variant is beside it for those who know.
"""

from __future__ import annotations

import logging
import math
import os
import sys
from functools import partial
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot

from common import kept_json
from common.i18n import N_, decimal, language, tr
from common.llama_memory import RESERVE_BOUNDS
from common.plain_errors import explain, plain

from . import feed_rows
from .models import ITEM_ROLES, RowModel
from .visual_view import VIDEO_MODES

if TYPE_CHECKING:
    from collections.abc import Callable

    from .controller import Controller

log = logging.getLogger("app.ui")
PURPOSES = [("", N_("Все")), ("chat", N_("Разговоры")), ("code", N_("Код")), ("vision", N_("Понимать картинки")),
            ("image", N_("Рисовать"))]  # fmt: skip
PICTURES = "pictures:"  # a picture model's row (29.3): no repository of its own - a set of files from several
STRATA = "strata:"  # (45.2г) a model AFO installs through its own Strata: Strata downloads and prepares it
TONES_STRATA = {"fits": "ok", "slower": "warn", "no": "error"}  # hub.model_install.STRATA_VERDICTS
STRATA_ABOUT = N_(
    "Через Strata — движок для Qwen3.8-Flash-Next: эксперты модели в ОЗУ, видеокарта угадывает "
    "слова вперёд. Strata скачает и подготовит её сама; видеокарту займёт почти всю."
)
RETRY_MS, RETRIES = 2000, 15  # the hub still starting: what it knows of this computer is asked again (35.1)
# foreign («Стабилизация» portion 7): a format AFO's engines do not read - «Установить» is not offered for it
TONES = {"gpu": "ok", "tight": "warn", "split": "warn", "split_moe": "warn", "cpu": "warn", "no": "error",
         "foreign": "error"}  # fmt: skip
# a found repository made for AMD cards in a format AFO's engines do not read (hub.hf.summary `foreign`)
FOREIGN_FIT = N_("не для этой видеокарты: формат для видеокарт AMD (ROCm), движок AFO его не читает")
TONES_PICTURES = {"fast": "ok", "slow": "warn", "no": "error"}  # no: a video model where videos are the cloud's
STATUS = {"queued": N_("в очереди"), "downloading": N_("загружается"), "paused": N_("на паузе"),
          "trialwait": N_("ждёт пробного запуска"), "configuring": N_("добавляю в движок"),
          "trial": N_("пробный запуск"), "added": N_("добавлена, не проверена"), "done": N_("установлена"),
          "failed": N_("не вышло"), "cancelled": N_("отменена"), "removed": N_("удалена")}  # fmt: skip
# 34.4: «установлена», but its block is gone from llama-swap's config - said as the engine (DirectorIssues 193)
LOST = N_("убрана из движка")
LOST_WHY = N_("Модель убрана из настроек движка: в чате её нет. «Вернуть в движок» запишет её снова.")
# a model in the config that did not lie on the graphics card whole (0.1.16 step 11б)
SPLIT_ADVICE = N_("Поместилась не вся: часть в обычной памяти — в несколько раз медленнее. Меньшие модели: «Поиск» → "
                  "размер «поместится».")  # fmt: skip
LOST_ACTIONS = [("resume", N_("Вернуть в движок"), "primary"), ("remove", N_("Удалить"), "danger")]
ACTIONS = {
    "queued": [("pause", N_("Пауза"), "plain"), ("cancel", N_("Отменить"), "danger")],
    "downloading": [("pause", N_("Пауза"), "plain"), ("cancel", N_("Отменить"), "danger")],
    "paused": [("resume", N_("Продолжить"), "primary"), ("cancel", N_("Отменить"), "danger")],
    "failed": [("resume", N_("Повторить"), "primary"), ("forget", N_("Убрать"), "danger")],
    "cancelled": [("forget", N_("Убрать"), "plain")],
    "done": [("remove", N_("Удалить"), "danger")],
    "added": [("trial", N_("Пробный запуск"), "primary"), ("remove", N_("Удалить"), "danger")],  # 34.5
}
SHOW = ("show", N_("Показать в Finder") if sys.platform == "darwin" else N_("Показать в проводнике"),
        "plain")  # 34.3: an install whose files are there (a Mac's Finder, M1.6)  # fmt: skip
# a trial waiting for a game, a program or the quiet goes at once («Стабилизация», portion 11; the hub's `forcible`)
NOW = ("now", N_("Запустить сейчас"), "primary")
SOUND = ("sound", N_("Добавить звук"), "plain")  # 52.4: a video model installed before its family had sound
# (64.8) a Mac's video model installed before its family had the small decoder: what it is for stands in its row
DECODER = ("decoder", N_("Снимать быстрее"), "primary")
DECODER_ADVICE = N_("Сейчас ролик в 2 секунды снимается около получаса. «Снимать быстрее» докачает быстрый декодер, "
                    "23 МБ: ролик — за минуты, и «Режиссёр» сможет снимать фильм.")  # fmt: skip
SHOWN = ("done", "added", "failed", "paused", "trialwait")
LIVE = ("queued", "downloading", "trialwait", "configuring", "trial")
WHERE = {"gpu": N_("целиком в видеопамяти"), "split": N_("частью в ОЗУ"),
         "cpu": N_("на процессоре — видеокарта здесь не нарисовала")}  # fmt: skip
MAC_WHERE = {"gpu": N_("целиком на графике чипа"), "split": N_("частью на процессоре"),
             "cpu": N_("на процессоре — графика чипа здесь не нарисовала")}  # a Mac's chip (M3.1)  # fmt: skip
# how much of the model a variant kept (41.3, hub.model_install.quality_of): words; the bits go to the tooltip
QUALITY = {"same": N_("как у оригинала"), "near": N_("качество почти как у оригинала"),
           "less": N_("немного хуже оригинала"), "worse": N_("заметно хуже")}  # fmt: skip
PICKS = {"fast": N_("быстрее"), "quality": N_("качественнее")}  # «Быстрее ↔ Качественнее» beside the recommended one
# the search's filters (32.6; the hub's /v1/install/search): what for - the curated list's purposes, and (41.2) videos
SEARCH_TASKS = [*PURPOSES, ("video", N_("Видео"))]
SEARCH_SIZES = [("", N_("Любой")), ("fits", ""), ("small", N_("до 4 млрд")), ("medium", N_("4–15 млрд")),
                ("large", N_("15–40 млрд")), ("huge", N_("больше 40 млрд"))]  # fmt: skip
SEARCH_SORTS = [("downloads", N_("Популярные")), ("trending", N_("В тренде")), ("likes", N_("Больше ♥")),
                ("updated", N_("Недавно обновлённые")), ("new", N_("Новые"))]  # fmt: skip
# «Ещё фильтры» (41.2): how the model is built, its language, its licence (the person decides how strict - 2026-11-13),
# who put the files there
SEARCH_BUILDS = [("", N_("Любое")), ("dense", N_("Обычная")), ("moe", N_("Из «экспертов» (MoE)"))]
SEARCH_LANGUAGES = [("", N_("Любой")), ("ru", N_("Русский")), ("en", N_("Английский"))]
SEARCH_LICENCES = [("", N_("Любая")), ("free", N_("Свободная")), ("work", N_("Можно для работы"))]
SEARCH_AUTHORS = ("ggml-org", "unsloth", "bartowski", "lmstudio-community", "mradermacher")
# what a licence lets one do (hub.hf.license_kind): beside a found model, and in the open repository
LICENCE_SHORT = {"free": N_("свободная"), "terms": N_("свои условия"), "closed": N_("не для работы")}
LICENCE_WORDS = {"free": N_("свободная: можно и для работы"),
                 "terms": N_("для работы можно, но со своими условиями — прочитайте их на странице модели"),
                 "closed": N_("не для работы: только для исследований или для себя"),
                 "": N_("условия не разобрать — прочитайте их на странице модели")}  # fmt: skip
LICENCE_TONES = {"free": "ok", "terms": "warn", "closed": "error"}
# a found model that draws or films (41.2): one of AFO's picture sets, or one AFO cannot put together itself
PICTURE_OTHER = N_("Ставится вручную — щелчок откроет её страницу на Hugging Face")  # one line, not two (Д16.1)
PICTURE_FAMILY = N_("AFO ставит её сам — щелчок покажет её варианты")  # one of a family AFO knows (47.7б)


def status_words(status: str) -> str:
    return tr(STATUS[status]) if status in STATUS else status


def gb(size: float, *, of_bytes: bool = True) -> str:
    """A size as people read it: «8,1 ГБ», a small one «52 МБ» (decimal units, as Hugging Face shows them)."""
    value = size / 1e9 if of_bytes else size
    if value < 0.1:
        return tr("{size:.0f} МБ", size=max(value * 1000, 1))
    return tr("{size} ГБ", size=decimal(f"{value:.1f}"))


def count(n: int) -> str:
    if n >= 1_000_000:
        return tr("{count} млн", count=decimal(f"{n / 1e6:.1f}"))
    if n >= 1000:
        return tr("{count:.0f} тыс.", count=n / 1e3)
    return str(n)


def speed_text(speed: float) -> str:
    """Bytes a second as «21,7 МБ/с»."""
    return tr("{speed} МБ/с", speed=decimal(f"{speed / 1e6:.1f}"))


def left_text(seconds: float) -> str:
    """The time an install has left: «ещё ≈ 3 мин», «ещё ≈ 25 с»."""
    if seconds >= 60:
        return tr("ещё ≈ {minutes} мин", minutes=max(1, round(seconds / 60)))
    return tr("ещё ≈ {seconds} с", seconds=max(1, round(seconds)))


def time_left(job: dict[str, Any], speed: float) -> str:
    """The time an install has left at this speed (the fix after 0.1.16): while the picture engine comes from GitHub -
    its own, said as its; the model's files come from Hugging Face at a speed of their own - theirs is said when they
    come (0.1.16 counted 22 GB at GitHub's 1 MB/s: «ещё ≈ 359 мин»)."""
    engine = job.get("engine_left") or 0
    if engine:
        if (job.get("plan") or {}).get("kind") == "video":
            return tr("программа для видео: {left}", left=left_text(engine / speed))
        return tr("программа для рисования: {left}", left=left_text(engine / speed))
    return left_text(((job.get("total_bytes") or 0) - (job.get("done_bytes") or 0)) / speed)


def free_text(gib: float) -> str:
    return tr(" · свободно {size}", size=gb(gib, of_bytes=False))


def about(words: dict[str, str]) -> str:
    """A curated model's description in the window's language (the catalog has it in Russian and English)."""
    return words.get(language()) or words.get("ru", "")


def system_text(system: dict[str, Any]) -> str:
    space = system.get("space") or {}
    if space.get("unified") and space.get("vram_total_gib"):
        # a Mac's chip (M2.2): the less of Metal's limit and the RAM macOS and the programs leave - one memory
        parts = [tr("{gpu}: моделям можно занять ≈ {size} из {total} общей памяти — остальное оставлено macOS и "
                    "другим программам", gpu=space.get("gpu") or "Mac", size=gb(space["vram_gib"], of_bytes=False),
                    total=gb(space.get("ram_total_gib") or 0, of_bytes=False))]  # fmt: skip
        if (space.get("ram_gib") or 0) >= 0.1:  # a Mac whose RAM is more than Metal lets the graphics have
            parts.append(tr("ещё ≈ {size} — для слоёв на процессоре", size=gb(space["ram_gib"], of_bytes=False)))
        return " · ".join(parts + _now(space))
    if space.get("vram_total_gib"):
        # what a model may count on (38.1), said as that (the fix after 0.1.15: «для новой модели ≈ 14,9 ГБ» read as
        # what is free)
        total = gb(space["vram_total_gib"], of_bytes=False)
        parts = [tr("{gpu}: модели можно занять ≈ {size} видеопамяти из {total} — остальное оставлено рабочему столу и "
                    "другим программам", gpu=space.get("gpu") or tr("Видеокарта"),
                    size=gb(space["vram_gib"], of_bytes=False), total=total)]  # fmt: skip
    else:
        parts = [tr("Видеокарта NVIDIA не найдена — модели будут работать в ОЗУ, медленно")]
    # the computer's own RAM less Windows' share (38.1), not what is free right now
    parts.append(tr("ОЗУ для модели ≈ {size}", size=gb(space.get("ram_gib") or 0, of_bytes=False)))
    return " · ".join(parts + _now(space))


def _now(space: dict[str, Any]) -> list[str]:
    """What holds the memory now: the loaded model that unloads, other programs (38.2)."""
    parts = []
    if space.get("loaded"):
        parts.append(tr("сейчас загружена «{models}» — на время работы новой она выгрузится",
                        models=", ".join(space["loaded"])))  # fmt: skip
    if space.get("busy"):
        parts.append(space["busy"])  # other programs hold the video memory (38.2)
    return parts


def _span(key: str) -> str:
    """How far a reserve may be set (RESERVE_BOUNDS), as the field's line says it: «0–8»."""
    low, high = RESERVE_BOUNDS[key]
    return f"{decimal(f'{low:g}')}–{decimal(f'{high:g}')}"


def reserve_words(found: dict[str, Any], *, unified: bool) -> dict[str, Any]:
    """«Настройки → Модели»: the reserves as the hub keeps them (38.3), as the fields show them; a Mac's chip (M2.2) -
    the memory's alone: its graphics has no memory of its own to keep a share of. `bounds` - how far they may be set
    (the settings' audit, Н14: they were said only by a refusal)."""
    default = found.get("default") or {}
    if unified:
        defaults = tr("по умолчанию: {ram} ГБ", ram=decimal(f"{default.get('ram_gib', 0):g}"))
        bounds = tr("можно: {ram} ГБ", ram=_span("ram_gib"))
    else:
        defaults = tr("по умолчанию: видеопамять {vram} ГБ, ОЗУ {ram} ГБ",
                      vram=decimal(f"{default.get('vram_gib', 0):g}"),
                      ram=decimal(f"{default.get('ram_gib', 0):g}"))  # fmt: skip
        bounds = tr("можно: видеопамять {vram} ГБ, ОЗУ {ram} ГБ", vram=_span("vram_gib"), ram=_span("ram_gib"))
    return {"vram": decimal(f"{found['vram_gib']:g}"), "ram": decimal(f"{found['ram_gib']:g}"),
            "isDefault": all(found[key] == default.get(key) for key in ("vram_gib", "ram_gib")), "unified": unified,
            "defaults": defaults, "bounds": bounds}  # fmt: skip


def kept_text(computer: dict[str, Any]) -> str:
    """What computer.json says, while the hub starts (35.2, D58); '' - nothing kept."""
    if not computer.get("ram_total_gib"):
        return ""
    if computer.get("unified"):  # a Mac's chip (M2.2): one memory
        return tr("{gpu}: {size} общей памяти — хаб запускается…", gpu=computer.get("gpu") or "Mac",
                  size=gb(computer["ram_total_gib"], of_bytes=False))  # fmt: skip
    memory = tr("ОЗУ {size}", size=gb(computer["ram_total_gib"], of_bytes=False))
    card = (tr("{gpu}: {size} видеопамяти · ", gpu=computer.get("gpu") or tr("Видеокарта"),
               size=gb(computer["vram_total_gib"], of_bytes=False))
            if computer.get("vram_total_gib") else "")  # fmt: skip
    return tr("{card}{memory} — хаб запускается…", card=card, memory=memory)


def verdict_of(variant: dict[str, Any] | None) -> tuple[str, str]:
    if not variant:
        return "", ""
    return variant.get("words", ""), TONES.get(variant.get("verdict", ""), "")


def licence_mark(model: dict[str, Any]) -> dict[str, str]:
    """(63.4б; DirectorIssues, problem 36) What a card of the list says before its licence's name, and in what tone:
    «не для работы» of a licence that forbids it (the hub's `license_kind`) - the person learnt it only from the
    question after «Установить»; nothing of a licence one may work under - its name is enough."""
    closed = bool(model.get("license")) and model.get("license_kind") == "closed"
    return {"licenceMark": tr(LICENCE_SHORT["closed"]) if closed else "",
            "licenceTone": LICENCE_TONES["closed"] if closed else ""}  # fmt: skip


def catalog_rows(models: list[dict[str, Any]], purpose: str = "") -> list[dict[str, Any]]:
    out = []
    for m in models:
        if purpose and purpose not in m.get("purposes", []):
            continue
        best = m.get("recommended")
        installed = bool(m.get("installed"))
        if best:
            words, tone = verdict_of(best)
            offer = f"{best['quant']} · {gb(best['size'])}"
        elif m.get("smallest"):
            words = tr("не поместится: даже самый маленький вариант — {size}", size=gb(m["smallest"]["size"]))
            tone = "error"
            offer = ""
        else:
            words, tone, offer = m.get("error", ""), "error", ""
        out.append({"id": m["id"], "repo": m["repo"], "quant": best["quant"] if best else "", "name": m["name"],
                    "about": about(m.get("about") or {}),
                    "purposes": " · ".join(m.get("purpose_words") or []), "license": m.get("license", ""),
                    **licence_mark(m),
                    "gated": bool(m.get("gated")), "words": words, "tone": tone, "offer": offer,
                    "installed": installed, "variants": True,
                    "canInstall": bool(best) and not m.get("installed_recommended")})  # fmt: skip
    return out


def picture_rows(models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The picture models (29.3, D55) as the catalog's rows: one set each, nothing to choose between."""
    out = []
    for m in models:
        installed = bool(m.get("installed"))
        words, tone = (m["error"], "error") if m.get("error") else (m.get("words", ""), TONES_PICTURES[m["verdict"]])
        out.append({"id": m["id"], "repo": PICTURES + m["id"], "quant": "", "name": m["name"],
                    "about": about(m.get("about") or {}), "purposes": " · ".join(m.get("purpose_words") or []),
                    "license": m.get("license", ""), **licence_mark(m), "gated": False, "words": words, "tone": tone,
                    "offer": gb(m["size"]) if m.get("size") else "", "installed": installed, "variants": False,
                    "canInstall": not installed and not m.get("error") and m["verdict"] != "no"})  # fmt: skip
    return out


def strata_rows(strata: dict[str, Any], purpose: str = "") -> list[dict[str, Any]]:
    """(45.2г) The models of AFO's own Strata as the catalog's rows - once the scanner has put Strata in: one each,
    nothing to choose between, «через Strata, ≈ N ГБ, по щелчку»."""
    if not strata.get("ready"):
        return []
    out = []
    for m in strata.get("models") or []:
        if purpose and purpose not in m.get("purposes", []):
            continue
        installed = bool(m.get("installed"))
        out.append({"id": m["id"], "repo": STRATA + m["id"], "quant": "", "name": m["name"],
                    "about": tr(STRATA_ABOUT), "purposes": " · ".join(m.get("purpose_words") or []), "license": "",
                    **licence_mark({}), "gated": False,
                    "words": m.get("words", ""), "tone": TONES_STRATA.get(m["verdict"], "warn"),
                    "offer": tr("через Strata, ≈ {size} ГБ, по щелчку", size=decimal(f"{m['download_gb']:.0f}")),
                    "installed": installed, "variants": False,
                    "canInstall": not installed and m["verdict"] != "no"})  # fmt: skip
    return out


def billions(params: float) -> str:
    """A parameter count in billions as people read it: «27,3», a small one «0,8»."""
    return decimal(f"{params / 1e9:.1f}")


def fits_count(system: dict[str, Any]) -> str:
    """The most parameters, in billions, of a model that fits here whole: «22», «7,5»; '' - the hub has not said."""
    fits = (system.get("fits_params") or 0) / 1e9
    return decimal(f"{fits:.0f}" if fits >= 10 else f"{fits:.1f}") if fits else ""


def size_rows(system: dict[str, Any]) -> list[dict[str, Any]]:
    """The search's sizes; «fits» says where and how much: «Поместится в видеопамять (до 22 млрд)»."""
    space = system.get("space") or {}
    if space.get("unified") and space.get("vram_total_gib"):
        where = tr("Подходит этому Mac")  # a Mac's chip (M2.2)
    else:
        where = tr("Поместится в видеопамять") if space.get("vram_total_gib") else tr("Поместится в ОЗУ")
    if most := fits_count(system):
        where = tr("{where} (до {count} млрд)", where=where, count=most)
    return [{"id": sid, "name": where if sid == "fits" else tr(name)} for sid, name in SEARCH_SIZES]


# a model with these verdicts is as fast here as it gets (0.1.16 step 11а): whole on the card; a Mixture-of-Experts one
# with its experts in RAM (the user's choice at 0.1.15); no graphics card at all - every model runs in RAM; a picture
# model on the card with little to spare (the fix after 0.1.15: its words say so)
FITS = ("gpu", "split_moe", "cpu", "tight", "")


def smaller_advice(chosen: dict[str, Any], variants: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Before installing `chosen` (a variant, a model found on the drives), what to offer instead (0.1.16 step 11а):
    None - it fits; {kind: "variant", better} - the repository's recommended variant, whole on the card;
    {kind: "search"} - part would go to RAM and no variant fits whole; {kind: "none"} - not even RAM holds it."""
    if chosen.get("verdict", "") in FITS:
        return None
    if chosen["verdict"] == "no":
        return {"kind": "none"}
    better = next((v for v in variants if v.get("recommended") and v is not chosen), None)
    if better and better.get("verdict") == "gpu":
        return {"kind": "variant", "better": better}
    return {"kind": "search"}


def search_rows(models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for m in models:
        note = [f"↓ {count(m.get('downloads') or 0)}", f"♥ {count(m.get('likes') or 0)}"]
        if m.get("params"):
            note.append(tr("{count} млрд параметров", count=billions(m["params"])))
        if m.get("license"):
            kind = LICENCE_SHORT.get(m.get("license_kind") or "")
            note.append(tr("лицензия {license} — {kind}", license=m["license"], kind=tr(kind)) if kind
                        else tr("лицензия {license}", license=m["license"]))  # fmt: skip
        if m.get("updated"):
            note.append(tr("обновлена {date}", date=feed_rows.date_words(m["updated"])))
        badges = ([tr("снятые ограничения")] if m.get("unrestricted") else []) + (
            [tr("лицензия на сайте")] if m.get("gated") else [])  # fmt: skip
        fit = fit_of(m.get("fit"))
        if m.get("drawn"):  # it draws or films: one of a family AFO knows - its variants (47.7б), or its page
            fit = picture_fit_of(m.get("fit")) if m.get("family") else {"fit": tr(PICTURE_OTHER), "fitTone": ""}
        if m.get("foreign"):  # (portion 7, 23.11) whatever it would take here, it does not run here
            fit = {"fit": tr(FOREIGN_FIT), "fitTone": "error"}
        out.append({"repo": m["repo"], "note": " · ".join(note), "badges": badges, **fit})
    return out


def picture_place_text(fit: dict[str, Any]) -> str:
    """Where a picture or video model would be here, with its encoder and VAE (the fix after 0.1.15, the user's word:
    «≈ 35,7 ГБ с кодировщиком и VAE — помещается в видеопамять» on a 16 GB card - only the model goes there): «на
    видеокарте ≈ 12,3 ГБ, в памяти компьютера ≈ 23,4 ГБ — быстро», what the memory lacks - «не хватит памяти
    компьютера: нужно ≈ 40,1 ГБ, есть ≈ 30,0 ГБ»; a family nobody ran here - «(по расчёту, не проверялась)». A Mac's
    chip (M3.1, `unified`): «в общей памяти ≈ …» - one memory; a video family that does not film there - its words."""
    if fit["verdict"] == "no" and fit.get("unified") and not fit.get("ram"):
        return fit["words"]  # not this family at all - nothing to need or have
    if fit["verdict"] == "no":
        text = tr("{words}: нужно ≈ {need}, есть ≈ {have}", words=fit["words"], need=gb(fit.get("ram", 0)),
                  have=gb(fit.get("room", 0)))  # fmt: skip
    else:
        where = [tr("на видеокарте ≈ {size}", size=gb(fit["card"]))] if fit.get("card") else []
        if fit.get("unified"):
            where = [tr("в общей памяти ≈ {size}", size=gb(fit.get("card", 0) + fit.get("ram", 0)))]
        elif fit.get("ram"):
            where.append(tr("в памяти компьютера ≈ {size}", size=gb(fit["ram"])))
        text = tr("{where} — {words}", where=", ".join(where), words=fit["words"])
    return text if fit.get("checked") else tr("{text} (по расчёту, не проверялась)", text=text)


def picture_fit_of(fit: dict[str, Any] | None) -> dict[str, str]:
    """A found model of a family AFO knows (47.7б): what it would take here with the family's encoder and VAE, and
    what of it comes from the internet - «AFO ставит её сам: на видеокарте ≈ 4,1 ГБ, в памяти компьютера ≈ 2,5 ГБ —
    быстро · скачается ≈ 6,6 ГБ» (picture_place_text) - or, unknown, that AFO installs it."""
    if not fit:
        return {"fit": tr(PICTURE_FAMILY), "fitTone": "ok"}
    return {"fit": tr("AFO ставит её сам: {place} · скачается ≈ {size}", place=picture_place_text(fit),
                      size=gb(fit.get("download", 0))), "fitTone": TONES.get(fit.get("verdict", ""), "")}  # fmt: skip


def fit_of(fit: dict[str, Any] | None) -> dict[str, str]:
    """Whether a found model fits this computer (41.1): «≈ 4,4 ГБ в Q4_K_M: помещается в видеопамять — быстро», its
    tone; nothing when the hub could not tell."""
    if not fit:
        return {"fit": "", "fitTone": ""}
    text = tr("≈ {size} в {quant}: {words}", size=gb(fit["gb"], of_bytes=False), quant=fit["quant"],
              words=fit["words"])  # fmt: skip
    return {"fit": text, "fitTone": TONES.get(fit.get("verdict", ""), "")}


def variant_key(variant: dict[str, Any]) -> str:
    """A variant's own name in the window (48.2б): its quantization - and its family, a repository of two families
    having a Q4_K_M each."""
    return f"{variant['family']}/{variant['quant']}" if variant.get("family") else variant["quant"]


def variant_rows(details: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    several = len(details.get("families") or []) > 1
    for v in details.get("variants") or []:
        words, tone = verdict_of(v)
        if "card" in v and v.get("verdict") != "foreign":  # a picture or video model's (the fix after 0.1.15): where
            # it goes, what it downloads; one in a format sd.cpp does not read (portion 7) - only that
            words = tr("{place} · скачается ≈ {size}", place=picture_place_text(v), size=gb(v.get("coming", 0)))
        bits = tr("≈ {bits} бита на вес — сколько осталось от каждого веса (в оригинале 16)",
                  bits=decimal(f"{v['bits']:.1f}")) if v.get("bits") else ""  # fmt: skip
        quality = tr(QUALITY[v["quality"]]) if v.get("quality") in QUALITY else ""
        if any(f.get("role") == "high-noise-diffusion-model" for f in v.get("files") or []):  # Wan2.2 A14B (48.7д)
            quality = " · ".join(s for s in (quality, tr("две половины — на карте по одной")) if s)
        shown = f"{v['name']} · {v['quant']}" if several and v.get("name") else v["quant"]
        out.append({"quant": shown, "key": variant_key(v), "variant": v["quant"], "family": v.get("family", ""),
                    "size": gb(v["size"]), "quality": quality, "bitsTip": bits, "words": words, "tone": tone,
                    "recommended": bool(v.get("recommended")), "parts": len(v.get("files") or []),
                    "pick": tr(PICKS[v["pick"]]) if v.get("pick") in PICKS else ""})  # fmt: skip
    return out


def drive_rows(drives: list[dict[str, Any]], chosen: str, home: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Where a model may go: LocalChat's own `model` folder first (the default, 2026-10-28), then each drive."""
    out = []
    if home and home.get("folder"):
        free = free_text(home["free_gib"]) if home.get("free_gib") is not None else ""
        out.append({"id": "home", "selected": chosen in ("", "home"), "slow": home.get("kind") in ("hdd", "usb"),
                    "name": tr("Папка AFO") + (f" ({home['letter']}: {home['words']})" if home.get("letter")
                                                     else "") + free})  # fmt: skip
    return out + [{"id": d["letter"], "selected": d["letter"] == chosen, "slow": d.get("kind") in ("hdd", "usb"),
                   "name": f"{d['letter']}: {d.get('words', '')}" + free_text(d["free_gib"])}
                  for d in drives]  # fmt: skip


def target_folder(system: dict[str, Any], chosen: str, own: str, repo: str) -> str:
    """The folder the model's files will land in, as the person chose: their own folder, a drive, LocalChat's."""
    if own:
        base = own.rstrip("\\/")
    elif chosen and chosen != "home":
        base = next((d.get("folder", "") for d in system.get("drives") or [] if d["letter"] == chosen), "")
    else:
        base = (system.get("home") or {}).get("folder") or system.get("folder") or ""
    if not base:
        return ""
    return base + (os.sep + repo.replace("/", os.sep) if repo else "")  # a Mac's `/` (M1.7: it was `\\` there too)


def progress_text(job: dict[str, Any]) -> str:
    total, done = job.get("total_bytes") or 0, job.get("done_bytes") or 0
    if job.get("status") not in ("downloading", "paused", "queued") or not total:
        return ""
    parts = [tr("{done} из {total}", done=gb(done), total=gb(total))]
    speed = job.get("speed") or 0
    if job.get("status") == "downloading" and speed > 0:
        parts.append(speed_text(speed))
        parts.append(time_left(job, speed))
    return " · ".join(parts)


def part_loading(part: dict[str, Any]) -> str:
    """A part's download («Улучшить…», «Звук фильма») said as an install's: «скачивается: 45% · 1,2 ГБ из 2,6 ГБ ·
    21,7 МБ/с · ещё ≈ 1 мин» («Стабилизация» 2026-11-27: a percent alone); before its first bytes - «скачивается…»."""
    if not part.get("got"):
        return tr("скачивается…")
    total = part.get("total") or 0
    line = progress_text({"status": "downloading", "done_bytes": part["got"], "total_bytes": total,
                          "speed": part.get("speed") or 0})  # fmt: skip
    percent = round(100 * part["got"] / total) if total else 0
    return " · ".join(s for s in (tr("скачивается: {percent}%", percent=percent), line) if s)


def percent_of(job: dict[str, Any]) -> float:
    total = job.get("total_bytes") or 0
    return float(job.get("percent") or (round(100 * (job.get("done_bytes") or 0) / total, 1) if total else 0.0))


def job_state(job: dict[str, Any] | None) -> dict[str, Any]:
    """An install where its model's «Установить» was (2026-10-28, the user's word): pause or go on, ✕ to cancel (or
    to take a failed one away), and its progress in the line under the name."""
    if not job:
        return {}
    actions = {a: tr(label) for a, label, _kind in ACTIONS.get(job["status"], [])}
    primary = next((a for a in ("pause", "resume") if a in actions), "")
    pct = percent_of(job)
    progress = progress_text(job)
    words = status_words(job["status"])
    # what lay on the disk before the download began (the hub's `had_bytes`): said, else an install that begins at
    # 57 % looks like a fault (the user, 2026-12-10)
    had = (job.get("plan") or {}).get("had_bytes") or 0
    kept = " · " + tr("{size} уже было на диске", size=gb(had)) if had else ""
    if job["status"] == "downloading" and progress:
        line = f"{pct:.0f} % · {progress}{kept}" + (f" · {job['words']}" if job.get("words") else "")  # Strata's
    elif job["status"] == "paused":
        line = f"{words} · {pct:.0f} %" + (f" · {progress}{kept}" if progress else "")
    elif job["status"] == "failed":
        line = tr("не вышло: {error}", error=plain(job.get("error") or "")).rstrip(": ")  # 193б: plain words
    else:
        line = words
    return {"id": job["id"], "status": job["status"], "live": job["status"] in (*LIVE, "paused"), "percent": pct,
            "line": line, "primary": primary, "primaryLabel": actions.get(primary, ""),
            "dismiss": "cancel" if "cancel" in actions else "forget" if "forget" in actions else "",
            "installed": job["status"] == "done"}  # fmt: skip


def status_line(jobs: list[dict[str, Any]]) -> dict[str, Any]:
    """The capsule's word (Д3.2) on the install going on: its name, percent, speed, time left; '' - none goes on."""
    live = [j for j in jobs if j["status"] in LIVE]
    if not live:
        return {"name": "", "text": "", "short": "", "percent": 0.0, "tip": ""}
    job = live[0]
    pct = percent_of(job)
    if job["status"] == "downloading":
        speed = job.get("speed") or 0
        bits = [f"{pct:.0f} %"]
        if speed > 0:
            bits += [speed_text(speed), time_left(job, speed)]
        text = " · ".join(bits)
    else:
        text = status_words(job["status"])
    more = tr(" (и ещё {count})", count=len(live) - 1) if len(live) > 1 else ""
    tip = tr("Установка «{name}»: {state}. Нажмите — «Установки»", name=job["name"],
             state=progress_text(job) or status_words(job["status"]))  # fmt: skip
    short = f"{pct:.0f} %" if job["status"] == "downloading" else text  # a narrow line
    return {"name": f"{job['name']}{more}", "text": text, "short": short, "percent": pct / 100, "tip": tip}


def parts_line(loads: list[dict[str, Any]]) -> dict[str, Any]:
    """The capsule's word on a part downloading (`InstallView.partLoads`) - as an install's; '' - none."""
    if not loads:
        return {"name": "", "text": "", "short": "", "percent": 0.0, "tip": ""}
    load = loads[0]
    more = tr(" (и ещё {count})", count=len(loads) - 1) if len(loads) > 1 else ""
    tip = tr("«{name}» для «{where}»: {state}. Нажмите — «Установки»", name=load["name"], where=load["where"],
             state=load["note"])  # fmt: skip
    return {
        "name": f"{load['name']}{more}",
        "text": load["note"],
        "short": f"{load['percent']} %",
        "percent": load["percent"] / 100,
        "tip": tip,
    }


def trial_line(jobs: list[dict[str, Any]]) -> str:
    """«Пробный запуск» of the models from the drives going (34.5): which one, and how many wait after it; '' - none."""
    going = sorted((j for j in jobs if not j.get("own_files", 1) and j["status"] in ("trialwait", "trial")),
                   key=lambda j: (j["status"] != "trial", j.get("created_at") or ""))  # fmt: skip
    if not going:
        return ""
    more = tr(" · ещё в очереди: {count}", count=len(going) - 1) if len(going) > 1 else ""
    return tr("Пробный запуск: «{name}»", name=going[0]["name"]) + more


def with_hint(error: str) -> str:
    """An install's error with what to do, when it is one of the usual (10.6) - the hub's refusal in it in plain words
    (DirectorIssues 193б: «llama-swap не принял новую модель (…) — конфиг возвращён» stood whole; the window's log
    keeps it), what to do read from the hub's own."""
    usual = explain(error) if error else None
    said = plain(error)
    return f"{said}\n{usual[1]}" if usual and usual[1] not in said else said


def hub_said(error: str) -> str:
    """An install's failure as the hub said it, for the card's «Подробнее» - when the card says it in other words
    (DirectorIssues 193: «llama-swap не принял новую модель (…) — конфиг возвращён»); else ''."""
    return error if error and plain(error) != error else ""


def trial_text(job: dict[str, Any], *, unified: bool = False) -> str:
    trial = job.get("trial") or {}
    if trial.get("skipped"):  # «llama-swap не отвечает — …»: as the engine (193б)
        return plain(trial["skipped"])
    if job.get("status") == "done" and trial.get("seconds") is not None:
        parts = [tr("загрузилась и ответила за {seconds} с", seconds=decimal(str(trial["seconds"])))]
        if trial.get("tok_s"):
            parts.append(tr("{speed} ток/с", speed=round(trial["tok_s"])))
        where = MAC_WHERE if unified else WHERE  # a Mac's chip (M3.1): its graphics, not the video memory
        if trial.get("where") in where:
            parts.append(tr(where[trial["where"]]))
        if len(trial.get("tries") or []) > 1:
            parts.append(tr("с {count}-й попытки — настройки уменьшены", count=len(trial["tries"])))
        return " · ".join(parts)
    return ""


def local_rows(found: dict[str, Any]) -> list[dict[str, Any]]:
    """The models found on the drives, as «На этом компьютере» lists them (15.1)."""
    out = []
    for m in found.get("models") or []:
        words, tone = verdict_of(m)
        note = [gb(m["size"])]
        if m.get("quant"):
            note.append(m["quant"])
        if m.get("projector"):
            note.append(tr("понимает картинки"))
        if m.get("source") == "ollama":
            note.append("Ollama")
        out.append({"name": m["name"], "path": m["path"], "projector": m.get("projector") or "",
                    "note": " · ".join(note), "words": words, "tone": tone,
                    "inConfig": m.get("in_config") or ""})  # fmt: skip
    return out


def scan_text(found: dict[str, Any]) -> str:
    """What the search on the drives is doing, or what it found."""
    job = found.get("job") or {}
    status = job.get("status")
    if status == "scanning":
        return tr("Ищу на дисках: {drive} — просмотрено папок: {folders}, найдено файлов: {files}…",
                  drive=job.get("drive") or "", folders=job.get("folders", 0), files=job.get("files", 0))  # fmt: skip
    if status == "failed":
        return tr("Поиск не удался: {error}", error=job.get("error", ""))
    if status == "cancelled":
        return tr("Поиск остановлен — список прежний.")
    if found.get("at"):
        return tr("Найдено моделей: {count}. Список хранится до следующего поиска.",
                  count=len(found.get("models") or []))  # fmt: skip
    return tr("Модели, что уже лежат на ваших дисках: LM Studio, Ollama, скачанные вручную. Поиск идёт по всем дискам "
              "в фоне и может занять несколько минут; модель добавляется прямо оттуда, где лежит, без "
              "копии.")  # fmt: skip


def job_file(job: dict[str, Any]) -> str:
    """An install's model file (34.3): its folder and the first of its files that is not the picture engine."""
    first = next((f for f in job.get("files") or [] if f.get("role") != "engine"), None)
    return str(Path(job["folder"]) / PurePosixPath(first["path"]).name) if first and job.get("folder") else ""


def job_actions(job: dict[str, Any], file: str) -> list[dict[str, str]]:
    """Its buttons; «Показать в проводнике» before the one that deletes or cancels, when its files are there."""
    actions = list(LOST_ACTIONS if job.get("lost") else ACTIONS.get(job["status"], []))
    if job["status"] == "trialwait" and job.get("forcible"):
        actions.insert(0, NOW)
    if job.get("sound") == "add" and not job.get("lost"):
        actions.insert(0, SOUND)
    if job.get("decoder") == "add" and not job.get("lost"):
        actions.insert(0, DECODER)
    if file and job["status"] in SHOWN:
        at = next((i for i, a in enumerate(actions) if a[2] == "danger"), len(actions))
        actions.insert(at, SHOW)
    return [{"id": a, "label": tr(label), "kind": kind} for a, label, kind in actions]


def advice_of(job: dict[str, Any]) -> str:
    """What an install's row says of a model that did not lie on the graphics card whole (0.1.16 step 11б) - however
    it came: «Добавить файл…», the drives, «всё равно»; the plan its launch settings were written by says where. A
    Mixture-of-Experts model with its experts in RAM is as fast as it gets (the user's choice at 0.1.15): nothing.
    (64.8) Of a Mac's video model without the small decoder - what it would give."""
    if job.get("decoder") == "add" and not job.get("lost"):
        return tr(DECODER_ADVICE)
    plan = job.get("plan") or {}
    if plan.get("where") != "split" or (plan.get("info") or {}).get("experts"):
        return ""
    if job.get("lost") or job["status"] in ("failed", "cancelled", "removed"):
        return ""
    return tr(SPLIT_ADVICE)


def job_rows(jobs: list[dict[str, Any]], *, unified: bool = False) -> list[dict[str, Any]]:
    return [{"id": j["id"], "name": j["name"], "modelId": j["model_id"], "repo": j["repo"], "status": j["status"],
             "ownFiles": bool(j.get("own_files", 1)),
             "statusWords": tr(LOST) if j.get("lost") else status_words(j["status"]),
             "percent": j.get("percent") or 0.0, "progress": progress_text(j),
             "error": tr(LOST_WHY) if j.get("lost") else with_hint(j.get("error") or ""),
             "trial": trial_text(j, unified=unified),
             # the hub's own words of a refusal the card says plainly - under its «Подробнее» (DirectorIssues 193)
             "errorMore": "" if j.get("lost") else hub_said(j.get("error") or ""),
             "live": j["status"] in LIVE, "file": (file := job_file(j)), "actions": job_actions(j, file),
             "advice": advice_of(j)}
            for j in jobs if j["status"] != "removed"]  # fmt: skip


class InstallView(QObject):
    changed = Signal()
    pendingChanged = Signal()  # an action asked of the hub (0.1.16 step 9а): its button and its word, not the sheet
    shownAsked = Signal()  # the Studio led to a card (the fix after 0.1.15): the sheet scrolls to it once
    partsChanged = Signal()  # a part of «Улучшить…» or «Звук фильма» downloads (2026-11-27): «Установки» lists it
    statusChanged = Signal()  # the capsule's line (Д3.2): an install's, or a part's download (portion 5)
    # the memory reserve alone (the settings' audit, Н4): `changed` comes every second of a download, and the reserve's
    # fields, bound to it, took the stored number back over the one being typed
    reserveChanged = Signal()
    # (Design.md, Д9.1) what the installs make - their rows in «Установки», the line on a model's card in «Подборка»
    # and on a repository's variant, the counts and «Пробный запуск»'s line - has its own notify: a download's step,
    # once a second, rang `changed` and re-read the whole sheet - the search and its filters, the repository, the
    # drives -, open or not (the pages of the settings stay made). Every `changed` rings it as well; it rings the
    # capsule's `statusChanged`
    jobsChanged = Signal()
    # (Д9.1) the search on the drives going on: its line alone - once a second, for minutes, it re-read the whole sheet
    scanChanged = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self.changed.connect(self.jobsChanged)
        self.changed.connect(self.scanChanged)
        self.jobsChanged.connect(self.statusChanged)
        self.partsChanged.connect(self.statusChanged)
        self._system: dict[str, Any] = {}
        self._kept: dict[str, Any] = {}  # computer.json, until the hub answers (35.2)
        self._opened = False  # the sheet has been opened: it loads again when the hub connects (35.1)
        self._system_tries = 0
        self._catalog: list[dict[str, Any]] = []
        self._catalog_loading = False
        self._catalog_error = ""
        self._pictures: list[dict[str, Any]] = []  # the picture models (29.3), asked for when «Рисовать» is picked
        self._pictures_loading = False
        self._strata: dict[str, Any] = {}  # (45.2г) AFO's own Strata and its models: {ready, models}
        self._purpose = ""
        self._tab = "catalog"
        self._query = ""
        self._task, self._size, self._sort, self._plain = "", "", "downloads", False  # the search's filters (32.6)
        self._more = {"build": "", "language": "", "license": "", "author": ""}  # «Ещё фильтры» (41.2)
        self._shown = ""  # a kind of model the Studio asked for (the fix after 0.1.15): «video» - its card framed
        self._asked: tuple | None = None  # the last search sent: an older answer is not shown over it
        self._found: list[dict[str, Any]] = []
        self._searching = False
        self._search_error = ""
        self._repo: dict[str, Any] = {}
        self._repo_name = ""
        self._repo_loading = False
        self._repo_checking = False  # «Проверить снова» asked (portion 7)
        self._repo_error = ""
        self._drive = ""
        self._folder = ""
        self._projector = True
        self._jobs: list[dict[str, Any]] = []
        self._jobs_loading = False
        # what events said while a load of the list was on its way (id -> the job, None: forgotten): newer than what
        # that load read, so it goes over its answer - else a stale «загружается» could outlive «установлена»
        self._heard: dict[str, dict[str, Any] | None] = {}
        self._busy = False
        self._local: dict[str, Any] = {}  # the models found on the drives (15.1)
        self._pending: dict[str, str] = {}  # an action asked of the hub, not answered yet -> its word (0.1.16 step 9а)
        self._reserve_next: tuple[float, float] | None = None  # a reserve typed while one was on its way: after it
        self._reserve_asked = False  # «Настройки → Модели» has been opened: its reserve is read when the hub comes
        # the hub's refusal once all the tries to read this computer are spent: the reserve (step О7 б) and the install
        # sheet («доделки» П12) say why
        self._system_error = ""
        # (Design.md, Д9.8) «Подборка»'s cards, «Установки»' rows and an open repository's variants for the sheet's
        # Repeaters: rows that change in place, by key. Given as lists, each step of a download - once a second, the
        # settings open or not - made every card and row again (12 cards and 7 installs: ~1100 items, 41-54 ms of the
        # window's thread); now the step changes the one card, row and variant whose install it is
        self.catalog_model = RowModel(self, ITEM_ROLES)
        self.jobs_model = RowModel(self, ITEM_ROLES)
        self.variants_model = RowModel(self, ITEM_ROLES)
        self.jobsChanged.connect(self._follow)

    def _follow(self) -> None:
        """The three lists as they are now, into their models - at each change of the sheet and each step of an
        install. A card is its repository's (a picture model's and a Strata model's have theirs, prefixed), a row its
        install's, a variant its repository's own: another repository's variants are other rows."""
        self.catalog_model.arrange([{"key": r["repo"], "row": r} for r in self.catalog])
        self.jobs_model.arrange([{"key": r["id"], "row": r} for r in self.jobs])
        repo = self._repo_name
        self.variants_model.arrange([{"key": f"{repo}\n{v['key']}", "row": v} for v in self.variants])

    # ================= for QML =================

    @Property("QVariantMap", notify=reserveChanged)
    def reserve(self) -> dict:
        """«Настройки → Модели»: what a model may not count on of the memory, as the hub keeps it (38.3); {} until it
        says. `bounds` - how far it may be set (the settings' audit, Н14: they were said only by a refusal)."""
        found = self._system.get("reserve") or {}
        if not found:
            return {}
        return reserve_words(found, unified=bool((self._system.get("space") or {}).get("unified")))

    @Property(str, notify=reserveChanged)
    def reserveError(self) -> str:
        """(step О7 б) The hub did not say what it knows of this computer, all the tries spent: why - the reserve's
        fields stayed off under «Хаб ещё не ответил…» for good. "" while it is asked, or once it has said."""
        if self._system.get("reserve") or not self._system_error:
            return ""
        return tr("Хаб не сказал запас памяти: {error}", error=self._system_error)

    @Property(str, notify=changed)
    def systemError(self) -> str:
        """(«доделки» П12) The same refusal on the install sheet: «Смотрю, что умеет этот компьютер…» (or the kept
        computer's «хаб запускается…») stayed there for good. "" while it is asked, or once it has said."""
        if self._system or not self._system_error:
            return ""
        return tr("Хаб не сказал, что умеет этот компьютер: {error}", error=self._system_error)

    @Property(str, notify=changed)
    def systemText(self) -> str:
        if self._system:
            return system_text(self._system)
        return self.systemError or kept_text(self._kept) or tr("Смотрю, что умеет этот компьютер…")

    @Property(str, notify=changed)
    def problem(self) -> str:
        return self._system.get("problem", "")

    @Property(str, notify=changed)
    def tab(self) -> str:
        return self._tab

    @Property(list, notify=changed)
    def purposes(self) -> list:
        return [{"id": pid, "name": tr(name)} for pid, name in PURPOSES]

    @Property(str, notify=changed)
    def purpose(self) -> str:
        return self._purpose

    @Property(list, notify=partsChanged)
    def partLoads(self) -> list:
        """The parts of «Улучшить…» and «Звук фильма» downloading now, beside the installs: seen after their sheet
        is closed («Стабилизация» 2026-11-27, «скачивание не видно в настройках»), with their speed and time left."""
        groups = ((self.app.enhance_view._parts, tr("Улучшить ролик")),
                  (self.app.film_view._part_models, tr("Звук фильма")))  # fmt: skip
        return [{"id": p["id"], "name": p["name"], "where": where, "note": p["note"], "percent": p["percent"]}
                for parts, where in groups for p in parts if p["state"] == "loading"]  # fmt: skip

    @Property(list, notify=partsChanged)
    def partsHere(self) -> list:
        """(«Стабилизация», portion 5) The parts of «Улучшить…» and «Звук фильма» on the disk, each with «Удалить» -
        in «Установки» beside the models, not only in their own sheet; (64.1) of «Звук фильма» - every model here."""
        groups = (("enhance", self.app.enhance_view._parts, tr("Улучшить ролик")),
                  ("sound", self.app.film_view._part_models, tr("Звук фильма")))  # fmt: skip
        return [{"id": p["id"], "name": p["name"], "where": where, "note": p["note"], "kind": kind}
                for kind, parts, where in groups for p in parts if p["state"] == "ready"]  # fmt: skip

    @Slot(str, str)
    def removePart(self, kind: str, part: str) -> None:
        """«Удалить» on a part that is here: as its own sheet removes it, asked first."""
        if kind == "sound":
            self.app.film_view.removeSound(part)
        elif kind == "enhance":
            self.app.enhance_view.removePart(part)

    @Property(list, notify=jobsChanged)  # a card's install, its progress in the card (Д9.1)
    def catalog(self) -> list:
        if self._purpose == "image":
            return [{**r, "job": job_state(self._job_for_set(r["id"]))} for r in picture_rows(self._pictures)]
        rows = [{**r, "job": job_state(self._job_for(r["repo"], r["quant"]))} if r["quant"] else {**r, "job": {}}
                for r in catalog_rows(self._catalog, self._purpose)]  # fmt: skip
        return rows + [{**r, "job": job_state(self._job_for_strata(r["id"]))}
                       for r in strata_rows(self._strata, self._purpose)]  # fmt: skip

    @Property(QObject, constant=True)
    def catalogModel(self) -> RowModel:
        """`catalog` for «Подборка»'s Repeater (Д9.8): a card stays itself while its install goes."""
        return self.catalog_model

    def _job_for_strata(self, key: str) -> dict[str, Any] | None:
        """(45.2г) A Strata model's install still on the list - the newest."""
        found = [j for j in self._jobs if (j.get("plan") or {}).get("strata") == key
                 and j["status"] not in ("cancelled", "removed")]  # fmt: skip
        return found[0] if found else None

    def _job_for_set(self, set_id: str) -> dict[str, Any] | None:
        """A picture model's install still on the list - the newest; a found model of its family (47.6) is not it."""
        found = [j for j in self._jobs if (j.get("plan") or {}).get("set") == set_id
                 and not (j.get("plan") or {}).get("found")
                 and j["status"] not in ("cancelled", "removed")]  # fmt: skip
        return found[0] if found else None

    @Property(bool, notify=changed)
    def catalogLoading(self) -> bool:
        return self._catalog_loading or (self._purpose == "image" and self._pictures_loading)

    @Property(str, notify=changed)
    def catalogError(self) -> str:
        return self._catalog_error

    @Property(str, notify=changed)
    def query(self) -> str:
        return self._query

    @Property(list, notify=changed)
    def found(self) -> list:
        return search_rows(self._found)

    @Property(bool, notify=changed)
    def searching(self) -> bool:
        return self._searching

    @Property(bool, notify=changed)
    def nothingFound(self) -> bool:
        """A search came back empty: the sheet says so (with filters it may well)."""
        return self._asked is not None and not self._searching and not self._search_error and not self._found

    @Property(list, notify=changed)
    def searchTasks(self) -> list:
        return [{"id": tid, "name": tr(name)} for tid, name in SEARCH_TASKS]

    @Property(list, notify=changed)
    def searchSizes(self) -> list:
        return size_rows(self._system)

    @Property(list, notify=changed)
    def searchSorts(self) -> list:
        return [{"id": sid, "name": tr(name)} for sid, name in SEARCH_SORTS]

    @Property(str, notify=changed)
    def searchTask(self) -> str:
        return self._task

    @Property(str, notify=changed)
    def searchSize(self) -> str:
        return self._size

    @Property(str, notify=changed)
    def searchSort(self) -> str:
        return self._sort

    @Property(bool, notify=changed)
    def searchPlain(self) -> bool:
        return self._plain

    @Property(list, notify=changed)
    def searchBuilds(self) -> list:
        return [{"id": i, "name": tr(name)} for i, name in SEARCH_BUILDS]

    @Property(list, notify=changed)
    def searchLanguages(self) -> list:
        return [{"id": i, "name": tr(name)} for i, name in SEARCH_LANGUAGES]

    @Property(list, notify=changed)
    def searchLicences(self) -> list:
        return [{"id": i, "name": tr(name)} for i, name in SEARCH_LICENCES]

    @Property(list, notify=changed)
    def searchAuthors(self) -> list:
        return [{"id": "", "name": tr("Любой")}, *({"id": a, "name": a} for a in SEARCH_AUTHORS)]

    @Property(str, notify=changed)
    def searchBuild(self) -> str:
        return self._more["build"]

    @Property(str, notify=changed)
    def searchLanguage(self) -> str:
        return self._more["language"]

    @Property(str, notify=changed)
    def searchLicence(self) -> str:
        return self._more["license"]

    @Property(str, notify=changed)
    def searchAuthor(self) -> str:
        return self._more["author"]

    @Property(str, notify=changed)
    def moreFilters(self) -> str:
        """«Ещё фильтры», with how many of them are picked: folded, they are not forgotten."""
        picked = sum(1 for value in self._more.values() if value)
        return tr("Ещё фильтры ({count})", count=picked) if picked else tr("Ещё фильтры")

    @Property(str, notify=changed)
    def shownSet(self) -> str:
        """The card the Studio led to (the fix after 0.1.15): for video - the checked video model among «Рисовать»."""
        return next((m["id"] for m in self._pictures if self._shown and m.get("kind") == self._shown), "")

    @Property(str, notify=changed)
    def searchError(self) -> str:
        return self._search_error

    @Property(str, notify=changed)
    def repoName(self) -> str:
        return self._repo_name

    @Property(bool, notify=changed)
    def repoLoading(self) -> bool:
        return self._repo_loading

    @Property(str, notify=changed)
    def repoError(self) -> str:
        return self._repo_error

    @Property(dict, notify=changed)
    def repo(self) -> dict:
        r = self._repo
        if not r:
            return {}
        notes = []
        if r.get("params"):
            notes.append(tr("{count} млрд параметров", count=billions(r["params"])))
        if r.get("context_trained"):
            notes.append(tr("контекст до {size}K", size=r["context_trained"] // 1024))
        if r.get("moe"):
            notes.append(tr("из «экспертов»"))
        if r.get("family"):  # a found model that draws (47.7б): its family, and what comes with it
            notes.insert(0, tr("семейство «{name}»", name=r.get("name", "")))
            coming = sum(p["size"] for p in r.get("parts") or [] if not p.get("have"))
            notes.append(tr("докачаются кодировщик и VAE — {size}", size=gb(coming)) if coming else
                         tr("кодировщик и VAE уже есть"))  # fmt: skip
            if r.get("engine"):
                notes.append(tr("и программа для рисования"))
            if r.get("kind") == "video":  # how it films (48.7д): by words, by a picture, by two frames
                how = [tr(whole) for mode, _short, whole in VIDEO_MODES if mode in (r.get("modes") or ["text"])]
                notes.insert(1, tr("видео: {how}", how=" · ".join(how)))
        lens = r.get("projector")
        kind = r.get("license_kind") or ""
        licence = tr("Лицензия не указана — прочитайте условия на странице модели")
        if r.get("license"):
            licence = tr("Лицензия {license}: {words}", license=r["license"], words=tr(LICENCE_WORDS.get(kind, "")))
        closed = r.get("closed") or []  # a part Hugging Face keeps closed to this token (the fix after 0.1.16)
        return {"repo": r.get("repo", ""), "page": r.get("page", ""), "notes": " · ".join(notes),
                "licence": licence, "licenceTone": LICENCE_TONES.get(kind, "") if r.get("license") else "",
                "closed": r["closed_words"] + "." if closed and r.get("closed_words") else "",
                "closedPage": f"https://huggingface.co/{closed[0]}" if closed else "",
                "unrestricted": bool(r.get("unrestricted")), "gated": bool(r.get("gated")) and not closed,
                "projector": bool(lens),
                "projectorText": tr("Понимать картинки (+{size})", size=gb(lens["size"])) if lens else ""}  # fmt: skip

    @Property(list, notify=jobsChanged)  # as `catalog`
    def variants(self) -> list:
        return [{**v, "job": job_state(self._job_for(self._repo_name, v["variant"], v["family"]))}
                for v in variant_rows(self._repo)]  # fmt: skip

    @Property(QObject, constant=True)
    def variantsModel(self) -> RowModel:
        """`variants` for the open repository's Repeater (Д9.8): a variant's row stays itself while its install goes."""
        return self.variants_model

    def _job_for(self, repo: str, quant: str, family: str = "") -> dict[str, Any] | None:
        """The install of this variant still on the list (not cancelled, not removed) - the newest; of a family's
        variant - an install as that family's (48.2б)."""
        found = [j for j in self._jobs if j["repo"] == repo and j.get("quant") == quant
                 and (not family or (j.get("plan") or {}).get("set") == family)
                 and j["status"] not in ("cancelled", "removed")]  # fmt: skip
        return found[0] if found else None  # the list is newest first

    @Property("QVariantMap", notify=statusChanged)
    def status(self) -> dict:
        """The title bar's capsule (Д3.2): the install going on (text, 0-1, tooltip) - or, none going on, a part of
        «Улучшить…» or «Звук фильма» downloading («Стабилизация», portion 5: it was seen in «Установки» alone)."""
        line = status_line(self._jobs)
        return line if line["name"] else parts_line(self.partLoads)

    @Slot()
    def showJobs(self) -> None:
        """The capsule's row clicked: the sheet open on «Установки»."""
        self._repo_name, self._repo, self._repo_error, self._tab = "", {}, "", "jobs"
        self.changed.emit()
        self.app.openUi("install-models")

    def load_jobs(self) -> None:
        """At connecting: an install going on shows in the capsule before the sheet is ever opened."""
        if self.app.client is not None:
            self._load_jobs()

    @Property(list, notify=changed)
    def drives(self) -> list:
        return drive_rows(self._system.get("drives") or [], self._drive, self._system.get("home"))

    @Property(str, notify=changed)
    def target(self) -> str:
        """Where the open model will be saved: the line under «Куда сохранить»."""
        return target_folder(self._system, self._drive, self._folder, self._repo_name)

    @Property(str, notify=changed)
    def folder(self) -> str:
        return self._folder

    @Property(bool, notify=changed)
    def projector(self) -> bool:
        return self._projector

    @Property(list, notify=jobsChanged)
    def jobs(self) -> list:
        return job_rows(self._jobs, unified=self._unified())

    @Property(QObject, constant=True)
    def jobsModel(self) -> RowModel:
        """`jobs` for «Установки»' Repeater (Д9.8): an install's row stays itself while it goes."""
        return self.jobs_model

    @Property(int, notify=jobsChanged)
    def activeCount(self) -> int:
        return sum(1 for j in self._jobs if j["status"] in LIVE)

    @Property(int, notify=jobsChanged)
    def untried(self) -> int:
        """Models added and not tried (34.5): «Пробный запуск (N)»."""
        return sum(1 for j in self._jobs if j["status"] == "added" and not j.get("lost"))

    @Property(str, notify=jobsChanged)
    def trialText(self) -> str:
        return trial_line(self._jobs)

    @Slot()
    def tryAll(self) -> None:
        """«Пробный запуск»: those added, one after another in the order added - the hub's queue (34.5, D57)."""

        def done(result: dict[str, Any]) -> None:
            for job in result.get("jobs") or []:
                self._upsert(job)
            count = len(result.get("jobs") or [])
            self.app.flash(tr("Пробный запуск: {count} — по одной, в порядке добавления", count=count) if count
                           else tr("Непроверенных моделей нет"))  # fmt: skip
            self.changed.emit()

        self._doing("tryAll", tr("Пробный запуск: спрашиваю хаб…"), lambda: self.app.client.install_trial(), done,
                    lambda e: self.app.show_error(tr("Не вышло: {error}", error=e)))  # fmt: skip

    @Slot()
    def stopTrials(self) -> None:
        def done(result: dict[str, Any]) -> None:
            for job in result.get("jobs") or []:
                self._upsert(job)
            self.changed.emit()

        self._doing("stopTrials", tr("Останавливаю пробные запуски…"), lambda: self.app.client.install_trial_stop(),
                    done, lambda e: self.app.show_error(tr("Не вышло: {error}", error=e)))  # fmt: skip

    @Property(bool, notify=changed)
    def busy(self) -> bool:
        return self._busy

    # --- what the sheet has asked of the hub (0.1.16 step 9а, as the models sheet's 0.1.15 step 8б) ---

    def _doing(self, action: str, words: str, fn, done, failed) -> None:
        """`fn` asked of the hub as `action`: its button goes off and its word shows at once - with a slow hub, or the
        window's four threads busy, nothing was seen for seconds; a second click while it is on its way sends nothing.
        The answer or the failure lets it go."""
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
        """The line on the sheet: the word of the last of its actions on its way (the reserve has its own, in the
        settings)."""
        return next((words for action, words in reversed(self._pending.items()) if action != "reserve"), "")

    # ================= loading =================

    @Slot()
    def load(self) -> None:
        self._opened = True
        if not self._system:  # which computer this is, before the hub says (35.2, D58)
            self._kept = kept_json.read(self.app.paths.computer)
            self.changed.emit()
        if self.app.client is None:
            return  # the window came up before the hub (after an update: by 16 s): `connected` loads it (35.1)
        self._ask_system()
        self._load_jobs()
        self.app.film_view.load_sound()  # the parts that are here (portion 5), the sheets of their own not opened
        self.app.enhance_view.load_parts()
        if not self._catalog and not self._catalog_loading:
            self._load_catalog()

    @Slot()
    def loadReserve(self) -> None:
        """«Настройки → Модели» opened: the reserves as the hub keeps them now (38.3) - or, no hub yet, once it is
        there (`connected`; the settings' audit, Н15: the sheet says they come when the hub answers)."""
        self._reserve_asked = True
        if self.app.client is not None:
            self._ask_system()  # «Повторить» under a reserve the hub did not say (step О7 б) comes here too

    @Slot()
    def askSystem(self) -> None:
        """(«доделки» П12) «Повторить» on the install sheet under a computer the hub did not say: it is asked anew."""
        if self.app.client is not None:
            self._ask_system()

    @Slot(str, str)
    def setReserve(self, vram: str, ram: str) -> None:
        """A field of the reserve left. Before the hub has said its reserve the fields are off and empty: nothing to
        save, nothing said (the settings' audit, Н15: «Запас памяти — число гигабайт…» of a field nobody typed in).
        «inf» and «nan» are no number (they came back from the client's JSON in English)."""
        if not self._system.get("reserve"):
            return
        try:
            wanted = float(vram.strip().replace(",", ".")), float(ram.strip().replace(",", "."))
        except ValueError:
            wanted = (math.nan, math.nan)
        if not all(math.isfinite(value) for value in wanted):
            self.reserveChanged.emit()  # a field left with it shows the number kept again (Н14)
            self.app.show_error(tr("Запас памяти — число гигабайт, например 1 или 2,5"))
            return
        self._save_reserve(wanted)

    def _save_reserve(self, wanted: tuple[float, float]) -> None:
        """One save at a time (0.1.16 step 9а): a number typed while one is on its way - the second of the two fields
        with a slow hub - is kept and sent after its answer, the last one typed winning; the same one again goes
        nowhere, as a reserve the hub already has."""
        if "reserve" in self._pending:
            self._reserve_next = wanted
            return
        found = self._system.get("reserve") or {}
        if found and wanted == (found["vram_gib"], found["ram_gib"]):
            return

        def after() -> None:
            following, self._reserve_next = self._reserve_next, None
            if following is not None:
                self._save_reserve(following)

        def saved(data: dict[str, Any]) -> None:
            self._system = data
            self.changed.emit()
            self.reserveChanged.emit()
            self.app.flash(tr("Запас памяти сохранён"))
            self._judged_again()
            after()

        def failed(error: Exception) -> None:
            # a field left with the refused number shows the one the hub keeps again: kept, it was sent once more
            # with the other field's next change - the same refusal, and that change not saved (the settings' audit,
            # Н14)
            self.reserveChanged.emit()
            self.app.show_error(tr("Не сохранено: {error}", error=error))
            after()

        self._doing("reserve", tr("Сохраняю запас памяти…"), lambda: self.app.client.install_reserve(*wanted), saved,
                    failed)  # fmt: skip

    def _judged_again(self) -> None:
        """A new reserve saved: what was judged with the old one is asked again (the settings' audit, Н13: only the
        curated catalog was) - the catalog and the picture models, the wizard's recommendations, the search shown
        (as it was sent), the repository open (quietly: its variants stay on the screen meanwhile)."""
        if self._catalog and not self._catalog_loading:
            self._load_catalog()
        if self._pictures and not self._pictures_loading:
            self._load_pictures()
        self.app.setup_view.reserve_changed()
        if self._asked is not None and self._found:
            self._search(self._asked)
        repo, client = self._repo_name, self.app.client
        if repo and self._repo and client is not None:

            def show(data: dict[str, Any]) -> None:
                if self._repo_name == repo:
                    self._repo = data
                    self.changed.emit()

            ask = (lambda: client.install_picture_repo(repo)) if self._repo.get("family") else (
                lambda: client.install_repo(repo))  # fmt: skip
            self.app._call(ask, show, lambda _e: None)

    @Slot()
    def resetReserve(self) -> None:
        default = (self._system.get("reserve") or {}).get("default") or {}
        if default:
            self.setReserve(f"{default['vram_gib']:g}", f"{default['ram_gib']:g}")

    def connected(self) -> None:
        """The hub is up: what the capsule shows - and all of the sheet, once it has been opened (35.1)."""
        if self._opened:
            self.load()
        else:
            self.load_jobs()
            if self._reserve_asked:  # «Настройки → Модели» was opened: its reserve (Н15)
                self._ask_system()

    def _ask_system(self) -> None:
        """What the hub knows of this computer, asked anew: the tries from the start, a refusal said before forgotten
        (the line under the reserve says the hub has not answered yet meanwhile)."""
        self._system_tries = 0
        if self._system_error:
            self._system_error = ""
            self.changed.emit()
            self.reserveChanged.emit()
        self._load_system()

    def _load_system(self) -> None:
        def system(data: dict[str, Any]) -> None:
            self._system = data  # no drive chosen: LocalChat's own `model` folder (2026-10-28, the user's word)
            self._system_error = ""
            self.changed.emit()
            self.reserveChanged.emit()

        def failed(error: Exception) -> None:  # the hub still starting: its word is asked again
            self._system_tries += 1
            if self._system:
                return
            if self._system_tries < RETRIES:
                QTimer.singleShot(RETRY_MS, self._load_system)
            else:  # all the tries spent: the reserve's sheet (step О7 б) and the install sheet («доделки» П12) say why
                self._system_error = str(error)
                self.changed.emit()
                self.reserveChanged.emit()

        if self.app.client is not None:
            self.app._call(lambda: self.app.client.install_system(), system, failed)

    def _load_jobs(self) -> None:
        def show(data: dict[str, Any]) -> None:
            heard, self._heard = self._heard, {}
            jobs = [{**j, **(heard.get(j["id"]) or {})} for j in data.get("jobs", []) if heard.get(j["id"], j)]
            known = {j["id"] for j in jobs}
            fresh = [j for i, j in heard.items() if j and i not in known]  # began after the load read the list
            self._jobs, self._jobs_loading = fresh + jobs, False
            self.changed.emit()

        def failed(_error: Exception) -> None:
            self._jobs_loading, self._heard = False, {}

        self._jobs_loading, self._heard = True, {}
        self.app._call(lambda: self.app.client.install_jobs(), show, failed)

    def _load_catalog(self) -> None:
        self._catalog_loading, self._catalog_error = True, ""
        self.changed.emit()

        def show(data: dict[str, Any]) -> None:
            self._catalog, self._catalog_loading = data.get("models", []), False
            self.changed.emit()

        def failed(error: Exception) -> None:
            self._catalog_loading, self._catalog_error = False, tr("Каталог не загрузился: {error}", error=error)
            self.changed.emit()

        self.app.call_or_fail(lambda: self.app.client.install_catalog(), show, failed)
        self._load_strata()

    def _load_strata(self) -> None:
        """(45.2г) Strata's models beside the curated list: none to show until the scanner has put Strata in - an
        older hub without them, too."""

        def show(data: dict[str, Any]) -> None:
            self._strata = data or {}
            self.changed.emit()

        self.app._call(lambda: self.app.client.install_strata(), show, lambda _error: None)

    @Slot(str)
    def setTab(self, tab: str) -> None:
        self._tab = tab
        self.changed.emit()
        if tab == "local" and not self._local:
            self.loadLocal()

    # --- the models already on this computer (15.1) ---

    @Property(list, notify=changed)
    def localModels(self) -> list:
        return local_rows(self._local)

    @Property(str, notify=scanChanged)
    def scanText(self) -> str:
        return scan_text(self._local)

    @Property(bool, notify=scanChanged)
    def scanning(self) -> bool:
        return (self._local.get("job") or {}).get("status") == "scanning"

    def _set_local(self, found: dict[str, Any]) -> None:
        self._local = found
        self.changed.emit()

    @Slot()
    def loadLocal(self) -> None:
        if self.app.client is not None:
            self.app._call(lambda: self.app.client.install_found(), self._set_local, lambda _e: None)

    @Slot()
    def scanLocal(self) -> None:
        self._doing("scan", tr("Начинаю поиск моделей на дисках…"), lambda: self.app.client.install_scan(),
                    self._set_local,
                    lambda e: self.app.show_error(tr("Не начать поиск: {error}", error=e)))  # fmt: skip

    @Slot()
    def stopScan(self) -> None:
        self._doing("stopScan", tr("Останавливаю поиск…"), lambda: self.app.client.install_scan_cancel(),
                    self._set_local, lambda _e: None)  # fmt: skip

    @Slot(str, str, str)
    def addLocal(self, path: str, projector: str, name: str) -> None:
        """«Добавить»: the model where it lies; `name` - the list's, its id in the config comes from it (34.2: an
        Ollama model's file is named by its sha256). One that does not fit whole asks first (0.1.16 step 11а)."""
        found = next((m for m in self._local.get("models") or [] if m["path"] == path), None)
        advice = smaller_advice(found, []) if found else None
        if advice:
            self._advise(advice, found.get("name") or name, found["size"], tr("Всё равно добавить"),
                         lambda: self._add(path, projector, name))  # fmt: skip
        else:
            self._add(path, projector, name)

    def _add(self, path: str, projector: str, name: str) -> None:
        def done(result: dict[str, Any]) -> None:
            job = result.get("job") or {}
            self._upsert(job)
            self.app.flash(tr("«{name}» добавляется к локальным моделям; проверить её — «Пробный запуск»",
                              name=job.get("name", "")))  # fmt: skip
            self.loadLocal()

        self._doing("add:" + path, tr("Добавляю модель…"), lambda: self.app.client.install_local(path, projector, name),
                    done, lambda e: self.app.show_error(tr("Не добавить: {error}", error=e)))  # fmt: skip

    @Slot(str)
    def addFile(self, url: str) -> None:
        """A model file chosen in the dialog (any GGUF on this computer): no name - the hub takes the file's. Added as
        it is: whether it fits, its row says once added (0.1.16 step 11б)."""
        self._add(QUrl(url).toLocalFile() if url.startswith("file:") else url, "", "")

    def _advise(self, advice: dict[str, Any], name: str, size: int, anyway: str, go: Callable[[], None]) -> None:
        """The question before a model that does not fit whole (0.1.16 step 11а): «Найти меньшую» opens the search for
        models that fit here, `anyway` goes on with `go`; «Отмена» - nothing."""
        if advice["kind"] == "none":
            text = tr("Не поместится — выберите модель меньше. {name} ({size}) больше памяти этого компьютера и не "
                      "запустится. Найти модели, которые поместятся?", name=name, size=gb(size))  # fmt: skip
        elif (most := fits_count(self._system)) and self._unified():
            text = tr("{name} ({size}) поместится не вся: часть будет считать процессор — в несколько раз медленнее. "
                      "Целиком на графику этого Mac помещаются модели примерно до {count} млрд параметров. Найти "
                      "такие?", name=name, size=gb(size), count=most)  # fmt: skip
        elif most:
            text = tr("{name} ({size}) поместится не вся: часть ляжет в обычную память — в несколько раз медленнее. "
                      "Целиком в видеокарту этого компьютера помещаются модели примерно до {count} млрд параметров. "
                      "Найти такие?", name=name, size=gb(size), count=most)  # fmt: skip
        elif self._unified():
            text = tr("{name} ({size}) поместится не вся: часть будет считать процессор — в несколько раз медленнее. "
                      "Найти модели, которые поместятся целиком?", name=name, size=gb(size))  # fmt: skip
        else:
            text = tr("{name} ({size}) поместится не вся: часть ляжет в обычную память — в несколько раз медленнее. "
                      "Найти модели, которые поместятся целиком?", name=name, size=gb(size))  # fmt: skip

        def decide(choice: bool | None) -> None:
            if choice is None:
                go()
            elif choice:
                self._find_smaller()

        self.app._ask(self._not_whole(), text, tr("Найти меньшую"), decide, other=anyway)

    def _unified(self) -> bool:
        """A Mac's chip (M2.2): the questions say its graphics and processor, not a card and the RAM."""
        return bool((self._system.get("space") or {}).get("unified"))

    def _not_whole(self) -> str:
        return tr("Модель не поместится на графику чипа целиком") if self._unified() else \
            tr("Модель не поместится в видеокарту целиком")  # fmt: skip

    def _find_smaller(self) -> None:
        """«Найти меньшую»: the search on Hugging Face, size «поместится»."""
        self.closeRepo()
        self._tab, self._size = "search", "fits"
        self._search()

    @Slot(str)
    def offer(self, kind: str) -> None:
        """The Studio without models (the fix after 0.1.15): «image» - «Подборка», «Рисовать»; «video» - the same, the
        checked video model's card framed and scrolled to; «moreVideo» - «Поиск», «Видео», «Поместится в
        видеопамять». Each sets the tab itself: the sheet keeps the one it was left on."""
        self.closeRepo()
        if kind == "moreVideo":
            self._tab, self._task, self._size, self._shown = "search", "video", "fits", ""
            self._search()
        else:
            self._tab, self._shown = "catalog", ("video" if kind == "video" else "")
            if self._shown:
                self.shownAsked.emit()  # before the cards are made again: the sheet knows to scroll to its card
            self.setPurpose("image")
        self.app.openUi("install-models")

    @Slot(str)
    def setPurpose(self, purpose: str) -> None:
        self._purpose = purpose
        self.changed.emit()
        if purpose == "image" and not self._pictures and not self._pictures_loading:
            self._load_pictures()

    def _load_pictures(self) -> None:
        self._pictures_loading, self._catalog_error = True, ""
        self.changed.emit()

        def show(data: dict[str, Any]) -> None:
            self._pictures, self._pictures_loading = data.get("models", []), False
            self.changed.emit()

        def failed(error: Exception) -> None:
            self._pictures_loading, self._catalog_error = False, tr("Каталог не загрузился: {error}", error=error)
            self.changed.emit()

        self.app.call_or_fail(lambda: self.app.client.install_pictures(), show, failed)

    @Slot(str)
    def search(self, query: str) -> None:
        """The words sent (Enter); none - the most popular by the filters (32.6)."""
        self._query = query.strip()
        self._search()

    @Slot(str)
    def setQuery(self, query: str) -> None:
        """The words as they are typed, not sent: a filter picked searches with them."""
        self._query = query.strip()

    @Slot(str)
    def setSearchTask(self, task: str) -> None:
        self._task = task
        self._search()

    @Slot(str)
    def setSearchSize(self, size: str) -> None:
        self._size = size
        self._search()

    @Slot(str)
    def setSearchSort(self, sort: str) -> None:
        self._sort = sort
        self._search()

    @Slot(bool)
    def setSearchPlain(self, plain: bool) -> None:
        self._plain = plain
        self._search()

    def _set_more(self, name: str, value: str) -> None:
        self._more = {**self._more, name: value}
        self._search()

    @Slot(str)
    def setSearchBuild(self, build: str) -> None:
        self._set_more("build", build)

    @Slot(str)
    def setSearchLanguage(self, language: str) -> None:
        self._set_more("language", language)

    @Slot(str)
    def setSearchLicence(self, licence: str) -> None:
        self._set_more("license", licence)

    @Slot(str)
    def setSearchAuthor(self, author: str) -> None:
        self._set_more("author", author)

    @Slot(str)
    def openFound(self, repo: str) -> None:
        """A found model clicked: its repository - or, a model that draws or films (41.2), one of a family AFO knows -
        its variants with the family's parts, «Установить» on each, right in the search (47.7б; the fix after 0.1.15:
        a set's own repository too, not its card among «Рисовать» - 26 families have none), or its page on Hugging
        Face: AFO would misread its files as a chat model's."""
        row = next((m for m in self._found if m["repo"] == repo), None)
        if row is None or not row.get("drawn"):
            self.openRepo(repo)
        elif row.get("family"):
            self._open_repo(repo, lambda: self.app.client.install_picture_repo(repo))
        elif row.get("page"):
            self.app.openLink(row["page"])

    def _search(self, again: tuple | None = None) -> None:
        """The search by the sheet's words and filters; `again` - a search sent before, as it was (a new reserve)."""
        more = dict(self._more) if again is None else dict(zip(self._more, again[5], strict=True))
        asked = self._asked = again or (self._query, self._task, self._size, self._sort, self._plain,
                                        tuple(more.values()))  # fmt: skip
        self._searching, self._search_error = True, ""
        self.changed.emit()
        query, task, size, sort, plain, _more = asked

        def show(data: dict[str, Any]) -> None:
            if asked == self._asked:
                self._found, self._searching = data.get("models", []), False
                self.changed.emit()

        def failed(error: Exception) -> None:
            if asked == self._asked:
                self._searching, self._search_error = False, tr("Поиск не удался: {error}", error=error)
                self.changed.emit()

        self.app.call_or_fail(lambda: self.app.client.install_search(query, task=task, size=size, sort=sort,
                                                                     plain=plain, **more), show, failed)  # fmt: skip

    @Slot(str)
    def openRepo(self, repo: str) -> None:
        self._open_repo(repo, lambda: self.app.client.install_repo(repo))

    def _open_repo(self, repo: str, ask: Callable[[], dict[str, Any]]) -> None:
        self._repo_name, self._repo, self._repo_loading, self._repo_error = repo, {}, True, ""
        self._projector = True
        self.changed.emit()

        def show(data: dict[str, Any]) -> None:
            if self._repo_name == repo:
                self._repo, self._repo_loading = data, False
                self.changed.emit()

        def failed(error: Exception) -> None:
            if self._repo_name == repo:
                self._repo_loading, self._repo_error = False, str(error)
                self.changed.emit()

        self.app.call_or_fail(ask, show, failed)

    @Property(bool, notify=changed)
    def repoChecking(self) -> bool:
        return self._repo_checking

    @Slot()
    def recheck(self) -> None:
        """«Проверить снова» (portion 7): the open repository asked again - whether a part is closed, after the person
        accepted its terms or put the key in; the variants stay on the screen meanwhile."""
        repo, client = self._repo_name, self.app.client
        if not repo or client is None or self._repo_checking:
            return
        picture = bool(self._repo.get("family"))
        self._repo_checking = True
        self.changed.emit()

        def show(data: dict[str, Any]) -> None:
            self._repo_checking = False
            if self._repo_name == repo:
                self._repo, self._repo_error = data, ""
            self.changed.emit()

        def failed(error: Exception) -> None:
            self._repo_checking = False
            if self._repo_name == repo:
                self._repo_error = str(error)
            self.changed.emit()

        ask = (lambda: client.install_picture_repo(repo, fresh=True)) if picture else (
            lambda: client.install_repo(repo, fresh=True))  # fmt: skip
        self.app.call_or_fail(ask, show, failed)

    @Slot()
    def closeRepo(self) -> None:
        self._repo_name, self._repo, self._repo_error = "", {}, ""
        self.changed.emit()

    @Slot(str)
    def setDrive(self, letter: str) -> None:
        """A drive, or «home» - LocalChat's own `model` folder."""
        self._drive, self._folder = ("" if letter == "home" else letter), ""
        self.changed.emit()

    @Slot(str)
    def setFolder(self, folder: str) -> None:
        """A folder of one's own: typed, or picked in «Обзор…» (a file:// address)."""
        folder = folder.strip()
        self._folder = (QUrl(folder).toLocalFile() or folder) if folder.startswith("file:") else folder
        self.changed.emit()

    @Slot(bool)
    def setProjector(self, on: bool) -> None:
        self._projector = on
        self.changed.emit()

    # ================= installing =================

    def _start(self, spec: dict[str, Any], *, pictures: bool, key: str, strata: bool = False) -> None:
        """`key` - the button it was asked from (0.1.16 step 9а): it says «Устанавливается…» until the hub answers, a
        second click on it starts nothing; another model (the wizard's next purpose) is not held back by it."""
        if self._folder:
            spec["folder"] = self._folder
        elif self._drive:
            spec["drive"] = self._drive
        self._busy = True
        self.changed.emit()
        client = self.app.client
        if strata:  # (45.2г) through AFO's own Strata
            start = partial(client.install_strata_start, spec)
        elif pictures:
            start = partial(client.install_pictures_start, spec)
        else:
            start = partial(client.install, spec)

        def done(result: dict[str, Any]) -> None:
            self._busy = False
            job = result.get("job") or {}
            self._upsert(job)  # its row now has «Пауза» and ✕; the capsule shows how it goes
            self.app.flash(tr("Устанавливаю «{name}» — ход внизу окна и на вкладке «Установки»",
                              name=job.get("name", "")))  # fmt: skip
            self.changed.emit()

        def failed(error: Exception) -> None:
            self._busy = False
            self.changed.emit()
            # (62) a licence that forbids commercial use: asked first, then the same install with the person's word
            if not self.app.asked_licence(error, lambda: self._start({**spec, "licence_ok": True}, pictures=pictures,
                                                                     key=key)):  # fmt: skip
                self.app.show_error(tr("Не начать установку: {error}", error=error))

        self._doing(key, tr("Начинаю установку…"), start, done, failed)

    def startInstall(self, repo: str, quant: str, key: str = "") -> None:
        """An install the wizard asks for (10.2): the drive this sheet would choose; a picture model's by its row."""
        key = key or f"install:{repo}:{quant}"
        if repo.startswith(PICTURES):
            self._start({"id": repo.removeprefix(PICTURES)}, pictures=True, key=key)
        elif repo.startswith(STRATA):
            self._start({"id": repo.removeprefix(STRATA)}, pictures=False, key=key, strata=True)
        else:
            self._start({"repo": repo, "quant": quant}, pictures=False, key=key)

    @Slot(str)
    def installRecommended(self, repo: str) -> None:
        if repo.startswith((PICTURES, STRATA)):
            self.startInstall(repo, "", key="recommended:" + repo)
            return
        model = next((m for m in self._catalog if m["repo"] == repo), None)
        if not model or not model.get("recommended"):
            return
        best = model["recommended"]
        spec = {"repo": repo, "quant": best["quant"]}

        def go() -> None:
            self._start(spec, pictures=False, key="recommended:" + repo)

        # its own best does not fit whole: a smaller one is another model (0.1.16 step 11а)
        if advice := smaller_advice(best, []):
            self._advise(advice, model["name"], best["size"], tr("Всё равно поставить"), go)
        else:
            go()

    @Slot(str)
    def install(self, key: str) -> None:
        """A variant's «Установить» - `key` its variant_key: its quantization, a family's with the family (48.2б)."""
        if self._repo.get("family"):  # a found model that draws (47.7б): beside its own family's set
            chosen = next((v for v in self._repo.get("variants") or [] if variant_key(v) == key), None)
            family, quant = (chosen.get("family") or self._repo["family"], chosen["quant"]) if chosen else (
                self._repo["family"], key)  # fmt: skip
            self._start({"id": family, "repo": self._repo["repo"], "quant": quant}, pictures=True, key="variant:" + key)
        elif self._repo:
            variants = self._repo.get("variants") or []
            chosen = next((v for v in variants if variant_key(v) == key), None)
            advice = smaller_advice(chosen, variants) if chosen else None
            if advice is None:
                self._install_variant(key)
            elif advice["kind"] == "variant":
                self._offer_variant(chosen, advice["better"])
            else:
                self._advise(advice, self._repo["repo"].rsplit("/", 1)[-1], chosen["size"], tr("Всё равно поставить"),
                             lambda: self._install_variant(key))  # fmt: skip

    def _install_variant(self, key: str) -> None:
        spec: dict[str, Any] = {"repo": self._repo["repo"], "quant": key}
        if self._repo.get("projector"):
            spec["projector"] = self._projector
        self._start(spec, pictures=False, key="variant:" + key)

    def _offer_variant(self, chosen: dict[str, Any], better: dict[str, Any]) -> None:
        """A variant that does not fit whole, and the repository's recommended one does (0.1.16 step 11а): which?"""
        if self._unified():  # a Mac's chip (M2.2)
            text = tr("{quant} ({size}) поместится не весь: часть будет считать процессор — в несколько раз "
                      "медленнее. Вариант {better} ({better_size}) поместится на графику чипа целиком — быстро. "
                      "Поставить его?", quant=chosen["quant"], size=gb(chosen["size"]), better=better["quant"],
                      better_size=gb(better["size"]))  # fmt: skip
        else:
            text = tr("{quant} ({size}) поместится не весь: часть ляжет в обычную память — в несколько раз медленнее. "
                      "Вариант {better} ({better_size}) поместится в видеокарту целиком — быстро. Поставить его?",
                      quant=chosen["quant"], size=gb(chosen["size"]), better=better["quant"],
                      better_size=gb(better["size"]))  # fmt: skip

        def decide(choice: bool | None) -> None:
            if choice is None:
                self._install_variant(variant_key(chosen))
            elif choice:
                self._install_variant(variant_key(better))

        self.app._ask(self._not_whole(), text, tr("Поставить {better}", better=better["quant"]), decide,
                      other=tr("Всё равно {quant}", quant=chosen["quant"]))  # fmt: skip

    @Slot(str, str)
    def act(self, job_id: str, action: str) -> None:
        job = next((j for j in self._jobs if j["id"] == job_id), None)
        if job is None:
            return
        if action == "show":
            self.app.showFile(job_file(job))
            return
        if action == "remove":
            own = job.get("own_files", 1)

            def decide(yes: bool) -> None:
                if yes:
                    gone = tr("«{name}» удалена вместе с файлами", name=job["name"])
                    kept = tr("«{name}» убрана из локальных моделей, файл остался на диске", name=job["name"])
                    said = gone if own else kept
                    self._do(job, lambda: self.app.client.install_remove(job["model_id"]), said)

            if not own:  # found on the drives: the file is the person's (15.1)
                text = tr("Её запись уйдёт из настроек движка (прежние останутся копией рядом); файл модели останется "
                          "на диске, где лежал.")  # fmt: skip
            else:
                text = tr(
                    "Её файлы ({size}) удалятся с диска, а запись — из настроек движка (прежние останутся копией "
                    "рядом).",
                    size=gb(job["total_bytes"]),
                )
            self.app._ask(tr("Удалить модель «{name}»?", name=job["name"]), text, tr("Удалить"), decide)
            return
        if action == "forget":
            said = (tr("Убрано из списка вместе с файлами") if job.get("own_files", 1)
                    else tr("Убрано из списка, файл остался на диске"))  # fmt: skip
            self._do(job, lambda: self.app.client.install_forget(job_id), said)
            return
        if action == "now":  # portion 11: the person knows what may be on the card
            said = tr("Пробный запуск «{name}» начат, не дожидаясь видеокарты. Если на ней правда идёт игра, модели "
                      "достанется меньше видеопамяти.", name=job["name"])  # fmt: skip
            self._do(job, lambda: self.app.client.install_act(job_id, action), said)
            return
        self._do(job, lambda: self.app.client.install_act(job_id, action), "")

    def _do(self, job: dict[str, Any], call, said: str) -> None:
        def done(result: dict[str, Any]) -> None:
            if result and result.get("job"):
                self._upsert(result["job"])
            elif result and result.get("forgotten"):
                self._jobs = [j for j in self._jobs if j["id"] != result["forgotten"]]
            if said:
                self.app.flash(said)
            self.changed.emit()
            if job["status"] == "done":
                self.app.load_models()
                self.app.load_studio()  # a picture or video model removed (the Studio's audit, А1)
                self._catalog = []
                self._load_catalog()  # «установлена» there too

        self._doing("job:" + job["id"], tr("Выполняю…"), call, done,
                    lambda e: self.app.show_error(tr("Не вышло: {error}", error=e)))  # fmt: skip

    def _upsert(self, job: dict[str, Any]) -> None:
        if not job.get("id"):
            return
        for i, j in enumerate(self._jobs):
            if j["id"] == job["id"]:
                self._jobs[i] = {**j, **job}
                return
        self._jobs.insert(0, job)

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "install.found":  # the search on the drives
            job = payload.get("job") or {}
            if job.get("status") == "scanning":  # its line alone (Д9.1): the models found come at its end
                self._local = {**self._local, "job": job}
                self.scanChanged.emit()
            else:
                self.loadLocal()
            return
        if kind == "install.changed":
            job = payload.get("job") or {}
            before = next((j["status"] for j in self._jobs if j["id"] == job.get("id")), "")
            self._upsert(job)
            if self._jobs_loading and job.get("id"):
                self._heard[job["id"]] = {**(self._heard.get(job["id"]) or {}), **job}
            if job.get("status") == "done" and before != "done":
                said = tr("Модель «{name}» установлена: {trial}", name=job.get("name"),
                          trial=trial_text(job, unified=self._unified()) or tr("готова"))  # fmt: skip
                self.app.flash(" ".join(s for s in (said, advice_of(job)) if s))
                self.app.load_models()
                self.app.load_studio()  # installed from the empty Studio: it appears there (the Studio's audit, А1)
                self._catalog = []
                self._load_catalog()
            elif job.get("status") == "failed" and before != "failed":  # the hub's words whole in the log (193б)
                log.warning("install of %s failed: %s", job.get("name"), job.get("error"))
                self.app.flash(tr("«{name}»: {error}", name=job.get("name"), error=plain(job.get("error") or "")),
                               error=True)  # fmt: skip
            elif job.get("status") == "added" and before not in ("added", "trialwait"):  # in the config now (34.5)
                if advice := advice_of(job):
                    self.app.flash(tr("«{name}» добавлена. {advice}", name=job.get("name"), advice=advice))
                self.app.load_models()
                self.loadLocal()  # its row says «Добавлена»
            self.changed.emit()
        elif kind == "install.progress":
            if not any(j["id"] == payload.get("id") for j in self._jobs) and not self._jobs_loading:
                self._load_jobs()  # started before this window looked: the list first
            for j in self._jobs:
                if j["id"] == payload.get("id"):
                    done, total = payload["done_bytes"], payload["total_bytes"]
                    j.update(
                        done_bytes=done,
                        total_bytes=total,
                        speed=payload.get("speed", 0),
                        engine_left=payload.get("engine_left", 0),  # the engine from GitHub (after 0.1.16)
                        words=payload.get("words", ""),  # Strata's own on its steps (45.2г)
                        status="downloading",
                        percent=round(100 * done / max(total, 1), 1),
                    )
            self.jobsChanged.emit()  # the installs alone (Д9.1): not the search, the repository, the drives
        elif kind == "install.forgotten":
            self._jobs = [j for j in self._jobs if j["id"] != payload.get("id")]
            if self._jobs_loading and payload.get("id"):
                self._heard[payload["id"]] = None
            self.changed.emit()
