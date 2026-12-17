"""Launch settings by measurement (step 15.2, D49): for a llama.cpp model in llama-swap's config, llama-bench of the
same llama.cpp build measures what a few settings give on this computer - flash attention on and off, the KV cache's
type, the ubatch - with a filled context (DEPTH tokens already in it, as a chat with some history). The fastest answer
wins (answers within CLOSE of each other: the faster prompt decides), and the config changes only when the winner is
faster than its own settings by more than CLOSE - less is the measurement's noise; the model's placement stays as the
config has it (all on the graphics card, a number of layers, or llama.cpp's own --fit), but for a Mixture-of-Experts
model that does not fit whole: where its experts go is measured by llama-server (44.2), then guessing ahead (42.4).
The winner goes into the config - a copy of the old one beside it - and the model is loaded with its whole context to
check it still fits; if not, the old config comes back. llama-bench missing, failing or giving nothing is its own
failure (0.1.15 3б): the experts and guessing ahead are measured all the same, by llama-server, with the config's
settings; a draft model waiting for the measuring goes only once measured to its end without a gain.

Automatic tuning (after a model is installed or added, after llama.cpp is updated) is background work: it waits until
the card has been still for QUIET_S (48.9б2, hub/gpu_card.py) - no local request (a chat on a local model, the
editor's completion, an outside client, the hub's checks - not a cloud chat), nobody holding the card, its load low,
no game on it; measured beside another program the numbers are its too (stage 28, live). Measuring unloads the models
and holds the card for minutes (48.9б1); a senior that needs it - the Studio, a local request, an install's trial -
stops it, nothing is written, and the model waits its turn again as background work. The person's «Подобрать» waits
only until the card is still now.

A write and its check are one whole (the audit of internal errors, ВО21): before it writes, the tuning records in the
database what it writes and which copy has the file as it was; the record goes when the check has said its word. A hub
that ends while the model still loads takes the settings back before it is gone; one that was killed left the record -
the next hub takes them back at its start; either way the model is measured again."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
import psutil

from common.gguf import GGUFError, model_info
from common.i18n import N_, tr
from common.llama_memory import COMPUTE_GIB, estimate, kv_bytes, moe_load, quantized_cache
from common.paths import data_paths

from . import engines, llama_config, model_settings, runtimes
from .db import utc_now
from .gpu_card import TUNE, GpuCard, Played, Quiet

log = logging.getLogger("hub.tuning")

BENCH = "llama-bench.exe" if sys.platform == "win32" else "llama-bench"
RESULTS_KEY = "tune.results"
AUTO_KEY = "tune.auto"
CHECKING_KEY = "tune.checking"  # the settings written and not checked yet (ВО21): one model is tuned at a time
LOCK_S = 3.0  # the hub's start and stop wait this long for another writer of the config; then the record waits on
PROMPT, GEN, REPEAT = 512, 128, 2
DEPTH = 4096  # tokens already in the context while it measures
UBATCHES = (512, 1024, 2048)
BATCH = 2048
UNQUANTIZED = ("f16", "bf16", "f32")  # KV cache types that work with flash attention off
FIT_MARGIN_MIB = 1024  # what llama.cpp's fitting leaves free on the graphics card
CLOSE = 0.03
WAIT_S = 2.0  # as often as the status monitor samples the graphics card
TICK_S = 15.0  # the window hears how far a measuring got this often (0.1.15 step 4): its «идёт N мин» goes on
BENCH_TIMEOUT_S = 1800.0
CHECK_TIMEOUT_S = 300.0
WATCH_S = llama_config.WATCH_S  # llama-swap's look at the file: the wait the window's writes make too (ВО18)
RELOADING = "shutting down"  # llama-swap's answer while it rereads the file («group is shutting down»)
RETRY_S = 1.0
GIB = 1024**3
# guessing ahead (42.4): measured by llama-server itself - llama-bench has no draft model
NGRAMS = ("ngram-mod", "ngram-simple")  # the kind of ngram guessing measured: the first the build has
# a draft made for one model guesses its own way (44.4): its header's general.architecture as llama.cpp b11899 names
# it -> llama-server's --spec-type; any other draft model - draft-simple
DRAFT_KINDS = {"dflash": "draft-dflash", "eagle3": "draft-eagle3"}
SPEC_TOKENS = 256  # each answer measured
SEED = 42
SERVE_TIMEOUT_S = 600.0  # a large model read from a slow disk
HEALTH_S = 0.5
SAMPLING = ("temperature", "top_p", "top_k", "min_p", "repeat_penalty")  # the model's own: they decide how often a
# guess is right
SPEC_PROMPTS = (  # a code edit (ngram guesses its copied lines) and a plain answer (only a draft model guesses those)
    N_("Переименуй в этой функции переменную total в amount и верни весь код целиком, без пояснений:\n\n"
       "def summarize(orders):\n"
       "    total = 0\n"
       "    count = 0\n"
       "    for order in orders:\n"
       "        if order.get(\"status\") != \"paid\":\n"
       "            continue\n"
       "        total += order[\"price\"] * order.get(\"quantity\", 1)\n"
       "        count += 1\n"
       "    average = total / count if count else 0\n"
       "    return {\"total\": total, \"count\": count, \"average\": average}\n"),
    N_("Объясни простыми словами, как работает холодильник: откуда берётся холод и куда уходит тепло. "
       "Пять-шесть предложений."),
)  # fmt: skip
# where a Mixture-of-Experts model's experts go (44.2): measured by llama-server too - llama-bench has no --cpu-moe
MOE_MORE = 3  # the experts of this many layers more in RAM than the fewest with which the rest fits: room for buffers
MOE_CACHE_MIN_MIB = 1024  # a smaller cache of experts is not measured
MOE_CACHE_STEP_MIB = 256
READ_DROP = 0.10  # a placement that answers faster may read a long question this much slower, no more
READ_MIN_CONTEXT = 4096  # the long question's reading is measured with a context of at least this
# a long question (~3 thousand tokens): the experts in RAM slow its reading most (46.1: three times with --cpu-moe)
LONG_PROMPT = "\n".join(f"{i}. The value of item {i} is {i * 7919 % 10007}." for i in range(200)) + \
    "\nWhich item has the largest value? Answer with its number only."  # fmt: skip


class TuneError(Exception):
    """The model cannot be tuned; the message is for the window."""


class _NotStarted(TuneError):
    """The model did not start with the settings a step wrote - its config came back (portion 2, step 3: llama-bench's
    is its own failure, the rest is measured with the config's settings); not the model gone from the config."""


class _Halted(Exception):
    """Automatic measuring stopped for a chat: the model is measured again later."""


FORESEEN = (_Halted, TuneError, llama_config.ConfigError, GGUFError, OSError)  # a failure that says itself in words


def _words(exc: Exception, what: str) -> str:
    """A failure of one model's tuning, for the window and the log: a foreseen one says itself; any other (the audit
    of internal errors, ВО16: it ended the worker's task, the job stayed «measuring» for good) - what it is, and the
    rest is in the hub's log."""
    if isinstance(exc, FORESEEN):
        log.info("%s: %s", what, exc)
        return str(exc)
    log.error("%s", what, exc_info=exc)
    return tr("подбор прервала ошибка в AFO ({error}) — подробности в журнале хаба",
              error=f"{type(exc).__name__}: {exc}")  # fmt: skip


def server_path(text: str) -> Path:
    """llama-server's program, as the config names it (directly or through a macro)."""
    command = llama_config.server_command(text)
    if command.startswith("${"):
        command = llama_config.macros(text).get(command.strip("${}"), "")
    return Path(command.strip("'\" "))


def bench_path(text: str) -> Path:
    bench = server_path(text).with_name(BENCH)
    if not bench.is_file():
        raise TuneError(tr("рядом с llama-server нет llama-bench ({path}) — {advice}", path=bench,
                           advice=engines.advice(server_path(text))))  # fmt: skip
    return bench


def caches(view: dict[str, Any], info: dict[str, Any], size: int, space: dict[str, Any]) -> list[str]:
    """The KV cache types to measure: the config's and q8_0; f16 too when the model keeps its whole context with it on
    the graphics card (it takes twice q8_0's memory). 0.1.12: a model whose head a quantized cache's blocks do not
    divide (quantized_cache) - none of those, the config's included: llama.cpp makes no context with them."""
    if not quantized_cache(info):
        return list(dict.fromkeys(c for c in (view.get("cache_type") or "f16", "f16") if c in UNQUANTIZED))
    out = list(dict.fromkeys([view.get("cache_type") or "f16", "q8_0"]))
    if "f16" not in out and view["gpu_layers"] == "all":
        need = size / GIB + kv_bytes(info, view["context"] or 4096, "f16") / GIB + COMPUTE_GIB
        if space.get("vram_gib") and need <= space["vram_gib"]:
            out.append("f16")
    return out


def flash(cache: str) -> list[str]:
    """Flash attention to measure with a KV cache type: a quantized V cache only with it on - without it llama.cpp
    makes no context, and llama-bench stops at the first setting it cannot make."""
    return ["on", "off"] if cache in UNQUANTIZED else ["on"]


def command(bench: Path, view: dict[str, Any], cache: str, *, threads: int, depth: int) -> list[str]:
    """llama-bench for one KV cache type: flash attention (on and off, where it can be off), each ubatch - one load
    of the model."""
    args = [str(bench), "-m", view["file"], "-p", str(PROMPT), "-n", str(GEN), "-d", str(depth), "-r", str(REPEAT),
            "-o", "jsonl", "-fa", ",".join(flash(cache)), "-ctk", cache, "-ctv", cache,
            "-ub", ",".join(map(str, UBATCHES)),
            "-b", str(BATCH), "-t", str(threads)]  # fmt: skip
    if view["gpu_layers"] == "auto":  # llama.cpp places it: as it will with --fit, for the model's context
        args += ["-fitt", str(FIT_MARGIN_MIB), "-fitc", str(view["context"] or 4096)]
    else:
        args += ["-ngl", "99" if view["gpu_layers"] == "all" else str(view["gpu_layers"])]
    if view.get("n_cpu_moe"):
        args += ["-ncmoe", str(view["n_cpu_moe"])]
    return args


def _fa(value: Any) -> str:
    if value in (True, 1, "1", "on", "true"):
        return "on"
    return "off" if value in (False, 0, "0", "off", "false") else "auto"


def results(lines: list[str]) -> list[dict[str, Any]]:
    """llama-bench's jsonl: each setting with its prompt speed (pp) and answer speed (tg), tokens a second."""
    found: dict[tuple, dict[str, Any]] = {}
    for text in lines:
        try:
            run = json.loads(text)
        except ValueError:
            continue
        if not isinstance(run, dict) or "avg_ts" not in run:
            continue
        key = (_fa(run.get("flash_attn")), run.get("type_k") or "f16", int(run.get("n_ubatch") or 0),
               int(run.get("n_threads") or 0))  # fmt: skip
        entry = found.setdefault(key, {"flash_attn": key[0], "cache_type": key[1], "ubatch": key[2], "threads": key[3]})
        entry["tg" if run.get("n_gen") else "pp"] = float(run["avg_ts"])
    return [e for e in found.values() if "tg" in e]


def best(measured: list[dict[str, Any]]) -> dict[str, Any]:
    top = max(e["tg"] for e in measured)
    return max((e for e in measured if e["tg"] >= top * (1 - CLOSE)), key=lambda e: (e.get("pp", 0.0), e["tg"]))


def current(view: dict[str, Any], measured: list[dict[str, Any]]) -> dict[str, Any] | None:
    """What the config's settings measured (flash attention «auto» counts as on: llama.cpp turns it on where it can)."""
    fa = "off" if view["flash_attn"] == "off" else "on"
    ub = view.get("ubatch") or 512
    return next((e for e in measured if (e["flash_attn"], e["cache_type"], e["ubatch"]) ==
                 (fa, view.get("cache_type") or "f16", ub)), None)  # fmt: skip


def same(view: dict[str, Any], choice: dict[str, Any]) -> bool:
    return current(view, [choice]) is not None


def worth(choice: dict[str, Any], before: dict[str, Any] | None) -> bool:
    """A change pays only past the measurement's noise: a faster answer, or as fast an answer with a faster prompt."""
    if before is None:
        return True
    if choice["tg"] > before["tg"] * (1 + CLOSE):
        return True
    return choice["tg"] >= before["tg"] * (1 - CLOSE) and choice.get("pp", 0.0) > before.get("pp", 0.0) * (1 + CLOSE)


def changes_for(choice: dict[str, Any]) -> dict[str, Any]:
    return {"flash_attn": choice["flash_attn"], "cache_type": choice["cache_type"], "ubatch": choice["ubatch"],
            "batch": max(BATCH, choice["ubatch"]), "threads": choice["threads"]}  # fmt: skip


def _tail(path: Path) -> str:
    """A log's last words: why a program stopped."""
    try:
        lines = [line.strip() for line in path.read_text(encoding="utf-8", errors="replace").splitlines()]
    except OSError:
        return ""
    return " ".join([line for line in lines if line][-3:])


def server_log() -> Path:
    """llama-server's log while guessing ahead is measured (42.4)."""
    return data_paths().logs / "tuning-server.log"


def _said(path: Path, word: str) -> str:
    """llama.cpp's first error about `word` in a log (its «E» lines), without the time and the function: why it went
    on without something (42.7)."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return next((line.split(": ", 1)[-1].strip() for line in lines if " E " in line and word in line), "")


def free_port() -> int:
    """A port nobody listens on, for a llama-server the measuring runs itself (42.4)."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def spec_command(text: str, model_id: str, changes: dict[str, Any], build: dict[str, Any], port: int) -> list[str]:
    """The model's launch as the config would have it with these settings (llama_config.edit, in `build`'s names) -
    to run past llama-swap on a port of the measuring's own: its macros in, ${PORT} too (42.4)."""
    view = llama_config.model_view(llama_config.edit(text, model_id, changes, build=build), model_id)
    argv = [word.replace("${PORT}", str(port)) for word in llama_config.arguments(view["command"])]
    if any("${" in word for word in argv):
        raise TuneError(tr("в команде «{model}» есть макрос llama-swap, который AFO не подставит", model=model_id))
    return argv


def draft_kind(info: dict[str, Any]) -> str:
    """The kind of guessing ahead a draft's file takes, by its header: an MTP head of its own file (44.7, gguf's
    `mtp_head`) - draft-mtp; a DFlash or EAGLE-3 draft (44.4) - its own; a whole small model - draft-simple."""
    if info.get("mtp_head"):
        return "draft-mtp"
    return DRAFT_KINDS.get(info.get("architecture") or "", "draft-simple")


def spec_variants(view: dict[str, Any], info: dict[str, Any], space: dict[str, Any], build: dict[str, Any],
                  drafts: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:  # fmt: skip
    """What guessing ahead to measure (42.4): none; ngram (it takes no memory); the model's own MTP layers (44.3: its
    header has them, the build has draft-mtp - no file of their own); each draft model ({path, info}; 44.8: ggml-org's
    DFlash and MTP head beside one model - the smaller first) - its variants by draft_variants. And what a draft lacks
    to fit beside the model as it is - the least of them, while none fits ({} - one fits, or there is none)."""
    out: list[dict[str, Any]] = [{"name": "none", "changes": {"spec_type": "none"}}]
    ngram = next((kind for kind in NGRAMS if kind in build["spec_types"]), None)
    if ngram:
        out.append({"name": "ngram", "changes": {"spec_type": ngram}})
    if info.get("mtp_layers") and "draft-mtp" in build["spec_types"]:  # 44.3: the model's own layers guess ahead
        out.append({"name": "mtp", "changes": {"spec_type": "draft-mtp"}})
    shorts = []
    for draft in sorted(drafts, key=lambda d: d["info"].get("size_bytes") or 0):
        variants, short = draft_variants(view, info, space, build, draft)
        out += variants
        shorts += [short] if short else []
    fits = any(v["name"] == "draft" for v in out)
    return out, {} if fits else min(shorts, key=lambda s: s["short_gb"], default={})


def draft_variants(view: dict[str, Any], info: dict[str, Any], space: dict[str, Any], build: dict[str, Any],
                   draft: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:  # fmt: skip
    """A draft model's variants (42.4), its file's name with them: its kind by its header (draft_kind; 44.4: DFlash,
    EAGLE-3; 44.7: an MTP head), when the build has it; beside the model as it is - or, when it does not fit so (the
    user's word, 2026-11-13), wholly on the graphics card and the model with as few layers fewer there as it needs
    (44.9: a Mixture-of-Experts model - the experts of as few more layers in RAM, `draft_experts`); the context is
    never made smaller by itself. And what it lacks to fit beside the model as it is ({short_gb, context} - the
    largest context it would fit with; {} - it fits, or is not measured)."""
    kind = draft_kind(draft["info"])
    if kind not in build["spec_types"]:
        return [], {}
    cache = view.get("cache_type") or "f16"  # the draft's KV cache as the model's: q8_0 takes half of f16
    load = {"info": draft["info"], "gpu_layers": "all", "cache_type": cache}
    changes = {"spec_type": kind, "draft_model": str(draft["path"]), "draft_gpu_layers": "all",
               "draft_cache_type": cache}  # fmt: skip
    context = view.get("context") or 4096
    name = Path(draft["path"]).name

    def need(layers: str | int, tokens: int = context, moe: dict[str, Any] | None = None) -> float:
        return estimate(info, context=tokens, cache_type=cache, gpu_layers=layers, draft=load,
                        moe=moe or moe_load(view))["vram_gb"]  # fmt: skip

    room = space.get("vram_gib") or 0.0
    if view["gpu_layers"] == "auto" or need(view["gpu_layers"]) <= room:  # --fit places them itself
        return [{"name": "draft", "changes": changes, "draft": name}], {}
    layers = info["layers"] if view["gpu_layers"] == "all" else int(view["gpu_layers"])
    out: list[dict[str, Any]] = []
    # a Mac's chip (M2.2): its experts on the processor would take the same RAM - fewer layers, as for a dense model
    unified = bool(space.get("unified"))
    if (
        info.get("expert_bytes")
        and not unified
        and not view.get("cpu_moe")
        and llama_config.spelled("n_cpu_moe", build)[1]
    ):
        # 44.9: each word uses few experts - those of a few more layers in RAM cost less than whole layers off the card
        held = int(view.get("n_cpu_moe") or 0)
        more = next((n for n in range(held + 1, layers + 1) if need(view["gpu_layers"], moe={
            "all": False, "layers": n, "cache_mib": 0}) <= room), None)  # fmt: skip
        if more is not None:
            out.append({"name": "draft_experts", "changes": {**changes, "n_cpu_moe": more}, "draft": name})
    if not out:
        fewer = next((n for n in range(layers - 1, 0, -1) if need(n) <= room), None)
        out = [] if fewer is None else [{"name": "draft_fewer", "changes": {**changes, "gpu_layers": fewer},
                                         "draft": name}]  # fmt: skip
    smaller = [context // 2**i for i in range(1, 5) if context // 2**i >= 4096]
    return out, {"short_gb": round(need(view["gpu_layers"]) - room, 1),
                 "context": next((c for c in smaller if need(view["gpu_layers"], c) <= room), 0)}  # fmt: skip


def spec_choice(measured: list[dict[str, Any]]) -> dict[str, Any]:
    """The guessing ahead to write (42.4): the variants come cheapest first (none, ngram, the draft, the draft with
    the model's layers fewer on the card); a costlier one only when faster than each cheaper one by more than CLOSE -
    less is the measurement's noise, and a draft takes memory."""
    pick = measured[0]
    for at, variant in enumerate(measured[1:], 1):
        if variant["tg"] > max(m["tg"] for m in measured[:at]) * (1 + CLOSE):
            pick = variant
    return pick


def _placed(view: dict[str, Any], changes: dict[str, Any]) -> bool:
    """Whether the command keeps the experts as these changes would."""
    return (view.get("gpu_layers"), bool(view.get("cpu_moe")), view.get("n_cpu_moe") or 0,
            view.get("moe_cache_mib") or 0) == (changes["gpu_layers"], changes["cpu_moe"], changes["n_cpu_moe"],
                                                changes["moe_cache_mib"])  # fmt: skip


def moe_variants(view: dict[str, Any], info: dict[str, Any], space: dict[str, Any], build: dict[str, Any] | None,
                 *, mmproj: int = 0) -> list[dict[str, Any]]:  # fmt: skip
    """Where to keep a Mixture-of-Experts model's experts (44.2), measured when the model does not fit on the card
    whole: the command's own placement first (after an install - llama.cpp's --fit); the experts of the fewest first
    layers in RAM with which the rest fits (--n-cpu-moe), and of MOE_MORE layers more; every expert in RAM and as large
    a cache of them on the card as the room leaves (--cpu-moe --moe-cache-mib, a build that has it). Each with all the
    rest on the card, its experts within the RAM there is. A model that fits whole while its command keeps experts in
    RAM: whole on the card. [] - nothing to measure: no experts, no graphics card, or it fits as it is; a Mac's chip
    (M2.2) - its experts on the processor take the same RAM, keeping them apart gains nothing."""
    experts = info.get("expert_bytes") or []
    room, ram = space.get("vram_gib") or 0.0, space.get("ram_gib") or 0.0
    if not experts or not room or space.get("unified"):
        return []

    def judged(moe: dict[str, Any] | None) -> dict[str, Any]:
        return estimate(info, context=view.get("context") or 4096, cache_type=view.get("cache_type") or "f16",
                        gpu_layers="all", mmproj_bytes=mmproj, mmproj_on_gpu=bool(view.get("mmproj_on_gpu")),
                        moe=moe)  # fmt: skip

    def fits(moe: dict[str, Any] | None) -> bool:
        need = judged(moe)
        return need["vram_gb"] <= room and (not ram or need["ram_gb"] <= ram)

    whole = {"gpu_layers": "all", "cpu_moe": False, "n_cpu_moe": 0, "moe_cache_mib": 0}
    out = [{"name": "card", "changes": whole}] if fits(None) and moe_load(view) else []
    if not fits(None):
        fewest = next((n for n in range(1, len(experts) + 1) if fits({"all": False, "layers": n})), None)
        if fewest is not None:
            out.append({"name": "layers", "changes": {**whole, "n_cpu_moe": fewest}})
            if fewest + MOE_MORE <= len(experts):
                out.append({"name": "layers_more", "changes": {**whole, "n_cpu_moe": fewest + MOE_MORE}})
        if build is not None and llama_config.spelled("moe_cache_mib", build)[1] is not None:
            alone = judged({"all": True})
            mib = min(int((room - alone["vram_gb"]) * 1024), sum(experts) // 1024**2)
            mib -= mib % MOE_CACHE_STEP_MIB
            if mib >= MOE_CACHE_MIN_MIB and (not ram or alone["ram_gb"] <= ram):
                out.append({"name": "cache", "changes": {**whole, "cpu_moe": True, "moe_cache_mib": mib}})
    out = [v for v in out if not _placed(view, v["changes"])]
    return [{"name": "now", "changes": {}}, *out] if out else []


def moe_choice(measured: list[dict[str, Any]]) -> dict[str, Any]:
    """The placement of the experts to write (44.2): the command's own, unless another answers faster by more than
    CLOSE - the fastest such - and reads the long question at most READ_DROP slower. The command's own that did not
    start: the fastest that did."""
    now = measured[0]
    ran = [m for m in measured[1:] if "tg" in m]
    if "tg" not in now:
        return max(ran, key=lambda m: m["tg"]) if ran else now
    better = [m for m in ran if m["tg"] > now["tg"] * (1 + CLOSE)
              and (not now.get("pp") or not m.get("pp") or m["pp"] >= now["pp"] * (1 - READ_DROP))]  # fmt: skip
    return max(better, key=lambda m: m["tg"]) if better else now


def sampling(conn, model_id: str) -> dict[str, Any]:
    """The model's own sampling, as the hub's model settings have it (llama-swap's id): a guess is right more often
    when the answer is surer - measured as it will be used."""
    params = model_settings.current(conn, f"llama-swap/{model_id}")[1].get("params") or {}
    return {key: params[key] for key in SAMPLING if key in params}


def load_results(conn) -> dict[str, Any]:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (RESULTS_KEY,)).fetchone()
    return json.loads(row[0]) if row else {}


def _put(conn, key: str, value: Any) -> None:
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET"
        " value = excluded.value, updated_at = excluded.updated_at",
        (key, json.dumps(value, ensure_ascii=False), utc_now()),
    )


def checking(conn) -> dict[str, Any] | None:
    """The record of the settings the tuning wrote and has not checked yet (ВО21): {model_id; copy_id - the id the
    copy has the model under (a rename since changes only model_id); config - the file; backup - the name of its copy
    beside it, as it was before the write ('' - the settings are back already, taken at the hub's stop: the model only
    waits to be measured again); left - the fingerprint of the file as the write left it; automatic; at}. None -
    nothing waits for its check."""
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (CHECKING_KEY,)).fetchone()
    try:
        record = json.loads(row[0]) if row else None
    except ValueError:
        return None
    whole = isinstance(record, dict) and all(isinstance(record.get(k), str) for k in ("model_id", "config", "backup"))
    return record if whole else None


def _forget(conn) -> None:
    conn.execute("DELETE FROM settings WHERE key = ?", (CHECKING_KEY,))


def _names(text: str, model_id: str) -> bool:
    """Whether a config's text has this model (one without `models:` has none)."""
    with contextlib.suppress(llama_config.ConfigError):
        return model_id in llama_config.model_blocks(text)
    return False


def auto(conn) -> bool:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (AUTO_KEY,)).fetchone()
    return bool(json.loads(row[0])) if row else sys.platform != "darwin"


def set_auto(conn, on: bool) -> None:
    _put(conn, AUTO_KEY, bool(on))


def tunable(text: str) -> list[str]:
    """The config's models llama.cpp runs with a command AFO can change."""
    out = []
    for model_id in llama_config.model_blocks(text):
        with contextlib.suppress(llama_config.ConfigError):
            view = llama_config.model_view(text, model_id)
            if runtimes.measured(view):  # 45.1: its engine is measured, its command the window changes
                out.append(model_id)
    return out


class Tuner:
    """One model measured at a time, in the background; the queue goes on until it is empty."""

    def __init__(self, db, bus, card: GpuCard, *, url: str, space: Callable[[], dict[str, Any]],
                 run: Callable[[list[str], Callable[[], None]], list[str]] | None = None,
                 check: Callable[[str], Awaitable[dict[str, Any]]] | None = None,
                 drafts: Callable[[str, Path], Awaitable[list[Path]]] | None = None):  # fmt: skip
        self._db = db
        self._drafts = drafts  # the draft models' files for a model (42.5: found and downloaded; 44.8: each one)
        # each draft waiting for the model measured to its end (0.1.15 3б): one that gave nothing goes (42.5)
        self.on_tuned: Callable[[str, dict[str, Any]], Awaitable[None]] | None = None
        self._bus = bus
        self._card = card  # held while it measures (48.9б1); still for QUIET_S - background work goes (48.9б2)
        self._url = url.rstrip("/")
        self._space = space
        self._run = run or self._bench
        self._check = check or self._load
        self.results: dict[str, Any] = {}
        self.job: dict[str, Any] = {"status": "idle"}  # idle | waiting | measuring | checking
        # (model, automatic - off with the switch, background - waits for the card still QUIET_S: automatic, stopped)
        self._queue: list[tuple[str, bool, bool]] = []
        self._task: asyncio.Task | None = None
        self._process: subprocess.Popen | None = None
        self._halt = threading.Event()  # measuring is to stop: a senior needs the card (48.9б1), or «Остановить»
        self._stopped = False  # by the person's «Остановить» (0.1.15 3а): not a failure, not measured again
        self._stops = 0  # each «Остановить»: a wait for the card begun before it ends there (0.1.15 3а)
        self._drafts_measured = False  # this tuning measured each draft waiting for the model to its end (0.1.15 3б)
        self._played = Played(card)  # a game on the card while it measures: nothing kept (48.9б4), anew each tuning
        self._automatic = False  # the tuning going on was not asked for by the person: its write's record says so
        self._now: str | None = None  # the id of the model being tuned - a rename meanwhile changes it (ВО86)

    async def start(self) -> None:
        """What was measured before; and what the last hub wrote and did not check (ВО21: it was killed, or fell,
        while the model loaded) is taken back, the model queued to be measured again. A tuning the last hub ended after
        llama-bench's settings were checked (ВО86: its result kept then, `unfinished`) is measured again too, as
        background work - while the config has the model."""
        self.results = await self._db.acall(load_results)
        await self._leftover()
        unfinished = {m: r["unfinished"] for m, r in self.results.items()
                      if isinstance(r, dict) and r.get("unfinished")}  # fmt: skip
        if not unfinished:
            return
        try:
            text = await asyncio.to_thread(llama_config.read, llama_config.config_path())
        except (OSError, llama_config.ConfigError) as exc:
            log.info("the tunings left unfinished wait for the next start: %s", exc)
            return
        for model_id, how in unfinished.items():
            if _names(text, model_id):
                self.request(model_id, bool(isinstance(how, dict) and how.get("automatic")), background=True)

    async def stop(self) -> None:
        """The hub ends: nothing measures on. Settings written and still being checked (ВО21) go back before it is
        gone - the cancelled check gave no verdict; the next hub measures the model again."""
        self._queue.clear()
        self._kill()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
        await self._leftover(stopping=True)

    async def _leftover(self, *, stopping: bool = False) -> None:
        """At the hub's start and at its stop: a write whose check gave no verdict is settled (`_settle`) under the
        writers' lock - waited for LOCK_S at most: another writer waiting for llama-swap does not hold the hub, the
        record waits for the next start. Without a record the lock and the file are not touched. It never raises."""
        try:
            if await self._db.acall(checking) is None:
                return
            lock = llama_config.writing()
            async with asyncio.timeout(LOCK_S):
                await lock.acquire()
        except TimeoutError:
            log.warning("the settings tuning left unchecked wait for the next start: the config is being written")
            return
        except Exception:
            log.exception("the record of the settings tuning left unchecked")
            return
        try:
            await self._settle(stopping=stopping)
        finally:
            lock.release()

    async def _settle(self, *, stopping: bool = False) -> None:
        """A write whose check gave no verdict - its record is still kept: the hub ended, was killed or fell
        meanwhile - is taken back (`_take_back`); under the writers' lock, the caller's. Then the record goes and the
        model is measured again as background work, automatic or not as the record says - while the file has the model
        and is the hub's config. At the hub's stop the record stays instead, without its copy: it tells the next hub to
        measure again, and to put nothing back over what the person changes while AFO is closed. No word to llama-swap:
        it rereads the file by itself, and neither the hub's start nor its stop waits for it. A file that is not to be
        read or replaced now: the record waits (the next start, or the next write of the tuning). It never raises."""
        try:
            record = await self._db.acall(checking)
            if record is None:
                return
            try:
                after, _why = await self._whole(self._take_back, record)
            except (OSError, llama_config.ConfigError) as exc:
                log.warning("the unchecked settings of %s are not taken back now (%s): the record waits",
                            record["model_id"], exc)  # fmt: skip
                return
            again = _names(after, record["model_id"]) and Path(record["config"]) == llama_config.config_path()
            if stopping and again:
                await self._db.acall(lambda conn: _put(conn, CHECKING_KEY, {**record, "backup": "", "left": ""}))
                return
            await self._db.acall(_forget)
            if again:
                self.request(record["model_id"], bool(record.get("automatic")), background=True)
        except Exception:  # one nobody foresaw: said once, not at each start
            log.exception("taking back the settings tuning left unchecked")
            with contextlib.suppress(Exception):
                await self._db.acall(_forget)

    @staticmethod
    async def _whole[T](work: Callable[..., T], *args: Any) -> T:
        """Blocking work in a thread that a cancellation does not leave half done behind it (ВО21: the hub's stop
        cancels the tuning - a write still going on in its thread would land after the way back had looked at the
        file): it is waited for to its end, then the cancellation goes on."""
        step = asyncio.ensure_future(asyncio.to_thread(work, *args))
        try:
            return await asyncio.shield(step)
        except asyncio.CancelledError:
            with contextlib.suppress(Exception):
                await step
            raise

    def _marked(self, path: Path, model_id: str, new: str, automatic: bool) -> Path:
        """The config written, its record made first (ВО21; blocking: in a thread, under the writers' lock): from the
        write to the check's verdict the database says what was written and which copy has the file as it was - a hub
        that ends, falls or is killed meanwhile leaves the way back (`_settle`). The copy. A write that failed leaves
        no record - unless the file has the new text all the same. The copy's name is taken before the record names it
        (ВО87: another write in the same second - its copy under a name the record could have meant)."""
        backup = llama_config.free_copy(path)
        record = {"model_id": model_id, "copy_id": model_id, "config": str(path), "backup": backup.name,
                  "left": llama_config.fingerprint(new), "automatic": automatic, "at": utc_now()}  # fmt: skip
        try:
            self._db.call(lambda conn: _put(conn, CHECKING_KEY, record))
            llama_config.write(path, new, backup=backup)
        except BaseException:
            with contextlib.suppress(OSError):  # a name taken and never filled is no copy
                if backup.stat().st_size == 0:
                    backup.unlink()
            with contextlib.suppress(Exception):  # not to be read either: the record stays, the way back looks again
                if llama_config.fingerprint(llama_config.read(path)) != record["left"]:
                    self._db.call(_forget)
            raise
        return backup

    @staticmethod
    def _take_back(record: dict[str, Any]) -> tuple[str, str]:
        """Settings written and not checked taken out of the config, by their record (ВО21; blocking: in a thread,
        under the writers' lock): the whole copy back while the file is as the tuning left it; the model's own lines
        from the copy when another wrote the file since (34.4: what others wrote stays) - under its new id when it
        was renamed since (36.1). Nothing to take back - said in the log, the file as it is: the settings are back
        already (the hub's stop), the copy is gone (ten later writes pushed it out), the model is gone from the file.
        The file's text after it, and why (ВО86 б): restored, same (the model's lines are the copy's already - another
        put them back), gone (the model is gone from the file), no copy, unreadable (the copy is not to be read or
        merged). A file that is not to be read or replaced now - OSError, ConfigError: nothing is done, the record is
        the caller's to keep."""
        path, model_id = Path(record["config"]), record["model_id"]
        now = llama_config.read(path)
        if not record["backup"]:
            return now, "no copy"
        backup = path.with_name(record["backup"])
        if not backup.is_file():
            log.warning("the settings tuning wrote for %s were not checked, and the copy %s is gone: they stay",
                        model_id, backup.name)  # fmt: skip
            return now, "no copy"
        if llama_config.fingerprint(now) == record.get("left"):
            llama_config.restore(path, backup)
            log.info("the unchecked settings of %s taken back: the copy %s", model_id, backup.name)
            return llama_config.read(path), "restored"
        try:
            source = llama_config.read(backup)
            was = record.get("copy_id") or model_id
            if was != model_id and _names(now, model_id):
                name = llama_config.model_view(now, model_id)["name"]
                source = llama_config.rename_model(source, was, model_id, name)
            back = llama_config.with_block(now, model_id, source)
        except llama_config.ConfigError as exc:
            log.warning("the unchecked settings of %s are not taken back: %s", model_id, exc)
            return now, "unreadable"
        if back == now:
            log.info("nothing of %s to take back: it is gone from the config, or its lines are as the copy %s has them",
                     model_id, backup.name)  # fmt: skip
            return now, "same" if _names(now, model_id) else "gone"
        llama_config.write(path, back)
        log.info("the unchecked settings of %s taken back: its own lines from the copy %s", model_id, backup.name)
        return back, "restored"

    def _kill(self) -> None:
        """The measuring program let go - with what it started (a launcher's child would keep the port and the
        graphics card)."""
        if self._process is not None:
            self._kill_process(self._process)

    @staticmethod
    def _kill_process(process: subprocess.Popen) -> None:
        if process.poll() is not None:
            return
        with contextlib.suppress(psutil.Error):
            for child in psutil.Process(process.pid).children(recursive=True):
                with contextlib.suppress(psutil.Error):
                    child.kill()
        with contextlib.suppress(OSError):
            process.kill()

    def request(self, model_id: str, auto: bool = False, *, background: bool | None = None) -> dict[str, Any]:
        """A model into the queue. `background` - it waits until the card has been still for QUIET_S: as automatic
        tuning does when not said; a tuning the hub's end interrupted waits so too, the person's own as well (ВО21)."""
        if model_id not in {m for m, _a, _b in self._queue} and self.job.get("model_id") != model_id:
            self._queue.append((model_id, auto, auto if background is None else background))
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._work())
        return self.state_job()

    def request_all(self, auto: bool = False) -> dict[str, Any]:
        """Every llama.cpp model of the config (after llama.cpp's update; «Подобрать для всех»)."""
        try:  # a file not in UTF-8 names its models too: each one's tuning says what is wrong with it (ВО16)
            text = llama_config.shown(llama_config.config_path())[0]
        except OSError:
            return self.state_job()
        for model_id in tunable(text):
            self.request(model_id, auto)
        return self.state_job()

    async def rename(self, model_id: str, new_id: str) -> None:
        """A model under a new id (36.1): what was measured stays its own - and so do settings written for it that
        wait for their check (ВО21): they are taken back, and it is measured again, under the new id. A tuning of it
        going on keeps its result under the new id, and its next steps measure the model under it (ВО86)."""
        if self._now == model_id:
            self._now = new_id
            if self.job.get("model_id") == model_id:
                self.job["model_id"] = new_id
        if model_id in self.results:
            self.results[new_id] = self.results.pop(model_id)
            await self._db.acall(lambda conn: _put(conn, RESULTS_KEY, self.results))

        def renamed(conn) -> None:
            record = checking(conn)
            if record is not None and record["model_id"] == model_id:
                _put(conn, CHECKING_KEY, {**record, "model_id": new_id})

        await self._db.acall(renamed)

    def cancel(self) -> dict[str, Any]:
        """«Остановить» (0.1.15 3а): the queue emptied and what measures let go, as for a senior (`_stop`) - but it is
        not a failure and the model is not measured again: what was kept before stays, or what the settings already
        written gave; a wait for the card ends without taking it."""
        self._queue.clear()
        self._stops += 1
        self._stopped = True
        self._stop()
        if self.job.get("status") == "waiting":
            self.job = {"status": "idle"}
        return self.state_job()

    def state_job(self) -> dict[str, Any]:
        return {**self.job, "queue": [m for m, _a, _b in self._queue]}

    async def _work(self) -> None:
        while self._queue:
            model_id, automatic, background = self._queue[0]
            # «Остановить» while the switch is read (portion 2, step 1): the queue is emptied - or another's by now
            stops = self._stops
            if not await self._wait(background, model_id, stops, automatic):
                if self._stops == stops:  # disabled while waiting, not a cancel that replaced the queue
                    self._queue.pop(0)
                self.job = {"status": "idle"}
                await self._publish()
                continue
            self._queue.pop(0)
            try:
                if (await self.tune(model_id, automatic=automatic)).get("status") == "halted":
                    self._queue.append((model_id, automatic, True))  # background now: once the card is still
            finally:
                self._card.give(TUNE)  # taken in `_wait`

    async def _wait(self, background: bool, model_id: str, stops: int, automatic: bool) -> bool:
        """Until the card is still (48.9б2: no local request - a cloud chat is not on the card -, nobody holding it,
        its load low, no game on it; a download is not on it) - by the person's «Подобрать» at once, background work
        (automatic, stopped by a senior) once it has been still for QUIET_S, counted from now; then the card is
        tuning's (48.9б1: TUNE, from local requests too), taken in the same step; a senior stops it (`_stop`). False -
        «Остановить» came meanwhile (0.1.15 3а), since `stops` was counted (portion 2, step 1: before the switch was
        read): the card is not taken."""
        quiet = Quiet(self._card)
        while True:
            # Read again after every wait, before taking the card. Cancel can replace the queue during this read.
            if automatic and not await self._db.acall(auto):
                return False
            if self._stops != stops:
                return False
            ready = quiet.look() if background else self._card.still()
            if ready and self._card.try_take(TUNE, chats=True, stop=self._stop, model=model_id):
                return True
            # what it waits for, for the window (48.9д): the person's card, the quiet, the card free now - and what
            # holds the card, by name: a game, another program's model (after 45.5)
            why = "given" if self._card.given else "quiet" if background else "busy"
            held = None if self._card.given else self._card.other()
            if self.job.get("status") != "waiting" or self.job.get("why") != why or self.job.get("card") != held:
                self.job = {"status": "waiting", "model_id": model_id, "why": why, **({"card": held} if held else {})}
                await self._publish()
            await asyncio.sleep(WAIT_S)

    def _stop(self) -> None:
        """A senior needs the card (48.9б1: the Studio, a local request, an install's trial): what measures is let go -
        llama-bench or llama-server -, a check of written settings ends first, no step starts after it. «halted»:
        nothing kept, the model waits its turn again."""
        self._halt.set()
        self._kill()

    async def _watch(self) -> None:
        """While it measures: a local request stops it as a senior does (48.9б1) - one that is not llama-swap's (a
        local chat model of another program's) does not pass the card's gate; the gate's are stopped there at once. A
        game on the card is only noted (48.9б4): the measuring goes on to its end, what it finds is not kept. And every
        TICK_S the window hears how far it got (0.1.15 step 4): llama-bench loading the model is silent for minutes."""
        told = time.monotonic()
        while not self._card.asked:
            self._played.look()
            if time.monotonic() - told >= TICK_S:
                told = time.monotonic()
                if self.job.get("status") == "measuring":
                    await self._publish(False)
            await asyncio.sleep(WAIT_S)
        self._stop()

    async def _publish(self, persist: bool = True) -> None:
        await self._bus.publish("tune.changed", {"job": self.state_job()}, persist=persist)

    async def tune(self, model_id: str, *, automatic: bool = False) -> dict[str, Any]:
        """Measures, chooses, writes and checks; the result is kept (the window shows it beside the model). Measuring a
        local request or an install stops is not a result: {"status": "halted"}, nothing kept - nor measuring with a
        game on the card meanwhile (48.9б4: its numbers were the game's too), looked at when it is to write and at the
        end; the model waits its turn again as background work. Stopped by the person's «Остановить» (0.1.15 3а):
        {"status": "stopped"}, nothing kept - not a failure, not measured again; once settings were written, what they
        gave is kept (`_tune`). The drafts waiting for the model hear of it (`on_tuned`: one that gave nothing goes)
        only once each was measured to its end (0.1.15 3б, the user's word): a failure or a stop of llama-bench or of
        the draft's measuring, a senior, a game - the draft stays on the disk, waiting; «Ускорить» takes it again."""
        # each measuring with its step and its own start (0.1.15 step 4: the window says how long this one has gone)
        self.job = {"status": "measuring", "model_id": model_id, "step": "bench", "done": 0, "total": 0,
                    "since": time.time()}  # fmt: skip
        self._now = model_id
        self._halt.clear()
        self._stopped = False
        self._automatic = automatic
        self._drafts_measured = False
        self._played = Played(self._card)
        watch = asyncio.create_task(self._watch())
        await self._publish()
        try:
            result = await self._tune(model_id)
            if self._played.look():  # a game came meanwhile (48.9б4): stopped work, not a result
                raise _Halted
        except Exception as exc:  # any failure is this model's own (ВО16): said in words, the queue goes on
            if self._stopped:  # «Остановить»: what was kept before stays (0.1.15 3а) - not measured again (ВО86)
                log.info("tuning %s stopped by the person", model_id)
                kept = self.results.get(self._now or model_id)
                if isinstance(kept, dict) and kept.pop("unfinished", None) is not None:
                    await self._db.acall(lambda conn: _put(conn, RESULTS_KEY, self.results))
                self.job = {"status": "idle"}
                await self._publish()
                return {"status": "stopped"}
            if self._halt.is_set() or self._played.look():  # stopped for a local request or an install (llama-bench
                # killed), or measured beside a game (48.9б4): not a result
                why = "a local request or an install began" if self._halt.is_set() else "a game was on the card"
                log.info("tuning %s stopped: %s; measured again later", model_id, why)
                self.job = {"status": "idle"}
                await self._publish()
                return {"status": "halted"}
            result = {"status": "failed", "error": _words(exc, f"tuning {model_id}")}
        finally:
            watch.cancel()
        result["at"] = utc_now()
        model_id = self._now or model_id  # renamed meanwhile (ВО86): kept under the new id
        self.results[model_id] = result
        await self._db.acall(lambda conn: _put(conn, RESULTS_KEY, self.results))
        self.job = {"status": "idle"}
        await self._publish()
        # stopped (0.1.15 3а) or a draft not measured to its end (3б): the draft waits on
        if self.on_tuned is not None and self._drafts_measured and not self._stopped:
            try:  # the drafts that gave nothing go (42.5): its failure is not the tuning's
                await self.on_tuned(model_id, result)
            except Exception:
                log.exception("after tuning %s", model_id)
        return result

    async def _tune(self, model_id: str) -> dict[str, Any]:
        """llama-bench's settings, then with them where the experts go (44.2: `moe`, only a Mixture-of-Experts model),
        then guessing ahead (42.4: `spec`): each step's failure is its own, what the steps before gave stays -
        llama-bench's too (0.1.15 3б: missing, fallen or giving nothing - the rest is measured with the config's
        settings). Stopped by the person's «Остановить» after llama-bench's settings were written (0.1.15 3а): what was
        written is kept - the window says what the config has -, no step after it; after llama-bench failed - nothing
        is kept: nothing was written."""
        result = await self._tune_bench(model_id)
        if result["status"] == "better":  # ВО86: written and checked - kept now; the hub ending before the rest is
            # measured leaves it marked, and the next start measures the model again (`start`)
            kept = {**result, "at": utc_now(), "unfinished": {"automatic": self._automatic}}
            self.results[self._now or model_id] = kept
            await self._db.acall(lambda conn: _put(conn, RESULTS_KEY, self.results))
        for key, step in (("moe", self._tune_moe), ("spec", self._tune_spec)):
            try:
                if self._halt.is_set():  # stopped during the check before: no step unloads a senior's model (48.9б1)
                    raise _Halted
                found = await step(self._now or model_id)  # under its new id, renamed meanwhile (ВО86)
            except Exception as exc:  # one nobody foresaw too (ВО16): the step's own, what was written stays said
                if self._stopped:
                    if result["status"] == "failed":  # llama-bench's failure is not what a stop keeps (3б)
                        raise
                    return result
                if self._halt.is_set() or isinstance(exc, _Halted):  # a senior; a game (48.9б4) - the whole tuning's
                    raise
                found = {"status": "failed", "error": _words(exc, f"{key} for {model_id}")}
            if found is not None:
                result[key] = found
        return result

    async def _tune_moe(self, model_id: str) -> dict[str, Any] | None:
        """Where a Mixture-of-Experts model's experts go (44.2), with the settings llama-bench left: each placement
        (moe_variants) measured by llama-server itself - its answers and its reading of a long question - the pick
        (moe_choice) written and checked as the rest. None - not such a model, or nothing to measure. {status: better
        (written) | same, kind, settings, placed (where the command keeps the experts after it), before and after
        ({tg, pp}), measured}."""
        text = await asyncio.to_thread(llama_config.read, llama_config.config_path())
        view = llama_config.model_view(text, model_id)
        info = await asyncio.to_thread(model_info, Path(view["file"]))
        if not info.get("expert_bytes"):
            return None
        build = await asyncio.to_thread(llama_config.server_flags, server_path(text))
        mmproj = 0
        if view.get("mmproj"):
            with contextlib.suppress(OSError):
                mmproj = Path(view["mmproj"]).stat().st_size
        variants = moe_variants(view, info, self._space(), build, mmproj=mmproj)
        if not variants:
            return None
        params = await self._db.acall(lambda conn: sampling(conn, model_id))
        reading = not view.get("context") or view["context"] >= READ_MIN_CONTEXT
        self.job.update(status="measuring", step="moe", done=0, total=len(variants), since=time.time())
        await self._publish()
        await self._unload()  # the check of llama-bench's settings loaded the model in llama-swap
        measured: list[dict[str, Any]] = []
        for variant in variants:
            port = free_port()
            try:
                argv = spec_command(text, model_id, variant["changes"], build, port)
                found = await asyncio.to_thread(self._serve, argv, port, params, reading=reading)
            except (TuneError, llama_config.ConfigError) as exc:
                log.info("the experts of %s, %s: %s", model_id, variant["name"], exc)
                measured.append({**variant, "error": str(exc)})
                continue
            finally:
                self.job["done"] = self.job.get("done", 0) + 1
                await self._publish(False)
            measured.append({**variant, **found})
        log.info("the experts of %s measured: %s", model_id, measured)
        pick = moe_choice(measured)
        if "tg" not in pick:
            raise TuneError(pick.get("error") or tr("llama-server не ответил"))
        placed = {"gpu_layers": view["gpu_layers"], "cpu_moe": view["cpu_moe"], "n_cpu_moe": view["n_cpu_moe"],
                  "moe_cache_mib": view["moe_cache_mib"], **pick["changes"]}  # fmt: skip
        out = {"kind": pick["name"], "settings": pick["changes"], "placed": placed,  # 44.5: the window's «as it left»
               "before": {key: measured[0][key] for key in ("tg", "pp") if key in measured[0]},
               "after": {key: pick[key] for key in ("tg", "pp") if key in pick},
               "measured": [{key: m[key] for key in ("name", "changes", "tg", "pp", "error") if key in m}
                            for m in measured]}  # fmt: skip
        backup = await self._write(model_id, lambda now: llama_config.edit(now, model_id, pick["changes"], build=build))
        return {"status": "better", **out, "backup": backup} if backup else {"status": "same", **out}

    async def _tune_spec(self, model_id: str) -> dict[str, Any]:
        """Guessing ahead (42.4), with the settings llama-bench left: each variant (spec_variants) measured by
        llama-server itself, the pick (spec_choice) written and checked as the rest. {status: better (written) |
        same | unsupported (the build has no --spec-type), kind, spec_type, before (tokens a second without it),
        after, accepted, measured, short (what a draft lacks), draft (the picked one's file name)}."""
        text = await asyncio.to_thread(llama_config.read, llama_config.config_path())
        build = await asyncio.to_thread(llama_config.server_flags, server_path(text))
        if build is None or llama_config.spelled("spec_type", build)[1] is None:  # 12д: and where a build that can is
            return {"status": "unsupported", "advice": await asyncio.to_thread(engines.advice, server_path(text))}
        view = llama_config.model_view(text, model_id)
        info = await asyncio.to_thread(model_info, Path(view["file"]))
        drafts, waiting = await self._find_drafts(model_id, view)
        variants, short = spec_variants(view, info, self._space(), build, drafts)
        params = await self._db.acall(lambda conn: sampling(conn, model_id))
        self.job.update(status="measuring", step="spec", done=0, total=len(variants), since=time.time())
        await self._publish()
        await self._unload()  # the check of llama-bench's settings loaded the model in llama-swap
        measured: list[dict[str, Any]] = []
        for variant in variants:
            port = free_port()
            try:
                argv = spec_command(text, model_id, variant["changes"], build, port)
                found = await asyncio.to_thread(self._serve, argv, port, params)
                if "draft_model" in variant["changes"] and found["accepted"] is None:
                    # 42.7: llama.cpp did not take the draft (another vocabulary) and went on without guessing - its
                    # speed is the model's own and the noise, the draft held in the memory all the same
                    raise TuneError(tr("llama.cpp не взял черновую модель: {error}", error=_said(server_log(), "draft")
                                       or tr("за замер она не угадала ни одного токена")))  # fmt: skip
                if variant["changes"]["spec_type"] == "draft-mtp" and found["accepted"] is None:  # 44.3, as 42.7
                    raise TuneError(tr("llama.cpp не стал угадывать слоем MTP модели: {error}",
                                       error=_said(server_log(), "mtp")
                                       or tr("за замер он не угадал ни одного токена")))  # fmt: skip
            except (TuneError, llama_config.ConfigError) as exc:
                if variant["name"] == "none":  # nothing to compare with
                    raise
                log.info("guessing ahead for %s, %s: %s", model_id, variant["name"], exc)
                measured.append({key: variant[key] for key in ("name", "draft") if key in variant} | {
                    "error": str(exc)})  # fmt: skip
                continue
            finally:
                self.job["done"] = self.job.get("done", 0) + 1
                await self._publish(False)
            measured.append({**variant, **found})
        log.info("guessing ahead for %s measured: %s", model_id, measured)
        pick = spec_choice([m for m in measured if "tg" in m])
        out = {"kind": pick["name"], "spec_type": pick["changes"]["spec_type"], "before": measured[0]["tg"],
               "after": pick["tg"], "accepted": pick.get("accepted"), "short": short, "draft": pick.get("draft", ""),
               "measured": [{key: m[key] for key in ("name", "draft", "tg", "accepted", "error") if key in m}
                            for m in measured]}  # fmt: skip
        backup = await self._write(model_id, lambda now: llama_config.edit(now, model_id, pick["changes"], build=build))
        done = {m["changes"].get("draft_model") for m in measured if "tg" in m}  # to its end
        self._drafts_measured = waiting <= done  # 0.1.15 3б: else none of them goes
        return {"status": "better", **out, "backup": backup} if backup else {"status": "same", **out}

    async def _find_drafts(self, model_id: str, view: dict[str, Any]) -> tuple[list[dict[str, Any]], set[str]]:
        """The draft models to measure: those found for this model (42.5: paired, downloaded; 44.8: each made for
        it) and the one its command has; each with its file's header (the memory estimate, its kind). And the files of
        those found - waiting for this measuring (0.1.15 3б: one whose header is not read, too)."""
        paths = list(await self._drafts(model_id, Path(view["file"]))) if self._drafts is not None else []
        waiting = {str(path) for path in paths}
        own = Path(view["spec"]["draft"]) if view["spec"]["draft"] else None
        if own is not None and own.is_file() and own not in paths:
            paths.append(own)
        out = []
        for path in paths:
            try:
                out.append({"path": path, "info": await asyncio.to_thread(model_info, path)})
            except (OSError, GGUFError) as exc:
                log.info("the draft %s for %s: %s", path, model_id, exc)
        return out, waiting

    async def _write(self, model_id: str, edit: Callable[[str], str | None]) -> str | None:
        """The config changed under the writers' lock - `edit` of the file as it is now, not as it was before the
        measuring (34.4: an install may have written it since - a change over the old text took away three models added
        meanwhile, 2026-11-08); then the model loaded with it (the check). It does not start - its own lines back
        (what others wrote meanwhile stays) and TuneError. The copy's name; None - nothing to change. Measured with a
        game on the card (48.9б4) - nothing written: _Halted. The write and its check are one whole (ВО21): the write's
        record is made before it (`_marked`) and goes with the check's verdict - the model started: the settings stay;
        it did not: they are taken back by the record (`_take_back`). The hub ending between the two cancels this
        task: the record stays, and the hub's stop - or, after a kill, the next hub's start - takes the settings back
        (`_settle`); the write itself and the way back are not cut in half by it (`_whole`)."""
        if self._played.look():
            raise _Halted
        path = llama_config.config_path()
        async with llama_config.writing():
            await self._settle()  # a record the hub's start could not settle (the file was not to be read then)
            text = await asyncio.to_thread(llama_config.read, path)
            if model_id not in llama_config.model_blocks(text):
                raise TuneError(tr("«{model}» убрали из config.yaml, пока шёл замер", model=model_id))
            new = edit(text)
            if new is None or new == text:
                return None
            self.job.update(status="checking")
            await self._publish()
            backup = await self._whole(self._marked, path, model_id, new, self._automatic)
            await asyncio.sleep(WATCH_S)  # llama-swap has seen the new file: the check is not answered by the old one
            # only what this write changed is asked of llama-swap, and it changes no context (ВО17: llama-swap tells
            # none of a person's own block - waited for, every tuning of it ended «не запустилась», the model not asked)
            ok, problem = await llama_config.reloaded(self._url, list(llama_config.model_blocks(new)))
        checked = await self._check(model_id) if ok or problem == tr(llama_config.NOT_ANSWERING) else {
            "ok": False, "error": problem}  # fmt: skip
        if not checked.get("ok"):
            async with llama_config.writing():  # its own model's lines back; what others wrote meanwhile stays
                record = await self._db.acall(checking)  # as a rename since left it (36.1)
                now = await asyncio.to_thread(llama_config.read, path)
                back, why = await self._whole(self._take_back, record) if record else (now, "no copy")
                await self._db.acall(_forget)  # the verdict: not started, taken back
                await llama_config.reloaded(self._url, list(llama_config.model_blocks(back)))
            error = checked.get("error") or tr("нет ответа")
            if back != now:
                raise _NotStarted(tr("с новыми настройками модель не запустилась ({error}) — конфиг возвращён",
                                     error=error))  # fmt: skip
            # (ВО86) the file as it was: nothing of the model's to put back, or the copy gone or not to be read
            if not _names(back, (record or {}).get("model_id") or model_id):
                raise _NotStarted(tr("с новыми настройками модель не запустилась ({error}); возвращать нечего — "
                                     "модели уже нет в config.yaml", error=error))  # fmt: skip
            if why == "same":  # (ВО86 б) another put its lines back meanwhile - by hand, «Вернуть»
                raise _NotStarted(tr("с новыми настройками модель не запустилась ({error}); прежние настройки уже на "
                                     "месте", error=error))  # fmt: skip
            raise _NotStarted(tr("с новыми настройками модель не запустилась ({error}); прежние настройки не "
                                 "возвращены — подробности в журнале хаба", error=error))  # fmt: skip
        await self._db.acall(_forget)  # the verdict: started, the settings stay
        return backup.name

    async def _tune_bench(self, model_id: str) -> dict[str, Any]:
        """llama-bench's settings: measured, the fastest written and checked. llama-bench missing, fallen or giving
        nothing (0.1.15 3б), or the model not started with its settings - the config back (portion 2, step 3) -
        {status: failed, error}: the experts and guessing ahead are measured all the same, with the config's settings;
        nothing to measure for the model (not llama.cpp's, a number in its command the hub did not read, no file, an
        unreadable header, gone from the config while it measured) - TuneError."""
        path = llama_config.config_path()
        text = await asyncio.to_thread(llama_config.read, path)
        view = llama_config.model_view(text, model_id)
        if not runtimes.measured(view):
            raise TuneError(tr("«{model}» запускается не llama.cpp или её команда записана в одну строку — подбирать "
                               "нечего", model=model_id))  # fmt: skip
        if unread := llama_config.unread(view):  # ВО16: measured with another number, it would be another model's
            raise TuneError(tr("в команде «{model}» AFO не разобрала {flags} — запишите в config.yaml число, тогда "
                               "подбор пойдёт", model=model_id, flags=unread))  # fmt: skip
        file = Path(view["file"])
        if not file.is_file():
            raise TuneError(tr("нет файла модели: {path}", path=file))
        info = await asyncio.to_thread(model_info, file)
        try:
            measured = await self._bench_all(text, view, info, file)
        except TuneError as exc:
            log.info("llama-bench for %s: %s; the experts and guessing ahead are measured all the same", model_id, exc)
            return {"status": "failed", "error": str(exc)}
        log.info("measured %s: %s", model_id, measured)
        judged: dict[str, Any] = {}

        def edit(now: str) -> str | None:  # by the config as it is when the measuring ends
            view = llama_config.model_view(now, model_id)
            choice, before = best(measured), current(view, measured)
            judged.update(choice=choice, before=before)
            if same(view, choice) or not worth(choice, before):
                return None
            return llama_config.edit(now, model_id, changes_for(choice))

        try:
            backup = await self._write(model_id, edit)
        except _NotStarted as exc:  # the config came back (portion 2, step 3): the rest measured with its settings
            if self._halt.is_set():  # a senior or «Остановить» while it was checked: as before
                raise
            log.info("llama-bench's settings for %s: %s; the experts and guessing ahead are measured all the same",
                     model_id, exc)  # fmt: skip
            return {"status": "failed", "error": str(exc)}
        choice, before = judged["choice"], judged["before"]
        if backup is None:
            return {"status": "same", "before": before, "after": before or choice, "settings": {}}
        changes = changes_for(choice)
        log.info("tuned %s: %s -> %s tok/s with %s", model_id, (before or {}).get("tg"), choice["tg"], changes)
        return {"status": "better", "before": before, "after": choice, "settings": changes, "backup": backup}

    async def _bench_all(self, text: str, view: dict[str, Any], info: dict[str, Any],
                         file: Path) -> list[dict[str, Any]]:  # fmt: skip
        """llama-bench run for each KV cache type (`caches`), what it measured. One type falling is its own (portion
        2, step 2: llama.cpp makes no context with q8_0 - f16 is measured all the same). TuneError - it is missing
        beside llama-server, fell on each type (the first one's words) or gave nothing (0.1.15 3б); let go for a senior
        or «Остановить» - _Halted, not a failure."""
        bench = bench_path(text)
        threads = psutil.cpu_count(logical=False) or os.cpu_count() or 4
        if self._automatic and sys.platform == "darwin":
            threads = max(1, min(4, threads // 2))
        depth = DEPTH if (info.get("context_trained") or 0) >= 2 * DEPTH else 0
        kinds = caches(view, info, info.get("size_bytes") or file.stat().st_size, self._space())
        self.job.update(total=sum(len(flash(k)) for k in kinds) * len(UBATCHES) * 2)  # each: a prompt and an answer
        await self._publish(False)  # before llama-bench loads the model - minutes to its first line (0.1.15 step 4)
        await self._unload()
        loop = asyncio.get_running_loop()

        def progress() -> None:  # in the measuring thread
            self.job["done"] = self.job.get("done", 0) + 1
            asyncio.run_coroutine_threadsafe(self._publish(False), loop)

        measured: list[dict[str, Any]] = []
        fell: list[TuneError] = []
        for kind in kinds:
            try:
                lines = await asyncio.to_thread(self._run, command(bench, view, kind, threads=threads, depth=depth),
                                                progress)  # fmt: skip
            except TuneError as exc:
                if self._halt.is_set():  # killed with nothing measured: let go, not fallen (48.9б1, 0.1.15 3а)
                    raise _Halted from None
                log.info("llama-bench with the %s cache: %s; the other types are measured all the same", kind, exc)
                fell.append(exc)
                continue
            if self._halt.is_set():
                raise _Halted
            measured += results(lines)
        if not measured:
            if fell:
                raise fell[0]
            raise TuneError(tr("llama-bench не дал замеров — подробности в журнале хаба"))
        return measured

    async def _unload(self) -> None:
        """The graphics card free for measuring: llama-swap lets its models go - not once tuning is stopped
        (48.9б1): the model loaded now is a senior's."""
        if self._halt.is_set():
            raise _Halted
        with contextlib.suppress(httpx.HTTPError):
            async with httpx.AsyncClient(timeout=30.0) as http:
                await http.post(f"{self._url}/api/models/unload")
        await asyncio.sleep(1.0)

    def _bench(self, args: list[str], progress: Callable[[], None]) -> list[str]:
        """llama-bench, its jsonl lines as they come (blocking: in a thread)."""
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        lines: list[str] = []
        # A full stderr pipe deadlocks the JSON reader. Keep diagnostics off the pipe and read only their tail.
        with tempfile.TemporaryFile() as diagnostics:
            process = self._process = subprocess.Popen(
                args,
                stdout=subprocess.PIPE,
                stderr=diagnostics,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=flags,
            )
            expired = threading.Event()

            def expire() -> None:
                if process.poll() is None:
                    expired.set()
                    self._kill_process(process)

            timer = threading.Timer(BENCH_TIMEOUT_S, expire)
            timer.start()
            try:
                if self._halt.is_set():
                    self._kill_process(process)
                assert process.stdout is not None
                with process.stdout:
                    for text in process.stdout:
                        if text.lstrip().startswith("{"):
                            lines.append(text)
                            progress()
                code = process.wait()
            finally:
                timer.cancel()
                timer.join()
                self._kill_process(process)
                process.wait()
            if expired.is_set():
                raise TuneError(tr("замер превысил лимит времени"))
            diagnostics.seek(max(0, diagnostics.tell() - 8192))
            error = diagnostics.read().decode("utf-8", "replace")
        if code:
            tail = " ".join(error.strip().splitlines()[-3:])
            if not lines:
                raise TuneError(tr("llama-bench не смог: {error}", error=tail or code))
            log.warning("llama-bench stopped (exit %s) after %d measurements: %s", code, len(lines), tail)
        return lines

    def _serve(self, argv: list[str], port: int, params: dict[str, Any], *, reading: bool = False) -> dict[str, Any]:
        """llama-server run with this command past llama-swap and its answers measured (42.4; blocking: in a thread):
        a short warm-up, then each of SPEC_PROMPTS at the model's sampling (`params`) - tokens a second by llama.cpp's
        own timings, and how many of the guessed tokens were right; `reading` - and how fast it reads LONG_PROMPT
        (44.2: `pp`); then the server is let go. A server that does not start says why in its log; stopped for a
        chat - _Halted."""
        log_path = server_log()
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "wb") as out:  # not a pipe: llama-server writes a lot, and an unread pipe stops it
            self._process = subprocess.Popen(argv, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # fmt: skip
        url = f"http://127.0.0.1:{port}"
        try:
            with httpx.Client(timeout=httpx.Timeout(CHECK_TIMEOUT_S, connect=2.0)) as http:
                self._healthy(http, url, log_path)
                body = {**params, "seed": SEED, "stream": False}
                self._ask(http, url, {**body, "messages": [{"role": "user", "content": "Hi"}], "max_tokens": 4})
                speeds, drafted, right = [], 0, 0
                for prompt in SPEC_PROMPTS:
                    timings = self._ask(http, url, {**body, "messages": [{"role": "user", "content": tr(prompt)}],
                                                    "max_tokens": SPEC_TOKENS})  # fmt: skip
                    speeds.append(float(timings["predicted_per_second"]))
                    drafted += int(timings.get("draft_n") or 0)
                    right += int(timings.get("draft_n_accepted") or 0)
                if reading:
                    timings = self._ask(http, url, {**body, "messages": [{"role": "user", "content": LONG_PROMPT}],
                                                    "max_tokens": 1})  # fmt: skip
                    read = float(timings["prompt_per_second"])
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            if self._halt.is_set():
                raise _Halted from exc
            raise TuneError(tr("llama-server не ответил: {error}", error=_tail(log_path) or exc)) from exc
        finally:
            self._kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self._process.wait(10)
        out = {"tg": round(sum(speeds) / len(speeds), 1), "accepted": round(right / drafted, 2) if drafted else None}
        if reading:
            out["pp"] = round(read, 1)
        return out

    def _healthy(self, http: httpx.Client, url: str, log_path: Path) -> None:
        """Until llama-server has loaded the model (its /health answers 200); it quit - its log's last words."""
        deadline = time.monotonic() + SERVE_TIMEOUT_S
        while True:
            if self._halt.is_set():
                raise _Halted
            if self._process is None or self._process.poll() is not None:
                raise TuneError(tr("llama-server не запустился: {error}", error=_tail(log_path) or tr("нет ответа")))
            with contextlib.suppress(httpx.HTTPError):
                if http.get(f"{url}/health", timeout=2.0).status_code == 200:
                    return
            if time.monotonic() > deadline:
                raise TuneError(tr("llama-server не загрузил модель за {seconds} с", seconds=int(SERVE_TIMEOUT_S)))
            time.sleep(HEALTH_S)

    @staticmethod
    def _ask(http: httpx.Client, url: str, body: dict[str, Any]) -> dict[str, Any]:
        answer = http.post(f"{url}/v1/chat/completions", json=body)
        answer.raise_for_status()
        return answer.json()["timings"]

    async def _load(self, model_id: str) -> dict[str, Any]:
        """The model loaded with its whole context and one short answer: it fits with the new settings. llama-swap
        still rereading the file is asked again (for llama_config.RELOAD_S)."""
        started = time.monotonic()
        body = {"model": model_id, "messages": [{"role": "user", "content": "Hi"}], "max_tokens": 4}
        try:
            async with httpx.AsyncClient(timeout=CHECK_TIMEOUT_S) as http:
                while True:
                    answer = await http.post(f"{self._url}/v1/chat/completions", json=body)
                    if answer.status_code == 200 or RELOADING not in answer.text or \
                            time.monotonic() - started > llama_config.RELOAD_S:  # fmt: skip
                        break
                    await asyncio.sleep(RETRY_S)
        except httpx.HTTPError as exc:
            return {"ok": False, "error": exc.__class__.__name__}
        ok = answer.status_code == 200 and bool((answer.json() or {}).get("choices"))
        error = "" if ok else f"llama-swap {answer.status_code}: {answer.text[:200]}"
        if "exited prematurely" in error and (words := await llama_config.said(self._url, model_id)):  # 0.1.12
            error += f" - llama.cpp: {words}"
        return {"ok": ok, "error": error, "seconds": round(time.monotonic() - started, 1)}
