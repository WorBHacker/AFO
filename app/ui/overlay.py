"""The overlay (stage 67): a small window of AFO over any program - the text taken there, «Объяснить», «Перевести»,
«Переписать», «Ответить» or the person's own question about it, and the answer as it comes: the hub's question asked
once (hub/quick.py, its events `quick.*`). Then «Копировать», «Вставить обратно» (67.5), «Открыть в чате» (67.6: the
hub makes a chat of the question and its answer, once). Esc hides it. It is no window kept in `ui/places`: after a
restart it does not come back.

Its QML is AskOverlay.qml, its name in QML `Ask`: Qt Quick Controls' own type is called Overlay (`Overlay.overlay` in
every popup of the window) - a file of that name would hide it.

(67.5) Its key (Ctrl+Alt+Space unless app.ini's `ask/key` says another; В3 of stage 67), heard from any program while
AFO runs (`QuickApp.listen_keys`): the text selected in the window in front is taken (app/ui/grab.py: accessibility,
else Ctrl+C) before the overlay takes the front - and that window is remembered: «Вставить обратно» puts the answer
where the selection was, typed or pasted as dictation puts its words (68.5).

An event may come before the hub's answer that names the question (its pieces go out as it begins): those that come
while it is being asked wait, and are read once its id is known."""

from __future__ import annotations

import logging
import os
import re
import time
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtGui import QCursor, QGuiApplication

from common.i18n import N_, tr

from . import grab, hotkeys
from .dictation import KEY as DICTATION_KEY
from .dictation import LEFT
from .hotkeys import Hotkeys, KeyCatcher

if TYPE_CHECKING:
    from .controller import Controller

log = logging.getLogger("app.overlay")

ACTIONS = [("explain", N_("Объяснить")), ("translate", N_("Перевести")), ("rewrite", N_("Переписать")),
           ("answer", N_("Ответить"))]  # fmt: skip
GOING = ("asking", "waiting", "answering")  # a question on its way: «Стоп», not the actions
KEY = "Ctrl+Alt+Space"  # (67.5) the overlay's key, unless app.ini's `ask/key` says another
OWNER = "ask"
BRING_S = 0.6  # «Вставить обратно»: the window asked from is in front by then, or the answer waits in the clipboard
# (67.5) why nothing was taken from the window in front: said in the empty text's place
NOT_TAKEN = {"terminal": N_("Выделенное в терминале не взято — вставьте его сами"),
             "elevated": N_("Программа запущена от администратора — выделенное не взято, вставьте его сами"),
             "held": N_("Клавиши не отпущены — выделенное не взято")}  # fmt: skip
GONE = N_("Окна, из которого спросили, уже нет — ответ в буфере обмена, вставьте его Ctrl+V")


class Overlay(QObject):
    changed = Signal()
    chatOpened = Signal(str)  # (67.6) «Открыть в чате»: the main window comes forward with that chat (QuickApp)
    roleChanged = Signal()  # (67.7) the models or their roles read anew: who answers, as Settings says it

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
        self._source = 0  # (67.5) the window it was called over: «Вставить обратно» puts the answer there
        self._untaken = ""  # (67.5) why the selected text was not taken
        self._grabbing = False  # (67.5) the key pressed: the selection is being read
        self._keys: Hotkeys | None = None
        self._reader: grab.Reader | None = None
        self._catcher = KeyCatcher(self)  # (67.7) the next key pressed in the window becomes the overlay's
        self._catcher.caught.connect(self.setKey)
        self._catcher.stopped.connect(self._back)  # Esc: the key as it was
        self._key_note = ""  # (67.7) what is wrong with the key: taken, not a key
        self._lost = False  # (67.7) the key is not heard: another program holds it
        app.modelChanged.connect(self.roleChanged.emit)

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
        own = getattr(self.app, "prompts_view", None)
        return [{"id": key, "name": tr(name)} for key, name in ACTIONS] + (own.overlay_actions() if own else [])

    @Property(list, notify=changed)
    def place(self) -> list:
        return self._place

    @Property(bool, notify=changed)
    def canPutBack(self) -> bool:
        """(67.5) Called over another program's window: the answer may go back there."""
        return bool(self._source)

    @Property(str, notify=changed)
    def untaken(self) -> str:
        return self._untaken

    @Property(str, notify=changed)
    def key(self) -> str:
        return str(self.app.settings.value("ask/key", KEY) or KEY)

    @Property(bool, constant=True)
    def available(self) -> bool:
        """(67.7) Whether the key is heard from other programs and the selection taken: Windows (a Mac's - 67.8)."""
        return hotkeys.WINDOWS

    @Property(bool, notify=changed)
    def on(self) -> bool:
        """(67.7) «Спросить AFO» on: its key heard, its item in the tray's menu."""
        return bool(self.app.settings.value("ask/on", True, type=bool))

    @Property(bool, notify=changed)
    def catching(self) -> bool:
        return self._catcher.on

    @Property(str, notify=changed)
    def keyNote(self) -> str:
        return self._key_note

    @Property(bool, notify=changed)
    def keyLost(self) -> bool:
        """The key is not heard now - the section's dot; a key refused while the one before is heard is said in
        `keyNote`, with no dot."""
        return self._lost

    @Property(str, notify=roleChanged)
    def quickModel(self) -> str:
        """(67.7) The name of the model of the role «Быстрый ответ» - it answers when no local model is loaded; ""
        none chosen (or not offered now)."""
        model = self.app.models.get(self.app.role_model("quick"))
        return str(model["name"]) if model else ""

    # ================= the person's =================

    @Slot(str)
    def open(self, text: str = "", source: int = 0) -> None:
        """Shown over the program in front, on the screen under the cursor, with this text; the answer before gone.
        `source` - the window it was called over (the key's, 67.5)."""
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if screen is not None:
            free = screen.availableGeometry()
            self._place = [free.x(), free.y(), free.width(), free.height()]
        self._stop()
        self._text, self._answer, self._phase, self._note, self._model, self._id = text, "", "", "", "", ""
        self._source, self._untaken = source, ""
        self._shown = True
        self.changed.emit()

    def summon(self, source: int = 0) -> None:
        """(67.5) The key: the text selected in the window in front (`source`, by default the one in front now) taken
        - before the overlay takes the front: Ctrl+C goes to the program in front -, then the overlay shown with it.
        Pressed over AFO's own window - shown with no text, or hidden if it is the overlay that is in front."""
        source = source or grab.foreground()
        if not source or grab.process_of(source) == os.getpid():
            if self._shown and source:
                self.hide()
            else:
                self.open("")
            return
        if self._grabbing:
            return
        self._grabbing = True
        front = grab.foreground() == source
        reading, began = self.reader().selected(source, front=front), time.monotonic()

        def look() -> None:
            if not reading.done() and time.monotonic() - began < grab.READ_S:
                QTimer.singleShot(10, look)
                return
            text = reading.result() if reading.done() and reading.exception() is None else None
            if reading.done() and reading.exception() is not None:
                log.info("the selection was not read by accessibility: %s", reading.exception())
            if text is None and front:  # nothing read: Ctrl+C, in the program in front
                grab.take(source, self.app._clipboard(), lambda taken, how: self._taken(source, taken, how))
            else:
                self._taken(source, text or "", "read")

        look()

    def _taken(self, source: int, text: str, how: str) -> None:
        self._grabbing = False
        self.open(text, source)
        if not text and how in NOT_TAKEN:
            self._untaken = tr(NOT_TAKEN[how])
            self.changed.emit()

    @Slot()
    def putBack(self) -> None:
        """(67.5) «Вставить обратно»: the answer where the person's selection was, in the window they called the
        overlay over - typed, or pasted (app/ui/grab.py `deliver`, dictation's way); the window closed, another one
        in front, a program run as administrator - the answer is left in the clipboard, and why is said."""
        if not self._answer or self._phase != "done" or not self._source:
            return
        clipboard, answer, source = self.app._clipboard(), self._answer, self._source
        if not grab.alive(source):
            grab.leave(answer, clipboard)
            self.app.flash(tr(GONE))
            return
        grab.bring(source)  # while the overlay is in front: Windows lets it give the front away
        self._shown = False
        self.changed.emit()
        began = time.monotonic()

        def put() -> None:
            if grab.foreground() != source and time.monotonic() - began < BRING_S:
                QTimer.singleShot(20, put)
                return
            how = grab.deliver(answer, source, clipboard)
            if how in LEFT:
                self.app.flash(tr(LEFT[how]))

        put()

    @Slot()
    def openChat(self) -> None:
        """(67.6) «Открыть в чате»: the question and its answer as a chat of the main window - made once by the hub,
        the model not asked again; the overlay hidden, the window forward with the chat (from the tray too)."""
        if self._phase != "done" or not self._id or self.app.client is None:
            return
        quick_id, client = self._id, self.app.client

        def made(found: dict[str, Any]) -> None:
            if not (cid := str(found.get("conversation_id") or "")):
                return
            self.hide()
            self.app.load_conversations()
            self.app.approvals.openChat(cid)  # in «Чаты» - or its own window, if it is open in one
            self.chatOpened.emit(cid)

        def failed(error: Exception) -> None:
            self._note = str(error)
            self.changed.emit()

        self.app.bg.run(lambda: client.quick_chat(quick_id), made, failed)

    # ================= the key =================

    def listen(self) -> str:
        """(67.5) The overlay's key heard from any program (`QuickApp.listen_keys`): "" - it is; "off" - «Спросить
        AFO» is off (67.7); else why not («taken», «unknown», «unavailable»)."""
        if self._keys is None:
            self._keys = Hotkeys(self)
            self._keys.pressed.connect(lambda name: self.summon() if name == OWNER else None)
        if not self.on:
            return "off"
        why = self._keys.register(OWNER, self.key)
        self._lost = why == "taken"
        if why == "taken":
            self.app.flash(tr("Клавиша «Спросить AFO» {key} занята другой программой", key=self.key), error=True)
            self._key_note = tr("{key} занята другой программой — выберите другую", key=self.key)
            self.changed.emit()
        elif why == "unknown":
            log.warning("ask/key %r is not a key AFO can listen to", self.key)
        if grab.WINDOWS:
            self.reader().warm()
        return why

    @Slot(bool)
    def setOn(self, on: bool) -> None:
        """(67.7) «Спросить AFO» on or off: its key heard or given back at once, its tray item shown or not."""
        self.app.settings.setValue("ask/on", bool(on))
        self.app.settings.sync()
        self._catcher.stop()
        self._key_note, self._lost = "", False
        if self._keys is not None:
            if on:
                self._back()
            else:
                self._keys.unregister(OWNER)
        self.changed.emit()

    @Slot(str, result=str)
    def setKey(self, keys: str) -> str:
        """(67.7) Another key: "" - heard from now on and kept in app.ini; else why not, in words - and the key before
        is heard as it was. Where no key is heard (a test's AFO, «Спросить AFO» off) it is kept for later."""
        before, listening = self.key, self._keys is not None and self.on
        if hotkeys.parse(keys) is None:
            said = tr("Нужна хотя бы одна из клавиш Ctrl, Alt, Shift, Win и ещё одна")
        elif hotkeys.parse(keys) == hotkeys.parse(str(self.app.settings.value("dictation/key", DICTATION_KEY))):
            said = tr("{key} — клавиша диктовки, выберите другую", key=keys)
        elif listening and self._keys.register(OWNER, keys) == "taken":
            said = tr("{key} занята другой программой — осталась {before}", key=keys, before=before)
        else:
            self.app.settings.setValue("ask/key", keys)
            self.app.settings.sync()
            said = ""
        if said and listening:
            self._lost = self._keys.register(OWNER, before) == "taken"
        elif not said:
            self._lost = False
        self._key_note = said
        self.changed.emit()
        return said

    @Slot()
    def catchKey(self) -> None:
        """(67.7) «Изменить…»: the next key pressed in the window, with its modifiers, becomes the overlay's
        (hotkeys.KeyCatcher); its own key is let go meanwhile."""
        if self._catcher.on:
            return
        self._key_note = ""
        if self._keys is not None:
            self._keys.unregister(OWNER)
        self._catcher.start()
        self.changed.emit()

    @Slot()
    def stopCatching(self) -> None:
        """The button pressed again, the page closed: the key as it was."""
        if self._catcher.on:
            self._catcher.stop()
            self._back()

    def _back(self) -> None:
        """The key as it was, heard again (when «Спросить AFO» is on and keys are heard here)."""
        if self._keys is not None and self.on:
            self._lost = self._keys.register(OWNER, self.key) == "taken"
            if self._lost:
                self._key_note = tr("{key} занята другой программой — выберите другую", key=self.key)
        self.changed.emit()

    def reader(self) -> grab.Reader:
        if self._reader is None:
            self._reader = grab.Reader()
        return self._reader

    def close(self) -> None:
        """AFO closes: its key given back, the reading thread let go."""
        self._catcher.stop()
        if self._keys is not None:
            self._keys.close()
            self._keys = None
        if self._reader is not None:
            self._reader.close()
            self._reader = None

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
        if action.startswith("prompt:"):  # (94.5) a saved request over the text selected: run at once (В2)
            action, words = "", self._prompt_words(action.removeprefix("prompt:"), words)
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

    def _prompt_words(self, prompt_id: str, typed: str) -> str:
        """A request's text for the overlay: {выделенное} is the text it sends anyway, the other fields take what the
        person typed in its field."""
        text = self.app.prompts_view.text_of(prompt_id)
        selected = tr("выделенное")

        def put(match) -> str:
            name = match.group(1).strip()
            return tr("текст ниже") if name == selected else (typed.strip() or name)

        return re.sub(r"\{([^{}\n]{1,40})\}", put, text).strip()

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
