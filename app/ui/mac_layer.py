"""A Mac's windows in the middle and its menus on macOS's own glass (Design.md, Д15.17, Д15.18; the user, 2026-12-11,
of the working copy's window: «что насчёт окон в самом ПО у них нет liqiud glass», and 2026-12-12, asked whether the
menus and the capsule's list are next: «Да, сделай меню»).

All of AFO's window is one picture of Qt's, and AppKit's Liquid Glass is a view of its own: it cannot stand between
a dialog's words and the chat under the dialog while both are in that one picture. So on a Mac with Liquid Glass
(macOS 26 and later, the window drawn by Metal - where the side panel has the system's glass, Д15.16) what stands
over the window is drawn in pictures of its own, over the whole of the main one, see-through, each shown only while
something stands in it. Under each thing that stands there lies a plate of Liquid Glass (mac_window.glass_plate):
macOS itself blurs and bends under it what lies below.

Two such pictures, the second over the first:

- the windows in the middle - the settings, the budgets and their like, a question, a new name, the search: a child
  window of Qt's, a view inside the main window's own. While one is shown the keyboard is this picture's (its view
  is the first responder: typing, input methods, Esc) - it is one window of macOS still. The plates lie between the
  two pictures. A window that comes over another one of this picture gets no plate: the plate would lie under both,
  and it keeps its own colour - as its live glass does (Д15.2).
- the menus and the lists under the capsule: a window of its own that rides the main one (mac_window.ride) - it
  keeps its place over it and moves with it. A plate inside the main window cannot be a menu's glass over the side
  panel: one glass does not see through another in the same window, and the menu there was a dark plate; under a
  window of its own macOS blurs all that is behind it, the side panel's glass too. This picture never takes the
  keyboard - a menu does not on any system: what is typed goes where it went, the main window stays the one in
  use. A menu opened from a window in the middle has that window under its glass.
  While a menu is shown the picture covers the window: a press beside the menu closes the menu and does no more,
  as a Mac's own menus do. So only what a press outside closes stands here - a question that stays until answered
  (the new program's) would hold the whole window, and keeps its place in the window's own picture. Should a press
  reach one of the pictures below all the same, the menus are told (`pressedBeside`) and close: none is left open
  over a window that is being worked in.

Nothing here on Windows, on an older macOS, on the processor's window or with
`ui/macGlass=own`: `MacGlass.root` and `MacGlass.menus` are null there, and all of it stands in the window's own
picture on its own glass (Frosted.qml, MenuPopup.qml, CapsulePopup.qml), as before.

QML: `MacGlass.root` - the item to be the parent of a window in the middle (null - no such picture); its ground
(Frosted.qml) says `stand(ground, radius, glass)` as the window is about to show and `leave(ground)` when it is
closed. `MacGlass.menus` - the same for a menu: `hang(ground, radius)` and `drop(ground)`; `pressedBeside()` tells
it to close. The three pictures lie point over point: a place in one is the same place in another.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Property, QEvent, QObject, QRectF, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QWindow
from PySide6.QtQuick import QQuickItem, QQuickWindow
from shiboken6 import Shiboken

from app.ui import mac_window

log = logging.getLogger(__name__)


class _Picture:
    """One picture over the window's own: its child window, what stands in it now, the plates under that."""

    def __init__(self, keys: bool, own: bool):
        self.keys = keys  # the keyboard is its own while it is shown
        self.own = own  # a window of macOS of its own, riding the main one; else a view inside the main window
        self.window: QQuickWindow | None = None
        self.standing: list[QQuickItem] = []  # the grounds of what is shown in it now
        self.plates: list[tuple[QQuickItem, int, float]] = []  # a ground, its plate, its corners' radius

    def item(self) -> QQuickItem | None:
        return self.window.contentItem() if self.window is not None and Shiboken.isValid(self.window) else None


class MacGlass(QObject):
    """The pictures over a Mac's window and the plates of macOS's glass under what stands in them."""

    changed = Signal()
    pressedBeside = Signal()  # a press in a picture under the menus' while a menu is shown

    def __init__(self, parent=None):
        super().__init__(parent)
        self._window: QWindow | None = None
        self._windows = _Picture(keys=True, own=False)  # the windows in the middle (Д15.17)
        self._menus = _Picture(keys=False, own=True)  # the menus and the lists under the capsule (Д15.18)
        self._dark = True
        self._closed = False

    @Property(QQuickItem, notify=changed)
    def root(self):
        """The item a window in the middle is the child of on a Mac with Liquid Glass; None - no such picture."""
        return self._windows.item()

    @Property(QQuickItem, notify=changed)
    def menus(self):
        """The item a menu is the child of on a Mac with Liquid Glass; None - no such picture."""
        return self._menus.item()

    @property
    def layer(self) -> QQuickWindow | None:
        return self._windows.window if not self._closed else None

    @property
    def menu_layer(self) -> QQuickWindow | None:
        return self._menus.window if not self._closed else None

    def install(self, window: QWindow, dark: bool) -> bool:
        """The pictures over `window`, hidden. False (and nothing made) where macOS has no Liquid Glass."""
        if self._windows.window is not None or not mac_window.liquid_glass() or mac_window._qt_view(window) is None:
            return False
        self._window, self._dark = window, dark
        for picture in (self._windows, self._menus):
            made = QQuickWindow()
            made.setColor(QColor(0, 0, 0, 0))  # see-through: an alpha channel is asked for with it
            flags = Qt.WindowType.FramelessWindowHint
            if not picture.keys:
                flags |= Qt.WindowType.WindowDoesNotAcceptFocus  # a press on a menu does not take the keyboard
            if picture.own:
                made.setFlags(flags | Qt.WindowType.NoDropShadowWindowHint)
                made.setTransientParent(window)  # the main window's own: never the program's main window itself
            else:
                made.setFlags(flags)
                made.setParent(window)  # a child window: a view of its own inside the window's, over its picture
            made.frameSwapped.connect(self.follow)  # what stands in it grows, fades in, changes its height
            picture.window = made
        self._fit()
        for moved in (window.xChanged, window.yChanged, window.widthChanged, window.heightChanged):
            moved.connect(self._fit)
        self.changed.emit()
        return True

    def _fit(self) -> None:
        if self._closed or self._window is None:
            return
        for picture in (self._windows, self._menus):
            if picture.window is None:
                continue
            if picture.own:  # on the screen where the main window's picture is, point over point
                picture.window.setGeometry(self._window.geometry())
            else:
                picture.window.setGeometry(0, 0, self._window.width(), self._window.height())
        self.follow()

    def _watch(self, on: bool) -> None:
        """The pictures under the menus' are watched for a press while a menu is shown, and only then."""
        for under in (self._window, self._windows.window):
            if under is not None and Shiboken.isValid(under):
                if on:
                    under.installEventFilter(self)
                else:
                    under.removeEventFilter(self)

    def eventFilter(self, watched, event) -> bool:
        """A press in the window's own picture or in the windows' while a menu is shown: the menus close. The
        menus' picture covers both and takes every press itself - this is for the press that comes all the same."""
        if event.type() == QEvent.Type.MouseButtonPress and self._menus.standing and not self._closed:
            self.pressedBeside.emit()
        return False

    def set_dark(self, dark: bool) -> None:
        self._dark = dark
        for picture in (self._windows, self._menus):
            for _ground, plate, _radius in picture.plates:
                mac_window.plate_theme(plate, dark)

    def _show(self, picture: _Picture, ground: QQuickItem, radius: float, glass: bool) -> None:
        if picture.window is None or self._closed or ground is None:
            return
        if not any(one is ground for one in picture.standing):
            picture.standing.append(ground)
            ground.destroyed.connect(self._gone)  # deleted while shown (a row's menu, the row gone): see _gone
        if not picture.window.isVisible():
            if picture.own:
                picture.window.setGeometry(self._window.geometry())
                self._watch(True)
            picture.window.show()
        if picture.own:
            mac_window.ride(picture.window, self._window)
            # shown, a window as large as the screen comes out smaller than asked (Qt keeps a new window some
            # points inside the screen): asked again once it is there, it takes the main window's place whole
            if picture.window.geometry() != self._window.geometry():
                picture.window.setGeometry(self._window.geometry())
        if picture.keys:
            picture.window.requestActivate()
        if glass and not any(one is ground for one, _plate, _radius in picture.plates):
            if picture.own:  # under all of its own window's picture: macOS blurs what is behind that window
                plate = mac_window.glass_plate(picture.window, dark=self._dark, behind=True)
            else:  # inside the main window's view, between its picture and this one
                plate = mac_window.glass_plate(self._window, dark=self._dark)
            if plate is not None:
                picture.plates.append((ground, plate, radius))
        self.follow()

    def _hide(self, picture: _Picture, ground: QQuickItem) -> None:
        if picture.window is None or self._closed:
            return
        for one, plate, _radius in picture.plates:
            if one is ground or not Shiboken.isValid(one):
                mac_window.plate_drop(plate)
        picture.plates = [kept for kept in picture.plates if kept[0] is not ground and Shiboken.isValid(kept[0])]
        stays = []
        for one in picture.standing:
            if one is not ground and Shiboken.isValid(one) and one.isVisible():
                stays.append(one)
            elif Shiboken.isValid(one):  # shown again, it is listened to anew: one word of its end, not many
                one.destroyed.disconnect(self._gone)
        picture.standing = stays
        if not picture.standing and picture.window.isVisible():
            if picture.own:
                self._watch(False)
                mac_window.alight(picture.window)
            picture.window.hide()
            if picture.keys and self._window is not None and self._window.isVisible():
                self._window.requestActivate()

    @Slot()
    def _gone(self) -> None:
        """Something that stood in a picture is being deleted without a word of its closing. Once it is gone (not
        now: it is half taken apart), it stands there no more - a picture left shown with nothing in it would cover
        the window and take every press."""
        QTimer.singleShot(0, self._prune)

    @Slot()
    def _prune(self) -> None:
        if self._closed:
            return
        for picture in (self._windows, self._menus):
            if picture.window is None or not Shiboken.isValid(picture.window):
                continue
            if not all(Shiboken.isValid(one) for one in picture.standing):
                self._hide(picture, None)

    @Slot(QQuickItem, float, bool)
    def stand(self, ground: QQuickItem, radius: float, glass: bool) -> None:
        """A window in the middle is about to show: `ground` is its ground. Its picture shows and takes the
        keyboard; with `glass` a plate of macOS's glass is put under the ground."""
        self._show(self._windows, ground, radius, glass)

    @Slot(QQuickItem)
    def leave(self, ground: QQuickItem) -> None:
        """A window in the middle is closed: its plate goes; the last one - its picture hides, the keyboard is
        the main picture's again."""
        self._hide(self._windows, ground)

    @Slot(QQuickItem, float)
    def hang(self, ground: QQuickItem, radius: float) -> None:
        """A menu is about to show: `ground` is its ground. The menus' picture shows over all the rest, a plate of
        macOS's glass under the ground; the keyboard stays where it was."""
        self._show(self._menus, ground, radius, True)

    @Slot(QQuickItem)
    def drop(self, ground: QQuickItem) -> None:
        """A menu is closed: its plate goes; the last one - the menus' picture hides."""
        self._hide(self._menus, ground)

    @Slot()
    def follow(self) -> None:
        """Each plate where its ground is now, shown through as much as the ground is."""
        if self._closed:
            return
        for picture in (self._windows, self._menus):
            if picture.window is None or not picture.plates:
                continue
            kept = []
            for ground, plate, radius in picture.plates:
                if not Shiboken.isValid(ground):  # deleted without a word
                    mac_window.plate_drop(plate)
                    continue
                kept.append((ground, plate, radius))
                at = ground.mapRectToScene(QRectF(0, 0, ground.width(), ground.height()))
                alpha, item = 1.0, ground
                while item is not None:
                    alpha *= item.opacity()
                    item = item.parentItem()
                shown = ground.isVisible() and picture.window.isVisible()
                mac_window.plate_place(plate, (at.x(), at.y(), at.width(), at.height()), radius,
                                       alpha if shown else 0.0)  # fmt: skip
            picture.plates = kept

    def said(self) -> dict:
        """The tests' look: whether there are the pictures, whether each shows, how many stand in each, the plates
        of each (back to front), whether the menus' window rides the main one."""
        here = self._windows.window is not None and not self._closed
        return {
            "layer": here,
            "shown": here and self._windows.window.isVisible(),
            "standing": len(self._windows.standing),
            "plates": mac_window.plates(self._window) if here else [],
            "menus": here and self._menus.window.isVisible(),
            "hanging": len(self._menus.standing),
            "menu plates": mac_window.plates(self._menus.window, behind=True) if here else [],
            "rides": here and mac_window.rides(self._menus.window, self._window),
        }

    def close(self) -> None:
        """The window goes: the plates out, the pictures hidden. `root` and `menus` stay what they were: what
        stands over the window is not moved to another parent on its way out (its place is counted from them). The
        windows' picture goes with the main window, its parent; the menus' - with this object."""
        if self._windows.window is None or self._closed:
            return
        self._closed = True
        for picture in (self._windows, self._menus):
            for _ground, plate, _radius in picture.plates:
                mac_window.plate_drop(plate)
            picture.plates, picture.standing = [], []
            if Shiboken.isValid(picture.window):
                picture.window.frameSwapped.disconnect(self.follow)
                if picture.own and picture.window.isVisible():
                    self._watch(False)
                    mac_window.alight(picture.window)
                picture.window.hide()

    def dispose(self) -> None:
        """After close(), once the engine is gone and nothing is drawn in the pictures: the menus' window, nobody's
        child, goes now - not when Python gets to it, after the program's own end."""
        if not self._closed:
            return
        menus, self._menus.window, self._windows.window = self._menus.window, None, None
        if menus is not None and Shiboken.isValid(menus):
            Shiboken.delete(menus)
