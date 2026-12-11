"""What draws the window (Design.md, «Чем рисует окно», Д6): the table, the person's word in app.ini, this
computer's adapters as DXGI lists them, and what Qt is asked for - in a process of its own, as AFO starts. What only
graphics draws (Д7): the live glass, its light, the spring - and nothing of them when the processor draws."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtGui import QGuiApplication as QApplication

from app.ui import graphics
from common import mac_hardware
from installer import build
from tests.test_ui import qapp  # noqa: F401 - the qapp fixture: offscreen, the processor draws

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def adapter(name, mib, outputs=0, vendor=0x10DE, software=False):
    return {"name": name, "vendor": vendor, "dedicated_mib": mib, "outputs": outputs, "software": software}


WARP = adapter("Microsoft Basic Render Driver", 0, vendor=graphics.MICROSOFT, software=True)
INTEL = 0x8086
# the user's PC (Д6.1): both monitors on the RTX, which DXGI lists twice; Intel idle; Windows' own renderer
USERS_PC = [adapter("RTX 5080", 15977, outputs=2), adapter("Intel(R) Graphics", 128, vendor=INTEL),
            adapter("RTX 5080", 15977), WARP]  # fmt: skip
LAPTOP = [adapter("Intel(R) Iris Xe", 128, outputs=1, vendor=INTEL), adapter("RTX 4060 Laptop", 8188), WARP]
LAPTOP_SCREEN_ON_CARD = [adapter("Intel(R) Iris Xe", 128, outputs=1, vendor=INTEL),
                         adapter("RTX 4060 Laptop", 8188, outputs=1), WARP]  # fmt: skip
INTEL_ONLY = [adapter("Intel(R) UHD 770", 128, outputs=1, vendor=INTEL), WARP]
CARD_ONLY = [adapter("RX 7800 XT", 16368, outputs=1, vendor=0x1002), WARP]
# a Mac with Apple Silicon (Д8.3): its chip, as Metal names it - an integrated adapter showing the screens
MAC_CHIP = [{**adapter("Apple M1 Pro", 0, outputs=1, vendor=graphics.APPLE), "metal": True}]


@pytest.mark.parametrize(("word", "adapters", "way", "index"), [
    ("auto", USERS_PC, "cpu", -1),  # an Intel-drawn frame went to the card anyway (Д6.1)
    ("integrated", USERS_PC, "integrated", 1),
    ("card", USERS_PC, "card", 0),  # the one with the monitors, not its twin without outputs
    ("cpu", USERS_PC, "cpu", -1),
    ("auto", LAPTOP, "integrated", 0),  # the screen hangs on the integrated graphics: the card is the models'
    ("card", LAPTOP, "card", 1),
    ("auto", LAPTOP_SCREEN_ON_CARD, "cpu", -1),  # a screen on the card too: its frames would cross
    ("auto", INTEL_ONLY, "integrated", 0),
    ("card", INTEL_ONLY, "cpu", -1),  # asked for what is not there: the processor
    ("auto", CARD_ONLY, "cpu", -1),  # the user's word: a card alone is not drawn with unless asked
    ("integrated", CARD_ONLY, "cpu", -1),
    ("card", CARD_ONLY, "card", 0),
    ("auto", [WARP], "cpu", -1),  # a virtual machine
    ("card", [], "cpu", -1),  # DXGI did not answer
    ("auto", MAC_CHIP, "integrated", 0),  # a Mac: Metal on the chip, its memory the models' own anyway (Д8.3)
    ("card", MAC_CHIP, "cpu", -1),  # a Mac has no card
    ("auto", [], "cpu", -1),  # an Intel Mac, a Mac whose Metal does not answer
])  # fmt: skip
def test_the_window_is_drawn_as_the_table_says(word, adapters, way, index):
    drawing = graphics.decide(word, adapters)
    assert (drawing.way, drawing.index) == (way, index), drawing
    assert drawing.why
    if index >= 0:
        assert drawing.adapter == adapters[index]["name"]


def test_the_persons_word_and_this_computers_adapters(tmp_path):
    """`ui/render` in app.ini, any other word read as «auto»; the adapters DXGI lists here, each with the screens on
    it; what each word chooses on this computer points at an adapter of that kind."""
    settings = QSettings(str(tmp_path / "app.ini"), QSettings.Format.IniFormat)
    assert graphics.asked(settings) == "auto"
    settings.setValue(graphics.SETTING, " Card ")
    assert graphics.asked(settings) == "card"
    settings.setValue(graphics.SETTING, "fast")
    assert graphics.asked(settings) == "auto"
    found = graphics.found_adapters()
    if sys.platform == "darwin":  # Apple Silicon's chip, Metal's (Д8.3); none - an Intel Mac, a Mac without Metal
        assert found in ([], [{"name": found[0]["name"] if found else "", "vendor": graphics.APPLE, "dedicated_mib": 0,
                               "software": False, "outputs": 1, "metal": True}])  # fmt: skip
        settings.setValue(graphics.SETTING, "auto")
        auto = graphics.choose(settings)
        assert (auto.way, auto.index, auto.reason) == (("integrated", 0, "chip") if found else ("cpu", -1, "elsewhere"))
        settings.setValue(graphics.SETTING, "card")
        assert graphics.choose(settings).way == "cpu"
        return
    if sys.platform != "win32":
        assert found == [] and graphics.choose(settings).way == "cpu"
        return
    assert found and all({"name", "vendor", "dedicated_mib", "software", "outputs"} <= set(a) for a in found)
    assert any(a["software"] for a in found)  # Windows' own renderer is always there
    for word in graphics.WAYS:
        settings.setValue(graphics.SETTING, word)
        drawing = graphics.choose(settings)
        if drawing.way == "cpu":
            assert drawing.index == -1
            continue
        chosen = found[drawing.index]
        assert not chosen["software"] and (chosen["dedicated_mib"] >= graphics.CARD_MIB) == (drawing.way == "card")
        assert word == drawing.way or (word == "auto" and drawing.way == "integrated")
    settings.setValue(graphics.SETTING, "auto")
    if any(a["outputs"] and a["dedicated_mib"] >= graphics.CARD_MIB for a in found):  # screens on a card, as the user's
        assert graphics.choose(settings).way == "cpu"


ASKS = """
import json, os, sys
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickWindow
from app.ui import graphics
graphics.use(graphics.Drawing(sys.argv[1], int(sys.argv[2]), "x", "the test"))
app = QGuiApplication([])
print(json.dumps({"api": QQuickWindow.graphicsApi().name, "backend": QQuickWindow.sceneGraphBackend(),
                  "index": os.environ.get("QT_D3D_ADAPTER_INDEX"), "vblank": os.environ.get("QT_D3D_NO_VBLANK_THREAD"),
                  "video": os.environ.get("QT_FFMPEG_DECODING_HW_DEVICE_TYPES")}))
"""


GRAPHICS_API = "Metal" if sys.platform == "darwin" else "Direct3D11"  # a Mac's chip (Д8.3)


@pytest.mark.parametrize(("way", "index", "api", "backend"), [
    ("cpu", -1, None, "software"),  # the software backend: Qt's API word stays its default until a window
    ("card", 0, GRAPHICS_API, ""),
    ("integrated", 1, GRAPHICS_API, ""),
])  # fmt: skip
def test_what_qt_is_asked_for_at_the_start(way, index, api, backend):
    """In a process of its own, as AFO starts: the processor - the software scene graph; an adapter - Direct3D 11 on
    its index, Qt's vblank thread off (on the card holding the monitors it never woke, Д6.1) - a Mac's chip, Metal
    (Д8.3); a video is decoded by the processor either way (48.12)."""
    left = ("QT_D3D_ADAPTER_INDEX", "QT_D3D_NO_VBLANK_THREAD", "QT_FFMPEG_DECODING_HW_DEVICE_TYPES")
    env = {k: v for k, v in os.environ.items() if k not in left}
    env["QT_QPA_PLATFORM"] = "offscreen"
    done = subprocess.run([sys.executable, "-c", ASKS, way, str(index)], cwd=PROJECT_ROOT, env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=60)  # fmt: skip
    assert done.returncode == 0, done.stderr
    said = json.loads(done.stdout.strip().splitlines()[-1])
    assert said["backend"] == backend and (api is None or said["api"] == api)
    assert said["video"] == ","
    if index >= 0 and sys.platform != "darwin":
        assert (said["index"], said["vblank"]) == (str(index), "1")
    else:  # a Mac's Metal is the chip's: no adapter's index, no vblank thread of Direct3D
        assert said["index"] is None and said["vblank"] is None


def test_a_window_on_graphics_that_never_drew_falls_back_to_the_processor(tmp_path):
    """Д6.3: a mark left in the data folder - a window drawn by graphics was shown and never drew its first frame (a
    crash, a driver that would not). This start the processor draws and says so once; that way is not tried again
    until the person chooses a way (Д6.4); another way is."""
    settings = QSettings(str(tmp_path / "app.ini"), QSettings.Format.IniFormat)
    settings.setValue(graphics.SETTING, "card")
    mark = tmp_path / graphics.MARK
    mark.write_text("card 4242", encoding="utf-8")
    fell = graphics.choose(settings, tmp_path, USERS_PC)
    assert (fell.way, fell.index, fell.fell) == ("cpu", -1, "card") and "never showed" in fell.why
    assert not mark.exists() and settings.value(graphics.FELL_SETTING) == "card"
    again = graphics.choose(settings, tmp_path, USERS_PC)  # the next start: still the processor, nothing to tell
    assert (again.way, again.fell) == ("cpu", "")
    settings.setValue(graphics.SETTING, "integrated")  # another way is tried
    assert graphics.choose(settings, tmp_path, USERS_PC).way == "integrated"
    settings.setValue(graphics.SETTING, "card")
    graphics.chosen_again(settings)  # the person chose a way in the settings
    assert (graphics.choose(settings, tmp_path, USERS_PC).way, settings.value(graphics.FELL_SETTING)) == ("card", None)
    mark.write_text("", encoding="utf-8")  # a mark cut short: a fall all the same
    assert graphics.choose(settings, tmp_path, USERS_PC).fell == "card"
    assert graphics.choose(settings, None, USERS_PC).way == "cpu"  # a second start reads no mark, and the fall holds


def test_the_mark_lives_from_the_window_shown_to_its_first_frame(qapp, tmp_path):  # noqa: F811
    """Д6.3: written as the window is shown - a window started hidden in the tray writes none until it is shown -,
    taken away at its first frame; another process's mark is not this one's to take."""
    from PySide6.QtCore import QCoreApplication, QUrl
    from PySide6.QtQuick import QQuickView

    view = QQuickView()
    view.setSource(QUrl("data:text/plain,"))
    view.resize(200, 100)
    first = graphics.FirstFrame(view, tmp_path, "card")
    mark = tmp_path / graphics.MARK
    try:
        for _ in range(20):
            QCoreApplication.processEvents()
        assert not mark.exists() and not first.drawn  # hidden: nothing drawn, nothing to fall from
        view.show()
        assert mark.read_text(encoding="utf-8") == f"card {os.getpid()}"  # written as it is shown, before a frame
        deadline = time.monotonic() + 10
        while not first.drawn and time.monotonic() < deadline:
            QCoreApplication.processEvents()
        assert first.drawn and not mark.exists()
        view.hide()
        view.show()  # shown again: drawn already, no mark
        for _ in range(20):
            QCoreApplication.processEvents()
        assert not mark.exists()
        mark.write_text("card 4242", encoding="utf-8")
        graphics.let_go(tmp_path)
        assert mark.exists()  # another process's: a restart's new window
    finally:
        view.close()
        view.deleteLater()


@pytest.mark.skipif(sys.platform != "win32", reason="Direct3D: Windows")
def test_the_window_is_built_and_drawn_by_direct3d():
    """Д6.5: the second way the window is drawn - Direct3D 11 - on Windows' own renderer (Microsoft Basic Render
    Driver: on every Windows, GitHub's too), a real window in a process of its own, as `python -m app` starts it:
    the mark from its showing to its first frame (Д6.3), the chat, the settings window, the command palette, a menu,
    the input's «Параметры», the Studio and the agent drawn (each a picture of many colours), no QML warning. Д7.5: the
    input's card is live glass, and each popup over the chat stands on live glass of its own (Д7.2); the navigator
    floats on it in every mode (Д14) - or, on Windows 11 22H2+, over the desktop (Д15.1). Hidden in the tray
    it keeps nothing of the graphics (Д6.6: the card's memory given back) and, shown again, draws again. The window is
    seen by nobody: no opacity, no taskbar. The script is the build's check of the program's folder
    (installer/build.py, Д6.7); here - the tests' Python."""
    done = subprocess.run([sys.executable, "-c", build.GRAPHICS_CHECK], cwd=PROJECT_ROOT, capture_output=True,
                          text=True, encoding="utf-8", timeout=180)  # fmt: skip
    assert done.returncode == 0, done.stderr[-3000:]
    said = json.loads(done.stdout.strip().splitlines()[-1])
    assert said["api"] == "Direct3D11" and said["drawn"] and said["marked"] and not said["left"], said
    assert said["kept"] == [False, False]
    glass = {}
    for step, width, height, colours, seen in said["looks"]:
        assert (width, height) == (1200, 800) and colours > 5, (step, colours)
        glass[step] = seen
    # the navigator: live glass over the window's ground - but on Windows 11 22H2+ it lies over the desktop, the
    # system's own glass under it and none of the window's (Д15.1)
    panel = 0 if sys.getwindowsversion().build >= 22621 else 1
    assert glass == {"chats": 1 + panel, "settings": 2 + panel, "palette": 2 + panel, "menu": 2 + panel,
                     "input": 2 + panel, "studio": panel, "agent": panel, "again": panel}, glass  # fmt: skip
    assert said["warnings"] == []


# Д6.8: the app's VideoPlayer in a window drawn by Direct3D 11 (Windows' own renderer), the app's engine (Theme, Visual)
# - the window grabbed again and again while the clip plays, as a dialog's frozen glass grabs it (Frost.take), and
# hidden and shown, as from the tray. Frames are counted by a QObject of this thread: a lambda on frameSwapped is Python
# on Qt's render thread
PLAYS = """
import json, os, sys, time
os.environ["QT_QPA_PLATFORM"] = "windows"  # Direct3D needs a real window: offscreen, Qt draws with the processor
from pathlib import Path
from PySide6.QtCore import QObject, Qt, QUrl, Slot
from app.ui import graphics
found = graphics.found_adapters()
warp = next(i for i, a in enumerate(found) if a["software"])
graphics.use(graphics.Drawing("integrated", warp, found[warp]["name"], "the test"))
from PySide6.QtWidgets import QApplication
app = QApplication([])
from PySide6.QtQuick import QQuickView
from app.ui.main import QML_DIR, QuickApp
from common.paths import data_paths
quick = QuickApp(app, data_paths().ensure(), connect=False, hidden=True)
clip = QUrl.fromLocalFile(sys.argv[1]).toString()
Path("plays.qml").write_text('import QtQuick\\nimport "' + QUrl.fromLocalFile(str(QML_DIR)).toString() + '"\\n'
                             + 'Rectangle { color: "black"; VideoPlayer { objectName: "player"; anchors.fill: parent; '
                             + 'source: "' + clip + '" } }', encoding="utf-8")  # an MP4, no WebP before it


class Count(QObject):
    n = 0
    @Slot()
    def seen(self):
        self.n += 1


def settle(until, seconds):
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


view = QQuickView(quick.engine, None)
view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
view.setFlags(view.flags() | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
view.setOpacity(0.0)  # seen by nobody, drawn all the same
view.resize(320, 320)
view.setSource(QUrl.fromLocalFile(str(Path("plays.qml").resolve())))
frames, told = Count(), Count()
view.frameSwapped.connect(frames.seen)
player = view.rootObject().findChild(QObject, "player")
teller = player.findChild(QObject, "videoTick") or player.findChild(QObject, "videoOutput")
teller.frameShown.connect(told.seen)
view.show()
settle(lambda: frames.n > 0 and told.n > 2, 30)
grabs = 0
end = time.monotonic() + 3
while time.monotonic() < end:  # a dialog opened while the clip plays: the window is grabbed for its frozen glass
    view.grabWindow()
    grabs += 1
    settle(lambda: False, 0.05)
view.hide()  # to the tray and back
settle(lambda: False, 0.5)
shown_at = frames.n
view.show()
settle(lambda: frames.n > shown_at, 20)
view.grabWindow()
grabs += 1
frame = player.property("frame")
print(json.dumps({"api": view.rendererInterface().graphicsApi().name, "grabs": grabs, "told": told.n,
                  "again": frames.n > shown_at, "frame": [frame.width(), frame.height()],
                  "drawn": [player.findChild(QObject, "videoShown").property("visible"),
                            player.findChild(QObject, "videoOutput").property("visible")],
                  "errors": [e.toString() for e in view.errors()], "warnings": quick.warnings}))
sys.stdout.flush()
os._exit(0)
"""


@pytest.mark.skipif(sys.platform != "win32", reason="Direct3D: Windows")
def test_a_video_on_a_window_drawn_by_direct3d_lets_the_window_be_grabbed_and_shown(tmp_path):
    """Д6.8: the video's VideoSurface paints in Python, and on graphics Qt paints it on its render thread - which waited
    for Python while the window's thread held it in grabWindow (a dialog's frozen glass, Frost.take) or showing the
    window: the window stood (10 runs in 12 of the build's player check, Д6.7). Drawn by graphics, the frames are Qt's
    VideoOutput's and their word is VideoTick's: the clip plays, its frames are told (the seek's one at a time, 48.12.8)
    with its size, the window is grabbed while it plays and shown again from the tray. On the old code it stands."""
    from tests.test_ui import COLOURS, mjpeg_mp4

    clip = tmp_path / "clip.mp4"
    clip.write_bytes(mjpeg_mp4(COLOURS * 3, side=96, fps=24))
    env = {**os.environ, "PYTHONPATH": str(PROJECT_ROOT)}
    try:
        done = subprocess.run([sys.executable, "-c", PLAYS, str(clip)], cwd=tmp_path, env=env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=90)  # fmt: skip
    except subprocess.TimeoutExpired as exc:
        pytest.fail(f"the window stood: {exc}"[:600])
    assert done.returncode == 0, done.stderr[-3000:]
    said = json.loads(done.stdout.strip().splitlines()[-1])
    assert said["api"] == "Direct3D11" and said["grabs"] > 10 and said["again"], said
    assert said["told"] > 5 and said["frame"] == [96, 96] and said["drawn"] == [True, False], said
    assert said["errors"] == [] and said["warnings"] == []


def test_a_window_drawn_by_the_processor_keeps_its_scene_when_hidden(qapp):  # noqa: F811
    """Д6.6: the processor's window has no video memory to give back - hidden in the tray it keeps its scene, and is
    there at once when shown (the graphics' window takes 0.1-0.3 s to its first frame again, Д6.1's tool)."""
    from app.ui.main import QuickApp
    from common.paths import data_paths

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        assert quick.window.isPersistentGraphics() and quick.window.isPersistentSceneGraph()
    finally:
        quick.close()


# Д7.2: AFO's window drawn by Direct3D 11 (Windows' own renderer), seen by nobody, with motion on: the light over the
# navigator where the mouse is - over a row of it too -; the settings window opened (its scale while it comes); a point
# of its glass beside its page before and after the work area under it turned red; whether a picture was taken for its
# glass (Frost.take); the input's card - its glass and the conversation under it. Frames are counted by a QObject of
# this thread: a slot on frameSwapped that is a lambda would be Python on Qt's render thread
LIVE = """
import json, os, sys, time
os.environ["QT_QPA_PLATFORM"] = "windows"  # Direct3D needs a real window: offscreen, Qt draws with the processor
from PySide6.QtCore import QMetaObject, QObject, QPoint, QPointF, QRectF, QSettings, Qt, Slot
from app.ui import graphics
found = graphics.found_adapters()
warp = next(i for i, a in enumerate(found) if a["software"])
graphics.use(graphics.Drawing("integrated", warp, found[warp]["name"], "the test"))
from PySide6.QtWidgets import QApplication
app = QApplication([])
from PySide6.QtTest import QTest
from app.ui.main import QuickApp
from common.paths import data_paths
paths = data_paths().ensure()
ini = QSettings(str(paths.root / "app.ini"), QSettings.Format.IniFormat)
ini.setValue("ui/theme", "dark")
ini.setValue("ui/motion", "on")  # the spring of a window coming
ini.sync()
quick = QuickApp(app, paths, connect=False, hidden=True)
window = quick.window
window.setFlags(window.flags() | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
window.setOpacity(0.0)  # seen by nobody, drawn all the same
window.resize(1200, 800)


class Frames(QObject):
    n = 0
    @Slot()
    def seen(self):
        self.n += 1


def settle(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        app.processEvents()
        time.sleep(0.01)


def named(name):
    return next(o for o in window.findChildren(QObject) if o.objectName() == name)


frames = Frames()
window.frameSwapped.connect(frames.seen)
window.show()
settle(30, lambda: frames.n > 0)  # a window on graphics is not grabbed before its first frame: that waits for ever
settle(0.5)
said = {"api": window.rendererInterface().graphicsApi().name, "drawn": frames.n > 0}
# the navigator floats as liquid glass (Д14): the rim beside the mouse lights up - with the mouse in its empty room
# and over a row of it, «Новый чат» (a hover of the glass's own under the rows would lose it)
side = named("sidebar")
rim = side.findChild(QObject, "liquidRim")
left = int(side.property("x"))


def edge_light(y):
    shot = window.grabWindow()
    return max(sum(shot.pixelColor(left + i, y).getRgb()[:3]) for i in range(4))


QTest.mouseMove(window, QPoint(700, 300))
settle(0.6)
away = [edge_light(420), edge_light(136)]
said["panel"] = []
for y, before in zip((420, 136), away):
    QTest.mouseMove(window, QPoint(left + 24, y))
    settle(0.6)
    said["panel"].append([round(rim.property("lit"), 2) if rim else -1, edge_light(y) - before])
QTest.mouseMove(window, QPoint(700, 300))
settle(0.5)
# its right edge under the mouse that drags its width (the user, 2026-12-10: «убрать линию а сделай световым боковой
# части как светиться при наведение мышкой»): the rim's light stands on that edge and runs far along it; no line of
# the grip's own - the corner outside the panel's rounding stays as it was
right = left + int(side.property("width"))
def right_light(y):
    shot = window.grabWindow()
    return max(sum(shot.pixelColor(right - 1 - i, y).getRgb()[:3]) for i in range(4))
corner = lambda: window.grabWindow().pixelColor(right - 1, int(side.property("y")) + 1).getRgb()
rest = [right_light(400), right_light(250), corner()]
QTest.mouseMove(window, QPoint(right, 400))
settle(0.8)
said["held"] = {"on": bool(side.property("held")), "lit": round(rim.property("lit"), 2) if rim else -1,
                "wide": round(rim.property("wide"), 2) if rim else -1,
                "by": right_light(400) - rest[0], "along": right_light(250) - rest[1],
                "corner": corner() == rest[2],
                "lines": [c.metaObject().className() for c in named("sidebarGrip").childItems()]}
QTest.mouseMove(window, QPoint(700, 300))
settle(0.5)
# the letters are Windows' own, in its own font (Д15.12: the user chose them by eye over the curves of Д15.7 -
# sharper; the colour of the screen's points at their sides comes with them). How far a point's channels part
# over the title's words is read for the record: curves 17, Windows' letters about 65, the first way over 100
from PySide6.QtGui import QFontDatabase
from PySide6.QtQuick import QQuickWindow
said["font"] = [quick.theme.uiFont, "Light" in QFontDatabase.styles(quick.theme.uiFont)]
title = named("titleWords")
box = title.mapRectToScene(QRectF(0, 0, 150, title.height())).toAlignedRect()
shot = window.grabWindow()
said["letters"] = [QQuickWindow.textRenderType().name,
                   max(max(c) - min(c) for c in (shot.pixelColor(x, y).getRgb()[:3]
                                                 for x in range(box.left(), box.right())
                                                 for y in range(box.top(), box.bottom())))]
# a button is a bead of glass (Д15.7): the input's «Параметры» - the light along its rim, up, against its fill
chip = named("chatParams")
at = chip.mapRectToScene(QRectF(0, 0, chip.width(), chip.height()))
def lightness(x, y):
    return shot.pixelColor(int(x), int(y)).lightness()
said["beads"] = [sum(1 for o in window.findChildren(QObject) if o.objectName() == "beadGlass"),
                 max(lightness(at.left() + 16 + i, at.top() + j) for i in range(8) for j in range(2))
                 - lightness(at.left() + 16, at.center().y())]
# what scrolls goes out softly at the edge it scrolls under (Д15.7): a white list of 800 points in a room of 200 - at
# its start its top is whole and its bottom fades; scrolled on, its top fades too; its middle stays
from PySide6.QtCore import QUrl
from PySide6.QtQml import QQmlComponent
from app.ui.main import QML_DIR
rows = QQmlComponent(quick.engine)
rows.setData(b'import QtQuick\\nimport "' + QUrl.fromLocalFile(str(QML_DIR)).toString().encode() + b'"\\n'
             b'Flickable { id: rows; x: 700; y: 300; z: 1000; width: 120; height: 200; contentHeight: 800; clip: true;'
             b' layer.enabled: Theme.effects; layer.effect: EdgeFade { scrolled: rows }'
             b' Rectangle { width: 120; height: 800; color: "#ffffff" } }', QUrl())
scrolled = rows.create()
scrolled.setParentItem(window.contentItem())
settle(0.5)
def column():
    seen = window.grabWindow()
    return [seen.pixelColor(760, 300 + down).lightness() for down in (1, 100, 198)]
said["fade"] = [column()]
scrolled.setProperty("contentY", 300)
settle(0.4)
said["fade"].append(column())
scrolled.setParentItem(None)
settle(0.2)
# the input's card (Д11): liquid glass lights its rim - its top edge against the glass 14 points in
glassed = named("composer").findChild(QObject, "liveGlass")
said["rims"] = sum(1 for o in window.findChildren(QObject) if o.objectName() == "liquidRim")
if glassed is not None:
    shot = window.grabWindow()
    top = glassed.mapToScene(QPointF(glassed.width() / 2, 0))
    x, y = int(top.x()), int(round(top.y()))
    def brightness(at_y):
        c = shot.pixelColor(x, at_y)
        return c.red() + c.green() + c.blue()
    said["rim_lit"] = max(brightness(y + i) for i in range(3)) - brightness(y + 14)
# a menu's glass keeps the hairline its owner asks for (edge), over the rim's light
menu = named("modelMenu")
QMetaObject.invokeMethod(menu, "open")
settle(2, lambda: menu.property("opened"))
settle(0.3)
held = menu.property("background").findChild(QObject, "liveGlass")
edge = held.findChild(QObject, "glassEdge") if held is not None else None
said["menu_edge"] = edge is not None and edge.isVisible()  # seen only when its owner asks for a hairline
QMetaObject.invokeMethod(menu, "close")
settle(2, lambda: not menu.property("visible"))
# the desktop under the side panel (Д15.1): the window keeps its alpha, Windows was asked for Acrylic (read back); the
# panel's own shape lets it through by the slider's share - the margin round the floating panel, its corner outside
# the rounding, the title bar and the work area do not; Windows itself hears the window is active
import ctypes
from ctypes import wintypes
hwnd = int(window.winId())
# shown and never made active - no focus is the test window's, as a window that comes up behind a video's -,
# Windows still holds it for an active one (Д15.15): its WINDOWINFO's status says so
class Held(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("window", wintypes.RECT), ("client", wintypes.RECT),
                ("style", wintypes.DWORD), ("ex_style", wintypes.DWORD), ("status", wintypes.DWORD),
                ("borders_x", wintypes.UINT), ("borders_y", wintypes.UINT), ("atom", wintypes.ATOM),
                ("version", wintypes.WORD)]
held_first = Held()
held_first.size = ctypes.sizeof(held_first)
ctypes.windll.user32.GetWindowInfo(hwnd, ctypes.byref(held_first))
at_first = [held_first.status & 1, getattr(quick.snap, "woken", 0)]  # WS_ACTIVECAPTION; told by AFO itself
def dwm(attribute):
    value = ctypes.c_int(-1)
    refused = ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value))
    return -1 if refused else value.value
sx, sy, sw, sh = (int(side.property(k)) for k in ("x", "y", "width", "height"))
free = (sx + sw // 2, sy + sh * 3 // 5)  # between the chats and the machine: nothing lies there
def alphas():
    shot = window.grabWindow()
    return {"panel": shot.pixelColor(*free).alpha(), "margin": shot.pixelColor(sx // 2, free[1]).alpha(),
            "corner": shot.pixelColor(sx + 1, sy + 1).alpha(), "work": shot.pixelColor(900, 560).alpha(),
            "title": shot.pixelColor(900, 20).alpha()}
said["desk"] = {"on": quick.theme.property("systemGlass"), "alpha": window.format().alphaBufferSize(),
                "backdrop": dwm(38), "dark": dwm(20), "usual": alphas(),
                "caption": getattr(quick, "glass_asked", {}).get("caption", -1), "at_first": at_first}
quick.controller.setGlass(60)
settle(0.4)
said["desk"]["sixty"] = alphas()["panel"]
quick.controller.setGlass(35)
settle(0.4)
send = ctypes.windll.user32.SendMessageW
send.argtypes = [wintypes.HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM]
before = quick.snap.activations if quick.snap is not None and hasattr(quick.snap, "activations") else -1
send(hwnd, 0x0086, 1, 0)  # WM_NCACTIVATE
said["desk"]["activations"] = quick.snap.activations - before if before >= 0 else 0
# and told that it is behind now, Windows still holds it for an active one: its glass stays live
class WindowInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("window", wintypes.RECT), ("client", wintypes.RECT),
                ("style", wintypes.DWORD), ("ex_style", wintypes.DWORD), ("status", wintypes.DWORD),
                ("borders_x", wintypes.UINT), ("borders_y", wintypes.UINT), ("atom", wintypes.ATOM),
                ("version", wintypes.WORD)]
said["desk"]["let_go"] = send(hwnd, 0x0086, 0, 0)  # 1: the change of the active window may go on
info = WindowInfo()
info.size = ctypes.sizeof(info)
ctypes.windll.user32.GetWindowInfo(hwnd, ctypes.byref(info))
said["desk"]["behind"] = info.status & 1  # WS_ACTIVECAPTION
win = named("settingsWindow")
scales = []
quick.controller.openUi("settings-look")
end = time.monotonic() + 1.0
while time.monotonic() < end:
    app.processEvents()
    scales.append(win.property("scale"))
    time.sleep(0.005)
settle(0.5)
point = QPoint(int(win.property("x") + win.property("width") - 18), int(win.property("y") + 300))  # beside the page
before = window.grabWindow().pixelColor(point)
named("workArea").setProperty("color", "#ff0000")
settle(1.0)
after = window.grabWindow().pixelColor(point)
said.update({"scales": [min(scales), max(scales)], "red": after.red() - before.red(), "taken": quick.frost.taken,
             "glass": win.property("background").findChild(QObject, "liveGlass") is not None})
card = named("composer").findChild(QObject, "liveGlass")
chat = card.property("under") if card else None
# the conversation goes out softly at its edge too (Д15.8): its own layer, through the fade
from PySide6.QtQml import QQmlProperty
said["chat_fades"] = bool(chat is not None and QQmlProperty(chat, "layer.enabled").read()
                          and QQmlProperty(chat, "layer.effect").read() is not None)
said["input"] = [chat is not None and chat.inherits("QQuickListView"),
                 round(chat.mapToScene(QPointF(0, chat.height())).y()) if chat else 0,
                 round(card.mapToScene(QPointF(0, card.height())).y()) if card else 0]
# a question over the settings window keeps the popup's colour: its live glass would show the main window through
# the settings (Д15.2); alone over the window it stands on live glass. And the panel from the right is liquid glass
from PySide6.QtCore import QCoreApplication, QEvent
ask = named("confirmDialog")
ground = ask.property("background")
def on_glass():  # what a Loader let go is deleted when the events are gone through: here, by hand
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    return ground.findChild(QObject, "liveGlass") is not None
QMetaObject.invokeMethod(ask, "open")
settle(2, lambda: ask.property("opened"))
said["over"] = [bool(ground.property("overPopup")), on_glass()]
QMetaObject.invokeMethod(ask, "close")
QMetaObject.invokeMethod(win, "close")
settle(2, lambda: not win.property("visible") and not ask.property("visible"))
QMetaObject.invokeMethod(ask, "open")
settle(2, lambda: ask.property("opened"))
said["alone"] = [bool(ground.property("overPopup")), on_glass()]
QMetaObject.invokeMethod(ask, "close")
settle(2, lambda: not ask.property("visible"))
sheet = named("contextSheet")
QMetaObject.invokeMethod(sheet, "open")
settle(2, lambda: sheet.property("opened"))
said["sheet"] = sheet.property("background").findChild(QObject, "liveGlass") is not None
QMetaObject.invokeMethod(sheet, "close")
settle(2, lambda: not sheet.property("visible"))
quick.theme.setMode("light")
settle(0.3)
said["desk"]["light"] = dwm(20)  # Windows' glass goes light with the theme
said["warnings"] = quick.warnings
print(json.dumps(said))
sys.stdout.flush()
os._exit(0)
"""


@pytest.mark.skipif(sys.platform != "win32", reason="Direct3D: Windows")
def test_a_window_drawn_by_direct3d_stands_on_live_glass_with_a_light_and_a_spring():
    """Design.md, Д7.2: drawn by graphics, the glass is live - the settings window shows the window under it blurred
    as it changes: the work area under it turned red, its glass turns red too (the frozen picture of the processor,
    taken once as it opened, stays as it was), and no picture is taken for it. It comes growing from 0.96 with a
    spring. The input's card is glass over the conversation, which runs on under it. The navigator floats as liquid
    glass (Д14, the user's choice 2026-12-10): its rim beside the mouse lights up - over its rows too, where a hover of
    the glass's own under them would lose it. On the old code: a frozen picture, no spring, no light. Windows' own
    renderer draws it - on a locked screen too.
    Д11, Т15 (the user's path 1, 2026-12-09): the glass is liquid - bent at its edge, its rim catching the light: the
    input's card's top edge well brighter than the glass inside (the plain glass's hairline: +49). Its shaders load (no
    QML warning), the settings window's glass stays live under it, and a menu's keeps its hairline (the probe lost
    it).
    Д15.1 (the user's word, 2026-12-10: «под этой панелью нужно убрать фон приложение а сделать пустым… оно будет
    реагировать на все изменение в рабочему столу»): on Windows 11 22H2+ the window is see-through under the floating
    panel's own shape - Windows' Acrylic is asked for and read back, the panel's tint lets the slider's share through
    (35 %: an alpha of 166; 60 %: 102), the margin round the panel, its corner outside the rounding, the title bar and
    the work area stay opaque; WM_NCACTIVATE reaches Windows (else it draws an inactive window's grey) - and as an
    active window's even when the window goes behind: seen live 2026-12-10, the glass of a window behind was a flat
    grey, and held for active it shows the desktop on -; its glass goes dark and light with the theme. On the old code:
    an opaque window, no backdrop.
    Д15.7 (the user, 2026-12-10, at 2560×1440 and 100 %: «какой-то синий линия у одной вершены слова afo», «вся
    программа… как буд-то низко разрешение», «нужно стеклянная кнопки как у мака», «нужно плавный уход в верх а не
    резкий»): letters are drawn as curves - no colour at their sides (the old way: red and blue over 100 of 255
    apart); a button is a bead of glass, the light along its rim well brighter than its fill (the old hairline: +15);
    what scrolls fades out at the edge it scrolls under and is whole at an end it stands at (the old code cut it
    straight).
    Д15.12 (the user, 2026-12-11, of the curves: «тексты в ПО не чёткие как будто они низко качественные»; shown
    the same words three ways on their screen: «вариант В чётче»): the letters are Windows' own and the window's
    font is its Segoe UI, which has the large headings' light face. On the old code: curves, Inter."""
    done = subprocess.run([sys.executable, "-c", LIVE], cwd=PROJECT_ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=120)  # fmt: skip
    assert done.returncode == 0, done.stderr[-3000:]
    said = json.loads(done.stdout.strip().splitlines()[-1])
    assert said["api"] == "Direct3D11" and said["drawn"], said
    if sys.getwindowsversion().build >= 22621:  # Windows 11 22H2: the first with a window's system backdrop
        desk = said["desk"]
        assert desk["on"] and desk["alpha"] == 8 and desk["backdrop"] == 3, desk
        usual = desk["usual"]
        assert abs(usual["panel"] - round(0.65 * 255)) <= 3 and abs(desk["sixty"] - round(0.4 * 255)) <= 3, desk
        assert usual["margin"] == usual["corner"] == usual["work"] == usual["title"] == 255, desk
        assert desk["dark"] == 1 and desk["light"] == 0 and desk["activations"] == 1, desk
        assert desk["let_go"] == 1 and desk["behind"] == 1, desk  # behind too, an active window's glass: live
        # and from its first show, never made active (Д15.15; the user, 2026-12-11: «когда ты его запустил оно было
        # не прозрачным я смотрел видео в это время и при закрытие этого видео стекло нашего ПО заработал»): AFO
        # itself told Windows so. On the old code: a window behind's, a flat colour, till the person went to it
        assert desk["at_first"][0] == 1 and desk["at_first"][1] >= 1, desk
        # Windows was asked to paint no title bar colour of its own over the glass, and did not refuse (Д15.8):
        # the person's accent colour stood as a band at the top of the see-through panel
        assert desk["caption"] == 0, desk
    # Д15.2: a question over the settings window - no hole through the settings; alone - live glass; the inspector too
    assert said["over"] == [True, False] and said["alone"] == [False, True] and said["sheet"], said
    assert said["red"] > 8 and said["glass"] and said["taken"] == 0, said  # live: about +19 of 255 through the tint
    assert said["scales"][0] <= 0.97, said
    for lit, brighter in said["panel"]:  # the rim beside the mouse: in its room, over a row
        assert lit == 1 and brighter >= 30, said["panel"]
    held = said["held"]  # the edge that is dragged: lit by the mouse and far along the side, no line of its own
    assert held["on"] and held["lit"] == 1 and held["wide"] == 1 and held["lines"] == [], held
    assert held["by"] >= 30 and held["along"] >= 15 and held["corner"], held
    over_chat, chat_bottom, card_bottom = said["input"]
    assert said["chat_fades"], "the conversation goes out softly at its edge (Д15.8)"
    assert over_chat and chat_bottom >= card_bottom, said
    assert said["rims"] >= 1 and said["rim_lit"] >= 90, said  # the rim's light: +234 of 765 at its brightest
    assert said["menu_edge"], said
    way, _fringe = said["letters"]
    assert way == "NativeTextRendering" and said["font"] == ["Segoe UI", True], (said["letters"], said["font"])
    beads, rim_light = said["beads"]
    assert beads >= 2 and rim_light >= 40, said["beads"]
    (top, middle, bottom), (top_on, middle_on, bottom_on) = said["fade"]
    assert top >= 250 and middle >= 250 and bottom <= 120, said["fade"]  # at its start: whole at the top
    assert top_on <= 120 and middle_on >= 250 and bottom_on <= 120, said["fade"]  # scrolled on: soft at both
    assert said["warnings"] == []


LIQUID = """
import json, os, sys, time
os.environ["QT_QPA_PLATFORM"] = "windows"  # Direct3D needs a real window: offscreen, Qt draws with the processor
from PySide6.QtCore import QObject, QPoint, QPointF, QRectF, QSettings, Qt, Slot
from app.ui import graphics
found = graphics.found_adapters()
warp = next(i for i, a in enumerate(found) if a["software"])
graphics.use(graphics.Drawing("integrated", warp, found[warp]["name"], "the test"))
from PySide6.QtWidgets import QApplication
app = QApplication([])
from PySide6.QtTest import QTest
from PySide6.QtQuick import QQuickItem
from app.ui.main import QuickApp
from common.paths import data_paths
paths = data_paths().ensure()
ini = QSettings(str(paths.root / "app.ini"), QSettings.Format.IniFormat)
ini.setValue("ui/theme", "dark")
ini.setValue("ui/motion", "on")  # the light that follows the mouse
ini.setValue("ui/glass", "60")
ini.sync()
quick = QuickApp(app, paths, connect=False, hidden=True)
window = quick.window
window.setFlags(window.flags() | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
window.setOpacity(0.0)  # seen by nobody, drawn all the same
window.resize(1200, 800)


class Frames(QObject):
    n = 0
    @Slot()
    def seen(self):
        self.n += 1


def settle(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        app.processEvents()
        time.sleep(0.01)


def named(name):
    return next(o for o in window.findChildren(QObject) if o.objectName() == name)


frames = Frames()
window.frameSwapped.connect(frames.seen)
window.show()
settle(30, lambda: frames.n > 0)  # a window on graphics is not grabbed before its first frame: that waits for ever
work, side = named("workArea"), named("sidebar")
own = work.property("color")
for part in (work, side):  # white under the settings window: the brightest that can lie under its glass
    part.setProperty("color", "#ffffff")
win = named("settingsWindow")
quick.controller.openUi("settings-look")
settle(2, lambda: win.property("opened"))
settle(1.2)  # its spring, the lens settling
glass = win.property("background").findChild(QObject, "liveGlass")
said = {"api": window.rendererInterface().graphicsApi().name, "glass": glass is not None,
        "masks": [o.objectName() for o in window.findChildren(QObject) if o.objectName() == "liquidWords"]}
x0, y0, w, h = (win.property(k) for k in ("x", "y", "width", "height"))
shot = window.grabWindow()
# every word on the settings window over the white: its ink, and the glass round it - the median of the half of its
# box's points farthest from the ink
def drawn(item):
    yield item
    for child in item.childItems():
        yield from drawn(child)


words = []
for item in drawn(win.property("contentItem")):
    if not item.inherits("QQuickText") or not item.isVisible() or not item.property("text"):
        continue
    wide = min(item.width(), item.property("contentWidth"))  # the window's words begin at their left
    box = item.mapRectToScene(QRectF(0, 0, wide, item.height())).toAlignedRect()
    if box.left() < x0 + 4 or box.right() > x0 + w - 4 or box.top() < y0 + 4 or box.bottom() > y0 + h - 4:
        continue
    if box.width() < 4 or box.height() < 4:
        continue
    ink = item.property("color")
    points = []
    for y in range(box.top(), box.bottom() + 1):
        for x in range(box.left(), box.right() + 1):
            c = shot.pixelColor(x, y)
            points.append((abs(c.red() - ink.red()) + abs(c.green() - ink.green()) + abs(c.blue() - ink.blue()),
                           c.red(), c.green(), c.blue()))
    far = sorted(points)[len(points) // 2:]
    ground = [sorted(p[i] for p in far)[len(far) // 2] for i in (1, 2, 3)]
    words.append([item.property("text")[:40], ink.name(), "#%02x%02x%02x" % tuple(ground)])
said["words"] = words
# one glass under words and between them (Д15.7): just left of the window's own title, «Настройки», as where nothing
# lies - the old glass was denser under its words than between them
named_so = next(i for i in drawn(win.property("contentItem"))
                if i.inherits("QQuickText") and i.property("text") == "Настройки")
at = named_so.mapToScene(QPointF(-5, named_so.height() / 2)).toPoint()
c = shot.pixelColor(at)
said["by_a_word"] = c.red() + c.green() + c.blue()
# where nothing lies - under the page's last card, well in from the edge: 60 % of the white and 10 %
spot = QPoint(int(x0 + w - 40), int(y0 + h - 20))
said["free"] = []
for share in (60, 10):
    quick.controller.setGlass(share)
    settle(0.4)
    c = window.grabWindow().pixelColor(spot)
    said["free"].append(c.red() + c.green() + c.blue())
# and the white beside the window, dimmed as the window behind a dialog is: what the glass shows is that same dimmed
# scene - no brighter than it (the user, 2026-12-10: «у окно настройки в верхний части есть какие-то пятна»)
c = window.grabWindow().pixelColor(QPoint(int(x0 + w + 30), int(y0 + h - 20)))
said["beside"] = c.red() + c.green() + c.blue()
# the rim's light by the mouse: the right edge, away from the light up and to the left, with the mouse beside it and
# with the mouse at the far side - over the work area's own dark colour
work.setProperty("color", own)
said["rim"] = []
for x in (x0 + w - 30, x0 + 30):
    QTest.mouseMove(window, QPoint(int(x), int(y0 + h / 2)))
    settle(0.6)
    shot = window.grabWindow()
    at_y = int(y0 + h / 2 + 40)
    said["rim"].append(max(sum(shot.pixelColor(int(x0 + w) - i, at_y).getRgb()[:3]) for i in range(1, 5)))
# its lens at rest: how far in it bends and how far a point at the very edge is taken from
lens = next(i for i in drawn(window.contentItem()) if i.objectName() == "liquidLens" and abs(i.width() - w) < 1)
said["lens"] = [lens.property("rim"), lens.property("bend")]
# black and white lines under its bottom edge, along it - no colour under the glass: none may come out at its edge
from PySide6.QtCore import QUrl
from PySide6.QtQml import QQmlComponent
lines = QQmlComponent(quick.engine)
lines.setData(b"import QtQuick\\nColumn { Repeater { model: 500; Rectangle { width: 4000; height: 2;"
              b" color: index % 2 ? '#ffffff' : '#000000' } } }", QUrl())
drawn_lines = lines.create()
drawn_lines.setParentItem(work)
drawn_lines.setZ(1000)
settle(0.6)
shot = window.grabWindow()
middle, bottom = int(x0 + w / 2), int(y0 + h)
said["edge_colour"] = max(max(c) - min(c) for c in (shot.pixelColor(x, y).getRgb()[:3]
                                                   for x in range(middle - 150, middle + 150)
                                                   for y in range(bottom - 24, bottom - 3)))
# words under the glass are not read through it (Д15.2): bars as tall as a line of words, black and white, under a
# question's glass - where nothing lies on it and its edge is far, the glass's brightness runs on evenly
from PySide6.QtCore import QMetaObject
drawn_lines.setVisible(False)
QMetaObject.invokeMethod(win, "close")
settle(2, lambda: not win.property("visible"))
bars = QQmlComponent(quick.engine)
bars.setData(b"import QtQuick\\nColumn { Repeater { model: 100; Rectangle { width: 4000; height: 10;"
             b" color: index % 2 ? '#ffffff' : '#000000' } } }", QUrl())
drawn_bars = bars.create()
drawn_bars.setParentItem(work)
drawn_bars.setZ(1000)
ask = named("confirmDialog")
QMetaObject.invokeMethod(ask, "open")
settle(2, lambda: ask.property("opened"))
settle(1.2)
shot = window.grabWindow()
ax, ay, ah = int(ask.property("x")), int(ask.property("y")), int(ask.property("height"))
run = [sum(shot.pixelColor(ax + 120, y).getRgb()[:3]) for y in range(ay + 44, ay + ah - 44)]
said["bars"] = [max(run) - min(run), len(run), ah]
said["blur"] = [ask.property("background").findChild(QObject, "liveBlur").property("blurMax"),
                ask.property("background").findChild(QObject, "liquidTaken").property("textureSize").width(),
                int(ask.property("width"))]
said["warnings"] = quick.warnings
print(json.dumps(said))
sys.stdout.flush()
os._exit(0)
"""


@pytest.mark.skipif(sys.platform != "win32", reason="Direct3D: Windows")
def test_liquid_glass_shows_the_sliders_share_and_its_words_read_over_white():
    """Design.md, Д13 (the user's word, 2026-12-09: «нет отражения, нет изгибания света… как у Mac»; «не настолько
    прозрачным, чтобы текста не было видно… где-то 30–40 %», a slider): drawn by graphics, the settings window over a
    white work area - the brightest that can lie under its dark glass. At 60 % every word on it reads at 4.5:1 against
    the glass round it: the glass holds its brightness in the band. It shows the slider's share of what is under it -
    at 60 % brighter over the white than at 10 %. With the mouse beside its right edge, away from the light up and to
    the left, the rim there lights up. Its edge bends gently and brings no colour out of what lies under it (the user,
    2026-12-10: «искажение очень сильное… текст искажается радужно»): black and white lines under its bottom edge stay
    black, white and grey there. On the old code: the glass as dense at 60 % as ever, the rim the same wherever the
    mouse is, the edge turning what is under it over and into a rainbow.
    Д15.7 (the user, 2026-12-10: under the words and icons of the search window «какой-то матовое поверхность нужно
    это убрать нужно сделать чистым»): the glass no longer knows where words lie on it - no mask of them is made -
    and is one glass under them and between them: beside the settings' own title it is as bright as where nothing
    lies (the glass of Д13: 100 of 765 apart over the white).
    Д15.2 (the shots of 2026-12-10: the conversation's words were read through a menu between its own rows): what lies
    under the glass is taken at a quarter of its points and blurred hard - bars as tall as a line of words, black and
    white, under a question's glass leave its brightness all but even (21 of 765; the glass of Д13: 61).
    Д15.14 (the user, 2026-12-11: «вообще эффекта стекла не видно цвета обекта под ним»; of three glasses shown
    they chose the first): past the usual share the glass may be brighter - at 60 % over the white up to 77 of 255 a
    channel (it was 55 at every share); the words on the settings window still read there."""
    from tests.test_ui_bounds import contrast

    done = subprocess.run([sys.executable, "-c", LIQUID], cwd=PROJECT_ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=120)  # fmt: skip
    assert done.returncode == 0, done.stderr[-3000:]
    said = json.loads(done.stdout.strip().splitlines()[-1])
    assert said["api"] == "Direct3D11" and said["glass"] and said["masks"] == [], said
    assert len(said["words"]) >= 10, said
    for text, ink, ground in said["words"]:
        assert contrast(ink, ground) >= 4.5, (text, ink, ground, round(contrast(ink, ground), 2))
    sixty, ten = said["free"]
    # the white under it shows - more of it at 60 % than at 10 % - as far as the band lets: at 10 % no brighter than
    # 55 of 255 a channel, at the slider's end - where the band is the wide one (Д15.14) - than 77; and no brighter
    # than the dimmed white beside the window (bare, it showed through as light spots)
    assert sixty - ten >= 15 and ten <= 3 * 56 and sixty <= 3 * 78, said["free"]
    assert sixty <= said["beside"] + 30, (said["free"], said["beside"])
    # one glass under words and between them: beside the window's title as where nothing lies (the old glass: 100 apart)
    assert abs(said["by_a_word"] - sixty) <= 15, (said["by_a_word"], sixty)
    near, far = said["rim"]
    assert near - far >= 40, said["rim"]
    rim, bend = said["lens"]  # at most 1.8 times larger at the very edge, never turned over (Д13.7)
    assert 2 * bend / rim <= 0.45, said["lens"]
    assert said["edge_colour"] <= 30, said["edge_colour"]  # no rainbow out of black and white
    uneven, points, _tall = said["bars"]
    assert points >= 40 and uneven <= 35, said["bars"]  # no line of words is seen through the glass
    blur, taken, wide = said["blur"]
    assert blur >= 64 and taken <= wide / 4 + 1, said["blur"]
    assert said["warnings"] == []


@pytest.mark.skipif(not (mac_hardware.here() and mac_hardware.metal_device()), reason="a Mac's chip, Metal")
def test_a_macs_window_is_drawn_by_metal_on_its_chip_with_the_live_glass():
    """Design.md, Д8.3 (the user's word: «если это мак нового поколение то метал»): on Apple Silicon «Авто» draws the
    window with Metal on the chip - its memory is the models' own anyway -, and what only graphics draws comes: live
    glass under the settings window and under the input's card, the light of the glass's rim (Д7.2, Д11). The mark of
    a window on graphics lives from its showing to its first frame (Д6.3). The script is AFO.app's own check
    (installer/build.py). On the old code: the processor, no glass.
    Д15.11: AFO's own shaders - the liquid lens, the rim's light, a button's bead, a list's fade (Д11-Д15) - are baked
    for Metal too and drawn by it on the chip, none failed; the check that looked for the light of Д7.2, gone with
    Д15, found no glass.
    Д15.17: where macOS has Liquid Glass the settings window stands on a plate of it, the input's card on the live
    glass still; the check that counted two live glasses found one."""
    from app.ui import mac_window

    done = subprocess.run([sys.executable, "-c", build.METAL_CHECK], cwd=PROJECT_ROOT, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=120)  # fmt: skip
    assert done.returncode == 0, done.stderr[-3000:]
    said = json.loads(done.stdout.strip().splitlines()[-1])
    assert (said["way"], said["reason"], said["api"]) == ("integrated", "chip", "Metal"), said
    assert said["frames"] > 0 and said["drawn"] and said["marked"] and not said["left"] and said["effects"], said
    assert said["glass"] == ["liquidRim", "liveGlass"] and said["warnings"] == [], said
    assert said["plates"] == (1 if mac_window.liquid_glass() else 0) and said["seen"] + said["plates"] >= 2, said
    assert said["unbaked"] == [] and said["failed"] == [], said
    assert set(said["compiled"]) >= set(said["shaders"]) >= {"bead.frag.qsb", "fade.frag.qsb", "liquid.frag.qsb",
                                                             "rim.frag.qsb"}, said  # fmt: skip


MAC_GLASS = """
import json, os, sys, time
os.environ["QT_QPA_PLATFORM"] = "cocoa"
from PySide6.QtCore import QObject, QSettings
from app.ui import graphics, mac_window
graphics.use(graphics.choose(QSettings(), None, graphics.found_adapters()))
from PySide6.QtWidgets import QApplication
app = QApplication([])
from app.ui.main import QuickApp
from common.paths import data_paths
paths = data_paths().ensure()
ini = QSettings(str(paths.root / "app.ini"), QSettings.Format.IniFormat)
ini.setValue(mac_window.SYSTEM_GLASS, sys.argv[1])
ini.sync()
quick = QuickApp(app, paths, connect=False, hidden=True)
window = quick.window
window.setOpacity(0.0)
window.show()
def settle(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
settle(1.0)
panel = window.findChild(QObject, "sidebar")
# the panel at its usual width: the runs of this test share one app.ini, and the width one run dragged it to was
# the next one's start - 90 more did not fit a window as narrow as a small screen leaves it (GitHub's Mac, 924)
quick.controller.setSidebarWidth(0)
settle(0.3)
def seen():
    return {"panel": [panel.property("x"), panel.property("width")], "window": [window.width(), window.height()],
            "theme": quick.theme.dark, **mac_window.glass_under(window)}
said = {"glass": quick.theme.systemGlass, "under": mac_window.material_under(window),
        "alpha": window.format().alphaBufferSize(), "ground": window.findChild(QObject, "ground").property("visible"),
        "around": window.findChild(QObject, "groundAround") is not None,
        "desk": panel.property("desk"), "asked": quick.glass_asked, "first": seen()}
quick.controller.setSidebarWidth(int(panel.property("width")) + 90)  # the panel's edge dragged
settle(0.4)
said["wider"] = seen()
window.resize(window.width() - 100, window.height() - 80)
settle(0.4)
said["smaller"] = seen()
quick.controller.setTheme("light" if quick.theme.dark else "dark")
settle(0.4)
said["other"] = seen()
said["warnings"] = quick.warnings
quick.close()
print(json.dumps(said))
"""


@pytest.mark.skipif(not (mac_hardware.here() and mac_hardware.metal_device()), reason="a Mac's chip, Metal")
def test_macos_own_glass_stands_under_a_macs_side_panel(qapp):  # noqa: F811 - the fixture
    """Design.md, Д15.16 (the user, 2026-12-11, of the working copy's window on the Mac: «где liquid glass оно не
    работает нужно сделать жидкий стекло через сам мак»; of the plan's first two steps: «Да, шаги 1 и 2»). On a
    window drawn by Metal, where macOS has Liquid Glass (macOS 26 and later), it stands under Qt's view by itself -
    no word in app.ini, as Windows 11 turns its own glass on: the window is not opaque and has an alpha channel, its
    ground is drawn round the side panel's rounded shape only (Д15.1's layout: GroundAround.qml, Glass.qml's
    `desk`), and under the panel lies NSGlassEffectView - a strip from the window's left edge to the panel's right
    one and GLASS_SLACK more, as tall as the window. The strip follows the panel's edge when it is dragged and the
    window's height when it is resized; it is dark or light as AFO's theme, and changes with it.
    `ui/macGlass=own` keeps the window's own glass: nothing of AppKit's under it. An older macOS has no such view:
    the window's own glass, and with `ui/macGlass=system` the sidebar's material under the whole view (the trial
    of Д8.4). What is Windows' own keeps silent on a Mac whatever the word: nothing is asked of DWM (Д15.1, Д15.8).
    A Qt without a window of AppKit's (the tests' offscreen one) never has that glass, whatever the word: it has
    nothing to put it under, and a window that believed in it left its ground undrawn (the ground's tests found it).
    On the code before: without a word nothing stood under the window, and with it - the older material."""
    from app.ui import mac_window

    class Asked:
        def value(self, key, default=None):
            return "system"

    assert qapp.platformName() == "offscreen" and not mac_window.wants_system_glass(Asked())
    liquid = mac_window.liquid_glass()
    for word in ("", "system", "own"):
        on = word == "system" or (word == "" and liquid)
        done = subprocess.run([sys.executable, "-c", MAC_GLASS, word], cwd=PROJECT_ROOT, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=120)  # fmt: skip
        assert done.returncode == 0, done.stderr[-3000:]
        said = json.loads(done.stdout.strip().splitlines()[-1])
        assert said["glass"] is on and said["under"] is on and said["warnings"] == [], (word, said)
        assert (said["alpha"] > 0) is on and said["ground"] is not on, (word, said)
        assert said["around"] is on and said["desk"] is on and said["asked"] == {}, (word, said)
        first, wider, smaller, other = (said[k] for k in ("first", "wider", "smaller", "other"))
        if not on:
            assert first["kind"] == "" and other["kind"] == "", (word, said)
            continue
        assert wider["panel"][1] == first["panel"][1] + 90 and smaller["window"][1] == first["window"][1] - 80, said
        for step in (first, wider, smaller, other):
            reach = step["panel"][0] + step["panel"][1] + mac_window.GLASS_SLACK
            wide = reach if liquid else step["window"][0]
            assert step["kind"] == ("NSGlassEffectView" if liquid else "NSVisualEffectView"), (word, step)
            assert step["frame"] == [0, 0, wide, step["window"][1]], (word, step)
            assert step["dark"] is step["theme"], (word, step)
        assert other["theme"] is not first["theme"], said


MAC_GLASS_SEEN = """
import ctypes, json, os, sys, time
os.environ["QT_QPA_PLATFORM"] = "cocoa"
from PySide6.QtCore import QObject, QPointF, QSettings, Qt
from PySide6.QtGui import QImage
from app.ui import graphics, mac_window
from app.ui.mac_window import Rect, _ns_window, _objc, _sel, _send
graphics.use(graphics.choose(QSettings(), None, graphics.found_adapters()))
from PySide6.QtWidgets import QApplication
app = QApplication([])
from app.ui.main import QuickApp
from common.paths import data_paths
paths = data_paths().ensure()
ini = QSettings(str(paths.root / "app.ini"), QSettings.Format.IniFormat)
ini.setValue("ui/theme", sys.argv[1])
ini.setValue("ui/motion", "off")  # no light follows a mouse that happens to stand over the panel
ini.sync()
quick = QuickApp(app, paths, connect=False, hidden=True)
window = quick.window
window.setFlags(window.flags() | Qt.WindowType.WindowDoesNotAcceptFocus)  # seen, and nobody's keyboard taken
from tests.conftest import out_of_the_way
out_of_the_way(window)  # on the second screen, where there is one
window.show()
def settle(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
settle(1.5)
V, L, UL, D, B = ctypes.c_void_p, ctypes.c_long, ctypes.c_ulong, ctypes.c_double, ctypes.c_bool
objc = _objc()
pool = objc.objc_autoreleasePoolPush()
ns = _ns_window(window)
number = _send(L)(ns, _sel("windowNumber"))
frame = _send(Rect)(ns, _sel("frame"))
STRIP = 380.0  # the panel, the glass's strip under it and what its blur takes in
behind = _send(V)(objc.objc_getClass(b"NSWindow"), _sel("alloc"))
behind = _send(V, Rect, UL, UL, B)(behind, _sel("initWithContentRect:styleMask:backing:defer:"),
                                   Rect(frame.x, frame.y, STRIP, frame.h), 0, 2, False)
for word in ("setReleasedWhenClosed:", "setHasShadow:"):
    _send(None, B)(behind, _sel(word), False)
_send(None, B)(behind, _sel("setIgnoresMouseEvents:"), True)
def plain(r, g, b):  # the screen's own colours
    colour = _send(V, D, D, D, D)(objc.objc_getClass(b"NSColor"), _sel("colorWithDisplayP3Red:green:blue:alpha:"),
                                  r / 255, g / 255, b / 255, 1.0)
    _send(None, V)(behind, _sel("setBackgroundColor:"), colour)
    _send(None)(behind, _sel("display"))
plain(0, 0, 0)
_send(None, L, L)(behind, _sel("orderWindow:relativeTo:"), -1, number)  # right behind AFO's window
class CGRect(ctypes.Structure):
    _fields_ = [("x", D), ("y", D), ("w", D), ("h", D)]
cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
io = ctypes.CDLL("/System/Library/Frameworks/ImageIO.framework/ImageIO")
cg.CGWindowListCreateImage.restype = V
cg.CGWindowListCreateImage.argtypes = [CGRect, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32]
cf.CFStringCreateWithCString.restype = V
cf.CFStringCreateWithCString.argtypes = [V, ctypes.c_char_p, ctypes.c_uint32]
cf.CFURLCreateFromFileSystemRepresentation.restype = V
cf.CFURLCreateFromFileSystemRepresentation.argtypes = [V, ctypes.c_char_p, ctypes.c_long, B]
io.CGImageDestinationCreateWithURL.restype = V
io.CGImageDestinationCreateWithURL.argtypes = [V, V, ctypes.c_size_t, V]
io.CGImageDestinationAddImage.argtypes = [V, V, V]
io.CGImageDestinationFinalize.argtypes = [V]
io.CGImageDestinationFinalize.restype = B
shot = str(paths.root / "panel.png")
panel = window.findChild(QObject, "sidebar")
top = panel.mapToScene(QPointF(0, 0))
free = (top.x() + panel.width() / 2, top.y() + panel.height() * 3 / 5)  # between the chats and the machine
behind_number = _send(L)(behind, _sel("windowNumber"))
def seen(alone=False):
    # the window server's own picture of the window and of what is on the screen below it: its own windows need
    # no «Запись экрана»; Qt's grab has no AppKit view in it. `alone` - of the window behind by itself: the colour
    # this screen shows for the one asked (another screen, another colour)
    geo = window.geometry()
    strip = CGRect(geo.x(), geo.y(), STRIP, geo.height())
    image = cg.CGWindowListCreateImage(strip, 8, behind_number, 8) if alone else \\
        cg.CGWindowListCreateImage(strip, 4 | 8, number, 8)
    if not image:
        return None
    name = shot.encode()
    url = cf.CFURLCreateFromFileSystemRepresentation(None, name, len(name), False)
    kind = cf.CFStringCreateWithCString(None, b"public.png", 0x08000100)
    made = io.CGImageDestinationCreateWithURL(url, kind, 1, None)
    io.CGImageDestinationAddImage(made, image, None)
    io.CGImageDestinationFinalize(made)
    picture = QImage(shot)
    scale = picture.width() / STRIP
    total = [0, 0, 0]
    spots = [(round(free[0] * scale) + dx, round(free[1] * scale) + dy) for dx in (-8, 0, 8) for dy in (-8, 0, 8)]
    for x, y in spots:
        colour = picture.pixelColor(x, y)
        for i, part in enumerate((colour.red(), colour.green(), colour.blue())):
            total[i] += part
    return [round(part / len(spots)) for part in total]
said = {"glass": mac_window.glass_under(window), "active": window.isActive(), "dark": quick.theme.dark,
        "share": quick.theme.glass, "panels": [], "behind": [], "screen": window.screen().name()}
for colour in json.loads(sys.argv[2]):
    plain(*colour)
    settle(0.7)
    said["panels"].append(seen())
    said["behind"].append(seen(alone=True))
said["warnings"] = quick.warnings
quick.close()
print(json.dumps(said))
"""


@pytest.mark.skipif(not (mac_hardware.here() and mac_hardware.metal_device()), reason="a Mac's chip, Metal")
@pytest.mark.parametrize("theme", ["dark", "light"])
def test_through_a_macs_side_panel_the_colour_behind_the_window_is_seen(theme):
    """Design.md, Д15.16 (the user, 2026-12-11: «где liquid glass оно не работает нужно сделать жидкий стекло через
    сам мак»): the real window on Metal, seen on the screen and taking nobody's keyboard, a window of one plain colour
    right behind it - and the window server's own picture of both, read at the side panel's free spot. The panel is
    what the words' rule counts with (test_ui_bounds.py): the panel's tint at the usual share over macOS's glass as it
    was measured, over the colour the screen showed behind (a second screen shows another blue than the first) - the
    same numbers on this run, within 6 of 255; white and black behind the window differ on the
    panel by 25 steps at least; a red, a green and a blue thing behind it are seen as red, green and blue.
    A newer macOS that draws another glass fails this test: the table is to be measured anew then.
    Not on a virtual Mac (GitHub's): what its window server draws for the glass was not measured.
    On the code before: no glass of macOS under the panel - the window's own ground, the same over every colour."""
    from PySide6.QtGui import QColor

    from app.palette import DARK, LIGHT
    from app.ui import mac_window
    from tests.test_ui_bounds import mac_glass, over, tinted

    if not mac_window.liquid_glass():
        pytest.skip("no Liquid Glass before macOS 26")
    if mac_hardware.sysctl_number("kern.hv_vmm_present") == 1:
        pytest.skip("a virtual Mac: its window server's glass was not measured")
    behind = [(0, 0, 0), (255, 255, 255), (255, 0, 0), (0, 255, 0), (0, 0, 255), (128, 128, 128)]
    done = subprocess.run([sys.executable, "-c", MAC_GLASS_SEEN, theme, json.dumps(behind)], cwd=PROJECT_ROOT,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)  # fmt: skip
    assert done.returncode == 0, done.stderr[-3000:]
    said = json.loads(done.stdout.strip().splitlines()[-1])
    palette = DARK if theme == "dark" else LIGHT
    assert said["glass"]["kind"] == "NSGlassEffectView" and said["dark"] is palette.dark, said
    assert said["warnings"] == [] and None not in said["panels"] + said["behind"], said
    for shown, panel in zip(said["behind"], said["panels"], strict=True):  # the colour this screen showed behind
        glass = mac_glass(shown, palette.dark, active=said["active"])
        counted = QColor(over(tinted(palette.desk_glass, 1 - said["share"] / 100), glass)).getRgb()[:3]
        assert max(abs(a - b) for a, b in zip(counted, panel, strict=True)) <= 6, (shown, counted, panel, said)
    black, white, red, green, blue = (said["panels"][i] for i in range(5))
    assert abs(QColor(*white).lightness() - QColor(*black).lightness()) >= 25, said
    assert red[0] > max(red[1:]) + 20 and green[1] > max(green[0], green[2]) + 20, said
    assert blue[2] > max(blue[:2]) + 20, said


MAC_LAYER = """
import json, os, sys, time
os.environ["QT_QPA_PLATFORM"] = "cocoa"
from PySide6.QtCore import QMetaObject, QObject, QRectF, QSettings, Qt
from PySide6.QtGui import QColor, QGuiApplication
from app.ui import graphics, mac_window
graphics.use(graphics.choose(QSettings(), None, graphics.found_adapters()))
from PySide6.QtWidgets import QApplication
app = QApplication([])
from app.ui.main import QuickApp
from common.paths import data_paths
paths = data_paths().ensure()
ini = QSettings(str(paths.root / "app.ini"), QSettings.Format.IniFormat)
ini.setValue(mac_window.SYSTEM_GLASS, sys.argv[1])
ini.setValue("ui/motion", "off")
ini.sync()
quick = QuickApp(app, paths, connect=False, hidden=True)
window = quick.window
window.setFlags(window.flags() | Qt.WindowType.WindowDoesNotAcceptFocus)  # nobody's keyboard taken
window.setOpacity(0.0)  # seen by nobody, laid out all the same
from tests.conftest import out_of_the_way
out_of_the_way(window)  # on the second screen, where there is one
window.show()
def settle(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        app.processEvents()
        time.sleep(0.01)
settle(1.0)
layer = quick.mac_glass
names = ["settingsWindow", "budgetsSheet", "confirmDialog", "renameDialog", "palette"]
popups = {name: window.findChild(QObject, name) for name in names}
def opened(name, way="open"):
    QMetaObject.invokeMethod(popups[name], way)
    settle(2.0, lambda: bool(popups[name].property("opened")) is (way == "open"))
    settle(0.4)
def seen(name):
    ground = popups[name].property("background")
    at = ground.mapRectToScene(QRectF(0, 0, ground.width(), ground.height()))
    focus = QGuiApplication.focusWindow()
    return {"opened": bool(popups[name].property("opened")),
            "in the layer": layer.layer is not None and ground.window() == layer.layer,
            "ground": [at.x(), at.y(), at.width(), at.height()], "radius": ground.property("radius"),
            "own": ground.property("own"), "glassy": ground.property("glassy"),
            "alpha": QColor(ground.property("color")).alpha(), "dark": quick.theme.dark,
            "window": [window.width(), window.height()],
            "keys": "the layer" if layer.layer is not None and focus == layer.layer else "elsewhere", **layer.said()}
root = layer.layer.contentItem() if layer.layer is not None else None
said = {"at start": layer.said(),
        "parents": {name: root is not None and popup.property("parent") == root for name, popup in popups.items()}}
opened("settingsWindow")
said["settings"] = seen("settingsWindow")
opened("confirmDialog")  # a question over the settings
said["question"] = seen("confirmDialog")
opened("confirmDialog", "close")
window.resize(window.width() - 100, window.height() - 80)
settle(0.5)
said["smaller"] = seen("settingsWindow")
quick.controller.setTheme("light" if quick.theme.dark else "dark")
settle(0.5)
said["other"] = seen("settingsWindow")
opened("settingsWindow", "close")
said["closed"] = layer.said()
said["alone"] = {}
for name in ("budgetsSheet", "confirmDialog", "renameDialog", "palette"):
    opened(name)
    said["alone"][name] = seen(name)
    opened(name, "close")
said["at the end"] = layer.said()
said["warnings"] = quick.warnings
quick.close()
print(json.dumps(said))
"""


@pytest.mark.skipif(not (mac_hardware.here() and mac_hardware.metal_device()), reason="a Mac's chip, Metal")
def test_a_macs_windows_in_the_middle_stand_on_macos_own_glass():
    """Design.md, Д15.17 (the user, 2026-12-11, of the working copy's window: «что насчёт окон в самом ПО у них нет
    liqiud glass»). On a Mac with Liquid Glass, the window drawn by Metal, the windows in the middle - the settings,
    the budgets and their like, a question, a new name, the search - are children of a second picture over the
    window's own (mac_layer.py), and under each, between the two pictures, stands a plate of macOS's glass: where
    the window's ground is, with its corners, dark or light as AFO's theme. The window's ground is the side panel's
    tint, see-through; the keys go to the layer while one is shown. The plate follows the window made smaller and
    the theme changed. A question opened over the settings gets no plate of its own - it would lie under both - and
    keeps its own colour. Once the last one is closed no plate is left, and the layer hides: the main picture has the
    mouse again. With `ui/macGlass=own`, or where macOS has no Liquid Glass, there is no layer: the same windows
    open in the window's own picture, on its own glass.
    On the code before: no layer - the windows in the middle were dark plates of the window's own glass."""
    from app.ui import mac_window

    liquid = mac_window.liquid_glass()
    for word in ("", "own"):
        on = liquid and word == ""
        done = subprocess.run([sys.executable, "-c", MAC_LAYER, word], cwd=PROJECT_ROOT, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=180)  # fmt: skip
        assert done.returncode == 0, done.stderr[-3000:]
        said = json.loads(done.stdout.strip().splitlines()[-1])
        assert said["warnings"] == [] and said["at start"]["layer"] is on, (word, said)
        assert said["at start"]["shown"] is False and said["at start"]["plates"] == [], (word, said)
        assert all(parent is on for parent in said["parents"].values()), (word, said["parents"])
        steps = [said[key] for key in ("settings", "smaller", "other")] + list(said["alone"].values())
        assert all(step["opened"] for step in [*steps, said["question"]]), (word, said)
        if not on:
            for step in [*steps, said["question"]]:
                assert not step["in the layer"] and not step["own"] and not step["glassy"], (word, step)
                assert step["alpha"] == 255 and step["plates"] == [] and step["shown"] is False, (word, step)
            continue
        for step in steps:  # one window of the layer, alone: on its plate
            assert step["in the layer"] and step["own"] and step["glassy"] and step["alpha"] < 255, (word, step)
            assert step["shown"] and step["standing"] == 1 and step["keys"] == "the layer", (word, step)
            assert len(step["plates"]) == 1, (word, step)
            plate = step["plates"][0]
            assert plate["frame"] == pytest.approx(step["ground"], abs=0.5), (word, step)
            assert plate["radius"] == step["radius"] and plate["alpha"] == 1 and not plate["hidden"], (word, step)
            assert plate["dark"] is step["dark"], (word, step)
        question = said["question"]  # over the settings: in the layer, its own colour, no plate of its own
        assert question["in the layer"] and question["own"] and not question["glassy"], (word, question)
        assert question["alpha"] == 255 and question["standing"] == 2 and len(question["plates"]) == 1, (word, question)
        assert question["plates"][0]["frame"] == pytest.approx(said["settings"]["ground"], abs=0.5), (word, question)
        # the window made smaller, the settings stay in its middle - whatever size the screen left the window
        # (on GitHub's Mac it is narrower than the settings' own width: they fill it, and move nowhere)
        before, after = said["settings"], said["smaller"]
        assert after["window"][0] < before["window"][0], f"{before['window']} -> {after['window']}"
        for step in (before, after):
            middle = (step["window"][0] - step["ground"][2]) / 2
            assert step["ground"][0] == pytest.approx(middle, abs=0.5), f"{step['ground']} in {step['window']}"
        assert said["other"]["dark"] is not said["settings"]["dark"], (word, said)
        for key in ("closed", "at the end"):
            left = {name: said[key][name] for name in ("layer", "shown", "standing", "plates")}
            assert left == {"layer": True, "shown": False, "standing": 0, "plates": []}, (word, key, said[key])


MAC_MENUS = """
import ctypes, json, os, sys, time
os.environ["QT_QPA_PLATFORM"] = "cocoa"
from PySide6.QtCore import Q_ARG, QMetaObject, QObject, QPointF, QRectF, QSettings, Qt
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtQuick import QQuickItem
from app.ui import graphics, mac_window
from app.ui.mac_window import _ns_window, _objc, _sel, _send
graphics.use(graphics.choose(QSettings(), None, graphics.found_adapters()))
from PySide6.QtWidgets import QApplication
app = QApplication([])
from app.ui.main import QuickApp
from common.paths import data_paths
paths = data_paths().ensure()
ini = QSettings(str(paths.root / "app.ini"), QSettings.Format.IniFormat)
ini.setValue(mac_window.SYSTEM_GLASS, sys.argv[1])
ini.setValue("ui/theme", "dark")
ini.setValue("ui/motion", "off")
ini.sync()
quick = QuickApp(app, paths, connect=False, hidden=True)
window = quick.window
window.setFlags(window.flags() | Qt.WindowType.WindowDoesNotAcceptFocus)  # nobody's keyboard taken
window.setOpacity(0.0)  # seen by nobody, laid out all the same
glass = quick.mac_glass
if glass.menu_layer is not None:
    glass.menu_layer.setOpacity(0.0)
# on the second screen, where there is one: the menus' window takes every press where it lies, seen or not -
# on the person's own screen it would take theirs
from tests.conftest import out_of_the_way
out_of_the_way(window)
window.show()
def settle(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        app.processEvents()
        time.sleep(0.01)
settle(1.0)
quick.controller.setMode("chats")
settle(0.3)
keep = []
def find(root, name):  # below this item, through what is drawn: a Repeater's items are nobody's QObject children
    for child in root.childItems():
        if child.objectName() == name:
            keep.append(child)
            return child
        if (found := find(child, name)) is not None:
            return found
    return None
every = [child for child in window.findChildren(QObject) if child.inherits("QQuickPopup")]
popups = {name: window.findChild(QObject, name)
          for name in ("themeMenu", "modelMenu", "activityList", "approvalsList", "newProgramPopup", "settingsWindow")}
popups["chatMenu"] = next(p for p in every if p.property("chatId") is not None and p.property("menuWidth") is not None)
popups["settingsMenu"] = next(p for p in every if p.property("menuWidth") == 460)  # the models' page: its chooser
def wait(name, opened=True):
    settle(2.0, lambda: bool(popups[name].property("opened")) is opened)
    settle(0.4)
def shut(name):
    QMetaObject.invokeMethod(popups[name], "close")
    wait(name, False)
def where(one):
    return "none" if one is None else "the menus'" if one == glass.menu_layer else \
        "the windows'" if one == glass.layer else "the window's" if one == window else "another"
def seen(name):
    ground = popups[name].property("background")
    keep.append(ground)
    at = ground.mapRectToScene(QRectF(0, 0, ground.width(), ground.height()))
    menus = glass.menu_layer
    # the ground's own window is asked only in a picture of the glass's: PySide's wrapper of the main window, once
    # given by an item's window(), breaks Python's exit after the engine is deleted (seen with PySide 6.12)
    own = popups[name].property("parent") in [root for root in (glass.menus, glass.root) if root is not None]
    return {"opened": bool(popups[name].property("opened")), "on glass": bool(popups[name].property("onGlass")),
            "picture": where(ground.window()) if own else "the window's",
            "ground": [at.x(), at.y(), at.width(), at.height()],
            "radius": ground.property("radius"), "alpha": QColor(ground.property("color")).alpha(),
            "dark": quick.theme.dark, "keys": where(QGuiApplication.focusWindow()),
            "over the window": menus is not None and menus.geometry() == window.geometry(),
            "window at": [window.x(), window.y(), window.width(), window.height()],
            "menus at": [menus.x(), menus.y(), menus.width(), menus.height()] if menus is not None else None,
            **glass.said()}
class NSPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]
objc = _objc()
pool = objc.objc_autoreleasePoolPush()
V, L, UL, D = ctypes.c_void_p, ctypes.c_long, ctypes.c_ulong, ctypes.c_double
def press(x, y, target):
    # a press and a release at a point of the window (from its left and top), as AppKit gives a mouse's to the
    # window `target`: AppKit finds the view under it and whose the keyboard is, Qt gets it from that view
    view = V(int(window.winId()))
    base = _send(NSPoint, NSPoint, V)(view, _sel("convertPoint:toView:"), NSPoint(x, y), None)
    now = _send(D)(_send(V)(objc.objc_getClass(b"NSProcessInfo"), _sel("processInfo")), _sel("systemUptime"))
    nsapp = _send(V)(objc.objc_getClass(b"NSApplication"), _sel("sharedApplication"))
    number = _send(L)(_ns_window(target), _sel("windowNumber"))
    made = "mouseEventWithType:location:modifierFlags:timestamp:windowNumber:context:eventNumber:clickCount:pressure:"
    for kind in (1, 2):  # NSEventTypeLeftMouseDown, NSEventTypeLeftMouseUp
        event = _send(V, UL, NSPoint, UL, D, L, V, L, L, ctypes.c_float)(
            objc.objc_getClass(b"NSEvent"), _sel(made), kind, base, 0, now, number, None, 0, 1, 1.0)
        _send(None, V)(nsapp, _sel("sendEvent:"), event)
        settle(0.08)
def middle(item):
    at = item.mapToItem(None, QPointF(item.width() / 2, item.height() / 2))
    return at.x(), at.y()
on = glass.menus is not None
top = glass.menu_layer if on else window  # the window a press on a menu lands in
said = {"at start": glass.said(), "takes keys": mac_window.takes_keys(glass.menu_layer) if on else None,
        "parents": {name: on and popups[name].property("parent") == glass.menus for name in popups}}
anchor = window.findChild(QQuickItem, "hubLine")
keep.append(anchor)
# the theme's menu over the side panel; a press on its row chooses, the keyboard stays where it was
QMetaObject.invokeMethod(popups["themeMenu"], "openAt", Q_ARG("QVariant", anchor))
wait("themeMenu")
said["theme"] = seen("themeMenu")
spot = anchor.mapToItem(None, QPointF(0, 0))
said["theme"]["anchor"] = [spot.x(), spot.y()]
press(*middle(find(popups["themeMenu"].property("contentItem"), "menuItem_light")), top)
settle(0.8)
said["chosen"] = {"dark": quick.theme.dark, "opened": bool(popups["themeMenu"].property("opened")),
                  "keys": where(QGuiApplication.focusWindow()), **glass.said()}
# a menu at a point (a right click), in the other theme now
QMetaObject.invokeMethod(popups["chatMenu"], "openFor", Q_ARG("QVariant", "c1"), Q_ARG("QVariant", QPointF(70, 190)))
wait("chatMenu")
said["at a point"] = seen("chatMenu")
quick.controller.setTheme("dark")  # the theme changed under an open menu: its plate follows
settle(0.5)
said["theme back"] = seen("chatMenu")
shut("chatMenu")
# a press beside a menu
tab = find(window.findChild(QQuickItem, "modeTabs"), "tab-projects")
beside = {}
QMetaObject.invokeMethod(popups["modelMenu"], "openAt", Q_ARG("QVariant", anchor))
wait("modelMenu")
beside["model"] = seen("modelMenu")
press(*middle(tab), top)
settle(0.8)
beside.update({"open after one": bool(popups["modelMenu"].property("opened")), "mode after one": quick.controller.mode,
               "menus after one": glass.said()["menus"]})
press(*middle(tab), window)
settle(0.8)
beside["mode after two"] = quick.controller.mode
said["beside"] = beside
quick.controller.setMode("chats")
settle(0.4)
# a press that reaches the window's own picture under an open menu all the same
QMetaObject.invokeMethod(popups["modelMenu"], "openAt", Q_ARG("QVariant", anchor))
wait("modelMenu")
press(*middle(tab), window)
settle(0.8)
said["through"] = {"opened": bool(popups["modelMenu"].property("opened")), "mode": quick.controller.mode,
                   **glass.said()}
quick.controller.setMode("chats")
settle(0.4)
# the lists under the capsule; the question that stays until answered
for name in ("activityList", "approvalsList"):
    QMetaObject.invokeMethod(popups[name], "open")
    wait(name)
    said[name] = seen(name)
    shut(name)
# a menu opened from a window in the middle
quick.controller.openUi("settings-look")
wait("settingsWindow")
inside = window.findChild(QQuickItem, "settingsSearch")
keep.append(inside)
popups["settingsMenu"].setProperty("anchor", inside)
popups["settingsMenu"].setProperty("below", True)
QMetaObject.invokeMethod(popups["settingsMenu"], "open")
wait("settingsMenu")
said["over the settings"] = seen("settingsMenu")
spot = inside.mapToItem(None, QPointF(0, inside.height()))
said["over the settings"]["anchor"] = [spot.x(), spot.y()]
shut("settingsMenu")
said["the settings again"] = {"keys": where(QGuiApplication.focusWindow()), **glass.said()}
shut("settingsWindow")
# the window moved and made smaller: the menus' picture with it
window.setPosition(window.x() + 30, window.y() + 20)
window.resize(window.width() - 100, window.height() - 60)
settle(0.5)
QMetaObject.invokeMethod(popups["themeMenu"], "openAt", Q_ARG("QVariant", anchor))
wait("themeMenu")
said["moved"] = seen("themeMenu")
shut("themeMenu")
# the window as large as the screen (zoomed; a small screen): the menus' picture as large
window.setGeometry(window.screen().availableGeometry())
settle(0.6)
QMetaObject.invokeMethod(popups["themeMenu"], "openAt", Q_ARG("QVariant", anchor))
wait("themeMenu")
said["whole screen"] = seen("themeMenu")
shut("themeMenu")
# something that stood in the menus' picture and was deleted without a word of its closing
if on:
    lost = QQuickItem()
    lost.setParentItem(glass.menus)
    lost.setSize(lost.parentItem().size() / 4)
    glass.hang(lost, 10.0)
    settle(0.3)
    hung = glass.said()
    from shiboken6 import Shiboken
    Shiboken.delete(lost)
    settle(0.5)
    said["deleted"] = {"hung": {k: hung[k] for k in ("menus", "hanging")}, **glass.said()}
said["at the end"] = glass.said()
said["warnings"] = quick.warnings
quick.close()
print(json.dumps(said))
"""


@pytest.mark.skipif(not (mac_hardware.here() and mac_hardware.metal_device()), reason="a Mac's chip, Metal")
def test_a_macs_menus_stand_on_macos_own_glass_in_a_window_that_rides_the_main_one():
    """Design.md, Д15.18 (the user, 2026-12-12, asked whether the menus and the capsule's list are next: «Да, сделай
    меню»). On a Mac with Liquid Glass, the window drawn by Metal, a menu and a list under the capsule are drawn in
    a picture of their own - a see-through window that rides the main one, over it point for point, never the
    keyboard's - and under each lies a plate of macOS's glass: where the menu's ground is, with its corners, dark or
    light as AFO's theme; the ground is the side panel's tint at the slider's share. A menu stands by its anchor
    though the anchor is in another picture, and at the point asked. A press on a row, given as AppKit gives a
    mouse's, chooses - and the keyboard is whose it was. A press beside a menu closes it and does no more; the next
    one is the window's. A press that reaches the window's own picture under an open menu closes the menu too. A menu
    opened from the settings has its own plate over the settings' one, and the keyboard stays the settings'. The
    question that stays until answered (the new program's) is not in that picture: it would hold the whole window.
    The picture follows the window moved and resized, and is as large as a window that fills the screen (found
    by GitHub's Mac, whose screen is smaller than the window's own size: shown, a window that large came out 20 by
    18 points smaller than asked, and the menus' picture did not reach the main window's right and bottom edges);
    something deleted while it stood there leaves nothing shown.
    With `ui/macGlass=own`, or where macOS has no Liquid Glass, there is no such picture: the menus open in the
    window's own, on its own glass. What a press beside a menu does there is Qt's own way and not this test's to
    hold: given as AppKit gives a mouse's to a window nobody sees, it was not the same from run to run (2026-12-12,
    8 runs: the menu stayed open in 3, the press did not reach the tab under it in 1; with the glass - the same
    each time).
    On the code before: no such picture - on a Mac the menus were plates of the window's own glass."""
    from app.ui import mac_window

    liquid = mac_window.liquid_glass()
    for word in ("", "own"):
        on = liquid and word == ""
        done = subprocess.run([sys.executable, "-c", MAC_MENUS, word], cwd=PROJECT_ROOT, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=180)  # fmt: skip
        assert done.returncode == 0, done.stderr[-3000:]
        said = json.loads(done.stdout.strip().splitlines()[-1])
        assert said["warnings"] == [], (word, said["warnings"])
        start = said["at start"]
        assert start["layer"] is on and not start["menus"] and start["menu plates"] == [], (word, start)
        hung = {"themeMenu", "modelMenu", "chatMenu", "settingsMenu", "activityList", "approvalsList"}
        assert {name for name, there in said["parents"].items() if there} == (hung if on else set()), (word, said)
        menus = [said[key] for key in ("theme", "at a point", "theme back", "activityList", "approvalsList", "moved",
                                       "whole screen")]  # fmt: skip
        menus += [said["beside"]["model"], said["over the settings"]]
        assert all(menu["opened"] for menu in menus), (word, said)
        theme, point, back = said["theme"], said["at a point"], said["theme back"]
        assert point["ground"][:2] == [70, 190], (word, point)
        assert theme["ground"][0] == theme["anchor"][0] - 4, (word, theme)  # MenuPopup.place: by its anchor
        assert theme["ground"][1] + theme["ground"][3] + 8 == pytest.approx(theme["anchor"][1], abs=0.5), (word, theme)
        settings = said["over the settings"]
        assert settings["ground"][0] == settings["anchor"][0] - 4, (word, settings)
        assert settings["ground"][1] == pytest.approx(settings["anchor"][1] + 8, abs=0.5), (word, settings)
        assert said["chosen"]["dark"] is False and not said["chosen"]["opened"], (word, said["chosen"])  # the row
        assert said["chosen"]["keys"] == theme["keys"] and point["dark"] is False and back["dark"], (word, said)
        if not on:
            for menu in menus:
                assert menu["picture"] == "the window's" and not menu["on glass"], (word, menu)
                assert menu["alpha"] == 255 and menu["menu plates"] == [] and not menu["menus"], (word, menu)
            continue
        beside, through = said["beside"], said["through"]
        assert not beside["open after one"] and beside["mode after two"] == "projects", (word, beside)
        assert not through["opened"] and through["mode"] == "projects" and not through["menus"], (word, through)
        assert said["takes keys"] is False, (word, said)
        for menu in menus:  # in the menus' picture, on its plate
            assert menu["picture"] == "the menus'" and menu["on glass"], (word, menu)
            assert menu["alpha"] == round(255 * 0.65) and menu["menus"] and menu["rides"], (word, menu)
            assert menu["over the window"], f"the menus' window at {menu['menus at']}, the main at {menu['window at']}"
            assert menu["hanging"] == 1 and len(menu["menu plates"]) == 1, f"{menu['hanging']}: {menu['menu plates']}"
            plate = menu["menu plates"][0]
            assert plate["frame"] == pytest.approx(menu["ground"], abs=0.5), (word, menu)
            assert plate["radius"] == menu["radius"] and plate["alpha"] == 1 and not plate["hidden"], (word, menu)
            assert plate["dark"] is menu["dark"] and menu["keys"] != "the menus'", (word, menu)
        assert beside["mode after one"] == "chats" and not beside["menus after one"], (word, beside)
        # over the settings: the settings' plate in the window's view, the menu's under the menus' picture
        assert settings["standing"] == 1 and len(settings["plates"]) == 1 and settings["shown"], (word, settings)
        assert settings["keys"] == "the windows'" == said["the settings again"]["keys"], (word, said)
        assert said["the settings again"]["standing"] == 1 and not said["the settings again"]["menus"], (word, said)
        assert said["deleted"]["hung"] == {"menus": True, "hanging": 1}, (word, said["deleted"])
        for key in ("chosen", "through", "deleted", "at the end"):
            left = {name: said[key][name] for name in ("menus", "hanging", "menu plates", "rides")}
            assert left == {"menus": False, "hanging": 0, "menu plates": [], "rides": False}, (word, key, said[key])


def test_the_processors_window_says_once_where_its_glass_is_switched_on(qapp):  # noqa: F811
    """Design.md, Д15.5 (the user's answer to the plan's question, 2026-12-10: «Оставить и подсказать»): «Авто» stays
    the processor where the screens hang on a card - and the glass of the panel, the windows and the menus is drawn
    by graphics alone. So on a computer that has graphics the processor's window says once where the glass is
    switched on, and never again (app.ini keeps it). Not where there is no graphics to switch to, not when the person
    chose the processor themselves, not when graphics draws the window. On the old code: no word."""
    from app.ui.main import QuickApp
    from common.paths import data_paths
    from tests.test_ui import FakeClient, wait_until

    def said(drawing, adapters, forget=True):
        paths = data_paths().ensure()
        if forget:
            (paths.root / "app.ini").unlink(missing_ok=True)
        quick = QuickApp(qapp, paths, connect=False)
        try:
            app = quick.controller
            app.use_drawing(drawing, adapters)
            app.attach(FakeClient(), start_events=False)
            wait_until(lambda: not app.bg.busy)
            return app.property("flashText")
        finally:
            quick.close()

    auto = graphics.decide("auto", USERS_PC)
    assert auto.way == "cpu"
    first = said(auto, USERS_PC)
    assert "Отрисовка" in first and "Стекло" in first, first
    assert said(auto, USERS_PC, forget=False) == ""  # once
    assert said(graphics.decide("auto", [WARP]), [WARP]) == ""  # no graphics here
    assert said(graphics.decide("cpu", USERS_PC), USERS_PC) == ""  # the person's own word
    assert said(graphics.Drawing("card", 0, "RTX 5080", "the test", reason="word"), USERS_PC) == ""


def test_the_processor_draws_nothing_of_the_live_glass(qapp):  # noqa: F811
    """Design.md, Д7.1: what only graphics draws comes by Theme.effects alone - drawn by the processor (the tests', and
    the user's «Авто»), no item of the live glass or the light exists, not even hidden, under any kind of popup; none
    grows as it comes, even with motion on; the dialogs still stand on the frozen picture, and the conversation ends
    where the input begins. The 340 window tests are drawn so. Nor any of liquid glass's shaders (Д11)."""
    from PySide6.QtCore import QMetaObject, QObject, QPointF
    from PySide6.QtQuick import QQuickItem

    from app.ui.main import QuickApp
    from common.paths import data_paths
    from tests.test_ui import FakeClient, opened, wait_until

    def effects():
        return [item.objectName() or item.metaObject().className() for item in window.findChildren(QQuickItem)
                if item.objectName() == "liveGlass" or item.inherits("QQuickShaderEffectSource")
                or item.inherits("QQuickMultiEffect") or item.inherits("QQuickShaderEffect")]  # fmt: skip

    paths = data_paths().ensure()
    ini = QSettings(str(paths.root / "app.ini"), QSettings.Format.IniFormat)
    ini.setValue("ui/motion", "on")
    ini.sync()
    quick = QuickApp(qapp, paths, connect=False)
    try:
        app, window = quick.controller, quick.window
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        window.resize(1200, 800)
        window.show()
        opened(app)
        window.grabWindow()
        assert effects() == []
        # nor the desktop under the side panel (Д15.1): the processor's window is a layered one, Windows gives it no
        # glass - it stays opaque, and Qt answers its WM_NCACTIVATE as before
        assert not quick.theme.property("systemGlass") and window.format().alphaBufferSize() <= 0
        assert quick.snap is None or not quick.snap.activation
        for name in ("settingsWindow", "budgetsSheet", "palette", "modelMenu", "activityList", "chatParamsPanel",
                     "contextSheet"):  # fmt: skip
            popup = window.findChild(QObject, name)
            QMetaObject.invokeMethod(popup, "open")
            scales = []
            while not popup.property("opened"):
                scales.append(popup.property("scale"))
                window.grabWindow()
                QApplication.processEvents()
            assert set(scales) <= {1.0} and popup.property("scale") == 1.0, (name, scales)
            assert effects() == [], name
            QMetaObject.invokeMethod(popup, "close")
            wait_until(lambda popup=popup: not popup.property("visible"))
        assert quick.frost.taken >= 2  # the settings window's and the palette's frozen pictures
        composer = window.findChild(QObject, "composer")
        chat = composer.property("conversation")
        assert chat.mapToScene(QPointF(0, chat.height())).y() <= composer.mapToScene(QPointF(0, 0)).y() + 0.5
    finally:
        quick.close()


RAIL = """
import json, os, sys, time
os.environ["QT_QPA_PLATFORM"] = "windows"  # Direct3D needs a real window: offscreen, Qt draws with the processor
from PySide6.QtCore import QObject, QPointF, QSettings, Qt, Slot
from tests.test_ui import FakeClient  # the hub's stand-in with a project; as it is read it asks for the processor -
from app.ui import graphics  # so graphics are asked for after it
found = graphics.found_adapters()
warp = next(i for i, a in enumerate(found) if a["software"])
graphics.use(graphics.Drawing("integrated", warp, found[warp]["name"], "the test"))
from PySide6.QtWidgets import QApplication
app = QApplication([])
from app.ui.main import QuickApp
from common.paths import data_paths
paths = data_paths().ensure()
ini = QSettings(str(paths.root / "app.ini"), QSettings.Format.IniFormat)
ini.setValue("ui/theme", "dark")
ini.setValue("ui/motion", "off")  # every row and the dot in their places at once
ini.sync()
quick = QuickApp(app, paths, connect=False, hidden=True)
window, controller = quick.window, quick.controller
window.setFlags(window.flags() | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
window.setOpacity(0.0)  # seen by nobody, drawn all the same
window.resize(1200, 800)


class Frames(QObject):
    n = 0
    @Slot()
    def seen(self):
        self.n += 1


def settle(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        app.processEvents()
        time.sleep(0.01)


frames = Frames()
window.frameSwapped.connect(frames.seen)
controller.attach(FakeClient(), start_events=False)
settle(10, lambda: not controller.bg.busy)
controller.setMode("projects")
window.show()
settle(30, lambda: frames.n > 0)  # a window on graphics is not grabbed before its first frame: that waits for ever
projects = controller.projects
projects.openProject("p1")
settle(10, lambda: len(projects.tree.rows) == 3)
projects.toggleDir(0)
settle(10, lambda: len(projects.tree.rows) == 5)
projects.openFile("src/app.py", False)  # the dot at the third row, a level deeper
settle(10, lambda: projects.railRow == 2 and projects.openPath == "src/app.py")
settle(0.6)
tree = next(o for o in window.findChildren(QObject) if o.objectName() == "projectTree")
room = tree.property("contentItem")
shot = window.grabWindow()


def light(x, y):
    place = room.mapToScene(QPointF(x, y + tree.property("originY")))
    return sum(shot.pixelColor(int(place.x()), int(place.y())).getRgb()[:3])


def lifts(x, ys, beside):  # the line over the ground beside it, down a stretch of it
    return [light(x, y) - light(beside, y) for y in ys]


said = {"api": window.rendererInterface().graphicsApi().name, "drawn": frames.n > 0, "row": projects.railRow,
        # the faint part down the last two rows, through their joint - over the ground beside it; the strong part at
        # the tree's top and down the deeper rows to the dot, through their joint - its own light. The straight
        # stretches: a bend takes ten points each side of the joint where the depth changes (Д15.10)
        "faint": [lifts(x, range(3 * 26 + 12, 5 * 26 - 2), 8) for x in (3, 4)],
        "strong": [[light(x, y) for y in range(2, 15)] for x in (3, 4)],
        "joint": [[light(x, y) for y in range(26 + 12, 2 * 26 + 8)] for x in (17, 18)],
        "warnings": quick.warnings}
print(json.dumps(said))
sys.stdout.flush()
os._exit(0)
"""


@pytest.mark.skipif(sys.platform != "win32", reason="Direct3D: Windows")
def test_the_trees_rail_drawn_by_direct3d_is_one_line_with_no_dot_at_the_rows_joints():
    """Design.md, Д15.8 (the user, 2026-12-10, looking at the window drawn by their card: «у линий в папках почему
    есть точки»): the tree's rail was a piece a row, and the pieces of the see-through line overlapped where they met
    - a brighter dot every 26 points, drawn by graphics as by the processor. One path now: down a straight stretch of
    it - the faint part through the last rows' joint, the strong part above the dot through the first rows' - its
    light over the ground beside it is the same at every point. On the old code: +80 of 765 at a joint."""
    done = subprocess.run([sys.executable, "-c", RAIL], cwd=PROJECT_ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=120)  # fmt: skip
    assert done.returncode == 0, done.stderr[-3000:]
    said = json.loads(done.stdout.strip().splitlines()[-1])
    assert said["api"] == "Direct3D11" and said["drawn"] and said["row"] == 2, said
    for part, least in (("faint", 40), ("strong", 450), ("joint", 450)):
        columns = said[part]  # the line's two points
        assert max(min(column) for column in columns) >= least, (part, columns)
        for column in columns:
            assert max(column) - min(column) <= 12, (part, column)
    assert said["warnings"] == []
