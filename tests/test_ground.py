"""The window's ground (Design.md, Д1.2б): its lavender spots are seen where no rows lie - the side panel's top through
its glass, the title bar at both ends, bare - and every word over the ground reads at 4.5:1: anywhere on it, bare and
through the glass, and on a lit row of the side panel below its tabs (Д1.9). Drawn by the processor, as the window
draws it: the layers over the ground are laid by QPainter, the processor's own blending."""

import os
from array import array

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QObject, QRect
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter

from app import palette
from app.ui import ground
from app.ui.theme import qml_colour
from common.paths import data_paths
from tests.test_ui import FakeClient, qapp, wait_until  # noqa: F401 - the qapp fixture

INKS = ("text", "text_soft", "muted", "faint", "link", "accent", "warn", "error", "ok")
# a place's every point stands this far from the window's colour as the window shows it (luminance, as the contrast of
# words is counted). Through the side panel's glass at night 1.06 is ΔE 3 - the least a soft glow with no edge is seen
# by; Д1.2's ground reached it only along the window's edge, and never in «День» (З41)
SEEN = 1.06
SIZE = (1440, 900)
SIDE, SIDE_USUAL = 232, 264  # the side panel at its narrowest and its usual width (controller.SIDEBAR_MIN, _WIDTH)
SIDE_WIDEST = 560
ROWS_TOP = 100  # the side panel's rows begin under its tabs (Sidebar.qml)
SIZES = ((900, 560), (1440, 900), (2560, 1440), (900, 1600))  # the smallest window, a usual one, a large one, upright


def luminance(colour: QColor) -> float:
    def channel(value: int) -> float:
        value /= 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    return 0.2126 * channel(colour.red()) + 0.7152 * channel(colour.green()) + 0.0722 * channel(colour.blue())


def contrast(one: QColor, other: QColor) -> float:
    high, low = sorted((luminance(one), luminance(other)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def colours_in(image: QImage, rect: QRect | None = None) -> list[int]:
    """Each colour of the picture (or of a part of it) once."""
    part = (image.copy(rect) if rect is not None else image).convertToFormat(QImage.Format.Format_RGB32)
    return sorted(set(array("I", bytes(part.constBits()))))


def laid(colours: list[int], *layers: str) -> list[QColor]:
    """These opaque colours with the palette's layers over them - the glass, a lit row - as the window lays them."""
    image = QImage(max(len(colours), 1), 1, QImage.Format.Format_RGB32)
    for x, colour in enumerate(colours):
        image.setPixel(x, 0, colour)
    painter = QPainter(image)
    for layer in layers:
        painter.fillRect(image.rect(), QColor(qml_colour(layer)))
    painter.end()
    return [image.pixelColor(x, 0) for x in range(len(colours))]


def places(width: int) -> dict[str, tuple[QRect, bool]]:
    """Where the spots are to be seen - no rows lie there: a place and whether the side panel's glass covers it."""
    return {
        "the side panel's top, through its glass": (QRect(0, 0, SIDE, 48), True),
        "the title bar's left end, by the title": (QRect(SIDE_USUAL, 0, 80, 52), False),
        "the title bar's right end, round the window buttons": (QRect(width - 136, 0, 136, 52), False),
    }


@pytest.mark.parametrize("theme", [palette.DARK, palette.LIGHT], ids=["dark", "light"])
def test_the_grounds_spots_are_seen_where_no_rows_lie(qapp, theme):  # noqa: F811
    """Design.md, Д1.2б (З41): on the shots the spots were all but unseen, in «День» not at all - Д1.2's lay at the
    window's edge and fell fast (the side panel's top: 1.06 at most in «День»), the top right one under the search and
    the capsule (1.05 and 1.03 round the window buttons), «День» had a grey 11 %. Now each place where no rows lie
    stands at SEEN or more at every point, through the glass or bare; the ground is still the window's colour where
    no spot reaches."""
    image = ground.picture(theme, *SIZE)
    window = QColor(theme.window)
    assert image.pixelColor(SIZE[0] // 2, SIZE[1] // 2) == window  # the work area's middle: no spot
    for name, (rect, glassy) in places(SIZE[0]).items():
        found = colours_in(image, rect)
        seen = laid(found, theme.glass) if glassy else [QColor.fromRgb(colour) for colour in found]
        plain = laid([window.rgb()], theme.glass)[0] if glassy else window
        least = min(contrast(colour, plain) for colour in seen)
        assert least >= SEEN, f"{theme.name}, {name}: {least:.3f}"


@pytest.mark.parametrize("theme", [palette.DARK, palette.LIGHT], ids=["dark", "light"])
def test_every_word_reads_over_the_grounds_spots_and_a_lit_row_over_them(qapp, theme):  # noqa: F811
    """Design.md, Д1.2б and Д1.9: wherever a word may stand on the ground - anywhere, bare (the title bar) or through
    the side panel's glass - it reads at 4.5:1, where the spots meet too, in a window of any shape; below the side
    panel's tabs its rows lie, and a lit row (item_hover) over the glass over the ground keeps 4.5:1 as well - over a
    spot's middle it gave faint words 4.41:1 at night."""
    for size in SIZES:
        image = ground.picture(theme, *size)
        found = colours_in(image)
        rows = colours_in(image, QRect(0, ROWS_TOP, min(SIDE_WIDEST, size[0]), size[1] - ROWS_TOP))
        grounds = {"bare": [QColor.fromRgb(colour) for colour in found], "through the glass": laid(found, theme.glass),
                   "on a lit row": laid(rows, theme.glass, theme.item_hover)}  # fmt: skip
        for ink in INKS:
            colour = QColor(getattr(theme, ink))
            for where, under in grounds.items():
                least = min(contrast(colour, one) for one in under)
                assert least >= 4.5, f"{theme.name} {size}: {ink} {where}: {least:.2f}"


def test_the_window_shows_the_spots_where_no_rows_lie(qapp):  # noqa: F811
    """Design.md, Д1.2б: the window drawn by the processor shows the spots in those places - each point there stands
    SEEN or more from the same point with the ground hidden (the window's colour under the glass and the title bar);
    the top strip above the window buttons, the capsule and the brand row, where nothing else is drawn (below the
    glass's light edge on its first line)."""
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        window.resize(*SIZE)
        window.show()
        picture = window.findChild(QObject, "ground")
        for theme in ("dark", "light"):
            app.setTheme(theme)
            wait_until(lambda theme=theme: window.grabWindow() is not None
                       and picture.property("source").toString().endswith(theme)
                       and picture.property("implicitWidth") == SIZE[0])  # fmt: skip
            QGuiApplication.processEvents()
            shown = window.grabWindow()
            picture.setProperty("visible", False)
            QGuiApplication.processEvents()
            plain = window.grabWindow()
            picture.setProperty("visible", True)
            for name, (rect, _glassy) in places(SIZE[0]).items():
                least = min(contrast(shown.pixelColor(x, y), plain.pixelColor(x, y))
                            for x in range(rect.left(), rect.right() + 1) for y in range(1, 8))  # fmt: skip
                assert least >= SEEN, f"{theme}, {name}: {least:.3f}"
    finally:
        quick.controller.setTheme("dark")  # the palette in use is the process's: as the other tests expect it
        quick.close()
