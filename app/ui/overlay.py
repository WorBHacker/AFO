"""The overlay (stage 67): a small window of AFO over any program - the text taken there, «Объяснить», «Перевести»,
«Переписать», «Ответить» or the person's own question about it, and the answer as it comes: the hub's question asked
once (hub/quick.py, its events `quick.*`). Then «Копировать»; «Вставить обратно» (67.5) and «Открыть в чате» (67.6)
come with their steps. Esc hides it. It is no window kept in `ui/places`: after a restart it does not come back.

Its QML is AskOverlay.qml, its name in QML `Ask`: Qt Quick Controls' own type is called Overlay (`Overlay.overlay` in
every popup of the window) - a file of that name would hide it.

An event may come before the hub's answer that names the question (its pieces go out as it begins): those that come
while it is being asked wait, and are read once its id is known."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtGui import QCursor, QGuiApplication

from common.i18n import N_, tr

if TYPE_CHECKING:
    from .controller import Controller

ACTIONS = [("explain", N_("Объяснить")), ("translate", N_("Перевести")), ("rewrite", N_("Переписать")),
           ("answer", N_("Ответить"))]  # fmt: skip
GOING = ("asking", "waiting", "answering")  # a question on its way: «Стоп», not the actions


class Overlay(QObject):
    changed = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._shown = False
        self._text = ""  # the text taken from the program, as the person may have changed it
        self._answer = ""
        self._phase = ""  # "", "asking", "waiting", "answering", "done", "error"
        self._note = ""  # who holds the card, a model loading, why there is no answer
        self._model = ""  # the name of the model that answers
        self._id = ""  # the hub's question
        self._early: list[tuple[str, dict[str, Any]]] = []  # events come before the question's id
        self._place = [0, 0, 1280, 800]  # the screen under the cursor as it was opened: x, y, width, height
        self.source = 0  # (67.5) the window it was opened over

    # ================= for QML =================

    @Property(bool, notify=changed)
    def shown(self) -> bool:
        return self._shown

    @Property(str, notify=changed)
    def text(self) -> str:
        return self._text

    @Property(str, notify=changed)
    def answer(self) -> str:
        return self._answer

    @Property(str, notify=changed)
    def phase(self) -> str:
        return self._phase

    @Property(bool, notify=changed)
    def busy(self) -> bool:
        return self._phase in GOING

    @Property(str, notify=changed)
    def note(self) -> str:
        return self._note

    @Property(str, notify=changed)
    def modelName(self) -> str:
        return self._model

    @Property(list, constant=True)
    def actions(self) -> list:
        return [{"id": key, "name": tr(name)} for key, name in ACTIONS]

    @Property(list, notify=changed)
    def place(self) -> list:
        return self._place

    # ================= the person's =================

    @Slot(str)
    def open(self, text: str = "") -> None:
        """Shown over the program in front, on the screen under the cursor, with this text; the answer before gone."""
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if screen is not None:
            free = screen.availableGeometry()
            self._place = [free.x(), free.y(), free.width(), free.height()]
        self._stop()
        self._text, self._answer, self._phase, self._note, self._model, self._id = text, "", "", "", "", ""
        self._shown = True
        self.changed.emit()

    @Slot()
    def hide(self) -> None:
        """Esc, ✕: hidden; a question going on is stopped."""
        self._stop()
        self._shown = False
        self.changed.emit()

    @Slot(str)
    def setText(self, text: str) -> None:
        self._text = text

    @Slot(str, str)
    def ask(self, action: str, words: str) -> None:
        """An action over the text, or the person's own words about it: the hub picks the model (67.3)."""
        if self.app.client is None:
            self._phase, self._note = "error", tr("AFO не связана с хабом")
            self.changed.emit()
            return
        self._stop()
        self._answer, self._phase, self._note, self._model, self._id, self._early = "", "asking", "", "", "", []
        self.changed.emit()
        text, client = self._text, self.app.client

        def begun(found: dict[str, Any]) -> None:
            self._id, self._model = str(found.get("id") or ""), str(found.get("name") or "")
            if self._phase == "asking":
                self._phase = "waiting"
            early, self._early = self._early, []
            self.changed.emit()
            for kind, payload in early:
                self.on_event(kind, payload)

        def failed(error: Exception) -> None:
            self._phase, self._note = "error", str(error)
            self.changed.emit()

        self.app.bg.run(lambda: client.quick(text, action, words), begun, failed)

    @Slot()
    def stop(self) -> None:
        self._stop()
        if self._phase in GOING:
            self._phase = "done" if self._answer else ""
        self.changed.emit()

    def _stop(self) -> None:
        if self._phase in GOING and self._id and self.app.client is not None:
            quick_id, client = self._id, self.app.client
            self.app.bg.run(lambda: client.cancel_quick(quick_id), None, lambda _e: None)

    @Slot()
    def copy(self) -> None:
        """«Копировать»: the answer to the clipboard."""
        if self._answer:
            self.app._clipboard().setText(self._answer)
            self.app.flash(tr("Ответ скопирован"))

    # ================= the hub's =================

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        quick_id = str(payload.get("id") or "")
        if self._phase == "asking" and not self._id:  # its id is not known yet: kept till it is
            self._early.append((kind, payload))
            return
        if not quick_id or quick_id != self._id:
            return
        if kind == "quick.loading":
            self._phase, self._note = "waiting", str(payload.get("words") or tr("Загружаю модель…"))
        elif kind == "quick.delta":
            self._answer += str(payload.get("text") or "")
            self._phase, self._note = "answering", ""
        elif kind == "quick.done":
            if not payload.get("cancelled"):
                self._answer = str(payload.get("text") or self._answer)
            self._phase, self._note = "done", ""
            self._model = str(payload.get("name") or self._model)
        elif kind == "quick.error":
            self._phase, self._note = "error", str(payload.get("detail") or "")
        else:
            return
        self.changed.emit()
