"""The agent at the desktop, seen by the person (stage 9.6, D41): while an autonomous run controls a window, the window
gets a frame around it and, above it, a bar - who acts, in what program, and «Стоп»; Ctrl+Alt+End stops it from
anywhere (a Mac: ⌃⌥⌘., `app/ui/computer_view_mac.py`), and so does the tray's menu. The person's own input pauses the
agent (the hub says so: a flash here).

The hub gives the window's place in real pixels (it is DPI-aware); Qt places windows in its own units, so the place
is turned into those for the screen it is on. Between the agent's steps the person may move or resize the window:
the frame follows it on its own (the window's place is read here many times a second while the agent acts) and is
hidden while the window is minimized. A Mac counts places in points, the hub's and Qt's alike: nothing is scaled.
"""

from __future__ import annotations

import ctypes
import logging
import sys
from collections.abc import Callable
from ctypes import wintypes
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication, QWindow

from common.i18n import tr

from .hotkeys import Hotkeys

if TYPE_CHECKING:
    from .controller import Controller

log = logging.getLogger("app.ui.computer_view")

MAC = sys.platform == "darwin"
STOP_KEYS = "⌃⌥⌘." if MAC else "Ctrl+Alt+End"
FOLLOW_MS = 33  # the frame follows its window this often while the agent acts


def logical_rect(x: int, y: int, w: int, h: int, screens: list[tuple[int, int, int, int, float]],
                 points: bool = False) -> list[int]:  # fmt: skip
    """A rectangle in real pixels as Qt places it: `screens` - each screen's (x, y, width, height) in Qt's units and
    its scale. Qt keeps a screen's top left corner in real pixels and scales the rest. `points`: a Mac's rectangle -
    in points already, as Qt's."""
    if points:
        return [x, y, w, h]
    cx, cy = x + w // 2, y + h // 2
    for sx, sy, sw, sh, scale in screens:
        if sx <= cx < sx + sw * scale and sy <= cy < sy + sh * scale:
            return [round(sx + (x - sx) / scale), round(sy + (y - sy) / scale), round(w / scale), round(h / scale)]
    return [x, y, w, h]


def window_place(hwnd: int) -> tuple[int, int, int, int] | None:
    """Where a window is now, as the person sees it (DWM's frame bounds, real pixels); None when it is gone or
    minimized. A Mac: the window server's list, `hwnd` - the window's number."""
    if MAC:
        from .computer_view_mac import window_place as on_a_mac

        return on_a_mac(hwnd)
    if sys.platform != "win32" or not hwnd:
        return None
    user32 = ctypes.windll.user32
    handle = wintypes.HWND(hwnd)
    if not user32.IsWindow(handle) or user32.IsIconic(handle):
        return None
    rect = wintypes.RECT()
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(handle, 9, ctypes.byref(rect), ctypes.sizeof(rect)):
        user32.GetWindowRect(handle, ctypes.byref(rect))  # DWMWA_EXTENDED_FRAME_BOUNDS refused: the whole rectangle
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def qt_screens() -> list[tuple[int, int, int, int, float]]:
    out = []
    for screen in QGuiApplication.screens():
        g = screen.geometry()
        out.append((g.x(), g.y(), g.width(), g.height(), screen.devicePixelRatio()))
    return out


class ComputerView(QObject):
    changed = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._run = ""
        self._program = ""
        self._title = ""
        self._rect: list[int] = [0, 0, 0, 0]
        self._hwnd = 0
        self._hidden = False  # the window is minimized: no frame around nothing
        self.place: Callable[[int], tuple[int, int, int, int] | None] = window_place  # tests give their own
        self._follow_timer = QTimer(self)
        self._follow_timer.setInterval(FOLLOW_MS)
        self._follow_timer.timeout.connect(self.follow)

    @Property(bool, notify=changed)
    def active(self) -> bool:
        return bool(self._run)

    @Property(bool, notify=changed)
    def shown(self) -> bool:
        """The frame is drawn: the agent acts and its window is on screen."""
        return bool(self._run) and not self._hidden

    @Slot()
    def follow(self) -> None:
        """The frame to where the window is now (moved or resized by the person between the agent's steps)."""
        place = self.place(self._hwnd)
        hidden = place is None
        rect = logical_rect(*place, qt_screens(), points=MAC) if place else self._rect
        if rect != self._rect or hidden != self._hidden:
            self._rect, self._hidden = rect, hidden
            self.changed.emit()

    @Property(list, notify=changed)
    def frame(self) -> list:
        return self._rect

    @Property(str, notify=changed)
    def text(self) -> str:
        if self._program:
            return tr("Агент управляет компьютером · {program}", program=self._program)
        return tr("Агент управляет компьютером")

    @Property(str, constant=True)
    def stopKeys(self) -> str:
        return STOP_KEYS

    @Slot()
    def stop(self) -> None:
        """«Стоп»: the run is cancelled; the frame goes when the hub says the hold is released."""
        run = self._run
        if not run or self.app.client is None:
            return
        self.app.flash(tr("Агент остановлен: он больше ничего не нажмёт"))
        self.app._call(lambda: self.app.client.cancel_run(run), None, lambda e: self.app.show_error(str(e)))

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "computer.control":
            window = payload.get("window") or {}
            rect = window.get("rect") or [0, 0, 0, 0]
            self._run = str(payload.get("run_id") or "")
            self._program = str(payload.get("program") or "")
            self._title = str(window.get("title") or "")
            self._hwnd = int(window.get("id") or 0)
            self._rect = logical_rect(*[int(v) for v in rect[:4]], qt_screens(), points=MAC)
            self._hidden = False
            if not self._follow_timer.isActive():
                self._follow_timer.start()
            self.changed.emit()
        elif kind == "computer.released" and payload.get("run_id") == self._run:
            self._run, self._program, self._title, self._hwnd = "", "", "", 0
            self._follow_timer.stop()
            self.changed.emit()
        elif kind == "computer.paused":
            self.app.flash(tr("Агент ждёт: вы работаете за компьютером — он продолжит, когда вы отпустите мышь"))


class StopKey(QObject):
    """Ctrl+Alt+End from anywhere stops the agent (D41) - one of the shared keys (app/ui/hotkeys.py; 67.1): a window
    of keys of its own, so it is heard with AFO's window hidden in the tray too, and on only while the agent controls
    the computer. Taken by another program - said in the log: «Стоп» works from the frame and the tray. `keys` - the
    tests' own key in place of Ctrl+Alt+End."""

    def __init__(self, view: ComputerView, *, keys: str = STOP_KEYS):
        super().__init__(view)
        self._view = view
        self._combo = keys
        self._keys = Hotkeys(self)
        self._keys.pressed.connect(lambda name: view.stop() if name == "stop" else None)
        self.on = False
        view.changed.connect(lambda: self.set_on(view.active))

    def set_on(self, on: bool) -> None:
        if on == self.on:
            return
        if on and self._keys.register("stop", self._combo):
            log.warning("%s is taken by another program: «Стоп» works from the frame and the tray", self._combo)
            return
        if not on:
            self._keys.unregister("stop")
        self.on = on

    def press(self) -> None:
        """A press as Windows tells it (the tests: no key is touched)."""
        self._keys.press("stop")

    def close(self) -> None:
        self._keys.close()
        self.on = False


def keep_frame_shown(root: QObject) -> None:
    """A Mac: the frame and the bar (Qt's Tool windows - a Mac's panels) stay on screen while another program is in
    front - they would hide with AFO's own window not in front."""
    if not MAC:
        return
    from .computer_view_mac import keep_shown

    for name in ("agentFrame", "agentBar"):
        if (window := root.findChild(QWindow, name)) is not None:
            keep_shown(window)


def install_stop_key(app: QGuiApplication, window: QWindow | None, view: ComputerView) -> Any:
    """The stop key from anywhere, on only while the agent acts: Windows' Ctrl+Alt+End (a shared key of its own
    window, 67.1 - `window` is not needed for it), a Mac's ⌃⌥⌘."""
    if MAC:
        from .computer_view_mac import MacStopKey

        mac_key = MacStopKey(view.stop)
        view.changed.connect(lambda: mac_key.set_on(view.active))
        return mac_key
    if sys.platform != "win32":
        return None
    return StopKey(view)
