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
- A video is decoded by the processor whatever draws (48.12). A Mac draws with the processor until Д8.3 (Metal, in
  the Mac branch).
"""

from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QSettings
from PySide6.QtQuick import QQuickWindow, QSGRendererInterface

log = logging.getLogger("app.ui.graphics")

SETTING = "ui/render"
WAYS = ("auto", "cpu", "integrated", "card")
CARD_MIB = 2048  # an adapter with this much memory of its own is a graphics card (hub/gpu_prefs: CARD_MIB)
MICROSOFT = 0x1414  # Windows' own renderer on the processor
ADAPTER_ENV = "QT_D3D_ADAPTER_INDEX"
NO_VBLANK_ENV = "QT_D3D_NO_VBLANK_THREAD"


@dataclass(frozen=True)
class Drawing:
    way: str  # what draws: "cpu", "integrated" or "card"
    index: int = -1  # the adapter's place in DXGI's list; -1 - the processor draws
    adapter: str = ""  # its name
    why: str = ""  # for the window's log


def asked(settings: QSettings) -> str:
    """The person's word, one of WAYS; anything else is «auto»."""
    word = str(settings.value(SETTING, "auto")).strip().lower()
    return word if word in WAYS else "auto"


def decide(word: str, adapters: list[dict[str, Any]]) -> Drawing:
    """The table. `adapters` - DXGI's, in its order: name, vendor, dedicated_mib, software, outputs."""
    hardware = [(i, a) for i, a in enumerate(adapters) if not a.get("software") and a.get("vendor") != MICROSOFT]
    integrated = [(i, a) for i, a in hardware if a.get("dedicated_mib", 0) < CARD_MIB]
    cards = [(i, a) for i, a in hardware if a.get("dedicated_mib", 0) >= CARD_MIB]

    def first(group: list[tuple[int, dict[str, Any]]], way: str, why: str) -> Drawing:
        i, a = min(group, key=lambda found: (not found[1].get("outputs"), found[0]))  # the one with the screens
        return Drawing(way, i, str(a.get("name", "")), why)

    if word == "cpu":
        return Drawing("cpu", why="the person's word")
    if word in ("integrated", "card"):
        group = integrated if word == "integrated" else cards
        if group:
            return first(group, word, "the person's word")
        return Drawing("cpu", why=f"asked for {word}, there is none")
    showing = [(i, a) for i, a in hardware if a.get("outputs")]
    if showing and all(a.get("dedicated_mib", 0) < CARD_MIB for _i, a in showing):
        return first(showing, "integrated", "the screens hang on the integrated graphics")
    if showing:
        return Drawing("cpu", why="the screens hang on the graphics card")
    return Drawing("cpu", why="no graphics adapter shows the screens")


def found_adapters() -> list[dict[str, Any]]:
    """DXGI's adapters with their screens; [] off Windows or where DXGI does not answer."""
    if sys.platform != "win32":
        return []
    try:
        from hub import gpu_prefs

        return gpu_prefs.adapters()
    except (OSError, AttributeError, ValueError) as exc:
        log.info("no graphics adapters seen (%s): the processor draws", exc)
        return []


def choose(settings: QSettings) -> Drawing:
    if sys.platform != "win32":
        return Drawing("cpu", why="Metal comes with Д8.3" if sys.platform == "darwin" else "not Windows")
    return decide(asked(settings), found_adapters())


def use(drawing: Drawing) -> None:
    """Before the first Qt Quick window exists. The processor - Qt's software scene graph; an adapter - Direct3D 11
    on it. The "software" backend, once asked, stays even if another API is asked after it: asked once, here."""
    from .main import VIDEO_DECODING_ENV, use_software_rendering

    if drawing.way == "cpu" or drawing.index < 0:
        use_software_rendering()
    else:
        os.environ[ADAPTER_ENV] = str(drawing.index)
        os.environ.setdefault(NO_VBLANK_ENV, "1")
        QQuickWindow.setSceneGraphBackend("")
        QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Direct3D11)
        os.environ.setdefault(VIDEO_DECODING_ENV, ",")
    log.info("the window is drawn by %s%s: %s", drawing.way, f" ({drawing.adapter}, DXGI {drawing.index})"
             if drawing.index >= 0 else "", drawing.why)  # fmt: skip
