"""The window's pictures, painted once by the processor.

The ground (Design.md, Д1.2, Д1.2б): the theme's window colour with large soft spots of lavender in the window's
corners - strong along the top edge, where no rows lie, softer among the side panel's rows - one picture for the
theme and the window's size. The side panel's glass and the title bar show it; the work area (chat, editor,
terminal, canvas) covers it with a solid colour. The window asks for a new picture only when a resize is over
(Main.qml) - not at each step of it.

A soft shadow (Д1.3): what SoftShadow.qml drew as nine translucent rounded layers each frame - one picture that QML
stretches round its owner.

Frozen glass (Д1.4): a dialog in the middle of the window stands on the window under it - taken once as it opens,
blurred, dimmed and tinted so that its words read on anything (Frost, Frosted.qml); the processor has no live blur.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from functools import lru_cache

from PySide6.QtCore import QObject, QPointF, QRect, QRectF, QSize, Qt, Slot
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QRadialGradient, QTransform
from PySide6.QtQuick import QQuickImageProvider, QQuickWindow
from shiboken6 import Shiboken

from .. import palette
from .theme import qml_colour

# a spot (Д1.2б): its middle as a part of the window's width and height - the window's corners -, its reach as a part
# of the shorter side. On the top edge, where no rows lie - under the title bar and the side panel's brand row: top
# left, on into the title; top right, round the window buttons (the search and the capsule hide what lies under them,
# and the spot of Д1.2 stood there, at 0.8 of the width) - as strong as the palette's `spot`, and flat: TOP_DEPTH px
# deep. Among the side panel's rows - its foot and its upper part - round and as strong as `spot_rows`
ROW_SPOTS = ((0.0, 1.0, 0.72), (0.0, 0.0, 0.7))
EDGE_SPOTS = ((0.0, 0.0, 0.7), (1.0, 0.0, 0.6))
SPOTS = ROW_SPOTS + EDGE_SPOTS
# the side panel's rows begin under its tabs, 100 px down (Sidebar.qml); a lit row (item_hover) over the glass over a
# spot's middle left faint words 4.4:1 at night (Д1.9). There the edge spots have fallen below `spot_rows` in both
# themes: (1 - (100 / 180)²)² = 0.48 of `spot`
TOP_DEPTH = 180
# how much of it at a part of its reach: (1 - t²)², flat round the middle and soft all the way out - no edge to be
# seen; Д1.2's fell to 0.6 at a third of its reach and was seen only along the window's edge
FALL = tuple((step / 8, (1 - (step / 8) ** 2) ** 2) for step in range(9))
# a shadow's reach beyond its owner: 9 layers 2px apart, the light from above - 6px lower (SoftShadow.qml's borders)
SHADOW_SIDE, SHADOW_TOP, SHADOW_BOTTOM = 18, 12, 24
SHADOW = {"dark": 0.10, "light": 0.045}  # the nearest layer's darkness; each further one less


def picture(theme: palette.Palette, width: int, height: int) -> QImage:
    """The window's colour, the spots over it. A spot's colours are the window's mixed with the spot's, opaque: drawn
    with the spot's own alpha, each channel was rounded on its own and «День» came out in stripes of another tone.
    Where two spots meet the stronger one stays, not their sum (lighten on a dark window, darken on a light one) - the
    middle of a spot is the most the ground gets, whatever the window's shape: faint words read there (palette). The
    first one lies on the bare window and goes on plainly - quicker (13 ms at 4K, not 15)."""
    image = QImage(max(width, 1), max(height, 1), QImage.Format.Format_RGB32)
    window = QColor(theme.window)
    image.fill(window)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    rows, top = QColor(qml_colour(theme.spot_rows)), QColor(qml_colour(theme.spot))
    mode = QPainter.CompositionMode
    meet = mode.CompositionMode_Lighten if top.lightnessF() > window.lightnessF() else mode.CompositionMode_Darken
    side = min(image.width(), image.height())
    for index, (x, y, reach) in enumerate(SPOTS):
        edge, radius = index >= len(ROW_SPOTS), reach * side
        spot = top if edge else rows
        gradient = QRadialGradient(QPointF(0, 0), radius)
        for at, part in FALL:
            gradient.setColorAt(at, mixed(window, spot, spot.alphaF() * part))
        painter.setCompositionMode(meet if index else mode.CompositionMode_SourceOver)
        painter.save()
        painter.translate(x * image.width(), y * image.height())
        if edge:
            painter.scale(1, TOP_DEPTH / radius)  # along the top edge: as wide, TOP_DEPTH deep
        painter.setBrush(gradient)
        painter.drawEllipse(QPointF(0, 0), radius, radius)
        painter.restore()
    painter.end()
    return image


def mixed(under: QColor, over: QColor, part: float) -> QColor:
    """`over` laid on `under` at `part` - as an opaque colour."""
    return QColor.fromRgbF(*(a + (b - a) * part for a, b in zip(under.getRgbF()[:3], over.getRgbF()[:3], strict=True)))


def shadow(corner: int, strength: float) -> QImage:
    """The shadow of an owner with these corners, at its least size: the corners and a pixel between them."""
    core = 2 * (corner + 2) + 1
    image = QImage(2 * SHADOW_SIDE + core, SHADOW_TOP + core + SHADOW_BOTTOM, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    for index in range(9):
        grow = (index + 1) * 2
        painter.setBrush(QColor(0, 0, 0, round(255 * strength * (1 - index / 9))))
        box = QRectF(SHADOW_SIDE - grow, SHADOW_TOP - grow + 6, core + 2 * grow, core + 2 * grow)
        painter.drawRoundedRect(box, corner + grow, corner + grow)
    painter.end()
    return image


@lru_cache(maxsize=4)
def _painted(theme: str, width: int, height: int) -> QImage:
    return picture(palette.PALETTES.get(theme, palette.DARK), width, height)


def corner_ground(theme: str, width: int, height: int, x: int, y: int, radius: int, which: str) -> QImage:
    """The window's ground at a corner of the work area, outside the corner's rounding: a square of the ground
    painted for a window `width` x `height`, at (x, y), with the quarter of a disc that is the sheet's own cut
    out. `which` - "tl", "tr", "bl", "br". Laid over the corner it hides what a view in the work area painted
    past the rounding (Design.md, Д15.8: a project's file and the terminal fill the area to its edges - their
    square corners stood over the sheet's round ones). The ground differs corner to corner - 38,34,47 at the
    top left of «Ночь», 44,40,55 at the top right, the window's 27,24,34 at the bottom right - so it is the
    ground itself, not one colour."""
    part = _painted(theme, width, height).copy(QRect(x, y, radius, radius))
    part = part.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    painter = QPainter(part)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(Qt.GlobalColor.black)
    middle = QPointF(radius if which[1] == "l" else 0, radius if which[0] == "t" else 0)  # inside the sheet
    painter.drawEllipse(middle, radius, radius)
    painter.end()
    return part


@lru_cache(maxsize=512)
def bead_light(width: int, height: int, radius: int, lit: bool, gleam: int, colour: str) -> QImage:
    """The light a bead of glass catches (Bead.qml), for the processor: what shaders/bead.frag adds to a button's
    own colour where graphics draw the window - a thin bright line along its rim, strongest up and to the left,
    a fainter one down and to the right, a soft light a few points in; under the mouse (`lit`) the rim brighter.
    The same arithmetic, point by point: the user asked for the light where the processor draws too (Design.md,
    Д15.8: «В режиме «Процессор» света на кнопках … нет»). `gleam` - its strength in hundredths; the rest of the
    picture is clear. A bead wider than its picture stretches the picture's middle column (BorderImage)."""
    image = QImage(max(width, 1), max(height, 1), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    half_x, half_y = image.width() / 2, image.height() / 2
    corner = min(float(radius), half_x, half_y)
    bevel = max(min(palette.GAPS["md"], image.height() * 0.35), 1.0)
    light = QColor("#" + colour)
    towards = (-0.55 / math.hypot(0.55, 1.0), -1.0 / math.hypot(0.55, 1.0))  # where the light comes from

    def box(x: float, y: float) -> float:  # how far outside the rounded shape a point is; inside - below zero
        qx, qy = abs(x) - half_x + corner, abs(y) - half_y + corner
        return math.hypot(max(qx, 0.0), max(qy, 0.0)) + min(max(qx, qy), 0.0) - corner

    def smooth(edge: float, x: float) -> float:
        t = min(max(x / edge, 0.0), 1.0)
        return t * t * (3 - 2 * t)

    for row in range(image.height()):
        for column in range(image.width()):
            x, y = column + 0.5 - half_x, row + 0.5 - half_y
            away = box(x, y)
            if away > 0.5:
                continue
            nx, ny = box(x + 0.5, y) - box(x - 0.5, y), box(x, y + 0.5) - box(x, y - 0.5)
            length = math.hypot(nx, ny)
            facing = (nx * towards[0] + ny * towards[1]) / length if length > 0 else 0.0
            near, far = max(facing, 0.0), max(-facing, 0.0)
            line, soft = 1 - smooth(1.2, -away), 1 - smooth(bevel, -away)
            shine = line * (0.2 + 0.8 * near * near + 0.5 * far * far + 0.35 * lit)
            shine += soft * soft * (0.28 * near + 0.1 * far + 0.08 * lit)
            part = min(max(shine, 0.0), 1.0) * gleam / 100 * min(max(0.5 - away, 0.0), 1.0)
            if part > 0:
                image.setPixelColor(column, row, QColor(light.red(), light.green(), light.blue(), round(255 * part)))
    return image


def frosted(image: QImage, theme: palette.Palette) -> QImage:
    """The window, blurred (a 24th of its size and back, through a 6th: soft, no blocks), dimmed and tinted."""
    width, height = image.width(), image.height()
    keep, smooth = Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
    made = image.scaled(max(width // 24, 1), max(height // 24, 1), keep, smooth)
    made = made.scaled(max(width // 6, 1), max(height // 6, 1), keep, smooth)
    made = made.scaled(width, height, keep, smooth).convertToFormat(QImage.Format.Format_RGB32)
    painter = QPainter(made)
    painter.fillRect(made.rect(), QColor(qml_colour(theme.frost_dim)))
    painter.fillRect(made.rect(), QColor(qml_colour(theme.frost)))
    painter.end()
    made.setDevicePixelRatio(image.devicePixelRatio())
    return made


def cut(image: QImage, rect: QRect, radius: float) -> QImage:
    """The part of `image` under a dialog, with the dialog's round corners (smooth: drawn, not clipped)."""
    part = QImage(rect.size(), QImage.Format.Format_ARGB32_Premultiplied)
    part.fill(Qt.GlobalColor.transparent)
    painter = QPainter(part)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    brush = QBrush(image)
    brush.setTransform(QTransform.fromTranslate(-rect.x(), -rect.y()))
    painter.setBrush(brush)
    painter.drawRoundedRect(QRectF(0, 0, rect.width(), rect.height()), radius, radius)
    painter.end()
    return part


class GroundProvider(QQuickImageProvider):
    """«image://ground/dark/1280/820» or «…/light/…» - the ground of a window of that many points (without them -
    at the size asked); «…/shadow/20/dark» - a
    shadow for corners of 20; «…/bead/35/32/16/0/60/ffffff» - the light on a bead of glass 35 x 32 with corners
    of 16, not under the mouse, at 0.60, white (bead_light); «…/corner/dark/1280/820/1412/52/20/tr» - the ground
    of a 1280 x 820 window at that point, outside a rounding of 20 (corner_ground). `made` counts the grounds
    painted."""

    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self.made = 0
        self.frozen: dict[str, QImage] = {}  # «frost/<n>»: the dialogs' grounds, the last few

    def requestImage(self, name: str, size: QSize, requested: QSize) -> QImage:
        if name.startswith("frost/"):
            return self.frozen.get(name, QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied))
        if name.startswith("bead/"):
            _, width, height, radius, lit, gleam, colour = name.split("/")
            return bead_light(int(width), int(height), int(radius), lit == "1", int(gleam), colour)
        if name.startswith("corner/"):
            _, theme, width, height, x, y, radius, which = name.split("/")
            return corner_ground(theme, int(width), int(height), int(x), int(y), int(radius), which)
        if name.startswith("shadow/"):
            _, corner, theme = name.split("/")
            return shadow(int(corner), SHADOW.get(theme, SHADOW["dark"]))
        name, _, points = name.partition("/")  # «dark/1280/820»: the window's size in points
        theme = palette.PALETTES.get(name, palette.DARK)
        if points:  # as the corners' ground is named: the same picture on any screen, laid over the window
            width, height = (int(side) for side in points.split("/"))
        else:
            width = requested.width() if requested.width() > 0 else 1280
            height = requested.height() if requested.height() > 0 else 820
        self.made += 1
        return picture(theme, width, height)


class Frost(QObject):
    """The dialogs' frozen glass: take() as a dialog is about to show - the window as it is, frozen; cut(item) once it
    is open - its part under the item, as a picture's address. `taken` counts the windows taken.
    And who stands over the window now (Design.md, Д15.2): a window in the middle or a panel from the right says
    stand() as it is about to show and leave() as it begins to go - the next one that comes meanwhile hears from
    stand() that it comes over another: its live glass would show the main window through that one, so it keeps its
    colour. One that is on its way out no longer counts: a dialog opened by a click that closes a window is alone."""

    def __init__(self, provider: GroundProvider, parent=None):
        super().__init__(parent)
        self.provider = provider
        self.window = None  # the QQuickWindow, set by QuickApp
        self.windows: Callable[[int], QQuickWindow | None] | None = None  # (66.3) a chat's own window by its number
        self.taken = 0
        self._frozen: QImage | None = None
        self._standing: list[QObject] = []

    @Slot(QObject, result=bool)
    def stand(self, popup: QObject) -> bool:
        """`popup` comes: whether another stands over the window already. One that went without a word - deleted, or
        hidden - is forgotten here."""
        others = [one for one in self._standing
                  if one is not popup and Shiboken.isValid(one) and one.property("visible")]  # fmt: skip
        self._standing = [*others, popup]
        return bool(others)

    @Slot(QObject)
    def leave(self, popup: QObject) -> None:
        self._standing = [one for one in self._standing if one is not popup]

    @Slot(int)
    def take(self, number: int = 0) -> None:
        """(66.3) `number`: the window's (`PaneGroup.key`: 0 - the main one) - a chat's own window's dialog is frozen on
        that window. By its number, not by asking the dialog for its window: PySide, asked for a chat's own window
        inside a Python signal's QML handler, let go of the window's Python side - the window stayed, every Python
        hold of it was dead from then on (2026-12-15, a chat's question in its own window)."""
        self._frozen = None
        window = self.windows(number) if self.windows is not None and number else self.window
        if window is None or not window.isVisible():
            return
        image = window.grabWindow()
        if image.isNull():
            return
        self._frozen = frosted(image, palette.current())
        self.taken += 1

    @Slot(QObject, float, result=str)
    def cut(self, item: QObject, radius: float) -> str:
        if self._frozen is None or item is None:
            return ""
        scale = self._frozen.devicePixelRatio()
        at = item.mapToScene(QPointF(0, 0))
        rect = QRect(round(at.x() * scale), round(at.y() * scale), round(item.width() * scale),
                     round(item.height() * scale)).intersected(self._frozen.rect())  # fmt: skip
        if rect.isEmpty():
            return ""
        name = f"frost/{self.taken}-{rect.x()}-{rect.y()}-{rect.width()}-{rect.height()}"
        self.provider.frozen = {k: v for k, v in list(self.provider.frozen.items())[-3:]}
        self.provider.frozen[name] = cut(self._frozen, rect, radius * scale)
        return "image://ground/" + name
