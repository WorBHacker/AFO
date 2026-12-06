"""Processes and ports in project folders (stage 2): which project owns a process, the tree, a real server found
with its port and stopped through the API."""

import asyncio
import os
import signal
import socket
import subprocess
import sys
import time
import unicodedata
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from common.paths import data_paths
from hub.auth import create_client
from hub.processes import (
    ProcessMonitor,
    ProcessScanner,
    as_tree,
    is_alive,
    listener,
    owner,
    port_changes,
    roots_of,
    stop_tree,
    without_launchers,
)
from hub.server import create_app
from hub.settings import HubSettings

# a small server: listens on a free port, starts a child, says which port and its own pid (a virtual environment's
# python.exe is a launcher: the pid that holds the port is the real interpreter's), and waits
SERVER = (
    "import os, socket, subprocess, sys, time\n"
    "s = socket.socket(); s.bind(('127.0.0.1', 0)); s.listen()\n"
    "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
    "print(s.getsockname()[1], os.getpid(), flush=True)\n"
    "time.sleep(60)\n"
)


@pytest.mark.skipif(os.name == "nt", reason="a Mac's terminal helper")
def test_a_terminals_own_helper_is_not_the_projects_process(tmp_path):
    """The macOS plan, M1.6: a command in a Mac's terminal runs under the hub's helper that leads its session (STAY,
    M1.3в), and `python3.14 -I -S -c …` stood in the project's «Процессы» beside it. The command is there, the
    helper is not. A real terminal; this test is the hub."""
    from hub import pty_mac

    project = SimpleNamespace(id="p1", path=str(tmp_path))
    console = pty_mac.spawn(pty_mac.program_launch(["sleep", "30"]), tmp_path, None, 80, 24)
    try:
        scanner = ProcessScanner()
        deadline = time.monotonic() + 10
        while True:
            found = scanner.scan([project]).get("p1", [])
            if any(p["name"] == "sleep" for p in found) or time.monotonic() > deadline:
                break
            time.sleep(0.1)
        assert [p["name"] for p in found] == ["sleep"], found
    finally:
        os.killpg(console.pid, signal.SIGKILL)
        console.close()


def test_who_listens_on_a_port():
    """23.4: llama-swap's port held by another program - the hub names it."""
    with socket.socket() as held:
        held.bind(("127.0.0.1", 0))
        held.listen()
        port = held.getsockname()[1]
        found = listener(port)
        assert found["pid"] == os.getpid() and found["name"].lower().startswith("python")
    assert listener(port) is None


def test_which_project_owns_a_process():
    """By the project's folder, the deepest first; a path in another case is the project's where the disk takes names
    without case - Windows', a Mac's (APFS as it comes; the macOS plan, M1.4б) - and a Mac's takes NFD for NFC."""
    work = "C:\\work" if os.name == "nt" else "/Мой work"
    api, sep = os.path.join(work, "api"), os.sep
    roots = roots_of([SimpleNamespace(id="outer", path=work), SimpleNamespace(id="inner", path=api)])
    assert owner(roots, os.path.join(api, "src")) == ("inner", "src")  # the deepest project wins
    if os.name == "nt" or sys.platform == "darwin":  # a disk without case (the root's: a Mac's / is APFS)
        assert owner(roots, os.path.join(work.upper(), "Web", "x")) == ("outer", "Web/x")
    if sys.platform == "darwin":
        assert owner(roots, unicodedata.normalize("NFD", os.path.join(work, "web"))) == ("outer", "web")
    assert owner(roots, work) == ("outer", "")
    assert owner(roots, work + "shop" + sep + "x") is None  # a neighbour that starts the same way
    assert owner(roots, "", os.path.join(work, ".venv", "python.exe")) == ("outer", ".venv/python.exe")  # its program


def test_processes_as_a_tree():
    def p(pid, ppid, at):
        return {"pid": pid, "ppid": ppid, "started_at": at}

    tree = as_tree([p(3, 2, "c"), p(2, 1, "b"), p(9, 100, "a"), p(4, 2, "d")])
    assert [(x["pid"], x["depth"]) for x in tree] == [(9, 0), (2, 0), (3, 1), (4, 1)]


def test_a_venv_launcher_and_its_interpreter_are_one_process():
    def p(pid, ppid, name, args, ports=()):
        return {"pid": pid, "ppid": ppid, "name": name, "args": args, "ports": list(ports)}

    found = without_launchers(
        [
            p(1, 0, "bash.exe", "-c x"),
            p(2, 1, "python.exe", "-m hub"),  # the launcher
            p(3, 2, "python.exe", "-m hub", [8765]),  # the interpreter
            p(4, 3, "python.exe", "-c y"),  # a child of the interpreter: a launcher too
            p(5, 4, "python.exe", "-c y"),
            p(6, 1, "python.exe", "-m other"),  # alone: stays
        ]
    )
    assert [(x["pid"], x["ppid"]) for x in found] == [(1, 0), (3, 1), (5, 3), (6, 1)]


@pytest.fixture
def server(repo):
    process = subprocess.Popen([sys.executable, "-c", SERVER], cwd=repo, stdout=subprocess.PIPE, text=True)
    port, real = (int(v) for v in process.stdout.readline().split())
    yield SimpleNamespace(process=process, port=port, pid=real)
    stop_tree(process.pid, wait_s=2)


def test_a_server_in_a_project_is_found_with_its_port(repo, server):
    project = SimpleNamespace(id="p1", path=str(repo.resolve()))
    scanner = ProcessScanner(own_pid=server.pid)  # pretend the server is the hub: it is marked
    scanner.scan([project])
    found = scanner.scan([project])["p1"]
    by_pid = {p["pid"]: p for p in found}
    row = by_pid[server.pid]
    assert server.port in row["ports"] and row["hub"] and row["cwd"] == ""
    assert row["args"].startswith("-c ") and "socket" in row["args"]
    if server.process.pid != server.pid:  # Windows: the venv's python.exe is a launcher (a Mac's is a link)
        assert server.process.pid not in by_pid  # the launcher is folded into its interpreter
    assert any(p["depth"] > row["depth"] for p in found)  # the child, under it
    assert all(p["memory_mb"] > 0 for p in found)
    assert scanner.scan([]) == {}


def test_stopping_a_project_process(repo, server):
    app = create_app(
        HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0, process_interval_s=0)
    )
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        pid = client.post("/v1/projects", json={"path": str(repo)}).json()["id"]
        processes = client.get("/v1/processes").json()["projects"][pid]
        assert any(server.port in p["ports"] for p in processes)

        cline = app.state.db.call(lambda c: create_client(c, "cline"))
        other = {"Authorization": f"Bearer {cline}"}
        assert client.post(f"/v1/processes/{server.pid}/stop", headers=other).status_code == 403
        assert client.post(f"/v1/processes/{os.getpid()}/stop").status_code == 404  # not in any project

        stopped = client.post(f"/v1/processes/{server.pid}/stop").json()
        assert stopped["stopped"] and len(stopped["pids"]) >= 2  # with its child
        assert server.process.wait(10) is not None  # the launcher ends with its interpreter
        assert client.post(f"/v1/processes/{server.pid}/stop").status_code == 404
        logged = app.state.db.call(
            lambda c: c.execute("SELECT payload FROM events WHERE type = 'process.stopped'").fetchall()
        )
        assert len(logged) == 1 and '"by": "app"' in logged[0]["payload"]


def test_the_process_the_hub_runs_under_is_not_stopped(repo, server):
    """ВО41: «Остановить процесс» refused the hub's own pid alone, and stopping ends a process's children first - so
    a process the hub runs under (AFO's window starts the hub; with AFO's folder added as a project the window is in
    the list) took the hub with it. The hub here is the server's child: the server is what it runs under."""
    app = create_app(
        HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0, process_interval_s=0)
    )
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        pid = client.post("/v1/projects", json={"path": str(repo)}).json()["id"]
        rows = client.get("/v1/processes").json()["projects"][pid]
        child = next(p["pid"] for p in rows if p["ppid"] == server.pid)
        scanner = app.state.processes._scanner
        scanner.own_pid = child  # as `ProcessScanner(own_pid=...)`: which process the hub is
        try:
            refused = client.post(f"/v1/processes/{server.pid}/stop")
            assert is_alive(child), "stopping the process the hub runs under ended the hub"
            assert refused.status_code == 409 and "AFO" in refused.json()["detail"], refused.text
            assert is_alive(server.pid)
            assert client.post(f"/v1/processes/{child}/stop").status_code == 409 and is_alive(child)  # the hub itself
            ends = "SELECT 1 FROM events WHERE type = 'process.stopped'"
            assert app.state.db.call(lambda c: c.execute(ends).fetchall()) == []
        finally:
            scanner.own_pid = os.getpid()
        stopped = client.post(f"/v1/processes/{server.pid}/stop").json()  # a process like any other again
        assert stopped["stopped"] and child in stopped["pids"]


def test_the_processes_the_hub_runs_under_are_marked(repo, server):
    """ВО95: «Завершить» was offered on a process the hub runs under (AFO's own folder a project: the window that
    started the hub is in its list), and the hub refused it only after the person had said yes. The scan marks the
    hub's ancestors, so the window offers no button there. Real processes: the hub here is the server's child."""
    project = SimpleNamespace(id="p1", path=str(repo.resolve()))
    child = next(p["pid"] for p in ProcessScanner().scan([project])["p1"] if p["ppid"] == server.pid)
    found = {p["pid"]: p for p in ProcessScanner(own_pid=child).scan([project])["p1"]}
    assert found[server.pid]["holds_hub"] and not found[server.pid]["hub"]
    assert [pid for pid, p in found.items() if p["holds_hub"]] == [server.pid]  # its child is not, nor the hub


def test_ports_that_open_and_close_go_into_the_log():
    def proc(pid, ports, hub=False):
        return {"pid": pid, "name": f"p{pid}", "args": "-x", "ports": ports, "hub": hub}

    before = {"a": [proc(1, [8000]), proc(9, [8765], hub=True)]}
    after = {"a": [proc(1, [8000, 8001]), proc(9, [8766], hub=True)], "b": [proc(2, [3000])]}
    assert [(k, p["project_id"], p["port"]) for k, p in port_changes(before, after)] == [
        ("port.opened", "a", 8001),
        ("port.opened", "b", 3000),
    ]  # the hub's own ports are not news
    assert [(k, p["port"]) for k, p in port_changes(after, before)] == [("port.closed", 8001), ("port.closed", 3000)]

    class Scanner:
        def __init__(self):
            self.views = [{"a": [proc(1, [8000])]}, {"a": [proc(1, [8000, 9000])]}, {"a": [proc(1, [8000])]}]

        def scan(self, projects):
            return self.views.pop(0)

    class Bus:
        def __init__(self):
            self.events = []

        async def publish(self, event_type, payload=None, *, project_id=None, persist=True):
            self.events.append((event_type, payload.get("port"), persist))

    class Db:
        async def acall(self, fn):
            return []

    async def scenario():
        bus = Bus()
        monitor = ProcessMonitor(bus, Db(), interval_s=0, scanner=Scanner())
        for _ in range(3):
            await monitor.sample()
        return [e for e in bus.events if e[0] != "processes.changed"]

    # the first scan is where things stand: port 8000 was already open
    assert asyncio.run(scenario()) == [("port.opened", 9000, True), ("port.closed", 9000, True)]
