"""What the hub keeps on disk, within D30's limits (2026-10-28; Q4's default size): the files before and after the
models' changes and the versions of the files' history (data/snapshots, by hash; stage 26), the agent's screen
snapshots (data/computer) and the terminals' logs
(data/terminals, hub/terminals.py) - each kind kept `days` and within `max_gb`, the oldest going first. Conversations,
runs, events and spending are kept always (D30; a chat the person deletes takes its own events with it,
store.delete_conversation) - and so are the files and pictures their messages name
(data/blobs); working copies of sent files (data/attachments, data/pasted) go like the snapshots, and so do the
pictures «Нарисовать» keeps (data/media/<year-month>, 29.4б) - one sent into a chat is the chat's, in data/blobs -
and the project's files a sandbox's copy went over (data/replaced, ВО117).

The limits are the user's (`settings` row "retention", the window's «Настройки → Хаб → Хранение»); the hub prunes at
its start and every PRUNE_EVERY_S. A snapshot still needed by a change younger than `days` stays; when it goes, the
change can no longer be undone (changes.py says so), its row stays.

Pruning walks the folders with the database free (#7, 2026-11-11): it held the database's only lock throughout, and
on a big data folder or a slow disk nothing of the hub's reached the database for seconds - answers being saved,
events, the window's requests. Only reading the rows and deleting them holds the lock now.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import shutil
import sqlite3
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from common.i18n import tr

from . import checkpoints, director, documents, store, visual
from .db import Database, utc_now
from .events import EventBus
from .terminals import prune_logs

log = logging.getLogger("hub.retention")

SETTING = "retention"
DEFAULTS = {"days": 90, "max_gb": 2.0}  # D30's term; Q4's size - per kind
DAYS = (7, 3650)
MAX_GB = (0.1, 1000.0)
PRUNE_EVERY_S = 6 * 3600
OWNER = re.compile(r"film-[0-9a-f]+|[0-9a-f]+")  # the beginning of a name in data/media: whose the file is
GIB = 1024**3


class RetentionError(ValueError):
    """A limit the hub does not take; the message says which, in words for the window."""


def current(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (SETTING,)).fetchone()
    saved = json.loads(row["value"]) if row else {}
    return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}


def save(conn: sqlite3.Connection, days: Any, max_gb: Any) -> dict[str, Any]:
    if isinstance(days, bool) or not isinstance(days, int) or not DAYS[0] <= days <= DAYS[1]:
        raise RetentionError(tr("сколько дней хранить: целое от {low} до {high}", low=DAYS[0], high=DAYS[1]))
    if isinstance(max_gb, bool) or not isinstance(max_gb, int | float) or not MAX_GB[0] <= max_gb <= MAX_GB[1]:
        raise RetentionError(tr("предел размера: от {low:g} до {high:g} ГБ", low=MAX_GB[0], high=MAX_GB[1]))
    value = {"days": days, "max_gb": float(max_gb)}
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET"
        " value = excluded.value, updated_at = excluded.updated_at",
        (SETTING, json.dumps(value), utc_now()),
    )
    return value


# ---------------------------------------------------------------- the kinds


def _files(folder: Path, pattern: str) -> list[tuple[Path, int, float]]:
    out = []
    if folder.is_dir():
        for path in folder.glob(pattern):
            with contextlib.suppress(OSError):
                if path.is_file():
                    stat = path.stat()
                    out.append((path, stat.st_size, stat.st_mtime))
    return out


def _thin(found: list[tuple[Path, int, float]], cutoff: float, max_bytes: int, still=None,
          gone: list[Path] | None = None) -> int:  # fmt: skip
    """Those older than `cutoff` (seconds), then the oldest until the rest fit `max_bytes`: `found` is (path, size,
    last used), any order. `still(path)`: asked just before each goes - False keeps it (used again meanwhile).
    `gone` - a list to put the removed ones in."""
    removed = 0
    total = sum(size for _path, size, _at in found)
    for path, size, at in sorted(found, key=lambda f: f[2]):
        if at >= cutoff and total <= max_bytes:
            break
        if still is not None and not still(path):
            continue
        with contextlib.suppress(OSError):
            path.unlink()
            removed += 1
            total -= size
            if gone is not None:
                gone.append(path)
    return removed


def prune_snapshots(db: Database, folder: Path, *, days: int, max_bytes: int, now: float | None = None) -> int:
    """The changed files' snapshots: each is as old as the youngest change or version of the files' history (stage
    26) that needs it (a card's export, or one nothing refers to, as its file). The history's rows past the term go
    with them."""
    now = time.time() if now is None else now
    cutoff = now - days * 86400
    since = datetime.fromtimestamp(cutoff, UTC).strftime("%Y-%m-%dT%H:%M:%S")

    def uses(conn: sqlite3.Connection) -> list[sqlite3.Row]:
        rows = conn.execute(
            "SELECT before_hash, after_hash, created_at FROM file_changes UNION ALL"
            " SELECT hash, NULL, created_at FROM file_versions WHERE hash IS NOT NULL"
        ).fetchall()
        conn.execute("DELETE FROM file_versions WHERE created_at < ?", (since,))
        return rows

    used: dict[str, float] = {}
    for row in db.call(uses):
        at = _seconds(row["created_at"])
        for name in (row["before_hash"], row["after_hash"]):
            if name and at > used.get(name, 0.0):
                used[name] = at
    walked = _files(folder, "*")
    found = [(path, size, max(used.get(path.name, 0.0), 0.0) or mtime) for path, size, mtime in walked]
    seen = {path: mtime for path, _size, mtime in walked}

    def still(path: Path) -> bool:  # a change made since the rows were read may reuse it: `changes.keep` touches it
        try:
            return path.stat().st_mtime <= seen[path]
        except OSError:
            return False

    return _thin(found, cutoff, max_bytes, still)


def _emptied(folder: Path, gone: list[Path]) -> None:
    """(the Studio's audit, А5) only the folders this pruning emptied, up to `folder`. It removed every empty folder it
    met - and a work going on makes its folders before it fills them: «Улучшить» its `.<video>.work` with the
    frames' folders, a picture its month's folder, a message its own before the file, the agent's screen its run's
    (computer._journal, «мелочи» С1). The folder went from under the work, and the work failed."""
    for parent in sorted({path.parent for path in gone}, key=lambda p: len(p.parts), reverse=True):
        while parent != folder and folder in parent.parents:
            try:
                parent.rmdir()  # refuses a folder that is not empty
            except OSError:
                break
            parent = parent.parent


def prune_screens(folder: Path, *, days: int, max_bytes: int, now: float | None = None) -> int:
    """The agent's screen snapshots (data/computer/<run>/*.png); a run's folder this pass left empty goes too."""
    now = time.time() if now is None else now
    gone: list[Path] = []
    removed = _thin(_files(folder, "*/*.png"), now - days * 86400, max_bytes, gone=gone)
    _emptied(folder, gone)
    return removed


def prune_blobs(db: Database, folder: Path, *, days: int, now: float | None = None) -> int:
    """Files and pictures sent with messages (data/blobs): kept while a message names them - conversations are kept
    always (D30), and a picture goes with every request of its chat; one no message names (a send that was refused,
    a deleted chat) goes after `days`. (63.4а) A chat's video filmed with sound (`sound` of its block): the MP4
    beside its copy (<sha256>.mp4) is the sound's only holder - kept as the copy is; a silent video's MP4 goes with
    the old files, as before, and is made again from the copy."""
    now = time.time() if now is None else now
    named = db.call(store.blobs_of)
    removed = 0
    for path, _size, mtime in _files(folder, "*"):
        if path.name not in named and mtime < now - days * 86400:
            with contextlib.suppress(OSError):
                path.unlink()
                removed += 1
    documents.forget_missing(db, folder)  # (71.3) a document's pages live while its file does
    return removed


def drop_chats_files(db: Database, blobs: Path, conversation_id: str, named: set[str]) -> None:
    """(Ч71) A deleted chat's files go with it: the working copies made of them for Claude Code, and those of its
    blobs (`named`, read while it was there) that no other chat's message names. They lay `days` more - ninety as it
    is set - and the person who deletes a chat means its pictures too. One in use now goes with the usual pruning."""
    shutil.rmtree(blobs.parent / "attachments" / conversation_id, ignore_errors=True)
    shutil.rmtree(blobs.parent / "files" / conversation_id, ignore_errors=True)  # (73.3) the files a model made in it
    left = named - db.call(store.blobs_of) if named else set()
    for name in left:
        with contextlib.suppress(OSError):
            (blobs / name).unlink()
    documents.forget(db, left)  # (71.3) and the pages read out of them


def owner(name: str) -> str:
    """Whose a file of data/media is, by its name: a film's own (film-<id>-photo-<x>.png, film-<id>.mp4) - «film-<id>»;
    a job's (<job>.webp, <job>.mp4, <job>.end.png, <job>-source.png) - the job's id."""
    found = OWNER.match(name)
    return found.group(0) if found else ""


def prune_copies(folder: Path, pattern: str, *, days: int, max_bytes: int, now: float | None = None,
                 keep: set[str] | None = None) -> int:  # fmt: skip
    """Working copies of sent files - Claude Code's (data/attachments/<chat>/<message>/...), the window's pasted
    pictures (data/pasted): kept `days` and within `max_bytes`; the folders it emptied go too. `keep` - the owners
    (`owner`) whose files stay whatever their age, and take none of the room: a film's (50.5)."""
    now = time.time() if now is None else now
    found = [f for f in _files(folder, pattern) if not keep or owner(f[0].name) not in keep]
    gone: list[Path] = []
    removed = _thin(found, now - days * 86400, max_bytes, gone=gone)
    _emptied(folder, gone)
    return removed


def _seconds(at: str | None) -> float:
    try:
        return datetime.fromisoformat(str(at).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def usage(root: Path) -> dict[str, dict[str, int]]:
    """How much each kind takes now: {kind: {bytes, files}}."""
    kinds = {"snapshots": _files(root / "snapshots", "*"), "screens": _files(root / "computer", "*/*.png"),
             "terminals": _files(root / "terminals", "*.log"), "files": _files(root / "blobs", "*"),
             "pictures": _files(root / "media", "*/*"), "replaced": _files(root / "replaced", "**/*")}  # fmt: skip
    return {kind: {"bytes": sum(f[1] for f in found), "files": len(found)} for kind, found in kinds.items()}


def prune_all(db: Database, root: Path, now: float | None = None) -> dict[str, int]:
    """Every kind within the user's limits now: how many files each lost. Run off the event loop: it walks the disk,
    taking the database's lock only for the rows."""
    limits = db.call(current)
    days, max_bytes = int(limits["days"]), int(float(limits["max_gb"]) * GIB)
    moment = datetime.fromtimestamp(now, UTC) if now is not None else None
    return {
        "snapshots": prune_snapshots(db, root / "snapshots", days=days, max_bytes=max_bytes, now=now),
        "screens": prune_screens(root / "computer", days=days, max_bytes=max_bytes, now=now),
        "terminals": prune_logs(db, root / "terminals", keep_days=days, max_total_bytes=max_bytes, now=moment),
        "files": prune_blobs(db, root / "blobs", days=days, now=now),
        "copies": prune_copies(root / "attachments", "*/*/*", days=days, max_bytes=max_bytes, now=now)
        + prune_copies(root / "pasted", "*", days=days, max_bytes=max_bytes, now=now)
        # (63.5) the files fetched by a link (data/fetched/<id>/<name>, hub/fetched.py): the same working copies
        + prune_copies(root / "fetched", "*/*", days=days, max_bytes=max_bytes, now=now),
        "pictures": prune_copies(
            root / "media", "*/*", days=days, max_bytes=max_bytes, now=now, keep=db.call(director.kept)
        ),  # a film's files stay while the film is there (50.5)
        # («мелочи» Х17, ВО117) the project's files a sandbox's copy went over (data/replaced/<chat>/<when>/<path>,
        # hub/sandbox.py): nothing removed them - they go by the copies' term
        "replaced": prune_copies(root / "replaced", "**/*", days=days, max_bytes=max_bytes, now=now),
    }


def lost_records(db: Database, media: Path) -> tuple[int, list[str], list[dict[str, Any]]]:
    """The Studio's pictures, videos and sounds whose file the pruning took (the Studio's audit, А6): they stayed
    «готово» in «Последние» with nothing behind them - no preview, «картинки ещё нет» at a click. Such a record goes,
    with what is left of its files: a video's MP4 and poster are younger than its result, outlive it and take the
    room, nobody's. Not a film's scene's clip (the film keeps its files and its records), nor the source of an
    improvement that waits or goes on. How many files went, the jobs' ids and the pieces' rows - for the windows.
    Blocking; the database's lock only for the rows."""
    if not media.is_dir():  # nothing to compare the rows with
        return 0, [], []

    def read(conn: sqlite3.Connection) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        stay = director.kept(conn)
        for (how,) in conn.execute("SELECT enhance FROM visual_jobs WHERE status IN ('queued', 'running') "
                                   "AND enhance != ''"):  # fmt: skip
            with contextlib.suppress(ValueError, AttributeError):
                stay.add(str(json.loads(how).get("job") or ""))
        jobs = conn.execute("SELECT * FROM visual_jobs WHERE status = 'done' AND file != ''").fetchall()
        pieces = conn.execute("SELECT * FROM sound_pieces WHERE status = 'done' AND file != ''").fetchall()
        return [j for j in map(visual._row, jobs) if j["id"] not in stay], [dict(p) for p in pieces]

    jobs, pieces = db.call(read)
    files, gone = 0, []
    for found in jobs:
        if (media / found["file"]).is_file():
            continue
        left = visual.own_files(media, found)
        try:
            visual.unlink_all(left)
        except OSError:  # a player holds one: the next pruning
            continue
        files += len(left)
        gone.append(found["id"])
    lost = [found for found in pieces if not (media / found["file"]).is_file()]

    def forget(conn: sqlite3.Connection) -> None:
        conn.executemany("DELETE FROM visual_jobs WHERE id = ? AND status = 'done'", [(job_id,) for job_id in gone])
        conn.executemany("DELETE FROM sound_pieces WHERE id = ? AND status = 'done'", [(p["id"],) for p in lost])

    if gone or lost:
        db.call(forget)
        log.info("the Studio's records without their file removed: %d job(s) with %d file(s) left, %d sound(s)",
                 len(gone), files, len(lost))  # fmt: skip
    return files, gone, lost


def goals_ended(conn: sqlite3.Connection, now: float | None = None) -> tuple[list[Path], set[str]]:
    """The projects' folders, and this hub's goals whose checkpoints' refs go (11.6): those ended longer ago than
    D30's term. Not «all but the open ones» (the settings' audit, Н50): a goal this hub does not know is another AFO's
    on the same project, its refs are its own; a deleted chat's goals' refs go with the chat."""
    days = int(current(conn)["days"])
    cutoff = datetime.fromtimestamp((now if now is not None else time.time()) - days * 86400, UTC)
    since = cutoff.strftime("%Y-%m-%dT%H:%M:%S")
    ended = {r[0] for r in conn.execute("SELECT id FROM goals WHERE ended_at IS NOT NULL AND ended_at <= ?", (since,))}
    return [Path(r[0]) for r in conn.execute("SELECT DISTINCT path FROM projects")], ended


class Keeper:
    """Prunes at the hub's start and every PRUNE_EVERY_S after."""

    def __init__(self, db: Database, root: Path, bus: EventBus | None = None):
        self._db = db
        self._root = root
        self._bus = bus  # the windows are told of the Studio's records that went (А6)
        self._task: asyncio.Task | None = None
        self._pruning = asyncio.Lock()  # «Очистить сейчас» while the timer's prune runs: one after the other

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def prune(self) -> dict[str, int]:
        async with self._pruning:
            removed = await asyncio.to_thread(prune_all, self._db, self._root)
            files, jobs, pieces = await asyncio.to_thread(lost_records, self._db, self._root / "media")
            removed["pictures"] += files
            if self._bus is not None:
                for job_id in jobs:
                    await self._bus.publish("visual.deleted", {"id": job_id}, persist=False)
                for found in pieces:
                    await self._bus.publish("sound.piece", {"piece": {**found, "status": "removed"}})
            roots, ended = await self._db.acall(goals_ended)
            removed["goal_refs"] = await asyncio.to_thread(
                lambda: sum(len(checkpoints.prune(root, ended)) for root in roots))  # fmt: skip
            return removed

    async def _loop(self) -> None:
        while True:
            try:
                removed = await self.prune()
                if any(removed.values()):
                    log.info("kept within the limits (D30), removed: %s", removed)
            except Exception:
                log.exception("pruning what the hub keeps failed")
            await asyncio.sleep(PRUNE_EVERY_S)
