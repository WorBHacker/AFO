"""What draws the window (Design.md, «Чем рисует окно», Д6): the table, the person's word in app.ini, this
computer's adapters as DXGI lists them, and what Qt is asked for - in a process of its own, as AFO starts."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings

from app.ui import graphics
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


@pytest.mark.parametrize(("way", "index", "api", "backend"), [
    ("cpu", -1, None, "software"),  # the software backend: Qt's API word stays its default until a window
    ("card", 0, "Direct3D11", ""),
    ("integrated", 1, "Direct3D11", ""),
])  # fmt: skip
def test_what_qt_is_asked_for_at_the_start(way, index, api, backend):
    """In a process of its own, as AFO starts: the processor - the software scene graph; an adapter - Direct3D 11 on
    its index, Qt's vblank thread off (on the card holding the monitors it never woke, Д6.1); a video is decoded by
    the processor either way (48.12)."""
    left = ("QT_D3D_ADAPTER_INDEX", "QT_D3D_NO_VBLANK_THREAD", "QT_FFMPEG_DECODING_HW_DEVICE_TYPES")
    env = {k: v for k, v in os.environ.items() if k not in left}
    env["QT_QPA_PLATFORM"] = "offscreen"
    done = subprocess.run([sys.executable, "-c", ASKS, way, str(index)], cwd=PROJECT_ROOT, env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=60)  # fmt: skip
    assert done.returncode == 0, done.stderr
    said = json.loads(done.stdout.strip().splitlines()[-1])
    assert said["backend"] == backend and (api is None or said["api"] == api)
    assert said["video"] == ","
    if index >= 0:
        assert (said["index"], said["vblank"]) == (str(index), "1")
    else:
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


DRAWS = """
import json, os, sys, time
os.environ["QT_QPA_PLATFORM"] = "windows"  # Direct3D needs a real window: offscreen, Qt draws with the processor
from pathlib import Path
from PySide6.QtCore import Qt
from app.ui import graphics
found = graphics.found_adapters()
warp = next(i for i, a in enumerate(found) if a["software"])  # Windows' own renderer: on any Windows, CI's too
graphics.use(graphics.Drawing("integrated", warp, found[warp]["name"], "the test"))
from PySide6.QtWidgets import QApplication
app = QApplication([])  # as python -m app
from app.ui.main import QuickApp
from common.paths import data_paths
root = data_paths().ensure().root
quick = QuickApp(app, data_paths().ensure(), connect=False, hidden=True)
window = quick.window
window.setFlags(window.flags() | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
window.setOpacity(0.0)  # seen by nobody, drawn all the same
window.resize(1200, 800)
first = graphics.FirstFrame(window, root, "integrated")
window.show()
marked = (root / graphics.MARK).exists()


def settle(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


end = time.monotonic() + 30
while not first.drawn and time.monotonic() < end:
    app.processEvents()
    time.sleep(0.01)
looks = []
for step in ("chats", "settings", "studio", "agent"):  # the frosted glass, the settings window, the Studio's canvas
    if step == "settings":
        quick.controller.openUi("settings-look")
    else:
        quick.controller.setMode(step)
    settle(1.0)
    image = window.grabWindow()
    colours = {image.pixelColor(x, y).name() for x in range(0, image.width(), 40) for y in range(0, image.height(), 40)}
    looks.append([step, image.width(), image.height(), len(colours)])
window.hide()  # in the tray: its video memory let go (Д6.6) - and drawn again when shown
settle(1.0)
frames = []
window.frameSwapped.connect(lambda: frames.append(1))
window.show()
end = time.monotonic() + 20
while not frames and time.monotonic() < end:
    app.processEvents()
    time.sleep(0.01)
settle(0.5)
image = window.grabWindow()
colours = {image.pixelColor(x, y).name() for x in range(0, image.width(), 40) for y in range(0, image.height(), 40)}
looks.append(["again", image.width(), image.height(), len(colours) if frames else 0])
print(json.dumps({"api": window.rendererInterface().graphicsApi().name, "drawn": first.drawn, "marked": marked,
                  "left": (root / graphics.MARK).exists(), "looks": looks, "warnings": quick.warnings,
                  "kept": [window.isPersistentGraphics(), window.isPersistentSceneGraph()]}))
sys.stdout.flush()
os._exit(0)
"""


@pytest.mark.skipif(sys.platform != "win32", reason="Direct3D: Windows")
def test_the_window_is_built_and_drawn_by_direct3d():
    """Д6.5: the second way the window is drawn - Direct3D 11 - on Windows' own renderer (Microsoft Basic Render
    Driver: on every Windows, GitHub's too), a real window in a process of its own, as `python -m app` starts it:
    the mark from its showing to its first frame (Д6.3), the chat, the settings window, the Studio and the agent drawn
    (each a picture of many colours), no QML warning. Hidden in the tray it keeps nothing of the graphics (Д6.6: the
    card's memory given back) and, shown again, draws again. The window is seen by nobody: no opacity, no taskbar."""
    done = subprocess.run([sys.executable, "-c", DRAWS], cwd=PROJECT_ROOT, capture_output=True, text=True,
                          encoding="utf-8", timeout=120)  # fmt: skip
    assert done.returncode == 0, done.stderr[-3000:]
    said = json.loads(done.stdout.strip().splitlines()[-1])
    assert said["api"] == "Direct3D11" and said["drawn"] and said["marked"] and not said["left"], said
    assert said["kept"] == [False, False]
    for step, width, height, colours in said["looks"]:
        assert (width, height) == (1200, 800) and colours > 5, (step, colours)
    assert said["warnings"] == []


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
