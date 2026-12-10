"""Starts the QML window - drawn as graphics.py chooses (Design.md, Д6), a video decoded by the CPU (48.12) -, the
theme, the controller, the hub connection. Window size and place are remembered between runs.
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QProcess, QSettings, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QWindow
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow, QSGRendererInterface
from shiboken6 import Shiboken

from app.hub_client import HubError
from common import crashes
from common.paths import DataPaths

from . import mac_window, snap, video_surface
from .computer_view import install_stop_key, keep_frame_shown
from .controller import Controller
from .ground import Frost, GroundProvider
from .icons import IconProvider
from .live import Live, LiveProvider
from .notify import Notifier
from .scenes import SceneProvider
from .theme import GLASS_DEFAULT, Theme
from .tray import TrayMenu

if TYPE_CHECKING:
    from app.single import Single

log = logging.getLogger("app.ui")
QML_DIR = Path(__file__).parent / "qml"
VIDEO_DECODING_ENV = "QT_FFMPEG_DECODING_HW_DEVICE_TYPES"  # Qt Multimedia's FFmpeg: the devices it may decode on


def use_software_rendering() -> None:
    """The processor draws: Qt's software scene graph (D3) - the tests' and the shots' drawing, and AFO's where
    graphics.py says so. Must run before the first Qt Quick window exists. A video is decoded by the CPU too (48.12):
    Qt's FFmpeg would take the card (d3d11va) - VRAM and its decoder are the models' and the games' - and the window
    +178 MiB instead of +74 with the 960×960 clip playing. "," is a list of no devices: an empty value Windows drops,
    and "none" Qt warns of in the log at each start («Unknown hw device type»). One the person set stays."""
    QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Software)
    os.environ.setdefault(VIDEO_DECODING_ENV, ",")


def native_frame_touches(window: QWindow) -> None:
    """A frameless window on Windows 11 still gets the system's rounded corners and its shadow."""
    if sys.platform != "win32":
        return
    try:
        hwnd = int(window.winId())
        dwm = ctypes.windll.dwmapi
        round_corners = ctypes.c_int(2)  # DWMWCP_ROUND
        refused = dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(round_corners), ctypes.sizeof(round_corners))

        class Margins(ctypes.Structure):
            _fields_ = [
                ("left", ctypes.c_int),
                ("right", ctypes.c_int),
                ("top", ctypes.c_int),
                ("bottom", ctypes.c_int),
            ]

        refused = refused or dwm.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(Margins(0, 0, 0, 1)))  # the shadow
        if refused:  # an HRESULT: Windows 10 has no rounded corners, for one
            log.info("DWM refused a window touch: 0x%08x", refused & 0xFFFFFFFF)
    except (OSError, AttributeError) as exc:
        log.info("no DWM window touches (%s)", exc)


def restore_geometry(window: QWindow, settings: QSettings, *, show: bool = True) -> bool:
    """The window's place and size as they were; whether it was maximized (`show` - it is shown so now; a window
    started in the tray is maximized when it is first shown, 43.1)."""
    geometry = settings.value("quick/geometry")
    if isinstance(geometry, list) and len(geometry) == 4:
        x, y, w, h = (int(v) for v in geometry)
        screen = QGuiApplication.screenAt(QPoint(x + w // 2, y + 20))
        if screen is not None:  # only where a screen still is
            window.setGeometry(x, y, w, h)
    maximized = settings.value("quick/maximized") in (True, "true")
    if maximized and show:
        window.showMaximized()
    return maximized


def save_geometry(window: QWindow, settings: QSettings, maximized: bool | None = None) -> None:
    """`maximized`: the window's own word when it is hidden in the tray (QuickApp.maximized) - hidden, it is not
    «Maximized» to Qt, and a maximized window quit from the tray came back normal."""
    if maximized is None:
        maximized = window.visibility() == QWindow.Visibility.Maximized
    settings.setValue("quick/maximized", maximized)
    if not maximized:
        g = window.geometry()
        settings.setValue("quick/geometry", [g.x(), g.y(), g.width(), g.height()])
    settings.sync()


def hand_over(single: Single | None) -> None:
    """Before the new window of a restart starts: this window's session marked ended in app-crash.log, then its lock
    and its socket let go - the new one is the one window from then on and reads the file at its start (the settings'
    audit, Н21: a record of this window's caught exception, with no end after it, was written down as a crash)."""
    crashes.mark_ended()
    if single is not None:
        single.close()


class QuickApp:
    """The pieces of a running QML window, kept together so nothing is collected while it runs."""

    def __init__(self, app: QGuiApplication, paths: DataPaths, *, connect: bool = True, hidden: bool = False):
        """`hidden` - started in the tray (43.1, Windows' login): the window comes when asked (show_window)."""
        self.single = None  # this AFO's ear for a second start (app/single.py), set by `python -m app`
        self.settings = QSettings(str(paths.root / "app.ini"), QSettings.Format.IniFormat)
        self.theme = Theme(
            str(self.settings.value("ui/theme", "system")),
            str(self.settings.value("ui/motion", "system")),
            glass=self.settings.value("ui/glass", GLASS_DEFAULT),
        )
        self.controller = Controller(paths, self.settings, self.theme)
        # a Mac's own glass (Д8.4, a trial in app.ini): on Metal only; the window needs its alpha before it exists
        self.theme.system_glass = self.theme.effects and mac_window.wants_system_glass(self.settings)
        if self.theme.system_glass:
            QQuickWindow.setDefaultAlphaBuffer(True)
        video_surface.register()  # a video's picture, drawn by the CPU (48.12.7)
        self.engine = QQmlApplicationEngine()
        self.warnings: list[str] = []
        self.engine.warnings.connect(self._warned)
        self.engine.addImageProvider("icons", IconProvider())
        self.engine.addImageProvider("scenes", SceneProvider())  # «уютные сценки» (Д5)
        self.engine.addImageProvider("live", LiveProvider())  # «живые элементы» (Д10)
        self.live = Live()  # their clock
        self.ground = GroundProvider()  # the window's ground with its spots (Д1.2)
        self.engine.addImageProvider("ground", self.ground)
        self.frost = Frost(self.ground)  # the dialogs' frozen glass (Д1.4)
        self.engine.addImageProvider("pictures", self.controller.visual_view.provider)  # «Нарисовать» (29.5)
        context = self.engine.rootContext()
        context.setContextProperty("App", self.controller)
        context.setContextProperty("Projects", self.controller.projects)
        context.setContextProperty("Terminals", self.controller.terminals)
        context.setContextProperty("Feed", self.controller.feed)
        context.setContextProperty("Mentions", self.controller.mentions)
        context.setContextProperty("Approvals", self.controller.approvals)
        context.setContextProperty("Agents", self.controller.agents)
        context.setContextProperty("Programs", self.controller.programs)
        context.setContextProperty("ModelSetup", self.controller.model_setup)
        context.setContextProperty("Autonomy", self.controller.autonomy_view)
        context.setContextProperty("Memory", self.controller.memory_view)
        context.setContextProperty("Mcp", self.controller.mcp_view)
        context.setContextProperty("AgentScreen", self.controller.computer_view)
        context.setContextProperty("Schedules", self.controller.schedules_view)
        context.setContextProperty("Mail", self.controller.mail_view)
        context.setContextProperty("AgentKeys", self.controller.agent_keys)
        context.setContextProperty("Sandbox", self.controller.sandbox_view)
        context.setContextProperty("ChatFolder", self.controller.chat_folder)
        context.setContextProperty("FileHistory", self.controller.history_view)
        context.setContextProperty("Goal", self.controller.goal_view)
        context.setContextProperty("Tasks", self.controller.tasks_view)
        context.setContextProperty("Proving", self.controller.proving_view)
        context.setContextProperty("Installer", self.controller.install_view)
        context.setContextProperty("Visual", self.controller.visual_view)
        context.setContextProperty("Films", self.controller.film_view)
        context.setContextProperty("Audio", self.controller.audio_view)  # «Аудио» in the Studio (portion 5)
        context.setContextProperty("Improve", self.controller.enhance_view)
        context.setContextProperty("Setup", self.controller.setup_view)
        context.setContextProperty("Release", self.controller.release_view)
        context.setContextProperty("Check", self.controller.check_view)
        context.setContextProperty("Transfer", self.controller.transfer_view)
        context.setContextProperty("Editor", self.controller.editor)
        context.setContextProperty("Readers", self.controller.readers)
        context.setContextProperty("Finder", self.controller.editor.finder)
        context.setContextProperty("Completer", self.controller.editor.completer)
        context.setContextProperty("Ghost", self.controller.editor.ghost)
        context.setContextProperty("Rewriter", self.controller.editor.rewriter)
        context.setContextProperty("Services", self.controller.connections)  # "Connections" is a QML type
        context.setContextProperty("Theme", self.theme)
        context.setContextProperty("Frost", self.frost)
        context.setContextProperty("Gpu", self.controller.gpu_view)
        context.setContextProperty("Activity", self.controller.activity)  # the title bar's capsule (Д3.2)
        context.setContextProperty("Scenes", self.controller.scenes)  # their clock and «Уютные сценки» (Д5)
        context.setContextProperty("Live", self.live)  # the clock of the living elements (Д10)
        context.setContextProperty("StartHidden", hidden)
        self.engine.load(str(QML_DIR / "Main.qml"))
        roots = self.engine.rootObjects()
        if not roots:
            raise RuntimeError("the QML window did not load: " + "; ".join(self.warnings))
        self.window: QWindow | None = roots[0]
        self.frost.window = self.window
        if QQuickWindow.sceneGraphBackend() != "software":  # drawn by graphics (Design.md, Д6.6): hidden in the tray,
            self.window.setPersistentGraphics(False)  # the window gives its video memory back - device, swap chain,
            self.window.setPersistentSceneGraph(False)  # textures - and takes it again when shown
        native_frame_touches(self.window)
        self.snap = snap.install(app, self.window)  # Windows' snapping to edges and corners, Win+arrows
        keep_frame_shown(self.window)  # a Mac: the frame stays while another program is in front (M5.3а)
        mac_window.unify(self.window)  # a Mac: its traffic lights in the middle of a title as tall as the bars (Д8.2)
        if self.theme.system_glass:
            mac_window.system_glass(self.window)
        self.menu_bar = mac_window.menu_bar(self._settings_asked, self.quit_all)  # a Mac's «Настройки… ⌘,», ⌘Q
        self.stop_key = install_stop_key(app, self.window, self.controller.computer_view)  # Ctrl+Alt+End, ⌃⌥⌘. (D41)
        self._maximize = restore_geometry(self.window, self.settings, show=not hidden) and hidden
        self.controller.transfer_view.use_window(self.maximized, self.maximize)  # «окно во весь экран» (Н66)
        # notices outside the window (D21): an agent waits for an answer, or finished, while the window is behind
        # in front: shown and active - a window hidden in the tray (43.2) is not, its notices go to the tray
        self.notifier = Notifier(lambda: self.window is not None and self.window.isVisible() and self.window.isActive(),
                                 self.controller)  # fmt: skip
        self.controller.approvals.requested.connect(self.notifier.notify)
        self.controller.agents.finished.connect(self.notifier.notify)
        self.controller.programs.requested.connect(self.notifier.notify)  # the question waits in the window
        self.controller.autonomy_view.asked.connect(self.notifier.notify)  # an agent's question waits too
        self.controller.goal_view.noticed.connect(self.notifier.notify)  # a goal met, or waiting (D44)
        self.controller.proving_view.noticed.connect(self.notifier.notify)  # an exam ended (D45)
        self.controller.gpu_view.noticed.connect(self.notifier.notify)  # programs moved: restart them (43.7)
        self.controller.noticed.connect(self.notifier.notify)  # the hub on another port: its new address (43.9)
        self.notifier.opened.connect(self._front)
        self.tray_menu = TrayMenu(self.controller, self.notifier, self.show_window, self.quit_all)  # 43.3
        self.controller.set_tray(self.notifier.tray is not None)
        if self.notifier.tray is not None:  # the cross hides the window: AFO quits by «Выход» or the cross set so
            app.setQuitOnLastWindowClosed(False)
        self.window.visibleChanged.connect(lambda _visible: self._shown())
        self.controller.restartRequested.connect(self.restart)
        self.notifier.quiet = self.controller.schedules_view.quiet_now  # notices wait out the quiet hours (Q23)
        view = self.controller.computer_view  # «Стоп» in the tray's menu too, while the agent acts (D41)
        view.changed.connect(lambda: self.notifier.show_stop(view.active, view.stop))
        app.aboutToQuit.connect(self.close)
        if connect:
            QTimer.singleShot(0, self.controller.connectHub)

    def show_window(self) -> None:
        """The window forward (43.1: a second start, the tray): as it was left - a window started in the tray and
        left maximized comes maximized."""
        if self.window is None:
            return
        if self._maximize:
            self._maximize = False
            self.window.showMaximized()
        elif self.window.visibility() == QWindow.Visibility.Minimized:
            self.window.showNormal()
        self.window.show()
        self.window.raise_()
        self.window.requestActivate()

    def maximized(self) -> bool:
        """Whether the window is maximized now - or, hidden in the tray, comes so when shown (the settings' audit,
        Н66: «Перенос настроек» read app.ini, the state at the last quit)."""
        if self.window is None:
            return False
        if self.window.isVisible():
            return self.window.visibility() == QWindow.Visibility.Maximized
        return self._maximize or bool(self.window.windowStates() & Qt.WindowState.WindowMaximized)

    def maximize(self, on: bool) -> None:
        """The window maximized or not, as a loaded settings file says; hidden in the tray - so when it is shown."""
        if self.window is None:
            return
        if self.window.isVisible():
            self.window.showMaximized() if on else self.window.showNormal()
            return
        self._maximize = on
        if not on:
            self.window.setWindowStates(self.window.windowStates() & ~Qt.WindowState.WindowMaximized)

    def _shown(self) -> None:
        """The window hidden: in the tray (the cross, 43.2) - AFO goes on; closed - AFO quits: after «Выход» everything
        stops first (the hub, the models, llama-swap AFO starts), else the hub goes on (D2)."""
        if self.window is None or self.window.isVisible() or self.controller.hidesOnClose:
            return
        if self.controller.quitting:
            self._stop_everything()
        self.quit_app()

    def quit_app(self) -> None:
        """The window ends on the event loop's next turn, not inside its caller (M5.4е): PySide6 6.12's `quit()` ends
        it at once - `close` (aboutToQuit) deletes the QML engine and its window -, and the callers are inside that
        window: its hiding (the tray's «Выход») or a QML handler (another language). Qt then touched the deleted
        window (SIGSEGV) or stopped AFO itself (a handler's object destroyed while it ran). Windows and a Mac alike."""
        QTimer.singleShot(0, QGuiApplication.instance().quit)

    def quit_all(self) -> None:
        """«Выход» in the tray (43.2, the user's word): everything stops - the window (unsaved edits asked first), the
        hub, the models, llama-swap AFO starts."""
        if self.window is None:
            return
        self.controller.set_quitting(True)
        if self.window.isVisible():
            self.window.close()  # the editor asks; once the window is closed, _shown stops everything
        elif self.controller.editor.mayClose():
            self._stop_everything()
            self.quit_app()
        else:
            self.show_window()  # the question about unsaved edits waits in the window

    def _stop_everything(self) -> None:
        client = self.controller.client
        if client is None:
            return
        try:
            client.shutdown(everything=True)
        except HubError as exc:
            log.warning("«Выход»: the hub did not stop: %s", exc)

    def _settings_asked(self) -> None:
        """The menu bar's «Настройки…» (a Mac, ⌘,): the window forward with its settings."""
        self.show_window()
        self.controller.openUi("settings")

    def asked(self, word: str) -> None:
        """A second start's word (app/single.py): "show" - the window forward; "tray" (Windows' login) - nothing."""
        if word == "show":
            self.show_window()

    def _front(self) -> None:
        """A notice was clicked: the window comes forward with the chat whose request it was (its card on top)."""
        self.show_window()
        self.controller.approvals.show_latest()

    def restart(self) -> None:
        """Another language (Settings, 10.5): this window goes and a new one opens, its texts made in that language
        as it starts. The hub, its chats and agents go on (D2)."""
        if self.window is not None:
            save_geometry(self.window, self.settings, self.maximized())  # before the new window reads it
        # the new one is the first AFO: this one's end written down, its lock and its socket let go (Н21)
        hand_over(self.single)
        self.single = None
        QProcess.startDetached(sys.executable, ["-m", "app"], str(Path.cwd()))
        self.quit_app()  # called from the list's QML handler: the window goes after it

    def _warned(self, warnings) -> None:
        for warning in warnings:
            self.warnings.append(warning.toString())
            log.warning("QML: %s", warning.toString())

    def close(self) -> None:
        if self.window is None:
            return
        save_geometry(self.window, self.settings, self.maximized())
        if self.snap is not None:
            QGuiApplication.instance().removeNativeEventFilter(self.snap)
            self.snap = None
        self.notifier.close()
        if sys.platform == "darwin" and self.stop_key is not None:
            self.stop_key.close()  # a Mac's hot key given back
        if self.menu_bar is not None:  # its actions call this window's: they go with it
            self.menu_bar.deleteLater()
            self.menu_bar = None
        if self.single is not None:
            self.single.close()
            self.single = None
        self.controller.shutdown()  # the hub keeps running (D2)
        # the engine and its window go now, before the controller, so no binding ever sees App gone
        self.window = None
        self.frost.window = None
        Shiboken.delete(self.engine)
        self.engine = None
