"""(Stage 86) «Расшифровка»: a recording - a file of sound or video - made text with times, then a summary, its
decisions and tasks; and subtitles for a video, `.srt`, or put into it as a track.

The recogniser of stage 68.2 hears one piece at a time on the processor, a piece at most a couple of minutes: a long
recording is cut at its pauses (ffmpeg's silencedetect) into pieces of up to MOST_S, each heard and kept at once with
its start and end - a failure or «Стоп» goes on from the first piece not heard, a hub started anew goes on by itself.
One recording at a time. The file stays where it is (decision В4): its path and its words are kept. Speakers are not
told apart yet (В1: by the probe 86.1), the computer's own sound is not recorded (В2). A summary of a long text is
made by parts, then one whole (risk 3); everything stays here - a cloud model sums up only when the person picks one.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import threading
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from common import i18n
from common.i18n import tr

from . import ffmpeg
from .db import Database, utc_now

log = logging.getLogger("hub.transcripts")

MOST_S = 30.0  # a piece at most: its subtitles stay short, the recogniser well within its call
LEAST_S = 5.0  # a piece at least, a pause before it not taken
PART_CHARS = 12_000  # a summary's part of the text
SRT_CHARS = 84  # a subtitle's words at most: two lines
SUMMARY_SYSTEM = (
    'You sum up a transcript of a recording - a meeting, a lecture, a talk. Answer with JSON only: {"summary": '
    '"what it was about, 3-6 sentences", "decisions": ["a decision taken", ...], "tasks": [{"task": "what '
    'is to be done", "who": "who does it, or empty", "when": "by when, or empty"}]}. Only what was said; '
    "in the transcript's language."
)
MERGE_SYSTEM = (
    "These are summaries of the parts of one recording, in order. Make them one, in the same JSON form: "
    '{"summary": "...", "decisions": [...], "tasks": [{"task": "...", "who": "...", "when": "..."}]}'
    " - repeats once. Answer with JSON only."
)
SOUNDS = (".wav", ".mp3", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".flac", ".wma", ".webm", ".mp4", ".mov", ".mkv",
          ".avi", ".m4v", ".3gp", ".amr")  # fmt: skip


class TranscriptError(ValueError):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def plan(seconds: float, gaps: list[tuple[float, float]], most: float = MOST_S,
         least: float = LEAST_S) -> list[list[float]]:  # fmt: skip
    """The pieces of a recording: cut in the middle of a pause, none longer than `most` - one with no pause in it is
    cut where it must."""
    cuts = sorted((a + b) / 2 for a, b in gaps)
    pieces, start = [], 0.0
    while start < seconds - 0.05:
        if start + most >= seconds:
            pieces.append([round(start, 3), round(seconds, 3)])
            break
        found = [c for c in cuts if start + least <= c <= start + most]
        end = found[-1] if found else start + most
        pieces.append([round(start, 3), round(end, 3)])
        start = end
    return pieces


def clock(seconds: float, sep: str = ",") -> str:
    ms = round(seconds * 1000)
    hours, ms = divmod(ms, 3_600_000)
    minutes, ms = divmod(ms, 60_000)
    secs, ms = divmod(ms, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{sep}{ms:03d}"


def _cues(start: float, end: float, text: str) -> list[tuple[float, float, str]]:
    """A piece's words as subtitles of SRT_CHARS at most, its time shared by their letters."""
    words, lines, current = text.split(), [], ""
    for word in words:
        if current and len(current) + 1 + len(word) > SRT_CHARS:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    if current:
        lines.append(current)
    total = sum(len(line) for line in lines) or 1
    out, at = [], start
    for line in lines:
        upto = min(end, at + (end - start) * len(line) / total)
        out.append((at, upto, line))
        at = upto
    return out


def srt(segments: list[dict[str, Any]]) -> str:
    """The subtitles: numbered, «00:00:01,000 --> 00:00:04,200», the times never going back."""
    cues, last = [], 0.0
    for segment in segments:
        for start, end, line in _cues(segment["start"], segment["end"], segment["text"]):
            start = max(start, last)
            end = max(end, start + 0.001)
            cues.append((start, end, line))
            last = end
    return "".join(f"{n}\n{clock(a)} --> {clock(b)}\n{line}\n\n" for n, (a, b, line) in enumerate(cues, 1))


def txt(segments: list[dict[str, Any]]) -> str:
    return "".join(f"[{clock(s['start'], '.')[:8]}] {s['text']}\n" for s in segments)


def read_summary(text: str) -> dict[str, Any] | None:
    found = re.search(r"\{.*\}", text or "", re.S)
    if not found:
        return None
    try:
        data = json.loads(found.group())
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("summary"), str):
        return None
    tasks = []
    for item in data.get("tasks") or []:
        if isinstance(item, dict) and str(item.get("task") or "").strip():
            tasks.append({k: str(item.get(k) or "")[:300] for k in ("task", "who", "when")})
        elif isinstance(item, str) and item.strip():
            tasks.append({"task": item[:300], "who": "", "when": ""})
    return {"summary": data["summary"][:4000], "decisions": [str(d)[:400] for d in data.get("decisions") or []][:40],
            "tasks": tasks[:60]}  # fmt: skip


def _row(row: Any) -> dict[str, Any]:
    out = dict(row)
    out["plan"] = json.loads(out["plan"])
    out["summary"] = json.loads(out["summary"]) if out.get("summary") else None
    out["pieces"] = len(out["plan"])
    out["heard_s"] = out["plan"][out["heard"] - 1][1] if out["heard"] else 0.0
    return out


class Transcripts:
    def __init__(self, db: Database, bus: Any, tools: Path, judge: Any = None):
        self._db = db
        self._bus = bus
        self.tools = tools
        self.judge = judge
        self.recognize: Callable[[Path, asyncio.Event, str], Awaitable[str]] | None = None  # (68.2) a piece's words
        self.folder = tools.parent / "transcripts"  # the pieces are cut here, and removed once heard
        self._wake = asyncio.Event()
        self._worker: asyncio.Task | None = None
        self._stop: asyncio.Event = asyncio.Event()
        self._current: str | None = None

    def program(self) -> Path:
        found = ffmpeg.find(self.tools)
        if found is None:
            raise TranscriptError(tr("нет ffmpeg — его ставит мастер первого запуска"), 409)
        return found

    # ---------------------------------------------------------------- the list

    async def all(self) -> list[dict[str, Any]]:
        return await self._db.acall(lambda conn: [_row(r) for r in conn.execute(
            "SELECT * FROM transcripts ORDER BY created_at DESC")])  # fmt: skip

    async def get(self, transcript_id: str) -> dict[str, Any]:
        def read(conn):
            row = conn.execute("SELECT * FROM transcripts WHERE id = ?", (transcript_id,)).fetchone()
            if row is None:
                return None
            asked = "SELECT number, start, end, text FROM transcript_segments WHERE transcript_id = ? ORDER BY number"
            segments = [dict(s) for s in conn.execute(asked, (transcript_id,))]
            return {**_row(row), "segments": segments}

        found = await self._db.acall(read)
        if found is None:
            raise TranscriptError(tr("нет такой расшифровки"), 404)
        return found

    async def make(self, source: str, language: str = "") -> dict[str, Any]:
        path = Path(source).expanduser()
        if not path.is_absolute() or not path.is_file():
            raise TranscriptError(tr("файла {path} нет", path=source))
        if path.suffix.lower() not in SOUNDS:
            raise TranscriptError(tr("это не запись: нужен звук или видео"))
        transcript_id = uuid.uuid4().hex[:12]
        tongue = language or i18n.language()
        await self._db.acall(lambda conn: conn.execute(
            "INSERT INTO transcripts (id, source, name, language, status, created_at) VALUES (?, ?, ?, ?, 'queued', ?)",
            (transcript_id, str(path), path.name, tongue, utc_now())))  # fmt: skip
        self._kick()
        await self._changed(transcript_id)
        return await self.get(transcript_id)

    async def stop(self, transcript_id: str) -> None:
        if self._current == transcript_id:
            self._stop.set()
        await self._db.acall(lambda conn: conn.execute(
            "UPDATE transcripts SET status = 'stopped' WHERE id = ? AND status IN ('queued', 'running')",
            (transcript_id,)))  # fmt: skip
        await self._changed(transcript_id)

    async def resume(self, transcript_id: str) -> None:
        """«Продолжить»: from the first piece not heard."""
        await self._db.acall(lambda conn: conn.execute(
            "UPDATE transcripts SET status = 'queued', error = '' WHERE id = ? AND status IN ('stopped', 'error')",
            (transcript_id,)))  # fmt: skip
        self._kick()
        await self._changed(transcript_id)

    async def remove(self, transcript_id: str) -> None:
        if self._current == transcript_id:
            self._stop.set()
        await self._db.acall(lambda conn: conn.execute("DELETE FROM transcripts WHERE id = ?", (transcript_id,)))
        await self._changed(transcript_id)

    async def _changed(self, transcript_id: str) -> None:
        await self._bus.publish("transcript.changed", {"id": transcript_id}, persist=False)

    # ---------------------------------------------------------------- the work: one recording at a time

    async def start(self) -> int:
        """At the hub's start: what was being heard goes on from its first piece not heard."""
        going = await self._db.acall(lambda conn: conn.execute(
            "UPDATE transcripts SET status = 'queued' WHERE status = 'running'").rowcount)  # fmt: skip
        self._kick()
        return going

    def _kick(self) -> None:
        self._wake.set()
        if self._worker is None or self._worker.done():
            with contextlib.suppress(RuntimeError):
                self._worker = asyncio.create_task(self._work())

    async def close(self) -> None:
        self._stop.set()
        if self._worker is not None:
            self._worker.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._worker

    async def _work(self) -> None:
        while True:
            self._wake.clear()
            first = "SELECT id FROM transcripts WHERE status = 'queued' ORDER BY created_at LIMIT 1"
            nxt = await self._db.acall(lambda conn, first=first: conn.execute(first).fetchone())
            if nxt is None:
                return
            self._current, self._stop = nxt["id"], asyncio.Event()
            try:
                await self._one(nxt["id"])
            except Exception as exc:  # one recording's failure: said in its row, the next one goes on
                log.warning("transcript %s failed", nxt["id"], exc_info=True)
                await self._failed(nxt["id"], str(exc) or type(exc).__name__)
            finally:
                self._current = None

    async def _failed(self, transcript_id: str, why: str) -> None:
        await self._db.acall(lambda conn: conn.execute(
            "UPDATE transcripts SET status = 'error', error = ? WHERE id = ?", (why[:500], transcript_id)))  # fmt: skip
        await self._changed(transcript_id)

    async def _one(self, transcript_id: str) -> None:
        found = await self.get(transcript_id)
        await self._db.acall(lambda conn: conn.execute(
            "UPDATE transcripts SET status = 'running', error = '' WHERE id = ?", (transcript_id,)))  # fmt: skip
        await self._changed(transcript_id)
        source = Path(found["source"])
        if not source.is_file():
            raise TranscriptError(tr("записи нет на месте: {path}", path=found["source"]))
        program = await asyncio.to_thread(self.program)
        halt = threading.Event()
        pieces = found["plan"]
        if not pieces:  # its pieces once: the same at every going on
            seconds = await asyncio.to_thread(ffmpeg.seconds_long, program, source)
            if not seconds:
                raise TranscriptError(tr("ffmpeg не понял длину записи"))
            gaps = await asyncio.to_thread(ffmpeg.pauses, program, source)
            pieces = plan(seconds, gaps)
            await self._db.acall(lambda conn: conn.execute(
                "UPDATE transcripts SET seconds = ?, plan = ? WHERE id = ?",
                (seconds, json.dumps(pieces), transcript_id)))  # fmt: skip
        if self.recognize is None:
            raise TranscriptError(tr("распознавание речи недоступно"), 409)
        await asyncio.to_thread(self.folder.mkdir, parents=True, exist_ok=True)
        for number in range(found["heard"], len(pieces)):
            if self._stop.is_set():
                halt.set()
                return
            start, end = pieces[number]
            place = self.folder / f"{transcript_id}-{number}-{os.urandom(4).hex()}.wav"
            try:
                await asyncio.to_thread(ffmpeg.piece, program, source, place, start=start, seconds=end - start,
                                        cancel=halt)  # fmt: skip
                text = await self.recognize(place, self._stop, found["language"])
            finally:
                with contextlib.suppress(OSError):
                    await asyncio.to_thread(place.unlink, True)
            if self._stop.is_set():
                return
            text = " ".join(str(text or "").split())

            def keep(conn, number=number, start=start, end=end, text=text):
                conn.execute("BEGIN IMMEDIATE")
                try:
                    if text:
                        conn.execute("INSERT OR REPLACE INTO transcript_segments (transcript_id, number, start, end,"
                                     " text) VALUES (?, ?, ?, ?, ?)",
                                     (transcript_id, number, start, end, text))  # fmt: skip
                    conn.execute("UPDATE transcripts SET heard = ? WHERE id = ?", (number + 1, transcript_id))
                except BaseException:
                    conn.execute("ROLLBACK")
                    raise
                conn.execute("COMMIT")

            await self._db.acall(keep)
            await self._bus.publish("transcript.progress", {"id": transcript_id, "heard": number + 1,
                                                            "pieces": len(pieces), "heard_s": end,
                                                            "seconds": pieces[-1][1]}, persist=False)  # fmt: skip
        done = "UPDATE transcripts SET status = 'done', ended_at = ? WHERE id = ?"
        await self._db.acall(lambda conn: conn.execute(done, (utc_now(), transcript_id)))
        await self._changed(transcript_id)

    # ---------------------------------------------------------------- what is made of it

    async def file(self, transcript_id: str, kind: str) -> str:
        found = await self.get(transcript_id)
        return srt(found["segments"]) if kind == "srt" else txt(found["segments"])

    async def summarize(self, transcript_id: str, model_id: str) -> dict[str, Any]:
        """(86.5) A summary, the decisions and the tasks: a long text by parts, then the parts' summaries made one."""
        found = await self.get(transcript_id)
        text = txt(found["segments"])
        if not text.strip():
            raise TranscriptError(tr("в расшифровке нет слов"))
        if self.judge is None:
            raise TranscriptError(tr("сводку некому написать"), 409)
        parts, current = [], ""
        for line in text.splitlines(keepends=True):
            if current and len(current) + len(line) > PART_CHARS:
                parts.append(current)
                current = ""
            current += line
        parts.append(current)
        meta = {"kind": "transcript", "transcript": transcript_id}
        form = '{"summary": "...", "decisions": [...], "tasks": [{"task": "...", "who": "...", "when": "..."}]}'
        sums = []
        for part in parts:
            sums.append(await self.judge.complete(model_id, SUMMARY_SYSTEM, part, read_summary, conversation_id=None,
                                                  meta=meta, form=form, max_tokens=2000))  # fmt: skip
        whole = sums[0]
        if len(sums) > 1:
            merged = json.dumps(
                [{k: s[k] for k in ("summary", "decisions", "tasks")} for s in sums], ensure_ascii=False
            )
            whole = await self.judge.complete(model_id, MERGE_SYSTEM, merged, read_summary, conversation_id=None,
                                              meta=meta, form=form, max_tokens=2500)  # fmt: skip
        summary = {k: whole[k] for k in ("summary", "decisions", "tasks")} | {"model_id": model_id}
        await self._db.acall(lambda conn: conn.execute(
            "UPDATE transcripts SET summary = ? WHERE id = ?", (json.dumps(summary, ensure_ascii=False),
                                                                 transcript_id)))  # fmt: skip
        await self._changed(transcript_id)
        return summary

    async def subtitled(self, transcript_id: str, video: str) -> str:
        """(86.7) The video with the subtitles in it as a track - a new file beside it; the video itself untouched."""
        found = await self.get(transcript_id)
        source = Path(video).expanduser()
        if not source.is_file():
            raise TranscriptError(tr("файла {path} нет", path=video))
        if not found["segments"]:
            raise TranscriptError(tr("в расшифровке нет слов"))
        program = await asyncio.to_thread(self.program)
        target = source.with_name(f"{source.stem} ({tr('субтитры')}){source.suffix}")
        await asyncio.to_thread(self.folder.mkdir, parents=True, exist_ok=True)
        subtitles = self.folder / f"{transcript_id}.srt"
        await asyncio.to_thread(subtitles.write_bytes, srt(found["segments"]).encode("utf-8"))
        try:
            await asyncio.to_thread(ffmpeg.with_subtitles, program, source, subtitles, target)
        finally:
            with contextlib.suppress(OSError):
                await asyncio.to_thread(subtitles.unlink, True)
        return str(target)
