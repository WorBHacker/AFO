"""The agent's frame and «Стоп» as AFO's window draws them (`app/ui/qml/ComputerFrame.qml` with its
`app/ui/computer_view.py`), alone in a process of their own on a real screen - for the Mac's tests (M5.3а): put
around the window given, following it, the stop key on while the agent acts. What the Mac made of them is written
into a state file (JSON, a few times a second): its own windows' facts, not Qt's word.

Usage: python fake_agent_frame.py <state file> <window number> <x> <y> <width> <height>
"""

import ctypes
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["QT_MAC_DISABLE_FOREGROUND_APPLICATION_TRANSFORM"] = "1"  # not a program of the Dock that takes the front

from PySide6.QtCore import QObject, QTimer, QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication, QWindow  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402

from app.ui import computer_view  # noqa: E402
from app.ui.theme import Theme  # noqa: E402

state = Path(sys.argv[1])
number, rect = int(sys.argv[2]), [int(v) for v in sys.argv[3:7]]
app = QGuiApplication([])

objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
objc.objc_getClass.restype = objc.sel_registerName.restype = ctypes.c_void_p
objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = [ctypes.c_char_p]


def send(restype, *argtypes):
    return ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p, *argtypes)(("objc_msgSend", objc))


def sel(name: str) -> int:
    return objc.sel_registerName(name.encode())


# the person's program keeps the front (NSApplicationActivationPolicyAccessory), as the test window's
shared = send(ctypes.c_void_p)(objc.objc_getClass(b"NSApplication"), sel("sharedApplication"))
send(ctypes.c_bool, ctypes.c_long)(shared, sel("setActivationPolicy:"), 1)


def facts(window: QWindow) -> dict:
    """The Mac's own word on the window: shown, where (Qt's units are a Mac's points), whether it hides when AFO is
    not the front program, on which desktops, whether clicks go through it."""
    if not window.isVisible():
        return {"visible": False}
    ns = send(ctypes.c_void_p)(int(window.winId()), sel("window"))
    return {"visible": True, "rect": [window.x(), window.y(), window.width(), window.height()],
            "hides": bool(send(ctypes.c_bool)(ns, sel("hidesOnDeactivate"))),
            "behavior": int(send(ctypes.c_ulong)(ns, sel("collectionBehavior"))),
            "through": bool(send(ctypes.c_bool)(ns, sel("ignoresMouseEvents"))),
            "number": int(send(ctypes.c_long)(ns, sel("windowNumber")))}  # fmt: skip


class Host(QObject):
    """What ComputerView asks of the window's controller: nothing here."""

    client = None

    def flash(self, _text: str) -> None:
        pass


view = computer_view.ComputerView(Host())
stopped = []
view.stop = lambda: stopped.append(1)  # before the key is put in: the key calls this
engine = QQmlApplicationEngine()
theme = Theme("light")
engine.rootContext().setContextProperty("AgentScreen", view)
engine.rootContext().setContextProperty("Theme", theme)
engine.load(QUrl.fromLocalFile(str(ROOT / "app" / "ui" / "qml" / "ComputerFrame.qml")))
root = engine.rootObjects()[0]
frame, bar = root.findChild(QWindow, "agentFrame"), root.findChild(QWindow, "agentBar")
computer_view.keep_frame_shown(root)  # as AFO's window does after loading
key = computer_view.install_stop_key(app, None, view)
shown = {"id": number, "title": "Тестовое окно агента", "rect": rect}
view.on_event("computer.control", {"run_id": "r1", "program": "Python (тест)", "window": shown})


def write() -> None:
    now = {"frame": facts(frame), "bar": facts(bar), "key": bool(key is not None and key.on), "stopped": len(stopped),
           "keys": view.stopKeys}  # fmt: skip
    state.with_suffix(".tmp").write_text(json.dumps(now), "utf-8")
    state.with_suffix(".tmp").replace(state)


timer = QTimer(interval=200)
timer.timeout.connect(write)
timer.start()
QTimer.singleShot(120_000, app.quit)  # never left behind
app.exec()
