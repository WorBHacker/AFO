"""«Живые элементы» (Design.md, Д10): drawings simpler drawn by code than built of items - the orb of a picture or a
video being made, the glowing figure of a scene being reshot, the dots of a wait - served to QML as frames,
image://live/<name>/<frame>[/<level>]?<colour>-<colour>…, and the one clock that steps them (`Live`).

A drawing is a function painting one frame of a square with QPainter (`draw(painter, side, frame, level, colours)`),
its count of frames and the frame it rests on. Frames that come round again and again (the dots) are drawn once and
taken from memory (`cached`); the orb's, a turn of twelve seconds, are not kept.

The clock: an element that goes and is seen tells `Live.going(fps, True)`; the clock steps at the highest rate any
element asks and stands when none goes - the window hidden, minimized, the element not shown, less motion asked
(LiveImage.qml). Its `time` is milliseconds of the clock: a drawing's frame is that time at the drawing's own speed
(the orb turns once in twelve seconds whether the window shows 12 of its frames a second or 30). Each rate is the
place's: fewer frames when the processor draws the window, more when graphics do (`Theme.effects`, Д7.1) - RATES.
Rendered by the CPU, as the scenes are; nothing of it runs on Qt's render thread (Д6.8).
"""

from __future__ import annotations

import functools
import math
import random
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Property, QObject, QPointF, QSize, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF
from PySide6.QtQuick import QQuickImageProvider, QQuickWindow

Draw = Callable[[QPainter, int, int, int, tuple[QColor, ...]], None]


@dataclass(frozen=True)
class Drawing:
    draw: Draw
    frames: int
    still: int = 0  # the frame it rests on: not going, less motion asked
    cached: bool = False  # its frames come round again and again: drawn once
    speed: int = 10  # its own frames a second - its time; how often the window shows one is the clock's rate


DRAWINGS: dict[str, Drawing] = {}
# frames a second by place (Design.md, Д10.0): (the processor draws the window, graphics draw it)
RATES = {"orb": (12, 30), "figure": (10, 30), "dots": (11, 11)}
DEFAULT_RATE = (10, 30)


def drawing(name: str, frames: int, *, still: int = 0, cached: bool = False, speed: int = 10) -> Callable[[Draw], Draw]:
    """Registers a function as the drawing `name`: `frames` of it at `speed` a second make its loop."""

    def register(draw: Draw) -> Draw:
        DRAWINGS[name] = Drawing(draw, frames, still, cached, speed)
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
    def speed(self, name: str) -> int:
        """The drawing's own frames a second: its frame is the clock's time at that speed."""
        return DRAWINGS[name].speed if name in DRAWINGS else 10

    @Slot(str, result=int)
    def frames(self, name: str) -> int:
        return DRAWINGS[name].frames if name in DRAWINGS else 1

    @Slot(str, result=int)
    def still(self, name: str) -> int:
        return DRAWINGS[name].still if name in DRAWINGS else 0


# ---- the orb (Д10.1): the work on a picture or a video ---------------------------------------------------------------
# A ball of points, lit from one edge (a crescent of cream), a few points straying outside it; it turns once in twelve
# seconds and breathes every three. Inside, the work's particles fill it from the bottom up to its percent; while a
# model loads (no percent yet) they circle in the middle; when the work did not come out the points settle at the
# bottom. Each colour's points are drawn by one call (drawPoints with a round pen): ~1000 points a frame stay cheap.

ORB_TURN = 360  # frames of one turn: twelve seconds at the orb's 30 a second
ORB_SHELL = (700, 1500)  # points of the ball: the processor draws the window, graphics draw it
ORB_INSIDE = (260, 520)
ORB_STRAYS = 22
LOADING, FAILED = -1, -2  # the orb's levels besides a percent
_GOLDEN = math.pi * (3 - math.sqrt(5))
_TILT = math.radians(18)
_LIGHT = (lambda x, y, z: (x / (n := math.sqrt(x * x + y * y + z * z)), y / n, z / n))(-0.86, -0.38, -0.2)


@functools.lru_cache(maxsize=2)
def _shell(count: int) -> tuple[tuple[float, float, float], ...]:
    """Points spread evenly over a sphere: a Fibonacci lattice."""
    out = []
    for i in range(count):
        y = 1 - 2 * (i + 0.5) / count
        ring = math.sqrt(max(0.0, 1 - y * y))
        out.append((ring * math.cos(i * _GOLDEN), y, ring * math.sin(i * _GOLDEN)))
    return tuple(out)


@functools.lru_cache(maxsize=2)
def _inside(count: int) -> tuple[tuple[float, float, float], ...]:
    """Points within the ball (the same ones every run: the frames are the same)."""
    rnd = random.Random(1012)
    out = []
    while len(out) < count:
        x, y, z = rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(-1, 1)
        if x * x + y * y + z * z <= 0.8:
            out.append((x, y, z))
    return tuple(out)


@functools.lru_cache(maxsize=1)
def _strays() -> tuple[tuple[float, float, float, float], ...]:
    """Points outside the ball: their distance, where they start round, their height, their pace and way round."""
    rnd = random.Random(2512)
    return tuple(
        (
            rnd.uniform(1.12, 1.34),
            rnd.uniform(0, 2 * math.pi),
            rnd.uniform(-0.75, 0.75),
            rnd.choice((-1, 1)) * rnd.uniform(0.4, 1.2),
        )
        for _ in range(ORB_STRAYS)
    )


def _mixed(a: QColor, b: QColor, t: float, alpha: float) -> QColor:
    t = min(1.0, max(0.0, t))
    return QColor.fromRgbF(
        a.redF() + (b.redF() - a.redF()) * t,
        a.greenF() + (b.greenF() - a.greenF()) * t,
        a.blueF() + (b.blueF() - a.blueF()) * t,
        alpha,
    )


def _points(painter: QPainter, points: list[QPointF], colour: QColor, width: float) -> None:
    if points:
        pen = QPen(colour)
        pen.setWidthF(width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawPoints(QPolygonF(points))


def _effects() -> int:
    return int(QQuickWindow.sceneGraphBackend() != "software")


@drawing("orb", ORB_TURN, speed=30)
def orb(painter: QPainter, side: int, frame: int, level: int, colours: tuple[QColor, ...]) -> None:
    """`level`: the work's percent 0-100, filled from the bottom; LOADING - the particles circle inside; FAILED - the
    points settled at the bottom. colours: the points, the lit edge (the error's colour, failed)."""
    dot, lit = colours[0], colours[1] if len(colours) > 1 else colours[0]
    middle, unit = side / 2, side / 200  # the dots' widths are for an orb of 200 pixels
    radius = side * 0.36 * (1 + 0.02 * math.sin(2 * math.pi * frame / 90))  # it breathes every three seconds
    shell = _shell(ORB_SHELL[_effects()])
    if level == FAILED:  # settled: a low heap at the bottom, dim
        heap = [
            QPointF(
                middle + radius * 1.08 * x,
                middle + radius * (0.9 - 0.32 * (1 + y) / 2 * math.sqrt(max(0.0, 1 - x * x))),
            )
            for x, y, _z in shell
        ]
        _points(painter, heap, _mixed(dot, dot, 0, 0.5), 1.4 * unit)
        return
    turn = 2 * math.pi * frame / ORB_TURN
    cos_t, sin_t, cos_a, sin_a = math.cos(turn), math.sin(turn), math.cos(_TILT), math.sin(_TILT)
    lx, ly, lz = _LIGHT
    back: dict[int, list[QPointF]] = {}
    front: dict[int, list[QPointF]] = {}
    for x, y, z in shell:
        rx, rz = x * cos_t + z * sin_t, z * cos_t - x * sin_t
        ry, rz = y * cos_a - rz * sin_a, y * sin_a + rz * cos_a
        shade = min(5, int(max(0.0, rx * lx + ry * ly + rz * lz) * 6))
        (front if rz > 0 else back).setdefault(shade, []).append(QPointF(middle + radius * rx, middle + radius * ry))
    for shade, points in sorted(back.items()):
        _points(painter, points, _mixed(dot, lit, (shade / 5) ** 1.5, 0.14 + 0.06 * shade), 1.5 * unit)

    inside: list[QPointF] = []
    if level == LOADING:  # a model loads: a ring of particles circles in the middle
        spin = 3 * turn
        for i in range(48):
            a = spin + 2 * math.pi * i / 48
            rx, rz = 0.48 * math.cos(a), 0.48 * math.sin(a)
            inside.append(QPointF(middle + radius * rx, middle + radius * (0.16 * rz - 0.05 * math.sin(2 * a + turn))))
        _points(painter, inside, _mixed(dot, lit, 0.3, 0.95), 2.6 * unit)
    elif level >= 0:  # the work's percent: the particles fill it from the bottom up to the line
        line = 1 - 2 * min(100, level) / 100  # -1 at the top, 1 at the bottom
        swirl = 0.5 * turn
        cos_s, sin_s = math.cos(swirl), math.sin(swirl)
        for x, y, z in _inside(ORB_INSIDE[_effects()]):
            if y >= line:
                rx = x * cos_s + z * sin_s
                inside.append(QPointF(middle + radius * rx, middle + radius * y))
        _points(painter, inside, _mixed(dot, lit, 0.2, 0.95), 2.6 * unit)

    for shade, points in sorted(front.items()):
        _points(painter, points, _mixed(dot, lit, (shade / 5) ** 1.4, 0.38 + 0.124 * shade), 2.2 * unit)
    near: list[QPointF] = []
    far: list[QPointF] = []
    for distance, start, height, pace in _strays():
        a = start + pace * turn
        (near if math.sin(a) > 0 else far).append(
            QPointF(middle + radius * distance * math.cos(a), middle + radius * (height + 0.08 * math.sin(a)))
        )
    _points(painter, far, _mixed(dot, lit, 0, 0.35), 1.6 * unit)
    _points(painter, near, _mixed(dot, lit, 0.4, 0.8), 2.3 * unit)
