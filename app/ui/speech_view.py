"""(74.4) Reading aloud in the window (`Speech` in QML): «Прочитать» under an answer asks the hub for a reading
(hub/speech.py); each piece the hub tells of (`speech.piece`) is fetched and played in its turn - the first sounds while
the next are made. The bar over the chat (SpeechBar.qml): pause, the next sentence, «Стоп». One reading at a time: a
second «Прочитать» ends the first. A piece the player cannot play is passed over, and one that does not end in its
length and a few seconds more - so the reading never stands still."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot

from common.i18n import tr

if TYPE_CHECKING:
    from .controller import Controller

SPARE_MS = 3000  # a piece that has not ended this long after its length is passed over


class SpeechView(QObject):
    changed = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._reading = ""  # the reading going on: the hub's id
        self._conversation = ""
        self._asking = False  # «Прочитать» pressed, the hub has not answered yet
        self._queue: list[tuple[int, Path, float]] = []  # pieces fetched, not yet played: (n, file, seconds)
        self._coming: set[int] = set()  # pieces told of and being fetched: «готово» may come before the last of them
        self._of = 0  # how many pieces the reading has
        self._played = 0
        self._playing = -1  # the piece sounding now
        self._paused = False
        self._done = False  # the hub made every piece
        self._folder: Path | None = None
        self.muted = False  # the tests' window: nothing reaches the speakers
        self._player: Any = None
        self._output: Any = None
        self._voice, self._voices = "", [{"id": "", "name": tr("Авто")}]  # (74.8) the reader's voice
        self._seconds = 0.0
        self._guard = QTimer(self)
        self._guard.setSingleShot(True)
        self._guard.timeout.connect(self._ended)

    # ---------- (74.8) the reader's voice ----------

    @Property(str, notify=changed)
    def voiceName(self) -> str:
        return next((v["name"] for v in self._voices if v["id"] == self._voice), tr("Авто"))

    @Property(list, notify=changed)
    def voiceChoices(self) -> list:
        # the current one marked as the window's other menus mark it - its row lit, the check on the right (Д16.5)
        return [{"id": v["id"], "name": v["name"], "selected": v["id"] == self._voice} for v in self._voices]

    def load(self) -> None:
        if self.app.client is not None:
            self.app._call(self.app.client.speech_settings, self._settings, lambda _e: None)

    def _settings(self, found: dict[str, Any]) -> None:
        self._voice, self._voices = str(found.get("voice") or ""), list(found.get("voices") or [])
        self.changed.emit()

    @Slot(str)
    def chooseVoice(self, voice: str) -> None:
        self.app.call_or_fail(lambda: self.app.client.set_speech_settings(voice), self._settings,
                              lambda e: self.app.show_error(tr("Не сохранено: {error}", error=e)))  # fmt: skip

    # ---------- what QML sees ----------

    @Property(bool, notify=changed)
    def active(self) -> bool:
        return bool(self._reading) or self._asking

    @Property(bool, notify=changed)
    def paused(self) -> bool:
        return self._paused

    @Property(str, notify=changed)
    def conversation(self) -> str:
        return self._conversation

    @Property(int, notify=changed)
    def played(self) -> int:
        return self._played

    @Property(str, notify=changed)
    def status(self) -> str:
        if self._asking or (self._reading and self._playing < 0 and not self._queue):
            return tr("Готовлю чтение…")
        if self._paused:
            return tr("Пауза · {n} из {of}", n=self._playing + 1, of=self._of)
        return tr("Читаю… {n} из {of}", n=self._playing + 1, of=self._of)

    # ---------- the person's buttons ----------

    @Slot(str, str)
    def read(self, markdown: str, conversation_id: str) -> None:
        """«Прочитать»: a new reading - the one going ends first."""
        if not markdown.strip() or self.app.client is None:
            return
        self.stop()
        self._asking, self._conversation, self._played = True, conversation_id, 0
        self.changed.emit()

        def begun(found: dict[str, Any]) -> None:
            self._asking = False
            self._reading, self._of, self._done = str(found.get("id") or ""), int(found.get("pieces") or 0), False
            self._folder = Path(tempfile.mkdtemp(prefix="afo-speech-"))
            if found.get("cut"):
                self.app.flash(tr("Текст длинный — читаю его начало"))
            self.changed.emit()

        def failed(error: Exception) -> None:
            self._asking = False
            self.changed.emit()
            self.app.show_error(tr("Не прочитать: {error}", error=error))

        self.app._call(lambda: self.app.client.start_speech(markdown, conversation_id), begun, failed)

    @Slot()
    def togglePause(self) -> None:
        if not self._reading or self._player is None:
            return
        self._paused = not self._paused
        if self._paused:
            self._player.pause()
            self._guard.stop()
        else:
            self._player.play()
            self._arm()
        self.changed.emit()

    @Slot()
    def next(self) -> None:
        """«Дальше»: the sentence sounding now ends, the next one begins."""
        if self._playing >= 0:
            self._ended()

    @Slot()
    def stop(self) -> None:
        reading = self._reading
        self._reset()
        if reading and self.app.client is not None:
            self.app._call(lambda: self.app.client.stop_speech(reading), lambda _r: None, lambda _e: None)

    def _reset(self) -> None:
        self._guard.stop()
        if self._player is not None:
            self._player.stop()
            self._player.setSource(QUrl())
        if self._folder is not None:
            shutil.rmtree(self._folder, ignore_errors=True)
        self._reading, self._asking, self._queue, self._of, self._coming = "", False, [], 0, set()
        self._playing, self._paused, self._done, self._folder, self._conversation = -1, False, False, None, ""
        self.changed.emit()

    # ---------- the hub's events ----------

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "speech.settings":  # (74.8) the voice chosen here or in another window
            self._settings(payload)
            return
        if payload.get("id") != self._reading or not self._reading:
            return
        if kind == "speech.piece":
            self._fetch(int(payload.get("n") or 0), float(payload.get("seconds") or 0))
        elif kind == "speech.done":
            self._done = True
            if self._playing < 0 and not self._queue and not self._coming:
                self._reset()
        elif kind == "speech.error":
            self._reset()
            self.app.show_error(tr("Чтение прервалось: {error}", error=payload.get("message", "")))
        elif kind == "speech.stopped":  # another window began its own, or stopped this one
            self._reset()

    def _fetch(self, n: int, seconds: float) -> None:
        reading = self._reading
        self._coming.add(n)

        def lost(_error: Exception) -> None:
            if reading == self._reading:
                self._coming.discard(n)
                if self._playing < 0 and not self._queue and self._done and not self._coming:
                    self._reset()

        def got(data: bytes) -> None:
            if reading != self._reading or self._folder is None:
                return
            self._coming.discard(n)
            path = self._folder / f"{n}.wav"
            path.write_bytes(data)
            self._queue.append((n, path, seconds))
            self._queue.sort()
            if self._playing < 0 and not self._paused:
                self._play_next()

        self.app._call(lambda: self.app.client.speech_piece(reading, n), got, lost)

    # ---------- the player ----------

    def _ensure_player(self) -> None:
        if self._player is not None:
            return
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

        self._output = QAudioOutput(self)
        self._player = QMediaPlayer(self)
        self._player.setAudioOutput(self._output)
        self._player.mediaStatusChanged.connect(self._status)
        self._player.errorOccurred.connect(lambda *_a: self._ended())

    def _play_next(self) -> None:
        if not self._queue:
            self._playing = -1
            if self._done and not self._coming:
                self._reset()
            else:
                self.changed.emit()
            return
        n, path, seconds = self._queue.pop(0)
        self._ensure_player()
        self._output.setMuted(self.muted)
        self._playing, self._seconds = n, seconds
        self._player.setSource(QUrl.fromLocalFile(str(path)))
        self._player.play()
        self._arm()
        self.changed.emit()

    def _arm(self) -> None:
        self._guard.start(int(max(0.5, self._seconds) * 1000) + SPARE_MS)

    def _status(self, status: Any) -> None:
        from PySide6.QtMultimedia import QMediaPlayer

        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self._ended()

    def _ended(self) -> None:
        if self._playing < 0:
            return
        self._guard.stop()
        self._played += 1
        self._playing = -1
        if self._player is not None:
            self._player.stop()
        self._play_next()
