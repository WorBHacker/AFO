"""Notices outside the window (stage 5, D21): a tray icon, and a Windows notification when an agent waits for the
user's answer or finishes its task while the window is not in front. Clicking the notification (or the icon) brings
the window forward with the chat that waits (its approval card on top). With no system tray (or offscreen) nothing
is shown.
"""

from __future__ import annotations

import sys
from collections.abc import Callable

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from common.i18n import tr

from . import brand

SHOW_MS = 10_000


def tray_icon() -> QIcon:
    """The notification area's icon: AFO's logo, as on the taskbar (app/ui/brand.py); in a Mac's menu bar - its lines
    as a template image the bar colours itself (M1.6)."""
    return brand.menu_bar_icon() if sys.platform == "darwin" else brand.icon()


class Notifier(QObject):
    """The tray icon and its notifications. `active` says whether the window is in front now."""

    opened = Signal()  # the user clicked a notice or the icon: show the window and the chat that waits

    def __init__(self, active: Callable[[], bool], parent: QObject | None = None):
        super().__init__(parent)
        self._active = active
        self.shown: list[tuple[str, str]] = []  # what was notified (tests read it; the tray may be absent)
        self.tray: QSystemTrayIcon | None = None
        self.stop_shown = False
        self._stop_agent: Callable[[], None] | None = None  # while the agent controls the computer (D41)
        self.quiet: Callable[[], bool] | None = None  # the quiet hours now (Q23): notices wait for the morning
        self.held: list[tuple[str, str]] = []
        self._morning = QTimer(self)
        self._morning.setInterval(60_000)
        self._morning.timeout.connect(self.flush)
        self._morning.start()
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(tray_icon(), self)
            self.tray.setToolTip("AFO")
            self.tray.activated.connect(self._clicked)
            self.tray.messageClicked.connect(self.opened.emit)
            self.tray.show()

    def notify(self, title: str, text: str) -> bool:
        """Shows a notice when the window is not in front (in front, the window says it itself)."""
        if self._active():
            return False
        if self.quiet is not None and self.quiet():
            self.held.append((title, text))
            return False
        self.shown.append((title, text))
        if self.tray is not None:
            self.tray.showMessage(title, text, QSystemTrayIcon.MessageIcon.Information, SHOW_MS)
        return True

    def use_menu(self, menu: QMenu) -> None:
        """The tray's menu (app/ui/tray.py, 43.3); kept by its maker - the tray does not own it."""
        if self.tray is not None:
            self.tray.setContextMenu(menu)

    def show_stop(self, shown: bool, stop: Callable[[], None]) -> None:
        """The tray's «stop» for the agent at the desktop (D41): there while it acts (the menu reads `stop_shown`)."""
        self.stop_shown = shown
        self._stop_agent = stop if shown else None

    def flush(self) -> None:
        """The quiet hours are over: what waited, as one notice."""
        if not self.held or (self.quiet is not None and self.quiet()):
            return
        held, self.held = self.held, []
        title, text = (
            held[-1] if len(held) == 1 else (tr("Пока были тихие часы: {count}", count=len(held)), held[-1][1])
        )
        self.notify(title, text)

    def stop_agent_now(self) -> None:
        if self._stop_agent is not None:
            self._stop_agent()

    def _clicked(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.opened.emit()

    def close(self) -> None:
        if self.tray is not None:
            self.tray.hide()
