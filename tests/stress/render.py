"""What drawing the window costs, measured on the screen of this computer (Design.md, Д6.1): the window on the tests'
fake hub, drawn each way in a process of its own (the drawing is chosen before the first window), goes through its
states - standing with the 1000-message chat open, scrolling it, the settings window open over it while it scrolls
on under it and the mouse going over the navigator (Д7.6: the live glass blurring again at each frame, the glass's
light following the mouse), a 960×960 clip playing over it, the living elements of Д10 each alone over it (Д10.8: the
orb of a video being made, the same under the mouse, the dots of a wait, the glowing figure, the button with its work
inside), hidden in the tray - and shown again from there (how long its first frame took).

A way ending in «-plain» (intel-plain, card-plain) is the same drawing without the extras of graphics (Д7: the live
glass, the light, the spring - `Theme.effects` off, as before Д7): what the extras cost is the difference. It skips
the clip and the living elements - the same in both, and a clip wants the extras' VideoOutput on graphics (Д6.8).
A way ending in «-liquid» (intel-liquid, card-liquid) draws the live glass as liquid glass (Д11: bent at its edge,
its rim lit - AFO_LIQUID_GLASS=1); it too skips the clip and the living elements.

From outside, by Windows' counters (as hub/gpu_prefs reads them): the window's and dwm's video memory on each adapter
(its own and shared), how busy each engine of each adapter is kept by them, the window's private memory and CPU. The
window itself tells: how long its first frame took; scrolling - how long a step of 100 px waits for the frame that
shows it, and how many steps went; a timer of its thread every 20 ms - how late it comes (the thread held up).

    python -m tests.stress.render <result.json> [ways]    ways: cpu intel card card12 intel-plain card-plain
                                                          intel-liquid card-liquid
                                                          (default: cpu intel card)

The window appears on the screen for about a minute each way. The person's GPU is read before (nvidia-smi): a game
on the card makes the numbers wrong. Windows only; ffmpeg makes the clip (silent)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PHASE_S = 7.0  # each state
SAMPLE_S = 5.0  # the counters' look within it
WIDTH, HEIGHT = 1440, 900
CLIP = 640  # the clip's place in the window, points


def say(**what) -> None:
    print(json.dumps(what, ensure_ascii=False), flush=True)


# --- the window: one way, its own process ---


def window(way: str, clip: str) -> None:
    os.environ["QT_QPA_PLATFORM"] = "windows"  # on the screen: test_ui would have it offscreen
    sys.path[:0] = [str(REPO), str(REPO / "tests")]
    os.chdir(REPO)
    began = time.perf_counter()
    from PySide6.QtCore import QEventLoop, QMetaObject, QObject, QPoint, QTimer, QUrl, Slot
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlComponent
    from PySide6.QtQuick import QQuickWindow, QSGRendererInterface
    from PySide6.QtTest import QTest
    from starlette.testclient import TestClient

    from app.ui.main import QuickApp
    from common.paths import data_paths
    from hub.server import create_app
    from hub.settings import HubSettings
    from tests.stress.test_chat import PAIRS, fill
    from tests.test_ui import FakeClient

    os.environ.setdefault("QT_FFMPEG_DECODING_HW_DEVICE_TYPES", ",")  # a video decoded by the CPU, as AFO does
    qapp = QGuiApplication([])
    hub = create_app(HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0,
                                 process_interval_s=0))  # fmt: skip
    with TestClient(hub, base_url="http://127.0.0.1:8765") as client:
        client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        cid = client.post("/v1/conversations", json={"title": "Длинный"}).json()["id"]
        hub.state.db.call(lambda conn: fill(conn, cid))
        history = client.get(f"/v1/conversations/{cid}").json()

    class Frames(QObject):
        """The frames shown; `hook` - called at each (scrolling's next step)."""

        def __init__(self):
            super().__init__()
            self.at: list[float] = []
            self.hook = None

        @Slot()
        def swapped(self):
            self.at.append(time.perf_counter())
            if self.hook is not None:
                self.hook()

    class Lateness(QObject):
        """A 20 ms timer of the window's thread: how late each beat comes."""

        def __init__(self):
            super().__init__()
            self.late: list[float] = []
            self.last = time.perf_counter()
            self.timer = QTimer(self)
            self.timer.setInterval(20)
            self.timer.timeout.connect(self.beat)

        @Slot()
        def beat(self):
            now = time.perf_counter()
            self.late.append(max(0.0, (now - self.last) * 1000 - 20))
            self.last = now

        def start(self):
            self.late.clear()
            self.last = time.perf_counter()
            self.timer.start()

        def stop(self) -> dict:
            self.timer.stop()
            late = sorted(self.late) or [0.0]
            return {"late_p95_ms": round(late[int(len(late) * 0.95)], 1), "late_max_ms": round(late[-1], 1),
                    "late_over_50": sum(1 for x in late if x > 50)}  # fmt: skip

    def wait(seconds: float) -> None:
        loop = QEventLoop()
        QTimer.singleShot(int(seconds * 1000), loop.quit)
        loop.exec()

    def walk(item):
        yield item
        for child in item.childItems():
            yield from walk(child)

    base, plain = way.split("-")[0], way.endswith("-plain")
    bare = plain or way.endswith("-liquid")  # no clip, no living elements: the same in each, measured once
    apis = QSGRendererInterface.GraphicsApi
    api = {"cpu": apis.Software, "card12": apis.Direct3D12}.get(base, apis.Direct3D11)
    if base != "cpu":  # test_ui (imported above) asked for Software: that set the scene graph's backend to "software",
        QQuickWindow.setSceneGraphBackend("")  # and asking for another API after it does not undo it
    QQuickWindow.setGraphicsApi(api)
    if plain:  # graphics without its extras (Д7): Theme.effects is read once, by the QML the window loads after it
        from app.ui import theme

        with_extras = theme.Theme.__init__

        def without_extras(self, *args, **kwargs):
            with_extras(self, *args, **kwargs)
            self._effects = False

        theme.Theme.__init__ = without_extras
    frames = Frames()
    made = time.perf_counter()
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    shown = quick.window
    shown.frameSwapped.connect(frames.swapped)
    shown.setWidth(WIDTH)
    shown.setHeight(HEIGHT)
    shown.show()
    while not frames.at and time.perf_counter() - made < 30:
        qapp.processEvents()
        time.sleep(0.002)
    drawn = str(shown.rendererInterface().graphicsApi()).rsplit(".", 1)[-1]
    say(event="shown", pid=os.getpid(), first_frame_ms=round((frames.at[0] - made) * 1000) if frames.at else -1,
        start_s=round(made - began, 1), api=drawn)  # fmt: skip
    app = quick.controller
    fake = FakeClient()
    fake.histories["c1"] = {**history, "id": "c1"}
    app.attach(fake, start_events=False)
    wait(1.0)
    app.openChat("c1")
    deadline = time.perf_counter() + 60
    while len(app.messages.rows) < PAIRS and time.perf_counter() < deadline:
        wait(0.1)
    wait(3.0)
    late = Lateness()

    # 1. standing: the chat open, nothing moves
    say(phase="idle", at="begin")
    late.start()
    before = len(frames.at)
    wait(PHASE_S)
    say(phase="idle", at="end", frames=len(frames.at) - before, **late.stop())

    # 2. scrolling: a step of 100 px once the frame of the one before is shown
    chat = next(i for i in walk(shown.contentItem()) if i.metaObject().className().startswith("ChatView"))
    took: list[float] = []
    state = {"top": 0.0, "at": 0.0, "on": False}

    def step():
        if not state["on"]:
            return
        room = chat.property("contentHeight") - chat.property("height")
        state["top"] = state["top"] + 100 if state["top"] + 100 < room else 0.0
        state["at"] = time.perf_counter()
        chat.setProperty("contentY", state["top"])

    def came():
        if state["on"] and state["at"]:
            took.append((time.perf_counter() - state["at"]) * 1000)
            state["at"] = 0.0
            QTimer.singleShot(0, step)

    def scrolled(phase: str, **extra) -> None:
        took.clear()
        frames.hook = came
        say(phase=phase, at="begin")
        late.start()
        state["on"] = True
        step()
        wait(PHASE_S)
        state["on"] = False
        frames.hook = None
        took.sort()
        lateness = late.stop()
        say(phase=phase, at="end", steps=len(took), step_median_ms=round(took[len(took) // 2], 1) if took else -1,
            step_p90_ms=round(took[int(len(took) * 0.9)], 1) if took else -1,
            step_max_ms=round(took[-1], 1) if took else -1, **extra, **lateness)  # fmt: skip
        chat.setProperty("contentY", 0.0)
        state["top"] = 0.0
        wait(1.0)

    scrolled("scroll")

    # 2б. the settings window open over the chat, the chat running on under it (Д7.6): drawn by graphics, its live
    # glass (Д7.2) blurs again what changes under it at each frame - its dearest case; the processor's (and a «-plain»
    # way's) stands on the frozen picture taken once (Frost.take)
    settings = shown.findChild(QObject, "settingsWindow")
    QMetaObject.invokeMethod(settings, "open")
    wait(1.5)
    live = sum(1 for i in walk(shown.contentItem()) if i.objectName() == "liveBlur" and i.isVisible())
    rims = sum(1 for i in walk(shown.contentItem()) if i.objectName() == "liquidRim")  # liquid glass (Д11)
    scrolled("glass", live_blurs=live, liquid_rims=rims)
    QMetaObject.invokeMethod(settings, "close")
    wait(1.0)

    # 2в. the mouse going over the navigator (Д7.6): drawn by graphics, the glass's light follows it (Д7.2)
    QTest.mouseMove(shown, QPoint(40, 300))
    wait(0.5)
    before = len(frames.at)
    say(phase="light", at="begin")
    late.start()
    for n in range(int(PHASE_S * 60)):
        QTest.mouseMove(shown, QPoint(30 + n * 7 % 200, 120 + n * 11 % 560))
        wait(1 / 60)
    lights = sum(1 for i in walk(shown.contentItem()) if i.objectName() == "glassLightSpot" and i.opacity() > 0)
    say(phase="light", at="end", frames_per_s=round((len(frames.at) - before) / PHASE_S, 1), lights=lights,
        **late.stop())  # fmt: skip
    QTest.mouseMove(shown, QPoint(WIDTH - 40, HEIGHT // 2))
    wait(1.0)

    # 3. a video: 960×960, 24 frames a second, decoded by the CPU, over the chat
    component = QQmlComponent(quick.engine)
    component.setData(f"import QtQuick\nVideoPlayer {{ width: {CLIP}; height: {CLIP}; z: 1000 }}".encode(),
                      QUrl.fromLocalFile(str(REPO / "app" / "ui" / "qml" / "Measured.qml")))  # fmt: skip
    player = None if bare else component.create(quick.engine.rootContext())
    if player is None and not bare:
        say(event="error", what="the video player did not load: " + component.errorString())
    elif player is not None:
        player.setParentItem(shown.contentItem())
        player.setProperty("x", (WIDTH - CLIP) / 2)
        player.setProperty("y", (HEIGHT - CLIP) / 2)
        player.setProperty("source", QUrl.fromLocalFile(clip).toString())
        wait(2.0)
        before = len(frames.at)
        say(phase="video", at="begin", playing=bool(player.property("playing")))
        late.start()
        wait(PHASE_S)
        say(phase="video", at="end", frames_per_s=round((len(frames.at) - before) / PHASE_S, 1), **late.stop())
        player.setProperty("source", "")
        player.setParentItem(None)
        player.deleteLater()
        wait(1.0)

    # 3б. the living elements of Д10 (Design.md, Д10.8), each alone over the chat, as large as its largest place: the
    # orb of a video being made (420, the Studio's), the same under the mouse (its quicker pace), the dots of a wait
    # (the largest, 32), the glowing figure (360, over the Studio's video improved), the button with its work inside
    # breathing (no percent known)
    elements = (
        ("orb", "WorkOrb { size: 420; active: true; percent: 45; video: true }"),
        ("orb-touched", "WorkOrb { size: 420; active: true; percent: 45; video: true }"),
        ("dots", 'DotLoader { kind: "lava"; size: "lg" }'),
        ("figure", "GlowFigure { width: 360; height: 360 }"),
        ("button", 'ProgressButton { phase: "going"; word: "Скачать"; goingWord: "Скачивается" }'),
    )
    for name, source in () if bare else elements:
        component = QQmlComponent(quick.engine)
        component.setData(f"import QtQuick\n{source}".encode(),
                          QUrl.fromLocalFile(str(REPO / "app" / "ui" / "qml" / "Measured.qml")))  # fmt: skip
        element = component.create(quick.engine.rootContext())
        if element is None:
            say(event="error", what=f"{name} did not load: " + component.errorString())
            continue
        element.setParentItem(shown.contentItem())
        element.setProperty("z", 1000)
        element.setProperty("x", round((WIDTH - element.width()) / 2))
        element.setProperty("y", round((HEIGHT - element.height()) / 2))
        middle = QPoint(WIDTH // 2, HEIGHT // 2)
        if name == "orb-touched":  # the mouse over it, moving a little: the particles give way at the quicker pace
            QTest.mouseMove(shown, middle)
        wait(2.0)
        before = len(frames.at)
        say(phase=name, at="begin")
        late.start()
        if name == "orb-touched":
            for n in range(int(PHASE_S * 10)):
                QTest.mouseMove(shown, middle + QPoint(n % 7 * 6, n % 5 * 6))
                wait(0.1)
        else:
            wait(PHASE_S)
        say(phase=name, at="end", frames_per_s=round((len(frames.at) - before) / PHASE_S, 1), **late.stop())
        QTest.mouseMove(shown, QPoint(4, HEIGHT - 4))
        element.setParentItem(None)
        element.deleteLater()
        wait(1.0)

    # 4. hidden in the tray: the window hidden, AFO goes on (its quit on the last window hidden held back)
    quick.quit_app = lambda: None
    shown.hide()
    wait(3.0)
    before = len(frames.at)
    say(phase="hidden", at="begin")
    late.start()
    wait(PHASE_S)
    say(phase="hidden", at="end", frames=len(frames.at) - before, **late.stop())

    # 5. shown again from the tray: how long to its first frame, and what it holds then
    before, began = len(frames.at), time.perf_counter()
    shown.show()
    while len(frames.at) == before and time.perf_counter() - began < 10:
        qapp.processEvents()
        time.sleep(0.002)
    again_ms = round((frames.at[before] - began) * 1000) if len(frames.at) > before else -1
    wait(2.0)
    say(phase="again", at="begin")
    late.start()
    wait(PHASE_S)
    say(phase="again", at="end", first_frame_ms=again_ms, **late.stop())
    say(event="done", warnings=len(quick.warnings))
    os._exit(0)  # past the fake client's threads, as tests/shots does


# --- the measurer ---


def engines(pids: set[int], wait_s: float) -> dict:
    """(pid, luid, engine type) -> % busy over wait_s."""
    from hub import gpu_prefs

    out: dict = {}
    for name, value in gpu_prefs._counter(r"\GPU Engine(*)\Utilization Percentage", wait_s):
        found = gpu_prefs._INSTANCE.search(name)
        if not found or int(found.group(1)) not in pids:
            continue
        kind = name.rsplit("engtype_", 1)[-1] if "engtype_" in name else "?"
        key = (int(found.group(1)), found.group(2).lower(), kind)
        out[key] = out.get(key, 0.0) + value
    return out


def memory(pids: set[int]) -> dict:
    """(pid, luid) -> {"own": MiB of the adapter's own memory, "shared": MiB of the system's it holds}."""
    from hub import gpu_prefs

    out: dict = {}
    for kind, counter in (("own", r"\GPU Process Memory(*)\Dedicated Usage"),
                          ("shared", r"\GPU Process Memory(*)\Shared Usage")):  # fmt: skip
        for (pid, luid), mib in gpu_prefs.process_memory(counter).items():
            if pid in pids:
                out.setdefault((pid, luid), {"own": 0.0, "shared": 0.0})[kind] = round(mib, 1)
    return out


def adapter_env(way: str, adapters: list[dict]) -> dict[str, str]:
    """The environment that puts Direct3D on the adapter of `way`: Qt takes DXGI's adapter 0 unless told its index."""
    liquid = way.endswith("-liquid")
    way = way.split("-")[0]  # «-plain», «-liquid»: the same adapter
    if way == "cpu":
        return {}
    vendor = 0x8086 if way == "intel" else 0x10DE
    index = next(i for i, a in enumerate(adapters) if a["vendor"] == vendor)
    env = {"QT_D3D_ADAPTER_INDEX": str(index)}
    if liquid:  # the live glass drawn as liquid glass (Д11)
        from app.ui.theme import LIQUID_ENV

        env[LIQUID_ENV] = "1"
    if way.startswith("card"):  # the card holding the monitors: Qt's vblank thread never wakes there (Д6.1)
        env["QT_D3D_NO_VBLANK_THREAD"] = "1"
    return env


def measure(out: Path, ways: list[str]) -> dict:
    import psutil

    from hub import gpu_prefs
    from tests.conftest import drop_key, isolation

    adapters = gpu_prefs.adapters()
    names = {a["luid"]: a["name"] + (" (software)" if a["software"] else "") for a in adapters}
    work = Path(tempfile.gettempdir()) / "afo-render-measure"
    work.mkdir(exist_ok=True)
    clip = work / "clip.mp4"
    if not clip.exists():
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            raise SystemExit("ffmpeg is not on PATH: it makes the clip")
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc2=size=960x960:rate=24:duration=30", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        "-an", str(clip)], check=True, timeout=120)  # fmt: skip
    dwm = next(p.pid for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() == "dwm.exe")
    result: dict = {"adapters": adapters, "ways": {}}

    def named(found: dict, pid: int) -> dict:
        return {names.get(luid, luid): value for (p, luid), value in found.items() if p == pid}

    for way in ways:
        env = os.environ.copy()
        isolated = isolation(work / way)
        env.update(isolated)
        env.update(adapter_env(way, adapters))
        env.update({"QSG_INFO": "1", "QT_FORCE_STDERR_LOGGING": "1", "PYTHONIOENCODING": "utf-8"})
        record: dict = {"env": adapter_env(way, adapters), "dwm_before": named(memory({dwm}), dwm), "states": {}}
        with (work / f"{way}.log").open("w", encoding="utf-8") as log:
            command = [sys.executable, "-m", "tests.stress.render", "window", way, str(clip)]
            child = subprocess.Popen(command, env=env, cwd=str(REPO), stdout=subprocess.PIPE, stderr=log, text=True,
                                     encoding="utf-8")  # fmt: skip
            pid = child.pid  # the venv's python.exe is a launcher: the window says its own
            seen = psutil.Process(pid)
            for line in child.stdout:
                try:
                    said = json.loads(line)
                except ValueError:
                    continue
                if said.get("event"):
                    record[said["event"]] = said
                    if said["event"] == "shown":
                        pid = said["pid"]
                        seen = psutil.Process(pid)
                    if said["event"] == "done":
                        break
                    continue
                state = record["states"].setdefault(said["phase"], {})
                if said["at"] == "begin":
                    c0, t0 = seen.cpu_times(), time.perf_counter()
                    busy = engines({pid, dwm}, SAMPLE_S)
                    c1, t1 = seen.cpu_times(), time.perf_counter()
                    state["cpu_pct_of_a_core"] = round((c1.user + c1.system - c0.user - c0.system) / (t1 - t0) * 100, 1)
                    state["ram_private_mib"] = round(seen.memory_info().private / 2**20)
                    found = memory({pid, dwm})
                    state["vram_window"] = named(found, pid)
                    state["vram_dwm"] = named(found, dwm)
                    for who, whose in (("busy_window", pid), ("busy_dwm", dwm)):
                        state[who] = {f"{names.get(luid, luid)} {kind}": round(value, 1)
                                      for (p, luid, kind), value in busy.items()
                                      if p == whose and value >= 0.05}  # fmt: skip
                else:
                    state.update({k: v for k, v in said.items() if k not in ("phase", "at")})
            try:
                child.wait(timeout=20)
            except subprocess.TimeoutExpired:
                child.kill()
        time.sleep(2)
        record["dwm_after"] = named(memory({dwm}), dwm)
        said = (work / f"{way}.log").read_text(encoding="utf-8", errors="replace").splitlines()
        record["qt_said"] = [s for s in said if "adapter" in s.lower() or "render loop" in s.lower()][:12]
        result["ways"][way] = record
        drop_key(isolated["LOCALCHAT_GPU_PREFS_KEY"])
        out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result


def table(result: dict) -> str:
    """The result in lines: each way, each state."""

    def mib(found: dict, word: str) -> str:
        value = next((v for k, v in found.items() if word in k), {})
        return f"{value.get('own', 0):.0f}+{value.get('shared', 0):.0f}"

    lines = []
    for way, record in result["ways"].items():
        shown = record.get("shown", {})
        lines.append(f"{way}: {shown.get('api')}, first frame {shown.get('first_frame_ms')} ms, {record.get('env')}")
        for state, s in record["states"].items():
            rest = {k: v for k, v in s.items() if not k.startswith(("cpu_", "ram_", "vram_", "busy_"))}
            lines.append(f"  {state:11} CPU {s['cpu_pct_of_a_core']:5.1f}% RAM {s['ram_private_mib']:5d} MiB  window: "
                         f"card {mib(s['vram_window'], 'NVIDIA'):>7} Intel {mib(s['vram_window'], 'Intel'):>7} MiB  "
                         f"busy {s['busy_window']}  {rest}")  # fmt: skip
    return "\n".join(lines)


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "window":
        window(sys.argv[2], sys.argv[3])
    elif len(sys.argv) >= 2:
        print(table(measure(Path(sys.argv[1]).resolve(), sys.argv[2:] or ["cpu", "intel", "card"])))
    else:
        print(__doc__)
