"""Windows' own window behaviour for the frameless window: snapping to the screen's edges and corners, maximizing by
dragging to the top, Win+arrows, Snap Assist.

Windows does these only for a window with a sizing frame and a caption, and a frameless Qt window has neither. So the
window gets those styles back, and the frame they would draw is taken away again: on WM_NCCALCSIZE the whole window is
client area, and it looks as before - the title bar and the edges are still the window's own (QML). Maximized, the
client area is kept inside the screen: Windows places a maximized window's frame past the screen's edges.

With the desktop under the side panel (Design.md, Д15.1) WM_NCACTIVATE goes to Windows itself: Qt answers it for a
frameless window, Windows never hears the window is active, and draws an inactive window's flat grey for the glass.
And it goes there as an active window's every time: the glass stays live while the person works in another program.
A window shown behind another program's gets no WM_NCACTIVATE at all (Д15.15): Windows is told so here (`wake`).
"""

from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter
from PySide6.QtGui import QGuiApplication, QWindow

log = logging.getLogger("app.ui.snap")

WM_NCCALCSIZE = 0x0083
WM_NCACTIVATE = 0x0086
GWL_STYLE = -16
WS_THICKFRAME = 0x00040000
WS_CAPTION = 0x00C00000
WS_SYSMENU = 0x00080000
WS_MAXIMIZEBOX = 0x00010000
WS_MINIMIZEBOX = 0x00020000
SNAP_STYLES = WS_THICKFRAME | WS_CAPTION | WS_SYSMENU | WS_MAXIMIZEBOX | WS_MINIMIZEBOX
SWP_FRAME_ONLY = 0x0020 | 0x0001 | 0x0002 | 0x0004 | 0x0010  # FRAMECHANGED, NOSIZE, NOMOVE, NOZORDER, NOACTIVATE
SM_CXFRAME, SM_CYFRAME, SM_CXPADDEDBORDER = 32, 33, 92


class NCCALCSIZE_PARAMS(ctypes.Structure):
    _fields_ = [("rgrc", wintypes.RECT * 3), ("lppos", ctypes.c_void_p)]


def maximized_inset(rect: wintypes.RECT, frame_x: int, frame_y: int) -> None:
    """A maximized window's rectangle reaches past the screen by its frame on every side: bring it back in."""
    rect.left += frame_x
    rect.top += frame_y
    rect.right -= frame_x
    rect.bottom -= frame_y


class SnapFrame(QAbstractNativeEventFilter):
    """Answers WM_NCCALCSIZE for one window: all of it is client area (inset when maximized). `activation`: its
    WM_NCACTIVATE goes to Windows (DefWindowProc), not to Qt, and always as an active window's - Windows' glass under
    it stays live, in front and behind."""

    def __init__(self, hwnd: int, activation: bool = False):
        super().__init__()
        self.hwnd = hwnd
        self.activation = activation
        self.activations = 0  # how many went to Windows: the tests read it
        self.woken = 0  # how many times Windows was told the window is active with no message of its own
        self._user32 = ctypes.windll.user32
        self._user32.DefWindowProcW.restype = ctypes.c_ssize_t
        self._user32.DefWindowProcW.argtypes = [wintypes.HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM]

    def wake(self) -> None:
        """Windows is told the window is active though nothing made it so (Design.md, Д15.15; the user, 2026-12-11:
        «когда ты его запустил оно было не прозрачным я смотрел видео в это время и при закрытие этого видео стекло
        нашего ПО заработал»). A window shown behind another program's - the person watches a video as AFO starts,
        AFO comes up with Windows - is never made active: no WM_NCACTIVATE comes for the filter to answer,
        Windows holds it for a window behind, and its glass was a flat colour until the person first went to it."""
        if self.activation:
            self.woken += 1
            self._user32.DefWindowProcW(self.hwnd, WM_NCACTIVATE, 1, 0)

    def nativeEventFilter(self, event_type, message):
        if bytes(event_type) != b"windows_generic_MSG":
            return False, 0
        msg = wintypes.MSG.from_address(int(message))
        if (msg.hWnd or 0) != self.hwnd:
            return False, 0
        if msg.message == WM_NCACTIVATE and self.activation:
            # always as an active window's: Windows draws a flat grey for the glass of a window behind, and the panel
            # would stop showing the desktop each time the person works in another program. The window has no title
            # bar of Windows' own to look active by mistake. The answer 1 lets the change of the active window go on
            self.activations += 1
            self._user32.DefWindowProcW(self.hwnd, msg.message, 1, msg.lParam)
            return True, 1
        if msg.message != WM_NCCALCSIZE or not msg.wParam:
            return False, 0
        if self._user32.IsZoomed(self.hwnd):
            dpi = self._user32.GetDpiForWindow(self.hwnd)
            padded = self._user32.GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi)
            params = NCCALCSIZE_PARAMS.from_address(msg.lParam)
            maximized_inset(params.rgrc[0], self._user32.GetSystemMetricsForDpi(SM_CXFRAME, dpi) + padded,
                            self._user32.GetSystemMetricsForDpi(SM_CYFRAME, dpi) + padded)  # fmt: skip
        return True, 0  # no frame: the client area is the window


def install(app: QGuiApplication, window: QWindow, *, activation: bool = False) -> SnapFrame | None:
    """Gives the window Windows' snapping; None elsewhere or when the system refuses. `activation`: Windows' glass is
    under it (Д15.1) - Windows itself hears when it is active."""
    if sys.platform != "win32":
        return None
    try:
        user32 = ctypes.windll.user32
        user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        hwnd = int(window.winId())
        frame = SnapFrame(hwnd, activation)
        app.installNativeEventFilter(frame)  # first, so the frame never shows
        style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
        user32.SetWindowLongPtrW(hwnd, GWL_STYLE, style | SNAP_STYLES)
        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, SWP_FRAME_ONLY)  # the new styles take effect, frame recomputed
        return frame
    except (OSError, AttributeError) as exc:
        log.info("no Windows snapping for the window (%s)", exc)
        return None
