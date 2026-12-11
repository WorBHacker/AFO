"""How the «живые элементы» really go in the window, measured on the screen of this computer (Design.md, Д15.19): the
window on the tests' fake hub, drawn the way asked, and over it one living drawing at a time (LiveImage.qml) - the
orb, the orb under the mouse, the field at rest and under the mouse, the glowing figure, the dots of a wait. For each,
over some seconds: the clock's steps - how many a second, how far apart, how long each holds the window's thread
(the frame is drawn there) - how many of the drawing's frames each step moved it by (0 - a frame shown twice, the
picture stood; more than the rate's share - a frame jumped), how often and for how long Python's collector woke, and
how many pictures the window swapped a second and how far apart.

    python -m tests.stress.live_pace <result.json> [--way auto|cpu|integrated|card] [--seconds 6]
                                                   [--dense 2] [--only orb,field]

--way - what draws the window (app/ui/graphics.py's table; «auto» is the person's own computer's).
--dense N - the frames drawn at N pixels a point whatever the screen (a Mac's own screen has 2).
--only - some of: orb, orb-touched, field, field-touched, figure, dots.

The window stands on the screen for about ten seconds an element - on the second screen where there is one - and
takes nobody's keyboard. Data of its own in a temporary folder; the person's are not touched. Run it before a change
and after it: the two files are the measure."""

from __future__ import annotations

import gc
import itertools
import json
import os
import shutil
import statistics
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ELEMENTS = ("orb", "orb-touched", "field", "field-touched", "figure", "dots")
QML = b"""
import QtQuick
Rectangle {
    id: probe
    property string what: ""
    property real dense: 0
    readonly property real pixels: dense > 0 ? dense : Math.max(1, Screen.devicePixelRatio)
    anchors.fill: parent
    color: Theme.p.window
    z: 100000
    LiveImage {
        objectName: "orb"
        visible: probe.what === "orb" || probe.what === "orb-touched"
        anchors.centerIn: parent
        width: 630; height: 630  // an orb of 420, the largest
        picture: "orb"
        density: probe.pixels
        running: visible
        fps: Live.fps(probe.what === "orb-touched" ? "orb-touched" : "orb")
        level: 42
        colours: [Theme.p.accent, Theme.p.text]
        more: probe.what === "orb-touched" ? [20, 42, 1, 50, 50, 10, -1, -1, 0] : [20, 42, 1, -1, -1, 0, -1, -1, 0]
    }
    LiveImage {
        objectName: "field"
        visible: probe.what === "field" || probe.what === "field-touched"
        anchors.fill: parent
        picture: "field"
        density: probe.pixels
        running: visible
        fps: Live.fps(probe.what === "field-touched" ? "field-touched" : "field")
        colours: [Theme.p.accent, Theme.p.text]
        // the cursor in the canvas's middle, in thousandths of it (StudioField.qml), or nowhere
        more: [probe.what === "field-touched" ? 500 : -1, probe.what === "field-touched" ? 500 : -1,
               0, Math.round(density * 100), 0, 0, 0, 0, 0, 0, 0, 0, -1, -1, 0]
    }
    LiveImage {
        objectName: "figure"
        visible: probe.what === "figure"
        anchors.centerIn: parent
        width: 240; height: 240
        picture: "figure"
        density: probe.pixels
        running: visible
        fps: Live.fps("figure")
        colours: [Theme.p.accent, Theme.p.text]
    }
    LiveImage {
        objectName: "dots"
        visible: probe.what === "dots"
        anchors.centerIn: parent
        width: 32; height: 32
        picture: "dots-wave"
        running: visible
        fps: Live.fps("dots")
        colours: [Theme.p.accent, Theme.p.ok, Theme.p.text]
    }
}
"""


def _asked(name: str, otherwise: str) -> str:
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else otherwise


def spread(values: list[float]) -> list[float]:
    """The least, the mean and the most, to a tenth."""
    return [round(min(values), 1), round(statistics.mean(values), 1), round(max(values), 1)] if values else []


def main() -> None:
    sys.path.insert(0, str(REPO))
    os.chdir(REPO)
    from tests.conftest import isolation, out_of_the_way

    own = Path(tempfile.gettempdir()) / f"afo-live-pace-{os.getpid()}"
    shutil.rmtree(own, ignore_errors=True)
    os.environ.update(isolation(own))
    if sys.platform == "darwin":
        os.environ["QT_QPA_PLATFORM"] = "cocoa"
    elif sys.platform == "win32":
        # the screen itself. Named, as tests/stress/render.py names it: left unset, importing tests.test_ui below
        # put «offscreen» back before the application was made, and the window measured was one nobody sees - no
        # screen, no Direct3D, drawn by Software whatever the way asked (found on Windows, 2026-12-12)
        os.environ["QT_QPA_PLATFORM"] = "windows"
    else:
        os.environ.pop("QT_QPA_PLATFORM", None)  # the screen itself, not the tests' window nobody sees

    from PySide6.QtCore import QObject, Qt, QUrl, Slot
    from PySide6.QtQml import QQmlComponent
    from PySide6.QtWidgets import QApplication

    import tests.test_ui  # noqa: F401 - the fake hub's answers
    from app.ui import graphics

    found = graphics.found_adapters()
    drawing = graphics.decide(_asked("--way", "auto"), found)
    graphics.use(drawing)
    app = QApplication([])
    from tests import shots

    quick = shots.window(app, size=(1280, 820), hidden=True)
    quick.controller.use_drawing(drawing, found)
    quick.controller.setMotion("on")
    window = quick.window
    window.setFlags(window.flags() | Qt.WindowType.WindowDoesNotAcceptFocus)
    out_of_the_way(window)
    window.show()

    def settle(seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.002)

    settle(1.5)
    component = QQmlComponent(quick.engine)
    component.setData(QML, QUrl.fromLocalFile(str(REPO / "app" / "ui" / "qml" / "LivePace.qml")))  # LiveImage's folder
    probe = component.create(quick.engine.rootContext())
    assert probe is not None, component.errorString()
    probe.setParentItem(window.contentItem())
    probe.setProperty("dense", float(_asked("--dense", "0")))
    seconds = float(_asked("--seconds", "6"))
    only = [name for name in _asked("--only", ",".join(ELEMENTS)).split(",") if name in ELEMENTS]
    settle(0.5)
    clock = quick.live

    class Swaps(QObject):
        def __init__(self) -> None:
            super().__init__()
            self.at: list[float] = []

        @Slot()
        def swapped(self) -> None:
            self.at.append(time.perf_counter())

    swaps = Swaps()  # told in the window's thread, a little after the swap itself: nothing of Python runs in Qt's
    window.frameSwapped.connect(swaps.swapped, Qt.ConnectionType.QueuedConnection)
    pauses: list[tuple[int, float]] = []
    began = [0.0]

    def collected(phase: str, info: dict) -> None:
        if phase == "start":
            began[0] = time.perf_counter()
        else:
            pauses.append((info["generation"], (time.perf_counter() - began[0]) * 1000))

    gc.callbacks.append(collected)
    steps: list[tuple[float, float, int]] = []
    shown: list[QObject | None] = [None]

    def step() -> None:  # the clock's own step, timed: what it holds the window's thread for is the frame's drawing
        begin = time.perf_counter()
        clock._step()
        steps.append((begin, time.perf_counter() - begin, shown[0].property("frame") if shown[0] else -1))

    clock._timer.timeout.disconnect(clock._step)
    clock._timer.timeout.connect(step)
    screen = window.screen()
    said = {"drawn by": window.rendererInterface().graphicsApi().name, "way": drawing.way, "screen": screen.name(),
            "pixels a point": screen.devicePixelRatio(), "refresh": round(screen.refreshRate(), 1),
            "frames at pixels a point": probe.property("pixels"), "effects": quick.theme.effects,
            "timer": clock._timer.timerType().name, "python": sys.version.split()[0], "runs": {}}  # fmt: skip
    for what in only:
        probe.setProperty("what", what)
        name = what.split("-")[0]
        shown[0] = probe.findChild(QObject, name)
        settle(1.0)
        steps.clear()
        swaps.at.clear()
        pauses.clear()
        settle(seconds)
        kept, swapped, paused = list(steps), list(swaps.at), list(pauses)
        total = clock.frames(shown[0].property("picture"))
        held = [s[1] * 1000 for s in kept]
        picture = shown[0].findChild(QObject, "liveImage").property("sourceSize")
        said["runs"][what] = {
            "rate asked": shown[0].property("fps"), "timer every, ms": clock._timer.interval(),
            "picture, points": [picture.width(), picture.height()],
            "steps a second": round(len(kept) / seconds, 1),
            "a step every, ms": spread([(b[0] - a[0]) * 1000 for a, b in itertools.pairwise(kept)]),
            "a step holds the window, ms": spread(held),
            "steps longer than 25 ms": [round(h, 1) for h in held if h > 25][:8],
            "frames moved per step": dict(sorted(Counter(
                str((b[2] - a[2]) % total) for a, b in itertools.pairwise(kept)).items())),
            "collector woke: times, longest ms": {
                str(g): [len(of := [p[1] for p in paused if p[0] == g]), round(max(of, default=0), 1)]
                for g in (0, 1, 2)},
            "swaps a second": round(len(swapped) / seconds, 1),
            "swaps apart, ms": spread([(b - a) * 1000 for a, b in itertools.pairwise(swapped)]),
        }  # fmt: skip
        print(what, json.dumps(said["runs"][what], ensure_ascii=False), flush=True)
    said["warnings"] = quick.warnings
    Path(sys.argv[1]).write_text(json.dumps(said, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in said.items() if k != "runs"}, ensure_ascii=False), flush=True)
    window.hide()
    shutil.rmtree(own, ignore_errors=True)
    os._exit(0)  # past whatever the fake hub's threads still hold


if __name__ == "__main__":
    main()
