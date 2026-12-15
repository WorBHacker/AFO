"""(66.3) The chats' own windows: one for each group of places that is not the main window's (`Controller.windows`).

A window is PaneWindow.qml made in a QML context of its own, a child of the root one: `Panes` there is its group
(app/ui/pane_group.py), `Chat`, `Goal`, `Sandbox`, `Tasks`, `ChatFolder`, `Mentions` - its active place's, following
it; its areas (app/ui/areas.py) have their own place's. What is everyone's - `App`, `Theme`, `Projects` - comes from the
root context as in the main window. `MacGlass` there is a layer never installed: a Mac's windows in the middle and its
menus stand on the main window's glass (66.9 gives each window its own).

Of Windows each gets what the main window has: its edges and corners to snap to and Win+arrows (snap.py), the system's
rounded corners and shadow; not its glass - the desktop shows under the main window's side panel, and this one has
none. «Поверх всех» is Windows' topmost, set on the window itself: Qt's own flag for it gave the window new styles and
took the snapping's away (2026-12-15, a frameless window on Windows 11). Its place and size are kept in its group for
the next run and put back only where a screen still is; a new one opens a little right of and below the main window,
on its screen.
"""

from __future__ import annotations

import ctypes
import logging
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QPoint, QRect, Qt, QUrl
from PySide6.QtGui import QGuiApplication, QWindow
from PySide6.QtQml import QQmlComponent, QQmlContext, QQmlEngine
from PySide6.QtQuick import QQuickWindow
from shiboken6 import Shiboken

from . import snap
from .areas import WINDOWS_OWN, place_names
from .mac_layer import MacGlass

if TYPE_CHECKING:
    from .controller import Controller
    from .pane_group import PaneGroup

log = logging.getLogger("app.ui")

HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010
CASCADE = 48  # each new window this many points right of and below the one before it
SIZE = (760, 820)


def native_windows() -> bool:
    """Windows itself draws the windows (not the tests' offscreen ones)."""
    return sys.platform == "win32" and QGuiApplication.platformName() == "windows"


def pin(window: QWindow, on: bool) -> None:
    """«Поверх всех» on or off."""
    if native_windows():
        where, keep = (HWND_TOPMOST if on else HWND_NOTOPMOST), SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
        ctypes.windll.user32.SetWindowPos(int(window.winId()), where, 0, 0, 0, 0, keep)
    else:
        window.setFlag(Qt.WindowType.WindowStaysOnTopHint, on)


def pinned(window: QWindow) -> bool:
    """Whether the window stands over the others now (the tests read it)."""
    if native_windows():
        user32 = ctypes.windll.user32
        user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        return bool(user32.GetWindowLongPtrW(int(window.winId()), -20) & 0x8)  # GWL_EXSTYLE, WS_EX_TOPMOST
    return bool(window.flags() & Qt.WindowType.WindowStaysOnTopHint)


def screen_keeps(geometry: list[int]) -> bool:
    """A screen is still where the window stood: its title's middle is on one."""
    x, y, w, _h = geometry
    return QGuiApplication.screenAt(QPoint(x + w // 2, y + 20)) is not None


class ChatWindows(QObject):
    def __init__(self, app: QGuiApplication, engine: QQmlEngine, controller: Controller, source: Path,
                 main: Callable[[], QWindow | None]):  # fmt: skip
        super().__init__(controller)
        self.app = app
        self.engine = engine
        self.controller = controller
        self.source = source
        self._main = main  # the main window, beside which a new one opens
        self._component: QQmlComponent | None = None
        self.windows: dict[PaneGroup, QQuickWindow] = {}
        self._contexts: dict[PaneGroup, QQmlContext] = {}
        self._snaps: dict[PaneGroup, snap.SnapFrame] = {}
        # the windows closed: held here till AFO closes. Let go at once, the window went later (deleteLater) - and with
        # its Python side gone first, a sweep of Python's garbage after it crashed AFO (access violation; 2026-12-15,
        # about every other run of the window's tests: a window closed by its cross, then any garbage sweep)
        self._closed: list[QQuickWindow] = []
        self._layer = MacGlass(self)  # never installed: no picture of its own (66.9)
        controller.windowOpened.connect(self.open)
        controller.windowClosing.connect(self.close)
        controller.windowRaised.connect(self.bring)

    def component(self) -> QQmlComponent:
        if self._component is None:
            self._component = QQmlComponent(self.engine, QUrl.fromLocalFile(str(self.source)), self)
            if self._component.isError():
                raise RuntimeError("; ".join(e.toString() for e in self._component.errors()))
        return self._component

    def open(self, group: PaneGroup) -> None:
        """Its window: made, placed where it stood (or beside the main one), shown and active."""
        from .main import native_frame_touches  # main.py makes this list

        context = QQmlContext(self.engine.rootContext())
        context.setContextProperty("Panes", group)
        context.setContextProperty("MacGlass", self._layer)
        self._contexts[group] = context
        self._follow(group)
        component = self.component()
        window = component.beginCreate(context)
        if not isinstance(window, QQuickWindow):
            said = "; ".join(e.toString() for e in component.errors())
            raise RuntimeError(f"PaneWindow.qml did not make a window: {said}")
        context.setParent(window)  # it goes with the window, after it: no binding reads a context gone
        component.completeCreate()
        self.windows[group] = window
        if QQuickWindow.sceneGraphBackend() != "software":  # drawn by graphics: its video memory back while hidden
            window.setPersistentGraphics(False)
            window.setPersistentSceneGraph(False)
        self._place(window, group)
        native_frame_touches(window)  # the system's rounded corners and shadow
        frame = snap.install(self.app, window)
        if frame is not None:
            self._snaps[group] = frame
        group.activeChanged.connect(lambda: self._follow(group))
        group.pinnedChanged.connect(lambda: self._pinned(group))
        for moved in (window.xChanged, window.yChanged, window.widthChanged, window.heightChanged,
                      window.visibilityChanged):  # fmt: skip
            moved.connect(lambda _value, g=group: self._moved(g))
        if group.maximized:
            window.showMaximized()
        else:
            window.show()
        if group.pinned:
            pin(window, True)
        window.raise_()
        window.requestActivate()

    def _follow(self, group: PaneGroup) -> None:
        """The window's own `Chat` and its views: its active place's - its menus and sheets serve it."""
        context = self._contexts.get(group)
        if context is None or group.active is None:
            return
        for name, value in place_names(group.active).items():
            if name not in WINDOWS_OWN:  # each area has its card; the window itself shows none
                context.setContextProperty(name, value)

    def _place(self, window: QQuickWindow, group: PaneGroup) -> None:
        if len(group.geometry) == 4 and screen_keeps(group.geometry):
            window.setGeometry(*group.geometry)
            return
        main = self._main()
        screen = (main.screen() if main is not None else None) or QGuiApplication.primaryScreen()
        room = screen.availableGeometry() if screen is not None else QRect(0, 0, *SIZE)
        width, height = min(SIZE[0], room.width()), min(SIZE[1], room.height())
        start = main.geometry().topLeft() if main is not None else room.topLeft()
        step = CASCADE * len(self.windows)
        x = min(max(room.left(), start.x() + CASCADE + step), room.right() - width)
        y = min(max(room.top(), start.y() + CASCADE + step), room.bottom() - height)
        window.setGeometry(x, y, width, height)

    def _moved(self, group: PaneGroup) -> None:
        """Moved, resized, maximized: kept in its group for the next run (a maximized one keeps its normal place)."""
        window = self.windows.get(group)
        if window is None or not Shiboken.isValid(window) or not window.isVisible():
            return
        group.maximized = window.visibility() == QWindow.Visibility.Maximized
        if window.visibility() == QWindow.Visibility.Windowed:
            g = window.geometry()
            group.geometry = [g.x(), g.y(), g.width(), g.height()]
        self.controller.places_changed()

    def _pinned(self, group: PaneGroup) -> None:
        window = self.windows.get(group)
        if window is not None and Shiboken.isValid(window):
            pin(window, group.pinned)

    def bring(self, group: PaneGroup) -> None:
        """A chat open there was asked for: the window forward, as it was left."""
        window = self.windows.get(group)
        if window is None or not Shiboken.isValid(window):
            return
        if window.visibility() == QWindow.Visibility.Minimized:
            window.showNormal()
        window.show()
        window.raise_()
        window.requestActivate()

    def close(self, group: PaneGroup) -> None:
        """Its places are gone: the window goes - before them (`Controller.close_window`)."""
        self._contexts.pop(group, None)
        frame = self._snaps.pop(group, None)
        if frame is not None:
            self.app.removeNativeEventFilter(frame)
        window = self.windows.pop(group, None)
        if window is not None and Shiboken.isValid(window):
            window.hide()
            window.deleteLater()
            self._closed.append(window)

    def window_of(self, number: int) -> QQuickWindow | None:
        """A chat's own window by its group's number (the dialogs' frozen glass, ground.Frost)."""
        found = next((w for g, w in self.windows.items() if g.key == number), None)
        return found if found is not None and Shiboken.isValid(found) else None

    def front(self) -> bool:
        """One of them is the active window now."""
        return any(Shiboken.isValid(w) and w.isVisible() and w.isActive() for w in self.windows.values())

    def dispose(self) -> None:
        """AFO closes: every window goes now, before the engine - their groups stay, kept for the next run."""
        for frame in self._snaps.values():
            self.app.removeNativeEventFilter(frame)
        self._snaps.clear()
        self._contexts.clear()
        windows, self.windows = list(self.windows.values()), {}
        for window in windows:
            if Shiboken.isValid(window):
                window.hide()
                Shiboken.delete(window)
        for window in self._closed:  # closed, not gone yet: now, before the engine; held still (see `_closed`)
            if Shiboken.isValid(window):
                Shiboken.delete(window)
