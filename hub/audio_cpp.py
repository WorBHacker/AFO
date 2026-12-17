"""audio.cpp - the engine of a film's added sound (stage 53): the narrator's voice, music, a scene's sounds. One
program without Python (github.com/0xShug0/audio.cpp, Apache-2.0), run once for each piece and gone when it is made
- the card is free again; it is a separate program AFO runs, never linked.

The build is pinned (`TAG`: checked live on 2026-11-19, 53.1): CUDA for an NVIDIA card (13.3, or 12.4 for an old
driver - its runtime is a second archive), else the processor's. The Vulkan build is not taken: on the stand it was
4-6 times slower and its sound effect came out as noise. A Mac's chip (M3.2): the release's macOS arm64 Metal build,
a tar.gz with its program at the top (`audiocpp_cli`) - audio.cpp calls its Metal support early, which models work
on it is seen live (M3.4). The sha256 GitHub gives is checked; the build lies in <app>/tools/audio.cpp/<tag>-<build>.

A part (`PARTS`) is made by one of its models (`MODELS`, 64.1): single GGUF files of audio-cpp/audio.cpp-gguf on
Hugging Face, pinned by size and sha256. The first of a part's is the one it had alone till then: the voice
(Qwen3-TTS 1.7B Base: it reads by a clip of a voice - nine clips lie beside this module, `VOICE_CLIPS`; Russian among
its ten languages), music (ACE-Step 1.5 turbo), sound effects (MOSS-SoundEffect v2), and the listener (CED small: it
says what is heard in a sound - AudioSet's 527 names; 0.2 s on the processor, the card not needed). (64.10) The last
part reads the narrator's lines back - which words are heard (GigaAM v3, Russian; about 1 s on the processor). On an RTX
5080: 12 s of speech in 3-5 s and 2.3-3.5 GB of the card (15 s on the processor alone), 20 s of music in 8 s and
9.8 GB, 10 s of a sound effect in 15 s and 5.4 GB - none of them fits beside a video model, so the hub unloads the
models first (hub/sound.py). The models of 64.1, measured there on 2026-12-13: a line of 5-6 s in 3-4 s and 2-4 GB by
each of the four voices, each as steady from line to line as the first. MiDashengLM-Gen was tried for the scenes' sounds
and is not here: four times as fast, but no rain in 22 makings, and nothing above 8 kHz. How each family is asked -
`speak_args`, `music_args`, `effect_args`: by the engine's own docs/models/*.md and docs/tts.md at `TAG`.
"""

from __future__ import annotations

import array
import contextlib
import functools
import json
import math
import os
import re
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from common import hardware, spoken, tongues
from common.i18n import N_, tr

from . import engines, hf, winjob
from .engines import EngineError

REPO = "0xShug0/audio.cpp"
TAG = "v0.9.5"
PROGRAM = "audiocpp_cli.exe"
MAC_PROGRAM = "audiocpp_cli"  # a Mac's (M3.2)
SERVER = "audiocpp_server.exe"  # (68.7) the engine's own server: one model kept loaded, asked over HTTP - for talk
MAC_SERVER = "audiocpp_server"
# the machine's build (common.hardware.build_for) -> the archives of the release: the program, and CUDA's runtime;
# Windows' are zip, a Mac's tar.gz
ARCHIVES = {
    "cuda-13": ("bin-windows-x64-cuda13.3", "cudart-windows-x64-cuda13.3"),
    "cuda-12": ("bin-windows-x64-cuda12.4", "cudart-windows-x64-cuda12.4"),
    "cpu": ("bin-windows-x64-cpu-portable",),
    "metal": ("bin-macos-arm64-metal",),
}
MODELS_REPO = "audio-cpp/audio.cpp-gguf"  # the repository on Hugging Face
REVISION = "32c1ce1fea57a513eb9386aa62408d47b1cf7ab2"  # as it was on 2026-11-19: the files measured in 53.1
PARTS: dict[str, str] = {
    "voice": N_("Голос диктора"), "music": N_("Музыка"), "effects": N_("Звуки сцен"), "listener": N_("Слушатель"),
    "words": N_("Распознавание речи: русский"),  # (68.2) it hears the person's dictation too, not only the narrator
    "words_all": N_("Распознавание речи: другие языки"),
}  # fmt: skip
# (64.1) what a licence asks of the person, when it is neither free for any work nor closed to it: said before the
# download (hf.NotForWork). Stability AI Community License, as the engine's docs/model_licenses.md tells it
STABILITY = N_("Модель бесплатна, пока ваш доход меньше 1 млн долларов в год. Для рекламы и другой работы Stability AI "
               "просит зарегистрироваться у них и показать в ролике надпись «Powered by Stability AI».")  # fmt: skip
# (64.2) the languages a voice reads, as its makers say
TEN = ("ru", "en", "zh", "ja", "ko", "de", "fr", "pt", "es", "it")
# (64.11) CosyVoice3's makers name nine; its Japanese is another text altogether (none of six lines by two voices was
# heard right) and its French loses words (one of six without figures): the stand, 2026-12-13, Qwen3-ASR
SEVEN = ("ru", "en", "zh", "ko", "de", "es", "it")
# ...and the languages its tones leave the words clear in: English 28 lines of 28, Chinese 23 of 24; in the others they
# spoiled every second number and more. In Russian they spoil a third, and such a line is read again (64.10)
TONED = ("ru", "en", "zh")
THIRTY = (*TEN, "ar", "my", "da", "nl", "fi", "el", "he", "hi", "id", "km", "lo", "ms", "no", "pl", "sw", "sv", "tl",
          "th", "tr", "vi")  # fmt: skip
# (64.1) the models of each part, the first of a part's - the one it had alone: a film and a piece made by it are named
# as they always were (hub/director.py: `_piece`). Their names are their authors', not translated
# (64.2) For «Авто» (hub/film_models.py): `knows` - what is said of the model to the director that chooses, `figures` -
# a voice that reads prices, hours, years and phone numbers right: measured on the stand, two voices a line
MODELS: dict[str, dict[str, Any]] = {
    "qwen3-tts-1.7b": {
        "part": "voice", "name": "Qwen3-TTS 1.7B", "about": N_("читает голосом по образцу, девять голосов"),
        "path": "Qwen3-TTS-12Hz-1.7B-Base-GGUF/qwen3-tts-12hz-1.7b-base-q8_0_v2.gguf",
        "size": 2695186240, "sha256": "92641a8022d521efd79a5db45e952589b3f2b781680f9abfcf26f075d37b86c6",
        "family": "qwen3_tts", "licence": "Apache-2.0",
        "languages": TEN,
        "knows": "reads ten languages, Russian among them; a live voice for plain words, slips in figures",
    },
    "voxcpm2": {
        "part": "voice", "name": "VoxCPM2", "about": N_("те же девять голосов, 30 языков, звук 48 кГц"),
        "path": "VoxCPM2-GGUF/voxcpm2-q8_0.gguf",
        "size": 2955007488, "sha256": "8df1faf274e1bdeedef1fd9ddd6aba6632536f66f2e080991d2352af35ceef72",
        "family": "voxcpm2", "licence": "Apache-2.0",
        "languages": THIRTY,
        # (64.12) the stand, 12 lines by two voices each, read as the hub reads them: Swedish, Norwegian, Greek and
        # Swahili came clear whole, Danish - seven at once and eleven after six readings
        "weak": ("da",),
        "knows": "reads thirty languages; the clearest sound of them, 48 kHz; misreads years and units",
    },
    "cosyvoice3": {
        "part": "voice", "name": "CosyVoice3", "about": N_("те же девять голосов, семь языков, русский среди них"),
        "path": "CosyVoice3-GGUF/cosyvoice3-q8_0.gguf",
        "size": 2257658336, "sha256": "d13bd731ead92d6d514d5749d9b59ea1b3ae735569fa46978250caaf5c983133",
        "family": "cosyvoice3", "licence": "Apache-2.0",
        "languages": SEVEN, "figures": ("ru",), "toned": TONED, "tones": {
            "soft": "Please say a sentence in a very soft voice.", "happy": "请非常开心地说一句话。"},
        "knows": "reads seven languages, Russian among them; reads softly or joyfully in Russian, English, Chinese; "
                 "hurries a line of two or three words and is less clear than the others in Russian",
    },
    "qwen3-tts-0.6b": {
        "part": "voice", "name": "Qwen3-TTS 0.6B", "about": N_("младшая из Qwen: легче и быстрее"),
        "path": "Qwen3-TTS-12Hz-0.6B-Base-GGUF/qwen3-tts-12hz-0.6b-base-q8_0.gguf",
        "size": 1991217728, "sha256": "c7d0e6c9485a25ae1f6a4c0796f0023230a0051c44cbd2bd05d73770f2cce637",
        "family": "qwen3_tts", "licence": "Apache-2.0",
        "languages": TEN,
        "knows": "the lightest of the voices, for a small graphics card; slips in words now and then, and in figures",
    },
    "ace-step-1.5-turbo": {
        "part": "music", "name": "ACE-Step 1.5 turbo", "about": N_("музыка без слов по описанию, быстро"),
        "path": "ACE-Step1.5-GGUF/turbo/ace-step-1.5-turbo-q8_0.gguf",
        "size": 6185468096, "sha256": "1f0015f81c10a1182531e6207c7aeaa060b8cad3470a2f88daa3cb74ed636e63",
        "family": "ace_step", "licence": "MIT",
        "knows": "music without words from a description, made in seconds",
    },
    "ace-step-1.5-base": {
        "part": "music", "name": "ACE-Step 1.5 base", "about": N_("тех же авторов, 50 шагов вместо 8: делает дольше"),
        "path": "ACE-Step1.5-GGUF/base/ace-step-1.5-base-q8_0.gguf",
        "size": 6185466944, "sha256": "2fb7bc3627c79bc99486510619d4264da22d40814edff0415dd3337164336e4a",
        "family": "ace_step", "licence": "MIT",
        # its makers' own steps and guidance (the engine's tests/ace_step, `base_*`): turbo has 8 steps and none
        "args": ("--num-inference-steps", "50", "--guidance-scale", "7.0", "--request-option", "shift=3.0"),
        "knows": "the same makers' music, 50 steps instead of 8: several times longer to make",
    },
    "stable-audio-3-medium": {
        "part": "music", "name": "Stable Audio 3 Medium", "about": N_("музыка без слов по описанию, звучит иначе"),
        "path": "Stable-Audio-3-Medium-GGUF/stable-audio-3-medium-q8_0.gguf",
        "size": 3582601408, "sha256": "d239eba564bd049b6fc0b103ee51cf179dc1a836ac7904c0d50088c6d45018a3",
        "family": "stable_audio", "licence": "Stability AI Community", "terms": STABILITY,
        "knows": "music without words from a description, of another character",
    },
    "moss-soundeffect-v2": {
        "part": "effects", "name": "MOSS-SoundEffect v2", "about": N_("звук сцены по описанию — для видео без звука"),
        "path": "MOSS-SoundEffect-v2-GGUF/moss-soundeffect-v2-q8_0.gguf",
        "size": 4001175520, "sha256": "99feab80176e5fdd178aa005fa5e4079f8f6a8c45e576b8c4b48f26981ce63a1",
        "family": "moss_soundeffect", "licence": "Apache-2.0",
        "knows": "a scene's sound from a description: weather, water, machines, steps",
    },
    "stable-audio-3-sfx": {
        "part": "effects", "name": "Stable Audio 3 Small SFX", "about": N_("короткие звуки по описанию, самая лёгкая"),
        "path": "Stable-Audio-3-Small-SFX-GGUF/stable-audio-3-small-sfx-q8_0.gguf",
        "size": 1683576512, "sha256": "bfe435d2c5841868a7025433929ee250e51e491be369a279f341221539c71841",
        "family": "stable_audio", "licence": "Stability AI Community", "terms": STABILITY,
        "knows": "short sounds from a description, the lightest of them",
    },
    "ced-small": {
        "part": "listener", "name": "CED small", "about": N_("узнаёт, что слышно в звуке сцены, — проверка звука"),
        "path": "CED-GGUF/ced-small-f32.gguf",
        "size": 86607904, "sha256": "82c3c1535552717a76d9a9ea934c7dd9f2f0f801bba7cbf24631b06db53f8e12",
        "family": "ced", "licence": "Apache-2.0",
    },
    # (64.10; DirectorIssues, problem 280) says what words a line was read with: a reading with a spoilt word is no line
    "gigaam-v3": {
        "part": "words", "name": "GigaAM v3", "about": N_("слышит речь — диктовку и слова диктора, — для русского"),
        "path": "GigaAM-ASR-GGUF/gigaam-v3-e2e-ctc-f16.gguf",
        "size": 442520704, "sha256": "3e7d33020a5c09bf30d6fb58570cd72e82b93ee2a66cbe10c838d9559d3206a6",
        "family": "gigaam_asr", "licence": "MIT", "languages": ("ru",),
    },
    # (64.11) ...and of the other languages the voices read. Measured against NVIDIA's Nemotron 3.5 (40 languages): that
    # one lost the beginnings and the ends of short lines
    "qwen3-asr-0.6b": {
        "part": "words_all", "name": "Qwen3-ASR 0.6B", "about":
            N_("то же для 26 других языков: английского, испанского, китайского…"),
        "path": "Qwen3-ASR-0.6B-GGUF/qwen3-asr-0.6b-q8_0.gguf",
        "size": 1151279968, "sha256": "5c53bbb9a6b2ade85c16c290c560658ca18b78a23c323378528f1f945683fcbe",
        "family": "qwen3_asr", "licence": "Apache-2.0",
        "languages": ("en", "zh", "es", "de", "fr", "pt", "it", "ja", "ko", "ar", "da", "el", "fi", "hi", "id", "ms",
                      "nl", "pl", "sv", "th", "tl", "tr", "vi",
                      # (64.12) its authors do not name these, and it hears them, told which: 17 readings of 20 in
                      # Norwegian and 7 of 8 in Swahili came back as their lines; Lao it writes in Thai letters
                      # (common/spoken.py, `_by_ear`). Hebrew, Burmese and Khmer it does not hear
                      "no", "sw", "lo"),
    },
}  # fmt: skip
HEARD_AS = {"lo": "th"}  # the language the recogniser is told instead of a line's own


def models_of(part: str) -> list[str]:
    """(64.1) The ids of a part's models, the first - the one it had alone."""
    return [model for model, spec in MODELS.items() if spec["part"] == part]


def first_of(part: str) -> str:
    return models_of(part)[0]


def model_named(name: str) -> str | None:
    """(64.1) A model by its id - or by a part's: that part's first; None - neither."""
    return name if name in MODELS else first_of(name) if name in PARTS else None


# The narrator's voices. Each is a clip beside this module (voices/<id>.wav, 7-12 s of Russian, 24 kHz mono): the
# model reads a line by the clip's voice. (53.8, the user's ear: «говорят несколько голосов») The model with the
# voices built in (CustomVoice) did not hold a voice from one short Russian line to the next - a man's «ryan» came
# at 109, 114, 153 and 240 Hz in one film, and so with all nine; neither the seed, nor a low temperature, nor a
# style instruction, nor the whole text at once helped. By one clip the same lines come at 104-136 Hz. The clips are
# that model's own takes - the steadiest of five of each voice, its words checked by a recogniser.
VOICE_CLIPS = Path(__file__).with_name("voices")
VOICES: dict[str, str] = {
    "ryan": N_("Райан — мужской"), "aiden": N_("Эйден — мужской"), "eric": N_("Эрик — мужской"),
    "dylan": N_("Дилан — мужской"), "uncle_fu": N_("Дядя Фу — мужской, низкий"),
    "serena": N_("Серена — женский"), "vivian": N_("Вивиан — женский"), "ono_anna": N_("Анна — женский"),
    "sohee": N_("Сохи — женский"),
}  # fmt: skip
# (64.7; DirectorIssues, problem 17) The tones a narrator may read in: {id: (name, how many times longer a line is)}.
# What each is asked by is the model's own (`tones` in MODELS) - the words it was taught, and those alone are heard:
# measured on two voices by four lines (the stand, 2026-12-13), CosyVoice3 asked so reads softly 1.35 times longer,
# 7 dB quieter and 15 % lower, joyfully 2-4 dB louder and 15-20 % higher, the voice its clip's. (64.10; problem 280)
# Its words are not always right, as was said here by those four lines: of twelve others, four voices each, 33 of 48
# came right softly, 36 joyfully and 46 with no tone - figures and short lines are spoilt. So the figures are written
# in words for it (`speak_args`), and a line is read back (hub/sound.py, `speak`).
# Asked by words of one's own («calm, warm, slow») it changed one line of two, and VoxCPM2's «(tone)line» came out as
# another voice or with no tone at all. Left out of CosyVoice3's own: sad (nothing to be measured of it), loud (a
# voice twice as high), slow and fast - the pace is ffmpeg's, exact
TONES: dict[str, tuple[str, float]] = {"soft": (N_("Мягко"), 1.35), "happy": (N_("Радостно"), 1.06)}
SPEECH_CPS = 12.0  # characters of Russian a second the voices read (53.1: 148 in 10.6-12.3 s)
EFFECT_S = (0.1, 30.0)  # a sound effect's length, as the model takes it
MUSIC_S = (5.0, 240.0)  # music asked for at once
# (63.8, the live film; DirectorIssues: problem 237) ACE-Step ends a piece by itself before the length asked -
# measured on fourteen pieces of 6 to 96 s: its sound stops at 0.72 to 1.0 of the length, a calm guitar the
# soonest, and the rest of the file is silence: a film's last quarter went without its music. A piece is asked
# this much longer and cut to the length; one whose sound still ends before it - once more, longer yet. The
# engine makes any length in 10-14 s
MUSIC_OVER = (1.6, 2.4)
MUSIC_END_S = 0.8  # a piece cut to its length goes out in this long: a cut clicks
QUIET_DB = -45.0  # below this, of the full scale, a piece sounds no more
QUIET_STEP_S = 0.05  # the end of a piece's sound is found to this
SAY_EDGES = (0.05, 0.15)  # (64.11) seconds of quiet left before a reading's first word and after its last
SEED = 7  # the same words give the same sound: a piece made is kept and not made twice
SAY_TAKES = 3  # a line that came in another voice, or far too long, is read again - by the next seed
# (64.12) ...and so many times more while a word of it is spoilt in every one: a language the voice reads worse than
# others - Danish, Greek - comes clear seven times of twelve, and three readings of a hard line may all be spoilt. Their
# seeds are far from the others', which every next «Прочитать» takes by threes
SAY_MORE = 3
MORE_SEEDS = 100_000
PITCH_OFF = 0.25  # how far a line's pitch may be from its voice's clip
# (64.10) a reading is clear when what the recogniser heard of it is this like the line (spoken.alike). The stand, 204
# lines of three voices' models: right ones come at 0.9 and more, «Гляди ближе» read «К лети ближе» at 0.7
CLEAR = 0.85
CLEAR_OF = {"lo": 0.75}  # (64.12) heard by the spelling of another language: right ones at 0.76 and more, 0.7 is spoilt
FULL = 0.97  # (64.10) the loudest a piece may be, of the full scale: one that is louder is brought down whole
SAY_LONG = (3.0, 1.5)  # a line is too long past this many times its text's time, and these seconds more
CODEC_HZ = 12.5  # the voice model's speech tokens a second
RUN_TIMEOUT_S = 900.0
HEARD = 8  # the listener's labels of a sound, the surest first
HEAR_TIMEOUT_S = 120.0
_HEARD = "custom_schema_output="  # the line the listener's answer is on
_READ = "text_output="  # ...and the recogniser's
# (64.10) a piece is asked for in floating numbers (`settle`)
WAVE = ("--out-format", "float32")
_METRIC = re.compile(r"^metrics\.([a-z_.]+)=([-0-9.eE]+)\s*$", re.M)


def build_of(machine: str) -> str:
    """The engine's build for the machine's (cuda-13 | cuda-12 | vulkan | cpu | metal): Vulkan is not taken (53.1) -
    the processor's instead; a Mac's chip - Metal (M3.2)."""
    return machine if machine in ("cuda-13", "cuda-12", "metal") else "cpu"


def backend_of(build: str) -> str:
    return "cuda" if build.startswith("cuda") else "metal" if build == "metal" else "cpu"


def program_of(build: str) -> str:
    return MAC_PROGRAM if build == "metal" else PROGRAM


def system_of(build: str) -> str:
    """Whose build it is, in words."""
    return "macOS" if build == "metal" else "Windows"


def folder(into: Path, build: str) -> Path:
    return into / "audio.cpp" / f"{TAG}-{build}"


def find(into: Path, build: str) -> Path | None:
    program = folder(into, build) / program_of(build)
    return program if program.is_file() else None


def command(program: Path) -> list[str]:
    """How the program is started; a stand-in of the tests is started its own way."""
    return [str(program)]


def server_command(program: Path) -> list[str] | None:
    """(68.7) How the engine's server beside `program` (the build's folder) is started; None - the build has none.
    A stand-in of the tests is started its own way."""
    server = program.with_name(SERVER if program.name == PROGRAM else MAC_SERVER)
    return [str(server)] if server.is_file() else None


def engine_env(program: Path) -> dict[str, str] | None:
    """(stage 95.6) The environment the engine runs in: with two NVIDIA cards of different generations the build -
    its folder's name says it - sees those it can. None - the hub's own."""
    build = next((b for b in ("cuda-13", "cuda-12") if program.parent.name.endswith(b)), "")
    seen = hardware.cuda_devices_env("audio.cpp", build, hardware.nvidia_driver()) if build else {}
    return {**os.environ, **seen} if seen else None


def pick(release: dict[str, Any], build: str) -> dict[str, Any] | None:
    """The pinned release's archives for this build: {tag, build, assets}; None - another release, or one lacks."""
    if release.get("tag_name") != TAG or build not in ARCHIVES:
        return None
    named = {a["name"]: a for a in engines._assets(release)}  # (ВО93) those of their shape
    suffix = ".tar.gz" if build == "metal" else ".zip"
    wanted = [named.get(f"audio-{TAG}-{kind}{suffix}") for kind in ARCHIVES[build]]
    if any(a is None for a in wanted):
        return None
    return {"tag": TAG, "build": build, "assets": [engines._asset(a) for a in wanted]}


async def latest(http: httpx.AsyncClient, build: str) -> dict[str, Any]:
    """The pinned build as GitHub has it now, its sizes and sha256 known."""
    found = pick(await engines.github(http, REPO, f"releases/tags/{TAG}"), build)
    if found is None:
        raise EngineError(tr("в выпуске audio.cpp {tag} нет сборки {build} для {system}", tag=TAG, build=build,
                             system=system_of(build)))  # fmt: skip
    return found


def install(found: dict[str, Any], into: Path, cancel: threading.Event,
            report: Callable[[int, int], None] = lambda _n, _t: None) -> Path:  # fmt: skip
    """The build downloaded (sha256 checked), unpacked beside under another name and put in place whole (blocking);
    the archives are not kept."""
    target = folder(into, found["build"])
    downloads, part = into / "downloads" / "audio.cpp", target.with_name(target.name + ".part")
    engines.remove_tree(part)
    try:
        engines.fetch(found["assets"], downloads, part, report=report, cancel=cancel)
        program = program_of(found["build"])
        if not (part / program).is_file():
            raise EngineError(tr("в сборке audio.cpp нет {program}", program=program))
        engines.remove_tree(target)
        part.replace(target)
    finally:
        engines.remove_tree(part)
        if not cancel.is_set():  # a download stopped goes on from where it was
            engines.remove_tree(downloads)
    return target / program_of(found["build"])


def model_file(models: Path, model: str) -> Path:
    """Where a model lies: <models>/audio/<its file>."""
    return models / "audio" / MODELS[model]["path"].rsplit("/", 1)[1]


def has(models: Path, model: str) -> bool:
    path = model_file(models, model)
    return path.is_file() and path.stat().st_size == MODELS[model]["size"]


def fetch_model(models: Path, model: str, cancel: threading.Event, report: Callable[[int], None],
                progress: hf.Progress | None = None) -> Path:  # fmt: skip
    """A model downloaded whole, its sha256 checked (blocking)."""
    spec, target = MODELS[model], model_file(models, model)
    target.parent.mkdir(parents=True, exist_ok=True)
    hf.download(hf.file_url(MODELS_REPO, spec["path"], REVISION), target, size=spec["size"], sha256=spec["sha256"],
                token=None, report=report, cancel=cancel, progress=progress)  # fmt: skip
    return target


class Stopped(EngineError):
    """The piece was stopped: nothing is left of it."""


def _started(program: Path, args: list[str], cancel: threading.Event, timeout: float) -> tuple[int, str]:
    """The program once (blocking): (its exit code, what it said). `cancel` set, or the time out - the program is
    killed. What it says goes to a file, not a pipe: nothing reads a pipe while we wait. (The Studio's audit, Б10)
    In a job of Windows, closed with this run and with the hub: what the program started goes with it, and a hub
    that dies does not leave the engine at its work, the card held. A Mac's job is the engine's own session
    (hub/winjob.py, M1.3г): what it started goes with it at a stop."""
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    began = time.monotonic()
    with tempfile.TemporaryFile() as said, winjob.Job(None) as job:
        try:
            process = subprocess.Popen([*command(program), *args], stdout=said, stderr=subprocess.STDOUT,
                                       stdin=subprocess.DEVNULL, cwd=str(program.parent), creationflags=flags,
                                       start_new_session=os.name != "nt", env=engine_env(program))  # fmt: skip
        except OSError as exc:
            raise EngineError(tr("движок звука не запустился: {error}", error=exc)) from exc
        try:
            with contextlib.suppress(OSError):  # ended already: nothing to take into the job
                job.add(process)
            while process.poll() is None:
                if cancel.is_set() or time.monotonic() - began > timeout:
                    process.kill()
                    job.kill()
                    process.wait(timeout=30)
                    if cancel.is_set():
                        raise Stopped(tr("остановлено"))
                    raise EngineError(tr("движок звука не ответил за {seconds} с", seconds=round(timeout)))
                time.sleep(0.1)
            said.seek(0)
            return process.returncode, said.read().decode("utf-8", "replace")
        finally:
            if process.poll() is None:
                process.kill()


def run(program: Path, args: list[str], target: Path, cancel: threading.Event, *,
        timeout: float = RUN_TIMEOUT_S) -> dict[str, float]:  # fmt: skip
    """The program once (blocking): one piece of sound into `target` - written beside under another name, then put
    in place; what it measured ({wall_ms, audio_duration_ms, ...}). `cancel` set, or the time out - the program is
    killed and nothing is left."""
    part = target.with_name(f"{target.stem}.part{target.suffix}")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        code, text = _started(program, [*args, *WAVE, "--metrics", "--out", str(part)], cancel, timeout)
        if code != 0 or not part.is_file() or part.stat().st_size < 64:
            last = " ".join(text.split())[-300:]
            raise EngineError(tr("движок звука не сделал файл: {said}", said=last or code))
        settle(part)
        part.replace(target)
    finally:
        with contextlib.suppress(OSError):
            part.unlink()
    return {name: float(value) for name, value in _METRIC.findall(text)}


# (64.5а) the engine's names of what one piece is asked by, in its list of requests (`--request-sequence`)
_ONE = {"--text": "text", "--voice-ref": "voice_ref", "--seed": "seed", "--max-tokens": "max_tokens",
        "--language": "language"}  # fmt: skip


def run_all(program: Path, asked: list[list[str]], folder: Path, cancel: threading.Event, *,
            timeout: float = RUN_TIMEOUT_S) -> list[Path]:  # fmt: skip
    """(64.5а) The pieces of one model made by one start of the program (blocking), into `folder`: `asked` - the
    commands that would make them one by one (`speak_args`, `effect_args`), alike but for the piece itself. Half and
    more of a short piece's time is the model being loaded: four lines of a narrator took 17 s by four starts and 4.4 s
    by one, each the same to the last sample (the stand, 2026-12-13: three models of voice, one of sounds). Their files
    in the order asked; one not made - none of them is. `cancel` set, or the time out - the program is killed."""
    folder.mkdir(parents=True, exist_ok=True)
    head: list[str] = []
    requests: list[dict[str, Any]] = []
    for k, args in enumerate(asked):
        head, one, options = [], {"id": f"piece-{k}"}, {}
        for name, value in zip(args[::2], args[1::2], strict=True):
            if name == "--request-option":
                options.update([value.split("=", 1)])
            elif name in _ONE:
                one[_ONE[name]] = int(value) if name in ("--seed", "--max-tokens") else value
            else:
                head += [name, value]
        requests.append(one | ({"options": options} if options else {}))
    listed = folder / "pieces.json"
    listed.write_text(json.dumps({"requests": requests}, ensure_ascii=False), encoding="utf-8")
    code, text = _started(program, [*head, *WAVE, "--request-sequence", str(listed), "--out-dir", str(folder)], cancel,
                          timeout * len(asked))  # fmt: skip
    made = [folder / f"{one['id']}.wav" for one in requests]
    if code != 0 or any(not path.is_file() or path.stat().st_size < 64 for path in made):
        last = " ".join(text.split())[-300:]
        raise EngineError(tr("движок звука не сделал файл: {said}", said=last or code))
    for path in made:
        settle(path)
    return made


def settle(path: Path) -> None:
    """(64.10; DirectorIssues, problem 282) The engine's WAV of floating numbers as one of 16 bits, in its place
    (blocking). A piece whose peaks go past the full scale - loud music does: three pieces of eight on the stand, to
    1.4 of it - is brought down whole; asked for 16 bits, the engine cut those peaks off, and the music crackled. A WAV
    of 16 bits, or what is no WAV at all, is left to whoever reads it."""
    raw = path.read_bytes()
    if raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        return
    at, kind, channels, rate, data = 12, 0, 0, 0, b""
    while at + 8 <= len(raw):
        name, size = raw[at : at + 4], int.from_bytes(raw[at + 4 : at + 8], "little")
        if name == b"fmt " and size >= 16:
            kind, channels, rate, _bytes, _frame, bits = struct.unpack_from("<HHIIHH", raw, at + 8)
            if kind == 0xFFFE and size >= 26:  # the long form: what it is stands further on
                kind = int.from_bytes(raw[at + 32 : at + 34], "little")
            if kind != 3 or bits != 32:
                return
        elif name == b"data":
            data = raw[at + 8 : at + 8 + size]
        at += 8 + size + size % 2
    if not channels or not data:
        return
    samples = array.array("f")
    samples.frombytes(data[: len(data) // (4 * channels) * 4 * channels])
    if sys.byteorder == "big":
        samples.byteswap()
    loudest = max(max(samples), -min(samples)) if samples else 0.0
    if not math.isfinite(sum(samples)):  # not by its loudest: what is no number is passed over by `max`
        raise EngineError(tr("движок звука не сделал файл: {said}", said=tr("в нём не звук")))
    scale = 32767 * (FULL / loudest if loudest > FULL else 1.0)
    whole = array.array("h", [int(v * scale) for v in samples])
    if sys.byteorder == "big":
        whole.byteswap()
    beside = path.with_name(path.name + ".whole")
    with contextlib.closing(wave.open(str(beside), "wb")) as sound:
        sound.setparams((channels, 2, rate, 0, "NONE", ""))
        sound.writeframes(whole.tobytes())
    os.replace(beside, path)


def hear(program: Path, args: list[str], cancel: threading.Event, *,
         timeout: float = HEAR_TIMEOUT_S) -> list[tuple[str, float]]:  # fmt: skip
    """What the listener hears in a sound (blocking): its labels, the surest first - [(AudioSet's name, how sure:
    0..1)]. `cancel` set, or the time out - the program is killed."""
    code, text = _started(program, args, cancel, timeout)
    for line in text.splitlines() if code == 0 else []:
        if line.startswith(_HEARD):
            try:
                scores = json.loads(line[len(_HEARD) :])["data"]["scores"]
                return [(str(score["label"]), float(score["score"])) for score in scores]
            except ValueError, KeyError, TypeError:
                break
    raise EngineError(tr("движок звука не сказал, что слышно: {said}", said=" ".join(text.split())[-300:] or code))


def read_back(program: Path, args: list[str], cancel: threading.Event, *, timeout: float = HEAR_TIMEOUT_S) -> str:
    """(64.10) The words the recogniser hears in a line read (blocking); '' - it heard none. `cancel` set, or the time
    out - the program is killed."""
    code, text = _started(program, args, cancel, timeout)
    for line in text.splitlines() if code == 0 else []:
        if line.startswith(_READ):
            return line[len(_READ) :].strip()
    raise EngineError(tr("движок звука не сказал, что слышно: {said}", said=" ".join(text.split())[-300:] or code))


def _model(models: Path, model: str, backend: str) -> list[str]:
    return ["--family", MODELS[model]["family"], "--model", str(model_file(models, model)), "--backend", backend]


def language_of(text: str, tongue: str = "") -> str:
    """The language a line is in (a code of tongues.NAMES): the one chosen for the narrator (64.11), else the one its
    letters tell; '' - not known, the voice guesses."""
    return tongues.one(text, tongue)


# (88.1) the person's own voices - id ("own:…") -> (its name, its clip in AFO's data): put here by hub/voices.py when
# the hub starts and whenever one is added or deleted; the program's folder holds only the built-in ones
OWN: dict[str, tuple[str, Path]] = {}


def known(voice: str) -> bool:
    """A voice one may read in: built in, or the person's own."""
    return voice in VOICES or voice in OWN


def voices() -> dict[str, str]:
    """Every voice to choose, built in first: id -> its name (a built-in one's to translate, an own one's as it is)."""
    return {**VOICES, **{key: name for key, (name, _clip) in OWN.items()}}


def voice_clip(voice: str) -> Path:
    """The clip a voice reads by; a voice not known - the first one's."""
    if voice in OWN:
        return OWN[voice][1]
    return VOICE_CLIPS / f"{voice if voice in VOICES else next(iter(VOICES))}.wav"


def say_seconds(text: str) -> float:
    """The longest a line of this text may be: the model, lost, goes on to the end of its tokens - eleven minutes
    of sound for three words (53.8, seen with a low temperature)."""
    return SAY_LONG[0] * spoken.letters(text) / SPEECH_CPS + SAY_LONG[1]


def tone_of(model: str, tone: str, tongue: str) -> str:
    """(64.7) The tone this model reads in, asked for `tone`: that one, or '' - it was not taught it, or (64.11) it
    spoils the words in the line's language (`toned`; '' - not known which)."""
    spec = MODELS.get(model, {})
    return tone if tone in (spec.get("tones") or {}) and tongue in ("", *spec["toned"]) else ""


def speak_args(models: Path, backend: str, *, text: str, voice: str, take: int = 0, model: str,
               tone: str = "", tongue: str = "") -> list[str]:  # fmt: skip
    """A line read by a voice's clip - a WAV, mono. The clip gives the voice alone (its words are not the model's
    business: Qwen3-TTS's `x_vector_only_mode`; CosyVoice3's `cross_lingual`, the one template that asks for no
    transcript); `take` - which reading it is: another seed. VoxCPM2 and CosyVoice3 tell the language by the text,
    and end a reading that does not end by the text's own length. `tone` (64.7) - one of TONES: a model not taught it
    reads as ever. (64.10) The figures of a line are written out in words: `spoken.in_words`. (64.11) `tongue` - the
    language chosen for the line."""
    named = language_of(text, tongue)
    text = spoken.in_words(text, named)
    read = ["--task", "tts", *_model(models, model, backend), "--text", text, "--voice-ref", str(voice_clip(voice))]
    if (family := MODELS[model]["family"]) != "qwen3_tts":
        way = ["--request-option", "template_name=cross_lingual"] if family == "cosyvoice3" else []
        if tone_of(model, tone, named):
            way = ["--request-option", "template_name=instruct",
                   "--request-option", f"instruct={MODELS[model]['tones'][tone]}"]  # fmt: skip
        return [*read, *way, "--request-option", f"seed={SEED + take}"]
    named = tongues.called(named) if named in MODELS[model]["languages"] else ""
    return [*read, "--request-option", "x_vector_only_mode=true",
            *(["--language", named] if named else []), "--seed", str(SEED + take), "--max-tokens",
            str(math.ceil(CODEC_HZ * say_seconds(text)))]  # fmt: skip


def speech_request(model: str, *, text: str, voice: str, take: int = 0, tongue: str = "") -> dict[str, Any]:
    """(68.7) The line `speak_args` reads, as the engine's server is asked for it (POST /v1/audio/speech): the voice's
    clip, the seed, the figures in words; for Qwen3-TTS the clip's voice alone, the language and the longest it may be;
    for CosyVoice3 its template that asks no transcript."""
    named = language_of(text, tongue)
    text = spoken.in_words(text, named)
    body: dict[str, Any] = {
        "model": model,
        "input": text,
        "voice_ref": str(voice_clip(voice)),
        "seed": str(SEED + take),
    }
    family = MODELS[model]["family"]
    if family != "qwen3_tts":
        if family == "cosyvoice3":
            body["options"] = {"template_name": "cross_lingual"}
        return body
    called = tongues.called(named) if named in MODELS[model]["languages"] else ""
    body["options"] = {"x_vector_only_mode": "true", **({"language": called} if called else {})}
    body["max_tokens"] = math.ceil(CODEC_HZ * say_seconds(text))
    return body


def server_model(models: Path, model: str) -> dict[str, Any]:
    """(68.7) A voice model as the engine's server's settings name it."""
    return {
        "id": model,
        "family": MODELS[model]["family"],
        "path": str(model_file(models, model)),
        "task": "tts",
        "mode": "offline",
    }


def pitch_of(path: Path, most_s: float = 8.0) -> float | None:
    """The pitch of the voice in a WAV, Hz (blocking, about a second): the median over its voiced pieces of 40 ms,
    each by autocorrelation between 60 and 400 Hz, the sound taken down to 6 kHz. None - no voice is found."""
    try:
        with wave.open(str(path), "rb") as sound:
            rate, channels, width = sound.getframerate(), sound.getnchannels(), sound.getsampwidth()
            raw = sound.readframes(min(sound.getnframes(), int(most_s * rate)))
    except OSError, wave.Error, EOFError:
        return None
    if width != 2 or not raw:
        return None
    samples = struct.unpack(f"<{len(raw) // 2}h", raw)[::channels]
    down = max(1, rate // 6000)
    low = [sum(samples[at : at + down]) / down for at in range(0, len(samples) - down + 1, down)]
    rate //= down
    size, hop, first, last = int(0.04 * rate), int(0.02 * rate), rate // 400, rate // 60
    if len(low) < size + last:
        return None
    loud = 0.25 * sum(v * v for v in low) / len(low)  # half the whole's volume, squared
    found = []
    for at in range(0, len(low) - size - last, hop):
        frame = low[at : at + size]
        power = sum(v * v for v in frame)
        if power / size < loud:
            continue
        near = [sum(a * b for a, b in zip(frame, low[at + n : at + n + size], strict=True))
                for n in range(first, last + 1)]  # fmt: skip
        best = max(near)
        if best <= 0:
            continue
        # the shortest period that is as good as the best: two and three periods of a steady sound are as good too
        lag = first + next(k for k, value in enumerate(near) if value >= 0.9 * best)
        other = sum(v * v for v in low[at + lag : at + lag + size])
        if best > 0.5 * math.sqrt(power * other):  # as periodic as a vowel is
            found.append(rate / lag)
    return statistics.median(found) if len(found) >= 3 else None


def voice_pitch(voice: str) -> float | None:
    """The pitch of a voice's clip (blocking the first time). (88.1) Kept by the clip's file and its time: a clip put
    in anew under the same name is measured anew."""
    clip = voice_clip(voice)
    try:
        stamp = clip.stat().st_mtime_ns
    except OSError:
        return None
    return _clip_pitch(str(clip), stamp)


@functools.lru_cache(maxsize=64)
def _clip_pitch(clip: str, _stamp: int) -> float | None:
    return pitch_of(Path(clip))


voice_pitch.cache_clear = _clip_pitch.cache_clear  # type: ignore[attr-defined] - as when it was cached itself


def amiss(path: Path, *, text: str, voice: str) -> float:
    """How far a line read is from what it should be (blocking): 0 - its voice's pitch exactly; over PITCH_OFF -
    another voice; 1 and more - far too long, or no voice in it at all."""
    try:
        with wave.open(str(path), "rb") as sound:
            seconds = sound.getnframes() / sound.getframerate()
    except OSError, wave.Error, EOFError:
        return 2.0
    usual, now = voice_pitch(voice), pitch_of(path)
    if now is None or seconds >= say_seconds(text) - 0.2:  # at the end of its tokens: it did not stop by itself
        return 1.0 + (0.0 if now is None or not usual else abs(now / usual - 1))
    return abs(now / usual - 1) if usual else 0.0


def _samples(raw: bytes) -> array.array:
    """A WAV's frames of 16 bits as numbers."""
    found = array.array("h")
    found.frombytes(raw)
    if sys.byteorder == "big":
        found.byteswap()
    return found


def sounds_until(path: Path) -> float | None:
    """Where a WAV's sound ends, seconds from its beginning (blocking): the end of its last QUIET_STEP_S that is
    louder than QUIET_DB; 0.0 - silence all through. None - not 16 bits a sample: not measured."""
    with contextlib.closing(wave.open(str(path), "rb")) as sound:
        rate, channels, frames = sound.getframerate(), sound.getnchannels(), sound.getnframes()
        if sound.getsampwidth() != 2 or not rate:
            return None
        samples = _samples(sound.readframes(frames))
    quiet = 32768 * 10 ** (QUIET_DB / 20)
    step = max(1, int(rate * QUIET_STEP_S)) * channels
    for end in range(len(samples), 0, -step):
        piece = samples[max(0, end - step) : end]
        if max(piece) > quiet or -min(piece) > quiet:
            return end / channels / rate
    return 0.0


def without_edges(path: Path) -> None:
    """(64.11; DirectorIssues, problem 284) A reading with no more than SAY_EDGES of quiet before and after its words
    (blocking). Qwen3-TTS begins after 0.4 s and goes on silent for 0.2-2 s after the last word, the more the farther
    the language is from English: three lines of a film of nine seconds took the time of four."""
    until = sounds_until(path)
    if not until:  # silence all through, or not 16 bits: left to whoever reads it
        return
    with contextlib.closing(wave.open(str(path), "rb")) as sound:
        how, rate, channels = sound.getparams(), sound.getframerate(), sound.getnchannels()
        samples = _samples(sound.readframes(how.nframes))
    quiet, step = 32768 * 10 ** (QUIET_DB / 20), max(1, int(rate * QUIET_STEP_S)) * channels
    begins = next(at for at in range(0, len(samples), step)
                  if max(samples[at : at + step]) > quiet or -min(samples[at : at + step]) > quiet)  # fmt: skip
    first = max(0, begins - int(SAY_EDGES[0] * rate) * channels)
    last = min(len(samples), int((until + SAY_EDGES[1]) * rate) * channels)
    if len(samples) - (last - first) < step:
        return
    kept = samples[first:last]
    if sys.byteorder == "big":
        kept.byteswap()
    beside = path.with_name(path.name + ".bare")
    with contextlib.closing(wave.open(str(beside), "wb")) as sound:
        sound.setparams((channels, 2, rate, 0, "NONE", ""))
        sound.writeframes(kept.tobytes())
    os.replace(beside, path)


def cut_to(path: Path, seconds: float, fade: float) -> None:
    """A WAV cut to `seconds` and going out over its last `fade` of them (blocking), in its place; one no
    longer than that only goes out. A sound of 16 bits; another is cut and not faded."""
    with contextlib.closing(wave.open(str(path), "rb")) as sound:
        params = sound.getparams()
        keep = min(sound.getnframes(), max(1, round(seconds * params.framerate)))
        raw = sound.readframes(keep)
    if params.sampwidth == 2:
        samples, channels = _samples(raw), params.nchannels
        ramp = min(keep, round(fade * params.framerate))
        for n in range(ramp):  # the last frame is silence, the first of them all but whole
            at, share = (keep - ramp + n) * channels, (ramp - 1 - n) / ramp
            for k in range(channels):
                samples[at + k] = int(samples[at + k] * share)
        if sys.byteorder == "big":
            samples.byteswap()
        raw = samples.tobytes()
    part = path.with_name(path.name + ".cut")
    with contextlib.closing(wave.open(str(part), "wb")) as sound:
        sound.setparams(params)
        sound.writeframes(raw)
    os.replace(part, path)


def music_over(model: str) -> tuple[float, ...]:
    """How much longer than the film its music is asked for, try after try: Stable Audio composes a piece to the length
    it is given, its end with it - asked as long as the film first; ACE-Step ends by itself sooner (MUSIC_OVER)."""
    return (1.0, MUSIC_OVER[0]) if MODELS[model]["family"] == "stable_audio" else MUSIC_OVER


def music_args(models: Path, backend: str, *, words: str, seconds: float, take: int = 0,
               model: str) -> list[str]:  # fmt: skip
    """Music without words by its description - a WAV, stereo. `take` (portion 5: the Studio's «Аудио») - which making
    of it this is: another seed, another piece."""
    length = min(MUSIC_S[1], max(MUSIC_S[0], seconds))
    route = ["--task-route", "text2music"] if MODELS[model]["family"] == "ace_step" else []
    lyrics = ["--lyrics", "[instrumental]"] if route else []
    return ["--task", "gen", *_model(models, model, backend), *route, "--text",
            f"{words.rstrip('. ')}, instrumental, no vocals", *lyrics, "--duration-seconds",
            f"{length:.1f}", "--seed", str(SEED + take), *MODELS[model].get("args", ())]  # fmt: skip


def effect_args(models: Path, backend: str, *, words: str, seconds: float, take: int = 0,
                model: str) -> list[str]:  # fmt: skip
    """What is heard, by its description in English - a WAV, 30 s at most. `take` (53.13) - which making of it this is:
    another seed, another sound."""
    length = min(EFFECT_S[1], max(EFFECT_S[0], seconds))
    return ["--task", "gen", *_model(models, model, backend), "--text", words, "--request-option",
            f"duration_sec={length:.1f}", "--request-option", f"seed={SEED + take}"]  # fmt: skip


def listen_args(models: Path, *, audio: Path) -> list[str]:
    """What is heard in a sound file (a WAV) - on the processor, whatever the build: it takes a fifth of a second
    there (53.10), and the card is someone else's meanwhile."""
    return ["--task", "cls", *_model(models, "ced-small", "cpu"), "--audio", str(audio), "--threads",
            str(min(8, os.cpu_count() or 4)), "--request-option", f"top_k={HEARD}"]  # fmt: skip


def hears(tongue: str) -> str:
    """(64.11) The part that hears the words of this language; '' - none does. Of a language not known ('' too) - the
    one of many: it tells the language itself."""
    if tongue == "ru":
        return "words"
    return "words_all" if tongue in ("", *MODELS[first_of("words_all")]["languages"]) else ""


def words_args(models: Path, *, audio: Path, tongue: str = "ru") -> list[str]:
    """(64.10) What words are heard in a line read (a WAV) - on the processor, as the listener (`listen_args`). (64.11)
    `tongue` - its language: the recogniser of many is told it."""
    part = hears(tongue) or "words_all"
    told = tongues.called(HEARD_AS.get(tongue, tongue))
    named = ["--request-option", f"language={told}"] if part == "words_all" and tongue else []
    return ["--task", "asr", *_model(models, first_of(part), "cpu"), "--audio", str(audio), *named, "--threads",
            str(min(8, os.cpu_count() or 4))]  # fmt: skip


def remove(path: Path) -> None:
    """A model's file gone, and what a download left of it."""
    for each in (path, *path.parent.glob(path.name + ".*")):
        with contextlib.suppress(OSError):
            each.unlink()
    with contextlib.suppress(OSError):
        shutil.rmtree(path.parent) if not any(path.parent.iterdir()) else None
