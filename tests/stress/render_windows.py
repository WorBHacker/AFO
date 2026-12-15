"""What a second window and a split cost, measured on the screen of this computer (TechDoc.md, 66.0) - before either is
made: a stand-in of them, the real conversation and the real input (ChatView.qml, Composer.qml) once more, on the same
engine and the same fake hub as the window's own. Each way of drawing is a process of its own, as in render.py, whose
counters it reads by. The states, one after another:

    one      the window alone, the 1000-message chat open, nothing moves
    one-go   the same, scrolled; `gap_*` - how far apart the frames of a moving square come (its smoothness)
    two      a second window beside it, with a conversation and an input of its own; nothing moves
    two-go   the first scrolled while the second stands
    both-go  both scrolled at once
    closed   the second window closed: what is given back
    split    two conversations side by side in the one window; nothing moves
    split-go both scrolled at once

Both conversations show the same chat: its rows are in memory once, what they are drawn with - twice.

    python -m tests.stress.render_windows <result.json> [ways]    ways: cpu intel card (default: cpu card)

The windows stand on the screen for about a minute and a half each way. A game on the card or a locked screen makes
the numbers wrong: both are read before and written down. Windows only."""

from __future__ import annotations

import itertools
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from tests.stress.render import REPO, SAMPLE_S, adapter_env, engines, memory, say

PHASE_S = 7.0
WIDTH, HEIGHT = 1280, 820
SIDE = 640  # the second window's width

PANE = """
    ChatView {{
        id: chat{n}; objectName: "measuredChat{n}"
        x: {x}; y: 52; width: {w}; height: parent.height - 52 - input{n}.height
    }}
    Composer {{ id: input{n}; conversation: chat{n}; x: {x}; width: {w}; anchors.bottom: parent.bottom }}
"""
SQUARE = """
    Rectangle {
        id: square; objectName: "measuredSquare"; z: 1000; visible: false
        width: 12; height: 12; y: 30; color: "#b1a3d4"
        NumberAnimation on x { from: 0; to: 400; duration: 2000; loops: Animation.Infinite; running: square.visible }
    }
"""  # fmt: skip


def window(way: str) -> None:
    os.environ["QT_QPA_PLATFORM"] = "windows"
    sys.path[:0] = [str(REPO), str(REPO / "tests")]
    os.chdir(REPO)
    from PySide6.QtCore import QEventLoop, QObject, QTimer, QUrl, Slot
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlComponent
    from PySide6.QtQuick import QQuickItem, QQuickWindow, QSGRendererInterface
    from starlette.testclient import TestClient

    from app.ui.main import QuickApp
    from common.paths import data_paths
    from hub.server import create_app
    from hub.settings import HubSettings
    from tests.stress.test_chat import PAIRS, fill
    from tests.test_ui import FakeClient

    qapp = QGuiApplication([])
    hub = create_app(HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0,
                                 process_interval_s=0))  # fmt: skip
    with TestClient(hub, base_url="http://127.0.0.1:8765") as client:
        client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        cid = client.post("/v1/conversations", json={"title": "Длинный"}).json()["id"]
        hub.state.db.call(lambda conn: fill(conn, cid))
        history = client.get(f"/v1/conversations/{cid}").json()

    def wait(seconds: float) -> None:
        loop = QEventLoop()
        QTimer.singleShot(int(seconds * 1000), loop.quit)
        loop.exec()

    def walk(item):
        yield item
        for child in item.childItems():
            yield from walk(child)

    class Frames(QObject):
        """A window's frames; scrolling (`go`), the next step of 100 px goes once a frame has shown the one before."""

        def __init__(self, shown, chat=None):
            super().__init__()
            self.at: list[float] = []
            self.took: list[float] = []
            self.chat, self.top, self.asked, self.on = chat, 0.0, 0.0, False
            shown.frameSwapped.connect(self.swapped)

        @Slot()
        def swapped(self):
            now = time.perf_counter()
            self.at.append(now)
            if self.on and self.asked:
                self.took.append((now - self.asked) * 1000)
                self.asked = 0.0
                QTimer.singleShot(0, self.step)

        def step(self):
            if not self.on:
                return
            room = self.chat.property("contentHeight") - self.chat.property("height")
            self.top = self.top + 100 if self.top + 100 < room else 0.0
            self.asked = time.perf_counter()
            self.chat.setProperty("contentY", self.top)

        def go(self, on: bool):
            self.on = on
            if on:
                self.took.clear()
                self.step()

    class Lateness(QObject):
        """A 20 ms timer of the windows' one thread: how late each beat comes."""

        def __init__(self):
            super().__init__()
            self.late: list[float] = []
            self.last = 0.0
            self.timer = QTimer(self)
            self.timer.setInterval(20)
            self.timer.timeout.connect(self.beat)

        @Slot()
        def beat(self):
            now = time.perf_counter()
            self.late.append(max(0.0, (now - self.last) * 1000 - 20))
            self.last = now

    def part(values: list[float], share: float) -> float:
        values = sorted(values)
        return round(values[min(len(values) - 1, int(len(values) * share))], 1) if values else -1.0

    if way != "cpu":  # test_ui (imported above) asked for Software; asking for another API does not undo it
        QQuickWindow.setSceneGraphBackend("")
    apis = QSGRendererInterface.GraphicsApi
    QQuickWindow.setGraphicsApi(apis.Software if way == "cpu" else apis.Direct3D11)
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    quick.quit_app = lambda: None
    main = quick.window
    main.setWidth(WIDTH)
    main.setHeight(HEIGHT)
    main.show()
    app = quick.controller
    fake = FakeClient()
    fake.histories["c1"] = {**history, "id": "c1"}
    app.attach(fake, start_events=False)
    wait(1.0)
    app.openChat("c1")
    deadline = time.perf_counter() + 60
    while len(app.pane.messages.rows) < PAIRS and time.perf_counter() < deadline:
        wait(0.1)
    wait(3.0)
    say(event="shown", pid=os.getpid(), api=str(main.rendererInterface().graphicsApi()).rsplit(".", 1)[-1])

    kept = []  # what is made goes with the component it was made by

    def make(source: str) -> QObject:
        component = QQmlComponent(quick.engine)
        component.setData(("import QtQuick\n" + source).encode(),
                          QUrl.fromLocalFile(str(REPO / "app" / "ui" / "qml" / "Measured.qml")))  # fmt: skip
        made = component.create(quick.engine.rootContext())
        if made is None:
            raise RuntimeError(component.errorString())
        kept.append((component, made))
        return made

    late = Lateness()

    def phase(name: str, movers: list[Frames], watched: Frames, square: QObject, **extra) -> None:
        """`movers` - the conversations scrolled; `square` - moving over the window `watched` while nothing else
        does there: the gaps between its frames are how smooth a movement is."""
        for one in movers:
            one.go(True)
        say(phase=name, at="begin")
        late.late.clear()
        late.last = time.perf_counter()
        late.timer.start()
        wait(PHASE_S)
        late.timer.stop()
        said = {}
        for n, one in enumerate(movers, 1):
            one.go(False)
            said |= {f"steps{n}": len(one.took), f"step{n}_median_ms": part(one.took, 0.5),
                     f"step{n}_p90_ms": part(one.took, 0.9), f"step{n}_max_ms": part(one.took, 1)}  # fmt: skip
        wait(0.5)
        square.setProperty("visible", True)
        wait(0.5)
        since = len(watched.at)
        wait(3.0)
        at = watched.at[since:]
        gaps = [(b - a) * 1000 for a, b in itertools.pairwise(at)]
        square.setProperty("visible", False)
        wait(0.5)
        say(phase=name, at="end", **said, frames_per_s=round(len(at) / 3.0), gap_median_ms=part(gaps, 0.5),
            gap_p95_ms=part(gaps, 0.95), gap_max_ms=part(gaps, 1), late_p95_ms=part(late.late, 0.95),
            late_max_ms=part(late.late, 1), **extra)  # fmt: skip

    own = next(i for i in walk(main.contentItem()) if i.metaObject().className().startswith("ChatView"))
    first = Frames(main, own)
    square = make(SQUARE.strip())
    square.setParentItem(main.contentItem())
    phase("one", [], first, square)
    phase("one-go", [first], first, square)

    began = time.perf_counter()
    pane = PANE.format(n=1, x=0, w="parent.width")
    second = make(f"Window {{ width: {SIDE}; height: {HEIGHT}; visible: false; color: Theme.p.window\n"
                  f"flags: Qt.Window | Qt.FramelessWindowHint\n{pane} }}")  # fmt: skip
    made_ms = (time.perf_counter() - began) * 1000
    other = Frames(second, second.findChild(QQuickItem, "measuredChat1"))
    second.setPersistentGraphics(False)
    second.setPersistentSceneGraph(False)
    second.setPosition(main.x() + 80, main.y() + 60)
    second.show()
    while not other.at and time.perf_counter() - began < 10:
        qapp.processEvents()
        time.sleep(0.002)
    first_frame = round((other.at[0] - began) * 1000) if other.at else -1
    wait(3.0)
    phase("two", [], first, square, made_ms=round(made_ms), first_frame_ms=first_frame)
    phase("two-go", [first], first, square)
    phase("both-go", [first, other], first, square)

    second.close()
    second.deleteLater()
    wait(3.0)
    phase("closed", [], first, square)

    half = WIDTH // 2
    panes = PANE.format(n=1, x=0, w=half - 4) + PANE.format(n=2, x=half + 4, w=half - 4)
    split = make(f"Rectangle {{ width: {WIDTH}; height: {HEIGHT}; z: 500; color: Theme.p.window\n{panes} }}")
    own.setProperty("visible", False)  # the window's own conversation is one of the two
    split.setParentItem(main.contentItem())
    wait(3.0)
    left, right = (Frames(main, split.findChild(QQuickItem, f"measuredChat{n}")) for n in (1, 2))
    phase("split", [], first, square)
    phase("split-go", [left, right], first, square)
    say(event="done", warnings=quick.warnings[:5])
    os._exit(0)  # past the fake client's threads, as render.py does


def measure(out: Path, ways: list[str]) -> dict:
    import psutil

    from hub import gpu_prefs
    from tests.conftest import drop_key, isolation

    adapters = gpu_prefs.adapters()
    names = {a["luid"]: a["name"] for a in adapters}
    work = Path(tempfile.gettempdir()) / "afo-windows-measure"
    work.mkdir(exist_ok=True)
    running = {(p.info["name"] or "").lower(): p.pid for p in psutil.process_iter(["name"])}
    result: dict = {"locked": "logonui.exe" in running, "ways": {}}
    for way in ways:
        isolated = isolation(work / way)
        env = {**os.environ, **isolated, **adapter_env(way, adapters), "PYTHONIOENCODING": "utf-8"}
        record: dict = {"states": {}}
        with (work / f"{way}.log").open("w", encoding="utf-8") as log:
            child = subprocess.Popen([sys.executable, "-m", "tests.stress.render_windows", "window", way], env=env,
                                     cwd=str(REPO), stdout=subprocess.PIPE, stderr=log, text=True,
                                     encoding="utf-8")  # fmt: skip
            seen = None
            for line in child.stdout:
                try:
                    said = json.loads(line)
                except ValueError:
                    continue
                if said.get("event"):
                    record[said["event"]] = said
                    if said["event"] == "shown":
                        seen = psutil.Process(said["pid"])  # the venv's python.exe is a launcher
                    if said["event"] == "done":
                        break
                    continue
                state = record["states"].setdefault(said["phase"], {})
                if said["at"] == "end":
                    state.update({k: v for k, v in said.items() if k not in ("phase", "at")})
                    continue
                c0, t0 = seen.cpu_times(), time.perf_counter()
                busy = engines({seen.pid}, SAMPLE_S)
                c1, t1 = seen.cpu_times(), time.perf_counter()
                state["cpu"] = round((c1.user + c1.system - c0.user - c0.system) / (t1 - t0) * 100, 1)
                state["ram"] = round(seen.memory_info().private / 2**20)
                state["card"] = {names.get(luid, luid): v for (_pid, luid), v in memory({seen.pid}).items()}
                state["busy"] = {f"{names.get(luid, luid)} {kind}": round(v, 1)
                                 for (_pid, luid, kind), v in busy.items() if v >= 0.05}  # fmt: skip
            try:
                child.wait(timeout=20)
            except subprocess.TimeoutExpired:
                child.kill()
        result["ways"][way] = record
        drop_key(isolated["LOCALCHAT_GPU_PREFS_KEY"])
        out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        if "done" not in record:
            print((work / f"{way}.log").read_text(encoding="utf-8", errors="replace")[-2000:])
        time.sleep(2)
    return result


def table(result: dict) -> str:
    lines = [f"screen locked: {result['locked']}"]
    for way, record in result["ways"].items():
        lines.append(f"{way}: {record.get('shown')} {record.get('done')}")
        for name, s in record["states"].items():
            rest = {k: v for k, v in s.items() if k not in ("cpu", "ram", "card", "busy")}
            card = " ".join(f"{k.split()[0]} {v['own']:.0f}+{v['shared']:.0f}" for k, v in s.get("card", {}).items())
            lines.append(f"  {name:8} CPU {s.get('cpu', -1):5.1f}% RAM {s.get('ram', -1):4d} MiB card [{card}] "
                         f"{s.get('busy')} {rest}")  # fmt: skip
    return "\n".join(lines)


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "window":
        window(sys.argv[2])
    elif len(sys.argv) >= 2:
        print(table(measure(Path(sys.argv[1]).resolve(), sys.argv[2:] or ["cpu", "card"])))
    else:
        print(__doc__)
