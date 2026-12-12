"""Computer control (stage 9.6, D41): the autonomous agent sees a window of a program the user allowed (D43) as its
Windows UI Automation tree - names, roles, places, more reliable than pixels - and acts on it, under the user's
control.

The agent's tools: `screen_windows` - the windows of allowed programs open now; `screen_look` - a window's elements,
numbered, and with a question a snapshot of it shown to the model with vision (the role «vision», a local one) for
an answer in words; `screen_act` - click, type, toggle, select, expand, collapse, scroll an element (through UI
Automation's own patterns: no mouse, no keys, whatever is in front), keys or a click at a point (real input: only
with the window in front), focus, wait; `open_program` - start a program: one not allowed yet the hub asks the user
about itself, once, and «Разрешить» is the same decision as in the settings (33.2, D56). Looking goes without a
question (an autonomous run may look before its plan); acting in a program is asked once per task (the answer "for
this task" covers that program) - not at all in a run the user let go on by itself («Авто», «Полный») - and a click
on what sends, posts or publishes - every time, but in «Полный», which asks nothing and controls any program the
user did not deny. A click at a point and Enter or Space are judged by what they will hit - the elements under the
point, the element with the focus - as a click on that element is; where that is not known, asked every time.

Never by the agent (D41): a password field (UIA IsPassword) - not read, not typed in; what looks like card or bank
details, a purchase, a payment or a transfer, accepting terms - the person does it. A window of a program not
allowed is not seen and not touched. One run controls the computer at a time; the person's own input (the mouse,
the keys) pauses it - the person comes first. Each action is in the journal (`computer_actions`) with a snapshot of
the window after it (`data/computer/<run>/`, kept as D30 says); events computer.control {run_id, window, action}
and computer.released {run_id} let the window draw its frame and its «stop».
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import ctypes
import ctypes.wintypes as wt
import json
import logging
import ntpath
import os
import re
import sqlite3
import struct
import subprocess
import sys
import time
import zlib
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import psutil

from common.i18n import tr

from . import model_settings, programs, store
from .db import Database, utc_now
from .events import EventBus
from .secret_filter import clean
from .tools import number

log = logging.getLogger("hub.computer")

MAX_NODES = 250  # elements listed in one look
NAME_CHARS = 80
VALUE_CHARS = 200
WAIT_MAX_S = 30.0
HUMAN_QUIET_S = 3.0  # the person's input this recent pauses the agent
SNAPSHOT_MAX_SIDE = 1600

WINDOW = {"type": "integer", "description": "the window's id from screen_windows"}
TOOLS = [
    {
        "name": "screen_windows",
        "description": "The open windows of the programs you may control (those the user allowed; at the level "
        "full - any they did not deny): id, title, program. Windows of other programs are not shown and cannot be "
        "touched.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "screen_look",
        "description": "A window's elements in sight as UI Automation sees them, numbered [n]: role, name, value, "
        "state, place; (focus) marks where typed text and keys go. Use the numbers in screen_act. With `part`, only "
        "what is inside that element of your last look (when the look was cut). With `find`, only the elements whose "
        "name or text has every word of it - any case, Cyrillic and Latin alike: find='behruz bro' shows «Behruz "
        "Bro» and «Бехруз Бро» in a chat list (the numbers stay those of the whole look). With `question`, a "
        "snapshot of the window goes to the model with vision and you get its answer in words (for what the tree "
        "does not say: a picture, a chart, colours).",  # i18n: keep
        "parameters": {
            "type": "object",
            "properties": {
                "window": WINDOW,
                "part": {"type": "integer", "description": "an element [n] of your last look of this window"},
                "find": {"type": "string", "description": "a name or words to find among the elements in sight"},
                "question": {"type": "string"},
            },
            "required": ["window"],
        },
    },
    {
        "name": "screen_act",
        "description": "One action in a window. click / toggle / select / expand / collapse / scroll an element "
        "[n] from your last screen_look; type: put `text` into an element - a field of one line has its value "
        "replaced, in a text of many lines it goes in at the caret and the rest stays (to replace it all, select all "
        "with keys first) - or without `element` type it where the focus is; a line break in `text` is a new line, "
        "never Enter; keys: a combination like 'ctrl+s', 'enter', 'tab', 'ctrl+shift+n'; "
        "click with `x`, `y` (inside the window, from its top left) when no element fits; focus: bring the window "
        "in front; wait: `seconds` (up to 30). Look again after actions that change the window. Password fields, "
        "payments and accepting terms are the user's to do.",
        "parameters": {
            "type": "object",
            "properties": {
                "window": WINDOW,
                "action": {
                    "type": "string",
                    "enum": [
                        "click",
                        "type",
                        "toggle",
                        "select",
                        "expand",
                        "collapse",
                        "scroll",
                        "keys",
                        "focus",
                        "wait",
                    ],
                },
                "element": {"type": "integer"},
                "text": {"type": "string"},
                "keys": {"type": "string"},
                "x": {"type": "integer"},
                "y": {"type": "integer"},
                "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
                "amount": {"type": "integer", "description": "scroll steps, 1-20"},
                "seconds": {"type": "number"},
            },
            "required": ["window", "action"],
        },
    },
    {
        "name": "open_program",
        "description": "Start a program of this computer, by its name as screen_windows or the user calls it (one "
        "the user has not allowed yet, the hub asks them about first) - or "
        "have it open a link of its own kind (`link`): when the goal gives an @username, Telegram opens "
        "tg://resolve?domain=NAME as the chat of exactly @NAME. A name is not a username: never make one up from it - "
        "find the name in the program (screen_look find=). Web pages and files are not links here.",
        "parameters": {
            "type": "object",
            "properties": {
                "program": {"type": "string"},
                "link": {
                    "type": "string",
                    "description": "A link the program itself opens (its own scheme, like tg://).",
                },
            },
            "required": ["program"],
        },
    },
]
TOOL_NAMES = frozenset(t["name"] for t in TOOLS)
READING = frozenset({"screen_windows", "screen_look"})
ALLOW_PROGRAM = "allow_program"  # what open_program asks of a program not allowed yet: the user's, in the window

# what the agent never does itself (D41): the person does
FORBIDDEN = re.compile(
    r"парол|password|passcode|pin-?код|cvv|cvc|card\s*number|номер\s*карт|срок\s*действ|expir|iban|swift|бик\b"
    r"|оплат|оплатить|pay\b|payment|checkout|купить|buy\b|purchase|заказать|place\s*order|перевест|перевод\s*сред"
    r"|transfer|принимаю|принять\s*услов|accept\s*(the\s*)?terms|i\s*agree|согласен\s*с\s*услов",  # i18n: keep
    re.IGNORECASE,
)
# what sends from the person's name: asked every time (D41)
SENDS = re.compile(
    r"отправ|send\b|submit|опублик|publish|\bpost\b|ответить|reply|переслать|forward",  # i18n: keep
    re.IGNORECASE,
)
# a name as the agent looks for it (2026-10-28: «behruz bro» became a made-up @behruz_bro): any case, Cyrillic as
# Latin (х and x as h, as Uzbek and Russian names are spelt both ways), no apostrophes, @ or _
CYRILLIC = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюяўқғҳ",  # i18n: keep
                    ["a", "b", "v", "g", "d", "e", "yo", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s",
                     "t", "u", "f", "h", "ts", "ch", "sh", "sh", "", "y", "", "e", "yu", "ya", "o", "q", "g", "h"],
                    strict=True))  # fmt: skip


def name_key(text: str) -> str:
    """A name as words to compare: «Ulug'bek Aka» -> 'ulugbek aka', «Бехруз» -> 'behruz', '@behruz_bro' -> 'behruz
    bro'."""
    latin = "".join(CYRILLIC.get(ch, ch) for ch in str(text).lower())
    latin = latin.replace("kh", "h").replace("x", "h")
    latin = re.sub(r"['’ʻʼ`]", "", latin)
    return " ".join(re.sub(r"[^\w]+|_", " ", latin).split())


def name_fits(query: str, text: str) -> bool:
    """Every word of the query is in the text (as part of a word: 'behr' fits «Behruz»)."""
    words, found = name_key(query).split(), name_key(text)
    return bool(words) and all(word in found for word in words)


# a field Enter does not send from (a search, an address)
SEARCHES = re.compile(r"поиск|найти|search|find|фильтр|filter|адрес|address|url", re.IGNORECASE)  # i18n: keep
# the keys that leave the program, by the one name each key has (`key_names`): the Windows key with anything - the
# Start menu and the shell are outside the program - and what switches windows or opens the system's own: Alt+Tab,
# Alt+Esc, Ctrl+Esc (Start), Ctrl+Shift+Esc (the Task Manager), Ctrl+Alt+Tab (the switcher that stays). A combination
# is refused when it holds every key of one of these, in any order, whatever else is held with them
BLOCKED_KEYS = {"win"}
BLOCKED_COMBOS = (frozenset({"alt", "tab"}), frozenset({"alt", "esc"}), frozenset({"ctrl", "esc"}),
                  frozenset({"ctrl", "shift", "esc"}), frozenset({"ctrl", "alt", "tab"}))  # fmt: skip

ROLES = {
    50000: "button", 50001: "calendar", 50002: "checkbox", 50003: "combobox", 50004: "edit", 50005: "link",
    50006: "image", 50007: "listitem", 50008: "list", 50009: "menu", 50010: "menubar", 50011: "menuitem",
    50012: "progressbar", 50013: "radio", 50014: "scrollbar", 50015: "slider", 50016: "spinner", 50017: "statusbar",
    50018: "tabs", 50019: "tab", 50020: "text", 50021: "toolbar", 50022: "tooltip", 50023: "tree", 50024: "treeitem",
    50025: "custom", 50026: "group", 50027: "thumb", 50028: "grid", 50029: "dataitem", 50030: "document",
    50031: "splitbutton", 50032: "window", 50033: "pane", 50034: "header", 50035: "headeritem", 50036: "table",
    50037: "titlebar", 50038: "separator",
}  # fmt: skip
SKIPPED = {50037, 50014, 50027, 50038}  # the title bar's buttons, scroll bars' parts, separators: noise
POINT_NODES = 2000  # elements gone through to learn what is under a point; more - not known
# what holds a window's content: its name is a title, it says nothing of a point inside it
PAGES = frozenset({"window", "pane", "document", "titlebar"})
# what holds other elements or draws by itself: only a name says what is at a point of it
HOLDERS = frozenset({"group", "list", "tree", "table", "grid", "toolbar", "menubar", "menu", "tabs", "statusbar",
                     "header", "calendar", "custom", "image", "element"})  # fmt: skip


def pressed_at(found: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    """What a click at a point presses, of the elements whose place holds the point (`Uia.at_point`), as one element
    for the rules of `Computer._allow`: every name there - which of two elements that overlap is on top UI Automation
    does not say, so all are judged - and whether a password field is among them. None: not known - nothing is there
    but the window's own panes, or groups and pictures without a name: what is drawn there UI Automation does not
    tell."""
    there = [e for e in found or [] if e["role"] not in PAGES and (e["name"] or e["role"] not in HOLDERS)]
    if not there:
        return None
    names = dict.fromkeys(e["name"] for e in reversed(there) if e["name"])  # the innermost first, each once
    return {"role": there[-1]["role"], "name": " · ".join(names), "password": any(e["password"] for e in there)}


def point(args: dict[str, Any]) -> tuple[int, int]:
    """The `x`, `y` of a click at a point."""
    try:
        return int(args["x"]), int(args["y"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ScreenError("click: x and y are whole numbers inside the window, from its top left") from exc


def screen_cloud(conn: sqlite3.Connection, run_id: str) -> bool:
    """Whether the task lets a cloud model read other programs' windows (Q20, 22.3): its own choice, made when it
    began. Anything but an agent's task: no."""
    row = conn.execute("SELECT screen_cloud FROM agent_runs WHERE conversation_id = ?", (run_id,)).fetchone()
    return bool(row and row["screen_cloud"])


def full_task(conn: sqlite3.Connection, run_id: str) -> bool:
    """An autonomous task in «Полный» (D56): it controls any program the user did not deny, nobody asked."""
    row = conn.execute("SELECT autonomy FROM agent_runs WHERE conversation_id = ?", (run_id,)).fetchone()
    return bool(row and row["autonomy"] == "full")


def program_named(rows: list[dict[str, Any]], wanted: str) -> dict[str, Any] | None:
    """The program a name means: the same name before a part of one; of those, an allowed one, then one nobody
    decided, a denied one last (it is refused, saying so)."""
    rank = {"allow": 0, None: 1, "deny": 2}
    for fits in (lambda name: name == wanted, lambda name: wanted in name):
        found = sorted((p for p in rows if fits(p["name"].casefold())), key=lambda p: rank.get(p["decision"], 1))
        if found:
            return found[0]
    return None


# ---------------------------------------------------------------- Win32


class ScreenError(Exception):
    """What the model reads: why the action was not done."""


# a real click that would not land where it was allowed (the window's place is read again after the approval card)
MOVED = ("not done: the window is covered there or is not as it was - another window is over that point, or the "
         "window was resized or changed while the action waited. Look again (screen_look), then act")  # fmt: skip


user32 = ctypes.windll.user32 if sys.platform == "win32" else None
gdi32 = ctypes.windll.gdi32 if sys.platform == "win32" else None


class _LastInput(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


def last_input_ms() -> int:
    """Milliseconds since the last input of anyone (the person's, or ours)."""
    info = _LastInput(ctypes.sizeof(_LastInput), 0)
    user32.GetLastInputInfo(ctypes.byref(info))
    return (ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = wt.RECT()
    user32.GetWindowRect(wt.HWND(hwnd), ctypes.byref(rect))
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> tuple[int, int, int, int] | None:
    """Two boxes (left, top, right, bottom): the part they share, None when none."""
    box = (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))
    return box if box[2] > box[0] and box[3] > box[1] else None


LINK = re.compile(r"^([a-z][a-z0-9+.-]{1,30}):\S+$", re.IGNORECASE)
NOT_LINKS = frozenset({"http", "https", "file", "ftp", "javascript", "data", "vbscript", "about", "shell"})


def link_handler(scheme: str) -> str:
    """The .exe Windows opens a link scheme with (its shell\\open\\command), '' when none."""
    if sys.platform != "win32":
        return ""
    import winreg

    for hive, key in ((winreg.HKEY_CURRENT_USER, rf"Software\Classes\{scheme}\shell\open\command"),
                      (winreg.HKEY_CLASSES_ROOT, rf"{scheme}\shell\open\command")):  # fmt: skip
        try:
            with winreg.OpenKey(hive, key) as opened:
                command = str(winreg.QueryValueEx(opened, "")[0]).strip()
        except OSError:
            continue
        found = re.match(r'^"([^"]+)"|^(\S+\.exe)', command, re.IGNORECASE)
        if found:
            return os.path.expandvars(found.group(1) or found.group(2))
    return ""


def start_file(target: str) -> None:
    """A program's .exe or a link, opened as Explorer opens it."""
    os.startfile(target)


def check_link(link: str, program: dict[str, Any], handler: str) -> None:
    """A link the agent may have an allowed program open: of that program's own scheme - Windows opens it with that
    very program - never a web page, a file or the shell."""
    match = LINK.match(link)
    if not match or match.group(1).lower() in NOT_LINKS:
        raise ScreenError("link: a program's own link (like tg://resolve?domain=NAME); web pages and files are not")
    if not handler or not program.get("exe") or programs.norm(handler) != programs.norm(program["exe"]):
        raise ScreenError(f"«{program['name']}» does not open {match.group(1)}: links")


def window_title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(wt.HWND(hwnd))
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(wt.HWND(hwnd), buffer, length + 1)
    return buffer.value


def window_pid(hwnd: int) -> int:
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(wt.HWND(hwnd), ctypes.byref(pid))
    return pid.value


class _Guid(ctypes.Structure):
    _fields_ = [("a", wt.DWORD), ("b", wt.WORD), ("c", wt.WORD), ("d", ctypes.c_ubyte * 8)]

    @classmethod
    def of(cls, text: str) -> _Guid:
        h = text.strip("{}").replace("-", "")
        return cls(int(h[:8], 16), int(h[8:12], 16), int(h[12:16], 16), (ctypes.c_ubyte * 8)(*bytes.fromhex(h[16:])))


class _PropertyKey(ctypes.Structure):
    _fields_ = [("fmtid", _Guid), ("pid", wt.DWORD)]


class _PropVariant(ctypes.Structure):
    _fields_ = [("vt", wt.USHORT), ("r1", wt.WORD), ("r2", wt.WORD), ("r3", wt.WORD), ("value", ctypes.c_void_p),
                ("pad", ctypes.c_void_p)]  # fmt: skip


IID_PROPERTY_STORE = "{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"
PKEY_APP_ID = ("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}", 5)  # PKEY_AppUserModel_ID


def window_aumid(hwnd: int) -> str:
    """The window's AppUserModelID - how a Store app (and some others) is known; '' when it has none. Plain COM
    through ctypes (the shell's IPropertyStore: GetValue is its sixth method)."""
    ole32 = ctypes.windll.ole32
    ole32.CoInitializeEx(None, 0)  # this thread in COM's multithreaded apartment; a thread already in one stays
    store = ctypes.c_void_p()
    iid = _Guid.of(IID_PROPERTY_STORE)
    shell = ctypes.windll.shell32
    shell.SHGetPropertyStoreForWindow.argtypes = [wt.HWND, ctypes.POINTER(_Guid), ctypes.POINTER(ctypes.c_void_p)]
    if shell.SHGetPropertyStoreForWindow(wt.HWND(hwnd), ctypes.byref(iid), ctypes.byref(store)) != 0 or not store:
        return ""
    vtable = ctypes.cast(ctypes.cast(store, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    get_value = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_PropertyKey),
                                   ctypes.POINTER(_PropVariant))(vtable[5])  # fmt: skip
    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])
    key = _PropertyKey(_Guid.of(PKEY_APP_ID[0]), PKEY_APP_ID[1])
    value = _PropVariant()
    try:
        if get_value(store, ctypes.byref(key), ctypes.byref(value)) != 0 or value.vt != 31:  # VT_LPWSTR
            return ""
        return ctypes.wstring_at(value.value) or ""
    finally:
        ole32.PropVariantClear(ctypes.byref(value))
        release(store)


def process_exe(pid: int) -> str:
    try:
        return psutil.Process(pid).exe()
    except psutil.Error, OSError:
        return ""


def cloaked(hwnd: int) -> bool:
    """A window Windows keeps out of sight though it is "visible": the input host's full-screen layer, a suspended
    Store app, a window on another virtual desktop. The person does not see it; the agent does not get it."""
    value = ctypes.c_int()
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(wt.HWND(hwnd), 14, ctypes.byref(value), 4):  # DWMWA_CLOAKED
        return False
    return value.value != 0


def _cmdline(pid: int) -> list[str]:
    try:
        return psutil.Process(pid).cmdline()
    except psutil.Error, OSError:
        return []


def is_localchat(pid: int) -> bool:
    """A window of AFO itself - the hub, the window (`-m app`), an installed AFO.exe (LocalChat.exe before 10.4b),
    on a Mac AFO.app's launcher (the window, Python running inside it - its command line the launcher's alone,
    M5.4д): never the agent's to control, whatever programs are allowed (it would answer its own approval cards)."""
    if pid == os.getpid():
        return True
    parts = [p.lower() for p in _cmdline(pid)]
    if any(ntpath.basename(p) in ("afo.exe", "localchat.exe") for p in parts):
        return True
    if any(p == "-m" and i + 1 < len(parts) and parts[i + 1] in ("app", "hub") for i, p in enumerate(parts)):
        return True
    if sys.platform == "darwin":
        from .release import launcher_app

        exe = process_exe(pid)
        return bool(exe) and launcher_app(exe) is not None
    return False


def top_windows() -> list[dict[str, Any]]:
    """Visible top-level windows with a title, front first: id, title, pid, exe, aumid, place."""
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def each(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0 and not cloaked(int(hwnd)):
            found.append(int(hwnd))
        return True

    user32.EnumWindows(each, 0)
    out = []
    for hwnd in found:
        pid = window_pid(hwnd)
        out.append({"id": hwnd, "title": window_title(hwnd), "pid": pid, "exe": process_exe(pid),
                    "aumid": window_aumid(hwnd), "rect": window_rect(hwnd),
                    "minimized": bool(user32.IsIconic(wt.HWND(hwnd)))})  # fmt: skip
    return out


def window_under(x: int, y: int) -> dict[str, Any] | None:
    """The window a real click at a screen point goes to: its id, its program's file and AppUserModelID, whether it
    is AFO's own. A window that lets input through (AFO's frame around the agent's window) does not count, as for
    the click itself. None: no window is there - the point is off every screen."""
    user32.WindowFromPoint.argtypes, user32.WindowFromPoint.restype = [wt.POINT], wt.HWND
    user32.GetAncestor.argtypes, user32.GetAncestor.restype = [wt.HWND, wt.UINT], wt.HWND
    hwnd = user32.GetAncestor(user32.WindowFromPoint(wt.POINT(x, y)), 2)  # GA_ROOT: the top-level window of it
    if not hwnd:
        return None
    pid = window_pid(hwnd)
    return {"id": int(hwnd), "exe": process_exe(pid), "aumid": window_aumid(hwnd), "ours": is_localchat(pid)}


def visible_rect(hwnd: int) -> tuple[int, int, int, int]:
    """The window as the person sees it - without the invisible resize borders GetWindowRect counts (DWM)."""
    rect = wt.RECT()
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(wt.HWND(hwnd), 9, ctypes.byref(rect), ctypes.sizeof(rect)):
        return window_rect(hwnd)  # DWMWA_EXTENDED_FRAME_BOUNDS refused: the whole rectangle
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def dpi_aware() -> None:
    """Real pixels everywhere - windows, UI Automation, SendInput - whatever each monitor's scale."""
    if user32 is not None:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2; refused once set


def foreground() -> int:
    return int(user32.GetForegroundWindow() or 0)


def bring_to_front(hwnd: int) -> bool:
    """Windows lets a process take the front only after input of its own: a lone Alt press first (the usual way)."""
    if user32.IsIconic(wt.HWND(hwnd)):
        user32.ShowWindow(wt.HWND(hwnd), 9)  # SW_RESTORE
    if foreground() != hwnd:
        user32.keybd_event(0x12, 0, 0, 0)  # VK_MENU down, up
        user32.keybd_event(0x12, 0, 2, 0)
        user32.SetForegroundWindow(wt.HWND(hwnd))
    for _ in range(20):
        if foreground() == hwnd:
            return True
        time.sleep(0.05)
    return False


# ---------------------------------------------------------------- snapshots


class _BitmapInfoHeader(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]  # fmt: skip


def png(width: int, height: int, bgra: bytes) -> bytes:
    """A PNG of top-down BGRA pixels (the standard library's zlib: no imaging package)."""
    rgb = bytearray(width * height * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = bgra[2::4], bgra[1::4], bgra[0::4]
    stride = width * 3
    raw = b"".join(b"\x00" + bytes(rgb[y * stride : (y + 1) * stride]) for y in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")


def snapshot(hwnd: int) -> bytes:
    """The window as it draws itself (PrintWindow, PW_RENDERFULLCONTENT) - even behind others; PNG."""
    _x, _y, width, height = window_rect(hwnd)
    if width <= 0 or height <= 0:
        raise ScreenError("the window has no size (minimized?): focus it first")
    width, height = min(width, SNAPSHOT_MAX_SIDE), min(height, SNAPSHOT_MAX_SIDE)
    window_dc = user32.GetWindowDC(wt.HWND(hwnd))
    memory_dc = gdi32.CreateCompatibleDC(window_dc)
    bitmap = gdi32.CreateCompatibleBitmap(window_dc, width, height)
    old = gdi32.SelectObject(memory_dc, bitmap)
    try:
        user32.PrintWindow(wt.HWND(hwnd), memory_dc, 2)
        info = _BitmapInfoHeader(ctypes.sizeof(_BitmapInfoHeader), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        buffer = ctypes.create_string_buffer(width * height * 4)
        gdi32.GetDIBits(memory_dc, bitmap, 0, height, buffer, ctypes.byref(info), 0)
        return png(width, height, buffer.raw)
    finally:
        gdi32.SelectObject(memory_dc, old)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory_dc)
        user32.ReleaseDC(wt.HWND(hwnd), window_dc)


# ---------------------------------------------------------------- real input (only with the window in front)

VK = {"enter": 0x0D, "tab": 0x09, "esc": 0x1B, "space": 0x20, "backspace": 0x08, "delete": 0x2E, "insert": 0x2D,
      "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "up": 0x26, "down": 0x28, "left": 0x25,
      "right": 0x27, "ctrl": 0x11, "shift": 0x10, "alt": 0x12,
      **{f"f{n}": 0x6F + n for n in range(1, 13)}}  # fmt: skip
# a key's other spellings -> its one name: the rules compare keys, not how they were written
KEY_NAMES = {"return": "enter", "escape": "esc", "control": "ctrl", "del": "delete", "lwin": "win", "rwin": "win",
             "windows": "win", "meta": "win", "super": "win", "cmd": "win"}  # fmt: skip
MODIFIERS = {"ctrl", "shift", "alt"}
SELECT_ALL = "ctrl+a"  # what selects a field's text before typing over it
NEW_LINE = "shift+enter"  # a line break in typed text: Enter would send a chat's message, press a form's button
AT_CARET = "typed at the caret of"  # what `act` says of text added to a text of many lines
LINE_BREAK = re.compile(r"\r\n|[\r\n\u2028\u2029]")
DOCUMENT = 50030  # UIA_DocumentControlTypeId: RichEdit, Windows 11's Notepad, a page
GWL_STYLE, ES_MULTILINE = -16, 0x0004


class _KeyInput(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]  # fmt: skip


class _MouseInput(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]  # fmt: skip


class _Union(ctypes.Union):
    _fields_ = [("ki", _KeyInput), ("mi", _MouseInput), ("pad", ctypes.c_byte * 32)]


class _Input(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _Union)]


def _send(*items: _Input) -> None:
    array = (_Input * len(items))(*items)
    user32.SendInput(len(items), array, ctypes.sizeof(_Input))


def _key(vk: int = 0, scan: int = 0, up: bool = False, unicode: bool = False) -> _Input:
    flags = (0x0002 if up else 0) | (0x0004 if unicode else 0)
    return _Input(1, _Union(ki=_KeyInput(vk, scan, flags, 0, 0)))


def key_names(text: str) -> list[str]:
    """A combination's keys in the order written, each by its one name: 'Control + Escape' -> ['ctrl', 'esc']."""
    names = [k.strip().lower() for k in str(text or "").split("+") if k.strip()]
    return [KEY_NAMES.get(name, name) for name in names]


def parse_keys(text: str) -> list[int]:
    """'ctrl+shift+s' -> virtual keys; the Windows key and switching away (alt+tab...) are refused - by what the
    keys are, not by how the combination is written: any spelling of a key, any order, anything held besides."""
    names = key_names(text)
    if not names:
        raise ScreenError("keys: a combination like 'ctrl+s' or 'enter'")
    held = set(names)
    if BLOCKED_KEYS & held or any(combo <= held for combo in BLOCKED_COMBOS):
        raise ScreenError(f"not done: {text} leaves the program (the Windows key, switching windows)")
    codes = []
    for name in names:
        if name in VK:
            codes.append(VK[name])
        elif len(name) == 1 and name.isascii() and name.isalnum():
            codes.append(ord(name.upper()))
        else:
            raise ScreenError(f"keys: unknown key {name!r}")
    return codes


def enter_only(text: str) -> bool:
    """Enter, or ctrl+Enter - what sends a chat's message; shift+Enter is a new line."""
    names = set(key_names(text))
    return "enter" in names and names <= {"enter", "ctrl"}


def enter_or_space(text: str) -> str:
    """'enter' or 'space' when the combination presses that key - whatever else is held, it presses the button, the
    link or the row with the focus, as a click on it would; '' when it presses neither."""
    names = set(key_names(text))
    return "enter" if "enter" in names else "space" if "space" in names else ""


def press(codes: list[int]) -> None:
    _send(*[_key(c) for c in codes], *[_key(c, up=True) for c in reversed(codes)])


def type_text(text: str) -> None:
    items = []
    for unit in struct.unpack(f"<{len(text.encode('utf-16-le')) // 2}H", text.encode("utf-16-le")):
        items += [_key(scan=unit, unicode=True), _key(scan=unit, unicode=True, up=True)]
    for at in range(0, len(items), 200):
        _send(*items[at : at + 200])


def click_at(x: int, y: int) -> None:
    """A left click at a screen point (absolute, all monitors: MOUSEEVENTF_VIRTUALDESK)."""
    left, top = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    width, height = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    nx, ny = int((x - left) * 65535 / max(width - 1, 1)), int((y - top) * 65535 / max(height - 1, 1))
    move = 0x0001 | 0x8000 | 0x4000  # MOVE | ABSOLUTE | VIRTUALDESK
    _send(_Input(0, _Union(mi=_MouseInput(nx, ny, 0, move, 0, 0))),
          _Input(0, _Union(mi=_MouseInput(nx, ny, 0, 0x0002 | move, 0, 0))),
          _Input(0, _Union(mi=_MouseInput(nx, ny, 0, 0x0004 | move, 0, 0))))  # fmt: skip


def wheel(steps: int, horizontal: bool = False) -> None:
    flag = 0x1000 if horizontal else 0x0800
    _send(_Input(0, _Union(mi=_MouseInput(0, 0, ctypes.c_ulong(steps * 120).value, flag, 0, 0))))


# ---------------------------------------------------------------- UI Automation, in a thread of its own


class Uia:
    """UI Automation through comtypes, every call in one thread of its own (COM, multithreaded apartment)."""

    def __init__(self) -> None:
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="uia", initializer=self._start)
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
        self.uia = comtypes.client.CreateObject(UIAutomationClient.CUIAutomation,
                                                interface=UIAutomationClient.IUIAutomation)  # fmt: skip

    async def run(self, fn: Callable[..., Any], *args: Any) -> Any:
        return await asyncio.get_running_loop().run_in_executor(self._pool, fn, *args)

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    # --- in the thread ---

    def elements(self, hwnd: int, part: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], int]:
        """The window's elements in the control view, depth first: role, name, value, state, place, and the
        element itself (for the actions) - those in sight: an element outside the window, or scrolled out of its
        list (outside its parent), is counted, not listed, with all inside it (a chat's whole history used to fill
        the look before its input field was reached). `part`: an element of the last look - only what is inside it.
        The element with the focus is marked; one the cut left out is added at the end."""
        window = self.uia.ElementFromHandle(wt.HWND(hwnd))
        walker = self.uia.ControlViewWalker
        wx, wy, ww, wh = window_rect(hwnd)
        out: list[dict[str, Any]] = []
        hidden = 0

        def add(element: Any, depth: int, clip: tuple[int, int, int, int]) -> None:
            nonlocal hidden
            child = walker.GetFirstChildElement(element)
            while child and len(out) < MAX_NODES:
                role = child.CurrentControlType
                rect = child.CurrentBoundingRectangle
                box = (rect.left, rect.top, rect.right, rect.bottom)
                sized = box[2] > box[0] and box[3] > box[1]
                inner = overlap(box, clip) if sized else clip  # a group of no size: its children say where they are
                if inner is None:
                    hidden += 1
                elif role not in SKIPPED:
                    out.append(self._describe(child, role, box, wx, wy, depth))
                    add(child, depth + 1, inner)
                child = walker.GetNextSiblingElement(child)

        frame = (wx, wy, wx + ww, wy + wh)
        if part is None:
            add(window, 0, frame)
        else:
            x, y, w, h = part["place"]
            add(part["element"], 0, overlap((wx + x, wy + y, wx + x + w, wy + y + h), frame) or frame)
        self._mark_focus(out, window, frame)
        return out, hidden

    def _describe(self, element: Any, role: int, box: tuple[int, int, int, int], wx: int, wy: int,
                  depth: int) -> dict[str, Any]:  # fmt: skip
        U = self.U
        item = {"role": ROLES.get(role, "element"), "name": " ".join(element.CurrentName.split()),
                "password": bool(element.CurrentIsPassword), "enabled": bool(element.CurrentIsEnabled),
                "place": (box[0] - wx, box[1] - wy, box[2] - box[0], box[3] - box[1]), "depth": depth,
                "element": element, "value": None, "toggled": None, "focus": False}  # fmt: skip
        if not item["password"]:
            value = element.GetCurrentPattern(U.UIA_ValuePatternId)
            if value:
                item["value"] = value.QueryInterface(U.IUIAutomationValuePattern).CurrentValue
        toggle = element.GetCurrentPattern(U.UIA_TogglePatternId)
        if toggle:
            item["toggled"] = toggle.QueryInterface(U.IUIAutomationTogglePattern).CurrentToggleState == 1
        return item

    def _mark_focus(self, out: list[dict[str, Any]], window: Any, frame: tuple[int, int, int, int]) -> None:
        focused = self.uia.GetFocusedElement()
        if not focused or focused.CurrentProcessId != window.CurrentProcessId:
            return
        rect = focused.CurrentBoundingRectangle
        box = (rect.left, rect.top, rect.right, rect.bottom)
        if overlap(box, frame) is None:
            return
        item = self._describe(focused, focused.CurrentControlType, box, frame[0], frame[1], 0)
        same = next((i for i in out if (i["role"], i["name"], i["place"]) == (item["role"], item["name"],
                                                                              item["place"])), None)  # fmt: skip
        if same is not None:
            same["focus"] = True
        elif len(out) >= MAX_NODES:  # the cut left it out: where the keys go is worth a line all the same
            out.append({**item, "focus": True})

    def at_point(self, hwnd: int, x: int, y: int) -> list[dict[str, Any]] | None:
        """What is at x, y of the window (from its top left), for a click there: every element whose place holds the
        point, the outer ones first - role, name, whether a password field. Found by going down the window's own
        tree, as a look does, not by asking Windows what is on top at that point of the screen: there a window over
        this one - AFO's own frame around it - would answer. A group of no size is gone into: its children say where
        they are. None: the tree is too large to go through - not known."""
        wx, wy, ww, wh = window_rect(hwnd)
        if not (0 <= x < ww and 0 <= y < wh):
            raise ScreenError(f"{x},{y} is outside the window ({ww}x{wh})")
        px, py = wx + x, wy + y
        walker = self.uia.ControlViewWalker
        found: list[dict[str, Any]] = []
        left = POINT_NODES

        def add(element: Any) -> None:
            nonlocal left
            child = walker.GetFirstChildElement(element)
            while child and left > 0:
                left -= 1
                rect = child.CurrentBoundingRectangle
                sized = rect.right > rect.left and rect.bottom > rect.top
                holds = sized and rect.left <= px < rect.right and rect.top <= py < rect.bottom
                if holds:
                    found.append({"role": ROLES.get(child.CurrentControlType, "element"),
                                  "name": " ".join(child.CurrentName.split()),
                                  "password": bool(child.CurrentIsPassword)})  # fmt: skip
                if holds or not sized:
                    add(child)
                child = walker.GetNextSiblingElement(child)

        add(self.uia.ElementFromHandle(wt.HWND(hwnd)))
        return found if left > 0 else None

    def focused_field(self, hwnd: int) -> dict[str, Any] | None:
        """Where keys go in this window: None when the focus is not in it (unknown); else the element with the focus,
        of any kind - whether it is a field that takes text (not a password), a password field, its role, its name
        and its text (value None: it does not say)."""
        U = self.U
        focused = self.uia.GetFocusedElement()
        window = self.uia.ElementFromHandle(wt.HWND(hwnd))
        if not focused or focused.CurrentProcessId != window.CurrentProcessId:
            return None
        role = ROLES.get(focused.CurrentControlType, "element")
        name = " ".join(focused.CurrentName.split())
        value = None
        found = None if focused.CurrentIsPassword else focused.GetCurrentPattern(U.UIA_ValuePatternId)
        if found:
            pattern = found.QueryInterface(U.IUIAutomationValuePattern)
            value = None if pattern.CurrentIsReadOnly else pattern.CurrentValue
        password = bool(focused.CurrentIsPassword)
        text = not password and (role in ("edit", "document") or value is not None)
        return {"text": text, "role": role, "name": name, "value": value, "password": password}

    def keeps(self, item: dict[str, Any]) -> bool:
        """Whether a text stands in the element that `type` adds to at the caret, never writes over (M5.4и): a text of
        many lines, not an empty one. UI Automation has no word for «many lines»: a document is one, Windows' own edit
        field says it by its style (ES_MULTILINE), any field shows it once a line break stands in it. A field Qt or
        WPF draws, with one line in it, is not told from a field of one line. A text that does not tell what stands in
        it counts as one with something in it."""
        U, element = self.U, item["element"]
        found = element.GetCurrentPattern(U.UIA_ValuePatternId)
        value = found.QueryInterface(U.IUIAutomationValuePattern).CurrentValue if found else None
        many = element.CurrentControlType == DOCUMENT or bool(LINE_BREAK.search(str(value or "")))
        hwnd = element.CurrentNativeWindowHandle  # 0: drawn by its program, no window of Windows' own
        if not many and hwnd and ROLES.get(element.CurrentControlType) == "edit":
            many = bool(user32.GetWindowLongW(wt.HWND(hwnd), GWL_STYLE) & ES_MULTILINE)
        if not many or value:
            return many
        found = element.GetCurrentPattern(U.UIA_TextPatternId)  # a document's value may be empty, its text not
        if not found:
            return value is None
        text = found.QueryInterface(U.IUIAutomationTextPattern).DocumentRange.GetText(1000)
        return bool(str(text or "").strip("\r\n"))

    def act(self, item: dict[str, Any], action: str, text: str = "", direction: str = "", amount: int = 1) -> str:
        """An element's own pattern: no mouse and no keys. '' when it has none for this action."""
        U, element = self.U, item["element"]

        def pattern(pid: int, iface: Any) -> Any:
            found = element.GetCurrentPattern(pid)
            return found.QueryInterface(iface) if found else None

        if action == "click":
            for pid, iface, call in (
                (U.UIA_InvokePatternId, U.IUIAutomationInvokePattern, lambda p: p.Invoke()),
                (U.UIA_TogglePatternId, U.IUIAutomationTogglePattern, lambda p: p.Toggle()),
                (U.UIA_SelectionItemPatternId, U.IUIAutomationSelectionItemPattern, lambda p: p.Select()),
                (U.UIA_ExpandCollapsePatternId, U.IUIAutomationExpandCollapsePattern, lambda p: p.Expand()),
                (U.UIA_LegacyIAccessiblePatternId, U.IUIAutomationLegacyIAccessiblePattern,
                 lambda p: p.DoDefaultAction()),
            ):  # fmt: skip
                found = pattern(pid, iface)
                if found is not None:
                    call(found)
                    return "clicked"
            return ""
        if action == "type":
            found = pattern(U.UIA_ValuePatternId, U.IUIAutomationValuePattern)
            if found is None or found.CurrentIsReadOnly:
                return ""
            if self.keeps(item):  # SetValue would wipe what stands there: the keyboard
                return ""
            with contextlib.suppress(Exception):  # the focus there too: Enter after typing goes to this field
                element.SetFocus()
            found.SetValue(text)
            # a field may take SetValue and keep nothing (Telegram's message field, 33.3): then real keys
            return "typed" if " ".join(text.split()) in " ".join(str(found.CurrentValue or "").split()) else ""
        if action == "toggle":
            found = pattern(U.UIA_TogglePatternId, U.IUIAutomationTogglePattern)
            if found is None:
                return ""
            found.Toggle()
            return "toggled: " + ("on" if found.CurrentToggleState == 1 else "off")
        if action == "select":
            found = pattern(U.UIA_SelectionItemPatternId, U.IUIAutomationSelectionItemPattern)
            if found is None:
                return ""
            found.Select()
            return "selected"
        if action in ("expand", "collapse"):
            found = pattern(U.UIA_ExpandCollapsePatternId, U.IUIAutomationExpandCollapsePattern)
            if found is None:
                return ""
            found.Expand() if action == "expand" else found.Collapse()
            return "expanded" if action == "expand" else "collapsed"  # not «collapseed» (M5.4)
        if action == "scroll":
            found = pattern(U.UIA_ScrollPatternId, U.IUIAutomationScrollPattern)
            if found is None:
                return ""
            step = {"up": 1, "down": 4, "left": 1, "right": 4}[direction or "down"]  # small decrement / increment
            for _ in range(max(1, min(amount, 20))):
                if direction in ("left", "right"):
                    found.Scroll(step, 2)  # ScrollAmount_NoAmount vertically
                else:
                    found.Scroll(2, step)
            return "scrolled"
        return ""

    def focused_is_password(self) -> bool:
        focused = self.uia.GetFocusedElement()
        return bool(focused and focused.CurrentIsPassword)

    def focus_into(self, item: dict[str, Any]) -> bool:
        """The focus put into the element: True when it is there now - keys typed next go into it."""
        element = item["element"]
        with contextlib.suppress(Exception):
            element.SetFocus()
        focused = self.uia.GetFocusedElement()
        return bool(focused) and bool(self.uia.CompareElements(focused, element))


def tree_text(window: dict[str, Any], items: list[dict[str, Any]], hidden: int = 0,
              part: dict[str, Any] | None = None, find: str = "") -> str:  # fmt: skip
    """The look as the model reads it: one numbered line per element; what was cut or is out of sight, and how to
    see it. `find`: only the elements whose name or text fits it (`name_fits`), with their numbers in the whole
    look - and what to do when none does."""
    head = f"Window {window['id']} «{window['title']}» - {window['program']}"
    if part is not None:
        head += f", inside {part['role']} «{part['name'][:NAME_CHARS]}»"
    shown = list(enumerate(items, 1))
    if find:
        shown = [(n, i) for n, i in shown if name_fits(find, i["name"]) or name_fits(find, str(i["value"] or ""))]
        head += f"; {len(shown)} of {len(items)} elements fit «{find}»"
        if not shown:
            return (
                head + ". Not in sight: scroll the list, or type the name into the program's own search field "
                "and look with find again; nothing - one word of the name at a time. Do not make up a @username."
            )
    else:
        head += f"; {len(items)} elements"
    if len(items) >= MAX_NODES:
        head += f" (the first {MAX_NODES}: for the rest look inside a part - screen_look with part=[n])"
    if hidden:
        head += f"; {hidden} more out of sight (scrolled away or outside the window) - scroll to see them"
    lines = [head + ":"]
    for n, item in shown:
        line = f"{'  ' * min(item['depth'], 8) if not find else ''}[{n}] {item['role']}"
        if item["name"]:
            line += f' "{item["name"][:NAME_CHARS]}"'
        if item["password"]:
            line += " (password field: the user's, not yours)"
        elif item["value"] not in (None, "") and item["value"] != item["name"]:
            line += f' value="{" ".join(str(item["value"]).split())[:VALUE_CHARS]}"'
        if item["toggled"] is not None:
            line += " [on]" if item["toggled"] else " [off]"
        if not item["enabled"]:
            line += " (disabled)"
        if item.get("focus"):
            line += " (focus)"
        x, y, w, h = item["place"]
        lines.append(f"{line} at {x},{y} {w}x{h}")
    return "\n".join(lines)


# ---------------------------------------------------------------- the journal


def record(conn: sqlite3.Connection, run_id: str, window: dict[str, Any], action: dict[str, Any], result: str,
           shot: str) -> int:  # fmt: skip
    cur = conn.execute(
        "INSERT INTO computer_actions (conversation_id, window_title, program, action, result, snapshot)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (run_id, window["title"], window["program"], json.dumps(action, ensure_ascii=False), result, shot),
    )
    return int(cur.lastrowid)


def journal(conn: sqlite3.Connection, run_id: str) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM computer_actions WHERE conversation_id = ? ORDER BY id", (run_id,)).fetchall()
    return [{**dict(r), "action": json.loads(r["action"])} for r in rows]


# ---------------------------------------------------------------- the agent's eyes and hands


Ask = Callable[[str, dict[str, Any], bool], Awaitable[str | None]]  # (tool, shown, cover) -> None or why not
See = Callable[[str, bytes, str], Awaitable[str]]  # (run_id, png, question) -> the vision model's answer


def vision_eyes(db: Database, gateway: Any) -> See:
    """The role «vision» (D39, Q20): a local model with vision answers a question about a snapshot. A cloud one
    never sees the screen here."""

    async def see(_run_id: str, picture: bytes, question: str) -> str:
        def pick(conn):
            roles = model_settings.current(conn, model_settings.ALL)[1].get("roles") or {}
            return store.get_model(conn, roles["vision"]) if roles.get("vision") else None

        model = await db.acall(pick)
        if model is None or not model["enabled"]:
            return "(no model with vision is set: the user picks one for the role «vision» in the models' settings)"
        if model["locality"] != "local":
            return "(the model for «vision» is a cloud one: the screen is shown to a local model only)"
        if not (model.get("capabilities") or {}).get("vision"):
            return f"({model['name']} does not take pictures: the role «vision» needs one that does)"
        provider, ref = gateway.resolve(model["id"])
        image = "data:image/png;base64," + base64.b64encode(picture).decode("ascii")
        prompt = [{"role": "user", "content": [
            {"type": "text", "text": f"This is a snapshot of a program's window. {question}\n"
                                     "Answer briefly, only from what you see."},
            {"type": "image_url", "image_url": {"url": image}}]}]  # fmt: skip
        said: list[str] = []
        async for event in provider.stream_chat(ref, prompt, "low", asyncio.Event()):
            if event.kind == "content":
                said.append(event.text)
        return "".join(said).strip() or "(the vision model said nothing)"

    return see


class Computer:
    """The autonomous agent's hands and eyes on the desktop: one run at a time, the person first."""

    def __init__(self, db: Database, bus: EventBus, folder: Path, *, see: See | None = None,
                 watch_person: bool = True, still_running: Callable[[str], bool] | None = None,
                 watched: Callable[[], bool] | None = None):  # fmt: skip
        self._db = db
        self._bus = bus
        self._folder = folder
        self._see = see
        self._watch = watch_person
        self._running = still_running or (lambda _run: True)
        self._watched = watched or (lambda: True)  # the window is open: the person sees the frame, has «stop»
        dpi_aware()
        self._uia: Uia | None = None
        self._holder: str | None = None  # the run controlling the computer now
        self._looks: dict[tuple[str, int], list[dict[str, Any]]] = {}  # (run, window) -> its last look's elements
        self._ours_at = 0.0  # when our own last real input was sent (time.monotonic)
        # (run, window) -> the text the agent typed there, not sent yet: Enter sends it, though a field may not tell
        # its text (Telegram's, 33.3); kept in memory only, as the journal keeps no typed text
        self._typed: dict[tuple[str, int], str] = {}

    def _uia_now(self) -> Uia:
        if self._uia is None:
            self._uia = Uia()
        return self._uia

    def close(self) -> None:
        if self._uia is not None:
            self._uia.close()

    async def release(self, run_id: str) -> None:
        """The run ended (or was stopped): its hold and its looks go."""
        self._looks = {k: v for k, v in self._looks.items() if k[0] != run_id}
        self._typed = {k: v for k, v in self._typed.items() if k[0] != run_id}
        if self._holder == run_id:
            self._holder = None
            await self._bus.publish("computer.released", {"run_id": run_id}, persist=False)

    # --- what the agent may see ---

    async def windows(self, run_id: str = "") -> list[dict[str, Any]]:
        """The windows of the programs the run may control, each with its program's name: allowed ones - in
        «Полный» (D56) any the user did not deny."""
        found = await asyncio.to_thread(top_windows)

        found = await asyncio.to_thread(lambda: [w for w in found if not is_localchat(w["pid"])])

        def allowed(conn) -> list[dict[str, Any]]:
            undecided = full_task(conn, run_id)
            out = []
            for w in found:
                program = programs.allowed_program(conn, exe=w["exe"], aumid=w["aumid"], undecided=undecided)
                if program is not None:
                    out.append({**w, "program": program["name"], "program_id": program["id"]})
            return out

        return await self._db.acall(allowed)

    async def window(self, hwnd: Any, run_id: str = "") -> dict[str, Any]:
        try:
            hwnd = int(hwnd)
        except (TypeError, ValueError) as exc:
            raise ScreenError("window: the id from screen_windows") from exc
        found = next((w for w in await self.windows(run_id) if w["id"] == hwnd), None)
        if found is None:
            raise ScreenError(f"no window {hwnd} of a program you may control is open now: see screen_windows")
        return found

    # --- the tools ---

    async def handle(
        self, run_id: str, call: dict[str, Any], cancel: asyncio.Event, ask: Ask, *, cloud: bool = False
    ) -> tuple[str, bool]:
        """`cloud`: the model answering is a cloud one - it reads other programs' windows only in a task where the
        user let it (Q20, D46, 22.3); acting on them goes by the same rules as for any model."""
        args = call["input"] if isinstance(call["input"], dict) else {}
        if cloud and call["name"] in READING and not await self._db.acall(lambda conn: screen_cloud(conn, run_id)):
            return ("not done: you are a cloud model, and the user did not let the cloud see other programs' windows "
                    "in this task; a local model can look"), True  # fmt: skip  # i18n: keep
        try:
            match call["name"]:
                case "screen_windows":  # what another program shows may hold a key or a password (D10, D46)
                    full = await self._db.acall(lambda conn: full_task(conn, run_id))
                    return clean(self._list(await self.windows(run_id), full)), False
                case "screen_look":
                    return clean(await self._look(run_id, args)), False
                case "screen_act":
                    return await self._act(run_id, args, cancel, ask), False
                case "open_program":
                    return await self._open(run_id, args, ask), False
        except ScreenError as exc:
            return str(exc), True
        except OSError as exc:
            return f"not done: {exc}", True
        except Exception as exc:  # a COM error: the element went away, the window closed
            log.warning("computer %s: %s", call["name"], exc)
            return f"not done: the window changed or closed ({type(exc).__name__}); look again", True
        return f"unknown tool {call['name']}", True

    def _list(self, found: list[dict[str, Any]], full: bool = False) -> str:
        if not found and full:
            return ("No window of a program you may control is open. open_program starts any program of this "
                    "computer the user did not deny.")  # fmt: skip
        if not found:
            return ("No window of a program you may control is open. open_program starts a program of this computer "
                    "by its name; one the user has not allowed yet, the hub asks them about first.")  # fmt: skip
        lines = [f"- {w['id']}: «{w['title']}» - {w['program']}" + (" (minimized)" if w["minimized"] else "")
                 for w in found]  # fmt: skip
        return "Windows you may control (id: title - program):\n" + "\n".join(lines)

    async def _look(self, run_id: str, args: dict[str, Any]) -> str:
        window = await self.window(args.get("window"), run_id)
        part = self._item(run_id, window, {"element": args.get("part")})
        uia = self._uia_now()
        items, hidden = await uia.run(uia.elements, window["id"], part)
        self._looks[(run_id, window["id"])] = items
        text = tree_text(window, items, hidden, part, " ".join(str(args.get("find") or "").split()))
        question = " ".join(str(args.get("question") or "").split())
        if question:
            if self._see is None:
                return text + "\n\n(no model with vision is set: the user picks one for the role «vision»)"
            picture = await asyncio.to_thread(snapshot, window["id"])
            answer = await self._see(run_id, picture, question)
            text += f"\n\nThe vision model, on a snapshot of the window, to «{question}»:\n{answer}"
        return text

    async def _check_person(self, run_id: str) -> None:
        """The person's own input just now: the agent waits (D41)."""
        if not self._watch:
            return
        idle = await asyncio.to_thread(last_input_ms)
        ours_ago = time.monotonic() - self._ours_at
        if idle / 1000 < HUMAN_QUIET_S and idle / 1000 < ours_ago - 0.5:
            await self._bus.publish("computer.paused", {"run_id": run_id, "why": "person"})
            raise ScreenError("not done: the user is using the computer right now. Wait (screen_act wait) and try "
                              "again; do not fight for the mouse.")  # fmt: skip

    async def _hold(self, run_id: str) -> None:
        if not self._watched():
            raise ScreenError("not done: the AFO window is not open - only there the user sees the frame and "
                              "has «stop» (D41). Ask the user to open it.")  # fmt: skip
        if self._holder and self._holder != run_id and self._running(self._holder):
            raise ScreenError("not done: another task controls the computer now; one at a time (D41)")
        self._holder = run_id

    async def _allow(self, run_id: str, window: dict[str, Any], args: dict[str, Any], item: dict | None,
                     ask: Ask) -> dict[str, Any] | None:  # fmt: skip
        """Never: password fields, payments, terms. Sending: asked every time. The rest: asked once per program.
        A click at a point and Enter or Space are judged by what they will hit, as a click on that element is: the
        elements under the point, the element with the focus (a click at «Отправить» or Enter on «Оплатить» used to
        pass as any action in the program). What they will hit is not known - asked every time. Returns the element
        the click or the key was judged to press (None: none known, or the action presses nothing)."""
        action = args.get("action")
        text = str(args.get("text") or "")
        keys = str(args.get("keys") or "") if action == "keys" else ""
        typed = self._typed.get((run_id, window["id"]))
        judged = item  # the element the rules look at
        pressed = item if action == "click" else None  # the element the action presses: its name may say "send"
        unseen = ""  # what the action will hit is not known: said on the card
        sends, element = False, None
        if action == "click" and item is None:
            x, y = point(args)
            uia = self._uia_now()
            judged = pressed = pressed_at(await uia.run(uia.at_point, window["id"], x, y))
            if pressed is None:
                unseen = tr("точка {x}, {y} — что под ней, не видно", x=x, y=y)
        elif keys and (key := enter_or_space(keys)):
            # Enter in a field with text sends it (a chat, a form), as the send button would: asked the same; Enter
            # or Space on a button, a link, a row presses it. The window first comes in front - its own focus is
            # where the key will go; unknown is asked too.
            await asyncio.to_thread(bring_to_front, window["id"])
            uia = self._uia_now()
            judged = field = await uia.run(uia.focused_field, window["id"])
            if field is None:
                unseen = (tr("окно не впереди — куда уйдёт Enter, не видно") if key == "enter"
                          else tr("окно не впереди — куда уйдёт пробел, не видно"))  # fmt: skip
            elif not field["text"]:
                pressed = field
            elif enter_only(keys) and not SEARCHES.search(field["name"]) and (
                    field["value"] != "" or typed is not None):  # fmt: skip
                sends, element = True, field["name"] or tr("поле ввода")
                text = str(field["value"] or typed or "")
        name = (judged or {}).get("name", "")
        if judged is not None and judged.get("password"):
            raise ScreenError("not done: a password field is the user's (D41) - ask the user to fill it in")
        if action == "type" and item is None and await self._focused_password():
            raise ScreenError("not done: the focus is in a password field - the user's (D41)")
        if FORBIDDEN.search(name) or (action == "type" and FORBIDDEN.search(str(args.get("text") or ""))):
            raise ScreenError("not done: passwords, card or bank details, payments, purchases and accepting terms "
                              "are the user's to do (D41) - ask the user")  # fmt: skip
        sends = sends or bool(unseen) or (pressed is not None and bool(SENDS.search(pressed["name"])))
        if element is None:  # a key in a field that is not sent says no element, as before
            element = unseen or (name if item is not None or pressed is not None else "")
        shown = {"program": window["program"], "window": window["title"], "action": action, "element": element,
                 "text": text[:300], "keys": args.get("keys") or ""}  # fmt: skip
        why = await ask("screen_send" if sends else "screen_act", shown, not sends)
        if why is not None:
            raise ScreenError(why)
        return pressed

    async def _focused_password(self) -> bool:
        uia = self._uia_now()
        return bool(await uia.run(uia.focused_is_password))

    def _item(self, run_id: str, window: dict[str, Any], args: dict[str, Any]) -> dict[str, Any] | None:
        if args.get("element") in (None, ""):
            return None
        items = self._looks.get((run_id, window["id"]))
        if not items:
            raise ScreenError("look at the window first (screen_look): the numbers come from it")
        # (A2) from 1: «0» or a negative number took an element from the end of the list
        return items[number(args, "element", None, 1, len(items), ScreenError, clamp=False) - 1]

    async def _act(self, run_id: str, args: dict[str, Any], cancel: asyncio.Event, ask: Ask) -> str:
        action = str(args.get("action") or "")
        if action == "wait":
            seconds = number(args, "seconds", 1.0, 0.0, WAIT_MAX_S, ScreenError, whole=False)  # (A2) in words
            with_cancel = asyncio.ensure_future(cancel.wait())
            await asyncio.wait({with_cancel}, timeout=seconds)
            with_cancel.cancel()
            return f"waited {seconds:g} s"
        window = await self.window(args.get("window"), run_id)
        item = self._item(run_id, window, args)
        if (
            action in ("click", "toggle", "select", "expand", "collapse", "scroll")
            and item is None
            and not (action == "click" and args.get("x") is not None and args.get("y") is not None)
        ):
            raise ScreenError(f"{action}: which element ([n] from screen_look)")
        if action not in ("click", "type", "toggle", "select", "expand", "collapse", "scroll", "keys", "focus"):
            raise ScreenError(f"unknown action {action!r}")
        if action == "keys":
            parse_keys(str(args.get("keys") or ""))  # a combination that leaves the program: refused before anything
        if (amount := number(args, "amount", None, 1, 20, ScreenError)) is not None:  # (A2) before the card, not after
            args = {**args, "amount": amount}
        await self._hold(run_id)
        await self._check_person(run_id)
        pressed = await self._allow(run_id, window, args, item, ask)
        rect = await asyncio.to_thread(visible_rect, window["id"])
        await self._bus.publish("computer.control", {"run_id": run_id, "window": {
            "id": window["id"], "title": window["title"], "rect": list(rect)}, "program": window["program"],
            "action": action}, persist=False)  # fmt: skip
        result = await self._do(run_id, window, action, args, item, pressed)
        key = (run_id, window["id"])
        if action == "type" and args.get("text"):
            self._typed[key] = str(args["text"])
        elif (action == "keys" and enter_only(str(args.get("keys") or ""))) or (
                pressed is not None and SENDS.search(pressed["name"])):  # fmt: skip
            self._typed.pop(key, None)
        await self._journal(run_id, window, args, item if item is not None else pressed, result)
        return f"{result}. Look again to see the window now."

    async def _spot(self, run_id: str, window: dict[str, Any], x: int, y: int) -> tuple[int, int]:
        """The screen point of x, y of the window for a real click, by where the window stands now. Its place read
        when the action began is minutes old once the approval card has waited for the person, and the click went
        to whatever stood there by then (the audit of internal errors, ВО67). A window moved meanwhile is followed;
        one resized, or with a window of another program or of AFO itself over the point, is refused."""
        wx, wy, ww, wh = await asyncio.to_thread(window_rect, window["id"])
        if (ww, wh) != tuple(window["rect"][2:]):
            raise ScreenError(MOVED)
        if not (0 <= x < ww and 0 <= y < wh):
            raise ScreenError(f"{x},{y} is outside the window ({ww}x{wh})")
        over = await asyncio.to_thread(window_under, wx + x, wy + y)
        if over is None or (over["id"] != window["id"] and not await self._same_program(run_id, window, over)):
            raise ScreenError(MOVED)
        return wx + x, wy + y

    async def _same_program(self, run_id: str, window: dict[str, Any], over: dict[str, Any]) -> bool:
        """Another window under the point is the same allowed program's own - a menu, a list that dropped down, a
        dialog - and not AFO's (its cards and its «stop» are the person's to press)."""
        if over["ours"]:
            return False

        def find(conn) -> dict[str, Any] | None:
            return programs.allowed_program(conn, exe=over["exe"], aumid=over["aumid"],
                                            undecided=full_task(conn, run_id))  # fmt: skip

        program = await self._db.acall(find)
        return program is not None and program["id"] == window.get("program_id")

    async def _do(self, run_id: str, window: dict[str, Any], action: str, args: dict[str, Any], item: dict | None,
                  pressed: dict | None = None) -> str:  # fmt: skip
        """The action itself. `pressed`: what a click at a point was judged to press (`_allow`)."""
        uia = self._uia_now()
        adds = action == "type" and item is not None and await uia.run(uia.keeps, item)  # at its caret (M5.4и)
        if adds and not args.get("text"):  # into a field of one line it empties it
            raise ScreenError(f"not done: [{args['element']}] «{item['name']}» is a text of many lines - `type` adds "
                              f"to it at the caret, and there is no text to add. To empty it: click it, keys "
                              f"{SELECT_ALL}, keys delete")  # fmt: skip
        stays = f"; the rest of its text stays (to replace it all: keys {SELECT_ALL} first)"
        if item is not None and action != "keys":
            done = await uia.run(uia.act, item, action, str(args.get("text") or ""), str(args.get("direction") or ""),
                                 int(args.get("amount") or 1))  # fmt: skip
            if done:
                return f"{done} [{args['element']}] «{item['name']}»" + (stays if done == AT_CARET else "")
            if action not in ("click", "type", "scroll"):
                raise ScreenError(f"{action}: element [{args['element']}] cannot do that")
        # real input: only into this window, in front
        if not await asyncio.to_thread(bring_to_front, window["id"]):
            system = "the Mac" if sys.platform == "darwin" else "Windows"
            raise ScreenError(f"not done: {system} did not let the window come in front; ask the user to click it")
        self._ours_at = time.monotonic()
        if action == "focus":
            return "the window is in front"
        if action == "keys":
            codes = parse_keys(str(args.get("keys") or ""))
            await asyncio.to_thread(press, codes)
            return f"pressed {args.get('keys')}"
        if action == "type":
            text = str(args.get("text") or "")
            if item is not None and not await uia.run(uia.focus_into, item):
                raise ScreenError(f"not done: [{args['element']}] «{item['name']}» did not take the text, and the "
                                  "focus did not go into it - click it, then type without `element`")  # fmt: skip
            if await self._focused_password():
                raise ScreenError("not done: the focus is in a password field - the user's (D41)")
            if item is None:
                await self._keyboard(text)
                return "typed where the focus is"
            if adds:  # a text of many lines: at its caret, what stands there is not touched (M5.4и)
                await self._keyboard(text)
                return f"{AT_CARET} [{args['element']}] «{item['name']}» with the keyboard{stays}"
            # the element did not take the text the quick way (Telegram's message field, 33.3): the keyboard, all of
            # the field selected first - the text replaces what is there, as `type` says
            await asyncio.to_thread(press, parse_keys(SELECT_ALL))
            await self._keyboard(text)
            return f"typed into [{args['element']}] «{item['name']}» with the keyboard (the quick way kept nothing)"
        _wx, _wy, ww, wh = window["rect"]
        if item is not None:  # the middle of what is in sight of it: a long list reaches far beyond the window
            px, py, pw, ph = item["place"]
            seen = overlap((px, py, px + pw, py + ph), (0, 0, ww, wh)) or (px, py, px + pw, py + ph)
            x, y = (seen[0] + seen[2]) // 2, (seen[1] + seen[3]) // 2
        else:
            x, y = point(args)
            # the person was asked about what was under the point then: the same must be under it now
            if pressed_at(await uia.run(uia.at_point, window["id"], x, y)) != pressed:
                raise ScreenError(MOVED)
        sx, sy = await self._spot(run_id, window, x, y)  # where the window stands now, not before the card
        if action == "scroll":
            await asyncio.to_thread(click_at, sx, sy)
            steps = max(1, min(int(args.get("amount") or 3), 20))
            sign = 1 if (args.get("direction") or "down") in ("up", "left") else -1
            await asyncio.to_thread(wheel, sign * steps, args.get("direction") in ("left", "right"))
            return f"scrolled {args.get('direction') or 'down'}"
        await asyncio.to_thread(click_at, sx, sy)
        return f"clicked at {x},{y}"

    async def _keyboard(self, text: str) -> None:
        """Text typed where the focus is. A line break goes as Shift+Enter: typed as a character, a chat takes it for
        Enter - what stood before it was sent, and the person is asked of every sending (D41; Qt's field, M5.4и)."""
        for n, line in enumerate(LINE_BREAK.split(text)):
            if n:
                await asyncio.to_thread(press, parse_keys(NEW_LINE))
            if line:
                await asyncio.to_thread(type_text, line)

    async def _journal(self, run_id: str, window: dict[str, Any], args: dict[str, Any], item: dict | None,
                       result: str) -> None:  # fmt: skip
        """The action, and a snapshot of the window after it (D41)."""
        shot = ""
        try:
            await asyncio.sleep(0.3)  # the window draws what changed
            picture = await asyncio.to_thread(snapshot, window["id"])
            folder = self._folder / re.sub(r"[^A-Za-z0-9_-]", "_", run_id)
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{len(list(folder.iterdir())) + 1}.png"
            path.write_bytes(picture)
            shot = str(path)
        except (OSError, ScreenError) as exc:
            log.info("no snapshot after the action: %s", exc)
        action = {k: v for k, v in args.items() if k != "text"} | ({"text": "…"} if args.get("text") else {})
        if item is not None:
            action["element_name"] = item["name"]
        await self._db.acall(lambda conn: record(conn, run_id, window, action, result, shot))

    async def _open(self, run_id: str, args: dict[str, Any], ask: Ask) -> str:
        wanted = " ".join(str(args.get("program") or "").split()).casefold()
        if not wanted:
            raise ScreenError("open_program: the program's name")

        def find(conn):
            rows = [p for p in programs.list_programs(conn) if not p["removed"] or p["kind"] == "manual"]
            return program_named(rows, wanted), full_task(conn, run_id)

        program, full = await self._db.acall(find)
        if program is None:
            raise ScreenError(f"no program «{args.get('program')}» on this computer: the user may add it by hand "
                              "(Settings → Programs for the agent)")  # fmt: skip
        if programs.system_part(program["exe"]):  # added by hand, or seen, before M5.4
            raise ScreenError(f"not done: «{program['name']}» is a part of macOS itself, not a program for the agent "
                              "(M5.4) - do the task without it")  # fmt: skip
        if program["decision"] == "deny":
            raise ScreenError(f"not done: «{program['name']}»: the user denied it to the agent (D43) - do the task "
                              "without it")  # fmt: skip
        link = str(args.get("link") or "").strip()
        if link:
            check_link(link, program, await asyncio.to_thread(link_handler, link.split(":", 1)[0]))
        await self._hold(run_id)
        # the hub asks the user itself, once (33.2, D56); a Mac's settings and passwords - in «Полный» too (M5.4)
        if program["decision"] != "allow" and (not full or programs.guarded(program["exe"], program["aumid"])):
            why = await ask(ALLOW_PROGRAM, {"program": program["name"]}, False)
            if why is not None:
                raise ScreenError(why)
            now = utc_now()
            await self._db.acall(lambda conn: programs.decide(conn, program["id"], "allow", "app", now))
            await self._bus.publish("program.decided", {"id": program["id"], "name": program["name"],
                                                        "decision": "allow"})  # fmt: skip
        why = await ask("screen_act", {"program": program["name"], "window": "", "action": "open", "element": "",
                                       "text": link, "keys": ""}, True)  # fmt: skip
        if why is not None:
            raise ScreenError(why)
        if link:
            await asyncio.to_thread(start_file, link)
            window = {"title": "", "program": program["name"]}
            await self._db.acall(lambda conn: record(conn, run_id, window, {"action": "open", "link": link}, "opened",
                                                     ""))  # fmt: skip
            return f"«{program['name']}» opens {link}; look at its window in a moment - see screen_windows"
        if program.get("exe"):
            await asyncio.to_thread(start_file, program["exe"])
        elif program.get("link"):  # a Steam game (25.2): Steam starts it
            await asyncio.to_thread(start_file, program["link"])
        elif program.get("aumid"):
            await asyncio.to_thread(subprocess.Popen, ["explorer.exe", f"shell:AppsFolder\\{program['aumid']}"])
        else:
            raise ScreenError(f"«{program['name']}» has no file to start")
        window = {"title": "", "program": program["name"]}
        await self._db.acall(lambda conn: record(conn, run_id, window, {"action": "open"}, "started", ""))
        return f"started «{program['name']}»; its window shows in a moment - see screen_windows"


# a Mac's side of the layer (the macOS plan, M5): the same names, the rules above as they are
if sys.platform == "darwin":
    from .computer_mac import (
        BLOCKED_COMBOS,
        BLOCKED_KEYS,
        KEY_NAMES,
        SELECT_ALL,
        VK,
        Uia,
        _send,
        bring_to_front,
        click_at,
        dpi_aware,
        enter_only,
        enter_or_space,
        foreground,
        key_names,
        last_input_ms,
        link_handler,
        parse_keys,
        press,
        snapshot,
        start_file,
        top_windows,
        type_text,
        visible_rect,
        wheel,
        window_rect,
        window_under,
    )
