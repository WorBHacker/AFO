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

from app import palette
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
    floats on it in every mode (Д14). Hidden in the tray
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
    assert glass == {"chats": 2, "settings": 3, "palette": 3, "menu": 3, "input": 3, "studio": 1, "agent": 1,
                     "again": 1}, glass  # fmt: skip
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
from PySide6.QtCore import QMetaObject, QObject, QPoint, QPointF, QSettings, Qt, Slot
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
said["input"] = [chat is not None and chat.inherits("QQuickListView"),
                 round(chat.mapToScene(QPointF(0, chat.height())).y()) if chat else 0,
                 round(card.mapToScene(QPointF(0, card.height())).y()) if card else 0]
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
    it)."""
    done = subprocess.run([sys.executable, "-c", LIVE], cwd=PROJECT_ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=120)  # fmt: skip
    assert done.returncode == 0, done.stderr[-3000:]
    said = json.loads(done.stdout.strip().splitlines()[-1])
    assert said["api"] == "Direct3D11" and said["drawn"], said
    assert said["red"] > 8 and said["glass"] and said["taken"] == 0, said  # live: about +19 of 255 through the tint
    assert said["scales"][0] <= 0.97, said
    for lit, brighter in said["panel"]:  # the rim beside the mouse: in its room, over a row
        assert lit == 1 and brighter >= 30, said["panel"]
    over_chat, chat_bottom, card_bottom = said["input"]
    assert over_chat and chat_bottom >= card_bottom, said
    assert said["rims"] >= 1 and said["rim_lit"] >= 90, said  # the rim's light: +234 of 765 at its brightest
    assert said["menu_edge"], said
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
composer = named("composer").findChild(QObject, "liveGlass")
lying = composer.property("words").toVariant() if composer is not None else []
said = {"api": window.rendererInterface().graphicsApi().name, "glass": glass is not None,
        "mask": glass is not None and glass.findChild(QObject, "liquidWords") is not None,
        "composer_words": len(lying or [])}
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
# where nothing lies - under the page's last card, well in from the edge: 60 % of the white and 10 %
spot = QPoint(int(x0 + w - 40), int(y0 + h - 20))
said["free"] = []
for share in (60, 10):
    quick.controller.setGlass(share)
    settle(0.4)
    c = window.grabWindow().pixelColor(spot)
    said["free"].append(c.red() + c.green() + c.blue())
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
    the glass round it: where words lie the glass holds its brightness in the band. Where nothing lies it shows the
    slider's share of what is under it - at 60 % far brighter over the white than at 10 %. With the mouse beside its
    right edge, away from the light up and to the left, the rim there lights up. The menus', windows' and the input's
    glass each knows what lies on it (its words' mask; the input - its files, its text, its buttons). Its edge bends
    gently and brings no colour out of what lies under it (the user, 2026-12-10: «искажение очень сильное… текст
    искажается радужно»): black and white lines under its bottom edge stay black, white and grey there. On the old
    code: the glass as dense at 60 % as ever, no mask, the rim the same wherever the mouse is, the edge turning what is
    under it over and into a rainbow."""
    from tests.test_ui_bounds import contrast

    done = subprocess.run([sys.executable, "-c", LIQUID], cwd=PROJECT_ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=120)  # fmt: skip
    assert done.returncode == 0, done.stderr[-3000:]
    said = json.loads(done.stdout.strip().splitlines()[-1])
    assert said["api"] == "Direct3D11" and said["glass"] and said["mask"] and said["composer_words"] == 3, said
    assert len(said["words"]) >= 10, said
    for text, ink, ground in said["words"]:
        assert contrast(ink, ground) >= 4.5, (text, ink, ground, round(contrast(ink, ground), 2))
    sixty, ten = said["free"]
    assert sixty - ten >= 200, said["free"]  # about +110 of 255 a channel
    near, far = said["rim"]
    assert near - far >= 40, said["rim"]
    rim, bend = said["lens"]  # at most 1.8 times larger at the very edge, never turned over (Д13.7)
    assert 2 * bend / rim <= 0.45, said["lens"]
    assert said["edge_colour"] <= 30, said["edge_colour"]  # no rainbow out of black and white
    assert said["warnings"] == []


@pytest.mark.skipif(not (mac_hardware.here() and mac_hardware.metal_device()), reason="a Mac's chip, Metal")
def test_a_macs_window_is_drawn_by_metal_on_its_chip_with_the_live_glass():
    """Design.md, Д8.3 (the user's word: «если это мак нового поколение то метал»): on Apple Silicon «Авто» draws the
    window with Metal on the chip - its memory is the models' own anyway -, and what only graphics draws comes: live
    glass under the settings window and under the input's card, the glass's light (Д7.2). The mark of a window on
    graphics lives from its showing to its first frame (Д6.3). The script is AFO.app's own check (installer/build.py).
    On the old code: the processor, no glass."""
    done = subprocess.run([sys.executable, "-c", build.METAL_CHECK], cwd=PROJECT_ROOT, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=120)  # fmt: skip
    assert done.returncode == 0, done.stderr[-3000:]
    said = json.loads(done.stdout.strip().splitlines()[-1])
    assert (said["way"], said["reason"], said["api"]) == ("integrated", "chip", "Metal"), said
    assert said["frames"] > 0 and said["drawn"] and said["marked"] and not said["left"] and said["effects"], said
    assert said["glass"] == ["glassLight", "liveGlass"] and said["seen"] >= 2 and said["warnings"] == [], said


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
end = time.monotonic() + 1.0
while time.monotonic() < end:
    app.processEvents()
    time.sleep(0.01)
said = {"glass": quick.theme.systemGlass, "under": mac_window.material_under(window),
        "alpha": window.format().alphaBufferSize(), "ground": window.findChild(QObject, "ground").property("x"),
        "sidebar": window.findChild(QObject, "sidebar").property("width"), "warnings": quick.warnings}
quick.close()
print(json.dumps(said))
"""


@pytest.mark.skipif(not (mac_hardware.here() and mac_hardware.metal_device()), reason="a Mac's chip, Metal")
def test_a_macs_own_glass_is_a_trial_asked_for_in_its_settings_file():
    """Design.md, Д8.4 (a trial): `ui/macGlass=system` in app.ini, on a window drawn by Metal - AppKit's own material
    stands under Qt's view, the window is not opaque and has an alpha channel, and the window's ground is not drawn
    under the navigator: the desktop shows blurred through its glass. Without the word - the window's own glass, as
    on Windows: nothing of AppKit's under it."""
    for word, on in (("system", True), ("", False)):
        done = subprocess.run([sys.executable, "-c", MAC_GLASS, word], cwd=PROJECT_ROOT, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=120)  # fmt: skip
        assert done.returncode == 0, done.stderr[-3000:]
        said = json.loads(done.stdout.strip().splitlines()[-1])
        assert said["glass"] is on and said["under"] is on and said["warnings"] == [], said
        assert (said["alpha"] > 0) is on and said["ground"] == (said["sidebar"] if on else 0), said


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
                if item.objectName() in ("liveGlass", "glassLight") or item.inherits("QQuickShaderEffectSource")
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


@pytest.mark.parametrize("theme", [palette.DARK, palette.LIGHT], ids=["dark", "light"])
def test_words_read_under_the_light_of_the_glass(theme):
    """Design.md, Д7.2 and «Точки риска», 8: the light that follows the mouse over the navigator and the inspector lies
    under their words - at its middle (the glass's light edge, at the strength GlassLight.qml gives it) every word on
    the glass, on the glass over a spot of the ground and on the inspector's panel still reads at 4.5:1."""
    import re

    from tests.test_ui_bounds import contrast, over

    source = (PROJECT_ROOT / "app/ui/qml/GlassLight.qml").read_text(encoding="utf-8")
    strength = float(re.search(r"opacity: light\.shown \? ([\d.]+) : 0", source).group(1))
    red, green, blue, alpha = re.fullmatch(r"rgba\((\d+), (\d+), (\d+), ([\d.]+)\)", theme.glass_edge).groups()
    light = f"rgba({red}, {green}, {blue}, {float(alpha) * strength})"
    spot = over(theme.spot, theme.window)
    for name, ground in (("glass", over(theme.glass, theme.window)), ("glass on a spot", over(theme.glass, spot)),
                         ("panel", theme.panel)):  # fmt: skip
        lit = over(light, ground)
        assert lit != ground, name  # it is seen
        for ink in ("text", "text_soft", "muted", "faint", "link", "accent", "warn", "error", "ok"):
            found = contrast(getattr(theme, ink), lit)
            assert found >= 4.5, f"{ink} under the light on {name}: {found:.2f}"
