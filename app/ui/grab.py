"""Text put into another program's field (68.5; 67.5 plans its other half - taking the selected text): where the
person's cursor stands, in the window that was in front when they began. Windows only.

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
import os
import struct
import sys
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QMimeData, QTimer

from .hotkeys import is_down

TYPED_MOST = 200  # characters typed; a longer text is pasted (the decision В5 of stage 68)
RESTORE_MS = 600  # the clipboard's own content back after a paste: the program has read it by then
# Windows' formats that keep a clipboard's text out of its history and its cloud (Win+V), as Qt names such formats
UNREMEMBERED = ('application/x-qt-windows-mime;value="CanIncludeInClipboardHistory"',
                'application/x-qt-windows-mime;value="CanUploadToCloudClipboard"')  # fmt: skip
MODIFIERS = (0x10, 0x11, 0x12, 0x5B, 0x5C)  # Shift, Ctrl, Alt, the Windows keys
WINDOWS = sys.platform == "win32"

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


KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0002, 0x0004
VK_CONTROL, VK_V = 0x11, 0x56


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


def leave(text: str, clipboard: Any) -> None:
    """The text in the clipboard, for the person's own Ctrl+V."""
    clipboard.setText(text)


def paste(text: str, clipboard: Any, *, send: Callable[[list[tuple[int, int, int]]], int] | None = None) -> None:
    """Through the clipboard: the text in it for a moment - not in Windows' clipboard history -, Ctrl+V, and its own
    content back once the program has read it (unless the person copied something meanwhile)."""
    before = copy_of(clipboard.mimeData())
    moment = QMimeData()
    moment.setText(text)
    for kind in UNREMEMBERED:
        moment.setData(kind, struct.pack("<I", 0))
    clipboard.setMimeData(moment)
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
