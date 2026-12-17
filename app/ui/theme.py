"""The theme for QML (D36): the current palette as a colour map, the mode, the fonts, the sizes and the moves.

"system" follows Windows and switches with it; "light" and "dark" are fixed and are also told to Qt, so the
window's native parts (its frame, scroll gestures) match. Message HTML carries colours inside it, so whoever
shows HTML listens to `changed` and renders again.
"""

from __future__ import annotations

import re
import sys
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import Property, QObject, Qt, Signal, Slot
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtQuick import QQuickWindow

from .. import palette
from .mac_window import keys

MODES = ["system", "light", "dark"]
# moves (Design.md, Д1.5): "system" - as Windows says, "on", "off" - nothing moves; app.ini's ui/motion, read at the
# start and changed from «Настройки → Вид» (Д2.3) - at once, the window is not opened again
MOTIONS = ["system", "on", "off"]
# liquid glass's see-through, in % (Design.md, Д13): «Настройки → Вид → Прозрачность стекла», app.ini's ui/glass - at
# once; where words lie on the glass it is as dense as they need (palette.liquid_band) whatever the share
GLASS_MIN, GLASS_MAX, GLASS_STEP, GLASS_DEFAULT = 10, 60, 5, 35
SPI_GETCLIENTAREAANIMATION = 0x1042
SYSTEM_GLASS_BUILD = 22621  # Windows 11 22H2: the first that gives a window its system backdrop (DWM attribute 38)
# (Д16.2) a number keeps its unit and «не» its word where a line wraps: «звук 48 / кГц», «не / скачана», «2,6 / ГБ»
_UNITS = "ГБ|МБ|КБ|ТБ|GB|MB|KB|TB|кГц|Гц|kHz|Hz|мин|ч|с|дн|ток\\.|т/с|млрд|тыс|%"  # i18n: keep
_UNIT = re.compile(rf"(\d) (?=(?:{_UNITS})(?!\w))")
_NOT = re.compile(r"(?<!\w)(не|ни|not) ", re.IGNORECASE)  # i18n: keep


def unbroken(text: str) -> str:
    """The spaces that must not break a line made no-break ones: after a number before its unit, after «не»."""
    return _NOT.sub("\\1\u00a0", _UNIT.sub("\\1\u00a0", text))


def system_animates() -> bool:
    """Windows' «Анимация в Windows» (Специальные возможности → Визуальные эффекты): off is the person asking for less
    motion; a Mac's «Уменьшить движение» on is the same (Design.md, Д8). Elsewhere yes."""
    if sys.platform == "darwin":
        from .mac_window import reduce_motion

        return not reduce_motion()
    if sys.platform != "win32":
        return True
    import ctypes
    from ctypes import wintypes

    found = wintypes.BOOL(True)
    if not ctypes.windll.user32.SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(found), 0):
        return True
    return bool(found.value)


def glass_share(value) -> int:
    """A share of liquid glass's see-through as the window keeps it: a whole number of % within the slider's bounds, on
    its steps; the default where the value is none (a hand-edited app.ini too)."""
    try:
        share = round(float(str(value).strip().rstrip("%")))
    except ValueError:
        return GLASS_DEFAULT
    share = min(GLASS_MAX, max(GLASS_MIN, share))
    return GLASS_MIN + round((share - GLASS_MIN) / GLASS_STEP) * GLASS_STEP


def qml_colour(value: str) -> str:
    """'rgba(255, 255, 255, 0.08)' -> '#14ffffff': QML takes #AARRGGBB, not CSS rgba()."""
    match = re.fullmatch(r"rgba\((\d+),\s*(\d+),\s*(\d+),\s*([\d.]+)\)", value)
    if not match:
        return value
    r, g, b, a = match.groups()
    return f"#{round(float(a) * 255):02x}{int(r):02x}{int(g):02x}{int(b):02x}"


def qml_palette(p: palette.Palette) -> dict:
    return {k: qml_colour(v) if isinstance(v, str) else v for k, v in asdict(p).items() if not isinstance(v, tuple)}


def constants(name: str, values: dict[str, int], parent: QObject) -> QObject:
    """A QObject whose constant int properties are these values (Д0.2): QML reads `Theme.radius.md` as a property - a
    third quicker than a key of a map, and an item takes several of them (3000 Texts: 38 ms against 44)."""
    properties = {key: Property(int, lambda _self, value=value: value, constant=True) for key, value in values.items()}
    return type(name, (QObject,), properties)(parent)


FONT_DIR = Path(__file__).with_name("fonts")
_fonts_loaded: list[str] = []


def load_fonts() -> list[str]:
    """The fonts that come with the app (Inter, JetBrains Mono; SIL OFL, licences beside them), for this process
    only - nothing is installed into Windows. Once; returns the families added."""
    if not _fonts_loaded:
        for path in sorted(FONT_DIR.glob("*.ttf")):
            font_id = QFontDatabase.addApplicationFont(str(path))
            _fonts_loaded.extend(f for f in QFontDatabase.applicationFontFamilies(font_id) if f not in _fonts_loaded)
    return list(_fonts_loaded)


def pick_font(families: list[str]) -> str:
    load_fonts()
    installed = set(QFontDatabase.families())
    return next((f for f in families if f in installed), families[-1])


class Theme(QObject):
    changed = Signal()
    motionChanged = Signal()
    glassChanged = Signal()

    def __init__(self, mode: str = "system", motion: str = "system", parent=None, glass=GLASS_DEFAULT,
                 mac_glass: bool = False):  # fmt: skip
        super().__init__(parent)
        self._mode = mode if mode in MODES else "system"
        self._glass = glass_share(glass)
        self._ui_font = pick_font(palette.UI_FONTS)
        self._mono_font = pick_font(palette.MONO_FONTS)
        self._sizes = {kind: constants(f"Sizes_{kind}", values, self) for kind, values in palette.SIZES.items()}
        # both sets of moves made once: a change of the setting hands QML the other (its sizes stay constants)
        still = constants("Sizes_still", dict.fromkeys(palette.MOVES, 0), self)
        self._moves = {False: self._sizes["move"], True: still}
        self._motion = ""
        self._set_motion(motion)
        # what draws the window, chosen before it (app/ui/graphics.py): not the processor - graphics
        self._effects = QQuickWindow.sceneGraphBackend() != "software"
        # the system's own glass under the side panel (Design.md, Д15.1): what lies behind the window, blurred by
        # Windows 11 itself. Drawn by graphics only - the processor's window is a layered one, and a layered window gets
        # no system backdrop. A Mac: macOS's own glass there - Liquid Glass where macOS has it, or as app.ini asks
        # (mac_window.wants_system_glass, Д8.4, Д15.16; `mac_glass`)
        self._system_glass = self._effects and (
            (sys.platform == "win32" and sys.getwindowsversion().build >= SYSTEM_GLASS_BUILD)
            or (sys.platform == "darwin" and mac_glass)
        )
        QGuiApplication.styleHints().colorSchemeChanged.connect(self._system_changed)
        self._apply()

    def _apply(self) -> None:
        hints = QGuiApplication.styleHints()
        if self._mode in palette.PALETTES:
            hints.setColorScheme(Qt.ColorScheme.Dark if self._mode == "dark" else Qt.ColorScheme.Light)
            chosen = palette.PALETTES[self._mode]
        else:
            hints.unsetColorScheme()
            chosen = palette.LIGHT if hints.colorScheme() == Qt.ColorScheme.Light else palette.DARK
        palette.use(chosen)
        self._colours = qml_palette(chosen)
        # drawn by graphics faint words are drawn as muted: over Windows' glass they would not read at 4.5:1 with a
        # white desktop behind it - and the Studio's form stands there too (Д7.4); on liquid glass the band its
        # brightness is held in for them would be all but the old tint (Д13)
        if self._effects:
            self._colours["faint"] = self._colours["muted"]
        self.changed.emit()

    def _set_motion(self, motion: str) -> None:
        self._motion = motion if motion in MOTIONS else "system"
        self._still = self._motion == "off" or (self._motion != "on" and not system_animates())
        self._sizes["move"] = self._moves[self._still]

    @Slot(str)
    def setMotion(self, motion: str) -> None:
        if motion in MOTIONS and motion != self._motion:
            self._set_motion(motion)
            self.motionChanged.emit()

    def _system_changed(self, _scheme) -> None:
        if self._mode == "system":
            self._apply()

    @Slot(str)
    def setMode(self, mode: str) -> None:
        if mode in MODES and mode != self._mode:
            self._mode = mode
            self._apply()

    @Property("QVariantMap", notify=changed)
    def p(self) -> dict:
        return self._colours

    @Property(list, notify=changed)
    def rainbow(self) -> list:
        """The living elements' many colours, pink to violet (palette.Palette.rainbow)."""
        return list(palette.current().rainbow)

    @Property(list, notify=changed)
    def prism(self) -> list:
        """The glowing figure's light: warm, haze, cool, violet, cyan (palette.Palette.prism)."""
        return list(palette.current().prism)

    @Property(str, notify=changed)
    def mode(self) -> str:
        return self._mode

    @Property(bool, notify=changed)
    def dark(self) -> bool:
        return palette.current().dark

    @Property(str, constant=True)
    def uiFont(self) -> str:
        return self._ui_font

    @Property(str, constant=True)
    def monoFont(self) -> str:
        return self._mono_font

    # the sizes by name (palette.SIZES): Theme.radius.md, Theme.font.sm, Theme.gap.md, Theme.move.fast,
    # Theme.window.wide
    @Property(QObject, constant=True)
    def radius(self) -> QObject:
        return self._sizes["radius"]

    @Property(QObject, constant=True)
    def font(self) -> QObject:
        return self._sizes["font"]

    @Property(QObject, constant=True)
    def gap(self) -> QObject:
        return self._sizes["gap"]

    @Property(QObject, constant=True)
    def window(self) -> QObject:
        return self._sizes["window"]

    @Property(QObject, notify=motionChanged)
    def move(self) -> QObject:
        return self._sizes["move"]

    @Property("QVariantMap", constant=True)
    def spring(self) -> dict:
        """Theme.spring.soft.spring, Theme.spring.bouncy.damping (palette.SPRINGS, Д10.0)."""
        return palette.SPRINGS

    @Property(bool, notify=motionChanged)
    def still(self) -> bool:
        """Less motion asked: every move is 0 ms, and a scene (Scene.qml) stands on its frame."""
        return self._still

    @Slot(str, result=str)
    def keys(self, text: str) -> str:
        """Words about keys as this system says them (Design.md, Д8.2, З29): «Ctrl+K» is «⌘K» on a Mac."""
        return keys(text)

    @Slot(str, result=str)
    def unbroken(self, text: str) -> str:
        return unbroken(text)

    @Property(bool, constant=True)
    def effects(self) -> bool:
        """Drawn by graphics, not by the processor (Design.md, Д7.1): what only graphics draws comes so - a video by
        Qt's VideoOutput (Д6.8), the live glass, liquid (Д7.2, Д11). One for the run: the drawing is chosen before the
        window."""
        return self._effects

    @Property(bool, constant=True)
    def systemGlass(self) -> bool:
        """The system's own glass under the side panel (Design.md, Д15.1; the user's word, 2026-12-10): the window is
        see-through under the panel's shape, the system draws what lies behind the window blurred, the panel's tint
        (desk_glass, the slider's share let through) over it. A Mac: macOS's Liquid Glass is that system's glass
        (macOS 26 and later; Д15.16). One for the run."""
        return self._system_glass

    @Property(str, notify=motionChanged)
    def motion(self) -> str:
        """The setting itself: system, on, off."""
        return self._motion

    @Slot(int)
    def setGlass(self, share: int) -> None:
        share = glass_share(share)
        if share != self._glass:
            self._glass = share
            self.glassChanged.emit()

    @Property(int, notify=glassChanged)
    def glass(self) -> int:
        """Liquid glass's see-through, in % (Design.md, Д13): GLASS_MIN to GLASS_MAX."""
        return self._glass

    @Property(list, notify=changed)
    def glassBand(self) -> list:
        """Liquid glass's brightness, in linear light, is kept within [low, high] all over it (palette.liquid_band)."""
        return list(palette.current().liquid_band)

    @Property(list, notify=changed)
    def glassBandWide(self) -> list:
        """The band at the slider's end (palette.liquid_band_wide, Д15.14): past the usual share the glass's band
        widens from `glassBand` to this one."""
        return list(palette.current().liquid_band_wide)

    @Property(float, notify=changed)
    def glassVivid(self) -> float:
        """How much more colourful the picture under liquid glass is drawn (palette.liquid_vivid, Д15.14)."""
        return palette.current().liquid_vivid

    @Property(float, notify=changed)
    def glassSheen(self) -> float:
        """Liquid glass's own light at its top (palette.liquid_sheen, Д15.2)."""
        return palette.current().liquid_sheen

    @Property(float, notify=changed)
    def glassGleam(self) -> float:
        """The light liquid glass's edge catches (palette.liquid_gleam, Д15.7)."""
        return palette.current().liquid_gleam

    @Property(float, notify=changed)
    def beadGleam(self) -> float:
        """The light along the rim of a bead of glass - a button, a knob (palette.bead_gleam, Д15.7)."""
        return palette.current().bead_gleam

    @Property("QVariantMap", constant=True)
    def glassBounds(self) -> dict:
        """The slider's: from, to, step (Д13), and the usual share - up to it the glass's band is the narrow one."""
        return {"from": GLASS_MIN, "to": GLASS_MAX, "step": GLASS_STEP, "usual": GLASS_DEFAULT}
