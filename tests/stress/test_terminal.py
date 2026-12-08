"""A chatty terminal: 200 000 lines through the hub (ConPTY, the log, `terminal.output` events) and into the
window's emulator, which plays every event of the terminal on screen; bursts of output into the shown window, the
frames after them included (Д9.2)."""

import asyncio
import os
import re
import statistics
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_ui import FakeClient, wait_until

from common.paths import data_paths
from hub.db import Database, migrate
from hub.terminals import TerminalManager

from .stand import Clock, note

LINES = 200_000
BURST, BURSTS = 1000, 8  # lines in one output, outputs: the scrollback (3000 lines) fills and lets lines go


class Bus:
    def __init__(self):
        self.events = []

    async def publish(self, event_type, payload=None, *, project_id=None, persist=True):
        self.events.append((event_type, payload))


def test_wide_characters_in_the_windows_emulator():
    """24.4: characters two cells wide (CJK) drawn as quickly as narrow ones - pyte drew them 2-3 times slower."""
    import pyte

    from app.ui.term_screen import TermScreen

    class Pyte(TermScreen):
        draw = pyte.Screen.draw

    def played(screen_class, line: str) -> float:
        screen = screen_class(120, 30)
        stream = pyte.Stream(screen)
        text = "".join(f"\x1b[32m{n:>6}\x1b[0m {line}\r\n" for n in range(20_000))
        with Clock() as clock:
            stream.feed(text)
        return clock.s * 1000

    cjk = "日本語のログ行：処理が完了しました。結果を保存します。"
    latin = "a log line: the work is done, the result is saved now."
    note("терминал в окне: 20 000 строк иероглифами", played(TermScreen, cjk), "мс", 3000)
    note("  они же у pyte", played(Pyte, cjk), "мс", 20_000)
    note("  20 000 строк латиницей", played(TermScreen, latin), "мс", 3000)


def test_200_000_lines_through_the_hub_and_the_window(tmp_path, qapp):
    from app.ui.main import QuickApp

    db = Database(data_paths().ensure().db)
    db.call(migrate)
    script = tmp_path / "chatty.py"
    script.write_text(f"for i in range({LINES}):\n    print('строка', i, 'из', {LINES})\n", encoding="utf-8")

    async def scenario():
        bus = Bus()
        terminals = TerminalManager(bus, db, data_paths().terminals)
        await terminals.start(prune=False)
        command = f"& '{sys.executable}' {script.name}"  # PowerShell: the path has a space in it
        await terminals.create(cwd=tmp_path, by="app", command=command, shell="powershell")
        started = time.perf_counter()
        while not any(t == "terminal.exited" for t, _ in bus.events):
            assert time.perf_counter() - started < 300, "the command did not end"
            await asyncio.sleep(0.05)
        await terminals.stop()
        return [p for t, p in bus.events if t == "terminal.output"]

    with Clock() as hub:
        outputs = asyncio.run(scenario())
    db.close()
    text = "".join(p["data"] for p in outputs)
    assert f"строка {LINES - 1} из {LINES}" in text
    note("терминал: 200 000 строк через хаб", hub.s, "с", 20)
    note("  событий terminal.output", len(outputs), "шт", 2000)
    note("  CPU хаба на них", hub.cpu, "с", 10)

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, terms = quick.controller, quick.controller.terminals
        fake = FakeClient()
        fake.term_text = ""  # the window's t1 is the hub's terminal: it starts empty
        app.attach(fake, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.setMode("projects")
        app.projects.openProject("p1")
        wait_until(lambda: terms.tabs)
        terms.setViewSize(120, 30)
        terms.setPanelOpen(True)
        terms.openTerminal("t1")
        emu = terms._emus["t1"]
        wait_until(lambda: emu.loaded and not emu.loading)
        with Clock() as window:
            for payload in outputs:
                app.on_event({"type": "terminal.output", "payload": {**payload, "terminal_id": "t1"}})
        assert f"строка {LINES - 1} из {LINES}" in emu.screen.plain_text() and not emu.missed
        note("окно: те же события в терминал на экране", window.s, "с", 10)
        note("  на 1000 строк", window.s * 1000 / (LINES / 1000), "мс", 40)  # how ConPTY cuts them varies
        note("  в среднем на событие", window.s * 1000 / len(outputs), "мс", 500)
    finally:
        quick.close()


def coloured(n: int) -> str:
    """A build's log line: a number and a word in colour."""
    return f"\x1b[32m{n:>6}\x1b[0m строка {n}: \x1b[1;33mвнимание\x1b[0m сборка идёт, файл src/app_{n}.py\r\n"


def test_bursts_of_output_on_the_shown_window(qapp):
    """Д9.2: bursts of 1000 coloured lines into the terminal on screen (164×38 characters, the software scene graph),
    the window's event loop running between them as it does - how long the window's thread is busy with each: playing
    it (pyte), the screen's lines laid out again as rich text, and the frames after it (polish: the ListView's new rows
    made and laid out; drawing). The step's question - is the lines' text the narrow place? - was answered no: pyte is,
    and a whole burst stays well under the hitch watch's limit. The measure found two faults of the view instead,
    guarded by test_ui's test_a_full_scrollback_keeps_the_terminal_at_its_end_and_the_window_still."""
    from PySide6.QtCore import Q_ARG, Q_RETURN_ARG, QLoggingCategory, QMetaObject, QObject, Qt, qInstallMessageHandler

    from app.ui.hitches import STALL_MS
    from app.ui.main import QuickApp

    said: list[str] = []
    qInstallMessageHandler(lambda kind, context, text: said.append(text))
    QLoggingCategory.setFilterRules("qt.scenegraph.time.renderloop.debug=true")  # each frame's polish, sync, render
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        window, app = quick.window, quick.controller
        terms = app.terminals
        window.resize(1600, 1100)
        fake = FakeClient()
        fake.term_text = ""
        app.attach(fake, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.setMode("projects")
        app.projects.openProject("p1")
        wait_until(lambda: terms.tabs)
        terms.setPanelHeight(700)
        terms.setPanelOpen(True)
        terms.openTerminal("t1")
        emu = terms._emus["t1"]
        wait_until(lambda: emu.loaded and not emu.loading)
        view = window.findChild(QObject, "terminalLines")
        swapped: list[float] = []
        window.frameSwapped.connect(lambda: swapped.append(time.perf_counter()))

        def idle(seconds: float) -> None:
            end = time.perf_counter() + seconds
            while time.perf_counter() < end:
                qapp.processEvents()
                time.sleep(0.001)

        spent = {"pyte": 0.0, "text": 0.0}

        def timed(name, call):
            def timing(*args, **kwargs):
                began = time.perf_counter()
                try:
                    return call(*args, **kwargs)
                finally:
                    spent[name] += time.perf_counter() - began

            return timing

        emu.stream.feed = timed("pyte", emu.stream.feed)  # the emulator playing the output
        terms.lines.update = timed("text", terms.lines.update)  # a screen line changed: its Text lays it out again
        idle(0.5)
        bursts = []
        for burst in range(BURSTS):
            data = "".join(coloured(n) for n in range(burst * BURST, (burst + 1) * BURST))
            spent.update(pyte=0.0, text=0.0)
            began = time.perf_counter()
            app.on_event({"type": "terminal.output", "payload": {"terminal_id": "t1", "offset": emu.end, "data": data}})
            event = time.perf_counter() - began
            said.clear()
            idle(0.3)
            timings = [re.findall(r"(?:polish|sync|render)=(\d+)", s) for s in said if "renderloop" in s]
            frames = sum(int(ms) for frame in timings for ms in frame)
            bursts.append((event * 1000, spent["pyte"] * 1000, spent["text"] * 1000, frames))
        low = view.property("contentY") + view.property("height") - 2  # the view's last line
        bottom = QMetaObject.invokeMethod(view, "indexAt", Qt.ConnectionType.DirectConnection, Q_RETURN_ARG(int),
                                          Q_ARG(float, 4.0), Q_ARG(float, low))  # fmt: skip
        before = len(swapped)
        idle(1.0)
        after = len(swapped) - before
        tail = bursts[2:]  # past the first two: Qt's caches warm

        def median(n: int) -> float:
            return statistics.median(b[n] for b in tail)

        note("окно: пачка 1000 строк в терминал на экране, поток окна", median(0) + median(3), "мс", STALL_MS)
        note("  разбор (pyte)", median(1), "мс", 100)
        note("  строки экрана заново (Text, RichText)", median(2), "мс", 30)
        note("  кадры после неё (новые строки, отрисовка)", median(3), "мс", 60)
        note("  кадров за секунду после вывода", after, "шт", 2)
        assert (terms._cols, terms._rows) == (164, 38) and emu.screen.dropped > 0
        assert bottom == terms.lines.rowCount() - 1, bottom  # the output's end in sight, the scrollback full
    finally:
        qInstallMessageHandler(None)
        QLoggingCategory.setFilterRules("")
        quick.close()
