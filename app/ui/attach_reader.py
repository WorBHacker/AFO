"""The files going with a message, read before it goes (Design.md, Д10.7): each in a thread of its own, saying how much
of it is read - so the row of a file says the truth. A file of a cloud folder on the disk (OneDrive, Google Drive for
desktop) is downloaded by the reading, and its row shows that download; a file that cannot be read says why and can
be read again. The bytes are not kept: the message reads them once more when it goes (from the disk by then)."""

from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal

CHUNK = 1 << 20  # read a megabyte at a time
EVERY = 0.05  # seconds between two words of how far it has come
DONE = -1  # `read`'s count when the whole file is read


class FileReader(QObject):
    """`start(key, path)` reads a file in a thread; `read(key, got, why)` says how far (on the window's thread: the
    signal crosses to it), DONE when it is all read, `why` when it could not be read. `stop(key)` - not wanted any
    more: nothing more is said of it."""

    read = Signal(str, int, str)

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
        got, said = 0, 0.0
        try:
            with path.open("rb") as handle:
                while chunk := handle.read(CHUNK):
                    if stop.is_set():
                        return
                    got += len(chunk)
                    now = time.monotonic()
                    if now - said >= EVERY:
                        said = now
                        self._say(stop, key, got, "")
        except OSError as exc:  # gone, locked by another program, a cloud file the network did not give
            self._say(stop, key, got, exc.strerror or str(exc) or type(exc).__name__)
            return
        self._say(stop, key, DONE, "")

    def _say(self, stop: threading.Event, key: str, got: int, why: str) -> None:
        if stop.is_set():
            return
        try:
            self.read.emit(key, got, why)
        except RuntimeError:  # the window closed while the file was read: no one to tell
            stop.set()
