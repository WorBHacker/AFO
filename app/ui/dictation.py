"""Dictation into any program's field (68.5, Windows): the person holds the key (Ctrl+Alt+D unless app.ini says
another), speaks, lets go - the words heard go where their cursor stands, in the window that was in front when they
began (app/ui/grab.py). Or, in the «press» mode, a press begins and another ends it (the decision В2 of stage 68:
holding by default). The recording is the window's one microphone (app/ui/mic.py) - a dictation in the chat at the
same time is told «busy» - and is heard by the hub on this computer, then removed (68.2).

The mark at the bottom of the screen (DictationBadge.qml) says how it goes: «Говорите…» with the voice's level,
«Распознаю…», and a word that stays a moment - nothing heard, the text left in the clipboard and why.

app.ini: `dictation/key` - the key (Ctrl+Alt+D: «D» for dictation), `dictation/mode` - "hold" or "press"; both
chosen in Settings → «Голос» (68.6, SettingsVoiceSheet.qml): the key by pressing it (`catchKey`) - heard at once, or
refused in words and the one before kept. The key is heard while the window's process lives - in the tray too
(`QuickApp.listen_keys`, called by `python -m app` alone, and not in a test's AFO: LOCALCHAT_KEYS=off)."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QEvent, QObject, QSettings, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QCursor, QGuiApplication

from common.i18n import N_, tr

from . import grab, hotkeys
from .hotkeys import Hotkeys, is_down
from .mic import WORDS

if TYPE_CHECKING:
    from .controller import Controller

log = logging.getLogger("app.dictation")

KEY = "Ctrl+Alt+D"
MODES = ("hold", "press")
OWNER = "dictation"
SAID_MS = 3000  # a word on the mark stays this long
HELD_S = 3.0  # the words heard wait this long for the keys still held to be let go (`_put`)
LEFT = {"changed": N_("Окно сменилось — текст в буфере обмена, вставьте его Ctrl+V"),
        "elevated": N_("Программа запущена от администратора — текст в буфере обмена, вставьте его Ctrl+V"),
        "held": N_("Клавиши не отпущены — текст в буфере обмена, вставьте его Ctrl+V")}  # fmt: skip
# (68.6) a key caught: its modifiers as the window writes them, in this order
MODIFIERS = ((Qt.KeyboardModifier.ControlModifier, "Ctrl"), (Qt.KeyboardModifier.AltModifier, "Alt"),
             (Qt.KeyboardModifier.ShiftModifier, "Shift"), (Qt.KeyboardModifier.MetaModifier, "Win"))  # fmt: skip


class Dictation(QObject):
    changed = Signal()

    def __init__(self, app: Controller, settings: QSettings, *, keys: Hotkeys | None = None,
                 deliver: Callable[[str, int], str] | None = None, watch: Callable[[int], bool] = is_down):  # fmt: skip
        super().__init__(app)
        self.app = app
        self.settings = settings
        self._keys = keys
        self._watch = watch  # whether a key is held now (the tests' own)
        self._deliver = deliver or (lambda text, target: grab.deliver(text, target, app._clipboard(), watch=watch))
        self._place = [0, 0, 0]  # the mark's place: the middle and the bottom of the screen under the cursor, its width
        self._phase = ""  # "", "recording", "hearing", "said"
        self._words = ""
        self._target = 0  # the window in front when the dictation began
        self._catching = False  # (68.6) the next key pressed in the window becomes the dictation's
        self._note = ""  # (68.6) what is wrong with the key, for the page: taken by another program, not a key
        self._lost = False  # (68.6) the dictation's key is not heard: another program holds it
        self._quiet = QTimer(self, singleShot=True, interval=SAID_MS)
        self._quiet.timeout.connect(lambda: self._set("", ""))
        app.mic.finished.connect(self._recorded)
        app.mic.levelChanged.connect(self._level)
        if keys is not None:
            self._connect(keys)

    # --- what the mark shows ---

    @Property(str, notify=changed)
    def phase(self) -> str:
        return self._phase

    @Property(str, notify=changed)
    def words(self) -> str:
        return self._words

    @Property(float, notify=changed)
    def level(self) -> float:
        return self.app.mic.level if self._phase == "recording" else 0.0

    @Property(list, notify=changed)
    def place(self) -> list:
        return self._place

    @Property(str, notify=changed)
    def key(self) -> str:
        return str(self.settings.value("dictation/key", KEY) or KEY)

    @Property(str, notify=changed)
    def mode(self) -> str:
        mode = str(self.settings.value("dictation/mode", "hold"))
        return mode if mode in MODES else "hold"

    @Property(bool, constant=True)
    def available(self) -> bool:
        """Whether a key is heard from other programs here: Windows (a Mac's keys - 68.8)."""
        return hotkeys.WINDOWS

    @Property(bool, notify=changed)
    def catching(self) -> bool:
        return self._catching

    @Property(str, notify=changed)
    def keyNote(self) -> str:
        return self._note

    @Property(bool, notify=changed)
    def keyLost(self) -> bool:
        """The dictation's key is not heard now - the section's dot; a key refused while the one before still is heard
        is said (`keyNote`), with no dot."""
        return self._lost

    @Slot(str)
    def setMode(self, mode: str) -> None:
        """(68.6) «Держать и говорить» or «Нажать, сказать, нажать»."""
        if mode in MODES and mode != self.mode:
            self.settings.setValue("dictation/mode", mode)
            self.settings.sync()
            self.changed.emit()

    def _set(self, phase: str, words: str) -> None:
        if phase and not self._phase:  # the mark appears where the person looks: the screen under the cursor
            screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
            if screen is not None:
                free = screen.availableGeometry()
                self._place = [free.x() + free.width() // 2, free.y() + free.height(), free.width()]
        self._phase, self._words = phase, words
        self._quiet.stop()
        if phase == "said":
            self._quiet.start()
        self.changed.emit()

    def _say(self, words: str) -> None:
        self._set("said", words)

    def _level(self) -> None:
        if self._phase == "recording":
            self.changed.emit()

    # --- the key ---

    def listen(self) -> str:
        """The key heard from any program: "" - it is; else why not («taken», «unknown», «unavailable»)."""
        if self._keys is None:
            self._keys = Hotkeys(self, watch=self._watch)
            self._connect(self._keys)
        why = self._keys.register(OWNER, self.key)
        self._lost = why == "taken"
        if why == "taken":
            self.app.flash(tr("Клавиша диктовки {key} занята другой программой", key=self.key), error=True)
            self._note = tr("{key} занята другой программой — выберите другую", key=self.key)
            self.changed.emit()
        elif why == "unknown":
            log.warning("dictation/key %r is not a key AFO can listen to", self.key)
        return why

    def _connect(self, keys: Hotkeys) -> None:
        keys.pressed.connect(self._pressed)
        keys.released.connect(self._released)

    @Slot(str, result=str)
    def setKey(self, keys: str) -> str:
        """(68.6) Another key for the dictation: "" - heard from now on, and kept in app.ini; else why not, in words -
        and the key before is heard as it was. Where no key is heard (a test's AFO, LOCALCHAT_KEYS=off) it is kept
        for the next start."""
        before = self.key
        if hotkeys.parse(keys) is None:
            said = tr("Нужна хотя бы одна из клавиш Ctrl, Alt, Shift, Win и ещё одна")
        elif self._keys is not None and self._keys.register(OWNER, keys) == "taken":
            said = tr("{key} занята другой программой — осталась {before}", key=keys, before=before)
        else:
            self.settings.setValue("dictation/key", keys)
            self.settings.sync()
            said = ""
        if said and self._keys is not None:
            self._lost = self._keys.register(OWNER, before) == "taken"
        elif not said:
            self._lost = False
        self._note = said
        self.changed.emit()
        return said

    @Slot()
    def catchKey(self) -> None:
        """(68.6) «Изменить»: the next key pressed in the window, with its modifiers, becomes the dictation's
        (`eventFilter`). Its own key is let go meanwhile - pressed again, it would begin a dictation and not be
        caught."""
        if self._catching:
            return
        if self._phase == "recording":  # its key let go of below would never be heard let go: the recording dropped
            self.app.mic.cancel(OWNER)
            self._set("", "")
        self._catching, self._note = True, ""
        if self._keys is not None:
            self._keys.unregister(OWNER)
        QGuiApplication.instance().installEventFilter(self)
        self.changed.emit()

    @Slot()
    def stopCatching(self) -> None:
        """Esc, the button pressed again, the page closed: the key as it was."""
        if not self._catching:
            return
        self._catching = False
        QGuiApplication.instance().removeEventFilter(self)
        if self._keys is not None:
            self._lost = self._keys.register(OWNER, self.key) == "taken"
            if self._lost:
                self._note = tr("{key} занята другой программой — выберите другую", key=self.key)
        self.changed.emit()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """While a key is caught: no shortcut of the window's takes a key, the first one pressed that the dictation may
        have is taken with its modifiers (a modifier alone, an arrow, Enter - the next); Esc alone - as it was."""
        if not self._catching or event.type() not in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride):
            return False
        if event.type() == QEvent.Type.ShortcutOverride:
            event.accept()  # the key comes to the window as a press, which is caught below
            return True
        mods = event.modifiers()
        if event.key() == Qt.Key.Key_Escape and mods == Qt.KeyboardModifier.NoModifier:
            self.stopCatching()
            return True
        if name := hotkeys.named(event.nativeVirtualKey()):
            self._catching = False
            QGuiApplication.instance().removeEventFilter(self)
            self.setKey("+".join([*(shown for mod, shown in MODIFIERS if mods & mod), name]))
        return True

    def close(self) -> None:
        self.app.mic.cancel(OWNER)
        if self._catching:
            self._catching = False
            QGuiApplication.instance().removeEventFilter(self)
        if self._keys is not None:
            self._keys.close()

    def _pressed(self, name: str) -> None:
        if name != OWNER:
            return
        if self._phase == "recording":  # «press»: the second press ends it
            self.app.mic.stop(OWNER)
            return
        if self._phase == "hearing":
            return
        if self.app.client is None:
            self._say(tr("AFO не связана с хабом — диктовка недоступна"))
            return
        self._target = grab.foreground()
        why = self.app.mic.start(OWNER)
        if why:
            self._say(tr(WORDS[why]))
            return
        hint = (tr("Говорите… Отпустите {key}, когда закончите", key=self.key) if self.mode == "hold"
                else tr("Говорите… Нажмите {key} ещё раз, когда закончите", key=self.key))  # fmt: skip
        self._set("recording", hint)

    def _released(self, name: str) -> None:
        if name == OWNER and self.mode == "hold" and self._phase == "recording":
            self.app.mic.stop(OWNER)

    # --- heard, and put where the cursor stands ---

    def _recorded(self, owner: str, path: str, why: str) -> None:
        if owner != OWNER or self._phase != "recording":
            return
        if why == "short":
            self._say(tr("Держите {key}, пока говорите", key=self.key) if self.mode == "hold" else tr(WORDS[why]))
            return
        if why:
            self._say(tr(WORDS.get(why, WORDS["silent"])))
            return
        self._set("hearing", tr("Распознаю…"))
        client, target = self.app.client, self._target

        def hear() -> dict[str, Any]:
            try:
                return client.transcribe(path)
            finally:
                Path(path).unlink(missing_ok=True)  # not kept here either

        def heard(found: dict[str, Any]) -> None:
            text = " ".join(str(found.get("text") or "").split())
            if not text:
                self._say(tr(WORDS["silent"]))
                return
            self._put(text, target, time.monotonic() + HELD_S)

        def failed(error: Exception) -> None:
            self._say(str(error))

        self.app.bg.run(hear, heard, failed)

    def _put(self, text: str, target: int, until: float) -> None:
        """The words where the cursor stood - once the keys still held are let go (a keystroke with Ctrl or Alt held
        would be a shortcut), looked at again and again without stopping the window; held too long - the clipboard."""
        if grab.held(self._watch) and time.monotonic() < until:
            QTimer.singleShot(30, lambda: self._put(text, target, until))
            return
        how = self._deliver(text, target)
        if how in LEFT:
            self._say(tr(LEFT[how]))
        else:
            self._set("", "")
