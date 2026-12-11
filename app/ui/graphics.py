"""What draws the window (Design.md, «Чем рисует окно», Д6.2): chosen once a start, before the first window - Qt
keeps the choice for the process. The person's word is `ui/render` in app.ini: «auto» (the table), «cpu»,
«integrated», «card»; another takes a restart of the window (Д6.4).

The table, as the measurement on the user's PC left it (Д6.1, 2026-12-08):
- «auto»: the integrated graphics when the screens hang on it (a laptop, a computer without a card); else the
  processor. Drawn by the integrated graphics, a window whose screen hangs on the card goes to the card anyway - its
  drawing was 20 % busy while the chat scrolled, twice what the card drawing the window itself costs (9 %).
- «integrated», «card»: that adapter, Direct3D 11 (D3D12 took twice the memory and stood longer); none - the processor.
- Qt draws on DXGI's adapter 0 unless told its index: `QT_D3D_ADAPTER_INDEX`, found here in the same process - the
  list Qt reads. On the card that holds the monitors Qt's vblank thread never woke (one frame, then the window stood):
  `QT_D3D_NO_VBLANK_THREAD` - the swap chain keeps the beat.
- A video is decoded by the processor whatever draws (48.12).
- A Mac (Д8.3, the user's word «если это мак нового поколение то метал»): Apple Silicon's graphics is in its chip and
  shows the screens - to the table an integrated adapter -, drawn by Metal; its memory is the models' own anyway (one
  memory), so «Авто» takes it. A Mac has no card. An Intel Mac (no AFO is built for it) and a Mac whose Metal does not
  answer (a virtual one): the processor.

After a fall (Д6.3): a window drawn by graphics leaves a mark in the data folder as it is shown - its way and its
process -, and its first frame takes it away; a window shown that never drew keeps it, however its run ended (the
person quitting a blank window too). A mark found at the start of the one AFO: that window never drew - a crash, a
driver that would not - and that way is not tried again until the person chooses a way in «Настройки → Вид →
Отрисовка» (`ui/renderFell`); the processor draws, and the window says so once. The mark is written as the window is
shown, not at the start: AFO started in the tray and never opened (Windows' login, then its shutdown) has drawn
nothing and fallen from nothing. A second start (AFO already there) reads no mark: the living window's is its own.
A window that drew its first frame and then stood is not seen so.
"""

from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QSettings, Slot
from PySide6.QtQuick import QQuickWindow, QSGRendererInterface

log = logging.getLogger("app.ui.graphics")

SETTING = "ui/render"
WAYS = ("auto", "cpu", "integrated", "card")
CARD_MIB = 2048  # an adapter with this much memory of its own is a graphics card (hub/gpu_prefs: CARD_MIB)
MICROSOFT = 0x1414  # Windows' own renderer on the processor
APPLE = 0x106B  # a Mac's chip (Д8.3)
ADAPTER_ENV = "QT_D3D_ADAPTER_INDEX"
NO_VBLANK_ENV = "QT_D3D_NO_VBLANK_THREAD"
FELL_SETTING = "ui/renderFell"  # the way a start was drawn with and showed no window: not tried until chosen again
MARK = "graphics.trying"  # in the data folder: "<way> <pid>" of a start on graphics that has not drawn yet


@dataclass(frozen=True)
class Drawing:
    way: str  # what draws: "cpu", "integrated" or "card"
    index: int = -1  # the adapter's place in DXGI's list; -1 - the processor draws
    adapter: str = ""  # its name
    why: str = ""  # for the window's log
    fell: str = ""  # the way the last start was drawn with and never showed the window - found at this start
    reason: str = ""  # for the window's words: word, screens-integrated, screens-card, none, fell, elsewhere


def asked(settings: QSettings) -> str:
    """The person's word, one of WAYS; anything else is «auto»."""
    word = str(settings.value(SETTING, "auto")).strip().lower()
    return word if word in WAYS else "auto"


def decide(word: str, adapters: list[dict[str, Any]]) -> Drawing:
    """The table. `adapters` - DXGI's, in its order: name, vendor, dedicated_mib, software, outputs."""
    hardware = [(i, a) for i, a in enumerate(adapters) if not a.get("software") and a.get("vendor") != MICROSOFT]
    integrated = [(i, a) for i, a in hardware if a.get("dedicated_mib", 0) < CARD_MIB]
    cards = [(i, a) for i, a in hardware if a.get("dedicated_mib", 0) >= CARD_MIB]

    def first(group: list[tuple[int, dict[str, Any]]], way: str, why: str, reason: str) -> Drawing:
        i, a = min(group, key=lambda found: (not found[1].get("outputs"), found[0]))  # the one with the screens
        if a.get("metal") and reason == "screens-integrated":
            why, reason = "a Mac's chip: Metal", "chip"  # its memory is the models' own anyway (Д8.3)
        return Drawing(way, i, str(a.get("name", "")), why, reason=reason)

    if word == "cpu":
        return Drawing("cpu", why="the person's word", reason="word")
    if word in ("integrated", "card"):
        group = integrated if word == "integrated" else cards
        if group:
            return first(group, word, "the person's word", "word")
        return Drawing("cpu", why=f"asked for {word}, there is none", reason="none")
    showing = [(i, a) for i, a in hardware if a.get("outputs")]
    if showing and all(a.get("dedicated_mib", 0) < CARD_MIB for _i, a in showing):
        return first(showing, "integrated", "the screens hang on the integrated graphics", "screens-integrated")
    if showing:
        return Drawing("cpu", why="the screens hang on the graphics card", reason="screens-card")
    return Drawing("cpu", why="no graphics adapter shows the screens", reason="elsewhere")


def present(adapters: list[dict[str, Any]]) -> set[str]:
    """The ways this computer has: the processor always, the integrated graphics, a graphics card."""
    return {"cpu", *(decide(way, adapters).way for way in ("integrated", "card"))}


def found_adapters() -> list[dict[str, Any]]:
    """DXGI's adapters with their screens; a Mac's chip (`mac_adapters`); [] elsewhere or where DXGI does not
    answer."""
    if sys.platform == "darwin":
        return mac_adapters()
    if sys.platform != "win32":
        return []
    try:
        from hub import gpu_prefs

        return gpu_prefs.adapters()
    except (OSError, AttributeError, ValueError) as exc:
        log.info("no graphics adapters seen (%s): the processor draws", exc)
        return []


def mac_adapters() -> list[dict[str, Any]]:
    """Apple Silicon's graphics as Metal names it, an integrated adapter that shows the screens (Д8.3); [] on an
    Intel Mac or with no Metal device."""
    from common import mac_hardware

    device = mac_hardware.metal_device() if mac_hardware.here() else None
    if device is None:
        return []
    return [{"name": device["name"], "vendor": APPLE, "dedicated_mib": 0, "software": False, "outputs": 1,
             "metal": True}]  # fmt: skip


def choose(settings: QSettings, root: Path | None = None, adapters: list[dict[str, Any]] | None = None) -> Drawing:
    """The drawing of this start. `root` - the data folder, where a fallen start left its mark; `adapters` - DXGI's
    (read here when not given)."""
    fresh = ""
    if root is not None:
        mark = root / MARK
        try:
            left = mark.read_text(encoding="utf-8").split()
        except OSError:
            left = None
        if left is not None:  # the start before never drew its first frame
            fresh = left[0] if left and left[0] in ("integrated", "card") else "card"
            settings.setValue(FELL_SETTING, fresh)
            settings.sync()
            mark.unlink(missing_ok=True)
            log.warning("the last start, drawn by %s, never showed the window: the processor draws", fresh)
    if sys.platform not in ("win32", "darwin"):
        return Drawing("cpu", why="not Windows nor a Mac", reason="elsewhere")
    drawing = decide(asked(settings), found_adapters() if adapters is None else adapters)
    fell = str(settings.value(FELL_SETTING, "") or "")
    if drawing.way != "cpu" and drawing.way == fell:
        return Drawing("cpu", why=f"a start drawn by {fell} never showed the window; not tried until chosen again",
                       fell=fresh, reason="fell")  # fmt: skip
    return drawing


def chosen_again(settings: QSettings) -> None:
    """The person chose a way (Д6.4): a fallen one is tried again."""
    settings.remove(FELL_SETTING)


def use(drawing: Drawing) -> None:
    """Before the first Qt Quick window exists. The processor - Qt's software scene graph; an adapter - Direct3D 11
    on it, a Mac's chip - Metal (Д8.3). The "software" backend, once asked, stays even if another API is asked after
    it: asked once, here."""
    from .main import VIDEO_DECODING_ENV, use_software_rendering

    if drawing.way == "cpu" or drawing.index < 0:
        use_software_rendering()
    elif sys.platform == "darwin":
        QQuickWindow.setSceneGraphBackend("")
        QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Metal)
        os.environ.setdefault(VIDEO_DECODING_ENV, ",")  # decoded by the processor, as on Windows
    else:
        os.environ[ADAPTER_ENV] = str(drawing.index)
        os.environ.setdefault(NO_VBLANK_ENV, "1")
        QQuickWindow.setSceneGraphBackend("")
        QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Direct3D11)
        os.environ.setdefault(VIDEO_DECODING_ENV, ",")
    api = "Metal" if sys.platform == "darwin" else f"DXGI {drawing.index}"
    log.info("the window is drawn by %s%s: %s", drawing.way, f" ({drawing.adapter}, {api})"
             if drawing.index >= 0 else "", drawing.why)  # fmt: skip


def let_go(root: Path) -> None:
    """This process's mark taken away: its first frame is drawn. Only its own."""
    mark = root / MARK
    try:
        left = mark.read_text(encoding="utf-8").split()
    except OSError:
        return
    if left[1:] == [str(os.getpid())]:
        mark.unlink(missing_ok=True)


class FirstFrame(QObject):
    """The mark of a window drawn by graphics: written as it is shown (now, or from the tray later), taken away at its
    first frame. A QObject of the window's thread: on graphics the frame is swapped on Qt's render thread, and the
    mark is let go on this one."""

    def __init__(self, window: QQuickWindow, root: Path, way: str):
        super().__init__(window)
        self._window, self._root, self._way = window, root, way
        self.drawn = False
        self._hidden = not window.isVisible()  # waiting to be shown (from the tray)
        window.frameSwapped.connect(self.seen)
        if self._hidden:
            window.visibleChanged.connect(self._shown)
        else:
            self._mark()

    @Slot(bool)
    def _shown(self, visible: bool) -> None:
        if visible and not self.drawn:
            self._unhide()
            self._mark()

    def _unhide(self) -> None:
        if self._hidden:
            self._hidden = False
            self._window.visibleChanged.disconnect(self._shown)

    def _mark(self) -> None:
        try:
            (self._root / MARK).write_text(f"{self._way} {os.getpid()}", encoding="utf-8")
        except OSError as exc:
            log.info("no mark of the window on graphics (%s)", exc)

    @Slot()
    def seen(self) -> None:
        if self.drawn:
            return
        self.drawn = True
        self._window.frameSwapped.disconnect(self.seen)
        self._unhide()
        let_go(self._root)
