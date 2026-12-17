"""(74.2) Reading aloud: an answer - or any text - cut into its sentences (common/spoken.py: code and tables said by a
word, links by their words), each made into sound by the talk's server (hub/audio_server.py) in turn and told to the
window as it is ready (`speech.piece`); one reading at a time - a new one ends the one going; «Стоп» ends it.

The chat's model stays loaded: the voice goes beside it on the card when there is room, else on the processor - never
through `Sound.working`, which takes the card from the chats and unloads them. While a film's sound is being made the
engine is the film's: reading is refused in words. The pieces are files in data/speech/<reading>/, gone when the next
reading starts and at «Стоп» (what a stopped hub left goes at its start).

(74.8) The reader's voice - one setting (`settings` key «speech»): «Авто» - the narrator's first voice; the clip gives
only the voice, the language is the text's own."""

from __future__ import annotations

import asyncio
import contextlib
import json
import shutil
import sqlite3
import uuid
import wave
from pathlib import Path
from typing import Any

from common import spoken
from common.i18n import tr

from . import audio_cpp
from .audio_server import TalkError, TalkServer
from .db import utc_now
from .events import EventBus
from .sound import Sound

KEY = "speech"
READING_MOST = 12_000  # characters read at once: a longer text - its beginning, and the window says so


class SpeechError(Exception):
    """A reading refused; the message is for the window."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def saved(conn: sqlite3.Connection) -> dict[str, str]:
    """{voice}: '' - «Авто»."""
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (KEY,)).fetchone()
    found = json.loads(row[0]) if row else {}
    voice = str((found if isinstance(found, dict) else {}).get("voice") or "")
    return {"voice": voice if audio_cpp.known(voice) else ""}


def save(conn: sqlite3.Connection, *, voice: str) -> dict[str, str]:
    if voice and not audio_cpp.known(voice):
        raise ValueError(tr("нет такого голоса: {voice}", voice=voice))
    conn.execute("INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET"
                 " value = excluded.value, updated_at = excluded.updated_at",
                 (KEY, json.dumps({"voice": voice}), utc_now()))  # fmt: skip
    return saved(conn)


def shown(conn: sqlite3.Connection) -> dict[str, Any]:
    """What the voice's page shows: the reader's voice and the voices to choose («Авто» first)."""
    voices = [{"id": "", "name": tr("Авто")}]
    voices += [{"id": key, "name": tr(name) if key in audio_cpp.VOICES else name}
               for key, name in audio_cpp.voices().items()]  # fmt: skip
    return {**saved(conn), "voices": voices}


def words_of(text: str) -> str:
    """The text as it is read: marks gone, code and tables said by a word in the window's language."""
    return spoken.speech_text(text, code=tr("Здесь код"), table=tr("Здесь таблица"), link=tr("ссылка"))


class Speech:
    def __init__(self, bus: EventBus, db: Any, sound: Sound, talk: TalkServer, folder: Path):
        self._bus, self._db, self._sound, self._talk, self._folder = bus, db, sound, talk, folder
        self._current: dict[str, Any] | None = None
        shutil.rmtree(folder, ignore_errors=True)  # what a stopped hub left

    async def start(self, text: str, *, voice: str = "", conversation_id: str = "") -> dict[str, Any]:
        """A reading begun: {id, pieces, cut}; the one going ends first. SpeechError - refused, in words."""
        if self._sound.busy():
            raise SpeechError(tr("Сейчас идёт звук фильма — чтение подождёт"))
        model = await self._sound.makes("voice")
        if not model:
            raise SpeechError(tr("Для чтения нужен голос диктора: скачайте его в «Настройки» → «Голос»"), 422)
        words = words_of(text)
        cut = len(words) > READING_MOST
        pieces = spoken.sentences(words[:READING_MOST])
        if not pieces:
            raise SpeechError(tr("В тексте нечего читать"), 422)
        await self.stop()
        if not voice and conversation_id:  # (90.7) a persona's chat: its own voice, when it has one
            from . import personas

            voice = await self._db.acall(lambda conn: (personas.of_chat(conn, conversation_id) or {}).get("voice", ""))
        voice = voice if audio_cpp.known(voice) else (await self._db.acall(saved))["voice"]
        voice = voice or next(iter(audio_cpp.VOICES))
        reading, cancel = uuid.uuid4().hex, asyncio.Event()
        task = asyncio.create_task(self._read(reading, pieces, model, voice, cancel, conversation_id))
        self._current = {"id": reading, "cancel": cancel, "task": task}
        return {"id": reading, "pieces": len(pieces), "cut": cut}

    async def _read(self, reading: str, pieces: list[str], model: str, voice: str, cancel: asyncio.Event,
                    conversation_id: str) -> None:  # fmt: skip
        folder = self._folder / reading
        told = {"id": reading, "conversation_id": conversation_id}
        try:
            await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
            for n, piece in enumerate(pieces):
                body = audio_cpp.speech_request(model, text=piece, voice=voice)
                data = await self._talk.speech(model, body, cancel)
                if cancel.is_set():
                    return
                path = folder / f"{n}.wav"
                await asyncio.to_thread(path.write_bytes, data)
                seconds = await asyncio.to_thread(_seconds, path)
                await self._bus.publish("speech.piece", {**told, "n": n, "of": len(pieces), "text": piece,
                                                         "seconds": seconds}, persist=False)  # fmt: skip
            await self._bus.publish("speech.done", {**told, "of": len(pieces)}, persist=False)
        except TalkError as exc:
            if not cancel.is_set():
                await self._bus.publish("speech.error", {**told, "message": str(exc)}, persist=False)
        finally:
            if self._current is not None and self._current["id"] == reading and not cancel.is_set():
                self._current["task"] = None  # done: its pieces stay for the window till the next reading

    async def stop(self, reading: str = "") -> bool:
        """«Стоп»: the reading (this one, or whichever goes) ends, its pieces gone. False - none such."""
        current = self._current
        if current is None or (reading and current["id"] != reading):
            return False
        self._current = None
        current["cancel"].set()
        if current["task"] is not None:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await asyncio.wait_for(asyncio.shield(current["task"]), 5)
        await asyncio.to_thread(shutil.rmtree, self._folder / current["id"], True)
        await self._bus.publish("speech.stopped", {"id": current["id"]}, persist=False)
        return True

    def piece(self, reading: str, n: int) -> Path | None:
        if not reading.isalnum() or n < 0:
            return None
        path = self._folder / reading / f"{n}.wav"
        return path if path.is_file() else None

    async def close(self) -> None:
        await self.stop()
        await self._talk.close()


def _seconds(path: Path) -> float:
    with contextlib.closing(wave.open(str(path), "rb")) as sound:
        return round(sound.getnframes() / float(sound.getframerate() or 1), 2)
