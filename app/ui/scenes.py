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
import re
from collections.abc import Callable

from PySide6.QtCore import Property, QByteArray, QObject, QRectF, QSize, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QImage, QPainter
from PySide6.QtQuick import QQuickImageProvider
from PySide6.QtSvg import QSvgRenderer

TICK_MS = 300  # one step of every scene that goes: ~3 a second, one redraw of the window for all of them
ICON_WIDTH = 1.75  # the icons' line (app/ui/icons.py), in the drawing's 24 units
SMALL = 28  # points: smaller, a scene leaves out its small lines (data-large) - the capsule's 22 would blot them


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


# The two cats are the user's drawing (2026-12-08, «вот подходит?»), traced line for line: the sitting one with round
# eyes and whiskers, the curled one asleep with «zZ» over it. The face's small lines are thinner than the outline
# ({fine}); below SMALL points the mouth, the whiskers and the legs' inner lines are left out (data-large) and the
# sitting cat's tail is one line, not two (data-small): at the capsule's 22 points they closed up into a blot.
def cat_watch(frame: int, _level: int) -> str:
    """Someone waits for the person: the cat sits and watches, its tail swings, now and then it blinks."""
    swing = 6 * math.sin(2 * math.pi * frame / 8)
    eyes = (
        '<path d="M11.9 7.3h1.6M16.4 7.3h1.6"/>'
        if frame == 5
        else '<circle cx="12.7" cy="7.2" r="1.1" fill="{live}" stroke="none"/>'
        '<circle cx="17.2" cy="7.2" r="1.1" fill="{live}" stroke="none"/>'
    )
    return (
        '<g transform="translate(1 0.9) scale(0.92)">'
        + part(
            "head",
            '<path d="M12.7 11.3C11.6 10.9 10.6 10.3 10.2 9.2C9.7 7.6 9.9 5 10.2 3.4L10.5 1.6C10.6 1.2 11 1.1 11.3 1.3'
            "L13.3 3.3C14.4 3 15.8 3 16.7 3.3L18.9 1.4C19.3 1.1 19.8 1.3 19.9 1.8L20.1 3.8C20.4 5.6 20.3 7.5 19.9 9"
            'C19.5 10.3 18.4 11.1 17.3 11.4"/>'
            '<g data-large="1" stroke-width="{fine}"><path d="M14.7 8.2H15.4L15.05 8.6Z" fill="{calm}"/>'
            '<path d="M13.9 9.1C14.3 9.5 14.9 9.4 15.05 8.7C15.2 9.4 15.8 9.5 16.2 9.1M8.3 8.2L11.2 8.3M8.7 9.8L11 9'
            'M18.8 8.3L21.5 8.2M19 9.1L21.2 9.8"/></g>',
        )
        + part(
            "body",
            '<path d="M11 11C9.3 12.5 7.3 14.5 6.6 17C6 19 6 21 6.6 22C7 22.6 7.6 22.9 8.4 22.9H12.6"/>'
            '<path d="M18.2 11.3C18.5 14.5 18 18 17.4 21.6C17.8 21.6 18.1 21.7 18.2 22C18.4 22.5 17.9 22.9 17.2 22.9'
            'H14.5C13.8 22.9 13.4 22.5 13.3 21.8L12.5 17"/>'
            '<g data-large="1"><path d="M15.5 16.6L15.7 21.4M17 16.5L15.6 18.2"/></g>',
        )
        + part(
            "leg",
            '<path d="M9.7 16.2C11 16.3 11.9 17.3 12.1 18.6C12.3 19.7 12 20.6 11.3 21.1L10.7 21.2C11.6 21.1 12.4 21.4'
            ' 12.6 22.1C12.7 22.6 12.6 22.9 12.6 22.9"/>',
        )
        + part(
            "tail",
            '<g data-large="1"><path d="M6.3 21.3C5.4 21.1 4.4 20.6 3.8 19.6C3.2 18.3 3.5 16.4 3.6 15C3.7 13.7 3 12.8'
            " 2.7 11.9C2.5 11.1 3.1 10.7 3.8 10.8C4.9 10.9 5.8 12 5.7 13.4C5.6 14.7 5 16 5 17.6C5 18.7 5.6 19.6 6.2"
            ' 20"/></g>'
            '<g data-small="1"><path d="M6.4 20.8C5.1 20.5 4.3 19.5 4.3 18C4.3 16.5 4.7 15.2 4.6 13.8C4.5 12.6 3.9'
            ' 12 3.6 11.4"/></g>',
            transform=f"rotate({swing:.2f} 6.2 20.6)",
        )
        + part("eyes", eyes, live=True)
        + "</g>"
    )


def cat_sleep(frame: int, _level: int) -> str:
    """Quiet hours, nothing to do: the cat sleeps curled, breathing; a small «z» and then a big «Z» rise over it."""
    breath = 1 + 0.025 * wave(frame / 6)
    small, big = (frame / 6) % 1.0, (frame / 6 - 0.25) % 1.0
    return (
        '<g transform="translate(0.7 1) scale(0.93)">'
        + part(
            "body",
            '<path d="M12.4 10.8C14.5 9.9 17 9.6 19.5 10.1C22.2 10.8 23.9 12.9 23.9 15.3C23.9 18 22 20.4 19.5 21'
            "C17.5 21.3 15.6 21.2 14.9 20.9C14 20.4 14 18.9 15 18.4C15.6 18.2 17.5 18.3 19.5 18.3C21 18.3 22.3 17.8"
            ' 22.8 17M19 13.3C17.2 13.5 16.3 15 16.6 16.5C16.8 17.4 17.3 18 17.8 18.3"/>',
            transform=f"translate(0 21) scale(1 {breath:.3f}) translate(0 -21)",
        )
        + part(
            "head",
            '<path d="M3.5 18.2C3 16.8 2.6 15.2 2.5 13.5L1.6 10.2C1.5 9.8 1.8 9.6 2.1 9.7L5 10.5C6.4 9.8 7.6 9.3 8.8 9'
            "L10.6 7.1C10.9 6.8 11.2 6.9 11.3 7.3L12.4 10.8C13.4 12.3 13.8 14.5 13.1 16.2C12.7 17 12 17.4 11.2 17.6"
            'M7.9 18.6C8.6 17.8 9.8 17.4 12.8 17.3"/>',
        )
        + part(
            "paws",
            '<path d="M3.5 18.2C3.2 19.6 4 20.3 5.5 20.4H7C7.9 20.3 8.2 19.4 7.9 18.6M8 19.4C8.2 20.4 9 20.5 10 20.4'
            'L14.3 19.9"/>'
            '<g stroke-width="{fine}"><path d="M4.9 14.6C5.4 15.2 6.1 15.1 6.5 14.4M9.3 13.7C9.9 14.1 10.6 14 11.1 13.2'
            '"/></g>'
            '<g data-large="1" stroke-width="{fine}"><path d="M8 15.1L8.4 15.5M7.2 16.2C7.6 16.6 8.1 16.4 8.3 15.9'
            "C8.6 16.4 9.3 16.4 9.9 15.6M1.3 16.5L4.3 16M2.2 18.1L4.5 16.9M12.1 13.8L13.7 13.2M12.4 14.7L15.1 14.6"
            '"/></g>',
        )
        + part(
            "z",
            f'<path d="M13.7 {5.6 - 0.8 * small:.2f}h1.8l-1.7 1.8h1.8" opacity="{max(0.15, wave(small)):.2f}"/>'
            f'<path d="M16.8 {2.7 - 0.8 * big:.2f}h2.5l-2.3 2.6h2.4" opacity="{max(0.15, wave(big)):.2f}"/>',
            live=True,
        )
        + "</g>"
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
    body = body.replace("{width2}", f"{line * 1.6:.3f}").replace("{fine}", f"{line * 0.6:.3f}")
    body = re.sub(r'<g data-large="1"[^>]*>.*?</g>' if size < SMALL else r'<g data-small="1">.*?</g>', "", body)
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
