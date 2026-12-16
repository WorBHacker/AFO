"""Keys heard from any program (68.5; the shared ground 67.1 plans for the overlay and «Стоп»): each registered by
RegisterHotKey on a message-only window of their own - not the main window's: the tests' windows have no real one,
and a key must live while the main window hides in the tray -, its press told at once and its release by watching the
key (`GetAsyncKeyState`): Windows tells only the press. A key another program holds is said outward («taken»), not
only logged. Windows only: elsewhere `register` says «unavailable» (a Mac's keys - 68.8).

    keys = Hotkeys()
    keys.pressed.connect(...); keys.released.connect(...)
    keys.register("dictation", "Ctrl+Alt+D")  # "" - heard; else why not: "taken", "unknown", "unavailable"

A key is written as the window says it: modifiers (Ctrl, Alt, Shift, Win) and one key - a letter, a digit, F1-F24,
Space, Insert, Home, End, PageUp, PageDown, Pause - joined by «+», any order, any case. A key of the window's settings
is chosen by pressing it (`KeyCatcher`: the dictation's, 68.6; «Спросить AFO»'s, 67.7)."""

from __future__ import annotations

import ctypes
import logging
import sys
from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication

log = logging.getLogger("app.hotkeys")

MODS = {"ctrl": 0x0002, "control": 0x0002, "alt": 0x0001, "shift": 0x0004, "win": 0x0008}
MOD_NOREPEAT = 0x4000  # a held key is one press, not a press each repeat
NAMED = {"space": 0x20, "insert": 0x2D, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "pause": 0x13,
         **{f"f{n}": 0x6F + n for n in range(1, 25)}}  # fmt: skip
WM_HOTKEY = 0x0312
HWND_MESSAGE = -3
WATCH_MS = 25  # how often a held key is looked at
ERROR_HOTKEY_ALREADY_REGISTERED = 1409
WINDOWS = sys.platform == "win32"
# a key caught in the window: its modifiers as the window writes them, in this order
QT_MODIFIERS = ((Qt.KeyboardModifier.ControlModifier, "Ctrl"), (Qt.KeyboardModifier.AltModifier, "Alt"),
                (Qt.KeyboardModifier.ShiftModifier, "Shift"), (Qt.KeyboardModifier.MetaModifier, "Win"))  # fmt: skip
# "off": the window hears no key from other programs - a test's AFO (tests/conftest.py `isolation`) takes none of the
# person's keys, nor their microphone by one
KEYS_ENV = "LOCALCHAT_KEYS"


def parse(keys: str) -> tuple[int, int] | None:
    """«Ctrl+Alt+D» -> (modifiers, virtual key); None - not a key this module registers: no modifier (a bare key
    would be taken from every program), more than one key, or a key it does not name."""
    names = [part.strip().lower() for part in str(keys or "").split("+") if part.strip()]
    mods = sum({MODS[name] for name in names if name in MODS})
    rest = [name for name in names if name not in MODS]
    if not mods or len(rest) != 1:
        return None
    (key,) = rest
    if key in NAMED:
        return mods, NAMED[key]
    if len(key) == 1 and key.isascii() and key.isalnum():
        return mods, ord(key.upper())
    return None


def named(vk: int) -> str:
    """(68.6) A key by its virtual key, as `parse` reads it and the window shows it: «D», «7», «F9», «PageUp»; "" - not
    one this module registers (a modifier, an arrow, Enter...)."""
    if 0x41 <= vk <= 0x5A or 0x30 <= vk <= 0x39:
        return chr(vk)
    name = next((n for n, key in NAMED.items() if key == vk), "")
    shown = name.upper() if name[:1] == "f" else name.capitalize()
    return {"pageup": "PageUp", "pagedown": "PageDown"}.get(name, shown)


def is_down(vk: int) -> bool:
    """Whether a key is held now, whichever program is in front."""
    return bool(_user32.GetAsyncKeyState(vk) & 0x8000) if WINDOWS else False


class KeyCatcher(QObject):
    """The next key pressed in AFO's window, with its modifiers - a key chosen by pressing it (the dictation's, 68.6;
    «Спросить AFO»'s, 67.7): `caught` with it written as `parse` reads it («Ctrl+Alt+D»), or `stopped` - Esc alone.
    While it catches, no shortcut of the window's takes a key; a modifier alone, an arrow, Enter - the next key is
    waited for."""

    caught = Signal(str)
    stopped = Signal()

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.on = False

    def start(self) -> None:
        if not self.on:
            self.on = True
            QGuiApplication.instance().installEventFilter(self)

    def stop(self) -> None:
        if self.on:
            self.on = False
            QGuiApplication.instance().removeEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if not self.on or event.type() not in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride):
            return False
        if event.type() == QEvent.Type.ShortcutOverride:
            event.accept()  # the key comes to the window as a press, which is caught below
            return True
        mods = event.modifiers()
        if event.key() == Qt.Key.Key_Escape and mods == Qt.KeyboardModifier.NoModifier:
            self.stop()
            self.stopped.emit()
            return True
        if name := named(event.nativeVirtualKey()):
            self.stop()
            self.caught.emit("+".join([*(shown for mod, shown in QT_MODIFIERS if mods & mod), name]))
        return True


if WINDOWS:
    from ctypes import wintypes

    _LRESULT = ctypes.c_ssize_t
    _WNDPROC = ctypes.WINFUNCTYPE(_LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    class _WNDCLASS(ctypes.Structure):
        _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", _WNDPROC), ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                    ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                    ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]  # fmt: skip

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    _kernel32.GetModuleHandleW.restype = wintypes.HMODULE  # a handle is 64 bits: ctypes' int would cut it
    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = ctypes.c_short
    _user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _user32.DefWindowProcW.restype = _LRESULT
    _user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                        wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]  # fmt: skip
    _user32.CreateWindowExW.restype = wintypes.HWND
    _user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    _user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.DestroyWindow.argtypes = [wintypes.HWND]
    _user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]

    _windows: dict[int, Hotkeys] = {}  # a window's handle -> its keys: one window class serves every Hotkeys

    @_WNDPROC
    def _proc(hwnd, message, wparam, lparam):
        if message == WM_HOTKEY and (owner := _windows.get(int(hwnd or 0))) is not None:
            owner._hit(int(wparam))
            return 0
        return _user32.DefWindowProcW(hwnd, message, wparam, lparam)

    _CLASS = "AFOHotkeys"
    _class_made = False

    def _window() -> int:
        global _class_made
        instance = _kernel32.GetModuleHandleW(None)
        if not _class_made:
            kind = _WNDCLASS(0, _proc, 0, 0, instance, None, None, None, None, _CLASS)
            # 1410: the class is there already (ERROR_CLASS_ALREADY_EXISTS)
            if not _user32.RegisterClassW(ctypes.byref(kind)) and ctypes.get_last_error() != 1410:
                raise OSError(ctypes.get_last_error(), "RegisterClassW")
            _class_made = True
        hwnd = _user32.CreateWindowExW(0, _CLASS, "AFO keys", 0, 0, 0, 0, 0, HWND_MESSAGE, None, instance, None)
        if not hwnd:
            raise OSError(ctypes.get_last_error(), "CreateWindowExW")
        return int(hwnd)


class Hotkeys(QObject):
    """The keys of one owner (the window), on a message-only window of their own. `watch` - how a held key is read
    (`is_down`; the tests' own)."""

    pressed = Signal(str)
    released = Signal(str)

    def __init__(self, parent: QObject | None = None, *, watch: Callable[[int], bool] = is_down):
        super().__init__(parent)
        self._watch = watch
        self._keys: dict[str, tuple[int, int, int]] = {}  # name -> (id, modifiers, virtual key)
        self._held: dict[str, int] = {}  # name -> its virtual key, while it is held
        self._next = 1
        self.hwnd = _window() if WINDOWS else 0
        if self.hwnd:
            _windows[self.hwnd] = self
        self._timer = QTimer(self, interval=WATCH_MS)
        self._timer.timeout.connect(self._look)

    def register(self, name: str, keys: str) -> str:
        """The key `keys` heard as `name`: "" - it is; "taken" - another program (or another AFO) holds it,
        "unknown" - not a key this module knows, "unavailable" - not on this system."""
        self.unregister(name)
        parsed = parse(keys)
        if parsed is None:
            return "unknown"
        if not self.hwnd:
            return "unavailable"
        mods, vk = parsed
        number = self._next
        self._next += 1
        if not _user32.RegisterHotKey(self.hwnd, number, mods | MOD_NOREPEAT, vk):
            error = ctypes.get_last_error()
            log.warning("the key %s (%s) is not heard: %s", keys, name,
                        "another program holds it" if error == ERROR_HOTKEY_ALREADY_REGISTERED else error)  # fmt: skip
            return "taken"
        self._keys[name] = (number, mods, vk)
        return ""

    def unregister(self, name: str) -> None:
        found = self._keys.pop(name, None)
        self._held.pop(name, None)
        if found is not None and self.hwnd:
            _user32.UnregisterHotKey(self.hwnd, found[0])

    def press(self, name: str) -> None:
        """A press as Windows tells it, sent to this window's own queue (the tests: no key is touched)."""
        if (found := self._keys.get(name)) is not None and self.hwnd:
            _user32.PostMessageW(self.hwnd, WM_HOTKEY, found[0], 0)

    def _hit(self, number: int) -> None:
        name = next((n for n, (k, _m, _v) in self._keys.items() if k == number), None)
        if name is None:
            return
        self._held[name] = self._keys[name][2]
        self.pressed.emit(name)
        if not self._timer.isActive():
            self._timer.start()

    def _look(self) -> None:
        for name, vk in list(self._held.items()):
            if not self._watch(vk):
                del self._held[name]
                self.released.emit(name)
        if not self._held:
            self._timer.stop()

    def close(self) -> None:
        for name in list(self._keys):
            self.unregister(name)
        self._timer.stop()
        if self.hwnd:
            _windows.pop(self.hwnd, None)
            _user32.DestroyWindow(self.hwnd)
            self.hwnd = 0
