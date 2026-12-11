"""The window's and the hub's native crashes (D46, 23.2): data/logs/app-crash.log and hub-crash.log.

faulthandler writes the Python stacks of a native crash there - but on Windows it writes an exception that was caught
too (0x800706be, a COM call that failed: 29.10 the window went on after it and closed normally), so a record alone does
not say the program died. Each session marks its start in the file and, when the process exits normally, its end; a
record after which the session did not end is a crash, and the next start writes it down as one. «Проверить систему»
shows those of the last days (hub/diagnostics.py).
"""

from __future__ import annotations

import atexit
import contextlib
import faulthandler
import os
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

MARK = "=== "
CRASHED = "=== crashed at "
CAUGHT = "the record above is an exception Windows caught, not a crash"
TOO_OLD = "the record above is from before the sessions were marked: whether it was a crash is not known"
KEEP_BYTES = 1024 * 1024  # a longer file keeps its last half at the next start

_end: Callable[[], None] | None = None  # this process's session marked ended: `mark_ended`, or at the exit


def watch(path: Path) -> None:
    """At the process's start: the last session's crash written down, this session's start marked, faulthandler on;
    a normal exit marks the end."""
    global _end
    _trim(path)
    verdict = _verdict(path)
    crash_file = open(path, "a", encoding="utf-8")  # noqa: SIM115 - open until exit
    if verdict:
        _write(crash_file, verdict)
    _write(crash_file, f"{MARK}{_now()} pid {os.getpid()} started")
    fd = crash_file.fileno()
    place = os.lseek(fd, 0, os.SEEK_CUR)  # opened to append: only this process's own writes move its place
    faulthandler.enable(crash_file, all_threads=True)
    done = False

    def ended() -> None:
        nonlocal done
        if done:
            return
        done = True
        with contextlib.suppress(OSError, ValueError):
            # faulthandler wrote, and the process lived on. Not the file's size: another language starts the new
            # window while this one lives, and each wrote its line into the other's session (M5.4ж)
            caught = os.lseek(fd, 0, os.SEEK_CUR) != place
            _write(crash_file, f"{MARK}{_now()} pid {os.getpid()} ended normally" + (f": {CAUGHT}" if caught else ""))

    _end = ended
    atexit.register(ended)


def mark_ended() -> None:
    """This session's end written now, before the exit: the window's restart for another language starts the new
    window while this one still lives, and the new one - the one window from then on - reads the file at its start (the
    settings' audit, Н21: this window's record of an exception Windows had caught, with no end after it, was written
    down as a crash; and its end, written after the new start's mark, said a caught exception of a normal end). The
    file is the new session's from here: faulthandler writes no more into it, the exit nothing more."""
    if _end is not None:
        _end()
        faulthandler.disable()


def found(path: Path, since: datetime) -> list[tuple[datetime, str]]:
    """The crashes written down since then: when the record was written, and its first line."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        if line.startswith(CRASHED):
            stamp, _, what = line.removeprefix(CRASHED).partition(": ")
            with contextlib.suppress(ValueError):
                when = datetime.fromisoformat(stamp)
                if when >= since:
                    out.append((when, what))
    return out


def _verdict(path: Path) -> str:
    """The line for what came after the last mark: a record there is the last session's crash."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        written = datetime.fromtimestamp(path.stat().st_mtime)  # the record was the file's last write
    except OSError:
        return ""
    lines = text.splitlines()
    marks = [i for i, line in enumerate(lines) if line.startswith(MARK)]
    record = [line.strip() for line in lines[marks[-1] + 1 if marks else 0 :] if line.strip()]
    if not record:
        return ""
    return f"{CRASHED}{written:%Y-%m-%d %H:%M:%S}: {record[0]}" if marks else MARK + TOO_OLD


def _trim(path: Path) -> None:
    with contextlib.suppress(OSError):
        if path.stat().st_size > KEEP_BYTES:
            tail = path.read_bytes()[-KEEP_BYTES // 2 :]
            path.write_bytes(tail.split(b"\n", 1)[-1])


def _write(crash_file, line: str) -> None:
    crash_file.write(line + "\n")
    crash_file.flush()


def _now() -> str:
    return f"{datetime.now():%Y-%m-%d %H:%M:%S}"
