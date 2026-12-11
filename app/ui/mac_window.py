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
- The system's glass (Д8.4, Д15.16): on a window drawn by Metal the window is not opaque, AppKit's own glass stands
  under Qt's view, and the window's ground is not drawn under the side panel's shape (Д15.1's layout, as Windows 11's
  Acrylic): what lies behind the window shows through the panel, blurred by macOS itself. macOS 26 and later -
  Liquid Glass (NSGlassEffectView), on by itself (the user, 2026-12-11: «нужно сделать жидкий стекло через сам мак»);
  `ui/macGlass=own` in app.ini keeps the window's own glass (Д7.2). Older macOS has no such view: the window's own
  glass, or with `ui/macGlass=system` the sidebar's material (NSVisualEffectView) - the trial of Д8.4.
  All of AFO's window is one picture of Qt's, and AppKit's glass is a layer of its own: it lies under all of that
  picture or over all of it. Under it - the side panel's strip.
- The windows in the middle on that glass (Д15.17; the user, 2026-12-11: «что насчёт окон в самом ПО у них нет
  liqiud glass»): they are drawn in a second picture of Qt's, a child window over the window's own (mac_layer.py),
  and between the two pictures stands a plate of Liquid Glass for each - a view of AppKit's inside Qt's own view,
  under the child's (glass_plate, plate_place): macOS blurs and bends under it what the window itself draws there.
  The menus and the lists under the capsule - in a third picture, a see-through window of its own that rides the
  main one (ride), each on a plate under that picture: there macOS blurs all that is behind, the side panel's glass
  too (Д15.18).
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


APPKIT = "/System/Library/Frameworks/AppKit.framework/AppKit"
SYSTEM_GLASS = "ui/macGlass"  # app.ini: "own" - the window's own glass; "system" - AppKit's, on an older macOS too
LIQUID_GLASS = "NSGlassEffectView"  # macOS 26: Liquid Glass as a view of AppKit's own
REGULAR = 0  # NSGlassEffectViewStyleRegular
SIDEBAR, BEHIND_WINDOW, ACTIVE = (
    7,
    0,
    1,
)  # NSVisualEffectMaterialSidebar, NSVisualEffectBlendingModeBehindWindow, …StateActive
WIDTH_SIZABLE, HEIGHT_SIZABLE = 2, 16  # NSViewWidthSizable, NSViewHeightSizable
BELOW = -1  # NSWindowBelow
GLASS_ID = "AFO.systemGlass"
# how far past the side panel's right edge the glass under it reaches: the ground Qt draws beside the panel covers
# that, so a panel dragged wider never shows the bare desktop for the frame AppKit's view is behind Qt's picture
GLASS_SLACK = 24
DARK_AQUA, AQUA = "NSAppearanceNameDarkAqua", "NSAppearanceNameAqua"


def _string(text: str) -> int:
    """An autoreleased NSString: inside a pool."""
    return _send(ctypes.c_void_p, ctypes.c_char_p)(_objc().objc_getClass(b"NSString"), _sel("stringWithUTF8String:"),
                                                   text.encode())  # fmt: skip


def liquid_glass() -> bool:
    """macOS's own Liquid Glass is here: AppKit has its view (macOS 26 and later)."""
    if not MAC:
        return False
    ctypes.CDLL(APPKIT)  # a window's Qt has it loaded, the tests' offscreen one may not
    return bool(_objc().objc_getClass(LIQUID_GLASS.encode()))


def wants_system_glass(settings) -> bool:
    """The system's glass under the side panel, on a Mac. Where macOS has Liquid Glass - by itself, as Windows 11
    turns its own on (Design.md, Д15.1, Д15.16); `ui/macGlass=own` in app.ini keeps the window's own glass. An older
    macOS - only by the word `ui/macGlass=system` (the trial of Д8.4: the sidebar's material). Only for a window of
    AppKit's own: a Qt without one (the tests' offscreen) has nothing to put the glass under, and a window that
    believed in it left its ground undrawn (found by the ground's tests, 2026-12-11)."""
    if not MAC or QGuiApplication.platformName() != "cocoa":
        return False
    word = str(settings.value(SYSTEM_GLASS, "") or "").strip().lower()
    return word == "system" or (word != "own" and liquid_glass())


def system_glass(window: QWindow, *, dark: bool = True, reach: float | None = None) -> bool:
    """AppKit's glass under Qt's view, the window not opaque (Qt's own view is transparent where the QML draws
    nothing: its window was made with an alpha channel). False without an AppKit window.
    macOS 26 and later - Liquid Glass (NSGlassEffectView), its regular style: over a white page behind the window
    the clear one left the panel's softer words grey on grey (the shots of 2026-12-11). `reach` points wide from the
    window's left edge - the side panel and GLASS_SLACK more - and as tall as the window: macOS blurs what is behind
    that strip, not behind all of the window. Its own rim lies under the ground Qt draws round the panel - the
    panel's rim is the window's (GlassRim.qml), as over Windows' glass.
    Older macOS - the sidebar's material (NSVisualEffectView) under the whole view.
    `dark`: AFO's theme - the glass is dark or light as the window, whatever the system's own look is."""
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
        liquid = objc.objc_getClass(LIQUID_GLASS.encode())
        if liquid:
            glass = _send(ctypes.c_void_p)(liquid, _sel("alloc"))
            wide = bounds.w if reach is None else reach
            glass = _send(ctypes.c_void_p, Rect)(glass, _sel("initWithFrame:"), Rect(0, 0, wide, bounds.h))
            _send(None, ctypes.c_long)(glass, _sel("setStyle:"), REGULAR)
            _send(None, ctypes.c_double)(glass, _sel("setCornerRadius:"), 0.0)  # its corners are under Qt's ground
            sizable = HEIGHT_SIZABLE if reach is not None else WIDTH_SIZABLE | HEIGHT_SIZABLE
        else:
            glass = _send(ctypes.c_void_p)(objc.objc_getClass(b"NSVisualEffectView"), _sel("alloc"))
            glass = _send(ctypes.c_void_p, Rect)(glass, _sel("initWithFrame:"), Rect(0, 0, bounds.w, bounds.h))
            _send(None, ctypes.c_long)(glass, _sel("setMaterial:"), SIDEBAR)
            _send(None, ctypes.c_long)(glass, _sel("setBlendingMode:"), BEHIND_WINDOW)
            _send(None, ctypes.c_long)(glass, _sel("setState:"), ACTIVE)
            sizable = WIDTH_SIZABLE | HEIGHT_SIZABLE
        _send(None, ctypes.c_ulong)(glass, _sel("setAutoresizingMask:"), sizable)
        _send(None, ctypes.c_void_p)(glass, _sel("setIdentifier:"), _string(GLASS_ID))  # AFO's own, to be found
        frame = _send(ctypes.c_void_p)(content, _sel("superview"))  # the window's frame view: Qt's view on top
        _send(None, ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p)(frame, _sel("addSubview:positioned:relativeTo:"),
                                                                     glass, BELOW, content)  # fmt: skip
        _send(None)(glass, _sel("release"))  # its superview holds it
    finally:
        objc.objc_autoreleasePoolPop(pool)
    glass_theme(window, dark)
    return True


def _glass_view(ns: int) -> int | None:
    """AFO's glass among the views under Qt's own in the window's frame view; None - nothing of AFO's under it."""
    content = _send(ctypes.c_void_p)(ns, _sel("contentView"))
    frame = _send(ctypes.c_void_p)(content, _sel("superview"))
    views = _send(ctypes.c_void_p)(frame, _sel("subviews"))
    count = _send(ctypes.c_ulong)(views, _sel("count"))
    for i in range(count):  # back to front
        view = _send(ctypes.c_void_p, ctypes.c_ulong)(views, _sel("objectAtIndex:"), i)
        if view == content:
            return None  # Qt's view came first
        name = _send(ctypes.c_void_p)(view, _sel("identifier"))
        if name and _send(ctypes.c_char_p)(name, _sel("UTF8String")) == GLASS_ID.encode():
            return view
    return None


def glass_theme(window: QWindow, dark: bool) -> bool:
    """The glass under the window dark or light, as AFO's theme is now: left to itself it follows the system's
    look, and under a light AFO on a dark macOS the panel's glass was dark. False where no glass stands."""
    ns = _ns_window(window)
    view = _glass_view(ns) if ns is not None else None
    if view is None:
        return False
    objc = _objc()
    pool = objc.objc_autoreleasePoolPush()
    try:
        look = _send(ctypes.c_void_p, ctypes.c_void_p)(objc.objc_getClass(b"NSAppearance"), _sel("appearanceNamed:"),
                                                       _string(DARK_AQUA if dark else AQUA))  # fmt: skip
        _send(None, ctypes.c_void_p)(view, _sel("setAppearance:"), look)
    finally:
        objc.objc_autoreleasePoolPop(pool)
    return True


def glass_reach(window: QWindow, reach: float) -> bool:
    """The strip of Liquid Glass under the window `reach` points wide from its left edge: the side panel's right edge
    moved. False where no such strip stands (the older material lies under the whole view and grows with it)."""
    ns = _ns_window(window)
    view = _glass_view(ns) if ns is not None else None
    if view is None or glass_under(window)["kind"] != LIQUID_GLASS:
        return False
    frame = _send(Rect)(view, _sel("frame"))
    _send(None, Rect)(view, _sel("setFrame:"), Rect(0, 0, reach, frame.h))
    return True


def glass_under(window: QWindow) -> dict:
    """What of AppKit's stands under Qt's view (the tests' look): its kind (the view's class; "" - nothing), its
    frame in the window from the left and the bottom, whether it is dark."""
    ns = _ns_window(window)
    view = _glass_view(ns) if ns is not None else None
    if view is None:
        return {"kind": "", "frame": [], "dark": None}
    objc = _objc()
    kind = ""  # by what it is, not by its class's name: AppKit watches the view through a subclass of its own
    for name in (LIQUID_GLASS, "NSVisualEffectView"):
        found = objc.objc_getClass(name.encode())
        if found and _send(ctypes.c_bool, ctypes.c_void_p)(view, _sel("isKindOfClass:"), found):
            kind = name
            break
    frame = _send(Rect)(view, _sel("frame"))
    look = _send(ctypes.c_void_p)(view, _sel("appearance"))
    name = _send(ctypes.c_void_p)(look, _sel("name")) if look else None
    said = _send(ctypes.c_char_p)(name, _sel("UTF8String")).decode() if name else ""
    return {
        "kind": kind,
        "frame": [frame.x, frame.y, frame.w, frame.h],
        "dark": None if not said else said == DARK_AQUA,
    }


PLATE_ID = "AFO.glassPlate"


def _qt_view(window: QWindow) -> int | None:
    """Qt's own view of a window in AppKit (the window is made if it was not yet); None off a Mac's own Qt."""
    if not MAC or QGuiApplication.platformName() != "cocoa":
        return None
    return int(window.winId()) or None


def glass_plate(window: QWindow, *, dark: bool = True, behind: bool = False) -> int | None:
    """A plate of Liquid Glass for what stands over a Mac's window (mac_layer.py).
    Without `behind` - inside the window's own view: over Qt's picture of the window and under every other view in
    it - under the picture of a child window of Qt's, where the windows in the middle are drawn (Design.md, Д15.17).
    macOS blurs and bends under the plate what the window itself draws there.
    With `behind` - under all of the window's picture, in its frame view: `window` is the menus' own see-through
    window over the main one (Д15.18), and macOS blurs under the plate all that lies behind that window - the main
    window as it is on the screen, its side panel's glass too. A plate inside the main window's view cannot: one
    glass does not see through another in the same window, and a menu over the side panel was a dark plate.
    Hidden and of no size until plate_place() puts it somewhere. None where macOS has no Liquid Glass, or without
    an AppKit window. `dark`: AFO's theme, as for the glass under the window."""
    view = _qt_view(window)
    objc = _objc()
    liquid = objc.objc_getClass(LIQUID_GLASS.encode()) if view else None
    if not liquid:
        return None
    pool = objc.objc_autoreleasePoolPush()
    try:
        plate = _send(ctypes.c_void_p)(liquid, _sel("alloc"))
        plate = _send(ctypes.c_void_p, Rect)(plate, _sel("initWithFrame:"), Rect(0, 0, 0, 0))
        _send(None, ctypes.c_long)(plate, _sel("setStyle:"), REGULAR)
        _send(None, ctypes.c_bool)(plate, _sel("setHidden:"), True)
        _send(None, ctypes.c_void_p)(plate, _sel("setIdentifier:"), _string(PLATE_ID))
        holder, over = (_send(ctypes.c_void_p)(view, _sel("superview")), view) if behind else (view, None)
        _send(None, ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p)(holder, _sel("addSubview:positioned:relativeTo:"),
                                                                     plate, BELOW, over)  # fmt: skip
        _send(None)(plate, _sel("release"))  # the view it is in holds it
    finally:
        objc.objc_autoreleasePoolPop(pool)
    plate_theme(plate, dark)
    return plate


def _plate_holder(plate: int) -> tuple[bool, float]:
    """Whether the view a plate is in counts from the top, as Qt does (Qt's own view), and that view's height."""
    holder = _send(ctypes.c_void_p)(plate, _sel("superview"))
    if not holder:
        return True, 0.0
    return bool(_send(ctypes.c_bool)(holder, _sel("isFlipped"))), _send(Rect)(holder, _sel("bounds")).h


def plate_place(plate: int, frame: tuple[float, float, float, float], radius: float, alpha: float) -> None:
    """The plate at `frame` - x, y from the window's left and top, as Qt counts, width, height - with corners of
    `radius`, shown through by `alpha`: 0 hides it."""
    x, y, wide, tall = frame
    shown = alpha > 0 and wide > 0 and tall > 0
    if shown:
        from_top, height = _plate_holder(plate)
        _send(None, Rect)(plate, _sel("setFrame:"), Rect(x, y if from_top else height - y - tall, wide, tall))
        _send(None, ctypes.c_double)(plate, _sel("setCornerRadius:"), float(radius))
        _send(None, ctypes.c_double)(plate, _sel("setAlphaValue:"), min(1.0, float(alpha)))
    _send(None, ctypes.c_bool)(plate, _sel("setHidden:"), not shown)


def plate_theme(plate: int, dark: bool) -> None:
    """The plate dark or light as AFO's theme, whatever the system's own look is."""
    objc = _objc()
    pool = objc.objc_autoreleasePoolPush()
    try:
        look = _send(ctypes.c_void_p, ctypes.c_void_p)(objc.objc_getClass(b"NSAppearance"), _sel("appearanceNamed:"),
                                                       _string(DARK_AQUA if dark else AQUA))  # fmt: skip
        _send(None, ctypes.c_void_p)(plate, _sel("setAppearance:"), look)
    finally:
        objc.objc_autoreleasePoolPop(pool)


def plate_drop(plate: int) -> None:
    """The plate out of the window: the view it was in held it, so it is gone."""
    _send(None)(plate, _sel("removeFromSuperview"))


def plates(window: QWindow, *, behind: bool = False) -> list[dict]:
    """The plates of Liquid Glass inside the window's own view - or, with `behind`, under it -, back to front (the
    tests' look): each one's frame from the window's left and top, its corners' radius, how much it shows, whether
    it is hidden, whether dark."""
    view = _qt_view(window)
    if view is None:
        return []
    holder = _send(ctypes.c_void_p)(view, _sel("superview")) if behind else view
    views = _send(ctypes.c_void_p)(holder, _sel("subviews")) if holder else None
    found = []
    for i in range(_send(ctypes.c_ulong)(views, _sel("count")) if views else 0):
        one = _send(ctypes.c_void_p, ctypes.c_ulong)(views, _sel("objectAtIndex:"), i)
        name = _send(ctypes.c_void_p)(one, _sel("identifier"))
        if not name or _send(ctypes.c_char_p)(name, _sel("UTF8String")) != PLATE_ID.encode():
            continue
        frame = _send(Rect)(one, _sel("frame"))
        from_top, height = _plate_holder(one)
        look = _send(ctypes.c_void_p)(one, _sel("appearance"))
        look = _send(ctypes.c_void_p)(look, _sel("name")) if look else None
        said = _send(ctypes.c_char_p)(look, _sel("UTF8String")).decode() if look else ""
        found.append({
            "frame": [frame.x, frame.y if from_top else height - frame.y - frame.h, frame.w, frame.h],
            "radius": _send(ctypes.c_double)(one, _sel("cornerRadius")),
            "alpha": _send(ctypes.c_double)(one, _sel("alphaValue")),
            "hidden": bool(_send(ctypes.c_bool)(one, _sel("isHidden"))),
            "dark": None if not said else said == DARK_AQUA,
        })  # fmt: skip
    return found


ABOVE = 1  # NSWindowAbove


def ride(window: QWindow, on: QWindow) -> bool:
    """`window` - a see-through window of AFO's own over `on`, the main one (the menus' picture, Д15.18) - is made
    a child of `on` in AppKit's sense: it keeps its place over it, moves with it, goes to the Dock and to another
    desktop with it. Nothing of its own is drawn but Qt's picture: not opaque, no shadow. A press anywhere in it
    is its own, on its empty places too (macOS lets a press through the empty places of a see-through window to
    what is under it until the window says otherwise): a press beside a menu closes the menu. False without AppKit
    windows."""
    child, parent = _ns_window(window), _ns_window(on)
    if child is None or parent is None:
        return False
    objc = _objc()
    pool = objc.objc_autoreleasePoolPush()
    try:
        _send(None, ctypes.c_bool)(child, _sel("setOpaque:"), False)
        clear = _send(ctypes.c_void_p)(objc.objc_getClass(b"NSColor"), _sel("clearColor"))
        _send(None, ctypes.c_void_p)(child, _sel("setBackgroundColor:"), clear)
        _send(None, ctypes.c_bool)(child, _sel("setHasShadow:"), False)
        _send(None, ctypes.c_bool)(child, _sel("setIgnoresMouseEvents:"), False)
        if _send(ctypes.c_void_p)(child, _sel("parentWindow")) != parent:
            _send(None, ctypes.c_void_p, ctypes.c_long)(parent, _sel("addChildWindow:ordered:"), child, ABOVE)
    finally:
        objc.objc_autoreleasePoolPop(pool)
    return True


def alight(window: QWindow) -> None:
    """`window` rides its parent no more (it is about to hide: a child window ordered out is let go first)."""
    child = _ns_window(window)
    parent = _send(ctypes.c_void_p)(child, _sel("parentWindow")) if child is not None else None
    if parent:
        _send(None, ctypes.c_void_p)(parent, _sel("removeChildWindow:"), child)


def rides(window: QWindow, on: QWindow) -> bool:
    """Whether `window` is `on`'s child in AppKit's sense now (the tests' look)."""
    child, parent = _ns_window(window), _ns_window(on)
    return child is not None and parent is not None and _send(ctypes.c_void_p)(child, _sel("parentWindow")) == parent


def takes_keys(window: QWindow) -> bool:
    """Whether macOS would make the window the one the keyboard goes to (the tests' look): the menus' never."""
    ns = _ns_window(window)
    return ns is not None and bool(_send(ctypes.c_bool)(ns, _sel("canBecomeKeyWindow")))


def material_under(window: QWindow) -> bool:
    """Whether AppKit's glass stands under Qt's view and shows (the window is not opaque); False without an AppKit
    window."""
    ns = _ns_window(window)
    return ns is not None and _glass_view(ns) is not None and not _send(ctypes.c_bool)(ns, _sel("isOpaque"))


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
