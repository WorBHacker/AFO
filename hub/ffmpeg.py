"""ffmpeg for a video's MP4 (stage 29.8в, D55): the engine gives an animated WebP - the window plays it, and so do
browsers and Telegram - and «Сохранить как…» also offers MP4 (H.264), which any player and messenger opens. ffmpeg is
fetched the first time an MP4 is asked for, as ripgrep is (hub/ripgrep.py): BtbN's Windows build, pinned by its
name to the 9.1 branch (its Animated WebP demuxer reads the engine's video - 9.0's, checked on 2026-11-07; M3.2:
BtbN took the 9.0 branch away on 2026-12-04), the sha256 GitHub gives checked, only the program, its libraries and
its licence kept (<app>/tools/ffmpeg). A Mac (M3.2): BtbN builds none - Martin Riedl's static arm64 build of 9.1,
its address, size and sha256 pinned here (GitHub is not asked), the program alone. It is a separate program AFO
runs, never linked: its GPL build (with x264) is the user's download, as llama.cpp is.

For the director's film (50.3) the same ffmpeg takes a clip's last frame (the next scene goes on from it), the
frames asked for by number, and joins scenes into one MP4 - cut to cut or with a cross-fade.

For «Улучшить ролик» (54.3) it takes a video apart into frames for the programs (hub/enhance.py), finds where a new
shot begins - the frames between are not made across it - and puts the frames back together, the sound with them.
"""

from __future__ import annotations

import contextlib
import itertools
import math
import os
import re
import shutil
import stat
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any

import httpx

from common import tongues
from common.i18n import N_, tr
from common.paths import app_home

from . import engines, hf, winjob
from .engines import EngineError

REPO = "BtbN/FFmpeg-Builds"
TAG = "latest"  # BtbN's builds of each branch, renewed daily; the asset's name pins the branch
ASSET = "ffmpeg-n9.1-latest-win64-gpl-shared-9.1.zip"
VERSION = "9.1"
MAC = sys.platform == "darwin"
PROGRAM = "ffmpeg" if MAC else "ffmpeg.exe"  # this system's
# a Mac's (M3.2): pinned whole - a static build, nothing beside it to load; checked on 2026-12-05
MAC_BUILD = {"version": "9.1", "program": "ffmpeg", "asset": {
    "name": "ffmpeg.zip", "url": "https://ffmpeg.martin-riedl.de/download/macos/arm64/1795207104_9.1/ffmpeg.zip",
    "size": 28_623_086, "sha256": "1f66e9a690a7f1c9e60b012379f8869c11818d1797f45b21dbb2f2564ba61ae1"}}  # fmt: skip
CONVERT_TIMEOUT_S = 600.0
JOIN_TIMEOUT_S = 1800.0  # a film of a minute at 1216x704, every frame a key frame
# H.264 in yuv420p - any player and messenger - the index at the front, no sound; each frame a key frame (48.12.8)
# the sound a clip has (52.2: the engine's PCM) goes into AAC; a clip without - no sound track, as before
H264 = ("-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "1", "-movflags", "+faststart", "-c:a", "aac", "-b:a", "192k",
        "-f", "mp4")  # fmt: skip
PNG = ("-c:v", "png", "-f", "image2")  # one picture, whatever the file is called while it is written
JPEG = ("-frames:v", "1", "-update", "1", "-c:v", "mjpeg", "-pix_fmt", "yuvj420p", "-q:v", "3", "-f", "image2")
# (63.4а) a clip's frames as an animated WebP, each kept, played over and over, no sound: a chat's picture of a video
WEBP = ("-an", "-fps_mode", "passthrough", "-c:v", "libwebp", "-q:v", "80", "-loop", "0", "-f", "webp")
SOUND = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"  # every scene's sound alike, to be joined
STILL_SIDE = 64  # the frames compared to tell a clip that does not move


def home() -> Path:
    """Where the hub puts what it fetches: <app>/tools."""
    return app_home() / "tools"


def pick(release: dict[str, Any]) -> dict[str, Any] | None:
    """The pinned Windows build of the release: {version, program, asset}; None when it is not there."""
    asset = next((a for a in engines._assets(release) if a["name"] == ASSET), None)  # (ВО93) of their shape
    return {"version": VERSION, "program": "ffmpeg.exe", "asset": engines._asset(asset)} if asset else None


async def latest(http: httpx.AsyncClient, *, mac: bool = MAC) -> dict[str, Any]:
    """The pinned build as GitHub has it now, its sha256 known; a Mac's - pinned here, nothing asked (M3.2)."""
    if mac:
        return {**MAC_BUILD, "asset": dict(MAC_BUILD["asset"])}
    found = pick(await engines.github(http, REPO, f"releases/tags/{TAG}"))
    if found is None:
        raise EngineError(tr("в выпуске {repo} нет сборки {asset}", repo=REPO, asset=ASSET))
    if not found["asset"]["sha256"]:
        raise EngineError(tr("у сборки ffmpeg нет sha256 — непроверенное не ставлю"))
    return found


def find(into: Path, program: str = PROGRAM) -> Path | None:
    found = into / "ffmpeg" / program
    return found if found.is_file() else None


def install(found: dict[str, Any], into: Path, cancel: threading.Event) -> Path:
    """The build downloaded (sha256 checked) and its program (ffmpeg.exe; a Mac's ffmpeg, its bit to run set) with
    its libraries and licence, those it has, put into `into`/ffmpeg (blocking)."""
    asset, name = found["asset"], found.get("program") or "ffmpeg.exe"
    downloads = into / "downloads"
    downloads.mkdir(parents=True, exist_ok=True)
    archive = downloads / asset["name"]
    hf.download(asset["url"], archive, size=asset["size"], sha256=asset["sha256"], token=None, report=lambda _n: None,
                cancel=cancel)  # fmt: skip
    folder = into / "ffmpeg"
    with tempfile.TemporaryDirectory(dir=downloads) as unpacked:
        engines.unpack(archive, Path(unpacked))
        program = next(iter(sorted((p for p in Path(unpacked).rglob(name) if p.is_file()),
                                   key=lambda p: len(p.parts))), None)  # fmt: skip
        if program is None:
            raise EngineError(tr("в {archive} нет {program}", archive=asset["name"], program=name))
        folder.mkdir(parents=True, exist_ok=True)
        for library in program.parent.glob("*.dll"):
            shutil.copy2(library, folder / library.name)
        licence = next(iter(sorted(Path(unpacked).rglob("LICENSE.txt"), key=lambda p: len(p.parts))), None)
        if licence is not None:
            shutil.copy2(licence, folder / "LICENSE.txt")
        if os.name != "nt":  # a zip need not keep the bit to run (M3.2)
            program.chmod(program.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        shutil.copy2(program, folder / name)  # last: the program there means the rest is too
    archive.unlink(missing_ok=True)
    return folder / name


class Stopped(EngineError):
    """ffmpeg was stopped by its work's «Стоп»: the piece is not made."""


POLL_S = 0.1  # how often a stop is looked at while ffmpeg works


def _did(command: list[str], *, timeout: float, cancel: threading.Event | None = None,
         cwd: Path | None = None) -> subprocess.CompletedProcess[bytes]:  # fmt: skip
    """The program run to its end (blocking), what it wrote and said kept - as `subprocess.run` gives it: OSError -
    not started; TimeoutExpired - not ended in `timeout`, killed. (The Studio's audit) `cancel` - the work's «Стоп»
    (Б6, Б9): set, ffmpeg is killed and `Stopped` is raised - nothing looked at a stop while ffmpeg worked, a
    film's «Стоп» and ✕ of «Улучшить» waited for its end, up to half an hour. And it runs in a job of Windows that
    is closed with the hub (Б10): ffmpeg outlived a hub that died, writing into data/media and holding its
    files. (63.2з) `cwd` - the folder it runs in: a filter's own file is named from there, by its name alone."""
    if cancel is not None and cancel.is_set():
        raise Stopped(tr("остановлено"))
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    began = time.monotonic()
    with winjob.Job(None) as job:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags,
                                   cwd=None if cwd is None else str(cwd))  # fmt: skip
        try:
            if sys.platform == "win32":
                with contextlib.suppress(OSError):  # ended already: nothing to take into the job
                    job.add(process)
            while True:
                try:  # asked again after its time is out, it goes on reading: nothing ffmpeg said is lost
                    out, said = process.communicate(timeout=POLL_S)
                    return subprocess.CompletedProcess(command, process.returncode, out, said)
                except subprocess.TimeoutExpired:
                    if cancel is not None and cancel.is_set():
                        raise Stopped(tr("остановлено")) from None
                    if time.monotonic() - began > timeout:
                        raise subprocess.TimeoutExpired(command, timeout) from None
        finally:
            if process.poll() is None:
                process.kill()
                with contextlib.suppress(subprocess.TimeoutExpired):
                    process.communicate(timeout=30)  # ended, its pipes closed: its half-made file can be removed


def _run(program: Path, args: list[str], failed: str, *, made: Path | None = None,
         timeout: float = CONVERT_TIMEOUT_S, cancel: threading.Event | None = None,
         cwd: Path | None = None) -> None:  # fmt: skip
    """ffmpeg with these arguments (blocking). `failed` - the words when it does not do it, with {said}: what ffmpeg
    said; `made` - the file it must leave; `cancel` - the work's «Стоп» (`_did`: `Stopped`); `cwd` - as `_did`'s."""
    command = [str(program), "-hide_banner", "-loglevel", "error", "-y", *args]
    try:
        done = _did(command, timeout=timeout, cancel=cancel, cwd=cwd)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise EngineError(tr("ffmpeg не запустился: {error}", error=exc)) from exc
    if done.returncode != 0 or (made is not None and not made.is_file()):
        said = " ".join((done.stderr or b"").decode("utf-8", "replace").split())[-300:]
        raise EngineError(tr(failed, said=said or done.returncode))


def _written(program: Path, args: list[str], target: Path, failed: str, *,
             timeout: float = CONVERT_TIMEOUT_S, cancel: threading.Event | None = None,
             cwd: Path | None = None) -> None:  # fmt: skip
    """One file made by ffmpeg: written beside under another name, then put in place - a player that has the old
    one open, or a reader that comes meanwhile, never sees a half of it; nothing is left when it fails."""
    part = target.with_name(target.name + ".part")
    try:
        _run(program, [*args, str(part)], failed, made=part, timeout=timeout, cancel=cancel, cwd=cwd)
        part.replace(target)
    except (EngineError, OSError) as exc:
        part.unlink(missing_ok=True)
        if isinstance(exc, EngineError):
            raise
        raise EngineError(tr(failed, said=exc)) from exc


def to_mp4(program: Path, source: Path, target: Path) -> None:
    """A video into MP4 (blocking): H.264 in yuv420p - any player and messenger - the index at the front, its sound,
    when it has one (52.2), in AAC; written beside under another name, then put in place. Each frame a key frame
    (48.12.8): the window's player goes to a frame by decoding it alone, not the clip's frames from the first
    (x264's one key frame in 250) - three times the size, a 3 s clip at 960×960 2.3 MB."""
    _written(program, ["-i", str(source), *H264], target, N_("ffmpeg не перевёл видео в MP4: {said}"))


def to_webp(program: Path, source: Path, target: Path) -> None:
    """A clip's frames as an animated WebP, silent (63.4а, blocking): what a chat keeps of a video filmed with sound -
    a message's picture, as a silent video's WebP from the engine is; the sound is its MP4's."""
    _written(program, ["-i", str(source), *WEBP], target, N_("ffmpeg не перевёл видео в WebP: {said}"))


def heard(program: Path, source: Path, *, cancel: threading.Event | None = None) -> bool:
    """Whether a clip has sound (52.2, blocking): what ffmpeg says of its streams. One it cannot read has none.
    («Мелочи» С8) `cancel` - the work's «Стоп» (`_did`: `Stopped`); in Windows' job as the long pieces are."""
    try:
        done = _did([str(program), "-hide_banner", "-i", str(source)], timeout=CONVERT_TIMEOUT_S, cancel=cancel)
    except OSError, subprocess.TimeoutExpired:
        return False
    return re.search(r"Stream #\d+:\d+.*: Audio:", (done.stderr or b"").decode("utf-8", "replace")) is not None


def poster(program: Path, source: Path, target: Path) -> None:
    """A clip's first frame as a JPEG (52.2, blocking): what the window shows of a clip it cannot read as a picture -
    the engine's WebM - in its lists and until its MP4 plays."""
    _written(program, ["-i", str(source), *JPEG], target, N_("ffmpeg не взял первый кадр: {said}"))


def still(program: Path, source: Path, frames: int) -> bool:
    """Whether a clip of `frames` frames shows one picture all along (52.2, blocking): its first, middle and last
    frame, small, are the same to a byte - the engine lays each frame by itself, the same picture the same way. A
    WebP folds such frames into one (`visual.moving`); a WebM keeps each."""
    with tempfile.TemporaryDirectory() as folder:
        shown = frames_at(program, source, Path(folder), [0, frames // 2, frames - 1], small=STILL_SIDE)
        return len({f.read_bytes() for f in shown}) == 1


def last_frame(program: Path, source: Path, target: Path) -> None:
    """A clip's last frame as a PNG (50.3, blocking): the director's next scene goes on from it. Every frame is
    written over the one before - the last stays; the engine's WebP says nothing of its length, and to seek its end
    ffmpeg would have to know it."""
    _written(program, ["-i", str(source), "-fps_mode", "passthrough", "-update", "1", *PNG], target,
             N_("ffmpeg не взял последний кадр: {said}"))  # fmt: skip


def cropped(program: Path, picture: bytes, width: int, height: int) -> bytes:
    """(64.0, blocking) A picture without what a `width` x `height` video has no room for, as a PNG: the engine crops
    a photo to the video's proportions, evenly from both sides - this is what is left of it."""
    with tempfile.TemporaryDirectory() as folder:
        source, target = Path(folder) / "whole.png", Path(folder) / "cropped.png"
        source.write_bytes(picture)
        crop = f"crop='min(iw,ih*{width}/{height})':'min(ih,iw*{height}/{width})'"
        _written(program, ["-i", str(source), "-vf", crop, "-frames:v", "1", "-update", "1", *PNG], target,
                 N_("ffmpeg не обрезал картинку: {said}"))  # fmt: skip
        return target.read_bytes()


def frames_at(program: Path, source: Path, folder: Path, numbers: list[int], *, small: int = 0) -> list[Path]:
    """The clip's frames with these numbers (from 0) as PNGs in `folder` - 1.png, 2.png... in the clip's order (50.3,
    blocking): a look at a scene - its beginning, middle and end. `small` (51.2) - for a model's look: the longer
    side `small` points at most, JPEGs (1.jpg...) - a tenth of a PNG's bytes on the way to the model."""
    wanted = sorted(set(numbers))
    picked = "+".join(f"eq(n\\,{n})" for n in wanted)
    words = N_("ffmpeg не взял кадры видео: {said}")
    chain, kind, coded = f"select='{picked}'", "png", []
    if small:
        wide = f"if(gt(iw\\,ih)\\,min(iw\\,{small})\\,-2)"
        high = f"if(gt(iw\\,ih)\\,-2\\,min(ih\\,{small}))"
        chain += f",scale='{wide}':'{high}'"
        kind, coded = "jpg", ["-pix_fmt", "yuvj420p", "-q:v", "4"]
    _run(program, ["-i", str(source), "-vf", chain, "-fps_mode", "passthrough", *coded,
                   str(folder / f"%d.{kind}")], words)  # fmt: skip
    found = [folder / f"{k}.{kind}" for k in range(1, len(wanted) + 1)]
    if not all(f.is_file() for f in found):
        raise EngineError(tr(words, said=tr("в видео меньше кадров, чем спрошено")))
    return found


CUT_SCORE = 10.0  # (54.1) scdet's score of a hard cut between two clips - 38; the rest of a film's frames 3.3 at most
FRAME_NAME = "%06d.png"  # (54.3) a video's frames in a folder: 000001.png, 000002.png...


def frames_out(program: Path, source: Path, folder: Path, cancel: threading.Event | None = None) -> int:
    """All of a video's frames as PNGs in `folder`, by FRAME_NAME (54.3, blocking): what «Улучшить ролик» gives its
    programs; how many."""
    folder.mkdir(parents=True, exist_ok=True)
    _run(program, ["-i", str(source), "-fps_mode", "passthrough", str(folder / FRAME_NAME)],
         N_("ffmpeg не разобрал видео на кадры: {said}"), timeout=JOIN_TIMEOUT_S, cancel=cancel)  # fmt: skip
    count = sum(1 for _ in folder.glob("*.png"))
    if not count:
        raise EngineError(tr("ffmpeg не разобрал видео на кадры: {said}", said=tr("кадров нет")))
    return count


def frame_count(program: Path, source: Path) -> int:
    """How many frames a video has (56, blocking): its picture copied to nowhere - nothing decoded - and the last
    count ffmpeg tells. An MP4's frame is one packet each: what `frames_out` would write."""
    command = [str(program), "-hide_banner", "-i", str(source), "-map", "0:v:0", "-c", "copy", "-f", "null", "-"]
    try:
        done = _did(command, timeout=JOIN_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise EngineError(tr("ffmpeg не запустился: {error}", error=exc)) from exc
    said = (done.stderr or b"").decode("utf-8", "replace")
    counted = re.findall(r"frame=\s*(\d+)", said)
    if done.returncode != 0 or not counted or not int(counted[-1]):
        raise EngineError(tr("ffmpeg не сосчитал кадры видео: {said}", said=" ".join(said.split())[-300:] or
                             done.returncode))  # fmt: skip
    return int(counted[-1])


def cuts(program: Path, source: Path, cancel: threading.Event | None = None) -> list[int]:
    """Where a new shot begins in a video - its frames' numbers, from 0 (54.3, blocking): ffmpeg's scene detector,
    a score past CUT_SCORE. A film's scenes that go on from the last frame of the one before have none (54.1)."""
    command = [str(program), "-hide_banner", "-i", str(source), "-an", "-vf",
               f"scdet=threshold={CUT_SCORE:g},metadata=print:file=-", "-f", "null", "-"]  # fmt: skip
    try:
        done = _did(command, timeout=JOIN_TIMEOUT_S, cancel=cancel)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise EngineError(tr("ffmpeg не запустился: {error}", error=exc)) from exc
    if done.returncode != 0:
        said = " ".join((done.stderr or b"").decode("utf-8", "replace").split())[-300:]
        raise EngineError(tr("ffmpeg не нашёл стыки сцен: {said}", said=said or done.returncode))
    found, frame = [], -1
    for line in (done.stdout or b"").decode("utf-8", "replace").splitlines():
        if line.startswith("frame:"):
            frame = int(line.split()[0].removeprefix("frame:"))
        elif line.startswith("lavfi.scd.time=") and frame > 0:
            found.append(frame)
    return found


def scaled_frames(program: Path, folder: Path, target: Path, *, width: int, height: int, start: int,
                  cancel: threading.Event | None = None) -> None:  # fmt: skip
    """The PNG frames of `folder` (FRAME_NAME, from 1) brought to `width` × `height` into `target`, numbered from
    `start` (54.4, blocking): Real-ESRGAN's four times to twice, a piece at a time - its frames are not kept."""
    _run(program, ["-i", str(folder / FRAME_NAME), "-vf", f"scale={width}:{height}:flags=lanczos", "-start_number",
                   str(start), str(target / FRAME_NAME)], N_("ffmpeg не уменьшил кадры: {said}"),
         timeout=JOIN_TIMEOUT_S, cancel=cancel)  # fmt: skip


def from_frames(program: Path, folder: Path, target: Path, *, fps: int, sound: Path | None = None,
                slower: int = 1, cancel: threading.Event | None = None) -> None:  # fmt: skip
    """A video of the PNG frames in `folder` (FRAME_NAME) at `fps` (54.3, blocking): H.264 as `to_mp4` makes it,
    with the sound of `sound` - another video - when it has one, cut to the picture's length. (63.3а) `slower` - the
    picture is that video slowed two or four times: its sound is stretched as many times, its pitch kept (atempo
    halves the tempo at a step: a voice stays a voice, not a growl)."""
    args = ["-framerate", str(fps), "-i", str(folder / FRAME_NAME)]
    if sound is not None:
        args += ["-i", str(sound), "-map", "0:v", "-map", "1:a?", "-shortest"]
        if slower > 1:
            args += ["-filter:a", ",".join(["atempo=0.5"] * (slower.bit_length() - 1))]
    _written(program, [*args, *H264], target, N_("ffmpeg не собрал видео из кадров: {said}"),
             timeout=JOIN_TIMEOUT_S, cancel=cancel)  # fmt: skip


def voice_track(program: Path, source: Path, target: Path, *, seconds: float, rate: int, channels: int,
                at: float = 0.0, cancel: threading.Event | None = None) -> None:  # fmt: skip
    """(57, blocking) The sound of `source` - a video's or a sound file's - as a WAV of `rate` Hz and `channels`,
    exactly `seconds` long: padded with silence, or cut. «Губы под голос» hears the voice at 16 kHz, one channel; a
    person's file becomes the new video's sound at 48 kHz, two. (57.4) `at` - the sound begins so many seconds in,
    silence before it: a film's line where it is said in its scene."""
    late = f"adelay=delays={round(at * 1000)}:all=1," if at > 0 else ""
    _written(program, ["-i", str(source), "-vn", "-af", f"{late}apad,atrim=duration={seconds:.4f}", "-ac",
                       str(channels), "-ar", str(rate), "-c:a", "pcm_s16le", "-f", "wav"], target,
             N_("ffmpeg не взял голос: {said}"), cancel=cancel)  # fmt: skip


def paced(program: Path, source: Path, target: Path, tempo: float, pause: float = 0.0) -> None:
    """(63.2в, blocking) A voice's line at another pace: `tempo` times as fast - shorter or longer by as much, its
    pitch as it was (`atempo`; a speed changed by the sample rate would make another voice of it). A WAV as the
    source is: its rate, its channels. (64.11б) `pause` - the silence between its words is this long at most."""
    short = f"silenceremove=stop_periods=-1:stop_duration={pause}:stop_threshold=-45dB," if pause else ""
    _written(program, ["-i", str(source), "-vn", "-af", f"{short}atempo={tempo:.3f}", "-c:a", "pcm_s16le",
                       "-f", "wav"], target, N_("ffmpeg не изменил темп диктора: {said}"))  # fmt: skip


CAPTION_CHARS = 28  # (63.2з) a subtitle at most: a row of a wide frame, two of a tall one; a wide sign is two (64.11)
CAPTION_FONT = "Arial"  # in Windows and macOS; where there is none, libass takes the nearest it finds
CAPTION_SIZE = (0.065, 8)  # its letters' height: this share of the frame's shorter side, and no smaller than this


def _wide(words: str) -> int:
    """(64.11) How many letters wide words are drawn: a Chinese, Japanese or Korean sign is as two Latin ones, a mark
    over or under a letter is none."""
    return sum(0 if unicodedata.category(ch)[0] == "M" else 2 if unicodedata.east_asian_width(ch) in "WF" else 1
               for ch in words)  # fmt: skip


def _cut(word: str) -> list[str]:
    """(64.11) A word as it goes into subtitles: whole - or, of a language written without spaces (Chinese, Japanese,
    Thai), where the whole line is one word, in pieces of CAPTION_CHARS at most: after its stops and commas, what is
    longer between two of them - evenly; no figure cut in two, no piece beginning with a stop or with a mark."""
    if _wide(word) <= CAPTION_CHARS:
        return [word]
    signs: list[str] = []  # what is not cut: a run of figures or Latin letters, a letter with its marks and its stop
    for ch in word:
        goes_on = signs and ((ch.isascii() and signs[-1][-1].isascii()) or unicodedata.category(ch)[0] in "MP")
        if goes_on and _wide(signs[-1] + ch) <= CAPTION_CHARS:
            signs[-1] += ch
        else:
            signs.append(ch)
    clauses: list[list[str]] = [[]]
    for sign in signs:
        clauses[-1].append(sign)
        if unicodedata.category(sign[-1]) in ("Po", "Pe", "Pf"):
            clauses.append([])
    pieces = [""]
    for clause in clauses:
        wide = _wide("".join(clause))
        if _wide(pieces[-1]) + wide <= CAPTION_CHARS:
            pieces[-1] += "".join(clause)
            continue
        most = wide / math.ceil(wide / CAPTION_CHARS)  # of a clause that is longer by itself: as many even pieces
        pieces.append("")
        for sign in clause:
            here = _wide(pieces[-1])
            if here and (here + _wide(sign) / 2 > most or here + _wide(sign) > CAPTION_CHARS):
                pieces.append("")
            pieces[-1] += sign
    return [piece for piece in pieces if piece]


def captions(lines: list[tuple[float, float, str]], seconds: float) -> list[tuple[float, float, str]]:
    """(63.2з) The subtitles of a film's narrator: (begins, ends, words), in the film's seconds. `lines` - each
    line as it is said: when it begins, how long its reading is, its text. A line is cut into phrases of
    CAPTION_CHARS at most, at its words; each stands for its share of the line's time, by its letters - the voice
    reads evenly enough for a phrase to come with its words (53.1: 12-14 letters a second), and what times each word
    is another model the film's parts do not have. Nothing stands past the film's end (`seconds`)."""
    found: list[tuple[float, float, str]] = []
    for begins, long, text in lines:
        rows: list[str] = []
        for word in text.split():
            first, *rest = _cut(word)
            if rows and _wide(rows[-1]) + 1 + _wide(first) <= CAPTION_CHARS:
                rows[-1] += " " + first
            else:
                rows.append(first)
            rows.extend(rest)
        letters, at = sum(_wide(row) for row in rows) or 1, begins
        for row in rows:
            ends = at + long * _wide(row) / letters
            if at < seconds - 0.05:
                found.append((round(at, 3), round(min(ends, seconds), 3), row))
            at = ends
    return found


def _ass_time(seconds: float) -> str:
    """A time as a subtitle file says it: H:MM:SS.cc."""
    cs = max(0, round(seconds * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _ass(cues: list[tuple[float, float, str]], width: int, height: int) -> str:
    """The subtitles as a file libass draws (ASS): white letters with a dark edge, at the bottom in the middle, their
    size by the frame's - a phrase longer than the frame is wide goes into two rows by itself."""
    size = max(CAPTION_SIZE[1], round(min(width, height) * CAPTION_SIZE[0]))
    edge = max(1.0, size / 13)
    # (64.11) Arabic and Hebrew go from right to left: -1 - libass tells it by the letters, else their full stop stood
    # at the line's beginning
    way = -1 if tongues.of(" ".join(words for *_at, words in cues)) & {"ar", "he"} else 1
    head = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {width}\nPlayResY: {height}\nWrapStyle: 0\n"
            "ScaledBorderAndShadow: yes\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, "
            "SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, "
            "Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Line,{CAPTION_FONT},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,"
            f"{edge:.1f},{edge / 3:.1f},2,{round(width * 0.05)},{round(width * 0.05)},{round(height * 0.07)},{way}\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")  # fmt: skip
    plain = str.maketrans({"{": "(", "}": ")", "\\": "/", "\n": " ", "\r": " "})  # what the file reads as its own
    rows = [f"Dialogue: 0,{_ass_time(begins)},{_ass_time(ends)},Line,,0,0,0,,{words.translate(plain)}"
            for begins, ends, words in cues]  # fmt: skip
    return head + "\n".join(rows) + "\n"


def size_of(program: Path, source: Path, *, cancel: threading.Event | None = None) -> tuple[int, int] | None:
    """(63.2з, blocking) A video's width and height as ffmpeg says them; None - it cannot tell."""
    try:
        done = _did([str(program), "-hide_banner", "-i", str(source)], timeout=CONVERT_TIMEOUT_S, cancel=cancel)
    except OSError, subprocess.TimeoutExpired:
        return None
    found = re.search(r"Stream #\d+:\d+.*: Video: .*?\b(\d{2,5})x(\d{2,5})\b",
                      (done.stderr or b"").decode("utf-8", "replace"))  # fmt: skip
    return (int(found[1]), int(found[2])) if found else None


def captioned(program: Path, source: Path, target: Path, cues: list[tuple[float, float, str]], *,
              cancel: threading.Event | None = None) -> None:  # fmt: skip
    """(63.2з, blocking) A film with its subtitles drawn into the picture (`cues`: `captions`) - any player and any
    messenger shows them, which a subtitle track beside the picture does not promise. The picture is coded anew, as
    `to_mp4` codes it; the sound is copied. The subtitles' file lies in a folder of its own and ffmpeg runs there:
    named by its whole path, the filter would read the drive's colon and the path's quotes as its own signs."""
    size = size_of(program, source, cancel=cancel)
    if size is None:
        raise EngineError(tr("ffmpeg не наложил субтитры: {said}", said=tr("размер кадра не прочитан")))
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "subs.ass").write_text(_ass(cues, *size), encoding="utf-8")
        _written(program, ["-i", str(source), "-vf", "ass=subs.ass", "-map", "0:v", "-map", "0:a?", "-c:v",
                           "libx264", "-pix_fmt", "yuv420p", "-g", "1", "-c:a", "copy", "-movflags", "+faststart",
                           "-f", "mp4"], target, N_("ffmpeg не наложил субтитры: {said}"), timeout=JOIN_TIMEOUT_S,
                 cancel=cancel, cwd=Path(folder))  # fmt: skip


def seconds_long(program: Path, source: Path, *, cancel: threading.Event | None = None) -> float | None:
    """(57, blocking) How long a video or a sound is, in seconds, as ffmpeg says it; None - it cannot tell. (С8)
    `cancel` - the work's «Стоп»."""
    try:
        done = _did([str(program), "-hide_banner", "-i", str(source)], timeout=CONVERT_TIMEOUT_S, cancel=cancel)
    except OSError, subprocess.TimeoutExpired:
        return None
    found = re.search(r"Duration: (\d+):(\d\d):(\d\d(?:\.\d+)?)", (done.stderr or b"").decode("utf-8", "replace"))
    return int(found[1]) * 3600 + int(found[2]) * 60 + float(found[3]) if found else None


# (63.1л) a clip's first frame is the picture before it once more when it lies this much nearer to that picture than
# the clip's next frames lie to each other (the stand's films of 2026-11: 0.29-0.47 at the joints of a «продолжение»,
# 0.9 and more where the scene began with a picture of its own)
REPEAT = 0.6
REPEAT_FRAMES = 4  # of the clip looked at: its first and the three after it
REPEAT_SIDE = 160  # both pictures made this small for the measure
STILL_DIFFERENCE = 0.05  # frames that differ by less are one picture: a clip that stands still has no repeat to mend
REPEAT_TIMEOUT_S = 60.0  # a look at four small frames


def repeats(program: Path, before: Path, clip: Path, *, cancel: threading.Event | None = None) -> bool:
    """Whether a clip begins with the picture `before` once more (63.1л, blocking). A scene that goes on from the
    last frame of the scene before is given that frame and begins with it: joined cut to cut, the picture stood
    for two frames at the joint (DirectorIssues, problem 7). Measured, not taken on trust - a model may move at
    once: how far the clip's first frame lies from `before` against how far its next frames lie from each other
    (the mean difference of the brightness, the pictures made small); under REPEAT of that - the same picture.
    False too when ffmpeg did not say: the clip is joined whole, as it always was."""
    small = f"scale={REPEAT_SIDE}:{REPEAT_SIDE}:flags=bilinear,format=yuv420p,setsar=1"
    graph = (f"[0:v]{small},settb=AVTB,setpts=0[b];"
             f"[1:v]trim=end_frame={REPEAT_FRAMES},{small},settb=AVTB,setpts=(N+1)/(25*TB)[c];"
             "[b][c]concat=n=2:v=1:a=0,tblend=all_mode=difference,signalstats,"
             "metadata=print:key=lavfi.signalstats.YAVG:file=-")  # fmt: skip
    command = [str(program), "-hide_banner", "-i", str(before), "-i", str(clip), "-an", "-filter_complex", graph,
               "-f", "null", "-"]  # fmt: skip
    try:
        done = _did(command, timeout=REPEAT_TIMEOUT_S, cancel=cancel)
    except OSError, subprocess.TimeoutExpired:
        return False
    if done.returncode != 0:
        return False
    marks = []
    for line in (done.stdout or b"").decode("utf-8", "replace").splitlines():
        if line.startswith("lavfi.signalstats.YAVG="):
            with contextlib.suppress(ValueError):
                marks.append(float(line.partition("=")[2]))
    if len(marks) < 2:
        return False
    first, moving = marks[0], sorted(marks[1:])
    usual = moving[len(moving) // 2]
    return usual > STILL_DIFFERENCE and first < REPEAT * usual


def join(program: Path, clips: list[tuple[Path, float]], target: Path, *, fps: int, fade_s: float = 0.0,
         skip: frozenset[int] = frozenset(), cancel: threading.Event | None = None) -> None:  # fmt: skip
    """Scenes into one MP4 (50.3, blocking): `clips` - each with its length in seconds (frames / fps: the engine's
    WebP does not say it). Cut to cut - every frame of each, once; with `fade_s` - a cross-fade of that length at
    each joint, the film shorter by the fades. Each scene's frames are stamped anew, one every 1/fps: a WebP keeps
    whole milliseconds, 42 for a frame of 24 a second, and a frame would be doubled every three seconds. With sound
    in any of them (52.2) the film has sound: each scene's own, as long as the scene - a shorter one padded, a
    silent scene's stretch silence - and cross-faded where the picture is. (63.1л) `skip` - the clips, by their
    place, whose first frame is the last frame of the clip before once more (`repeats`): joined without it, that
    frame's worth of their sound too; their length in `clips` is counted so already."""
    if not clips:
        raise EngineError(tr("нечего склеивать: в фильме нет снятых сцен"))
    if fade_s > 0 and any(seconds <= fade_s * (1 if n in (0, len(clips) - 1) else 2) for n, (_c, seconds)
                          in enumerate(clips)) and len(clips) > 1:  # fmt: skip
        raise EngineError(tr("сцена короче перехода: уберите переход или сделайте сцену длиннее"))
    sounds = [heard(program, clip, cancel=cancel) for clip, _seconds in clips]
    loud = any(sounds)
    args, graph = [], []
    for n, (clip, seconds) in enumerate(clips):
        args += ["-i", str(clip)]
        # (63.1л) without the frame that repeats the one before - and without that frame's worth of sound
        past, heard_past = ("trim=start_frame=1,", f"atrim=start={1 / fps:.6f},") if n in skip else ("", "")
        graph.append(f"[{n}:v]{past}setpts=N/({fps}*TB),fps={fps},format=yuv420p,setsar=1,settb=AVTB[v{n}]")
        if loud and sounds[n]:
            graph.append(f"[{n}:a]{heard_past}{SOUND},apad,atrim=duration={seconds:.4f},asetpts=N/SR/TB[a{n}]")
        elif loud:
            graph.append(f"anullsrc=channel_layout=stereo:sample_rate=48000,atrim=duration={seconds:.4f},"
                         f"aformat=sample_fmts=fltp[a{n}]")  # fmt: skip
    if len(clips) == 1:
        out, sound = "v0", "a0"
    elif fade_s > 0:
        out, sound, at = "v0", "a0", 0.0
        for n in range(1, len(clips)):
            at += clips[n - 1][1] - fade_s  # where this joint's fade begins, in the film so far
            # a quarter of a frame before it (52.2): a time rounded up past its frame began the fade a frame late
            begins = max(0.0, at - 0.25 / fps)
            graph.append(f"[{out}][v{n}]xfade=transition=fade:duration={fade_s:.4f}:offset={begins:.6f}[x{n}]")
            out = f"x{n}"
            if loud:
                graph.append(f"[{sound}][a{n}]acrossfade=duration={fade_s:.4f}:curve1=tri:curve2=tri[y{n}]")
                sound = f"y{n}"
    else:
        streams = "".join(f"[v{n}]" + (f"[a{n}]" if loud else "") for n in range(len(clips)))
        graph.append(streams + f"concat=n={len(clips)}:v=1:a={int(loud)}[v]" + ("[a]" if loud else ""))
        out, sound = "v", "a"
    heard_too = ["-map", f"[{sound}]"] if loud else []
    _written(program, [*args, "-filter_complex", ";".join(graph), "-map", f"[{out}]", *heard_too, *H264], target,
             N_("ffmpeg не склеил сцены: {said}"), timeout=JOIN_TIMEOUT_S, cancel=cancel)  # fmt: skip


# (53.5) the film's added sound, each kind at a mean volume of its own, dB: the voice is heard over the rest
VOICE_DB, MUSIC_DB, EFFECT_DB = -18.0, -27.0, -23.0
GAIN_DB = 24.0  # the most a track is made louder or quieter to come to its level
# (53.7, the live film) a piece made by the engine of sound is cut below its kind's frequency before it is measured
# and mixed: what lies there is a rumble no ear and no ordinary loudspeaker gets - but it was most of the piece (a
# scene's «wind»: 90% of its energy below 60 Hz; music: 40% between 20 and 60), so the level was set by it and what
# is heard sank 20-30 dB under its place. The user's own music is left as it is.
VOICE_CUT = "highpass=f=90"
MUSIC_CUT = "highpass=f=80,highpass=f=80"  # twice: a steep cut - the bottom is loud
EFFECT_CUT = "highpass=f=100,highpass=f=100"
# What is not the voice goes down while the narrator speaks - once for a stretch of speech, by so many dB, slowly
# down and slowly up again; a pause shorter than BED_PAUSE_S between two lines is still that stretch. (53.8, the
# user's ear: «дождь как через шумоподавление») A compressor keyed by the voice did it before: 10-20 dB down at
# every word and up again in every pause between words - the film's rain jumped several times in five seconds.
BED_DOWN_DB = 6.0
BED_SLOPE_S = 0.4
BED_PAUSE_S = 1.5
MUSIC_FADES_S = (0.5, 1.5)  # music comes in and goes out
# (63.2ж) the sound of the surroundings under the whole film: quieter than a scene's own sound - it is the air of the
# place, not what happens in it; it comes in and goes out; a longer film than the piece has it go round, cross-faded
BED_DB = -26.0
BED_FADES_S = (0.5, 1.0)
BED_CROSS_S = 1.0
EFFECT_FADE_S = 0.15  # a scene's made sound comes in and goes out: no click at a cut


def _measured(program: Path, source: Path, cut: str = "", *,
              cancel: threading.Event | None = None) -> tuple[float | None, float | None]:  # fmt: skip
    """A file's sound as ffmpeg measures it (blocking): (its mean volume in dB - `cut`: after that filter -, its
    length in seconds); None - it has no sound, or cannot be read. (С8) `cancel` - the work's «Стоп»."""
    try:
        heard = f"{cut},volumedetect" if cut else "volumedetect"
        done = _did([str(program), "-hide_banner", "-i", str(source), "-vn", "-af", heard, "-f", "null", "-"],
                    timeout=CONVERT_TIMEOUT_S, cancel=cancel)  # fmt: skip
    except OSError, subprocess.TimeoutExpired:
        return None, None
    said = (done.stderr or b"").decode("utf-8", "replace")
    mean = re.search(r"mean_volume: (-?[\d.]+) dB", said)
    long = re.search(r"Duration: (\d+):(\d+):([\d.]+)", said)
    seconds = int(long.group(1)) * 3600 + int(long.group(2)) * 60 + float(long.group(3)) if long else None
    return (float(mean.group(1)), seconds) if mean else (None, None)


def loudness(program: Path, source: Path, cut: str = "", *, cancel: threading.Event | None = None) -> float | None:
    """The mean volume of a file's sound, dB (blocking) - `cut`: of what that filter leaves of it; None - it has
    none, or cannot be read. (С8) `cancel` - the work's «Стоп»."""
    return _measured(program, source, cut, cancel=cancel)[0]


# (53.12) where a sound's energy lies: what is left of it above each of these frequencies, Hz
BAND_CUTS = (100, 1000, 4000, 8000)
SILENCE_DB = -70.0  # a sound quieter than this is none
LOST_DB = -45.0  # (64.3) a made sound as quiet as this in the film, brought up by GAIN_DB already, is not heard there
# (64.10; DirectorIssues, problem 281) the crackle of a made sound: short bursts over every frequency at once, many a
# second, where the thing itself has none - poured water is made so by both models of sounds. Looked for above
# BURST_HZ by pieces of BURST_MS: a burst is so many times louder than what is around it (BURST_AROUND pieces), and no
# less than such a share of the sound's mean. Bursts fewer than BURSTS_S a second, or not in half of its tenths of a
# second, are its own - steps, a knock, a clink
BURST_HZ, BURST_MS, BURST_AROUND, BURST_TIMES, BURST_SHARE = 5000, 1, 41, 12.0, 0.15
BURSTS_S, BURSTS_SPREAD = 12.0, 0.5
# ...and how it is taken off (`smoothed`): above HELD_HZ[0] the sound's bands are held to HELD times their mean, then
# brought back to that mean, BACK_DB up at most: the bursts were most of a band, and with them went the sound's top
HELD_HZ, HELD, BACK_DB = (1500, 4000, 9000), 2.0, 12.0


def bands(program: Path, source: Path, *, at: float | None = None, seconds: float | None = None,
          cancel: threading.Event | None = None) -> dict[str, float] | None:  # fmt: skip
    """Where the energy of a file's sound lies (53.12, blocking): {level - its mean volume, dB; low - the share of
    its energy below 100 Hz, a rumble no ordinary loudspeaker gives; mid - of what is above 100 Hz, the share above
    1 kHz; top - the share above 4 kHz; air - above 8 kHz}. `at`, `seconds` - of that piece of it alone. None - no
    sound, silence, or it cannot be read. A sound as from a telephone has next to no `top` and no `air`; a hum has
    no `mid` either (53.10: the video model's «rain» - top 0.05, air 0.01, its «thunder» - mid 0.01; the rain the
    engine of sound makes - top 0.12-0.35, air 0.06-0.19). One run of ffmpeg: the sound split, each copy cut twice
    below its frequency - a steep slope - and measured. (С8) `cancel` - the work's «Стоп»."""
    piece = [] if at is None else ["-ss", f"{at:.3f}", "-t", f"{seconds or 0:.3f}"]
    copies = "".join(f"[i{k}]" for k in range(len(BAND_CUTS) + 1))
    graph = [f"[0:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=mono,asplit={len(BAND_CUTS) + 1}"
             f"{copies}", "[i0]volumedetect[o0]"]  # fmt: skip
    graph += [f"[i{k}]highpass=f={hz},highpass=f={hz},volumedetect[o{k}]" for k, hz in enumerate(BAND_CUTS, start=1)]
    outs = [arg for k in range(len(BAND_CUTS) + 1) for arg in ("-map", f"[o{k}]", "-f", "null", "-")]
    try:
        done = _did([str(program), "-hide_banner", *piece, "-i", str(source), "-vn", "-filter_complex",
                     ";".join(graph), *outs], timeout=CONVERT_TIMEOUT_S, cancel=cancel)  # fmt: skip
    except OSError, subprocess.TimeoutExpired:
        return None
    said = (done.stderr or b"").decode("utf-8", "replace")
    found = sorted((int(n), float(db)) for n, db in re.findall(
        r"Parsed_volumedetect_(\d+)[^\n]*mean_volume: (-?[\d.]+) dB", said))  # fmt: skip
    if len(found) != len(BAND_CUTS) + 1 or found[0][1] < SILENCE_DB:
        return None
    whole, heard, *above = (10 ** (db / 10) for _n, db in found)
    mid, top, air = (min(1.0, part / heard) if heard else 0.0 for part in above)
    return {"level": found[0][1], "low": max(0.0, 1 - heard / whole), "mid": mid, "top": top, "air": air}


def crackle(program: Path, source: Path, *, at: float | None = None, seconds: float | None = None) -> float:
    """(64.10, blocking) How much of a sound's top is crackle: the share of its energy above BURST_HZ that is short
    bursts, 0..1; 0.0 - they are few, or it cannot be read. `at`, `seconds` - of that piece of it alone. The stand
    (2026-12-13, 120 made sounds): poured water 0.44-0.90, a fire 0.54; rain, sea, steps, knocks, glass - 0."""
    piece = [] if at is None else ["-ss", f"{at:.3f}", "-t", f"{seconds or 0:.3f}"]
    top = f"highpass=f={BURST_HZ}"
    told = (f"aresample=48000,aformat=sample_fmts=fltp:channel_layouts=mono,{top},{top},"
            f"asetnsamples=n={48 * BURST_MS}:p=0,astats=metadata=1:reset=1:measure_perchannel=none:"
            "measure_overall=RMS_level,ametadata=mode=print:key=lavfi.astats.Overall.RMS_level:file=-")  # fmt: skip
    try:
        done = _did([str(program), "-hide_banner", "-loglevel", "error", *piece, "-i", str(source), "-vn", "-map",
                     "0:a:0", "-af", told, "-f", "null", "-"], timeout=CONVERT_TIMEOUT_S)  # fmt: skip
    except OSError, subprocess.TimeoutExpired:
        return 0.0
    levels = re.findall(r"RMS_level=(-?[\d.]+|-?inf|nan)", (done.stdout or b"").decode("utf-8", "replace"))
    power = [10 ** (float(db) / 10) if db[-1].isdigit() else 0.0 for db in levels]
    whole, half = sum(power), BURST_AROUND // 2
    if not whole or len(power) < 100:
        return 0.0
    least = BURST_SHARE * whole / len(power)
    loud = [p > least and p > BURST_TIMES * statistics.median(power[max(0, k - half) : k + half + 1])
            for k, p in enumerate(power)]  # fmt: skip
    begins = [k for k, hot in enumerate(loud) if hot and not (k and loud[k - 1])]
    long, tenth = len(power) * BURST_MS / 1000, 100 // BURST_MS
    if len(begins) < BURSTS_S * long or len({k // tenth for k in begins}) < BURSTS_SPREAD * len(power) / tenth:
        return 0.0
    return sum(p for p, hot in zip(power, loud, strict=True) if hot) / whole


def smoothed(program: Path, source: Path, target: Path) -> None:
    """(64.10, blocking) A made sound without its crackle: cut below EFFECT_CUT, split into bands, and each band above
    HELD_HZ[0] held to HELD times its own mean - a burst goes down to what is around it, the rest stays - and brought
    back as loud as it was; the whole - to EFFECT_DB. A WAV of 48 kHz mono. The stand (2026-12-13): of poured water's
    crackle of 0.76-0.90 there is left 0.10-0.30, its highs where they were, and the listener names it «Pour» more
    surely. ffmpeg's own `adeclick` took off half."""
    edges = [0, *HELD_HZ, 0]
    cuts = [",".join([*([f"highpass=f={low}"] if low else []), *([f"lowpass=f={high}"] if high else [])])
            for low, high in itertools.pairwise(edges)]  # fmt: skip
    ready = f"aresample=48000,aformat=sample_fmts=fltp:channel_layouts=mono,{EFFECT_CUT}"
    split = "".join(f"[i{k}]" for k in range(len(cuts)))
    graph = [f"[0:a:0]{ready},asplit={len(cuts)}{split}"]
    for k, cut in enumerate(cuts):
        mean = loudness(program, source, f"{ready},{cut}") if k else None
        if mean is not None and mean > -85:
            # the limiter takes a limit of 0.06 to 1: the band is brought up to its limit first, and down again after it
            up = 0.5 / (HELD * 10 ** (mean / 20))
            cut += f",volume={up:.4f},alimiter=limit=0.5:attack=0.5:release=8:level=0:latency=1,volume={1 / up:.8f}"
            left = loudness(program, source, f"{ready},{cut}")
            cut += f",volume={min(BACK_DB, max(0.0, mean - left)) if left is not None else 0:.1f}dB"
        graph.append(f"[i{k}]{cut}[o{k}]")
    joined = "".join(f"[o{k}]" for k in range(len(cuts)))
    graph.append(f"{joined}amix=inputs={len(cuts)}:normalize=0[out]")
    flat = target.with_name(target.stem + ".flat.wav")  # of floating numbers: a quiet sound loses nothing
    try:
        _written(program, ["-i", str(source), "-filter_complex", ";".join(graph), "-map", "[out]", "-c:a", "pcm_f32le",
                           "-f", "wav"], flat, N_("ffmpeg не взял звук клипа: {said}"))  # fmt: skip
        _written(program, ["-i", str(flat), "-af", _level(loudness(program, flat), EFFECT_DB), "-c:a", "pcm_s16le",
                           "-f", "wav"], target, N_("ffmpeg не взял звук клипа: {said}"))  # fmt: skip
    finally:
        flat.unlink(missing_ok=True)


def sound_of(program: Path, source: Path, target: Path) -> None:
    """A clip's sound alone, a WAV of 48 kHz mono (53.12, blocking): what the listener is given to hear."""
    _written(program, ["-i", str(source), "-vn", "-map", "0:a:0", "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le",
                       "-f", "wav"], target, N_("ffmpeg не взял звук клипа: {said}"))  # fmt: skip


def looped(program: Path, source: Path, target: Path, *, seconds: float,
           cancel: threading.Event | None = None) -> None:  # fmt: skip
    """(63.2ж, blocking) A sound as long as `seconds`, of a shorter piece that goes round: each round comes in over
    the end of the one before (BED_CROSS_S) - a noise cut and begun again clicks -, the last cut where the length is
    reached. A WAV as the piece is."""
    long = seconds_long(program, source, cancel=cancel)
    if not long or long <= BED_CROSS_S + 0.1:
        raise EngineError(tr("ffmpeg не продлил фон на весь ролик: {said}", said=tr("кусок слишком короткий")))
    rounds = max(1, math.ceil((seconds - BED_CROSS_S) / (long - BED_CROSS_S)))
    args, graph, last = [], [], "0:a"
    for n in range(rounds):
        args += ["-i", str(source)]
        if n:
            graph.append(f"[{last}][{n}:a]acrossfade=d={BED_CROSS_S}:c1=tri:c2=tri[x{n}]")
            last = f"x{n}"
    graph.append(f"[{last}]atrim=duration={seconds:.3f}[out]")
    _written(program, [*args, "-filter_complex", ";".join(graph), "-map", "[out]", "-c:a", "pcm_s16le", "-f", "wav"],
             target, N_("ffmpeg не продлил фон на весь ролик: {said}"), cancel=cancel)  # fmt: skip


def _level(now: float | None, wanted: float) -> str:
    """The filter that brings a track of this mean volume to the one wanted; one that is silence, or unread, is left
    as it is."""
    if now is None or now < -80:
        return "volume=1"
    return f"volume={max(-GAIN_DB, min(GAIN_DB, wanted - now)):.1f}dB"


def as_mixed(program: Path, source: Path, target: Path) -> None:
    """(64.3; DirectorIssues, problem 238; blocking) A made sound of a scene as the film has it (`dub`): cut below
    EFFECT_CUT, what is left of it brought to its level - a WAV for the listener. The model of sound lays a rumble under
    a quiet sound, 80-99 % of its energy below 100 Hz (the stand, 2026-12-13): the film never had it, and the listener,
    given the piece whole, heard a car or a heart where rain was to be heard - and a good take was thrown away."""
    level = _level(loudness(program, source, EFFECT_CUT), EFFECT_DB)
    _written(program, ["-i", str(source), "-vn", "-map", "0:a:0", "-af", f"{EFFECT_CUT},{level}", "-ac", "1",
                       "-ar", "48000", "-c:a", "pcm_s16le", "-f", "wav"], target,
             N_("ffmpeg не взял звук клипа: {said}"))  # fmt: skip


def _stretches(spoken: list[tuple[float, float]], seconds: float) -> list[tuple[float, float]]:
    """When the bed is down: each line's time with a slope's room before and after it, the lines a short pause
    apart as one stretch; inside the film."""
    found: list[tuple[float, float]] = []
    for begins, ends in sorted(spoken):
        begins, ends = max(0.0, begins - BED_SLOPE_S), min(seconds, ends + BED_SLOPE_S)
        if found and begins - found[-1][1] < BED_PAUSE_S:
            found[-1] = (found[-1][0], max(found[-1][1], ends))
        else:
            found.append((begins, ends))
    return found


def _lowered(spoken: list[tuple[float, float]], seconds: float) -> str:
    """The filter that takes the bed down under the narrator's stretches of speech: its volume by the film's time."""
    slopes = [f"clip(min((t-{a:.3f})/{BED_SLOPE_S},({b:.3f}-t)/{BED_SLOPE_S}),0,1)" for a, b in
              _stretches(spoken, seconds)]  # fmt: skip
    down = slopes[0]
    for slope in slopes[1:]:
        down = f"max({down},{slope})"
    return f"volume=volume='1-{1 - 10 ** (-BED_DOWN_DB / 20):.4f}*{down}':eval=frame"


def _silenced(stretches: list[tuple[float, float]]) -> str:
    """The filter that takes the film's own sound away in these stretches (the second each begins at, how long it
    is): down and up again in EFFECT_FADE_S - as the made sound that takes its place comes in and goes out."""
    if not stretches:
        return ""
    gone = [f"clip(min((t-{at:.3f})/{EFFECT_FADE_S},({at + long:.3f}-t)/{EFFECT_FADE_S}),0,1)"
            for at, long in stretches]  # fmt: skip
    down = gone[0]
    for one in gone[1:]:
        down = f"max({down},{one})"
    return f",volume=volume='1-{down}':eval=frame"


def dub(program: Path, source: Path, target: Path, *, seconds: float, lines: list[tuple[Path, float]] | None = None,
        music: Path | None = None, effects: list[tuple[Path, float, float]] | None = None,
        own_music: bool = False, mute: list[tuple[float, float]] | None = None, music_db: float = 0.0,
        effects_db: float = 0.0, ambience: Path | None = None,
        cancel: threading.Event | None = None) -> None:  # fmt: skip
    """The joined film with its added sound (53.5, blocking): the picture as it is - copied, not coded anew - and
    one sound track of `seconds`: the film's own sound (its scenes', when they have one), the scenes' made sounds
    (`effects`: file, the second it begins at, how long it is), music under the whole film (`music`: a shorter one
    goes round again; it comes in and fades out) and the narrator's lines, each at its second (`lines`; one that
    runs past the film's end is cut there). Each kind is brought to its own mean volume; while the narrator speaks,
    all the rest is down by BED_DOWN_DB - steadily, a stretch of speech at a time. A made piece is cut below its
    kind's frequency first (VOICE_CUT...), and its volume is that of what is left; `own_music` - the music is the
    user's file: as it is. `mute` (53.14) - the stretches of the film (begins, seconds) where its own sound is taken
    away: the scenes whose sound, as the video model filmed it, was not right - a made one is in `effects`.
    (63.2а) `music_db`, `effects_db` - the person's own levels, dB from the kind's usual one: the music's, and the
    scenes' sounds' - the made ones and the film's own, which is taken as it was filmed and moved by as much.
    (63.2ж) `ambience` - the sound of the surroundings, as long as the film: under every scene at BED_DB, moved
    with the scenes' sounds, down under the narrator as the rest is.

    Every sound is cut to its length where it is read (`-t` before its `-i`), and a track is made as long as the
    film by mixing it with silence of that length - nothing in the graph throws a sound's end away. Cut inside the
    graph (`apad,atrim` after a line longer than what is left of the film), ffmpeg 9.0 never ended every second
    time (53.5, the test); so did music asked to go round without end - it goes round a counted number of times."""
    lines, effects = lines or [], effects or []
    args, graph = ["-i", str(source)], []
    silence = f"anullsrc=channel_layout=stereo:sample_rate=48000:duration={seconds:.3f},aformat=sample_fmts=fltp"
    bed, said, spoken, at = [], [], [], 1
    if heard(program, source, cancel=cancel):
        moved = f",volume={effects_db:.1f}dB" if effects_db else ""
        graph.append(f"[0:a]{SOUND}{_silenced(mute or [])}{moved}[own]")
        bed.append("[own]")
    for clip, begins, length in effects:
        length = min(length, seconds - begins)
        if length <= 2 * EFFECT_FADE_S:
            continue
        args += ["-t", f"{length:.3f}", "-i", str(clip)]
        level = _level(loudness(program, clip, EFFECT_CUT, cancel=cancel), EFFECT_DB + effects_db)
        graph.append(f"[{at}:a]{EFFECT_CUT},{SOUND},{level},afade=t=in:d={EFFECT_FADE_S},"
                     f"afade=t=out:st={length - EFFECT_FADE_S:.3f}:d={EFFECT_FADE_S},"
                     f"adelay={round(begins * 1000)}:all=1[e{at}]")  # fmt: skip
        bed.append(f"[e{at}]")
        at += 1
    if ambience is not None:
        args += ["-t", f"{seconds:.3f}", "-i", str(ambience)]
        level = _level(loudness(program, ambience, EFFECT_CUT, cancel=cancel), BED_DB + effects_db)
        come, go = BED_FADES_S
        graph.append(f"[{at}:a]{EFFECT_CUT},{SOUND},{level},afade=t=in:d={come},"
                     f"afade=t=out:st={max(0.0, seconds - go):.3f}:d={go}[ambience]")  # fmt: skip
        bed.append("[ambience]")
        at += 1
    if music is not None:
        cut = "" if own_music else MUSIC_CUT
        mean, long = _measured(program, music, cut, cancel=cancel)
        again = max(0, math.ceil(seconds / long) - 1) if long else 0  # times it goes round after the first
        args += [*(["-stream_loop", str(again)] if again else []), "-t", f"{seconds:.3f}", "-i", str(music)]
        come, go = MUSIC_FADES_S
        graph.append(f"[{at}:a]{cut + ',' if cut else ''}{SOUND},{_level(mean, MUSIC_DB + music_db)},"
                     f"afade=t=in:d={come},"
                     f"afade=t=out:st={max(0.0, seconds - go):.3f}:d={go}[music]")  # fmt: skip
        bed.append("[music]")
        at += 1
    for clip, begins in lines:
        if seconds - begins < 0.1:  # a line that would begin where the film ends
            continue
        args += ["-t", f"{seconds - begins:.3f}", "-i", str(clip)]
        mean, long = _measured(program, clip, VOICE_CUT, cancel=cancel)
        graph.append(f"[{at}:a]{VOICE_CUT},{SOUND},{_level(mean, VOICE_DB)},adelay={round(begins * 1000)}:all=1"
                     f"[l{at}]")  # fmt: skip
        said.append(f"[l{at}]")
        spoken.append((begins, min(seconds, begins + (long or seconds))))
        at += 1
    if not bed and not said:
        raise EngineError(tr("добавлять нечего: ни голоса, ни музыки, ни звуков"))

    def whole(tracks: list[str], name: str) -> str:
        """The tracks as one, as long as the film: mixed with silence of the film's length."""
        graph.append(f"{silence}[quiet{name}]")
        graph.append(f"[quiet{name}]{''.join(tracks)}amix=inputs={len(tracks) + 1}:normalize=0:"
                     f"dropout_transition=0[{name}]")  # fmt: skip
        return f"[{name}]"

    if said and bed:
        graph.append(f"{whole(bed, 'bed')}{_lowered(spoken, seconds)}[low]")
        graph.append(f"[low]{whole(said, 'voice')}amix=inputs=2:normalize=0:dropout_transition=0[all]")
        last = "[all]"
    else:
        last = whole(said or bed, "all")
    graph.append(f"{last}alimiter=limit=0.95[a]")
    _written(program, [*args, "-filter_complex", ";".join(graph), "-map", "0:v", "-map", "[a]", "-c:v", "copy",
                       "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-f", "mp4"], target,
             N_("ffmpeg не свёл звук фильма: {said}"), timeout=JOIN_TIMEOUT_S, cancel=cancel)  # fmt: skip


# ---------------------------------------------------------------- (86) a long recording heard in pieces

PAUSE_NOISE = "-35dB"  # quieter than this is a pause between phrases
PAUSE_S = 0.4  # at least this long


def pauses(program: Path, source: Path, *, cancel: threading.Event | None = None) -> list[tuple[float, float]]:
    """(86.2, blocking) The pauses of a recording's sound - [(start, end)] in seconds, as ffmpeg's silencedetect hears
    them: where a long recording is cut into pieces the recogniser takes, between phrases, not in a word."""
    command = [str(program), "-hide_banner", "-nostats", "-i", str(source), "-vn", "-af",
               f"silencedetect=noise={PAUSE_NOISE}:d={PAUSE_S}", "-f", "null", "-"]  # fmt: skip
    try:
        done = _did(command, timeout=CONVERT_TIMEOUT_S, cancel=cancel)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise EngineError(tr("ffmpeg не запустился: {error}", error=exc)) from exc
    said = (done.stderr or b"").decode("utf-8", "replace")
    found, start = [], None
    for line in said.splitlines():
        if (began := re.search(r"silence_start: (-?\d+(?:\.\d+)?)", line)) is not None:
            start = max(0.0, float(began[1]))
        elif (ended := re.search(r"silence_end: (\d+(?:\.\d+)?)", line)) is not None and start is not None:
            found.append((start, float(ended[1])))
            start = None
    return found


def piece(program: Path, source: Path, target: Path, *, start: float, seconds: float,
          cancel: threading.Event | None = None) -> None:  # fmt: skip
    """(86.2, blocking) A piece of a recording's sound as the recogniser takes it: a WAV of 16 kHz, one channel."""
    _written(program, ["-ss", f"{start:.3f}", "-t", f"{seconds:.3f}", "-i", str(source), "-vn", "-ac", "1", "-ar",
                       "16000", "-c:a", "pcm_s16le", "-f", "wav"], target,
             N_("ffmpeg не вырезал кусок записи: {said}"), cancel=cancel)  # fmt: skip


def with_subtitles(program: Path, video: Path, subtitles: Path, target: Path, *,
                   cancel: threading.Event | None = None) -> None:  # fmt: skip
    """(86.7, blocking) The video with a track of subtitles in it, its picture and sound as they are (no recoding):
    mov_text in an MP4 or MOV, as SRT in the rest (MKV)."""
    codec = "mov_text" if target.suffix.lower() in (".mp4", ".m4v", ".mov") else "srt"
    _written(program, ["-i", str(video), "-i", str(subtitles), "-map", "0", "-map", "1", "-c", "copy", "-c:s", codec,
                       "-f", "mov" if target.suffix.lower() == ".mov" else "matroska" if codec == "srt" else "mp4"],
             target, N_("ffmpeg не вложил субтитры: {said}"), cancel=cancel)  # fmt: skip


def with_tracks(program: Path, video: Path, subtitles: list[tuple[Path, str]], target: Path, *,
                cancel: threading.Event | None = None) -> None:  # fmt: skip
    """(87.4, blocking) The video with several tracks of subtitles - each (its .srt, its language's code, '' - not
    told), the first the default; picture and sound copied, as `with_subtitles`."""
    codec = "mov_text" if target.suffix.lower() in (".mp4", ".m4v", ".mov") else "srt"
    args = ["-i", str(video)]
    for path, _language in subtitles:
        args += ["-i", str(path)]
    args += ["-map", "0:v?", "-map", "0:a?"]
    for n in range(len(subtitles)):
        args += ["-map", str(n + 1)]
    args += ["-c", "copy", "-c:s", codec]
    for n, (_path, language) in enumerate(subtitles):
        if language:
            args += [f"-metadata:s:s:{n}", f"language={LANGUAGE_3.get(language, language)}"]
    args += ["-disposition:s:0", "default", "-f",
             "mov" if target.suffix.lower() == ".mov" else "matroska" if codec == "srt" else "mp4"]  # fmt: skip
    _written(program, args, target, N_("ffmpeg не вложил субтитры: {said}"), cancel=cancel)


# ISO 639-2 codes a player names a track by
LANGUAGE_3 = {"ru": "rus", "en": "eng", "de": "deu", "fr": "fra", "es": "spa", "it": "ita", "pt": "por", "uk": "ukr",
              "zh": "zho", "ja": "jpn", "ko": "kor", "tr": "tur", "pl": "pol", "ar": "ara", "hi": "hin", "kk": "kaz",
              "uz": "uzb", "nl": "nld", "sv": "swe", "cs": "ces"}  # fmt: skip
