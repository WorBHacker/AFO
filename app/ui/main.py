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

from PySide6.QtCore import QObject, QPoint, QProcess, QSettings, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QSurfaceFormat, QWindow
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow, QSGRendererInterface
from shiboken6 import Shiboken

from app.hub_client import HubError
from common import crashes
from common.paths import DataPaths

from . import mac_window, snap, video_surface
from .areas import WINDOWS_OWN, Areas, place_names
from .canvas_view import CanvasSvgProvider
from .computer_view import install_stop_key, keep_frame_shown
from .controller import Controller
from .dictation import Dictation
from .ground import Frost, GroundProvider
from .hotkeys import KEYS_ENV
from .icons import IconProvider
from .live import Live, LiveProvider
from .mac_layer import MacGlass
from .notify import Notifier
from .scenes import SceneProvider
from .theme import GLASS_DEFAULT, Theme
from .tray import TrayMenu
from .windows import ChatWindows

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


DWMWA_USE_IMMERSIVE_DARK_MODE = 20  # the system backdrop's own tint: dark or light
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_CAPTION_COLOR = 35
DWMWA_SYSTEMBACKDROP_TYPE = 38
DWMWA_COLOR_NONE = -2  # 0xFFFFFFFE: no colour of the system's own there
DWMSBT_TRANSIENTWINDOW = 3  # Acrylic: what lies behind the window, blurred (Mica shows only the wallpaper's colour)


def dwm_attribute(window: QWindow, attribute: int, value: int) -> int:
    """DwmSetWindowAttribute with an int: its HRESULT, 0 when done."""
    number = ctypes.c_int(value)
    return ctypes.windll.dwmapi.DwmSetWindowAttribute(int(window.winId()), attribute, ctypes.byref(number),
                                                      ctypes.sizeof(number))  # fmt: skip


def native_frame_touches(window: QWindow, *, glass: bool = False, dark: bool = True) -> dict[str, int]:
    """A frameless window on Windows 11 still gets the system's rounded corners and its shadow. `glass` (Design.md,
    Д15.1): Windows' Acrylic behind the whole window - it shows where the window is see-through, under the side
    panel's shape -, tinted dark or light as the theme. And no title bar colour of Windows' own (Д15.8): the
    window has a caption for the snapping (snap.py) and is held for an active one, so with «цвет на заголовках
    окон» on in Windows its top 31 points were painted in the person's accent colour - a band seen through the
    panel's top (the user, 2026-12-10: «не исчез синий полос в верхний часть левой панели»; on their screen
    41,48,60 over 61,60,64). What the glass asked of Windows and its answers (0 - done): the tests read them,
    the caption's colour cannot be read back."""
    asked: dict[str, int] = {}
    if sys.platform != "win32":
        return asked
    try:
        hwnd = int(window.winId())
        dwm = ctypes.windll.dwmapi
        refused = dwm_attribute(window, DWMWA_WINDOW_CORNER_PREFERENCE, 2)  # DWMWCP_ROUND

        class Margins(ctypes.Structure):
            _fields_ = [
                ("left", ctypes.c_int),
                ("right", ctypes.c_int),
                ("top", ctypes.c_int),
                ("bottom", ctypes.c_int),
            ]

        if glass:  # the frame extended over all of it: Windows' glass under every see-through point
            for name, said in (
                ("dark", dwm_attribute(window, DWMWA_USE_IMMERSIVE_DARK_MODE, int(dark))),
                ("frame", dwm.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(Margins(-1, -1, -1, -1)))),
                ("backdrop", dwm_attribute(window, DWMWA_SYSTEMBACKDROP_TYPE, DWMSBT_TRANSIENTWINDOW)),
                ("caption", dwm_attribute(window, DWMWA_CAPTION_COLOR, DWMWA_COLOR_NONE)),
            ):
                asked[name] = said & 0xFFFFFFFF
                if said:
                    log.info("DWM refused the glass's %s: 0x%08x", name, said & 0xFFFFFFFF)
        else:
            refused = refused or dwm.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(Margins(0, 0, 0, 1)))  # shadow
        if refused:  # an HRESULT: Windows 10 has no rounded corners, for one
            log.info("DWM refused a window touch: 0x%08x", refused & 0xFFFFFFFF)
    except (OSError, AttributeError) as exc:
        log.info("no DWM window touches (%s)", exc)
    return asked


def crisp_text() -> None:
    """A window drawn by graphics draws its letters as curves, on the card itself (Design.md, Д15.7). Qt Quick's usual
    way there - letters from a small ready picture of each (a distance field) - is soft at a screen's own 100 %, and it
    smooths them by the screen's coloured points: a blue line down the left of each letter, a red one down its right,
    worst over a see-through panel. The user, 2026-12-10, at 2560×1440 and 100 %: «какой-то синий линия у одной вершены
    слова afo», «вся программа… как буд-то низко разрешение… вижу HD графику». Measured on Direct3D with the window's
    own font: the letters' edges 13 % sharper, no colour at them (red and blue 126 of 255 apart before, 9 now - the
    cream's own). Windows' own letters (as the processor's window draws them) keep the coloured edges - Qt takes no
    word against them there.

    On Windows the letters are Windows' own all the same (Д15.12). The user, 2026-12-11, of the curves: «тексты в ПО
    не чёткие как будто они низко качественные» - a curve is not fitted to the screen's points: a stem 1.3 points wide
    lies half-lit on two of them. Shown the same words three ways on their own screen - curves, Windows' letters,
    Windows' letters in Segoe UI - they chose the third: «вариант В чётче». The coloured edges come with it (red and
    blue 65 of 255 apart, 10 with curves; the old way's 126): Windows' letters without them are drawn only by its
    old GDI, which has no coloured emoji. Elsewhere - curves. Before the first window is made."""
    way = QQuickWindow.TextRenderType
    QQuickWindow.setTextRenderType(way.NativeTextRendering if sys.platform == "win32" else way.CurveTextRendering)


def see_through_surface() -> None:
    """The desktop under the side panel (Д15.1): the window's surface keeps its alpha - Qt then shows it through
    DirectComposition. Set before the window is made."""
    surface = QSurfaceFormat.defaultFormat()
    surface.setAlphaBufferSize(8)
    QSurfaceFormat.setDefaultFormat(surface)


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
            mac_glass=mac_window.wants_system_glass(self.settings),  # a Mac's own glass (Д8.4, Д15.16)
        )
        self.controller = Controller(paths, self.settings, self.theme)
        video_surface.register()  # a video's picture, drawn by the CPU (48.12.7)
        self.engine = QQmlApplicationEngine()
        self.warnings: list[str] = []
        self.engine.warnings.connect(self._warned)
        self.engine.addImageProvider("icons", IconProvider())
        self.engine.addImageProvider("scenes", SceneProvider())  # «уютные сценки» (Д5)
        self.engine.addImageProvider("live", LiveProvider())  # «живые элементы» (Д10)
        self.engine.addImageProvider("canvassvg", CanvasSvgProvider())  # (72.9) a canvas's drawing, cleaned
        self.live = Live()  # their clock
        self.ground = GroundProvider()  # the window's ground with its spots (Д1.2)
        self.engine.addImageProvider("ground", self.ground)
        self.frost = Frost(self.ground)  # the dialogs' frozen glass (Д1.4)
        # a Mac's windows in the middle and menus on macOS's own glass (Д15.17, Д15.18); elsewhere nothing of it
        self.mac_glass = MacGlass()
        self.engine.addImageProvider("pictures", self.controller.visual_jobs.provider)  # «Нарисовать» (29.5)
        context = self.engine.rootContext()
        context.setContextProperty("App", self.controller)
        # (66.1) the open chat: its history, model, files, draft; (66.2) each area of the window has its own place's
        # (app/ui/areas.py) - here, for the menus, the sheets and the navigator, the active place's (`_follow_pane`)
        context.setContextProperty("Chat", self.controller.pane)
        context.setContextProperty("Panes", self.controller.main)  # (66.3) this window's places (app/ui/pane_group.py)
        self.areas = Areas(self.engine, self.controller, QML_DIR / "ChatArea.qml")
        context.setContextProperty("Areas", self.areas)
        # (66.7) the open project the window serves - the navigator, the title, the project's view: the active area's,
        # or the area in «Проекты» beside it (`Controller.projects`); each place has its own
        context.setContextProperty("Projects", self.controller.projects)
        context.setContextProperty("Terminals", self.controller.terminals)
        context.setContextProperty("Feed", self.controller.feed)
        context.setContextProperty("Mentions", self.controller.mentions)
        context.setContextProperty("Approvals", self.controller.approvals)
        context.setContextProperty("Agents", self.controller.agents)
        context.setContextProperty("Programs", self.controller.programs)
        context.setContextProperty("ModelSetup", self.controller.model_setup)
        context.setContextProperty("Autonomy", self.controller.pane.autonomy_view)  # (66.6) the active place's
        context.setContextProperty("Memory", self.controller.memory_view)
        context.setContextProperty("Mcp", self.controller.mcp_view)
        context.setContextProperty("AgentScreen", self.controller.computer_view)
        context.setContextProperty("Schedules", self.controller.schedules_view)
        # (75.7) the same, by a name an area does not cover: in an area «Schedules» is its task form's (areas.py)
        context.setContextProperty("Errands", self.controller.schedules_view)
        context.setContextProperty("Mail", self.controller.mail_view)
        context.setContextProperty("Connectors", self.controller.connectors_view)  # (76.9)
        context.setContextProperty("AgentKeys", self.controller.agent_keys)
        context.setContextProperty("Sandbox", self.controller.sandbox_view)
        context.setContextProperty("ChatFolder", self.controller.chat_folder)
        context.setContextProperty("FileHistory", self.controller.history_view)
        context.setContextProperty("Goal", self.controller.goal_view)
        context.setContextProperty("Tasks", self.controller.tasks_view)
        context.setContextProperty("Proving", self.controller.proving_view)
        context.setContextProperty("Installer", self.controller.install_view)
        # (66.8) the Studio the window serves - a chat's «Нарисовать» goes to it; each area of the Studio has its own
        context.setContextProperty("Visual", self.controller.visual_view)
        context.setContextProperty("Films", self.controller.film_view)
        # (68.5) dictation into any program's field: its key is heard once `listen_keys` is called (`python -m app`)
        self.dictation = Dictation(self.controller, self.settings)
        context.setContextProperty("Dictation", self.dictation)
        context.setContextProperty("Voice", self.controller.voice_view)  # (68.6) Settings → «Голос»
        context.setContextProperty("Ask", self.controller.overlay)  # (67.4) the overlay: AskOverlay.qml
        context.setContextProperty("Audio", self.controller.audio_view)  # «Аудио» in the Studio (portion 5)
        context.setContextProperty("Improve", self.controller.enhance_view)
        context.setContextProperty("Setup", self.controller.setup_view)
        context.setContextProperty("Scenarios", self.controller.scenarios_view)  # (70.2) the empty chat's cards
        context.setContextProperty("Speech", self.controller.speech)  # (74.4) reading an answer aloud
        context.setContextProperty("Research", self.controller.research_view)  # (77.6) «Исследование»
        context.setContextProperty("Batches", self.controller.batches_view)  # (79.6) «Пачка»
        context.setContextProperty("Council", self.controller.council_view)  # (81.4) «Совет моделей»
        context.setContextProperty("Knowledge", self.controller.knowledge_view)  # (84.5) «База знаний»
        context.setContextProperty("Transcripts", self.controller.transcripts_view)  # (86.4) «Расшифровка»
        context.setContextProperty("Dubs", self.controller.dub_view)  # (87.6) «Перевести ролик»
        context.setContextProperty("OwnVoices", self.controller.own_voices_view)  # (88.3) «Свой голос»
        context.setContextProperty("Personas", self.controller.personas_view)  # (90.5) «Персонажи»
        context.setContextProperty("DocTranslations", self.controller.translate_view)  # (92.5) «Перевод документов»
        context.setContextProperty("Study", self.controller.study_view)  # (93.4) «Учёба»
        context.setContextProperty("Prompts", self.controller.prompts_view)  # (94) «Запросы»
        context.setContextProperty("Release", self.controller.release_view)
        context.setContextProperty("Check", self.controller.check_view)
        context.setContextProperty("Transfer", self.controller.transfer_view)
        context.setContextProperty("Editor", self.controller.editor)
        context.setContextProperty("Readers", self.controller.readers)
        context.setContextProperty("Finder", self.controller.editor.finder)
        context.setContextProperty("Completer", self.controller.editor.completer)
        context.setContextProperty("Ghost", self.controller.editor.ghost)
        context.setContextProperty("Rewriter", self.controller.editor.rewriter)
        context.setContextProperty("Subscriptions", self.controller.subscriptions)
        context.setContextProperty("Services", self.controller.connections)  # "Connections" is a QML type
        context.setContextProperty("Theme", self.theme)
        context.setContextProperty("Frost", self.frost)
        context.setContextProperty("MacGlass", self.mac_glass)
        context.setContextProperty("Gpu", self.controller.gpu_view)
        context.setContextProperty("Activity", self.controller.activity)  # the title bar's capsule (Д3.2)
        context.setContextProperty("Scenes", self.controller.scenes)  # their clock and «Уютные сценки» (Д5)
        context.setContextProperty("Live", self.live)  # the clock of the living elements (Д10)
        context.setContextProperty("StartHidden", hidden)
        self.controller.paneChanged.connect(self._follow_pane)
        self.controller.projectsMoved.connect(self._follow_projects)
        self.controller.studioMoved.connect(self._follow_studio)
        if self.theme.systemGlass:  # the desktop under the side panel (Д15.1; a Mac's trial, Д8.4): see-through
            see_through_surface()
        if QQuickWindow.sceneGraphBackend() != "software":  # drawn by graphics: its letters' way (Д15.7, Д15.12)
            crisp_text()
        self.engine.load(str(QML_DIR / "Main.qml"))
        roots = self.engine.rootObjects()
        if not roots:
            raise RuntimeError("the QML window did not load: " + "; ".join(self.warnings))
        self.window: QWindow | None = roots[0]
        self.frost.window = self.window
        # (66.3) the chats' own windows, made as the controller opens them - beside this one
        self.chat_windows = ChatWindows(app, self.engine, self.controller, QML_DIR / "PaneWindow.qml",
                                        lambda: self.window)  # fmt: skip
        self.controller.uiOpened.connect(self._ui_opened)
        self.frost.windows = self.chat_windows.window_of
        if QQuickWindow.sceneGraphBackend() != "software":  # drawn by graphics (Design.md, Д6.6): hidden in the tray,
            self.window.setPersistentGraphics(False)  # the window gives its video memory back - device, swap chain,
            self.window.setPersistentSceneGraph(False)  # textures - and takes it again when shown
        glass = self.theme.systemGlass
        self.glass_asked = native_frame_touches(self.window, glass=glass, dark=self.theme.dark)
        if glass and sys.platform in ("win32", "darwin"):  # the system's glass is dark or light as the theme
            self.theme.changed.connect(self._glass_tint)
        # Windows' snapping to edges and corners, Win+arrows; with the glass, Windows hears the window is active
        self.snap = snap.install(app, self.window, activation=glass)
        keep_frame_shown(self.window)  # a Mac: the frame stays while another program is in front (M5.3а)
        mac_window.unify(self.window)  # a Mac: its traffic lights in the middle of a title as tall as the bars (Д8.2)
        if glass and sys.platform == "darwin":  # macOS's own glass under the see-through window (Д15.16), as
            # Windows' Acrylic (Д15.1): a strip as wide as the side panel, following its right edge
            mac_window.system_glass(self.window, dark=self.theme.dark, reach=self._glass_reach())
            panel = self.window.findChild(QObject, "sidebar")
            if panel is not None:
                for moved in (panel.xChanged, panel.widthChanged):
                    moved.connect(lambda: mac_window.glass_reach(self.window, self._glass_reach()))
            # and the windows in the middle on that glass: a second picture over the window's, plates between (Д15.17)
            self.mac_glass.install(self.window, self.theme.dark)
        self.menu_bar = mac_window.menu_bar(self._settings_asked, self.quit_all)  # a Mac's «Настройки… ⌘,», ⌘Q
        # ⌃⌥⌘. (D41); Windows' Ctrl+Alt+End is a shared key since 67.1 - heard once `listen_keys` is called
        mac = sys.platform == "darwin"
        self.stop_key = install_stop_key(app, self.window, self.controller.computer_view) if mac else None
        self._maximize = restore_geometry(self.window, self.settings, show=not hidden) and hidden
        self.controller.transfer_view.use_window(self.maximized, self.maximize)  # «окно во весь экран» (Н66)
        # notices outside the window (D21): an agent waits for an answer, or finished, while the window is behind
        # in front: shown and active - a window hidden in the tray (43.2) is not, its notices go to the tray; (66.3) a
        # chat's own window in front is AFO in front too
        self.notifier = Notifier(self._in_front, self.controller)
        self.controller.approvals.requested.connect(self.notifier.notify)
        self.controller.agents.finished.connect(self.notifier.notify)
        self.controller.programs.requested.connect(self.notifier.notify)  # the question waits in the window
        self.controller.agent_runs.asked.connect(self.notifier.notify)  # an agent's question waits too
        self.controller.goalNoticed.connect(self.notifier.notify)  # a goal met, or waiting (D44) - in any place
        self.controller.study_view.reminded.connect(self.notifier.notify)  # (93.3) the cards to repeat today
        self.controller.proving_view.noticed.connect(self.notifier.notify)  # an exam ended (D45)
        self.controller.gpu_view.noticed.connect(self.notifier.notify)  # programs moved: restart them (43.7)
        self.controller.noticed.connect(self.notifier.notify)  # the hub on another port: its new address (43.9)
        self.notifier.opened.connect(self._front)
        self.controller.overlay.chatOpened.connect(self._chat_from_overlay)  # (67.6) «Открыть в чате»
        self.tray_menu = TrayMenu(self.controller, self.notifier, self.show_window, self.quit_all)  # 43.3
        self.controller.set_tray(self.notifier.tray is not None)
        if self.notifier.tray is not None:  # the cross hides the window: AFO quits by «Выход» or the cross set so
            app.setQuitOnLastWindowClosed(False)
        self.window.visibleChanged.connect(lambda _visible: self._shown())
        self.window.visibleChanged.connect(lambda _visible: self._glass_live())  # shown now, or from the tray later
        self._glass_live()
        self.controller.restartRequested.connect(self.restart)
        self.notifier.quiet = self.controller.schedules_view.quiet_now  # notices wait out the quiet hours (Q23)
        view = self.controller.computer_view  # «Стоп» in the tray's menu too, while the agent acts (D41)
        view.changed.connect(lambda: self.notifier.show_stop(view.active, view.stop))
        app.aboutToQuit.connect(self.close)
        if connect:
            QTimer.singleShot(0, self.controller.connectHub)

    def _follow_pane(self) -> None:
        """(66.2) Another place active: the window's own `Chat` and the views of it are that place's - the model's and
        the depth's menus, the sheets of its goal and its context, the navigator's chosen row. The areas keep theirs."""
        if self.engine is None:
            return
        context = self.engine.rootContext()
        for name, value in place_names(self.controller.pane).items():
            if name not in WINDOWS_OWN:  # the window's queue (the shield's list; its card is the active place's
                context.setContextProperty(name, value)  # already - Approvals.card), the schedules' list

    def _follow_projects(self) -> None:
        """(66.7) The window serves another place's project: the window's own `Projects` is that one."""
        if self.engine is not None:
            self.engine.rootContext().setContextProperty("Projects", self.controller.projects)

    def _follow_studio(self) -> None:
        """(66.8) The window serves another place's Studio: the window's own `Visual` is that one."""
        if self.engine is not None:
            self.engine.rootContext().setContextProperty("Visual", self.controller.visual_view)

    def _in_front(self) -> bool:
        main = self.window is not None and self.window.isVisible() and self.window.isActive()
        return main or self.chat_windows.front()

    def _ui_opened(self) -> None:
        """(66.3) A sheet asked for in a chat's own window - the models' settings, «Нарисовать»: they are the main
        window's, and it comes forward with them. Asked of the windows held here, not of Qt's focus: a window handed
        to Python anew inside a QML handler lost its Python side (ground.Frost.take)."""
        if self.chat_windows.front():
            self.show_window()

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

    def _glass_tint(self) -> None:
        """The system's glass under the side panel (Д15.1, Д15.16) dark or light, as the theme is now."""
        if self.window is not None and Shiboken.isValid(self.window):
            if sys.platform == "darwin":
                mac_window.glass_theme(self.window, self.theme.dark)
                self.mac_glass.set_dark(self.theme.dark)
            else:
                dwm_attribute(self.window, DWMWA_USE_IMMERSIVE_DARK_MODE, int(self.theme.dark))

    def _glass_reach(self) -> float:
        """How wide the strip of macOS's glass under the window is: to the side panel's right edge and a little
        past it, under the ground drawn beside the panel (mac_window.GLASS_SLACK)."""
        panel = self.window.findChild(QObject, "sidebar") if self.window is not None else None
        if panel is None:
            return float(mac_window.GLASS_SLACK)
        return float(panel.property("x")) + float(panel.property("width")) + mac_window.GLASS_SLACK

    def _glass_live(self) -> None:
        """The window is shown: Windows' glass under it is live from then on, whoever is in front (Д15.15). Shown
        behind another program's window it is never made active, and Windows drew its glass as a window behind's
        - a flat colour - till the person went to it: Windows is told it is active (snap.SnapFrame.wake), and
        looks at the glass anew only when one of its attributes changes - the tint, there and back."""
        if self.window is None or self.snap is None or not self.snap.activation or not self.window.isVisible():
            return
        self.snap.wake()
        dwm_attribute(self.window, DWMWA_USE_IMMERSIVE_DARK_MODE, int(not self.theme.dark))
        dwm_attribute(self.window, DWMWA_USE_IMMERSIVE_DARK_MODE, int(self.theme.dark))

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
        window (SIGSEGV) or stopped AFO itself (a handler's object destroyed while it ran). Windows and a Mac alike.
        (66.3) The windows' places are kept first: the windows closing on the way out still come back next time."""
        self.controller.hold_places()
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

    def _chat_from_overlay(self, conversation_id: str) -> None:
        """(67.6) «Открыть в чате» of the overlay: the main window forward - from the tray too -, unless the chat is
        open in a window of its own (that one came forward)."""
        there = self.controller.pane_of(conversation_id)
        if there is None or there.group.main:
            self.show_window()

    def _front(self) -> None:
        """A notice was clicked: the window comes forward with the chat whose request it was (its card on top) - the
        chat's own window, if it is open in one (66.3)."""
        there = self.controller.pane_of(self.controller.approvals.latest_chat())
        if there is None or there.group.main:
            self.show_window()
        self.controller.approvals.show_latest()

    def restart(self) -> None:
        """Another language (Settings, 10.5): this window goes and a new one opens, its texts made in that language
        as it starts. The hub, its chats and agents go on (D2)."""
        if self.window is not None:
            save_geometry(self.window, self.settings, self.maximized())  # before the new window reads it
        self.controller.hold_places()  # (66.3) its windows and areas: the new one opens them
        # the new one is the first AFO: this one's end written down, its lock and its socket let go (Н21)
        hand_over(self.single)
        self.single = None
        QProcess.startDetached(sys.executable, ["-m", "app"], str(Path.cwd()))
        self.quit_app()  # called from the list's QML handler: the window goes after it

    def _warned(self, warnings) -> None:
        for warning in warnings:
            self.warnings.append(warning.toString())
            log.warning("QML: %s", warning.toString())

    def listen_keys(self) -> None:
        """(68.5) The keys heard from any program - the dictation's: only the real window's process listens (`python
        -m app`), and not a test's (KEYS_ENV "off"): no key of the person's is taken, no microphone opened by one."""
        if os.environ.get(KEYS_ENV, "").strip().lower() == "off":
            log.info("keys from other programs: off (%s)", KEYS_ENV)
            return
        self.dictation.listen()
        if sys.platform == "win32":  # (67.1) «Стоп», a shared key: heard with the window in the tray too
            self.stop_key = install_stop_key(QGuiApplication.instance(), self.window, self.controller.computer_view)
            self.controller.overlay.listen()  # (67.5) «Спросить AFO» over any program (a Mac's - 67.8)

    def close(self) -> None:
        if self.window is None:
            return
        save_geometry(self.window, self.settings, self.maximized())
        self.controller.save_places()  # (66.3) the windows as they stand, before they go
        self.chat_windows.dispose()
        if self.snap is not None:
            QGuiApplication.instance().removeNativeEventFilter(self.snap)
            self.snap = None
        self.notifier.close()
        self.dictation.close()  # (68.5) its key given back, a recording dropped
        self.controller.overlay.close()  # (67.5) its key given back, its reading thread let go
        if self.stop_key is not None:
            self.stop_key.close()  # the hot key given back
        if self.menu_bar is not None:  # its actions call this window's: they go with it
            self.menu_bar.deleteLater()
            self.menu_bar = None
        if self.single is not None:
            self.single.close()
            self.single = None
        self.controller.shutdown()  # the hub keeps running (D2)
        self.mac_glass.close()  # a Mac's plates of glass out of the window
        # the engine and its window go now, before the controller, so no binding ever sees App gone
        self.window = None
        self.frost.window = None
        Shiboken.delete(self.engine)
        self.engine = None
        self.mac_glass.dispose()  # a Mac's menus' own window: after all that was drawn in it
