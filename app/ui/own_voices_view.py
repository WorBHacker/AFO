"""(88.3) «Свой голос» in the window: the text to read, a recording from the microphone or a file, listened to, its
name, the tick of consent - then the voice is beside the built-in ones in «Аудио», the director's narrator, reading
aloud and dubbing; the own voices listed, each to listen to and to delete (hub/voices.py)."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from common.i18n import tr

if TYPE_CHECKING:
    from .controller import Controller

OWNER = "voice"  # the microphone's owner while a voice is recorded


class OwnVoicesView(QObject):
    changed = Signal()
    saved = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._voices: list[dict[str, Any]] = []
        self._consent = ""
        self._read = ""
        self._recording = ""  # the recording chosen or made: its path
        self._made = False  # the recording was made here (a file of the microphone's): removed once kept
        self._error = ""
        self._busy = False
        app.mic.finished.connect(self._recorded)
        app.mic.ownerChanged.connect(self.changed)  # «Записать» / «Стоп» as the microphone is

    @Property(list, notify=changed)
    def voices(self) -> list:
        root = Path(self.app.paths.root) / "voices"
        return [{**v, "clipUrl": QUrl.fromLocalFile(str(root / f"{v['id']}.wav")).toString()} for v in self._voices]

    @Property(str, notify=changed)
    def consent(self) -> str:
        return self._consent

    @Property(str, notify=changed)
    def readText(self) -> str:
        return self._read

    @Property(str, notify=changed)
    def recording(self) -> str:
        return QUrl.fromLocalFile(self._recording).toString() if self._recording else ""

    @Property(str, notify=changed)
    def error(self) -> str:
        return self._error

    @Property(bool, notify=changed)
    def busy(self) -> bool:
        return self._busy

    @Property(bool, notify=changed)
    def recordingNow(self) -> bool:
        return self.app.mic.owner == OWNER

    @Slot()
    def load(self) -> None:
        if self.app.client is None or not hasattr(self.app.client, "own_voices"):
            return

        def show(data: dict[str, Any]) -> None:
            self._voices = data.get("voices", [])
            self._consent, self._read = data.get("consent", ""), data.get("read", "")
            self.changed.emit()

        self.app._call(lambda: self.app.client.own_voices(), show, lambda _e: None)

    @Slot()
    def record(self) -> None:
        """The microphone on: the text read aloud, «Стоп» when it is read."""
        said = self.app.mic.start(OWNER)
        words = {"busy": tr("Микрофон занят"), "none": tr("Микрофона нет"),
                 "denied": tr("Микрофон не открылся — разрешите его в настройках системы")}  # fmt: skip
        self._error = words.get(said, "")
        self.changed.emit()

    @Slot()
    def stopRecording(self) -> None:
        self.app.mic.stop(OWNER)
        self.changed.emit()

    def _recorded(self, owner: str, path: str, why: str) -> None:
        if owner != OWNER:
            return
        self._forget()
        if path:
            self._recording, self._made, self._error = path, True, ""
        else:
            self._error = tr("Запись слишком тихая — говорите ближе к микрофону") if why == "silent" \
                else tr("Нужно 10–20 секунд речи")  # fmt: skip
        self.changed.emit()

    @Slot(str)
    def chooseFile(self, url: str) -> None:
        self._forget()
        self._recording, self._made, self._error = QUrl(url).toLocalFile() or url, False, ""
        self.changed.emit()

    def _forget(self) -> None:
        if self._made and self._recording:
            with contextlib.suppress(OSError):
                os.remove(self._recording)
        self._recording, self._made = "", False

    @Slot(str, bool)
    def save(self, name: str, consent: bool) -> None:
        if not self._recording:
            return
        recording, self._busy, self._error = self._recording, True, ""
        self.changed.emit()

        def done(found: dict[str, Any]) -> None:
            self._busy = False
            self._forget()
            self.app.flash(tr("Голос «{name}» сохранён", name=found.get("name", name)))
            self.load()
            self.saved.emit()

        def failed(error: Exception) -> None:
            self._busy, self._error = False, str(error)
            self.changed.emit()

        self.app.call_or_fail(lambda: self.app.client.add_voice(recording, name, consent), done, failed)

    @Slot(str)
    def remove(self, voice_id: str) -> None:
        def done(result: dict[str, Any]) -> None:
            if result.get("said"):
                self.app.flash(result["said"], ms=10000)
            self.load()

        self.app.call_or_fail(lambda: self.app.client.remove_voice(voice_id), done,
                              lambda e: self.app.show_error(str(e)))  # fmt: skip
