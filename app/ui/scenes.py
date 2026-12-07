"""«Уютные сценки» (Design.md, Д5): small line drawings of what AFO does - a cup of tea with steam over it while a model
answers, a kettle while one loads, a jar filling as a download goes, a cat watching while someone waits for the
person... Served to QML as image://scenes/<name>/<frame>[/<percent>]?<calm>-<live> (two colours, rrggbb each).

A scene is three to five parts, each a group of its own (`data-part`); the calm ones are drawn in the first colour, the
live one - the steam, the beam, the flame, the lamp - in the second. Nothing moves in QML: each frame is its own
drawing (the steam a little higher and fainter, the record turned a little further), and the window shows the next
frame at the tick of one shared clock (Scene.qml, `Scenes.tick`). Large, the line is thinner to the drawing (an icon's
1.75 of 24 would be 7 points at 96). Rendered by the CPU, as the icons are.
"""

from __future__ import annotations

import functools
import math
from collections.abc import Callable

from PySide6.QtCore import Property, QByteArray, QObject, QRectF, QSize, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QImage, QPainter
from PySide6.QtQuick import QQuickImageProvider
from PySide6.QtSvg import QSvgRenderer

TICK_MS = 300  # one step of every scene that goes: ~3 a second, one redraw of the window for all of them
ICON_WIDTH = 1.75  # the icons' line (app/ui/icons.py), in the drawing's 24 units


def part(name: str, body: str, *, live: bool = False, opacity: float = 1.0, transform: str = "") -> str:
    """One part of a scene: a group with its own name; `live` - in the second colour."""
    extra = f' opacity="{opacity:.2f}"' if opacity < 1 else ""
    extra += f' transform="{transform}"' if transform else ""
    return f'<g data-part="{name}" stroke="{{{"live" if live else "calm"}}}"{extra}>{body}</g>'


def wave(phase: float) -> float:
    """0 at the ends of a cycle, 1 in its middle: a wisp shows, rises and fades, and comes back unseen."""
    return math.sin(math.pi * (phase % 1.0))


def _wisps(xs: tuple[float, ...], bottom: float, rise: float, frame: int, frames: int, name: str = "steam") -> str:
    out = []
    for i, x in enumerate(xs):
        phase = (frame / frames + i / len(xs)) % 1.0
        y = bottom - rise * phase
        body = f'<path d="M{x:.2f} {y:.2f}c-1.1-1 1.1-1.9 0-3.1"/>'
        out.append(part(f"{name}{i + 1}" if len(xs) > 1 else name, body, live=True, opacity=max(0.05, wave(phase))))
    return "".join(out)


def tea(frame: int, _level: int) -> str:
    """The model thinks and writes its answer: a cup of tea, the steam rising over it."""
    return (
        part("cup", '<path d="M6 11.5h10v3a4.5 4.5 0 0 1-4.5 4.5h-1A4.5 4.5 0 0 1 6 14.5z"/>')
        + part("handle", '<path d="M16 12.5h1.2a2 2 0 0 1 0 4H16"/>')
        + part("saucer", '<path d="M4 21.2h15"/>')
        + _wisps((9.2, 12.8), 9.6, 2.6, frame, 8)
    )


def kettle(frame: int, _level: int) -> str:
    """A model is loaded into memory: the kettle comes to the boil, its lid jumps, steam from the spout."""
    jump = -0.7 if frame % 2 else 0.0
    return (
        part("body", '<path d="M5 20h13l-1.3-7.6A2 2 0 0 0 14.7 11H8.3a2 2 0 0 0-2 1.4z"/>')
        + part("spout", '<path d="M17.2 14.2l3-2.7"/>')
        + part("handle", '<path d="M8.2 11V9.6a3.3 3.3 0 0 1 6.6 0V11"/>')
        + part("lid", '<path d="M10.2 11h2.6M11.5 11V9.8"/>', transform=f"translate(0 {jump})")
        + _wisps((20.8,), 10.4, 3.0, frame, 6)
    )


def jar(frame: int, level: int) -> str:
    """A model or a part of it downloads: the jar fills as far as it has come (`level`, 0-100), a bubble rises."""
    level = max(0, min(100, level))
    top, bottom = 8.5, 19.2
    surface = bottom - (bottom - top) * level / 100
    fill = ""
    if level > 0:
        fill = (
            f'<rect x="8.3" y="{surface:.2f}" width="7.4" height="{bottom - surface:.2f}" rx="1.2" fill="{{live}}" '
            f'fill-opacity="0.35" stroke="none"/><path d="M8.6 {surface:.2f}h6.8"/>'
        )
    bubble = ""
    if level > 12:
        y = bottom - (bottom - surface) * ((frame + 0.5) / 6)
        bubble = f'<circle cx="{11 + (frame % 2) * 1.6:.2f}" cy="{y:.2f}" r="0.7"/>'
    return (
        part("glass", '<path d="M7 7.5h10v11.2a2.3 2.3 0 0 1-2.3 2.3H9.3A2.3 2.3 0 0 1 7 18.7z"/>')
        + part("lid", '<rect x="6" y="3.6" width="12" height="3" rx="1"/>')
        + part("fill", fill, live=True)
        + part("bubble", bubble, live=True)
    )


def _brush_path(points: int) -> list[tuple[float, float]]:
    return [(4 + 15 * i / (points - 1), 17 - 2.2 * math.sin(math.pi * 1.5 * i / (points - 1))) for i in range(points)]


def brush(frame: int, _level: int) -> str:
    """A picture is drawn: the brush leads its stroke a little further each frame."""
    track = _brush_path(11)
    shown = track[: frame + 2]
    stroke = "M" + "L".join(f"{x:.2f} {y:.2f}" for x, y in shown)
    x, y = shown[-1]
    return (
        part("paper", '<path d="M3 21h18"/>')
        + part("stroke", f'<path d="{stroke}" stroke-width="{{width2}}"/>', live=True)
        + part(
            "tip",
            '<path d="M0 0q-1.3-1.8 0-3.6q1.3 1.8 0 3.6zM-1 -3.6h2v-1.9h-2z"/>',
            transform=f"translate({x:.2f} {y:.2f}) rotate(32)",
        )
        + part("handle", '<path d="M0 -5.5v-7"/>', transform=f"translate({x:.2f} {y:.2f}) rotate(32)")
    )


def _reel(cx: float, cy: float, turn: float) -> str:
    spokes = "".join(
        f'<path d="M{cx:.2f} {cy:.2f}L{cx + 2.1 * math.cos(a):.2f} {cy + 2.1 * math.sin(a):.2f}"/>'
        for a in (math.radians(turn + k * 120) for k in range(3))
    )
    return f'<circle cx="{cx}" cy="{cy}" r="2.7"/>{spokes}'


def projector(frame: int, _level: int) -> str:
    """A video is made: the projector's reels turn, its warm beam flickers."""
    turn = frame * 15  # eight frames - a third of a turn: the three spokes look the same again
    flicker = (1.0, 0.75, 0.95, 0.7, 1.0, 0.85, 0.9, 0.75)[frame % 8]
    return (
        part("body", '<rect x="3" y="11.5" width="10" height="6.5" rx="1.5"/><path d="M13 13.2h1.8v3.2H13"/>')
        + part("reels", _reel(5.6, 7.6, turn) + _reel(10.6, 7.6, turn))
        + part("beam", '<path d="M15 13.2l6-3M15 16.4l6 3"/>', live=True, opacity=flicker)
        + part("legs", '<path d="M6 18l-1.4 3M10 18l1.4 3"/>')
    )


def record(frame: int, _level: int) -> str:
    """Music and sounds: the record turns under its arm."""
    turn = frame * 45
    a, b = math.radians(turn), math.radians(turn + 60)
    arc = (
        f'<path d="M{11 + 5.4 * math.cos(a):.2f} {12 + 5.4 * math.sin(a):.2f}'
        f'A5.4 5.4 0 0 1 {11 + 5.4 * math.cos(b):.2f} {12 + 5.4 * math.sin(b):.2f}"/>'
    )
    return (
        part("disc", '<circle cx="11" cy="12" r="8.2"/>')
        + part("label", '<circle cx="11" cy="12" r="2.4"/>')
        + part("groove", arc, live=True)
        + part("arm", '<circle cx="20" cy="3.8" r="1"/><path d="M20 4.8v5.8l-4.2 3.8"/>')
    )


def radio(frame: int, _level: int) -> str:
    """A voice is made: the radio's lamp flickers."""
    glow = (1.0, 0.45, 0.9, 0.35, 1.0, 0.65)[frame % 6]
    return (
        part("box", '<rect x="3" y="8.5" width="18" height="11.5" rx="2"/>')
        + part("aerial", '<path d="M7.5 8.5l8.5-5"/>')
        + part("speaker", '<circle cx="8.8" cy="14.2" r="3"/>')
        + part("dial", '<path d="M14.5 12.2h4M14.5 14.6h4"/>')
        + part("lamp", '<circle cx="16.5" cy="17.4" r="1" fill="{live}"/>', live=True, opacity=glow)
    )


def lamp(frame: int, _level: int) -> str:
    """The agent works: a desk lamp lights the paper, the quill writes a line."""
    written = 1.5 + 6.5 * (frame % 8) / 7
    glow = (0.95, 0.8, 0.95, 0.7, 0.95, 0.8, 0.9, 0.75)[frame % 8]
    return (
        part("stand", '<path d="M2.5 21h7M6 21l2.6-7.4L5.6 8.6"/>')
        + part("shade", '<path d="M3.6 9.6l4-4.4 4.2 3.8z"/>')
        + part("light", '<path d="M8.8 10.8l2.4 5.4M11.2 9.8l4.4 4.2"/>', live=True, opacity=glow)
        + part("line", f'<path d="M12.5 20.8h{written:.2f}"/>', live=True)
        + part(
            "quill",
            '<path d="M0 0c1.2-3 3.4-5.6 6.4-7.2c-.6 2.8-2.6 5.4-5.2 6.4"/>',
            transform=f"translate({12.5 + written:.2f} 20.6)",
        )
    )


def flashlight(frame: int, _level: int) -> str:
    """A search on the web or in the files: the flashlight's beam sweeps."""
    angle = 9 * math.sin(2 * math.pi * frame / 8)
    return (
        part("body", '<rect x="2.5" y="11" width="7" height="4" rx="1"/>')
        + part("head", '<path d="M9.5 10.6l3-1.6v8l-3-1.6z"/>')
        + part("switch", '<path d="M5 11V9.8"/>')
        + part(
            "beam",
            '<path d="M13 9.4l6.5-3M13 16.6l6.5 3M19.5 6.4a12 12 0 0 1 0 13.2"/>',
            live=True,
            transform=f"rotate({angle:.2f} 12.5 13)",
        )
    )


def _flame(cx: float, bottom: float, height: float, lean: float) -> str:
    return (
        f"M{cx:.2f} {bottom:.2f}C{cx - 2.3:.2f} {bottom:.2f} {cx - 1.9:.2f} {bottom - height * 0.55:.2f} "
        f"{cx + lean:.2f} {bottom - height:.2f}C{cx + 1.9:.2f} {bottom - height * 0.55:.2f} {cx + 2.3:.2f} "
        f"{bottom:.2f} {cx:.2f} {bottom:.2f}z"
    )


def fireplace(frame: int, _level: int) -> str:
    """Commands, tests, a build: a fire in the hearth."""
    big = (6.4, 7.0, 6.1, 6.8, 6.3, 7.1)[frame % 6], (0.6, -0.5, 0.2, -0.7, 0.8, -0.2)[frame % 6]
    small = (4.2, 3.7, 4.5, 3.9, 4.4, 3.6)[frame % 6], (-0.5, 0.4, -0.2, 0.6, -0.4, 0.3)[frame % 6]
    return (
        part("hearth", '<path d="M2 7.5h20M3.5 21V7.5M20.5 21V7.5M3.5 21h17"/>')
        + part("logs", '<path d="M7 19.6l10-2.2M7 17.4l10 2.2"/>')
        + part("flame", f'<path d="{_flame(11.2, 17.2, *big)}"/>', live=True)
        + part("ember", f'<path d="{_flame(14.2, 17.6, *small)}"/>', live=True)
    )


def cat_watch(frame: int, _level: int) -> str:
    """Someone waits for the person: the cat sits and watches, its tail swings, now and then it blinks."""
    swing = 14 * math.sin(2 * math.pi * frame / 8)
    eyes = (
        '<path d="M12.4 8.2h1.2M15 8.2h1.2"/>'
        if frame == 5
        else ('<circle cx="13" cy="8" r="0.55" fill="{live}"/><circle cx="15.6" cy="8" r="0.55" fill="{live}"/>')
    )
    return (
        part("head", '<path d="M11.2 6.4l.6-3.2 2.2 2M15.4 5.2l2.4-1.6-.2 3.2"/><circle cx="14.3" cy="8.4" r="3.3"/>')
        + part("body", '<path d="M11.8 11.4c-3 1.6-4.4 5.2-3.4 8.8h8c.9-3 .6-6.3-1.4-8.6M12 20.2v-3"/>')
        + part("tail", '<path d="M8.4 20.2c-3 .2-4.6-1.8-3.6-4.4"/>', transform=f"rotate({swing:.2f} 8.4 20.2)")
        + part("eyes", eyes, live=True)
    )


def cat_sleep(frame: int, _level: int) -> str:
    """Quiet hours, nothing to do: the cat sleeps curled, a «z» rises over it."""
    phase = (frame / 6) % 1.0
    y = 8.6 - 2.6 * phase
    return (
        part("body", '<path d="M5 19.4c-.6-4 3.2-7.4 8-7.4 4.4 0 7.6 2.4 7.4 5.6-.1 1.4-1.2 2.4-2.6 2.4H6.2"/>')
        + part("head", '<path d="M4.6 14.6l-.2-2.6 2 1.1M7.8 12.6l1.6-1.6.2 2.4"/><circle cx="6.8" cy="16" r="2.9"/>')
        + part("tail", '<path d="M18 20c2.4.2 3.2-1.8 1.6-3"/>')
        + part("z", f'<path d="M14 {y:.2f}h2.6l-2.6 2.8h2.6"/>', live=True, opacity=max(0.15, wave(phase)))
    )


def cookie(_frame: int, _level: int) -> str:
    """Done: a cookie to the tea."""
    return (
        part(
            "cookie",
            '<path d="M20.6 13.2A8.6 8.6 0 1 1 11.2 3.8a2.6 2.6 0 0 0 3 3 2.6 2.6 0 0 0 3 3 2.6 2.6 0 0 0 3.4 3.4z"/>',
        )
        + part(
            "chips",
            '<circle cx="9" cy="10" r="0.8" fill="{live}"/><circle cx="12.6" cy="15" r="0.8" fill="{live}"/>'
            '<circle cx="8.4" cy="15.6" r="0.8" fill="{live}"/><circle cx="15.6" cy="12.6" r="0.8" '
            'fill="{live}"/>',
            live=True,
        )
        + part(
            "crumbs",
            '<circle cx="17.6" cy="5" r="0.5" fill="{calm}"/><circle cx="20.2" cy="7.6" r="0.5" fill="{calm}"/>',
        )
    )


def candle_out(frame: int, _level: int) -> str:
    """It did not come out: the candle went out, a wisp of smoke rises from its wick."""
    phase = (frame / 6) % 1.0
    y = 8.6 - 3.0 * phase
    return (
        part("candle", '<rect x="9" y="11" width="6" height="9" rx="1"/><path d="M15 13.2v2"/>')
        + part("plate", '<path d="M5.5 20.6h13"/>')
        + part("wick", '<path d="M12 11V9.2"/>')
        + part("smoke", f'<path d="M12 {y:.2f}c-1.1-1 1.1-1.9 0-3.1"/>', live=True, opacity=max(0.05, wave(phase)))
    )


SCENES: dict[str, tuple[Callable[[int, int], str], int]] = {
    "tea": (tea, 8),
    "kettle": (kettle, 6),
    "jar": (jar, 6),
    "brush": (brush, 10),
    "projector": (projector, 8),
    "record": (record, 8),
    "radio": (radio, 6),
    "lamp": (lamp, 8),
    "flashlight": (flashlight, 8),
    "fireplace": (fireplace, 6),
    "cat-watch": (cat_watch, 8),
    "cat-sleep": (cat_sleep, 6),
    "cookie": (cookie, 1),
    "candle-out": (candle_out, 6),
}
NAMES = frozenset(SCENES)
# the frame a scene rests on when it does not go (less motion, an empty place): the steam seen, the stroke whole
STILL = {"tea": 2, "kettle": 3, "brush": 9, "lamp": 7, "cat-sleep": 3, "candle-out": 3}


def still(name: str) -> int:
    return STILL.get(name, 0)


def frames(name: str) -> int:
    return SCENES[name][1] if name in SCENES else 1


def width(size: float) -> float:
    """The line in the drawing's 24 units for a scene shown `size` points high: an icon's up to 24, then thinner to
    the drawing - 1.75 points at 24, 2.25 at 96."""
    shown = min(ICON_WIDTH * size / 24, ICON_WIDTH + 0.5 * max(0.0, size - 24) / 72)
    return shown * 24 / max(1.0, size)


@functools.lru_cache(maxsize=1024)
def svg(name: str, frame: int, level: int, calm: str, live: str, size: float = 24) -> str:
    """One frame of a scene in its two colours, its line for `size` points."""
    draw, count = SCENES[name]
    line = width(size)
    body = draw(frame % count, level).replace("{calm}", calm).replace("{live}", live)
    body = body.replace("{width2}", f"{line * 1.6:.3f}")
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke-width="{line:.3f}" '
        f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
    )


def parse(scene_id: str) -> tuple[str, int, int, str, str]:
    """`tea/3?aabbcc-ddeeff`, `jar/2/60?…` -> (name, frame, level, calm, live); a name not known - the tea,
    numbers not given - 0."""
    path, _, colours = scene_id.partition("?")
    bits = path.split("/")
    name = bits[0] if bits[0] in SCENES else "tea"
    numbers = [int(b) if b.isdigit() else 0 for b in bits[1:3]] + [0, 0]
    calm, _, live = colours.partition("-")
    return name, numbers[0], numbers[1], "#" + (calm or "888888"), "#" + (live or calm or "888888")


class SceneProvider(QQuickImageProvider):
    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image)

    def requestImage(self, scene_id: str, size: QSize, requested: QSize) -> QImage:
        name, frame, level, calm, live = parse(scene_id)
        side = requested.width() if requested.width() > 0 else 48
        image = QImage(side, side, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        # the window asks for twice the points it shows (sharp on a 2x screen): the line is for the points
        renderer = QSvgRenderer(QByteArray(svg(name, frame, level, calm, live, side / 2).encode()))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter, QRectF(0, 0, side, side))
        painter.end()
        return image


class Scenes(QObject):
    """The one clock of every scene that goes (`tick`) - running only while some scene goes and is seen - and the
    person's «Уютные сценки» (`shown`)."""

    tickChanged = Signal()
    shownChanged = Signal()

    def __init__(self, shown: bool = True, parent: QObject | None = None):
        super().__init__(parent)
        self._tick = 0
        self._going = 0
        self._shown = shown
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._step)

    def _step(self) -> None:
        self._tick += 1
        self.tickChanged.emit()

    @Slot(bool)
    def going(self, yes: bool) -> None:
        """A scene began (True) or stopped (False) going where it is seen: the clock runs while any goes."""
        self._going = max(0, self._going + (1 if yes else -1))
        if self._going and not self._timer.isActive():
            self._timer.start()
        elif not self._going:
            self._timer.stop()

    @Property(int, notify=tickChanged)
    def tick(self) -> int:
        return self._tick

    @Property(bool, notify=shownChanged)
    def shown(self) -> bool:
        return self._shown

    def setShown(self, shown: bool) -> None:
        if shown != self._shown:
            self._shown = shown
            self.shownChanged.emit()

    @Slot(str, result=int)
    def frames(self, name: str) -> int:
        return frames(name)

    @Slot(str, result=int)
    def still(self, name: str) -> int:
        return still(name)
