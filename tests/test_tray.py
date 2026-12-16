"""Stage 43: the tray and the graphics card for models - one window, the tray, its menu, Windows' login."""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest
from starlette.testclient import TestClient

from common.paths import DATA_DIR_ENV, PROJECT_ROOT, data_paths
from hub import autostart
from hub.server import create_app
from hub.settings import LLAMA_SWAP_URL_ENV, PORT_ENV, HubSettings
from tests.test_code_editor import shown
from tests.test_entry_points import free_port, stop_tree, wait_healthy
from tests.test_tuning import listening
from tests.test_ui import FakeClient, qapp, wait_until  # noqa: F401 - the qapp fixture


def test_a_start_in_the_tray_shows_no_window_until_asked(qapp):  # noqa: F811
    """43.1: `--tray` (Windows' login) starts AFO without its window - the tray only; the window comes when asked (a
    second start, the tray's «Открыть AFO»), as it was left: maximized stays maximized."""
    from app.ui.main import QuickApp

    paths = data_paths().ensure()
    quick = QuickApp(qapp, paths, connect=False, hidden=True)
    try:
        assert not quick.window.isVisible()
        quick.show_window()
        assert quick.window.isVisible()
    finally:
        quick.close()


class Quitting(FakeClient):
    def __init__(self):
        super().__init__()
        self.shutdowns: list[bool] = []

    def shutdown(self, everything: bool = False):
        self.shutdowns.append(everything)


def test_the_cross_hides_the_window_in_the_tray_and_quitting_stops_everything(qapp):  # noqa: F811
    """43.2 (the user's word, 2026-11-13): the window's cross hides it in the tray - AFO goes on, its hub too; with the
    switch off (or no tray) it closes as before - the window only, the hub goes on (D2). «Выход» in the tray stops
    everything: the window, the hub, the models and llama-swap."""
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    quits: list[int] = []
    quick.quit_app = lambda: quits.append(1)
    try:
        app = quick.controller
        client = Quitting()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.set_tray(True)  # the offscreen platform has no tray: as on the desktop
        assert app.closeToTray and app.hidesOnClose  # by default
        quick.window.close()
        wait_until(lambda: not quick.window.isVisible())
        assert quits == [] and client.shutdowns == []  # hidden, not closed

        quick.show_window()
        app.setCloseToTray(False)
        assert not app.hidesOnClose and quick.settings.value("ui/close_to_tray") in (False, "false")
        quick.window.close()
        wait_until(lambda: quits == [1])
        assert client.shutdowns == []  # the window only: the hub goes on

        app.setCloseToTray(True)
        quick.show_window()
        quick.window.close()  # hidden again
        wait_until(lambda: not quick.window.isVisible())
        quick.quit_all()  # «Выход», the window hidden
        wait_until(lambda: quits == [1, 1])
        assert client.shutdowns == [True]  # everything
    finally:
        quick.close()


def test_the_trays_menu_does_what_the_window_would(qapp):  # noqa: F811
    """43.3 (the user's word, 2026-11-13): the tray's menu - «Открыть AFO», «Новый чат», «Проекты» (those whose chats
    were busy last first), the loaded model and its unloading (the card free for a game), the quiet hours on or off,
    «Остановить агента» while it acts, «Настройки», «Выход». Filled as things are when it opens; the window comes for
    what needs it."""
    from app.ui import tray
    from app.ui.main import QuickApp

    projects = [{"id": "a", "name": "Alpha"}, {"id": "b", "name": "Beta"}, {"id": "c", "name": "Gamma"}]
    chats = [{"id": "1", "home_project": "c", "updated_at": "2026-11-13T09:00:00Z"},
             {"id": "2", "home_project": "b", "updated_at": "2026-11-12T09:00:00Z"},
             {"id": "3", "home_project": "c", "updated_at": "2026-11-01T09:00:00Z"}, {"id": "4"}]  # fmt: skip
    assert [p["id"] for p in tray.recent_projects(projects, chats)] == ["c", "b", "a"]

    quick = QuickApp(qapp, data_paths().ensure(), connect=False, hidden=True)
    quits: list[int] = []
    quick.quit_app = lambda: quits.append(1)
    try:
        app = quick.controller
        client = Quitting()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.projects.projectList and app.schedules_view.quiet.get("from"))
        app.set_tray(True)  # the offscreen platform has no tray: as on the desktop (a hidden window is in the tray)
        menu = quick.tray_menu
        menu.refresh()
        assert menu.shown() == ["trayOpen", "trayNewChat", "trayAsk", "trayProjects", "trayModel", "trayQuiet",
                                "traySettings", "trayQuit"]  # fmt: skip
        assert menu.model.text() == "Выгрузить модель: coder" and menu.model.isEnabled()
        assert menu.quiet.isChecked() and menu.quiet.text() == "Тихие часы (23:00–08:00)"

        first = menu.projects[0]
        first.trigger()
        assert app.mode == "projects" and app.projects.currentId == first.data() and quick.window.isVisible()
        quick.window.hide()

        menu.model.trigger()
        wait_until(lambda: getattr(client, "unloaded", 0) == 1)
        menu.quiet.trigger()
        wait_until(lambda: app.schedules_view.quiet.get("enabled") is False, timeout=15)  # saved, read back
        menu.refresh()
        assert not menu.quiet.isChecked()

        opened: list[str] = []
        app.uiRequested.connect(opened.append)
        menu.settings.trigger()
        assert opened == ["settings"] and quick.window.isVisible()

        quick.notifier.show_stop(True, lambda: opened.append("stopped"))
        menu.refresh()
        assert menu.stop.isVisible()
        menu.stop.trigger()
        assert opened[-1] == "stopped"

        menu.new_chat.trigger()
        assert app.mode == "chats" and app.pane.current is None
        quick.window.hide()
        menu.quit.trigger()
        wait_until(lambda: quits == [1])
        assert client.shutdowns == [True]
    finally:
        quick.close()


SWAP = r'''"""A stand-in llama-swap: listens where --listen says; /api/models/unload is written down; it runs a
«model» (a child that sleeps), as llama-swap runs llama-server."""
import json, pathlib, socketserver, subprocess, sys
from http.server import BaseHTTPRequestHandler, HTTPServer

here = pathlib.Path(__file__).parent
args = sys.argv[1:]
host, port = args[args.index("--listen") + 1].rsplit(":", 1)
model = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
(here / "model.pid").write_text(str(model.pid))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send({"data": []})

    def do_POST(self):
        with open(here / "unloaded.txt", "a") as f:
            f.write(self.path + "\n")
        self._send({"msg": "ok"})


class Server(HTTPServer):
    def server_bind(self):  # not HTTPServer's: it asks socket.getfqdn, a lookup in the network - on GitHub's Mac
        socketserver.TCPServer.server_bind(self)  # it held the start past the tests' waiting (M1.7)
        self.server_name, self.server_port = self.server_address[:2]


Server((host, int(port)), Handler).serve_forever()
'''


@pytest.fixture
def swap(tmp_path):
    """A llama-swap.exe that runs: the venv's launcher under that name (Windows sees llama-swap.exe, its Python runs
    the stand-in), with its --config and --listen as AFO starts it. On a Mac the interpreter's own program under the
    name llama-swap: a framework build's python (python.org's, Homebrew's - GitHub's Mac, M1.7) starts Python.app's,
    and the process was «Python», no llama-swap to the hub."""
    folder = tmp_path / "swap"
    (folder / "Scripts").mkdir(parents=True)
    exe = folder / "Scripts" / autostart.SWAP_PROGRAM
    shutil.copy(sys.executable if os.name == "nt" else psutil.Process().exe(), exe)
    shutil.copy(Path(sys.prefix) / "pyvenv.cfg", folder / "pyvenv.cfg")
    (folder / "server.py").write_text(SWAP, encoding="utf-8")
    port = free_port()
    with open(folder / "said.txt", "wb") as said:  # what it says when it does not start
        process = subprocess.Popen([str(exe), str(folder / "server.py"), "--config", "config.yaml", "--listen",
                                    f"127.0.0.1:{port}"], stdout=said, stderr=said)  # fmt: skip
    deadline = time.monotonic() + 30
    while not (folder / "model.pid").is_file() or not listening(port):
        assert time.monotonic() < deadline and process.poll() is None, (
            f"the stand-in llama-swap did not start (exit {process.poll()}, {exe} from {psutil.Process().exe()}): "
            + (folder / "said.txt").read_text(encoding="utf-8", errors="replace")[-1500:]
        )
        time.sleep(0.2)
    yield folder, port, process
    for p in [*psutil.Process(process.pid).children(recursive=True), psutil.Process(process.pid)] if process.poll(
            ) is None else []:  # fmt: skip
        p.kill()


def test_quitting_from_the_tray_stops_the_models_and_llama_swap(swap):
    """43.2: «Выход» (POST /v1/shutdown with everything): llama-swap's models are unloaded; llama-swap AFO starts is
    stopped with what it runs (llama-server, Strata) - one the person runs and AFO does not start is only unloaded;
    then the hub stops."""
    folder, port, process = swap
    model = psutil.Process(int((folder / "model.pid").read_text()))
    app = create_app(HubSettings(paths=data_paths(), llama_swap_url=f"http://127.0.0.1:{port}", status_interval_s=0))
    stops: list[int] = []
    with TestClient(app, base_url="http://127.0.0.1:8765") as hub:
        app.state.request_shutdown = lambda: stops.append(1)
        token = {"Authorization": "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")}
        app.state.db.call(lambda conn: autostart.set_llama_swap_wanted(conn, False))  # the person's own
        answer = hub.post("/v1/shutdown", json={"everything": True}, headers=token)
        assert answer.status_code == 202 and answer.json()["llama_swap"] == "unloaded" and stops == [1]
        assert (folder / "unloaded.txt").read_text().splitlines() == ["/api/models/unload"]
        assert process.poll() is None and model.is_running()

        app.state.db.call(lambda conn: autostart.set_llama_swap_wanted(conn, True))  # AFO starts it
        answer = hub.post("/v1/shutdown", json={"everything": True}, headers=token)
        assert answer.status_code == 202 and answer.json()["llama_swap"] == "stopped" and stops == [1, 1]
        assert process.wait(timeout=15) is not None
        wait_until(lambda: not model.is_running())  # what it ran went with it
        assert hub.post("/v1/shutdown", headers=token).json()["status"] == "stopping"  # the hub alone, as before


def test_quitting_leaves_llama_swap_alone_while_another_afo_copy_goes_through_it(swap, tmp_path):
    """The audit of complaint 16, point 3 (portion 8, step 2): the installed AFO and the development folder each run a
    hub, both through one llama-swap; «Выход» in one stopped it with the other's models (2026-11-24, 14:51 to 16:04).
    Now, while another AFO hub (a real `python -m hub`, its own data folder) answers here through that llama-swap,
    «Выход» neither unloads nor stops it - "shared"; with that hub gone, as before."""
    folder, port, process = swap
    model = psutil.Process(int((folder / "model.pid").read_text()))
    other_port = free_port()
    other = subprocess.Popen([sys.executable, "-m", "hub"], cwd=PROJECT_ROOT, env={
        **os.environ, DATA_DIR_ENV: str(tmp_path / "other-copy"), PORT_ENV: str(other_port),
        LLAMA_SWAP_URL_ENV: f"http://127.0.0.1:{port}"})  # fmt: skip
    try:
        assert wait_healthy(other_port)["llama_swap_port"] == port
        app = create_app(HubSettings(paths=data_paths(), llama_swap_url=f"http://127.0.0.1:{port}",
                                     status_interval_s=0))  # fmt: skip
        with TestClient(app, base_url="http://127.0.0.1:8765") as hub:
            app.state.request_shutdown = lambda: None
            token = {"Authorization": "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")}
            app.state.db.call(lambda conn: autostart.set_llama_swap_wanted(conn, True))  # AFO starts it
            assert hub.get("/v1/health").json()["llama_swap_port"] == port
            answer = hub.post("/v1/shutdown", json={"everything": True}, headers=token)
            assert answer.status_code == 202 and answer.json()["llama_swap"] == "shared"
            assert not (folder / "unloaded.txt").exists() and process.poll() is None and model.is_running()

            stop_tree(other)  # the other copy gone: «Выход» stops llama-swap and what it ran
            answer = hub.post("/v1/shutdown", json={"everything": True}, headers=token)
            assert answer.json()["llama_swap"] == "stopped" and process.wait(timeout=15) is not None
            wait_until(lambda: not model.is_running())
    finally:
        if other.poll() is None:
            stop_tree(other)


GPU_STATE = {"available": True, "possible": True, "on": True, "integrated": "Intel(R) Graphics",
             "card": "NVIDIA GeForce RTX 5080", "freed_mib": 126.0, "programs": [
                 {"exe": r"C:\Apps\Code.exe", "name": "Code.exe", "mib": 115.0, "where": "waits", "why": ""},
                 {"exe": r"C:\Apps\Telegram.exe", "name": "Telegram.exe", "mib": 126.0, "where": "moved", "why": ""},
                 {"exe": r"E:\Games\x.exe", "name": "x.exe", "mib": 900.0, "where": "kept", "why": "game"},
                 {"exe": r"C:\Windows\explorer.exe", "name": "explorer.exe", "mib": 466.0, "where": "kept",
                  "why": "windows"}]}  # fmt: skip


class OnTheCard(Quitting):
    def __init__(self):
        super().__init__()
        self.gpu_state = json.loads(json.dumps(GPU_STATE))
        self.gpu_calls: list[tuple] = []

    def gpu(self):
        return json.loads(json.dumps(self.gpu_state))

    def set_gpu(self, on):
        self.gpu_calls.append(("on", on))
        self.gpu_state["on"] = on
        return self.gpu()

    def gpu_choose(self, exe, where):
        self.gpu_calls.append(("choose", exe, where))
        return self.gpu()

    def gpu_give_back(self):
        self.gpu_calls.append(("give_back",))
        self.gpu_state["on"] = False
        return {"given_back": [r"C:\Apps\Telegram.exe"], "left": [], "state": self.gpu()}


class OnAMac(Quitting):
    """A Mac's hub: «Видеокарта — моделям» is not possible there (M2.3)."""

    def gpu(self):
        return {"available": False, "possible": False, "on": True, "integrated": "", "card": "", "programs": [],
                "freed_mib": 0.0}  # fmt: skip


def test_a_mac_has_no_card_to_give_models(qapp, tmp_path):  # noqa: F811
    """M2.3: Apple Silicon has one graphics, in the chip, and no Windows' «Графика» to move programs off it: the hub
    says the switch is not possible here and looks at nothing; the window shows neither its section nor its tray
    item - on «Запуск и трей», the tray's page since the new look (Д2.3); the tray menu has no item for it. The
    switch, a program's choice and «Вернуть как было» asked all the same answer the state, nothing kept or moved: «на
    встроенную» reached Windows' registry here - the hub's 500 (No module named 'winreg')."""
    if sys.platform != "win32":  # the hub's own answer on this Mac: Windows' looks are never made
        from hub import gpu_prefs

        settings = HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0,
                               process_interval_s=0)  # fmt: skip
        with TestClient(create_app(settings), base_url="http://127.0.0.1", raise_server_exceptions=False) as hub:
            hub.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
            state = hub.get("/v1/gpu").json()
            asked = {"off": hub.put("/v1/gpu", json={"on": False}),
                     "integrated": hub.put("/v1/gpu/programs", json={"exe": sys.executable, "where": "integrated"}),
                     "card": hub.put("/v1/gpu/programs", json={"exe": sys.executable, "where": "card"}),
                     "give back": hub.post("/v1/gpu/give-back"), "go on": hub.post("/v1/gpu/continue")}  # fmt: skip
            kept = hub.app.state.db.call(lambda conn: [gpu_prefs._get(conn, key, None) for key in (
                gpu_prefs.ON_SETTING, gpu_prefs.CHOICES_SETTING, gpu_prefs.MOVED_SETTING)])  # fmt: skip
        assert state["possible"] is False and state["available"] is False and state["programs"] == []
        assert gpu_prefs.POSSIBLE is False
        assert {name: answer.status_code for name, answer in asked.items()} == dict.fromkeys(asked, 200)
        assert [asked[name].json() for name in ("off", "integrated", "card")] == [state] * 3
        assert asked["give back"].json() == {"given_back": [], "left": [], "state": state}
        assert kept == [None, None, None]
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.attach(OnAMac(), start_events=False)
        app.set_tray(True)
        gpu = app.gpu_view
        wait_until(lambda: not app.bg.busy and gpu.state)
        assert not gpu.possible and gpu.summary == "" and gpu.programs == []
        menu = quick.tray_menu
        app.setTrayItem("gpu", True)
        menu.refresh()
        assert "trayGpu" not in menu.shown()
        sheet = quick.window.findChild(QObject, "settingsStartup")  # «Запуск и трей» (Д2.3)
        app.openUi("settings-tray")
        wait_until(lambda: sheet.property("opened"))
        mac = sys.platform == "darwin"  # no card in its name, on any system; a Mac's tray is its menu bar
        assert sheet.property("title") == ("Запуск и строка меню" if mac else "Запуск и трей")
        assert shown(quick, "closeToTray") is not None and shown(quick, "trayItem_projects") is not None
        for name in ("trayItem_gpu", "gpuSummary", "gpuOn"):
            assert shown(quick, name) is None, name
        QMetaObject.invokeMethod(sheet, "close")
    finally:
        quick.close()


def said_on(page) -> list[str]:
    """What a page says: its visible texts and placeholders, and the «Подробнее» of its rows."""
    from tests.test_ui import items_below

    return [value for item in items_below(page) if item.isVisible()
            for value in (item.property(name) for name in ("text", "placeholderText", "more"))
            if isinstance(value, str) and value]  # fmt: skip


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's own words; Windows keeps its tray and its cross")
def test_a_macs_startup_page_says_its_menu_bar_and_its_red_button(qapp):  # noqa: F811
    """The review of the Mac's shots (М1): «Запуск и трей» said the tray and the cross on a Mac - «Крестик прячет окно
    в трей», «В меню трея», «"Выход" в меню трея» - while its first row already said «строку меню». A Mac's AFO lives
    in the menu bar and its window closes by the red button (Д8.2): the page's name in the settings' list, its rows,
    its card and the hub's advice that sends the person there say so; no tray and no cross is left on it."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp
    from hub import diagnostics
    from tests.test_ui import item_named, items_below

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.attach(OnAMac(), start_events=False)
        app.set_tray(True)
        wait_until(lambda: not app.bg.busy)
        quick.window.show()
        sheet = quick.window.findChild(QObject, "settingsStartup")
        app.openUi("settings-startup")
        wait_until(lambda: sheet.property("opened"))
        quick.window.grabWindow()
        settings = quick.window.findChild(QObject, "settingsWindow")
        entry = item_named(item_named(settings.property("contentItem"), "settingsNav"), "settings_startup")
        label = next(i for i in items_below(entry) if i.property("truncated") is not None and i.property("text"))
        assert sheet.property("title") == entry.property("text") == label.property("text") == "Запуск и строка меню"
        assert not label.property("truncated")  # the whole name fits the list
        # the hub's words that send the person to this page name it as the list does
        advice = diagnostics.llama_swap_line("http://127.0.0.1:9", False, None)["advice"]
        assert f"«Настройки → {sheet.property('title')}»" in advice

        said = said_on(sheet)
        assert "Красная кнопка прячет окно в строку меню" in said and "AFO работает дальше" in said
        assert "«Выход» в строке меню останавливает всё: окно, хаб, модели и движок, который запускает AFO." in said
        assert "В меню значка в строке меню" in said
        app.set_tray(False)  # no icon in the menu bar: the red button closes the window
        wait_until(lambda: "Значка в строке меню сейчас нет — красная кнопка закрывает окно." in said_on(sheet))
        tray = [text for text in said + said_on(sheet) if any(w in text.lower() for w in ("трей", "трея", "трее",
                                                                                         "крестик"))]  # fmt: skip
        assert tray == []  # the old code: the name, the switch, its line, its «Подробнее», the card
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_graphics_card_for_models_in_the_window_and_the_tray(qapp):  # noqa: F811
    """43.7: «Настройки → Трей и видеокарта» - the cross, AFO at sign-in, the tray menu's items; «Видеокарта —
    моделям»: the switch, each program's place and why (a moved one waits for its restart), the person's choice for one,
    «Вернуть как было» asked first. The tray: the switch with what it freed. Programs moved - a notice: restart them."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = OnTheCard()
        app.attach(client, start_events=False)
        app.set_tray(True)
        gpu = app.gpu_view
        wait_until(lambda: not app.bg.busy and gpu.available, timeout=10)
        assert gpu.summary == ("Встроенная: Intel(R) Graphics · видеокарта: NVIDIA GeForce RTX 5080 · переведено "
                               "программ: 2, освобождено ~126 МБ · ждут перезапуска: 1")  # fmt: skip
        rows = {r["name"]: r for r in gpu.programs}
        assert rows["Code.exe"]["text"] == "переведена — освободит видеопамять после перезапуска"
        assert rows["x.exe"]["text"] == "на видеокарте (игра)" and rows["x.exe"]["offer"] == "integrated"
        assert rows["Telegram.exe"]["offerText"] == "Оставить на видеокарте"

        menu = quick.tray_menu
        menu.refresh()
        assert "trayGpu" in menu.shown() and menu.gpu.isChecked()
        assert menu.gpu.text() == "Видеокарта — моделям (освобождено ~126 МБ)"
        menu.gpu.trigger()
        wait_until(lambda: ("on", False) in client.gpu_calls and not gpu.on)
        app.setTrayItem("model", False)
        app.setTrayItem("gpu", False)
        menu.refresh()
        assert "trayModel" not in menu.shown() and "trayGpu" not in menu.shown()
        assert quick.settings.value("tray/model") in (False, "false")

        sheet = quick.window.findChild(QObject, "settingsStartup")  # «Запуск и трей» (Д2.3)
        app.openUi("settings-tray")
        wait_until(lambda: sheet.property("opened"))
        for name in ("closeToTray", "autostartLogin", "trayItem_projects", "trayItem_gpu", "gpuOn", "gpuSummary",
                     "gpuChoose", "gpuGiveBack"):  # fmt: skip
            assert shown(quick, name) is not None, name
        gpu.choose(r"E:\Games\x.exe", "integrated")
        wait_until(lambda: ("choose", r"E:\Games\x.exe", "integrated") in client.gpu_calls)
        gpu.giveBack()
        assert app.question["title"] == "Вернуть графику программ как было?"
        app.answer(True)
        wait_until(lambda: ("give_back",) in client.gpu_calls and not gpu.on)
        QMetaObject.invokeMethod(sheet, "close")

        quick.window.hide()  # behind: the notice goes to the tray
        quick.notifier.quiet = lambda: False  # whatever the time the test runs at: not the quiet hours (23:00–08:00)
        app.on_event({"type": "gpu.moved", "payload": {"programs": [{"exe": r"C:\Apps\Code.exe", "name": "Code.exe",
                                                                      "mib": 115.0}]}})  # fmt: skip
        assert quick.notifier.shown[-1] == (
            "Видеокарта — моделям",
            "Перезапустите их, чтобы освободить видеопамять для моделей: Code.exe",
        )
        # one adapter (after 45.5): the hub looks at the card and lists its programs, but nothing moves - no list to
        # choose in; only the ones moved before stay listed, to be given back (the settings' audit, Н54)
        wait_until(lambda: not app.bg.busy)  # the state asked again after «gpu.moved» has come
        app.on_event({"type": "gpu.prefs", "payload": {"state": {**gpu.state, "available": False}}})
        wait_until(lambda: not gpu.available)
        assert [p["where"] for p in gpu.programs] == ["waits", "moved"]
        assert gpu.summary.startswith("Встроенной графики рядом с видеокартой нет")
    finally:
        quick.close()


def test_the_settings_line_says_where_the_moved_programs_are_and_they_come_back(qapp):  # noqa: F811
    """The settings' audit (Н54): with the switch off the moved programs stay on the integrated graphics - the
    settings say so, not «программы — на видеокарте» (the settings' list said it in a line of its own; the window of
    Д2.1 has no such list, its page says it); with no second adapter (the integrated graphics off in the BIOS) the
    moved ones are still listed and «Вернуть как было» is there - before, both were hidden while Windows' values and
    AFO's records stayed."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = OnTheCard()
        client.gpu_state["on"] = False
        app.attach(client, start_events=False)
        gpu = app.gpu_view
        wait_until(lambda: not app.bg.busy and gpu.available, timeout=10)
        sheet = quick.window.findChild(QObject, "settingsStartup")
        app.openUi("settings-tray")
        wait_until(lambda: sheet.property("opened"))
        assert gpu.movedCount == 2 and not shown(quick, "gpuOn").property("checked")
        assert "переведено программ: 2" in shown(quick, "gpuSummary").property("text")
        assert shown(quick, "gpuGiveBack") is not None

        client.gpu_state = {**client.gpu_state, "available": False}  # one adapter: nothing moves any more
        gpu.load()
        wait_until(lambda: not gpu.available)
        assert [p["name"] for p in gpu.programs] == ["Code.exe", "Telegram.exe"]  # the moved ones, no choice
        wait_until(lambda: shown(quick, "gpuGiveBack") is not None)
        assert shown(quick, "gpuChoose") is None and shown(quick, "gpuOn") is None
        assert "Переведённых раньше: 2" in shown(quick, "gpuSummary").property("text")
        gpu.giveBack()
        app.answer(True)
        wait_until(lambda: ("give_back",) in client.gpu_calls)
    finally:
        quick.close()


LOGIN, TRAY = ("macOS", "строке меню") if sys.platform == "darwin" else ("Windows", "трее")  # the system's words, M1.6


def test_the_login_switch_says_when_another_afo_copy_starts_at_login(qapp):  # noqa: F811
    """The user's word 2026-11-27, «создаёт в трей ещё одну afo»: Windows' login started another AFO copy (the
    development folder's), and the switch here said «on». Now it is off, a line under it - in «Запуск и трей», where
    «Трей и видеокарта» and «Запуск» became one page (Д2.3) - names that copy's folder, and «Запускать эту» makes
    this one start at login."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp
    from tests.test_ui import click

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.started |= {"login_other": r"D:\AI model\LocalChat", "login_other_gone": False}
        app.attach(client, start_events=False)
        app.set_tray(True)
        wait_until(lambda: not app.bg.busy and app.autostart.get("login_other"))
        for ui, name, switch in (("settings-tray", "settingsStartup", "autostartLogin"),
                                 ("settings-startup", "settingsStartup", "autostartLogin")):  # fmt: skip
            sheet = quick.window.findChild(QObject, name)
            app.openUi(ui)
            wait_until(lambda s=sheet: s.property("opened"))
            assert not shown(quick, switch).property("checked")
            line = shown(quick, "loginElsewhere")
            assert line is not None, name  # on the old code there is no such line
            assert line.property("text") == (f"При входе в {LOGIN} запускается другая копия AFO — из папки "
                                              f"D:\\AI model\\LocalChat. Если открыть и эту, в {TRAY} будет два "
                                              "значка AFO.")  # fmt: skip
            QMetaObject.invokeMethod(sheet, "close")
            wait_until(lambda s=sheet: not s.property("opened"))

        # the hub's word, as the sheet reads it when it opens (the settings' audit, Н49)
        client.started["login_other_gone"] = True
        app._set_autostart({**app.autostart, "login_other_gone": True})
        app.openUi("settings-tray")
        wait_until(lambda: quick.window.findChild(QObject, "settingsStartup").property("opened"))
        assert shown(quick, "loginElsewhere").property("text") == (
            f"При входе в {LOGIN} записан запуск другой копии AFO — из папки D:\\AI model\\LocalChat, "
            "но её там уже нет.")  # fmt: skip
        click(quick.window, shown(quick, "loginHere"))
        wait_until(lambda: client.started["login"] is True)  # «Запускать эту»: this copy at login
    finally:
        quick.close()


# the first AFO's ear in its own Python (43.10): busy before its loop runs, then it hears, lives on, and is closed
# right after a word - as a restart does
FIRST = """\
import gc, sys, time
from pathlib import Path
from PySide6.QtGui import QGuiApplication
from app.single import first
app = QGuiApplication([])
single = first(Path(sys.argv[1]))
words = []
single.asked.connect(words.append)
print("listening", flush=True)
time.sleep(float(sys.argv[2]))  # its thread busy: QML being built, a hitch


def pump(until, seconds):
    deadline = time.monotonic() + seconds
    while not until() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)


pump(lambda: len(words) == 2, 90)
pump(lambda: False, 2)  # it lives on: the second starts' sockets gone, their wrappers collected
gc.collect()
print("busy", flush=True)
time.sleep(4)  # the third asks while it is busy again
pump(lambda: len(words) == 3, 90)
time.sleep(2)  # busy again: the second start reads its «ok» and leaves, unseen here yet
single.close()  # right after a word, as a restart does
del single
gc.collect()
pump(lambda: False, 2)
print("heard:", " ".join(words), flush=True)
"""
SECOND = """\
import sys
from pathlib import Path
from PySide6.QtCore import QCoreApplication
from app.single import ask_running
app = QCoreApplication([])
sys.exit(0 if ask_running(Path(sys.argv[1]), sys.argv[2]) else 3)
"""


def test_a_second_starts_word_is_not_lost_while_the_first_is_busy(tmp_path):
    """43.10 (the stage's whole pytest run, 2026-11-13: the second start asked, the first never heard): the second
    start wrote its word and left at once - when the first window's thread was busy longer than about two seconds
    just then (QML being built, a hitch), the word went with the pipe, and a shortcut did nothing. Now the second waits
    for the first's «ok» before it leaves. And the first, closed and dropped right after a word (a restart), took the
    second's socket - its «ok» on the way - with it, and Qt touched it after it was gone: `close()` cuts it first.
    Real processes: the first AFO's ear in its own Python, each second start in its own."""
    root = Path(__file__).parent.parent
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    ear = subprocess.Popen([sys.executable, "-c", FIRST, str(tmp_path), "6"], cwd=root, env=env,
                           stdout=subprocess.PIPE, text=True)  # fmt: skip
    try:
        assert ear.stdout.readline().strip() == "listening"

        def ask(word: str) -> None:
            asked = subprocess.run([sys.executable, "-c", SECOND, str(tmp_path), word], cwd=root, env=env, timeout=90)
            assert asked.returncode == 0, word  # it heard: its «ok» came

        ask("show")  # while its thread is busy
        ask("tray")
        assert ear.stdout.readline().strip() == "busy"
        ask("show")  # while it is busy again - and right after it, it is closed
        said = ear.stdout.read()
        assert ear.wait(timeout=60) == 0, said  # no crash after the words, nor when closed right after one
        assert "heard: show tray show" in said
    finally:
        if ear.poll() is None:
            ear.kill()
