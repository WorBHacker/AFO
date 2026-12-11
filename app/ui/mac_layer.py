"""A Mac's windows in the middle on macOS's own glass (Design.md, Д15.17; the user, 2026-12-11, of the working copy's
window: «что насчёт окон в самом ПО у них нет liqiud glass»).

All of AFO's window is one picture of Qt's, and AppKit's Liquid Glass is a view of its own: it cannot stand between
a dialog's words and the chat under the dialog while both are in that one picture. So on a Mac with Liquid Glass
(macOS 26 and later, the window drawn by Metal - where the side panel has the system's glass, Д15.16) the windows in
the middle - the settings, the budgets and their like, a question, a new name, the search - are drawn in a second
picture: a child window of Qt's over the whole of the main one, see-through, shown only while one of them is. Between
the two pictures, at each such window's place, stands a plate of Liquid Glass (mac_window.glass_plate): macOS itself
blurs and bends under it what the main picture draws there.

It is one window of macOS still: the same keyboard and input methods (the child's view is the first responder while
it is shown), the same press outside that closes, Esc, the menus opened from inside. Nothing here on Windows, on an
older macOS, on the processor's window or with `ui/macGlass=own`: `MacGlass.root` is null there, and the windows in
the middle stand in the window's own picture on its own glass (Frosted.qml), as before.

QML: `MacGlass.root` - the item to be the parent of a window in the middle (null - no layer); the ground of such a
window (Frosted.qml) says `stand(ground, radius, glass)` as the window is about to show and `leave(ground)` when it
is closed. A window that comes over another one of the layer gets no plate (`glass` false): the plate would lie under
both, and it keeps its own colour - as its live glass does (Д15.2).
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Property, QObject, QRectF, Qt, Signal, Slot
from PySide6.QtGui import QColor, QWindow
from PySide6.QtQuick import QQuickItem, QQuickWindow
from shiboken6 import Shiboken

from app.ui import mac_window

log = logging.getLogger(__name__)


class MacGlass(QObject):
    """The second picture over a Mac's window and the plates of macOS's glass under what stands in it."""

    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._window: QWindow | None = None
        self._layer: QQuickWindow | None = None
        self._dark = True
        self._standing: list[QQuickItem] = []  # the grounds of the windows shown in the layer now
        self._plates: list[tuple[QQuickItem, int, float]] = []  # a ground, its plate, its corners' radius
        self._closed = False

    @Property(QQuickItem, notify=changed)
    def root(self):
        """The item a window in the middle is the child of on a Mac with Liquid Glass; None - no layer."""
        return self._layer.contentItem() if self._layer is not None and Shiboken.isValid(self._layer) else None

    @property
    def layer(self) -> QQuickWindow | None:
        return self._layer if not self._closed else None

    def install(self, window: QWindow, dark: bool) -> bool:
        """The layer over `window`, hidden. False (and nothing made) where macOS has no Liquid Glass."""
        if self._layer is not None or not mac_window.liquid_glass() or mac_window._qt_view(window) is None:
            return False
        layer = QQuickWindow()
        layer.setColor(QColor(0, 0, 0, 0))  # see-through: an alpha channel is asked for with it
        layer.setFlags(Qt.WindowType.FramelessWindowHint)
        layer.setParent(window)  # a child window: a view of its own inside the window's, over its picture
        self._window, self._layer, self._dark = window, layer, dark
        self._fit()
        window.widthChanged.connect(self._fit)
        window.heightChanged.connect(self._fit)
        layer.frameSwapped.connect(self.follow)  # a window in the middle grows, fades in, changes its height
        self.changed.emit()
        return True

    def _fit(self) -> None:
        if self._layer is not None and not self._closed and self._window is not None:
            self._layer.setGeometry(0, 0, self._window.width(), self._window.height())
            self.follow()

    def set_dark(self, dark: bool) -> None:
        self._dark = dark
        for _ground, plate, _radius in self._plates:
            mac_window.plate_theme(plate, dark)

    @Slot(QQuickItem, float, bool)
    def stand(self, ground: QQuickItem, radius: float, glass: bool) -> None:
        """A window of the layer is about to show: `ground` is its ground. The layer shows and takes the keyboard;
        with `glass` a plate of macOS's glass is put under the ground."""
        if self._layer is None or self._closed or ground is None:
            return
        if not any(one is ground for one in self._standing):
            self._standing.append(ground)
        if not self._layer.isVisible():
            self._layer.show()
        self._layer.requestActivate()
        if glass and not any(one is ground for one, _plate, _radius in self._plates):
            plate = mac_window.glass_plate(self._window, dark=self._dark)
            if plate is not None:
                self._plates.append((ground, plate, radius))
        self.follow()

    @Slot(QQuickItem)
    def leave(self, ground: QQuickItem) -> None:
        """A window of the layer is closed: its plate goes; the last one - the layer hides, the keyboard is the
        main picture's again."""
        if self._layer is None or self._closed:
            return
        for one, plate, _radius in self._plates:
            if one is ground:
                mac_window.plate_drop(plate)
        self._plates = [kept for kept in self._plates if kept[0] is not ground]
        self._standing = [one for one in self._standing
                          if one is not ground and Shiboken.isValid(one) and one.isVisible()]  # fmt: skip
        if not self._standing and self._layer.isVisible():
            self._layer.hide()
            if self._window is not None and self._window.isVisible():
                self._window.requestActivate()

    @Slot()
    def follow(self) -> None:
        """Each plate where its ground is now, shown through as much as the ground is."""
        if self._layer is None or self._closed or not self._plates:
            return
        kept = []
        for ground, plate, radius in self._plates:
            if not Shiboken.isValid(ground):  # deleted without a word
                mac_window.plate_drop(plate)
                continue
            kept.append((ground, plate, radius))
            at = ground.mapRectToScene(QRectF(0, 0, ground.width(), ground.height()))
            alpha, item = 1.0, ground
            while item is not None:
                alpha *= item.opacity()
                item = item.parentItem()
            shown = ground.isVisible() and self._layer.isVisible()
            mac_window.plate_place(plate, (at.x(), at.y(), at.width(), at.height()), radius, alpha if shown else 0.0)
        self._plates = kept

    def said(self) -> dict:
        """The tests' look: whether there is a layer, whether it shows, how many stand in it, the plates."""
        here = self._layer is not None and not self._closed
        return {
            "layer": here,
            "shown": here and self._layer.isVisible(),
            "standing": len(self._standing),
            "plates": mac_window.plates(self._window) if here else [],
        }

    def close(self) -> None:
        """The window goes: the plates out, the layer hidden. The layer itself goes with the window, its parent - and
        `root` stays what it was till then: the windows in the middle are not moved to another parent on their way
        out (their places are counted from it)."""
        if self._layer is None or self._closed:
            return
        self._closed = True
        for _ground, plate, _radius in self._plates:
            mac_window.plate_drop(plate)
        self._plates, self._standing = [], []
        if Shiboken.isValid(self._layer):
            self._layer.frameSwapped.disconnect(self.follow)
            self._layer.hide()
