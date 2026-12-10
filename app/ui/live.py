"""«Живые элементы» (Design.md, Д10): drawings simpler drawn by code than built of items - the orb of a picture or a
video being made, the glowing figure of a scene being reshot, the dots of a wait - served to QML as frames,
image://live/<name>/<frame>[/<level>]?<colour>-<colour>…, and the one clock that steps them (`Live`).

A drawing is a function painting one frame of a square with QPainter (`draw(painter, side, frame, level, colours)`),
its count of frames and the frame it rests on. Frames that come round again and again (the dots) are drawn once and
taken from memory (`cached`); the orb's, a turn of twelve seconds, are not kept. The dots of a wait (Д10.3) stand
before a word that ends in «…».

The clock: an element that goes and is seen tells `Live.going(fps, True)`; the clock steps at the highest rate any
element asks and stands when none goes - the window hidden, minimized, the element not shown, less motion asked
(LiveImage.qml). Its `time` is milliseconds of the clock: a drawing's frame is that time at the drawing's own speed
(the orb turns once in twelve seconds whether the window shows 12 of its frames a second or 30). Each rate is the
place's: fewer frames when the processor draws the window, more when graphics do (`Theme.effects`, Д7.1) - RATES.
Rendered by the CPU, as the scenes are; nothing of it runs on Qt's render thread (Д6.8).
"""

from __future__ import annotations

import functools
import itertools
import math
import random
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Property, QObject, QPointF, QRectF, QSize, Qt, QTimer, Signal, Slot
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtQuick import QQuickImageProvider, QQuickWindow

# draw(painter, side, frame, level, colours, more): `more` - the numbers after the level, the drawing's own
Draw = Callable[[QPainter, int, int, int, tuple[QColor, ...], tuple[int, ...]], None]


@dataclass(frozen=True)
class Drawing:
    draw: Draw
    frames: int
    still: int = 0  # the frame it rests on: not going, less motion asked
    cached: bool = False  # its frames come round again and again: drawn once
    speed: int = 10  # its own frames a second - its time; how often the window shows one is the clock's rate


DRAWINGS: dict[str, Drawing] = {}
# frames a second by place (Design.md, Д10.0): (the processor draws the window, graphics draw it)
# the orb under the mouse: "orb-touched" - its particles answer the cursor, more often; "breath" - the glow of a
# button whose work has no percent (ProgressButton)
RATES = {"orb": (12, 30), "orb-touched": (24, 30), "figure": (10, 30), "dots": (11, 11), "breath": (12, 30)}
DEFAULT_RATE = (10, 30)


def drawing(name: str, frames: int, *, still: int = 0, cached: bool = False, speed: int = 10) -> Callable[[Draw], Draw]:
    """Registers a function as the drawing `name`: `frames` of it at `speed` a second make its loop."""

    def register(draw: Draw) -> Draw:
        DRAWINGS[name] = Drawing(draw, frames, still, cached, speed)
        return draw

    return register


def _number(bit: str) -> int | None:
    return int(bit) if bit.lstrip("-").isdigit() else None


def parse(live_id: str) -> tuple[str, int, int, tuple[str, ...], tuple[int, ...]]:
    """`orb/12/40/7/55?b8a4e3-f3ede2` -> ("orb", 12, 40, ("#b8a4e3", "#f3ede2"), (7, 55)); no level - -1; no colours -
    grey; the numbers after the level are the drawing's own (a word that is no number - -1)."""
    path, _, colours = live_id.partition("?")
    bits = path.split("/")
    numbers = [_number(b) for b in bits[1:3]] + [None, None]
    frame = numbers[0] if numbers[0] is not None else 0
    level = numbers[1] if numbers[1] is not None else -1
    more = tuple(n if (n := _number(b)) is not None else -1 for b in bits[3:])
    shades = tuple("#" + c for c in colours.split("-") if len(c) in (6, 8)) or ("#888888",)
    return bits[0], frame, level, shades, more


def _paint(name: str, frame: int, level: int, colours: tuple[str, ...], side: int, more: tuple[int, ...]) -> QImage:
    image = QImage(side, side, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    found = DRAWINGS.get(name)
    if found is None:
        return image
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    found.draw(painter, side, frame % found.frames, level, tuple(QColor(c) for c in colours), more)
    painter.end()
    return image


@functools.lru_cache(maxsize=1536)  # the dots: their loops (164 frames), three sizes, two themes
def _kept(name: str, frame: int, level: int, colours: tuple[str, ...], side: int, more: tuple[int, ...]) -> QImage:
    return _paint(name, frame, level, colours, side, more)


def frame_image(
    name: str, frame: int, level: int, colours: tuple[str, ...], side: int, more: tuple[int, ...] = ()
) -> QImage:
    found = DRAWINGS.get(name)
    if found is not None and found.cached:
        return _kept(name, frame % found.frames, level, colours, side, more)
    return _paint(name, frame, level, colours, side, more)


class LiveProvider(QQuickImageProvider):
    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image)

    def requestImage(self, live_id: str, size: QSize, requested: QSize) -> QImage:
        name, frame, level, colours, more = parse(live_id)
        side = max(1, min(requested.width() if requested.width() > 0 else 64, 2048))
        return frame_image(name, frame, level, colours, side, more)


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

    @Property(float, constant=True)
    def orbRoom(self) -> float:
        """The orb's picture in its own squares (ORB_ROOM): WorkOrb.qml lays it so, the orb in its middle."""
        return ORB_ROOM

    @Slot(str, result=int)
    def still(self, name: str) -> int:
        return DRAWINGS[name].still if name in DRAWINGS else 0


# ---- the orb (Д10.1, Д10.1б): the work on a picture or a video -------------------------------------------------------
# A ball of points, lit from one edge (a crescent of cream), points straying round it; it turns once in twelve seconds
# and breathes every three. Inside, particles fill it from the bottom up to the work's percent, and the percent itself
# and the mark under it (a camera, a picture) are made of particles - the user's word: «проценты… и значок камеры нужно
# сделать из этих маленьких частиц». A figure that changes gathers from the ball's points (`more`: how far, 0-20, and
# the percent before); the ones that stay, stay. The particles answer the mouse: near the cursor they give way, a press
# opens them wider there - where the cursor is - and they spring back (the user, 2026-12-10: «при наведение и нажатие
# оно раскрывается не тому адрессу» - a press threw them out from the ball's middle, wherever the cursor was). A model
# loading - no percent: a ring circles, the mark in it. It did not come out: the points settle at the bottom. Each
# colour's points are drawn by one call (drawPoints with a round pen).
# The picture is ORB_ROOM times the orb's own square, the orb in its middle (WorkOrb.qml lays it so): the points the
# mouse moves fly past the orb's square and were cut at its edge - «при расширение оно как будто в рамке».

ORB_TURN = 360  # frames of one turn: twelve seconds at the orb's 30 a second
ORB_ROOM = 1.5  # the picture's side in the orb's own squares
ORB_RADIUS = 0.36 / ORB_ROOM  # of the picture's side: 0.36 of the orb's square, as it was
ORB_SHELL = (1800, 3600)  # points of the ball: the processor draws the window, graphics draw it
ORB_INSIDE = (600, 1200)
ORB_STRAYS = 60
LOADING, FAILED = -1, -2  # the orb's levels besides a percent
GATHERED = 20  # `more[0]`: the figures gathered, of 20
_GOLDEN = math.pi * (3 - math.sqrt(5))
_TILT = math.radians(18)
_LIGHT = (lambda x, y, z: (x / (n := math.sqrt(x * x + y * y + z * z)), y / n, z / n))(-0.86, -0.38, -0.2)
# the marks, in the icons' 24 units (app/ui/icons.py): their lines are dotted
MARKS = {
    "video": (("rect", 3, 6.5, 12.5, 11, 2), ("line", (15.5, 10.5), (21, 7.3), (21, 16.7), (15.5, 13.5))),
    "image": (("rect", 4, 5, 16, 14, 2), ("circle", 9, 10, 1.6), ("line", (4.5, 17.5), (9.5, 12.5), (13.5, 16.5),
                                                                       (15.5, 14.5), (19.5, 18.5))),
}  # fmt: skip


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
            rnd.uniform(1.1, 1.4),
            rnd.uniform(0, 2 * math.pi),
            rnd.uniform(-0.8, 0.8),
            rnd.choice((-1, 1)) * rnd.uniform(0.4, 1.2),
        )
        for _ in range(ORB_STRAYS)
    )


def _pitch(side: int) -> float:
    """The particles' spacing in the figures and the mark: a dot and a gap."""
    return side / (200 * ORB_ROOM) * 2.7


def _sampled(path: QPainterPath, pitch: float) -> list[tuple[float, float]]:
    """The points of a grid of `pitch` within a filled shape."""
    box, out = path.boundingRect(), []
    y = box.top() + pitch / 2
    while y < box.bottom():
        x = box.left() + pitch / 2
        while x < box.right():
            if path.contains(QPointF(x, y)):
                out.append((x, y))
            x += pitch
        y += pitch
    return out


@functools.lru_cache(maxsize=64)
def _figures(words: str, side: int) -> tuple[tuple[tuple[float, float], ...], ...]:
    """The percent's characters as particles, each its own group (a figure that changes gathers anew, the others stay),
    in pixels of a square of `side`, a little above its middle."""
    radius, pitch = side * ORB_RADIUS, _pitch(side)
    font = QFont("Inter")
    font.setPixelSize(max(8, round(radius * 0.6)))
    font.setWeight(QFont.Weight.DemiBold)
    metrics = QFontMetricsF(font)
    width = metrics.horizontalAdvance(words)
    left, base = side / 2 - width / 2, side / 2 - radius * 0.1 + metrics.capHeight() / 2
    out = []
    for i, letter in enumerate(words):
        path = QPainterPath()
        path.addText(left + metrics.horizontalAdvance(words[:i]), base, font, letter)
        out.append(tuple(_sampled(path, pitch)))
    return tuple(out)


@functools.lru_cache(maxsize=16)
def _mark(name: str, side: int, low: bool) -> tuple[tuple[float, float], ...]:
    """The mark's lines dotted, 24 units across a third of the ball; under the figures (`low`) or in the middle."""
    radius, pitch = side * ORB_RADIUS, _pitch(side) * 0.9
    unit = radius * 0.62 / 24
    left, top = side / 2 - 12 * unit, side / 2 + (radius * 0.44 if low else 0) - 12 * unit
    lines: list[list[tuple[float, float]]] = []
    for shape in MARKS.get(name, ()):
        if shape[0] == "rect":
            _kind, x, y, w, h, r = shape
            path = QPainterPath()
            path.addRoundedRect(QRectF(x, y, w, h), r, r)
            lines += [[(q.x(), q.y()) for q in poly] for poly in path.toSubpathPolygons()]
        elif shape[0] == "circle":
            _kind, x, y, r = shape
            lines.append([(x + r * math.cos(a / 8 * math.pi), y + r * math.sin(a / 8 * math.pi)) for a in range(17)])
        else:
            lines.append(list(shape[1:]) + ([shape[1]] if name == "video" else []))
    out: list[tuple[float, float]] = []
    for line in lines:
        points = [(left + x * unit, top + y * unit) for x, y in line]
        carry = 0.0
        for (ax, ay), (bx, by) in itertools.pairwise(points):
            length = math.hypot(bx - ax, by - ay)
            at = carry
            while at < length:
                out.append((ax + (bx - ax) * at / length, ay + (by - ay) * at / length))
                at += pitch
            carry = at - length
    return tuple(out)


def _mixed(a: QColor, b: QColor, t: float, alpha: float) -> QColor:
    t = min(1.0, max(0.0, t))
    return QColor.fromRgbF(
        a.redF() + (b.redF() - a.redF()) * t,
        a.greenF() + (b.greenF() - a.greenF()) * t,
        a.blueF() + (b.blueF() - a.blueF()) * t,
        min(1.0, max(0.0, alpha)),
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


def _words(level: int) -> str:
    return f"{level}%" if level >= 0 else ""


@drawing("orb", ORB_TURN, speed=30)
def orb(
    painter: QPainter, side: int, frame: int, level: int, colours: tuple[QColor, ...], more: tuple[int, ...]
) -> None:
    """`level`: the work's percent 0-100; LOADING - the particles circle inside; FAILED - the points settled at the
    bottom. colours: the points, the lit edge and the figures (the error's colour, failed). `more`: the figures gathered
    (0-20), the percent before (or -1), the mark ("video" 1, "image" 2, none 0), the cursor's place in hundredths of the
    picture (x, y; -1 - not over it), the press thrown (0-20). `side`: the picture's - ORB_ROOM of the orb's square."""
    gathered, before, mark, aim_x, aim_y, thrown = (tuple(more) + (GATHERED, -1, 0, -1, -1, 0)[len(more) :])[:6]
    dot, lit = colours[0], colours[1] if len(colours) > 1 else colours[0]
    middle, unit = side / 2, side / (200 * ORB_ROOM)  # the dots' widths are for an orb of 200 pixels
    radius = side * ORB_RADIUS * (1 + 0.02 * math.sin(2 * math.pi * frame / 90))  # it breathes every three seconds
    shell = _shell(ORB_SHELL[_effects()])
    if level == FAILED:  # settled: a low heap at the bottom, dim
        heap = [
            QPointF(
                middle + radius * 1.08 * x,
                middle + radius * (0.9 - 0.32 * (1 + y) / 2 * math.sqrt(max(0.0, 1 - x * x))),
            )
            for x, y, _z in shell
        ]
        _points(painter, heap, _mixed(dot, dot, 0, 0.45), 1.2 * unit)
        return

    # the mouse: near the cursor the points give way; a press opens them wider there, each thrown its own way off.
    # A press with no cursor over the orb (a finger): from the ball's middle
    thrown_by = max(0, thrown) / 20
    reach = radius * (0.5 + 0.7 * thrown_by)
    aim = (side * aim_x / 100, side * aim_y / 100) if aim_x >= 0 and aim_y >= 0 else None
    if aim is None and thrown_by:
        aim = (middle, middle)

    def moved(x: float, y: float, i: int) -> QPointF:
        if aim is not None:
            dx, dy = x - aim[0], y - aim[1]
            far = math.hypot(dx, dy)
            if far < reach:
                own = 0.55 + 0.45 * ((i * 2654435761) % 997) / 997
                push = (1 - far / reach) ** 2 * radius * (0.24 + 0.6 * thrown_by * own)
                far = far or 1.0
                x, y = x + dx / far * push, y + dy / far * push
        return QPointF(x, y)

    turn = 2 * math.pi * frame / ORB_TURN
    cos_t, sin_t, cos_a, sin_a = math.cos(turn), math.sin(turn), math.cos(_TILT), math.sin(_TILT)
    lx, ly, lz = _LIGHT
    back: dict[int, list[QPointF]] = {}
    front: dict[int, list[QPointF]] = {}
    seen: list[tuple[float, float]] = []  # the ball's points on the square: where a figure's particles come from
    for i, (x, y, z) in enumerate(shell):
        rx, rz = x * cos_t + z * sin_t, z * cos_t - x * sin_t
        ry, rz = y * cos_a - rz * sin_a, y * sin_a + rz * cos_a
        shade = min(5, int(max(0.0, rx * lx + ry * ly + rz * lz) * 6))
        sx, sy = middle + radius * rx, middle + radius * ry
        seen.append((sx, sy))
        (front if rz > 0 else back).setdefault(shade, []).append(moved(sx, sy, i))
    for shade, points in sorted(back.items()):
        _points(painter, points, _mixed(dot, lit, (shade / 5) ** 1.5, 0.12 + 0.05 * shade), 0.85 * unit)

    inside: list[QPointF] = []
    if level == LOADING:  # a model loads: a ring of particles circles round the mark
        spin = 3 * turn
        for i in range(72):
            a = spin + 2 * math.pi * i / 72
            px = middle + radius * 0.62 * math.cos(a)
            py = middle + radius * (0.2 * math.sin(a) - 0.04 * math.sin(2 * a + turn))
            inside.append(moved(px, py, i))
        _points(painter, inside, _mixed(dot, lit, 0.35, 0.8), 1.6 * unit)
    elif level >= 0:  # the work's percent: particles fill it from the bottom up to the line, faint behind the figures
        line = 1 - 2 * min(100, level) / 100  # -1 at the top, 1 at the bottom
        swirl = 0.5 * turn
        cos_s, sin_s = math.cos(swirl), math.sin(swirl)
        for i, (x, y, z) in enumerate(_inside(ORB_INSIDE[_effects()])):
            if y >= line:
                inside.append(moved(middle + radius * (x * cos_s + z * sin_s), middle + radius * y, i))
        _points(painter, inside, _mixed(dot, lit, 0.15, 0.5), 1.5 * unit)

    for shade, points in sorted(front.items()):
        _points(painter, points, _mixed(dot, lit, (shade / 5) ** 1.4, 0.34 + 0.12 * shade), 1.25 * unit)

    # the figures and the mark, of particles; a character that is new gathers from the ball's points
    ease = 1 - (1 - min(GATHERED, max(0, gathered)) / GATHERED) ** 3
    words, was = _words(level), _words(before)
    glyphs: list[QPointF] = []
    count = len(seen)
    for c, group in enumerate(_figures(words, side) if words else ()):
        stays = len(was) == len(words) and was[c] == words[c]
        for k, (tx, ty) in enumerate(group):
            if not stays and ease < 1:
                sx, sy = seen[(c * 131 + k * 37) % count]
                tx, ty = sx + (tx - sx) * ease, sy + (ty - sy) * ease
            glyphs.append(moved(tx, ty, c * 1000 + k))
    name = {1: "video", 2: "image"}.get(mark, "")
    for k, (tx, ty) in enumerate(_mark(name, side, bool(words)) if name else ()):
        if ease < 1 and not was:  # first seen, or from loading: the mark gathers too
            sx, sy = seen[(k * 53) % count]
            tx, ty = sx + (tx - sx) * ease, sy + (ty - sy) * ease
        glyphs.append(moved(tx, ty, 5000 + k))
    _points(painter, glyphs, _mixed(lit, lit, 0, 0.95), 1.9 * unit)

    near: list[QPointF] = []
    far: list[QPointF] = []
    for i, (distance, start, height, pace) in enumerate(_strays()):
        a = start + pace * turn
        point = moved(middle + radius * distance * math.cos(a), middle + radius * (height + 0.08 * math.sin(a)), i)
        (near if math.sin(a) > 0 else far).append(point)
    _points(painter, far, _mixed(dot, lit, 0, 0.35), 1.3 * unit)
    _points(painter, near, _mixed(dot, lit, 0.4, 0.8), 1.9 * unit)


# ---- the dots of a wait (Д10.3, Д10.3б): before a word that ends in «…» -------------------------------------------
# As the user's example (a dot-matrix loader, its presets frame by frame): soft round dots in the colours of the wheel
# (Theme.rainbow), each lit dot with a soft glow; unlit places are dark. Three kinds, each a loop that comes round
# (drawn once):
# - "ring", the example's bubble: twenty dots round a rounded square, the wheel's colours going round them, a bright
#   spark at their head and a short dim gap behind it (a short wait: reads, checks, saves);
# - "wave", its pendulum wave: seven columns, a dot in each swinging up and down with a fading trail, each column a
#   little quicker than the one before - from a line into waves and back (it looks round: searches, asks a site);
# - "lava", its lava lamp: a narrow column where a pink drop and an orange one rise and sink and melt into one another
#   (a model thinks: a plan, a draft, an edit).
# Colours: the wheel's, then the spark's (the text's: cream in the dark, ink in the light).

DOTS = 7  # the matrix is 7 x 7 places (the lava's column 4 of them wide)
RING = [(c, 0) for c in range(1, 6)] + [(6, r) for r in range(1, 6)]
RING += [(c, 6) for c in range(5, 0, -1)] + [(0, r) for r in range(5, 0, -1)]  # round the square, its corners cut
DOTS_FRAMES = {"ring": len(RING), "wave": 96, "lava": 48}
DOTS_SPEED = 11  # its step ~90 ms (Design.md, Д10.3)
# the frame each stands on when less motion is asked (and in the shots): one that shows its kind - the wave an arc,
# not its first frame's flat line on the bottom; the lava its two drops apart
DOTS_STILL = {"ring": 0, "wave": 8, "lava": 12}
PENDULUM = 3  # the first column swings 3 times in the wave's loop, each next one once more


def _dots_light(kind: str, frame: int) -> dict[tuple[float, float], tuple[float, float]]:
    """The lit dots of this frame: place (column, row) -> (how lit, 0-1; its colour along the wheel, 0-1, or -1 for
    the spark)."""
    frames = DOTS_FRAMES[kind]
    lit: dict[tuple[float, float], tuple[float, float]] = {}
    if kind == "ring":
        count = len(RING)
        for i, place in enumerate(RING):
            behind = (frame - i) % count  # 0 - the head, then the dots it has passed
            if behind == 0:
                lit[place] = (1.0, -1.0)
            elif behind not in (1, 2):  # the short gap just behind the spark
                lit[place] = (0.85, ((i - frame) % count) / count)
            else:
                lit[place] = (0.12, ((i - frame) % count) / count)
    elif kind == "wave":
        for c in range(DOTS):
            for back, light in ((2, 0.2), (1, 0.45), (0, 1.0)):  # the trail, then the dot
                swing = 2 * math.pi * (PENDULUM + c) * (frame - back) / frames
                row = round((DOTS - 1) / 2 * (1 + math.cos(swing)))  # all at the bottom when the loop begins
                if light > lit.get((c, row), (0.0, 0.0))[0]:
                    lit[(c, row)] = (light, c / DOTS)
    else:  # lava: two drops in a column four wide, rising and sinking out of step; where they meet they melt
        t = 2 * math.pi * frame / frames
        drops = ((3.0 + 2.4 * math.sin(t), 0.0), (3.0 - 2.4 * math.sin(t + 0.9), 1 / 8))  # pink, then orange
        for c in range(4):
            for r in range(DOTS):
                fields = [math.exp(-(((c - 1.5) / 1.7) ** 2 + ((r - y) / 0.95) ** 2) / 2) for y, _hue in drops]
                total = sum(fields)
                hue = sum(f * h for f, (_y, h) in zip(fields, drops, strict=True)) / total if total else 0.0
                lit[(c + 1.5, r)] = (min(1.0, total) if total > 0.3 else 0.1, hue)  # the column's unlit dots dim
    return lit


def _wheel(colours: tuple[QColor, ...], at: float) -> QColor:
    """The colour `at` (0-1) along the wheel's colours, blended between two."""
    wheel = colours[:-1] if len(colours) > 2 else colours
    spot = (at % 1.0) * len(wheel)
    first = int(spot) % len(wheel)
    return _mixed(wheel[first], wheel[(first + 1) % len(wheel)], spot - int(spot), 1.0)


def _dots(kind: str) -> Draw:
    def draw(
        painter: QPainter, side: int, frame: int, level: int, colours: tuple[QColor, ...], more: tuple[int, ...]
    ) -> None:
        pitch = side / DOTS
        radius = pitch * 0.36
        spark = colours[-1]
        painter.setPen(Qt.PenStyle.NoPen)
        for (c, r), (light, at) in sorted(_dots_light(kind, frame).items()):
            colour = spark if at < 0 else _wheel(colours, at)
            centre = QPointF((c + 0.5) * pitch, (r + 0.5) * pitch)
            if light > 0.4:  # a soft glow round a lit dot
                glow = QColor(colour)
                glow.setAlphaF(0.22 * light)
                painter.setBrush(glow)
                painter.drawEllipse(centre, radius * 1.75, radius * 1.75)
            colour = QColor(colour)
            colour.setAlphaF(min(1.0, 0.15 + 0.85 * light))
            painter.setBrush(colour)
            painter.drawEllipse(centre, radius, radius)

    return draw


for _kind, _frames in DOTS_FRAMES.items():
    drawing(f"dots-{_kind}", _frames, still=DOTS_STILL[_kind], cached=True, speed=DOTS_SPEED)(_dots(_kind))


# ---- the glowing figure (Д10.5, Д10.5в): a scene reshot, a video improved ------------------------------------------
# The user's own figure (their files: prism-tunnel.js and its SPEC.md, after a piece by Zach Lieberman), moved from a
# web page's canvas to frames drawn by the processor. A wireframe cube - 8 vertices, 12 edges - turning in space and
# seen in perspective, four more copies of it behind, «echoes», each farther, smaller and dimmer: a mirror tunnel. It
# breathes between «far» (nearly face-on: nested squares, the echoes, a cool haze) and «near» (nearly corner-on: one
# large «Y» over a warm core, the echoes faded). Edges are lit in part - short ticks at the vertices growing into
# whole edges and back; an echo's whole edges beaded. The glow is three layers: thick copies of the lines drawn small
# and spread wide (their blur), warm and cyan copies a little out and in (a coloured fringe), flares at the vertices;
# the light's colours - a warm core, a teal haze, a violet and blue fringe and a faint ring; and a fade to nothing by
# the square's edge - their darkening of the edges: here the figure lies over a dimmed frame, so no dark ground and no
# dark square of its own. No button of its own: «less motion» stands it, as every living element. Their timings, each
# period rounded (by at most 6 %) to come round a whole number of times in the loop of 126 s: it wraps without a jump.

FIGURE_SPEED = 30  # its frames a second of time; the processor's clock shows 10 of them (RATES)
FIGURE_LOOP = 126_000  # ms: fourteen of its far-near cycles
FIGURE_CYCLE = 9_000  # far, eased into near, near, eased back
FIGURE_DWELL, FIGURE_TRANSITION = 3_300, 1_200
# how many times each turns in the loop: the far phase's yaw (9.7 s) and pitch (12.3 s), the near phase's spin (14 s)
# and tilt (11 s), the camera's roll (17 s), its sway (5.3 / 7.1 s), the edges' pulse (6 s)
FIGURE_TURNS = {"far_yaw": 13, "far_pitch": 10, "spin": 9, "tilt": 11, "roll": 7, "sway_x": 24, "sway_y": 18,
                "edges": 21}  # fmt: skip
FIGURE_STILL = 1_600  # less motion asked: deep in the far phase
CUBE = [((i & 1) * 2 - 1, (i >> 1 & 1) * 2 - 1, (i >> 2 & 1) * 2 - 1) for i in range(8)]
CUBE_EDGES = [(a, b) for a in range(8) for b in range(a + 1, 8) if a ^ b in (1, 2, 4)]
ECHOES = 5
ECHO_DEPTH, ECHO_LAG, ECHO_FALLOFF, NEAR_ECHO_FADE = 1.42, 90, 0.72, 0.15
Z_FAR, Z_NEAR, NEAR_CLIP = 4.2, 3.5, 0.25  # the eye's distance in halves of the cube's side
FOCAL = 0.7  # x the square's side (theirs 0.8 of a wide page's height: here the near «Y» stays inside the square)
TICK, NEAR_TICK = 0.14, 0.07  # the least lit at each end of an edge; near, the edges away from the front vertex
CORNER_PITCH = math.atan(1 / math.sqrt(2))  # a vertex faces the eye
PRISM = ("#f0a26e", "#7fa29c", "#3e7fb4", "#8a6fd1", "#8fe3ff")  # warm, haze, cool, violet, cyan: their tokens


def _eased(t: float) -> float:
    """In and out, cubic: theirs, cubic-bezier(0.65, 0, 0.35, 1)."""
    return 4 * t * t * t if t < 0.5 else 1 - (2 - 2 * t) ** 3 / 2


def _nearness(ms: float) -> float:
    """0 far (the tunnel), 1 near (one form): held, eased in, held, eased back."""
    p = ms % FIGURE_CYCLE
    if p < FIGURE_DWELL:
        return 0.0
    if p < FIGURE_DWELL + FIGURE_TRANSITION:
        return _eased((p - FIGURE_DWELL) / FIGURE_TRANSITION)
    if p < 2 * FIGURE_DWELL + FIGURE_TRANSITION:
        return 1.0
    return 1 - _eased((p - 2 * FIGURE_DWELL - FIGURE_TRANSITION) / FIGURE_TRANSITION)


def _swing(name: str, ms: float, shift: float = 0.0) -> float:
    return math.sin(2 * math.pi * FIGURE_TURNS[name] * ms / FIGURE_LOOP + shift)


def _smooth(e0: float, e1: float, x: float) -> float:
    t = min(1.0, max(0.0, (x - e0) / (e1 - e0)))
    return t * t * (3 - 2 * t)


@dataclass
class CubeLayer:
    """One copy of the cube in the square's pixels: how bright, its lit pieces of edges (pairs of points), solid and
    beaded, and its vertices."""

    alpha: float
    solid: list[tuple[QPointF, QPointF]]
    beaded: list[tuple[QPointF, QPointF]]
    vertices: list[QPointF]


LEAN_YAW, LEAN_PITCH, LEAN_SHIFT, LEAN_ECHO = 0.6, 0.45, 0.03, 0.12  # the cube after the mouse: radians, of the side


def _cube(
    ms: float, side: int, scale: float = 1.0, lean: tuple[float, float] = (0.0, 0.0), pressed: float = 0.0
) -> tuple[float, QPointF, list[CubeLayer]]:
    """The cube and its echoes at `ms`, front (0) to back; how near (0-1) and where the middle is. `lean`: where the
    mouse is from the square's middle, -1..1 each way - the cube turns its front after it (the echoes each a little
    less: they trail) and shifts a little that way; `pressed`, 0-1: held down, it comes near. The user's word,
    2026-12-10: «у куба нет интерактивности» - their own files have none, their answer: it turns after the mouse."""
    n = _nearness(ms)
    n += (1 - n) * min(1.0, max(0.0, pressed))
    focal = FOCAL * side * scale
    middle = QPointF(
        side / 2 + 0.015 * side * _swing("sway_x", ms) + LEAN_SHIFT * side * lean[0],
        side / 2 + 0.015 * side * _swing("sway_y", ms, 1.3) + LEAN_SHIFT * side * lean[1],
    )
    roll = math.radians(20) * _swing("roll", ms)
    cr, sr = math.cos(roll), math.sin(roll)
    z_base = Z_FAR + (Z_NEAR - Z_FAR) * n

    def seen(p: tuple[float, float, float]) -> QPointF:
        px, py = focal * p[0] / p[2], -focal * p[1] / p[2]
        return QPointF(middle.x() + px * cr - py * sr, middle.y() + px * sr + py * cr)

    def along(a, b, t):
        return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)

    layers = []
    for i in range(ECHOES):
        te = ms - i * ECHO_LAG
        yaw = 0.5 * _swing("far_yaw", te) * (1 - n) + (math.pi / 4 + 0.35 * _swing("spin", te)) * n
        pitch = 0.35 * _swing("far_pitch", te, 0.8) * (1 - n) + (-CORNER_PITCH + 0.2 * _swing("tilt", te)) * n
        trails = 1 - LEAN_ECHO * i
        yaw -= LEAN_YAW * lean[0] * trails  # its front goes where the mouse is: right of the middle - to the right
        pitch -= LEAN_PITCH * lean[1] * trails  # under the middle - down
        cy, sy, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)
        depth = z_base * ECHO_DEPTH**i
        points = []
        for x, y, z in CUBE:
            x1, z1 = x * cy + z * sy, -x * sy + z * cy
            points.append((x1, y * cp - z1 * sp, y * sp + z1 * cp + depth))
        front = min(range(8), key=lambda k: points[k][2])
        solid, beaded = [], []
        for e, (a, b) in enumerate(CUBE_EDGES):
            lit = TICK + (0.5 - TICK) * _smooth(-0.2, 0.7, math.sin(
                2 * math.pi * FIGURE_TURNS["edges"] * te / FIGURE_LOOP + e * 2.399 + i * 0.9))  # fmt: skip
            if i == 0:
                lit += ((0.5 if front in (a, b) else NEAR_TICK) - lit) * n
            for s0, s1 in [(0.0, 1.0)] if lit > 0.499 else [(0.0, lit), (1 - lit, 1.0)]:
                p, q = along(points[a], points[b], s0), along(points[a], points[b], s1)
                if p[2] < NEAR_CLIP and q[2] < NEAR_CLIP:
                    continue
                if p[2] < NEAR_CLIP:
                    p = along(p, q, (NEAR_CLIP - p[2]) / (q[2] - p[2]))
                elif q[2] < NEAR_CLIP:
                    q = along(q, p, (NEAR_CLIP - q[2]) / (p[2] - q[2]))
                (beaded if i > 0 and lit > 0.45 else solid).append((seen(p), seen(q)))
        alpha = ECHO_FALLOFF**i * (1.0 if i == 0 else 1 + (NEAR_ECHO_FADE - 1) * n)
        layers.append(CubeLayer(alpha, solid, beaded, [seen(p) for p in points if p[2] >= NEAR_CLIP]))
    return n, middle, layers


def _blurred(image: QImage, radius: int = 2, passes: int = 2) -> QImage:
    """Their blur (2.2 pixels of the small glow), drawn: each pass the picture laid over itself shifted - across, then
    down - each copy a share of the light; two passes are near a Gaussian's softness."""
    for _ in range(passes):
        for across in (True, False):
            out = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
            out.fill(Qt.GlobalColor.transparent)
            p = QPainter(out)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
            p.setOpacity(1 / (2 * radius + 1))
            for d in range(-radius, radius + 1):
                p.drawImage(QPointF(d, 0) if across else QPointF(0, d), image)
            p.end()
            image = out
    return image


def _segments(pieces: list[tuple[QPointF, QPointF]], middle: QPointF, out: float = 1.0) -> QPainterPath:
    path = QPainterPath()
    for p, q in pieces:
        path.moveTo(middle + (p - middle) * out)
        path.lineTo(middle + (q - middle) * out)
    return path


@drawing("figure", FIGURE_LOOP * FIGURE_SPEED // 1000, still=FIGURE_STILL * FIGURE_SPEED // 1000, speed=FIGURE_SPEED)
def figure(
    painter: QPainter, side: int, frame: int, level: int, colours: tuple[QColor, ...], more: tuple[int, ...]
) -> None:
    """colours: the lines (cream in the dark theme, plum in the light), then the light's: warm, haze, cool, violet,
    cyan (Theme.prism); without them, theirs. `more`: the mouse from the square's middle in hundredths, -100..100
    across and down, and how far it is pressed, 0-20 (GlowFigure.qml) - the cube leans after it and comes near."""
    line = colours[0]
    warm, haze, cool, violet, cyan = colours[1:6] if len(colours) == 6 else tuple(QColor(c) for c in PRISM)
    dark = line.lightnessF() > 0.5  # light adds up on the dark theme's ground; on the light one it lies over it
    adding = (
        QPainter.CompositionMode.CompositionMode_Plus if dark else QPainter.CompositionMode.CompositionMode_SourceOver
    )
    strength = 1.0 if dark else 0.75
    ms = frame * 1000 / FIGURE_SPEED
    lean_x, lean_y, press = (*more, 0, 0, 0)[:3]
    n, middle, layers = _cube(ms, side, lean=(lean_x / 100, lean_y / 100), pressed=press / 20)

    def tint(colour: QColor, alpha: float) -> QColor:
        return _mixed(colour, colour, 0, alpha * strength)

    # the light: a warm core, a teal haze, a violet and blue fringe; a faint ring of the spectrum
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setCompositionMode(adding)
    radius = side * (0.7 + 0.15 * n) * 0.75
    bloom = QRadialGradient(middle, radius)
    for at, colour, alpha in ((0, warm, 0.38 + 0.34 * n), (0.22, warm, 0.24 + 0.26 * n), (0.45, haze, 0.26 + 0.04 * n),
                              (0.62, haze, 0.14), (0.74, violet, 0.1), (0.86, cool, 0.1), (1, cool, 0)):  # fmt: skip
        bloom.setColorAt(at, tint(colour, alpha))
    painter.setBrush(bloom)
    painter.drawRect(QRectF(0, 0, side, side))
    ring = QRadialGradient(middle, radius * 0.62 * 1.12, middle)
    for at, colour, alpha in ((0.7, warm, 0), (0.8, warm, 0.05 + 0.04 * n), (0.87, cyan, 0.045), (0.94, violet, 0.045),
                              (1, violet, 0)):  # fmt: skip
        ring.setColorAt(at, tint(colour, alpha))
    painter.setBrush(ring)
    painter.drawRect(QRectF(0, 0, side, side))

    # the lines' glow: thick copies drawn small - the line's, a warm one a little out, a cyan one a little in - and
    # flares at the vertices, then spread wide
    small = max(4, round(side / 6))
    glow = QImage(small, small, QImage.Format.Format_ARGB32_Premultiplied)
    glow.fill(Qt.GlobalColor.transparent)
    g = QPainter(glow)
    g.setRenderHint(QPainter.RenderHint.Antialiasing)
    g.scale(small / side, small / side)
    g.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
    for layer in layers:
        width = side * 0.028 * (1 + 0.7 * n if layer is layers[0] else 1)
        pieces = layer.solid + layer.beaded
        for colour, alpha, wide, out in ((line, 0.26, 1.0, 1.0), (warm, 0.24, 1.35, 1.035), (cyan, 0.2, 1.1, 0.965)):
            pen = QPen(tint(colour, layer.alpha * alpha), width * wide)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            g.setPen(pen)
            g.setBrush(Qt.BrushStyle.NoBrush)
            g.drawPath(_segments(pieces, middle, out))
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(tint(cyan, layer.alpha * 0.22))
        for vertex in layer.vertices:
            g.drawEllipse(vertex, side * 0.02, side * 0.02)
    g.end()
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.drawImage(QRectF(0, 0, side, side), _blurred(glow))

    # the lines themselves, back to front: ticks and whole edges, an echo's whole edges beaded, a dot at each vertex
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    px = min(2.0, max(0.7, side / 360))
    for layer in reversed(layers):
        width = px * ((1.3 + 0.6 * n) if layer is layers[0] else 1.05)
        for pieces, beads in ((layer.solid, False), (layer.beaded, True)):
            if pieces:
                pen = QPen(_mixed(line, line, 0, layer.alpha), width)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                if beads:
                    pen.setDashPattern([0.05, 2.6 / 1.05])
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(_segments(pieces, middle))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_mixed(line, line, 0, layer.alpha * 0.9))
        for vertex in layer.vertices:
            painter.drawEllipse(vertex, 1.5 * px, 1.5 * px)

    # by the square's edge everything fades to nothing
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    fade = QRadialGradient(QPointF(side / 2, side / 2), side / 2)
    fade.setColorAt(0.72, QColor(0, 0, 0, 255))
    fade.setColorAt(1, QColor(0, 0, 0, 0))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(fade)
    painter.drawRect(QRectF(0, 0, side, side))
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
