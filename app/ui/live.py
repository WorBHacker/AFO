"""«Живые элементы» (Design.md, Д10): drawings simpler drawn by code than built of items - the orb of a picture or a
video being made, the glowing figure of a scene being reshot, the dots of a wait - served to QML as frames,
image://live/<name>/<frame>[/<level>]?<colour>-<colour>…, and the one clock that steps them (`Live`).

A drawing is a function painting one frame of a square with QPainter (`draw(painter, side, frame, level, colours)`),
its count of frames and the frame it rests on. Frames that come round again and again (the dots) are drawn once and
taken from memory (`cached`); the orb's, a turn of twelve seconds, are not kept.

The clock: an element that goes and is seen tells `Live.going(fps, True)`; the clock steps at the highest rate any
element asks and stands when none goes - the window hidden, minimized, the element not shown, less motion asked
(LiveImage.qml). Its `time` is milliseconds of the clock, so an element at 11 frames a second and one at 30 each take
their own frame of the same time. Each rate is the place's: fewer frames when the processor draws the window, more
when graphics do (`Theme.effects`, Д7.1) - RATES. Rendered by the CPU, as the scenes are; nothing of it runs on Qt's
render thread (Д6.8).
"""

from __future__ import annotations

import functools
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Property, QObject, QSize, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtQuick import QQuickImageProvider, QQuickWindow

Draw = Callable[[QPainter, int, int, int, tuple[QColor, ...]], None]


@dataclass(frozen=True)
class Drawing:
    draw: Draw
    frames: int
    still: int = 0  # the frame it rests on: not going, less motion asked
    cached: bool = False  # its frames come round again and again: drawn once


DRAWINGS: dict[str, Drawing] = {}
# frames a second by place (Design.md, Д10.0): (the processor draws the window, graphics draw it)
RATES = {"orb": (12, 30), "figure": (10, 30), "dots": (11, 11)}
DEFAULT_RATE = (10, 30)


def drawing(name: str, frames: int, *, still: int = 0, cached: bool = False) -> Callable[[Draw], Draw]:
    """Registers a function as the drawing `name`."""

    def register(draw: Draw) -> Draw:
        DRAWINGS[name] = Drawing(draw, frames, still, cached)
        return draw

    return register


def parse(live_id: str) -> tuple[str, int, int, tuple[str, ...]]:
    """`orb/12/40?b8a4e3-f3ede2` -> ("orb", 12, 40, ("#b8a4e3", "#f3ede2")); no level - -1; no colours - grey."""
    path, _, colours = live_id.partition("?")
    bits = path.split("/")
    numbers = [int(b) if b.lstrip("-").isdigit() else None for b in bits[1:3]] + [None, None]
    frame = numbers[0] if numbers[0] is not None else 0
    level = numbers[1] if numbers[1] is not None else -1
    shades = tuple("#" + c for c in colours.split("-") if len(c) in (6, 8)) or ("#888888",)
    return bits[0], frame, level, shades


def _paint(name: str, frame: int, level: int, colours: tuple[str, ...], side: int) -> QImage:
    image = QImage(side, side, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    found = DRAWINGS.get(name)
    if found is None:
        return image
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    found.draw(painter, side, frame % found.frames, level, tuple(QColor(c) for c in colours))
    painter.end()
    return image


@functools.lru_cache(maxsize=256)
def _kept(name: str, frame: int, level: int, colours: tuple[str, ...], side: int) -> QImage:
    return _paint(name, frame, level, colours, side)


def frame_image(name: str, frame: int, level: int, colours: tuple[str, ...], side: int) -> QImage:
    found = DRAWINGS.get(name)
    if found is not None and found.cached:
        return _kept(name, frame % found.frames, level, colours, side)
    return _paint(name, frame, level, colours, side)


class LiveProvider(QQuickImageProvider):
    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image)

    def requestImage(self, live_id: str, size: QSize, requested: QSize) -> QImage:
        name, frame, level, colours = parse(live_id)
        side = max(1, min(requested.width() if requested.width() > 0 else 64, 2048))
        return frame_image(name, frame, level, colours, side)


class Live(QObject):
    """The one clock of the living elements (`time`, ms): it steps at the highest rate any element that goes and is
    seen asks for, and stands when none goes."""

    timeChanged = Signal()

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._effects = QQuickWindow.sceneGraphBackend() != "software"  # as Theme.effects: fixed for the run
        self._start = time.monotonic()
        self._time = 0
        self._rates: Counter[int] = Counter()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._step)

    def _step(self) -> None:
        self._time = int((time.monotonic() - self._start) * 1000)
        self.timeChanged.emit()

    @Slot(int, bool)
    def going(self, fps: int, yes: bool) -> None:
        """An element at `fps` began (True) or stopped (False) going where it is seen."""
        self._rates[fps] += 1 if yes else -1
        self._rates = +self._rates  # those that went to 0 leave
        if not self._rates:
            self._timer.stop()
            return
        interval = max(1, round(1000 / max(self._rates)))
        if self._timer.interval() != interval or not self._timer.isActive():
            self._timer.start(interval)

    @Property(int, notify=timeChanged)
    def time(self) -> int:
        return self._time

    @Slot(str, result=int)
    def fps(self, name: str) -> int:
        """The place's rate: the processor's, or graphics' (Design.md, Д10.0)."""
        return RATES.get(name, DEFAULT_RATE)[self._effects]

    @Slot(str, result=int)
    def frames(self, name: str) -> int:
        return DRAWINGS[name].frames if name in DRAWINGS else 1

    @Slot(str, result=int)
    def still(self, name: str) -> int:
        return DRAWINGS[name].still if name in DRAWINGS else 0
