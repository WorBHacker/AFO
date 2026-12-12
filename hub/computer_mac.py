"""A Mac's side of computer control (the macOS plan, M5): under the same rules as Windows' (hub/computer.py - what the
agent may press, the person's question, «the person first», the journal), what sees and touches other programs'
windows on a Mac. hub/computer.py takes these names in place of its Windows ones on a Mac (sys.platform == "darwin"):
Windows' side does not change.

M5.1: a Mac's keys - its virtual key codes (kVK_*: a key's place, whatever the layout), Cmd as the program's own
modifier, what leaves the program; the person's last input (Quartz); the «Accessibility» permission AFO needs to see
and touch other programs (AXIsProcessTrusted - the Mac gives it to the program, AFO.app, in System Settings; macOS 27
calls it «Device Control and Data Access» - the words take the names from System Settings' own tables).
M5.2а: the windows (the window server's list and the Accessibility API) and their elements (AXUIElement, in UI
Automation's words) - through ctypes, no pyobjc. M5.2б: the elements' own actions (AXPress, a value set, a row chosen,
scrolled by the element itself) - no mouse, no keys, the program not brought in front. Real input, «in front» and
snapshots answer in words what this AFO lacks yet (Quartz events, screencapture).
"""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import ctypes.util
import functools
import plistlib
import re
import struct
import subprocess
import tempfile
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from xml.parsers.expat import ExpatError

import psutil

NOT_YET = "not done: this AFO does not control windows on a Mac yet"  # i18n: keep

# ---------------------------------------------------------------- keys: a Mac's virtual key codes (Events.h, kVK_*)

LETTERS = dict(zip("asdfhgzxcv", (0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09), strict=True))
LETTERS |= dict(zip("bqweryt", (0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x10, 0x11), strict=True))
LETTERS |= dict(zip("oui", (0x1F, 0x20, 0x22), strict=True)) | {"p": 0x23, "l": 0x25, "j": 0x26, "k": 0x28}
LETTERS |= {"n": 0x2D, "m": 0x2E}
DIGITS = dict(zip("1234567890", (0x12, 0x13, 0x14, 0x15, 0x17, 0x16, 0x1A, 0x1C, 0x19, 0x1D), strict=True))
VK = {"enter": 0x24, "tab": 0x30, "space": 0x31, "backspace": 0x33, "esc": 0x35, "delete": 0x75, "home": 0x73,
      "end": 0x77, "pageup": 0x74, "pagedown": 0x79, "left": 0x7B, "right": 0x7C, "down": 0x7D, "up": 0x7E,
      "cmd": 0x37, "shift": 0x38, "option": 0x3A, "ctrl": 0x3B,
      **dict(zip((f"f{n}" for n in range(1, 13)),
                 (0x7A, 0x78, 0x63, 0x76, 0x60, 0x61, 0x62, 0x64, 0x65, 0x6D, 0x67, 0x6F), strict=True)),
      **LETTERS, **DIGITS}  # fmt: skip
# a key's other spellings -> its one name: the Windows key and Meta are Cmd, Alt is Option; Delete is the forward one
# (as on Windows), Backspace - the Mac's «delete»
KEY_NAMES = {"return": "enter", "escape": "esc", "control": "ctrl", "del": "delete", "command": "cmd", "meta": "cmd",
             "super": "cmd", "win": "cmd", "lwin": "cmd", "rwin": "cmd", "windows": "cmd", "alt": "option",
             "opt": "option"}  # fmt: skip
MODIFIERS = {"cmd", "shift", "option", "ctrl"}
# What leaves the program on a Mac: the switcher (Cmd+Tab), Spotlight (Cmd+Space), Force Quit (Cmd+Option+Esc),
# Mission Control and the Spaces (Ctrl+arrows), locking the screen (Ctrl+Cmd+Q), logging out (Cmd+Shift+Q). A
# combination is refused when it holds every key of one of these, in any order, whatever else is held with them
BLOCKED_KEYS: set[str] = set()
BLOCKED_COMBOS = (frozenset({"cmd", "tab"}), frozenset({"cmd", "space"}), frozenset({"cmd", "option", "esc"}),
                  frozenset({"ctrl", "up"}), frozenset({"ctrl", "down"}), frozenset({"ctrl", "left"}),
                  frozenset({"ctrl", "right"}), frozenset({"ctrl", "cmd", "q"}),
                  frozenset({"cmd", "shift", "q"}))  # fmt: skip
SELECT_ALL = "cmd+a"  # what selects a field's text before typing over it


def _error(text: str) -> Exception:
    from .computer import ScreenError  # hub/computer.py takes this module's names at its end: asked when raised

    return ScreenError(text)


def key_names(text: str) -> list[str]:
    """A combination's keys in the order written, each by its one name: 'Command + Escape' -> ['cmd', 'esc']."""
    names = [k.strip().lower() for k in str(text or "").split("+") if k.strip()]
    return [KEY_NAMES.get(name, name) for name in names]


def parse_keys(text: str) -> list[int]:
    """'cmd+shift+s' -> a Mac's virtual keys; switching away (cmd+tab...) is refused - by what the keys are, not by
    how the combination is written."""
    names = key_names(text)
    if not names:
        raise _error("keys: a combination like 'cmd+s' or 'enter'")
    held = set(names)
    if BLOCKED_KEYS & held or any(combo <= held for combo in BLOCKED_COMBOS):
        raise _error(f"not done: {text} leaves the program (switching programs, Spotlight, Mission Control, the "
                     "screen's lock)")  # fmt: skip
    codes = []
    for name in names:
        if name not in VK:
            raise _error(f"keys: unknown key {name!r}")
        codes.append(VK[name])
    return codes


def enter_only(text: str) -> bool:
    """Enter, or Ctrl/Cmd+Enter - what sends a chat's message on a Mac; Shift+Enter is a new line."""
    names = set(key_names(text))
    return "enter" in names and names <= {"enter", "ctrl", "cmd"}


def enter_or_space(text: str) -> str:
    """'enter' or 'space' when the combination presses that key, whatever else is held; '' when it presses neither."""
    names = set(key_names(text))
    return "enter" if "enter" in names else "space" if "space" in names else ""


# ---------------------------------------------------------------- the Mac's own frameworks


@functools.cache
def _framework(name: str) -> ctypes.CDLL:
    return ctypes.CDLL(ctypes.util.find_library(name))


def trusted() -> bool:
    """Whether the Mac lets this program see and touch other programs (Privacy & Security → Accessibility; macOS 27:
    Device Control and Data Access); asked without the Mac's own question."""
    ax = _framework("ApplicationServices")
    ax.AXIsProcessTrusted.restype = ctypes.c_bool
    return bool(ax.AXIsProcessTrusted())


def last_input_ms() -> int:
    """Milliseconds since the last input of anyone - the person's, or ours (Quartz: any event, the whole session)."""
    cg = _framework("CoreGraphics")
    cg.CGEventSourceSecondsSinceLastEventType.restype = ctypes.c_double
    cg.CGEventSourceSecondsSinceLastEventType.argtypes = [ctypes.c_int32, ctypes.c_uint32]
    seconds = cg.CGEventSourceSecondsSinceLastEventType(0, 0xFFFFFFFF)  # combined session state, any input event
    return max(0, int(seconds * 1000))


def dpi_aware() -> None:
    """Nothing to set: a Mac's windows, elements and events all count in the same points."""


# ---------------------------------------------------------------- System Settings' own names

PRIVACY_PANE = Path("/System/Library/ExtensionKit/Extensions/SecurityPrivacyExtension.appex/Contents/Resources")


@functools.cache
def _names(table: str) -> dict[str, dict[str, str]]:
    """A table of the Privacy pane's words, every language's: {} when this macOS keeps it elsewhere."""
    try:
        found = plistlib.loads((PRIVACY_PANE / table).read_bytes())
    except OSError, plistlib.InvalidFileException, ValueError, ExpatError:
        return {}
    return found if isinstance(found, dict) else {}


def _language() -> str:
    """The user's first language, as the Mac's System Settings are shown in ('ru' of 'ru-UZ')."""
    cf = _cf()
    languages = _py(cf.CFLocaleCopyPreferredLanguages(), owned=True) or ["en"]
    return re.split(r"[-_]", str(languages[0]))[0]


def _word(table: str, word: str, lang: str, default: str) -> str:
    """A word of the Privacy pane's own tables in a language (`default` when it has none)."""
    return " ".join(str(_names(table).get(lang, {}).get(word) or default).split())  # no-break spaces


def settings_place(key: str, fallback: str) -> str:
    """Where in System Settings the user gives AFO a permission, as this Mac names it - Privacy & Security, then the
    permission (`key` in the pane's own words: macOS 27 renamed «Accessibility» to «Device Control and Data
    Access»): in English, and as their own Mac shows it when its language is another."""
    pane = "Privacy & Security"
    english = f"System Settings → {_word('InfoPlist.loctable', 'CFBundleDisplayName', 'en', pane)} → "
    english += _word("Localizable.loctable", key, "en", fallback)
    lang = _language()
    if lang == "en" or not _word("Localizable.loctable", key, lang, ""):
        return english
    own = _word("InfoPlist.loctable", "CFBundleDisplayName", lang, pane) + " → "
    own += _word("Localizable.loctable", key, lang, fallback)
    return f"{english} («{own}» on their Mac)"


# the agent at the desktop's two permissions: the Privacy pane's word for each, and the pane System Settings opens at
PERMISSIONS = {"accessibility": ("ACCESSIBILITY", "Accessibility"),
               "screen_recording": ("SCREEN_CAPTURE_HEADER", "Screen Recording")}  # fmt: skip
PANE = "x-apple.systempreferences:com.apple.preference.security?"
PANES = {"accessibility": PANE + "Privacy_Accessibility", "screen_recording": PANE + "Privacy_ScreenCapture"}


def access_now() -> list[dict[str, Any]]:
    """For AFO's window (M5.3б): each permission as this Mac names it in its own language, where it is, whether it is
    given (asked without the Mac's question); «Screen Recording» works only once AFO is started again."""
    lang = _language()
    where = _word("InfoPlist.loctable", "CFBundleDisplayName", lang, "") or _word(
        "InfoPlist.loctable", "CFBundleDisplayName", "en", "Privacy & Security")  # fmt: skip
    given = {"accessibility": trusted(), "screen_recording": screen_recording()}
    return [{"kind": kind, "name": _word("Localizable.loctable", key, lang, "") or _word("Localizable.loctable", key,
                                                                                        "en", fallback),
             "where": where, "given": given[kind], "restart": kind == "screen_recording"}
            for kind, (key, fallback) in PERMISSIONS.items()]  # fmt: skip


def ask_access(kind: str) -> None:
    """The person's click in AFO's window, never without it: the Mac's own question - it puts AFO in the setting's
    list - then System Settings at that setting's pane."""
    if kind == "accessibility":
        cf, ax = _cf(), _ax()
        cf.CFDictionaryCreate.restype = ctypes.c_void_p
        cf.CFDictionaryCreate.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long,
                                          ctypes.c_void_p, ctypes.c_void_p]  # fmt: skip
        keys = (ctypes.c_void_p * 1)(ctypes.c_void_p.in_dll(ax, "kAXTrustedCheckOptionPrompt").value)
        values = (ctypes.c_void_p * 1)(ctypes.c_void_p.in_dll(cf, "kCFBooleanTrue").value)
        key_calls = ctypes.addressof(ctypes.c_char.in_dll(cf, "kCFTypeDictionaryKeyCallBacks"))
        value_calls = ctypes.addressof(ctypes.c_char.in_dll(cf, "kCFTypeDictionaryValueCallBacks"))
        options = cf.CFDictionaryCreate(None, keys, values, 1, key_calls, value_calls)
        ax.AXIsProcessTrustedWithOptions.argtypes = [ctypes.c_void_p]
        ax.AXIsProcessTrustedWithOptions.restype = ctypes.c_bool
        try:
            ax.AXIsProcessTrustedWithOptions(options)
        finally:
            cf.CFRelease(options)
    elif kind == "screen_recording":
        _cg().CGRequestScreenCaptureAccess()
    else:
        raise ValueError(f"no such permission: {kind}")
    subprocess.run([OPEN, PANES[kind]], capture_output=True, timeout=30)


def no_screen_recording() -> str:
    """What the agent is told when the Mac does not let AFO take a picture of the screen."""
    return ("not done: AFO may not take a picture of this Mac's screen - without it there is no snapshot of the window "
            "(what the agent does is done all the same). Ask the user to turn AFO on in "
            f"{settings_place('SCREEN_CAPTURE_HEADER', 'Screen Recording')}, then try again")  # fmt: skip  # i18n: keep


def no_accessibility() -> str:
    """What the agent is told when the Mac does not let AFO see and touch other programs."""
    return ("not done: AFO has no permission to see and control other programs on this Mac - without it AFO may not "
            "see or touch other programs' windows. Ask the user to turn AFO on in "
            f"{settings_place('ACCESSIBILITY', 'Accessibility')}, then try again")  # fmt: skip  # i18n: keep


def _need_access() -> None:
    if not trusted():
        raise _error(no_accessibility())


def _lacking(*_args: Any, **_kwargs: Any) -> Any:
    """What the Mac's side cannot do yet: the permission first, in words."""
    raise _error(NOT_YET if trusted() else no_accessibility())


# ---------------------------------------------------------------- Core Foundation by hand

UTF8 = 0x08000100  # kCFStringEncodingUTF8
DOUBLE = 13  # kCFNumberDoubleType
POINT, SIZE, AX_ERROR = 1, 2, 5  # kAXValueCGPointType, kAXValueCGSizeType, kAXValueAXErrorType
NOT_TRUSTED = -25211  # kAXErrorAPIDisabled


class AXFailed(Exception):
    """What the Accessibility API answered for an element instead of a value: it is gone, or its program does not
    answer."""


class _Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class _Ref:
    """A Core Foundation object held by Python (one count of it): let go when Python forgets it."""

    __slots__ = ("ptr",)

    def __init__(self, ptr: int) -> None:
        self.ptr = ptr

    def __del__(self) -> None:
        with contextlib.suppress(Exception):
            if self.ptr:
                _cf().CFRelease(self.ptr)


@functools.cache
def _cf() -> ctypes.CDLL:
    cf = _framework("CoreFoundation")
    p, i, b = ctypes.c_void_p, ctypes.c_long, ctypes.c_bool
    for fn, args, result in (
        ("CFRelease", [p], None), ("CFRetain", [p], p), ("CFGetTypeID", [p], ctypes.c_ulong),
        ("CFStringGetTypeID", [], ctypes.c_ulong), ("CFNumberGetTypeID", [], ctypes.c_ulong),
        ("CFBooleanGetTypeID", [], ctypes.c_ulong), ("CFArrayGetTypeID", [], ctypes.c_ulong),
        ("CFDictionaryGetTypeID", [], ctypes.c_ulong), ("CFStringCreateWithCString", [p, ctypes.c_char_p,
                                                                                      ctypes.c_uint32], p),
        ("CFStringGetLength", [p], i), ("CFStringGetCString", [p, ctypes.c_char_p, i, ctypes.c_uint32], b),
        ("CFNumberGetValue", [p, i, p], b), ("CFBooleanGetValue", [p], b), ("CFArrayGetCount", [p], i),
        ("CFArrayGetValueAtIndex", [p, i], p), ("CFDictionaryGetCount", [p], i),
        ("CFDictionaryGetKeysAndValues", [p, p, p], None), ("CFEqual", [p, p], b),
        ("CFArrayCreate", [p, p, i, p], p), ("CFLocaleCopyPreferredLanguages", [], p),
        ("CFNumberCreate", [p, i, p], p),
    ):  # fmt: skip
        getattr(cf, fn).argtypes, getattr(cf, fn).restype = args, result
    return cf


@functools.cache
def _ax() -> ctypes.CDLL:
    ax = _framework("ApplicationServices")
    p, e, u = ctypes.c_void_p, ctypes.c_int32, ctypes.c_uint32
    for fn, args, result in (
        ("AXUIElementCreateApplication", [ctypes.c_int32], p), ("AXUIElementCreateSystemWide", [], p),
        ("AXUIElementCopyAttributeValue", [p, p, ctypes.POINTER(p)], e),
        ("AXUIElementCopyMultipleAttributeValues", [p, p, u, ctypes.POINTER(p)], e),
        ("AXUIElementIsAttributeSettable", [p, p, ctypes.POINTER(ctypes.c_bool)], e),
        ("AXUIElementSetMessagingTimeout", [p, ctypes.c_float], e), ("AXUIElementGetTypeID", [], ctypes.c_ulong),
        ("AXValueGetTypeID", [], ctypes.c_ulong), ("AXValueGetType", [p], u),
        ("AXValueGetValue", [p, u, p], ctypes.c_bool),
        ("AXUIElementCopyElementAtPosition", [p, ctypes.c_float, ctypes.c_float, ctypes.POINTER(p)], e),
        ("AXUIElementGetPid", [p, ctypes.POINTER(ctypes.c_int32)], e),
        ("AXUIElementCopyActionNames", [p, ctypes.POINTER(p)], e), ("AXUIElementPerformAction", [p, p], e),
        ("AXUIElementSetAttributeValue", [p, p, p], e),
        # the window number of a window element - private, as every window manager of a Mac uses it: no public
        # call joins the window list and the Accessibility API
        ("_AXUIElementGetWindow", [p, ctypes.POINTER(u)], e),
    ):  # fmt: skip
        getattr(ax, fn).argtypes, getattr(ax, fn).restype = args, result
    everywhere = ax.AXUIElementCreateSystemWide()
    ax.AXUIElementSetMessagingTimeout(everywhere, 2.0)  # a program that hangs answers nothing in 2 s, not in 6
    _cf().CFRelease(everywhere)
    return ax


@functools.cache
def _string(text: str) -> int:
    """A Core Foundation string of ours, kept for the life of the process (attribute names, keys)."""
    return _cf().CFStringCreateWithCString(None, text.encode(), UTF8)


@functools.cache
def _names_array(names: tuple[str, ...]) -> int:
    """The attributes asked of every element at once, kept as one array (one call per element, not one per name)."""
    cf = _cf()
    values = (ctypes.c_void_p * len(names))(*(_string(n) for n in names))
    callbacks = ctypes.addressof(ctypes.c_char.in_dll(cf, "kCFTypeArrayCallBacks"))
    return cf.CFArrayCreate(None, values, len(names), callbacks)


def _py(ptr: int | None, owned: bool = False) -> Any:
    """A Core Foundation value as Python's: a string, a number, a bool, a list, a dict, a point or size - or an
    element (_Ref), kept. `owned`: the value came from a Copy or Create call - let go of it here."""
    if not ptr:
        return None
    cf, ax = _cf(), _ax()
    kind = cf.CFGetTypeID(ptr)
    if kind == ax.AXUIElementGetTypeID():
        return _Ref(ptr if owned else cf.CFRetain(ptr))
    try:
        if kind == cf.CFStringGetTypeID():
            size = cf.CFStringGetLength(ptr) * 4 + 1
            buffer = ctypes.create_string_buffer(size)
            return buffer.value.decode() if cf.CFStringGetCString(ptr, buffer, size, UTF8) else ""
        if kind == cf.CFBooleanGetTypeID():
            return bool(cf.CFBooleanGetValue(ptr))
        if kind == cf.CFNumberGetTypeID():
            number = ctypes.c_double()
            cf.CFNumberGetValue(ptr, DOUBLE, ctypes.byref(number))
            return int(number.value) if number.value.is_integer() else number.value
        if kind == cf.CFArrayGetTypeID():
            return [_py(cf.CFArrayGetValueAtIndex(ptr, n)) for n in range(cf.CFArrayGetCount(ptr))]
        if kind == cf.CFDictionaryGetTypeID():
            count = cf.CFDictionaryGetCount(ptr)
            keys, values = (ctypes.c_void_p * count)(), (ctypes.c_void_p * count)()
            cf.CFDictionaryGetKeysAndValues(ptr, keys, values)
            return {_py(k): _py(v) for k, v in zip(keys, values, strict=True)}
        if kind == ax.AXValueGetTypeID():
            which = ax.AXValueGetType(ptr)
            if which in (POINT, SIZE):  # a CGPoint and a CGSize: two doubles both
                pair = _Point()
                ax.AXValueGetValue(ptr, which, ctypes.byref(pair))
                return round(pair.x), round(pair.y)
            return None  # an error in place of the value (kAXValueAXErrorType): the element does not have it
        return None
    finally:
        if owned:
            cf.CFRelease(ptr)


def _attribute(element: _Ref, name: str) -> Any:
    """One attribute of an element; None when it has none."""
    found = ctypes.c_void_p()
    error = _ax().AXUIElementCopyAttributeValue(element.ptr, _string(name), ctypes.byref(found))
    if error == NOT_TRUSTED:
        raise _error(no_accessibility())
    return _py(found.value, owned=True) if error == 0 else None


def _attributes(element: _Ref, names: tuple[str, ...]) -> dict[str, Any]:
    """Several attributes of an element in one call: those it does not have are None."""
    found = ctypes.c_void_p()
    error = _ax().AXUIElementCopyMultipleAttributeValues(element.ptr, _names_array(names), 0, ctypes.byref(found))
    if error == NOT_TRUSTED:
        raise _error(no_accessibility())
    if error != 0:
        raise AXFailed(f"the element answered {error}")
    return dict(zip(names, _py(found.value, owned=True) or [None] * len(names), strict=True))


def _actions(element: _Ref) -> list[str]:
    """What an element can be asked to do (AXPress, AXPick, AXScrollDownByPage…)."""
    found = ctypes.c_void_p()
    if _ax().AXUIElementCopyActionNames(element.ptr, ctypes.byref(found)):
        return []
    return [str(n) for n in _py(found.value, owned=True) or []]


def _perform(element: _Ref, action: str) -> bool:
    return _ax().AXUIElementPerformAction(element.ptr, _string(action)) == 0


def _settable(element: _Ref, name: str) -> bool:
    can = ctypes.c_bool(False)
    return _ax().AXUIElementIsAttributeSettable(element.ptr, _string(name), ctypes.byref(can)) == 0 and can.value


def _set(element: _Ref, name: str, value: str | bool | float) -> bool:
    """An attribute set to a string, a bool or a number; whether the element took it."""
    cf = _cf()
    if isinstance(value, bool):
        ptr = ctypes.c_void_p.in_dll(cf, "kCFBooleanTrue" if value else "kCFBooleanFalse").value
        return _ax().AXUIElementSetAttributeValue(element.ptr, _string(name), ptr) == 0
    if isinstance(value, str):
        ptr = cf.CFStringCreateWithCString(None, value.encode(), UTF8)
    else:
        number = ctypes.c_double(value)
        ptr = cf.CFNumberCreate(None, DOUBLE, ctypes.byref(number))
    try:
        return _ax().AXUIElementSetAttributeValue(element.ptr, _string(name), ptr) == 0
    finally:
        cf.CFRelease(ptr)


def _pid(element: _Ref) -> int:
    pid = ctypes.c_int32()
    return pid.value if _ax().AXUIElementGetPid(element.ptr, ctypes.byref(pid)) == 0 else 0


def _application(pid: int) -> _Ref:
    return _Ref(_ax().AXUIElementCreateApplication(pid))


def _window_number(element: _Ref) -> int:
    number = ctypes.c_uint32()
    return number.value if _ax()._AXUIElementGetWindow(element.ptr, ctypes.byref(number)) == 0 else 0


# ---------------------------------------------------------------- windows: the window list and the Accessibility API

DOCK_LEVEL = 20  # kCGDockWindowLevel: the Dock, the menu bar, menus and the like stand at it and above
ON_SCREEN, ONE_WINDOW, NO_DESKTOP = 1, 8, 16  # kCGWindowListOptionOnScreenOnly, ...IncludingWindow, ...Exclude...
GONE = "not done: that window is closed now; see screen_windows"  # i18n: keep
# a window the window server has, not on this screen and not minimized: a full-screen window's own desktop, another
# Space - the Accessibility API gives no element of it there (M5.4)
ELSEWHERE = ("not done: that window is on another desktop of the Mac (a full-screen window or another Space), "
             "not on this screen now; see screen_windows")  # fmt: skip


def _listed(option: int, window: int = 0) -> list[dict[str, Any]]:
    """The window server's list, front first: number, process, level, place, whether it is on screen now (not
    minimized, not on another desktop) - no titles (those it gives only with «Screen Recording»)."""
    cg = _framework("CoreGraphics")
    cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    cg.CGWindowListCopyWindowInfo.restype = ctypes.c_void_p
    out = []
    for entry in _py(cg.CGWindowListCopyWindowInfo(option, window), owned=True) or []:
        box = entry.get("kCGWindowBounds") or {}
        out.append({"id": int(entry.get("kCGWindowNumber") or 0), "pid": int(entry.get("kCGWindowOwnerPID") or 0),
                    "layer": int(entry.get("kCGWindowLayer") or 0), "alpha": float(entry.get("kCGWindowAlpha", 1)),
                    "rect": (round(box.get("X", 0)), round(box.get("Y", 0)), round(box.get("Width", 0)),
                             round(box.get("Height", 0))),
                    "onscreen": bool(entry.get("kCGWindowIsOnscreen"))})  # fmt: skip
    return out


def process_exe(pid: int) -> str:
    try:
        return psutil.Process(pid).exe()
    except psutil.Error, OSError:
        return ""


@functools.lru_cache(maxsize=256)
def bundle_id(exe: str) -> str:
    """The bundle id of the program a process runs (…/X.app/Contents/MacOS/x) - a Mac's AppUserModelID; '' for a
    bare executable."""
    path = Path(exe)
    if not (path.parent.name == "MacOS" and path.parent.parent.name == "Contents"):
        return ""
    try:
        info = plistlib.loads((path.parent.parent / "Info.plist").read_bytes())
    except OSError, plistlib.InvalidFileException, ValueError, ExpatError:
        return ""
    return str(info.get("CFBundleIdentifier") or "") if isinstance(info, dict) else ""


# programs asked for the whole tree of their pages: pid -> the process's start (a pid used again is another program)
_ASKED: dict[int, float] = {}
TREE_S = 3.0  # Chrome builds a page's tree about 2 s after it is asked (M5.4): the look waits for it, no longer
RENDERER = "--type=renderer"  # Chromium's process that draws a page


def _chromium(pid: int) -> bool:
    """A program on Chromium - Chrome, Edge, Brave, a program on Electron: it draws its pages in renderer processes of
    its own."""
    try:
        children = psutil.Process(pid).children()
    except psutil.Error:
        return False
    for child in children:
        with contextlib.suppress(psutil.Error):
            if RENDERER in child.cmdline():
                return True
    return False


def _ask_tree(pid: int) -> bool:
    """Chrome, Edge and programs on Electron build the tree of a page only for one who asks for it (M5.2а: a window
    of 8 empty groups). Asked once per process, only a program on Chromium, only when the agent looks into one of its
    windows (the tree costs the program while it is on): Electron takes `AXManualAccessibility`; Chrome refuses it and
    takes `AXEnhancedUserInterface` - what VoiceOver sets (M5.4). True when the program took one just now."""
    try:
        began = psutil.Process(pid).create_time()
    except psutil.Error:
        return False
    if _ASKED.get(pid) == began or not _chromium(pid):
        return False
    _ASKED[pid] = began
    app = _application(pid)
    if _set(app, "AXManualAccessibility", True):
        return True
    _set(app, "AXEnhancedUserInterface", True)  # Chrome takes it and answers an error all the same: read it back
    return _attribute(app, "AXEnhancedUserInterface") is True


def _has_page(element: _Ref, most: int = 400) -> bool:
    """A page's area in the window, among its first `most` elements: Chromium's tree of the page is there."""
    todo = [element]
    while todo and most > 0:
        most -= 1
        try:
            facts = _attributes(todo.pop(0), ("AXRole", "AXChildren"))
        except AXFailed:
            continue
        if facts["AXRole"] == "AXWebArea":
            return True
        todo.extend(child for child in facts["AXChildren"] or [] if isinstance(child, _Ref))
    return False


def _ax_windows(pid: int) -> list[tuple[int, _Ref, dict[str, Any]]]:
    """A program's windows in the Accessibility API: number, element, title and whether minimized (those on this
    desktop of the Mac, and the minimized ones)."""
    app = _application(pid)
    out = []
    for element in _attribute(app, "AXWindows") or []:
        number = _window_number(element)
        if number:
            out.append((number, element, _attributes(element, ("AXTitle", "AXMinimized", "AXRole"))))
    return out


def top_windows() -> list[dict[str, Any]]:
    """Visible top-level windows with a title, front first, the minimized after: id (the window number), title, pid,
    exe, aumid (the bundle id), place - as Windows' list has them. A locked Mac: refused in words (`LOCKED_SCREEN`)."""
    _need_access()
    if screen_locked():  # its list is the lock screen's own window (loginwindow): never the agent's (M5.4)
        raise _error(LOCKED_SCREEN)
    shown = {w["id"]: (n, w) for n, w in enumerate(_listed(ON_SCREEN | NO_DESKTOP))}
    every = {w["id"]: w for w in _listed(NO_DESKTOP)}
    # programs with windows of their own: the normal level, floating and «stays on top» ones - below the Dock's
    pids = dict.fromkeys(w["pid"] for w in every.values() if 0 <= w["layer"] < DOCK_LEVEL)
    found = []
    for pid in pids:
        try:
            windows = _ax_windows(pid)
        except AXFailed:
            continue  # a program that does not answer: its windows are not offered
        exe = process_exe(pid)
        for number, _element, facts in windows:
            minimized = bool(facts["AXMinimized"])
            if not facts["AXTitle"] or (number not in shown and not minimized) or number not in every:
                continue
            found.append((shown[number][0] if number in shown else len(shown) + len(found), {
                "id": number, "title": str(facts["AXTitle"]), "pid": pid, "exe": exe, "aumid": bundle_id(exe),
                "rect": every[number]["rect"], "minimized": minimized}))  # fmt: skip
    return [w for _n, w in sorted(found, key=lambda pair: pair[0])]


def _found(window: int) -> dict[str, Any]:
    """The window in the window server's list: asked for alone; a minimized one is only in the whole list."""
    for listed in (lambda: _listed(ONE_WINDOW, window), lambda: _listed(NO_DESKTOP)):
        found = next((w for w in listed() if w["id"] == window), None)
        if found is not None:
            return found
    raise _error(GONE)


def window_rect(window: int) -> tuple[int, int, int, int]:
    """The window's place on the screen in points, from the top left of the main screen (a minimized one's: where it
    stands when shown)."""
    return _found(window)["rect"]


def visible_rect(window: int) -> tuple[int, int, int, int]:
    """The window as the person sees it: a Mac counts no invisible borders (its shadow is not in the place)."""
    return window_rect(window)


def window_under(x: int, y: int) -> dict[str, Any] | None:
    """The window a real click at a screen point goes to - asked of the Accessibility API, which finds it as a click
    does: a window that lets clicks through is not counted (macOS 27's screencaptureui keeps one, transparent, over
    the whole screen; the window list shows it on top of everything). Its id (0: a menu, the menu bar, the Dock - no
    window of a program), its program's file and bundle id, whether it is AFO's own. None: nothing is there - the
    point is off every screen."""
    from .computer import is_localchat

    _need_access()
    ax = _ax()
    everywhere = _Ref(ax.AXUIElementCreateSystemWide())
    found = ctypes.c_void_p()
    if ax.AXUIElementCopyElementAtPosition(everywhere.ptr, float(x), float(y), ctypes.byref(found)) or not found.value:
        return None
    element = _Ref(found.value)
    pid = _pid(element)
    if not pid:
        return None
    home = _attribute(element, "AXWindow")
    number = _window_number(home) if isinstance(home, _Ref) else _window_number(element)
    exe = process_exe(pid)
    return {"id": number, "exe": exe, "aumid": bundle_id(exe), "ours": is_localchat(pid)}


_send = _lacking  # Windows' SendInput: a Mac's input is Quartz's events, below


def _front_pid() -> int:
    """The program in front: the system-wide focus, else the program whose AXFrontmost is set (the system-wide
    question goes unanswered, kAXErrorCannotComplete, while Chrome is in front with its page tree off)."""
    app = _attribute(_Ref(_ax().AXUIElementCreateSystemWide()), "AXFocusedApplication")
    if isinstance(app, _Ref):
        return _pid(app)
    asked = set()
    for entry in _listed(ON_SCREEN | NO_DESKTOP):  # front first: the program in front is nearly always the first
        if entry["layer"] == 0 and entry["pid"] not in asked:
            asked.add(entry["pid"])
            if _attribute(_application(entry["pid"]), "AXFrontmost") is True:
                return entry["pid"]
    return 0


def foreground() -> int:
    """The window in front - of the program in front (the Accessibility API), its number; 0 when none."""
    _need_access()
    pid = _front_pid()
    if not pid:
        return 0
    app = _application(pid)
    window = _attribute(app, "AXFocusedWindow") or _attribute(app, "AXMainWindow")
    return _window_number(window) if isinstance(window, _Ref) else 0


def bring_to_front(window: int) -> bool:
    """The window in front, its program the front one (the Accessibility API: AXFrontmost, AXMain, AXRaise - a
    minimized one shown first); True once it is. A locked Mac: refused in words (`LOCKED`)."""
    _need_input()
    element, pid = Uia._window(window)
    if _attribute(element, "AXMinimized"):
        _set(element, "AXMinimized", False)
    _set(_application(pid), "AXFrontmost", True)
    _set(element, "AXMain", True)
    _perform(element, "AXRaise")
    for _ in range(20):
        if foreground() == window:
            return True
        time.sleep(0.05)
    return False


# ---------------------------------------------------------------- real input: Quartz events (the window in front)

HID_TAP = 0  # kCGHIDEventTap: as the keyboard and the mouse put them in
MOUSE_MOVED, LEFT_DOWN, LEFT_UP = 5, 1, 2  # kCGEventMouseMoved, kCGEventLeftMouseDown, kCGEventLeftMouseUp
CLICK_STATE = 1  # kCGMouseEventClickState
LINE = 1  # kCGScrollEventUnitLine
LINES_PER_STEP = 3  # a wheel's notch on Windows (120) scrolls three lines
FLAGS = {VK["cmd"]: 0x100000, VK["shift"]: 0x20000, VK["option"]: 0x80000, VK["ctrl"]: 0x40000}  # kCGEventFlagMask*
UNITS_PER_EVENT = 20  # a key event carries at most 20 UTF-16 units of text


@functools.cache
def _cg() -> ctypes.CDLL:
    cg = _framework("CoreGraphics")
    p, u32 = ctypes.c_void_p, ctypes.c_uint32
    for fn, args, result in (
        ("CGEventCreateMouseEvent", [p, u32, _Point, u32], p),
        ("CGEventCreateKeyboardEvent", [p, ctypes.c_uint16, ctypes.c_bool], p),
        ("CGEventKeyboardSetUnicodeString", [p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_uint16)], None),
        ("CGEventSetFlags", [p, ctypes.c_uint64], None), ("CGEventPost", [u32, p], None),
        ("CGEventSetIntegerValueField", [p, u32, ctypes.c_int64], None),
        ("CGEventCreateScrollWheelEvent2", [p, u32, u32, ctypes.c_int32, ctypes.c_int32, ctypes.c_int32], p),
        ("CGPreflightScreenCaptureAccess", [], ctypes.c_bool), ("CGSessionCopyCurrentDictionary", [], p),
        ("CGRequestScreenCaptureAccess", [], ctypes.c_bool),
    ):  # fmt: skip
        getattr(cg, fn).argtypes, getattr(cg, fn).restype = args, result
    return cg


LOCKED = "not done: the Mac's screen is locked - the user is away; real input waits until they are back"
LOCKED_SCREEN = "not done: the Mac's screen is locked - the user is away; its windows are seen once they are back"


def screen_locked() -> bool:
    """Whether the Mac's screen is locked (the person away) - the session's own word."""
    return bool((_py(_cg().CGSessionCopyCurrentDictionary(), owned=True) or {}).get("CGSSessionScreenIsLocked"))


def _need_input() -> None:
    """Real input only into an unlocked Mac: the lock screen's password field would take the agent's text."""
    _need_access()
    if screen_locked():
        raise _error(LOCKED)


def _post(event: int | None) -> None:
    if not event:
        raise _error("not done: the Mac made no input event")
    try:
        _cg().CGEventPost(HID_TAP, event)
    finally:
        _cf().CFRelease(event)


def press(codes: list[int]) -> None:
    """Keys held down in their order, let go in the other; what a held modifier changes goes with each key."""
    _need_input()
    cg, flags = _cg(), 0
    for code in codes:
        flags |= FLAGS.get(code, 0)
        event = cg.CGEventCreateKeyboardEvent(None, code, True)
        if event:
            cg.CGEventSetFlags(event, flags)
        _post(event)
    for code in reversed(codes):
        event = cg.CGEventCreateKeyboardEvent(None, code, False)
        if event:
            cg.CGEventSetFlags(event, flags)
        _post(event)
        flags &= ~FLAGS.get(code, 0)


def type_text(text: str) -> None:
    """Text as the keyboard would type it - its characters themselves (Unicode), whatever the layout."""
    _need_input()
    cg = _cg()
    units = struct.unpack(f"<{len(text.encode('utf-16-le')) // 2}H", text.encode("utf-16-le"))
    for at in range(0, len(units), UNITS_PER_EVENT):
        part = units[at : at + UNITS_PER_EVENT]
        for down in (True, False):
            event = cg.CGEventCreateKeyboardEvent(None, 0, down)
            if event:
                cg.CGEventKeyboardSetUnicodeString(event, len(part), (ctypes.c_uint16 * len(part))(*part))
                cg.CGEventSetFlags(event, 0)
            _post(event)
        time.sleep(0.005)


def click_at(x: int, y: int) -> None:
    """A left click at a screen point (in points, from the main screen's top left - as the windows' places)."""
    _need_input()
    cg, point = _cg(), _Point(float(x), float(y))
    for kind in (MOUSE_MOVED, LEFT_DOWN, LEFT_UP):
        event = cg.CGEventCreateMouseEvent(None, kind, point, 0)
        if event and kind != MOUSE_MOVED:
            cg.CGEventSetIntegerValueField(event, CLICK_STATE, 1)
        _post(event)
        time.sleep(0.02)


def wheel(steps: int, horizontal: bool = False) -> None:
    """The wheel where the mouse is: up (or left) for steps above 0, as Windows' notches - an event a notch, as a
    mouse sends them (Quartz: a wheel's values are small, about -10..10; larger ones may come to nothing)."""
    _need_input()
    lines = LINES_PER_STEP if steps > 0 else -LINES_PER_STEP
    for _ in range(abs(steps)):
        _post(_cg().CGEventCreateScrollWheelEvent2(None, LINE, 2 if horizontal else 1, 0 if horizontal else lines,
                                                   lines if horizontal else 0, 0))  # fmt: skip
        time.sleep(0.015)


# ---------------------------------------------------------------- snapshots: the Mac's own screencapture

SCREENCAPTURE = "/usr/sbin/screencapture"
SIPS = "/usr/bin/sips"


def screen_recording() -> bool:
    """Whether the Mac lets AFO take pictures of the screen (Screen Recording); asked without the Mac's question."""
    return bool(_cg().CGPreflightScreenCaptureAccess())


def snapshot(window: int) -> bytes:
    """The window as it is drawn - that one window, even behind others (screencapture -l); PNG, its longer side at
    most SNAPSHOT_MAX_SIDE (a Mac's screen counts two pixels to a point: the picture is made smaller, not cut)."""
    from .computer import SNAPSHOT_MAX_SIDE

    if not screen_recording():
        raise _error(no_screen_recording())
    _x, _y, width, height = window_rect(window)
    if width <= 0 or height <= 0:
        raise _error("the window has no size (minimized?): focus it first")
    with tempfile.TemporaryDirectory(prefix="afo-snapshot-") as folder:
        path = Path(folder) / "window.png"
        done = subprocess.run([SCREENCAPTURE, "-x", "-o", f"-l{window}", "-t", "png", str(path)],
                              capture_output=True, text=True, timeout=30)  # fmt: skip
        if done.returncode or not path.is_file() or path.stat().st_size < 24:
            said = " ".join((done.stderr or done.stdout or "").split())[:200]
            raise _error(f"not done: no snapshot of the window (minimized, or on another desktop?) {said}".strip())
        picture = path.read_bytes()
        if max(struct.unpack(">II", picture[16:24])) > SNAPSHOT_MAX_SIDE:
            subprocess.run([SIPS, "-Z", str(SNAPSHOT_MAX_SIDE), str(path)], capture_output=True, timeout=30)
            picture = path.read_bytes()
        return picture


SCHEME = re.compile(r"^[a-z][a-z0-9+.-]{0,30}$", re.IGNORECASE)
OPEN = "/usr/bin/open"


def link_handler(scheme: str) -> str:
    """The executable of the program the Mac opens a link scheme with (LaunchServices' default for it), '' when none -
    the same file its windows' process runs, as Windows' shell\\open\\command (M5.2в)."""
    if not SCHEME.match(scheme or ""):
        return ""
    cf, services = _cf(), _framework("CoreServices")
    p = ctypes.c_void_p
    cf.CFURLCreateWithString.argtypes, cf.CFURLCreateWithString.restype = [p, p, p], p
    cf.CFURLGetFileSystemRepresentation.argtypes = [p, ctypes.c_bool, ctypes.c_char_p, ctypes.c_long]
    cf.CFURLGetFileSystemRepresentation.restype = ctypes.c_bool
    services.LSCopyDefaultApplicationURLForURL.argtypes = [p, ctypes.c_uint32, p]
    services.LSCopyDefaultApplicationURLForURL.restype = p
    text = cf.CFStringCreateWithCString(None, f"{scheme}:".encode(), UTF8)
    url = cf.CFURLCreateWithString(None, text, None)
    cf.CFRelease(text)
    if not url:
        return ""
    app = services.LSCopyDefaultApplicationURLForURL(url, 0xFFFFFFFF, None)  # kLSRolesAll
    cf.CFRelease(url)
    if not app:
        return ""
    buffer = ctypes.create_string_buffer(4096)
    got = cf.CFURLGetFileSystemRepresentation(app, True, buffer, len(buffer))
    cf.CFRelease(app)
    if not got:
        return ""
    folder = Path(buffer.value.decode())
    try:
        info = plistlib.loads((folder / "Contents" / "Info.plist").read_bytes())
    except OSError, plistlib.InvalidFileException, ValueError, ExpatError:
        return ""
    executable = str(info.get("CFBundleExecutable") or "") if isinstance(info, dict) else ""
    return str(folder / "Contents" / "MacOS" / executable) if executable else ""


def start_file(target: str) -> None:
    """A program or a link, opened as Finder opens it (LaunchServices, `open`): a program by its .app - the
    executable inside run by hand would be no program of the Mac's (no Dock, no windows of its own) -, a link by the
    program its scheme opens with. A bare executable is not started (M5.2в)."""
    from .programs_mac import app_of

    if target.startswith("/"):
        app = app_of(target) or (Path(target) if target.endswith(".app") else None)
        if app is None:
            raise _error(f"not done: {Path(target).name} is not a Mac program (an .app) - it is not started")
        target = str(app)
    done = subprocess.run([OPEN, target], capture_output=True, text=True, timeout=60)
    if done.returncode:
        raise _error(f"not done: the Mac did not open it - {' '.join((done.stderr or done.stdout).split())[:300]}")


# ---------------------------------------------------------------- a window's elements: the Accessibility API

ROLES = {
    "AXButton": "button", "AXMenuButton": "button", "AXDisclosureTriangle": "button", "AXColorWell": "button",
    "AXCheckBox": "checkbox", "AXRadioButton": "radio", "AXTextField": "edit", "AXSecureTextField": "edit",
    "AXTextArea": "edit", "AXDateField": "edit", "AXTimeField": "edit", "AXComboBox": "combobox",
    "AXPopUpButton": "combobox", "AXLink": "link", "AXImage": "image", "AXList": "list", "AXOutline": "tree",
    "AXBrowser": "tree", "AXTable": "table", "AXGrid": "grid", "AXRow": "listitem", "AXCell": "dataitem",
    "AXStaticText": "text", "AXHeading": "text", "AXGroup": "group", "AXRadioGroup": "group", "AXScrollArea": "pane",
    "AXSplitGroup": "pane", "AXLayoutArea": "pane", "AXDrawer": "pane", "AXLayoutItem": "custom", "AXRuler": "custom",
    "AXToolbar": "toolbar", "AXTabGroup": "tabs", "AXMenuBar": "menubar", "AXMenu": "menu", "AXMenuItem": "menuitem",
    "AXMenuBarItem": "menuitem", "AXSlider": "slider", "AXIncrementor": "spinner", "AXStepper": "spinner",
    "AXProgressIndicator": "progressbar", "AXBusyIndicator": "progressbar", "AXLevelIndicator": "progressbar",
    "AXRelevanceIndicator": "progressbar", "AXWindow": "window", "AXSheet": "window", "AXWebArea": "document",
    "AXHelpTag": "tooltip", "AXPopover": "pane", "AXColumn": "header",
}  # fmt: skip
SUBROLES = {"AXTabButton": "tab", "AXOutlineRow": "treeitem", "AXTableRow": "dataitem", "AXSearchField": "edit",
            "AXSwitch": "checkbox", "AXToggle": "checkbox", "AXSecureTextField": "edit"}  # fmt: skip
# the title bar's buttons, scroll bars and their parts, splitters: noise, as Windows' SKIPPED
SKIPPED = frozenset({"AXScrollBar", "AXValueIndicator", "AXSplitter", "AXGrowArea", "AXMatte", "AXCloseButton",
                     "AXMinimizeButton", "AXZoomButton", "AXFullScreenButton", "AXColumn"})  # fmt: skip
ROWS = frozenset({"AXRow", "AXOutlineRow", "AXTableRow"})
CELLS = frozenset({"AXCell", "AXStaticText"})
ASKED = ("AXRole", "AXSubrole", "AXTitle", "AXDescription", "AXValue", "AXEnabled", "AXPosition", "AXSize",
         "AXChildren", "AXRoleDescription")  # fmt: skip
INSERT_S = 1.0  # how long a field's text is waited for after it took an insertion
MAX_CHILDREN = 2000  # a list of more is read only this far (a chat's whole history)
ROLE_WORDS = Path("/System/Library/Frameworks/ApplicationServices.framework/Frameworks/HIServices.framework/Resources/"
                  "RoleDescriptions.loctable")  # fmt: skip


@functools.cache
def _secure_words() -> frozenset[str]:
    """How the Mac describes a password field, in every language it has (its own table of role descriptions): Qt's
    programs say it only so - their password field is a text field with no subrole («secure text field»)."""
    try:
        table = plistlib.loads(ROLE_WORDS.read_bytes())
    except OSError, plistlib.InvalidFileException, ValueError, ExpatError:
        table = {}
    words = {"secure text field"}
    for lang in table.values() if isinstance(table, dict) else ():
        if isinstance(lang, dict):
            words |= {
                " ".join(str(lang[k]).split()).casefold()
                for k in ("AXSecureTextField", "AXTextField:AXSecureTextField")
                if k in lang
            }
    return frozenset(words)


def _password(facts: dict[str, Any]) -> bool:
    """A password field: its role or subrole says so (AppKit, browsers), or its description does (Qt)."""
    if "AXSecureTextField" in (facts.get("AXRole"), facts.get("AXSubrole")):
        return True
    said = facts.get("AXRoleDescription")
    return isinstance(said, str) and " ".join(said.split()).casefold() in _secure_words()


def _name(facts: dict[str, Any]) -> str:
    """An element's name: its title, else its description; a label's text is its value on a Mac."""
    for said in (facts["AXTitle"], facts["AXDescription"]):
        if isinstance(said, str) and said.strip():
            return " ".join(said.split())
    if facts["AXRole"] == "AXStaticText" and isinstance(facts["AXValue"], str):
        return " ".join(facts["AXValue"].split())
    return ""


def _row(facts: dict[str, Any]) -> tuple[str, bool]:
    """A list's or a table's row with no name of its own is named by its cells, as UI Automation names a list item;
    True: its cells are all it holds - they are not listed again under it."""
    if facts["AXRole"] not in ROWS and facts["AXSubrole"] not in ROWS:
        return "", False
    names, whole = [], True
    for cell in facts["AXChildren"] or []:
        try:
            found = _attributes(cell, ("AXRole", "AXSubrole", "AXTitle", "AXDescription", "AXValue", "AXChildren",
                                       "AXRoleDescription"))  # fmt: skip
        except AXFailed:
            continue
        inner = _cell_texts(found["AXChildren"]) if found["AXRole"] == "AXCell" and not _name(found) else None
        if found["AXRole"] in CELLS and _name(found):
            names.append(_name(found))
        elif inner is not None:  # a cell of a view-based table (Finder's list): its labels and text fields say it
            names.extend(inner)
        else:
            whole = False
    return " · ".join(names), whole and bool(names)


def _page(area: _Ref, across: bool) -> float:
    """A page of a scroll area in its scroll bar's units (0 - the start, 1 - the end): nine tenths of what is in sight,
    a line of the last page seen again; a tenth when the area does not say what it holds."""
    try:
        facts = _attributes(area, ("AXSize", "AXContents"))
    except AXFailed:
        return 0.1
    seen = (facts["AXSize"] or (0, 0))[0 if across else 1]
    held = 0.0
    for content in facts["AXContents"] or []:
        size = _attribute(content, "AXSize") if isinstance(content, _Ref) else None
        if size:
            held = max(held, size[0 if across else 1])
    return 0.9 * seen / (held - seen) if 0 < seen < held else 0.1


def _cell_texts(children: list[Any] | None) -> list[str] | None:
    """A cell's own labels and text fields, when that is all it holds: an image beside them is no word, nor a folder
    row's triangle (the row opens and closes itself - `AXDisclosing`, M5.4)."""
    texts = []
    for child in children or []:
        try:
            found = _attributes(child, ("AXRole", "AXSubrole", "AXTitle", "AXDescription", "AXValue",
                                        "AXRoleDescription"))  # fmt: skip
        except AXFailed:
            continue
        if found["AXRole"] in ("AXImage", "AXDisclosureTriangle"):
            continue
        if found["AXRole"] not in ("AXStaticText", "AXTextField") or _password(found):
            return None
        said = _name(found) or (found["AXValue"] if isinstance(found["AXValue"], str) else "")
        if said.strip():
            texts.append(" ".join(said.split()))
    return texts


def _row_cell(element: _Ref) -> _Ref | None:
    """A row's cell that can be pressed: what chooses the row when the row itself has no action."""
    facts = _attributes(element, ("AXRole", "AXSubrole", "AXChildren"))
    if facts["AXRole"] not in ROWS and facts["AXSubrole"] not in ROWS:
        return None
    for cell in facts["AXChildren"] or []:
        if isinstance(cell, _Ref) and _attribute(cell, "AXRole") in CELLS and "AXPress" in _actions(cell):
            return cell
    return None


def _describe(facts: dict[str, Any], box: tuple[int, int, int, int], wx: int, wy: int, depth: int,
              element: _Ref) -> dict[str, Any]:  # fmt: skip
    """An element as UI Automation's look has it: role, name, password, enabled, place in the window, value, toggled.
    A password field's text is never taken (its value is not even kept)."""
    role = SUBROLES.get(facts["AXSubrole"]) or ROLES.get(facts["AXRole"], "element")
    value = facts["AXValue"]
    password = _password(facts)
    name = _name(facts) or _row(facts)[0]
    toggled = value == 1 if role in ("checkbox", "radio") and isinstance(value, int) else None
    if password or facts["AXRole"] == "AXStaticText" or not isinstance(value, str):
        value = None
    return {"role": role, "name": " ".join(name.split()), "password": password,
            "enabled": facts["AXEnabled"] is not False, "place": (box[0] - wx, box[1] - wy, box[2] - box[0],
                                                                  box[3] - box[1]),
            "depth": depth, "element": element, "value": value, "toggled": toggled, "focus": False}  # fmt: skip


def _box(facts: dict[str, Any]) -> tuple[int, int, int, int]:
    (x, y), (w, h) = facts["AXPosition"] or (0, 0), facts["AXSize"] or (0, 0)
    return x, y, x + w, y + h


class Uia:
    """A window's elements on a Mac through the Accessibility API - the same calls as Windows' UI Automation thread,
    one thread of its own."""

    def __init__(self) -> None:
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ax")

    async def run(self, fn: Callable[..., Any], *args: Any) -> Any:
        return await asyncio.get_running_loop().run_in_executor(self._pool, fn, *args)

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    # --- in the thread ---

    @staticmethod
    def _window(window: int) -> tuple[_Ref, int]:
        """The window's element and its program's process."""
        _need_access()
        found = _found(window)
        asked = _ask_tree(found["pid"])  # a page of Chrome, a program on Electron: its tree from now on
        element = next((e for n, e, _f in _ax_windows(found["pid"]) if n == window), None)
        if element is None:
            raise _error(GONE if found["onscreen"] else ELSEWHERE)
        end = time.monotonic() + TREE_S
        while asked and not _has_page(element) and time.monotonic() < end:
            time.sleep(0.1)
        return element, found["pid"]

    def elements(self, window: int, part: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], int]:
        """The window's elements, depth first, those in sight - as Windows' (`hub.computer.Uia.elements`): one
        outside the window, or scrolled out of its list, is counted, not listed, with all inside it. `part`: an
        element of the last look - only what is inside it. The element with the focus is marked."""
        from .computer import MAX_NODES, overlap

        element, pid = self._window(window)
        wx, wy, ww, wh = window_rect(window)
        title = _attribute(element, "AXTitle")
        out: list[dict[str, Any]] = []
        hidden = 0

        def add(parent: _Ref, children: list[Any] | None, depth: int, clip: tuple[int, int, int, int]) -> None:
            nonlocal hidden
            for child in (children if children is not None else _attribute(parent, "AXChildren") or [])[
                    :MAX_CHILDREN]:  # fmt: skip
                if len(out) >= MAX_NODES:
                    return
                if not isinstance(child, _Ref):
                    continue
                try:
                    facts = _attributes(child, ASKED)
                except AXFailed:
                    continue  # gone meanwhile
                box = _box(facts)
                sized = box[2] > box[0] and box[3] > box[1]
                inner = overlap(box, clip) if sized else clip  # a group of no size: its children say where they are
                if inner is None:
                    hidden += 1
                elif facts["AXRole"] in SKIPPED or facts["AXSubrole"] in SKIPPED:
                    continue
                elif depth == 0 and part is None and facts["AXRole"] == "AXStaticText" and _name(facts) == title:
                    continue  # the title in the title bar: the window's name, said already
                else:
                    out.append(_describe(facts, box, wx, wy, depth, child))
                    if not _row(facts)[1]:
                        add(child, facts["AXChildren"] or [], depth + 1, inner)

        frame = (wx, wy, wx + ww, wy + wh)
        if part is None:
            add(element, None, 0, frame)
        else:
            x, y, w, h = part["place"]
            add(part["element"], None, 0, overlap((wx + x, wy + y, wx + x + w, wy + y + h), frame) or frame)
        self._mark_focus(out, pid, element, frame)
        return out, hidden

    @staticmethod
    def _focus(pid: int, window: _Ref) -> tuple[_Ref, dict[str, Any]] | None:
        """The program's element with the focus, when it is in this window."""
        focused = _attribute(_application(pid), "AXFocusedUIElement")
        if not isinstance(focused, _Ref):
            return None
        home = _attribute(focused, "AXWindow")
        if not isinstance(home, _Ref) or not _cf().CFEqual(home.ptr, window.ptr):
            return None
        return focused, _attributes(focused, ASKED)

    def _mark_focus(self, out: list[dict[str, Any]], pid: int, window: _Ref, frame: tuple[int, int, int, int]) -> None:
        from .computer import MAX_NODES, overlap

        found = self._focus(pid, window)
        if found is None:
            return
        focused, facts = found
        box = _box(facts)
        if overlap(box, frame) is None:
            return
        item = _describe(facts, box, frame[0], frame[1], 0, focused)
        same = next((i for i in out if (i["role"], i["name"], i["place"]) == (item["role"], item["name"],
                                                                              item["place"])), None)  # fmt: skip
        if same is not None:
            same["focus"] = True
        elif len(out) >= MAX_NODES:  # the cut left it out: where the keys go is worth a line all the same
            out.append({**item, "focus": True})

    def at_point(self, window: int, x: int, y: int) -> list[dict[str, Any]] | None:
        """What is at x, y of the window (from its top left), for a click there: every element whose place holds the
        point, the outer ones first, down the window's own tree - as Windows' `at_point`. None: the tree is too large
        to go through."""
        from .computer import POINT_NODES

        element, _pid = self._window(window)
        wx, wy, ww, wh = window_rect(window)
        if not (0 <= x < ww and 0 <= y < wh):
            raise _error(f"{x},{y} is outside the window ({ww}x{wh})")
        px, py = wx + x, wy + y
        found: list[dict[str, Any]] = []
        left = POINT_NODES

        def add(children: list[Any]) -> None:
            nonlocal left
            for child in children:
                if left <= 0:
                    return
                left -= 1
                if not isinstance(child, _Ref):
                    continue
                try:
                    facts = _attributes(child, ASKED)
                except AXFailed:
                    continue
                box = _box(facts)
                sized = box[2] > box[0] and box[3] > box[1]
                holds = sized and box[0] <= px < box[2] and box[1] <= py < box[3]
                if holds:
                    item = _describe(facts, box, 0, 0, 0, child)
                    found.append({"role": item["role"], "name": item["name"], "password": item["password"]})
                if holds or not sized:
                    add(facts["AXChildren"] or [])

        add(_attribute(element, "AXChildren") or [])
        return found if left > 0 else None

    def focused_field(self, window: int) -> dict[str, Any] | None:
        """Where keys go in this window: None when its program's focus is not in it; else the element with the
        focus - whether it takes text (not a password), a password field, its role, name and text (None: read-only,
        or it does not say)."""
        element, pid = self._window(window)
        found = self._focus(pid, element)
        if found is None:
            return None
        focused, facts = found
        item = _describe(facts, _box(facts), 0, 0, 0, focused)
        settable = ctypes.c_bool(False)
        _ax().AXUIElementIsAttributeSettable(focused.ptr, _string("AXValue"), ctypes.byref(settable))
        value = item["value"] if settable.value else None
        text = not item["password"] and (item["role"] in ("edit", "document") or value is not None)
        return {"text": text, "role": item["role"], "name": item["name"], "value": value,
                "password": item["password"]}  # fmt: skip

    def focused_is_password(self) -> bool:
        """Whether the element with the Mac's focus (of the program in front) is a password field."""
        _need_access()
        everywhere = _Ref(_ax().AXUIElementCreateSystemWide())
        focused = _attribute(everywhere, "AXFocusedUIElement")
        if not isinstance(focused, _Ref):
            return False
        return _password(_attributes(focused, ("AXRole", "AXSubrole", "AXRoleDescription")))

    def keeps(self, item: dict[str, Any]) -> bool:
        """Whether a text stands in the element that `type` adds to at the caret, never writes over (M5.4и): a text of
        many lines - by its role, or by a line break in it -, not an empty one. A page written in (a letter in Mail)
        does not tell its text: it counts as one with something in it, as any that does not tell."""
        element: _Ref = item["element"]
        role, value = _attribute(element, "AXRole"), _attribute(element, "AXValue")
        if role == "AXWebArea":
            return True
        if role != "AXTextArea" and not (isinstance(value, str) and "\n" in value):
            return False
        return value != "" or bool(_attribute(element, "AXNumberOfCharacters"))

    @staticmethod
    def _insert(element: _Ref, text: str) -> bool:
        """Text put in at the field's caret (over what is selected there) by its own way, AXSelectedText: the rest
        of the text and its look stay. True only when the field's text did change: WebKit's fields answer «done» and
        put nothing in - the keyboard's turn. A field may answer before it changes: it is given a moment, the keyboard
        after it would put the text in twice. A field that does not tell its text is not asked - the same."""
        before = _attribute(element, "AXValue")
        if not isinstance(before, str) or not _settable(element, "AXSelectedText"):
            return False
        same = _attribute(element, "AXSelectedText") == text  # over the same words nothing changes
        if not _set(element, "AXSelectedText", text):
            return False
        end = time.monotonic() + INSERT_S
        while not same and _attribute(element, "AXValue") == before:
            if time.monotonic() > end:
                return False
            time.sleep(0.05)
        return True

    def act(self, item: dict[str, Any], action: str, text: str = "", direction: str = "", amount: int = 1) -> str:
        """An element's own action, as UI Automation's patterns on Windows (`hub.computer.Uia.act`): no mouse and no
        keys, the program not brought in front. '' when it has none for this action."""
        element: _Ref = item["element"]
        can = _actions(element)
        if action in ("click", "select"):
            done = "clicked" if action == "click" else "selected"
            for name in ("AXPress", "AXPick", "AXConfirm") if action == "click" else ():
                if name in can and _perform(element, name):
                    return done
            if _settable(element, "AXSelected") and _set(element, "AXSelected", True):
                return done
            if "AXPick" in can and _perform(element, "AXPick"):
                return done
            cell = _row_cell(element)  # a row that is not pressed or chosen itself: its cell may be - done only when
            if cell is None or not _perform(cell, "AXPress"):  # the row or the cell says it is chosen now (Qt's
                return ""  # lists take the press and choose nothing, nor tell: real input then)
            return done if True in (_attribute(element, "AXSelected"), _attribute(cell, "AXSelected")) else ""
        if action == "type":
            if not _settable(element, "AXValue"):
                return ""
            _set(element, "AXFocused", True)  # the focus there too: Enter after typing goes to this field
            if self.keeps(item):  # its value set would wipe what stands there
                from .computer import AT_CARET

                return AT_CARET if self._insert(element, text) else ""
            if not _set(element, "AXValue", text):
                return ""
            now = _attribute(element, "AXValue")  # a field may take the value and keep nothing: then real keys
            return "typed" if " ".join(text.split()) in " ".join(str(now or "").split()) else ""
        if action == "toggle":
            if item["role"] not in ("checkbox", "radio") or "AXPress" not in can or not _perform(element, "AXPress"):
                return ""
            return "toggled: " + ("on" if _attribute(element, "AXValue") == 1 else "off")
        if action in ("expand", "collapse"):
            for name in ("AXDisclosing", "AXExpanded"):  # a tree's row; a disclosure
                if _settable(element, name) and _set(element, name, action == "expand"):
                    return "expanded" if action == "expand" else "collapsed"
            return ""
        if action == "scroll":
            return self._scroll(element, can, direction or "down", max(1, min(amount, 20)))
        return ""

    @staticmethod
    def _scroll(element: _Ref, can: list[str], direction: str, amount: int) -> str:
        """A scroll area's own scrolling, by pages: its scroll bar moved by what is in sight of what it holds (0 - the
        start, 1 - the end), else its page actions. Finder answers its page actions with an error and scrolls all the
        same, a moment later - a scroll bar set meanwhile was undone (M5.4): the bar first, the actions only without
        one."""
        across = direction in ("left", "right")
        bar = _attribute(element, "AXHorizontalScrollBar" if across else "AXVerticalScrollBar")
        now = _attribute(bar, "AXValue") if isinstance(bar, _Ref) and _settable(bar, "AXValue") else None
        if isinstance(now, int | float):
            step = _page(element, across) * amount * (-1 if direction in ("up", "left") else 1)
            return "scrolled" if _set(bar, "AXValue", min(1.0, max(0.0, float(now) + step))) else ""
        page = {"up": "AXScrollUpByPage", "down": "AXScrollDownByPage", "left": "AXScrollLeftByPage",
                "right": "AXScrollRightByPage"}.get(direction)  # fmt: skip
        return "scrolled" if page in can and all(_perform(element, page) for _ in range(amount)) else ""

    def focus_into(self, item: dict[str, Any]) -> bool:
        """The focus put into the element - its program's, the program not brought in front: True when it is there
        now (keys typed into that program next go into it)."""
        element: _Ref = item["element"]
        _set(element, "AXFocused", True)
        focused = _attribute(_application(_pid(element)), "AXFocusedUIElement")
        return isinstance(focused, _Ref) and bool(_cf().CFEqual(focused.ptr, element.ptr))
