"""The window's pictures, painted once by the processor.

The ground (Design.md, Д1.2): the theme's window colour with two or three soft spots of lavender - one picture for
the theme and the window's size. The side panel's glass and the title bar show it; the work area (chat, editor,
terminal, canvas) covers it with a solid colour. The window asks for a new picture only when a resize is over
(Main.qml) - not at each step of it.

A soft shadow (Д1.3): what SoftShadow.qml drew as nine translucent rounded layers each frame - one picture that QML
stretches round its owner.

Frozen glass (Д1.4): a dialog in the middle of the window stands on the window under it - taken once as it opens,
blurred, dimmed and tinted so that its words read on anything (Frost, Frosted.qml); the processor has no live blur.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QPointF, QRect, QRectF, QSize, Qt, Slot
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QRadialGradient, QTransform
from PySide6.QtQuick import QQuickImageProvider

from .. import palette
from .theme import qml_colour

# a spot: its middle as a part of the window's width and height, its reach as a part of the longer side - top left
# under the brand and the side panel's top, top right under the title bar, bottom left under the side panel's foot
SPOTS = ((0.06, 0.0, 0.42), (0.8, 0.0, 0.3), (0.0, 1.0, 0.36))
# a shadow's reach beyond its owner: 9 layers 2px apart, the light from above - 6px lower (SoftShadow.qml's borders)
SHADOW_SIDE, SHADOW_TOP, SHADOW_BOTTOM = 18, 12, 24
SHADOW = {"dark": 0.10, "light": 0.045}  # the nearest layer's darkness; each further one less


def picture(theme: palette.Palette, width: int, height: int) -> QImage:
    image = QImage(max(width, 1), max(height, 1), QImage.Format.Format_RGB32)
    image.fill(QColor(theme.window))
    spot = QColor(qml_colour(theme.spot))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    for x, y, reach in SPOTS:
        middle, radius = QPointF(x * width, y * height), reach * max(width, height)
        gradient = QRadialGradient(middle, radius)
        for at, part in ((0.0, 1.0), (0.35, 0.6), (0.7, 0.2), (1.0, 0.0)):  # soft all the way: no edge to be seen
            colour = QColor(spot)
            colour.setAlphaF(spot.alphaF() * part)
            gradient.setColorAt(at, colour)
        painter.setBrush(gradient)
        painter.drawEllipse(middle, radius, radius)
    painter.end()
    return image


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
    """«image://ground/dark» or «…/light» - the ground at the size asked (the window's); «…/shadow/20/dark» - a
    shadow for corners of 20. `made` counts the grounds painted."""

    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self.made = 0
        self.frozen: dict[str, QImage] = {}  # «frost/<n>»: the dialogs' grounds, the last few

    def requestImage(self, name: str, size: QSize, requested: QSize) -> QImage:
        if name.startswith("frost/"):
            return self.frozen.get(name, QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied))
        if name.startswith("shadow/"):
            _, corner, theme = name.split("/")
            return shadow(int(corner), SHADOW.get(theme, SHADOW["dark"]))
        theme = palette.PALETTES.get(name, palette.DARK)
        width = requested.width() if requested.width() > 0 else 1280
        height = requested.height() if requested.height() > 0 else 820
        self.made += 1
        return picture(theme, width, height)


class Frost(QObject):
    """The dialogs' frozen glass: take() as a dialog is about to show - the window as it is, frozen; cut(item) once it
    is open - its part under the item, as a picture's address. `taken` counts the windows taken."""

    def __init__(self, provider: GroundProvider, parent=None):
        super().__init__(parent)
        self.provider = provider
        self.window = None  # the QQuickWindow, set by QuickApp
        self.taken = 0
        self._frozen: QImage | None = None

    @Slot()
    def take(self) -> None:
        self._frozen = None
        if self.window is None or not self.window.isVisible():
            return
        image = self.window.grabWindow()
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
