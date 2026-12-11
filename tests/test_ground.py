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
                       and f"ground/{theme}/" in picture.property("source").toString()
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


GROUND_SCALED = """
import json, os, sys, time
from PySide6.QtCore import QObject, QPointF
from PySide6.QtQuick import QQuickWindow, QSGRendererInterface
from PySide6.QtWidgets import QApplication
from app import palette
from app.ui import ground

# the window the processor draws, as the tests' own (test_ui): it is the one whose ground is this one picture. Left
# to Qt's choice, on Windows 11 the window was one for graphics, over Windows' own glass (Д15.1) - the picture hidden,
# its ground another item with the side panel's hole - and with the corner taken away nothing lay there at all
# (found on Windows, 2026-12-12: black, at 100 % too)
QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Software)
asked = []
painted = ground.picture

def noted(theme, width, height):
    asked.append([width, height])
    return painted(theme, width, height)

ground.picture = noted
app = QApplication(sys.argv[:1])
from app.ui.main import QuickApp
from common.paths import data_paths
quick = QuickApp(app, data_paths().ensure(), connect=False)
quick.controller.setTheme("dark")
window = quick.window
window.show()
size = [window.width(), window.height()]
shown = window.findChild(QObject, "ground")
beside = window.findChild(QObject, "workFrame").parentItem()  # the corners lie beside the work area's frame
corner = None
end = time.monotonic() + 20
while time.monotonic() < end and (corner is None or min(shown.implicitWidth(), corner.implicitWidth()) <= 0):
    app.processEvents()
    window.grabWindow()
    time.sleep(0.02)
    corner = next((c for c in beside.childItems() if c.objectName() == "workCorner-tr"), None)
scale = window.devicePixelRatio()
at = corner.mapToScene(QPointF(corner.width() - 2, 2))  # outside the rounding: the window's ground

def seen():
    for _ in range(5):
        app.processEvents()
    c = window.grabWindow().pixelColor(round(at.x() * scale), round(at.y() * scale))
    return [c.red(), c.green(), c.blue()]

said = {"scale": scale, "window": size, "asked": asked, "implicit": [shown.implicitWidth(), shown.implicitHeight()],
        "with": seen()}
corner.setProperty("visible", False)
said["without"] = seen()
c = painted(palette.DARK, *size).pixelColor(round(at.x()), round(at.y()))
said["painted"] = [c.red(), c.green(), c.blue()]
said["warnings"] = [str(w) for w in quick.warnings]
print(json.dumps(said))
sys.stdout.flush()
os._exit(0)
"""


@pytest.mark.parametrize("scale", [2, 1.5])
def test_on_a_screen_of_more_pixels_to_a_point_the_ground_is_the_same_ground(scale):
    """Found on a Mac, 2026-12-11 (its screen: two pixels to a point). Qt asks the provider for the ground's
    `sourceSize` times the screen's pixels to a point, and the ground's top spots are 180 pixels deep (TOP_DEPTH):
    on such a screen the light along the window's top edge was half as deep as at 100 %, and the corners of the work
    area - the ground painted for the window's points, laid over it (Д15.8) - were another tone than the ground
    round them (7 of 255 at the top right at night: a lighter notch at the rounding). Now the ground is painted for
    the window's points on any screen: in a window of its own the picture asked is the window's size, what is seen
    outside the rounding is that ground point for point, and the corner laid over it changes nothing."""
    import json
    import subprocess
    import sys
    from pathlib import Path

    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR=str(scale))
    done = subprocess.run([sys.executable, "-c", GROUND_SCALED], cwd=Path(__file__).resolve().parent.parent, env=env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)  # fmt: skip
    assert done.returncode == 0, done.stderr[-3000:]
    said = json.loads(done.stdout.strip().splitlines()[-1])
    assert said["scale"] == scale and said["warnings"] == [], said
    assert said["asked"] and all(size == said["window"] for size in said["asked"]), said  # the window's points
    for one, other in (("with", "without"), ("without", "painted")):
        assert all(abs(a - b) <= 1 for a, b in zip(said[one], said[other], strict=True)), said
