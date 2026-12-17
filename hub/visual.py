"""Pictures and videos (D55, stage 29): what the hub asks of a picture model and how it checks the answer.

- The trial picture (29.3): a model just installed draws one small picture through llama-swap's OpenAI address
  (llama-swap starts its sd-server by the request's `model`, 29.1); it counts only when it is a picture.
- A blank picture: stable-diffusion.cpp on Vulkan can answer «success» with a flat grey one when the memory ran out
  (#1220), and a NaN gives a black one. Such a PNG compresses to almost nothing - a real one keeps half its size and
  more (29.1) - so only then are its pixels decoded and their spread looked at.
- The pictures people ask for (29.4): one job at a time, a synchronous `POST /sdapi/v1/txt2img` through llama-swap
  (it holds the model while the picture is drawn - the asynchronous API lets go of it, and a chat's request could
  swap sd-server out in the middle, 29.1); meanwhile `/upstream/<model>/sdapi/v1/progress` gives the step and a
  preview, sent to the window as events; «Стоп» unloads the model - the picture ends within a fraction of a second.
  The file goes to data/media/<year-month>/<job>.png, kept within D30's term and size (hub/retention.py).
- The ladder (29.4б): a picture that does not come out - the engine refused or fell, the answer is blank, no answer
  in time - is tried again by itself, a rung lower: a quarter of the pixels, then a lighter model (its own size in
  the same shape, then smaller). The rung it came out on is remembered for that model on this computer (a settings
  row, by the build, the card and its memory - data moved to another computer does not take it along): the next
  picture begins there. The weights' place in memory and the VAE in tiles after running out are the engine's own
  rungs (29.1). The last rung (29.4в): where the engine is the card's build, each model has a second block on the
  processor's (`<model>-cpu`, hub/model_install.py) - when nothing came out on the card, the lightest model there
  draws it, no more than CPU_PIXELS; the cloud's card comes after it, with 29.7.
- A chat's model draws too (29.6): the tool generate_image - offered to a chat begun once a picture model is here;
  the picture is drawn as any other (this computer's model, the ladder), waited for, and its PNG kept with the chat
  in data/blobs (as long as the chat, D30) - the window shows it under the call; the model hears what was drawn in
  words, never the picture. Its answer stopped - the picture is stopped.
- «По картинке» (29.6б): a source - one drawn here, one a chat holds, a PNG sent - goes to the engine's
  `/sdapi/v1/img2img` with how much to change it (denoising strength); the engine crops and resizes it to the size
  asked (29.6б live), so the size follows its shape. Only a model of several steps follows a source - SDXS's one step
  draws anew whatever the strength (live) - and so the ladder skips the others. The source is kept beside the job
  (data/media/<month>/<job>-source.png): each rung sends it again.
- A video (29.8а): Wan2.2-TI2V-5B on the same engine; sd-server draws it only in the background - `vid_gen`, then
  its job looked at (`/sdcpp/v1/jobs/<id>`), through llama-swap's `/upstream/<model>/` (it loads the model) - and
  so llama-swap holds nothing meanwhile: a local chat model's request would swap the video's engine out under it
  (29.8 live). The hub holds the card itself (hub/gpu_card.py): while a video is drawn its llama-swap provider waits
  before each answer (`GpuCard.gate`; a «loading» line says why); an install's trial holding it, a job waits;
  tuning holding it is stopped first (48.9б1: the Studio is the person's, before tuning). The
  result is an animated WebP (the engine's own, 29.8 live); its MP4 (29.8в) is made once by ffmpeg when asked for -
  ffmpeg fetched the first time (hub/ffmpeg.py) - and kept beside it.
- What a picture was drawn from - the prompt, the seed, the steps - goes into its PNG under «parameters», as
  stable-diffusion.cpp and A1111 keep it; the engine's own text is kept, but written as PNG has it: its UTF-8 in a
  tEXt (Latin-1 by the rules) becomes an iTXt, so a Russian prompt reads back.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import functools
import hashlib
import json
import logging
import random
import re
import shutil
import struct
import tempfile
import threading
import time
import uuid
import zlib
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from common.i18n import N_, decimal, tr
from common.picture_sizes import (
    CPU_PIXELS,
    FPS,
    SECONDS,
    SHAPES,
    SIDES,
    clip_of,
    fit,
    frames_for,
    half,
    moved,
    shape_of,
    shaped,
    size_for,
    trial_size,
    video_size,
)

from . import enhance, ffmpeg, film_prompts, hf, llama_config
from .db import utc_now
from .engines import EngineError
from .gpu_card import ASKER, MAC, STOP_UNKNOWN, STUDIO, GpuCard, rank

log = logging.getLogger("hub.visual")

TRIAL_PROMPT = "a red fox sitting in fresh snow at sunrise, detailed photo"  # i18n: keep (the model reads it)
TRIAL_SIZE = 512
TRIAL_TIMEOUT_S = 900.0  # a big model on a slow processor takes minutes (29.1: FLUX.2-klein 512² - 92 s on 24 cores)
FLAT_RATIO = 0.02  # a PNG smaller than this share of its pixels' bytes is looked at closer
FLAT_SPREAD = 4.0  # brightness spread below this: one colour
SAMPLES = 64  # a grid of this many points a side is enough to see a spread
CHANNELS = {0: 1, 2: 3, 4: 2, 6: 4}  # PNG colour types: grey, RGB, grey and alpha, RGBA
SIGNATURE = b"\x89PNG\r\n\x1a\n"
PARAMETERS = b"parameters"  # the key stable-diffusion.cpp and A1111 keep a picture's prompt, seed and steps under
TEXTS = (b"tEXt", b"iTXt", b"zTXt")


class PictureError(ValueError):
    """Not a PNG this module reads (8 bits a channel, not interlaced, no palette)."""


def _png(data: bytes) -> tuple[int, int, int, bytes]:
    if not data.startswith(SIGNATURE):
        raise PictureError("not a PNG")
    pos, header, idat = 8, None, []
    while pos + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos : pos + 8])
        body = data[pos + 8 : pos + 8 + length]
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
        pos += 12 + length
    if header is None or not idat:
        raise PictureError("no header or no pixels")
    width, height, depth, colour, _compression, _filter, interlace = header
    if depth != 8 or interlace or colour not in CHANNELS:
        raise PictureError(f"depth {depth}, colour type {colour}, interlace {interlace}")
    return width, height, CHANNELS[colour], b"".join(idat)


def pixels(data: bytes) -> tuple[int, int, int, bytearray]:
    """A PNG's pixels: width, height, channels, the rows one after another (each filter undone)."""
    width, height, channels, compressed = _png(data)
    try:
        raw = zlib.decompress(compressed)
    except zlib.error as exc:
        raise PictureError(str(exc)) from exc
    stride = width * channels
    if len(raw) < height * (stride + 1):
        raise PictureError("rows missing")
    out = bytearray(height * stride)
    prev = bytearray(stride)
    for y in range(height):
        at = y * (stride + 1)
        kind, line = raw[at], bytearray(raw[at + 1 : at + 1 + stride])
        if kind == 1:
            for i in range(channels, stride):
                line[i] = (line[i] + line[i - channels]) & 255
        elif kind == 2:
            line = bytearray((a + b) & 255 for a, b in zip(line, prev, strict=True))
        elif kind == 3:
            for i in range(stride):
                line[i] = (line[i] + ((line[i - channels] if i >= channels else 0) + prev[i]) // 2) & 255
        elif kind == 4:
            for i in range(stride):
                a = line[i - channels] if i >= channels else 0
                b, c = prev[i], prev[i - channels] if i >= channels else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        elif kind != 0:
            raise PictureError(f"filter {kind}")
        out[y * stride : (y + 1) * stride] = line
        prev = line
    return width, height, channels, out


def blank(data: bytes) -> bool:
    """Whether a picture is one flat colour - or no picture at all."""
    try:
        width, height, channels, compressed = _png(data)
        if len(compressed) > FLAT_RATIO * width * height * channels:
            return False  # a real picture: it does not compress to nothing
        width, height, channels, rows = pixels(data)
    except PictureError:
        return True
    colour = min(channels, 3)  # alpha is not the picture
    seen = []
    for y in range(0, height, max(1, height // SAMPLES)):
        for x in range(0, width, max(1, width // SAMPLES)):
            at = (y * width + x) * channels
            seen.append(sum(rows[at : at + colour]) / colour)
    mean = sum(seen) / len(seen)
    return (sum((v - mean) ** 2 for v in seen) / len(seen)) ** 0.5 < FLAT_SPREAD


def _chunks(data: bytes):
    """A PNG's chunks: (kind, body, where it begins, where it ends)."""
    pos = len(SIGNATURE)
    while pos + 12 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos : pos + 8])
        yield kind, data[pos + 8 : pos + 8 + length], pos, pos + 12 + length
        pos += 12 + length


def _text(kind: bytes, body: bytes) -> str | None:
    """A text chunk's value when its key is «parameters», else None."""
    key, _, rest = body.partition(b"\0")
    if key != PARAMETERS or kind not in TEXTS:
        return None
    with contextlib.suppress(zlib.error, UnicodeDecodeError, IndexError):
        if kind == b"tEXt":
            try:
                return rest.decode()  # stable-diffusion.cpp writes its UTF-8 there
            except UnicodeDecodeError:
                return rest.decode("latin-1")
        if kind == b"zTXt":
            return zlib.decompress(rest[1:]).decode("latin-1")
        text = rest[2:].split(b"\0", 2)[2]  # iTXt: compressed?, method, language, translated key, the text
        return (zlib.decompress(text) if rest[0] else text).decode()
    return None


def parameters(data: bytes) -> str:
    """What a PNG says it was drawn from (its «parameters»: the prompt, the seed, the steps); "" when nothing."""
    if not data.startswith(SIGNATURE):
        return ""
    return next((t for kind, body, _a, _b in _chunks(data) if (t := _text(kind, body)) is not None), "")


def with_parameters(data: bytes, text: str) -> bytes:
    """The PNG with `text` as its «parameters», right after the header (an old one goes): a tEXt when Latin-1 holds
    it, else an iTXt in UTF-8 - Pillow and A1111 read either."""
    if not data.startswith(SIGNATURE):
        return data
    try:
        kind, body = b"tEXt", PARAMETERS + b"\0" + text.encode("latin-1")
    except UnicodeEncodeError:
        kind, body = b"iTXt", PARAMETERS + b"\0\0\0\0\0" + text.encode()  # not compressed, no language
    chunk = struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    out = bytearray(SIGNATURE)
    for found, found_body, begin, end in _chunks(data):
        if _text(found, found_body) is not None:
            continue
        out += data[begin:end]
        if found == b"IHDR":
            out += chunk
    return bytes(out)


def _refused(response: httpx.Response) -> str:
    said = " ".join(response.text.split())[:200]
    return tr("движок ответил {status}: {said}", status=response.status_code, said=said)


def _no_answer(exc: Exception) -> str:
    return tr("llama-swap не ответил ({error})", error=exc.__class__.__name__)


def _blank_words() -> str:
    if MAC:  # a Mac's chip (M3.1): no card to name
        return tr("картинка вышла пустой, одного цвета: движку здесь не хватило памяти или он не работает с графикой "
                  "этого чипа")  # fmt: skip
    return tr("картинка вышла пустой, одного цвета: движку здесь не хватило памяти или он не работает с этой "
              "видеокартой")  # fmt: skip


async def trial(base_url: str, model_id: str, *, size: int = TRIAL_SIZE,
                transport: httpx.AsyncBaseTransport | None = None) -> dict[str, Any]:  # fmt: skip
    """The trial picture: {ok, seconds, size} or {ok: False, error} - in words for the window."""
    body = {"model": model_id, "prompt": TRIAL_PROMPT, "size": f"{size}x{size}", "n": 1, "response_format": "b64_json"}
    start = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=TRIAL_TIMEOUT_S, transport=transport) as http:
            response = await http.post(f"{base_url}/v1/images/generations", json=body)
    except httpx.HTTPError as exc:
        return {"ok": False, "error": _no_answer(exc)}
    seconds = round(time.monotonic() - start, 1)
    if response.status_code != 200:
        return {"ok": False, "seconds": seconds, "error": _refused(response)}
    try:
        picture = base64.b64decode(response.json()["data"][0]["b64_json"])
    except ValueError, KeyError, IndexError, TypeError:
        return {"ok": False, "seconds": seconds, "error": tr("ответ без картинки")}
    if blank(picture):
        return {"ok": False, "seconds": seconds, "error": _blank_words()}
    return {"ok": True, "seconds": seconds, "size": size}


# --- the pictures people ask for (29.4) ---

STEP_S = 0.5  # how often the progress is asked while a picture is drawn
VOICE_SLACK_S = 0.1  # (57) a voice's file this much longer or shorter than the video - nothing said of it
WATCH_END_S = 15.0  # a progress watch told to stop ends within its request's timeout
PICTURE_TIMEOUT_S = 1800.0  # half an hour at most: the processor and a big model (29.1)
LIVE = ("queued", "running")
# a file of a job being deleted that Windows still holds - the window's player letting it go, ffmpeg - tried again
REMOVE_TRIES, REMOVE_WAIT_S = 20, 0.1
FILM_IDEA_CHARS = 40  # a film named in words: its idea, this long at most
SIZES = SIDES  # a side, in pixels; a multiple of 16 (the models' latent grid)
TIERS = ("main", "light", "quality")  # the picture a person gets unless they choose: the fast main one first
RANK = {"light": 0, "main": 1, "quality": 2}  # how heavy a tier's models are: a rung lower is a lighter one
MAX_TRIES = 5  # a picture's tries at most, the first among them
STRENGTH = 0.6  # «По картинке»: how much a source is changed unless said («Заметно»)
STRENGTHS = (0.1, 0.95)  # past it nothing of the source is left
SOURCE_BYTES = 20 * 1024**2
VIDEO_STALL_S = 15 * 60.0  # (48's review) a video whose step, pass, status, place in the engine's queue stay this long
# is stopped - an hour was no limit for LTX and MiniMax on 16 GB; 48.8 measures the longest gap (a half loaded, the VAE)
VIDEO_TIMEOUT_S = 3 * 3600.0  # a model that gives no step at all (HunyuanVideo 1.5: no projection) - its whole time
CANCEL_WAIT_S = 60.0  # a cancelled job stops at its step's end (sd.cpp's sampler looks at the flag each step)
VIDEO_STEP_S = 1.0  # how often a video's job is looked at
VIDEO_CLOCK_S = 5.0  # a video whose model gives no step (48's review): the time it has taken, to the window this often
VIDEO_MODES = ("text", "picture", "frames")  # (48.5) by words, by a picture (its first frame), by the first and last
# what a video model does not do (48.5), in words - its catalog's `modes`; one installed before films by words only
MODE_WORDS = {"text": N_("{name} снимает только по картинке — выберите первый кадр"),
              "picture": N_("{name} не снимает по картинке — только по описанию"),
              "frames": N_("{name} не снимает по двум кадрам — только по первому")}  # fmt: skip
RUNGS = "visual.rungs"  # settings: {computer: {model: {"pixels": n} | {"instead": model}}} - what came out where
# settings: {model: {steps, cfg, negative, seed}} - a picture or video model's own, set in the Studio («Стабилизация»,
# portion 5; the user's complaint 13 of 2026-11-27): what is not there - as the model was installed, a new seed
OWN = "visual.own"
OWN_KEYS = ("steps", "cfg", "negative", "seed")


def trial_frame(width: int, height: int) -> bytes:
    """A first frame for the trial of a model that films only by a picture (48.5): a sky over snow, in a PNG."""
    rows = b"".join(b"\0" + bytes(c for x in range(width) for c in (
        (90 + y * 120 // height, 140 + y * 80 // height, 220) if y < height * 2 // 3 else (235, 240, 245)))
        for y in range(height))  # fmt: skip

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return SIGNATURE + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(
        b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")  # fmt: skip


async def trial_video(base_url: str, model_id: str, *, frames: int = 9, clip: dict[str, Any] | None = None,
                      picture: bool = False, card: GpuCard | None = None) -> dict[str, Any]:  # fmt: skip
    """A video model's trial (29.8а): a short video through vid_gen - {ok, seconds, frames} or {ok: False, error}; its
    size on the family's grid, its frames a second the family's (48.3; 9 frames - 4k+1 and 8k+1 alike); a model that
    films only by a picture - from AFO's own first frame (48.5)."""
    start = time.monotonic()
    upstream = f"{base_url}/upstream/{model_id}/sdcpp/v1"
    clip = clip_of(clip)
    width, height = trial_size(clip)
    body = {"prompt": TRIAL_PROMPT, "width": width, "height": height, "video_frames": frames, "fps": clip["fps"],
            "seed": 1, "output_format": "webp"}  # fmt: skip
    if picture:
        body["init_image"] = base64.b64encode(trial_frame(width, height)).decode()
    pending: str | None = None
    try:
        async with httpx.AsyncClient(timeout=TRIAL_TIMEOUT_S) as http:
            pending = ""
            said = await http.post(f"{upstream}/vid_gen", json=body)
            if said.status_code >= 300:
                if said.status_code < 500:  # a gateway failure can hide acceptance by the engine
                    pending = None
                return {"ok": False, "error": _refused(said)}
            pending = _job_id(said)
            while time.monotonic() - start < TRIAL_TIMEOUT_S:
                looked = await http.get(f"{upstream}/jobs/{pending}")
                looked.raise_for_status()
                state = _video_state(looked)
                if state["status"] in ("completed", "failed", "cancelled"):
                    pending = None
                if state["status"] == "completed":
                    data = base64.b64decode((state.get("result") or {}).get("b64_json") or "")
                    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
                        return {"ok": False, "error": tr("ответ без видео")}
                    if not moving(data):  # (48.8 live) every frame the same: LTX's white ones passed as a trial
                        return {"ok": False, "error": tr(STILL_WORDS)}
                    return {"ok": True, "seconds": round(time.monotonic() - start, 1), "frames": frames}
                if state["status"] in ("failed", "cancelled"):
                    return {"ok": False, "error": _engine_error(state)}
                await asyncio.sleep(VIDEO_STEP_S)
    except (httpx.HTTPError, ValueError) as exc:
        return {"ok": False, "error": _no_answer(exc)}
    finally:
        if pending is not None:
            await halt(base_url, model_id, pending, card)
    return {"ok": False, "error": tr("видео не готово и за {minutes} мин", minutes=round(TRIAL_TIMEOUT_S / 60))}


STILL_WORDS = N_("вместо видео — одна неподвижная картинка: все кадры вышли одинаковыми, модель снимает неверно")
# («Стабилизация», 2026-11-20) a video the card had no room for: sd-server says only «generate_video returned no
# results» to the job, its log says why - the model manager's words (model_manager.cpp 2041), CUDA's own; (M3.1)
# ggml's Metal on a Mac's chip: a command buffer the GPU had no memory for
CARD_SHORT = re.compile(r"cannot make enough memory available|out of memory|cudaMalloc failed|failed to allocate|"
                        r"Insufficient Memory|kIOGPUCommandBufferCallbackErrorOutOfMemory")  # fmt: skip
FILMED = "generate_video completed"  # sd-server's line of a video it filmed (video.cpp 2282)
CARD_WORDS = N_("не хватило памяти видеокарты — закройте программы, которые её занимают, или снимите ролик короче "
                "или меньше")  # as «Улучшить ролик» says it (54.4)  # fmt: skip
if MAC:  # a Mac's chip (M3.1): its graphics computes in the memory the programs share
    CARD_WORDS = N_("не хватило памяти графике чипа — закройте программы, которые занимают память, или снимите ролик "
                    "короче или меньше")  # fmt: skip
# a Mac's chip (M3.1) films Wan2.2-TI2V-5B alone - minutes for a short clip with the small decoder (64.8), tens of
# them with the VAE on the processor: this long at most, and no «Качественнее» (HD's 1280×704 - hours)
MAC_VIDEO_S = 2.0
MAC_DECODER = N_("на Mac для видео нужен быстрый декодер. Откройте «Установки» → «Снимать быстрее»")
MAC_HD_WORDS = N_("на Mac — без «Качественнее»: графика чипа снимала бы такой ролик часами")
MAC_LONG_WORDS = N_("на Mac — ролик до {seconds} с: длиннее графика чипа снимала бы слишком долго")


# (64.12 live; DirectorIssues, problem 294) the computer's own memory ended, not the card's: a model larger than the
# card waits there in pieces. ggml's words of either end in «failed to allocate» - whose it was stands before them
RAM_SHORT = re.compile(r"ggml_backend_cpu_buffer_type_alloc_buffer: failed to allocate")
RAM_WORDS = N_("не хватило памяти компьютера — закройте большие программы или выгрузите другие модели и попробуйте "
               "ещё раз")  # fmt: skip


def short_of(log: str) -> str:
    """Whose memory an engine's log says had no room - "computer", "card" -, '' - neither; since the last video it
    filmed: an older failure's line is not this one's."""
    last = log.rsplit(FILMED, 1)[-1]
    return "computer" if RAM_SHORT.search(last) else "card" if CARD_SHORT.search(last) else ""


SOUND_ROLE = "audio-vae"  # the file a model films sound with (52.3): LTX's audio VAE, sd-server's flag of that name
DECODER_ROLE = "tae"  # (64.8) the small decoder a Mac's video model turns its frames by: sd-server's flag of that name
WEBM = b"\x1a\x45\xdf\xa3"  # how the engine's clip with sound begins: Matroska's header
SOUND_SUFFIX, POSTER_SUFFIX = ".webm", ".jpg"
SOUND_WORDS = 600  # the longest «what is heard»
PICK_SIDE = 960  # (56) a frame shown to click the object on: its longer side at most


def engine_prompt(found: dict[str, Any], model: dict[str, Any]) -> str:
    """What the engine is told to film (52.3): the job's description - and, filmed with sound, what is heard, a
    sentence of its own after it: LTX takes the sound from the description. (64.0) Of a film's scene the sentence is
    in the words its video model was taught on (hub/film_prompts.py); of a video by hand - as it was."""
    words = (found.get("sound_words") or "").strip() if found.get("sound") else ""
    if not words:
        return found["prompt"]
    prose = found.get("client") == "film" and film_prompts.recipe(model).prose
    return film_prompts.with_sound(found["prompt"], words, prose=prose)


def clip_type(path: Path) -> str | None:
    """A job's file's type by its first bytes: a picture's, a silent video's (WebP) - or a video's with sound, the
    engine's WebM (52.3), an improved video's MP4 (54.5); None - neither (or not there)."""
    try:
        with path.open("rb") as f:
            head = f.read(8)
    except OSError:
        return None
    if head[4:8] == b"ftyp":
        return "video/mp4"
    return "video/webm" if head[:4] == WEBM else picture_type(path)


def moving(data: bytes) -> bool:
    """A WebP of frames, more than one (48.8 live): a model that films each frame the same - LTX's white ones, its gemma
    under flash attention - comes back as one still picture, libwebp folding the same frames into one."""
    return frames_in(data) > 1


def frames_in(data: bytes) -> int:
    """How many frames an animated WebP has - what ffmpeg numbers from 0 (51.2: the engine's file may hold fewer
    than were asked for, the same ones folded into one); 0 - a still picture, or no WebP."""
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return 0
    at, frames = 12, 0
    while at + 8 <= len(data):
        size = int.from_bytes(data[at + 4 : at + 8], "little")
        frames += data[at : at + 4] == b"ANMF"
        at += 8 + size + (size & 1)
    return frames


def sampling(model: dict[str, Any], found: dict[str, Any]) -> dict[str, Any]:
    """A video's `sample_params` for sd-server: the sampler and the flow shift the model was installed with; its
    steps and guidance - the job's own when the request said them (50.4), else the install's."""
    return {"sample_method": model["sampler"], "sample_steps": int(found.get("steps") or model["steps"]),
            "guidance": {"txt_cfg": float(found.get("cfg") or model["cfg"])},
            **({"flow_shift": model["flow_shift"]} if model["flow_shift"] else {})}  # fmt: skip


def _engine_error(state: dict[str, Any]) -> str:
    """sd-server's job's error in words: its message - the job says {code, message} (async_jobs.cpp 236), and the
    object itself went into the words (48's review)."""
    error = state.get("error")
    if isinstance(error, dict):
        error = error.get("message") or error.get("code")
    return tr("движок не снял видео: {error}", error=error or state.get("status") or "")


def _job_id(reply: httpx.Response) -> str:
    data = reply.json()
    value = data.get("id") if isinstance(data, dict) else None
    if not isinstance(value, str) or not value:
        raise ValueError("video job id missing")
    return value


def _video_state(reply: httpx.Response) -> dict:
    data = reply.json()
    if not isinstance(data, dict) or not isinstance(data.get("status"), str):
        raise ValueError("invalid video status")
    return data


async def _loaded(http: httpx.AsyncClient, base_url: str, model_id: str) -> bool | None:
    try:
        reply = await http.get(f"{base_url}/running")
        reply.raise_for_status()
        data = reply.json()
    except httpx.HTTPError, ValueError:
        return None
    rows = data.get("running") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return None
    if any(not isinstance(r, dict) or not isinstance(r.get("model"), str) or not r["model"] for r in rows):
        return None
    return any(r["model"] == model_id for r in rows)


async def halt(base_url: str, model_id: str, video_job: str, card: GpuCard | None) -> bool:
    """After a lost reply, cancellation or timeout, do not give the next local request a possibly busy engine."""
    confirmed = False
    try:
        async with httpx.AsyncClient(timeout=5.0) as http:
            confirmed = await _stop_video(http, base_url, model_id, video_job)
        return confirmed
    finally:
        if not confirmed and card is not None:
            card.unconfirmed(model_id)
            log.warning("video stop unconfirmed for %s, waiting for unload", model_id)


async def _stop_video(http: httpx.AsyncClient, base_url: str, model_id: str, video_job: str) -> bool:
    # Going through /upstream would load a stopped model again. No id means we cannot target our own job.
    loaded = await _loaded(http, base_url, model_id)
    if loaded is not True:
        return loaded is False
    if not video_job:
        return False
    upstream = f"{base_url}/upstream/{model_id}/sdcpp/v1"
    with contextlib.suppress(httpx.HTTPError, ValueError):
        reply = await http.post(f"{upstream}/jobs/{video_job}/cancel")
        reply.raise_for_status()
        deadline = time.monotonic() + CANCEL_WAIT_S
        while time.monotonic() < deadline:
            await asyncio.sleep(VIDEO_STEP_S)
            looked = await http.get(f"{upstream}/jobs/{video_job}")
            looked.raise_for_status()
            if _video_state(looked)["status"] in ("cancelled", "failed", "completed"):
                return True
    with contextlib.suppress(httpx.HTTPError):
        await http.post(f"{base_url}/api/models/unload/{model_id}")
    return await _loaded(http, base_url, model_id) is False


GENERATE_IMAGE = {
    "name": "generate_image",
    "description": "Draw a picture from a description with the user's local picture model; it is shown to the user in "
    "the chat. Seconds to minutes. Describe subject, setting, light, style.",
    "parameters": {
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "What to draw, in detail (English draws best)"},
            "shape": {"type": "string", "enum": list(SHAPES), "description": "square (default), wide or tall"},
            "negative": {"type": "string", "description": "What should not be in it"},
        },
        "required": ["prompt"],
    },
}
GENERATE_VIDEO = {
    "name": "generate_video",
    "description": "Film a short video from a description with the user's local video model; it is shown to the user "
    "in the chat. A minute or more. Describe the subject, its motion, the camera, light and style.",
    "parameters": {
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "What happens, in detail (English works best)"},
            "shape": {"type": "string", "enum": list(SHAPES), "description": "wide (default), tall or square"},
            "seconds": {"type": "number", "description": "1 to 5; 2 unless said"},
            # (63.4а) a model that films sound films a chat's video with it; one that films none takes no notice
            "sound": {
                "type": "string",
                "description": "What is heard in it - one short sentence, English; for a video model that films sound",
            },
        },
        "required": ["prompt"],
    },
}
INSTALL_HERE = "Установка моделей → Рисовать"  # the window's words, for a model to tell the user  # i18n: keep
PICTURE_TYPES = ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"), (b"GIF8", "image/gif"))


def picture_type(path: Path) -> str | None:
    """A file's picture type by its first bytes; None - not a picture (or not there)."""
    try:
        with path.open("rb") as f:
            head = f.read(12)
    except OSError:
        return None
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return next((kind for magic, kind in PICTURE_TYPES if head.startswith(magic)), None)


class VisualError(Exception):
    """A picture that cannot be asked for as it was; the message is for the window."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def png_size(data: bytes) -> tuple[int, int] | None:
    """A PNG's width and height from its header; None - not a PNG."""
    if not data.startswith(SIGNATURE) or data[12:16] != b"IHDR" or len(data) < 24:
        return None
    width, height = struct.unpack(">II", data[16:24])
    return (width, height) if width and height else None


def follows(model: dict[str, Any]) -> bool:
    """Whether a model draws from a picture: several steps - one step draws anew (29.6б live)."""
    return int(model.get("steps") or 0) >= 2


def _row(row) -> dict[str, Any]:
    out = dict(row)
    out["tries"] = json.loads(out["tries"] or "[]")
    out["enhance"] = json.loads(out["enhance"]) if out.get("enhance") else None  # (54.5) what it improves, and how
    return out


def jobs(conn, limit: int = 50) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM visual_jobs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    return [_row(r) for r in rows]


def job(conn, job_id: str) -> dict[str, Any] | None:
    found = conn.execute("SELECT * FROM visual_jobs WHERE id = ?", (job_id,)).fetchone()
    return _row(found) if found else None


def film_of(conn, job_id: str) -> str | None:
    """The idea of the film one of whose scenes is this job's clip (50.5 - its latest; 57.4 - the clip with its lips
    made; «доделки» П6 - its take before, kept while a new one is filmed); None - no film's: deleting it would leave
    the film without it."""
    row = conn.execute("SELECT f.idea FROM film_scenes s JOIN films f ON f.id = s.film_id WHERE s.job_id = ?",
                       (job_id,)).fetchone()  # fmt: skip
    if row is not None:
        return row[0]
    # («доделки» П6) the take before is given back when the new one does not come out: deleted meanwhile, the scene
    # was left «не снята»
    for idea, lips, before in conn.execute("SELECT f.idea, s.lips, s.before FROM film_scenes s JOIN films f ON "
                                           "f.id = s.film_id WHERE s.lips != '' OR s.before != ''"):  # fmt: skip
        for kept, key in ((lips, "job"), (before, "job_id")):
            with contextlib.suppress(json.JSONDecodeError, AttributeError):
                if kept and json.loads(kept).get(key) == job_id:
                    return idea
    return None


def improving(conn, job_id: str) -> bool:
    """Whether an improvement of this video waits or goes on (54.5: its source is this job's MP4)."""
    rows = conn.execute("SELECT enhance FROM visual_jobs WHERE status IN ('queued', 'running') AND enhance != ''")
    for (how,) in rows:
        with contextlib.suppress(json.JSONDecodeError, AttributeError):
            if json.loads(how).get("job") == job_id:
                return True
    return False


def own_files(media: Path, found: dict[str, Any]) -> list[Path]:
    """A job's own files in data/media: in each folder its row names (its result, its first and last frames, the
    voice copied for its run), each name that begins with the job's id - the result, its MP4, its poster, its last
    frame (50.3), its frames (`<job>-source.png`, `<job>-last.png`) -, `voice-<job>` (57) and, a film's improved
    video's, `film-<film>-<job>` (54.5). An improvement's source - another job's MP4, a film's joined video - is not
    its own; nothing outside data/media."""
    job_id = found["id"]
    how = found.get("enhance") or {}  # the voice (57) and (63.3г) the sample picture copied for its run
    names = [found.get("file"), found.get("source"), found.get("last_frame"), (how.get("lips") or {}).get("file"),
             (how.get("draw") or {}).get("sample")]  # fmt: skip
    root = media.resolve()
    folders = {(media / name).parent.resolve() for name in names if name}
    starts = (job_id, f"voice-{job_id}", f"sample-{job_id}") + (
        (f"film-{found['film_id']}-{job_id}",) if found.get("film_id") else ())  # fmt: skip
    out = []
    for folder in sorted(folders):
        if not folder.is_relative_to(root) or not folder.is_dir():
            continue
        out += [path for path in folder.iterdir() if path.is_file() and path.name.startswith(starts)]
    return out


def unlink_all(paths: list[Path]) -> None:
    """Each file deleted - one Windows still holds (the window's player letting it go, ffmpeg) tried again for a
    moment (REMOVE_TRIES × REMOVE_WAIT_S); OSError - still held."""
    for path in paths:
        for attempt in range(REMOVE_TRIES):
            try:
                path.unlink(missing_ok=True)
                break
            except PermissionError:
                if attempt == REMOVE_TRIES - 1:
                    raise
                time.sleep(REMOVE_WAIT_S)


def _update(conn, job_id: str, **fields: Any) -> None:
    if "tries" in fields:
        fields["tries"] = json.dumps(fields["tries"], ensure_ascii=False)
    fields["updated_at"] = utc_now()
    names = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE visual_jobs SET {names} WHERE id = ?", (*fields.values(), job_id))


def _flag(flags: list[str], name: str, default: float) -> float:
    with contextlib.suppress(ValueError, IndexError):
        return float(flags[flags.index(name) + 1])
    return default


def _text_flag(flags: list[str], name: str, default: str) -> str:
    return flags[flags.index(name) + 1] if name in flags and flags.index(name) + 1 < len(flags) else default


def cpu_decoder(flags: list[str]) -> bool:
    return "vae=cpu" in _text_flag(flags, "--backend", "").split(",")


def installed(conn, kind: str = "image") -> list[dict[str, Any]]:
    """The picture models AFO installed (29.3) - or its video models (`kind` video, 29.8): {model_id, name, tier,
    size, steps, cfg, cpu_id - its block on the processor's build, or "", sampler, high_steps - a pair's high half's
    (--high-noise-steps, 0 - sd.cpp splits `steps` at --moe-boundary), flow_shift, clip - a video family's own (48.3;
    one installed before - TI2V-5B's), modes - how it films (48.5; one installed before - by words), sound - whether
    it films with sound (52.3): its audio VAE is among its files, vae_cpu - its VAE on the processor (M3.4: a Mac's
    chip, `--backend vae=cpu`), since - (64.8) when it got the small decoder after its install, '' - never: what its
    videos took before is another model's speed, made - the steps and the guidance it is made for (63.4в): those its
    install's flags say, and only those - `steps` and `cfg` are what the engine is asked when the flags say none, not
    the model's own, set - its family in the catalog, asks - (64.0) the words a film's scene is described to it in:
    {shown, told} (`film_prompts.asks`)}."""
    out = []
    for row in conn.execute("SELECT model_id, name, plan, files FROM model_installs WHERE status = 'done' "
                            "ORDER BY name"):  # fmt: skip
        plan = json.loads(row["plan"] or "{}")
        if plan.get("engine") != "sd" or plan.get("kind", "image") != kind:
            continue
        flags = [str(f) for f in plan.get("flags") or []]
        steps, cfg = int(_flag(flags, "--steps", 4)), _flag(flags, "--cfg-scale", 1.0)
        made = ({"steps": steps} if "--steps" in flags else {}) | ({"cfg": cfg} if "--cfg-scale" in flags else {})
        named = {"model_id": row["model_id"], "name": row["name"], "set": plan.get("set") or ""}
        out.append({**named, "asks": film_prompts.asks(named), "tier": plan.get("tier", "main"),
                    "size": int(plan.get("size") or 512), "steps": steps, "cfg": cfg, "made": made,
                    "cpu_id": plan.get("cpu") or "",
                    "sampler": _text_flag(flags, "--sampling-method", "default"),
                    "high_steps": int(_flag(flags, "--high-noise-steps", 0)),  # a pair's high half's (48's review)
                    "flow_shift": _flag(flags, "--flow-shift", 0.0), "clip": clip_of(plan.get("clip")),
                    "modes": [m for m in plan.get("modes") or ["text"] if m in VIDEO_MODES],
                    "sound": any(f.get("role") == SOUND_ROLE for f in json.loads(row["files"] or "[]")),
                    "vae_cpu": cpu_decoder(flags),
                    "since": plan.get("since") or ""})  # fmt: skip
    return out


def on_cpu(models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The models' blocks on the processor's build (29.4в), each as a model of its own: `of` - whose it is."""
    return [{**m, "model_id": m["cpu_id"], "cpu_id": "", "of": m["model_id"]} for m in models if m.get("cpu_id")]


def _rank(model: dict[str, Any]) -> int:
    return RANK.get(model["tier"], RANK["main"])


def rungs(model: dict[str, Any], width: int, height: int, models: list[dict[str, Any]],
          remembered: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:  # fmt: skip
    """A picture's tries until one comes out (29.4б): as asked, then a quarter of the pixels, then each lighter model -
    its own size in the same shape, then smaller. Where it came out here before (`remembered`, by model) is where it
    begins: the model that did instead of this one, no more pixels than came out. The last rung is the processor's
    (29.4в): the lightest model with a block there."""
    cards, cpus = [m for m in models if not m.get("of")], on_cpu(models)
    if model.get("of"):  # its block on the processor, asked for by name
        return [_cpu_rung(model, model, width, height, remembered, "asked")]
    instead = next((m for m in [*cards, *cpus] if m["model_id"] == (remembered.get(model["model_id"]) or {}).get(
        "instead")), None)  # fmt: skip
    if instead is not None and instead.get("of") and _rank(instead) <= _rank(model):
        return [_cpu_rung(model, instead, width, height, remembered, "asked")]
    first = instead if instead is not None and _rank(instead) < _rank(model) else model
    chain = [first, *sorted((m for m in cards if _rank(m) < _rank(first)), key=_rank, reverse=True)]
    out = []
    for each in chain:
        w, h = moved(width, height, model["size"], each["size"])
        w, h = fit(w, h, int((remembered.get(each["model_id"]) or {}).get("pixels") or 0))
        out.append({"model_id": each["model_id"], "width": w, "height": h, "rung": "lighter" if out else "asked"})
        if smaller := half(w, h):
            out.append({"model_id": each["model_id"], "width": smaller[0], "height": smaller[1], "rung": "smaller"})
    out = out[:MAX_TRIES]
    last = min((m for m in cpus if _rank(m) <= _rank(first)), key=_rank, default=None)
    if last is not None:
        out.append(_cpu_rung(model, last, width, height, remembered, "cpu"))
    return out


def _cpu_rung(model: dict[str, Any], cpu: dict[str, Any], width: int, height: int,
              remembered: dict[str, dict[str, Any]], rung: str) -> dict[str, Any]:  # fmt: skip
    w, h = fit(*moved(width, height, model["size"], cpu["size"]), CPU_PIXELS)
    w, h = fit(w, h, int((remembered.get(cpu["model_id"]) or {}).get("pixels") or 0))
    return {"model_id": cpu["model_id"], "width": w, "height": h, "rung": rung}


def learned(tries: list[dict[str, Any]], asked: str) -> dict[str, dict[str, Any]]:
    """What a picture's tries teach the next one here: the model that came out, instead of those that did not and of
    the one asked for; the pixels, when it came out smaller."""
    ok = next((t for t in tries if t["ok"]), None)
    if ok is None or ok is tries[0]:
        return {}
    out = {t["model_id"]: {"instead": ok["model_id"]} for t in tries if t["model_id"] != ok["model_id"]}
    if asked != ok["model_id"]:
        out[asked] = {"instead": ok["model_id"]}
    if ok["rung"] == "smaller":
        out[ok["model_id"]] = {"pixels": ok["width"] * ok["height"]}
    return out


def computer(machine: dict[str, Any]) -> str:
    """This computer, as far as pictures go: the engine's build, the card and its memory."""
    return "|".join(str(machine.get(k) or "") for k in ("build", "card", "memory_gib"))


def remembered(conn, here: str) -> dict[str, dict[str, Any]]:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (RUNGS,)).fetchone()
    return (json.loads(row["value"]) if row else {}).get(here, {})


def remember(conn, here: str, rules: dict[str, dict[str, Any]]) -> None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (RUNGS,)).fetchone()
    saved = json.loads(row["value"]) if row else {}
    saved[here] = {**saved.get(here, {}), **rules}
    conn.execute("INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET "
                 "value = excluded.value, updated_at = excluded.updated_at",
                 (RUNGS, json.dumps(saved), utc_now()))  # fmt: skip


def own_settings(conn) -> dict[str, dict[str, Any]]:
    """Each picture or video model's own settings (`OWN`): steps, cfg, negative, seed - those set."""
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (OWN,)).fetchone()
    return json.loads(row["value"]) if row else {}


def set_own(conn, model_id: str, values: dict[str, Any] | None) -> dict[str, Any]:
    """A model's own settings, those not None of `values`; none - as the model was installed («Как было»). What
    they are now."""
    saved = own_settings(conn)
    kept = {k: values[k] for k in OWN_KEYS if values and values.get(k) not in (None, "")}
    if kept:
        saved[model_id] = kept
    else:
        saved.pop(model_id, None)
    conn.execute("INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET "
                 "value = excluded.value, updated_at = excluded.updated_at",
                 (OWN, json.dumps(saved, ensure_ascii=False), utc_now()))  # fmt: skip
    return kept


def tuned(spec: dict[str, Any], mine: dict[str, Any]) -> dict[str, Any]:
    """What a job is made with: the request's own steps, guidance, negative and seed, else the model's own settings
    (`mine`), else as the model was installed (steps, cfg None) and a new seed. A seed below 0 - a new one always
    («Ещё вариант»)."""
    seed = spec.get("seed")
    seed = mine.get("seed") if seed is None else seed
    return {"steps": spec.get("steps") or mine.get("steps"),
            "cfg": spec.get("cfg") if spec.get("cfg") is not None else mine.get("cfg"),
            "negative": (spec.get("negative") or "").strip() or str(mine.get("negative") or "").strip(),
            "seed": random.randrange(2**31) if seed is None or int(seed) < 0 else int(seed)}  # fmt: skip


def described(prompt: str, negative: str, seed: int, model: dict[str, Any], width: int, height: int,
              strength: float | None = None) -> str:  # fmt: skip
    """A picture's «parameters» as A1111 writes them, when the engine wrote none."""
    lines = [prompt, *([f"Negative prompt: {negative}"] if negative else [])]
    lines.append(f"Steps: {model['steps']}, CFG scale: {model['cfg']}, Seed: {seed}, Size: {width}x{height}, "
                 f"Model: {model['model_id']}" + (f", Denoising strength: {strength}" if strength else ""))  # fmt: skip
    return "\n".join(lines)


def default_model(models: list[dict[str, Any]], machine: dict[str, Any]) -> dict[str, Any] | None:
    """The model a picture is drawn with unless one is chosen: the main one where this computer draws it fast, else
    the light one, else whatever there is."""
    order = TIERS if machine.get("pictures") == "main" else ("light", "main", "quality")
    return min(models, key=lambda m: order.index(m["tier"]) if m["tier"] in order else len(order), default=None)


class Visual:
    """The hub's pictures (29.4): asked for, drawn one at a time through llama-swap, shown as they go, kept."""

    def __init__(self, db, bus, *, llama_swap_url: str, media: Path, machine: Callable[[], dict[str, Any]],
                 blobs: Path | None = None, card: GpuCard | None = None):  # fmt: skip
        self._db = db
        self._bus = bus
        self._url = llama_swap_url.rstrip("/")
        self.media = media
        self.blobs = blobs  # data/blobs: a chat's pictures, sources for «По картинке» (29.6б)
        self._machine = machine
        self._task: asyncio.Task | None = None
        self._running: str | None = None  # the job being drawn
        self._watching: asyncio.Task | None = None  # its progress
        self._watch_stop: asyncio.Event | None = None  # tells the watch to end
        self._stopping: set[str] = set()  # jobs «Стоп» was pressed for
        self.tools = ffmpeg.home()  # where ffmpeg is fetched to, for a video's MP4 (29.8в)
        self._ffmpeg = asyncio.Lock()  # one fetch, one conversion at a time
        self.card = card or GpuCard()  # the Studio's for each job, an install's trial's meanwhile (48's review)
        # a model's file not on the disk, by its name, or "": the installer's, set by the server (48's review)
        self.missing: Callable[[str], Awaitable[str]] | None = None
        self._more = False  # a job added since the worker last looked at the queue
        # «Выгрузить» (48.9г): the queue waits for the person - their next job here, or «Продолжить»
        self._held = asyncio.Event()
        self._held.set()
        self._stops: set[asyncio.Task] = set()  # a job being stopped as by ✕ (48.9г)
        self._closing = False  # the hub stops (48.10г): the worker begins no job
        # (50.7) a film is being shot: the card stays the Studio's between its scenes - `keep`; how the film is
        # stopped when the card is taken from it meanwhile («Выгрузить», its model removed)
        self._kept: Callable[[], None] | None = None
        self._lent: Callable[[], None] | None = None  # a film's «Стоп» while its director is asked (`lend`)
        self._asking: set[Callable[[], None]] = set()  # the «Стоп» of films being joined that ask now (`asking`)
        self._note = ""  # what a chat waiting for the card is told while a film keeps it (`keep`)
        self.enhance: enhance.Enhance | None = None  # «Улучшить ролик»'s programs (54.5), set by the server
        self._enhancing: asyncio.Event | None = None  # the «Стоп» of the video being improved now
        self._waits_chat: str | None = None  # («доделки» П11) the improvement waiting for a local answer to end
        # (О4) the «Стоп» of a picture or a video waiting for a local answer to end before it asks llama-swap
        self._stop_wait: asyncio.Event | None = None
        # (63.3б) a look at one frame of a video to be improved - an engine on the processor, past the queue: the
        # «Стоп» of the one going on now, and their turn - one at a time
        self._looking: asyncio.Event | None = None
        self._look_turn = asyncio.Lock()

    def shown(self, found: dict[str, Any]) -> dict[str, Any]:
        """A job as the window is given it in a list or alone: its row and («доделки» П11) `waits` - "chat" while
        the improvement - (О4) a picture, a video - waits for a local chat's answer to end; "" - nothing. The event
        alone said it: a window that read the list meanwhile - opened, reconnected - showed «улучшаю…» till the next
        progress."""
        return found | {"waits": "chat" if found.get("id") == self._waits_chat else ""}

    async def start(self) -> int:
        """Pictures and videos a stopped hub left going or waiting are failed: llama-swap let them go with it - each in
        its own words (48.10г: a video «не снято», not «картинка не нарисована»). Each is told (the Studio's audit,
        А2): a window that outlived the hub - an update restarts the hub alone - showed it going on, its «Стоп» doing
        nothing. And the frames of a video that was being improved (`.<video>.work`, gigabytes) go (Б10): nothing
        else counts or removes them. How many were failed."""

        def fail(conn) -> list[str]:
            left = [row[0] for row in conn.execute("SELECT id FROM visual_jobs WHERE status IN ('queued', 'running')")]
            conn.execute("UPDATE visual_jobs SET status = 'failed', error = ?, updated_at = ? WHERE status "
                         "IN ('queued', 'running') AND enhance != ''",
                         (tr("хаб перезапускался — ролик не улучшен"), utc_now()))  # fmt: skip
            for kind, words in (("image", N_("хаб перезапускался — картинка не нарисована")),
                                ("video", N_("хаб перезапускался — видео не снято"))):  # fmt: skip
                conn.execute("UPDATE visual_jobs SET status = 'failed', error = ?, updated_at = ? WHERE "
                             "status IN ('queued', 'running') AND kind = ?", (tr(words), utc_now(), kind))  # fmt: skip
            return left

        def frames_gone() -> None:
            for work in self.media.glob("*/.*.work"):
                if work.is_dir():
                    shutil.rmtree(work, ignore_errors=True)

        left = await self._db.acall(fail)
        for job_id in left:
            await self._publish(job_id)
        await asyncio.to_thread(frames_gone)
        return len(left)

    async def stop(self) -> None:
        """The hub stops (48.10г, the review's finding 11): the queue is closed first - the worker took the next job
        meanwhile and loaded its model while the hub went away -, the job going on stops as by ✕; what waits is failed
        when the hub starts again (`start`)."""
        self._closing = True
        if self._looking is not None:  # (63.3б) a look at a frame going on: its engine killed
            self._looking.set()
        if self._running:
            with contextlib.suppress(Exception):
                await self.cancel(self._running)
        if self._task is not None:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await asyncio.wait_for(self._task, 10.0)

    async def models(self) -> dict[str, Any]:
        """The picture models, each with where it came out here (29.4б): `pixels` - no more than these, `instead` -
        the model that came out in its place."""
        found = await self._db.acall(installed)
        machine = await asyncio.to_thread(self._machine)
        here = await self._db.acall(lambda conn: remembered(conn, computer(machine)))
        for model in found:
            rule = here.get(model["model_id"]) or {}
            model["pixels"], model["instead"] = int(rule.get("pixels") or 0), rule.get("instead") or ""
        best = default_model(found, machine)
        videos = await self._db.acall(lambda conn: installed(conn, "video"))
        mine = await self._db.acall(own_settings)
        for model in [*found, *videos]:  # its own settings (portion 5); steps, cfg - as it was installed
            model["own"] = mine.get(model["model_id"]) or {}
        return {"models": found, "default": best["model_id"] if best else "", "videos": videos}

    async def set_own(self, model_id: str, values: dict[str, Any] | None) -> dict[str, Any]:
        """A picture or video model's own settings (`set_own`); VisualError 404 for a model not installed."""
        known = await self._db.acall(
            lambda conn: [m["model_id"] for m in [*installed(conn), *installed(conn, "video")]]
        )
        if model_id not in known:
            raise VisualError(tr("нет такой модели картинок или видео: {model}", model=model_id), 404)
        return await self._db.acall(lambda conn: set_own(conn, model_id, values))

    @property
    def holding(self) -> bool:
        """Whether the card is held from local chats now - by a video (29.8а)."""
        return not self.card.free.is_set()

    @property
    def busy(self) -> bool:
        """Whether pictures or videos are drawn now: their worker goes through the queue (47.1)."""
        return self._task is not None and not self._task.done()

    async def video(self, spec: dict[str, Any], client: str) -> dict[str, Any]:
        """A video asked for (29.8а): {prompt, negative, model, shape, seconds, hd, seed, conversation_id}; (50.4)
        steps, cfg - its own, instead of the ones the model was installed with; (48.5) by a
        picture - from_job, from_blob or from_png: its first frame, the video's shape its - and the last frame too
        (last_job, last_blob, last_png). A family films as its `modes` say: by words, by a picture, by two frames.
        (52.3) sound - with sound, when the model films it (none said: with), sound_words - what is heard."""
        prompt = (spec.get("prompt") or "").strip()
        if not prompt:
            raise VisualError(tr("нужно описание видео"), 422)
        first = await self.source(spec)
        last = await self.source({"from_job": spec.get("last_job"), "from_blob": spec.get("last_blob"),
                                   "from_png": spec.get("last_png")})  # fmt: skip
        if last is not None and first is None:
            raise VisualError(tr("последний кадр — вместе с первым: сначала выберите первый"), 422)
        mode = "frames" if last is not None else "picture" if first is not None else "text"
        found = await self._db.acall(lambda conn: installed(conn, "video"))
        model = next((m for m in found if m["model_id"] == spec.get("model")), None) if spec.get("model") else next(
            (m for m in found if mode in m["modes"]), found[0] if found else None)  # fmt: skip
        if model is None:
            raise VisualError(tr("модели видео нет — поставьте её: «Установка моделей» → «Рисовать»"), 404)
        if mode not in model["modes"]:
            said = "text" if mode == "text" else "picture" if "picture" not in model["modes"] else "frames"
            raise VisualError(tr(MODE_WORDS[said], name=model["name"]), 422)
        clip = model["clip"]  # the family's own (48.3)
        if await self.on_chip():  # a Mac's chip (M3.1): a short small clip only - asked for more, in words
            if model["vae_cpu"]:
                raise VisualError(tr(MAC_DECODER), 409)
            if spec.get("hd"):
                raise VisualError(tr(MAC_HD_WORDS), 422)
            if float(spec.get("seconds") or 2.0) > MAC_VIDEO_S:
                raise VisualError(tr(MAC_LONG_WORDS, seconds=decimal(f"{MAC_VIDEO_S:g}")), 422)
        # the first frame's shape - but a film's scenes all have the film's (50.7: `shape_fixed`)
        own = first is None or bool(spec.get("shape_fixed"))
        shape = str(spec.get("shape") or "wide") if own else shape_of(*png_size(first))
        width, height = video_size(shape, bool(spec.get("hd")), clip)
        frames = frames_for(float(spec.get("seconds") or 2.0), clip["fps"], clip["step"])
        made = tuned(spec, (await self._db.acall(own_settings)).get(model["model_id"]) or {})  # its own (portion 5)
        seed = made["seed"]
        sound = bool(model["sound"]) and spec.get("sound") is not False
        heard = " ".join(str(spec.get("sound_words") or "").split())[:SOUND_WORDS] if sound else ""
        job_id = uuid.uuid4().hex[:12]
        kept: dict[str, str] = {}
        for key, data in (("source", first), ("last", last)):  # beside the job: its frames
            if data is not None:
                kept[key] = f"{datetime.now(UTC):%Y-%m}/{job_id}-{key}.png"
                await asyncio.to_thread(save, self.media / kept[key], data)

        def add(conn) -> None:
            conn.execute(
                "INSERT INTO visual_jobs (id, kind, prompt, negative, model_id, width, height, seed, status, client, "
                "conversation_id, frames, fps, source, last_frame, steps, cfg, sound, sound_words) VALUES (?, "
                "'video', ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (job_id, prompt, made["negative"], model["model_id"], width, height, seed, client,
                 spec.get("conversation_id"), frames, clip["fps"], kept.get("source", ""), kept.get("last", ""),
                 made["steps"], made["cfg"], int(sound), heard),
            )  # fmt: skip

        await self._db.acall(add)
        self._more = True
        self._persons()
        await self._publish(job_id)
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._work())
        return await self._db.acall(lambda conn: job(conn, job_id))

    async def improve(self, spec: dict[str, Any], client: str) -> dict[str, Any]:
        """«Улучшить ролик» (54.5): a video of the Studio's (`from_job`) or a film's joined one (`film`) improved -
        `size` (sharp | detail: twice as large), `motion` (fps60 | slow2 | slow4), `select` (56: {share, x, y} -
        only the object clicked), `draw` (58, `enhance.drawing`: an object, the background or the edges drawn anew;
        the edges' words, unless said, the video's own; (59) the whole video by its depth), `stretch` (63.3а: a
        slowed video keeps its sound, stretched with it) - as a job of the queue,
        in turn with the rest: its result a new video, the source as it was. The parts it needs not here, a size
        RelayVSR does not fit, 60 a second of a video that has them, a format the video has - refused at once."""
        size, motion = spec.get("size") or None, spec.get("motion") or None
        if size not in (None, *enhance.SIZES) or motion not in (None, *enhance.MOTIONS):
            raise VisualError(tr("нет такого улучшения"), 422)
        try:
            select = enhance.subject(spec.get("select"))  # (56) «Только предмет»: where it was clicked
            draw = enhance.drawing(spec.get("draw"))  # (58) «Заменить предмет», «Заменить фон», «Формат»
            lips = enhance.lips_of(spec.get("lips"))  # (57) «Губы под голос»: the video's own sound, or a file
            camera = enhance.camera_of(spec.get("camera"))  # (59) «Камера»: the video filmed anew along a move
        except enhance.EnhanceError as exc:
            raise VisualError(str(exc), exc.status) from None
        if size is None and motion is None and select is None and draw is None and lips is None and camera is None:
            raise VisualError(tr("выберите, что улучшить"), 422)
        if camera is not None and (select is not None or draw is not None or lips is not None):
            raise VisualError(tr("«Камера» — отдельно от «Предмета», «Формата» и «Губ»: сделайте одно, потом улучшите "
                                 "готовый ролик"), 422)  # fmt: skip
        if camera is not None and spec.get("film"):
            raise VisualError(tr("«Камера» — для ролика «Студии»: в фильме склейки"), 422)
        if select is not None and draw is not None:
            raise VisualError(tr("нет такого улучшения"), 422)
        if lips is not None and (select is not None or draw is not None):
            raise VisualError(tr("«Губы под голос» — отдельно от «Предмета»: сделайте одно, потом улучшите готовый "
                                 "ролик"), 422)  # fmt: skip
        slowed = motion in ("slow2", "slow4")
        stretch = spec.get("stretch") is True  # (63.3а) a slowed video's sound stretched with it, not dropped
        if stretch and not slowed:
            raise VisualError(tr("звук растягивается только у замедленного ролика"), 422)
        if lips is not None and slowed:
            raise VisualError(tr("губы под голос — не для замедленного ролика: сделайте губы, потом замедлите готовый "
                                 "ролик") if stretch else
                              tr("замедленный ролик — без звука: губы под голос с ним не делаются"), 422)  # fmt: skip
        if lips is not None and lips["voice"] == "file":
            voice = Path(lips["path"])
            if voice.suffix.lower() not in enhance.VOICE_FILES or not await asyncio.to_thread(voice.is_file):
                raise VisualError(tr("файл голоса не найден или это не звук: {formats}",
                                     formats=", ".join(f[1:] for f in enhance.VOICE_FILES)), 422)  # fmt: skip
            if (await asyncio.to_thread(voice.stat)).st_size > enhance.VOICE_BYTES:
                raise VisualError(tr("файл голоса больше {mb} МБ", mb=enhance.VOICE_BYTES >> 20), 413)
        if draw is not None and draw.get("sample"):  # (63.3г) a sample picture of this computer: looked at first
            sample = Path(draw["sample"])
            if await asyncio.to_thread(picture_type, sample) is None:
                raise VisualError(tr("образец не найден или это не картинка: подойдут PNG, JPEG, WebP"), 422)
            if (await asyncio.to_thread(sample.stat)).st_size > enhance.SAMPLE_BYTES:
                raise VisualError(tr("файл образца больше {mb} МБ", mb=enhance.SAMPLE_BYTES >> 20), 413)
        film_id = None
        if spec.get("film"):
            film_id = str(spec["film"])

            def of_film(conn) -> dict[str, Any] | None:
                row = conn.execute("SELECT idea, file FROM films WHERE id = ?", (film_id,)).fetchone()
                shot = conn.execute(
                    "SELECT j.width, j.height FROM film_scenes s JOIN visual_jobs j ON j.id = s.job_id "
                    "WHERE s.film_id = ? AND j.status = 'done' LIMIT 1",
                    (film_id,),
                ).fetchone()
                return {**dict(row), **dict(shot)} if row and shot else None

            found = await self._db.acall(of_film)
            if found is None or not found["file"] or not (self.media / found["file"]).is_file():
                raise VisualError(tr("ролик фильма ещё не собран"), 404)
            source, prompt, fps = found["file"], found["idea"], FPS
            width, height = found["width"], found["height"]
            sound = await self.ffmpeg_asks(lambda program: ffmpeg.heard(program, self.media / source))
            from_job = ""
        else:
            from_job = str(spec.get("from_job") or "")
            found = await self._db.acall(lambda conn: job(conn, from_job)) if from_job else None
            if found is None or found.get("kind") != "video" or found.get("status") != "done":
                raise VisualError(tr("нет такого ролика"), 404)
            source = (await self.mp4(found)).relative_to(self.media).as_posix()
            prompt, fps, width, height = found["prompt"], int(found.get("fps") or FPS), found["width"], found["height"]
            sound = bool(found.get("sound")) or bool(found.get("enhance") and found["enhance"].get("sound"))
        if lips is not None and lips["voice"] == "clip" and not sound:
            raise VisualError(tr("в ролике нет звука — выберите файл с голосом"), 422)
        parts = ["select" if select else None, "lips" if lips else None, size, "smooth" if motion else None]
        if camera is not None:  # (59) ReCamMaster; VACE's umT5 and VAE; RIFE when the video is not of its 81 frames
            if width <= height:
                raise VisualError(tr("«Камера» — для горизонтального ролика"), 422)
            if await self.ffmpeg_asks(lambda program: ffmpeg.cuts(program, self.media / source)):
                raise VisualError(tr("в ролике есть склейки — «Камера» снимает одну сцену без склеек"), 422)
            parts += ["camera", "replace", "smooth" if int(found.get("frames") or 0) != enhance.CAMERA_FRAMES else None]
            width, height = enhance.CAMERA_SIZE
            camera["words"] = camera["words"] or prompt  # what is in the video: its own words, unless said
        if draw is not None:  # (58) VACE; SAM for the object; RIFE when «Быстрее» draws fewer frames; (59) the
            # depth for the whole video drawn anew
            parts += ["depth" if draw["kind"] == "motion" else None, "replace",
                      "select" if draw["kind"] in ("object", "background") else None,
                      "smooth" if enhance.stride(fps, draw["fast"]) != 1 else None]  # fmt: skip
            if draw["kind"] == "edges":
                try:
                    width, height, *_place = enhance.canvas_of(width, height, draw["canvas"])
                except enhance.EnhanceError as exc:
                    raise VisualError(str(exc), exc.status) from None
                draw["words"] = draw["words"] or prompt  # the edges: what the video was made of, unless said
        for part in dict.fromkeys(p for p in parts if p):
            if self.enhance is None or not await self.enhance.ready(part):
                raise VisualError(tr("«{part}» не установлено: «Улучшить ролик» → «Скачать»",
                                     part=tr(enhance.PARTS[part]["name"])), 422)  # fmt: skip
        if size == "detail" and width * height > enhance.DETAIL_PIXELS:
            raise VisualError(tr("«с дорисовкой» — для роликов обычного размера: этот {width} × {height}, "
                                 "выберите быстрое увеличение", width=width, height=height), 422)  # fmt: skip
        if motion == "fps60" and fps >= enhance.SMOOTH_FPS:
            raise VisualError(tr("в ролике уже {fps} кадров в секунду", fps=fps), 422)
        stretch = stretch and bool(sound)  # a video without sound has none to stretch
        sound = sound and (not slowed or stretch)  # a slowed video goes without its sound (54.3) unless stretched
        times = 2 if size else 1
        how = {"source": source, "job": from_job, "fps": fps, "size": size, "motion": motion, "sound": sound}
        if stretch:
            how["stretch"] = True
        if select is not None:
            how["select"] = select
        if draw is not None:
            how["draw"] = draw
        if camera is not None:
            how["camera"] = camera
        job_id, note = uuid.uuid4().hex[:12], ""
        if lips is not None:  # (57) a file's voice: copied beside, gone with the job's end; the video has sound now -
            # (57.4) a film's scene keeps its own: the narrator is mixed in when the film is joined
            how["lips"] = {"voice": lips["voice"]} | ({"own": True} if lips.get("own") else {})
            if not lips.get("own"):
                how["sound"] = sound = True
            if lips["voice"] == "file":
                how["lips"]["file"] = await self._keep_voice(Path(lips["path"]), job_id)
                note = await self._voice_note(self.media / source, self.media / how["lips"]["file"])
        if draw is not None and draw.get("sample"):  # (63.3г) copied beside the job, gone with its end - as a voice
            how["draw"] = draw | {"sample": await self._keep_beside(Path(draw["sample"]), "sample", job_id)}

        def add(conn) -> None:
            conn.execute(
                "INSERT INTO visual_jobs (id, kind, prompt, model_id, width, height, seed, status, client, fps, sound, "
                "enhance, film_id) VALUES (?, 'video', ?, 'enhance', ?, ?, 0, 'queued', ?, ?, ?, ?, ?)",
                (job_id, prompt, width * times, height * times, client,
                 enhance.SMOOTH_FPS if motion == "fps60" else fps, int(sound), json.dumps(how), film_id),
            )  # fmt: skip

        await self._db.acall(add)
        self._more = True
        self._persons()
        await self._publish(job_id)
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._work())
        made = await self._db.acall(lambda conn: job(conn, job_id))
        return made | {"note": note} if note else made

    async def _keep_voice(self, source: Path, job_id: str) -> str:
        """(57) The person's voice file, copied beside the job for its run: <month>/voice-<job>.<ext>."""
        return await self._keep_beside(source, "voice", job_id)

    async def _keep_beside(self, source: Path, kind: str, job_id: str) -> str:
        """A file of the person's an improvement works from - its voice (57), (63.3г) its sample picture - copied
        beside the job for its run: <month>/<kind>-<job>.<ext>. The person's own may go or change meanwhile."""
        name = f"{datetime.now(UTC):%Y-%m}/{kind}-{job_id}{source.suffix.lower()}"
        await asyncio.to_thread((self.media / name).parent.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(shutil.copyfile, source, self.media / name)
        return name

    async def _voice_note(self, clip: Path, voice: Path) -> str:
        """(57) What the window says of a voice longer or shorter than the video - it is cut, or the video goes on
        without it; '' - as long, or not told."""
        clip_s = await self.ffmpeg_asks(lambda program: ffmpeg.seconds_long(program, clip))
        voice_s = await self.ffmpeg_asks(lambda program: ffmpeg.seconds_long(program, voice))
        if clip_s is None or voice_s is None or abs(voice_s - clip_s) < VOICE_SLACK_S:
            return ""
        if voice_s > clip_s:
            return tr("голос длиннее ролика на {over} с — его конец не войдёт", over=decimal(f"{voice_s - clip_s:.1f}"))
        return tr("голос короче ролика на {under} с — дальше ролик без звука, губы как были",
                  under=decimal(f"{clip_s - voice_s:.1f}"))  # fmt: skip

    async def _improved(self, spec: dict[str, Any]) -> Path:
        """The video to be improved that a look at its frame is asked of - a Studio's (`from_job`: its MP4) or a
        film's joined one (`film`); none such - refused."""
        if spec.get("film"):
            film_id = str(spec["film"])
            row = await self._db.acall(
                lambda conn: conn.execute("SELECT file FROM films WHERE id = ?", (film_id,)).fetchone())  # fmt: skip
            source = self.media / row["file"] if row is not None and row["file"] else None
            if source is None or not await asyncio.to_thread(source.is_file):
                raise VisualError(tr("ролик фильма ещё не собран"), 404)
            return source
        from_job = str(spec.get("from_job") or "")
        found = await self._db.acall(lambda conn: job(conn, from_job)) if from_job else None
        if found is None or found.get("kind") != "video" or found.get("status") != "done":
            raise VisualError(tr("нет такого ролика"), 404)
        return await self.mp4(found)

    async def outline(self, spec: dict[str, Any], share: float, x: float, y: float, more: Any = None) -> bytes:
        """(63.3б; DirectorIssues, problem 30) What a click picks, shown before the video is made: the frame of
        `frame` - the same video, the same share of its length - with the object at (x, y) as it is and the rest
        darkened, a JPEG as `frame` gives. SAM 2.1 looks at that one frame on the processor (`Enhance.outline`): no
        job of the queue, the card not taken - a model answering or a video being filmed goes on. (63.3в) `more` -
        the further clicks on the frame (`enhance.clicks`): what they add and take away."""
        try:
            further = enhance.clicks(more)
        except enhance.EnhanceError as exc:
            raise VisualError(str(exc), exc.status) from None
        source = await self._improved(spec)
        if self.enhance is None or not await self.enhance.ready("select"):
            raise VisualError(tr("«{part}» не установлено: «Улучшить ролик» → «Скачать»",
                                 part=tr(enhance.PARTS["select"]["name"])), 422)  # fmt: skip
        engine = self.enhance
        return await self._looked(source, share, lambda frame, into, cancel: engine.outline(
            frame, into, cancel, x=x, y=y, more=further))  # fmt: skip

    async def depth(self, spec: dict[str, Any], share: float) -> bytes:
        """(63.3е; DirectorIssues, problem 41) What «Перерисовать всё» draws by, shown before the video is made: the
        depth of the frame at `share` of the video's length - gray, near bright - as a JPEG of `frame`'s size.
        «Глубина кадра» looks at that one frame on the processor (`Enhance.depth_of`), as `outline` does: no job of
        the queue, the card not taken."""
        source = await self._improved(spec)
        if self.enhance is None or not await self.enhance.ready("depth"):
            raise VisualError(tr("«{part}» не установлено: «Улучшить ролик» → «Скачать»",
                                 part=tr(enhance.PARTS["depth"]["name"])), 422)  # fmt: skip
        return await self._looked(source, share, self.enhance.depth_of)

    async def _looked(self, source: Path, share: float,
                      look: Callable[[Path, Path, asyncio.Event], Awaitable[Path]]) -> bytes:  # fmt: skip
        """(63.3б) A look at one frame of a video before it is improved: the frame at `share` of its length - by
        its number, as `frame` reckons it - at its own size, given to `look(frame, a folder to work in, cancel)`,
        and the picture that made of it back as a JPEG of `frame`'s size. One look at a time, each an engine on the
        processor; a newer one - the person clicked elsewhere - stops the one before, and so does the hub's stop.
        Its files lie in a temporary folder and go with it, whatever happened."""
        if self._looking is not None:
            self._looking.set()
        cancel = self._looking = asyncio.Event()
        async with self._look_turn:
            if cancel.is_set() or self._closing:
                raise VisualError(tr("остановлено"))
            folder = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="afo-look-"))
            try:

                def take(program: Path) -> Path:
                    count = ffmpeg.frame_count(program, source)
                    return ffmpeg.frames_at(program, source, folder, [round(share * (count - 1))])[0]

                async with self._ffmpeg:
                    frame = await self._ffmpeg_does(take)
                try:
                    made = await look(frame, folder / "look", cancel)
                except enhance.EnhanceError as exc:
                    raise VisualError(str(exc), exc.status) from None

                def shown(program: Path) -> bytes:
                    small = folder / "shown"
                    small.mkdir()
                    return ffmpeg.frames_at(program, made, small, [0], small=PICK_SIDE)[0].read_bytes()

                async with self._ffmpeg:
                    return await self._ffmpeg_does(shown)
            finally:
                if self._looking is cancel:
                    self._looking = None
                await asyncio.to_thread(shutil.rmtree, folder, True)

    async def frame(self, spec: dict[str, Any], share: float) -> bytes:
        """(56) «Только предмет»: a frame of the video to be improved - a Studio's (`from_job`) or a film's (`film`)
        - `share` of its length, as a JPEG, its longer side PICK_SIDE at most: the window shows it to be clicked on.
        The same video, the same frame by number that the engine is given (`enhance.make`)."""
        source = await self._improved(spec)

        def take(program: Path) -> bytes:
            count = ffmpeg.frame_count(program, source)
            with tempfile.TemporaryDirectory() as folder:
                shown = ffmpeg.frames_at(program, source, Path(folder), [round(share * (count - 1))], small=PICK_SIDE)
                return shown[0].read_bytes()

        async with self._ffmpeg:
            return await self._ffmpeg_does(take)

    async def as_filmed(self, picture: bytes, width: int, height: int, *, fetch: bool = False) -> bytes:
        """(64.0) A photo (PNG) as a `width` x `height` video begins with it: the engine crops what the frame has no
        room for, and the director has to write of what is left, not of the whole photo. `fetch` - ffmpeg is fetched
        when it is not here yet. What cannot be cropped is given whole: a description is worth more than this."""
        size = png_size(picture)
        if size is None or abs(size[0] * height / (size[1] * width) - 1) < 0.01:
            return picture
        try:
            program = await asyncio.to_thread(ffmpeg.find, self.tools)
            if program is None and fetch:
                async with self._ffmpeg:  # held to fetch it only: a film being joined keeps no director waiting
                    program = await self._ffmpeg_does(lambda found: found)
            if program is None:
                return picture
            return await asyncio.to_thread(ffmpeg.cropped, program, picture, width, height)
        except (EngineError, VisualError, OSError) as exc:
            log.warning("the photo is shown to the director whole: %s", exc)
            return picture

    async def source(self, spec: dict[str, Any]) -> bytes | None:
        """«По картинке» (29.6б): the source's PNG - a job's picture, a chat's (by its sha256), one sent - or None.
        (50.3) A job that is a video gives its last frame: the next scene goes on from where that one ended."""
        if spec.get("from_job"):
            found = await self._db.acall(lambda conn: job(conn, str(spec["from_job"])))
            if found is not None and found.get("kind") == "video" and found.get("status") == "done":
                path = await self.end_frame(found)
            else:
                path = self.file(found) if found is not None else None
        elif spec.get("from_blob"):
            name = str(spec["from_blob"])
            ok = self.blobs is not None and len(name) == 64 and all(c in "0123456789abcdef" for c in name)
            path = self.blobs / name if ok else None
        elif spec.get("from_png"):
            try:
                data = base64.b64decode(str(spec["from_png"]), validate=True)
            except ValueError as exc:
                raise VisualError(tr("картинка-образец не читается"), 422) from exc
            if png_size(data) is None or len(data) > SOURCE_BYTES:
                raise VisualError(tr("образец — картинка PNG до {mb} МБ", mb=SOURCE_BYTES // 1024**2), 422)
            return data
        else:
            return None
        data = await asyncio.to_thread(path.read_bytes) if path is not None and path.is_file() else None
        if data is None:
            raise VisualError(tr("нет такой картинки"), 404)
        if png_size(data) is None:
            raise VisualError(tr("образец — картинка PNG до {mb} МБ", mb=SOURCE_BYTES // 1024**2), 422)
        return data

    async def draw(self, spec: dict[str, Any], client: str) -> dict[str, Any]:
        """A picture asked for: {prompt, negative, model, width, height, seed, conversation_id}; «По картинке»
        (29.6б): from_job, from_blob or from_png (base64), and strength."""
        prompt = (spec.get("prompt") or "").strip()
        if not prompt:
            raise VisualError(tr("нужно описание картинки"), 422)
        source = await self.source(spec)
        strength = float(spec.get("strength") or STRENGTH) if source is not None else None
        if strength is not None and not STRENGTHS[0] <= strength <= STRENGTHS[1]:
            raise VisualError(tr("насколько менять образец — от {low} до {high}", low=STRENGTHS[0],
                                 high=STRENGTHS[1]), 422)  # fmt: skip
        found = await self._db.acall(installed)
        if spec.get("model"):  # a model, or its block on the processor (29.4в)
            model = next((m for m in [*found, *on_cpu(found)] if m["model_id"] == spec["model"]), None)
            if model is None:
                raise VisualError(tr("нет модели картинок {model}", model=spec["model"]), 404)
        else:
            choice = [m for m in found if follows(m)] if source is not None else found
            model = default_model(choice, await asyncio.to_thread(self._machine))
            if model is None:
                raise VisualError(tr("модели картинок ещё нет — поставьте её: «Установка моделей» → «Рисовать»"), 404)
        if source is not None and not follows(model):
            raise VisualError(tr("по картинке рисуют модели в несколько шагов — {model} рисует за один, заново",
                                 model=model["name"]), 422)  # fmt: skip
        side = shaped(*png_size(source), model["size"]) if source is not None else (model["size"], model["size"])
        width, height = int(spec.get("width") or side[0]), int(spec.get("height") or side[1])
        for side in (width, height):
            if not SIZES[0] <= side <= SIZES[1] or side % 16:
                raise VisualError(tr("сторона картинки — от {low} до {high} точек, кратно 16", low=SIZES[0],
                                     high=SIZES[1]), 422)  # fmt: skip
        # its own settings (portion 5) - a block on the processor's are its model's
        made = tuned(spec, (await self._db.acall(own_settings)).get(model.get("of") or model["model_id"]) or {})
        seed = made["seed"]
        job_id = uuid.uuid4().hex[:12]
        kept = ""
        if source is not None:  # beside the job: each rung sends it again
            kept = f"{datetime.now(UTC):%Y-%m}/{job_id}-source.png"
            await asyncio.to_thread(save, self.media / kept, source)

        def add(conn) -> None:
            conn.execute(
                "INSERT INTO visual_jobs (id, prompt, negative, model_id, width, height, seed, status, client, "
                "conversation_id, source, strength, steps, cfg) VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, "
                "?)",
                (job_id, prompt, made["negative"], model["model_id"], width, height, seed, client,
                 spec.get("conversation_id"), kept, strength, made["steps"], made["cfg"]),
            )  # fmt: skip

        await self._db.acall(add)
        self._more = True
        self._persons()
        await self._publish(job_id)
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._work())
        return await self._db.acall(lambda conn: job(conn, job_id))

    def keep(self, stop: Callable[[], None], words: str) -> None:
        """A film is being shot (50.7): from now the card stays the Studio's between its scenes - given after one,
        a waiting chat's model would load, and the video model again for the next scene. `stop` - how the film is
        stopped when the card is taken from it between two scenes; `words` - what a waiting chat is told.
        («Мелочи» С7) The words are the card's while the Studio holds it - the worker says them when it takes the
        card for the film's scene: a piece of sound holding it now has its own."""
        self._kept, self._lent, self._note = stop, None, words
        if self.card.holder == STUDIO:
            self.card.note = words

    def unkeep(self) -> None:
        """The film's shooting is over (50.7): the card is given - by the worker when its job ends, here when none
        goes on. (С7) The film's own words go, not another holder's."""
        self._kept = self._lent = None
        if self._running is None:
            self.card.give(STUDIO)
        if self._note and self.card.note == self._note:
            self.card.note = ""
        self._note = ""

    def lend(self, stop: Callable[[], None]) -> None:
        """The film lets the card go for a question to its director's model on this computer - the answer comes from
        the card (51.3, 53.13) - and will `keep` it again. It is a film being shot still (the Studio's audit, Б5):
        «Выгрузить» in that time found nobody on the card and stopped nobody - the film took the card back for its
        next scene. `stop` - how the film is stopped then (`hold`)."""
        self.unkeep()
        self._lent = stop

    @contextlib.contextmanager
    def asking(self, stop: Callable[[], None]) -> Iterator[None]:
        """A film being joined asks its director's model on this computer whether a scene's sound is right («мелочи»
        С3): the answer comes from the card, nobody holds it. «Выгрузить» in that time stopped nobody, and the
        question, passing the card's gate as the person's, took the card back. Now `stop` - the film's - is called
        by `hold`, and at once when the card is the person's already. A slot of each film's own: a film being shot
        meanwhile keeps the card by `keep`, which this does not touch."""
        self._asking.add(stop)
        try:
            if self.card.given:  # «Выгрузить» came as its sound was heard: the question would take the card back
                stop()
            yield
        finally:
            self._asking.discard(stop)

    def _give(self) -> None:
        """A job of the Studio's is over: the card goes - unless a film keeps it for its next scene (50.7); the film
        gives it when its shooting ends (`unkeep`)."""
        if self._kept is None:
            self.card.give(STUDIO)

    def hold(self) -> None:
        """«Выгрузить» (48.9г): the queue does not take the card back by itself - the person's next job here does,
        or «Продолжить». A film that lent the card for its director's question is stopped (`lend`)."""
        self._held.clear()
        if self._lent is not None:
            self._lent()
        for stop in list(self._asking):  # (С3) a film being joined that asks its director here
            stop()
        self.card.changed()

    def release(self) -> None:
        if not self._held.is_set():
            self._held.set()
            self.card.changed()

    @property
    def held(self) -> bool:
        """The queue waits for the person (48.9г) - the window says so at its jobs (48.9д)."""
        return not self._held.is_set()

    def _stop_job(self) -> None:
        """«Выгрузить», or its model removed (48.9г): the job going on stops as by ✕ - a video cancelled in the engine,
        a picture without a rung lower (it is «отменено», not failed). (50.7) A film that keeps the card is stopped
        too - between two scenes there is no job, and the card would stay the Studio's."""
        if self._kept is not None:
            self._kept()
        if self._running is None:
            return
        self._stopping.add(self._running)
        task = asyncio.ensure_future(self.cancel(self._running))
        self._stops.add(task)
        task.add_done_callback(self._stops.discard)

    def _persons(self) -> None:
        """A job the person asked for themselves (48.9г: the Studio, their chat) - the card given away is theirs again,
        and the queue goes on."""
        if rank(ASKER.get()) == 1:
            self.release()
            self.card.take_back()

    async def cancel(self, job_id: str) -> dict[str, Any]:
        found = await self._db.acall(lambda conn: job(conn, job_id))
        if found is None:
            raise VisualError(tr("нет такой картинки"), 404)
        if found["status"] == "queued" and job_id != self._running:
            self._stopping.add(job_id)  # (48.10а) the worker may take it before «отменено» is written: it looks here
            await self._set(job_id, status="cancelled", error="")
        elif found["status"] in ("queued", "running"):  # going on - or (48.10а, stage 48's review, finding 5) one the
            # worker has just taken, not yet «running»: «отменено» was written over by «running», and it went on. The
            # worker looks at `_stopping` right before the model is asked for; one asked for already is unloaded
            self._stopping.add(job_id)
            if self._enhancing is not None and job_id == self._running:  # (54.5) a video being improved: its program
                self._enhancing.set()
            # (О4) one that waits for a local answer to end: the wait ends, and nothing of it is at llama-swap yet
            waiting = self._stop_wait is not None and job_id == self._running
            if waiting:
                self._stop_wait.set()
            if self._watching is not None:  # its next look at the progress would load the model again
                self._watch_stop.set()
                self._watching.cancel()
            if not found["enhance"] and not waiting:  # («мелочи» С7) an improvement's programs run past llama-swap:
                # nothing to unload
                with contextlib.suppress(httpx.HTTPError):
                    async with httpx.AsyncClient(timeout=30.0) as http:
                        await http.post(f"{self._url}/api/models/unload/{found['model_id']}")
        return await self._db.acall(lambda conn: job(conn, job_id))

    async def remove(self, job_id: str) -> None:
        """A picture or a video of the Studio deleted for good (the user's word, 2026-11-25): its own files
        (`own_files`), then its row; `visual.deleted`. Not one going on - ✕ cancels it; not a film's scene's clip - the
        film would lose it (deleted with the film, or filmed anew); not the source of an improvement going on. A chat's
        picture or video stays: the chat keeps its own copy (data/blobs). A file Windows still holds - said."""
        found = await self._db.acall(lambda conn: job(conn, job_id))
        if found is None:
            raise VisualError(tr("нет такой картинки"), 404)
        if found["status"] in LIVE or job_id == self._running:
            raise VisualError(tr("это ещё делается — сначала отмените (✕)"), 409)
        idea = await self._db.acall(lambda conn: film_of(conn, job_id))
        if idea is not None:
            idea = idea if len(idea) <= FILM_IDEA_CHARS else idea[: FILM_IDEA_CHARS - 1].rstrip() + "…"
            raise VisualError(tr("это сцена фильма «{idea}» — удалите фильм или переснимите сцену в «Режиссёре»",
                                 idea=idea), 409)  # fmt: skip
        if await self._db.acall(lambda conn: improving(conn, job_id)):
            raise VisualError(tr("из этого ролика сейчас делается «Улучшить…» — дождитесь или отмените (✕)"), 409)
        files = await asyncio.to_thread(own_files, self.media, found)
        try:
            await asyncio.to_thread(unlink_all, files)
        except OSError as exc:
            log.info("job %s: not deleted: %s", job_id, exc)
            raise VisualError(tr("файл занят другой программой — закройте её и удалите снова: {name}",
                                 name=Path(exc.filename or "").name or exc), 409) from exc  # fmt: skip
        await self._db.acall(lambda conn: conn.execute("DELETE FROM visual_jobs WHERE id = ?", (job_id,)))
        log.info("job %s deleted with %d file(s)", job_id, len(files))
        await self._bus.publish("visual.deleted", {"id": job_id}, persist=False)

    async def can_draw(self) -> bool:
        """Whether a picture model is here: a new chat is offered generate_image (29.6)."""
        return bool(await self._db.acall(installed))

    async def on_chip(self) -> bool:
        """Whether this computer films on a Mac's chip (M3.1: the machine's plan - `unified`)."""
        return bool((await asyncio.to_thread(self._machine)).get("unified"))

    async def can_film(self) -> bool:
        """Whether a video model that films by words is here: a new chat is offered generate_video (29.8б), which films
        by words only - one that films only by a picture is not enough (48.10в, the review's finding 10)."""
        return any("text" in m["modes"] for m in await self._db.acall(lambda conn: installed(conn, "video")))

    async def until_done(self, job_id: str, cancel: asyncio.Event) -> dict[str, Any] | None:
        """A job waited for - by a chat's tool, by a film's shooting (50.7): the answer or the film stopped - the job
        is stopped."""
        stopping = False
        while (done := await self._db.acall(lambda conn: job(conn, job_id))) is not None and done["status"] in LIVE:
            if cancel.is_set() and not stopping:
                stopping = True
                await self.cancel(job_id)
            if stopping:  # (the Studio's audit, Б18) `cancel.wait()` returns at once from now: it asked the database
                await asyncio.sleep(STEP_S)  # for the job without a pause until the job had ended
            else:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(cancel.wait(), STEP_S)
        return done

    async def handle_video(self, conversation_id: str, call: dict[str, Any],
                           cancel: asyncio.Event) -> tuple[str, bool, bytes | None, bool]:  # fmt: skip
        """generate_video (29.8б): the video filmed and waited for - (what the model hears, whether it is an error,
        the WebP, whether it has sound). (63.4а; DirectorIssues, problem 14) With sound, when the video model films
        it - `sound` of the call is what is heard; it was asked silent always (52.3): a chat keeps its video as a WebP
        - a message's picture -, and the engine's clip with sound is a WebM. The chat's copy of such a clip is its
        frames as a WebP still (`_chat_webp`); the sound is its MP4's, beside the copy (`_chat_mp4`)."""
        args = call["input"] if isinstance(call["input"], dict) else {}
        prompt = str(args.get("prompt") or "").strip()

        def no(words: str) -> tuple[str, bool, None, bool]:
            return words, True, None, False

        if not prompt:
            return no("nothing filmed: `prompt` is empty - say what happens")
        if not await self.can_film():
            if await self._db.acall(lambda conn: installed(conn, "video")):  # (48.10в) by a picture only
                return no("nothing filmed: the video models here film only from a picture, not from words alone - the "
                          "user can film one from a picture in the window's Studio - say so")  # fmt: skip
            return no(f"no video model is installed here: the user can install one in the window ({INSTALL_HERE}) - "
                      "say so")  # fmt: skip
        try:
            seconds = min(SECONDS[1], max(1.0, float(args.get("seconds") or 2.0)))
        except TypeError, ValueError:
            seconds = 2.0
        if await self.on_chip():  # a Mac's chip (M3.1): a short clip only
            seconds = min(seconds, MAC_VIDEO_S)
        spec = {"prompt": prompt[:4000], "shape": str(args.get("shape") or "wide"), "seconds": seconds,
                "conversation_id": conversation_id, "sound_words": str(args.get("sound") or "")}  # fmt: skip
        try:
            job_id = (await self.video(spec, "chat"))["id"]
        except VisualError as exc:
            return no(f"nothing filmed: {exc}")
        done = await self.until_done(job_id, cancel)
        if done is None or done["status"] == "cancelled":
            return no("not filmed: the user stopped it")
        path = self.file(done) if done["status"] == "done" else None
        if path is None:
            return no(f"the video did not come out: {done['error'] or done['status']}")
        loud = path.suffix == SOUND_SUFFIX
        try:
            data = await self._chat_webp(path) if loud else await asyncio.to_thread(path.read_bytes)
        except VisualError as exc:  # filmed, and no picture of it for the chat: it stays the Studio's
            return no(f"the video is filmed, but the chat cannot show it ({exc}) - it is in the window's Studio")
        await self._chat_mp4(path, data)
        length = round(done["frames"] / done["fps"], 1)
        return (f"Filmed{' with sound' if loud else ''} and shown to the user in the chat: {done['width']}×"
                f"{done['height']}, {length:g} s ({done['frames']} frames at {done['fps']}/s), seed {done['seed']}, "
                f"{done['seconds']} s to make. You cannot see{' or hear' if loud else ''} it - do not describe it as "
                "seen; ask whether it is what they wanted."), False, data, loud  # fmt: skip

    async def _chat_webp(self, clip: Path) -> bytes:
        """A clip filmed with sound as a chat keeps it (63.4а): its frames as an animated WebP, silent - a message's
        picture, as a silent video's is. Made in a folder of its own and not kept: the chat's copy is the only one."""

        def frames(program: Path) -> bytes:
            with tempfile.TemporaryDirectory() as folder:
                made = Path(folder) / "clip.webp"
                ffmpeg.to_webp(program, clip, made)
                return made.read_bytes()

        return await self.ffmpeg_asks(frames)

    async def handle(self, conversation_id: str, call: dict[str, Any],
                     cancel: asyncio.Event) -> tuple[str, bool, bytes | None]:  # fmt: skip
        """generate_image (29.6): the picture drawn with this computer's model and waited for - (what the model
        hears, whether it is an error, the PNG). The answer stopped - the picture is stopped."""
        args = call["input"] if isinstance(call["input"], dict) else {}
        prompt = str(args.get("prompt") or "").strip()
        if not prompt:
            return "nothing drawn: `prompt` is empty - say what to draw", True, None
        found = await self._db.acall(installed)
        model = default_model(found, await asyncio.to_thread(self._machine))
        if model is None:
            return (f"no picture model is installed here: the user can install one in the window ({INSTALL_HERE}) - "
                    "say so"), True, None  # fmt: skip
        width, height = size_for(str(args.get("shape") or "square"), model["size"])
        spec = {"prompt": prompt[:4000], "negative": str(args.get("negative") or "")[:2000], "width": width,
                "height": height, "conversation_id": conversation_id}  # fmt: skip
        try:
            job_id = (await self.draw(spec, "chat"))["id"]
        except VisualError as exc:
            return f"nothing drawn: {exc}", True, None
        done = await self.until_done(job_id, cancel)
        if done is None or done["status"] == "cancelled":
            return "not drawn: the user stopped it", True, None
        path = self.file(done) if done["status"] == "done" else None
        if path is None:
            return f"the picture did not come out: {done['error'] or done['status']}", True, None
        data = await asyncio.to_thread(path.read_bytes)
        name = next((m["name"] for m in found if m["model_id"] in (done["model_id"], done["model_id"][:-4])),
                    done["model_id"])  # fmt: skip
        return (f"Drawn and shown to the user in the chat: {done['width']}×{done['height']}, {name}, seed "
                f"{done['seed']}, {done['seconds']} s. You cannot see the picture - do not describe it as seen; ask "
                "whether it is what they wanted."), False, data  # fmt: skip

    async def mp4(self, found: dict[str, Any]) -> Path:
        """A video's MP4 (29.8в): made once with ffmpeg - fetched the first time - and kept beside its WebP; since
        48.12.8 right after the video is filmed, here only an older one's. The window plays it too (48.12): Qt's
        FFmpeg reads the WebP but cannot go to a frame of it."""
        if found.get("kind") != "video":
            raise VisualError(tr("это не видео — MP4 бывает только у видео"), 409)
        source = self.file(found)
        if source is None:
            raise VisualError(tr("видео ещё нет"), 404)
        return await self._mp4_of(source, source.with_suffix(".mp4"))

    async def blob_mp4(self, blobs: Path, name: str) -> Path:
        """The MP4 of a video a chat holds (48.12: its card plays it as the Studio does): made once, kept beside the
        chat's copy (data/blobs/<sha256>.mp4 - no message names it: it goes with the old files and is made again)."""
        source = blobs / name
        kind = await asyncio.to_thread(picture_type, source)
        if kind is None:
            raise VisualError(tr("нет такой картинки"), 404)
        if kind != "image/webp":
            raise VisualError(tr("это не видео — MP4 бывает только у видео"), 409)
        return await self._mp4_of(source, blobs / f"{name}.mp4")

    async def _mp4_now(self, source: Path) -> Path | None:
        """The MP4 of a video just filmed (48.12.8), with an ffmpeg already here: the first one is fetched (~86 MB)
        when a video is first shown - the window asks -, not before a chat's answer goes on. A clip with sound
        (52.3) has it fetched now: the window shows nothing of a WebM without its MP4 and poster."""
        if source.suffix != SOUND_SUFFIX and await asyncio.to_thread(ffmpeg.find, self.tools) is None:
            return None
        try:
            return await self._mp4_of(source, source.with_suffix(".mp4"))
        except VisualError as exc:
            log.warning("video %s: no MP4 made: %s", source.stem, exc)
            return None

    async def _chat_mp4(self, path: Path, data: bytes) -> None:
        """A chat's video's MP4 before its card is shown (48.12.8): the job's - the worker makes it once the video is
        done - copied beside the chat's copy, named as `attachments.keep` names that (its sha256). None made: the card
        asks for one, as an older video's does."""
        if self.blobs is None or (made := await self._mp4_now(path)) is None:
            return
        target = self.blobs / f"{hashlib.sha256(data).hexdigest()}.mp4"

        def copy() -> None:
            part = target.with_name(target.name + ".part")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(made, part)
            part.replace(target)

        try:
            await asyncio.to_thread(copy)
        except OSError as exc:
            log.warning("a chat's video: its MP4 not copied: %s", exc)

    async def _mp4_of(self, source: Path, target: Path) -> Path:
        """A clip's MP4 - and, of a clip with sound (52.3), its poster beside: the engine's WebM is no picture to
        the window, its first frame as a JPEG is what the lists show."""
        if source.suffix == SOUND_SUFFIX:
            poster = source.with_suffix(POSTER_SUFFIX)
            await self.with_ffmpeg(poster, lambda program: ffmpeg.poster(program, source, poster))
        return await self.with_ffmpeg(target, lambda program: ffmpeg.to_mp4(program, source, target))

    async def with_ffmpeg(self, target: Path, make: Callable[[Path], None]) -> Path:
        """`target`, made by ffmpeg once (`make`, blocking, given the program) and kept: one fetch of ffmpeg - the
        first time, ~86 MB - and one piece of its work at a time."""
        async with self._ffmpeg:
            if not target.is_file():
                await self._ffmpeg_does(make)
        return target

    async def ffmpeg_asks[T](self, ask: Callable[[Path], T]) -> T:
        """What ffmpeg says of a file (`ask`, blocking, given the program) - a measure, nothing made (53.13)."""
        async with self._ffmpeg:
            return await self._ffmpeg_does(ask)

    async def _ffmpeg_does(self, make: Callable[[Path], Any]) -> Any:
        """ffmpeg's piece of work (`make`, blocking, given the program) - the program fetched the first time; the
        caller holds `_ffmpeg`."""
        program = await asyncio.to_thread(ffmpeg.find, self.tools)
        if program is None:
            try:
                async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as http:
                    build = await ffmpeg.latest(http)
                program = await asyncio.to_thread(ffmpeg.install, build, self.tools, threading.Event())
            except (EngineError, hf.HubError) as exc:
                raise VisualError(tr("ffmpeg не скачался: {error}", error=exc), 502) from exc
        try:
            return await asyncio.to_thread(make, program)
        except EngineError as exc:
            raise VisualError(str(exc), 502) from exc

    async def look(self, found: dict[str, Any], count: int, side: int) -> list[bytes]:
        """A video looked at (51.2): `count` of its frames - the first, those between evenly, the last - as JPEGs,
        the longer side `side` points at most: what a model is shown of a film's scene. A clip of fewer frames gives
        all it has; one frame alone is no video to look at."""
        source = self.file(found)
        if source is None:
            raise VisualError(tr("видео ещё нет"), 404)
        # a WebM keeps each frame asked for (52.3); a WebP may hold fewer - the same ones folded into one
        total = int(found.get("frames") or 0) if source.suffix == SOUND_SUFFIX else frames_in(
            await asyncio.to_thread(source.read_bytes))  # fmt: skip
        if total < 2:
            raise VisualError(tr("в видео меньше кадров, чем нужно для проверки"), 422)
        count = min(count, total)
        numbers = [round(k * (total - 1) / (count - 1)) for k in range(count)]

        def take(program: Path) -> list[bytes]:
            with tempfile.TemporaryDirectory() as folder:
                return [f.read_bytes() for f in ffmpeg.frames_at(program, source, Path(folder), numbers, small=side)]

        async with self._ffmpeg:
            return await self._ffmpeg_does(take)

    async def end_frame(self, found: dict[str, Any]) -> Path:
        """A video's last frame as a PNG (50.3): the director's next scene goes on from it; taken once, kept beside
        the clip (<clip>.end.png - it goes with the clip when the old files are cleaned)."""
        source = self.file(found)
        if source is None:
            raise VisualError(tr("видео ещё нет"), 404)
        target = source.with_suffix(".end.png")
        return await self.with_ffmpeg(target, lambda program: ffmpeg.last_frame(program, source, target))

    def file(self, found: dict[str, Any]) -> Path | None:
        path = self.media / found["file"] if found.get("file") else None
        return path if path is not None and path.is_file() else None

    async def _publish(self, job_id: str) -> None:
        found = await self._db.acall(lambda conn: job(conn, job_id))
        if found is not None:
            await self._bus.publish("visual.changed", {"job": found})

    async def _set(self, job_id: str, **fields: Any) -> None:
        await self._db.acall(lambda conn: _update(conn, job_id, **fields))
        await self._publish(job_id)

    async def _work(self) -> None:
        while True:

            def oldest(conn):
                found = conn.execute("SELECT * FROM visual_jobs WHERE status = 'queued' ORDER BY created_at "
                                     "LIMIT 1").fetchone()  # fmt: skip
                return _row(found) if found else None

            if self._closing:  # the hub stops (48.10г): no next job - it waits, and is failed when the hub starts
                return
            self._more = False
            found = await self._db.acall(oldest)
            if found is None:
                if self._more:  # one asked for while the queue was looked at: draw() saw this still going
                    continue
                self._stopping.clear()  # ✕ said in the queue (48.10а): those jobs are «отменено», nothing goes on
                return
            job_id = found["id"]
            # the card is the Studio's for the job (stage 48's review, finding 2): an install's trial holding it, the
            # job waits «в очереди»; a video holds it from local chats too - before it says «running» (48's full run).
            # After «Выгрузить» the queue waits for the person (48.9г) - not taken back by a chat's message either
            # (50.7) a film's next scene: the card kept since the scene before is the Studio's still
            if self._kept is not None and self.card.holder == STUDIO:
                # (the Studio's audit, А4) ... but taken for the job before, which may have been a picture: local
                # chats were let through and the card said the picture's model - a chat's message pushed the video
                # model out in the middle of a scene. The job says its own needs on the kept card
                self.card.keep_on(STUDIO, chats=found.get("kind") == "video", model=found["model_id"])
            while self._kept is None or self.card.holder != STUDIO:
                await self._held.wait()
                await self.card.take(STUDIO, chats=found.get("kind") == "video", stop=self._stop_job,
                                     model=found["model_id"])  # fmt: skip
                if self._held.is_set():
                    break
                self.card.give(STUDIO)
            if self._closing:  # the hub began to stop while it waited for the card (48.10г): it does not begin
                self.card.give(STUDIO)
                return
            if self._kept is not None and self._note:  # (С7) the card is the Studio's: the film's words are its own
                self.card.note = self._note
            try:
                self._running = job_id  # the worker's from now (48.10а): ✕ and «Выгрузить» stop it as one going on
                found = await self._db.acall(functools.partial(job, job_id=job_id))  # «✕» while it waited for the card
                if found is None or found["status"] != "queued":
                    continue
                if found.get("enhance"):
                    await self._run_enhance(found)
                else:
                    await (self._run_video(found) if found.get("kind") == "video" else self._run(found))
            except Exception:  # one picture's trouble must not stop the rest
                log.exception("picture %s", job_id)
                await self._set(job_id, status="failed", error=tr("внутренняя ошибка хаба — подробности в журнале"))
            finally:
                self._running = None
                self._give()
                self._stopping.discard(job_id)

    async def _run(self, found: dict[str, Any]) -> None:
        job_id = found["id"]
        models = await self._db.acall(installed)
        by_id = {m["model_id"]: m for m in [*models, *on_cpu(models)]}
        model = by_id.get(found["model_id"])
        if model is None:
            await self._set(job_id, status="failed", error=tr("модель картинок {model} удалена",
                                                               model=found["model_id"]))  # fmt: skip
            return
        here = computer(await asyncio.to_thread(self._machine))
        source = None
        if found.get("source"):  # «По картинке»: only models that follow a source are rungs (29.6б)
            path = self.media / found["source"]
            source = await asyncio.to_thread(path.read_bytes) if path.is_file() else None
            if source is None:
                await self._set(job_id, status="failed", error=tr("образец этой картинки уже удалён"))
                return
            models = [m for m in models if follows(m)]
        ladder = rungs(model, found["width"], found["height"], models, await self._db.acall(
            lambda conn: remembered(conn, here)))  # fmt: skip
        mine, asked = await self._db.acall(own_settings), model.get("of") or model["model_id"]

        def made_with(each: dict[str, Any]) -> dict[str, Any]:
            """A rung's model as it draws (portion 5): the job's steps and guidance for the model asked (its block on
            the processor too), another's - its own settings; none - as it was installed."""
            key = each.get("of") or each["model_id"]
            own = {"steps": found.get("steps"), "cfg": found.get("cfg")} if key == asked else mine.get(key) or {}
            return {**each, "steps": int(own.get("steps") or each["steps"]),
                    "cfg": float(own["cfg"]) if own.get("cfg") is not None else each["cfg"]}  # fmt: skip

        tries: list[dict[str, Any]] = []
        picture, start = None, time.monotonic()
        for rung in ladder:
            if job_id in self._stopping:
                break
            await self._set(job_id, status="running", error="", model_id=rung["model_id"], width=rung["width"],
                            height=rung["height"], tries=tries)  # fmt: skip
            if job_id in self._stopping:  # ✕ or «Выгрузить» while «running» was written (48.10а): nothing asked for
                break
            # (О4) each rung is a request of its own: an answer begun while the rung before was drawn holds it as well
            await self._after_answers(job_id, once=True)
            if job_id in self._stopping:
                break
            picture, error, gone, seconds = await self._try(job_id, found, rung, made_with(by_id[rung["model_id"]]),
                                                            source)  # fmt: skip
            if job_id in self._stopping:
                break
            tries.append({**rung, "ok": picture is not None, "error": error, "seconds": seconds})
            if picture is not None or gone:  # llama-swap is not there: no rung lower helps
                break
        seconds = round(time.monotonic() - start, 1)
        if job_id in self._stopping:
            await self._set(job_id, status="cancelled", error="", seconds=seconds, tries=tries)
            return
        if picture is None:
            await self._set(job_id, status="failed", error=tries[-1]["error"] if tries else "", seconds=seconds,
                            tries=tries)  # fmt: skip
            return
        if rules := learned(tries, model["model_id"]):
            await self._db.acall(lambda conn: remember(conn, here, rules))
        drawn = tries[-1]
        picture = with_parameters(picture, parameters(picture) or described(
            found["prompt"], found["negative"], found["seed"], made_with(by_id[drawn["model_id"]]), drawn["width"],
            drawn["height"], found.get("strength") if source is not None else None))  # fmt: skip
        name = f"{datetime.now(UTC):%Y-%m}/{job_id}.png"
        await asyncio.to_thread(save, self.media / name, picture)
        await self._set(job_id, status="done", error="", file=name, seconds=seconds, tries=tries)

    async def _try(self, job_id: str, found: dict[str, Any], rung: dict[str, Any], model: dict[str, Any],
                   source: bytes | None = None) -> tuple[bytes | None, str, bool, float]:  # fmt: skip
        """One rung: (the picture or None, why not, whether llama-swap is not there at all, the seconds it took)."""
        body = {"model": rung["model_id"], "prompt": found["prompt"], "negative_prompt": found["negative"],
                "width": rung["width"], "height": rung["height"], "seed": found["seed"], "steps": model["steps"],
                "cfg_scale": model["cfg"], "batch_size": 1}  # fmt: skip
        if source is not None:  # «По картинке» (29.6б): the engine crops and resizes it to the size asked
            body |= {"init_images": [base64.b64encode(source).decode()], "denoising_strength": found["strength"]}
        start = time.monotonic()
        self._watch_stop = asyncio.Event()
        self._watching = asyncio.create_task(self._watch(job_id, rung["model_id"], self._watch_stop))
        response, error, gone = None, "", False
        try:
            async with httpx.AsyncClient(timeout=PICTURE_TIMEOUT_S) as http:
                response = await http.post(f"{self._url}/sdapi/v1/{'img2img' if source else 'txt2img'}", json=body)
        except httpx.HTTPError as exc:
            error, gone = _no_answer(exc), isinstance(exc, httpx.ConnectError)
        finally:
            self._watch_stop.set()
            self._watching.cancel()
            await asyncio.wait({self._watching}, timeout=WATCH_END_S)  # not `await`: it may outlive its cancel
            self._watching = self._watch_stop = None
        seconds = round(time.monotonic() - start, 1)
        picture = None
        if response is not None and response.status_code != 200:
            error = _refused(response)
        elif response is not None:
            try:
                picture = base64.b64decode(response.json()["images"][0])
            except ValueError, KeyError, IndexError, TypeError:
                error = tr("ответ без картинки")
        if picture is not None and blank(picture):
            picture, error = None, _blank_words()
        return picture, error, gone, seconds

    async def _run_video(self, found: dict[str, Any]) -> None:
        """A video (29.8а): vid_gen through llama-swap's /upstream (it loads the model), then its job looked at until
        it ends; the card held meanwhile. «Стоп» unloads the model: its job is gone."""
        job_id, model_id = found["id"], found["model_id"]
        model = next((m for m in await self._db.acall(lambda conn: installed(conn, "video"))
                      if m["model_id"] == model_id), None)  # fmt: skip
        if model is None:
            await self._set(job_id, status="failed", error=tr("модель видео {model} удалена", model=model_id))
            return
        if model["vae_cpu"] and await self.on_chip():  # the model may have changed while queued
            await self._set(job_id, status="failed", error=tr(MAC_DECODER))
            return
        # (48's review, finding 8) a file deleted by hand: sd.cpp only warns that a pair's high half did not load
        if gone := (await self.missing(model_id) if self.missing is not None else ""):
            await self._set(job_id, status="failed", error=tr(
                "нет файла {name}: он удалён с диска — удалите модель в «Установке моделей» и поставьте её снова",
                name=gone))  # fmt: skip
            return
        # (48.10б, the review's finding 9) a frame deleted from the disk while it waited: not filmed without it - one by
        # a picture by its words alone -, but said, as a picture's sample is
        for kept, words in ((found.get("source"), N_("первый кадр этого видео уже удалён")),
                            (found.get("last_frame"), N_("последний кадр этого видео уже удалён"))):  # fmt: skip
            if kept and not await asyncio.to_thread((self.media / kept).is_file):
                await self._set(job_id, status="failed", error=tr(words))
                return
        upstream = f"{self._url}/upstream/{model_id}/sdcpp/v1"
        params = sampling(model, found)
        # `preview`: sd-server says a job's step only in its preview (48's review; async_jobs.cpp 249) - `proj`, the
        # latents put into colour, no VAE
        loud = bool(found.get("sound"))  # (52.3) with sound the engine's clip is a WebM: a WebP has none
        body = {"prompt": engine_prompt(found, model), "negative_prompt": found["negative"], "width": found["width"],
                "height": found["height"], "video_frames": found["frames"], "fps": found["fps"], "seed": found["seed"],
                "output_format": "webm" if loud else "webp", "sample_params": params, "preview": "proj"}  # fmt: skip
        pending: str | None = None  # "" until the engine returns its id, None when known to be done
        confirmed = True
        start, error, result = time.monotonic(), "", None
        steps, clock = _Steps(params["sample_steps"] + max(model["high_steps"], 0)), start
        # the card is the video's, held from local chats, since before the job says «running» (`_work`; stage 48's full
        # run: one seeing it running found the card free - the status's write awaits the database)
        try:
            if job_id not in self._stopping:  # ✕ or «Выгрузить» since the worker took it (48.10а): not «running»
                await self._set(job_id, status="running", error="")
            for key, kept in (("init_image", found.get("source")), ("end_image", found.get("last_frame"))):  # 48.5
                if kept:  # the engine crops and resizes it to the video's size; one gone since - not read, said
                    body[key] = base64.b64encode(await asyncio.to_thread((self.media / kept).read_bytes)).decode()
            # (О4) the card is held from chats: no new answer begins meanwhile - the ones going on are waited for
            await self._after_answers(job_id, once=False)
            async with httpx.AsyncClient(timeout=60.0) as http:
                # looked at right before its model is asked for, no `await` between (48.10а): ✕ or «Выгрузить» meanwhile
                said = None
                if job_id not in self._stopping:
                    pending = ""
                    said = await http.post(f"{upstream}/vid_gen", json=body, timeout=600.0)
                if said is not None and said.status_code >= 300:
                    if said.status_code < 500:
                        pending = None
                    error = await self._fell(said, model_id)
                elif said is not None:
                    pending = _job_id(said)
                    moved, where = start, None
                    while job_id not in self._stopping:
                        await asyncio.sleep(VIDEO_STEP_S)
                        if job_id in self._stopping:
                            break
                        looked = await http.get(f"{upstream}/jobs/{pending}")
                        if looked.status_code >= 300:
                            error = await self._fell(looked, model_id)
                            break
                        state = _video_state(looked)
                        if state["status"] in ("completed", "failed", "cancelled"):
                            pending = None
                        if state.get("status") == "completed":
                            result = state.get("result") or {}
                            break
                        if state.get("status") in ("failed", "cancelled"):
                            error = _engine_error(state)
                            # its log says why, when a memory had no room - not «generate_video returned no results»
                            if state["status"] == "failed":
                                error = await self._short(model_id) or error
                            break
                        now = time.monotonic()
                        # (M3.4 live) its frames turned by a VAE on the processor (a Mac's chip): after the last step
                        # no step comes for tens of minutes - its time, as one that gives no step
                        turning = model["vae_cpu"] and steps.shown is not None and steps.shown[0] >= steps.shown[1]
                        if (step := steps.seen(state.get("preview"))) is not None:  # each step once, as a picture's
                            await self._said(job_id, *step, now - start)
                        elif (steps.shown is None or turning) and now - clock >= VIDEO_CLOCK_S:  # no step (yet)
                            clock = now
                            await self._said(job_id, *(steps.shown or (0, 0)), now - start)
                        if (state.get("status"), state.get("queue_position"), steps.shown) != where:
                            moved, where = now, (state.get("status"), state.get("queue_position"), steps.shown)
                        # (48's review, finding 6) one that moved and stopped moving; one that gives no step - its time
                        if steps.shown is not None and not turning and now - moved >= VIDEO_STALL_S:
                            error = tr("видео стоит без хода {minutes} мин — остановлено",
                                       minutes=round(VIDEO_STALL_S / 60))  # fmt: skip
                        elif (steps.shown is None or turning) and now - start >= VIDEO_TIMEOUT_S:
                            error = tr("видео не готово и за {hours} ч — остановлено",
                                       hours=round(VIDEO_TIMEOUT_S / 3600))  # fmt: skip
                        if error:
                            break
        except (httpx.HTTPError, ValueError) as exc:
            error = _no_answer(exc)
        except OSError as exc:  # a frame kept beside the job, not read
            error = tr("кадр задания не прочитан: {error}", error=exc.strerror or exc)
        finally:
            if pending is not None:
                confirmed = await halt(self._url, model_id, pending, self.card)
                if not confirmed:
                    self.card.give(STUDIO)  # even a film cannot reuse this hold for its next scene
            self._give()
        seconds = round(time.monotonic() - start, 1)
        if not confirmed:
            await self._set(job_id, status="failed", error=tr(STOP_UNKNOWN), seconds=seconds)
            return
        if job_id in self._stopping:
            await self._set(job_id, status="cancelled", error="", seconds=seconds)
            return
        data = None
        if result is not None:
            try:
                data = base64.b64decode(result.get("b64_json") or "")
            except ValueError:
                data = None
            if not data or (data[:4] != WEBM if loud else data[:4] != b"RIFF" or data[8:12] != b"WEBP"):
                data, error = None, tr("ответ без видео")
            elif not loud and not moving(data):  # (48.8 live) LTX's white frames: «готово», a player of one picture
                data, error = None, tr(STILL_WORDS)
        name = f"{datetime.now(UTC):%Y-%m}/{job_id}{SOUND_SUFFIX if loud else '.webp'}"
        if data is not None:
            await asyncio.to_thread(save, self.media / name, data)
            if loud and await self._still(self.media / name, int(found["frames"])):  # the same, of a WebM
                await asyncio.to_thread((self.media / name).unlink, True)
                data, error = None, tr(STILL_WORDS)
        tries = [{"model_id": model_id, "width": found["width"], "height": found["height"], "rung": "asked",
                  "ok": data is not None, "error": error, "seconds": seconds}]  # fmt: skip
        if data is None:
            await self._set(job_id, status="failed", error=error, seconds=seconds, tries=tries)
            return
        if loud:  # (52.3) before «готово»: the window shows nothing of a WebM itself - its poster, its MP4
            await self._mp4_now(self.media / name)
        await self._set(job_id, status="done", error="", file=name, seconds=seconds, tries=tries)
        # its MP4 at once (48.12.8), not when it is first shown: the window played the WebP until then, then the MP4
        # from its start - the clip began twice. The window, asking meanwhile, waits for this one (`_ffmpeg`)
        if not loud:
            await self._mp4_now(self.media / name)

    async def _short(self, model_id: str) -> str:
        """Whose memory a video's model ran out of, in words, by its log; '' - of none."""
        whose = short_of(await llama_config.kept_log(self._url, model_id))
        return tr(RAM_WORDS if whose == "computer" else CARD_WORDS) if whose else ""

    async def _fell(self, response: httpx.Response, model_id: str) -> str:
        """(64.12 live; DirectorIssues, problem 294) An engine's refusal in words. One that fell while it filmed is
        llama-swap's 502 with nothing in it: its log says why, when a memory had no room."""
        return (await self._short(model_id) if response.status_code >= 500 else "") or _refused(response)

    async def _run_enhance(self, found: dict[str, Any]) -> None:
        """A video improved (54.5): the models llama-swap holds leave the card first - the programs run past it, and
        RelayVSR takes 14.5 GB of it; ffmpeg fetched the first time; the parts' programs (hub/enhance.py) piece by
        piece, how far told to the window as a video's steps are; a poster beside the new MP4 for the lists. ✕,
        «Выгрузить» - its program is killed, nothing is left: (57) nor the voice's file copied for it."""
        try:
            await self._enhance_job(found)
        finally:
            how = found.get("enhance") or {}
            # (57) the voice's file copied for it, (63.3г) the sample picture - both go with the job's end
            for copied in ((how.get("lips") or {}).get("file"), (how.get("draw") or {}).get("sample")):
                if copied:
                    await asyncio.to_thread((self.media / copied).unlink, missing_ok=True)

    async def _enhance_job(self, found: dict[str, Any]) -> None:
        job_id, how = found["id"], found["enhance"]
        if job_id in self._stopping:
            await self._set(job_id, status="cancelled", error="")
            return
        await self._set(job_id, status="running", error="")
        source = self.media / how["source"]
        if not await asyncio.to_thread(source.is_file):
            await self._set(job_id, status="failed", error=tr("исходного ролика уже нет"))
            return
        month = f"{datetime.now(UTC):%Y-%m}"
        name = f"{month}/film-{found['film_id']}-{job_id}.mp4" if found.get("film_id") else f"{month}/{job_id}.mp4"
        target, start = self.media / name, time.monotonic()
        self._enhancing = cancel = asyncio.Event()
        if job_id in self._stopping:  # ✕ while «running» was written
            cancel.set()

        async def told(share: float) -> None:
            await self._said(job_id, round(share * 100), 100, time.monotonic() - start)

        try:
            await asyncio.to_thread(target.parent.mkdir, parents=True, exist_ok=True)
            # (the Studio's audit, Б11) a local answer going on is not cut by the unload: waited for - new ones wait
            # at the card's gate, the card is the Studio's as for a video -, and ✕ or «Выгрузить» ends the wait
            await self.card.after_answers(cancel, functools.partial(self._waits, job_id))
            if cancel.is_set():
                raise VisualError(tr("остановлено"))
            with contextlib.suppress(httpx.HTTPError):
                async with httpx.AsyncClient(timeout=60.0) as http:
                    await http.post(f"{self._url}/api/models/unload")
            async with self._ffmpeg:
                program = await self._ffmpeg_does(lambda program: program)
            if self.enhance is None:
                raise VisualError(tr("«Улучшить ролик» не готово"), 503)
            lips = how.get("lips")  # (57) a file's voice - where it was copied
            if lips is not None and lips.get("file"):
                lips = {"voice": "file", "path": str(self.media / lips["file"])} | ({"own": True} if lips.get("own")
                                                                                     else {})  # fmt: skip
            draw = how.get("draw")  # (63.3г) a sample picture - where it was copied
            if draw is not None and draw.get("sample"):
                draw = draw | {"sample": str(self.media / draw["sample"])}
            frames = await self.enhance.make(source, target, cancel, ffmpeg=program, fps=int(how["fps"]),
                                             size=how["size"], motion=how["motion"], select=how.get("select"),
                                             draw=draw, lips=lips, camera=how.get("camera"),
                                             stretch=bool(how.get("stretch")), told=told)  # fmt: skip
        except (enhance.EnhanceError, VisualError) as exc:
            stopped = job_id in self._stopping or cancel.is_set()
            await self._set(job_id, status="cancelled" if stopped else "failed", error="" if stopped else str(exc),
                            seconds=round(time.monotonic() - start, 1))  # fmt: skip
            return
        finally:
            self._enhancing = None
            self._waits_chat = None
        poster = target.with_suffix(POSTER_SUFFIX)
        try:
            await self.with_ffmpeg(poster, lambda program: ffmpeg.poster(program, target, poster))
        except VisualError as exc:
            log.warning("improved video %s: no poster: %s", job_id, exc)
        if job_id in self._stopping or cancel.is_set():
            # (the Studio's audit, Б9) ✕ at the very end - the video being put together of its frames, its poster
            # made: nothing looked at the stop there, and the job the person had refused ended «готово»
            with contextlib.suppress(OSError):
                await asyncio.to_thread(unlink_all, [target, poster])
            await self._set(job_id, status="cancelled", error="", seconds=round(time.monotonic() - start, 1))
            return
        await self._set(job_id, status="done", error="", file=name, frames=frames,
                        seconds=round(time.monotonic() - start, 1))  # fmt: skip

    async def _still(self, clip: Path, frames: int) -> bool:
        """Whether a clip with sound shows one picture all along (52.3; a WebP says it by itself, `moving`): three
        of its frames compared by ffmpeg - fetched the first time. Not to be told - no ffmpeg, a clip it does not
        read - is not «still»: the clip is kept, the window says what is wrong with it."""
        try:
            async with self._ffmpeg:
                return bool(await self._ffmpeg_does(lambda program: ffmpeg.still(program, clip, frames)))
        except VisualError as exc:
            log.warning("video %s: not told whether it moves: %s", clip.stem, exc)
            return False

    async def _waits(self, job_id: str, chat: bool) -> None:
        """(«Доделки» П11) The window is told the job waits for a local chat's answer to end (`chat`) - not
        «улучшаю…», (О4) «рисую», 0 % - or that the wait is over; a list read meanwhile says it too (`shown`)."""
        self._waits_chat = job_id if chat else None
        await self._bus.publish("visual.progress", {"id": job_id, "step": 0, "steps": 0, "preview": "",
                                                    "waits": "chat" if chat else ""}, persist=False)  # fmt: skip

    async def _after_answers(self, job_id: str, *, once: bool) -> None:
        """(О4, the live check of 2026-12-07) A picture or a video about to ask llama-swap while a local chat model
        answers: both models do not fit on the card, and llama-swap held the request until the answer's end while the
        window said «рисую», 0 %. The hub waits for the answer itself, and says so (`_waits`), as «Улучшить ролик»
        does; ✕, «Выгрузить», the hub stopping end the wait (`cancel` - the job is «отменено»). `once` - the answers
        going on now only (`GpuCard.after_answers`): a picture does not hold the card from chats, new ones pass."""
        self._stop_wait = cancel = asyncio.Event()
        if job_id in self._stopping:
            cancel.set()
        try:
            await self.card.after_answers(cancel, functools.partial(self._waits, job_id), once=once)
        finally:
            self._stop_wait = None
            self._waits_chat = None

    async def _said(self, job_id: str, step: int, steps: int, seconds: float) -> None:
        """A video's step to the window - or, with none (`steps` 0), the time it has taken (48's review)."""
        await self._bus.publish("visual.progress", {"id": job_id, "step": step, "steps": steps, "preview": "",
                                                    "seconds": round(seconds, 1)}, persist=False)  # fmt: skip

    async def _watch(self, job_id: str, model_id: str, stop: asyncio.Event) -> None:
        """The picture's step and preview to the window while it is drawn - until `stop`: a cancel alone is not
        enough, httpx (anyio under it) can turn one that comes mid-request into an HTTPError, which this lets pass;
        the watch then went on for ever, and the picture waited for it (2026-11-07, one test run in five)."""
        async with httpx.AsyncClient(timeout=10.0) as http:
            while not stop.is_set():
                await asyncio.sleep(STEP_S)
                if stop.is_set():
                    return
                with contextlib.suppress(httpx.HTTPError, ValueError):
                    said = (await http.get(f"{self._url}/upstream/{model_id}/sdapi/v1/progress")).json()
                    state = said.get("state") or {}
                    if state.get("sampling_steps"):
                        await self._bus.publish("visual.progress", {
                            "id": job_id, "step": state.get("sampling_step") or 0, "steps": state["sampling_steps"],
                            "preview": said.get("current_image") or ""}, persist=False)  # fmt: skip


class _Steps:
    """A video's step through its passes (48's review): sd-server's job says each pass's own (`preview`: pass, step,
    total_steps) - a pair's high half first, then the low one; one count across them, out of `whole` (--steps and
    --high-noise-steps: sd.cpp's total_steps)."""

    def __init__(self, whole: int) -> None:
        self.whole = whole
        self.passes: dict[int, int] = {}  # each pass seen -> its steps
        self.shown: tuple[int, int] | None = None  # the step said last, out of how many

    def seen(self, preview: Any) -> tuple[int, int] | None:
        """The step now and out of how many - when it is not the one said last."""
        if not isinstance(preview, dict) or not preview.get("total_steps"):
            return None
        now = int(preview.get("pass") or 1)
        self.passes[now] = int(preview["total_steps"])
        before = sum(total for each, total in self.passes.items() if each < now)
        step = (before + int(preview.get("step") or 0), max(self.whole, before + self.passes[now]))
        if step == self.shown:
            return None
        self.shown = step
        return step


def save(path: Path, data: bytes) -> None:
    """A file of the Studio's written whole: beside under another name, then put in place."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_bytes(data)
    part.replace(path)
