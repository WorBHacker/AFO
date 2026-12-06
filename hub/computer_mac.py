"""A Mac's side of computer control (the macOS plan, M5): under the same rules as Windows' (hub/computer.py - what the
agent may press, the person's question, «the person first», the journal), what sees and touches other programs'
windows on a Mac. hub/computer.py takes these names in place of its Windows ones on a Mac (sys.platform == "darwin"):
Windows' side does not change.

M5.1: a Mac's keys - its virtual key codes (kVK_*: a key's place, whatever the layout), Cmd as the program's own
modifier, what leaves the program; the person's last input (Quartz); the «Accessibility» permission AFO needs to see
and touch other programs (AXIsProcessTrusted - the Mac gives it to the program, AFO.app, in System Settings). The
windows, their elements, real input and snapshots answer in words what the Mac lacks: M5.2 gives them the Mac's own
(CGWindowList, AXUIElement, Quartz events, screencapture).
"""

from __future__ import annotations

import asyncio
import ctypes
import ctypes.util
import functools
from collections.abc import Callable
from typing import Any

NO_ACCESSIBILITY = ("not done: AFO has no «Accessibility» permission on this Mac - without it AFO may not see or touch "
                    "other programs' windows. Ask the user to turn AFO on in System Settings → Privacy & Security → "
                    "Accessibility, then try again")  # fmt: skip  # i18n: keep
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
    """Whether the Mac lets this program see and touch other programs (Privacy & Security → Accessibility); asked
    without the Mac's own question."""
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


def _lacking(*_args: Any, **_kwargs: Any) -> Any:
    """What the Mac's side cannot do yet: the permission first, in words."""
    raise _error(NOT_YET if trusted() else NO_ACCESSIBILITY)


top_windows = window_under = window_rect = visible_rect = bring_to_front = foreground = _lacking
click_at = type_text = press = wheel = snapshot = _send = _lacking


def link_handler(scheme: str) -> str:
    """The program a link scheme opens with: none known yet on a Mac (M5.2)."""
    return ""


class Uia:
    """A window's elements on a Mac (the Accessibility API, M5.2) - the same calls as Windows' UI Automation thread."""

    async def run(self, fn: Callable[..., Any], *args: Any) -> Any:
        return await asyncio.to_thread(fn, *args)

    elements = at_point = focused_field = act = focused_is_password = focus_into = staticmethod(_lacking)

    def close(self) -> None:
        pass
