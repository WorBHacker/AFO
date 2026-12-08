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

    @Slot(str, result=int)
    def still(self, name: str) -> int:
        return DRAWINGS[name].still if name in DRAWINGS else 0


# ---- the orb (Д10.1, Д10.1б): the work on a picture or a video -------------------------------------------------------
# A ball of points, lit from one edge (a crescent of cream), points straying round it; it turns once in twelve seconds
# and breathes every three. Inside, particles fill it from the bottom up to the work's percent, and the percent itself
# and the mark under it (a camera, a picture) are made of particles - the user's word: «проценты… и значок камеры нужно
# сделать из этих маленьких частиц». A figure that changes gathers from the ball's points (`more`: how far, 0-20, and
# the percent before); the ones that stay, stay. The particles answer the mouse: near the cursor they give way, a press
# throws them out and they spring back. A model loading - no percent: a ring circles, the mark in it. It did not come
# out: the points settle at the bottom. Each colour's points are drawn by one call (drawPoints with a round pen).

ORB_TURN = 360  # frames of one turn: twelve seconds at the orb's 30 a second
ORB_RADIUS = 0.36  # of the square: room round the ball for the points that stray and the ones the mouse throws out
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
    return side / 200 * 2.7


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
    square (x, y; -1 - not over it), the press thrown (0-20)."""
    gathered, before, mark, aim_x, aim_y, thrown = (tuple(more) + (GATHERED, -1, 0, -1, -1, 0)[len(more) :])[:6]
    dot, lit = colours[0], colours[1] if len(colours) > 1 else colours[0]
    middle, unit = side / 2, side / 200  # the dots' widths are for an orb of 200 pixels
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

    # the mouse: near the cursor the points give way; a press throws them out from the middle
    reach = radius * 0.5
    aim = (side * aim_x / 100, side * aim_y / 100) if aim_x >= 0 and aim_y >= 0 else None
    throw = max(0, thrown) / 20 * radius * 0.45

    def moved(x: float, y: float, i: int) -> QPointF:
        if throw:
            dx, dy = x - middle, y - middle
            far = math.hypot(dx, dy) or 1.0
            push = throw * (0.55 + 0.45 * ((i * 2654435761) % 997) / 997)
            x, y = x + dx / far * push, y + dy / far * push
        if aim is not None:
            dx, dy = x - aim[0], y - aim[1]
            far = math.hypot(dx, dy)
            if far < reach:
                push = (1 - far / reach) ** 2 * radius * 0.24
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


# ---- the glowing figure (Д10.5, Д10.5б): a scene reshot, a video improved ------------------------------------------
# As the user's example frame by frame (their choice: its colours): thin light lines - one solid, one dotted, one
# thin - make a figure in space, seen in perspective as it turns: a tunnel of squares one behind another with the
# corners of a larger square marked round it; three arms from a middle, a bar across each end; a long beam with a bar
# across each end. Each figure stands, then flows into the next point by point, four seconds a figure. Where the lines
# turn a corner a point of light; between the lines and behind the moving ones faint planes of light; round all of it
# a large soft glow, warm in its middle and cooler outwards - the wheel's colours (radial gradients: blur drawn once).

FIGURE_POINTS = 64
FIGURE_TIME = 40  # frames of a figure at its 10 a second: four seconds
FIGURE_HOLD = 0.55  # of them it stands, then flows into the next
FIGURE_DEPTH = 2.6  # how far the eye is: the perspective


def _around(corners: list[tuple[float, float]], n: int = FIGURE_POINTS, closed: bool = True) -> tuple:
    """`n` points evenly along a polygon (closed) or a path (open)."""
    sides = list(zip(corners, corners[1:] + corners[:1], strict=True)) if closed else list(itertools.pairwise(corners))
    lengths = [math.dist(a, b) for a, b in sides]
    whole = sum(lengths)
    out = []
    for i in range(n):
        at = whole * i / n
        for k, ((a, b), length) in enumerate(zip(sides, lengths, strict=True)):
            if at <= length or k == len(sides) - 1:
                t = at / length if length else 0.0
                out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
                break
            at -= length
    return tuple(out)


def _polygon(sides: int, radius: float, turn: float) -> list[tuple[float, float]]:
    return [(radius * math.cos(turn + 2 * math.pi * k / sides), radius * math.sin(turn + 2 * math.pi * k / sides))
            for k in range(sides)]  # fmt: skip


def _arms(length: float, turn: float, bar: float) -> list[tuple[float, float]]:
    """Three arms from the middle, a bar across each end: one path, out along an arm, across its bar and back."""
    path: list[tuple[float, float]] = [(0.0, 0.0)]
    for k in range(3):
        a = turn + 2 * math.pi * k / 3
        ex, ey = length * math.cos(a), length * math.sin(a)
        nx, ny = -math.sin(a) * bar, math.cos(a) * bar
        path += [(ex, ey), (ex + nx, ey + ny), (ex - nx, ey - ny), (ex, ey), (0.0, 0.0)]
    return path


def _beam(length: float, y: float, bar: float) -> list[tuple[float, float]]:
    """A beam with a bar across each end, as one path there and back."""
    return [(-length, y), (-length, y - bar), (-length, y + bar), (-length, y), (length, y), (length, y + bar),
            (length, y - bar), (length, y)]  # fmt: skip


# each figure: three strands (solid, dotted, thin), each its points, its depth and whether it closes on itself;
# "marks" - the corners of a larger square shown round it
FIGURES = (
    {"strands": ((_around(_polygon(4, 1.0, math.pi / 4)), 0.4, True),
                 (_around(_polygon(4, 0.62, math.pi / 4)), 0.0, True),
                 (_around(_polygon(4, 0.3, math.pi / 4)), -0.4, True)), "marks": True},
    {"strands": ((_around(_arms(1.0, -math.pi / 2, 0.16), closed=False), 0.0, False),
                 (_around(_arms(0.5, math.pi / 2, 0.1), closed=False), -0.35, False),
                 (_around(_polygon(3, 0.16, math.pi / 2)), 0.35, True)), "marks": False},
    {"strands": ((_around(_beam(1.05, 0.0, 0.18), closed=False), 0.0, False),
                 (_around(_beam(0.75, 0.16, 0.1), closed=False), -0.4, False),
                 (_around(_beam(0.4, -0.14, 0.06), closed=False), 0.4, False)), "marks": False},
)  # fmt: skip


@functools.lru_cache(maxsize=32)
def _corners(figure: int, strand: int) -> tuple[int, ...]:
    """Where a strand of a figure turns: its points of light."""
    points = FIGURES[figure]["strands"][strand][0]
    n, out = len(points), []
    for i in range(n):
        (ax, ay), (bx, by), (cx, cy) = points[i - 1], points[i], points[(i + 1) % n]
        u, v = (bx - ax, by - ay), (cx - bx, cy - by)
        lu, lv = math.hypot(*u), math.hypot(*v)
        if lu and lv and (u[0] * v[0] + u[1] * v[1]) / (lu * lv) < 0.8:
            out.append(i)
    return tuple(out)


def _shape(frame: int) -> tuple[list[list[tuple[float, float, float]]], float, int, int]:
    """The strands of this frame in space (x, y, depth), how far the figure has flowed into the next, which two."""
    which, within = divmod(frame, FIGURE_TIME)
    which %= len(FIGURES)
    flow = max(0.0, (within / FIGURE_TIME - FIGURE_HOLD) / (1 - FIGURE_HOLD))
    flow = flow * flow * (3 - 2 * flow)
    after = (which + 1) % len(FIGURES)
    strands = []
    for (here, z0, _), (there, z1, _) in zip(FIGURES[which]["strands"], FIGURES[after]["strands"], strict=True):
        z = z0 + (z1 - z0) * flow
        strands.append([(ax + (bx - ax) * flow, ay + (by - ay) * flow, z)
                        for (ax, ay), (bx, by) in zip(here, there, strict=True)])  # fmt: skip
    return strands, flow, which, after


def _seen(frame: int, side: int) -> Callable[[float, float, float], QPointF]:
    """Space to the square: turned (a whole turn round the upright in the loop, tipped back and forth, slowly rolled)
    and seen in perspective."""
    t = frame / (FIGURE_TIME * len(FIGURES))
    yaw, pitch, roll = 2 * math.pi * t, 0.45 * math.sin(4 * math.pi * t), 2 * math.pi * t / 3
    cy, sy, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)
    cr, sr = math.cos(roll), math.sin(roll)
    middle, scale = side / 2, side * 0.3

    def point(x: float, y: float, z: float) -> QPointF:
        x, y = x * cr - y * sr, x * sr + y * cr
        x, z = x * cy + z * sy, z * cy - x * sy
        y, z = y * cp - z * sp, y * sp + z * cp
        near = FIGURE_DEPTH / (FIGURE_DEPTH + z)
        return QPointF(middle + x * scale * near, middle + y * scale * near)

    return point


@drawing("figure", FIGURE_TIME * len(FIGURES), speed=10)
def figure(
    painter: QPainter, side: int, frame: int, level: int, colours: tuple[QColor, ...], more: tuple[int, ...]
) -> None:
    """colours: the lines (cream in the dark theme, plum in the light), then the wheel's (Theme.rainbow) for the glow:
    pink, orange, yellow, lime, green, cyan, blue, violet."""
    line = colours[0]
    wheel = colours[1:] if len(colours) > 8 else (colours[-1],) * 8
    middle, t = side / 2, frame / (FIGURE_TIME * len(FIGURES))
    painter.setPen(Qt.PenStyle.NoPen)
    # the glow: warm in its middle, cooler outwards, drifting a little; a pink one off its middle
    a = 2 * math.pi * t
    centre = QPointF(middle + side * 0.05 * math.cos(a), middle + side * 0.05 * math.sin(2 * a))
    gradient = QRadialGradient(centre, side * 0.5)
    strong = 1.0 if line.lightnessF() > 0.5 else 0.7  # on the light theme's cream ground a little softer
    for at, colour, alpha in ((0.0, wheel[1], 0.55), (0.28, wheel[2], 0.4), (0.5, wheel[4], 0.28),
                              (0.7, wheel[5], 0.22), (0.86, wheel[6], 0.12), (1.0, wheel[6], 0.0)):  # fmt: skip
        gradient.setColorAt(at, _mixed(colour, colour, 0, alpha * strong))
    painter.setBrush(gradient)
    painter.drawEllipse(centre, side * 0.5, side * 0.5)
    off = QPointF(middle + side * 0.12 * math.cos(a + 2), middle + side * 0.1 * math.sin(a + 1))
    gradient = QRadialGradient(off, side * 0.26)
    gradient.setColorAt(0, _mixed(wheel[0], wheel[0], 0, 0.24 * strong))
    gradient.setColorAt(1, _mixed(wheel[0], wheel[0], 0, 0.0))
    painter.setBrush(gradient)
    painter.drawEllipse(off, side * 0.26, side * 0.26)

    point = _seen(frame, side)
    strands, flow, which, after = _shape(frame)
    before = _seen(frame - 2, side)
    earlier = _shape(frame - 2)[0]
    seen = [[point(*p) for p in strand] for strand in strands]
    # the planes of light: between the strands one behind another, and behind each line where it moved
    for (outer, inner), alpha in (((seen[0], seen[1]), 0.08), ((seen[1], seen[2]), 0.06)):
        painter.setBrush(_mixed(line, line, 0, alpha))
        for i in range(FIGURE_POINTS - 1):
            painter.drawPolygon(QPolygonF([outer[i], outer[i + 1], inner[i + 1], inner[i]]))
    painter.setBrush(_mixed(line, line, 0, 0.12))
    for strand, old in zip(seen, earlier, strict=True):
        trail = [before(*p) for p in old]
        for i in range(FIGURE_POINTS - 1):
            if math.dist(strand[i].toTuple(), trail[i].toTuple()) > side * 0.006:
                painter.drawPolygon(QPolygonF([strand[i], strand[i + 1], trail[i + 1], trail[i]]))

    # the lines: solid, dotted, thin
    painter.setBrush(Qt.BrushStyle.NoBrush)
    width = max(1.0, side / 200)
    for s, points in enumerate(seen):
        pen = QPen(_mixed(line, line, 0, 0.95 if s == 0 else 0.8))
        pen.setWidthF(width * (1.15 if s == 0 else 1.0 if s == 1 else 0.7))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        if s == 1:
            pen.setDashPattern([0.6, 2.4])  # dots
        painter.setPen(pen)
        polygon = QPolygonF(points)
        if FIGURES[which if flow < 0.5 else after]["strands"][s][2]:  # closed on itself
            painter.drawPolygon(polygon)
        else:
            painter.drawPolyline(polygon)

    # the corners of a larger square, round the tunnel: short marks along its sides near each corner
    marks = (1 - flow) * FIGURES[which]["marks"] + flow * FIGURES[after]["marks"]
    if marks > 0.02:
        pen = QPen(_mixed(line, line, 0, 0.9 * marks))
        pen.setWidthF(width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        corners = _polygon(4, 1.45, math.pi / 4)
        for k, (cx, cy) in enumerate(corners):
            for nx, ny in (corners[k - 1], corners[(k + 1) % 4]):
                a, b = (cx + (nx - cx) * 0.1, cy + (ny - cy) * 0.1), (cx + (nx - cx) * 0.22, cy + (ny - cy) * 0.22)
                painter.drawLine(point(*a, 0.7), point(*b, 0.7))

    # points of light where the lines turn
    painter.setPen(Qt.PenStyle.NoPen)
    radius = side / 30
    for s in (0, 1):
        for i in _corners(which if flow < 0.5 else after, s):
            spot = seen[s][i]
            glow = QRadialGradient(spot, radius)
            glow.setColorAt(0, _mixed(line, line, 0, 0.85))
            glow.setColorAt(0.35, _mixed(line, wheel[5], 0.3, 0.3))
            glow.setColorAt(1, _mixed(line, line, 0, 0.0))
            painter.setBrush(glow)
            painter.drawEllipse(spot, radius, radius)
