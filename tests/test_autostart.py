"""Starting by itself (Q8): the hub at Windows login (a Run-key value, here in memory - the registry is never touched)
and llama-swap started by the hub when it does not answer (here a fake starter and a mock llama-swap)."""

import asyncio
import contextlib
import os
import plistlib
import signal
import socket
import subprocess
import sys
import threading
import time
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from common.paths import PROJECT_ROOT, data_paths
from hub import autostart
from hub.auth import create_client
from hub.server import create_app
from hub.settings import HubSettings
from tests.test_setup import OwnSwap
from tests.test_tools import BASE, hub  # noqa: F401 - the hub fixture

PORT_TAKEN = autostart.port_taken
SWAP = "llama-swap.exe" if os.name == "nt" else "llama-swap"  # the wizard's llama-swap
SCRIPTS_SAID = ".exe" if os.name == "nt" else "llama-swap или .sh или .command"  # what a refused start is told


def script_run(script: Path) -> list[str] | str:
    """What runs a start script: cmd inside the quotes it keeps on Windows (the settings' audit, Н55), the path in its
    environment (N1 б); the shell on a Mac (M1.5)."""
    return 'cmd.exe /d /s /c ""%AFO_START%""' if os.name == "nt" else ["/bin/sh", str(script)]


@pytest.fixture(autouse=True)
def no_holder(monkeypatch):
    """Who holds this computer's 8080 really (the user's llama-swap, say) is not these tests' business."""
    monkeypatch.setattr(autostart, "port_taken", lambda url: None)


def test_the_login_value():
    """43.4 (the user's word, 2026-11-13): at login AFO itself starts, in the tray - its window starts the hub."""
    store = autostart.MemoryRunStore()
    assert not autostart.login_enabled(store)
    autostart.set_login(store, True)
    assert store.value == autostart.login_command() and store.value.endswith('" -m app --tray')
    assert "pythonw.exe" in store.value.lower() or "python" in store.value.lower()
    autostart.set_login(store, False)
    assert store.value is None and isinstance(autostart.default_run_store(), autostart.MemoryRunStore)


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's LaunchAgent")
def test_a_macs_login_is_a_launch_agent(tmp_path, monkeypatch):
    """The macOS plan, M1.5а: AFO at a Mac's login is the user's LaunchAgent (~/Library/LaunchAgents/<label>.plist):
    launchd runs it at login (RunAtLoad) and leaves what it started - the hub, llama-swap - when it ends
    (AbandonProcessGroup); the window's switch reads it, writes it and takes it away. On a Mac the switch stood «on» in
    memory only. Here in a folder of the test's own - the user's LaunchAgents are never touched; macOS's plutil checks
    the file."""
    monkeypatch.delenv(autostart.RUN_STORE_ENV)
    monkeypatch.setenv(autostart.LAUNCH_AGENTS_ENV, str(tmp_path / "LaunchAgents"))
    store = autostart.default_run_store()
    assert isinstance(store, autostart.LaunchAgentStore) and store.get() is None and not autostart.login_enabled(store)
    autostart.set_login(store, True)
    plist = tmp_path / "LaunchAgents" / f"{autostart.LAUNCH_LABEL}.plist"
    assert subprocess.run(["plutil", "-lint", str(plist)], capture_output=True).returncode == 0
    job = plistlib.loads(plist.read_bytes())
    assert job["Label"] == autostart.LAUNCH_LABEL and job["RunAtLoad"] is True and job["AbandonProcessGroup"] is True
    assert job["ProgramArguments"] == [sys.executable, "-m", "app", "--tray"]
    assert job["WorkingDirectory"] == str(PROJECT_ROOT)
    assert store.get() == autostart.login_command() and autostart.login_enabled(store)
    assert autostart.default_run_store("AFO hub").get() is None  # an old name: no agent of its own on a Mac
    autostart.set_login(store, False)
    assert not plist.exists() and store.get() is None
    autostart.set_login(store, False)  # nothing left to take away


def test_the_login_value_under_an_old_name_moves():
    """10.4b, 43.4: the hub at login under an old name («LocalChat hub», «AFO hub» - the hub alone) becomes AFO's
    «AFO» - AFO in the tray now; none - nothing; one set already stays."""
    assert (autostart.RUN_VALUE, autostart.OLD_RUN_VALUES) == ("AFO", ("AFO hub", "LocalChat hub"))
    new, alone, older = autostart.MemoryRunStore(), autostart.MemoryRunStore(), autostart.MemoryRunStore()
    autostart.renamed(new, [alone, older])
    assert new.value is None and alone.value is None and older.value is None
    older.value = '"C:\\Python\\pythonw.exe" -m hub'
    autostart.renamed(new, [alone, older])
    assert new.value == autostart.login_command() and older.value is None
    alone.value, new.value = '"C:\\Python\\pythonw.exe" -m hub', '"D:\\AFO\\pythonw.exe" -m app --tray'
    autostart.renamed(new, [alone, older])
    assert new.value == '"D:\\AFO\\pythonw.exe" -m app --tray' and alone.value is None


class FakeLlamaSwap:
    """Answers once "started"; counts the starts."""

    def __init__(self, up=False):
        self.up = up
        self.starts = []
        self.envs = []

    def transport(self):
        def answer(request):
            if not self.up:
                raise httpx.ConnectError("refused")
            return httpx.Response(200, json={"data": []})

        return httpx.MockTransport(answer)

    def starter(self, command, cwd, log_file, env=None):
        self.starts.append((command, log_file))
        self.envs.append(env)
        self.up = True


def ensure(fake, url="http://127.0.0.1:8080", wanted=True, script=None, tmp_path=None):
    script = script or (tmp_path / "start-llama-swap.cmd")
    return asyncio.run(autostart.ensure_llama_swap(url, script, wanted, tmp_path / "logs" / "out.log",
                                                   starter=fake.starter, transport=fake.transport(),
                                                   ready_timeout=3))  # fmt: skip


def test_llama_swap_is_started_only_when_it_is_down_and_wanted(tmp_path):
    script = tmp_path / "start-llama-swap.cmd"
    assert ensure(FakeLlamaSwap(up=True), tmp_path=tmp_path) == "running"
    down = FakeLlamaSwap()
    assert ensure(down, tmp_path=tmp_path) == "missing" and down.starts == []  # no script: nothing to run
    script.write_text("@echo off\n", encoding="utf-8")
    assert ensure(down, wanted=False, tmp_path=tmp_path) == "off" and down.starts == []
    assert ensure(down, tmp_path=tmp_path) == "started"
    assert down.starts == [(script_run(script), tmp_path / "logs" / "out.log")]
    assert down.envs == [{"AFO_START": str(script)} if os.name == "nt" else None]
    remote = FakeLlamaSwap()
    assert ensure(remote, url="http://192.168.0.5:8080", tmp_path=tmp_path) == "remote" and remote.starts == []

    class Stuck(FakeLlamaSwap):
        def starter(self, command, cwd, log_file, env=None):
            self.starts.append(command)  # started, but never answers within the wait

    assert ensure(Stuck(), tmp_path=tmp_path) == "slow"


def test_a_llama_swap_that_ends_at_once_does_not_hold_the_start(tmp_path):
    """N1 в: llama-swap that fell right after its start (a broken config, a missing DLL) was waited for all of
    READY_TIMEOUT_S - 60 s, the start's lock held meanwhile. Now the wait ends when what was started ended with a
    code other than 0; with 0 it goes on (a script may end at once, leaving llama-swap started on its own). A real
    script, run as the hub runs it, at a port nobody listens on."""
    port = free_port()
    for code, timeout, said in ((1, 60, "exited"), (0, 3, "slow")):
        script = tmp_path / str(code) / ("start-llama-swap.cmd" if os.name == "nt" else "start-llama-swap.sh")
        script.parent.mkdir()
        script.write_bytes(f"exit /b {code}\r\n".encode() if os.name == "nt" else f"exit {code}\n".encode())
        begun = time.monotonic()
        log = tmp_path / "logs" / "out.log"
        state = asyncio.run(autostart.ensure_llama_swap(f"http://127.0.0.1:{port}", script, True, log,
                                                        ready_timeout=timeout))  # fmt: skip
        assert state == said, (code, state)  # the old code: "slow", after 60 s
        assert time.monotonic() - begun < (10 if code else 30)


class SlowModels(BaseHTTPRequestHandler):
    """A llama-swap that listens and answers /v1/models a second late."""

    def log_message(self, *_args):
        pass

    def do_GET(self):
        time.sleep(1.0)
        data = b'{"data": []}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def test_a_llama_swap_that_is_down_is_seen_at_once_and_a_slow_one_still_answers():
    """«Доделки» П3 (problem 155): Windows refuses a connection to a closed port of this computer only after ≈2 s - it
    sends its first packet again -, and the look whether llama-swap answers gave up after 2 s: each look at one that is
    down cost 2 s, a step of the wait for its start 2.6 s instead of 0.5. A port that listens accepts at once: the
    connection to this computer's own address is given half a second; a llama-swap slow to answer still answers. Real
    sockets on 127.0.0.1."""
    down = f"http://127.0.0.1:{free_port()}"
    began = time.monotonic()
    assert not asyncio.run(autostart.answers(down))
    assert time.monotonic() - began < 1.0  # the old code: ≈2 s
    slow = ThreadingHTTPServer(("127.0.0.1", 0), SlowModels)
    threading.Thread(target=slow.serve_forever, daemon=True).start()
    try:
        began = time.monotonic()
        assert asyncio.run(autostart.answers(f"http://127.0.0.1:{slow.server_address[1]}"))
        assert time.monotonic() - began >= 1.0
    finally:
        slow.shutdown()
        slow.server_close()


def test_the_resources_look_at_a_llama_swap_that_is_down_is_quick_too():
    """«Доделки», after П3: the other look whether llama-swap answers - its /running, as the status and the wizard ask
    (`resources.llama_swap_answers`) - waited out the same ≈2 s of Windows for a llama-swap that is down. Real socket
    on 127.0.0.1."""
    from hub import resources

    began = time.monotonic()
    assert not asyncio.run(resources.llama_swap_answers(f"http://127.0.0.1:{free_port()}"))
    assert time.monotonic() - began < 1.0  # the old code: ≈2 s


@pytest.mark.skipif(sys.platform == "win32", reason="a session; on Windows a process group of its own")
def test_llama_swap_starts_in_a_session_of_its_own(tmp_path):
    """The macOS plan, M1.3а: llama-swap outlives the hub (D2) - on a Mac also when the hub's process group is ended
    (Ctrl+C in the Terminal a hub was started from), as on Windows it is in a process group of its own."""
    said = tmp_path / "said.txt"
    code = f"import os, time\nopen({str(said)!r}, 'w').write(f'{{os.getsid(0)}} {{os.getpid()}}')\ntime.sleep(30)\n"
    autostart.spawn([sys.executable, "-c", code], tmp_path, tmp_path / "logs" / "llama-swap.log")
    for _ in range(200):
        if said.exists() and len(said.read_text().split()) == 2:
            break
        time.sleep(0.05)
    sid, pid = map(int, said.read_text().split())
    try:
        assert sid == pid != os.getsid(0)
    finally:
        os.kill(pid, signal.SIGKILL)


def test_llama_swaps_port_held_by_another_program(tmp_path, monkeypatch):
    """23.4: a model of Strata on 8080 - llama-swap cannot start there, and the hub says who holds the port."""
    strata = {"pid": 4242, "name": "strata.exe", "exe": "C:\\Strata\\strata.exe"}
    holders = {8080: strata, 8081: {"pid": 7, "name": "llama-swap.exe", "exe": ""}, 8082: {"pid": 8, "name": "",
                                                                                         "exe": ""}}  # fmt: skip
    monkeypatch.setattr(autostart.processes, "listener", holders.get)
    assert PORT_TAKEN("http://127.0.0.1:8080") == {"port": 8080, **strata}
    assert PORT_TAKEN("http://127.0.0.1:8081") is None  # llama-swap itself
    assert PORT_TAKEN("http://localhost:8082") is None  # a program whose name cannot be read: nothing to say
    assert PORT_TAKEN("http://127.0.0.1:8083") is None  # nobody
    assert PORT_TAKEN("http://192.168.0.5:8080") is None  # another computer's
    monkeypatch.setattr(autostart, "port_taken", PORT_TAKEN)
    (tmp_path / "start-llama-swap.cmd").write_text("@echo off\n", encoding="utf-8")
    model = FakeLlamaSwap(up=True)  # it answers /v1/models as llama-server does - and is not llama-swap
    assert ensure(model, tmp_path=tmp_path) == "taken" and model.starts == []


def test_the_api(hub):  # noqa: F811
    found = hub.get("/v1/autostart").json()
    assert found["login"] is False and found["llama_swap"] is True and found["login_command"].endswith("-m app --tray")
    changed = hub.put("/v1/autostart", json={"login": True, "llama_swap": False}).json()
    assert changed["login"] is True and changed["llama_swap"] is False
    assert hub.app.state.run_store.get() == found["login_command"]
    assert hub.put("/v1/autostart", json={"login": False}).json() == {**changed, "login": False}
    feed = hub.get("/v1/feed", params={"types": "autostart.changed"}).json()["events"]
    assert len(feed) == 2
    other = hub.app.state.db.call(lambda c: create_client(c, "cline"))
    assert hub.put("/v1/autostart", json={"login": True}, headers={"Authorization": f"Bearer {other}"}).status_code \
        == 403  # fmt: skip


def test_a_login_value_of_another_afo_copy_is_not_this_ones(hub, tmp_path):  # noqa: F811
    """The user's word 2026-11-27, «создаёт в трей ещё одну afo»: the login value ran the development folder's AFO -
    its own data, lock and tray icon - and the installed AFO, opened later, was a second icon; its switch said «on», as
    it did for any value. Now «on» only for this copy (its python.exe or pythonw.exe, the path in any case); another
    copy's folder is told, and whether it is still there; «on» here makes it this one."""
    store = hub.app.state.run_store
    copy = tmp_path / "LocalChat"
    scripts, windowless = ("Scripts", "pythonw.exe") if os.name == "nt" else ("bin", "python3")  # a Mac's venv: bin
    (copy / ".venv" / scripts).mkdir(parents=True)
    store.set(f'"{copy / ".venv" / scripts / windowless}" -m app --tray')
    found = hub.get("/v1/autostart").json()
    assert found["login"] is False  # on the old code: True - the switch «on» for the other copy
    assert found["login_other"] == str(copy) and found["login_other_gone"] is False
    store.set(f'"{tmp_path / "AFO" / "python" / "pythonw.exe"}" -m app --tray')  # an installed copy, removed since
    found = hub.get("/v1/autostart").json()
    assert found["login"] is False and found["login_other"] == str(tmp_path / "AFO") and found["login_other_gone"]

    changed = hub.put("/v1/autostart", json={"login": True}).json()  # «Запускать эту»
    assert changed["login"] is True and changed["login_other"] == "" and changed["login_other_gone"] is False
    assert store.get() == changed["login_command"]
    ours = Path(sys.executable).with_name(windowless)  # the path in any case: Windows' disk, a Mac's (M1.5а)
    for value in (f'"{sys.executable}" -m app --tray', f'"{str(ours).upper()}" -m app --tray'):
        store.set(value)
        found = hub.get("/v1/autostart").json()
        assert found["login"] is True and found["login_other"] == "", value


def test_the_copy_a_python_belongs_to():
    """The AFO copy a login value runs is named in the window (2026-11-27): an installed Windows program's folder, a
    checkout's - and a Mac's AFO.app (M4.1), whose Python is linked into Contents/MacOS."""
    assert autostart.copy_folder(Path("/Applications/AFO.app/Contents/MacOS/python")) == Path("/Applications/AFO.app")
    assert autostart.copy_folder(Path("/Users/me/AFO/.venv/bin/python3")) == Path("/Users/me/AFO")
    assert autostart.copy_folder(Path("/x/AFO/python/pythonw.exe")) == Path("/x/AFO")
    assert autostart.copy_folder(Path("/x/LocalChat/.venv/Scripts/pythonw.exe")) == Path("/x/LocalChat")


def test_the_test_hub_never_starts_llama_swap(hub):  # noqa: F811
    assert hub.app.state.settings.manage_llama_swap is False  # only `python -m hub` (HubSettings.from_env) does


def test_where_llama_swap_and_its_config_are_found(tmp_path, monkeypatch):
    """10.3: the environment, then the window's choice, then the files beside LocalChat's folder on the computer it
    was built on, then the engines the first-run wizard put into LocalChat's own folder."""
    from hub import llama_config as lc

    monkeypatch.delenv(lc.CONFIG_ENV)
    monkeypatch.delenv(autostart.LLAMA_SWAP_START_ENV)
    monkeypatch.setattr(lc, "DEFAULT_CONFIG", tmp_path / "old" / "config.yaml")
    monkeypatch.setattr(autostart, "DEFAULT_LLAMA_SWAP_START", tmp_path / "old" / "start-llama-swap.cmd")
    monkeypatch.setattr(lc, "configured", None)
    monkeypatch.setattr(autostart, "configured_start", None)
    home = tmp_path / "localchat-home" / "engines" / "llama-swap"
    assert lc.config_path() == home / "config.yaml" and lc.config_source() == "default"
    assert autostart.llama_swap_script() == home / SWAP
    (tmp_path / "old").mkdir()
    (tmp_path / "old" / "config.yaml").write_text("models:\n", encoding="utf-8")
    (tmp_path / "old" / "start-llama-swap.cmd").write_text("@echo off\n", encoding="utf-8")
    assert lc.config_path() == tmp_path / "old" / "config.yaml"  # the first computer's own setup stays
    assert autostart.llama_swap_script() == tmp_path / "old" / "start-llama-swap.cmd"
    monkeypatch.setattr(lc, "configured", tmp_path / "mine.yaml")
    assert lc.config_path() == tmp_path / "mine.yaml" and lc.config_source() == "chosen"
    monkeypatch.setenv(lc.CONFIG_ENV, str(tmp_path / "env.yaml"))
    assert lc.config_path() == tmp_path / "env.yaml" and lc.config_source() == "env"

    exe = autostart.start_command(home / SWAP, "http://127.0.0.1:8099")
    assert exe == [str(home / SWAP), "--config", str(tmp_path / "env.yaml"), "--listen", "127.0.0.1:8099",
                   "--watch-config"]  # fmt: skip
    script = autostart.start_command(tmp_path / "go.cmd", "http://127.0.0.1:8080")
    assert script == script_run(tmp_path / "go.cmd")


@pytest.mark.skipif(os.name == "nt", reason="a Mac's llama-swap")
def test_a_macs_llama_swap_starts_without_cmd(tmp_path):
    """The macOS plan, M1.5: on a Mac llama-swap is a program without .exe - the wizard's was looked for as
    llama-swap.exe - and a start script is the shell's: `cmd /c` was all a script got. A real script runs."""
    assert autostart.SWAP_PROGRAM == "llama-swap" and autostart.DEFAULT_LLAMA_SWAP_START.name == "start-llama-swap.sh"
    script = tmp_path / "go.sh"
    script.write_text("echo started > started.txt\n", encoding="utf-8")  # no shebang, no x bit: sh reads it
    command = autostart.start_command(script, "http://127.0.0.1:8080")
    assert command == ["/bin/sh", str(script)]
    assert subprocess.run(command, cwd=tmp_path, timeout=30).returncode == 0 and (tmp_path / "started.txt").exists()


def test_the_window_chooses_the_paths(hub, tmp_path, monkeypatch):  # noqa: F811
    from hub import llama_config as lc

    monkeypatch.delenv(lc.CONFIG_ENV)
    monkeypatch.delenv(autostart.LLAMA_SWAP_START_ENV)
    found = hub.get("/v1/autostart").json()
    assert found["data_dir"] == str(hub.app.state.settings.paths.root) and found["home"].endswith("localchat-home")
    config = tmp_path / "my-swap" / "config.yaml"
    config.parent.mkdir()
    config.write_text('models:\n  "a":\n    cmd: |\n      llama-server -m a.gguf\n', encoding="utf-8")
    start = tmp_path / "my-swap" / SWAP
    start.write_bytes(b"MZ")
    chosen = hub.put("/v1/autostart", json={"llama_swap_config": str(config), "llama_swap_start": str(start)}).json()
    assert (chosen["llama_swap_config"], chosen["llama_swap_config_source"], chosen["llama_swap_config_found"]) == (
        str(config), "chosen", True)  # fmt: skip
    assert (chosen["llama_swap_script"], chosen["llama_swap_script_source"]) == (str(start), "chosen")
    assert lc.config_path() == config and autostart.llama_swap_script() == start
    lc.configured = autostart.configured_start = None  # what a restarted hub reads again from its settings
    hub.app.state.db.call(autostart.load_choices)
    assert lc.config_path() == config and autostart.llama_swap_script() == start
    for body, said in (({"llama_swap_config": str(tmp_path / "none.yaml")}, "нет такого файла"),
                       ({"llama_swap_config": str(start)}, ".yaml"), ({"llama_swap_start": str(config)}, SCRIPTS_SAID),
                       ({"llama_swap_config": "relative.yaml"}, "нет такого файла")):  # fmt: skip
        refused = hub.put("/v1/autostart", json=body)
        assert refused.status_code == 422 and said in refused.json()["detail"]
    not_swap = tmp_path / "other.yaml"
    not_swap.write_text("name: x\n", encoding="utf-8")
    refused = hub.put("/v1/autostart", json={"llama_swap_config": str(not_swap)})
    assert "не файл настроек движка" in refused.json()["detail"]
    back = hub.put("/v1/autostart", json={"llama_swap_config": "", "llama_swap_start": ""}).json()
    assert back["llama_swap_config_source"] == "default" and back["llama_swap_script_source"] == "default"


def test_the_running_llama_swap_is_found_and_kept(hub, tmp_path, monkeypatch):  # noqa: F811
    """The installed AFO beside a llama-swap the person runs already (2026-11-04: «Конфиг llama-swap … файла нет»
    though llama-swap answered): with nothing chosen and AFO's own files not there, the llama-swap running at the
    hub's address gives its program and its config - from its command line - and they are kept, so that the hub can
    start it later itself. The window's choice and the environment come first."""
    from hub import llama_config as lc

    monkeypatch.delenv(lc.CONFIG_ENV)
    monkeypatch.delenv(autostart.LLAMA_SWAP_START_ENV)
    monkeypatch.setattr(lc, "DEFAULT_CONFIG", tmp_path / "none" / "config.yaml")
    monkeypatch.setattr(autostart, "DEFAULT_LLAMA_SWAP_START", tmp_path / "none" / "start-llama-swap.cmd")
    swap = tmp_path / "AI" / "llama-swap"
    swap.mkdir(parents=True)
    exe = swap / SWAP
    exe.write_bytes(b"MZ")
    (swap / "config.yaml").write_text('models:\n  "a":\n    cmd: |\n      llama-server -m a.gguf\n', encoding="utf-8")

    class Process:
        def __init__(self, name, exe, cmdline, cwd):
            self.info = {"name": name, "exe": exe, "cmdline": cmdline, "cwd": cwd}

    running = [Process("llama-swap.exe", "C:/other/llama-swap.exe", ["llama-swap.exe"], "C:/other"),  # :8080
               Process("llama-server.exe", "C:/x/llama-server.exe", ["llama-server", "--port", "9"], "C:/x"),
               Process("llama-swap.exe", str(exe), [str(exe), "-config", "config.yaml", "-listen=127.0.0.1:9"],
                       str(swap))]  # fmt: skip
    monkeypatch.setattr(autostart.psutil, "process_iter", lambda attrs: iter(running))
    assert autostart.running_llama_swap("http://127.0.0.1:9") == (exe, swap / "config.yaml")
    assert autostart.running_llama_swap("http://127.0.0.1:7") is None
    found = hub.get("/v1/autostart").json()
    assert (found["llama_swap_config"], found["llama_swap_config_source"], found["llama_swap_config_found"]) == (
        str(swap / "config.yaml"), "found", True)  # fmt: skip
    assert (found["llama_swap_script"], found["llama_swap_script_source"], found["llama_swap_found"]) == (
        str(exe), "found", True)  # fmt: skip
    # kept: a hub started again, llama-swap not running now, still knows them
    monkeypatch.setattr(autostart.psutil, "process_iter", lambda attrs: iter([]))
    lc.found = autostart.found_start = None
    hub.app.state.db.call(autostart.load_choices)
    assert lc.config_path() == swap / "config.yaml" and autostart.llama_swap_script() == exe
    assert autostart.start_command(exe, "http://127.0.0.1:9")[:3] == [str(exe), "--config", str(swap / "config.yaml")]
    # the window's choice comes first
    other = tmp_path / "mine.yaml"
    other.write_text('models:\n  "b":\n    cmd: |\n      llama-server -m b.gguf\n', encoding="utf-8")
    chosen = hub.put("/v1/autostart", json={"llama_swap_config": str(other)}).json()
    assert (chosen["llama_swap_config"], chosen["llama_swap_config_source"]) == (str(other), "chosen")


def test_llama_swap_moves_off_a_port_another_program_holds(tmp_path, monkeypatch):
    """39.2 (2026-11-12, the user's word: «Порт llama-swap (8080) занят чужой программой — llama-swap сам переходит на
    свободный»): a laptop with Tomcat on 8080 - AFO's own llama-swap (an .exe it tells where to listen) goes to a free
    port after it, before the hub builds what talks to it, and the port is kept: a llama-swap still running there
    (it outlives the hub) is found there. When nobody holds the default port and nothing of AFO's runs on the kept
    one, it is back on the default; a script listens where it says - it is not moved. Real sockets: the test's own
    process holds the port, a program that is not llama-swap."""
    monkeypatch.setattr(autostart, "port_taken", PORT_TAKEN)  # who really listens, not the file's stand-in
    exe = tmp_path / "engines" / "llama-swap" / SWAP
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ")
    monkeypatch.setenv(autostart.LLAMA_SWAP_START_ENV, str(exe))
    told = []

    async def fake_start(url, script, wanted, log_file, **kwargs):  # the real llama-swap never starts here
        told.append(autostart.start_command(script, url))
        return "started"

    monkeypatch.setattr(autostart, "ensure_llama_swap", fake_start)
    holder = socket.socket()
    holder.bind(("127.0.0.1", 0))
    holder.listen()
    port = holder.getsockname()[1]
    default = f"http://127.0.0.1:{port}"

    def started() -> str:
        settings = HubSettings(paths=data_paths(), llama_swap_url=default, status_interval_s=0, process_interval_s=0,
                               manage_llama_swap=True, move_llama_swap=True)  # fmt: skip
        with TestClient(create_app(settings), base_url=BASE) as client:
            state = client.app.state
            client.portal.call(asyncio.wait_for, state.initial_sync, 30)
            url = state.settings.llama_swap_url
            assert state.gateway.provider("llama-swap").base_url == url and state.installer._url == url
            return url

    try:
        moved = started()
        new = int(moved.rsplit(":", 1)[1])
        assert port < new <= port + autostart.PORTS_TRIED and told[-1][-3:-1] == ["--listen", f"127.0.0.1:{new}"]
        assert started() == moved  # kept: the same one while the default is held
        holder.close()

        swap = ThreadingHTTPServer(("127.0.0.1", new), OwnSwap)  # AFO's llama-swap, still running from before
        threading.Thread(target=swap.serve_forever, daemon=True).start()
        try:
            assert started() == moved  # found where it runs, not started again on the default
        finally:
            swap.shutdown()
            swap.server_close()
        assert started() == default  # nothing there now, the default free: back on it

        holder = socket.socket()
        holder.bind(("127.0.0.1", port))
        holder.listen()
        script = tmp_path / "start-llama-swap.cmd"
        script.write_text("@echo off\n", encoding="utf-8")
        monkeypatch.setenv(autostart.LLAMA_SWAP_START_ENV, str(script))
        assert started() == default  # a script says itself where it listens: nothing to move
    finally:
        holder.close()


def test_the_hub_moves_off_a_port_another_program_holds(tmp_path):
    """43.9 (the user's word, 2026-11-13: «хаб сам уходит на свободный порт»): a Docker container answers on 8765 at
    the author's. The hub listens on a free port after its own, and stays there next time though its own is free
    again: the address the person gave other programs holds, and a program that starts after AFO at login finds its
    port free. The port it moved to is kept in the database for the port it wanted; read before the hub has opened
    the database, without changing it. Real sockets: the test's own process holds the ports."""
    holders = []

    def hold(port: int = 0) -> int:
        holder = socket.socket()
        holder.bind(("127.0.0.1", port))
        holder.listen()
        holders.append(holder)
        return holder.getsockname()[1]

    try:
        wanted = hold()
        moved = autostart.hub_port("127.0.0.1", wanted, None)
        assert moved is not None and wanted < moved <= wanted + autostart.PORTS_TRIED
        assert autostart.hub_port("127.0.0.1", wanted, moved) == moved
        holders.pop(0).close()  # the other program is gone
        assert autostart.hub_port("127.0.0.1", wanted, moved) == moved  # kept, though its own is free
        hold(moved)  # and now something else holds the kept one
        assert autostart.hub_port("127.0.0.1", wanted, moved) == wanted  # back on its own
        assert autostart.hub_port("127.0.0.1", wanted, None) == wanted
    finally:
        for holder in holders:
            holder.close()

    db = data_paths().db
    assert autostart.kept_hub_port(tmp_path / "none.db", 8765) is None  # no database yet
    assert not (tmp_path / "none.db").exists()
    settings = HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0,
                           process_interval_s=0, port=8766, wanted_port=8765)  # fmt: skip
    with TestClient(create_app(settings), base_url=BASE):
        pass
    assert autostart.kept_hub_port(db, 8765) == 8766
    assert autostart.kept_hub_port(db, 9000) is None  # kept for the port it wanted, not another one asked for
    with TestClient(create_app(replace(settings, port=8765, wanted_port=None)), base_url=BASE):
        pass
    assert autostart.kept_hub_port(db, 8765) is None  # on its own port again: nothing kept


def test_a_start_script_in_a_folder_with_signs_in_its_name_starts(tmp_path):
    """The settings' audit, Н55: the script that starts llama-swap was run as `cmd /c <path>`, and cmd reads `&`,
    `(`, `)` in a path as its own signs - `D:\\Tools&Co\\start.cmd` ran `D:\\Tools` and then `Co\\start.cmd`, and with
    spaces the quotes were taken off and the path split again. Now the script is called inside quotes cmd keeps.
    N1 б: a `%` in a folder's name was cmd's own sign too - `a%PATH%b` ran a folder named after the PATH; now the
    path comes in the environment. Real folders, a real cmd, a real file written by each script. A Mac (M1.5б): its
    shell's script, the path one word of the command - a real /bin/sh."""
    import time

    log = tmp_path / "logs" / "out.log"
    for folder in ("a&b", "Program Files (x86)", "с пробелом & знаком", "two  spaces (1)", "a%PATH%b", "100%"):
        place = tmp_path / folder
        place.mkdir()
        if os.name == "nt":
            script = place / "start llama-swap.cmd"
            script.write_bytes(b'@echo off\r\necho started> "%~dp0started.txt"\r\n')
        else:
            script = place / "start llama-swap.sh"
            script.write_bytes(b'echo started > "$(dirname "$0")/started.txt"\n')
        autostart.spawn(autostart.start_command(script, "http://127.0.0.1:9"), place, log,
                        env=autostart.start_env(script))  # fmt: skip
        deadline = time.monotonic() + 10
        while not (place / "started.txt").is_file() and time.monotonic() < deadline:
            time.sleep(0.1)
        assert (place / "started.txt").is_file(), (folder, log.read_bytes().decode("cp866", "replace"))


def test_the_login_switch_is_written_off_the_hubs_loop(hub, monkeypatch):  # noqa: F811
    """N1 г: «AFO при входе в Windows» wrote the registry in the hub's event loop - a slow registry held every
    request meanwhile. It is written in a worker thread now (here the tests' store in memory, the same call)."""
    written_in: list[int] = []
    set_login = autostart.set_login

    def watched(store, on):
        written_in.append(threading.get_ident())
        return set_login(store, on)

    monkeypatch.setattr(autostart, "set_login", watched)
    loop = hub.portal.call(threading.get_ident)
    for on in (True, False):
        assert hub.put("/v1/autostart", json={"login": on}).json()["login"] is on
    assert len(written_in) == 2 and loop not in written_in, f"{written_in.count(loop)} of 2 writes in the loop"


def test_a_choice_a_variable_overrides_is_refused(hub, tmp_path, monkeypatch):  # noqa: F811
    """The settings' audit, Н47: with LOCALCHAT_LLAMA_SWAP_CONFIG (or …_START) set, «Выбрать…» saved the file, the
    window said «Конфиг llama-swap: <the variable's path>» - nothing changed - and the choice lay hidden in the
    settings, to take over the day the variable goes. Now the hub refuses it in words while the variable is set."""
    from hub import llama_config as lc

    config = tmp_path / "my-swap" / "config.yaml"
    config.parent.mkdir()
    config.write_text('models:\n  "a":\n    cmd: |\n      llama-server -m a.gguf\n', encoding="utf-8")
    start = tmp_path / "my-swap" / "llama-swap.exe"
    start.write_bytes(b"MZ")
    monkeypatch.setenv(lc.CONFIG_ENV, str(tmp_path / "env.yaml"))
    monkeypatch.setenv(autostart.LLAMA_SWAP_START_ENV, str(tmp_path / "env.cmd"))
    for key, path, name in (("llama_swap_config", config, lc.CONFIG_ENV),
                            ("llama_swap_start", start, autostart.LLAMA_SWAP_START_ENV)):  # fmt: skip
        refused = hub.put("/v1/autostart", json={key: str(path)})
        assert refused.status_code == 409 and name in refused.json()["detail"], refused.text  # the old code: 200
        cleared = hub.put("/v1/autostart", json={key: ""})  # a choice taken back is no choice: it goes
        assert cleared.status_code == 200, cleared.text
    keys = (lc.CONFIG_SETTING, autostart.START_SETTING)
    saved = hub.app.state.db.call(lambda c: c.execute("SELECT key FROM settings WHERE key IN (?, ?)", keys).fetchall())
    assert saved == []


SWAP_SOURCE = """#!python
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def flag(name):
    for i, arg in enumerate(sys.argv):
        for prefix in ("-" + name, "--" + name):
            if arg == prefix and i + 1 < len(sys.argv):
                return sys.argv[i + 1]
            if arg.startswith(prefix + "="):
                return arg.split("=", 1)[1]
    return None


with open(flag("config") or "config.yaml", encoding="utf-8") as file:
    models = re.findall(r'^  "?([\\w.-]+)"?:\\s*$', file.read(), re.M)
host, port = (flag("listen") or ":8080").rsplit(":", 1)


class Swap(BaseHTTPRequestHandler):
    def do_GET(self):
        data = json.dumps({"object": "list", "data": [{"id": m, "object": "model"} for m in models]}).encode()
        self.send_response(200 if self.path in ("/v1/models", "/running") else 404)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


ThreadingHTTPServer((host or "127.0.0.1", int(port)), Swap).serve_forever()
"""


# A Mac's launcher (M1.5): a program of its own runs the stand-in's script in Python as its child and waits for it, as
# distlib's launcher does on Windows - the process is the program's, by its name (a script's #! line would make it
# Python's, and the hub knows llama-swap by its process's name)
SWAP_LAUNCHER = r"""
#include <errno.h>
#include <spawn.h>
#include <stdio.h>
#include <sys/wait.h>

extern char **environ;

int main(int argc, char *argv[]) {
    char *args[argc + 2];
    args[0] = PYTHON;
    args[1] = SCRIPT;
    for (int i = 1; i < argc; i++) args[i + 1] = argv[i];
    args[argc + 1] = NULL;
    pid_t child;
    int status = 0;
    if (posix_spawn(&child, PYTHON, NULL, NULL, args, environ) != 0) {
        perror(PYTHON);
        return 127;
    }
    while (waitpid(child, &status, 0) < 0 && errno == EINTR) {
    }
    return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
}
"""


def stand_in_swap(folder: Path) -> Path:
    """A real program named llama-swap.exe - a launcher distlib makes, as pip makes a venv's scripts, with a script
    that reads --config and --listen as llama-swap does and lists the config's models at /v1/models. A Mac's is
    llama-swap without .exe (M1.5): a launcher built by the Mac's clang (SWAP_LAUNCHER), as installer/build.py builds
    AFO.app's."""
    import os

    folder.mkdir(parents=True, exist_ok=True)
    (folder / "llama_swap_stand_in.py").write_bytes(SWAP_SOURCE.encode())
    if os.name != "nt":
        (folder / "bin").mkdir(exist_ok=True)
        source = folder / "launcher.c"
        source.write_text(SWAP_LAUNCHER, encoding="utf-8")
        program = folder / "bin" / autostart.SWAP_PROGRAM
        subprocess.run(["xcrun", "clang", "-Wall", "-Werror", f'-DPYTHON="{sys.executable}"',
                        f'-DSCRIPT="{folder / "llama_swap_stand_in.py"}"', "-o", str(program), str(source)],
                       check=True, capture_output=True)  # fmt: skip
        return program

    from pip._vendor.distlib.scripts import ScriptMaker

    maker = ScriptMaker(str(folder), str(folder / "bin"), add_launchers=True)
    maker.executable = sys.executable
    made = next(p for p in maker.make("llama_swap_stand_in.py") if p.endswith(".exe"))
    os.replace(made, folder / "bin" / "llama-swap.exe")
    return folder / "bin" / "llama-swap.exe"


def swap_models(url: str) -> list[str] | None:
    try:
        return [m["id"] for m in httpx.get(f"{url}/v1/models", timeout=2).json()["data"]]
    except httpx.HTTPError:
        return None


def until(check, timeout: float = 20.0):
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if found := check():
            return found
        time.sleep(0.2)
    return check()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def config_with(path: Path, model: str) -> Path:
    path.write_text(f'models:\n  "{model}":\n    cmd: |\n      llama-server -m {model}.gguf\n', encoding="utf-8")
    return path


@pytest.fixture
def managing(monkeypatch, tmp_path):
    """A hub that starts llama-swap itself (as the person's hub does) at a free port, with a real stand-in for it;
    what it started is ended after the test."""
    from hub import llama_config as lc

    port = free_port()
    url = f"http://127.0.0.1:{port}"
    exe = stand_in_swap(tmp_path / "swap")
    monkeypatch.setenv(autostart.LLAMA_SWAP_START_ENV, str(exe))
    monkeypatch.setattr(lc, "DEFAULT_CONFIG", tmp_path / "no-default.yaml")
    monkeypatch.setattr(autostart, "DEFAULT_LLAMA_SWAP_START", tmp_path / "no-default.cmd")

    @contextlib.contextmanager
    def hub_at():
        app = create_app(HubSettings(paths=data_paths(), llama_swap_url=url, manage_llama_swap=True,
                                     status_interval_s=0, process_interval_s=0))  # fmt: skip
        with TestClient(app, base_url=BASE) as client:
            client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text("utf-8")
            yield client

    try:
        yield url, exe, hub_at
    finally:
        while (process := autostart.llama_swap_process(url)) is not None:
            autostart._end_tree(process)
        lc.configured = autostart.configured_start = None


def test_a_config_chosen_while_llama_swap_runs_is_said_and_llama_swap_is_started_again_with_it(
    managing, tmp_path, monkeypatch
):
    """The settings' audit, Н10: a config chosen in «Запуск» while llama-swap runs - the hub read and wrote the new
    file (installs, a model's launch, «Быстрее»), the catalog listed its models, and llama-swap went on serving the
    old one, which it was started with: models offered that it did not have, the old ones gone from the picker
    though they still ran; the window said only «Конфиг llama-swap: …». Now the state says which config llama-swap
    runs with when it is another, and when AFO starts llama-swap (its .exe, the switch on, no other AFO hub going
    through it) «Перезапустить llama-swap» starts it again with the new one. A real llama-swap stand-in, a real hub."""
    import subprocess

    from hub import llama_config as lc

    url, exe, hub_at = managing
    old, new = config_with(tmp_path / "old.yaml", "old-model"), config_with(tmp_path / "new.yaml", "new-model")
    monkeypatch.delenv(lc.CONFIG_ENV)
    port = url.rsplit(":", 1)[1]
    subprocess.Popen([str(exe), "--config", str(old), "--listen", f"127.0.0.1:{port}", "--watch-config"],
                     creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)  # fmt: skip
    assert until(lambda: swap_models(url)) == ["old-model"]
    with hub_at() as hub:  # noqa: F811 - a hub of its own
        assert hub.get("/v1/autostart").json()["llama_swap_config_running"] == ""  # the one it runs: nothing to say
        chosen = hub.put("/v1/autostart", json={"llama_swap_config": str(new)}).json()
        assert chosen["llama_swap_config_running"] == str(old), chosen  # the old code: no word of it
        assert chosen["llama_swap_restart"] is True and chosen["llama_swap_restart_why"] == ""
        # «План исправлений мелочей», step О8 г: AFO may not start it again itself - the state says why (the window
        # said only «после перезапуска llama-swap», with no word why its button was not there)
        off = hub.put("/v1/autostart", json={"llama_swap": False}).json()
        assert off["llama_swap_restart"] is False and off["llama_swap_config_running"] == str(old)
        assert off["llama_swap_restart_why"] == "выключено «Хаб сам запускает движок»"  # the old code: no such key
        hub.put("/v1/autostart", json={"llama_swap": True})
        again = hub.post("/v1/autostart/llama-swap/restart")
        assert again.status_code == 200, again.text
        assert until(lambda: swap_models(url)) == ["new-model"]  # started again, with the new config
        assert again.json()["llama_swap_config_running"] == ""
        assert "llama-swap/new-model" in {m["id"] for m in hub.get("/v1/models").json()["models"]}


def test_llama_swap_gone_midway_is_brought_up_again(managing, tmp_path, monkeypatch):
    """The settings' audit, Н46: «Хаб сам запускает llama-swap» worked only at the hub's start - llama-swap closed
    or fallen midway, local models answered «llama-swap не отвечает» until the hub was started again, and turning
    the switch on started nothing either. Now a local request that does not reach it brings it up (once a minute at
    most), and so does the switch turned on. A real llama-swap stand-in, a real hub, a request through its own
    provider."""
    from hub import llama_config as lc

    url, _exe, hub_at = managing
    monkeypatch.setenv(lc.CONFIG_ENV, str(config_with(tmp_path / "config.yaml", "m")))
    with hub_at() as hub:  # noqa: F811 - a hub of its own
        assert until(lambda: swap_models(url)) == ["m"]  # the hub's start brings it, as before

        async def started():
            await hub.app.state.initial_sync

        hub.portal.call(started)
        autostart._end_tree(autostart.llama_swap_process(url))  # fallen
        assert swap_models(url) is None
        provider = hub.app.state.gateway.provider("llama-swap")

        async def ask():
            with contextlib.suppress(Exception):
                async for _ in provider.stream_chat("m", [{"role": "user", "content": "привет"}], "low",
                                                    asyncio.Event()):  # fmt: skip
                    pass

        hub.portal.call(ask)
        assert until(lambda: swap_models(url)) == ["m"]  # the old code: down until the hub's next start
        keeper = hub.app.state.swap_keeper
        assert until(lambda: not keeper.lock.locked())  # its start has seen it answer
        autostart._end_tree(autostart.llama_swap_process(url))
        hub.portal.call(ask)  # within the minute: not again
        assert until(lambda: swap_models(url), timeout=3) is None
        hub.put("/v1/autostart", json={"llama_swap": False})
        keeper.again_s = 0  # the minute over
        hub.put("/v1/autostart", json={"llama_swap": True})  # the switch turned on
        assert until(lambda: swap_models(url)) == ["m"]
