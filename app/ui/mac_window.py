"""A Mac's window (Design.md, Д8.2): the system's traffic lights on the left and the window's content under its
title (З28), the keys said as a Mac says them (З29), and the menu bar's «Настройки… ⌘,».

- The title: Main.qml asks Qt for the content under it (`Qt.ExpandedClientAreaHint`, AppKit's full-size content
  view) with no title bar of its own drawn (`Qt.NoTitleBarBackgroundHint`); the traffic lights stay AppKit's - they
  close (to the menu bar, as the cross does), minimize and go full screen as on any Mac. An empty unified toolbar makes
  the title as tall as the window's own bars (TitleBar, the navigator's brand row: 52 points), so the lights stand in
  their middle - AppKit's own title is 28 points, and the lights sat at the bars' top. Through ctypes, as
  `computer_view_mac` (no pyobjc in the program).
- The keys: Qt takes Ctrl in a shortcut for ⌘ on a Mac, so the window's Ctrl+K is ⌘K - only the words said Ctrl;
  Qt's Meta is the key marked Control there, ⌃ (the terminals' ⌃`: ⌘` is the system's next window of AFO).
- The menu bar: «Настройки…» (⌘,) and «Завершить AFO» (⌘Q) in AFO's own menu, where every Mac program has them; Qt
  puts an action of their roles there and names it in the language of the window (qtbase's translations). ⌘Q is the
  tray's «Выход»: everything stops.
- The system's glass (Д8.4, a trial): `ui/macGlass=system` in app.ini, on a window drawn by Metal - the window is not
  opaque, AppKit's own material (NSVisualEffectView, a sidebar's, blending what is behind the window) stands under
  Qt's view, and the window's ground is not drawn under the navigator: the desktop shows blurred through its glass,
  as in Xcode. Off (the default) - the window's own glass, as on Windows (Д7.2).
"""

from __future__ import annotations

import ctypes
import functools
import logging
import re
import sys
from collections.abc import Callable

from PySide6.QtGui import QAction, QGuiApplication, QKeySequence, QWindow

from common.i18n import tr

log = logging.getLogger("app.ui.mac_window")

MAC = sys.platform == "darwin"
TITLE_POINTS = 52  # the window's own bars: TitleBar.qml, the navigator's brand row (Sidebar.qml)
UNIFIED = 3  # NSWindowToolbarStyleUnified: the title and the toolbar in one bar of 52 points
TITLE_HIDDEN = 1  # NSWindowTitleHidden: the window's title is AFO's own bar's
# a key as a Mac says it: its modifiers in the Mac's order (⌃⌥⇧⌘), then the key itself
_MODIFIERS = {"Ctrl": "⌘", "Alt": "⌥", "Shift": "⇧", "Meta": "⌃"}  # Qt's names: Meta is the key marked Control
_ORDER = "⌃⌥⇧⌘"
_KEYS = {"Enter": "↩", "Esc": "⎋", "Tab": "⇥", "Backspace": "⌫", "Del": "⌦"}
_SHORTCUT = re.compile(
    r"\b((?:(?:Ctrl|Alt|Shift|Meta)[+ ])+)"  # the modifiers, then one key: a word, an arrow, a sign
    r"(Enter|Esc|Tab|Backspace|Del|Space|F\d{1,2}|[→←↑↓]|[A-Za-z0-9](?![A-Za-z0-9])|[,.`/\\\[\];'=-])"
)


def mac_keys(text: str) -> str:
    """«Поиск и команды (Ctrl+K)» -> «Поиск и команды (⌘K)», «Ctrl Shift A» -> «⇧⌘A», «Ctrl+Alt+Enter» -> «⌥⌘↩»,
    «Meta Shift `» -> «⌃⇧`». A word that only begins with a key's letter («Ctrl+click») is left as it is."""

    def said(match: re.Match) -> str:
        found = {_MODIFIERS[m] for m in re.split(r"[+ ]", match.group(1)) if m}
        key = match.group(2)
        return "".join(m for m in _ORDER if m in found) + _KEYS.get(key, key.upper() if len(key) == 1 else key)

    return _SHORTCUT.sub(said, text)


def keys(text: str) -> str:
    """The window's words about keys, as this system says them: a Mac's ⌘, Windows' Ctrl as written."""
    return mac_keys(text) if MAC else text


# ---------------------------------------------------------------- the title: AppKit's own word


@functools.cache
def _objc() -> ctypes.CDLL:
    objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    objc.objc_getClass.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    objc.objc_autoreleasePoolPush.restype = ctypes.c_void_p
    objc.objc_autoreleasePoolPush.argtypes = []
    objc.objc_autoreleasePoolPop.restype = None
    objc.objc_autoreleasePoolPop.argtypes = [ctypes.c_void_p]
    return objc


def _send(restype, *argtypes):
    """objc_msgSend with this message's own prototype (arm64: a variadic call would not do)."""
    return ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p, *argtypes)(("objc_msgSend", _objc()))


def _sel(name: str) -> int:
    return _objc().sel_registerName(name.encode())


def _ns_window(window: QWindow) -> int | None:
    """The window's AppKit NSWindow; None off a Mac's own Qt (the tests' offscreen one)."""
    if not MAC or QGuiApplication.platformName() != "cocoa":
        return None
    return _send(ctypes.c_void_p)(int(window.winId()), _sel("window")) or None


class Rect(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double), ("w", ctypes.c_double), ("h", ctypes.c_double)]


def unify(window: QWindow) -> bool:
    """The title as tall as the window's own bars, its lights in their middle, AppKit's title not said. False where
    there is no AppKit window."""
    ns = _ns_window(window)
    if ns is None:
        return False
    objc = _objc()
    pool = objc.objc_autoreleasePoolPush()
    try:
        name = _send(ctypes.c_void_p, ctypes.c_char_p)(objc.objc_getClass(b"NSString"),
                                                       _sel("stringWithUTF8String:"), b"AFO")  # fmt: skip
        toolbar = _send(ctypes.c_void_p)(objc.objc_getClass(b"NSToolbar"), _sel("alloc"))
        toolbar = _send(ctypes.c_void_p, ctypes.c_void_p)(toolbar, _sel("initWithIdentifier:"), name)
        _send(None, ctypes.c_bool)(toolbar, _sel("setShowsBaselineSeparator:"), False)
        _send(None, ctypes.c_void_p)(ns, _sel("setToolbar:"), toolbar)
        _send(None)(toolbar, _sel("release"))  # the window holds it
        _send(None, ctypes.c_long)(ns, _sel("setToolbarStyle:"), UNIFIED)
        _send(None, ctypes.c_long)(ns, _sel("setTitleVisibility:"), TITLE_HIDDEN)
        _send(None, ctypes.c_bool)(ns, _sel("setTitlebarAppearsTransparent:"), True)
    finally:
        objc.objc_autoreleasePoolPop(pool)
    return True


SYSTEM_GLASS = "ui/macGlass"  # app.ini: "system" - the trial of Д8.4
SIDEBAR, BEHIND_WINDOW, ACTIVE = (
    7,
    0,
    1,
)  # NSVisualEffectMaterialSidebar, NSVisualEffectBlendingModeBehindWindow, …StateActive
WIDTH_SIZABLE, HEIGHT_SIZABLE = 2, 16  # NSViewWidthSizable, NSViewHeightSizable
BELOW = -1  # NSWindowBelow
GLASS_ID = "AFO.systemGlass"


def _string(text: str) -> int:
    """An autoreleased NSString: inside a pool."""
    return _send(ctypes.c_void_p, ctypes.c_char_p)(_objc().objc_getClass(b"NSString"), _sel("stringWithUTF8String:"),
                                                   text.encode())  # fmt: skip


def wants_system_glass(settings) -> bool:
    """The trial asked for in app.ini, on a Mac."""
    return MAC and str(settings.value(SYSTEM_GLASS, "") or "").strip().lower() == "system"


def system_glass(window: QWindow) -> bool:
    """AppKit's material under the whole of Qt's view, the window not opaque (Qt's own view is transparent where the
    QML draws nothing: its window was made with an alpha channel). False without an AppKit window."""
    ns = _ns_window(window)
    if ns is None:
        return False
    objc = _objc()
    pool = objc.objc_autoreleasePoolPush()
    try:
        _send(None, ctypes.c_bool)(ns, _sel("setOpaque:"), False)
        clear = _send(ctypes.c_void_p)(objc.objc_getClass(b"NSColor"), _sel("clearColor"))
        _send(None, ctypes.c_void_p)(ns, _sel("setBackgroundColor:"), clear)
        content = _send(ctypes.c_void_p)(ns, _sel("contentView"))
        bounds = _send(Rect)(content, _sel("bounds"))
        effect = _send(ctypes.c_void_p)(objc.objc_getClass(b"NSVisualEffectView"), _sel("alloc"))
        effect = _send(ctypes.c_void_p, Rect)(effect, _sel("initWithFrame:"), Rect(0, 0, bounds.w, bounds.h))
        _send(None, ctypes.c_long)(effect, _sel("setMaterial:"), SIDEBAR)
        _send(None, ctypes.c_long)(effect, _sel("setBlendingMode:"), BEHIND_WINDOW)
        _send(None, ctypes.c_long)(effect, _sel("setState:"), ACTIVE)
        _send(None, ctypes.c_ulong)(effect, _sel("setAutoresizingMask:"), WIDTH_SIZABLE | HEIGHT_SIZABLE)
        _send(None, ctypes.c_void_p)(effect, _sel("setIdentifier:"), _string(GLASS_ID))  # AFO's own, to be found
        frame = _send(ctypes.c_void_p)(content, _sel("superview"))  # the window's frame view: Qt's view on top
        _send(None, ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p)(frame, _sel("addSubview:positioned:relativeTo:"),
                                                                     effect, BELOW, content)  # fmt: skip
        _send(None)(effect, _sel("release"))  # its superview holds it
    finally:
        objc.objc_autoreleasePoolPop(pool)
    return True


def material_under(window: QWindow) -> bool:
    """Whether AppKit's material stands under Qt's view (the test's look); False without an AppKit window."""
    ns = _ns_window(window)
    if ns is None:
        return False
    content = _send(ctypes.c_void_p)(ns, _sel("contentView"))
    frame = _send(ctypes.c_void_p)(content, _sel("superview"))
    views = _send(ctypes.c_void_p)(frame, _sel("subviews"))
    count = _send(ctypes.c_ulong)(views, _sel("count"))
    for i in range(count):  # back to front
        view = _send(ctypes.c_void_p, ctypes.c_ulong)(views, _sel("objectAtIndex:"), i)
        if view == content:
            return False  # Qt's view came first: nothing of AFO's under it
        name = _send(ctypes.c_void_p)(view, _sel("identifier"))
        if name and _send(ctypes.c_char_p)(name, _sel("UTF8String")) == GLASS_ID.encode():
            return not _send(ctypes.c_bool)(ns, _sel("isOpaque"))
    return False


def lights(window: QWindow) -> list[tuple[float, float, float, float]]:
    """The traffic lights' frames in the title (x, y from its top, width, height); [] without an AppKit window."""
    ns = _ns_window(window)
    if ns is None:
        return []
    out = []
    for kind in range(3):  # NSWindowCloseButton, NSWindowMiniaturizeButton, NSWindowZoomButton
        button = _send(ctypes.c_void_p, ctypes.c_long)(ns, _sel("standardWindowButton:"), kind)
        if not button:
            continue
        frame = _send(Rect)(button, _sel("frame"))
        title = _send(Rect)(_send(ctypes.c_void_p)(button, _sel("superview")), _sel("frame"))
        out.append((frame.x, title.h - frame.y - frame.h, frame.w, frame.h))  # AppKit counts y from the bottom
    return out


APPKIT = "/System/Library/Frameworks/AppKit.framework/AppKit"


def reduce_motion() -> bool:
    """macOS's «Уменьшить движение» (Универсальный доступ → Дисплей): the person asking for less motion (Design.md,
    «Движение»). False off a Mac."""
    if not MAC:
        return False
    ctypes.CDLL(APPKIT)  # NSWorkspace is AppKit's: a window's Qt has it loaded, the tests' offscreen one may not
    objc = _objc()
    pool = objc.objc_autoreleasePoolPush()
    try:
        workspace = _send(ctypes.c_void_p)(objc.objc_getClass(b"NSWorkspace"), _sel("sharedWorkspace"))
        return bool(workspace) and bool(_send(ctypes.c_bool)(workspace, _sel("accessibilityDisplayShouldReduceMotion")))
    finally:
        objc.objc_autoreleasePoolPop(pool)


# ---------------------------------------------------------------- the menu bar


def menu_bar(settings: Callable[[], None], quit_all: Callable[[], None]):
    """AFO's own menu on a Mac: «Настройки…» (⌘,) and «Завершить AFO» (⌘Q) - Qt moves actions of these roles there.
    None elsewhere. The caller keeps it: a menu bar with no parent is the program's while it lives."""
    from PySide6.QtWidgets import QApplication, QMenuBar

    if not MAC or not isinstance(QGuiApplication.instance(), QApplication):  # a menu bar is a widget
        return None

    bar = QMenuBar()
    menu = bar.addMenu("AFO")
    preferences = QAction(tr("Настройки…"), bar)
    preferences.setObjectName("macSettings")
    preferences.setMenuRole(QAction.MenuRole.PreferencesRole)
    preferences.setShortcut(QKeySequence(QKeySequence.StandardKey.Preferences))
    preferences.triggered.connect(settings)
    leave = QAction(tr("Завершить AFO"), bar)
    leave.setObjectName("macQuit")
    leave.setMenuRole(QAction.MenuRole.QuitRole)
    leave.setShortcut(QKeySequence(QKeySequence.StandardKey.Quit))
    leave.triggered.connect(quit_all)
    menu.addAction(preferences)
    menu.addAction(leave)
    return bar
