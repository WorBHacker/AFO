"""A window with the system's own text fields for the tests of `type` (M5.4и): a text of many lines (a Mac's
NSTextView, Windows' EDIT with ES_MULTILINE), an empty one of the same kind, and a field of one line - no Qt: its
fields tell neither system how many lines they take. It takes neither the front nor the keys, and stands out of the
person's way: on a Mac's second screen where there is one, on Windows off every screen.

Usage: python fake_text_fields.py <title> <the text of many lines> <where its caret is> <the text of one line>
"""

import ctypes
import sys

title, many, caret, one = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]


class Rect(ctypes.Structure):
    _fields_ = [(side, ctypes.c_double) for side in ("x", "y", "w", "h")]


class Range(ctypes.Structure):
    _fields_ = [("location", ctypes.c_ulong), ("length", ctypes.c_ulong)]


def on_a_mac() -> None:
    ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
    objc, ptr = ctypes.CDLL("/usr/lib/libobjc.A.dylib"), ctypes.c_void_p
    objc.objc_getClass.restype = objc.sel_registerName.restype = ptr

    def send(target, selector: str, *args, gives=ptr):
        """args: (type, value) pairs"""
        call = ctypes.CFUNCTYPE(gives, ptr, ptr, *(kind for kind, _v in args))(("objc_msgSend", objc))
        return call(target, objc.sel_registerName(selector.encode()), *(value for _k, value in args))

    def new(name: str, selector: str, *args):
        return send(send(objc.objc_getClass(name.encode()), "alloc"), selector, *args)

    def string(text: str):
        return send(objc.objc_getClass(b"NSString"), "stringWithUTF8String:", (ctypes.c_char_p, text.encode()))

    app = send(objc.objc_getClass(b"NSApplication"), "sharedApplication")
    send(app, "setActivationPolicy:", (ctypes.c_long, 1), gives=ctypes.c_bool)  # Accessory: the front stays theirs
    screen = send(send(objc.objc_getClass(b"NSScreen"), "screens"), "lastObject")
    at = send(screen, "visibleFrame", gives=Rect)
    place = Rect(at.x + 40, at.y + 40, 360, 260)
    window = new("NSWindow", "initWithContentRect:styleMask:backing:defer:", (Rect, place), (ctypes.c_ulong, 1),
                 (ctypes.c_ulong, 2), (ctypes.c_bool, False))  # fmt: skip  # titled, buffered
    send(window, "setTitle:", (ptr, string(title)))
    content = send(window, "contentView")
    for top, text in ((160, many), (60, "")):
        view = new("NSTextView", "initWithFrame:", (Rect, Rect(10, top, 340, 90)))
        send(view, "setString:", (ptr, string(text)))
        send(view, "setSelectedRange:", (Range, Range(min(caret, len(text)), 0)))
        send(content, "addSubview:", (ptr, view))
    line = new("NSTextField", "initWithFrame:", (Rect, Rect(10, 20, 340, 24)))
    send(line, "setStringValue:", (ptr, string(one)))
    send(content, "addSubview:", (ptr, line))
    send(window, "orderFrontRegardless")
    send(window, "setFrame:display:", (Rect, Rect(place.x, place.y, 360, 290)), (ctypes.c_bool, True))
    send(app, "run")


def on_windows() -> None:
    from ctypes import wintypes as wt

    user32 = ctypes.WinDLL("user32")
    user32.CreateWindowExW.restype = wt.HWND
    place = [ctypes.c_int] * 4
    user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, *place, wt.HWND, wt.HMENU,
                                       wt.HINSTANCE, wt.LPVOID]  # fmt: skip
    visible, child, border, caption = 0x10000000, 0x40000000, 0x00800000, 0x00C00000
    multiline, no_front = 0x0004, 0x08000000  # ES_MULTILINE, WS_EX_NOACTIVATE
    window = user32.CreateWindowExW(no_front, "#32770", title, visible | caption, -4000, -4000, 400, 330, None, None,
                                    None, None)  # fmt: skip  # #32770: a dialog, its procedure is Windows' own
    for top, text, style in ((10, many, multiline), (110, "", multiline), (210, one, 0)):
        field = user32.CreateWindowExW(0, "EDIT", text.replace("\n", "\r\n"), visible | child | border | style, 10, top,
                                       340, 90 if style else 24, window, None, None, None)  # fmt: skip
        user32.SendMessageW(wt.HWND(field), 0x00B1, caret, caret)  # EM_SETSEL
    message = wt.MSG()
    while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(message))
        user32.DispatchMessageW(ctypes.byref(message))


on_a_mac() if sys.platform == "darwin" else on_windows()
