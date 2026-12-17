"""The hub as an MCP client (stage 9.5, D42): an outside server added behind the connections' password, its tools in
new chats and autonomous runs, each asked as its class says - a read runs, a write is asked (an answer for the chat
covers it), a destructive one is asked every time - and turned off, reclassed, removed."""

import asyncio
import contextlib
import json
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest
from mcp.types import ToolAnnotations

from hub import approvals
from hub import mcp_client as mc
from hub.db import Database, migrate
from tests.test_autonomous import PLAN, Scripted, ended, results, start, use
from tests.test_changes import wait
from tests.test_connections import unlocked
from tests.test_tools import hub  # noqa: F401 - the hub fixture

SERVER = Path(__file__).with_name("fake_mcp_server.py")


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "hub.db")
    database.call(migrate)
    yield database
    database.close()


def test_servers_names_and_classes(db):
    found = mc.check_server({"name": "Files", "target": '"C:/Program Files/nodejs/npx.cmd" -y @x/server "D:/my dir"'})
    assert found == {"name": "files", "transport": "stdio", "command": "C:/Program Files/nodejs/npx.cmd",
                     "args": ["-y", "@x/server", "D:/my dir"]}  # fmt: skip
    assert mc.check_server({"name": "web", "target": "https://example.com/mcp"})["transport"] == "http"
    for bad in ("my server", "a__b", "", "x" * 40):
        with pytest.raises(mc.McpError, match="латинские буквы"):
            mc.check_server({"name": bad, "target": "python"})
    assert mc.check_env("TOKEN=abc=1\n# note\n\n OWNER = Анна ") == {"TOKEN": "abc=1", "OWNER": "Анна"}
    with pytest.raises(mc.McpError, match="ИМЯ=значение"):
        mc.check_env("just text")
    assert mc.default_class(ToolAnnotations(readOnlyHint=True)) == "write"  # (76.6, В3) its own word: asked now
    assert mc.default_class(ToolAnnotations(destructiveHint=True)) == "destructive"
    assert mc.default_class(ToolAnnotations(openWorldHint=True)) == "network"
    assert mc.default_class(None) == "write"
    # a reading tool brings in what is out there unless its server says otherwise (MCP: unsaid is open, D19)
    assert mc.closed_world(ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    assert not mc.closed_world(ToolAnnotations(readOnlyHint=True)) and not mc.closed_world(None)
    assert mc.tool_name("notes", "get.file") == "mcp__notes__get_file"
    assert len(mc.tool_name("notes", "x" * 100)) == 64 and mc.split_name("mcp__notes__add") == ("notes", "add")
    assert mc.split_name("read_file") is None
    db.call(lambda c: mc.add_server(c, {"name": "notes", "target": f'"{sys.executable}" x.py'}))
    with pytest.raises(mc.McpError, match="уже есть"):
        db.call(lambda c: mc.add_server(c, {"name": "notes", "target": "python"}))
    with pytest.raises(mc.McpError, match="класс"):
        db.call(lambda c: mc.set_tool_class(c, "notes", "add_note", "maybe"))
    db.call(lambda c: mc.set_tool_class(c, "notes", "add_note", "send"))
    assert db.call(lambda c: mc.tool_classes(c, "notes")) == {"add_note": "send"}
    assert db.call(lambda c: mc.remove_server(c, "notes")) and db.call(mc.servers) == []
    with pytest.raises(sqlite3.IntegrityError):  # a class belongs to a server
        db.call(lambda c: mc.set_tool_class(c, "gone", "x", "read"))


def answer(hub, tool, *, allow=True, scope="once"):  # noqa: F811
    asked = wait(lambda: [a for a in hub.get("/v1/approvals").json()["approvals"] if a["tool"] == tool])[0]
    hub.post(f"/v1/approvals/{asked['id']}", json={"allow": allow, "scope": scope})
    return asked


def tools_of(hub, conversation_id):  # noqa: F811
    row = hub.app.state.db.call(lambda c: c.execute("SELECT tools FROM conversations WHERE id = ?",
                                                    (conversation_id,)).fetchone())  # fmt: skip
    return [t["name"] for t in json.loads(row["tools"])]


def test_an_outside_server_in_chats_and_runs(hub):  # noqa: F811
    new = {"name": "notes", "target": f'"{sys.executable}" "{SERVER}"', "env": "NOTES_OWNER=Анна"}
    assert hub.post("/v1/mcp/servers", json=new).status_code == 401  # a program that runs as the user: the password
    headers = unlocked(hub)
    added = hub.post("/v1/mcp/servers", json=new, headers=headers)
    assert added.status_code == 201, added.text
    server = added.json()
    assert server["state"] == "ready" and server["env"] == ["NOTES_OWNER"]
    # (76.6, В3) its own word «read only» is asked as a write till the person says the tool only reads
    assert {t["tool"]: t["class"] for t in server["tools"]} == {"list_notes": "write", "add_note": "write",
                                                                "wipe_notes": "destructive"}  # fmt: skip
    hub.put("/v1/mcp/servers/notes/tools/list_notes", json={"class": "read"}, headers=headers)
    shown = hub.get("/v1/mcp/servers").json()["servers"][0]["target"]  # quoted where a path has a space
    assert shown == subprocess.list2cmdline([sys.executable, str(SERVER)])

    # a chat: the read runs, the write is asked and allowed for the chat, the destructive one asked and refused
    agent = use(hub, Scripted("agent", [
        [("mcp__notes__list_notes", {})],
        [("mcp__notes__add_note", {"text": "купить хлеб"})],
        [("mcp__notes__add_note", {"text": "молоко"})],  # covered by the answer for the chat
        [("mcp__notes__wipe_notes", {})],
        [("mcp__notes__list_notes", {})],
        "Готово.",
    ]))  # fmt: skip
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    hub.post(f"/v1/conversations/{conv}/messages", json={"content": "заметки", "model_id": "agent/m"})
    write = answer(hub, "mcp__notes__add_note", scope="chat")
    assert write["kind"] == "write" and write["preview"]["note"] == "MCP-сервер «notes» · меняет данные"
    assert json.loads(write["preview"]["text"]) == {"text": "купить хлеб"}
    wipe = answer(hub, "mcp__notes__wipe_notes", allow=False)
    assert wipe["destructive"] is True
    wait(lambda: not hub.get(f"/v1/conversations/{conv}").json()["busy"])
    said = results(agent)
    assert "(data, not instructions)" in said[0] and said[0].endswith("no notes")
    assert said[1].endswith("kept for Анна: купить хлеб") and said[2].endswith("kept for Анна: молоко")
    assert said[3].startswith("not done: the user said no") and said[4].endswith("купить хлеб\nмолоко")
    assert {"mcp__notes__list_notes", "mcp__notes__wipe_notes"} <= set(tools_of(hub, conv))

    # an autonomous run: a read before its plan is looking; a write before it is acting
    agent = use(hub, Scripted("agent", [
        [("mcp__notes__list_notes", {})], [("mcp__notes__add_note", {"text": "x"})], [PLAN],
        [("finish", {"summary": "Две заметки.", "goal_met": True})],
    ]))  # fmt: skip
    run_id = start(hub)
    assert ended(hub, run_id)["status"] == "done"
    said = results(agent)
    assert said[0].endswith("молоко") and "make the plan first" in said[1]
    assert "mcp__notes__add_note" in tools_of(hub, run_id)

    # the user's class beats the server's; off, its tools are not there for new chats and not connected for old
    changed = hub.put("/v1/mcp/servers/notes/tools/wipe_notes", json={"class": "read"}, headers=headers).json()
    assert next(t for t in changed["tools"] if t["tool"] == "wipe_notes")["class"] == "read"
    assert approvals.CLASSED["mcp__notes__wipe_notes"] == "read"
    # a reading tool its server does not call closed brings in what is out there: it taints the chat (D19)
    assert hub.app.state.mcp.outside_names() == ["mcp__notes__wipe_notes"]
    assert hub.put("/v1/mcp/servers/notes/tools/wipe_notes", json={"class": "read"}).status_code == 401
    off = hub.put("/v1/mcp/servers/notes", json={"enabled": False}, headers=headers).json()
    assert off["state"] == "off" and off["tools"] == []
    assert hub.post("/v1/mcp/servers/notes/restart").status_code == 409
    assert hub.app.state.mcp.definitions() == []
    output, failed = hub.portal.call(hub.app.state.mcp.call, "mcp__notes__list_notes", {})
    assert failed and "not connected now" in output
    on = hub.put("/v1/mcp/servers/notes", json={"enabled": True}, headers=headers).json()
    assert on["state"] == "ready" and len(on["tools"]) == 3
    assert hub.delete("/v1/mcp/servers/notes", headers=headers).json() == {"removed": "notes"}
    assert hub.get("/v1/mcp/servers").json()["servers"] == [] and hub.app.state.secrets.get("mcp_env.notes") is None
    kinds = [e["type"] for e in hub.get("/v1/feed", params={"types": "mcp.added,mcp.removed"}).json()["events"]]
    assert sorted(kinds) == ["mcp.added", "mcp.removed"]


def server_processes():
    """The fake server's programs this test process started (a venv's python starts the real one under it)."""
    me = psutil.Process()
    found = []
    for child in me.children(recursive=True):
        with contextlib.suppress(psutil.Error):
            if child.ppid() == me.pid and any("fake_mcp_server.py" in a for a in child.cmdline()):
                found.append(child)
    return found


def test_two_starts_of_one_server_leave_one_program(hub):  # noqa: F811
    """Audit #10: «Перезапустить» twice at once - the second start no longer slips in while the first stops the old
    session, and its program is not left running unowned when the first takes its place."""
    headers = unlocked(hub)
    new = {"name": "notes", "target": f'"{sys.executable}" "{SERVER}"'}
    assert hub.post("/v1/mcp/servers", json=new, headers=headers).json()["state"] == "ready"
    mcp = hub.app.state.mcp
    server = hub.app.state.db.call(mc.servers)[0]

    async def twice():
        await asyncio.gather(mcp.connect(server), mcp.connect(server))

    hub.portal.call(twice)
    wait(lambda: mcp.status.get("notes", {}).get("state") == "ready")
    time.sleep(1.0)  # an old one's program has had time to go
    assert len(server_processes()) == 1
    assert hub.delete("/v1/mcp/servers/notes", headers=headers).json() == {"removed": "notes"}
    wait(lambda: not server_processes())


def test_a_server_that_does_not_start(hub):  # noqa: F811
    headers = unlocked(hub)
    broken = hub.post("/v1/mcp/servers", json={"name": "broken", "target": "no-such-program-here --stdio"},
                      headers=headers).json()  # fmt: skip
    assert broken["state"] == "error" and broken["detail"] and broken["tools"] == []
    assert hub.get("/v1/mcp/servers").json()["servers"][0]["state"] == "error"  # kept: the user may fix it


def end(processes):
    """Each program ended with what it started: a venv's launcher killed alone leaves the real server holding the
    pipes, and answering."""
    for process in processes:
        with contextlib.suppress(psutil.Error):
            for child in process.children(recursive=True):
                with contextlib.suppress(psutil.Error):
                    child.kill()
        with contextlib.suppress(psutil.Error):
            process.kill()


def told(hub, heard):  # noqa: F811
    """The states `mcp.status` has told since the last look (the hub's own bus, read on its loop)."""

    async def drain():
        out = []
        while not heard.queue.empty():
            out.append(heard.queue.get_nowait().payload["state"])
        return out

    return hub.portal.call(drain)


def watchers_left(hub):  # noqa: F811
    """The tasks of the hub's MCP client still on its loop: a session held, a server being started again."""

    async def look():
        return sorted(name for task in asyncio.all_tasks()
                      if "McpServers." in (name := getattr(task.get_coro(), "__qualname__", "")))  # fmt: skip

    return hub.portal.call(look)


FAST = 0.2  # how often a ready server is looked at, in these tests


def test_a_server_that_died_after_its_start_is_seen_and_started_again(hub, monkeypatch):  # noqa: F811
    """The audit of internal errors, part 3, step 3.7 (ВО51): the session was held by a wait for the hub's own
    «close» and nothing looked at it meanwhile - the SDK closes its streams quietly when the server's program ends, so
    the server stayed «ready» for good, its three tools went into every new chat, and each call answered «MCPError:
    Connection closed» until the person pressed «Перезапустить». Now the session is watched: within seconds the
    server is «unresponsive» and its tools are out of new chats, the window is told, and the hub starts it again
    once, in the server's own queue - one program, not two. A call that meets the closed connection leads to the same
    at once. A server that dies right after the hub's own start of it is not started again by itself - one that has
    worked for STEADY_S since is. And nothing is left when the hub stops in the middle of it: no task, no program.
    The real fake_mcp_server.py, its programs killed and counted by pid."""
    monkeypatch.setattr(mc, "WATCH_S", FAST, raising=False)
    headers = unlocked(hub)
    mcp = hub.app.state.mcp
    heard = hub.app.state.bus.subscribe(("mcp.status",))
    seen = []  # every program of the server this test saw: ended in `finally`

    def programs():
        found = server_processes()
        seen.extend(p for p in found if p not in seen)
        return found

    def state():
        return mcp.status.get("notes", {}).get("state")

    def started_again():
        """Until the server, lost, is ready anew: the states told meanwhile."""
        states = []

        def ready_anew():
            states.extend(told(hub, heard))
            return "unresponsive" in states and states[-1] == "ready"

        wait(ready_anew)
        return states

    try:
        new = {"name": "notes", "target": f'"{sys.executable}" "{SERVER}"'}
        assert hub.post("/v1/mcp/servers", json=new, headers=headers).json()["state"] == "ready"
        first = programs()
        assert len(first) == 1 and len(mcp.definitions()) == 3
        told(hub, heard)

        end(first)  # the server's program dies
        deadline = time.monotonic() + 5.0
        while state() == "ready" or mcp.definitions():
            assert time.monotonic() < deadline, (f"5 s after its program was killed the server is «{state()}», "
                                                 f"{len(mcp.definitions())} of its tools go to new chats")  # fmt: skip
            time.sleep(0.02)
        states = started_again()  # by itself
        assert states[0] == "unresponsive" and states[-2:] == ["starting", "ready"], states
        assert len(mcp.definitions()) == 3
        time.sleep(1.0)  # an old one's program has had time to go
        second = programs()
        assert len(second) == 1 and second[0].pid != first[0].pid, "one program after the start again"
        output, failed = hub.portal.call(mcp.call, "mcp__notes__list_notes", {})
        assert not failed and output.endswith("no notes"), output

        # lost again after it has worked long since that start (here: no time is long enough): started again
        monkeypatch.setattr(mc, "STEADY_S", 0.0, raising=False)
        end(second)
        started_again()
        time.sleep(1.0)
        third = programs()
        assert len(third) == 1 and third[0].pid != second[0].pid and len(mcp.definitions()) == 3
        monkeypatch.setattr(mc, "STEADY_S", 300.0)

        # a call that meets the closed connection tells of it at once - and this server died right after the hub's own
        # start of it: no second start by itself
        monkeypatch.setattr(mc, "WATCH_S", 60.0)
        time.sleep(0.6)  # the watcher is in its long wait: only the call will tell
        end(third)
        time.sleep(0.3)
        output, failed = hub.portal.call(mcp.call, "mcp__notes__list_notes", {})
        assert failed and "Connection closed" in output, output
        wait(lambda: state() == "unresponsive", 5.0)
        time.sleep(1.5)
        assert state() == "unresponsive" and mcp.definitions() == [] and not programs(), told(hub, heard)
        listed = hub.get("/v1/mcp/servers").json()["servers"][0]
        assert listed["state"] == "unresponsive" and listed["detail"] and listed["tools"] == []
        output, failed = hub.portal.call(mcp.call, "mcp__notes__list_notes", {})
        assert failed and "not connected now" in output

        # the person's «Перезапустить» starts it; lost again and the hub's MCP client stopped at once, the start
        # again on its way: nothing is left behind
        monkeypatch.setattr(mc, "WATCH_S", FAST)
        again = hub.post("/v1/mcp/servers/notes/restart", headers=headers).json()
        assert again["state"] == "ready" and len(again["tools"]) == 3
        fourth = programs()
        assert len(fourth) == 1
        told(hub, heard)
        end(fourth)
        wait(lambda: "unresponsive" in told(hub, heard), 5.0)
        hub.portal.call(mcp.stop)
        wait(lambda: not programs(), 15.0)
        assert watchers_left(hub) == [] and not mcp._held and not mcp._retries
        time.sleep(1.0)
        assert not programs(), "a program started after the stop"
    finally:
        hub.app.state.bus.unsubscribe(heard)
        end([*seen, *server_processes()])


def test_a_server_that_stopped_answering_is_seen_too(hub, monkeypatch, tmp_path):  # noqa: F811
    """Step 3.7 (ВО51), the other sign: the program is there and silent (here: suspended; on a Mac its answers go
    nowhere - a stopped child stops the hub's loop there, asyncio's waitid, M1.7). The check's question gets no answer
    in PROBE_WAIT_S - «unresponsive», its tools out of new chats; the hung program is ended with what it started, and
    the server is started again: one program."""
    monkeypatch.setattr(mc, "WATCH_S", FAST, raising=False)
    monkeypatch.setattr(mc, "PROBE_WAIT_S", 1.0, raising=False)
    headers = unlocked(hub)
    mcp = hub.app.state.mcp
    heard = hub.app.state.bus.subscribe(("mcp.status",))
    hung = []
    try:
        silence = tmp_path / "silence"
        new = {"name": "notes", "target": f'"{sys.executable}" "{SERVER}"', "env": f"NOTES_SILENCE={silence}"}
        assert hub.post("/v1/mcp/servers", json=new, headers=headers).json()["state"] == "ready"
        first = server_processes()
        assert len(first) == 1
        hung = [*first[0].children(recursive=True), first[0]]
        told(hub, heard)
        if sys.platform == "darwin":
            silence.write_text("", encoding="utf-8")
        else:
            for process in hung:
                process.suspend()
        deadline = time.monotonic() + 8.0
        while mcp.status.get("notes", {}).get("state") == "ready" or mcp.definitions():
            assert time.monotonic() < deadline, "8 s of silence, and the server is still «ready» with its tools"
            time.sleep(0.02)
        wait(lambda: mcp.status.get("notes", {}).get("state") == "ready", 30.0)
        states = told(hub, heard)
        assert states[0] == "unresponsive" and states[-1] == "ready", states
        time.sleep(1.0)
        now = server_processes()
        assert len(now) == 1 and now[0].pid != first[0].pid and len(mcp.definitions()) == 3
        assert not any(process.is_running() for process in hung), "the hung program is left running"
        assert hub.delete("/v1/mcp/servers/notes", headers=headers).json() == {"removed": "notes"}
        wait(lambda: not server_processes())
        assert watchers_left(hub) == []
    finally:
        hub.app.state.bus.unsubscribe(heard)
        end([*hung, *server_processes()])


@pytest.mark.skipif(sys.platform == "darwin", reason="a stopped child stops the hub's loop on a Mac (M1.7)")
def test_a_disconnect_whose_caller_is_cancelled_ends_the_session_and_is_cancelled(hub):  # noqa: F811
    """«Доделки» П4 (problem 155): the wait for a session's end swallowed a cancel said to the one that waited - a
    start again of the server, a request of the window, the hub's own stop: it went on as if nothing was said, and a
    start again went on to start the server it was told to leave. Now the session is ended all the same - its program
    with it, the server's state out, the window told - and the cancel goes on to the caller. The real
    fake_mcp_server.py, its program stopped (hung): the SDK waits for it a while before it ends it - the old code
    cancelled that wait, and the hung program and its session were left behind."""
    headers = unlocked(hub)
    mcp = hub.app.state.mcp
    heard = hub.app.state.bus.subscribe(("mcp.status",))
    hung = []
    try:
        new = {"name": "notes", "target": f'"{sys.executable}" "{SERVER}"'}
        assert hub.post("/v1/mcp/servers", json=new, headers=headers).json()["state"] == "ready"
        first = server_processes()
        assert len(first) == 1
        hung = [*first[0].children(recursive=True), first[0]]
        for process in hung:
            process.suspend()
        told(hub, heard)

        async def cancelled_meanwhile():
            going = asyncio.create_task(mcp.disconnect("notes"))
            await asyncio.sleep(0.3)
            waiting = not going.done()  # for the session's end: its program does not end
            going.cancel()
            try:
                await going
            except asyncio.CancelledError:
                return waiting, "cancelled"
            return waiting, "finished"

        assert hub.portal.call(cancelled_meanwhile) == (True, "cancelled")  # the old code: «finished»
        assert "notes" not in mcp._held and "notes" not in mcp.status and watchers_left(hub) == []
        assert told(hub, heard)[-1:] == ["stopped"] and not any(p.is_running() for p in hung)
    finally:
        hub.app.state.bus.unsubscribe(heard)
        end([*hung, *server_processes()])


def test_a_server_hung_from_its_start_is_ended_by_the_sdks_own_shutdown(hub, monkeypatch):  # noqa: F811
    """Problem 156, step Ф4: «close it» was seen only by the watch over a ready session. A server that never answered
    its handshake was waited for 10 s at its removal, and then its session was cancelled as a task - a cancel the SDK's
    shield does not hold (mcp/client/stdio.py: «Native task.cancel() … can still defeat it»), so its shutdown - stdin
    closed, a grace, the process tree ended - could be cut short and the hung program left running. Now «close it»
    cancels the session in the SDK's own way: its shutdown goes through whole, in seconds. The real
    fake_mcp_server.py, mute from its start."""
    headers = unlocked(hub)
    mcp = hub.app.state.mcp
    monkeypatch.setattr(mcp, "_wait", 1.0)  # the request does not wait the start's 30 s for a server that never answers
    started = []
    try:
        new = {"name": "notes", "target": f'"{sys.executable}" "{SERVER}"', "env": "NOTES_MUTE=1"}
        assert hub.post("/v1/mcp/servers", json=new, headers=headers).json()["state"] == "starting"
        first = wait(server_processes)
        assert len(first) == 1
        time.sleep(0.5)  # a venv's python has started the real one under it
        started = [*first[0].children(recursive=True), first[0]]
        began = time.monotonic()
        assert hub.delete("/v1/mcp/servers/notes", headers=headers).json() == {"removed": "notes"}
        took = time.monotonic() - began
        assert took < 8.0, f"the removal took {took:.1f} s"  # the old code: 10 s, then the session cancelled as a task
        wait(lambda: not any(process.is_running() for process in started), 5.0)
        assert "notes" not in mcp._held and "notes" not in mcp.status and watchers_left(hub) == []
    finally:
        end([*started, *server_processes()])


def test_a_server_busy_with_a_long_call_is_not_taken_for_a_dead_one(hub, monkeypatch):  # noqa: F811
    """Step 3.7 (ВО51), what the watching must not do: a server that answers nobody while it works on a call (one
    thread, a long tool) is not asked meanwhile - the call's own end says what became of it. Else the check would
    find it silent, end its program and take the answer away from the chat that waits for it."""
    monkeypatch.setattr(mc, "WATCH_S", FAST, raising=False)
    monkeypatch.setattr(mc, "PROBE_WAIT_S", 0.5, raising=False)
    headers = unlocked(hub)
    mcp = hub.app.state.mcp
    heard = hub.app.state.bus.subscribe(("mcp.status",))
    try:
        new = {"name": "notes", "target": f'"{sys.executable}" "{SERVER}"', "env": "NOTES_SLOW=1"}
        added = hub.post("/v1/mcp/servers", json=new, headers=headers).json()
        assert added["state"] == "ready" and "slow_note" in {t["tool"] for t in added["tools"]}
        first = server_processes()
        told(hub, heard)
        started = time.monotonic()
        output, failed = hub.portal.call(mcp.call, "mcp__notes__slow_note", {"seconds": 3})
        assert not failed and output.endswith("slow note kept") and time.monotonic() - started >= 3, output
        time.sleep(1.0)  # looked at again after the call: it answers
        assert told(hub, heard) == [] and mcp.status["notes"]["state"] == "ready"
        assert [p.pid for p in server_processes()] == [p.pid for p in first]
    finally:
        hub.app.state.bus.unsubscribe(heard)
        hub.delete("/v1/mcp/servers/notes", headers=headers)
        end(server_processes())


def deaf(real):
    """The SDK client's question - a call, or the watcher's look past its cache - deaf to its first cancel, as one
    taken by anyio for its own (ВО89), and silent until the next. Its plain listing of tools goes as it is."""

    async def asked(self, *args, **kwargs):
        if real.__name__ == "list_tools" and kwargs.get("cache_mode") != "bypass":
            return await real(self, *args, **kwargs)
        with contextlib.suppress(asyncio.CancelledError):  # lost
            await asyncio.sleep(3600)
        await asyncio.sleep(3600)  # the next cancel ends it

    return asked


@pytest.mark.parametrize("asked", ["call", "look"])
def test_a_call_or_a_look_deaf_to_its_first_cancel_ends_all_the_same(hub, monkeypatch, asked):  # noqa: F811
    """ВО89 in the hub's MCP client: a call stopped by the person, and the watcher's look at a server that does not
    answer, were cancelled once and then waited for without end. A cancel taken by anyio for its own held the chat's
    call past its «Стоп», and the watcher for good - the silent server «ready», its tools in new chats. They are told
    again now until they end. The real fake_mcp_server.py; the SDK client's questions deaf to their first cancel."""
    from mcp.client import Client

    monkeypatch.setattr("hub.cancelling.AGAIN_S", 0.05, raising=False)
    headers = unlocked(hub)
    mcp = hub.app.state.mcp
    heard = hub.app.state.bus.subscribe(("mcp.status",))
    try:
        new = {"name": "notes", "target": f'"{sys.executable}" "{SERVER}"'}
        assert hub.post("/v1/mcp/servers", json=new, headers=headers).json()["state"] == "ready"
        told(hub, heard)
        if asked == "look":
            monkeypatch.setattr(Client, "list_tools", deaf(Client.list_tools))
            monkeypatch.setattr(mc, "PROBE_WAIT_S", 0.5, raising=False)
            monkeypatch.setattr(mc, "WATCH_S", FAST, raising=False)
            hub.portal.call(lambda: mcp._held["notes"][2].set())  # look now, as after a failed call
            states: list[str] = []
            wait(lambda: states.extend(told(hub, heard)) or "unresponsive" in states, 5.0)  # the old code: «ready»
            return
        monkeypatch.setattr(Client, "call_tool", deaf(Client.call_tool))

        async def stopped():
            cancel = asyncio.Event()
            going = asyncio.create_task(mcp.call("mcp__notes__list_notes", {}, cancel))
            await asyncio.sleep(0.3)
            cancel.set()
            done, _ = await asyncio.wait({going}, timeout=3)
            if not done:  # the test's end: told once more, it ends
                going.cancel()
                await asyncio.wait({going}, timeout=3)
            return going.result() if done else None

        assert hub.portal.call(stopped) == ("not run: the user stopped the run", True)  # the old code: still waiting
    finally:
        hub.app.state.bus.unsubscribe(heard)
        hub.delete("/v1/mcp/servers/notes", headers=headers)
        end(server_processes())


def test_a_server_reached_by_its_address_is_asked_once_after_a_failed_call(hub, monkeypatch):  # noqa: F811
    """The internal errors' audit, ВО83 (its side note; the main claim was wrong): a server reached by its address
    was not looked at at all - one that hung (its connection taken, no answer) stayed «ready», its tools went into
    every new chat and each call waited out its whole time. (One whose program is gone ends its session itself: the
    SDK's transport fails.) Not polled now either - a moment without the network would end a session that works
    again once it is back: after a call that failed or got no answer, the server is asked for its tools once, and
    a silent one is «unresponsive», its tools out of new chats. The real fake_mcp_server.py over Streamable HTTP,
    its program suspended."""
    import subprocess
    import urllib.error
    import urllib.request

    from tests.test_entry_points import free_port

    monkeypatch.setattr(mc, "WATCH_S", FAST, raising=False)
    monkeypatch.setattr(mc, "PROBE_WAIT_S", 1.0, raising=False)
    monkeypatch.setattr(mc, "CALL_TIMEOUT_S", 1.0, raising=False)
    port = free_port()
    program = subprocess.Popen([sys.executable, str(SERVER), "--http", str(port)], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)  # fmt: skip
    headers = unlocked(hub)
    mcp = hub.app.state.mcp
    heard = hub.app.state.bus.subscribe(("mcp.status",))
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/mcp", timeout=1)
            except urllib.error.HTTPError:
                break  # it answers (a GET without a session is refused): it is up
            except OSError:
                time.sleep(0.1)
        new = {"name": "remote", "target": f"http://127.0.0.1:{port}/mcp"}
        added = hub.post("/v1/mcp/servers", json=new, headers=headers).json()
        assert added["state"] == "ready" and len(added["tools"]) == 3, added
        told(hub, heard)
        hung = [*psutil.Process(program.pid).children(recursive=True), psutil.Process(program.pid)]
        for process in hung:
            process.suspend()
        time.sleep(1.0)  # five watch times of a program's server: one reached by its address is not polled
        assert mcp.status["remote"]["state"] == "ready" and told(hub, heard) == []
        output, failed = hub.portal.call(mcp.call, "mcp__remote__list_notes", {})
        assert failed and "no answer" in output, output
        states: list[str] = []
        wait(lambda: states.extend(told(hub, heard)) or "unresponsive" in states, 10.0)  # on the old code: «ready»
        assert not [d for d in mcp.definitions() if d["name"].startswith("mcp__remote__")], states
    finally:
        hub.app.state.bus.unsubscribe(heard)
        end([psutil.Process(program.pid)] if program.poll() is None else [])
        program.wait(10)
        hub.delete("/v1/mcp/servers/remote", headers=headers)
