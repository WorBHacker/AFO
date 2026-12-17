"""Installing local models (stage 10.1, D37): a model from Hugging Face into llama-swap, one button for the person.

- What to offer: the curated list (model_catalog.json, Q15) first, a search of all Hugging Face as the wider way.
  Each variant of a model is judged against this computer before anything is downloaded - whether it fits in the
  video memory (fast), goes partly into RAM (slower) or does not fit - from its size and its header's attention
  shape (the file's first bytes over the network); the one recommended is the best that fits the video memory.
- Where: the `model` folder in AFO's own folder by default (2026-10-28, the user's word; common/paths.py
  models_home), or a drive the person picks - `X:\\AFO\\models` (on the Windows drive `%LOCALAPPDATA%\\AFO\\models`;
  LocalChat before 10.4b) -, or a folder of their own; a folder per repository.
- The download: one install at a time, resumable (a cut connection is tried again, and a part left by a stopped hub
  goes on after «Продолжить»), each file kept only when its sha256 matches what Hugging Face publishes.
- The config: a block of its own at the end of llama-swap's `models:` (a copy of the file first, llama-swap must list
  every model again - or the copy comes back), with launch settings from the downloaded file's header: the largest
  context that fits the video memory with an 8-bit KV cache, else llama.cpp's --fit with a timer to unload.
- The trial: the model loads and answers one question (the «Проверить» of 8.1); when it does not start, the
  settings get smaller (half the context, then --fit) and it is tried again; still no start - its block goes, the
  files stay for «Повторить» or removal. A model from the drives is not tried when added: «Пробный запуск» tries
  those added one after another, in the order added (34.5, D57). A trial waits while «Подбор параметров» measures
  and while a chat answers - one model at a time on the graphics card (34.4).
- Removal: the model unloaded, its block out of the config, its files deleted - only what this installer put there.
- Picture models (D55, 29.3): the catalog's `pictures`, each a set of files from several repositories (diffusion
  model, text encoder, VAE), for stable-diffusion.cpp's sd-server. The engine comes with the first one - its pinned
  build for this computer (hub/engines.py), downloaded as part of the install and named in the config's `sd_server`
  macro; the trial is one small picture through llama-swap, and a blank one does not count (hub/visual.py).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import sys
import threading
import time
import uuid
from collections.abc import Awaitable, Callable, Coroutine, Iterable
from pathlib import Path, PurePosixPath
from typing import Any

import httpx

from common import disks, hardware, kept_json, samepath
from common.gguf import REMOVED_TYPES, TYPE_COUNT, GGUFError, model_info, same_vocabulary, tokenizer_info
from common.i18n import N_, decimal, tr
from common.llama_memory import (
    COMPUTE_GIB,
    GIB,
    MAC_RAM_RESERVE_GIB,
    MAC_RESERVE_GIB,
    RAM_RESERVE_GIB,
    RESERVE_BOUNDS,
    RESERVE_GIB,
    card_reserve,
    draft_load,
    estimate,
    kv_bytes,
    moe_load,
    quantized_cache,
    short_now,
)
from common.paths import NAME, engines_home, models_home

from . import cancelling, engines, hf, llama_config, runtimes, store, strata, visual
from .db import utc_now
from .gpu_card import GIVEN_WORDS, TRIAL, GpuCard, Played, Quiet, named
from .model_scan import SPLIT, ollama_names
from .system_status import memory_sample
from .tuning import RELOADING, server_path

log = logging.getLogger("hub.install")

CATALOG = Path(__file__).with_name("model_catalog.json")
MAC = sys.platform == "darwin"
PURPOSES = {"chat": N_("Разговоры"), "code": N_("Код"), "vision": N_("Понимать картинки"), "image": N_("Рисовать"),
            "video": N_("Видео")}  # fmt: skip
SD_MACRO = "sd_server"  # the picture models' sd-server in llama-swap's config (29.3)
# a picture set's own model among its files (the rest: encoders, VAE) - and a video model's other half (48.2)
PICTURE_MAIN = ("model", "diffusion-model", "high-noise-diffusion-model")
SD_CPU_MACRO = "sd_server_cpu"  # the processor's build beside the card's: the ladder's last rung (29.4в)
SHARED = "_shared"  # under `pictures`: a family's encoders and VAE, one copy for all its models (47.3)
# a picture model judged by its sizes (47.4) as stable-diffusion.cpp's auto-fit places it when it starts (master-1053,
# backend_fit.cpp) - before any picture's size is asked, the computing cut into pieces later to fit what is left: the
# card's free memory less its 512 MiB; the model there when it leaves room for computing - 2 GiB, one for all the
# parts, they compute in turn - and for the encoder's largest tensor, staged beside it (~0.5 GiB for Qwen's). 47.9,
# measured: Qwen-Image-2512 Q4_K_M (12.4 GiB) on a 16 GB card did not fit - all in RAM, 37 s a 1024² picture
PICTURE_COMPUTE_GIB = 2.0
PICTURE_STAGING_GIB = 0.5  # when the encoder's own largest tensor is not read (the fix after 0.1.15: it is, mostly)
SD_MARGIN_GIB = 0.5
TIGHT_GIB = 0.5  # less than this left on the card beside a picture model: «впритык» (the fix after 0.1.15)
CONTEXTS = (32768, 16384, 8192, 4096)  # a new model's context: the largest that fits the video memory
FIT_CONTEXT = 8192  # what a variant is judged with before the download
MIN_BITS = 3.5  # below this a quantization loses too much to be recommended
MAX_BITS = 8.6  # above Q8_0 the quality is the same and the model only slower
GOOD_BITS = 4.5  # from about Q4_K_M on a quantization keeps nearly all of the model
SAME_BITS = 7.5  # from about Q8_0 on - the same as the original (41.3)
FIT_BITS = 4.9  # a search's «поместится» (32.5): a model taken as it usually is, about Q4_K_M
FIT_QUANT = "Q4_K_M"  # what the estimate beside each found model is of (41.1)
# a search's sizes (32.5): parameters from - to (0: no bound); "fits" - as much as this computer holds (fits_params)
SIZES = {"small": (0, 4 * 10**9), "medium": (4 * 10**9, 15 * 10**9), "large": (15 * 10**9, 40 * 10**9),
         "huge": (40 * 10**9, 0)}  # fmt: skip
DISK_MARGIN_GIB = 2.0
BUSY_SLACK_GIB = 0.5  # the desktop holding a little more video memory than its share is not worth a word (38.2)
# what a model may not count on of the computer's memory (38.1), the user's to change (38.3): hub.db's settings
RESERVE_SETTING = "install.reserve"
DEFAULT_RESERVE = {"vram_gib": RESERVE_GIB, "ram_gib": RAM_RESERVE_GIB}  # a card of its own memory, or none
MAC_RESERVE = {"vram_gib": MAC_RESERVE_GIB, "ram_gib": MAC_RAM_RESERVE_GIB}  # M2.2: macOS and the programs, in the RAM
# their bounds: RESERVE_BOUNDS (common)
SPLIT_TTL_S = 900  # a model partly in RAM unloads after 15 minutes without requests
# (45.5) llama-swap rereads a Strata model's block only once the Strata running it has ended - its chain takes seconds
STRATA_RELOAD_S = 60.0
# («Стабилизация» portion 7) a trial that meets llama-swap stopping its models («group is shutting down»: it rereads a
# file another writer changed, or swaps one out) asks again this often with the same settings, for this long
TRIAL_RELOAD_RETRY_S = 2.0
TRIAL_RELOAD_S = 60.0
RETRIES_S = (5, 15, 30, 60, 120)  # the waits between tries when the connection breaks
REPO_TTL_S = 3600.0  # an answer of Hugging Face older than this is shown and asked again in the background (35.3)
CLOSED_TTL_S = 60.0  # «closed to this token» believed this long - the person may accept the terms meanwhile
PROGRESS_S = 1.0  # a download's progress goes to the window this often
CARD_WAIT_S = 1.0  # how often a trial waiting for the graphics card looks again (34.4)
GAME_WORDS = N_("ждёт: на видеокарте игра {name}")  # a trial waiting for the quiet while a game is on the card (48.9б5)
# ... or another program's model (after 45.5, the user's word «Ждать, как игру»): its name and what it holds
OTHER_WORDS = N_("ждёт: видеокарту занимает {name} — {gib} ГБ")
# ... or a program that is no game drawing hard now («Стабилизация», portion 11: Telegram was «игра»)
DRAWING_WORDS = N_("ждёт: {name} сейчас нагружает видеокарту")
LEAVING_WAIT_S = 0.05  # how soon the worker looks again past an install a cancel is taking off the queue (ВО25)
LEFT_S = 5.0  # a task of the installer still going this long after its cancel (told again meanwhile, ВО89): left
ENGINE_WAIT_S = 2.0  # how often a model downloaded before the engine looks for it again (39.3)
ENGINE_WAIT = N_("ждёт программу для локальных моделей: она скачивается")
# a draft model guesses ahead for a model at least this many times its size (42.3): a larger one guesses too slowly to
# give anything (Qwen3-8B in Q4_K_M is 6,5 times Qwen3-0.6B in Q8_0)
DRAFT_RATIO = 5
# the draft models AFO downloaded (42.5), hub.db's settings: their file -> {repo, file, sha256, size, waiting - the
# models whose tuning has not measured it yet}
DRAFTS_SETTING = "install.drafts"
LIVE = ("queued", "downloading", "trialwait", "configuring", "trial")
IN_CONFIG = ("done", "added")  # an install whose block llama-swap's config has (34.5: added - not tried yet)
VERDICTS = {
    "gpu": N_("помещается в видеопамять — быстро"),
    "split": N_("часть в ОЗУ — медленнее"),
    "split_moe": N_("часть в ОЗУ — у модели из «экспертов» это замедляет немного"),
    "cpu": N_("без видеокарты — в ОЗУ, медленно"),
    "no": N_("не поместится: не хватает памяти"),
}
# a Mac's chip (M2.2): its graphics and the processor work in the same RAM - no card, and no experts kept apart
MAC_VERDICTS = {
    "gpu": N_("помещается — быстро, на графике чипа"),
    "split": N_("часть на процессоре — медленнее"),
    "split_moe": N_("часть на процессоре — медленнее"),
    "cpu": N_("без графики чипа — на процессоре, медленно"),
    "no": N_("не поместится: не хватает памяти"),
}
# (45.2в) a model of AFO's Strata on this computer (strata.verdict)
STRATA_VERDICTS = {
    "fits": N_("помещается: эксперты модели — в ОЗУ, видеокарта — почти вся"),
    "slower": N_("медленнее: эксперты не помещаются в ОЗУ, Strata читает часть с диска"),
    "no": N_("Strata работает на видеокарте NVIDIA от 8 ГБ"),
}
# a Mac's (M2.3): AFO's Strata is Windows' - its package's Python is python.exe, the engine it fetches CUDA's
STRATA_ON_A_MAC = N_("на Mac — нет: Strata в AFO — для Windows с видеокартой NVIDIA, и её модели — от 32 ГБ памяти")


def strata_words(verdict: str, build: str) -> str:
    """A Strata model's verdict in words; «no» on a Mac's chip says why it is never put in there."""
    return tr(STRATA_ON_A_MAC if verdict == "no" and build == "metal" else STRATA_VERDICTS[verdict])


# a picture or video model's verdict (the fix after 0.1.15): beside it the window says how much goes on the card and
# how much into the computer's memory - picture_place
PICTURE_VERDICTS = {
    "gpu": N_("быстро"),
    "tight": N_("впритык: если другие программы займут чуть больше видеопамяти — медленнее"),
    "split": N_("медленнее: модель не помещается в видеопамять, видеокарта считает её по частям"),
    "cpu": N_("медленно: без видеокарты"),
    "no": N_("не хватит памяти компьютера"),
}
# a Mac's chip (M3.1): the model with its encoders and VAE in the one memory it shares - or not
MAC_PICTURE_VERDICTS = {
    "gpu": N_("помещается — на графике чипа"),
    "tight": N_("впритык: если другие программы займут больше памяти, macOS уйдёт в подкачку — медленнее"),
    "split": N_("часть на процессоре — медленнее"),
    "cpu": N_("без графики чипа — на процессоре, медленно"),
    "no": N_("не поместится: не хватает памяти"),
}
# the video a Mac's chip films (M3.1): Wan2.2-TI2V-5B alone - the catalog's `mac`; every other family, in words
MAC_VIDEO_NO = N_("на Mac — нет: из видео на графике чипа идёт только Wan2.2-TI2V-5B")
MAC_VIDEO_SLOW = N_("медленно — минуты на ролик в 2 секунды")  # (64.8) with the small decoder; M3.1: tens of them
# («Стабилизация» portion 7) a variant in a format AFO's engines do not read (hf.foreign): its verdict "foreign", these
# words, «Установить» refused
FOREIGN_WORDS = {
    "amd": N_("не для этой видеокарты: формат для видеокарт AMD (ROCm), движок AFO его не читает"),
    # (DirectorIssues 193б) said as the engine: «другой движок», not the program's name
    "other": N_("формат для другого движка — движок AFO его не читает"),
    # (portion 9, step 4) what the first file's table of tensors says, read before the download
    "removed": N_("формат весов, который движок больше не читает — AFO эту модель не прочтёт"),
    "unknown": N_("формат весов, которого движок AFO не знает — эту модель он не прочтёт"),
}


class InstallError(Exception):
    """An install cannot be started or go on; the message is for the window."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


class _Deferred(Exception):
    """A senior needed the card (48.9в), or a game was on it (48.9б4): the trial going on was stopped - not failed,
    nothing of it kept."""


def curated() -> list[dict[str, Any]]:
    """The curated list's models (model_catalog.json)."""
    return json.loads(CATALOG.read_text(encoding="utf-8"))["models"]


def drafts() -> list[dict[str, Any]]:
    """The draft models for guessing ahead (model_catalog.json `drafts`, 42.3): {id, repo, file, name,
    architectures - the families of models each is tried for, names - only for model files named so}, in the order
    they are tried."""
    return json.loads(CATALOG.read_text(encoding="utf-8")).get("drafts") or []


def picture_sets() -> list[dict[str, Any]]:
    """The curated picture models (model_catalog.json `pictures`, D55): {id, name, purposes, tier, license, original,
    bases - the models whose quantizations and finetunes its flags and other parts fit (47.2), card - false: a family
    found by search only, not a card among «Рисовать» (47.8), size, files: [{role (sd-server's flag), repo, path}],
    flags, about - what it is, not how fast it is here (the verdict beside it says that), checked - run on a real
    card (29, 47.9, 48.8): its verdict is not «по расчёту» (the fix after 0.1.15)}."""
    return json.loads(CATALOG.read_text(encoding="utf-8")).get("pictures") or []


def set_here(entry: dict[str, Any], computer: dict[str, Any]) -> dict[str, Any]:
    """A picture set with the files it takes on this computer (64.8): on a Mac's chip (`unified` - the machine's plan's,
    or the space's) a file of the catalog's `mac_files` comes in place of the one whose role it stands at -
    Wan2.2-TI2V-5B's small decoder (TAEHV) in place of its VAE; a card's - as the catalog has them."""
    mac = entry.get("mac_files") if computer.get("unified") else None
    return {**entry, "files": [mac.get(f["role"], f) for f in entry["files"]]} if mac else entry


def picture_verdict(entry: dict[str, Any], machine: dict[str, Any]) -> str:
    """How a picture model runs here (hardware.pictures_for): fast | slow - minutes a picture, on the processor or
    an integrated card; a video model (29.8): fast | slow | no - videos here only in the cloud; a Mac's chip (M3.1) -
    only a family the catalog marks `mac` (Wan2.2-TI2V-5B), slowly."""
    if entry.get("kind") == "video":
        if machine.get("unified") and not entry.get("mac"):
            return "no"
        return {"local": "fast", "slow": "slow"}.get(machine.get("video", ""), "no")
    if entry["tier"] == "light":
        return "fast"
    if entry["tier"] == "quality":
        return "fast" if machine.get("quality") else "slow"
    return "fast" if machine.get("pictures") == "main" else "slow"


def _card_left(model: int, space: dict[str, Any], staging: int | None) -> tuple[bool, float]:
    """Whether there is a graphics card, and what of it, GiB, sd.cpp's auto-fit would have left beside a model of
    `model` bytes with its room for computing and the encoder's staged tensor (`staging`, bytes; None -
    PICTURE_STAGING_GIB). The card as auto-fit sees it at its start (the fix after 0.1.15): less what the desktop and
    other programs hold now (`picture_gib`, room()), not the reserve alone."""
    vram = space.get("picture_gib", space["vram_gib"])
    card = bool(space["vram_gib"] or space.get("vram_total_gib"))
    stage = PICTURE_STAGING_GIB if staging is None else staging / GIB
    return card, max(vram - SD_MARGIN_GIB, 0.0) - model / GIB - PICTURE_COMPUTE_GIB - stage


def _chip_fit(model: int, parts: int, space: dict[str, Any], staging: int | None) -> str:
    """picture_fit on a Mac's chip (M3.1): all of it - the model, its parts, the room for computing and the encoder's
    staged tensor - in the one budget (`vram_gib`: the less of Metal's limit and the RAM macOS leaves); past Metal's
    limit on a Mac whose RAM outgrows it - split, the processor computing the rest in the same memory; past the RAM -
    no. What the desktop holds now (`picture_gib`) is not looked at: Metal's room is the process's own."""
    stage = PICTURE_STAGING_GIB if staging is None else staging / GIB
    need = (model + parts) / GIB + PICTURE_COMPUTE_GIB + stage + SD_MARGIN_GIB
    left = space["vram_gib"] - need
    if left >= 0:
        return "tight" if left < TIGHT_GIB else "gpu"
    return "split" if need <= space["vram_gib"] + space["ram_gib"] else "no"


def picture_words(verdict: str, space: dict[str, Any]) -> str:
    """A picture model's verdict in words - a Mac's chip's own (M3.1)."""
    return tr((MAC_PICTURE_VERDICTS if space.get("unified") else PICTURE_VERDICTS)[verdict])


def picture_room(space: dict[str, Any]) -> int:
    """What a picture model may have of the computer's memory, bytes, for «нужно ≈ X, есть ≈ Y»: the RAM; a Mac's
    chip (M3.1) - the one memory: its budget and what is left of the RAM beside it."""
    return int((space["vram_gib"] + space["ram_gib"] if space.get("unified") else space["ram_gib"]) * GIB)


def picture_fit(model: int, parts: int, space: dict[str, Any], staging: int | None = None) -> str:
    """How a picture model of `model` bytes with its encoders and VAE (`parts`) runs here (47.4, 47.9), as sd.cpp's
    auto-fit places them: gpu - the model with its room for computing on the card (the parts on the card's rest or in
    RAM: they run once a picture); tight - the same with less than TIGHT_GIB to spare (the fix after 0.1.15: a little
    more held by another program and it is split); split - the model in RAM, on the card in pieces: slower - and the
    parts with it, an encoder on the card would want room for the model's pieces too; cpu - no graphics card, all in
    RAM; no - not even the RAM holds them all. Whatever the picture's size: the places are chosen before it is asked.
    `staging` - the encoder's largest tensor (Installer._staging). A Mac's chip - _chip_fit (M3.1)."""
    if space.get("unified"):
        return _chip_fit(model, parts, space, staging)
    card, left = _card_left(model, space, staging)
    if card and left >= 0 and parts / GIB <= left + space["ram_gib"]:
        return "tight" if left < TIGHT_GIB else "gpu"
    if (model + parts) / GIB > space["ram_gib"]:
        return "no"
    return "split" if card else "cpu"


def picture_place(model: int, parts: int, space: dict[str, Any], staging: int | None = None) -> dict[str, Any]:
    """Where a picture model and its parts would be here (the fix after 0.1.15: the words said the whole set fits
    the video memory, and only the model goes on the card): picture_fit's verdict, and bytes - `card`, the model when
    it fits there (gpu, tight) and its encoders and VAE beside it when the card's rest holds them; `ram`, the rest in
    the computer's memory (split, cpu: all; no: all it would want)."""
    verdict = picture_fit(model, parts, space, staging)
    card = 0
    if space.get("unified"):  # a Mac's chip (M3.1): one memory - all of it there, or all it would want
        card = model + parts if verdict in ("gpu", "tight", "split") else 0
    elif verdict in ("gpu", "tight"):
        card = model + (parts if parts <= _card_left(model, space, staging)[1] * GIB else 0)
    return {"verdict": verdict, "card": card, "ram": model + parts - card}


def variant_place(files: list[dict[str, Any]], parts: int, space: dict[str, Any],
                  staging: int | None = None) -> dict[str, Any]:  # fmt: skip
    """picture_place of a variant (48.4): one file - the model; a pair's halves - sd.cpp's auto-fit plans the low half
    alone (`model.diffusion_model.`), the high one (`model.high_noise_diffusion_model.`) is the same module's: one on
    the card while it computes - the larger half, the other waiting in RAM with the parts."""
    largest = max(f["size"] for f in files)
    return picture_place(largest, parts + sum(f["size"] for f in files) - largest, space, staging)


def variant_fit(files: list[dict[str, Any]], parts: int, space: dict[str, Any], staging: int | None = None) -> str:
    """variant_place's verdict alone."""
    return variant_place(files, parts, space, staging)["verdict"]


def picture_families(repo: str, bases: list[str], listed: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """The picture sets whose family a found repository's models are (47.2): the sets whose main repository it is, or
    the base model its files are quantized or trained from (hf.bases) - the set's encoders, VAE and flags are then its
    too. Several (48.2): unsloth's LTX-2.3 holds the dev model and the distilled one - one base, two families."""
    listed = picture_sets() if listed is None else listed
    own = [e for e in listed if any(f["repo"] == repo and f["role"] in PICTURE_MAIN for f in e["files"])]
    if own:
        return own
    wanted = {b.lower() for b in bases}
    return [e for e in listed if wanted & {b.lower() for b in e.get("bases") or []}]


def picture_family(repo: str, bases: list[str], listed: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """The first of picture_families: the set a search row names."""
    return next(iter(picture_families(repo, bases, listed)), None)


def family_variants(entry: dict[str, Any], files: dict[str, dict[str, Any]], *,
                    checked: bool = True) -> list[dict[str, Any]]:  # fmt: skip
    """A found repository's variants of a family's model (48.2): its files that `names` says (words the path has and
    has not), one file or a pair of halves (hf.picture_variants; `checked` - its: False looks at no file's name)."""
    names = entry.get("names") or {}
    return hf.picture_variants([{"path": path, **f} for path, f in files.items()], has=names.get("has") or (),
                               lacks=names.get("lacks") or (), checked=checked)  # fmt: skip


def picture_offer(entry: dict[str, Any]) -> dict[str, Any]:
    """A picture model of picture_catalog() as the first-run wizard offers a model (hub/setup.py suggestions): its
    row installs it by `pictures:<id>`."""
    return {"id": entry["id"], "name": entry["name"], "repo": f"pictures:{entry['id']}", "purposes": entry["purposes"],
            "installed": entry["installed"], "recommended": {"quant": "", "size": entry.get("size", 0),
            "verdict": "gpu" if entry["verdict"] == "fast" else "cpu", "words": entry["words"]}}  # fmt: skip


def this_computer() -> dict[str, Any]:
    """What pictures this computer can make (29.2)."""
    return hardware.pictures_here((memory_sample() or {}).get("ram_total_gib") or 0)


def sd_server(text: str, macro: str = SD_MACRO) -> Path | None:
    """The sd-server a config's `sd_server` macro (or `sd_server_cpu`) names, when it is there."""
    value = llama_config.macros(text).get(macro)
    path = Path(value.strip("'\"")) if value else None
    return path if path is not None and path.is_file() else None


# --- this computer against a model ---


def default_reserve(status: dict[str, Any] | None) -> dict[str, float]:
    """What a model may not count on by default (38.1): the desktop's share of a card and Windows' of the RAM; a Mac's
    chip (M2.2) - macOS and the programs, all in the RAM (MAC_RESERVE)."""
    return dict(MAC_RESERVE if ((status or {}).get("gpu") or {}).get("unified") else DEFAULT_RESERVE)


def reserve_saved(conn) -> dict[str, float]:
    """The memory reserves as the user set them (38.3); what is not set is not there - default_reserve() is."""
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (RESERVE_SETTING,)).fetchone()
    saved = json.loads(row["value"]) if row else {}
    return {key: float(saved[key]) for key in DEFAULT_RESERVE
            if isinstance(saved.get(key), int | float) and not isinstance(saved[key], bool)}  # fmt: skip


def reserve_save(conn, vram_gib: Any, ram_gib: Any) -> dict[str, float]:
    """The user's reserves into the settings (38.3); out of bounds - InstallError in words, nothing written."""
    value = {"vram_gib": vram_gib, "ram_gib": ram_gib}
    words = {"vram_gib": N_("запас видеопамяти: от {low:g} до {high:g} ГБ"),
             "ram_gib": N_("запас ОЗУ: от {low:g} до {high:g} ГБ")}  # fmt: skip
    for key, (low, high) in RESERVE_BOUNDS.items():
        number = value[key]
        if isinstance(number, bool) or not isinstance(number, int | float) or not low <= number <= high:
            raise InstallError(tr(words[key], low=low, high=high), 422)
    value = {key: round(float(number), 1) for key, number in value.items()}
    conn.execute("INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET "
                 "value = excluded.value, updated_at = excluded.updated_at",
                 (RESERVE_SETTING, json.dumps(value), utc_now()))  # fmt: skip
    return value


def card_words(other: dict[str, Any] | None) -> str:
    """Why a trial waits for the card, by name (48.9б5; after 45.5): a game on it, a program drawing hard now (portion
    11), or another program's model and what it holds; '' - none."""
    if not other:
        return ""
    if other.get("kind") == "game":
        return tr(GAME_WORDS, name=other.get("name") or "")
    if other.get("kind") == "drawing":
        return tr(DRAWING_WORDS, name=other.get("name") or "")
    return tr(OTHER_WORDS, name=other.get("name") or "", gib=decimal(f"{other.get('gib') or 0:g}"))


def room(status: dict[str, Any] | None, reserve: dict[str, float] | None = None,
         others: float | None = None) -> dict[str, Any]:  # fmt: skip
    """The memory a new local model can have, by the computer itself (38.1): its video memory less the desktop's
    share, its RAM less Windows' own - the user's reserves (38.3) or the defaults. Not what is taken right now:
    another program holding memory (Ollama, a game) is a reason to close it, not to judge that a model does not
    fit. But a picture or video model's (`picture_gib`, the fix after 0.1.15): sd.cpp's auto-fit places it by what
    the card has free when it starts - the video memory less what the desktop and other programs hold (`others`,
    GiB: Installer._others), not less than the reserve; 48.8: the desktop held 1,3 GB, the reserve said 1, and LTX
    judged «быстро» went all into RAM.

    A Mac's chip (M2.2, `unified`): its graphics computes in the RAM - a model may have the less of Metal's limit and
    the RAM macOS and the programs leave (card_reserve); its layers on the processor take the same RAM, so `ram_gib`
    is what is left of it beside the graphics' share; a picture model's is the same share (M3.1)."""
    reserve = reserve or default_reserve(status)
    gpu = (status or {}).get("gpu") or {}
    memory = (status or {}).get("memory") or {}
    loaded = [r.get("model", "") for r in ((status or {}).get("local") or {}).get("running", [])]
    total = (gpu.get("vram_total_mib") or 0) / 1024
    vram = total - card_reserve(status, reserve) if total else 0.0
    ram_total = memory.get("ram_total_gib") or 0.0
    ram = ram_total - reserve["ram_gib"]
    unified = bool(gpu.get("unified"))
    if unified:
        ram -= max(vram, 0.0)  # one memory: what the graphics may hold is the RAM's
    # other programs hold the video memory past the desktop's share, by more than BUSY_SLACK_GIB (38.2): words, not
    # a verdict; while llama-swap holds a model its share is not told from theirs - the window says that one unloads
    busy = short_now({"vram_gb": vram - BUSY_SLACK_GIB}, status) if vram > BUSY_SLACK_GIB and not loaded else ""
    picture = total - max(card_reserve(status, reserve), others or 0.0) if total else 0.0
    if unified:  # M3.1: Metal's room is the process's own - what the desktop holds now is not taken from it
        picture = vram
    return {"gpu": gpu.get("name") or "", "vram_total_gib": round(total, 1), "vram_gib": round(max(vram, 0.0), 1),
            "ram_total_gib": round(ram_total, 1), "ram_gib": round(max(ram, 0.0), 1), "loaded": loaded,
            "busy": busy, "picture_gib": round(max(picture, 0.0), 1), "unified": unified}  # fmt: skip


def _kv_gib(info: dict[str, Any] | None, context: int, cache: str = "q8_0") -> float:
    if not info or not info.get("layers"):
        return context * 0.1 * 2**20 / GIB  # no header: about 0.1 MiB a token, more than most models need
    return kv_bytes(info, context, cache) / GIB


def verdict(size: int, info: dict[str, Any] | None, space: dict[str, Any], *, context: int = FIT_CONTEXT,
            mmproj: int = 0, moe: bool = False) -> str:  # fmt: skip
    """gpu (all in the video memory), split (partly in RAM), cpu (no graphics card: all in RAM), no. A Mac's chip
    (M2.2): no «split_moe» - its experts on the processor would take the same RAM."""
    need = size / GIB + _kv_gib(info, context) + mmproj / GIB
    if space["vram_gib"] and need + COMPUTE_GIB <= space["vram_gib"]:
        return "gpu"
    spill = need + COMPUTE_GIB - space["vram_gib"] if space["vram_gib"] else need
    if spill > space["ram_gib"]:
        return "no"
    if not space["vram_gib"]:
        return "cpu"
    return "split_moe" if moe and not space.get("unified") else "split"


def verdict_words(judged: str, space: dict[str, Any]) -> str:
    """verdict()'s words for this computer: a card of its own memory, or a Mac's chip (M2.2)."""
    return tr((MAC_VERDICTS if space.get("unified") else VERDICTS)[judged])


def fits_params(space: dict[str, Any]) -> int:
    """The most parameters a model of about Q4_K_M (FIT_BITS) may have and still be judged «gpu» here with the context
    a variant is judged with - or, with no graphics card, «cpu» (verdict)."""
    room_gib = space["vram_gib"] - COMPUTE_GIB if space["vram_gib"] else space["ram_gib"]
    return max(int((room_gib - _kv_gib(None, FIT_CONTEXT)) * GIB * 8 / FIT_BITS), 0)


def quality_of(bits: float | None) -> str:
    """How much of the model a variant kept (41.3), for words instead of «bits per weight»: same (about Q8_0 and up),
    near (from about Q4_K_M), less (down to MIN_BITS), worse (below it); '' - its bits are not known."""
    if bits is None:
        return ""
    if bits >= SAME_BITS:
        return "same"
    if bits >= GOOD_BITS:
        return "near"
    return "less" if bits >= MIN_BITS else "worse"


def search_fit(found: dict[str, Any], space: dict[str, Any]) -> dict[str, Any] | None:
    """A repository a search lists, judged against this computer with no more requests (41.1): its count of weights
    as it usually is (about Q4_K_M, FIT_BITS) - an estimate, the open repository judges each variant. None - nobody
    read its count."""
    if not found.get("params"):
        return None
    size = int(found["params"] * FIT_BITS / 8)
    judged = verdict(size, None, space, moe=bool(found.get("moe")))
    return {"gb": round(size / 1e9, 1), "quant": FIT_QUANT, "verdict": judged, "words": verdict_words(judged, space)}


def recommend(found: list[dict[str, Any]], judged: dict[str, str], *, moe: bool = False) -> str | None:
    """The variant to offer: the best that fits the video memory; else the smallest decent one that fits at all.
    A mixture-of-experts model loses little speed with its experts in RAM: rather a 4-bit one partly there than a
    3-bit one in the video memory."""
    usable = [v for v in found if v["quant"] not in hf.SIXTEEN_BITS] or found
    decent = [v for v in usable if v.get("bits") is None or MIN_BITS <= v["bits"] <= MAX_BITS] or usable
    fast = [v for v in decent if judged.get(v["quant"]) == "gpu"]
    if fast:
        best = max(fast, key=lambda v: v["size"])
        if moe and (best.get("bits") or GOOD_BITS) < GOOD_BITS:
            better = [v for v in decent if judged.get(v["quant"]) == "split_moe"
                      and GOOD_BITS <= (v.get("bits") or 0) <= GOOD_BITS + 0.6]  # fmt: skip
            if better:
                return min(better, key=lambda v: v["size"])["quant"]
        return best["quant"]
    slow = [v for v in decent if judged.get(v["quant"]) not in (None, "no")]
    if slow:
        return min(slow, key=lambda v: v["size"])["quant"]
    anyhow = [v for v in usable if judged.get(v["quant"]) not in (None, "no")]
    return min(anyhow, key=lambda v: v["size"])["quant"] if anyhow else None


def extremes(found: list[dict[str, Any]], judged: dict[str, str]) -> dict[str, str | None]:
    """«Быстрее ↔ Качественнее» (10.6): the smallest decent variant that fits the video memory (else the smallest that
    runs at all), and the best one that runs at all, even partly in RAM."""
    usable = [v for v in found if v["quant"] not in hf.SIXTEEN_BITS] or found
    decent = [v for v in usable if v.get("bits") is None or MIN_BITS <= v["bits"] <= MAX_BITS] or usable
    runs = [v for v in decent if judged.get(v["quant"]) not in (None, "no")]
    fast = [v for v in runs if judged.get(v["quant"]) == "gpu"] or runs
    return {"fast": min(fast, key=lambda v: v["size"])["quant"] if fast else None,
            "quality": max(runs, key=lambda v: v["size"])["quant"] if runs else None}  # fmt: skip


def projector(found: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The vision projector to take: an 8-bit one, else the smallest."""
    if not found:
        return None
    return next((p for p in found if p["quant"] == "Q8_0"), None) or found[0]


def launch_plan(info: dict[str, Any], size: int, space: dict[str, Any], *, mmproj: int = 0) -> dict[str, Any]:
    """The new model's launch settings: all of it in the video memory with the largest context that fits (the
    vision projector in RAM if that is what lets it fit), else llama.cpp's --fit and a timer to unload."""
    trained = info.get("context_trained") or CONTEXTS[0]
    contexts = sorted({min(c, trained) for c in CONTEXTS}, reverse=True)
    cache = "q8_0" if quantized_cache(info) else "f16"  # 0.1.12: a head q8_0's blocks do not divide - f16
    for on_gpu in (True, False) if mmproj else (True,):
        for context in contexts:
            need = size / GIB + _kv_gib(info, context, cache) + COMPUTE_GIB + (mmproj / GIB if on_gpu else 0)
            if space["vram_gib"] and need <= space["vram_gib"]:
                return {"context": context, "gpu_layers": "all", "cache_type": cache, "mmproj_on_gpu": on_gpu,
                        "ttl": 0, "where": "gpu"}  # fmt: skip
    return {"context": min(FIT_CONTEXT, trained), "gpu_layers": "auto", "cache_type": cache,
            "mmproj_on_gpu": False, "ttl": SPLIT_TTL_S, "where": "split"}  # fmt: skip


def smaller(plan: dict[str, Any]) -> dict[str, Any] | None:
    """The next try after a model did not start: half the context, then llama.cpp's --fit; None when nothing is
    left to give up."""
    if plan["gpu_layers"] != "auto" and plan["context"] > CONTEXTS[-1]:
        return {**plan, "context": max(plan["context"] // 2, CONTEXTS[-1])}
    if plan["gpu_layers"] != "auto":
        return {**plan, "gpu_layers": "auto", "context": min(plan["context"], FIT_CONTEXT), "ttl": SPLIT_TTL_S,
                "where": "split"}  # fmt: skip
    if plan["context"] > CONTEXTS[-1]:
        return {**plan, "context": max(plan["context"] // 2, CONTEXTS[-1])}
    return None


def models_root(drive: dict[str, Any]) -> Path:
    """Where models go on a drive: `X:\\AFO\\models`; on the Windows drive the user's own app data."""
    if drive.get("system") and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / NAME / "models"
    return Path(drive["root"]) / NAME / "models"


def pick_drive(found: list[dict[str, Any]], size_gib: float) -> dict[str, Any] | None:
    """The fastest drive with room for the files (the list comes fastest first)."""
    return next((d for d in found if d["free_gib"] >= size_gib + DISK_MARGIN_GIB), None)


def repo_name(repo: str) -> str:
    """A repository's model name without the format: "ggml-org/Qwen3-0.6B-GGUF" -> "Qwen3-0.6B"."""
    name = repo.split("/")[-1]
    for suffix in ("-GGUF", "-gguf", "_GGUF", ".GGUF"):
        name = name.removesuffix(suffix)
    return name


def closed_words(repos: list[str], token: bool) -> str:
    """What to do about the repositories Hugging Face keeps closed (the fix after 0.1.16): where the terms are
    accepted, and - with no token yet - where it goes."""
    pages = ", ".join(f"huggingface.co/{r}" for r in repos)
    if token:
        return tr("Hugging Face не даёт скачать {pages}: ваш ключ туда не пускает — примите условия на этой странице, "
                  "войдя тем же аккаунтом, что и ключ", pages=pages)  # fmt: skip
    return tr("Hugging Face не даёт скачать {pages} без согласия с условиями: войдите на huggingface.co, примите "
              "условия на этой странице и вставьте свой ключ Hugging Face (тип Read) в «Настройки → Подключения»",
              pages=pages)  # fmt: skip


def id_base(repo: str, quant: str) -> str:
    return f"{repo_name(repo)}-{quant}"


BLOB = re.compile(r"sha256-[0-9a-f]{64}")  # how Ollama names a model's file


def local_id(name: str) -> str:
    """A model's id in the config from its name in the list (34.2): Ollama's by its own name
    (`hf.co/IlyaGusev/saiga_nemo_12b-GGUF:Q4_K_M` -> `saiga_nemo_12b-gguf-q4_k_m`, `mistral-nemo:latest` ->
    `mistral-nemo`), not by its file - a blob's `sha256-…`."""
    base = name.rsplit("/", 1)[-1].removesuffix(":latest")
    return re.sub(r"[^a-z0-9._-]+", "-", base.lower()).strip("-") or "model"


# --- the rows ---


def _row(row) -> dict[str, Any]:
    out = dict(row)
    for key in ("files", "purposes", "plan", "trial"):
        out[key] = json.loads(out[key] or ("[]" if key in ("files", "purposes") else "{}"))
    out["percent"] = round(100 * out["done_bytes"] / out["total_bytes"], 1) if out["total_bytes"] else 0.0
    return out


def jobs(conn) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM model_installs WHERE status != 'removed' ORDER BY created_at DESC").fetchall()
    return [_row(r) for r in rows]


def job(conn, job_id: str) -> dict[str, Any] | None:
    found = conn.execute("SELECT * FROM model_installs WHERE id = ?", (job_id,)).fetchone()
    return _row(found) if found else None


def _update(conn, job_id: str, **fields: Any) -> None:
    for key in ("files", "purposes", "plan", "trial"):
        if key in fields:
            fields[key] = json.dumps(fields[key], ensure_ascii=False)
    fields["updated_at"] = utc_now()
    names = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE model_installs SET {names} WHERE id = ?", (*fields.values(), job_id))


def _cancelled(conn, job_id: str) -> bool:
    """An install «cancelled» - only while it is not in the config or gone already: whether it was."""
    changed = conn.execute(
        "UPDATE model_installs SET status = 'cancelled', error = '', updated_at = ? WHERE id = ? AND status NOT IN "
        "('done', 'added', 'cancelled', 'removed')",
        (utc_now(), job_id),
    )
    return changed.rowcount == 1


def sound_of(row: dict[str, Any], sets: list[dict[str, Any]]) -> str:
    """What an install's row says of sound (52.4): "on" - a video model with its audio VAE among its files; "add" -
    one installed without, whose family in the catalog has the file now: «Добавить звук»; "" - nothing to say."""
    plan = row.get("plan") or {}
    if plan.get("engine") != "sd" or plan.get("kind") != "video":
        return ""
    if any(f.get("role") == visual.SOUND_ROLE for f in row.get("files") or []):
        return "on"
    family = next((e for e in sets if e["id"] == plan.get("set")), None)
    can = family is not None and any(f["role"] == visual.SOUND_ROLE for f in family["files"])
    return "add" if can and row.get("status") == "done" else ""


def decoder_of(row: dict[str, Any], sets: list[dict[str, Any]]) -> str:
    """What an install's row says of the small decoder (64.8): "on" - a video model of a Mac's chip that has it among
    its files; "add" - one installed before its family in the catalog got it (its frames are turned by a VAE on the
    processor, half an hour a clip): «Снимать быстрее»; "" - nothing to say: a card's model, one that has none."""
    plan = row.get("plan") or {}
    if plan.get("engine") != "sd" or plan.get("kind") != "video" or plan.get("build") != "metal":
        return ""
    if any(f.get("role") == visual.DECODER_ROLE for f in row.get("files") or []):
        return "on"
    family = next((e for e in sets if e["id"] == plan.get("set")), None)
    return "add" if row.get("status") == "done" and _decoder(family) is not None else ""


def _decoder(family: dict[str, Any] | None) -> dict[str, Any] | None:
    """The small decoder a family of the catalog has for a Mac's chip (64.8): {role, repo, path}; None - none."""
    files = ((family or {}).get("mac_files") or {}).values()
    return next((f for f in files if f["role"] == visual.DECODER_ROLE), None)


def block_files(files: list[dict[str, Any]], folder: Path) -> dict[str, str]:
    """A picture model's files as its block names them, sd-server's flag -> the file: all but the engine's - and the
    VAE of a model that has the small decoder beside it (64.8: added to one installed before): the engine turns the
    frames by one of them, and the other would take its memory for nothing."""
    small = any(f["role"] == visual.DECODER_ROLE for f in files)
    return {f["role"]: str(_dest(folder, f)) for f in files
            if f["role"] != "engine" and not (small and f["role"] == "vae")}  # fmt: skip


# («Стабилизация», 2026-11-20: «первый ролик падает, если другие программы заняли часть видеокарты») sd.cpp
# master-1053 keeps a video model's whole DiT on the card and, with ~1.2 GB held by others, has no room left for the
# step itself: every video fails until the engine runs it by blocks. 2 GiB kept free - it runs by blocks from the
# start (live: 3 of 3 on a fresh engine, the same frames)
VIDEO_RESERVE = ["--max-vram", "-2"]
# (M3.4 live, Apple M1 Pro) a video's VAE on a Mac's chip: sd.cpp's Metal has no direct conv3d - Wan2.2-TI2V-5B's
# trial clip turned into frames in 905 s there, in 177 s on the processor; its steps stay on the graphics (13 s).
# (64.8 live, the same Mac) with the small decoder (`--tae`, its convolutions are the frames' own) none of it: a clip
# of 2 s, 832×480, is turned on the graphics in 14 s - by the VAE on the processor in 1918 s -, 194 s whole
MAC_VIDEO_VAE = ["--backend", "vae=cpu"]


def flags_now(plan: dict[str, Any], sets: list[dict[str, Any]], files: Iterable[dict[str, Any]] = ()) -> list[str]:
    """The flags a picture model's block is written with: its family's in the catalog of today and what the install
    added for this computer (`--vae-tiling`); a family the catalog has no more - as it was installed. (52.7 live: a
    block written again - «Добавить звук», «Повторить» - kept the flags of the day of the install, and LTX without
    its later `--flash-attn auto,te=off` filmed one still picture.) A video model's - with room kept on the card for
    the engine's own work (`VIDEO_RESERVE`), unless its flags say how much already; on a Mac's chip (the build
    `metal`) - its VAE on the processor (`MAC_VIDEO_VAE`), unless its flags place the engine's parts already or the
    small decoder is among its `files` (64.8)."""
    was = list(plan.get("flags") or [])
    family = next((e for e in sets if e["id"] == plan.get("set")), None)
    tiles = family is not None and "--vae-tiling" in was and "--vae-tiling" not in family["flags"]
    flags = was if family is None else [*family["flags"], *(["--vae-tiling"] if tiles else [])]
    if plan.get("kind") == "video" and VIDEO_RESERVE[0] not in flags:
        flags = [*flags, *VIDEO_RESERVE]
    small = any(f.get("role") == visual.DECODER_ROLE for f in files)
    if plan.get("kind") == "video" and plan.get("build") == "metal" and not small and MAC_VIDEO_VAE[0] not in flags:
        flags = [*flags, *MAC_VIDEO_VAE]
    return flags


def _pictures_root(folder: Path) -> Path:
    """The «pictures» folder a picture install lies in (its own folder is one or two below it: a set's, a found
    repository's): the family's shared files are beside, in `SHARED`."""
    return next((p for p in (folder, *folder.parents) if p.name == "pictures"), folder.parent)


def installed(conn) -> list[dict[str, Any]]:
    """The models in llama-swap's config by AFO - tried, or added and not tried yet (34.5)."""
    return [_row(r) for r in conn.execute("SELECT * FROM model_installs WHERE status IN ('done', 'added') ORDER BY "
                                          "name")]  # fmt: skip


class Installer:
    """The hub's model installs: Hugging Face asked and cached, one download at a time, the config and the trial."""

    def __init__(self, db, bus, gateway, secrets, *, llama_swap_url: str, status: Callable[[], dict[str, Any] | None],
                 drives: Callable[[], list[dict]] = disks.drives, computer: Path | None = None,
                 answers: Path | None = None):  # fmt: skip
        self._computer_file = computer  # which computer this is, between runs (computer.json, 35.2, D58)
        self._computer = kept_json.read(computer) if computer is not None else {}
        self._db = db
        self._bus = bus
        self._gateway = gateway
        self._secrets = secrets
        self._url = llama_swap_url
        self._status = status
        self._saved: dict[str, float] = {}  # the user's memory reserves (38.3): start() reads them
        self.drives = drives  # the disks a model may go to (common/disks.py; tests give their own)
        # the trial run (the hub's «Проверить», hub/api/model_settings.run_check): set by the server
        self.trial: Callable[[dict[str, Any], Any], Awaitable[dict[str, Any]]] | None = None
        self.on_done: Callable[[str], Any] | None = None  # a model installed or added: its tuning (15.2)
        # its draft model on the disk (42.5): then its tuning, model id and whether it waits for a quiet computer
        self.on_speed_up: Callable[[str, bool], Any] | None = None
        # a draft on its way: {model_id, looking} (0.1.15 step 6: from the first second) | {model_id, name, done,
        # total} | {model_id, error} - each model's own (portion 2, step 6: one `drafting` for the hub made the first
        # one's download write over the second's «Ищу…»); `drafting` - the latest, as older windows read it
        self.draftings: dict[str, dict[str, Any]] = {}
        self.drafting: dict[str, Any] = {}
        self._drafts: dict[str, dict[str, Any]] = {}  # DRAFTS_SETTING
        self._speeding: set[asyncio.Task] = set()
        # 0.1.15 step 6: one «Ускорить» a model at a time (model -> its tuning waits for a quiet computer), one draft's
        # download at a time in the whole hub - a second click downloaded it again into the same file
        self._speedups: dict[str, bool] = {}
        self._draft_lock = asyncio.Lock()
        self._draft_cancel = threading.Event()
        self.on_renamed: Callable[[str, str], Awaitable[None]] | None = None  # a model under a new id (36.1)
        self._naming: asyncio.Task | None = None
        # a trial waits while a local model is asked (48.9а: the card's count - a chat, the editor's completion, an
        # outside client; not a cloud chat) and while the Studio holds the card (its model would be swapped out); it
        # stops tuning (48.9б1: llama-bench runs past llama-swap - two models at once filled the memory); then the card
        # is the trial's to its end; set by the server (34.4, 47.1, stage 48's review)
        self.card = GpuCard()
        # 48.9в: a senior that needs the card stops the trial going on - its question let go (`_asking`); the install
        # is «ждёт пробного запуска» again and waits as background work, for the card still (`_quiet`)
        self._deferring = False
        self._asking: asyncio.Future | None = None
        self._quiet: set[str] = set()
        self._card_said: dict[str, str] = {}  # what a trial waiting for the card said why (48.9б5; after 45.5)
        # 48.9б4: a game on the card while the trial goes on - its answers not taken, no verdict (`_played`, looked at
        # beside it by `_seeing`); put off as by a senior
        self._played: Played | None = None
        self._seeing: asyncio.Task | None = None
        # «Запустить сейчас» («Стабилизация», portion 11): the trials it may start - waiting for a game, a program
        # drawing, another's model or the quiet (`forcible`, in their rows) -, and those it started: they wait for none
        # of these and their answers are taken, to the trial's end (`_forced`)
        self.forcible: set[str] = set()
        self._forced: set[str] = set()
        # a picture install choosing its files and a deletion counting who else names a file (47.3): one at a time
        self._files = asyncio.Lock()
        # the engine on its way (39.3: the scanner, the wizard): an install waits for it, not a 409; set by the server
        self.engine_coming: Callable[[], bool] = lambda: False
        # (stage 95.5) Setup.unfit: the engine running, when this card cannot run it - a start that failed says so
        self.engine_unfit: Callable[[], Awaitable[dict[str, str] | None]] | None = None
        self.machine: Callable[[], dict[str, Any]] = this_computer  # what pictures it can make (tests give their own)
        self._task: asyncio.Task | None = None
        self._cancel: dict[str, threading.Event] = {}
        self._wanted: dict[str, str] = {}  # job -> "paused" | "cancelled", what a stopped download becomes
        self._leaving: set[str] = set()  # installs a cancel is taking away (ВО25): the worker begins none of them
        self._pausing: set[str] = set()  # installs a pause is looking at (ВО91): nor these
        self._clients: dict[str, Any] = {}  # job -> who started it (the trial is recorded as theirs)
        self._repos: dict[str, tuple[float, dict[str, Any]]] = {}
        self._headers: dict[tuple[str, str], dict[str, Any] | None] = {}
        self._types: dict[tuple[str, str, str], set[int]] = {}  # (portion 9) a file's tensor types: repo, commit, path
        # the fix after 0.1.15: an encoder file's largest tensor (None - not read), and what the desktop and other
        # programs held of the video memory when llama-swap last held no model
        self._largest: dict[str, int | None] = {}
        self._others_gib: float | None = None
        # the fix after 0.1.16: (a gated repository, the token's mark) -> (when, whether Hugging Face gives its files)
        self._readable: dict[tuple[str, str], tuple[float, bool]] = {}
        self._answers_file = answers  # what Hugging Face said, between runs (hf_answers.json, 35.3, D58)
        self._answers_new = False  # something to write
        self._answers_lock = asyncio.Lock()
        self._renewing: set[str] = set()  # answers older than REPO_TTL_S on their way in the background
        self._load_answers()
        self._shown: dict[str, tuple[float, int]] = {}  # job -> (when, bytes) of the last progress sent
        self._sending: set[asyncio.Task] = set()  # progress on its way (kept: a task nobody holds may vanish)
        self._progress: dict[str, set[asyncio.Task]] = {}  # job -> its progress on its way to the database
        self.speed: dict[str, float] = {}  # job -> bytes a second
        # the fix after 0.1.16: job -> where the picture engine's archives end, while they come from GitHub - its speed
        # is not Hugging Face's, the time said is theirs
        self._engine_end: dict[str, int] = {}
        self._stopping = False  # the hub is leaving (ВО27): the worker takes no next install

    async def start(self) -> int:
        """Installs a stopped hub left going wait for «Продолжить» (their parts stay on disk); a model from the drives
        whose trial it left waiting or going is «добавлена, не проверена» again (34.5) - it is in the config."""

        def pause(conn) -> int:
            conn.execute("UPDATE model_installs SET status = 'added', updated_at = ? WHERE own_files = 0 AND status IN "
                         "('trialwait', 'trial')", (utc_now(),))  # fmt: skip
            return conn.execute(
                "UPDATE model_installs SET status = 'paused', error = ?, updated_at = ? WHERE status IN "
                "('queued', 'downloading', 'trialwait', 'configuring', 'trial')",
                (tr("хаб перезапускался — загрузка продолжится по кнопке «Продолжить»"), utc_now()),
            ).rowcount

        await self.load_reserve()
        self._drafts = await self._db.acall(lambda conn: _setting(conn, DRAFTS_SETTING))
        left = await self._db.acall(pause)
        self._naming = asyncio.create_task(self.name_ollama_models())  # in the background: llama-swap may not be up
        self._keep(self._quietly(self.unhook_lost_drafts()))  # a draft's file gone while the hub was off (42.5)
        self._keep(self._quietly(self.fit_to_build()))  # a flag the build took away (0.1.12)
        self._keep(self._quietly(self.keep_room()))  # a video model installed before it kept room on the card
        return left

    @property
    def reserve(self) -> dict[str, float]:
        """The memory reserves judged by: the user's (38.3), this computer's defaults for what they did not set - a
        Mac's chip has its own (M2.2)."""
        return {**self._default_reserve(), **self._saved}

    def _default_reserve(self) -> dict[str, float]:
        return default_reserve(self._status() or self._kept_machine())

    async def load_reserve(self) -> None:
        self._saved = await self._db.acall(reserve_saved)

    async def set_reserve(self, vram_gib: Any, ram_gib: Any) -> dict[str, Any]:
        """The user's memory reserves (38.3): saved, then judged by from the next look on."""
        self._saved = await self._db.acall(lambda conn: reserve_save(conn, vram_gib, ram_gib))
        return self.reserve_view()

    def reserve_view(self) -> dict[str, Any]:
        return {**self.reserve, "default": self._default_reserve()}

    async def name_ollama_models(self) -> list[tuple[str, str]]:
        """Models of Ollama's added under the file's name (`sha256-…`; before 34.2, and «Вернуть в llama-swap» brought
        them back so): each gets Ollama's own name - in the config, with a copy of it beside, in its install and in
        all that names it (36.1). [(old id, new id)]; one Ollama does not know keeps what it has."""
        rows = await self._db.acall(lambda conn: [r for r in jobs(conn) if BLOB.fullmatch(r["model_id"])
                                                  and not r["own_files"] and r["status"] not in LIVE])  # fmt: skip
        names = await asyncio.to_thread(ollama_names) if rows else {}

        def file_of(row: dict[str, Any]) -> str:  # as ollama_names() has it
            return os.path.normcase(os.path.normpath(Path(row["folder"]) / row["files"][0]["path"]))

        wanted = [(r, names[file_of(r)]) for r in rows if file_of(r) in names]
        if not wanted:
            return []
        path = llama_config.config_path()
        new_ids: list[tuple[dict[str, Any], str, str]] = []
        async with llama_config.writing():
            text = new = await asyncio.to_thread(config_text)
            for row, name in wanted:
                model_id = llama_config.free_id(new, local_id(name))
                try:
                    if row["model_id"] in llama_config.model_blocks(new):
                        new = llama_config.rename_model(new, row["model_id"], model_id, name)
                except llama_config.ConfigError as exc:
                    log.info("model %s keeps its id: %s", row["model_id"], exc)
                    continue
                new_ids.append((row, model_id, name))
            if new != text:
                backup = await asyncio.to_thread(llama_config.write, path, new)
                ok, problem = await llama_config.reloaded(self._url, list(llama_config.model_blocks(new)))
                if not ok and problem != tr(llama_config.NOT_ANSWERING):
                    await asyncio.to_thread(llama_config.restore, path, backup)
                    log.warning("the models' own names: llama-swap did not take the config (%s)", problem)
                    return []

        def apply(conn) -> None:
            for row, model_id, name in new_ids:
                _update(conn, row["id"], model_id=model_id, name=name)
                store.rename_model_references(conn, f"llama-swap/{row['model_id']}", f"llama-swap/{model_id}")

        await self._db.acall(apply)
        await self._drafts_follow({row["model_id"]: model_id for row, model_id, _name in new_ids})
        for row, model_id, _name in new_ids:
            if self.on_renamed is not None:
                await self.on_renamed(row["model_id"], model_id)
            await self._publish(row["id"])
        await self._sync()
        await self._bus.publish("llama.config", {"renamed": len(new_ids)})
        log.info("models named by Ollama: %s", [model_id for _row, model_id, _name in new_ids])
        return [(row["model_id"], model_id) for row, model_id, _name in new_ids]

    def busy(self) -> bool:
        """The installs have work: their worker goes on (34.4 - «Подбор параметров» waits for it)."""
        return self._task is not None and not self._task.done()

    async def missing(self, model_id: str) -> str:
        """The first file a model's install names that is not on the disk whole, by its name - or "" (48's review,
        finding 8): a pair's high half deleted by hand, sd.cpp only warns and the low one films alone, «готово»."""
        found = next((r for r in await self._db.acall(installed) if r["model_id"] == model_id), None)
        if found is None:
            return ""
        folder = Path(found["folder"])

        def look() -> str:
            for f in found["files"]:
                if f["role"] == "engine":
                    continue
                dest = _place(folder, f)  # ВО28: a name from before the check has no place here - not there
                if dest is None or not _whole(dest, f["size"]):
                    return PurePosixPath(f["path"]).name
            return ""

        return await asyncio.to_thread(look)

    async def mark_lost(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Each install whose block should be in llama-swap's config says whether it is not (34.4: tuning wrote over
        the file, and three models added meanwhile were gone - their rows said «установлена»)."""
        try:
            ids = llama_config.model_blocks(await asyncio.to_thread(config_text))
        except InstallError, llama_config.ConfigError:
            ids = None  # no config to read: nothing to say
        for row in rows:
            row["lost"] = ids is not None and row["status"] in IN_CONFIG and row["model_id"] not in ids
        return rows

    async def stop(self) -> None:
        # said first (ВО27): the worker, done with the install this stop pauses, took the next one from the queue with
        # a «stop» of its own nobody had set - its download began as the hub was leaving, in a thread that is not
        # cancelled; one left in the queue is the next start's (`start`: «Продолжить»)
        self._stopping = True
        await cancelling.ended(self._naming, limit_s=LEFT_S)  # told again until it ends: a lost cancel held the stop
        self._draft_cancel.set()  # a draft's download: its part stays, the next «Ускорить» goes on with it
        await cancelling.ended(*self._speeding, limit_s=LEFT_S)  # (ВО89)
        for event in self._cancel.values():
            event.set()
        for job_id in self._cancel:
            self._wanted.setdefault(job_id, "paused")
        if self._task is not None:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await asyncio.wait_for(self._task, 10.0)

    def token(self) -> str | None:
        return self._secrets.get(hf.TOKEN) or None

    # --- Hugging Face, cached ---

    def _load_answers(self) -> None:
        """hf_answers.json into memory, with how old each answer is; anything odd in it is left out: only a memory - an
        answer that does not say whether Hugging Face hid its sums too (kept before the fix after 0.1.17: they may be
        its asterisks, taken for sums), and a repository's that does not say which variants it does not offer for a
        file's name (kept before ВО28's fix: its variants were made of any name)."""
        kept = kept_json.read(self._answers_file) if self._answers_file is not None else {}
        shift = time.time() - time.monotonic()  # the file's clock against this run's
        with contextlib.suppress(AttributeError, KeyError, TypeError):
            repos = {key: (entry["at"] - shift, entry["found"]) for key, entry in kept.get("repos", {}).items()
                     if "hidden" in entry["found"]
                     and (key.startswith("files:") or "unsafe" in entry["found"])}  # fmt: skip
            headers = {(entry["repo"], entry["path"]): entry["info"] for entry in kept.get("headers", [])}
            self._repos, self._headers = repos, headers

    async def _keep_answers(self) -> None:
        """What Hugging Face said, on the disk: the next start has it at once (35.3, D58)."""
        if self._answers_file is None:
            return
        async with self._answers_lock:
            if not self._answers_new:
                return
            self._answers_new = False
            shift = time.time() - time.monotonic()
            data = {"repos": {key: {"at": when + shift, "found": found} for key, (when, found) in self._repos.items()},
                    "headers": [{"repo": repo, "path": path, "info": info}
                                for (repo, path), info in self._headers.items()]}  # fmt: skip
            with contextlib.suppress(OSError):
                await asyncio.to_thread(kept_json.write, self._answers_file, data)

    def _renew(self, key: str, answer: Coroutine[Any, Any, Any]) -> None:
        """An answer older than REPO_TTL_S was given: Hugging Face's new one comes for the next look (35.3)."""
        if key in self._renewing:
            answer.close()
            return
        self._renewing.add(key)

        async def renew() -> None:
            try:
                await answer
                await self._keep_answers()
            except Exception as exc:  # no network: the old answer stays, the next look tries again
                log.info("Hugging Face's newer answer on %s: %s", key, exc)
            finally:
                self._renewing.discard(key)

        task = asyncio.create_task(renew())
        self._sending.add(task)
        task.add_done_callback(self._sending.discard)

    async def repository(self, repo: str, *, fresh: bool = False) -> dict[str, Any]:
        kept = self._repos.get(repo)
        if kept and not fresh:
            if time.monotonic() - kept[0] >= REPO_TTL_S:
                self._renew(repo, self._ask_repository(repo))
            return kept[1]
        return await self._ask_repository(repo)

    async def _ask_repository(self, repo: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=30.0) as http:
            found = await hf.repository(http, repo, self.token())
        self._repos[repo] = (time.monotonic(), found)
        self._answers_new = True
        return found

    async def header(self, repo: str, path: str) -> dict[str, Any] | None:
        """A model's attention shape from its first bytes; None when it cannot be read (the estimate guesses)."""
        if (repo, path) not in self._headers:
            try:
                self._headers[repo, path] = await asyncio.to_thread(hf.header, repo, path, self.token())
            except (hf.HubError, GGUFError) as exc:
                log.info("no header of %s/%s: %s", repo, path, exc)
                return None  # not kept: the next look tries again
            self._answers_new = True
        return self._headers[repo, path]

    async def drafts_for(self, model_file: Path, kinds: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
        """The catalog's draft models for this model (42.3): DRAFT_RATIO times smaller at least, its vocabulary the
        model's - read from the first bytes of its file on Hugging Face, before any download; with its file as Hugging
        Face has it now (size, sha256, commit). Those made for this one model (44.4: DFlash, EAGLE-3; 44.8: an MTP
        head - the catalog's `kind`, the model's files its `names`) whose kind the build knows (`kinds`:
        llama-server's --spec-type; None - any) - each one, the tuning measures them all; none such - the first of its
        family that fits. [] - none fits; a repository that does not answer is passed over."""
        info = await asyncio.to_thread(model_info, model_file)
        vocabulary: list[dict[str, Any]] = []  # the model's own, read once when a draft needs it
        made: list[dict[str, Any]] = []
        for entry in sorted(drafts(), key=lambda d: (d.get("kind") or "simple") == "simple"):
            entry = {**entry, "kind": entry.get("kind") or "simple"}
            if made and entry["kind"] == "simple":  # those made for it: the family's is not looked at
                break
            if info.get("architecture") not in entry["architectures"]:
                continue
            if kinds is not None and f"draft-{entry['kind']}" not in kinds:
                continue
            if entry.get("names") and not re.search(entry["names"], model_file.name):  # a coder's draft for a coder
                continue
            found = await self._draft_fits(entry, info, model_file, vocabulary)
            if found is not None and entry["kind"] == "simple":
                return [found]
            made += [found] if found is not None else []
        return made

    async def _draft_fits(self, entry: dict[str, Any], info: dict[str, Any], model_file: Path,
                          vocabulary: list[dict[str, Any]]) -> dict[str, Any] | None:  # fmt: skip
        """A catalog's draft with its file as Hugging Face has it now - when it is DRAFT_RATIO times smaller than the
        model and its vocabulary the model's (42.3); None - not."""
        try:
            listed = await self._listed(entry["repo"], sums=True)  # the download checks its sum (_download_draft)
        except hf.HubError as exc:
            log.info("no draft %s: %s", entry["repo"], exc)
            return None
        file = listed["files"].get(entry["file"])
        if file is None or file["size"] * DRAFT_RATIO > info["size_bytes"]:
            return None
        if not vocabulary:
            vocabulary.append(await asyncio.to_thread(tokenizer_info, model_file))
        try:
            theirs = await asyncio.to_thread(hf.tokenizer, entry["repo"], entry["file"], self.token(),
                                             listed["revision"])  # fmt: skip
        except (hf.HubError, GGUFError) as exc:
            log.info("no vocabulary of %s/%s: %s", entry["repo"], entry["file"], exc)
            return None
        if not same_vocabulary(vocabulary[0], theirs):
            return None
        return {**entry, "size": file["size"], "sha256": file["sha256"], "revision": listed["revision"]}

    # --- the draft model guessing ahead (42.5) ---

    def _keep(self, coroutine: Coroutine[Any, Any, Any]) -> asyncio.Task:
        task = asyncio.create_task(coroutine)
        self._speeding.add(task)  # kept: a task nobody holds may vanish
        task.add_done_callback(self._speeding.discard)
        return task

    async def _quietly(self, coroutine: Coroutine[Any, Any, Any]) -> None:
        try:
            await coroutine
        except (InstallError, llama_config.ConfigError, OSError) as exc:
            log.info("drafts: %s", exc)

    def speed_up(self, model_id: str, automatic: bool = False) -> dict[str, Any]:
        """«Ускорить» (42.5), and by itself after an install: the draft model paired with this one onto the disk (once:
        it serves its whole family), then the model's tuning measures guessing ahead with it - at once, or when the
        computer is quiet (`automatic`). In the background; what goes on - `drafting`. Once a model's goes on, another
        call starts nothing (0.1.15 step 6) - the person's over an automatic one makes its tuning go at once."""
        if model_id in self._speedups:
            self._speedups[model_id] = self._speedups[model_id] and automatic
            return self.drafting_state(model_id)
        self._speedups[model_id] = automatic
        self._draft_is(model_id, {"model_id": model_id, "looking": True})
        self._keep(self._speed_up(model_id))
        return self.drafting_state(model_id)

    def drafting_state(self, model_id: str | None = None) -> dict[str, Any]:
        """What the window hears of the drafts on their way: each model's (`draftings`) and the latest (`drafting`, as
        older windows read it); `model_id` - whose it is about."""
        state = {"drafting": dict(self.drafting), "draftings": {m: dict(d) for m, d in self.draftings.items()}}
        return {"model_id": model_id, **state} if model_id else state

    def _draft_is(self, model_id: str, state: dict[str, Any]) -> None:
        """A model's draft on its way is now `state` ({} - nothing on its way); in the loop's thread."""
        if state:
            self.draftings[model_id] = state
        else:
            self.draftings.pop(model_id, None)
        self.drafting = state or next(reversed(self.draftings.values()), {})  # another's still on its way

    async def _say_draft(self, model_id: str, state: dict[str, Any], persist: bool = True) -> None:
        self._draft_is(model_id, state)
        await self._bus.publish("install.draft", self.drafting_state(model_id), persist=persist)

    async def _speed_up(self, model_id: str) -> None:
        try:
            await self._bus.publish("install.draft", self.drafting_state(model_id))
            await self._fetch_draft(model_id, automatic=self._speedups.get(model_id, False))
        except (InstallError, hf.HubError, hf.Cancelled, llama_config.ConfigError, OSError, GGUFError) as exc:
            log.info("no draft model for %s: %s", model_id, exc)
            await self._say_draft(model_id, {"model_id": model_id, "error": str(exc) or tr("загрузка остановлена")})
        finally:
            automatic = self._speedups.pop(model_id, False)
            if self.draftings.get(model_id) == {"model_id": model_id, "looking": True}:  # nothing to download
                await self._say_draft(model_id, {})
        if self.on_speed_up is not None:
            self.on_speed_up(model_id, automatic)

    async def _fetch_draft(self, model_id: str, *, automatic: bool = False) -> None:
        """The catalog's drafts paired with this model on the disk (drafts_for; 44.8: each of those made for it): one
        AFO has is taken again, another waits for the installs' downloads (one at a time) and comes to the fastest
        drive with room, its sha256 checked; the model waits for its tuning to measure it. Nothing without a graphics
        card (a draft only slows the processor down - ngram is measured) or for a model not llama.cpp's. By itself
        (`automatic`: after an install) - nothing for a model not whole on the card (portion 2, step 7: the draft needs
        room there too, and nobody is there to ask, as the window asks since 0.1.15 step 7)."""
        if not self.space().get("vram_gib"):
            return
        text = await asyncio.to_thread(config_text)
        view = llama_config.model_view(text, model_id)
        if not runtimes.drafted(view):  # 45.1: its engine guesses ahead with a draft, its file named
            return
        if automatic and not await asyncio.to_thread(self._whole, text, model_id):
            log.info("no draft by itself for %s: it does not lie on the graphics card whole", model_id)
            return
        build = await asyncio.to_thread(llama_config.server_flags, server_path(text))
        for entry in await self.drafts_for(Path(view["file"]), build["spec_types"] if build else None):  # 44.4
            await self._fetch_one_draft(model_id, entry)

    async def _fetch_one_draft(self, model_id: str, entry: dict[str, Any]) -> None:
        same = (entry["repo"], entry["file"])
        async with self._draft_lock:  # one at a time (0.1.15 step 6): the one before may have brought this one
            dest = next((Path(file) for file, d in self._drafts.items()
                         if (d["repo"], d["file"]) == same and Path(file).is_file()), None)  # fmt: skip
            if dest is None:
                if not hf.safe_path(entry["file"]):  # ВО28: the catalog's own name, looked at as any other
                    raise InstallError(hf.unsafe_words(entry["file"]), 422)
                while self.busy():
                    await asyncio.sleep(ENGINE_WAIT_S)
                found = await asyncio.to_thread(self.drives)
                if MAC and not found:  # no drive letters (M2.4): AFO's own models folder; its room - checked below
                    root = models_home()
                else:
                    drive = pick_drive(found, entry["size"] / GIB)
                    if drive is None:
                        raise InstallError(tr("нет места для черновой модели: нужно {size:.1f} ГБ",
                                              size=entry["size"] / GIB + DISK_MARGIN_GIB), 507)  # fmt: skip
                    root = models_root(drive)
                dest = root / "drafts" / PurePosixPath(entry["file"]).name
                await self._download_draft(model_id, entry, dest)
            record = self._drafts.get(str(dest)) or {key: entry[key] for key in ("repo", "file", "sha256", "size")}
            record["waiting"] = sorted({*record.get("waiting", []), model_id})
            self._drafts[str(dest)] = record
            await self._save_drafts()

    async def _download_draft(self, model_id: str, entry: dict[str, Any], dest: Path) -> None:
        await asyncio.to_thread(dest.parent.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(_check_room, dest.parent, entry["size"])
        coming = {"model_id": model_id, "name": entry["name"], "done": 0, "total": entry["size"]}
        await self._say_draft(model_id, dict(coming))
        loop, shown, ended = asyncio.get_running_loop(), [0.0], [False]

        async def tell(state: dict[str, Any]) -> None:  # in the loop's thread: not after the download's end
            if not ended[0]:
                await self._say_draft(model_id, state, persist=False)

        def report(done: int) -> None:  # in the download's thread; said in the loop's (each model's own: step 6)
            coming["done"] = done
            if time.monotonic() - shown[0] >= PROGRESS_S:
                shown[0] = time.monotonic()
                asyncio.run_coroutine_threadsafe(tell(dict(coming)), loop)

        self._draft_cancel.clear()
        url, progress = hf.file_url(entry["repo"], entry["file"], entry["revision"]), hf.Progress()
        try:
            for attempt in range(len(RETRIES_S) + 1):
                try:
                    await asyncio.to_thread(hf.download, url, dest, size=entry["size"], sha256=entry["sha256"],
                                            token=self.token(), report=report, cancel=self._draft_cancel,
                                            progress=progress)  # fmt: skip
                    break
                except hf.HubError as exc:
                    if exc.status in (403, 404, 429) or attempt == len(RETRIES_S):
                        raise
                    if await asyncio.to_thread(self._draft_cancel.wait, RETRIES_S[attempt]):
                        raise hf.Cancelled() from exc
        finally:
            ended[0] = True  # a word of its progress still on its way to the loop says nothing now
        await self._say_draft(model_id, {})

    async def _save_drafts(self) -> None:
        drafts = json.loads(json.dumps(self._drafts))
        await self._db.acall(lambda conn: _put_setting(conn, DRAFTS_SETTING, drafts))

    async def _drafts_follow(self, renames: dict[str, str]) -> None:
        """(ВО92) The drafts a renamed model waits for, and those it was helped by, under its new id: else its tuning
        found no draft to measure, and the next look at the drafts saw no model of the config wait for one or be
        helped by it - and deleted it from the disk."""
        changed = False
        for record in self._drafts.values():
            for key in ("waiting", "helped"):
                if any(m in renames for m in record.get(key, [])):
                    record[key] = sorted({renames.get(m, m) for m in record[key]})
                    changed = True
        if changed:
            await self._save_drafts()

    async def draft_paths(self, model_id: str, model_file: Path) -> list[Path]:
        """The drafts downloaded for this model whose tuning has not measured them yet (42.5; 44.8: each one) - the
        tuner's `drafts`."""
        return [Path(file) for file, d in self._drafts.items()
                if model_id in d.get("waiting", []) and Path(file).is_file()]  # fmt: skip

    async def tuned(self, model_id: str, result: dict[str, Any]) -> None:
        """A model's tuning ended (42.5): it waits for its draft no more. A draft no model's command uses and none
        waits for gave nothing - it is deleted; a draft's file gone from the disk is taken off each command."""
        self._waits_no_more(model_id)
        await self.prune_drafts()

    def _waits_no_more(self, model_id: str) -> None:
        for record in self._drafts.values():
            if model_id in record.get("waiting", []):
                record["waiting"].remove(model_id)

    async def prune_drafts(self) -> None:
        """Each downloaded draft no model's command uses, none waits for and none it helped is in the config -
        deleted (a file in use stays for the next time); a draft's file gone - off the commands (unhook_lost_drafts).
        Helped (portion 2, step 4: the user's word at 0.1.15 3б - a draft goes only measured to its end without a
        gain): each model whose command used it, remembered - «Снять ускорение» takes it off the command, not off the
        disk; the model removed, it goes. A model that waits is one of the config's too (ВО30: one removed before its
        tuning waited for ever, and its draft stayed on the disk with no button)."""
        try:
            text = await asyncio.to_thread(config_text)
        except InstallError:
            return
        try:
            models = set(llama_config.model_blocks(text))
        except llama_config.ConfigError:  # a config not read: nothing is known to be unused
            return
        users: dict[Path, set[str]] = {}
        for view in _views(text):
            if view.get("spec", {}).get("draft"):
                users.setdefault(Path(view["spec"]["draft"]), set()).add(view["id"])
        for file, record in list(self._drafts.items()):
            record["helped"] = sorted(m for m in {*record.get("helped", []), *users.get(Path(file), ())} if m in models)
            record["waiting"] = sorted(m for m in record.get("waiting", []) if m in models)
            if record["waiting"] or record["helped"]:
                continue
            try:
                await asyncio.to_thread(_delete_draft, Path(file))
            except OSError as exc:  # llama-server still holds it (Windows): the next time
                log.info("the draft %s stays for now: %s", file, exc)
                continue
            del self._drafts[file]
        await self._save_drafts()
        await self._quietly(self.unhook_lost_drafts())

    async def unhook_lost_drafts(self) -> list[str]:
        """Each command whose draft model's file is gone (deleted, an antivirus) without its guessing ahead - llama-swap
        would not start the model with it (the stage's risk, 42.5); under the writers' lock. The models changed."""
        path = llama_config.config_path()
        async with llama_config.writing():
            text = await asyncio.to_thread(config_text)
            new, changed = await asyncio.to_thread(_without_lost_drafts, text)
            if not changed:
                return []
            backup = await asyncio.to_thread(llama_config.write, path, new)
            ok, problem = await llama_config.reloaded(self._url, list(llama_config.model_blocks(new)))
            if not ok and problem != tr(llama_config.NOT_ANSWERING):
                await asyncio.to_thread(llama_config.restore, path, backup)
                raise InstallError(tr("llama-swap не принял правку ({problem}) — конфиг возвращён",
                                      problem=problem), 502)  # fmt: skip
        log.info("draft models gone from the disk: guessing ahead off for %s", changed)
        await self._bus.publish("llama.config", {"changes": {"spec_type": "none"}, "models": changed})
        return changed

    async def fit_to_build(self) -> dict[str, list[str]]:
        """The commands as the config's llama-server takes them (llama_config.match_build), at the hub's start too
        (0.1.12: the person's 0.1.11 kept «--no-mmap», which b11899 had taken away, and the model did not start): under
        the writers' lock, a copy kept; llama-swap does not take it - the copy back. {model: the flags it did not take};
        {} - nothing to change, or no config or build to read."""
        path = llama_config.config_path()
        try:
            text = await asyncio.to_thread(config_text)
            build = await asyncio.to_thread(llama_config.server_flags, server_path(text))
        except (InstallError, llama_config.ConfigError, OSError) as exc:
            log.info("commands not fitted to the build: %s", exc)
            return {}
        if build is None:
            return {}
        async with llama_config.writing():
            text = await asyncio.to_thread(config_text)
            found = llama_config.unknown_flags(text, build)
            new = llama_config.match_build(text, build)
            if new == text:
                return {}
            backup = await asyncio.to_thread(llama_config.write, path, new)
            ok, problem = await llama_config.reloaded(self._url, list(llama_config.model_blocks(new)))
            if not ok and problem != tr(llama_config.NOT_ANSWERING):
                await asyncio.to_thread(llama_config.restore, path, backup)
                raise InstallError(tr("llama-swap не принял правку ({problem}) — конфиг возвращён",
                                      problem=problem), 502)  # fmt: skip
        log.info("commands fitted to the build (copy %s): %s", backup.name, found)
        await self._bus.publish("llama.config", {"fitted": found, "backup": backup.name})
        return found

    async def keep_room(self) -> list[str]:
        """(«Стабилизация», 2026-11-20) an installed video model's block written before its engine kept room on the
        card (`VIDEO_RESERVE`; the user's LTX-2.3) gets it, at the hub's start: under the writers' lock, a copy kept,
        every other line as it was; llama-swap does not take it - the copy back. The models changed; [] - nothing to
        change, or no config."""

        def videos(conn) -> list[str]:
            plans = [(r["model_id"], r.get("plan") or {}) for r in jobs(conn) if r["status"] in IN_CONFIG]
            return [m for m, plan in plans if m and plan.get("engine") == "sd" and plan.get("kind") == "video"]

        ids = await self._db.acall(videos)
        if not ids:
            return []
        path = llama_config.config_path()
        async with llama_config.writing():
            new = text = await asyncio.to_thread(config_text)
            changed = []
            for model_id in ids:
                if model_id not in llama_config.model_blocks(new):
                    continue
                try:
                    kept = llama_config.with_flags(new, model_id, VIDEO_RESERVE)
                except llama_config.ConfigError as exc:  # a one-line `cmd:` - not edited
                    log.info("no room kept for %s: %s", model_id, exc)
                    continue
                if kept != new:
                    new, changed = kept, [*changed, model_id]
            if new == text:
                return []
            backup = await asyncio.to_thread(llama_config.write, path, new)
            ok, problem = await llama_config.reloaded(self._url, list(llama_config.model_blocks(new)))
            if not ok and problem != tr(llama_config.NOT_ANSWERING):
                await asyncio.to_thread(llama_config.restore, path, backup)
                raise InstallError(tr("llama-swap не принял правку ({problem}) — конфиг возвращён",
                                      problem=problem), 502)  # fmt: skip
        log.info("room kept on the card for %s (copy %s)", changed, backup.name)
        await self._bus.publish("llama.config", {"room": changed, "backup": backup.name})
        return changed

    def space(self) -> dict[str, Any]:
        status = self._status() or self._kept_machine()
        return room(status, self.reserve, self._others(status))

    def _whole(self, text: str, model_id: str) -> bool:
        """Whether the model as the config launches it lies on the graphics card whole - the estimate the window's line
        under the presets says it by (0.1.15: «Поместится в видеокарту целиком», experts in RAM too), the person's
        reserve kept; the card or the model's file not known - as if it did (blocking: in a thread)."""
        status = self._status() or self._kept_machine()
        total = ((status or {}).get("gpu") or {}).get("vram_total_mib")
        found = _estimated(text, model_id, total, self.card_reserve(status))
        return found is None or found["verdict"] in ("fits", "unknown")

    def card_reserve(self, status: dict[str, Any] | None = None) -> float:
        """What of the card's memory a model may not count on, by the person's reserves (38.3) - on a Mac's chip the
        RAM's too (M2.2, card_reserve): the window's estimate of a launch judges by it."""
        return card_reserve(status or self._status() or self._kept_machine(), self.reserve)

    def _others(self, status: dict[str, Any] | None) -> float | None:
        """What the desktop and other programs hold of the video memory (the fix after 0.1.15), GiB: measured while
        llama-swap holds no model - its own would be counted with theirs, and it lets them go for a picture model -
        and kept for when it does; None - not measured yet."""
        used = ((status or {}).get("gpu") or {}).get("vram_used_mib")
        if used is not None and not ((status or {}).get("local") or {}).get("running"):
            self._others_gib = used / 1024
        return self._others_gib

    async def _staging(self, parts: list[dict[str, Any]]) -> int | None:
        """The largest tensor of a picture model's encoders, bytes (the fix after 0.1.15): sd.cpp stages it on the card
        beside the model - read from each file's header on Hugging Face once for the hub's life; None - none read
        (picture_fit takes PICTURE_STAGING_GIB)."""
        found = []
        for f in parts:
            if f["role"] in (*PICTURE_MAIN, "vae", visual.DECODER_ROLE):
                continue
            key = f"{f['repo']}/{f['path']}@{f.get('revision') or 'main'}"
            if key not in self._largest:
                try:
                    self._largest[key] = await asyncio.to_thread(hf.largest_tensor, f["repo"], f["path"], self.token(),
                                                                 f.get("revision") or "main") or None  # fmt: skip
                except hf.HubError, ValueError, KeyError, TypeError, IndexError:
                    self._largest[key] = None  # not a header AFO reads: the usual half a gigabyte
            if self._largest[key]:
                found.append(self._largest[key])
        return max(found) if found else None

    def _kept_machine(self) -> dict[str, Any] | None:
        """computer.json as a sample (35.2): a hub just started, before its first look at the machine - judged as
        by a sample, room() counts only what the computer has (38.1)."""
        kept = self._computer
        if not kept.get("ram_total_gib") and not kept.get("vram_total_gib"):
            return None
        gpu = {"name": kept.get("gpu") or "", "vram_total_mib": (kept.get("vram_total_gib") or 0) * 1024,
               "unified": bool(kept.get("unified"))}  # fmt: skip
        return {"gpu": gpu, "memory": {"ram_total_gib": kept.get("ram_total_gib") or 0.0}}

    async def memory_now(self, provider: str, model_id: str) -> str:
        """Words for a local model starting to load when other programs hold the memory it needs (38.2), by the last
        sample; '' when enough is free - or when it cannot be told: no sample, the model or one of llama-swap's
        loaded ones not estimated (not llama.cpp's, its file not read), the model already among them."""
        status = self._status()
        if provider != "llama-swap" or not status:
            return ""
        running = [r.get("model", "") for r in ((status.get("local") or {}).get("running") or [])]
        if model_id in running:
            return ""
        total = (status.get("gpu") or {}).get("vram_total_mib")
        # read under the writers' lock: Windows refuses a write's os.replace while the file is open for reading -
        # and while the config is being changed, nothing is said rather than a read in its way
        lock = llama_config.writing()
        if lock.locked():
            return ""
        try:
            async with lock:
                text = await asyncio.to_thread(config_text)
        except InstallError:
            return ""

        def judged() -> tuple[dict[str, Any] | None, list[dict[str, Any] | None]]:
            return _estimated(text, model_id, total), [_estimated(text, other, total) for other in running]

        need, held = await asyncio.to_thread(judged)
        if need is None or any(h is None for h in held):
            return ""
        own = {"vram_gb": sum(h["vram_gb"] for h in held), "ram_gb": sum(h["ram_gb"] for h in held)}
        return short_now(need, status, own)

    def note_machine(self, machine: dict[str, Any]) -> None:
        """The card and the memory as sampled: into computer.json when they are others than it says (35.2, D58) -
        what changes by the minute is not kept."""
        space = room(machine)
        known = {key: space[key] for key in ("gpu", "vram_total_gib", "ram_total_gib")}
        if space["unified"]:  # a Mac's chip (M2.2): its «card» is Metal's limit, in the RAM
            known["unified"] = True
        if self._computer_file is None or not (known["vram_total_gib"] or known["ram_total_gib"]):
            return  # nothing sampled: what is known stays
        if {key: self._computer.get(key) for key in known} != known:
            self._computer = {**known, "at": utc_now()}
            with contextlib.suppress(OSError):
                kept_json.write(self._computer_file, self._computer)

    async def details(self, repo: str, entry: dict[str, Any] | None = None) -> dict[str, Any]:
        """A repository as the window shows it: each variant judged against this computer, the one recommended,
        the vision projector, the drives."""
        found = await self.repository(repo)
        variants = found["variants"]
        if not variants:
            raise InstallError(tr("в этом репозитории нет файлов GGUF для llama.cpp"), 404)
        info = await self.header(repo, variants[0]["files"][0]["path"])
        lens = projector(found["projectors"])
        space = self.space()
        moe = bool((entry or {}).get("moe")) or bool(found.get("moe"))  # its architecture, tags or name (41.1)
        judged = {v["quant"]: verdict(v["size"], info, space, mmproj=lens["size"] if lens else 0, moe=moe)
                  for v in variants}  # fmt: skip
        odd = {v["quant"]: hf.foreign_files(v["files"]) for v in variants}  # (portion 7) not offered, not recommended
        readable = [v for v in variants if not odd[v["quant"]]]
        best = recommend(readable, judged, moe=moe)
        ends = extremes(readable, judged)
        judged |= {quant: "foreign" for quant, kind in odd.items() if kind}
        shown = [{**v, "verdict": judged[v["quant"]],
                  "words": tr(FOREIGN_WORDS[odd[v["quant"]]]) if odd[v["quant"]] else
                  verdict_words(judged[v["quant"]], space),
                  "quality": quality_of(v.get("bits")),
                  "gb": round(v["size"] / 1e9, 1), "recommended": v["quant"] == best,
                  "pick": "fast" if v["quant"] == ends["fast"] and ends["fast"] != best else
                  "quality" if v["quant"] == ends["quality"] and ends["quality"] != best else ""}
                 for v in variants]  # fmt: skip
        await self._keep_answers()
        return {**found, "variants": shown, "recommended": best, "projector": lens, "space": space,
                "header": info, "moe": moe, "drives": await asyncio.to_thread(self.drives)}  # fmt: skip

    async def catalog(self) -> list[dict[str, Any]]:
        """The curated list, each with the variant recommended for this computer (or why it cannot say)."""

        async def one(entry: dict[str, Any]) -> dict[str, Any]:
            shown = {**entry, "purpose_words": [tr(PURPOSES[p]) for p in entry["purposes"]]}
            try:
                found = await self.details(entry["repo"], entry)
            except (hf.HubError, InstallError) as exc:
                return {**shown, "error": str(exc)}
            best = next((v for v in found["variants"] if v["recommended"]), None)
            smallest = min(found["variants"], key=lambda v: v["size"])  # when none fits: how far it is
            # (63.4б) what the licence lets one do, as of a found model: the card says «не для работы» before a click
            return {**shown, "license": found["license"], "license_kind": hf.license_kind(found["license"]),
                    "gated": found["gated"], "page": found["page"],
                    "recommended": best, "smallest": smallest, "sizes_gb": [v["gb"] for v in found["variants"]],
                    "vision": bool(found["projector"])}  # fmt: skip

        listed = await asyncio.gather(*(one(e) for e in curated()))
        mine = {(r["repo"], r["quant"]): r for r in await self._db.acall(installed)}
        for item in listed:
            best = item.get("recommended")
            item["installed"] = [r["model_id"] for (repo, _q), r in mine.items() if repo == item["repo"]]
            if best:
                item["installed_recommended"] = (item["repo"], best["quant"]) in mine
        return listed

    async def search(self, query: str, *, task: str = "", size: str = "", sort: str = "downloads",
                     plain: bool = False, **more: str) -> list[dict[str, Any]]:  # fmt: skip
        """Hugging Face at large (32.5): the words, what for (hf.TASKS), how big (SIZES, or "fits": what this computer
        holds), in what order (hf.SORTS), and `plain` - none whose refusals were taken out; `more` (41.2): language,
        author, build, licence (hf.search). Each found says whether it fits this computer (41.1); a model that draws
        or films - which picture set of AFO's it is (`picture`, its main repository), or none: AFO cannot put it
        together itself; and (47.2) whose family it is (`family`: the set by its repository or by the base model the
        files are made of - the other parts, encoders and VAE, are the set's)."""
        fewest, most = (0, fits_params(self.space())) if size == "fits" else SIZES.get(size, (0, 0))
        if size == "fits" and not most:
            return []  # nothing fits here
        async with httpx.AsyncClient(timeout=30.0) as http:
            found = await hf.search(http, query, token=self.token(), task=task, fewest=fewest, most=most, sort=sort,
                                    plain=plain, **more)  # fmt: skip
        space = self.space()
        listed = picture_sets()
        sets = {f["repo"]: entry["id"] for entry in listed for f in entry["files"] if f["role"] in PICTURE_MAIN}
        out = []
        for each in found:
            picture = sets.get(each["repo"], "")
            family = (picture_family(each["repo"], each["bases"], listed) or {}).get("id", "")
            drawn = bool(family) or task in hf.PICTURE_TASKS or each.get("pipeline") in hf.PICTURE_PIPELINES
            out.append({**each, "picture": picture, "family": family, "drawn": drawn,
                        "fit": None if drawn else search_fit(each, space)})  # fmt: skip
        await self._picture_fits(out, listed, space)
        return out

    async def _picture_fits(self, out: list[dict[str, Any]], listed: list[dict[str, Any]],
                            space: dict[str, Any]) -> None:  # fmt: skip
        """Beside each found model of a known family (47.7а): what it would take here - the model as it is usually taken
        (FIT_QUANT, by its parameter count) with the family's encoders and VAE (`parts`, bytes), placed as sd.cpp places
        them (picture_place: on the card, in the computer's memory), what of it the disk lacks (`download`: the parts
        already there for another model are not downloaded again, 47.3), and whether the family was run here for real
        (`checked`, the catalog's); a family whose parts Hugging Face did not list - none."""
        sets = {e["id"]: e for e in listed}
        wanted = list(dict.fromkeys(o["family"] for o in out if o["family"] and o.get("params")))
        named = await self._db.acall(_named) if wanted else []

        async def parts(entry: dict[str, Any]) -> tuple[int, int, int | None] | None:
            try:
                files = await self.picture_files(
                    {**entry, "files": [f for f in set_here(entry, space)["files"]
                                        if f["role"] not in PICTURE_MAIN]})  # fmt: skip
            except hf.HubError, InstallError:
                return None
            await asyncio.to_thread(_share, files, named, models_home() / "pictures" / SHARED)
            return (sum(f["size"] for f in files), sum(f["size"] for f in files if not f["done"]),
                    await self._staging(files))  # fmt: skip

        sizes = dict(zip(wanted, await asyncio.gather(*(parts(sets[f]) for f in wanted)), strict=True))
        for o in out:
            found = sizes.get(o["family"])
            if found is None or not o.get("params"):
                continue
            (rest, coming, staging), model = found, int(o["params"] * FIT_BITS / 8)
            place = picture_place(model, rest, space, staging)
            words = picture_words(place["verdict"], space)
            if space.get("unified") and sets[o["family"]].get("kind") == "video" and not sets[o["family"]].get("mac"):
                place = {"verdict": "no", "card": 0, "ram": 0}  # a Mac's chip (M3.1): not this video family at all
                words = tr(MAC_VIDEO_NO)
            o["fit"] = {"gb": round((model + rest) / 1e9, 1), "quant": FIT_QUANT, **place, "words": words,
                        "parts": rest, "download": model + coming, "room": picture_room(space),
                        "unified": bool(space.get("unified")),
                        "checked": bool(sets[o["family"]].get("checked"))}  # fmt: skip
        if wanted:
            await self._keep_answers()

    # --- picture models (29.3) ---

    async def _listed(self, repo: str, *, sums: bool = False) -> dict[str, Any]:
        """A repository's files as Hugging Face listed them (hf.files), kept; `sums` - their sha256 count: an answer
        that hid them (given before the token came, the fix after 0.1.17) is asked again."""
        key = f"files:{repo}"
        kept = self._repos.get(key)
        if kept and not (sums and kept[1].get("hidden", True)):
            if time.monotonic() - kept[0] >= REPO_TTL_S:
                self._renew(key, self._ask_files(repo))
            return kept[1]
        return await self._ask_files(repo)

    async def _ask_files(self, repo: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=30.0) as http:
            found = await hf.files(http, repo, self.token())
        self._repos[f"files:{repo}"] = (time.monotonic(), found)
        self._answers_new = True
        return found

    async def picture_files(self, entry: dict[str, Any], *, sums: bool = False) -> list[dict[str, Any]]:
        """A picture model's files as Hugging Face has them now: each with its repository, commit, size, sha256
        (`sums` - known where Hugging Face lets this token see them: _listed). The catalog's names are looked at as any
        other (hf.safe_path, ВО28): a shared part's place is made of its name (_share)."""
        if odd := next((f["path"] for f in entry["files"] if not hf.safe_path(f["path"])), None):
            raise InstallError(hf.unsafe_words(odd), 422)
        repos = dict.fromkeys(f["repo"] for f in entry["files"])
        found = {repo: await self._listed(repo, sums=sums) for repo in repos}
        out = []
        for f in entry["files"]:
            listed = found[f["repo"]]["files"].get(f["path"])
            if listed is None:
                raise InstallError(tr("в {repo} нет файла {path}", repo=f["repo"], path=f["path"]), 404)
            out.append({"path": f["path"], "repo": f["repo"], "revision": found[f["repo"]]["revision"], "done": False,
                        "size": listed["size"], "sha256": listed["sha256"], "role": f["role"]})  # fmt: skip
        return out

    async def closed_of(self, found: dict[str, Any], *, fresh: bool = False) -> dict[str, Any]:
        """(«Стабилизация» portion 7) A chat model's repository closed to this token, said before «Установить» as a
        picture model's part is (the fix after 0.1.16) - it was said only by the install's refusal: {closed,
        closed_words}. `fresh` - «Проверить снова»: asked again."""
        if not found.get("gated") or not found.get("variants"):
            return {"closed": [], "closed_words": ""}
        mine = {"repo": found["repo"], "path": found["variants"][0]["files"][0]["path"], "revision": found["revision"]}
        closed = await self._closed([mine], fresh=fresh)
        return {"closed": closed, "closed_words": closed_words(closed, bool(self.token())) if closed else ""}

    async def _closed(self, files: list[dict[str, Any]], *, fresh: bool = False) -> list[str]:
        """The repositories of these files Hugging Face keeps closed to this token - or to no token (the fix after
        0.1.16: LTX-2.5's encoder lies in a gated repository; the install stopped on it after the engine and the
        model). Only a gated one is asked (its info says so), by its first file's first byte. A «closed» is kept
        CLOSED_TTL_S, an «open» - REPO_TTL_S, each for its token; `fresh` - an install about to start: asked again."""
        token = self.token()
        mark = hashlib.sha256((token or "").encode()).hexdigest()[:16]  # not the token itself, kept in memory
        out = []
        for repo in dict.fromkeys(f["repo"] for f in files if f.get("repo")):
            if not (await self._listed(repo)).get("gated"):
                continue
            kept = self._readable.get((repo, mark))
            if kept and (kept[1] or not fresh) and time.monotonic() - kept[0] < (REPO_TTL_S if kept[1] else
                                                                                 CLOSED_TTL_S):  # fmt: skip
                readable = kept[1]
            else:
                first = next(f for f in files if f.get("repo") == repo)
                async with httpx.AsyncClient(timeout=30.0) as http:
                    readable = await hf.readable(http, repo, first["path"], token, first.get("revision") or "main")
                self._readable[(repo, mark)] = (time.monotonic(), readable)
            if not readable:
                out.append(repo)
        return out

    async def picture_catalog(self) -> list[dict[str, Any]]:
        """The curated picture models, each with its size and how it runs here."""
        machine = await asyncio.to_thread(self.machine)
        mine = {r["plan"].get("set"): r for r in await self._db.acall(installed) if not r["plan"].get("found")}
        listed = []
        for entry in (e for e in picture_sets() if e.get("card", True)):  # a family found by search only: no card
            verdict = picture_verdict(entry, machine)
            words = {"fast": tr("быстро"), "slow": tr("медленно — минуты на картинку"),
                     "no": tr("видео на этом компьютере — только в облаке")}  # fmt: skip
            if entry.get("kind") == "video" and verdict == "slow":
                slow = MAC_VIDEO_SLOW if machine.get("unified") else N_("медленно — минуты на секунду видео")
                words["slow"] = tr(slow)
            if machine.get("unified") and entry.get("kind") == "video":  # a Mac's chip (M3.1): its own words
                ram = decimal(f"{hardware.VIDEO_RAM_GIB:g}")
                small = tr("видео на этом Mac — нет: нужно от {ram} ГБ памяти", ram=ram)
                words["no"] = small if entry.get("mac") else tr(MAC_VIDEO_NO)
            shown = {**entry, "kind": entry.get("kind", "image"), "verdict": verdict, "words": words[verdict],
                     "license_kind": hf.license_kind(entry["license"]),  # (63.4б) as a chat model's card says it
                     "purpose_words": [tr(PURPOSES[p]) for p in entry["purposes"]],
                     "recommended": entry["tier"] == ("main" if machine.get("pictures") == "main" else "light"),
                     "installed": [mine[entry["id"]]["model_id"]] if entry["id"] in mine else []}  # fmt: skip
            try:
                size = sum(f["size"] for f in await self.picture_files(set_here(entry, machine)))
                shown.update(size=size, gb=round(size / 1e9, 1))
            except (hf.HubError, InstallError) as exc:
                shown["error"] = str(exc)
            listed.append(shown)
        await self._keep_answers()
        return listed

    async def picture_details(self, repo: str, *, fresh: bool = False) -> dict[str, Any]:
        """A found model that draws (47.5): its family's set (picture_family), its variants - each judged here with the
        set's encoders and VAE (picture_fit), with them (`with_parts`) and with what is not on the disk yet
        (`coming`, 47.3) - the one recommended, the parts and whether each is here, whether the engine comes too.
        `fresh` («Проверить снова», portion 7): whether a part is closed - asked again, not believed for a minute."""
        found = await self._listed(repo)
        families = picture_families(repo, found.get("bases") or [])
        if not families:
            raise InstallError(tr("AFO пока не умеет ставить {repo} сам: семейства этой модели нет в его списке",
                                  repo=repo), 404)  # fmt: skip
        named = await self._db.acall(_named)
        space, params = self.space(), found.get("params") or 0
        shown: list[dict[str, Any]] = []
        parts_of: dict[str, list[dict[str, Any]]] = {}
        for entry in families:  # 48.2: each family's model of the repository, with that family's parts
            variants = family_variants(entry, found["files"])
            refused = bool(space.get("unified") and entry.get("kind") == "video" and not entry.get("mac"))  # M3.1
            if not variants:
                continue
            listed = await self.picture_files(set_here(entry, space))
            parts = parts_of[entry["id"]] = [f for f in listed if f["role"] not in PICTURE_MAIN]
            await asyncio.to_thread(_share, parts, named, models_home() / "pictures" / SHARED)
            with_parts, coming = sum(p["size"] for p in parts), sum(p["size"] for p in parts if not p["done"])
            staging = await self._staging(parts)  # the encoder's largest tensor, from its header (the fix after 0.1.15)
            for v in variants:  # a pair's halves - each the parameters Hugging Face counted in one
                bits = round(v["size"] / len(v["files"]) * 8 / params, 1) if params else None
                place = variant_place(v["files"], with_parts, space, staging)  # on the card, in RAM
                odd = hf.foreign_files(v["files"])  # (portion 7) a format sd.cpp does not read: not where, but that
                if odd:
                    place = {**place, "verdict": "foreign"}
                elif refused:  # a Mac's chip (M3.1): not this video family, whatever it would take
                    place = {"verdict": "no", "card": 0, "ram": 0}
                words = tr(FOREIGN_WORDS[odd]) if odd else tr(MAC_VIDEO_NO) if refused else picture_words(
                    place["verdict"], space)  # fmt: skip
                shown.append({"family": entry["id"], "name": entry["name"], "quant": v["quant"], "size": v["size"],
                              "gb": round(v["size"] / 1e9, 1), "bits": bits, "quality": quality_of(bits), **place,
                              "words": words, "with_parts": v["size"] + with_parts,
                              "coming": v["size"] + coming, "modes": entry.get("modes") or ["text"],
                              "room": picture_room(space), "unified": bool(space.get("unified")),
                              "checked": bool(entry.get("checked")),
                              "files": [{k: f[k] for k in ("path", "role", "size")} for f in v["files"]]})  # fmt: skip
        if not shown:
            raise InstallError(tr("в {repo} нет файлов модели GGUF", repo=repo), 404)
        # a part in a repository closed to this token (the fix after 0.1.16) - said before «Установить»
        mine = {"repo": repo, "path": shown[0]["files"][0]["path"], "revision": found["revision"]}
        closed = await self._closed([mine, *(p for parts in parts_of.values() for p in parts)], fresh=fresh)
        fast = [v for v in shown if v["verdict"] == "gpu" and (
            v["bits"] <= MAX_BITS if v["bits"] is not None else v["quant"] not in hf.SIXTEEN_BITS)]  # fmt: skip
        runs = [v for v in shown if v["verdict"] not in ("no", "foreign")]  # (portion 7) nor one sd.cpp cannot read
        best = max(fast, key=lambda v: v["size"]) if fast else min(runs, key=lambda v: v["size"], default=None)
        for v in shown:
            v["recommended"] = v is best  # as a chat model's variants say it
        try:
            engine = sd_server(await asyncio.to_thread(config_text)) is None
        except InstallError:
            engine = True
        await self._keep_answers()
        entry = next(e for e in families if e["id"] == (best or shown[0])["family"])  # the recommended one's family
        licence = found["license"] or entry["license"]  # none on its page (leejet's FLUX.3 klein): the family's (47.9)
        return {"repo": repo, "family": entry["id"], "name": entry["name"], "kind": entry.get("kind", "image"),
                "modes": entry.get("modes") or ["text"],  # how a video family films (48.5) - the window says it
                "families": [{"id": e["id"], "name": e["name"]} for e in families if e["id"] in parts_of],
                "size": entry["size"], "license": licence, "license_kind": hf.license_kind(licence),
                "gated": found["gated"], "page": found["page"], "variants": shown,
                "recommended": best["quant"] if best else "", "engine": engine,
                "closed": closed, "closed_words": closed_words(closed, bool(self.token())) if closed else "",
                "parts": [{"role": p["role"], "repo": p["repo"], "path": p["path"], "size": p["size"],
                           "have": p["done"]} for p in parts_of[entry["id"]]]}  # fmt: skip

    async def _engine_files(self, build: str) -> list[dict[str, Any]]:
        """The picture engine's archives the config does not name yet: its pinned build for this computer and, beside
        a card's, the processor's (29.4в: ~18 MB, the ladder's last rung) - not beside a Mac's chip (M3.1: on one memory
        that rung frees nothing, and the Mac's one program computes on the processor too)."""
        text = await asyncio.to_thread(config_text)
        builds = {SD_MACRO: build} | ({SD_CPU_MACRO: "cpu"} if build not in ("cpu", "metal") else {})
        out = []
        for macro, wanted in builds.items():
            if sd_server(text, macro) is not None:
                continue
            try:
                async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as http:
                    release = await engines.sd_cpp_release(http, wanted)
            except engines.EngineError as exc:
                raise InstallError(str(exc), 502) from exc
            missing = [a["name"] for a in release["assets"] if not a["sha256"]]
            if missing:  # as llama.cpp's (D46): nothing to run without it
                raise InstallError(tr("GitHub не дал контрольную сумму для {files}: без неё программа не ставится",
                                      files=", ".join(missing)), 502)  # fmt: skip
            out += [{"path": a["name"], "url": a["url"], "size": a["size"], "sha256": a["sha256"], "role": "engine",
                     "tag": release["tag"], "build": wanted, "done": False} for a in release["assets"]]  # fmt: skip
        return out

    # --- installs ---

    async def _publish(self, job_id: str) -> None:
        found = await self._db.acall(lambda conn: job(conn, job_id))
        if found is not None:
            row = (await self.mark_lost([found]))[0]
            await self._bus.publish("install.changed", {"job": {**row, "forcible": job_id in self.forcible}})

    async def _set(self, job_id: str, **fields: Any) -> None:
        if "done_bytes" in fields:  # a report sent before this write lands before it - a late one put the bar back
            await self._reported(job_id)
        await self._db.acall(lambda conn: _update(conn, job_id, **fields))
        await self._publish(job_id)

    async def _reported(self, job_id: str) -> None:
        """The job's progress sent so far written (M2.2's CI, Windows: Strata's 90 % written after the install's own
        100 % - its report's write went through the database's thread later)."""
        pending = [t for t in self._progress.get(job_id, ()) if not t.done()]
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    async def install(self, spec: dict[str, Any], client: Any) -> dict[str, Any]:
        """A new install: {repo, quant, projector (true/false/None: as the model has), drive or folder, name}."""
        repo, quant = spec["repo"], spec["quant"]
        entry = next((e for e in curated() if e["repo"] == repo), None)
        found = await self.details(repo, entry)
        variant = next((v for v in found["variants"] if v["quant"] == quant), None)
        if variant is None:
            # ВО28: not offered for its file's name - said so, before anything is asked for by that name
            if unsafe := next((u for u in found.get("unsafe") or [] if u["quant"] == quant), None):
                raise InstallError(hf.unsafe_words(unsafe["file"]), 422)
            raise InstallError(tr("у {repo} нет варианта {quant}", repo=repo, quant=quant), 404)
        if odd := hf.foreign_files(variant["files"]):  # (portion 7) before «closed»: no terms to accept for it
            raise InstallError(tr("{name}: {words}", name=f"{repo_name(repo)} {quant}", words=tr(FOREIGN_WORDS[odd])),
                               422)  # fmt: skip
        mine = {"repo": repo, "path": variant["files"][0]["path"], "revision": found["revision"]}
        if found.get("gated") and await self._closed([mine], fresh=True):  # said now, not after the download
            raise InstallError(tr("{name}: {words}", name=f"{repo_name(repo)} {quant}",
                                  words=closed_words([repo], bool(self.token()))), 403)  # fmt: skip
        if odd := await self._unread_types(mine):  # (portion 9, step 4) the name looked usual, the weights are not
            raise InstallError(tr("{name}: {words}", name=f"{repo_name(repo)} {quant}", words=tr(FOREIGN_WORDS[odd])),
                               422)  # fmt: skip
        rows = await self._db.acall(jobs)
        same = next((r for r in rows if r["repo"] == repo and r["quant"] == quant
                     and r["status"] not in ("cancelled", "removed")), None)  # fmt: skip
        if same and same["status"] == "done":
            raise InstallError(tr("эта модель уже установлена — «{name}»", name=same["name"]))
        if same:
            return same
        if hf.not_for_work(found["license"]) and not spec.get("licence_ok"):  # (62) the person asked first
            raise hf.NotForWork(f"{(entry or {}).get('name') or repo_name(repo)} {quant}", found["license"])
        lens = found["projector"] if spec.get("projector") is not False else None
        if spec.get("projector") is None and entry is not None and "vision" not in entry["purposes"]:
            lens = None  # a model the catalog does not offer for pictures: no projector unless asked
        files = [{**f, "role": "model", "done": False} for f in variant["files"]]
        if lens:
            files.append({"path": lens["file"], "size": lens["size"], "sha256": lens["sha256"], "role": "mmproj",
                          "done": False})  # fmt: skip
        total = sum(f["size"] for f in files)
        root = self._root(spec, found["drives"])  # AFO's own `model` folder by default; too little room - said below
        folder = root / repo.replace("/", os.sep)
        _check_names(folder, files)  # ВО28: before anything is queued or written
        try:  # (models step 12d) the disk and the config looked at off the loop: a slow disk holds no other request
            await asyncio.to_thread(_check_room, folder, total)
        except OSError as exc:
            raise InstallError(tr("папка {folder} недоступна: {error}", folder=folder, error=exc.strerror or exc),
                               422) from exc  # fmt: skip
        try:
            text = await asyncio.to_thread(config_text)
            llama_config.server_command(text)  # no llama.cpp in the config: nothing to install into
        except InstallError, llama_config.ConfigError:
            if not self.engine_coming():
                raise
            text = "models:\n"  # the engine on its way (39.3): the model downloads meanwhile, its block waits
        model_id = llama_config.free_id(text, id_base(repo, quant))  # _configure looks again
        name = spec.get("name") or f"{(entry or {}).get('name') or repo_name(repo)} {quant}"
        purposes = list((entry or {}).get("purposes") or ["chat"])
        if lens and "vision" not in purposes:
            purposes.append("vision")
        job_id = uuid.uuid4().hex[:12]

        def add(conn) -> None:
            conn.execute(
                "INSERT INTO model_installs (id, repo, revision, quant, files, folder, model_id, name, purposes, "
                "license, status, total_bytes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?)",
                (job_id, repo, found["revision"], quant, json.dumps(files), str(folder), model_id, name,
                 json.dumps(purposes), found["license"], total),
            )  # fmt: skip

        await self._db.acall(add)
        self._clients[job_id] = client
        await self._publish(job_id)
        self._kick()
        return await self._db.acall(lambda conn: job(conn, job_id))

    async def _unread_types(self, file: dict[str, Any]) -> str:
        """(portion 9, step 4: Ш2) Whether a chat model's first file holds weights AFO's llama.cpp does not read - by
        its table of tensors, read over the network before the download (the name says the format, not the weights):
        "removed" - a type ggml no longer reads from a file; "unknown" - one past the build's (a later build's or a
        fork's) while AFO's llama.cpp is the checked build or older, or not there yet (the wizard puts the checked one);
        '' - it reads them, a newer build may, or the table could not be read (as before: the trial says it)."""
        key = (file["repo"], file["revision"], file["path"])
        if key not in self._types:
            try:
                self._types[key] = await asyncio.to_thread(hf.tensor_types, file["repo"], file["path"], self.token(),
                                                           file["revision"])  # fmt: skip
            except (hf.HubError, GGUFError, OSError) as exc:
                log.info("the tensors of %s/%s were not read before its download: %s", file["repo"], file["path"], exc)
                return ""
        types = self._types[key]
        if types & REMOVED_TYPES:
            return "removed"
        if not any(t >= TYPE_COUNT for t in types):
            return ""

        def state() -> str:
            try:
                server = llama_config.server_of(config_text())
            except InstallError, llama_config.ConfigError:
                server = None
            if server is None:
                return "checked"  # no llama.cpp yet: the wizard puts the checked build
            running = engines.running_build(server)
            return engines.build_state(running["tag"], engines.LLAMA_TAG) if running else "unknown"

        return "unknown" if await asyncio.to_thread(state) in ("checked", "older") else ""

    async def _found_main(self, entry: dict[str, Any], repo: str, quant: str) -> tuple[list[dict[str, Any]], str]:
        """A found model's variant as a picture set's model (47.6): its files - one, or a pair's halves (48.2), each in
        its role - and the repository's licence; refused when the repository is not of the set's family or has no such
        variant of the family's model (family_variants)."""
        listed = await self._listed(repo)
        if entry["id"] not in {e["id"] for e in picture_families(repo, listed.get("bases") or [])}:
            raise InstallError(tr("{repo} — не модель семейства «{name}»", repo=repo, name=entry["name"]), 422)
        variant = next((v for v in family_variants(entry, listed["files"]) if v["quant"] == quant), None)
        if variant is None:
            # ВО28: not offered for a file's name (as the repository would offer it with every name) - said so
            named = next((v for v in family_variants(entry, listed["files"], checked=False) if v["quant"] == quant),
                         None)  # fmt: skip
            if odd := next((f["path"] for f in (named or {"files": []})["files"] if not hf.safe_path(f["path"])), None):
                raise InstallError(hf.unsafe_words(odd), 422)
            raise InstallError(tr("у {repo} нет варианта {quant}", repo=repo, quant=quant), 404)
        # `tree`: by its path in the repository (stage 48's review, finding 1) - two halves of one name are two files
        files = [{"path": f["path"], "repo": repo, "revision": listed["revision"], "done": False, "size": f["size"],
                  "sha256": f["sha256"], "role": f["role"], "tree": True} for f in variant["files"]]  # fmt: skip
        return files, listed.get("license") or entry["license"]

    async def install_pictures(self, spec: dict[str, Any], client: Any) -> dict[str, Any]:
        """A picture model from the curated list: {id, drive or folder}; or (47.6) a found one of the set's family -
        `repo` and `quant`: that variant is the model, the set's encoders, VAE and flags are its; an install of its own,
        named by its repository. The engine comes with the first one."""
        entry = next((e for e in picture_sets() if e["id"] == spec["id"]), None)
        if entry is None:
            raise InstallError(tr("в списке нет модели {model}", model=spec["id"]), 404)
        found_repo, main = spec.get("repo") or "", next(f for f in entry["files"] if f["role"] in PICTURE_MAIN)
        if found_repo and entry.get("card", True) and (found_repo, spec.get("quant")) == (
                main["repo"], hf.quant_of(main["path"])):  # fmt: skip
            found_repo = ""  # a card's own model, chosen in the search (the fix after 0.1.15): the card's install
        repo, quant = (found_repo, spec.get("quant") or "") if found_repo else (main["repo"], hf.quant_of(main["path"]))
        rows = await self._db.acall(jobs)
        same = next((r for r in rows if r["plan"].get("set") == entry["id"] and (r["repo"], r["quant"]) == (repo, quant)
                     and r["status"] not in ("cancelled", "removed")), None)  # fmt: skip
        if same and same["status"] == "done":
            raise InstallError(tr("эта модель уже установлена — «{name}»", name=same["name"]))
        if same:
            return same
        machine = await asyncio.to_thread(self.machine)
        video = entry.get("kind") == "video"
        if video and machine.get("unified") and not entry.get("mac"):  # a Mac's chip (M3.1): before anything is asked
            raise InstallError(tr("{name}: {words}", name=entry["name"], words=tr(MAC_VIDEO_NO)))
        if video and machine.get("unified") and picture_verdict(entry, machine) == "no":  # a Mac without the memory
            raise InstallError(machine.get("why", ""))
        if video and not found_repo and picture_verdict(entry, machine) == "no":  # the set's: its measured thresholds
            raise InstallError(tr("видео на этом компьютере — только в облаке: {why}", why=machine.get("why", "")))
        entry = set_here(entry, machine)  # (64.8) a Mac's chip: the small decoder in place of the VAE
        parts = {**entry, "files": [f for f in entry["files"] if f["role"] not in PICTURE_MAIN]}
        own, licence = (await self._found_main(entry, repo, quant)) if found_repo else ([], entry["license"])
        if odd := hf.foreign_files(own):  # (portion 7, 23.11) before «closed»: no terms to accept for it
            raise InstallError(tr("{name}: {words}", name=f"{repo_name(repo)} {quant}", words=tr(FOREIGN_WORDS[odd])),
                               422)  # fmt: skip
        # the parts' sums: an install shares a part with the others by them (_share)
        files = [*own, *await self.picture_files(parts if own else entry, sums=True)]
        if closed := await self._closed(files, fresh=True):  # nothing starts that would stop on it (after 0.1.16)
            raise InstallError(tr("{name}: {words}", name=f"{repo_name(repo)} {quant}" if own else entry["name"],
                                  words=closed_words(closed, bool(self.token()))), 403)  # fmt: skip
        if hf.not_for_work(licence) and not spec.get("licence_ok"):  # (62) the person asked first
            raise hf.NotForWork(f"{repo_name(repo)} {quant}" if own else entry["name"], licence)
        if video and own:  # a found one (48.4): by its sizes, as sd.cpp places them
            verdict = variant_fit(own, sum(f["size"] for f in files if f not in own), await asyncio.to_thread(
                self.space))  # fmt: skip
            if verdict == "no":
                raise InstallError(tr("{name}: {words}", name=f"{repo_name(repo)} {quant}",
                                      words=picture_words("no", await asyncio.to_thread(self.space))))  # fmt: skip
        engine = await self._engine_files(machine["build"])
        root = self._root(spec, await asyncio.to_thread(self.drives))
        folder = root / "pictures" / (repo.replace("/", os.sep) if own else entry["id"])
        flags = list(entry["flags"])
        if video and machine.get("tiles") and "--vae-tiling" not in flags:  # Vulkan falls without (29.1)
            flags.append("--vae-tiling")
        plan = {"engine": "sd", "set": entry["id"], "tier": entry["tier"], "build": machine["build"], "flags": flags,
                "size": entry["size"], **({"kind": "video"} if video else {}),
                **({"clip": entry["clip"]} if video and entry.get("clip") else {}),  # its own clip (48.3)
                **({"modes": entry["modes"]} if video and entry.get("modes") else {}),  # how it films (48.5)
                **({"found": repo} if own else {})}  # fmt: skip
        job_id = uuid.uuid4().hex[:12]
        everything = [*engine, *files]
        # the family's encoders and VAE: where another install keeps them, or one copy in `_shared` (47.3) - chosen
        # and written down under the lock a deletion counts who names a file under
        async with self._files:
            named = await self._db.acall(_named)
            await asyncio.to_thread(_share, files, named, root / "pictures" / SHARED)
            _check_names(folder, everything)  # ВО28: before anything is queued or written
            try:
                await asyncio.to_thread(_check_rooms, folder, everything)  # ВО32: the engine's archives on their disk
            except OSError as exc:
                raise InstallError(tr("папка {folder} недоступна: {error}", folder=folder, error=exc.strerror or exc),
                                   422) from exc  # fmt: skip
            text = await asyncio.to_thread(config_text)
            model_id = llama_config.free_id(text, id_base(repo, quant) if own else entry["id"])
            name = f"{repo_name(repo)} {quant}" if own else entry["name"]

            def add(conn) -> None:
                conn.execute(
                    "INSERT INTO model_installs (id, repo, revision, quant, files, folder, model_id, name, purposes, "
                    "license, status, total_bytes, plan) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?)",
                    (job_id, repo, files[0]["revision"], quant, json.dumps(everything), str(folder), model_id, name,
                     json.dumps(entry["purposes"]), licence, sum(f["size"] for f in everything), json.dumps(plan)),
                )  # fmt: skip

            await self._db.acall(add)
        self._clients[job_id] = client
        await self._publish(job_id)
        self._kick()
        return await self._db.acall(lambda conn: job(conn, job_id))

    async def strata_catalog(self) -> dict[str, Any]:
        """(45.2в) AFO's own Strata and the models AFO installs through it, judged for this computer: {ready - the
        scanner has put it in (where its smallest model fits), models: [{id, name, purposes, ram_gib, download_gb,
        verdict (strata.verdict), words}]}."""
        ready = await asyncio.to_thread(strata.installed, strata.home())
        build, vram, ram = await asyncio.to_thread(strata.computer)
        done = {r["plan"].get("strata"): r["model_id"] for r in await self._db.acall(installed)}
        models = []
        for key, entry in strata.MODELS.items():
            verdict = strata.verdict(key, build, vram, ram)
            models.append({"id": key, "name": entry["name"], "purposes": entry["purposes"],
                           "purpose_words": [tr(PURPOSES[p]) for p in entry["purposes"] if p in PURPOSES],
                           "ram_gib": entry["ram_gib"], "download_gb": entry["download_gb"], "verdict": verdict,
                           "words": strata_words(verdict, build),
                           "installed": [done[key]] if key in done else []})  # fmt: skip
        return {"ready": bool(ready), "models": models}

    async def install_strata(self, spec: dict[str, Any], client: Any) -> dict[str, Any]:
        """(45.2в) A model of AFO's Strata (strata.MODELS): {id, drive or folder}. Strata downloads it from Hugging
        Face itself into the install's own folder and makes it ready there without starting it (strata.prepare); then
        its block is written and tried once, the card the trial's (34.4: no tuning, no Studio beside it - Strata
        takes it almost whole, 45.0). Only through AFO's own Strata, which the scanner puts in; the person's own is
        not touched."""
        key = spec["id"]
        entry = strata.MODELS.get(key)
        if entry is None:
            raise InstallError(tr("в списке нет модели {model}", model=key), 404)
        build, vram, ram = await asyncio.to_thread(strata.computer)
        if build == "metal":  # a Mac (M2.3): never put in there - said so, not «not put in yet»
            raise InstallError(tr("{name}: {words}", name=entry["name"], words=strata_words("no", build)))
        if not await asyncio.to_thread(strata.installed, strata.home()):
            raise InstallError(tr("Strata ещё не установлена: AFO ставит её сам там, где её модели помещаются"))
        if strata.verdict(key, build, vram, ram) == "no":
            raise InstallError(tr("{name}: {words}", name=entry["name"], words=tr(STRATA_VERDICTS["no"])))
        rows = await self._db.acall(jobs)
        same = next((r for r in rows if r["plan"].get("strata") == key
                     and r["status"] not in ("cancelled", "removed")), None)  # fmt: skip
        if same and same["status"] == "done":
            raise InstallError(tr("эта модель уже установлена — «{name}»", name=same["name"]))
        if same:
            return same
        folder = self._root(spec, await asyncio.to_thread(self.drives)) / "strata" / key  # Strata's own folders in it
        total = int(entry["download_gb"] * 1e9)
        try:
            await asyncio.to_thread(_check_room, folder, total + int(strata.EXTRA_GB * 1e9))
        except OSError as exc:
            raise InstallError(tr("папка {folder} недоступна: {error}", folder=folder, error=exc.strerror or exc),
                               422) from exc  # fmt: skip
        model_id = llama_config.free_id(await asyncio.to_thread(config_text), key)  # _configure_strata looks again
        plan = {"engine": runtimes.STRATA, "strata": key, "context": strata.CONTEXT}
        job_id = uuid.uuid4().hex[:12]

        def add(conn) -> None:
            conn.execute(
                "INSERT INTO model_installs (id, repo, revision, quant, files, folder, model_id, name, purposes, "
                "license, status, total_bytes, plan) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?)",
                (job_id, strata.REPO, strata.TAG, entry["model"], "[]", str(folder), model_id, entry["name"],
                 json.dumps(entry["purposes"]), "", total, json.dumps(plan)),
            )  # fmt: skip

        await self._db.acall(add)
        self._clients[job_id] = client
        await self._publish(job_id)
        self._kick()
        return await self._db.acall(lambda conn: job(conn, job_id))

    def _root(self, spec: dict[str, Any], drives: list[dict[str, Any]]) -> Path:
        """Where a model goes: the folder asked for, the drive's AFO folder, or AFO's own `model` folder."""
        if spec.get("folder"):
            root = Path(spec["folder"]).expanduser()
            if not root.is_absolute():
                raise InstallError(tr("папка для моделей — полный путь"), 422)
            _no_macro(root)
            return root
        if spec.get("drive"):
            drive = next((d for d in drives if d["letter"] == spec["drive"].upper()[:1]), None)
            if drive is None:
                raise InstallError(tr("нет диска {drive}", drive=spec["drive"]), 422)
            return models_root(drive)
        return models_home()

    async def add_local(self, spec: dict[str, Any], client: Any) -> dict[str, Any]:
        """A model already on this computer (15.1, D49): {path (its file; the first part of a split one), projector
        (a file, or ''), name (the list's, its id comes from it - 34.2)} - written into llama-swap's config where it
        lies, without a copy: «добавлена, не проверена» - its trial is the person's «Пробный запуск» (34.5, D57). Its
        files stay the person's: removing it never deletes them."""
        path = Path(spec["path"]).expanduser()
        # the disk is looked at off the hub's loop - a sleeping disk or a network holds no other request (N1 г)
        if (not path.is_absolute() or path.suffix.lower() not in (".gguf", "")
                or not await asyncio.to_thread(path.is_file)):  # fmt: skip
            raise InstallError(tr("нет такого файла модели: {path}", path=spec["path"]), 422)
        _no_macro(path)  # ВО76: its path goes into the block's `cmd` as it is - and its projector's
        if spec.get("projector"):
            _no_macro(spec["projector"])
        try:
            info = await asyncio.to_thread(model_info, path)
        except (GGUFError, OSError) as exc:
            raise InstallError(tr("{path} — не модель GGUF: {error}", path=path, error=exc), 422) from exc
        rows = await self._db.acall(jobs)
        # `r["files"]`: an install that names no files of its own (Strata's - it fetches them itself) is none of the
        # disk's (ВО26: its row made every «Добавить» an IndexError)
        same = next((r for r in rows if r["status"] not in ("cancelled", "removed", "failed") and r["files"]
                     and Path(r["folder"]) / PurePosixPath(r["files"][0]["path"]).name == path), None)  # fmt: skip
        if same is not None and not (await self.mark_lost([same]))[0]["lost"]:
            raise InstallError(tr("эта модель уже добавлена — «{name}»", name=same["name"]))
        if same is not None:  # gone from the config (34.4): its old row makes way - the files are this one's now
            await self._db.acall(lambda conn: _update(conn, same["id"], status="removed", own_files=0))
            await self._publish(same["id"])
        split = SPLIT.match(path.name)
        lens = Path(spec["projector"]) if spec.get("projector") else None

        def on_disk() -> list[dict[str, Any]]:  # the parts and the projector, their sizes - in a thread (N1 г)
            parts = sorted(path.parent.glob(f"{split['stem']}-*-of-{split['parts']}.gguf")) if split else [path]
            files = [{"path": p.name, "size": p.stat().st_size, "sha256": None, "role": "model", "done": True}
                     for p in parts]  # fmt: skip
            if lens is not None:
                if lens.parent != path.parent or not lens.is_file():
                    raise InstallError(tr("проектор картинок должен лежать рядом с моделью: {path}", path=lens), 422)
                files.append({"path": lens.name, "size": lens.stat().st_size, "sha256": None, "role": "mmproj",
                              "done": True})  # fmt: skip
            return files

        files = await asyncio.to_thread(on_disk)
        stem = split["stem"] if split else path.stem
        quant = hf.quant_of(path.name) or ""
        text = await asyncio.to_thread(config_text)  # (models step 12d) off the loop
        llama_config.server_command(text)  # no llama.cpp in the config: nothing to add into
        # a blob added as a file, no name from the list: Ollama's own (36.1), else its header's - its manifests read
        # off the loop too
        names = await asyncio.to_thread(ollama_names) if BLOB.fullmatch(stem) else {}
        ollama = names.get(os.path.normcase(os.path.normpath(path)), "")
        named = spec.get("name") or ollama or (info.get("name") if BLOB.fullmatch(stem) else "") or stem
        model_id = llama_config.free_id(text, local_id(named))
        name = spec.get("name") or ollama or info.get("name") or stem
        total = sum(f["size"] for f in files)
        job_id = uuid.uuid4().hex[:12]

        def add(conn) -> None:
            conn.execute(
                "INSERT INTO model_installs (id, repo, revision, quant, files, folder, model_id, name, purposes, "
                "license, status, total_bytes, done_bytes, own_files) VALUES (?, '', '', ?, ?, ?, ?, ?, ?, '', "
                "'queued', ?, ?, 0)",
                (job_id, quant, json.dumps(files), str(path.parent), model_id, name,
                 json.dumps(["chat", "vision"] if lens else ["chat"]), total, total),
            )  # fmt: skip

        await self._db.acall(add)
        self._clients[job_id] = client
        await self._publish(job_id)
        self._kick()
        return await self._db.acall(lambda conn: job(conn, job_id))

    async def config_files(self) -> dict[str, str]:
        """The model files llama-swap's config runs (normalised path -> model id): what is in it already."""
        try:
            text = await asyncio.to_thread(config_text)
        except InstallError:
            return {}
        out = {}
        for model_id in llama_config.model_blocks(text):
            with contextlib.suppress(llama_config.ConfigError):
                file = llama_config.model_view(text, model_id).get("file") or ""
                if file:
                    out[os.path.normcase(os.path.normpath(file))] = model_id
        return out

    async def _get(self, job_id: str) -> dict[str, Any]:
        found = await self._db.acall(lambda conn: job(conn, job_id))
        if found is None:
            raise InstallError(tr("нет такой установки"), 404)
        return found

    async def pause(self, job_id: str) -> dict[str, Any]:
        # the worker begins none it reads while a pause looks at it (ВО91, as `_leaving` for a cancel): it read the
        # row «в очереди», the pause - not the worker's yet - wrote «paused» past it, and the worker wrote «загружается»
        # over it with the row it had read; the model was installed
        self._pausing.add(job_id)
        try:
            found = await self._get(job_id)
            # in the worker's hands (`_cancel` has it) it is told, and the worker writes «paused» when it hears: one
            # «в очереди» there waits for the engine (39.3), and that wait wrote «queued» over a «paused» written past
            # it (ВО31) - the engine in, a paused model was installed
            if found["status"] in ("queued", "downloading") and job_id in self._cancel:
                self._wanted[job_id] = "paused"
                self._cancel[job_id].set()
            elif found["status"] == "queued":
                await self._set(job_id, status="paused", error="")
            else:
                raise InstallError(tr("приостановить можно только загрузку"))
        finally:
            self._pausing.discard(job_id)
        return await self._get(job_id)

    async def now(self, job_id: str) -> dict[str, Any]:
        """«Запустить сейчас» (portion 11; the user's word «нужно добавить принудительный запуск»): a trial waiting for
        a game, a program drawing, another's model or the quiet goes at once, and its answer is taken - 48.9б4 is not
        for it - to its end, after a senior's stop too. The person's card, a chat and the Studio still go first."""
        await self._get(job_id)
        if job_id not in self.forcible:
            raise InstallError(tr("запустить сейчас можно только пробный запуск, который ждёт игру, другую программу "
                                  "или тишину на видеокарте"))  # fmt: skip
        self._forced.add(job_id)
        self.forcible.discard(job_id)
        await self._publish(job_id)
        return {**await self._get(job_id), "forcible": False}

    async def resume(self, job_id: str, client: Any) -> dict[str, Any]:
        """«Продолжить», «Повторить» - and «Вернуть в llama-swap» (34.4): a model whose block is gone from the config
        goes through the config and the trial again; its files are there."""
        found = await self._get(job_id)
        if found["status"] not in ("paused", "failed") and not (await self.mark_lost([found]))[0]["lost"]:
            raise InstallError(tr("продолжить можно приостановленную или неудачную установку, а вернуть в llama-swap — "
                                  "модель, которой нет в config.yaml"))  # fmt: skip
        self._clients[job_id] = client
        await self._set(job_id, status="queued", error="")
        self._kick()
        return await self._get(job_id)

    def mark_sound(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Each install says what of sound (52.4, `sound_of`) and of the small decoder of a Mac's video model (64.8,
        `decoder_of`): the window offers «Добавить звук» and «Снимать быстрее» by it."""
        sets = picture_sets()
        for row in rows:
            row["sound"], row["decoder"] = sound_of(row, sets), decoder_of(row, sets)
        return rows

    async def add_sound(self, job_id: str, client: Any) -> dict[str, Any]:
        """«Добавить звук» (52.4): a video model installed before its family had an audio VAE in the catalog gets
        that one file - where another install keeps it, or in the family's shared folder - and goes through the
        download, the config (its block written again, with the file as sd-server's flag) and the trial once more;
        its other files are there."""
        found = await self._get(job_id)
        sets = picture_sets()
        state = sound_of(found, sets)
        if state == "on":
            raise InstallError(tr("звук у этой модели уже есть"))
        if state != "add":
            raise InstallError(tr("эта модель снимает без звука: добавить нечего"))
        family = next(e for e in sets if e["id"] == found["plan"]["set"])
        return await self._add_files(found, [f for f in family["files"] if f["role"] == visual.SOUND_ROLE], client)

    async def add_decoder(self, job_id: str, client: Any) -> dict[str, Any]:
        """«Снимать быстрее» (64.8): a video model put on a Mac before its family had the small decoder in the catalog
        gets that one file the way a sound is added (`add_sound`) - its block names it in place of the VAE
        (`block_files`), and the trial goes once more. What its clips took before is no measure of it any more
        (`since`: film_models.history, the Studio's times). The VAE stays among its files, and goes with the model."""
        found = await self._get(job_id)
        sets = picture_sets()
        state = decoder_of(found, sets)
        if state == "on":
            raise InstallError(tr("быстрый декодер у этой модели уже есть"))
        if state != "add":
            raise InstallError(tr("для этой модели быстрого декодера нет"))
        family = next(e for e in sets if e["id"] == found["plan"]["set"])
        return await self._add_files(found, [_decoder(family)], client, since=utc_now())

    async def _add_files(self, found: dict[str, Any], wanted: list[dict[str, Any]], client: Any,
                         **noted: Any) -> dict[str, Any]:  # fmt: skip
        """An installed model's files grown by the catalog's `wanted` - fetched, written into its block, the model tried
        again; `noted` - what its plan says of it."""
        job_id = found["id"]
        # its sum with the token (the fix after 0.1.17): the file is shared with the other installs by it (_share)
        extra = await self.picture_files({"files": wanted}, sums=True)
        if closed := await self._closed(extra, fresh=True):
            raise InstallError(tr("{name}: {words}", name=found["name"],
                                  words=closed_words(closed, bool(self.token()))), 403)  # fmt: skip
        folder = Path(found["folder"])
        async with self._files:  # as an install's own: chosen and written down under the lock a deletion counts under
            named = await self._db.acall(_named)
            await asyncio.to_thread(_share, extra, named, _pictures_root(folder) / SHARED)
            _check_names(folder, [*found["files"], *extra])  # ВО28: as an install's own
            try:
                await asyncio.to_thread(_check_rooms, folder, extra)  # ВО32: each where it will lie (`at`)
            except OSError as exc:
                raise InstallError(tr("папка {folder} недоступна: {error}", folder=folder, error=exc.strerror or exc),
                                   422) from exc  # fmt: skip
            self._clients[job_id] = client
            await self._set(job_id, status="queued", error="", files=[*found["files"], *extra],
                            total_bytes=found["total_bytes"] + sum(f["size"] for f in extra),
                            plan={**found["plan"], **noted})  # fmt: skip
        self._kick()
        return await self._get(job_id)

    async def try_added(self, client: Any, job_id: str = "") -> list[dict[str, Any]]:
        """«Пробный запуск» (34.5, D57): the models added and not tried - or one of them - wait for their trial, which
        goes one after another in the order they were added."""

        def queue(conn) -> list[str]:
            ids = [r["id"] for r in conn.execute("SELECT id FROM model_installs WHERE status = 'added' AND (? = '' OR "
                                                 "id = ?) ORDER BY created_at", (job_id, job_id))]  # fmt: skip
            for each in ids:
                _update(conn, each, status="trialwait", error="")
            return ids

        ids = await self._db.acall(queue)
        if job_id and not ids:
            raise InstallError(tr("пробный запуск — у добавленной и ещё не проверенной модели"))
        self.card.take_back()  # the person's button (48.9г): the card given away is theirs again
        for each in ids:
            self._clients[each] = client
            await self._publish(each)
        self._kick()
        return [await self._get(each) for each in ids]

    async def stop_trials(self) -> list[dict[str, Any]]:
        """«Остановить» (34.5): the models whose trial has not begun are «добавлена, не проверена» again; one being
        tried finishes."""

        def back(conn) -> list[str]:
            ids = [r["id"] for r in conn.execute("SELECT id FROM model_installs WHERE status = 'trialwait' AND "
                                                 "own_files = 0 ORDER BY created_at")]  # fmt: skip
            for each in ids:
                if each not in self._cancel:  # the one going waits for the card: it is stopped below
                    _update(conn, each, status="added", error="")
            return ids

        ids = await self._db.acall(back)
        for each in ids:
            if each in self._cancel:
                self._wanted[each] = "added"
                self._cancel[each].set()
            else:
                await self._publish(each)
        return [{**await self._get(each), "status": "added"} for each in ids]

    async def cancel(self, job_id: str) -> dict[str, Any]:
        """Stops an install and throws its files away; an installed model is removed with `remove`."""
        found = await self._get(job_id)
        if found["status"] in IN_CONFIG:
            raise InstallError(tr("модель уже установлена — её можно удалить"))
        if found["plan"].get("was"):  # 45.1в: an installed model's files - only its settings change
            raise InstallError(tr("у модели меняются настройки Strata — её можно приостановить, не отменить"))
        if found["status"] in ("cancelled", "removed"):
            return found
        if job_id in self._cancel:
            self._wanted[job_id] = "cancelled"
            self._cancel[job_id].set()
            # ВО69: heard at the worker's next point where nothing is half-written (`_going`), and its trial's question
            # let go now - a picture model's takes minutes (the worker runs one install at a time: the question is its)
            if self._asking is not None:
                self._asking.cancel()
            return found
        # not the worker's now, and never from here on (ВО25): it passes over an install that is leaving (`_work`),
        # and takes no row that is not queued - off the queue first, the config and the files take their time
        self._leaving.add(job_id)
        try:
            # only while it is not done (ВО69's neighbour): one the worker finished after the row was read above
            # was cancelled, its model's block and files taken away
            if not await self._db.acall(lambda conn: _cancelled(conn, job_id)):
                now = await self._get(job_id)
                if now["status"] in IN_CONFIG:
                    raise InstallError(tr("модель уже установлена — её можно удалить"))
                return now
            await self._leave(found)
        finally:
            self._leaving.discard(job_id)
        return await self._get(job_id)

    async def _leave(self, found: dict[str, Any]) -> None:
        """A cancelled install goes whole (the audit of internal errors, ВО25): its block out of llama-swap's config
        when it is written already - a hub stopped during «записываю в llama-swap» or the trial, a trial that waits,
        a failure after the block (`_out_of_config`) -, then its files, then «отменена». The config not changed -
        nothing is deleted, the install is «не вышло» with why: InstallError."""
        try:
            await self._out_of_config(found)
        except InstallError as exc:
            await self._set(found["id"], status="failed", error=str(exc))
            raise
        await self._throw_away(found)
        await self._set(found["id"], status="cancelled", error="")

    async def _out_of_config(self, found: dict[str, Any], *, read: bool = False) -> list[str]:
        """This install's own blocks out of llama-swap's config (ВО25: «Отменить» and «Убрать» deleted the files of
        an install whose block was written, and the model stayed in the list, never to start) - those that carry its
        mark (`localchat_install`), a picture model's block on the processor too; a block under its name that is
        another install's or the person's is not touched. As every change of the file: under the writers' lock - the
        tuning and the window's launch settings write it too -, read there anew, a copy kept, llama-swap asked whether
        it read it (the copy back when it did not take it), then the hub's list of models read again. The model let go
        first, as when one is removed: Windows deletes no file a server holds. The blocks taken out; [] - none there.
        What stops it (a group names the model, the file is not written, llama-swap refuses) - InstallError; `read` -
        a config not to be read too (an installed model's removal: its block may be there - its files stay)."""
        job_id, path = found["id"], llama_config.config_path()
        async with llama_config.writing():
            try:
                text = new = await asyncio.to_thread(config_text)
                mine = _blocks_of(text, job_id)
            except InstallError, llama_config.ConfigError:  # no config, none with models: nothing of this install's
                if read:
                    raise
                return []
            if not mine:
                return []
            try:
                for each in mine:
                    new = llama_config.remove_model(new, each)
            except llama_config.ConfigError as exc:
                raise InstallError(str(exc), 422) from exc
            for each in mine:
                self.card.let_go(each)  # 48.9г: the Studio's job, tuning working with it - stopped as by ✕
                await self._unload(each)
            try:
                backup = await asyncio.to_thread(llama_config.write, path, new)
            except OSError as exc:
                raise InstallError(tr("config.yaml не записан: {error}", error=exc.strerror or exc), 502) from exc
            # (the live check of 2026-12-07) until llama-swap names them no more: no model is new here, and the list
            # read before its reread (it looks every 2 s) kept the model gone from the config and the disk
            ok, problem = await llama_config.reloaded(self._url, list(llama_config.model_blocks(new)), gone=mine)
            if not ok and problem != tr(llama_config.NOT_ANSWERING):
                await asyncio.to_thread(llama_config.restore, path, backup)
                raise InstallError(tr("llama-swap не принял правку ({problem}) — конфиг возвращён",
                                      problem=problem), 502)  # fmt: skip
        await self._sync()
        return mine

    async def _throw_away(self, found: dict[str, Any]) -> None:
        """An install's files deleted - but not one another install still names (47.3: a family's encoder and VAE),
        counted from the installs under the lock a picture install chooses its files under."""
        async with self._files:
            named = await self._db.acall(lambda conn: _named(conn, found["id"]))
            kept = {_key(where) for r in named for f in r["files"]
                    if f["role"] != "engine" and (where := _place(Path(r["folder"]), f)) is not None}  # fmt: skip
            await asyncio.to_thread(_delete_files, found, kept)

    async def forget(self, job_id: str) -> None:
        """An install that did not finish off the list - with its files."""
        found = await self._get(job_id)
        if found["status"] in (*LIVE, *IN_CONFIG) or found["plan"].get("was"):  # 45.1в: installed, its settings change
            raise InstallError(tr("эта установка ещё идёт или модель установлена"))
        await self._out_of_config(found)  # ВО25: a block written before it failed or was stopped; refused - it stays
        await self._throw_away(found)
        await self._db.acall(lambda conn: conn.execute("DELETE FROM model_installs WHERE id = ?", (job_id,)))
        await self._bus.publish("install.forgotten", {"id": job_id})

    async def remove(self, model_id: str) -> dict[str, Any]:
        """An installed model away: unloaded, its block out of the config, its files deleted. Its own blocks - those
        with the install's mark, under whatever name (`_out_of_config`): a block the person wrote under the model's
        name in place of AFO's is theirs and stays (it was taken out by its name); a file not written is said in
        words (its OSError was a 500), and then nothing is deleted."""
        mine = await self._db.acall(installed)
        found = next((r for r in mine if r["model_id"] == model_id), None)
        if found is None:
            going = next((r for r in await self._db.acall(jobs) if r["model_id"] == model_id), None)
            if going is not None:
                raise InstallError(tr("«{name}» ещё не установлена — её установку можно отменить", name=going["name"]))
            raise InstallError(tr("«{model}» ставил не AFO — удалите её из config.yaml сами", model=model_id), 404)
        ids = [model_id, *([found["plan"]["cpu"]] if found["plan"].get("cpu") else [])]  # its block on the processor
        for each in ids:
            self.card.let_go(each)  # 48.9г: the Studio's job, tuning working with it - stopped as by ✕
            await self._unload(each)
        await self._out_of_config(found, read=True)  # (models step 12b) by its mark, as a cancel takes it out (ВО25)
        await self._throw_away(found)
        await self._set(found["id"], status="removed", error="")
        await self._sync()
        for each in ids:  # ВО30: its drafts wait for it no more, and one nobody else needs goes with it
            self._waits_no_more(each)
        await self._quietly(self.prune_drafts())
        return await self._get(found["id"])

    async def _unload(self, model_id: str) -> None:
        """The model let go by llama-swap when it runs it - that one only (48.9г: the others are someone's)."""
        running = [r.get("model") for r in ((self._status() or {}).get("local") or {}).get("running", [])]
        if model_id not in running:
            return
        with contextlib.suppress(httpx.HTTPError):
            async with httpx.AsyncClient(timeout=30.0) as http:
                await http.post(f"{self._url.rstrip('/')}/api/models/unload/{model_id}")
        await asyncio.sleep(1.0)  # the server lets go of its files

    async def _sync(self) -> None:
        with contextlib.suppress(Exception):
            await self._gateway.sync_catalog()

    # --- the worker ---

    def _kick(self) -> None:
        if self._stopping:  # ВО27: an install that comes in as the hub leaves stays in the queue
            return
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._work())

    async def _work(self) -> None:
        while True:

            def oldest(conn):  # in the order they were added (34.5: by the last change, a retried one jumped)
                found = conn.execute("SELECT * FROM model_installs WHERE status IN ('queued', 'trialwait') ORDER BY "
                                     "created_at LIMIT 1").fetchone()  # fmt: skip
                return _row(found) if found else None

            found = await self._db.acall(oldest)
            if found is None or self._stopping:  # ВО27: looked at after the read - `stop` may have come during it
                return
            # ВО25: read as queued while its cancel takes it off the queue - not begun; looked at again, it is off; the
            # same while a pause looks at it (ВО91)
            if found["id"] in self._leaving or found["id"] in self._pausing:
                await asyncio.sleep(LEAVING_WAIT_S)
                continue
            try:
                await self._run(found)
            except Exception:  # one install's trouble must not stop the rest
                log.exception("install %s", found["id"])
                await self._set(
                    found["id"], status="failed", error=tr("внутренняя ошибка хаба — подробности в журнале")
                )

    async def _run(self, found: dict[str, Any]) -> None:
        job_id = found["id"]
        cancel = self._cancel[job_id] = threading.Event()
        self._wanted.pop(job_id, None)
        deferred = False  # put off by a senior: «Запустить сейчас» holds for the trial when it goes on (portion 11)
        try:
            engine = found["plan"].get("engine")
            if found["status"] == "trialwait":  # «Пробный запуск» of a model added (34.5), a trial a senior stopped
                pictures = engine == "sd"  # (48.9в): in the config already
                await self._card(job_id, cancel, chats=pictures, background=job_id in self._quiet)
                found = await self._get(job_id)
                trial = self._try_picture if pictures else self._try_strata if engine == runtimes.STRATA else self._try
                self._going(job_id)
                await trial(found, True)
                return
            if engine == runtimes.STRATA:  # (45.2в) Strata downloads and prepares it, then the card for its trial -
                try:  # its question a chat's: through the gate, as a chat model's
                    await self._prepare_strata(found, cancel)
                    await self._card(job_id, cancel)
                    reachable = await self._configure_strata(await self._get(job_id))
                except (InstallError, llama_config.ConfigError) as exc:
                    if not found["plan"].get("was"):
                        raise
                    await self._strata_back(await self._get(job_id), str(exc))  # 45.1в: other settings - not these
                    return
                self._going(job_id)
                await self._try_strata(await self._get(job_id), reachable)
                return
            await self._download(found, cancel)
            await self._engine_wait(job_id, cancel)
            if not found.get("own_files", 1):  # from the drives (34.5, D57): into the config only, nothing loaded -
                await self._configure(await self._get(job_id))  # the trial is the person's button
                await self._sync()
                self._going(job_id)
                await self._set(job_id, status="added", error="")
                return
            await self._card(job_id, cancel, chats=found["plan"].get("engine") == "sd")
            found = await self._get(job_id)
            if found["plan"].get("engine") == "sd":
                reachable = await self._configure_pictures(found)
                self._going(job_id)
                await self._try_picture(await self._get(job_id), reachable)
            else:
                reachable = await self._configure(found)
                self._going(job_id)
                await self._try(await self._get(job_id), reachable)
        except hf.Cancelled:
            wanted = self._wanted.pop(job_id, "paused")
            if wanted == "cancelled":
                with contextlib.suppress(InstallError):  # the config not changed: «не вышло», the row says why
                    await self._leave(await self._get(job_id))  # ВО25: a trial that waits has its block written
            else:  # paused - or, a trial stopped before it began (34.5), added again
                await self._set(job_id, status=wanted, error="")
        except _Deferred as exc:  # 48.9в: the card is a senior's; 48.9б4: a game was on it - the trial waits for it
            # still, nothing failed
            deferred = True
            log.info("install %s: its trial put off (%s); tried again once the card is still", job_id,
                     str(exc) or "a senior on the card")  # fmt: skip
            self._quiet.add(job_id)
            await self._set(job_id, status="trialwait", error="")
        except (hf.HubError, InstallError, llama_config.ConfigError, GGUFError, OSError) as exc:
            log.info("install %s failed: %s", job_id, exc)
            await self._set(job_id, status="failed", error=str(exc))
        finally:
            # started in `_card`: told again until it ends (ВО89: cancelled once and never waited for, a lost cancel
            # left it looking at the card for good)
            await cancelling.ended(self._seeing, limit_s=LEFT_S)
            self._played = self._seeing = None
            self.forcible.discard(job_id)
            if not deferred:
                self._forced.discard(job_id)
            self.card.give(TRIAL)  # taken in `_card`: the trial has ended, or never began
            self._cancel.pop(job_id, None)
            self.speed.pop(job_id, None)

    async def _engine_wait(self, job_id: str, cancel: threading.Event) -> None:
        """Until the engine on its way is in (39.3): a model downloaded before llama-swap waits «в очереди», with
        why; an engine that did not come leaves the config's own refusal to _configure."""
        while self.engine_coming():
            if cancel.is_set():
                raise hf.Cancelled()
            if (await self._get(job_id))["error"] != tr(ENGINE_WAIT):
                await self._set(job_id, status="queued", error=tr(ENGINE_WAIT))
            await asyncio.sleep(ENGINE_WAIT_S)

    async def _card(
        self, job_id: str, cancel: threading.Event, *, chats: bool = False, background: bool = False
    ) -> None:
        """Until the graphics card is the trial's (34.4): a local model is asked (48.9а: the card's count - a chat's
        turn, the editor's completion, an outside client; a cloud chat is not on the card) or the Studio holds the
        card (47.1) - its model would be swapped out in the middle of the answer or the picture. Tuning holding it is
        stopped (48.9б1: a trial before tuning) - llama-bench runs past llama-swap, and two models at once filled the
        memory (2026-11-08) - and the card is the trial's once it lets go. The card is taken in the same step these are
        looked at in - no `await` between them, a Studio's job came in between (stage 48's review, finding 2) - and held
        to the trial's end (`_run`). `chats` - a picture or video model's trial holds it from local chats too (2б): they
        wait at the gate. Never the two waiting for each other: a local request is waited for only while the card is
        not held, a chat waits only while it is. A chat model's trial does not hold it from chats - its own request
        goes through that gate. Meanwhile «ждёт пробного запуска». A senior stops the trial (48.9в, `_stop_trial`);
        stopped, it is background work (`background`): it waits for the card still for QUIET_S (48.9б2) - not as soon
        as the chat ends, or the models go to and fro on each message. A game on the card (48.9б5): nothing is loaded
        beside it - the trial, by the person's button too, waits for the card still, and says why. «Запустить сейчас»
        (portion 11, `now`) - none of these is waited for, and the answer is taken beside them."""
        quiet = Quiet(self.card) if background else None
        while True:
            forced = job_id in self._forced  # the person's «Запустить сейчас» (portion 11)
            other = None if forced else self.card.other()  # a game, another program's model (after 45.5)
            if forced:
                quiet = None
            elif quiet is None and other:  # 48.9б5: its answer would not be taken (48.9б4) - not loaded
                quiet = Quiet(self.card)
            if (quiet.look() if quiet is not None else not self.card.asked) and self.card.try_take(
                    TRIAL, chats=chats, stop=self._stop_trial):  # fmt: skip
                break
            if cancel.is_set():
                raise hf.Cancelled()
            # waiting for the person's card (48.9д), a game to end (48.9б5), another's model to go - and why, by name
            why = tr(GIVEN_WORDS) if self.card.given else card_words(other)
            # «Запустить сейчас» is offered while it waits for those or for the quiet - not for the person's card, a
            # chat or the Studio: they go first still
            can = not forced and not self.card.given and (bool(other) or quiet is not None)
            offered = job_id in self.forcible
            if can:
                self.forcible.add(job_id)
            else:
                self.forcible.discard(job_id)
            found = await self._get(job_id)
            if found["status"] != "trialwait" or found["error"] != why:
                await self._set(job_id, status="trialwait", error=why)
            elif can != offered:
                await self._publish(job_id)
            if why:
                self._card_said[job_id] = why
            await asyncio.sleep(CARD_WAIT_S)
        self._deferring = False  # before any `await`: a stop said from now on is this trial's
        self._quiet.discard(job_id)
        self.forcible.discard(job_id)
        # 48.9б4: a game on the card from now on - no verdict; looked at beside it. Not for one the person started
        # by «Запустить сейчас»: its answer is taken
        self._played = None if job_id in self._forced else Played(self.card)
        if self._played is not None:
            self._seeing = asyncio.create_task(self._played.watch(CARD_WAIT_S))
        if (await self._get(job_id))["error"] in (tr(GIVEN_WORDS), self._card_said.pop(job_id, None)):  # the card is
            await self._set(job_id, error="")  # the trial's: no longer waiting

    def _going(self, job_id: str) -> None:
        """«Отменить» said while the worker wrote the install into llama-swap's config or tried it (the audit of
        internal errors, ВО69: nobody there looked at it - the install ended «done», the cancel was lost): heard here,
        where nothing is half-written - the block written, a trial's question answered or let go (`cancel`). `_run`
        then takes the block out and the files away (`_leave`). A pause is not said there; the hub's stop lets the
        trial end as before."""
        if self._wanted.get(job_id) == "cancelled":
            raise hf.Cancelled()

    def _stop_trial(self) -> None:
        """A senior needs the card (48.9в: a chat, the Studio, any local request): the trial going on stops - its
        question let go (a video's job cancelled in the engine), a config being written first written whole."""
        if self._deferring:
            return
        self._deferring = True
        if self._asking is not None:
            self._asking.cancel()

    async def _attempt(self, asked: Coroutine[Any, Any, dict[str, Any]]) -> dict[str, Any]:
        """One question of the trial - let go when a senior stops it (48.9в): `_Deferred`. Its answer, or its failure,
        is not taken when a game was on the card meanwhile (48.9б4): `_Deferred` too - no try written, no smaller
        settings, no verdict; the trial waits for the card still."""
        if self._deferring:
            asked.close()
            raise _Deferred
        task = self._asking = asyncio.ensure_future(asked)
        try:
            answer = await task
        except asyncio.CancelledError:
            current = asyncio.current_task()
            if task.cancelled() and not (current is not None and current.cancelling()):
                if self._deferring:
                    raise _Deferred from None
                raise hf.Cancelled() from None  # the question's other one to let it go: «Отменить» (ВО69, `cancel`)
            raise
        except Exception:
            self._unless_played()
            raise
        finally:
            self._asking = None
        self._unless_played()
        return answer

    def _unless_played(self) -> None:
        if self._played is not None and self._played.look():
            raise _Deferred("a game was on the card")

    def _reporter(self, job_id: str, base: int, total: int) -> Callable[[int], None]:
        loop = asyncio.get_running_loop()

        def report(done: int) -> None:  # in the download's thread
            now = time.monotonic()
            when, before = self._shown.get(job_id, (0.0, 0))
            if now - when < PROGRESS_S:
                return
            if when:
                self.speed[job_id] = max(base + done - before, 0) / (now - when)
            self._shown[job_id] = (now, base + done)
            loop.call_soon_threadsafe(self._send, job_id, base + done, total)

        return report

    def _send(self, job_id: str, done: int, total: int, words: str = "") -> None:
        task = asyncio.create_task(self._report(job_id, done, total, words))
        self._sending.add(task)
        task.add_done_callback(self._sending.discard)
        mine = self._progress.setdefault(job_id, set())
        mine.add(task)
        task.add_done_callback(mine.discard)

    async def _report(self, job_id: str, done: int, total: int, words: str = "") -> None:
        """A download's progress into the base and the window. It never takes the count back (the audit of internal
        errors, ВО78): it comes from a task of its own, and one that reached the base after the install's own word -
        `_set(done_bytes=…)`, exact - wrote its smaller count over it: «done» at 80 %. The window gets the kept one.
        The install's end waits for the job's ones still on their way besides (`_reported`, M2.2's CI)."""

        def lift(conn) -> int:
            conn.execute("UPDATE model_installs SET done_bytes = MAX(done_bytes, ?), updated_at = ? WHERE id = ?",
                         (done, utc_now(), job_id))  # fmt: skip
            row = conn.execute("SELECT done_bytes FROM model_installs WHERE id = ?", (job_id,)).fetchone()
            return row["done_bytes"] if row else done

        done = await self._db.acall(lift)
        end = self._engine_end.get(job_id)  # the engine from GitHub on its way: how much of it is left (after 0.1.16)
        shown = {"id": job_id, "done_bytes": done, "total_bytes": total, "speed": round(self.speed.get(job_id, 0.0)),
                 "engine_left": max(end - done, 0) if end is not None else 0,
                 **({"words": words} if words else {})}  # fmt: skip
        await self._bus.publish("install.progress", shown, persist=False)

    async def _download(self, found: dict[str, Any], cancel: threading.Event) -> None:
        job_id, files = found["id"], found["files"]
        folder = Path(found["folder"])
        await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(_check_rooms, folder, files)
        await self._set(job_id, status="downloading", error="")
        if "had_bytes" not in (found.get("plan") or {}):
            # what of it lay on the disk before its first byte came - parts it shares with another model (47.3),
            # files left by an install before it - counts as done at once: the window says so (the user, 2026-12-10:
            # «при нажатие на установить оно магическим образом полняется на 50 процентов»). Written down once: a
            # download going on after a pause has its own files there
            found["plan"] = {**(found.get("plan") or {}), "had_bytes": await asyncio.to_thread(_had, folder, files)}
            await self._set(job_id, plan=found["plan"])
        done = sum(f["size"] for f in files if f["done"])
        try:
            for at, f in enumerate(files):
                dest = _dest(folder, f)  # ВО28: of a checked name only - one kept from before ends here, in words
                whole = await asyncio.to_thread(_whole, dest, f["size"])
                if f["done"] and whole:
                    continue
                if whole:  # got its name only once its sha256 matched
                    f["done"] = True
                else:
                    await asyncio.to_thread(_real_dest, folder, f)  # ВО28: inside the folder on the disk too
                    await asyncio.to_thread(dest.parent.mkdir, parents=True, exist_ok=True)  # the engines' downloads
                    if f["role"] == "engine":  # GitHub's archives, before the model's files: their own time
                        self._engine_end[job_id] = done + sum(g["size"] for g in files[at:] if g["role"] == "engine"
                                                              and not g["done"])  # fmt: skip
                    else:
                        self._engine_end.pop(job_id, None)
                    await self._fetch(found, f, dest, done, cancel)
                done += f["size"]
                f["done"] = True
                await self._set(job_id, files=files, done_bytes=done)
        finally:
            self._engine_end.pop(job_id, None)

    async def _fetch(self, found: dict[str, Any], f: dict[str, Any], dest: Path, base: int,
                     cancel: threading.Event) -> None:  # fmt: skip
        # a picture model's file names its repository and commit; the engine's archive is GitHub's (no token there)
        repo, revision = f.get("repo") or found["repo"], f.get("revision") or found["revision"]
        url = f.get("url") or hf.file_url(repo, f["path"], revision)
        progress = hf.Progress()
        report = self._reporter(found["id"], base, found["total_bytes"])
        broken = 0
        for attempt in range(len(RETRIES_S) + 1):
            try:
                if not f.get("url") and hf.sha256_of(f.get("sha256")) is None:
                    # not known: Hugging Face hid it from a look without the token - 0.1.17 kept its asterisks (the fix
                    # after 0.1.17). Asked at the file's commit with the token; kept with the file once it is down
                    async with httpx.AsyncClient(timeout=30.0) as http:
                        f["sha256"] = (await hf.sums(http, repo, revision, self.token())).get(f["path"])
                await asyncio.to_thread(hf.download, url, dest, size=f["size"], sha256=f.get("sha256"),
                                        token=None if f.get("url") else self.token(), report=report, cancel=cancel,
                                        progress=progress)  # fmt: skip
                return
            except hf.HubError as exc:
                broken += exc.status == 409
                if exc.status in (403, 404, 429) or broken > 1 or attempt == len(RETRIES_S):
                    raise
                wait = RETRIES_S[attempt]
                await self._set(found["id"], error=tr("{error} — новая попытка через {wait} с", error=exc, wait=wait))
                if await asyncio.to_thread(cancel.wait, wait):
                    raise hf.Cancelled() from exc
                await self._set(found["id"], error="")

    async def _configure(self, found: dict[str, Any]) -> bool:
        """The model's block in llama-swap's config, with launch settings for this computer; whether llama-swap
        answered (and read it)."""
        job_id = found["id"]
        await self._set(job_id, status="configuring", error="")
        folder = Path(found["folder"])
        model_file = _dest(folder, next(f for f in found["files"] if f["role"] == "model"))  # ВО28: a checked name's
        lens = next((f for f in found["files"] if f["role"] == "mmproj"), None)
        lens_file = _dest(folder, lens) if lens else None
        info = await asyncio.to_thread(model_info, model_file)
        size = sum(f["size"] for f in found["files"] if f["role"] == "model")
        plan = launch_plan(info, size, self.space(), mmproj=lens["size"] if lens else 0)
        path = llama_config.config_path()
        async with llama_config.writing():  # 34.4: no other writer between this read and llama-swap's reread
            text = await asyncio.to_thread(config_text)
            model_id = found["model_id"]
            if model_id in llama_config.model_blocks(text):
                if _ours(text, model_id, job_id):
                    text = llama_config.remove_model(text, model_id)  # an earlier try of this install: written anew
                else:
                    model_id = llama_config.free_id(text, model_id)  # someone else's model took the name meanwhile
            block = _block(found, model_id, llama_config.server_command(text), model_file, lens_file, plan)
            new = llama_config.add_model(text, model_id, block)
            backup = await asyncio.to_thread(llama_config.write, path, new)
            ok, problem = await llama_config.reloaded(self._url, list(llama_config.model_blocks(new)))
            if not ok and problem != tr(llama_config.NOT_ANSWERING):
                await asyncio.to_thread(llama_config.restore, path, backup)
                raise InstallError(tr("llama-swap не принял новую модель ({problem}) — конфиг возвращён",
                                      problem=problem), 502)  # fmt: skip
        await self._set(job_id, model_id=model_id, plan={**plan, "info": info})
        await self._sync()
        await self._bus.publish("llama.config", {"model_id": model_id, "installed": True, "backup": backup.name})
        return ok

    async def _try(self, found: dict[str, Any], reachable: bool) -> None:
        """The trial run: the model answers one question; when it does not start, smaller settings and again."""
        job_id, model_id = found["id"], found["model_id"]
        client = self._clients.get(job_id)
        if not reachable or self.trial is None or client is None:
            why = tr("llama-swap не отвечает — модель проверится при первом разговоре") if not reachable else \
                tr("проверка запуска не выполнялась")  # fmt: skip
            await self._set(job_id, status="done", trial={"skipped": why})
            self._done(model_id)
            return
        await self._set(job_id, status="trial")
        plan = {k: v for k, v in found["plan"].items() if k != "info"}
        tries: list[dict[str, Any]] = []
        result: dict[str, Any] = {}
        stopping_since: float | None = None
        while True:
            model = await self._model(model_id)
            if model is None:
                result = {"ok": False, "error": tr("хаб не видит модель в списке llama-swap")}
            else:
                try:
                    with named(TRIAL):  # its request at the gate is the trial's (48.9а)
                        result = await self._attempt(self.trial(model, client))
                except _Deferred, hf.Cancelled:
                    raise
                except Exception as exc:  # the check's own refusal (HTTPException) or a provider's trouble
                    result = {"ok": False, "error": str(getattr(exc, "detail", "") or exc)}
            self._going(job_id)  # ВО69: a cancel said meanwhile - not judged, not tried smaller
            if model is not None and not result.get("ok") and RELOADING in (result.get("error") or ""):
                # (portion 7) llama-swap stopping its models, not these settings failing: 14.11 three models of ten
                # added from the disk got half their context so. The same settings again; all the while - no verdict
                stopping_since = stopping_since or time.monotonic()
                if time.monotonic() - stopping_since < TRIAL_RELOAD_S:
                    if self._deferring:
                        raise _Deferred
                    await asyncio.sleep(TRIAL_RELOAD_RETRY_S)
                    continue
                skipped = tr("llama-swap всё время останавливал модели (перечитывал файл) — модель проверится при "
                             "первом разговоре")  # fmt: skip
                await self._set(job_id, status="done", plan={**found["plan"], **plan},
                                trial={"tries": tries, "skipped": skipped})  # fmt: skip
                self._done(model_id)
                return
            stopping_since = None
            tries.append({"context": plan["context"], "gpu_layers": plan["gpu_layers"], "ok": bool(result.get("ok")),
                          "seconds": result.get("seconds"), "error": result.get("error") or ""})  # fmt: skip
            if result.get("ok") or model is None or llama_config.hopeless(result.get("error") or ""):
                break  # 0.1.12: llama.cpp's own words say smaller settings would not start it either
            plan = smaller(plan)
            if plan is None:
                break
            if self._deferring:  # 48.9в: stopped - not smaller settings for it
                raise _Deferred
            await self._relaunch(model_id, plan)
            self._going(job_id)  # ВО69: one said while the smaller settings were written - no question with them
        if result.get("ok"):
            await self._set(job_id, status="done", plan={**found["plan"], **plan}, trial={
                "seconds": result.get("seconds"), "tok_s": result.get("tok_s"), "ttft_s": result.get("ttft_s"),
                "tries": tries, "where": plan["where"]})  # fmt: skip
            self._done(model_id)
            return
        await self._withdraw(model_id)
        await self._set(job_id, status="failed", trial={"tries": tries}, error=await self._not_started(result))

    async def _configure_pictures(self, found: dict[str, Any]) -> bool:
        """A picture model's block (and, with the first one, the engine unpacked and named in the `sd_server` macro);
        whether llama-swap answered (and read it)."""
        job_id = found["id"]
        await self._set(job_id, status="configuring", error="")
        folder = Path(found["folder"])
        async with llama_config.writing():  # 34.4: no other writer between this read and llama-swap's reread
            text = await asyncio.to_thread(config_text)
            engine = [f for f in found["files"] if f["role"] == "engine"]
            for build in dict.fromkeys(f["build"] for f in engine):  # the card's, the processor's (29.4в)
                parts = [f for f in engine if f["build"] == build]
                macro = SD_MACRO if build == found["plan"].get("build") else SD_CPU_MACRO
                if sd_server(text, macro) is not None:  # 47.9: one queued beside the first that brought it - its
                    continue  # files are another model's running sd-server's now; Windows refuses writing over them
                target = engines_home() / "stable-diffusion.cpp" / f"{parts[0]['tag']}-{build}"
                try:
                    for f in parts:
                        await asyncio.to_thread(engines.unpack, _dest(folder, f), target)
                    server = engines.sd_server_in(target, build)
                except engines.EngineError as exc:
                    raise InstallError(str(exc), 502) from exc
                text = llama_config.with_macro(text, macro, engines.macro_of(server))  # ВО22: an apostrophe in it
            if sd_server(text) is None:
                raise InstallError(tr("в config.yaml нет движка картинок (sd-server) — поставьте модель заново"))
            # (52.7 live, «Добавить звук») its own block written again under the same name: llama-swap names the
            # model before it has reread the file and after alike, and the trial came while it was rereading - «group
            # is shutting down». The block is taken out first and the model seen gone: llama-swap has reread; then it
            # is written back as a new one
            path, first = llama_config.config_path(), None
            mine = [
                b
                for b in (found["model_id"], f"{found['model_id']}-cpu")
                if b in llama_config.model_blocks(text) and _ours(text, b, job_id)
            ]
            if mine:
                for block_id in mine:
                    text = llama_config.remove_model(text, block_id)
                first = await asyncio.to_thread(llama_config.write, path, text)
                await llama_config.reloaded(self._url, list(llama_config.model_blocks(text)), gone=mine)
            blocks = [(found["model_id"], SD_MACRO, tr("{name}, установлена AFO: рисует картинки.", name=found["name"]),
                       found["name"])]  # fmt: skip
            video = found["plan"].get("kind") == "video"  # a video on the processor: hours - no block there (29.8)
            if not video and found["plan"].get("build") != "cpu" and sd_server(text, SD_CPU_MACRO) is not None:
                blocks.append((f"{found['model_id']}-cpu", SD_CPU_MACRO, tr(
                    "{name}, установлена AFO: рисует картинки процессором, когда видеокарта не может.",
                    name=found["name"]), tr("{name} — на процессоре", name=found["name"])))  # fmt: skip
            ids, flags = [], flags_now(found["plan"], await asyncio.to_thread(picture_sets), found["files"])
            for wanted, macro, description, name in blocks:
                block_id = wanted
                if block_id in llama_config.model_blocks(text):
                    if _ours(text, block_id, job_id):
                        text = llama_config.remove_model(text, block_id)
                    else:
                        block_id = llama_config.free_id(text, block_id)
                block = llama_config.sd_block(
                    block_id,
                    name=name,
                    description=description,
                    server=f"${{{macro}}}",
                    files=block_files(found["files"], folder),
                    flags=flags,
                    metadata={
                        "source": f"huggingface.co/{found['repo']}",
                        "license": found["license"] or "?",
                        "localchat_install": job_id,
                    },
                )
                text = llama_config.add_model(text, block_id, block)
                ids.append(block_id)
            model_id, cpu_id = ids[0], (ids[1] if len(ids) > 1 else "")
            new = text
            backup = await asyncio.to_thread(llama_config.write, path, new)
            ok, problem = await llama_config.reloaded(self._url, list(llama_config.model_blocks(new)))
            if not ok and problem != tr(llama_config.NOT_ANSWERING):
                await asyncio.to_thread(llama_config.restore, path, first or backup)  # as it was before all this
                raise InstallError(tr("llama-swap не принял новую модель ({problem}) — конфиг возвращён",
                                      problem=problem), 502)  # fmt: skip
        await self._set(job_id, model_id=model_id,
                        plan={**found["plan"], "flags": flags, **({"cpu": cpu_id} if cpu_id else {})})  # fmt: skip
        await self._bus.publish("llama.config", {"model_id": model_id, "installed": True, "backup": backup.name})
        return ok

    async def _try_picture(self, found: dict[str, Any], reachable: bool) -> None:
        """The trial picture: one small picture through llama-swap; a blank one does not count (hub/visual.py). Not on
        the card - on the processor (29.4в): then the model's pictures begin there on this computer."""
        job_id, model_id, cpu_id = found["id"], found["model_id"], found["plan"].get("cpu") or ""
        if not reachable:
            await self._set(job_id, status="done", trial={"skipped": tr("llama-swap не отвечает — модель проверится "
                                                                        "при первой картинке")})  # fmt: skip
            return
        await self._set(job_id, status="trial")
        if found["plan"].get("kind") == "video":  # a short video (29.8а)
            plan = found["plan"]
            if plan.get("build") == "metal" and visual.cpu_decoder(plan.get("flags") or []):
                await self._set(job_id, status="done", trial={"skipped": tr(visual.MAC_DECODER)})
                return
            only_picture = "text" not in (found["plan"].get("modes") or ["text"])  # (48.5) its trial: AFO's own frame
            result = await self._attempt(visual.trial_video(self._url, model_id, clip=found["plan"].get("clip"),
                                                            picture=only_picture, card=self.card))  # fmt: skip
            self._going(job_id)  # ВО69: a cancel said meanwhile
            if result["ok"]:
                await self._set(job_id, status="done", trial={"seconds": result["seconds"], "frames": result["frames"]})
                return
            await self._withdraw(model_id)
            await self._set(job_id, status="failed", error=tr(
                "модель скачана, но пробное видео не вышло: {error}. Файлы остались — «Повторить» попробует снова; или "
                "удалите", error=result["error"]))  # fmt: skip
            return
        result = await self._attempt(visual.trial(self._url, model_id))
        self._going(job_id)  # ВО69: a cancel said meanwhile
        on_cpu = await self._attempt(visual.trial(self._url, cpu_id)) if not result["ok"] and cpu_id else None
        self._going(job_id)
        if result["ok"] or (on_cpu and on_cpu["ok"]):
            # a picture on the card starts the ladder afresh; one only on the processor - pictures begin there
            rules = {model_id: {}} if result["ok"] else {model_id: {"instead": cpu_id}}
            here = visual.computer(await asyncio.to_thread(self.machine))
            await self._db.acall(lambda conn: visual.remember(conn, here, rules))
            drawn = result if result["ok"] else on_cpu
            await self._set(job_id, status="done", trial={"seconds": drawn["seconds"], "size": drawn["size"],
                                                          **({} if result["ok"] else {"where": "cpu"})})  # fmt: skip
            return
        await self._withdraw(model_id, cpu_id)
        error = result["error"] if on_cpu is None else tr("{card}; на процессоре — тоже: {cpu}", card=result["error"],
                                                          cpu=on_cpu["error"])  # fmt: skip
        await self._set(job_id, status="failed", trial={"seconds": result.get("seconds")},
                        error=tr("модель скачана, но пробная картинка не вышла: {error}. Файлы остались — "
                                 "«Повторить» попробует снова; или удалите", error=error))  # fmt: skip

    def _strata_reporter(self, job_id: str, total: int) -> Callable[[str, float | None, str], None]:
        """Strata's steps into the window (45.2в): the model's download share as bytes of its size - never back, its
        later steps start at 0 - and Strata's own words (English: its own) beside it."""
        loop = asyncio.get_running_loop()
        shown: dict[str, Any] = {"done": 0, "at": 0.0, "words": ""}

        def report(stage: str, pct: float | None, text: str) -> None:  # in the preparation's thread
            if stage == "model" and pct is not None:
                shown["done"] = max(shown["done"], int(total * min(float(pct), 100.0) / 100))
            now = time.monotonic()
            if text == shown["words"] and now - shown["at"] < PROGRESS_S:
                return
            shown.update(at=now, words=text)
            loop.call_soon_threadsafe(self._send, job_id, shown["done"], total, text)

        return report

    async def _prepare_strata(self, found: dict[str, Any], cancel: threading.Event) -> None:
        """(45.2в) Strata downloads the model into the install's folder and prepares it - nothing loaded, the card
        free meanwhile; «Приостановить» stops it and «Продолжить» goes on where its download stopped (Strata's own)."""
        job_id, folder = found["id"], Path(found["folder"])
        await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
        await self._set(job_id, status="downloading", error="")
        report = self._strata_reporter(job_id, found["total_bytes"])
        settings = {k: found["plan"][k] for k in strata.SETTINGS if k in found["plan"]}  # 45.1в: the person's
        try:
            prepared = await asyncio.to_thread(strata.prepare, strata.home(), found["plan"]["strata"], folder,
                                               report=report, cancel=cancel, settings=settings)  # fmt: skip
        except strata.StrataError as exc:
            if cancel.is_set():
                raise hf.Cancelled() from exc
            raise InstallError(str(exc), 502) from exc
        await self._set(job_id, done_bytes=found["total_bytes"], plan={**found["plan"], **prepared})

    async def _configure_strata(self, found: dict[str, Any]) -> bool:
        """(45.2в) The model's block: Strata's `serve` of the run config it prepared, with its own folders (strata.
        serve_env); whether llama-swap answered (and read it)."""
        job_id, plan = found["id"], found["plan"]
        await self._set(job_id, status="configuring", error="")
        base, path = strata.home(), llama_config.config_path()
        async with llama_config.writing():  # 34.4: no other writer between this read and llama-swap's reread
            text = await asyncio.to_thread(config_text)
            model_id = found["model_id"]
            if model_id in llama_config.model_blocks(text):
                if _ours(text, model_id, job_id):  # an earlier try of this install, or its earlier settings (45.1в):
                    text = llama_config.remove_model(text, model_id)  # written anew - and the model let go, the
                    await self._unload(model_id)  # trial is of the new run config
                else:
                    model_id = llama_config.free_id(text, model_id)  # someone else's model took the name meanwhile
            chosen = {k: plan[k] for k in ("kv", "parallel", "drafting") if k in plan}  # 45.1в: the window reads them
            block = llama_config.strata_block(
                model_id,
                name=found["name"],
                description=tr("{name}, установлена AFO: работает через Strata.", name=found["name"]),
                command=strata.command(base),
                profile=plan["config"],
                env=await asyncio.to_thread(strata.serve_env, base),
                context=plan["context"],
                ttl=SPLIT_TTL_S,  # its experts in the RAM and the card almost whole: let go when not asked
                metadata={**chosen, "source": f"github.com/{strata.REPO}", "license": "?", "localchat_install": job_id},
            )
            new = llama_config.add_model(text, model_id, block)
            backup = await asyncio.to_thread(llama_config.write, path, new)
            # (45.5) the same name written anew (other settings, the earlier ones back): llama-swap lists it before it
            # has read the file too - it has read it once it passes on this block's own metadata
            expected = {"context": plan["context"], **{k: chosen.get(k) for k in ("kv", "parallel", "drafting")}}
            ok, problem = await llama_config.reloaded(self._url, list(llama_config.model_blocks(new)),
                                                      meta=(model_id, expected), timeout_s=STRATA_RELOAD_S)  # fmt: skip
            if not ok and problem != tr(llama_config.NOT_ANSWERING):
                await asyncio.to_thread(llama_config.restore, path, backup)
                raise InstallError(tr("llama-swap не принял новую модель ({problem}) — конфиг возвращён",
                                      problem=problem), 502)  # fmt: skip
        await self._set(job_id, model_id=model_id)
        await self._sync()
        await self._bus.publish("llama.config", {"model_id": model_id, "installed": True, "backup": backup.name})
        return ok

    async def _try_strata(self, found: dict[str, Any], reachable: bool) -> None:
        """(45.2в) The trial: the model answers one question through llama-swap. No smaller settings to try - Strata
        chose them - and no tuning or draft afterwards (its own engine guesses ahead). Other settings (45.1в) that do
        not start: the earlier ones back (`_strata_back`), the model stays."""
        job_id, model_id = found["id"], found["model_id"]
        client = self._clients.get(job_id)
        if not reachable or self.trial is None or client is None:
            why = tr("llama-swap не отвечает — модель проверится при первом разговоре") if not reachable else \
                tr("проверка запуска не выполнялась")  # fmt: skip
            result: dict[str, Any] = {"skipped": why}
        else:
            await self._set(job_id, status="trial")
            model = await self._model(model_id)
            if model is None:
                result = {"ok": False, "error": tr("хаб не видит модель в списке llama-swap")}
            else:
                try:
                    with named(TRIAL):  # its request at the gate is the trial's (48.9а)
                        result = await self._attempt(self.trial(model, client))
                except _Deferred, hf.Cancelled:
                    raise
                except Exception as exc:  # the check's own refusal (HTTPException) or a provider's trouble
                    result = {"ok": False, "error": str(getattr(exc, "detail", "") or exc)}
            self._going(job_id)  # ВО69: a cancel said meanwhile
        was = found["plan"].get("was")
        if result.get("ok") or "skipped" in result:
            if was:  # 45.1в: the new run config stays; the earlier one, under another name, goes
                base = strata.home()
                await asyncio.to_thread(strata.drop_kept, base, was["config"])
                if Path(was["config"]) != Path(found["plan"]["config"]):
                    await asyncio.to_thread(strata.forget, base, {"config": was["config"],  # 45.5: its profile too
                                                                  "profile": was.get("profile", "")})  # fmt: skip
            trial = result if "skipped" in result else {k: result.get(k) for k in ("seconds", "tok_s", "ttft_s")}
            await self._set(job_id, status="done", error="", trial=trial,
                            plan={k: v for k, v in found["plan"].items() if k != "was"})  # fmt: skip
            return
        if was:
            await self._strata_back(found, result.get("error") or "")
            return
        await self._withdraw(model_id)
        await self._set(job_id, status="failed", error=await self._not_started(result))

    async def _not_started(self, result: dict[str, Any]) -> str:
        """Why a model downloaded did not start, in words. (stage 95.5) The engine this card cannot run - a CUDA 13
        on a card before 7.5 - is said so: «файл повреждён, слишком новый» led the person astray (Quadro P2000)."""
        unfit = None
        if self.engine_unfit is not None:
            try:
                unfit = await self.engine_unfit()
            except Exception:
                log.exception("whether the engine fits the card was not looked at")
        if unfit:
            return tr("модель скачана, но не запустилась: движок не умеет эту видеокарту ({why}). AFO сам ставит "
                      "подходящий — когда он встанет, нажмите «Повторить»", why=unfit["why"])  # fmt: skip
        return tr("модель скачана, но не запустилась: {error}. Файлы остались — «Повторить» попробует снова; или "
                  "удалите", error=result.get("error") or tr("нет ответа"))  # fmt: skip

    async def strata_settings(self, model_id: str, changes: dict[str, Any], client: Any) -> dict[str, Any]:
        """(45.1в) A model AFO installed through its Strata, with other settings - Strata's own (strata.checked: the
        context, the KV format, requests at once, the drafter), not the command's flags: Strata prepares its run
        config again, then the card and one trial question as an install's. Ones that do not start - the earlier
        back, said in words. The person's own Strata models keep their settings to Strata (the window: ttl only)."""
        row = next((r for r in await self._db.acall(installed) if r["model_id"] == model_id
                    and r["plan"].get("engine") == runtimes.STRATA), None)  # fmt: skip
        if row is None:
            raise InstallError(tr("«{model}» ставил не AFO через Strata — её настройки меняет сама Strata",
                                  model=model_id), 404)  # fmt: skip
        try:
            wanted = strata.checked(changes)
        except strata.StrataError as exc:
            raise InstallError(str(exc), 422) from exc
        plan = row["plan"]
        now = {k: plan[k] for k in strata.SETTINGS if k in plan}
        if {**now, **wanted} == now:
            return row
        await asyncio.to_thread(strata.keep, strata.home(), plan["config"])
        was = {**now, "config": plan["config"], "profile": plan.get("profile", "")}
        self.card.let_go(model_id)  # as removing it does (48.9г): the Studio's job, tuning working with it - stopped
        await self._unload(model_id)
        self._clients[row["id"]] = client
        await self._set(row["id"], status="queued", error="", plan={**plan, **wanted, "was": was})
        self._kick()
        return await self._get(row["id"])

    async def _strata_back(self, found: dict[str, Any], error: str) -> None:
        """(45.1в) Other settings that did not start or were not prepared: the run config as it was, the block
        written with it, the model as it was - and why, in words."""
        job_id, plan, was = found["id"], found["plan"], found["plan"]["was"]
        base = strata.home()
        await asyncio.to_thread(strata.put_back, base, was["config"])
        if plan.get("config") and Path(plan["config"]) != Path(was["config"]):  # another context: its own name
            await asyncio.to_thread(strata.forget, base, {"config": plan["config"],  # 45.5: its profile too
                                                          "profile": plan.get("profile", "")})  # fmt: skip
        back = {k: v for k, v in plan.items() if k not in (*strata.SETTINGS, "was")} | was
        await self._set(job_id, plan=back)
        with contextlib.suppress(InstallError, llama_config.ConfigError):
            await self._configure_strata(await self._get(job_id))
        await self._set(job_id, status="done", error=tr(
            "новые настройки Strata не запустились: {error}. Модель работает с прежними",
            error=error or tr("нет ответа")))  # fmt: skip

    def _done(self, model_id: str) -> None:
        if self.on_done is not None:
            self.on_done(model_id)

    async def _model(self, model_id: str) -> dict[str, Any] | None:
        for _ in range(5):
            model = await self._db.acall(lambda conn: store.get_model(conn, f"llama-swap/{model_id}"))
            if model is not None and model["enabled"]:
                return model
            await self._sync()
            await asyncio.sleep(0.5)
        return None

    async def _relaunch(self, model_id: str, plan: dict[str, Any]) -> None:
        """The trial's smaller settings written, and waited for until llama-swap has read them - as the window's own
        write is (api/llama.py `_verify`; the audit of internal errors, ВО88): by the context its list tells, when the
        write changed it; else not sooner than llama-swap could have looked at the file (WATCH_S). The layers taken
        off with the same context (`smaller`'s second step) were waited for by that context - the old file told it
        already, «read» came at once, and the next try met the model with its old `-ngl 99`: «не запустилась», and
        `--fit on` never tried. Nothing changed - nothing written."""
        path = llama_config.config_path()
        async with llama_config.writing():
            text = await asyncio.to_thread(config_text)
            changes = {"context": plan["context"], "gpu_layers": plan["gpu_layers"], "ttl": plan["ttl"]}
            new = llama_config.edit(text, model_id, changes)
            if new == text:
                return
            await asyncio.to_thread(llama_config.write, path, new)
            told = llama_config.told_context(new, model_id)
            new_told = told is not None and told != llama_config.told_context(text, model_id)
            context = (model_id, told) if new_told else None
            await llama_config.reloaded(self._url, list(llama_config.model_blocks(new)), context,
                                        watch_s=0.0 if context else llama_config.WATCH_S)  # fmt: skip
        await self._sync()

    async def _withdraw(self, *model_ids: str) -> None:
        """A model that would not start leaves the config (its files stay) - a picture model with its block on the
        processor."""
        path = llama_config.config_path()
        async with llama_config.writing():
            text = new = await asyncio.to_thread(config_text)
            gone = [m for m in model_ids if m and m in llama_config.model_blocks(new)]
            for model_id in gone:
                new = llama_config.remove_model(new, model_id)
            if new == text:
                return
            await asyncio.to_thread(llama_config.write, path, new)
            # (the live check of 2026-12-07) until llama-swap names them no more - else the list keeps them
            await llama_config.reloaded(self._url, list(llama_config.model_blocks(new)), gone=gone)
        await self._sync()


def _setting(conn, key: str) -> dict[str, Any]:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    value = json.loads(row["value"]) if row else {}
    return value if isinstance(value, dict) else {}


def _put_setting(conn, key: str, value: Any) -> None:
    conn.execute("INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET "
                 "value = excluded.value, updated_at = excluded.updated_at",
                 (key, json.dumps(value, ensure_ascii=False), utc_now()))  # fmt: skip


def _views(text: str) -> list[dict[str, Any]]:
    """The config's llama.cpp models the window edits, as model_view reads them."""
    out = []
    for model_id in llama_config.model_blocks(text):
        with contextlib.suppress(llama_config.ConfigError):
            view = llama_config.model_view(text, model_id)
            if runtimes.edits(view):
                out.append(view)
    return out


def _without_lost_drafts(text: str) -> tuple[str, list[str]]:
    """The config with guessing ahead off for each model whose draft model's file is not on the disk (blocking: in a
    thread); the models changed."""
    changed = [v["id"] for v in _views(text) if v["spec"]["draft"] and not Path(v["spec"]["draft"]).is_file()]
    for model_id in changed:
        text = llama_config.edit(text, model_id, {"spec_type": "none"})
    return text, changed


def _delete_draft(path: Path) -> None:
    """A draft's file and what is left of its download."""
    for each in hf.left_of(path):
        each.unlink(missing_ok=True)
    path.unlink(missing_ok=True)


def config_text() -> str:
    path = llama_config.config_path()
    try:
        return llama_config.read(path)
    except OSError as exc:
        raise InstallError(tr("нет конфига llama-swap ({path}): сначала нужен llama-swap (мастер первого запуска)",
                              path=path), 409) from exc  # fmt: skip


def _estimated(text: str, model_id: str, vram_total_mib: int | None,
               reserve_gib: float = RESERVE_GIB) -> dict[str, Any] | None:  # fmt: skip
    """estimate() of a model as the config launches it, its file's header read (blocking: in a thread); None when it
    cannot be told - not llama.cpp's, not in the config, its file not read."""
    try:
        view = llama_config.model_view(text, model_id)
        if not runtimes.estimated(view):  # 45.1: its engine's file, the header read
            return None
        info = model_info(Path(view["file"]))
        mmproj = Path(view["mmproj"]).stat().st_size if view.get("mmproj") else 0
    except llama_config.ConfigError, OSError, GGUFError:
        return None
    if view["spec"]["draft"]:  # the draft model guessing ahead (42.2); its file away - the model's own estimate
        with contextlib.suppress(OSError, GGUFError):
            view["draft_info"] = model_info(Path(view["spec"]["draft"]))
    return estimate(info, context=view.get("context") or 4096, cache_type=view.get("cache_type") or "f16",
                    gpu_layers=view.get("gpu_layers") or "all", mmproj_bytes=mmproj,
                    mmproj_on_gpu=bool(view.get("mmproj_on_gpu")), vram_total_mib=vram_total_mib,
                    reserve_gib=reserve_gib, draft=draft_load(view), moe=moe_load(view))  # fmt: skip


def _ours(text: str, model_id: str, job_id: str) -> bool:
    start, end = llama_config.model_blocks(text)[model_id]
    return any(f'localchat_install: "{job_id}"' in line for line in text.splitlines()[start:end])


def _blocks_of(text: str, job_id: str) -> list[str]:
    """The models of the config whose block carries this install's mark (`_ours`), under whatever name: `_configure`
    takes a free one when the install's own was taken meanwhile, and writes it down only after the file."""
    lines, mark = text.splitlines(), f'localchat_install: "{job_id}"'
    return [model_id for model_id, (start, end) in llama_config.model_blocks(text).items()
            if any(mark in line for line in lines[start:end])]  # fmt: skip


def _block(found: dict[str, Any], model_id: str, server: str, model_file: Path, lens_file: Path | None,
           plan: dict[str, Any]) -> str:  # fmt: skip
    purposes = ", ".join(tr(PURPOSES[p]).lower() for p in found["purposes"] if p in PURPOSES)
    if not found.get("own_files", 1):  # found on the drives (15.1): where it lies, the person's file
        description = tr("{name}: файл на этом компьютере, добавлен AFO: {purposes}.", name=found["name"],
                         purposes=purposes)  # fmt: skip
    else:
        description = tr("{repo} {quant}, установлена AFO: {purposes}.", repo=found["repo"], quant=found["quant"],
                         purposes=purposes)  # fmt: skip
    return llama_config.model_block(
        model_id,
        name=found["name"],
        description=description,
        server=server,
        model=str(model_file),
        mmproj=str(lens_file) if lens_file else "",
        mmproj_on_gpu=plan["mmproj_on_gpu"],
        context=plan["context"],
        gpu_layers=plan["gpu_layers"],
        cache_type=plan["cache_type"],
        ttl=plan["ttl"],
        metadata={
            "source": f"huggingface.co/{found['repo']}" if found["repo"] else str(model_file),
            "license": found["license"] or "?",
            "localchat_install": found["id"],
        },
    )


def _dest(folder: Path, f: dict[str, Any]) -> Path:
    """Where a file of an install goes: the model's folder; the picture engine's archive - the engines' downloads; a
    picture family's encoder or VAE (47.3) - where it lies for all its models (`at`, written down when it was
    chosen); a found model's file (`tree`, stage 48's review) - by its path in its repository, inside the folder: a
    pair's halves of one name, each in its folder (HighNoise, LowNoise), lay in one file by the name alone; any other
    - by its name alone. Only of a name that passed the check (hf.safe_path; the audit of internal errors, ВО28: any
    other was joined as it came, `..\\..\\x.gguf` two folders up): another - InstallError, in words."""
    if f.get("at") and f["role"] != "engine":
        return Path(f["at"])
    if not hf.safe_path(f.get("path")):
        raise InstallError(hf.unsafe_words(f.get("path")), 422)
    names = f["path"].split("/")
    if f["role"] == "engine":
        return engines_home().joinpath("downloads", *names)
    return folder.joinpath(*names) if f.get("tree") else folder / names[-1]


def _place(folder: Path, f: dict[str, Any]) -> Path | None:
    """_dest for a look at the installs there are: None for a file whose name it refuses - an install kept from before
    the check (ВО28) stops no other's list, count or removal."""
    try:
        return _dest(folder, f)
    except InstallError:
        return None


def _real_dest(folder: Path, f: dict[str, Any]) -> Path:
    """_dest, looked at on the disk before a byte is written or a file deleted (ВО28's second line): the folder the
    file lies in, where it really is - a folder inside the install's may be a link to another place -, is still inside
    the install's folder (the engine's archive: the engines' downloads); else InstallError. The file's own name is
    written and deleted as a name: a link in its place is replaced or removed itself. A shared part lies where it was
    written down (`at`). Blocking: in a thread."""
    dest = _dest(folder, f)
    if f.get("at") and f["role"] != "engine":
        return dest
    home = engines_home() / "downloads" if f["role"] == "engine" else folder
    try:
        inside = dest.parent.resolve().is_relative_to(home.resolve())
    except OSError as exc:
        raise InstallError(tr("папка {folder} недоступна: {error}", folder=home, error=exc.strerror or exc),
                           422) from exc  # fmt: skip
    if not inside:
        raise InstallError(tr("{file}: его место ведёт за пределы папки {folder} (в ней ссылка на другое место) — AFO "
                              "туда не пишет", file=f["path"], folder=home), 422)  # fmt: skip
    return dest


def _check_names(folder: Path, files: list[dict[str, Any]]) -> None:
    """Before an install is queued (ВО28): each file's place is of a checked name (_dest refuses another), and no two
    files are one file on this computer - their names alike but for capital letters (Windows and a Mac tell none), or
    one's name another's part on its way (hf.left_of: `x.part` beside `x`). The same file named twice is one.
    InstallError, in words."""
    taken: dict[str, dict[str, Any]] = {}
    for f in files:
        dest = _dest(folder, f)
        for each in (dest, *hf.left_of(dest)):
            other = taken.setdefault(_key(each), f)
            if (other.get("repo"), other["path"]) != (f.get("repo"), f["path"]):
                raise InstallError(tr("{one} и {other}: на этом компьютере это один и тот же файл — AFO такой набор "
                                      "не скачивает", one=other["path"], other=f["path"]), 422)  # fmt: skip


def _key(path: Path) -> str:
    """One spelling for one file, as the disk compares names: Windows' case, a Mac's case and NFC (common/samepath.py;
    `os.path.normcase` keeps a Mac's case, and its disk takes `Part` and `part` for one name - the macOS plan, M1.7)."""
    return samepath.key(os.path.normpath(str(path)))


def _named(conn, but: str = "") -> list[dict[str, Any]]:
    """The installs whose files may still be needed (47.3): all but the cancelled and the removed - a failed one keeps
    its files for «Повторить», a model added from the drives names the person's own - and but `but`."""
    rows = conn.execute("SELECT id, folder, files FROM model_installs WHERE status NOT IN ('cancelled', 'removed') "
                        "AND id != ?", (but,)).fetchall()  # fmt: skip
    return [{"id": r["id"], "folder": r["folder"], "files": json.loads(r["files"] or "[]")} for r in rows]


def _share(files: list[dict[str, Any]], named: list[dict[str, Any]], shared: Path) -> None:
    """A picture install's encoders and VAE (47.3), in place: one another install names - the same repository, path
    and sha256 - is taken where it lies (`at`; down already - `done`), whosever folder it is in; another goes to
    `shared`, one copy for the family - beside an older file of the same name, in a folder of its sha256."""
    have: dict[tuple[str, str, str], Path] = {}
    taken: dict[str, str] = {}  # where the other installs keep a file -> its sha256
    for row in named:
        for g in row["files"]:
            if g["role"] == "engine":
                continue
            where = _place(Path(row["folder"]), g)
            if where is None:  # ВО28: a name from before the check - nothing of it is shared
                continue
            taken[_key(where)] = g.get("sha256") or ""
            if g.get("repo") and g.get("sha256"):
                have.setdefault((g["repo"], g["path"], g["sha256"]), where)
    for f in files:
        if f["role"] in (*PICTURE_MAIN, "engine") or not f.get("sha256"):
            continue
        there = have.get((f["repo"], f["path"], f["sha256"]))
        if there is None:
            if not hf.safe_path(f["path"]):  # ВО28: its place is made of its name
                raise InstallError(hf.unsafe_words(f["path"]), 422)
            there = shared / f["repo"].replace("/", os.sep) / PurePosixPath(f["path"]).name
            if taken.get(_key(there), f["sha256"]) != f["sha256"]:
                there = there.parent / f["sha256"][:12] / there.name
        f["at"] = str(there)
        f["done"] = there.is_file() and there.stat().st_size == f["size"]  # one still coming: the queue's next


def _left(dest: Path, f: dict[str, Any]) -> int:
    """The bytes a file's download still takes on the disk (stage 48's review, finding 7): one not come yet, less
    what its `.part` holds there - a big one's is as long as the file from its first piece (hf._pieces)."""
    part = dest.with_name(dest.name + ".part")
    held = f["size"] if _whole(dest, f["size"]) else part.stat().st_size if part.is_file() else 0
    return max(f["size"] - held, 0)


def _whole(path: Path, size: int) -> bool:
    return path.is_file() and path.stat().st_size == size


def _had(folder: Path, files: list[dict[str, Any]]) -> int:
    """The bytes of an install's files that lie whole on the disk before it downloads anything: those marked done as
    it was made (parts shared with another model) and those found where they go. A file of a name that failed the
    check has no place - none of it is there."""
    had = 0
    for f in files:
        try:
            there = f["done"] or _whole(_dest(folder, f), f["size"])
        except InstallError:
            there = False
        had += f["size"] if there else 0
    return had


def _real_place(path: Path) -> Path:
    """The nearest folder there is on the way to `path`, where it really lies (ВО32): a folder that is a link to
    another disk is that disk's - the letter in its name is not. Nothing of the path there (no such drive): its
    drive, for the OSError its look gives. Blocking: in a thread."""
    for each in (path, *path.parents):
        try:
            if each.is_dir():
                return each.resolve()
        except OSError:
            continue
    return Path(path.anchor or path)


def _usage(place: Path) -> tuple[int, int]:
    """Of the disk a folder lies on: what tells it from another disk, and its free bytes."""
    return place.stat().st_dev, shutil.disk_usage(place).free


def _refuse_without_room(place: Path, free: int, size: int) -> None:
    if free < size + DISK_MARGIN_GIB * GIB:
        raise InstallError(tr("на диске {disk} не хватает места: нужно {need:.1f} ГБ, свободно {free:.1f} ГБ",
                              disk=Path(place.anchor or place), need=size / GIB + DISK_MARGIN_GIB, free=free / GIB),
                           507)  # fmt: skip


def _no_macro(path: Path | str) -> None:
    """(ВО76) A path that goes into llama-swap's `cmd` has no «${»: llama-swap reads it as its own macro - one it does
    not know makes it refuse the whole config, one it knows puts its value in the path. Refused before anything is
    queued or written."""
    if "${" in str(path):
        raise InstallError(tr("в пути не может быть «{mark}» — llama-swap прочтёт это как свой макрос: {path}",
                              mark="${", path=path), 422)  # fmt: skip


def _check_room(folder: Path, size: int) -> None:
    """Room for `size` bytes in a folder - on the disk it really lies on (ВО32: it was the drive in its name)."""
    place = _real_place(folder)
    _refuse_without_room(place, _usage(place)[1], size)


def _check_rooms(folder: Path, files: list[dict[str, Any]]) -> None:
    """Room for what an install's files still take (_left), each on the disk its place really lies on (ВО32): the
    picture engine's archives go to the engines' folder, a family's shared part lies where another install keeps it -
    all were counted against the model's disk. Blocking: in a thread."""
    disks: dict[int, list[Any]] = {}  # the disk -> [a folder of it, its free bytes, the bytes to come]
    for f in files:
        if f["done"]:
            continue
        dest = _dest(folder, f)
        place = _real_place(dest.parent)
        disk, free = _usage(place)
        disks.setdefault(disk, [place, free, 0])[2] += _left(dest, f)
    for place, free, size in disks.values():
        _refuse_without_room(place, free, size)


def _delete_files(found: dict[str, Any], kept: set[str] | frozenset[str] = frozenset()) -> None:
    """This install's files (their parts and lists of pieces too) gone, then its folder and the author's folder if
    they are empty - only files AFO downloaded: a model found on the drives keeps its files whatever happens (15.1);
    and not those another install names (`kept`, 47.3) - a shared one's empty folders go with its last model. Nor a
    file whose place is not inside the install's folder (ВО28: a name from before the check, a folder that is a link
    to another place): what lies there is not AFO's to delete - left, with a line in the log."""
    if not found.get("own_files", 1):
        return
    folder = Path(found["folder"])
    if (found.get("plan") or {}).get("engine") == runtimes.STRATA:  # (45.2в) its folder is Strata's of this model
        for _ in range(10):  # a model just let go: Windows may hold its files a moment longer
            engines.remove_tree(folder)
            if not folder.exists():
                break
            time.sleep(0.5)
        strata.forget(strata.home(), found["plan"])
        with contextlib.suppress(OSError):
            folder.parent.rmdir()  # `strata`, with its last model
        return
    away: list[Path] = []
    for f in found["files"]:
        if f["role"] == "engine":
            continue  # the picture engine stays: the other picture models run on it
        try:
            dest = _real_dest(folder, f)
        except InstallError as exc:
            log.warning("install %s: a file is left where it is, not deleted: %s", found.get("id"), exc)
            continue
        if _key(dest) in kept:
            continue
        for path in (dest, *hf.left_of(dest)):
            for _ in range(10):  # a server that just let go of the file: Windows may hold it a moment longer
                try:
                    path.unlink(missing_ok=True)
                    break
                except PermissionError:
                    time.sleep(0.5)
        if f.get("at"):
            away.append(dest.parent)
        for up in dest.parents if f.get("tree") else ():  # its repository's folders inside the install's, while empty
            if up == folder or folder not in up.parents:
                break
            try:
                up.rmdir()
            except OSError:
                break
    for empty in (folder, folder.parent):
        with contextlib.suppress(OSError):
            empty.rmdir()
    for each in away:  # up to `pictures`, while empty
        for up in (each, *each.parents):
            if up.name == "pictures" or up == up.parent:
                break
            try:
                up.rmdir()
            except OSError:
                break
