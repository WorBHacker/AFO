"""The agent at the desktop, seen by the person, on a Mac (M5.3а; `app/ui/computer_view.py` is both systems' side):
where the window the agent controls is now, the frame and the bar kept on screen while another program is in front,
and ⌃⌥⌘. - the Mac's own hot key - stopping the agent from anywhere.

- The window's place: the window server's list (`hub.computer_mac`), in points - a Mac's Qt counts in points too, so
  nothing is scaled; minimized, on another desktop or gone - None (no frame around nothing).
- Qt's Tool windows are a Mac's panels, and a panel hides whenever its program is not the front one - while the agent
  acts, the front one is always another program. Qt's own switch (`_q_macAlwaysShowToolWindow`) keeps them, and the
  window itself (AppKit) is told so again each time it is shown, and to be on every desktop, a full-screen program's
  too.
- The hot key: Carbon's `RegisterEventHotKey` - no permission asked (Accessibility or Input Monitoring are for
  watching every key; this is one key given to AFO), the key does not go on to the program in front. Only while the
  agent acts, as on Windows.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import functools
import itertools
import logging
from collections.abc import Callable

from PySide6.QtGui import QGuiApplication, QWindow

log = logging.getLogger("app.ui.computer_view_mac")

STOP_KEYS = "⌃⌥⌘."
PERIOD = 0x2F  # kVK_ANSI_Period
CMD, OPTION, CONTROL = 1 << 8, 1 << 11, 1 << 12  # cmdKey, optionKey, controlKey
KEYBOARD, HOT_KEY_PRESSED = 0x6B657962, 5  # kEventClassKeyboard 'keyb', kEventHotKeyPressed
DIRECT_OBJECT, HOT_KEY_ID = 0x2D2D2D2D, 0x686B6964  # kEventParamDirectObject '----', typeEventHotKeyID 'hkid'
SIGNATURE = 0x41464F53  # 'AFOS': AFO's own keys
NOT_HANDLED = -9874  # eventNotHandledErr: another key's - for its own handler
# NSWindowCollectionBehavior: on every desktop and beside a full-screen program; the bits each of these excludes
ALL_DESKTOPS, MOVE_TO_ACTIVE, FULL_SCREEN_PRIMARY, FULL_SCREEN_TOO, FULL_SCREEN_NONE = 1, 2, 1 << 7, 1 << 8, 1 << 9
_ids = itertools.count(1)


def window_place(number: int) -> tuple[int, int, int, int] | None:
    """Where the window is now (points, from the main screen's top left); None when it is not on screen."""
    from hub.computer_mac import ONE_WINDOW, _listed

    found = next((e for e in _listed(ONE_WINDOW, number) if e["id"] == number), None) if number else None
    return found["rect"] if found and found["onscreen"] else None


# ---------------------------------------------------------------- the frame's windows: AppKit's own word


@functools.cache
def _objc() -> ctypes.CDLL:
    objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    return objc


def _send(restype, *argtypes):
    """objc_msgSend with this message's own prototype (arm64: a variadic call would not do)."""
    return ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p, *argtypes)(("objc_msgSend", _objc()))


def _sel(name: str) -> int:
    return _objc().sel_registerName(name.encode())


def _stay(window: QWindow) -> None:
    """The shown window's AppKit side: it does not hide with AFO not in front, and is on every desktop."""
    if QGuiApplication.platformName() != "cocoa":
        return  # tests' offscreen Qt: no AppKit window
    ns = _send(ctypes.c_void_p)(int(window.winId()), _sel("window"))
    if not ns:
        return
    _send(None, ctypes.c_bool)(ns, _sel("setHidesOnDeactivate:"), False)
    behavior = _send(ctypes.c_ulong)(ns, _sel("collectionBehavior"))
    behavior &= ~(MOVE_TO_ACTIVE | FULL_SCREEN_PRIMARY | FULL_SCREEN_NONE)  # AppKit refuses them together with these
    _send(None, ctypes.c_ulong)(ns, _sel("setCollectionBehavior:"), behavior | ALL_DESKTOPS | FULL_SCREEN_TOO)


def keep_shown(window: QWindow) -> None:
    """The frame's or the bar's window stays on screen while another program is in front (before it is first shown:
    Qt reads its switch when it makes the panel)."""
    window.setProperty("_q_macAlwaysShowToolWindow", True)
    window.visibleChanged.connect(lambda visible: _stay(window) if visible else None)
    if window.isVisible():
        _stay(window)


# ---------------------------------------------------------------- the stop key: Carbon's hot key


class _HotKeyID(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


class _EventType(ctypes.Structure):
    _fields_ = [("eventClass", ctypes.c_uint32), ("eventKind", ctypes.c_uint32)]


_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)


@functools.cache
def _carbon() -> ctypes.CDLL:
    carbon = ctypes.CDLL(ctypes.util.find_library("Carbon"))
    p, u32 = ctypes.c_void_p, ctypes.c_uint32
    for fn, args in (
        ("InstallEventHandler", [p, _HANDLER, ctypes.c_ulong, ctypes.POINTER(_EventType), p, ctypes.POINTER(p)]),
        ("RemoveEventHandler", [p]),
        ("RegisterEventHotKey", [u32, u32, _HotKeyID, p, u32, ctypes.POINTER(p)]),
        ("UnregisterEventHotKey", [p]),
        ("GetEventParameter", [p, u32, u32, p, ctypes.c_ulong, p, p]),
    ):
        getattr(carbon, fn).argtypes, getattr(carbon, fn).restype = args, ctypes.c_int32
    carbon.GetEventDispatcherTarget.restype = p
    return carbon


class MacStopKey:
    """⌃⌥⌘. from anywhere stops the agent - the Mac's hot key, registered only while it controls the computer; taken
    by another program - said in the log, «Стоп» works from the bar and the menu bar's menu."""

    def __init__(self, pressed: Callable[[], None]):
        self._pressed = pressed
        self._id = next(_ids)  # each its own: an old window's handler lets another's key go by
        self._handler = _HANDLER(self._event)  # kept: Carbon holds only the pointer
        self._installed = ctypes.c_void_p()
        self._key = ctypes.c_void_p()

    @property
    def on(self) -> bool:
        return bool(self._key.value)

    def set_on(self, on: bool) -> None:
        if on == self.on:
            return
        carbon = _carbon()
        if not on:
            carbon.UnregisterEventHotKey(self._key)
            self._key = ctypes.c_void_p()
            return
        target = carbon.GetEventDispatcherTarget()
        if not self._installed.value:
            kinds = (_EventType * 1)(_EventType(KEYBOARD, HOT_KEY_PRESSED))
            status = carbon.InstallEventHandler(target, self._handler, 1, kinds, None, ctypes.byref(self._installed))
            if status:
                log.warning("the stop key's handler was refused (%s): «Стоп» works from the bar", status)
                return
        status = carbon.RegisterEventHotKey(PERIOD, CMD | OPTION | CONTROL, _HotKeyID(SIGNATURE, self._id), target, 0,
                                            ctypes.byref(self._key))  # fmt: skip
        if status:
            self._key = ctypes.c_void_p()
            log.warning(
                "%s is taken by another program (%s): «Стоп» works from the bar and the menu", STOP_KEYS, status
            )

    def close(self) -> None:
        self.set_on(False)
        if self._installed.value:
            _carbon().RemoveEventHandler(self._installed)
            self._installed = ctypes.c_void_p()

    def _event(self, _call: int | None, event: int | None, _data: int | None) -> int:
        found = _HotKeyID()
        try:
            status = _carbon().GetEventParameter(event, DIRECT_OBJECT, HOT_KEY_ID, None, ctypes.sizeof(found), None,
                                                 ctypes.byref(found))  # fmt: skip
            if status or found.signature != SIGNATURE or found.id != self._id:
                return NOT_HANDLED
            self._pressed()
        except Exception:  # never out into Carbon's own code
            log.exception("the stop key")
        return 0
