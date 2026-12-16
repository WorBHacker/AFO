"""A program with a text field of its own, for the tests of putting text into another program (68.5; 67.5 plans it
for taking the selected text too): a real Win32 window of another process, with an EDIT field in it. It is never
shown and never brought to the front - the person's desktop is not touched. It prints its process's number, its
window's handle and its field's, one line, and lives until its standard input closes."""

import ctypes
import os
import sys
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                                   wintypes.HINSTANCE, wintypes.LPVOID]  # fmt: skip
user32.CreateWindowExW.restype = wintypes.HWND
WS_OVERLAPPEDWINDOW, WS_CHILD = 0x00CF0000, 0x40000000

window = user32.CreateWindowExW(0, "STATIC", "AFO test window", WS_OVERLAPPEDWINDOW, 0, 0, 400, 200, None, None,
                                None, None)  # fmt: skip
field = user32.CreateWindowExW(0, "EDIT", "", WS_CHILD, 10, 10, 300, 24, window, None, None, None)
print(f"{os.getpid()} {int(window)} {int(field)}", flush=True)  # its own: a venv's python.exe starts another
sys.stdin.read()
