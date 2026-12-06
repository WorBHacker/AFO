"""Terminals in the hub (stage 2): consoles of the system's own - ConPTY on Windows, a pseudo-terminal on a Mac (the
macOS plan, M1.2) - with live output and logs, the API and its rights, the end of terminals with the hub, and keeping
logs within their limits (D30)."""

import asyncio
import os
import shlex
import shutil
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psutil
import pytest
from starlette.testclient import TestClient

from common.paths import data_paths
from hub.auth import create_client
from hub.db import Database, migrate
from hub.processes import stop_tree
from hub.server import create_app
from hub.settings import HubSettings
from hub.terminals import TerminalError, TerminalManager, prune_logs


class Bus:
    def __init__(self):
        self.events = []

    async def publish(self, event_type, payload=None, *, project_id=None, persist=True):
        self.events.append((event_type, payload, persist))

    def of(self, event_type):
        return [p for t, p, _ in self.events if t == event_type]

    def output(self, terminal_id):
        return "".join(p["data"] for p in self.of("terminal.output") if p["terminal_id"] == terminal_id)


async def until(condition, timeout=15.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while not condition():
        assert asyncio.get_running_loop().time() < deadline, "condition not met"
        await asyncio.sleep(0.02)


@pytest.fixture
def db():
    database = Database(data_paths().ensure().db)
    database.call(migrate)
    yield database
    database.close()


WINDOWS, MAC = sys.platform == "win32", sys.platform == "darwin"
windows_only = pytest.mark.skipif(not WINDOWS, reason="cmd, PowerShell and Windows' jobs")
mac_only = pytest.mark.skipif(not MAC, reason="a Mac's own pseudo-terminal (the macOS plan, M1.2)")
SHELL = "cmd" if WINDOWS else ""  # on a Mac the person's login shell


def exits(bus, terminal_id):
    return [e for e in bus.of("terminal.exited") if e["terminal_id"] == terminal_id]


@windows_only
def test_shells():
    from hub.pty_win import ConsoleError, find_shell, program_launch, shell_args, shell_launch, shell_line

    assert find_shell("cmd")[1].lower().endswith("cmd.exe")
    with pytest.raises(ConsoleError):
        find_shell("no-such-shell")
    assert shell_launch("cmd", "dir").shown.lower().endswith('cmd.exe /d /s /c "dir"')
    assert program_launch(["C:\\Program Files\\x.exe", "a b"]).shown == '"C:\\Program Files\\x.exe" "a b"'
    assert shell_args("powershell", None) == ["-NoLogo"]
    assert shell_args("pwsh", "Get-Date") == ["-NoLogo", "-Command", "Get-Date"]
    assert shell_line("pwsh", 'echo "a b"') == '-NoLogo -Command "echo \\"a b\\""'  # as any program reads it
    assert (shell_line("cmd", "dir"), shell_line("cmd", None)) == ('/d /s /c "dir"', "/d")  # cmd reads its own way


def test_a_command_terminal(db, tmp_path):
    async def scenario():
        bus = Bus()
        terminals = TerminalManager(bus, db, data_paths().terminals)
        await terminals.start(prune=False)
        command = "echo привет & exit 3" if WINDOWS else "echo привет; exit 3"
        info = await terminals.create(cwd=tmp_path, by="app", command=command, shell=SHELL)
        tid = info["id"]
        assert info["status"] == "running" and info["title"] == command
        await until(lambda: bus.of("terminal.exited"))
        (ended,) = bus.of("terminal.exited")
        assert ended["exit_code"] == 3 and ended["stopped"] is False
        assert "привет" in bus.output(tid)
        assert [persist for t, _, persist in bus.events if t != "terminal.output"] == [True, True]  # in the log
        row = await terminals.get(tid)
        assert row["status"] == "exited" and row["exit_code"] == 3 and row["log_bytes"] > 0
        assert "привет" in terminals.log_path(tid).read_text(encoding="utf-8")
        assert "привет" in (await terminals.output(tid))["data"]  # from the log now
        await terminals.stop()

    asyncio.run(scenario())


@windows_only
def test_cmd_gets_a_commands_quotes_as_they_were_written(db, tmp_path):
    """ВО42: a command for cmd was quoted as for any program (`subprocess.list2cmdline`: `\\"` for a quote), and cmd
    does not read that - `echo "a b"` printed `\\"a b\\"`, and a program named by a path with a space in quotes did
    not start. cmd's own way: `/s /c "…"`, the text between as it was written."""
    script = tmp_path / "my dir" / "hi.cmd"
    script.parent.mkdir()
    script.write_text("@echo ran-%~1-%~2\n", encoding="utf-8")

    async def scenario():
        bus = Bus()
        terminals = TerminalManager(bus, db, data_paths().terminals)
        await terminals.start(prune=False)
        try:
            said = {}
            for name, command in (("echo", 'echo "a b"'), ("path", f'"{script}" "x y" z'),
                                  ("both", f'"{script}" 1 2 & echo "c d"')):  # fmt: skip
                tid = (await terminals.create(cwd=tmp_path, by="app", command=command, shell="cmd"))["id"]
                await until(lambda tid=tid: [e for e in bus.of("terminal.exited") if e["terminal_id"] == tid])
                said[name] = bus.output(tid)
            assert '"a b"' in said["echo"] and "\\" not in said["echo"], said["echo"]
            assert "ran-x y-z" in said["path"], said["path"]
            assert "ran-1-2" in said["both"] and '"c d"' in said["both"], said["both"]
            row = (await terminals.list())[0]
            assert row["command"].endswith(f'/d /s /c ""{script}" 1 2 & echo "c d""')  # as cmd was given it
        finally:
            await terminals.stop()

    asyncio.run(scenario())


def test_an_interactive_terminal(db, tmp_path):
    async def scenario():
        bus = Bus()
        terminals = TerminalManager(bus, db, data_paths().terminals)
        await terminals.start(prune=False)
        tid = (await terminals.create(cwd=tmp_path, by="app", shell=SHELL, cols=100, rows=30))["id"]
        await terminals.write(tid, "echo marker-42\r\n")
        await until(lambda: bus.output(tid).count("marker-42") >= 2)  # the command typed, and what it printed
        tail = await terminals.output(tid)
        assert tail["running"] and "marker-42" in tail["data"]
        offsets = bus.of("terminal.output")
        assert tail["end"] == offsets[-1]["offset"] + len(offsets[-1]["data"])  # events and tail agree
        await terminals.resize(tid, 90, 25)
        assert (await terminals.get(tid))["cols"] == 90
        await terminals.kill(tid)
        await until(lambda: bus.of("terminal.exited"))
        assert bus.of("terminal.exited")[0]["stopped"] is True
        with pytest.raises(TerminalError, match="not running"):
            await terminals.write(tid, "x")
        await terminals.remove(tid)
        assert not terminals.log_path(tid).exists()
        with pytest.raises(TerminalError, match="no such terminal"):
            await terminals.get(tid)
        await terminals.stop()

    asyncio.run(scenario())


def running(pid):
    try:  # not «exists, then asked»: it may end between the two (GitHub's Mac, M1.7)
        return psutil.Process(pid).is_running()
    except psutil.NoSuchProcess:
        return False


APART = """import os, sys, time
with open(sys.argv[1], "w") as said:
    said.write(str(os.getpid()))
time.sleep(120)
"""


APART_SHELL = "powershell" if WINDOWS else ""  # what reads `apart`'s line: on a Mac the person's login shell
ENTER = "\r\n" if WINDOWS else "\r"


def apart(tmp_path, name):
    """A line that starts a program apart from the terminal, and the file its pid lands in: on Windows `Start-Process`
    - with a window of its own, hidden: not a child the console holds; on a Mac `nohup … &` - the one way that
    outlives the shell (M1.3в: `&`, `& disown`, `( … &)` end with it), nobody's child then."""
    script, said = tmp_path / "apart.py", tmp_path / f"{name}.pid"
    script.write_text(APART, encoding="utf-8")
    if WINDOWS:
        return f"Start-Process -WindowStyle Hidden -FilePath '{sys.executable}' -ArgumentList '{script}','{said}'", said
    program = shlex.join([sys.executable, str(script), str(said)])
    return f"nohup {program} >/dev/null 2>&1 &", said


async def pid_in(said, timeout=30.0):
    await until(lambda: said.exists() and said.read_text().strip().isdigit(), timeout)
    return int(said.read_text())


async def gone(pid, timeout=10.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while running(pid) and asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(0.05)
    return not running(pid)


def test_a_program_started_apart_ends_with_its_terminal(db, tmp_path):
    """ВО39 (the user's word 2026-12-02, question 4: «Завершать»): a command that starts a program apart from itself
    (`Start-Process`) - the terminal ended «код 0», and the program outlived the terminal's stop, its removal and the
    hub: `stop_tree` walks the children, and that one is nobody's child. A terminal is a Windows job now - on a Mac
    its session (M1.3в: `nohup … &`): what was started in it goes while its command has ended (a server a model starts
    so), and ends when the terminal is stopped or removed, and with the hub."""

    async def scenario():
        bus = Bus()
        terminals = TerminalManager(bus, db, data_paths().terminals)
        await terminals.start(prune=False)
        pids = []
        try:
            command, said = apart(tmp_path, "one")  # the command ends, what it started goes on
            one = await terminals.create(cwd=tmp_path, by="model", command=command, shell=APART_SHELL)
            await until(lambda: [e for e in bus.of("terminal.exited") if e["terminal_id"] == one["id"]], 30.0)
            pids.append(await pid_in(said))
            await asyncio.sleep(0.5)
            assert running(pids[0]), "a program started apart ended with its command"
            await terminals.remove(one["id"])
            assert await gone(pids[0]), "a program started apart outlived its terminal's removal"

            command, said = apart(tmp_path, "two")  # typed into a shell that is then stopped
            two = (await terminals.create(cwd=tmp_path, by="app", shell=APART_SHELL))["id"]
            await terminals.write(two, command + ENTER)
            pids.append(await pid_in(said))
            await terminals.kill(two)
            assert await gone(pids[1]), "a program started apart outlived its terminal's stop"

            command, said = apart(tmp_path, "three")  # and the hub stops: one ended, one going
            three = await terminals.create(cwd=tmp_path, by="model", command=command, shell=APART_SHELL)
            await until(lambda: [e for e in bus.of("terminal.exited") if e["terminal_id"] == three["id"]], 30.0)
            pids.append(await pid_in(said))
            command, said = apart(tmp_path, "four")
            four = (await terminals.create(cwd=tmp_path, by="app", shell=APART_SHELL))["id"]
            await terminals.write(four, command + ENTER)
            pids.append(await pid_in(said))
            await terminals.stop()
            assert [await gone(pid) for pid in pids[2:]] == [True, True], "a program started apart outlived the hub"
        finally:
            for pid in pids:
                stop_tree(pid, 1.0)
            await terminals.stop()

    asyncio.run(scenario())


def test_no_terminal_outlives_the_hub_stopping(db, tmp_path):
    """The hub stops while a model's command starts its terminal, or asks for one after (2026-11-11). stop() ended
    the terminals it knew: one starting meanwhile became live after it, one asked for later started as ever - and
    their programs outlived the hub, with nobody to end them. Now the one starting ends with the rest, and none
    starts once the hub stops."""
    long = "ping -n 30 127.0.0.1 > nul" if WINDOWS else "sleep 30"

    async def scenario():
        terminals = TerminalManager(Bus(), db, data_paths().terminals)
        await terminals.start(prune=False)
        starting = asyncio.create_task(terminals.create(cwd=tmp_path, by="model", command=long, shell=SHELL))
        await asyncio.sleep(0)  # it has begun: its program is being started
        await terminals.stop()
        started = await starting  # it became live before the stop took hold
        assert (await terminals.get(started["id"]))["status"] == "exited"  # and ended with the rest
        assert not running(started["pid"])
        with pytest.raises(TerminalError, match="the hub is stopping"):
            await terminals.create(cwd=tmp_path, by="model", command=long, shell=SHELL)
        assert len(await terminals.list()) == 1

    try:
        asyncio.run(scenario())
    finally:  # what got away from the hub, ended here
        for row in db.call(lambda conn: conn.execute("SELECT pid FROM terminals").fetchall()):
            if running(row["pid"]):
                stop_tree(row["pid"], 2.0)


def test_a_flood_of_output_wakes_the_hub_rarely(db, tmp_path, monkeypatch):
    """ConPTY hands output over a line or two at a time: each piece flushed the log and woke the event loop - 55 000
    times for 200 000 lines, most of the hub's CPU (D46, step 13.7). Pieces read back to back go on as one. (The
    small leftovers, Т1: judged by that rule - a wake at a pause in the output or at GATHER_CHARS - not by a number:
    how often the system pauses the output depends on how busy the computer is, 517 wakes against 400 under load.)"""
    import threading

    from hub import terminals as term

    lines = 20_000
    (tmp_path / "chatty.py").write_text(f"for i in range({lines}):\n    print('строка', i)\n", encoding="utf-8")
    woken = []
    queue = TerminalManager._queue_output
    monkeypatch.setattr(TerminalManager, "_queue_output",
                        lambda self, *args: (woken.append(1), queue(self, *args)))  # fmt: skip
    read, guard = term.consoles.Console.read, threading.Lock()
    seen = {"pieces": 0, "pauses": 0, "chars": 0, "had": False}

    def watched(self):
        data = read(self)
        with guard:
            if data:
                seen["pieces"] += 1
                seen["chars"] += len(data)
            elif seen["had"]:
                seen["pauses"] += 1  # an empty read right after data: the output paused
            seen["had"] = bool(data)
        return data

    monkeypatch.setattr(term.consoles.Console, "read", watched)

    async def scenario():
        bus = Bus()
        terminals = TerminalManager(bus, db, data_paths().terminals)
        await terminals.start(prune=False)
        command = f"& '{sys.executable}' chatty.py" if WINDOWS else f"{shlex.quote(sys.executable)} chatty.py"
        shell = "powershell" if WINDOWS else ""
        tid = (await terminals.create(cwd=tmp_path, by="app", command=command, shell=shell))["id"]
        await until(lambda: bus.of("terminal.exited"), timeout=60)
        assert f"строка {lines - 1}" in bus.output(tid)
        assert f"строка {lines - 1}" in terminals.log_path(tid).read_text(encoding="utf-8")
        await terminals.stop()

    asyncio.run(scenario())
    # a wake only where the output paused or GATHER_CHARS gathered (and the last piece at the end): never one a piece
    assert len(woken) <= seen["pauses"] + seen["chars"] // term.GATHER_CHARS + 2, (len(woken), seen)
    assert len(woken) < seen["pieces"] or seen["pieces"] == seen["pauses"], (len(woken), seen)


def hub_app():
    settings = HubSettings(
        paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0, process_interval_s=0
    )
    return create_app(settings)


def test_terminals_api_and_the_end_with_the_hub(repo):
    app = hub_app()
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        pid = client.post("/v1/projects", json={"path": str(repo)}).json()["id"]
        cline = app.state.db.call(lambda c: create_client(c, "cline"))
        other = {"Authorization": f"Bearer {cline}"}
        assert client.post("/v1/terminals", json={"project_id": pid}, headers=other).status_code == 403
        assert client.post("/v1/terminals", json={"project_id": pid, "path": "../x"}).status_code == 400
        assert client.post("/v1/terminals", json={"project_id": "nope"}).status_code == 404

        started = client.post("/v1/terminals", json={"project_id": pid, "path": "src", "shell": SHELL})
        assert started.status_code == 201
        terminal = started.json()
        assert terminal["cwd"].endswith("src") and terminal["created_by"] == "app"
        tid = terminal["id"]
        assert (
            client.post(f"/v1/terminals/{tid}/input", json={"data": "echo from-api\r\n"}, headers=other).status_code
            == 403
        )
        assert client.post(f"/v1/terminals/{tid}/input", json={"data": "echo from-api\r\n"}).status_code == 204
        # a terminal's output may hold anything typed in it: over REST it is the window's (D46); MCP gives it filtered
        assert client.get(f"/v1/terminals/{tid}/output", headers=other).status_code == 403
        for _ in range(300):
            if client.get(f"/v1/terminals/{tid}/output").json()["data"].count("from-api") >= 2:
                break
            client.portal.call(asyncio.sleep, 0.05)
        else:
            pytest.fail("no output")
        whole = client.get(f"/v1/terminals/{tid}/output").json()
        assert whole["start"] + len(whole["data"]) == whole["end"]
        # a window that missed events reads from where it stopped (D46): the same characters, from that offset on
        since = whole["end"] - 5
        part = client.get(f"/v1/terminals/{tid}/output", params={"since": since}).json()
        assert part["start"] == since and part["data"][:5] == whole["data"][-5:]
        later = client.get(f"/v1/terminals/{tid}/output", params={"since": whole["end"] + 10**6}).json()
        assert later["start"] != whole["end"] + 10**6  # not there: the last output, and `start` says from where
        listed = client.get("/v1/terminals", params={"project_id": pid}).json()["terminals"]
        assert [t["id"] for t in listed] == [tid] and listed[0]["status"] == "running"
        assert client.delete(f"/v1/terminals/{tid}").status_code == 409  # still running
        shell_pid = terminal["pid"]
    # the hub stopped: its terminal ended with it
    assert not psutil.pid_exists(shell_pid) or not psutil.Process(shell_pid).is_running()
    app.state.db = Database(data_paths().db)
    row = app.state.db.call(lambda c: c.execute("SELECT status FROM terminals WHERE id = ?", (tid,)).fetchone())
    assert row["status"] == "exited"
    # one that was running when a hub died is 'lost' after the next start
    app.state.db.call(lambda c: c.execute("UPDATE terminals SET status = 'running' WHERE id = ?", (tid,)))
    app.state.db.close()
    app = hub_app()
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        assert client.get(f"/v1/terminals/{tid}").json()["status"] == "lost"
        assert client.delete(f"/v1/terminals/{tid}").status_code == 204
        assert client.get(f"/v1/terminals/{tid}").status_code == 404


def test_a_project_removed_takes_its_terminals_with_it(repo, tmp_path):
    """ВО37 (the user's word 2026-12-02, question 3: «Закрывать»): a project taken out of AFO left its terminals
    running with no project (`ON DELETE SET NULL`) - a server went on holding its port, and the window, which shows
    terminals by project, had no tab to stop it with; the folder added again is another project. Removing a project
    ends its terminals - what runs in them, and what its ended ones left going - and no other project's."""
    other = tmp_path / "other"
    other.mkdir()
    app = hub_app()
    left = []
    try:
        with TestClient(app, base_url="http://127.0.0.1:8765") as client:
            client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(
                encoding="utf-8")  # fmt: skip
            pid = client.post("/v1/projects", json={"path": str(repo)}).json()["id"]
            beside = client.post("/v1/projects", json={"path": str(other)}).json()["id"]
            shell = client.post("/v1/terminals", json={"project_id": pid, "shell": SHELL}).json()
            kept = client.post("/v1/terminals", json={"project_id": beside, "shell": SHELL}).json()
            command, said = apart(tmp_path, "left")  # a command that has ended and left a program going
            ended = client.post("/v1/terminals", json={"project_id": pid, "command": command,
                                                       "shell": APART_SHELL}).json()  # fmt: skip
            for _ in range(600):
                if client.get(f"/v1/terminals/{ended['id']}").json()["status"] == "exited" and said.exists():
                    break
                client.portal.call(asyncio.sleep, 0.05)
            left.append(int(said.read_text()))
            assert running(shell["pid"]) and running(left[0])

            assert client.delete(f"/v1/projects/{pid}").status_code == 204
            assert not running(shell["pid"]), "the removed project's terminal goes on"
            assert client.portal.call(gone, left[0]), "what the removed project's ended terminal left goes on"
            row = client.get(f"/v1/terminals/{shell['id']}").json()
            assert (row["status"], row["project_id"]) == ("exited", None)
            assert running(kept["pid"]) and client.get(f"/v1/terminals/{kept['id']}").json()["status"] == "running"
            events = app.state.db.call(lambda c: [(r["type"], r["project_id"]) for r in c.execute(
                "SELECT type, project_id FROM events WHERE type = 'terminal.exited'").fetchall()])  # fmt: skip
            assert ("terminal.exited", pid) in events  # said while the project was still there
    finally:
        for each in left:
            stop_tree(each, 1.0)


@mac_only
def test_mac_shells():
    """The person's login shell, as their account names it, given a command as one argument (`-c`) - no quoting of
    its own - or run interactive; a program is run directly, its row saying it as a shell would read it."""
    import pwd

    from hub.pty_mac import ConsoleError, find_shell, program_launch, shell_launch

    kind, path = find_shell()
    assert path == pwd.getpwuid(os.getuid()).pw_shell and kind == Path(path).name
    sh = shutil.which("sh")
    assert shell_launch("sh", "echo 'a b'").argv == (sh, "-l", "-c", "echo 'a b'")
    assert shell_launch("sh", None).argv == (sh, "-l", "-i")
    assert program_launch(["/bin/echo", "a b"]).shown == "/bin/echo 'a b'"
    with pytest.raises(ConsoleError):
        find_shell("no-such-shell")
    with pytest.raises(ConsoleError):
        program_launch(["no-such-program-of-afo"])


@mac_only
def test_every_mac_terminal_runs_its_command(tmp_path):
    """M1.7: the helper's child and the helper both put the child in its own group (setpgid) - a Mac refuses the
    second of the two now and then (EPERM, though the group is already the child's): the child ended with Python's
    traceback, its command never ran, and the terminal ended with code 1 - a goal's check took it for a failure of
    the command, now and then another one (GitHub's Mac). A thousand starts side by side: each runs its command."""
    import concurrent.futures
    import time

    from hub.pty_mac import ConsoleError, shell_launch, spawn

    def start(_n):
        console = spawn(shell_launch("sh", "exit 3"), tmp_path, None, 80, 24)
        said, deadline = "", time.monotonic() + 30
        try:
            while time.monotonic() < deadline:
                try:
                    said += console.read()
                except ConsoleError:
                    break
                if not console.alive():
                    said += console.read()
                    break
                time.sleep(0.005)
            return console.exit_code(), said
        finally:
            console.close()

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        ended = list(pool.map(start, range(1000)))
    failed = [(code, said[-300:]) for code, said in ended if code != 3 or said]
    assert not failed, (len(failed), failed[:2])


@mac_only
def test_a_mac_terminal_is_a_real_pty(db, tmp_path):
    """Rule 3's real console, on a Mac (M1.2): a program run directly in a pseudo-terminal of the system; the login
    shell given a command, with the terminal type the window's emulator speaks; a letter split between two reads
    arrives whole; Ctrl+C reaches the program in front - the terminal is its controlling one - and its end is 128 + the
    signal's number, as a shell says it."""

    async def scenario():
        bus = Bus()
        terminals = TerminalManager(bus, db, data_paths().terminals)
        await terminals.start(prune=False)
        try:
            tid = (await terminals.create(cwd=tmp_path, by="app", argv=["/bin/echo", "test"]))["id"]
            await until(lambda: exits(bus, tid))
            assert "test" in bus.output(tid) and exits(bus, tid)[0]["exit_code"] == 0
            split = "echo $TERM; printf '\\320'; sleep 0.3; printf '\\277\\n'; exit 5"  # «п» in two pieces
            tid = (await terminals.create(cwd=tmp_path, by="app", command=split))["id"]
            await until(lambda: exits(bus, tid))
            said = bus.output(tid)
            assert "xterm-256color" in said and "п" in said and "\ufffd" not in said, said
            assert exits(bus, tid)[0]["exit_code"] == 5
            tid = (await terminals.create(cwd=tmp_path, by="app", command="echo $((6*7))x; sleep 30"))["id"]
            await until(lambda: "42x" in bus.output(tid))
            await asyncio.sleep(0.3)
            await terminals.write(tid, "\x03")
            await until(lambda: exits(bus, tid))
            assert exits(bus, tid)[0]["exit_code"] == 130 and exits(bus, tid)[0]["stopped"] is False
        finally:
            await terminals.stop()

    asyncio.run(scenario())


@mac_only
def test_a_mac_shell_has_job_control_and_the_terminals_size(db, tmp_path):
    """The login shell run interactive: Ctrl+C ends what runs in front and the shell goes on; the size the window
    gives is the one its programs see; `exit` ends the terminal with the shell's code."""

    async def scenario():
        bus = Bus()
        terminals = TerminalManager(bus, db, data_paths().terminals)
        await terminals.start(prune=False)
        try:
            tid = (await terminals.create(cwd=tmp_path, by="app", cols=100, rows=30))["id"]
            await terminals.write(tid, "echo $((6*7))x; sleep 30\r")
            await until(lambda: "42x" in bus.output(tid))
            await asyncio.sleep(0.3)
            await terminals.write(tid, "\x03")
            await terminals.write(tid, "echo after-$?\r")
            await until(lambda: "after-130" in bus.output(tid))
            await terminals.resize(tid, 90, 25)
            await terminals.write(tid, "stty size\r")
            await until(lambda: "25 90" in bus.output(tid))
            await terminals.write(tid, "exit 4\r")
            await until(lambda: exits(bus, tid))
            assert exits(bus, tid)[0]["exit_code"] == 4 and exits(bus, tid)[0]["stopped"] is False
        finally:
            await terminals.stop()

    asyncio.run(scenario())


@mac_only
def test_a_mac_terminal_stops_at_once_and_keeps_its_code(db, tmp_path):
    """M1.3в: an interactive shell does not hear SIGTERM - stopping a terminal waited 2 s for SIGKILL, and psutil,
    waiting, collected the shell's end itself (it takes kqueue's «no such process» for an end): the code was lost. Its
    session is told to end (HUP, TERM, CONT), as a closed window of Terminal.app tells it; the console collects the end.
    A job in the background ends with it."""

    async def scenario():
        bus = Bus()
        terminals = TerminalManager(bus, db, data_paths().terminals)
        await terminals.start(prune=False)
        loop = asyncio.get_running_loop()
        try:
            shell = await terminals.create(cwd=tmp_path, by="app")
            tid = shell["id"]

            def sleeping(seconds):
                return [p.pid for p in psutil.Process(shell["pid"]).children() if p.cmdline() == ["sleep", seconds]]

            await terminals.write(tid, "sleep 300 &\r")
            await until(lambda: sleeping("300"))
            background = sleeping("300")[0]
            await terminals.write(tid, "sleep 301\r")  # and one in front
            await until(lambda: sleeping("301"))
            await asyncio.sleep(0.5)
            began = loop.time()
            await terminals.kill(tid)
            await until(lambda: exits(bus, tid), 10.0)
            took = loop.time() - began
            ended = exits(bus, tid)[0]
            assert took < 1.0 and ended["stopped"] is True and ended["exit_code"] is not None, (took, ended)
            assert await gone(background, 2.0), "the job in the background outlived its terminal's stop"
        finally:
            await terminals.stop()

    asyncio.run(scenario())


def test_logs_are_kept_within_limits(db, tmp_path):
    now = datetime(2026, 10, 27, tzinfo=UTC)

    def add(terminal_id, status, days_ago, size):
        at = (now - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        db.call(
            lambda c: c.execute(
                "INSERT INTO terminals (id, command, cwd, cols, rows, status, created_by, created_at, ended_at)"
                " VALUES (?, 'cmd', 'C:\\', 80, 24, ?, 'app', ?, ?)",
                (terminal_id, status, at, at if status != "running" else None),
            )
        )
        (tmp_path / f"{terminal_id}.log").write_bytes(b"x" * size)

    add("old", "exited", 100, 10)
    add("lost", "lost", 50, 400)
    add("mid", "exited", 20, 400)
    add("new", "exited", 1, 400)
    add("live", "running", 200, 400)  # running: never pruned, however old
    removed = prune_logs(db, tmp_path, keep_days=90, max_total_bytes=1000, now=now)
    assert removed == 3  # too old, then the oldest until the rest fits
    assert sorted(p.stem for p in tmp_path.glob("*.log")) == ["live", "new"]
    deleted = db.call(lambda c: [r["id"] for r in c.execute("SELECT id FROM terminals WHERE log_deleted = 1")])
    assert sorted(deleted) == ["lost", "mid", "old"]
    assert prune_logs(db, tmp_path, keep_days=90, max_total_bytes=1000, now=now) == 0
