"""The files going with a message, read before it goes (Design.md, Д10.7): each in a thread of its own, saying how much
of it is read - so the row of a file says the truth. A file of a cloud folder on the disk (OneDrive, Google Drive for
desktop) is downloaded by the reading, and its row shows that download; a file that cannot be read says why and can
be read again. Read whole, it is looked at as the hub will look at it (`looked`; the «Чаты» audit of 2026-12-14,
Ч43): what the hub would refuse says so here, not once the message is sent. The bytes are not kept: the message reads
them once more when it goes (from the disk by then)."""

from __future__ import annotations

import contextlib
import logging
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from . import pictures

log = logging.getLogger("app.attach")

CHUNK = 1 << 20  # read a megabyte at a time
EVERY = 0.05  # seconds between two words of how far it has come
DONE = -1  # `read`'s count when the whole file is read


def _verdict(name: str, data: bytes) -> str:
    """The hub's look at a file (hub/attachments.py); a look that fails says nothing - the hub will. A picture heavier
    than the hub takes of a file (problem 311) is looked at as it will go - made smaller (app/ui/pictures.py);
    "heavy" - it could not be: not a picture Qt reads, under a picture's name."""
    from hub import attachments, documents  # the program's own files; not at the window's start

    try:
        heavy = len(data) > attachments.MAX_BYTES
        if heavy and not documents.kind_of(name, data[:8]):  # (71.7) a document goes by its path: its weight is its own
            data, name = pictures.fitted(data, name)
            if len(data) > attachments.MAX_BYTES:
                return "heavy"
        return "" if pictures.is_other(data) else attachments.look(name, data)
    except Exception:
        log.exception("a file going with a message was not looked at")
        return ""


class FileReader(QObject):
    """`start(key, path)` reads a file in a thread; `read(key, got, why)` says how far (on the window's thread: the
    signal crosses to it), DONE when it is all read, `why` when it could not be read; before DONE `looked(key,
    verdict)` - hub/attachments.look's word of it. `stop(key)` - not wanted any
    more: nothing more is said of it."""

    read = Signal(str, int, str)
    looked = Signal(str, str)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._stops: dict[str, threading.Event] = {}

    def start(self, key: str, path: str) -> None:
        self.stop(key)
        stop = self._stops[key] = threading.Event()
        threading.Thread(target=self._run, args=(key, Path(path), stop), daemon=True, name="afo-attach").start()

    def stop(self, key: str) -> None:
        found = self._stops.pop(key, None)
        if found is not None:
            found.set()

    def stop_all(self) -> None:
        for key in list(self._stops):
            self.stop(key)

    def _run(self, key: str, path: Path, stop: threading.Event) -> None:
        got, said, parts = 0, 0.0, []
        kept = path.suffix.lower() != ".pdf"  # (71.7) a PDF's pages are the hub's to read: only how far it is read
        try:
            with path.open("rb") as handle:
                while chunk := handle.read(CHUNK):
                    if stop.is_set():
                        return
                    got += len(chunk)
                    if kept or not parts:
                        parts.append(chunk)
                    now = time.monotonic()
                    if now - said >= EVERY:
                        said = now
                        self._say(stop, key, got, "")
        except OSError as exc:  # gone, locked by another program, a cloud file the network did not give
            self._say(stop, key, got, exc.strerror or str(exc) or type(exc).__name__)
            return
        whole = b"".join(parts)
        parts.clear()  # a picture of up to 100 MB: not held twice while it is looked at
        verdict = _verdict(path.name, whole)
        if not stop.is_set():
            with contextlib.suppress(RuntimeError):
                self.looked.emit(key, verdict)
        self._say(stop, key, DONE, "")

    def _say(self, stop: threading.Event, key: str, got: int, why: str) -> None:
        if stop.is_set():
            return
        try:
            self.read.emit(key, got, why)
        except RuntimeError:  # the window closed while the file was read: no one to tell
            stop.set()
