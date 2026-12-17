"""(Stage 87) «Перевести ролик»: a person's own video given subtitles - and a voice over - in another language.

The video's words with their times come from «Расшифровка» (stage 86); each line is put into the other language for
the time it has (`room`): a line longer than its place is asked again shorter once, its numbers and names kept - the
director's reader of stage 64 (`says_reader`) checks the count of the lines, the letters of the language and the
figures. The lines wait for the person: one can be changed before it is voiced. Then the subtitles of both languages
go into a new video beside the source as tracks (stage 86.7), and with «Закадровый голос» (decision В1: the video's
own sound lower, the translation over it) each line is voiced, read faster within the allowed if it does not fit,
laid so that none is said over another (`laid`, stage 64), and mixed in by `ffmpeg.dub` - the picture copied, not
coded anew. One voice for the whole video (В3); 30 minutes at most (В2); lips (87.7) are not touched."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import uuid
import wave
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from common import spoken, tongues
from common.i18n import tr

from . import ffmpeg
from .db import Database, utc_now
from .director import laid, says_reader
from .transcripts import srt

log = logging.getLogger("hub.dubbing")

MOST_S = 30 * 60  # (В2) a video of 30 minutes at most
READ_PER_S = 14.0  # characters of Russian a voice reads in a second (others by spoken.rate)
FASTER = 1.2  # a line may be read this much faster to fit its time
BATCH = 12  # lines asked at a time
DUB_SYSTEM = (
    "You translate the lines of a video's speech into {tongue} for its subtitles and voice over. You get the lines in "
    "their order, each with about how many characters it has room for: the translation is read in the line's own "
    "time. Keep the meaning, every number exactly as it is in figures, names as they are; say it shorter rather than "
    "run over the room. As many lines as you get, in their order. Answer with the JSON object only: {form}"
)


class DubError(ValueError):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def room(seconds: float, language: str) -> int:
    """The characters a line of `seconds` has room for in `language`, read at most FASTER."""
    return max(8, round(seconds * READ_PER_S * spoken.rate(language) * FASTER))


def question(lines: list[tuple[str, int]], language: str) -> tuple[str, str, str]:
    tongue = tongues.called(language) or language
    form = '{"lines": [' + ", ".join(['"..."'] * min(len(lines), 2)) + (", ..." if len(lines) > 2 else "") + "]}"
    listed = "\n".join(f"{n}. (about {most} characters) {line}" for n, (line, most) in enumerate(lines, start=1))
    prompt = f"<lines>\n{listed}\n</lines>\nTranslate the {len(lines)} lines into {tongue}. Answer with the JSON only."
    again = f"{form} - {len(lines)} lines in {tongue}, every number the same, each as short as its room asks"
    return DUB_SYSTEM.format(tongue=tongue, form=form), prompt, again


def seconds_of(path: Path) -> float:
    with contextlib.closing(wave.open(str(path), "rb")) as sound:
        return sound.getnframes() / float(sound.getframerate() or 1)


class Dubs:
    def __init__(self, db: Database, bus: Any, tools: Path, transcripts: Any, judge: Any):
        self._db = db
        self._bus = bus
        self.tools = tools
        self.transcripts = transcripts
        self.judge = judge
        # (87.5) a line voiced: (target, cancel, text, voice, language) -> the WAV made; the hub's own voice (stage 64)
        self.speak: Callable[[Path, asyncio.Event, str, str, str], Awaitable[Path]] | None = None
        self.folder = tools.parent / "dubs"
        self._tasks: dict[str, tuple[asyncio.Task, asyncio.Event]] = {}

    # ---------------------------------------------------------------- the list

    async def all(self) -> list[dict[str, Any]]:
        return await self._db.acall(lambda conn: [dict(r) for r in conn.execute(
            "SELECT * FROM dubs ORDER BY created_at DESC")])  # fmt: skip

    async def get(self, dub_id: str) -> dict[str, Any]:
        def read(conn):
            row = conn.execute("SELECT * FROM dubs WHERE id = ?", (dub_id,)).fetchone()
            if row is None:
                return None
            lines = [dict(r) for r in conn.execute("SELECT number, start, end, said, text, long FROM dub_lines"
                                                   " WHERE dub_id = ? ORDER BY number", (dub_id,))]  # fmt: skip
            return {**dict(row), "lines": lines}

        found = await self._db.acall(read)
        if found is None:
            raise DubError(tr("нет такого перевода"), 404)
        return found

    async def _status(self, dub_id: str, status: str, **more: Any) -> None:
        sets = ", ".join(f"{k} = ?" for k in ("status", *more))
        await self._db.acall(lambda conn: conn.execute(f"UPDATE dubs SET {sets} WHERE id = ?",
                                                       (status, *more.values(), dub_id)))  # fmt: skip
        await self._bus.publish("dub.changed", {"id": dub_id, "status": status}, persist=False)

    async def make(self, source: str, language: str, *, mode: str, voice: str, model_id: str) -> dict[str, Any]:
        path = Path(source).expanduser()
        if not path.is_absolute() or not path.is_file():
            raise DubError(tr("файла {path} нет", path=source))
        if mode not in ("subtitles", "voice"):
            raise DubError("mode: subtitles or voice")
        if not tongues.called(language):
            raise DubError(tr("язык «{language}» не знаком", language=language))
        program = await asyncio.to_thread(self.transcripts.program)
        seconds = await asyncio.to_thread(ffmpeg.seconds_long, program, path)
        if not seconds:
            raise DubError(tr("ffmpeg не понял длину ролика"))
        if seconds > MOST_S:
            raise DubError(tr("ролик длиннее {minutes} минут — переведите его частями", minutes=MOST_S // 60), 413)
        dub_id = uuid.uuid4().hex[:12]
        await self._db.acall(lambda conn: conn.execute(
            "INSERT INTO dubs (id, source, name, language, mode, voice, model_id, status, seconds, created_at) VALUES"
            " (?, ?, ?, ?, ?, ?, ?, 'hearing', ?, ?)",
            (dub_id, str(path), path.name, language, mode, voice, model_id, seconds, utc_now())))  # fmt: skip
        self._run(dub_id, self._prepare(dub_id))
        return await self.get(dub_id)

    def _run(self, dub_id: str, work: Any) -> None:
        stop = asyncio.Event()
        task = asyncio.create_task(self._guarded(dub_id, work, stop))
        self._tasks[dub_id] = (task, stop)
        task.add_done_callback(lambda done: self._tasks.pop(dub_id, None) if self._tasks.get(dub_id, (None,))[0] is done
                               else None)  # fmt: skip

    async def _guarded(self, dub_id: str, work: Any, stop: asyncio.Event) -> None:
        try:
            await work
        except asyncio.CancelledError:
            await self._status(dub_id, "stopped")
        except Exception as exc:  # one video's failure: said in its row
            log.warning("dub %s failed", dub_id, exc_info=True)
            await self._status(dub_id, "error", error=(str(exc) or type(exc).__name__)[:500])

    async def stop(self, dub_id: str) -> None:
        going = self._tasks.get(dub_id)
        if going is not None:
            going[0].cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await going[0]
        else:
            await self._status(dub_id, "stopped")

    async def close(self) -> None:
        for task, _stop in list(self._tasks.values()):
            task.cancel()

    async def remove(self, dub_id: str) -> None:
        await self.stop(dub_id)
        await self._db.acall(lambda conn: conn.execute("DELETE FROM dubs WHERE id = ?", (dub_id,)))

    # ---------------------------------------------------------------- hearing and translating

    async def _prepare(self, dub_id: str) -> None:
        found = await self.get(dub_id)
        transcript = await self.transcripts.make(found["source"])  # its language told by the recogniser of many
        await self._db.acall(lambda conn: conn.execute("UPDATE dubs SET transcript_id = ? WHERE id = ?",
                                                       (transcript["id"], dub_id)))  # fmt: skip
        while True:
            heard = await self.transcripts.get(transcript["id"])
            if heard["status"] == "done":
                break
            if heard["status"] in ("error", "stopped"):
                raise DubError(tr("ролик не расшифрован: {error}", error=heard["error"] or heard["status"]))
            await asyncio.sleep(0.2)
        segments = heard["segments"]
        if not segments:
            raise DubError(tr("в ролике не услышано слов"))
        await self._status(dub_id, "translating")
        texts = await self.translate([(s["text"], s["end"] - s["start"]) for s in segments], found["language"],
                                     found["model_id"])  # fmt: skip

        def keep(conn):
            conn.execute("DELETE FROM dub_lines WHERE dub_id = ?", (dub_id,))
            conn.executemany("INSERT INTO dub_lines (dub_id, number, start, end, said, text) VALUES (?, ?, ?, ?, ?, ?)",
                             [(dub_id, n, s["start"], s["end"], s["text"], text)
                              for n, (s, text) in enumerate(zip(segments, texts, strict=True))])  # fmt: skip

        await self._db.acall(keep)
        await self._status(dub_id, "ready")

    async def translate(self, lines: list[tuple[str, float]], language: str, model_id: str) -> list[str]:
        """(87.3) The lines put into `language`, each for its time: by BATCH; a batch too long asked again shorter
        once, its figures checked (the director's reader)."""
        out: list[str] = []
        for at in range(0, len(lines), BATCH):
            batch = lines[at : at + BATCH]
            asked = [(text, room(seconds, language)) for text, seconds in batch]
            system, prompt, again = question(asked, language)
            read = says_reader([text for text, _s in batch], language, True, sum(most for _t, most in asked))
            found = await self.judge.complete(model_id, system, prompt, read, conversation_id=None,
                                              meta={"kind": "dub"}, form=again, max_tokens=4000)  # fmt: skip
            out += found["lines"]
        return out

    async def set_lines(self, dub_id: str, lines: list[dict[str, Any]]) -> dict[str, Any]:
        """The person's own words for lines, before they are voiced."""
        found = await self.get(dub_id)
        if found["status"] not in ("ready", "done", "error", "stopped"):
            raise DubError(tr("строки ещё не готовы"), 409)

        def write(conn):
            for line in lines:
                text = " ".join(str(line.get("text") or "").split())[:500]
                if text:
                    conn.execute("UPDATE dub_lines SET text = ? WHERE dub_id = ? AND number = ?",
                                 (text, dub_id, int(line["number"])))  # fmt: skip

        await self._db.acall(write)
        return await self.get(dub_id)

    # ---------------------------------------------------------------- the video made

    async def start(self, dub_id: str) -> None:
        found = await self.get(dub_id)
        if found["status"] not in ("ready", "done", "error", "stopped") or not found["lines"]:
            raise DubError(tr("строки ещё не готовы"), 409)
        await self._status(dub_id, "making", error="")
        self._run(dub_id, self._make(dub_id))

    async def _make(self, dub_id: str) -> None:
        found = await self.get(dub_id)
        program = await asyncio.to_thread(self.transcripts.program)
        source = Path(found["source"])
        work = self.folder / dub_id
        await asyncio.to_thread(work.mkdir, parents=True, exist_ok=True)
        lines = found["lines"]
        translated = [{"start": x["start"], "end": x["end"], "text": x["text"]} for x in lines]
        original = [{"start": x["start"], "end": x["end"], "text": x["said"]} for x in lines]
        own, other = work / "said.srt", work / f"{found['language']}.srt"
        await asyncio.to_thread(own.write_bytes, srt(original).encode("utf-8"))
        await asyncio.to_thread(other.write_bytes, srt(translated).encode("utf-8"))
        target = source.with_name(f"{source.stem} ({found['language']}){source.suffix}")
        voiced = source
        if found["mode"] == "voice":
            voiced = work / f"voiced{source.suffix}"
            await self._voice(dub_id, found, program, source, voiced, work)
        await asyncio.to_thread(ffmpeg.with_tracks, program, voiced, [(other, found["language"]), (own, "")], target)
        with contextlib.suppress(OSError):
            for leftover in work.iterdir():
                leftover.unlink()
            work.rmdir()
        await self._status(dub_id, "done", result=str(target))

    async def _voice(self, dub_id: str, found: dict[str, Any], program: Path, source: Path, target: Path,
                     work: Path) -> None:  # fmt: skip
        """(87.5) Each line voiced, read faster within FASTER when it is longer than its time, laid so that none is
        said over another, and mixed over the video's own sound - lowered while a line is said."""
        if self.speak is None:
            raise DubError(tr("голос недоступен"), 409)
        stop = self._tasks.get(dub_id, (None, asyncio.Event()))[1]
        made, longs, too_long = [], [], []
        for n, line in enumerate(found["lines"]):
            place = work / f"line{n}.wav"
            await self.speak(place, stop, line["text"], found["voice"], found["language"])
            seconds, slot = await asyncio.to_thread(seconds_of, place), line["end"] - line["start"]
            if seconds > slot * 1.02:
                tempo = min(FASTER, seconds / max(slot, 0.1))
                faster = work / f"line{n}-fast.wav"
                await asyncio.to_thread(ffmpeg.paced, program, place, faster, tempo)
                place, seconds = faster, await asyncio.to_thread(seconds_of, faster)
                if seconds > slot * 1.02:
                    too_long.append(n)
            made.append(place)
            longs.append(seconds)
            await self._bus.publish("dub.progress", {"id": dub_id, "done": n + 1, "total": len(found["lines"])},
                                    persist=False)  # fmt: skip
        begins, _late = laid([x["start"] for x in found["lines"]], longs, found["seconds"], early=0.5)
        await self._db.acall(lambda conn: conn.executemany(
            "UPDATE dub_lines SET long = ? WHERE dub_id = ? AND number = ?",
            [(int(n in too_long), dub_id, n) for n in range(len(found["lines"]))]))  # fmt: skip
        await asyncio.to_thread(ffmpeg.dub, program, source, target, seconds=found["seconds"],
                                lines=list(zip(made, begins, strict=True)), cancel=threading.Event())  # fmt: skip


def lines_text(lines: list[dict[str, Any]]) -> str:
    return "\n".join(f"{x['number'] + 1}. {x['text']}" for x in lines)
