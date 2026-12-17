"""(Stage 88) «Свой голос»: a recording of 10-20 seconds of the person's speech made a clip every model of voice reads
by - beside the nine built-in ones, in «Аудио», the director's narrator, reading aloud and dubbing (`audio_cpp.OWN`:
one place, 88.1).

The clip is made the way the built-in ones are: 24 kHz, one channel, the quiet at its edges cut, its loudness brought
to one level, 12 seconds at most (`make_clip`). A recording too quiet or with too little speech is refused in words.
None is kept without the person's tick that the voice is theirs or its owner agreed (decision В1) - when it was
ticked is kept; the program can check no more than that, and says so. Own voices stay on this computer: not in the
settings' file, not in a pack (В2). A voice deleted - a film that read by it takes the first built-in one, and is
told so (88.4)."""

from __future__ import annotations

import array
import asyncio
import contextlib
import math
import sys
import uuid
import wave
from pathlib import Path
from typing import Any

from common.i18n import N_, tr

from . import audio_cpp, ffmpeg
from .db import Database, utc_now

CONSENT = N_("Это мой голос или у меня есть согласие его владельца. Копировать чужой голос без согласия нельзя.")
READ_THIS = N_("Сегодня тёплый день. Я читаю этот текст спокойно и ровно, чтобы мой голос звучал естественно. "
               "Раз, два, три — проверка записи. Спасибо, что слушаете.")  # fmt: skip
RATE = 24_000
LEAST_S = 10.0  # of speech in the recording
CLIP_S = 12.0  # the clip a voice reads by: 7-12 s
QUIET_DB = -40.0  # quieter than this, on average, is no recording to read by
LEVEL_DB = -20.0  # the clip's loudness
PEAK = 0.89  # -1 dBFS: its loudest sample


class VoiceError(ValueError):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _samples(path: Path) -> tuple[array.array, Any]:
    with contextlib.closing(wave.open(str(path), "rb")) as sound:
        params = sound.getparams()
        found = array.array("h")
        found.frombytes(sound.readframes(params.nframes))
    if sys.byteorder == "big":
        found.byteswap()
    return found, params


def level_db(samples: array.array) -> float:
    if not samples:
        return -120.0
    rms = math.sqrt(sum(v * v for v in samples) / len(samples)) / 32768
    return 20 * math.log10(rms) if rms > 0 else -120.0


def make_clip(program: Path, source: Path, target: Path) -> float:
    """(88.2, blocking) The clip of a voice from a recording: 24 kHz mono, the quiet at its edges cut, its loudness
    LEVEL_DB, CLIP_S at most. Returns its seconds; VoiceError - too quiet, too little speech."""
    raw = target.with_name(target.name + ".raw.wav")
    try:
        ffmpeg._written(program, ["-i", str(source), "-vn", "-ac", "1", "-ar", str(RATE), "-c:a", "pcm_s16le", "-f",
                                  "wav"], raw, N_("ffmpeg не взял запись: {said}"))  # fmt: skip
        samples, _params = _samples(raw)
        if level_db(samples) < QUIET_DB:
            raise VoiceError(tr("Запись слишком тихая — говорите ближе к микрофону"))
        audio_cpp.without_edges(raw)
        samples, params = _samples(raw)
        seconds = len(samples) / RATE
        if seconds < LEAST_S:
            raise VoiceError(tr("Нужно 10–20 секунд речи — в записи {seconds:.0f} с", seconds=seconds))
        gain = 10 ** ((LEVEL_DB - level_db(samples)) / 20)
        loudest = max(max(samples), -min(samples)) or 1
        gain = min(gain, PEAK * 32767 / loudest)
        shaped = array.array("h", (max(-32768, min(32767, int(v * gain))) for v in samples))
        if sys.byteorder == "big":
            shaped.byteswap()
        with contextlib.closing(wave.open(str(raw), "wb")) as sound:
            sound.setparams(params)
            sound.writeframes(shaped.tobytes())
        audio_cpp.cut_to(raw, CLIP_S, 0.15)
        raw.replace(target)
        return min(seconds, CLIP_S)
    finally:
        raw.unlink(missing_ok=True)


class Voices:
    def __init__(self, db: Database, bus: Any, folder: Path, tools: Path):
        self._db = db
        self._bus = bus
        self.folder = folder
        self.tools = tools
        self.on_change: Any = None  # hub.sound.Sound._changed: the lists of voices everywhere told at once

    async def load(self) -> int:
        """The own voices into `audio_cpp.OWN`: at the hub's start."""
        rows = await self._db.acall(lambda conn: [dict(r) for r in conn.execute("SELECT * FROM own_voices")])
        audio_cpp.OWN.clear()
        for row in rows:
            clip = self.folder / f"{row['id']}.wav"
            if clip.is_file():
                audio_cpp.OWN[f"own:{row['id']}"] = (row["name"], clip)
        return len(audio_cpp.OWN)

    async def all(self) -> list[dict[str, Any]]:
        rows = await self._db.acall(lambda conn: [dict(r) for r in conn.execute(
            "SELECT * FROM own_voices ORDER BY created_at")])  # fmt: skip
        return [{**r, "voice": f"own:{r['id']}"} for r in rows]

    def clip(self, voice_id: str) -> Path:
        found = self.folder / f"{voice_id.removeprefix('own:')}.wav"
        if not found.is_file():
            raise VoiceError(tr("нет такого голоса"), 404)
        return found

    async def add(self, source: str, name: str, consent: bool) -> dict[str, Any]:
        """(88.2) A recording made a voice - only with the person's tick of consent (В1)."""
        if not consent:
            raise VoiceError(tr(CONSENT), 403)
        name = " ".join(name.split())[:40]
        if not name:
            raise VoiceError(tr("у голоса должно быть имя"))
        path = Path(source).expanduser()
        if not path.is_absolute() or not path.is_file():
            raise VoiceError(tr("файла {path} нет", path=source))
        program = await asyncio.to_thread(ffmpeg.find, self.tools)
        if program is None:
            raise VoiceError(tr("нет ffmpeg — его ставит мастер первого запуска"), 409)
        voice_id = uuid.uuid4().hex[:10]
        await asyncio.to_thread(self.folder.mkdir, parents=True, exist_ok=True)
        target = self.folder / f"{voice_id}.wav"
        seconds = await asyncio.to_thread(make_clip, program, path, target)
        now = utc_now()
        await self._db.acall(lambda conn: conn.execute(
            "INSERT INTO own_voices (id, name, consent_at, created_at) VALUES (?, ?, ?, ?)",
            (voice_id, name, now, now)))  # fmt: skip
        audio_cpp.OWN[f"own:{voice_id}"] = (name, target)
        await self._told(f"own:{voice_id}")
        return {"id": voice_id, "voice": f"own:{voice_id}", "name": name, "seconds": round(seconds, 1),
                "consent_at": now, "created_at": now}  # fmt: skip

    async def remove(self, voice_id: str) -> dict[str, Any]:
        """(88.4) The voice gone: a film that read by it takes the first built-in one - and is told so."""
        voice_id = voice_id.removeprefix("own:")
        voice = f"own:{voice_id}"
        first = next(iter(audio_cpp.VOICES))

        def drop(conn):
            gone = conn.execute("DELETE FROM own_voices WHERE id = ?", (voice_id,)).rowcount
            films = [r[0] for r in conn.execute("SELECT id FROM films WHERE voice = ?", (voice,))]
            conn.execute("UPDATE films SET voice = ? WHERE voice = ?", (first, voice))
            return gone, films

        gone, films = await self._db.acall(drop)
        if not gone:
            raise VoiceError(tr("нет такого голоса"), 404)
        audio_cpp.OWN.pop(voice, None)
        with contextlib.suppress(OSError):
            await asyncio.to_thread((self.folder / f"{voice_id}.wav").unlink, True)
        said = tr("Голос удалён — взят «{name}»", name=tr(audio_cpp.VOICES[first]))
        for film_id in films:
            await self._bus.publish("film.notice", {"film_id": film_id, "text": said})
        await self._told(voice)
        return {"removed": True, "films": films, "said": said if films else ""}

    async def _told(self, voice: str) -> None:
        await self._bus.publish("voices.changed", {"voice": voice}, persist=False)
        if self.on_change is not None:
            await self.on_change()
