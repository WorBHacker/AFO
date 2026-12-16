"""Text put into another program's field (68.5) and the text selected there taken (67.5, the overlay's): where the
person's cursor stands, in the window that was in front when they began. Windows only.

Taking (67.5): `Reader.selected(target, front=...)` - through Windows' accessibility (UI Automation): no key, the
clipboard untouched; a plain Windows field (EDIT), whose accessibility gives its whole text and no selection, by its
own messages. Where neither reads it - `take(target, clipboard, done)`: Ctrl+C once the keys are let go, the text the
program put into the clipboard, the clipboard's own content back. Never in a terminal: Ctrl+C with nothing selected
stops the program running in it.

`deliver(text, target, clipboard)` - how it went:
- "typed" - up to TYPED_MOST characters, typed as Unicode keystrokes (SendInput): the clipboard is not touched;
- "pasted" - a longer text, through the clipboard and Ctrl+V - kept out of Windows' clipboard history and its
  cloud (Win+V); what the clipboard held before comes back after;
- "changed" - the window in front is no longer `target` (closed, another one chosen): nothing is typed into a
  window the person did not mean - the text is left in the clipboard for Ctrl+V;
- "elevated" - `target` runs as administrator and AFO does not: Windows lets no keystroke of AFO's in - the clipboard;
- "held" - keys are still held (the dictation's Ctrl, Alt; the caller waits for them a moment first): a keystroke
  with them would be a shortcut - the clipboard.

Typing goes only to the window in front, as the keyboard does - Unicode keystrokes, as the agent types
(hub/computer.py `type_text`). No test presses a key: the person's desktop is not the tests' (and GitHub's machines
run no test of real input either, M5.4) - the keystrokes into a real field are checked live (68.9)."""

from __future__ import annotations

import ctypes
import logging
import os
import re
import struct
import sys
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

from PySide6.QtCore import QMimeData, QTimer

from .hotkeys import is_down

log = logging.getLogger("app.grab")

TYPED_MOST = 200  # characters typed; a longer text is pasted (the decision В5 of stage 68)
RESTORE_MS = 600  # the clipboard's own content back after a paste: the program has read it by then
# Windows' formats that keep a clipboard's text out of its history and its cloud (Win+V), as Qt names such formats
UNREMEMBERED = ('application/x-qt-windows-mime;value="CanIncludeInClipboardHistory"',
                'application/x-qt-windows-mime;value="CanUploadToCloudClipboard"')  # fmt: skip
MODIFIERS = (0x10, 0x11, 0x12, 0x5B, 0x5C)  # Shift, Ctrl, Alt, the Windows keys
WINDOWS = sys.platform == "win32"
# (67.5) taking the selection
MOST_TAKEN = 80_000  # characters taken: more than the hub asks about (20 000) - it says so in words - and the API takes
READ_S = 2.0  # accessibility's reading: a program that hangs holds the overlay no longer
COPY_MS = 800  # Ctrl+C: the time the program has to put its selection into the clipboard
HELD_MS = 1500  # the overlay's own keys let go first: Ctrl+C with Alt still held would be Ctrl+Alt+C
ASK_MS = 500  # a field's own message is answered by then, or its program hangs
EDITS = re.compile(r"edit|windowsforms10\.edit\..+", re.IGNORECASE)  # Windows' plain fields, a .NET program's too
# a terminal's window: Ctrl+C with nothing selected stops the program running in it - never sent there
TERMINALS = frozenset({"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "PseudoConsoleWindow", "mintty", "PuTTY",
                       "VirtualConsoleClass", "org.wezfurlong.wezterm"})  # fmt: skip
UIA_TEXT = 10014  # UIA_TextPatternId
EM_GETSEL, WM_GETTEXT, GWL_STYLE, ES_PASSWORD, SMTO_ABORTIFHUNG = 0x00B0, 0x000D, -16, 0x0020, 0x0002

if WINDOWS:
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    _advapi32.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                              ctypes.POINTER(wintypes.DWORD)]  # fmt: skip

    class _KeyInput(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]  # fmt: skip

    class _Union(ctypes.Union):
        _fields_ = [("ki", _KeyInput), ("pad", ctypes.c_byte * 32)]

    class _Input(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _Union)]

    class _GuiThreadInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hwndActive", wintypes.HWND),
                    ("hwndFocus", wintypes.HWND), ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
                    ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND),
                    ("rcCaret", wintypes.RECT)]  # fmt: skip

    _user32.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(_GuiThreadInfo)]
    _user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                                            wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]  # fmt: skip
    _user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t
    _user32.GetClipboardSequenceNumber.restype = wintypes.DWORD


KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0002, 0x0004
VK_CONTROL, VK_V, VK_C = 0x11, 0x56, 0x43
COPY = [(VK_CONTROL, 0, 0), (VK_C, 0, 0), (VK_C, 0, KEYEVENTF_KEYUP), (VK_CONTROL, 0, KEYEVENTF_KEYUP)]  # Ctrl+C


def keystrokes(text: str) -> list[tuple[int, int, int]]:
    """The keystrokes that type `text`: (virtual key, scan code, flags) - each UTF-16 unit of it pressed and let go
    as a Unicode key (a letter of any language, an emoji's two halves); a line's end - Enter."""
    out: list[tuple[int, int, int]] = []
    for line_number, line in enumerate(text.replace("\r\n", "\n").split("\n")):
        if line_number:
            out += [(0x0D, 0, 0), (0x0D, 0, KEYEVENTF_KEYUP)]
        encoded = line.encode("utf-16-le")
        for (unit,) in struct.iter_unpack("<H", encoded):
            out += [(0, unit, KEYEVENTF_UNICODE), (0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)]
    return out


def _send(strokes: list[tuple[int, int, int]]) -> int:
    """The keystrokes into the window in front; how many Windows took."""
    taken = 0
    for at in range(0, len(strokes), 200):
        part = strokes[at : at + 200]
        items = (_Input * len(part))(*[_Input(1, _Union(ki=_KeyInput(vk, scan, flags, 0, 0)))
                                       for vk, scan, flags in part])  # fmt: skip
        taken += _user32.SendInput(len(part), items, ctypes.sizeof(_Input))
    return taken


def foreground() -> int:
    """The window in front now; 0 - none (a locked screen, the desktop switching)."""
    return int(_user32.GetForegroundWindow() or 0) if WINDOWS else 0


def process_of(hwnd: int) -> int:
    if not WINDOWS or not hwnd:
        return 0
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def elevated(hwnd: int) -> bool:
    """Whether the program of this window runs as administrator while AFO does not: Windows keeps AFO's
    keystrokes out of it. A process AFO may not even look into counts as such."""
    if not WINDOWS or not hwnd:
        return False
    return _elevated(process_of(hwnd)) and not _elevated(os.getpid())


def _elevated(pid: int) -> bool:
    process = _kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return True  # not even looked into: a protected or an administrator's program
    token = wintypes.HANDLE()
    try:
        if not _advapi32.OpenProcessToken(process, 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
            return True
        try:
            value, size = wintypes.DWORD(), wintypes.DWORD()
            if not _advapi32.GetTokenInformation(token, 20, ctypes.byref(value), 4, ctypes.byref(size)):  # Elevation
                return False
            return bool(value.value)
        finally:
            _kernel32.CloseHandle(token)
    finally:
        _kernel32.CloseHandle(process)


def held(watch: Callable[[int], bool] = is_down) -> bool:
    """Whether a modifier key is held now: a keystroke typed with it would be a shortcut."""
    return any(watch(vk) for vk in MODIFIERS)


def copy_of(data: QMimeData | None) -> QMimeData:
    """The clipboard's content, every format of it, to be put back after a paste."""
    kept = QMimeData()
    for kind in data.formats() if data is not None else ():
        kept.setData(kind, data.data(kind))
    return kept


def unremembered(data: QMimeData) -> QMimeData:
    """The content marked to stay out of Windows' clipboard history and its cloud (Win+V)."""
    for kind in UNREMEMBERED:
        data.setData(kind, struct.pack("<I", 0))
    return data


def leave(text: str, clipboard: Any) -> None:
    """The text in the clipboard, for the person's own Ctrl+V."""
    clipboard.setText(text)


def paste(text: str, clipboard: Any, *, send: Callable[[list[tuple[int, int, int]]], int] | None = None) -> None:
    """Through the clipboard: the text in it for a moment - not in Windows' clipboard history -, Ctrl+V, and its own
    content back once the program has read it (unless the person copied something meanwhile)."""
    before = copy_of(clipboard.mimeData())
    moment = QMimeData()
    moment.setText(text)
    clipboard.setMimeData(unremembered(moment))
    (send or _send)([(VK_CONTROL, 0, 0), (VK_V, 0, 0), (VK_V, 0, KEYEVENTF_KEYUP), (VK_CONTROL, 0, KEYEVENTF_KEYUP)])

    def restore() -> None:
        now = clipboard.mimeData()
        if now is not None and now.text() == text:
            clipboard.setMimeData(before)

    QTimer.singleShot(RESTORE_MS, restore)


def deliver(text: str, target: int, clipboard: Any, *, watch: Callable[[int], bool] = is_down) -> str:
    """The text where the person's cursor stands in `target` - typed, or pasted - or, where that is not safe, left
    in the clipboard; how it went (see the module's note)."""
    if held(watch):
        leave(text, clipboard)
        return "held"
    if not target or foreground() != target:
        leave(text, clipboard)
        return "changed"
    if elevated(target):
        leave(text, clipboard)
        return "elevated"
    if len(text) <= TYPED_MOST:
        _send(keystrokes(text))
        return "typed"
    paste(text, clipboard)
    return "pasted"


# ---------------------------------------------------------------- (67.5) the text selected in another program


def focus_of(hwnd: int) -> int:
    """The control with the keyboard's focus in this window's program - its own, kept while another program is in
    front; the window itself when its program names none."""
    if not WINDOWS or not hwnd:
        return 0
    info = _GuiThreadInfo(cbSize=ctypes.sizeof(_GuiThreadInfo))
    thread = _user32.GetWindowThreadProcessId(hwnd, None)
    if thread and _user32.GetGUIThreadInfo(thread, ctypes.byref(info)) and info.hwndFocus:
        return int(info.hwndFocus)
    return hwnd


def class_of(hwnd: int) -> str:
    """A window's class: Windows' name of the kind of window it is («Edit», «ConsoleWindowClass»)."""
    if not WINDOWS or not hwnd:
        return ""
    name = ctypes.create_unicode_buffer(256)
    return name.value if _user32.GetClassNameW(hwnd, name, 256) else ""


def alive(hwnd: int) -> bool:
    """Whether the window is still there (not closed)."""
    return bool(WINDOWS and hwnd and _user32.IsWindow(hwnd))


def bring(hwnd: int) -> bool:
    """The window to the front - Windows lets the program in front give the front away (AFO's overlay, clicked)."""
    return bool(WINDOWS and hwnd and _user32.SetForegroundWindow(hwnd))


def clipboard_changes() -> int:
    """Windows' count of the clipboard's changes: another one - something was put in, the same text too."""
    return int(_user32.GetClipboardSequenceNumber()) if WINDOWS else 0


def _ask(hwnd: int, message: int, wparam: int, lparam: int) -> int | None:
    """A message to another program's window, its answer; None - it did not answer in ASK_MS (hangs, or is gone)."""
    result = ctypes.c_size_t()
    if not _user32.SendMessageTimeoutW(hwnd, message, wparam, lparam, SMTO_ABORTIFHUNG, ASK_MS, ctypes.byref(result)):
        return None
    return int(result.value)


def edit_selection(hwnd: int) -> str | None:
    """The selection of Windows' plain field (EDIT; accessibility gives its whole text and no selection), by its own
    messages - Windows carries them between programs; "" - nothing selected, a password's field; None - not such a
    field, or it does not answer."""
    if not WINDOWS or not hwnd or not EDITS.fullmatch(class_of(hwnd)):
        return None
    if _user32.GetWindowLongW(hwnd, GWL_STYLE) & ES_PASSWORD:
        return ""
    start, end = wintypes.DWORD(), wintypes.DWORD()
    if _ask(hwnd, EM_GETSEL, ctypes.addressof(start), ctypes.addressof(end)) is None:
        return None
    begin, stop = int(start.value), min(int(end.value), int(start.value) + MOST_TAKEN)
    if stop <= begin:
        return ""
    text = ctypes.create_string_buffer(2 * (stop + 1))  # the field's text up to the selection's end, in UTF-16 units
    if _ask(hwnd, WM_GETTEXT, stop + 1, ctypes.addressof(text)) is None:
        return None
    return text.raw[2 * begin : 2 * stop].decode("utf-16-le", "replace")  # an emoji's two halves stay one


class Reader:
    """The text selected in another program, read through Windows' accessibility (UI Automation): no key pressed,
    the clipboard untouched. Its calls go in one thread of their own (COM, multithreaded apartment), as the agent's
    (hub/computer.py `Uia`); the caller waits READ_S at most - and UI Automation's own waits are shortened, so a program
    that hangs does not hold the next reading for long."""

    def __init__(self) -> None:
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="grab-uia", initializer=self._start)
        self.U: Any = None
        self.uia: Any = None

    def _start(self) -> None:
        sys.coinit_flags = 0  # COINIT_MULTITHREADED, read by comtypes when it is first imported in this thread
        import comtypes
        import comtypes.client

        comtypes.CoInitializeEx(0)
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient

        self.U = UIAutomationClient
        try:  # its waits shortened (Windows 8 and later): its own are 2 s to connect and 20 s for an answer
            self.uia = comtypes.client.CreateObject(UIAutomationClient.CUIAutomation8,
                                                    interface=UIAutomationClient.IUIAutomation2)  # fmt: skip
            self.uia.ConnectionTimeout, self.uia.TransactionTimeout = 1000, 1500
        except Exception:
            self.uia = comtypes.client.CreateObject(UIAutomationClient.CUIAutomation,
                                                    interface=UIAutomationClient.IUIAutomation)  # fmt: skip

    def warm(self) -> None:
        """Accessibility made ready before the first key: its first start in a program takes a moment."""
        self._pool.submit(lambda: None)

    def selected(self, target: int, *, front: bool) -> Future[str | None]:
        """The text selected in `target`'s program: "" - nothing selected, or a password's field; None - not read this
        way (no such pattern in the program, an error). `front` - `target` is the window in front: the element with
        the keyboard's focus is asked, deep inside it (a web page's field); else its program's focused control."""
        return self._pool.submit(self._read, target, front)

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _read(self, target: int, front: bool) -> str | None:
        focus = focus_of(target)
        element = self.uia.GetFocusedElement() if front else None
        if element is not None and element.CurrentProcessId != process_of(target):
            element = None  # the focus went elsewhere meanwhile
        if element is None:
            element = self.uia.ElementFromHandle(wintypes.HWND(focus))
        if element.CurrentIsPassword:
            return ""
        found = element.GetCurrentPattern(UIA_TEXT)
        if found:
            ranges = found.QueryInterface(self.U.IUIAutomationTextPattern).GetSelection()
            parts = [ranges.GetElement(n).GetText(MOST_TAKEN) for n in range(ranges.Length)]
            return "\n".join(part for part in parts if part)[:MOST_TAKEN]
        return edit_selection(int(element.CurrentNativeWindowHandle or 0) or focus)


def take(target: int, clipboard: Any, done: Callable[[str, str], None], *, front: Callable[[], int] = foreground,
         send: Callable[[list[tuple[int, int, int]]], int] | None = None, watch: Callable[[int], bool] = is_down,
         changes: Callable[[], int] = clipboard_changes) -> None:  # fmt: skip
    """The selection of `target` - the window in front - by Ctrl+C, where accessibility reads none: once the keys are
    let go (the overlay's own: Ctrl+C with Alt held would be another shortcut), Ctrl+C; the text the program put into
    the clipboard; the clipboard's own content back - out of Windows' history: the person copied nothing. `done(text,
    how)` comes later, from the window's event loop: "copied"; or "" and why - "terminal" (Ctrl+C would stop its
    program), "elevated" (Windows lets no key of AFO's in), "held" (the keys not let go), "changed" (another window in
    front), "none" (nothing came: nothing selected, or a program with no Ctrl+C)."""
    began = time.monotonic()
    if class_of(target) in TERMINALS:
        done("", "terminal")
        return
    if elevated(target):
        done("", "elevated")
        return

    def let_go() -> None:
        if held(watch):
            if time.monotonic() - began < HELD_MS / 1000:
                QTimer.singleShot(20, let_go)
            else:
                done("", "held")
        elif front() != target:
            done("", "changed")
        else:
            copy()

    def copy() -> None:
        before, count = copy_of(clipboard.mimeData()), changes()
        (send or _send)(COPY)
        sent = time.monotonic()

        def look() -> None:
            came = changes() != count
            text = clipboard.text() if came else ""
            if not text and time.monotonic() - sent < COPY_MS / 1000:
                QTimer.singleShot(20, look)
                return
            if came:
                clipboard.setMimeData(unremembered(before))
            done(text[:MOST_TAKEN], "copied" if text else "none")

        QTimer.singleShot(20, look)

    let_go()
