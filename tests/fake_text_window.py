"""A program with a text field of its own, for the tests of putting text into another program (68.5) and taking the
text selected there (67.5): a real Win32 window of another process with a field in it - Windows' plain EDIT, or a
RichEdit (Msftedit, as in WordPad) - which has its program's keyboard focus. It is never shown and never brought to the
front - the person's desktop is not touched. It prints its process's number, its window's handle and its field's, one
line, and lives until its standard input closes - answering Windows meanwhile (a message loop): accessibility and a
field's own messages ask it across processes.

Usage: python fake_text_window.py [text] [start:end selected] [edit|rich] [the window's class, STATIC by default]"""

import ctypes
import os
import sys
import threading
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                                   wintypes.HINSTANCE, wintypes.LPVOID]  # fmt: skip
user32.CreateWindowExW.restype = wintypes.HWND
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SetFocus.argtypes = [wintypes.HWND]
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
WS_OVERLAPPEDWINDOW, WS_CHILD, ES_AUTOHSCROLL, ES_MULTILINE = 0x00CF0000, 0x40000000, 0x0080, 0x0004
EM_SETSEL, WM_QUIT = 0x00B1, 0x0012

args = [*sys.argv[1:], "", "", "", ""]
text, selected, kind, kind_of_window = args[0], args[1], args[2] or "edit", args[3] or "STATIC"
if kind_of_window != "STATIC":  # a window of another program's class, e.g. a terminal's (ConsoleWindowClass)
    WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    class WNDCLASS(ctypes.Structure):
        _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                    ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                    ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]  # fmt: skip

    proc = WNDPROC(lambda hwnd, message, wparam, lparam: user32.DefWindowProcW(hwnd, message, wparam, lparam))
    user32.RegisterClassW(ctypes.byref(WNDCLASS(0, proc, 0, 0, None, None, None, None, None, kind_of_window)))
if kind == "rich":
    ctypes.WinDLL("Msftedit.dll")  # its RICHEDIT50W class
window = user32.CreateWindowExW(0, kind_of_window, "AFO test window", WS_OVERLAPPEDWINDOW, 0, 0, 400, 200, None, None,
                                None, None)  # fmt: skip
field = user32.CreateWindowExW(0, "RICHEDIT50W" if kind == "rich" else "EDIT", text,
                               WS_CHILD | (ES_MULTILINE if kind == "rich" else ES_AUTOHSCROLL), 10, 10, 300, 60,
                               window, None, None, None)  # fmt: skip
if selected:
    start, end = (int(n) for n in selected.split(":"))
    user32.SendMessageW(field, EM_SETSEL, start, end)
user32.SetFocus(field)  # its program's own focus: the window is not in front, the person's focus stays theirs
print(f"{os.getpid()} {int(window)} {int(field)}", flush=True)  # its own: a venv's python.exe starts another
main = kernel32.GetCurrentThreadId()


def wait() -> None:
    sys.stdin.read()
    user32.PostThreadMessageW(main, WM_QUIT, 0, 0)


threading.Thread(target=wait, daemon=True).start()
message = wintypes.MSG()
while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
    user32.TranslateMessage(ctypes.byref(message))
    user32.DispatchMessageW(ctypes.byref(message))
