"""Stages 11, 17 and 18 together (2026-11-06, the user's word «проводи общий тест»): what each does when it meets the
others - a goal in «Песочница» with a part applied meanwhile and a dead end after it; a goal's stages with the loop
guard and with two models; a rollback card over the editor's unsaved edits; Claude Code's goal with its edit allowed
in part; the symbol index of a sandbox and of its project.

One passed at first, six showed one part breaking another: each became a step of stage 19 (D53), and each passes
since its step."""

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import socket
import sqlite3
import struct
import subprocess
import sys
import threading
import time
from contextlib import closing, contextmanager, suppress
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import anthropic
import httpx
import psutil
import pytest
from PySide6.QtCore import Qt

from app.events import TOPICS, EventThread
from common.paths import PROJECT_ROOT, data_paths
from hub import claude_code, completion, engines, goals, gpu_card, gpu_prefs, tuning
from hub import llama_config as lc
from hub import model_install as mi
from hub.api_reference import event_types
from hub.auth import create_client
from hub.chat import Limits
from hub.claude_code import ClaudeCodeProvider
from hub.events import matches
from hub.gateway import GatewayError
from hub.gateway.base import Model, StreamEvent
from hub.gateway.openai_compat import OpenAICompatProvider
from hub.projects import get_project
from hub.settings import LLAMA_SWAP_URL_ENV, PORT_ENV
from hub.singleton import InstanceLock
from tests import fake_claude
from tests import test_anthropic as an
from tests import test_changes as ch
from tests import test_claude_code as cc
from tests import test_commands as tc
from tests import test_entry_points as ep
from tests.test_agents import delegate, ended, profile, register, run_of
from tests.test_attachments import b64, drawn
from tests.test_autonomous import PLAN, Scripted, use
from tests.test_changes import edit, wait
from tests.test_fetched import REPORT, left
from tests.test_fetched import cloud as link_cloud  # noqa: F401 - the small cloud, as a fixture of this name
from tests.test_gateway import BrokeOff, Stalled, broke_off, stalled  # noqa: F401 - the stalled, broke_off fixtures
from tests.test_goals import DEAD_END, DONE, WRITE, Cloudy, Gated, chat_with_project, set_goal, settled
from tests.test_llama_config import FakeLlamaSwap
from tests.test_model_install import CLIP, DISTILLED, DRAW, FILM, MACHINE, FakeHub, fake_hub, tiny_gguf, wait_for  # noqa: F401 - the fake_hub fixture
from tests.test_model_install import hub as installs  # noqa: F401 - the installer's hub, as a fixture of this name
from tests.test_tools import ToolProvider, hub  # noqa: F401 - the hub fixture
from tests.test_tuning import setup, spec_server  # noqa: F401 - the tuning's fixtures
from tests.test_ui import by_link, click, item_named, item_saying, qapp, wait_until  # noqa: F401 - the qapp fixture
from tests.test_web import fetch_call, site  # noqa: F401 - the site fixture

A_TXT = tc.shell("if (Test-Path a.txt) { exit 0 } else { exit 1 }", "test -f a.txt")  # the terminal's shell (M1.7)
GRAPHICS = pytest.mark.skipif(
    sys.platform != "win32",
    reason="Windows' «Графика» and registry; a Mac has no such switch - test_a_mac_has_no_card_to_give_models",
)


def written(path, content):
    return [("write_file", {"project": "proj", "path": path, "content": content})]


def test_a_dead_end_after_a_part_was_applied_does_not_take_it_back(hub, repo):  # noqa: F811
    """17.1 × 11.6: the user pauses a goal in «Песочница», applies one of the files the model made, resumes; a dead
    end later goes back to the goal's start - the file the user took must not come back as a change that deletes it."""
    two = [*written("a.txt", "нужное\n"), *written("b.txt", "черновик\n")]
    worker = use(hub, Gated("agent", [two, "Сделал a.txt и b.txt.", *DEAD_END, WRITE, "Готово."]))
    worker.gate.clear()
    pid, conv = chat_with_project(hub, repo, worker, mode="sandbox")
    set_goal(hub, conv)
    wait(worker.waiting.is_set)
    assert hub.post(f"/v1/conversations/{conv}/goal/pause").status_code < 300
    worker.gate.set()
    settled(hub, conv, "paused")
    applied = hub.post(f"/v1/conversations/{conv}/sandbox/{pid}/apply", json={"files": ["a.txt"]})
    assert applied.status_code == 200 and applied.json()["applied"] == ["a.txt"]
    assert (repo / "a.txt").read_text(encoding="utf-8") == "нужное\n"
    assert hub.post(f"/v1/conversations/{conv}/goal/resume", json={}).status_code < 300
    done = settled(hub, conv, "achieved", "blocked")
    assert [c["route"] for c in done["checks"]] == ["continue", "investigate", "investigated", "rolled_back",
                                                    "achieved"]  # fmt: skip
    files = hub.get(f"/v1/conversations/{conv}/sandbox").json()["projects"][0]["files"]
    shown = {f["path"]: f["status"] for f in files}
    assert "a.txt" not in shown, f"after the rollback the sandbox offers to undo what the user applied: {shown}"


def test_a_goal_goes_on_with_what_the_user_applied(hub, repo):  # noqa: F811
    """17.1 × 11: the user pauses a goal in «Песочница» and applies all it made - the sandbox is taken away; resumed,
    the goal works in a new one. What the user took is the project's now: the goal must not lose it."""
    worker = use(hub, Gated("agent", [written("a.txt", "a\n"), "Сделал a.txt.", WRITE, "Готово."]))
    worker.gate.clear()
    pid, conv = chat_with_project(hub, repo, worker, mode="sandbox")
    set_goal(hub, conv, criteria=[{"command": A_TXT}, {"command": DONE}])
    wait(worker.waiting.is_set)
    assert hub.post(f"/v1/conversations/{conv}/goal/pause").status_code < 300
    worker.gate.set()
    settled(hub, conv, "paused")
    assert hub.post(f"/v1/conversations/{conv}/sandbox/{pid}/apply").json()["applied"] == ["a.txt"]
    assert (repo / "a.txt").exists()
    assert hub.post(f"/v1/conversations/{conv}/goal/resume", json={}).status_code < 300
    done = settled(hub, conv, "achieved", "blocked", "budget")
    first = done["checks"][0]
    assert done["goal"]["status"] == "achieved", (
        f"{done['goal']['detail']!r}; after it: {[(c['route'], c['missing']) for c in done['checks']][:2]}"
    )
    assert first["route"] == "achieved"


def test_stages_that_go_on_are_not_going_round_in_circles(hub, repo):  # noqa: F811
    """11.5 × 11.4: a goal in three stages whose only criterion is met at the end - each turn closes a stage, the
    criterion's failure stays the same until the last one. That is progress, not a loop."""
    worker = use(hub, Gated("agent", [written("a.txt", "a\n"), "STAGE DONE: создан a.txt", written("b.txt", "b\n"),
                                      "STAGE DONE: создан b.txt", WRITE, "STAGE DONE: создан done.txt"]))  # fmt: skip
    _pid, conv = chat_with_project(hub, repo, worker)
    set_goal(hub, conv, milestones=["Создать a.txt", "Создать b.txt", "Создать done.txt"])
    done = settled(hub, conv, "achieved", "blocked")
    routes = [c["route"] for c in done["checks"]]
    # each check as it was: a stage not taken says why (an extra turn on GitHub's Mac once, M1.7)
    seen = [(c["turn"], c["route"], c["verdict"], c["detail"][:120],
             [r for r in c["results"] if r.get("kind") in ("stage", "found")]) for c in done["checks"]]  # fmt: skip
    assert routes == ["continue", "continue", "achieved"], (
        f"routes {routes}, the goal {done['goal']['detail']!r}, the checks {seen}, {len(worker.prompts)} answers"
    )


def test_the_strong_models_plan_outlives_the_first_stage(hub, repo):  # noqa: F811
    """11.7 × 11.5: the strong model writes the plan in its first turn «for the lighter model»; once the first stage
    is done its turns go to the model as one line - the plan must still reach the next turns."""
    use(hub, Gated("strong", ["ПЛАН: сначала a.txt, потом done.txt в корне проекта."]))
    worker = use(hub, Gated("agent", [written("a.txt", "a\n"), "STAGE DONE: создан a.txt", WRITE, "Готово."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    set_goal(hub, conv, criteria=[{"command": A_TXT}, {"command": DONE}], strong_model_id="strong/m",
             milestones=["Создать a.txt", "Создать done.txt"])  # fmt: skip
    done = settled(hub, conv, "achieved", "blocked")
    assert done["goal"]["milestones"][0]["status"] == "done"
    later = worker.prompts[2]  # the first request of the turn after stage 1
    assert "ПЛАН" in str(later), "the plan was folded away with stage 1"


def test_a_rollback_card_over_the_editors_unsaved_edits_says_so(hub, repo):  # noqa: F811
    """11.6 × D47 (14.2c): in the project a dead end asks to go back; a file it would remove or put back is open in
    the window's editor with unsaved edits - the card must say so, as a model's write into it does."""
    junk = written("junk.txt", "мусор\n")
    worker = use(hub, Gated("agent", [junk, *DEAD_END, WRITE, "Готово."]))
    pid, conv = chat_with_project(hub, repo, worker)
    set_goal(hub, conv)
    settled(hub, conv, "blocked")
    assert hub.put("/v1/editor/dirty", json={"files": [{"project_id": pid, "path": "junk.txt"}]}).status_code == 200
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]
    assert asked["tool"] == "goal_rollback" and "junk.txt" in asked["preview"]["text"]
    assert asked["unsaved"] is True, "the rollback would remove a file the editor holds unsaved, and the card is silent"


def test_a_sandboxs_definitions_stay_out_of_its_projects_index(hub, repo):  # noqa: F811
    """«Песочница» × the symbol index (18.3 reads it by meaning): the sandbox's copy and the project share the
    project's id - a definition only the sandbox has must not turn up in the project's own chat."""
    worker = use(hub, Gated("agent", []))
    pid, conv = chat_with_project(hub, repo, worker, mode="sandbox")
    (copy,) = hub.portal.call(hub.app.state.chat.tool_projects, conv)
    real = hub.app.state.db.call(lambda c: get_project(c, pid))
    assert copy.root != real.root
    (copy.root / "src" / "helper.py").write_text('def sandbox_only_helper():\n    """Helps in the sandbox only."""\n',
                                                encoding="utf-8")  # fmt: skip
    symbols = hub.app.state.chat.symbols
    assert symbols.find(copy, "sandbox_only_helper")["total"] == 1  # the sandbox's chat finds it
    by_name = symbols.find(real, "sandbox_only_helper")["total"]
    by_meaning = [s["name"] for s in symbols.find(real, "helps sandbox")["symbols"]]
    assert (by_name, by_meaning) == (0, []), "the project's chat finds what only the sandbox has"


def test_the_time_a_turn_waits_for_the_human_is_not_the_goals(hub, repo):  # noqa: F811
    """19.7 (20.4): a goal's turn asks a card in a chat that asks; the user answers a while later - the goal's time
    counts the model's work, not the user's absence."""
    worker = use(hub, Gated("agent", [WRITE, "Готово."]))
    _pid, conv = chat_with_project(hub, repo, worker, mode="ask")
    set_goal(hub, conv)
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]
    time.sleep(4)  # the user is away
    assert hub.post(f"/v1/approvals/{asked['id']}", json={"allow": True}).status_code == 200
    done = settled(hub, conv, "achieved", "blocked")
    assert done["goal"]["status"] == "achieved" and done["goal"]["seconds_used"] < 2.5, done["goal"]


def test_applying_while_the_goal_writes_goes_after_its_turn(hub, repo):  # noqa: F811
    """19.7 (20.4): «Применить» in the sandbox while a goal's turn runs is not refused: it waits for the turn to end
    and goes before the next one - which works on with it applied."""
    worker = use(hub, Gated("agent", [written("a.txt", "a\n"), "Сделал a.txt.", WRITE, "Готово."]))
    worker.gate.clear()
    pid, conv = chat_with_project(hub, repo, worker, mode="sandbox")
    set_goal(hub, conv, criteria=[{"command": A_TXT}, {"command": DONE}])
    wait(worker.waiting.is_set)
    said = hub.post(f"/v1/conversations/{conv}/sandbox/{pid}/apply")
    assert said.status_code == 200 and said.json()["deferred"] is True
    assert not (repo / "a.txt").exists()  # not under the running turn's feet
    worker.gate.set()
    done = settled(hub, conv, "achieved", "blocked", "budget")
    assert (repo / "a.txt").read_text(encoding="utf-8") == "a\n"  # it went when the turn ended
    assert done["goal"]["status"] == "achieved", done["goal"]["detail"]
    assert [c["route"] for c in done["checks"]] == ["continue", "achieved"]


def test_the_seconds_cards_waited_count_once():
    """19.7: the time a turn's cards waited - each from asked to answered, an open one to the turn's end, two at once
    counted once, nothing outside the turn."""
    since = datetime(2026, 11, 6, 10, 0, 0, tzinfo=UTC)
    until = since + timedelta(seconds=100)

    def at(s):
        return (since + timedelta(seconds=s)).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    assert goals.waiting([], since, until) == 0
    assert goals.waiting([(at(10), at(30))], since, until) == 20
    assert goals.waiting([(at(10), at(30)), (at(20), at(40)), (at(50), at(55))], since, until) == 35
    assert goals.waiting([(at(90), None)], since, until) == 10  # still open at the turn's end
    assert goals.waiting([(at(-50), at(5)), (at(95), at(130))], since, until) == 10  # only within the turn


# --- Claude Code (a live hub, the stand-in CLI) ---


@pytest.fixture
def live(repo, tmp_path, monkeypatch):
    log = tmp_path / "fake-claude.log"
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(log))
    server = cc.LiveHub()
    try:
        server.app.state.claude_code._find = lambda: cc.FAKE
        server.app.state.gateway.register(ClaudeCodeProvider(lambda: cc.FAKE))
        assert server.http.post("/v1/models/sync").status_code == 200
        server.repo, server.log = repo, log
        server.pid = server.http.post("/v1/projects", json={"path": str(repo)}).json()["id"]
        server.http.patch(f"/v1/projects/{server.pid}", json={"cloud_ok": True})
        yield server
    finally:
        server.close()


def test_claude_codes_goal_with_its_edit_allowed_in_part(live):
    """11.7 × 17.3: Claude Code works on a goal in a chat that asks; the user allows two of its edit's three hunks -
    the hub writes them, Claude Code hears «no» with what went, and the goal's check finds the criterion met."""
    lines = "".join("x = 1\n" if n in (1, 20, 40) else f"# {n}\n" for n in range(1, 41))
    (live.repo / "conf.py").write_text(lines, encoding="utf-8", newline="\n")
    cid = cc.chat_with_project(live)
    cc.set_goal(live, cid)
    asked = live.wait_approval()
    assert asked["tool"] == "Edit" and len(asked["preview"]["hunks"]) == 3
    assert live.http.post(f"/v1/approvals/{asked['id']}", json={"allow": True, "hunks": [0, 2]}).status_code == 200
    done = cc.goal_settled(live, cid, "achieved", "blocked", "budget")
    assert done["goal"]["status"] == "achieved", done["goal"]["detail"]
    now = (live.repo / "conf.py").read_text(encoding="utf-8").splitlines()
    assert (now[0], now[19], now[39]) == ("x = 2", "x = 1", "x = 2")


# --- the hub's events on their way to the window: a real socket, the window's own thread (2026-11-10, the user's word)


@pytest.fixture
def served():
    server = cc.LiveHub()
    try:
        yield server
    finally:
        server.close()


def say(server, kind, payload, **how):
    """An event published on the served hub's own loop, as its modules do it."""
    loop = server.server.servers[0].get_loop()
    asyncio.run_coroutine_threadsafe(server.app.state.bus.publish(kind, payload, **how), loop).result(10)


def of_kind(events, kind):
    return [e for e in events if e["type"] == kind]


@contextmanager
def window_listening(server, token):
    """The window's EventThread, connected and subscribed: what it hands over, and its connection's ups and downs."""
    events, links = [], []
    thread = EventThread(f"ws://127.0.0.1:{server.server.config.port}/v1/events", token)
    thread.event.connect(events.append, Qt.ConnectionType.DirectConnection)
    thread.connected.connect(links.append, Qt.ConnectionType.DirectConnection)
    thread.start()
    try:
        wait(lambda: links)
        say(server, "hub.listening", {})  # stored: once it has come, replayed or live, the subscription is in place
        wait(lambda: of_kind(events, "hub.listening"))
        yield events, links
    finally:
        thread.stop()
        assert thread.wait(10_000), "the window's event thread did not end"


IN_A_CIRCLE: dict = {}
IN_A_CIRCLE["self"] = IN_A_CIRCLE


def errors_about(caplog, kind):
    return [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR and kind in r.getMessage()]


class Unreadable(dict):
    """A value that breaks when it is read, with an error JSON's own checks do not raise."""

    def items(self):
        raise OverflowError("too big to read")


def nested(levels, inside):
    for _ in range(levels):
        inside = {"in": inside}
    return inside


# each one as the window gets it, stored or live: an object stays an object and a set an array; what holds itself,
# goes too deep or breaks when read is None - the window's `payload.get(...) or {}` takes that, not a text
SAID_AS = [pytest.param({1, 2}, [1, 2], id="a set"), pytest.param(object(), str, id="object()"),
             pytest.param("\ud83d", "?", id="half an emoji"),
             pytest.param(IN_A_CIRCLE, {"self": None}, id="in a circle"),
             pytest.param(nested(150, {1}), nested(99, None), id="too deep"),
             pytest.param(Unreadable(a=1), None, id="breaks when read"),
             pytest.param(10**5000, None, id="an int with no text")]  # fmt: skip


@pytest.mark.parametrize(("unsayable", "said"), SAID_AS)
def test_a_stored_event_that_cannot_be_said_goes_out_in_plain_words(served, caplog, unsayable, said):
    """Such a payload raised in the publisher, whatever it was doing. The event is what matters - `chat.done` is what
    ends an answer in the window - so it is stored and sent: the rest of its payload as it was, the odd part in plain
    words."""
    token = (data_paths().tokens / "app.token").read_text(encoding="utf-8")
    with window_listening(served, token) as (events, links):
        say(served, "chat.done", {"conversation_id": "c", "message_id": 7, "odd": unsayable})
        wait(lambda: of_kind(events, "chat.done"), timeout=5)
        assert links == [True], "one event is no reason to drop the connection"
    payload = of_kind(events, "chat.done")[0]["payload"]
    assert (payload["conversation_id"], payload["message_id"]) == ("c", 7)
    assert isinstance(payload["odd"], said) if isinstance(said, type) else payload["odd"] == said
    stored = served.app.state.db.call(
        lambda conn: conn.execute("SELECT payload FROM events WHERE type = 'chat.done'").fetchone()[0]
    )
    assert json.loads(stored) == payload, "a window that reconnects must read what the live one got"
    assert errors_about(caplog, "chat.done"), "an error in the log must say which event it was"


@pytest.mark.parametrize("persist", [True, False], ids=["stored", "live"])
def test_a_payload_that_breaks_when_read_as_a_whole_still_goes_out(served, caplog, persist):
    """Nothing of it can be read, not even which chat it is about: the event still goes - as {"unsayable": true}, and
    stored when it is a stored one - rather than being lost without a trace, and its publisher goes on."""
    token = (data_paths().tokens / "app.token").read_text(encoding="utf-8")
    with window_listening(served, token) as (events, links):
        say(served, "chat.done", Unreadable(conversation_id="c"), persist=persist)  # raises if publish does
        wait(lambda: of_kind(events, "chat.done"), timeout=5)
        assert links == [True]
    assert of_kind(events, "chat.done")[0]["payload"] == {"unsayable": True}
    if persist:
        stored = served.app.state.db.call(
            lambda conn: conn.execute("SELECT payload FROM events WHERE type = 'chat.done'").fetchone()[0]
        )
        assert json.loads(stored) == {"unsayable": True}
    assert any("too big to read" in line for line in errors_about(caplog, "chat.done")), caplog.text[:2000]


@pytest.mark.parametrize(("unsayable", "said"), SAID_AS)
def test_a_live_event_goes_out_in_plain_words_and_the_stream_goes_on(served, caplog, unsayable, said):
    """One such event took the sending task with it: the connection stayed up and answered pings, the window said
    «подключён» - and chats, agents and projects heard nothing more until a restart (the audit of 2026-11-09). Left
    out instead, it is lost for good: a live event is not stored, and an agent's frame over a window, a process list or
    a file's history would stand as they were. So it goes as a stored one does, its other fields as they were."""
    token = (data_paths().tokens / "app.token").read_text(encoding="utf-8")
    with window_listening(served, token) as (events, links):
        say(served, "chat.delta", {"conversation_id": "c", "kind": "content", "text": unsayable}, persist=False)
        say(served, "chat.delta", {"conversation_id": "c", "kind": "content", "text": "дальше"}, persist=False)
        wait(lambda: len(of_kind(events, "chat.delta")) == 2, timeout=5)
        assert links == [True], "one event is no reason to drop the connection"
    first, then = (e["payload"] for e in of_kind(events, "chat.delta"))
    assert (first["conversation_id"], first["kind"], then["text"]) == ("c", "content", "дальше")
    assert isinstance(first["text"], said) if isinstance(said, type) else first["text"] == said
    assert errors_about(caplog, "chat.delta"), "an error in the log must say which event it was"


def test_a_stream_that_breaks_tells_the_window_to_come_back_for_what_it_missed(served, caplog):
    """Not one event's fault: the hub closes with 1013 instead of going silent, and the window's thread reconnects with
    `since` and reads the stored event. The breakage is real: the table the check of who may see an event reads is
    away for a moment - only an outside client's events go through that check."""
    db = served.app.state.db
    token = db.call(lambda conn: create_client(conn, "outside", cloud=False))
    made = served.http.post("/v1/conversations", headers={"Authorization": f"Bearer {token}"}, json={"title": ""})
    assert made.status_code == 201
    with caplog.at_level(logging.INFO, logger="app.events"), window_listening(served, token) as (events, links):
        db.call(lambda conn: conn.execute("ALTER TABLE conversations RENAME TO conversations_away"))
        say(served, "chat.done", {"conversation_id": made.json()["id"], "message_id": 1})
        wait(lambda: False in links, timeout=5)
        db.call(lambda conn: conn.execute("ALTER TABLE conversations_away RENAME TO conversations"))
        wait(lambda: of_kind(events, "chat.done"))
        assert links[:2] == [True, False] and links[-1] is True
    assert len(of_kind(events, "chat.done")) == 1
    assert "1013" in caplog.text, "the window must have been told to try again"


def test_the_window_is_on_line_again_only_after_what_it_missed(served):
    """«План исправлений мелочей», step О4: back after a break, the window's thread said «на связи» as soon as it had
    asked for what it missed - before the hub replayed it. The window then took every answer still shown as going for
    one the hub lost, and «Ответ прервался» could flash for an answer whose `chat.done` was a moment behind. Now the
    link is up with the hub's `hub.subscribed`, sent after the replay: the events stored meanwhile come first."""
    db = served.app.state.db
    token = db.call(lambda conn: create_client(conn, "outside", cloud=False))
    made = served.http.post("/v1/conversations", headers={"Authorization": f"Bearer {token}"}, json={"title": ""})
    cid = made.json()["id"]
    seen = []  # the events and the link's ups and downs, in the order the window heard them
    thread = EventThread(f"ws://127.0.0.1:{served.server.config.port}/v1/events", token)
    thread.event.connect(lambda e: seen.append(e["type"]), Qt.ConnectionType.DirectConnection)
    thread.connected.connect(seen.append, Qt.ConnectionType.DirectConnection)
    thread.start()
    try:
        wait(lambda: True in seen)
        say(served, "hub.listening", {})
        wait(lambda: "hub.listening" in seen)
        db.call(lambda conn: conn.execute("ALTER TABLE conversations RENAME TO conversations_away"))
        say(served, "chat.done", {"conversation_id": cid, "message_id": 1})  # the hub breaks the stream (1013)
        wait(lambda: False in seen, timeout=5)
        db.call(lambda conn: conn.execute("ALTER TABLE conversations_away RENAME TO conversations"))
        say(served, "chat.done", {"conversation_id": cid, "message_id": 2})  # stored while the window is away
        wait(lambda: seen.count("chat.done") == 2 and seen.count(True) == 2, timeout=10)
    finally:
        thread.stop()
    assert seen[seen.index(False) :] == [False, "chat.done", "chat.done", True]  # the old code: True first


def test_a_hub_that_never_says_it_has_subscribed_the_window_is_on_line_all_the_same(monkeypatch):
    """Step О4's spare: a hub that sends no `hub.subscribed` (one older than the window) - the link is up a few seconds
    after the window asked for its events, not never. A real WebSocket server on 127.0.0.1 that only says hello."""
    from websockets.sync.server import serve

    from app import events as app_events

    monkeypatch.setattr(app_events, "SUBSCRIBED_WAIT_S", 0.5)

    def old_hub(ws):
        ws.send(json.dumps({"type": "hub.hello", "payload": {"last_event_id": 0}}))
        with suppress(Exception):
            for _message in ws:  # the subscription heard, never answered
                pass

    with serve(old_hub, "127.0.0.1", 0) as server:
        port = server.socket.getsockname()[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        links = []
        thread = EventThread(f"ws://127.0.0.1:{port}/v1/events", "t")
        thread.connected.connect(links.append, Qt.ConnectionType.DirectConnection)
        thread.start()
        try:
            wait(lambda: links, timeout=5)
        finally:
            thread.stop()
    assert links == [True]


def test_the_window_subscribes_to_every_event_the_hub_sends_for_it():
    """TOPICS is kept by hand, and what it misses never arrives, without a word: `history.changed` did not, and
    «История файла» stood still. A new event: a topic for it in app/events.py, or a place in this list, with why."""
    not_for_the_window = {
        "editor.focus",  # an outside editor's place in a file, read by GET /v1/editor
        "settings.imported",  # the window that asked for the import has the result in the answer
    }
    assert {kind for kind in event_types() if not matches(kind, tuple(TOPICS))} == not_for_the_window


# --- a background task that breaks: its error in the log, not lost (2026-11-10, the user's word)


def test_a_background_task_that_breaks_leaves_its_error_in_the_log(served, caplog):
    """A chat run's task raised past its own `except`s - from its `on_end`, where an agent's `_finish` comes in. The
    done-callback meant to surface it read `task.exception()` and so marked the error as seen: asyncio said nothing,
    and the hub's log had no line of it. Now the crash is in the log, with its traceback and the task's name."""
    served.app.state.gateway.register(Scripted("agent", ["Готово."]))
    assert served.http.post("/v1/models/sync").status_code == 200
    cid = served.http.post("/v1/conversations", json={}).json()["id"]

    async def broken(_outcome):
        raise RuntimeError("the run's end broke")

    loop = served.server.servers[0].get_loop()
    start = served.app.state.chat.start(cid, "agent/m", "Привет", limits=Limits(), on_end=broken)
    asyncio.run_coroutine_threadsafe(start, loop).result(10)

    def logged():
        found = [r for r in caplog.records if r.levelno == logging.ERROR and r.exc_info]
        return next((r for r in found if str(r.exc_info[1]) == "the run's end broke"), None)

    crash = wait(logged)
    assert "ChatService._run" in crash.getMessage()


# --- «Стоп» while the model's socket says nothing (2026-11-10, the user's word)


def test_stop_ends_an_answer_whose_stream_went_silent(served, stalled):  # noqa: F811
    """A llama-server that hung, a half-open connection to the cloud: the answer stopped midway and nothing more came.
    The provider looked at the stop only when a piece came, so «Стоп» did nothing - the chat stayed busy for ever and
    a new message was refused. Now the stop ends it: what came is kept, the window hears `chat.done`, the connection
    is let go."""
    served.app.state.gateway.register(OpenAICompatProvider("stalled", stalled.url))
    assert served.http.post("/v1/models/sync").status_code == 200
    cid = served.http.post("/v1/conversations", json={}).json()["id"]
    token = (data_paths().tokens / "app.token").read_text(encoding="utf-8")
    with window_listening(served, token) as (events, _links):
        body = {"content": "go", "model_id": "stalled/coder"}
        assert served.http.post(f"/v1/conversations/{cid}/messages", json=body).status_code == 202
        wait(lambda: of_kind(events, "chat.delta"))
        assert served.http.post(f"/v1/conversations/{cid}/cancel").json()["cancelled"] is True
        done = wait(lambda: of_kind(events, "chat.done"), timeout=10)
    assert done[-1]["payload"]["cancelled"] is True
    assert stalled.closed.wait(5), "the hub kept the silent connection open"
    saved = served.wait_idle(cid, timeout=5)["messages"][-1]
    assert [b["text"] for b in saved["content"] if b["type"] == "text"] == [Stalled.PIECE]


def test_an_answer_the_server_stopped_midway_is_said_to_be_broken_off(served, broke_off):  # noqa: F811
    """Portion 8, step 3 (found at step 6 of portion 6; DirectorIssues, problem 46): a launch setting changed while
    the model answers - llama-swap stops the model to read its config again and closes the stream cleanly midway
    (seen on the stand's real llama-swap). The hub saved the first word as a whole answer, nothing said. Now the
    stream with neither [DONE] nor a finish_reason ends «broken_off»: the piece kept, the window writes «ответ
    оборван» under it - live and when the chat is opened again; a whole answer says nothing of it."""
    from app import presenter

    served.app.state.gateway.register(OpenAICompatProvider("cut", broke_off.url))
    assert served.http.post("/v1/models/sync").status_code == 200
    cid = served.http.post("/v1/conversations", json={}).json()["id"]
    token = (data_paths().tokens / "app.token").read_text(encoding="utf-8")
    with window_listening(served, token) as (events, _links):
        body = {"content": "Привет", "model_id": "cut/coder"}
        assert served.http.post(f"/v1/conversations/{cid}/messages", json=body).status_code == 202
        done = wait(lambda: of_kind(events, "chat.done"), timeout=10)[-1]["payload"]
    assert done["stop_reason"] == "broken_off" and not done["cancelled"]
    assert "ответ оборван" in presenter.answer_meta({**done["usage"], "stop_reason": done["stop_reason"]})
    saved = served.wait_idle(cid, timeout=5)["messages"][-1]
    assert [b["text"] for b in saved["content"] if b["type"] == "text"] == [BrokeOff.PIECE]
    assert "ответ оборван" in presenter.answer_meta(saved["usage"])  # the chat opened again

    broke_off.whole = True  # the same piece, ended properly
    body = {"content": "Ещё", "model_id": "cut/coder"}
    assert served.http.post(f"/v1/conversations/{cid}/messages", json=body).status_code == 202
    whole = served.wait_idle(cid, timeout=10)["messages"][-1]
    assert whole["usage"]["stop_reason"] == "stop" and "оборван" not in presenter.answer_meta(whole["usage"])


def test_a_connection_that_broke_midway_keeps_what_was_written(served, broke_off):  # noqa: F811
    """The «Чаты» audit, Ч13: the connection to the model's server broke in the middle of an answer - a network that
    dropped, a server that fell. Only a stream closed cleanly was «оборван»; a broken one was the provider's error:
    what the model had written was lost, the chat showed an error under a question with no answer. Now what came is
    kept as a broken-off answer, and «Продолжить» writes it on. A connection that broke before the first word is the
    provider's failure as before (the spare model may answer)."""
    from app import presenter

    served.app.state.gateway.register(OpenAICompatProvider("cut", broke_off.url))
    assert served.http.post("/v1/models/sync").status_code == 200
    cid = served.http.post("/v1/conversations", json={}).json()["id"]
    broke_off.torn = True
    token = (data_paths().tokens / "app.token").read_text(encoding="utf-8")
    with window_listening(served, token) as (events, _links):
        body = {"content": "Скажи привет", "model_id": "cut/coder"}
        assert served.http.post(f"/v1/conversations/{cid}/messages", json=body).status_code == 202
        wait(lambda: of_kind(events, "chat.done") or of_kind(events, "chat.error"), timeout=10)
        assert not of_kind(events, "chat.error"), of_kind(events, "chat.error")[-1]["payload"]["detail"]
        done = of_kind(events, "chat.done")[-1]["payload"]
    assert done["stop_reason"] == "broken_off" and not done["cancelled"]
    saved = served.wait_idle(cid, timeout=5)["messages"][-1]
    assert [b["text"] for b in saved["content"] if b["type"] == "text"] == [BrokeOff.PIECE]
    assert "ответ оборван" in presenter.answer_meta(saved["usage"])

    broke_off.torn, broke_off.whole, broke_off.piece = False, True, "вет!"
    assert served.http.post(f"/v1/conversations/{cid}/continue", json={}).status_code == 202
    messages = served.wait_idle(cid, timeout=10)["messages"]
    assert "".join(b["text"] for m in messages[1:] for b in m["content"] if b["type"] == "text") == "Привет!"

    broke_off.torn, broke_off.piece = True, ""  # it broke before a word came
    other = served.http.post("/v1/conversations", json={}).json()["id"]
    with window_listening(served, token) as (events, _links):
        body = {"content": "Ещё", "model_id": "cut/coder"}
        assert served.http.post(f"/v1/conversations/{other}/messages", json=body).status_code == 202
        wait(lambda: of_kind(events, "chat.done") or of_kind(events, "chat.error"), timeout=10)
        assert of_kind(events, "chat.error") and not of_kind(events, "chat.done")


@pytest.mark.parametrize("way", ["error_after", "stall"])
def test_an_answer_cut_by_the_services_error_or_its_silence_keeps_what_was_written(served, broke_off, way,  # noqa: F811
                                                                                  monkeypatch):  # fmt: skip
    """The «Чаты» audit, C1 (decided as Ч13): the service's error in the middle of the stream (OpenRouter writes it
    there), a line that is not JSON, or a socket silent past the read timeout - after the model had begun to write.
    Only a broken connection kept what came; these were the provider's error: what the model had written was lost,
    the chat showed an error under a question with no answer. Now what came is kept as a broken-off answer with the
    service's words in its usage row, and «Продолжить» writes it on; the spare model answers only before a word."""
    from app import presenter

    monkeypatch.setattr(OpenAICompatProvider, "READ_TIMEOUT_S", 0.5)
    served.app.state.gateway.register(OpenAICompatProvider("cut", broke_off.url))
    assert served.http.post("/v1/models/sync").status_code == 200
    cid = served.http.post("/v1/conversations", json={}).json()["id"]
    setattr(broke_off, way, True)
    token = (data_paths().tokens / "app.token").read_text(encoding="utf-8")
    with window_listening(served, token) as (events, _links):
        body = {"content": "Скажи привет", "model_id": "cut/coder"}
        assert served.http.post(f"/v1/conversations/{cid}/messages", json=body).status_code == 202
        wait(lambda: of_kind(events, "chat.done") or of_kind(events, "chat.error"), timeout=10)
        assert not of_kind(events, "chat.error"), of_kind(events, "chat.error")[-1]["payload"]["detail"]
        done = of_kind(events, "chat.done")[-1]["payload"]
    assert done["stop_reason"] == "broken_off" and not done["cancelled"]
    saved = served.wait_idle(cid, timeout=5)["messages"][-1]
    assert [b["text"] for b in saved["content"] if b["type"] == "text"] == [BrokeOff.PIECE]
    assert "ответ оборван" in presenter.answer_meta(saved["usage"])
    said = BrokeOff.FAILED if way == "error_after" else "nothing came for 0.5 s"
    assert said in saved["usage"]["provider_error"]
    # (Ч56 of the audit of 2026-12-14) the caption said «модель остановилась» where the service had failed: its own
    # words now, or the usual plain ones - as the answer ends and when the chat is opened again
    assert said in done["provider_error"]
    for usage in (saved["usage"], {**done["usage"], **{k: done[k] for k in ("stop_reason", "provider_error")}}):
        caption = presenter.answer_meta(usage)
        assert "ответ оборван: " in caption and "модель остановилась" not in caption, caption
    if way == "stall":
        assert broke_off.released.wait(5), "the silent connection was kept"

    setattr(broke_off, way, False)
    broke_off.whole, broke_off.piece = True, "вет!"
    assert served.http.post(f"/v1/conversations/{cid}/continue", json={}).status_code == 202
    messages = served.wait_idle(cid, timeout=10)["messages"]
    assert "".join(b["text"] for m in messages[1:] for b in m["content"] if b["type"] == "text") == "Привет!"


@pytest.mark.parametrize("server", ["local", "cloud", "no_prefill"])
def test_a_broken_off_answer_goes_on_in_the_same_answer(served, broke_off, server):  # noqa: F811
    """Portion 9, step 6 (DirectorIssues, recommendation Э2): an answer the server broke off could only be followed by
    a new message, and the model might start over. Now «Продолжить» (POST .../continue) has its model write it on: a
    local model's server goes on from the answer's end (the request ends with it), a cloud one - and a server that
    refuses that - is asked in words. What it writes is a message of its own (D14), going on from the broken one: the
    window shows one answer, whole, no «оборван»; the model's next request has it as one assistant turn."""
    from app.ui import rows
    from hub.chat import GO_ON_NOTE

    broke_off.no_prefill = server == "no_prefill"
    locality = "cloud" if server == "cloud" else "local"
    served.app.state.gateway.register(OpenAICompatProvider("cut", broke_off.url, locality=locality))
    assert served.http.post("/v1/models/sync").status_code == 200
    cid = served.http.post("/v1/conversations", json={}).json()["id"]
    body = {"content": "Скажи привет", "model_id": "cut/coder"}
    assert served.http.post(f"/v1/conversations/{cid}/messages", json=body).status_code == 202
    served.wait_idle(cid, timeout=10)
    broke_off.whole, broke_off.piece = True, "вет!"
    went = served.http.post(f"/v1/conversations/{cid}/continue", json={})
    assert went.status_code == 202, went.text
    messages = served.wait_idle(cid, timeout=10)["messages"]
    asked = broke_off.bodies[-1]["messages"]
    if server == "local":  # the server goes on from the answer's end
        assert (asked[-1]["role"], asked[-1]["content"]) == ("assistant", BrokeOff.PIECE)
        assert asked[-2]["role"] == "user"
    else:
        assert (asked[-1]["role"], asked[-1]["content"]) == ("user", GO_ON_NOTE)
        assert (asked[-2]["role"], asked[-2]["content"]) == ("assistant", BrokeOff.PIECE)
    if server == "no_prefill":  # refused once with the answer at its end
        assert broke_off.bodies[-2]["messages"][-1]["role"] == "assistant"
    answers = [r for r in rows.rows_for(messages, {}) if r["role"] == "assistant"]
    assert [r["markdown"] for r in answers] == ["Привет!"]
    assert not answers[0]["broken"] and "оборван" not in answers[0]["footer"]
    nothing = served.http.post(f"/v1/conversations/{cid}/continue", json={})
    assert nothing.status_code == 409 and "Продолжать нечего" in nothing.json()["detail"]

    body = {"content": "Ещё", "model_id": "cut/coder"}
    assert served.http.post(f"/v1/conversations/{cid}/messages", json=body).status_code == 202
    served.wait_idle(cid, timeout=10)
    turns = [(m["role"], m["content"]) for m in broke_off.bodies[-1]["messages"] if m["role"] != "system"]
    assert turns == [("user", "Скажи привет"), ("assistant", "Привет!"), ("user", "Ещё")]


def test_a_message_after_one_that_got_no_answer_goes_as_one_turn(served, broke_off):  # noqa: F811
    """The «Чаты» audit, Ч4: a request failed - the person's message is already stored, no answer follows it - and the
    next request carried two user turns in a row. The Anthropic and Gemini adapters join such turns; the chat API's
    did not, and a model whose template wants the turns to alternate refuses every later message of the chat. The
    same after «Стоп» before the first word, and after a local model's call cut off with no text before it (the hub's
    own note follows an answer that is not sent). Now such turns go as one, their pictures kept."""
    from hub.gateway.openai_compat import wire_messages

    served.app.state.gateway.register(OpenAICompatProvider("cut", broke_off.url))
    assert served.http.post("/v1/models/sync").status_code == 200
    cid = served.http.post("/v1/conversations", json={}).json()["id"]
    broke_off.whole, broke_off.fail = True, 1
    token = (data_paths().tokens / "app.token").read_text(encoding="utf-8")
    with window_listening(served, token) as (events, _links):
        body = {"content": "Раз", "model_id": "cut/coder"}
        assert served.http.post(f"/v1/conversations/{cid}/messages", json=body).status_code == 202
        failed = wait(lambda: of_kind(events, "chat.error"), timeout=10)[-1]["payload"]
    assert "did not start" in failed["detail"]
    served.wait_idle(cid, timeout=5)
    body = {"content": "Два", "model_id": "cut/coder"}
    assert served.http.post(f"/v1/conversations/{cid}/messages", json=body).status_code == 202
    saved = served.wait_idle(cid, timeout=10)["messages"]
    assert [m["role"] for m in saved] == ["user", "user", "assistant"]  # stored as they were sent (D14)
    turns = [(m["role"], m["content"]) for m in broke_off.bodies[-1]["messages"] if m["role"] != "system"]
    assert turns == [("user", "Раз\n\nДва")], turns  # on the old code: two user turns in a row

    picture = {"media_type": "image/png", "data": "QUJD"}
    joined = wire_messages([
        {"role": "system", "content": "Роль."},
        {"role": "user", "content": "Что на снимке?", "images": [picture]},
        {"role": "system", "content": "Projects: none"},
        {"role": "user", "content": "И ещё вопрос"},
        {"role": "assistant", "content": "Ответ"},
        {"role": "user", "content": "Третий"},
        {"role": "user", "content": "", "images": [picture]},
    ])  # fmt: skip
    assert [m["role"] for m in joined] == ["system", "user", "assistant", "user"]
    assert [p.get("text") or p["type"] for p in joined[1]["content"]] == [
        "Что на снимке?", "image_url", "<context>\nProjects: none\n</context>", "И ещё вопрос"]  # fmt: skip
    assert [p.get("text") or p["type"] for p in joined[3]["content"]] == ["Третий", "image_url"]


class StrictClaude(an.FakeClient):
    """Anthropic's SDK client that keeps the service's rule of a system message inside the conversation (the Claude
    API reference, «Mid-conversation system messages»): it follows a user turn, and it is the last entry or has an
    assistant turn after it - a request that breaks the rule is refused with 400. So is one with a picture over
    10 MB as it is sent, in base64 (the reference's «Vision»). The first `fail` requests end in the service's own
    error; the rest answer «Привет»."""

    def __init__(self, fail=0):
        opus = SimpleNamespace(id="claude-opus-5-5", display_name="Claude Opus 5.5", max_input_tokens=1_000_000,
                               max_tokens=128_000)  # fmt: skip
        super().__init__(models=[opus])
        self.fail = fail

    def _open_stream(self, **request):
        self.requests.append(request)
        roles = [turn["role"] for turn in request["messages"]]
        for at, role in enumerate(roles):
            after = roles[at + 1 : at + 2]
            if role == "system" and (at == 0 or roles[at - 1] != "user" or after not in ([], ["assistant"])):
                raise an.http_error(anthropic.BadRequestError, 400)
        blocks = [b for turn in request["messages"] if turn["role"] != "system" for b in turn["content"]]
        if any(b["type"] == "image" and len(b["source"]["data"]) > 10 * 1024 * 1024 for b in blocks):
            raise an.http_error(anthropic.BadRequestError, 400)
        if self.fail:
            self.fail -= 1
            raise an.http_error(anthropic.InternalServerError, 500)
        return an.FakeStream(an.default_events(), an.message([an.SIGNED, {"type": "text", "text": "Привет"}]))


def test_claude_answers_a_projects_chat_after_an_answer_that_left_nothing(hub, repo):  # noqa: F811
    """The «Чаты» audit of 2026-12-14, Ч22: in a chat with a project the hub's context follows each message of the
    person as a system message of its own. An answer that left nothing - the service failed, «Стоп» before the first
    word - and the next request went to Claude as `user, system, user, system`: a system message with a user turn
    after it, which the service refuses, and so every later message of the chat. Now the context of the turn that got
    no answer goes on inside the person's turn, in the words a model without such messages gets it in; what Claude
    was sent once stays the start of every later request (its cache reads it)."""
    claude = StrictClaude(fail=1)
    hub.app.state.gateway.register(an.provider(claude))
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    assert hub.put(f"/v1/conversations/{conv}/projects", json={"project_ids": [pid]}).status_code == 200

    def say(text):
        asked = len(claude.requests)
        body = {"content": text, "model_id": "anthropic/claude-opus-5-5"}
        assert hub.post(f"/v1/conversations/{conv}/messages", json=body).status_code == 202
        wait(lambda: len(claude.requests) > asked and not hub.get(f"/v1/conversations/{conv}").json()["busy"])
        return hub.get(f"/v1/conversations/{conv}").json()["messages"]

    assert [m["role"] for m in say("Раз")] == ["user", "system"]  # the service failed: no answer is stored
    saved = say("Два")
    assert [m["role"] for m in saved] == ["user", "system", "user", "system", "assistant"], (
        "Claude refused the message after the one that got no answer",
        [[t["role"] for t in r["messages"]] for r in claude.requests],
    )
    turns = claude.requests[1]["messages"]
    assert [t["role"] for t in turns] == ["user", "system"]
    first, context, second = (b["text"] for b in turns[0]["content"])
    assert (first, second) == ("Раз", "Два")
    assert context.startswith("<system-reminder>\n") and context.endswith("\n</system-reminder>")
    assert "proj" in context and "proj" in turns[1]["content"]  # each message's own context, in its place

    say("Три")
    later = claude.requests[2]["messages"]
    assert [t["role"] for t in later] == ["user", "system", "assistant", "user", "system"]
    assert later[:2] == turns  # the request only grew

    # the same on the wire of a model that takes no system messages inside the conversation (Haiku): one user turn
    messages = [{"role": "user", "content": "Раз"}, {"role": "system", "content": "к"},
                {"role": "user", "content": "Два"}, {"role": "system", "content": "к2"}]  # fmt: skip
    _system, haiku = an.to_wire(messages, "anthropic", mid_system=False)
    assert [t["role"] for t in haiku] == ["user"] and len(haiku[0]["content"]) == 4


class BindingClaude(StrictClaude):
    """Claude that keeps the rule of «Preserved thinking» (Anthropic's docs, read 2026-12-14) as Fable 5.2 does: a
    thinking block's signature holds the conversation that stood before it - the system prompt, the tools, every
    message. Sent back after another one it is refused with 400; with `prefix_mismatch_behavior: "drop_block"` (and
    the header that allows it) the block is left out and the request answered (`dropped` counts them). `breaks`:
    the first requests whose answer the connection breaks off after its first word."""

    def __init__(self, breaks=0):
        super().__init__()
        self.breaks, self.dropped = breaks, 0

    def _open_stream(self, **request):
        bound = {}
        turns = request["messages"]
        for at, turn in enumerate(turns):
            for block in turn["content"] if turn["role"] == "assistant" else []:
                if block["type"] == "thinking":
                    bound[block["signature"]] = self._before(request, turns[:at])
        changed = [signature for signature, before in bound.items() if signature != before]
        drops = (request["thinking"].get("block_binding") or {}).get("prefix_mismatch_behavior") == "drop_block"
        if changed and not (drops and "thinking-binding-controls" in str(request.get("extra_headers"))):
            self.requests.append(request)
            raise an.http_error(anthropic.BadRequestError, 400)
        self.dropped += len(changed)
        super()._open_stream(**request)
        if self.breaks:
            self.breaks -= 1
            return BrokenStream([SimpleNamespace(type="message_start"), SimpleNamespace(type="text", text="При")], None)
        thought = {"type": "thinking", "thinking": "кратко", "signature": self._before(request, turns)}
        return an.FakeStream(an.default_events(), an.message([thought, {"type": "text", "text": "вет"}]))

    @staticmethod
    def _before(request, turns) -> str:
        said = [[t["role"], [b for b in t["content"] if b["type"] != "thinking"] if t["role"] == "assistant"
                 else t["content"]] for t in turns]  # fmt: skip
        system = [part["text"] for part in request.get("system") or []]
        return hashlib.sha256(json.dumps([system, said], ensure_ascii=False).encode()).hexdigest()


class BrokenStream(an.FakeStream):
    """A connection that breaks once its events have come."""

    async def __aiter__(self):
        for event in self.events:
            yield event
        raise anthropic.APIConnectionError(request=None)


def claude_chat(hub, claude):  # noqa: F811
    """A chat with `claude`: say(text) - a message, or «Продолжить» when there is no text - till its answer ends; the
    chat's messages."""
    hub.app.state.gateway.register(an.provider(claude))
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    conv = hub.post("/v1/conversations", json={}).json()["id"]

    def say(text):
        asked = len(claude.requests)
        body = {"content": text, "model_id": "anthropic/claude-opus-5-5"} if text else {}
        sent = hub.post(f"/v1/conversations/{conv}/{'messages' if text else 'continue'}", json=body)
        assert sent.status_code == 202, sent.text
        wait(lambda: len(claude.requests) > asked and not hub.get(f"/v1/conversations/{conv}").json()["busy"])
        return hub.get(f"/v1/conversations/{conv}").json()["messages"]

    return say


def test_an_answer_claude_wrote_on_goes_back_to_it_whole(hub):  # noqa: F811
    """Ч34 (the «Чаты» audit of 2026-12-14): after «Продолжить» the service's own blocks of the second half stood for
    the whole answer - Claude, Gemini and OpenAI were sent «вет» for «Привет», the first half was gone from the
    request. Now the broken-off half, the hub's word that asked for the rest and the rest go as they went then - so
    the thinking of the second half is good too: what stood before it stands there still."""
    from hub.chat import GO_ON_NOTE
    from hub.gateway import gemini_provider, openai_responses

    claude = BindingClaude(breaks=1)
    say = claude_chat(hub, claude)
    assert [m["role"] for m in say("Скажи привет")] == ["user", "assistant"]
    assert [m["role"] for m in say("")] == ["user", "assistant", "assistant"]
    assert say("Ещё")[-1]["role"] == "assistant"
    turns = claude.requests[-1]["messages"]
    said = [(t["role"], [b.get("text") for b in t["content"] if b["type"] == "text"]) for t in turns]
    assert said == [
        ("user", ["Скажи привет"]),
        ("assistant", ["При"]),
        ("user", [GO_ON_NOTE]),
        ("assistant", ["вет"]),
        ("user", ["Ещё"]),
    ]  # fmt: skip - on the old code the assistant's turn was «вет» alone
    assert turns[3]["content"][0]["type"] == "thinking" and claude.dropped == 0

    # the same history on the wires of the other two services that take their own blocks back
    from hub.chat import _to_prompt
    from hub.store import MessageRow

    for wire, raw in (
        (gemini_provider.to_wire, {"content": {"role": "model", "parts": [{"text": "вет"}]}}),
        (openai_responses.to_input, {"output": [{"type": "message", "content": [{"type": "output_text",
                                                                               "text": "вет"}]}]}),
    ):  # fmt: skip
        rows = [MessageRow(1, 1, "user", None, [{"type": "text", "text": "Скажи привет"}], ""),
                MessageRow(2, 2, "assistant", "svc/m", [{"type": "text", "text": "При"}], ""),
                MessageRow(3, 3, "assistant", "svc/m", [{"type": "text", "text": "вет", "goes_on": 2}], "", raw),
                MessageRow(4, 4, "user", None, [{"type": "text", "text": "Ещё"}], "")]  # fmt: skip
        sent = json.dumps(wire(_to_prompt(rows, cloud=True), "svc")[1], ensure_ascii=False)
        assert "При" in sent and "вет" in sent and sent.index('"При"') < sent.index('"вет"')


def test_claude_goes_on_after_the_persons_instructions_changed(hub):  # noqa: F811
    """Ч35 of the same audit: Claude's thinking goes back to it signed, and the signature holds the conversation that
    stood before it. The person edits the general instructions in the middle of a chat - they stand in front of every
    request - and Claude refused every later message of the chat. Now the service is asked to leave such a block
    out: the chat goes on, Claude without its earlier thinking."""
    claude = BindingClaude()
    say = claude_chat(hub, claude)
    say("Раз")
    say("Два")
    assert claude.dropped == 0  # nothing changed: its thinking goes back to it
    changed = hub.put("/v1/model_settings", json={"model_id": "", "settings": {"system_prompt": "Отвечай кратко."}})
    assert changed.status_code == 200
    saved = say("Три")
    assert [m["role"] for m in saved] == ["user", "assistant"] * 3, "Claude refused the message after the edit"
    assert claude.dropped == 2 and claude.requests[-1]["system"][0]["text"] == "Отвечай кратко."


def test_a_phones_photograph_reaches_claude_the_size_it_takes(hub, qapp, tmp_path):  # noqa: F811
    """Ч23 of the same audit, the window and the hub together: a phone's photograph - 12 MB here, 4000 dots wide -
    went from the window to the hub and on to Claude as it was, and Claude refuses a picture over 10 MB as it is
    sent: that message and every later one of the chat. The window now reads it for the message at the size a
    service takes (app/ui/pictures.py); the hub, which passes on nothing a service refuses, takes it, and Claude's
    request carries it."""
    from app.ui.chat_pane import read_files

    (tmp_path / "снимок.jpg").write_bytes(drawn(4000, 3000, grain=4000, quality=100))
    assert (tmp_path / "снимок.jpg").stat().st_size > 10_000_000
    claude = StrictClaude()
    hub.app.state.gateway.register(an.provider(claude))
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    files = read_files([{"path": str(tmp_path / "снимок.jpg"), "name": "снимок.jpg"}])  # as the window's message does
    body = {"content": "Что на снимке?", "model_id": "anthropic/claude-opus-5-5", "files": files}
    sent = hub.post(f"/v1/conversations/{conv}/messages", json=body)
    assert sent.status_code == 202, sent.json()  # the old window: the photograph as it is, which the hub refuses
    wait(lambda: claude.requests and not hub.get(f"/v1/conversations/{conv}").json()["busy"])
    assert [m["role"] for m in hub.get(f"/v1/conversations/{conv}").json()["messages"]] == ["user", "assistant"]
    picture = claude.requests[0]["messages"][0]["content"][0]
    assert picture["type"] == "image" and picture["source"]["media_type"] == "image/jpeg"
    assert len(picture["source"]["data"]) < 5 * 1024 * 1024  # what Claude takes on every platform


def test_the_last_answer_a_goal_and_a_run_read_is_whole_after_continue(hub):  # noqa: F811
    """Portion 9, step 6: a goal's judge (`judge.last_words`) and an agent run's final answer (`agents._last_answer`)
    read the last assistant message alone - after «Продолжить» that is the tail the model wrote on. Now the answer
    whole, with the broken-off part it went on from; an answer of its own after it is read alone."""
    from hub import agents, judge, store
    from hub.chat import _going_on

    cid = hub.post("/v1/conversations", json={}).json()["id"]

    def write(conn):
        store.add_message(conn, cid, "user", [{"type": "text", "text": "Скажи привет"}])
        broken = store.add_message(conn, cid, "assistant", [{"type": "text", "text": "При"}], model_id="cut/coder")
        store.add_message(conn, cid, "assistant", _going_on([{"type": "text", "text": "вет!"}], broken.id),
                          model_id="cut/coder")  # fmt: skip

    hub.app.state.db.call(write)
    assert hub.app.state.db.call(lambda conn: judge.last_words(conn, cid)) == "Привет!"  # the old code: «вет!»
    assert hub.app.state.db.call(lambda conn: agents._last_answer(conn, cid)) == "Привет!"
    hub.app.state.db.call(lambda conn: (store.add_message(conn, cid, "user", [{"type": "text", "text": "Ещё"}]),
                                        store.add_message(conn, cid, "assistant", [{"type": "text", "text": "Пока"}],
                                                          model_id="cut/coder")))  # fmt: skip
    assert hub.app.state.db.call(lambda conn: judge.last_words(conn, cid)) == "Пока"


# --- whether a model calls tools, asked of it (portion 9, step 5)


class Probed:
    """llama-swap whose one model («coder») answers a request with tools as `how` says: «native» - a real call of
    get_time, «text» - the call written in its answer (as Flash-Next did, 61.6), «none» - words alone. Each request's
    body is kept."""

    def __init__(self):
        self.how, self.asked = "native", []
        probed = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *_args) -> None:
                pass

            def do_GET(self) -> None:
                data = json.dumps({"data": [{"id": "coder"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self) -> None:
                probed.asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                if probed.how == "native":
                    call = {"index": 0, "id": "call_1", "type": "function",
                            "function": {"name": "get_time", "arguments": "{}"}}  # fmt: skip
                    chunks = [{"choices": [{"index": 0, "delta": {"tool_calls": [call]}}]},
                              {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]}]  # fmt: skip
                elif probed.how == "ramble":  # a model that does not stop: words up to the limit asked, if any
                    chunks = [{"choices": [{"index": 0, "delta": {"content": "и дальше "}}]},
                              {"choices": [{"index": 0, "delta": {}, "finish_reason": "length"}]}]  # fmt: skip
                else:
                    said = ('Вызываю инструмент:\n```json\n{"name": "get_time", "arguments": {}}\n```'
                            if probed.how == "text" else "Не знаю, который час: часов у меня нет.")  # fmt: skip
                    chunks = [{"choices": [{"index": 0, "delta": {"content": said}}]},
                              {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}]  # fmt: skip
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(("".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n").encode())

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def test_a_model_is_asked_whether_it_calls_tools_and_the_mark_says_what_it_did(served):
    """«Стабилизация» portion 9, step 5 (DirectorIssues, problem 50; recommendation Ц2): the mark «с инструментами»
    said only that the chat template takes tools - Flash-Next's took them and wrote its calls as text. Now the model's
    sheet asks the model itself: one short request with one tool, through the real llama-swap provider; the catalog
    keeps what it did - called it, wrote the call as text, neither - and says it in place of the template's word. The
    person's own «Инструменты: да/нет» stays above it."""
    from app.ui import rows

    probed = Probed()
    try:
        served.app.state.gateway.register(OpenAICompatProvider("probe", probed.url))
        assert served.http.post("/v1/models/sync").status_code == 200

        def caps():
            listed = served.http.get("/v1/models").json()["models"]
            return next(m for m in listed if m["id"] == "probe/coder")["capabilities"]

        assert "tools_tried" not in caps()
        for how, tools in (("native", True), ("text", True), ("none", False)):
            probed.how = how
            answer = served.http.post("/v1/models/tool_probe", json={"model_id": "probe/coder"})
            assert answer.status_code == 200, answer.text
            assert answer.json()["result"] == how
            assert (caps()["tools_tried"], caps()["tools"]) == (how, tools)
        assert [t["function"]["name"] for t in probed.asked[-1]["tools"]] == ["get_time"]  # one harmless tool

        model = next(m for m in served.http.get("/v1/models").json()["models"] if m["id"] == "probe/coder")
        picked = next(i for i in rows.picker_items([model], set(), None) if i["id"] == "probe/coder")
        assert picked["note"].endswith("без инструментов")
        probed.how = "text"
        served.http.post("/v1/models/tool_probe", json={"model_id": "probe/coder"})
        model = next(m for m in served.http.get("/v1/models").json()["models"] if m["id"] == "probe/coder")
        picked = next(i for i in rows.picker_items([model], set(), None) if i["id"] == "probe/coder")
        assert picked["note"].endswith("вызовы текстом")

        own = {"model_id": "probe/coder", "settings": {"capabilities": {"tools": True}}}
        assert served.http.put("/v1/model_settings", json=own).status_code == 200  # the person's word stays above
        assert "tools_tried" not in caps() and caps()["tools"] is True
    finally:
        probed.close()


def test_the_tools_probe_asks_a_local_model_for_a_short_answer(served):
    """«Стабилизация» portion 10, step 1 (the live check 2026-11-30; DirectorIssues, problem 56, А3): «Проверить
    вызовом» set no limit on the answer - llama3.1-8b-text, a model that goes on with the text, wrote to the end of its
    window, 132 s, before the word «не вызывает». Now a local model is asked for a short answer: one that reaches the
    limit without a call does not call."""
    from hub import tool_probe

    probed = Probed()
    try:
        served.app.state.gateway.register(OpenAICompatProvider("probe", probed.url))
        assert served.http.post("/v1/models/sync").status_code == 200
        probed.how = "ramble"
        answer = served.http.post("/v1/models/tool_probe", json={"model_id": "probe/coder"})
        assert answer.status_code == 200, answer.text
        assert answer.json()["result"] == "none"
        assert probed.asked[-1].get("max_tokens") == tool_probe.PROBE_TOKENS  # the old code: no limit at all
        probed.how = "native"  # a call within it is a call
        assert served.http.post("/v1/models/tool_probe", json={"model_id": "probe/coder"}).json()["result"] == "native"
    finally:
        probed.close()


def test_the_same_failing_call_twice_in_a_row_ends_the_turn_in_words(hub, repo):  # noqa: F811
    """«Стабилизация» portion 10, step 4 (the live check 2026-11-30; DirectorIssues, problem 57, Б3): gemma4-12b wrote
    a long file four times over with its path lost - the same error from write_file each time - for 8 minutes, and
    the turn ended with nothing. Now the same call (its long text aside) failing the same way in two steps running ends
    the turn: the window hears what and why; a different error, a call that asks something else (test_agents'
    test_a_batch_is_checked_before_anything_starts: two wrong batches, one word), or a call that works go on."""
    from tests.test_tools import WS_HOST

    def lost(n):  # its path lost, its text other each time - as gemma4-12b's long writes came
        return {"project": "proj", "content": "# Часы\n" * (40 + n)}

    writes = [[{"id": f"w{n}", "name": "write_file", "input": lost(n)}] for n in range(5)]
    provider = register(hub, ToolProvider(writes))
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    hub.put(f"/v1/conversations/{conv}/projects", json={"project_ids": [pid]})
    assert hub.put(f"/v1/conversations/{conv}/context", json={"mode": "trusted"}).status_code == 200
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(f"/v1/conversations/{conv}/messages", json={"content": "Запиши часы", "model_id": "fake/echo"})
        events = []
        while not events or events[-1]["type"] not in ("chat.done", "chat.error"):
            events.append(ws.receive_json())
    assert events[-1]["type"] == "chat.error", events[-1]  # the old code: five failed writes, then «Готово»
    said = events[-1]["payload"]["detail"]
    assert "второй раз подряд" in said and "write_file" in said and "`path` must be" in said, said
    assert len(provider.calls) == 2  # asked twice, not again


def test_a_local_models_answer_in_a_chat_with_a_project_has_a_limit(served, tmp_path):
    """«Стабилизация» portion 10, step 2 (the live check 2026-11-30; DirectorIssues, problem 57, Б3): gemma4-12b ran on
    after a tool's result to the end of its window - 13 780 tokens, 4.5 minutes, an empty answer. Now a local model's
    one answer in a chat with a project is asked to stay within a quarter of its window (2048…8192 tokens); the
    person's own limit stays; a chat without a project is not capped."""
    from hub import chat

    probed = Probed()
    probed.how = "none"
    try:
        served.app.state.gateway.register(OpenAICompatProvider("probe", probed.url))
        assert served.http.post("/v1/models/sync").status_code == 200
        model = next(m for m in served.http.get("/v1/models").json()["models"] if m["id"] == "probe/coder")
        limit = chat.step_tokens((model.get("capabilities") or {}).get("context"))
        assert 2048 <= limit <= 8192
        folder = tmp_path / "proj"
        folder.mkdir()
        pid = served.http.post("/v1/projects", json={"path": str(folder)}).json()["id"]

        def asked(project: bool) -> dict:
            cid = served.http.post("/v1/conversations", json={}).json()["id"]
            if project:
                served.http.put(f"/v1/conversations/{cid}/projects", json={"project_ids": [pid]})
            before = len(probed.asked)
            body = {"content": "что тут?", "model_id": "probe/coder"}
            assert served.http.post(f"/v1/conversations/{cid}/messages", json=body).status_code == 202
            wait(lambda: len(probed.asked) > before and not served.app.state.chat._tasks)
            return probed.asked[-1]

        assert asked(project=True).get("max_tokens") == limit  # the old code: no limit
        assert "max_tokens" not in asked(project=False)
        own = {"model_id": "probe/coder", "settings": {"params": {"max_tokens": 777}}}
        assert served.http.put("/v1/model_settings", json=own).status_code == 200
        assert asked(project=True)["max_tokens"] == 777  # the person's own stays
    finally:
        probed.close()
    assert chat.step_tokens(8192) == 2048 and chat.step_tokens(16384) == 4096 and chat.step_tokens(200000) == 8192


# --- the audit of the «Проекты» mode (2026-11-30), fixed 2026-12-05


def test_a_projects_broken_or_silent_git_does_not_stop_its_chat(hub, repo, monkeypatch):  # noqa: F811
    """Finding 1: the context a message gets (`_store_context`) asked git with no guard, after the message was kept -
    a repository git could not read (its index cut short) made every POST …/messages a 500 with the message left in
    the chat and the model never asked, until git was mended. So did a git that did not answer in its time (a hook
    that hangs, a huge folder). Now the layers are built without git and say so; a model's own git_status and the
    window's GET …/git answer in words. Real git both times: a spoilt index, then an fsmonitor hook that sleeps."""
    from hub import projects
    from tests.test_tools import run_chat

    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    index = repo / ".git" / "index"
    whole = index.read_bytes()
    index.write_bytes(b"not an index")
    asks = [{"id": "c1", "name": "git_status", "input": {"project": "proj"}}]
    provider = ToolProvider([asks])
    conv, events = run_chat(hub, provider, attach=[pid])  # the old code: ProjectError out of the POST itself
    assert events[-1]["type"] == "chat.done", events[-1]
    context = provider.calls[0][0][1]["content"]
    assert "git: could not be read (git status failed:" in context and "Git: could not be read now" in context
    told = next(m for m in provider.calls[1][0] if m["role"] == "tool")["content"]
    assert "git status failed" in told
    assert [m["role"] for m in hub.get(f"/v1/conversations/{conv}").json()["messages"]] == [
        "user", "system", "assistant", "tool", "assistant"]  # fmt: skip
    assert hub.get(f"/v1/projects/{pid}/git").status_code == 400

    index.write_bytes(whole)
    subprocess.run(["git", "-C", str(repo), "config", "core.fsmonitor", "sleep 2 #"], check=True)
    monkeypatch.setattr(projects, "GIT_TIMEOUT_S", 1.0)  # rev-parse answers at once; status waits for the hook
    provider.steps = [asks]
    before = len(provider.calls)
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), "Host": "127.0.0.1:8765"}) as ws:
        ws.receive_json()
        sent = hub.post(f"/v1/conversations/{conv}/messages", json={"content": "а теперь?", "model_id": "fake/echo"})
        assert sent.status_code == 202, sent.text
        events = []
        while not events or events[-1]["type"] not in ("chat.done", "chat.error"):
            events.append(ws.receive_json())
    assert events[-1]["type"] == "chat.done", events[-1]
    live = provider.calls[before][0][-1]["content"]
    assert "git: could not be read (git did not answer in 1 s" in live, live
    told = [m for m in provider.calls[-1][0] if m["role"] == "tool"][-1]["content"]
    assert "git did not answer in 1 s" in told, told  # the old code: TimeoutExpired, «internal error»
    answer = hub.get(f"/v1/projects/{pid}/git")
    assert answer.status_code == 400 and "did not answer" in answer.json()["detail"]  # the old code: 500


@pytest.mark.skipif(sys.platform != "win32", reason="Windows holds a file another program has open; a Mac lets it "
                    "be read and replaced")  # fmt: skip
def test_a_file_another_program_holds_is_said_in_words_and_the_answer_goes_on(hub, repo):  # noqa: F811
    """Finding 2: a model's edit of a file another program held with no sharing (an antivirus, a build writing it) -
    `changes.plan` read the file, PermissionError went up to the run: `chat.error` «internal error» at the audit;
    since the tools' common guard, «the tool did not work: PermissionError … an error inside AFO» - which it is not.
    A reading tool on the same file told the model «could not read». Now the write tells it the same, with the
    reason, and the answer goes on; the window's own reading and saving of that file answer in words too, not with
    a 500. A real program holds the file (CreateFileW, no sharing)."""
    from tests.test_sandbox import a_program_reading

    file = repo / "src" / "app.py"
    pid, conv, provider = ch.setup_chat(hub, repo, [[{"id": "w1", "name": "edit_file", "input": edit()}]], "trusted")
    with a_program_reading(file, shared=False):
        ch.say(hub, conv)
        messages = ch.finished(hub, conv)
        assert [m["role"] for m in messages] == ["user", "system", "assistant", "tool", "assistant"]  # old: no result
        result = ch.result_of(messages)
        assert result["error"] and result["output"].startswith("could not read app.py: "), result
        assert "another program may hold it" in result["output"]
        assert len(provider.calls) == 2  # the model read the refusal and answered
        read = hub.get(f"/v1/projects/{pid}/file", params={"path": "src/app.py"})
        assert read.status_code == 400 and read.json()["detail"].startswith("could not read: "), read.text  # old: 500
        saved = hub.put(f"/v1/projects/{pid}/file", json={"path": "src/app.py", "text": "x = 1\n", "base": "0" * 64})
        assert saved.status_code == 422 and "app.py сейчас не читается" in saved.json()["detail"], saved.text  # 500
    assert file.read_text(encoding="utf-8") == "print('hi')\nprint('new line')\n"
    provider.steps = [[{"id": "w2", "name": "edit_file", "input": edit()}]]  # the program is gone: the same edit works
    ch.say(hub, conv)
    assert ch.finished(hub, conv)[-2]["content"][0]["error"] is False
    assert file.read_text(encoding="utf-8").startswith("print('привет')")


def test_a_read_only_file_is_refused_in_words_and_nothing_is_left_beside_it(hub, repo):  # noqa: F811
    """Finding 4: over a file marked read-only the swap of `write_atomic` failed (four tries), and so did the removal
    of its temporary file, which had taken the mark with the file's mode: a `.app.py.….localchat` stayed in the
    project at every try, the editor's save, «Вернуть эту версию» and the undo of a change were a 500 with no words.
    Now each refuses in words before anything is written - the model in its own, the window in the user's - and a
    write that fails later leaves nothing beside the file. The mark itself is the user's: the hub does not clear it."""
    import stat

    from hub import changes

    file = repo / "src" / "app.py"
    pid, conv, provider = ch.setup_chat(hub, repo, [[{"id": "w1", "name": "edit_file", "input": edit()}]], "trusted")
    ch.say(hub, conv)
    assert ch.finished(hub, conv)[-2]["content"][0]["error"] is False  # a change to undo, a version to take back
    (change,) = hub.get(f"/v1/projects/{pid}/changes").json()["changes"]
    first = hub.get(f"/v1/projects/{pid}/history", params={"path": "src/app.py"}).json()["versions"][-1]
    now = file.read_bytes()
    sha = hashlib.sha256(now).hexdigest()
    os.chmod(file, stat.S_IREAD)
    try:
        provider.steps = [[{"id": "w2", "name": "edit_file", "input": edit(old="print('привет')", new="print('!')")}]]
        ch.say(hub, conv)
        result = ch.finished(hub, conv)[-2]["content"][0]
        assert result["error"] and result["output"].startswith("src/app.py is read-only"), result
        saved = hub.put(f"/v1/projects/{pid}/file", json={"path": "src/app.py", "text": "x = 1\n", "base": sha})
        assert saved.status_code == 422 and "app.py помечен «только для чтения»" in saved.json()["detail"], saved.text
        back = hub.post(f"/v1/history/{first['id']}/restore", json={"base": sha})
        assert back.status_code == 422 and "только для чтения" in back.json()["detail"], back.text
        undone = hub.post(f"/v1/changes/{change['id']}/revert", json={})
        assert undone.status_code == 409 and "только для чтения" in undone.json()["detail"], undone.text
        if sys.platform == "win32":  # a Mac replaces a read-only file - its folder's right decides; the checks hold
            with pytest.raises(PermissionError):  # marked read-only between the check and the write
                changes.write_atomic(file, b"new")
        assert [p.name for p in file.parent.iterdir()] == ["app.py"] and file.read_bytes() == now
    finally:
        os.chmod(file, stat.S_IREAD | stat.S_IWRITE)
    assert hub.post(f"/v1/changes/{change['id']}/revert", json={}).status_code == 200  # the mark cleared: it works


@pytest.mark.parametrize(("encoding", "written"), [("cp1251", "cp1251"), ("utf-16", "utf-16")])
def test_a_change_of_a_file_not_in_utf8_reads_in_the_changes_as_in_its_history(hub, repo, encoding, written):  # noqa: F811
    """Finding 6: «Изменения» showed a change of a cp1251 file as «-���» / «+����» - `GET /v1/changes/{id}` read both
    versions as UTF-8, while «История файла» turned them into text first. The file itself was saved right. Now both
    show a change the same way. The editor's own save of a real file in each encoding."""
    file = repo / "win.txt"
    file.write_bytes("привет, мир\r\n".encode(written))  # utf-16: Python writes its byte order mark
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    opened = hub.get(f"/v1/projects/{pid}/file", params={"path": "win.txt"}).json()
    assert opened["encoding"] == encoding and opened["text"] == "привет, мир\r\n"
    saved = hub.put(f"/v1/projects/{pid}/file", json={"path": "win.txt", "text": "привет, всем\r\n",
                                                      "encoding": encoding, "base": opened["sha256"]})  # fmt: skip
    assert saved.status_code == 200, saved.text
    assert file.read_bytes().decode(written) == "привет, всем\r\n"
    shown = hub.get(f"/v1/changes/{saved.json()['change']['id']}").json()["diff"]
    assert "-привет, мир" in shown and "+привет, всем" in shown and "�" not in shown, shown
    version = hub.get(f"/v1/projects/{pid}/history", params={"path": "win.txt"}).json()["versions"][0]
    assert "+привет, всем" in hub.get(f"/v1/history/{version['id']}").json()["diff"]


# --- an agent's chat deleted while it waits or works (2026-11-10, the user's word)


def test_deleting_a_queued_runs_chat_lets_the_gpu_go_on(hub, repo):  # noqa: F811
    """A local run waits for the graphics card, and the user deletes its chat. Deleting stopped only a chat's answer,
    and this run had none yet: its row went with the chat, and once the card was free the run took it, could not
    read itself back and fell holding it - every local run after it stayed «queued» until the hub restarted. Now
    deleting the chat stops the run first, and the card goes on to the next one."""
    register(hub, ToolProvider([[{"id": "w1", "name": "edit_file", "input": edit()}]]))
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    made = profile(hub, project_ids=[pid])
    first = hub.post(f"/v1/agents/{made['id']}/runs", json={"task": "первая"}).json()["id"]
    wait(lambda: hub.get("/v1/approvals").json()["approvals"])  # the first holds the card, waiting for the user
    second = hub.post(f"/v1/agents/{made['id']}/runs", json={"task": "вторая"}).json()["id"]
    wait(lambda: run_of(hub, second)["status"] == "queued")
    assert hub.delete(f"/v1/conversations/{second}").status_code == 204
    assert hub.post(f"/v1/runs/{first}/cancel").json() == {"cancelled": True}
    assert ended(hub, first)["status"] == "cancelled"
    third = hub.post(f"/v1/agents/{made['id']}/runs", json={"task": "третья"}).json()["id"]
    assert ended(hub, third, timeout=10)["status"] == "done"


def test_deleting_a_chat_mid_answer_ends_the_answer_before_the_chat_goes(served, stalled, caplog):  # noqa: F811
    """«Стабилизация» portion 9, step 1 (the audit of 2026-11-10, set aside by the user): a chat deleted while its
    model answers. Deleting stopped the answer and took the chat away at once; the answer, ending a moment later,
    wrote its piece into a chat no longer there - `IntegrityError`, «chat run … crashed» in the hub's log and
    `chat.error` to the window for a chat it no longer has. Now the chat goes once its answer has ended."""
    served.app.state.gateway.register(OpenAICompatProvider("stalled", stalled.url))
    assert served.http.post("/v1/models/sync").status_code == 200
    cid = served.http.post("/v1/conversations", json={}).json()["id"]
    token = (data_paths().tokens / "app.token").read_text(encoding="utf-8")
    with window_listening(served, token) as (events, _links):
        body = {"content": "go", "model_id": "stalled/coder"}
        assert served.http.post(f"/v1/conversations/{cid}/messages", json=body).status_code == 202
        wait(lambda: of_kind(events, "chat.delta"))
        assert served.http.delete(f"/v1/conversations/{cid}").status_code == 204
        assert stalled.closed.wait(5), "the deleted chat's answer still asks the model"
        wait(lambda: not served.app.state.chat._tasks, timeout=10)  # the answer's task has ended
        time.sleep(0.3)  # what it would publish reaches the window
    assert served.http.get(f"/v1/conversations/{cid}").status_code == 404
    broke = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    assert not broke, broke
    assert not [e for e in of_kind(events, "chat.error") if e["payload"].get("conversation_id") == cid]


def test_a_coordinator_goes_on_when_its_sub_runs_chat_is_deleted(hub, repo):  # noqa: F811
    """A coordinator waits for its sub-run, and the user deletes the sub-run's chat. The sub-run's end found no row
    to write into and fell before it told the coordinator, who waited for ever - a stop could not end it. Now the
    coordinator hears that its sub-run is gone, and goes on."""
    register(
        hub, ToolProvider([[delegate("Правщик", "Поправь")], [{"id": "w1", "name": "edit_file", "input": edit()}]])
    )
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    profile(hub, name="Правщик", tools=["edit_file"], project_ids=[pid])
    boss = profile(hub, name="Координатор", tools=["delegate_task"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]  # the sub-run waits for the user
    assert hub.delete(f"/v1/conversations/{asked['conversation_id']}").status_code == 204
    assert ended(hub, run_id, timeout=10)["status"] == "done"
    messages = hub.get(f"/v1/conversations/{run_id}").json()["messages"]
    said = [b for m in messages if m["role"] == "tool" for b in m["content"]]
    assert said[0]["error"], said[0]["output"]  # the coordinator heard its sub-run did not do it


# --- a message into a chat: taken at once; its files under names Windows takes (2026-11-10, the user's word)


def test_two_messages_at_once_into_one_chat_start_one_answer(served):
    """Two messages into one chat at the same moment - a second Enter while the first one's files go up, the window
    and VS Code together. `send` asked whether the chat was busy and took it a dozen awaits later: both passed, two
    answers ran in one chat, and the second's stop took the first's place - the first could not be stopped. Now the
    chat is taken at once, and the second is refused as busy."""
    served.app.state.gateway.register(Scripted("agent", ["Раз."]))
    assert served.http.post("/v1/models/sync").status_code == 200
    cid = served.http.post("/v1/conversations", json={}).json()["id"]
    chat = served.app.state.chat

    async def both():
        sending = (chat.send(cid, "раз", "agent/m"), chat.send(cid, "два", "agent/m"))
        return await asyncio.gather(*sending, return_exceptions=True)

    first, second = asyncio.run_coroutine_threadsafe(both(), served.server.servers[0].get_loop()).result(10)
    assert first["role"] == "user", first
    assert isinstance(second, GatewayError) and "уже идёт ответ" in str(second), second  # (Ч50) in their words
    assert [m["role"] for m in served.wait_idle(cid)["messages"]] == ["user", "assistant"]


def test_a_run_and_a_message_at_once_into_one_chat_start_one_answer(served):
    """The «Чаты» audit, noticed beside: an agent's run (`ChatService.start`) asked whether the chat was busy and
    took it a dozen awaits later - the model's row, the budgets, the context with its git - while `send` takes it at
    once: a message sent into the run's chat meanwhile passed, both launched, the run's stop took the message's
    place. Now `start` takes the chat at once too, and gives it back when it does not begin."""
    served.app.state.gateway.register(Scripted("agent", ["Раз."]))
    assert served.http.post("/v1/models/sync").status_code == 200
    cid = served.http.post("/v1/conversations", json={}).json()["id"]
    chat = served.app.state.chat
    ended = []

    async def on_end(outcome):
        ended.append(outcome.status)

    async def both():
        running = chat.start(cid, "agent/m", "задача", limits=Limits(), on_end=on_end)
        return await asyncio.gather(running, chat.send(cid, "два", "agent/m"), return_exceptions=True)

    first, second = asyncio.run_coroutine_threadsafe(both(), served.server.servers[0].get_loop()).result(10)
    assert first is None, first
    assert isinstance(second, GatewayError) and "уже идёт ответ" in str(second), second
    assert [m["role"] for m in served.wait_idle(cid)["messages"]] == ["user", "assistant"]
    wait(lambda: ended)
    assert ended == ["done"]

    async def refused():  # a run that does not begin leaves the chat free
        with pytest.raises(GatewayError, match="not available"):
            await chat.start(cid, "agent/nope", "задача", limits=Limits(), on_end=on_end)
        return cid in chat.busy

    assert asyncio.run_coroutine_threadsafe(refused(), served.server.servers[0].get_loop()).result(10) is False


def test_a_message_whose_context_could_not_be_gathered_is_answered_or_told_why(hub, repo, monkeypatch):  # noqa: F811
    """The «Чаты» audit, noticed beside: `send` stores the person's message and then gathers the projects' context;
    anything that failed there left the message with no answer and no word of why - the request ended 500, the chat
    showed a question and nothing under it. A README another program holds with no sharing did it on every message
    (`context._head` passed only the projects' own errors by; a real program holds the file). Now the context is
    gathered without what cannot be read; and a failure nobody foresaw is said under the message as the answer's
    error, the chat free again."""
    from hub import chat as chat_module
    from tests.test_sandbox import a_program_reading

    pid, conv, _provider = ch.setup_chat(hub, repo, [])
    held = a_program_reading(repo / "README.md", shared=False) if sys.platform == "win32" else contextlib.nullcontext()
    with held:  # a Mac lets another program's open file be read: nothing held there
        sent = hub.post(f"/v1/conversations/{conv}/messages", json={"content": "что в проекте?",
                                                                    "model_id": "fake/echo"})  # fmt: skip
        assert sent.status_code == 202, sent.text  # on the old code: PermissionError out of the request, 500
        assert [m["role"] for m in ch.finished(hub, conv)] == ["user", "system", "assistant"]

    def broken(*_args, **_kwargs):
        raise RuntimeError("nobody foresaw this")

    other = ch.new_chat(hub, pid)
    monkeypatch.setattr(chat_module.context, "project_layer", broken)
    sent = hub.post(f"/v1/conversations/{other}/messages", json={"content": "а так?", "model_id": "fake/echo"})
    assert sent.status_code == 202, sent.text
    monkeypatch.undo()
    assert [m["role"] for m in ch.finished(hub, other)] == ["user"]
    said = hub.app.state.db.call(lambda conn: [json.loads(r["payload"]) for r in conn.execute(
        "SELECT payload FROM events WHERE type = 'chat.error' ORDER BY id")])  # fmt: skip
    assert [e["detail"] for e in said if e["conversation_id"] == other] == ["internal error"]
    ch.say(hub, other, "ещё раз")  # the chat is free, and the next message is answered
    assert [m["role"] for m in ch.finished(hub, other)][-1] == "assistant"


def test_a_message_whose_files_were_not_put_leaves_the_chat_free(live):
    """Claude Code reads a message's files from a folder of the chat. Putting them there failed - here a file stands
    where the folder goes; a full disk, a folder another program holds - after the chat was taken, and the chat stayed
    busy until the hub restarted: every next message was refused. Now the failure is said, and the chat is free."""
    cid = cc.chat_with_project(live)
    blocker = data_paths().root / "attachments" / cid
    blocker.parent.mkdir(parents=True, exist_ok=True)
    blocker.write_text("not a folder", encoding="utf-8")
    url = f"/v1/conversations/{cid}/messages"
    files = [{"name": "plan.txt", "data": b64(b"plan")}]
    failed = live.http.post(url, json={"content": "Посмотри", "model_id": "claude-code/default", "files": files})
    blocker.unlink()
    again = live.http.post(url, json={"content": "Ещё раз", "model_id": "claude-code/default"})
    assert again.status_code == 202, again.text  # the chat was not left busy
    assert failed.status_code == 409 and "их читает Claude Code" in failed.json()["detail"], failed.text
    live.wait_idle(cid)


def test_claude_code_gets_files_whose_names_windows_refuses(live):
    """A file sent from outside the window (VS Code, the API) may be named as Windows names no file - «a<b>?.txt»,
    «con.txt» - or two alike. Writing it for Claude Code failed, and the chat stayed busy; now each is written under a
    name Windows takes, one file each."""
    cid = cc.chat_with_project(live)
    names = ["a<b>?.txt", "con.txt", "отчёт.txt", "отчёт.txt"]
    files = [{"name": name, "data": b64(f"файл {n}".encode())} for n, name in enumerate(names)]
    sent = live.http.post(f"/v1/conversations/{cid}/messages",
                          json={"content": "Посмотри", "model_id": "claude-code/default", "files": files})  # fmt: skip
    assert sent.status_code == 202, sent.text
    live.wait_idle(cid)
    folder = data_paths().root / "attachments" / cid / str(sent.json()["user_message"]["id"])
    assert {p.name: p.read_text(encoding="utf-8") for p in folder.iterdir()} == {
        "a_b__.txt": "файл 0", "_con.txt": "файл 1", "отчёт.txt": "файл 2", "отчёт (2).txt": "файл 3"}  # fmt: skip


# --- an autonomous run stopped while paused (2026-11-11, the user's word)


def of_run(events, kind, run_id):
    return [e for e in of_kind(events, kind) if e["payload"].get("conversation_id") == run_id]


def test_an_autonomous_run_stopped_while_paused_tells_the_window_it_ended(served):
    """The user pauses an autonomous run, then stops it. The run heard the stop between its steps and left without
    `chat.done` or `chat.error` - the only events that end an answer for the window: the chat stayed «busy» there
    until the window reconnected, and Enter in it was a «Стоп» to nothing. Now the window hears that it ended."""
    agent = Scripted("agent", [[PLAN]])
    served.app.state.gateway.register(agent)
    assert served.http.post("/v1/models/sync").status_code == 200
    body = {"goal": "Посчитать строки в README", "done_when": "число строк названо", "model_id": "agent/m",
            "autonomy": "plan", "project_ids": []}  # fmt: skip
    token = (data_paths().tokens / "app.token").read_text(encoding="utf-8")
    with window_listening(served, token) as (events, _links):
        holder = served.http.post("/v1/runs/autonomous", json=body).json()["id"]
        served.wait_approval()  # its plan waits for the user: it holds the graphics card
        paused = served.http.post("/v1/runs/autonomous", json=body).json()["id"]
        wait(lambda: served.http.get(f"/v1/runs/{paused}").json()["status"] == "queued")
        assert served.http.post(f"/v1/runs/{paused}/pause").status_code == 202  # paused before its first step
        assert served.http.post(f"/v1/runs/{holder}/cancel").json() == {"cancelled": True}
        wait(lambda: of_run(events, "chat.run_started", paused))  # the card is its now: it waits, paused
        assert served.http.post(f"/v1/runs/{paused}/cancel").json() == {"cancelled": True}
        done = wait(lambda: of_run(events, "chat.done", paused), timeout=10)
    assert len(done) == 1 and done[0]["payload"]["cancelled"] is True, done
    wait(lambda: served.http.get(f"/v1/runs/{paused}").json()["status"] == "cancelled")
    assert len(agent.prompts) == 1  # only the holder asked the model: the paused run was stopped before it did


# --- the hub stops while answers go on (2026-11-11, the user's word)


def errors_in(caplog):
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]


def test_a_claude_code_goal_cut_off_by_the_hub_stopping_goes_on_after_the_restart(live, caplog, monkeypatch):
    """The hub stops - closed from the window, or for an update - while Claude Code works a goal's turn. It killed
    the CLI and did not stop the turn: the turn failed («ended without an answer») and the goal went to «blocked»,
    or what it wrote came after the database had closed. Now the hub stops the turn as «Стоп» does, before the
    rest; the goal does not hear of it, and after the restart it goes on."""
    monkeypatch.setattr(claude_code, "_runnable", lambda path: cc.FAKE)  # the next hub finds the stand-in CLI too
    cid = cc.chat_with_project(live)
    cc.set_goal(live, cid, objective="hang on until the hub stops")
    wait(lambda: live.log.is_file() and len(live.log.read_text(encoding="utf-8").splitlines()) == 1)  # its turn
    with caplog.at_level(logging.ERROR):
        live.close()
    assert errors_in(caplog) == []
    after = cc.LiveHub()
    try:
        wait(lambda: len(live.log.read_text(encoding="utf-8").splitlines()) == 2, timeout=30)  # its next turn
        goal = after.http.get(f"/v1/conversations/{cid}/goal").json()["goal"]
        assert goal["status"] == "active", goal
        assert "The hub restarted" in json.loads(live.log.read_text(encoding="utf-8").splitlines()[1])["text"]
    finally:
        after.close()


def test_a_batch_the_hub_stopped_under_goes_on_after_the_restart(served, monkeypatch, caplog):
    """The agents' audit, #1: the hub's ordinary stop broke a coordinator's batch. The stop sets every answer's
    «Стоп», the coordinator's flag is its batch's too: a task still waiting for another wrote itself «cancelled», as
    at a person's stop, and the board of that moment became the answer to the coordinator's call. After the restart
    the running task was finished, the waiting one never ran, and the coordinator was told «the board is your call's
    result now» over the old board. Stage 61.5 promised the opposite; its tests set «the hub stopped» by hand. Here
    the hub really stops and another starts on the same data: the waiting task stays waiting, the call stays open,
    and after the restart the batch goes on to its end - the board that answers the call is the finished one."""
    from tests.test_agents import ByTask, batch

    provider = ByTask("cloudy", "cloud", {"Сделай дело": [[batch(
        ("a", "Писатель", "долго"), ("b", "Ревьюер", "потом", ["a"]))]]}, pause=30)  # fmt: skip
    the_next_hub_has(monkeypatch, provider)
    served.app.state.gateway.register(provider)
    assert served.http.post("/v1/models/sync").status_code == 200

    def profile(name, tools):
        body = {"name": name, "instructions": "Работаешь.", "model_id": "cloudy/echo", "mode": "ask", "tools": tools,
                "project_ids": [], "max_steps": 10}  # fmt: skip
        made = served.http.post("/v1/agents", json=body)
        assert made.status_code == 201, made.text
        return made.json()

    profile("Писатель", [])
    profile("Ревьюер", [])
    boss = profile("Координатор", ["delegate_tasks"])
    run_id = served.http.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай дело"}).json()["id"]
    wait(lambda: provider.active == 1)  # task a works, b waits for it
    with caplog.at_level(logging.ERROR):
        served.close()  # the hub's own stop: its lifespan, `release_waiting`, `ChatService.stop`
    assert errors_in(caplog) == []
    with closing(sqlite3.connect(data_paths().db)) as conn:
        board = conn.execute("SELECT task_id, status FROM delegated_tasks ORDER BY task_id").fetchall()
        answered = conn.execute("SELECT COUNT(*) FROM messages WHERE conversation_id = ? AND role = 'tool'",
                                (run_id,)).fetchone()[0]  # fmt: skip
        runs = dict(conn.execute("SELECT conversation_id, status FROM agent_runs").fetchall())
    assert board == [("a", "running"), ("b", "pending")]  # the old code: b «cancelled»
    assert answered == 0  # the old code: the call answered with «2 tasks: 1 cancelled, 1 running»
    assert runs[run_id] == "running"

    provider.pause = 0.05
    after = cc.LiveHub()
    try:
        wait(lambda: after.http.get(f"/v1/runs/{run_id}").json()["status"] in ("done", "error", "cancelled"),
             timeout=30)  # fmt: skip
        assert after.http.get(f"/v1/runs/{run_id}").json()["status"] == "done"
        tasks = {t["task_id"]: t for t in after.http.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]}
        assert {k: t["status"] for k, t in tasks.items()} == {"a": "done", "b": "done"}
        later = next(task for _, task in provider.started if task.startswith("потом"))
        assert "[a] «Писатель»:\nответ: долго" in later  # b began after a, with what a found
        said = [b for m in after.http.get(f"/v1/conversations/{run_id}").json()["messages"] if m["role"] == "tool"
                for b in m["content"]]  # fmt: skip
        assert [(b["id"], b["error"]) for b in said] == [("b1", False)]
        assert said[0]["output"].startswith("2 tasks: 2 done.")
    finally:
        after.close()


def test_a_task_given_to_one_agent_is_waited_for_after_the_restart(served, monkeypatch, caplog):
    """The agents' audit, #5: a coordinator's delegate_task - one task for one agent - across a hub's stop. The stop
    answered the call with «agent «X» running» (an error), and after the restart both runs went on apart: the
    sub-run finished its work with nobody waiting for it, the coordinator was told «the hub restarted, look where you
    stopped» and gave the same task again - done twice, paid twice. Now the call stays open at the stop, and after
    the restart the coordinator waits for its sub-run's end and gets its answer as the call's result. The hub really
    stops, another starts on the same data."""
    from tests.test_agents import ByTask, delegate

    provider = ByTask("cloudy", "cloud", {"Сделай дело": [[delegate("Писатель", "долго")]]}, pause=30)
    the_next_hub_has(monkeypatch, provider)
    served.app.state.gateway.register(provider)
    assert served.http.post("/v1/models/sync").status_code == 200

    def profile(name, tools):
        body = {"name": name, "instructions": "Работаешь.", "model_id": "cloudy/echo", "mode": "ask", "tools": tools,
                "project_ids": [], "max_steps": 10}  # fmt: skip
        made = served.http.post("/v1/agents", json=body)
        assert made.status_code == 201, made.text
        return made.json()

    profile("Писатель", [])
    boss = profile("Координатор", ["delegate_task"])
    run_id = served.http.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай дело"}).json()["id"]
    wait(lambda: provider.active == 1)  # the sub-run works, the coordinator waits for it
    with caplog.at_level(logging.ERROR):
        served.close()
    assert errors_in(caplog) == []
    with closing(sqlite3.connect(data_paths().db)) as conn:
        answered = conn.execute("SELECT COUNT(*) FROM messages WHERE conversation_id = ? AND role = 'tool'",
                                (run_id,)).fetchone()[0]  # fmt: skip
        runs = conn.execute("SELECT parent_run IS NOT NULL, status FROM agent_runs ORDER BY created_at").fetchall()
    assert answered == 0  # the old code: answered «agent «Писатель» running», an error
    assert runs == [(0, "running"), (1, "running")]

    provider.pause = 0.05
    after = cc.LiveHub()
    try:
        wait(lambda: after.http.get(f"/v1/runs/{run_id}").json()["status"] in ("done", "error", "cancelled"),
             timeout=30)  # fmt: skip
        assert after.http.get(f"/v1/runs/{run_id}").json()["status"] == "done"
        (child,) = [r for r in after.http.get("/v1/runs").json()["runs"] if r["parent_run"] == run_id]
        assert child["status"] == "done"  # one sub-run: the task was not given again
        said = [b for m in after.http.get(f"/v1/conversations/{run_id}").json()["messages"] if m["role"] == "tool"
                for b in m["content"]]  # fmt: skip
        assert [(b["id"], b["error"], b["output"]) for b in said] == [
            ("d1", False, "agent «Писатель» finished. Its answer:\nответ: долго")]  # fmt: skip
        told = [m["content"] for m in provider.calls[-1][1] if m["role"] == "user"][-1]
        assert "its answer is your delegate_task call's result now" in told
    finally:
        after.close()


CHECKED = ("import pathlib, sys, time\n"
           "here = pathlib.Path(sys.argv[1])\n"
           "if (here / 'pass').exists():\n"
           "    sys.exit(0)\n"
           "count = here / 'count'\n"
           "n = int(count.read_text()) + 1 if count.exists() else 1\n"
           "count.write_text(str(n))\n"
           "if n >= 3:  # the last round's check: it works till the test lets it end\n"
           "    (here / f'held{n}.txt').write_text('held')\n"
           "    until = time.monotonic() + 60\n"
           "    while not (here / f'go{n}').exists() and time.monotonic() < until:\n"
           "        time.sleep(0.05)\n"
           "sys.exit(1)\n")  # fmt: skip


def test_a_tasks_check_the_hub_stopped_under_gives_no_verdict(served, repo, tmp_path, monkeypatch, caplog):
    """«План исправлений мелочей» A5 (A6): the hub stopped while a coordinator's task was being checked at its last
    round. The check went on through the stop, failed (its command cut short, or ended as the hub closed) and wrote
    the task's final «к человеку» - and after the restart the task that waited for it was «skipped». Now a check that
    ends while the hub stops says nothing: the task stays «checking» and is checked again after the restart. And a
    batch going on after a restart, stopped again in its check, is let go before the database closes (`stopping`).
    The hub really stops, the next starts on the same data."""
    from hub import agents as hub_agents
    from tests.test_agents import ByTask, batch

    (tmp_path / "check.py").write_bytes(CHECKED.encode())
    command = tc.shell(f"& '{sys.executable}' '{tmp_path / 'check.py'}' '{tmp_path}'",
                       f"'{sys.executable}' '{tmp_path / 'check.py'}' '{tmp_path}'")  # fmt: skip
    provider = ByTask("fake", "local", {"Сделай дело": [[batch(
        ("d", "Правщик", "Сделай", [], [{"command": command}]), ("e", "Правщик", "Потом", ["d"]))]]},
        pause=0.05)  # fmt: skip
    the_next_hub_has(monkeypatch, provider)
    served.app.state.gateway.register(provider)
    assert served.http.post("/v1/models/sync").status_code == 200
    pid = served.http.post("/v1/projects", json={"path": str(repo)}).json()["id"]

    def profile(name, tools, projects):
        body = {"name": name, "instructions": "Работаешь.", "model_id": "fake/echo", "mode": "ask", "tools": tools,
                "project_ids": projects, "max_steps": 10}  # fmt: skip
        made = served.http.post("/v1/agents", json=body)
        assert made.status_code == 201, made.text
        return made.json()

    profile("Правщик", ["read_file"], [pid])
    boss = profile("Координатор", ["delegate_tasks"], [])
    run_id = served.http.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай дело"}).json()["id"]
    card = served.wait_approval()  # the batch's checks are the user's to allow
    served.http.post(f"/v1/approvals/{card['id']}", json={"allow": True})
    wait(lambda: (tmp_path / "held3.txt").exists(), timeout=60)  # its last round's check works
    stop = threading.Thread(target=served.close)
    with caplog.at_level(logging.ERROR):
        stop.start()
        wait(lambda: served.app.state.chat.stopping, timeout=30)
        (tmp_path / "go3").write_bytes(b"")  # the check ends - failed - while the hub stops
        stop.join(60)

    def board():
        with closing(sqlite3.connect(data_paths().db)) as conn:
            return conn.execute("SELECT task_id, status, rounds FROM delegated_tasks ORDER BY task_id").fetchall()

    assert board() == [("d", "checking", 3), ("e", "pending", 0)]  # the old code: d «escalated»
    monkeypatch.setattr(hub_agents, "STOP_WAIT_S", 1.0)  # what of a batch going on is at work: cut off soon
    after = cc.LiveHub()  # the batch goes on: d checked again - and the hub stops again in that check
    try:
        wait(lambda: (tmp_path / "held4.txt").exists(), timeout=60)
    finally:
        with caplog.at_level(logging.ERROR):
            after.close()
        (tmp_path / "go4").write_bytes(b"")
    assert errors_in(caplog) == []
    assert board() == [("d", "checking", 3), ("e", "pending", 0)]

    (tmp_path / "pass").write_bytes(b"")
    last = cc.LiveHub()
    try:
        wait(lambda: last.http.get(f"/v1/runs/{run_id}").json()["status"] in ("done", "error", "cancelled"),
             timeout=60)  # fmt: skip
        tasks = {t["task_id"]: t["status"] for t in last.http.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]}
        assert tasks == {"d": "done", "e": "done"}  # the old code: d «escalated», e «skipped»
    finally:
        last.close()


def test_the_persons_word_to_a_task_outlives_a_restart(served, monkeypatch):
    """«План исправлений мелочей» A8 (A9): what the person writes to a running task is read before its next step - and
    was kept in the hub's memory only. The person wrote, the hub stopped (closed, an update) before the task's next
    step, and after the restart the task went on without the word. Now it is kept in the database (073) till the task
    reads it. The hub really stops, the next starts on the same data."""

    class Waits(Scripted):
        """Its first request waits - the person writes and the hub stops there; then it reports."""

        def __init__(self):
            super().__init__("agent", [[("finish", {"summary": "Посчитано.", "goal_met": False})]])
            self.waiting = threading.Event()

        async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
            if not self.prompts:
                self.prompts.append(messages)
                self.waiting.set()
                while not cancel.is_set():
                    await asyncio.sleep(0.02)
                return
            async for event in super().stream_chat(model_ref, messages, effort, cancel, tools):
                yield event

    agent = Waits()
    the_next_hub_has(monkeypatch, agent)
    served.app.state.gateway.register(agent)
    assert served.http.post("/v1/models/sync").status_code == 200
    body = {"goal": "Посчитать строки в README", "done_when": "число строк названо", "model_id": "agent/m",
            "autonomy": "free", "project_ids": []}  # fmt: skip
    run_id = served.http.post("/v1/runs/autonomous", json=body).json()["id"]
    assert agent.waiting.wait(20)
    written = served.http.post(f"/v1/runs/{run_id}/message", json={"text": "Считай только непустые строки"})
    assert written.json() == {"noted": True}
    served.close()

    after = cc.LiveHub()
    try:
        wait(lambda: after.http.get(f"/v1/runs/{run_id}").json()["status"] in ("done", "error", "cancelled"),
             timeout=30)  # fmt: skip
        heard = [m["content"] for m in agent.prompts[-1] if m["role"] == "user"]
        assert len(agent.prompts) > 1 and any("Считай только непустые строки" in str(h) for h in heard), heard
    finally:
        after.close()


def test_a_paused_task_is_paused_still_after_the_restart(served, monkeypatch):
    """The agents' audit, #8: an autonomous task's pause lived in the hub's memory only. The user paused a task and
    closed AFO (or an update restarted the hub): at the next start the task went on by itself, as any run under way -
    with nobody having said «Продолжить». Now the pause is kept with the run: after the restart the task waits,
    is shown paused, and goes on at the user's word. The hub really stops, another starts on the same data."""

    class Waits(Scripted):
        """Its first request waits - the task is paused and the hub stops there; then it plans and finishes."""

        def __init__(self):
            super().__init__("agent", [[PLAN], [("finish", {"summary": "Посчитано.", "goal_met": True})]])
            self.waiting = threading.Event()

        async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
            if not self.prompts:
                self.prompts.append(messages)
                self.waiting.set()
                while not cancel.is_set():
                    await asyncio.sleep(0.02)
                return
            async for event in super().stream_chat(model_ref, messages, effort, cancel, tools):
                yield event

    agent = Waits()
    the_next_hub_has(monkeypatch, agent)
    served.app.state.gateway.register(agent)
    assert served.http.post("/v1/models/sync").status_code == 200
    body = {"goal": "Посчитать строки в README", "done_when": "число строк названо", "model_id": "agent/m",
            "autonomy": "free", "project_ids": []}  # fmt: skip
    run_id = served.http.post("/v1/runs/autonomous", json=body).json()["id"]
    assert agent.waiting.wait(20)
    assert served.http.post(f"/v1/runs/{run_id}/pause").status_code == 202
    served.close()

    def run(where):
        return where.http.get(f"/v1/runs/{run_id}").json()

    after = cc.LiveHub()
    try:
        wait(lambda: any(e["payload"]["resumed"] and e["payload"]["run"]["id"] == run_id for e in after.http.get(
            "/v1/feed", params={"types": "run.started"}).json()["events"]))  # fmt: skip
        time.sleep(1.0)  # under way again; the old code: it has planned and finished by now
        assert len(agent.prompts) == 1 and (run(after)["status"], run(after)["paused"]) == ("running", 1)
        assert after.http.get(f"/v1/runs/{run_id}/plan").json()["paused"] is True
        assert after.http.post(f"/v1/runs/{run_id}/resume").status_code == 202
        wait(lambda: run(after)["status"] in ("done", "error", "cancelled"), timeout=30)
        assert (run(after)["status"], run(after)["paused"]) == ("done", 0) and len(agent.prompts) > 1
    finally:
        after.close()


def the_next_hub_has(monkeypatch, *providers):
    """The hub started next in this test has these stand-in models from its start, as it has the real ones: its
    gateway is made inside its start, before `AgentRunner.start` lets the runs go on."""
    from hub import server as hub_server

    build = hub_server.build_default_gateway

    def with_them(*args, **kwargs):
        gateway = build(*args, **kwargs)
        for provider in providers:
            gateway.register(provider)
        return gateway

    monkeypatch.setattr(hub_server, "build_default_gateway", with_them)


def test_a_runs_limits_go_on_counting_after_the_hub_restarts(served, repo, monkeypatch):
    """The agents' audit, #10: a run the hub stopped in the middle of went on after the restart with its limits from
    zero, and what it had spent till the stop was written nowhere (`_record_end` left before the write). A run with a
    limit of four steps, stopped after two, made four more. Now its steps and money till the stop are kept, and it
    goes on within what is left. The hub really stops, another starts on the same data."""

    class Reading:
        """Reads a file at every request; at its third it waits - the hub stops there - and then reads on."""

        name = "reader"

        def __init__(self):
            self.models = [Model("reader/m", "reader", "m", "Reader", "local", {}, {"input": 1000.0,
                                                                                     "output": 1000.0})]  # fmt: skip
            self.asked = 0
            self.waiting = threading.Event()
            self.hold = True

        async def list_models(self):
            return self.models

        async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
            self.asked += 1
            if self.asked == 3 and self.hold:
                self.waiting.set()
                while not cancel.is_set():
                    await asyncio.sleep(0.02)
                return
            call = {"id": f"r{self.asked}", "name": "read_file", "input": {"project": "proj", "path": "README.md"}}
            yield StreamEvent("end", usage={"input_tokens": 10, "output_tokens": 2}, stop_reason="tool_use",
                              tool_calls=[call])  # fmt: skip

    reader = Reading()
    the_next_hub_has(monkeypatch, reader)
    served.app.state.gateway.register(reader)
    assert served.http.post("/v1/models/sync").status_code == 200
    pid = served.http.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    body = {"name": "Читатель", "instructions": "Читаешь.", "model_id": "reader/m", "mode": "ask",
            "tools": ["read_file"], "project_ids": [pid], "max_steps": 4}  # fmt: skip
    made = served.http.post("/v1/agents", json=body).json()
    run_id = served.http.post(f"/v1/agents/{made['id']}/runs", json={"task": "читай"}).json()["id"]
    assert reader.waiting.wait(20)  # two steps made, its third request waits
    served.close()
    with closing(sqlite3.connect(data_paths().db)) as conn:
        kept = conn.execute("SELECT status, steps, cost_usd, seconds FROM agent_runs WHERE conversation_id = ?",
                            (run_id,)).fetchone()  # fmt: skip
    # its steps are its turns of tools, as its limit counts them (A10: they were its requests, the stopped one too - 3)
    assert kept[0] == "running" and kept[1] == 2 and kept[2] == pytest.approx(0.024)  # the old code: 0 and 0.0
    assert kept[3] > 0  # ... and how long it worked (#9: its minutes are the task's too)

    reader.hold = False
    after = cc.LiveHub()
    try:
        wait(lambda: after.http.get(f"/v1/runs/{run_id}").json()["status"] in ("done", "error", "cancelled"),
             timeout=30)  # fmt: skip
        run = after.http.get(f"/v1/runs/{run_id}").json()
        assert (run["status"], run["detail"]) == ("error", "the step limit (4) was reached")
        steps = [m for m in after.http.get(f"/v1/conversations/{run_id}").json()["messages"] if m["role"] == "tool"]
        done = [m for m in steps if not m["content"][0]["error"]]
        assert len(done) == 4  # two before the stop, two after it; the old code: two and four
        assert run["steps"] == len(steps)  # A10: the turns of tools its limit counted
    finally:
        after.close()


def test_an_agents_run_cut_off_by_the_hub_stopping_is_left_to_go_on(served, caplog):
    """A run the hub was running when it stopped goes on after the restart (AgentRunner.start), so the hub's stop
    must not end it as the user's «Стоп» does. It never ended it only because its end came after the database had
    closed - with errors in the log. Now the hub stops its answer first and leaves the run as it was."""
    worker = Gated("agent", ["Готово."])
    worker.gate.clear()  # its answer waits
    served.app.state.gateway.register(worker)
    assert served.http.post("/v1/models/sync").status_code == 200
    body = {"name": "Ждун", "instructions": "Работаешь.", "model_id": "agent/m", "mode": "ask",
            "tools": ["read_file"], "project_ids": [], "max_steps": 10}  # fmt: skip
    made = served.http.post("/v1/agents", json=body).json()
    run_id = served.http.post(f"/v1/agents/{made['id']}/runs", json={"task": "долгая задача"}).json()["id"]
    assert worker.waiting.wait(10)  # its model is answering
    with caplog.at_level(logging.ERROR):
        served.close()
    assert errors_in(caplog) == []
    with closing(sqlite3.connect(data_paths().db)) as conn:
        row = conn.execute("SELECT status, ended_at FROM agent_runs WHERE conversation_id = ?", (run_id,)).fetchone()
    assert row == ("running", None)


def test_a_goal_checking_its_turn_while_the_hub_stops_is_not_blocked(served, repo):
    """A turn ends just before the hub stops, and its goal checks it meanwhile. The check found work left and
    started the next turn, which the stopping hub refused - and the goal went to «blocked», waiting for the human
    after the restart. Now a turn the stopping hub refuses leaves the goal at work: it goes on after the restart."""
    served.app.state.gateway.register(Scripted("agent", ["Ещё не готово."]))
    assert served.http.post("/v1/models/sync").status_code == 200
    pid = served.http.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    cid = served.http.post("/v1/conversations", json={}).json()["id"]
    assert served.http.put(f"/v1/conversations/{cid}/projects", json={"project_ids": [pid]}).status_code == 200
    body = {"objective": "Дождаться проверки", "model_id": "agent/m",
            "criteria": [{"command": tc.shell("Start-Sleep -Seconds 5; exit 1", "sleep 5; exit 1")}]}  # fmt: skip
    assert served.http.put(f"/v1/conversations/{cid}/goal", json=body).status_code == 201
    wait(lambda: served.http.get(f"/v1/conversations/{cid}/goal").json()["checking"])  # its first turn is checked
    served.close()
    with closing(sqlite3.connect(data_paths().db)) as conn:
        status, detail = conn.execute("SELECT status, detail FROM goals WHERE conversation_id = ?", (cid,)).fetchone()
    assert status == "active", detail


FIRST = ("import pathlib, sys, time\n"
         "here = pathlib.Path(sys.argv[1])\n"
         "if (here / 'pass').exists():\n"
         "    sys.exit(0)\n"
         "(here / 'began').write_text('1')\n"
         "until = time.monotonic() + 60\n"
         "while not (here / 'go').exists() and time.monotonic() < until:  # it works till the test lets it end\n"
         "    time.sleep(0.05)\n"
         "sys.exit(1)\n")  # fmt: skip
SECOND = ("import pathlib, sys\n"
          "runs = pathlib.Path(sys.argv[1]) / 'second'\n"
          "runs.write_text(str(int(runs.read_text()) + 1 if runs.exists() else 1))\n")  # fmt: skip


def test_a_goals_check_the_hub_stopped_under_gives_no_verdict_and_goes_on_after_the_restart(served, repo, tmp_path,
                                                                                             monkeypatch):  # fmt: skip
    """«Доделки» П5 (problem 155), a chat's goal as a coordinator's task after A5: the hub stopped while the goal's
    check ran a command. The check went on through the stop - its next command was started, and what the cut check
    found was kept as the goal's check, «INCOMPLETE». Now, once the hub stops, no next command starts, and a check
    that ends meanwhile gives no verdict: no check kept, the goal at work as it was. After the restart the goal goes
    on - (problem 156, Ф5) with the check of the turn it was checking, not with a new turn: it got a new turn, «The
    hub restarted», and that spent one of its limit on work already done. The hub really stops, the next starts on
    the same data."""
    (tmp_path / "first.py").write_bytes(FIRST.encode())
    (tmp_path / "second.py").write_bytes(SECOND.encode())
    commands = [tc.shell(f"& '{sys.executable}' '{tmp_path / name}' '{tmp_path}'",
                         f"'{sys.executable}' '{tmp_path / name}' '{tmp_path}'")
                for name in ("first.py", "second.py")]  # fmt: skip
    agent = Scripted("agent", ["Ещё не готово."])
    the_next_hub_has(monkeypatch, agent)
    served.app.state.gateway.register(agent)
    assert served.http.post("/v1/models/sync").status_code == 200
    pid = served.http.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    cid = served.http.post("/v1/conversations", json={}).json()["id"]
    assert served.http.put(f"/v1/conversations/{cid}/projects", json={"project_ids": [pid]}).status_code == 200
    body = {"objective": "Дождаться проверки", "model_id": "agent/m",
            "criteria": [{"command": command} for command in commands]}  # fmt: skip
    assert served.http.put(f"/v1/conversations/{cid}/goal", json=body).status_code == 201
    wait(lambda: (tmp_path / "began").exists(), timeout=60)  # its first turn's check runs its first command
    stop = threading.Thread(target=served.close)
    stop.start()
    wait(lambda: served.app.state.chat.stopping, timeout=30)
    (tmp_path / "go").write_bytes(b"")  # the command ends - failed - while the hub stops
    stop.join(60)

    def goal_and_checks():
        with closing(sqlite3.connect(data_paths().db)) as conn:
            goal = conn.execute("SELECT id, status, detail, turns_used FROM goals WHERE conversation_id = ?",
                                (cid,)).fetchone()  # fmt: skip
            kept = conn.execute("SELECT route, verdict, turn FROM goal_checks WHERE goal_id = ? ORDER BY id",
                                (goal[0],)).fetchall()  # fmt: skip
        return goal[1:], kept

    status, kept = goal_and_checks()
    assert status[0] == "active" and status[2] == 1, status
    assert kept == [], kept  # the old code: the cut check kept, «INCOMPLETE»
    assert not (tmp_path / "second").exists()  # the old code: its next command started as the hub stopped
    turns = len(agent.prompts)

    (tmp_path / "pass").write_bytes(b"")
    after = cc.LiveHub()  # the goal goes on: the check of its turn, again
    try:
        wait(lambda: after.http.get(f"/v1/conversations/{cid}/goal").json()["goal"]["status"] != "active",
             timeout=60)  # fmt: skip
    finally:
        after.close()
    status, kept = goal_and_checks()
    assert status[0] == "achieved" and kept == [("achieved", "ACHIEVED", 1)], (status, kept)
    assert status[2] == 1, status  # the old code: 2 - a new turn, and that turn's check
    assert len(agent.prompts) == turns  # the old code: one more - «The hub restarted»
    assert (tmp_path / "second").read_text() == "1"


# --- the hub's own stop lets go of what its requests wait for (the audit of internal errors, ВО43)

STOPPING = "nobody answered: the hub is stopping"  # hub.approvals.STOPPING, as whoever asked reads it
HEARD_STOPPING = {"behavior": "deny", "message": f"not done: the user said no - {STOPPING}"}
BUILD = {"command": "node build.js", "description": "build it"}


def asked_as_claude_code(tmp_path, base, token, tool, data):
    """approval_prompt asked over HTTP the way the stand-in CLI asks it (tests/fake_claude.py), by a client's own
    session, in a thread: the list gets what it heard - the verdict, or the error when the hub went without one."""
    config = tmp_path / "outside-mcp.json"
    server = {"url": f"{base}/mcp", "headers": {"Authorization": f"Bearer {token}"}}
    config.write_text(json.dumps({"mcpServers": {claude_code.SERVER: server}}), encoding="utf-8")
    heard = []

    def ask():
        try:
            heard.append(fake_claude.ask_permission(str(config), claude_code.PERMISSION_TOOL, tool, data))
        except Exception as exc:
            heard.append(exc)

    thread = threading.Thread(target=ask, daemon=True)
    thread.start()
    return heard, thread


def test_shutdown_lets_go_of_the_cards_and_questions_its_requests_wait_for(live, tmp_path, caplog):
    """ВО43: POST /v1/shutdown only told the server to exit, and uvicorn waits for the requests in work - Claude
    Code's approval_prompt waits for a person up to a day, its AskUserQuestion as long: the hub stopped listening and
    stayed, its cards pending. Now the stop lets them go first: the answers end as by «Стоп», the open cards and
    questions expire - whoever asked hears a «no» that says the hub is stopping - and the server ends in seconds."""
    server = live.server
    live.app.state.request_shutdown = lambda: setattr(server, "should_exit", True)  # as `python -m hub` sets it
    editing = cc.chat_with_project(live)
    cc.send(live, editing, "edit notes.txt")  # Claude Code's turn: waits for its card
    asking = live.http.post("/v1/conversations", json={}).json()["id"]
    cc.send(live, asking, "a question please")  # another's: waits for an answer to its question
    token = (data_paths().tokens / "app.token").read_text(encoding="utf-8")
    base = f"http://127.0.0.1:{server.config.port}"
    heard, outside = asked_as_claude_code(tmp_path, base, token, "PowerShell", BUILD)  # a client's own session
    wait(lambda: len(live.http.get("/v1/approvals").json()["approvals"]) == 2)
    question = wait(lambda: live.http.get(f"/v1/conversations/{asking}/questions").json()["questions"])[0]
    began = time.monotonic()
    with caplog.at_level(logging.ERROR):
        assert live.http.post("/v1/shutdown").status_code == 202
        live.thread.join(20)
    took = time.monotonic() - began
    assert not live.thread.is_alive(), f"{took:.0f} s after /v1/shutdown the hub still runs: its requests wait"
    assert errors_in(caplog) == []
    outside.join(10)
    assert heard == [HEARD_STOPPING]
    with closing(sqlite3.connect(data_paths().db)) as conn:
        cards = dict(conn.execute("SELECT tool, status || ': ' || comment FROM approvals"))
        asked = conn.execute("SELECT status FROM run_questions WHERE id = ?", (question["id"],)).fetchone()[0]
    assert cards == {"Edit": f"expired: {STOPPING}", "PowerShell": f"expired: {STOPPING}"}
    assert asked == "expired"


def lives(pid: int) -> bool:
    """The process runs: one that has ended and whose end the test has not collected yet (a zombie - a Mac's, not
    Windows') does not (M1.7)."""
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


def test_stop_waits_for_the_hubs_process_to_end_and_the_next_hub_starts(isolated_data_dir, tmp_path):
    """ВО43, the real processes: a client's approval_prompt waits for a person, `python -m hub stop` asks the hub to
    stop. It said «Хаб остановлен» as soon as /v1/health went silent, while the process lived on with the card - and
    with hub.lock, so the next hub left at once. Now the hub ends in seconds, the command waits for its process to
    end and its lock to be free, and the next hub starts."""
    port = cc.free_port()
    env = {**os.environ, PORT_ENV: str(port), LLAMA_SWAP_URL_ENV: "http://127.0.0.1:9"}  # with the tests' isolation
    base, database = f"http://127.0.0.1:{port}", isolated_data_dir / "hub.db"
    first, second = subprocess.Popen([sys.executable, "-m", "hub"], cwd=PROJECT_ROOT, env=env), None
    try:
        assert ep.wait_healthy(port)["status"] == "ok"
        token = (isolated_data_dir / "tokens" / "app.token").read_text(encoding="utf-8")
        auth = {"Authorization": f"Bearer {token}"}
        pid = json.loads((isolated_data_dir / "hub.json").read_text(encoding="utf-8"))["pid"]
        heard, outside = asked_as_claude_code(tmp_path, base, token, "PowerShell", BUILD)
        wait(lambda: httpx.get(f"{base}/v1/approvals", headers=auth, timeout=10).json()["approvals"])
        began = time.monotonic()
        stopped = ep.run(env, "hub", "stop", timeout=90)
        took = time.monotonic() - began
        assert stopped.returncode == 0 and "Хаб остановлен" in stopped.stdout, stopped.stderr
        with closing(sqlite3.connect(database)) as conn:
            card = conn.execute("SELECT status FROM approvals").fetchone()[0]
        assert not lives(pid), (
            f"«Хаб остановлен» was said {took:.1f} s after the stop was asked, and the hub's process still runs: "
            f"its card is {card}"
        )
        with InstanceLock(isolated_data_dir / "hub.lock"):  # free: the next hub may take it
            pass
        assert took < 15, f"the hub took {took:.1f} s to stop"
        assert first.wait(timeout=10) == 0
        outside.join(10)
        assert heard == [HEARD_STOPPING]
        second = subprocess.Popen([sys.executable, "-m", "hub"], cwd=PROJECT_ROOT, env=env)
        assert ep.wait_healthy(port)["status"] == "ok"  # where the first one listened
        assert httpx.get(f"{base}/v1/approvals", headers=auth, timeout=10).json()["approvals"] == []
        with closing(sqlite3.connect(database)) as conn:
            assert conn.execute("SELECT status, comment FROM approvals").fetchall() == [("expired", STOPPING)]
        # a request the stop has nothing to let go of - half of it came, the rest never does: the server gives its
        # requests a few seconds and cuts it off (without a limit this one, too, held the hub for as long as it liked)
        half = (f"POST /v1/conversations HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nAuthorization: Bearer {token}\r\n"
                "Content-Type: application/json\r\nContent-Length: 64\r\n\r\n{")  # fmt: skip
        with socket.create_connection(("127.0.0.1", port), timeout=10) as unfinished:
            unfinished.sendall(half.encode())
            began = time.monotonic()
            again = ep.run(env, "hub", "stop", timeout=90)
            cut = time.monotonic() - began
            assert again.returncode == 0, again.stderr
            assert second.wait(timeout=10) == 0
        said = (isolated_data_dir / "logs" / "hub.log").read_text(encoding="utf-8")
        assert "timeout graceful shutdown exceeded" in said, "the request was not in work when the hub stopped"
        assert cut < 15, f"the hub took {cut:.1f} s to stop with a request that never ends"
    finally:
        for process in (first, second):
            if process is not None and process.poll() is None:
                ep.stop_tree(process)


def test_an_answer_afo_stopped_in_all_at_once_is_kept_broken_off_and_goes_on(isolated_data_dir, stalled):  # noqa: F811
    """П4 (the last part of problem 157, 2026-12-07): a chat's answer was stored only at its end - AFO stopped all at
    once in the middle of it (its process ended, the power went) lost it whole, and the question stayed with no answer
    and no word. Now what the model has written is kept as it comes, and the next hub stores it as the chat's answer,
    broken off: the window says AFO closed in the middle of it, and «Продолжить» writes it on. Two real hubs on one
    data folder, one after the other: the first one's process is ended from outside (TerminateProcess - no «Стоп», no
    end of the turn), its model's answer still going."""
    from app import presenter

    port = cc.free_port()
    env = {**os.environ, PORT_ENV: str(port), LLAMA_SWAP_URL_ENV: stalled.url}  # with the tests' isolation
    base, database = f"http://127.0.0.1:{port}", isolated_data_dir / "hub.db"

    def kept(cid):
        try:
            with closing(sqlite3.connect(database)) as conn:
                return conn.execute("SELECT text FROM answer_drafts WHERE conversation_id = ?", (cid,)).fetchall()
        except sqlite3.OperationalError:  # the old code: no such table - the answer waits for its end alone
            return []

    first, second = subprocess.Popen([sys.executable, "-m", "hub"], cwd=PROJECT_ROOT, env=env), None
    try:
        assert ep.wait_healthy(port)["status"] == "ok"
        token = (isolated_data_dir / "tokens" / "app.token").read_text(encoding="utf-8")
        http = httpx.Client(base_url=base, headers={"Authorization": f"Bearer {token}"}, timeout=30)
        assert http.post("/v1/models/sync").status_code == 200
        cid = http.post("/v1/conversations", json={}).json()["id"]
        body = {"content": "Расскажи длинно", "model_id": "llama-swap/coder"}
        assert http.post(f"/v1/conversations/{cid}/messages", json=body).status_code == 202
        deadline = time.monotonic() + 10
        while not kept(cid) and time.monotonic() < deadline:  # its first piece is kept at once
            time.sleep(0.05)
        first.kill()  # as the power going: nothing of the hub runs after this
        first.wait(timeout=10)
        http.close()

        second = subprocess.Popen([sys.executable, "-m", "hub"], cwd=PROJECT_ROOT, env=env)
        assert ep.wait_healthy(port)["status"] == "ok"
        http = httpx.Client(base_url=base, headers={"Authorization": f"Bearer {token}"}, timeout=30)
        messages = http.get(f"/v1/conversations/{cid}").json()["messages"]
        assert [m["role"] for m in messages] == ["user", "assistant"], messages  # the old code: the question alone
        answer = messages[-1]
        assert [b["text"] for b in answer["content"] if b["type"] == "text"] == [Stalled.PIECE]
        assert answer["model_id"] == "llama-swap/coder" and presenter.broken_off(answer["usage"])
        assert "ответ оборван: AFO закрылось посреди ответа" in presenter.answer_meta(answer["usage"])
        assert kept(cid) == []  # stored once: the next start finds nothing more

        # «Продолжить» writes it on: the same model, from where it stopped - «Стоп» keeps what came as going on from it
        assert http.post(f"/v1/conversations/{cid}/continue", json={}).status_code == 202
        deadline = time.monotonic() + 10
        while kept(cid) == [] and time.monotonic() < deadline:
            time.sleep(0.05)
        assert http.post(f"/v1/conversations/{cid}/cancel").json()["cancelled"] is True
        deadline = time.monotonic() + 10
        while len(messages) < 3 and time.monotonic() < deadline:
            time.sleep(0.1)
            messages = http.get(f"/v1/conversations/{cid}").json()["messages"]
        assert [m["role"] for m in messages] == ["user", "assistant", "assistant"], messages
        assert messages[-1]["content"][0].get("goes_on") == answer["id"]
        assert kept(cid) == []  # the answer stored: nothing of it is left kept
        http.close()
    finally:
        for process in (first, second):
            if process is not None and process.poll() is None:
                ep.stop_tree(process)


# --- tuning by hand meets a chat (42.4) ---


def test_a_chat_that_begins_stops_tuning_by_hand_and_it_goes_on_after(hub, setup, spec_server, monkeypatch):  # noqa: F811
    """42.4 × the chat: «Подобрать» by hand measures guessing ahead with llama-server past llama-swap; a chat that
    begins on the hub meanwhile (its answer held at a gate) would load a second model on the card - the measuring
    stops, the server is let go, nothing is written by its numbers; once the answer is done the model is measured
    again and the pick written."""
    from tests.test_tuning import line, speeds, stand_ins

    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    monkeypatch.setattr(gpu_card, "QUIET_S", 0.2)  # stopped, it is background work (48.9б2)
    speeds(spec_server, {"none": 40.0, "ngram-mod": 44.0}, load_s=1.5)
    tuner = hub.app.state.tuner

    def bench(command, progress):  # llama-bench: the config's own settings are the fastest
        return [line(True, "q8_0", 512, 16, pp=900), line(True, "q8_0", 512, 16, tg=40)]

    async def loads(model_id):
        return {"ok": True, "error": "", "seconds": 1.0}

    monkeypatch.setattr(tuner, "_run", bench)
    monkeypatch.setattr(tuner, "_check", loads)
    worker = use(hub, Gated("agent", ["Ответ."]))
    worker.gate.clear()
    assert hub.post("/v1/tune/big").status_code == 200
    wait(lambda: (spec_server / "launches.txt").exists(), timeout=30)
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    hub.post(f"/v1/conversations/{conv}/messages", json={"content": "привет", "model_id": "agent/m"})
    wait(lambda: hub.get("/v1/tune").json()["job"]["status"] == "waiting", timeout=30)
    assert "big" not in hub.get("/v1/tune").json()["results"] and not stand_ins(spec_server)
    worker.gate.set()  # the answer goes on and ends
    spec = wait(lambda: hub.get("/v1/tune").json()["results"].get("big", {}).get("spec"), timeout=60)
    assert spec["status"] == "better" and spec["kind"] == "ngram"
    assert lc.model_view(setup.read_text(encoding="utf-8"), "big")["spec"]["type"] == "ngram-mod"


# --- an install's trial meets a picture being drawn (47.1) ---


def test_an_installs_trial_picture_waits_while_the_hub_draws(installs, monkeypatch):  # noqa: F811
    """47.1 × the pictures: an install's trial picture loads its model into llama-swap, one model on the card - a
    picture the hub was drawing lost its model in the middle. Its files down, the install waits «ждёт пробного
    запуска» while pictures are drawn, as it waits for tuning and a chat's answer (34.4); its trial comes after."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["pictures"] = [DRAW, {**DRAW, "id": "best", "tier": "quality", "name": "Best"}]
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    monkeypatch.setattr(installs.app.state.installer, "machine", lambda: MACHINE)
    monkeypatch.setattr(installs.app.state.visual, "_machine", lambda: MACHINE)
    first = installs.post("/v1/install/pictures", json={"id": "draw"}).json()["job"]
    assert wait_for(installs, first["id"], "done", "failed")["status"] == "done"

    FakeLlamaSwap.held = held = threading.Event()
    try:
        picture = installs.post("/v1/visual/images", json={"prompt": "a fox", "model": "draw"}).json()["job"]
        wait(lambda: any(b.get("prompt") == "a fox" for b in FakeLlamaSwap.asked), timeout=10)  # being drawn
        job = installs.post("/v1/install/pictures", json={"id": "best"}).json()["job"]
        waiting = wait_for(installs, job["id"], "trialwait", "done", "failed")
        assert waiting["status"] == "trialwait", "its trial loaded «best» in the middle of the picture"
        assert waiting["percent"] == 100.0  # its files are down
        time.sleep(0.4)
        assert wait_for(installs, job["id"], "trialwait")
        assert "best" not in [b.get("model") for b in FakeLlamaSwap.asked]  # nothing loaded meanwhile
    finally:
        held.set()
    done = wait_for(installs, job["id"], "done", "failed")
    assert done["status"] == "done", done["error"]
    drawn = installs.get(f"/v1/visual/jobs/{picture['id']}").json()["job"]
    assert drawn["status"] == "done", drawn["error"]
    asked = [b.get("prompt") == "a fox" or b.get("model") for b in FakeLlamaSwap.asked]
    assert asked.index(True) < asked.index("best")  # the picture first, then the trial


def test_the_studio_stops_an_installs_trial_video_and_it_films_after_quiet(installs, monkeypatch):  # noqa: F811
    """Stage 48's review, finding 2: a Studio's video asked for while an install's trial wrote its config went at once
    and loaded its model into llama-swap in place of the trial's («пробное видео не вышло», the block withdrawn). The
    trial holds the card from its checks on: the config is written whole while the Studio's video waits «в очереди».
    48.9в: then the Studio - the person's, before a trial - stops the trial instead of waiting for it to end: back to
    «ждёт пробного запуска», nothing failed; the Studio films, and the trial once the card has been still."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 0.5)
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["pictures"] = [DRAW, CLIP, {**CLIP, "id": "clip2", "name": "Clip two"}]
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    installer = installs.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: MACHINE)
    monkeypatch.setattr(installs.app.state.visual, "_machine", lambda: MACHINE)
    first = installs.post("/v1/install/pictures", json={"id": "clip"}).json()["job"]
    assert wait_for(installs, first["id"], "done", "failed")["status"] == "done"
    monkeypatch.setattr(FakeLlamaSwap, "video", [])

    entered, writing = threading.Event(), threading.Event()
    configure = installer._configure_pictures

    async def held(found):  # the trial's config being written - as long as the test says
        entered.set()
        await asyncio.to_thread(writing.wait, 30.0)
        return await configure(found)

    def studio(job_id):
        return installs.get(f"/v1/visual/jobs/{job_id}").json()["job"]["status"]

    monkeypatch.setattr(installer, "_configure_pictures", held)
    FakeLlamaSwap.filming = filming = threading.Event()
    try:
        job = installs.post("/v1/install/pictures", json={"id": "clip2"}).json()["job"]
        assert entered.wait(30.0)
        video = installs.post("/v1/visual/videos", json={"prompt": "a fox", "model": "clip"}).json()["job"]
        time.sleep(0.5)
        assert studio(video["id"]) == "queued", "the Studio's video went while the trial's config was written"
        writing.set()
        waiting = wait_for(installs, job["id"], "trialwait", "done", "failed", timeout=20)
        assert waiting["status"] == "trialwait" and not waiting["error"], "the trial went on before the Studio's video"
        wait(lambda: [v["path"] for v in FakeLlamaSwap.video] == ["/upstream/clip/sdcpp/v1/vid_gen"], timeout=20)
    finally:
        writing.set()
        filming.set()
    wait(lambda: studio(video["id"]) in ("done", "failed"), timeout=20)
    assert studio(video["id"]) == "done"
    assert wait_for(installs, job["id"], "done", "failed")["status"] == "done"
    paths = [v["path"] for v in FakeLlamaSwap.video]
    assert paths == ["/upstream/clip/sdcpp/v1/vid_gen", "/upstream/clip2/sdcpp/v1/vid_gen"]  # the Studio, the trial


def _chats(asked):
    return [b for b in asked if "messages" in b]


def test_a_chat_stops_an_installs_trial_video_and_the_trial_waits_for_a_chat(installs, monkeypatch):  # noqa: F811
    """Stage 48's review, finding 2б: a local chat's answer during a trial video went to llama-swap at once and swapped
    the trial's model out. The trial waits for a chat answering. 48.9в: a chat that begins while the trial films - the
    person's, before a trial - stops it: the engine's job cancelled, «ждёт пробного запуска», nothing failed; the chat
    waits only for that, with words, and answers before the trial films again - once the card has been still. And never
    the two waiting for each other."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 1.0)
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [DRAW, CLIP]}), encoding="utf-8")
    monkeypatch.setattr(installs.app.state.installer, "machine", lambda: MACHINE)
    monkeypatch.setattr(FakeLlamaSwap, "video", [])
    seen, publish = [], installs.app.state.bus.publish

    async def recorded(kind, payload=None, **kw):
        seen.append((kind, payload))
        return await publish(kind, payload, **kw)

    monkeypatch.setattr(installs.app.state.bus, "publish", recorded)

    def say(text):
        conv = installs.post("/v1/conversations", json={}).json()["id"]
        body = {"content": text, "model_id": "llama-swap/fast"}
        sent = installs.post(f"/v1/conversations/{conv}/messages", json=body)
        assert sent.status_code == 202, sent.text
        return conv

    def answered(conv):
        messages = installs.get(f"/v1/conversations/{conv}").json()["messages"]
        return any(m["role"] == "assistant" and "на связи" in json.dumps(m["content"], ensure_ascii=False)
                   for m in messages)  # fmt: skip

    FakeLlamaSwap.answering = answering = threading.Event()
    FakeLlamaSwap.filming = filming = threading.Event()
    try:
        first = say("привет")
        wait(lambda: len(_chats(FakeLlamaSwap.asked)) == 1, timeout=10)  # its answer comes: held at llama-swap
        job = installs.post("/v1/install/pictures", json={"id": "clip"}).json()["job"]
        assert wait_for(installs, job["id"], "trialwait", "trial", "done", "failed")["status"] == "trialwait"
        assert not FakeLlamaSwap.video  # the trial waits for the chat's answer
        answering.set()
        wait(lambda: answered(first), timeout=20)
        wait(lambda: FakeLlamaSwap.video, timeout=20)  # the trial films
        second = say("ещё раз")
        waiting = wait_for(installs, job["id"], "trialwait", "done", "failed", timeout=10)
        assert waiting["status"] == "trialwait" and not waiting["error"], "the chat waited for the whole trial"
        wait(lambda: answered(second), timeout=20)  # before the trial films again
        assert len(FakeLlamaSwap.video) == 1 and len(_chats(FakeLlamaSwap.asked)) == 2
        loading = [p["text"] for k, p in seen if k == "chat.loading" and p["conversation_id"] == second]
        assert loading and "пробный запуск" in loading[0]
    finally:
        answering.set()
        filming.set()
    assert wait_for(installs, job["id"], "done", "failed")["status"] == "done"
    assert len(FakeLlamaSwap.video) == 2  # filmed again


def test_a_chat_models_trial_does_not_wait_for_itself(installs):  # noqa: F811
    """Stage 48's review, finding 2: a chat model's trial holds the card from the Studio, not from local chats - its own
    request goes through the llama-swap provider's gate (run_check) and would wait for itself. Within a time limit."""
    job = installs.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q4_K_M", "projector": False,
                                             "drive": "T"}).json()["job"]  # fmt: skip
    started = time.monotonic()
    done = wait_for(installs, job["id"], "done", "failed", timeout=20.0)
    assert done["status"] == "done", done["error"]
    assert time.monotonic() - started < 20.0 and done["trial"]["tries"][-1]["ok"]  # its request through the gate
    # the card is let go as the install's work ends, a moment after «done» is written - GitHub's Windows asked between
    # the two (M1.7)
    wait(lambda: not installs.app.state.card.holder, timeout=5.0)
    assert not installs.app.state.visual.holding


def test_a_chat_stops_a_chat_models_trial_and_it_waits_for_quiet(installs, monkeypatch):  # noqa: F811
    """48.9в (variant А, the user's word): a chat to another local model during a chat model's trial waited in
    llama-swap's queue for the trial's answer - or the trial for the chat's: its time swollen, past 300 s «не
    запустилась» and smaller settings for a sound model. By seniority the chat stops the trial: its question let go,
    back to «ждёт пробного запуска», no try written, its settings as they were. It goes on once the card has been
    still - not as soon as the chat ends, or the models go to and fro on each message."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 1.5)
    FakeLlamaSwap.answering = answering = threading.Event()
    try:
        spec = {"repo": "test/Tiny-GGUF", "quant": "Q4_K_M", "projector": False, "drive": "T"}
        job = installs.post("/v1/install", json=spec).json()["job"]
        wait(lambda: any(b.get("model") == "tiny-q4_k_m" for b in FakeLlamaSwap.asked), timeout=20)  # its question
        conv = installs.post("/v1/conversations", json={}).json()["id"]
        body = {"content": "привет", "model_id": "llama-swap/fast"}
        assert installs.post(f"/v1/conversations/{conv}/messages", json=body).status_code == 202
        waiting = wait_for(installs, job["id"], "trialwait", "done", "failed", timeout=10)
        assert waiting["status"] == "trialwait" and not waiting["error"], "the trial went on under the chat"
        assert not (waiting.get("trial") or {}).get("tries")  # nothing of it written
    finally:
        answering.set()
    wait(lambda: _answered(installs, conv) and not installs.app.state.card.asked, timeout=20)
    time.sleep(0.7)
    assert wait_for(installs, job["id"], "trialwait"), "the trial came back as soon as the chat ended"
    done = wait_for(installs, job["id"], "done", "failed", timeout=20)
    assert done["status"] == "done", done["error"]
    tries = done["trial"]["tries"]
    assert len(tries) == 1 and tries[0]["ok"] and tries[0]["context"] == waiting["plan"]["context"]  # not smaller


# --- one owner of the graphics card (48.9) ---


def _meanwhile(call):
    """`call` in a thread of its own - a request held at llama-swap; its answer, once it comes, in the list."""
    answered: list = []
    threading.Thread(target=lambda: answered.append(call()), daemon=True).start()
    return answered


def _cloud_chat(hub):  # noqa: F811
    """A cloud model's answer under way, held at its gate."""
    cloud = use(hub, Cloudy("sky", ["Облако отвечает."]))
    cloud.gate.clear()
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    sent = hub.post(f"/v1/conversations/{conv}/messages", json={"content": "привет", "model_id": "sky/m"})
    assert sent.status_code == 202, sent.text
    wait(cloud.waiting.is_set)
    return cloud


def test_tuning_waits_for_any_local_request_and_not_for_a_cloud_chat(installs, monkeypatch):  # noqa: F811
    """48.9а: tuning waited for `chat.busy` - the chats going on, cloud ones too, and nothing else. An outside client's
    request through /v1/openai to a local model was not seen (nor the editor's completion, nor «Проверить»): tuning
    unloaded the models and measured beside it. A cloud chat, which does not touch the card, kept it waiting. The
    llama-swap provider's gate counts the local requests now, with who asks; tuning waits for them, not the cloud."""
    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    tuner, card = installs.app.state.tuner, installs.app.state.card
    measured = []

    async def tune(model_id, *, automatic=False):  # what it measures is not this test's
        measured.append(model_id)
        return {"status": "same"}

    monkeypatch.setattr(tuner, "tune", tune)
    cloud = _cloud_chat(installs)
    try:
        installs.portal.call(tuner.request, "fast")
        wait(lambda: measured == ["fast"], timeout=5)  # a cloud chat is not on the card
    finally:
        cloud.gate.set()

    FakeLlamaSwap.answering = answering = threading.Event()
    try:
        body = {"model": "llama-swap/fast", "messages": [{"role": "user", "content": "привет"}]}
        answer = _meanwhile(lambda: installs.post("/v1/openai/chat/completions", json=body))
        wait(lambda: len(_chats(FakeLlamaSwap.asked)) == 1, timeout=10)  # held at llama-swap
        assert card.asked == {"openai": 1}
        installs.portal.call(tuner.request, "fast")
        time.sleep(0.5)
        assert measured == ["fast"] and tuner.job["status"] == "waiting", "tuning measured beside a local request"
    finally:
        answering.set()
    wait(lambda: answer and measured == ["fast", "fast"], timeout=10)
    assert answer[0].status_code == 200 and not card.asked


def test_an_installs_trial_waits_for_the_editors_completion_and_not_for_a_cloud_chat(installs, monkeypatch):  # noqa: F811
    """48.9а: an install's trial waited for the chats going on: a cloud chat kept it «ждёт пробного запуска» for
    nothing, and the editor's completion - fill in the middle through llama-swap's /upstream, past the gate - was not
    seen: the trial swapped its model out under it. The completion counts on the card as a whole, its trial after it."""
    cloud = _cloud_chat(installs)
    try:
        spec = {"repo": "test/Tiny-GGUF", "quant": "Q4_K_M", "projector": False, "drive": "T"}
        first = installs.post("/v1/install", json=spec).json()["job"]
        done = wait_for(installs, first["id"], "done", "failed", timeout=15.0)
        assert done["status"] == "done", done["error"]
    finally:
        cloud.gate.set()

    folder = installs.tmp / "project"
    folder.mkdir()
    pid = installs.post("/v1/projects", json={"path": str(folder)}).json()["id"]
    roles = {"model_id": "", "settings": {"roles": {"complete": "llama-swap/fast"}}}
    assert installs.put("/v1/model_settings", json=roles).status_code == 200
    monkeypatch.setattr(completion, "DEADLINE_S", 30.0)  # held longer than its 1.5 s: the test holds it
    FakeLlamaSwap.answering = answering = threading.Event()
    try:
        around = {"project_id": pid, "path": "app.py", "before": "def total(items):\n    return ", "after": "\n",
                  "load": True}  # fmt: skip
        completed = _meanwhile(lambda: installs.post("/v1/editor/complete", json=around))
        wait(lambda: any("input_prefix" in b for b in FakeLlamaSwap.asked), timeout=10)  # its /infill, held
        assert installs.app.state.card.asked == {"completion": 1}
        job = installs.post("/v1/install", json={**spec, "quant": "Q8_0"}).json()["job"]
        waiting = wait_for(installs, job["id"], "trialwait", "trial", "done", "failed", timeout=15.0)
        assert waiting["status"] == "trialwait", "its trial loaded the model under the editor's completion"
        time.sleep(0.4)
        assert wait_for(installs, job["id"], "trialwait")
        assert "tiny-q8_0" not in [b.get("model") for b in FakeLlamaSwap.asked]
    finally:
        answering.set()
    assert wait_for(installs, job["id"], "done", "failed")["status"] == "done"
    wait(lambda: completed, timeout=10)
    assert completed[0].status_code == 200 and not installs.app.state.card.asked


def _measuring(tuner, monkeypatch):
    """Tuning's measuring of «fast» as a stand-in: the first time until something stops it - `halted`, what had reached
    llama-swap by then -, then at once; `at` - when each began. Another model (an install's automatic tuning) - at
    once."""
    seen: dict = {"halted": None, "runs": 0, "at": []}

    async def measure(model_id):
        if model_id != "fast":
            return {"status": "same"}
        seen["runs"] += 1
        seen["at"].append(time.monotonic())
        deadline = time.monotonic() + 15
        while seen["runs"] == 1 and not tuner._halt.is_set() and time.monotonic() < deadline:
            await asyncio.sleep(0.02)
        if seen["runs"] == 1 and tuner._halt.is_set():
            seen["halted"] = list(FakeLlamaSwap.asked)
            raise tuning._Halted
        return {"status": "same"}

    monkeypatch.setattr(tuner, "_tune", measure)
    return seen


def _answered(hub, conv):  # noqa: F811
    messages = hub.get(f"/v1/conversations/{conv}").json()["messages"]
    return any(m["role"] == "assistant" and "на связи" in json.dumps(m["content"], ensure_ascii=False)
               for m in messages)  # fmt: skip


def test_a_local_request_stops_tuning_and_goes_once_it_lets_the_card_go(installs, monkeypatch):  # noqa: F811
    """48.9б1: tuning measured past the card - a chat that began meanwhile went to llama-swap at once and loaded its
    model beside llama-bench until tuning saw it (`_watch`, every WAIT_S) and let go. Tuning holds the card now
    (TUNE), from local requests too; a request - senior to it - stops it at the gate and goes once the card is let
    go, with words meanwhile. Not a result: the model is measured again after the chat."""
    monkeypatch.setattr(tuning, "WAIT_S", 0.5)
    monkeypatch.setattr(gpu_card, "QUIET_S", 0.2)  # stopped, it is background work (48.9б2)
    tuner = installs.app.state.tuner
    seen = _measuring(tuner, monkeypatch)
    installs.portal.call(tuner.request, "fast")
    wait(lambda: tuner.job.get("status") == "measuring", timeout=10)
    conv = installs.post("/v1/conversations", json={}).json()["id"]
    body = {"content": "привет", "model_id": "llama-swap/fast"}
    assert installs.post(f"/v1/conversations/{conv}/messages", json=body).status_code == 202
    wait(lambda: _answered(installs, conv), timeout=20)
    stopped = seen["halted"]
    assert stopped is not None and not _chats(stopped), "the chat's request went to llama-swap while tuning measured"
    wait(lambda: seen["runs"] == 2 and "fast" in tuner.results, timeout=20)  # measured again after it
    # the card let go once the tuning ends (its result is kept a moment before: the store, the window's news)
    wait(lambda: not installs.app.state.card.holder, timeout=5)


def test_the_studio_stops_tuning_and_tuning_waits_for_the_studio(installs, monkeypatch):  # noqa: F811
    """48.9б1 (finding 3): tuning did not know the Studio - while a picture was drawn the card looked quiet to it, and
    llama-bench measured beside sd-server, unloading every model; a picture asked for while it measured went at once.
    Tuning waits while the Studio holds the card; the Studio's job, senior, stops it and draws once it lets go."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [DRAW]}), encoding="utf-8")
    monkeypatch.setattr(installs.app.state.installer, "machine", lambda: MACHINE)
    monkeypatch.setattr(installs.app.state.visual, "_machine", lambda: MACHINE)
    first = installs.post("/v1/install/pictures", json={"id": "draw"}).json()["job"]
    assert wait_for(installs, first["id"], "done", "failed")["status"] == "done"
    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    monkeypatch.setattr(gpu_card, "QUIET_S", 0.1)  # the install's automatic tuning of «draw» goes by
    tuner = installs.app.state.tuner
    seen = _measuring(tuner, monkeypatch)

    def drawn(job):
        return installs.get(f"/v1/visual/jobs/{job['id']}").json()["job"]["status"]

    FakeLlamaSwap.held = held = threading.Event()
    try:
        fox = installs.post("/v1/visual/images", json={"prompt": "a fox", "model": "draw"}).json()["job"]
        wait(lambda: any(b.get("prompt") == "a fox" for b in FakeLlamaSwap.asked), timeout=10)  # being drawn
        installs.portal.call(tuner.request, "fast")
        time.sleep(0.5)
        assert seen["runs"] == 0 and tuner.job["status"] == "waiting", "tuning measured while the Studio drew"
    finally:
        held.set()
    wait(lambda: drawn(fox) == "done", timeout=10)
    wait(lambda: seen["runs"] == 1, timeout=10)  # after the picture
    cat = installs.post("/v1/visual/images", json={"prompt": "a cat", "model": "draw"}).json()["job"]
    wait(lambda: seen["halted"] is not None, timeout=10)
    assert not any(b.get("prompt") == "a cat" for b in seen["halted"]), "the Studio drew beside llama-bench"
    wait(lambda: drawn(cat) == "done", timeout=10)
    wait(lambda: seen["runs"] == 2 and "fast" in tuner.results, timeout=20)  # measured again after it


def test_tuning_a_chat_stopped_goes_on_after_quiet_not_at_once(installs, monkeypatch):  # noqa: F811
    """48.9б2: «Подобрать» stopped by a chat went back at once when the answer ended - unloading the chat's model
    before the person's next message, which loaded it again: models to and fro on each message (the user's word).
    Stopped, it is background work: it goes on once the card has been still for QUIET_S."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 1.5)
    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    tuner = installs.app.state.tuner
    seen = _measuring(tuner, monkeypatch)
    installs.portal.call(tuner.request, "fast")
    wait(lambda: seen["runs"] == 1, timeout=10)  # by hand: at once
    conv = installs.post("/v1/conversations", json={}).json()["id"]
    body = {"content": "привет", "model_id": "llama-swap/fast"}
    assert installs.post(f"/v1/conversations/{conv}/messages", json=body).status_code == 202
    wait(lambda: _answered(installs, conv) and not installs.app.state.card.asked, timeout=20)
    ended = time.monotonic()
    wait(lambda: seen["runs"] == 2, timeout=10)
    assert seen["at"][1] - ended >= 1.0, "stopped tuning went back at once after the chat"


def test_background_tuning_waits_for_a_game_and_not_for_a_download(installs, monkeypatch):  # noqa: F811
    """48.9б2: the quiet tuning waited for was the card's load and the installer's work. A game in its menu or paused
    loads the card little - tuning measured beside it; a download does not touch the card - tuning waited for it all
    the same. A game on the card (43.6 knows them) keeps background work waiting, a download does not."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 0.3)
    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    tuner, installer, state = installs.app.state.tuner, installs.app.state.installer, installs.app.state
    state.db.call(lambda conn: tuning.set_auto(conn, True))
    measured = []

    async def tune(model_id, *, automatic=False):  # what it measures is not this test's
        measured.append((model_id, installer.busy()))
        return {"status": "same"}

    monkeypatch.setattr(tuner, "tune", tune)
    state.status.latest = {**state.status.latest, "gpu": {**state.status.latest["gpu"], "util_pct": 3}}
    game = {
        "exe": r"C:\Games\Quest\quest.exe",
        "name": "quest.exe",
        "mib": 900.0,
        "where": "kept",
        "why": "game",
        "playing": True,
    }  # a game for the quiet (48.9б3): one 43.6 knows - in its menu now
    state.gpu.state = {**state.gpu.state, "programs": [game]}
    installs.portal.call(tuner.request, "fast", True)
    time.sleep(1.0)
    assert not measured and tuner.job["status"] == "waiting", "tuning measured beside a game"
    FakeHub.slow = 0.7  # a download goes on - seconds
    spec = {"repo": "test/Tiny-GGUF", "quant": "Q4_K_M", "projector": False, "drive": "T"}
    job = installs.post("/v1/install", json=spec).json()["job"]
    wait_for(installs, job["id"], "downloading")
    state.gpu.state = {**state.gpu.state, "programs": []}  # the game closed
    wait(lambda: measured, timeout=10)
    assert measured[0] == ("fast", True), "tuning waited for a download"
    FakeHub.slow = 0.0
    assert wait_for(installs, job["id"], "done", "failed")["status"] == "done"


def _on_card(exe: str, mib: float, busy_3d: float = 0.0) -> dict:
    return {"exe": exe, "name": exe.rsplit("\\", 1)[-1], "pids": [1], "mib": mib, "busy_3d": busy_3d}


# what 43.6 saw on the user's computer before 48.9е (2026-11-15): Epic's launcher, its helper and overlay - «game» by
# the folder's name, a few MiB, drawing nothing
EPIC = [_on_card(r"C:\Program Files (x86)\Epic Games\Epic Online Services\managedArtifacts\98bc04bc842e4906993fd6d6644f"
                 r"fb8d\EOSOverlayRenderer-Win64-Shipping.exe", 14.1),
        _on_card(r"C:\Program Files\Epic Games\Launcher\Engine\Binaries\Win64\EpicWebHelper.exe", 13.0),
        _on_card(r"C:\Program Files\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe",
                 35.2)]  # fmt: skip


@GRAPHICS
def test_a_launcher_does_not_break_the_quiet_a_known_game_paused_does(installs, monkeypatch):  # noqa: F811
    """48.9б3 (found before 48.9е): the quiet took any program 43.6 keeps on the card as a game for a game on the card -
    Epic's launcher, its helper and overlay are «game» by their folder («Epic Games») and drew nothing, and background
    work never went while the launcher was open, «Продолжить» neither. A game for the quiet is one Windows' Game Bar
    knows, or 43.6 remembers drawing - in its menu, paused, it is still one - or any program drawing 3D at BUSY_3D now;
    never AFO's own (its engines) nor Windows' compositor. 43.6's keeping a program on the card stays as it was."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 0.3)
    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    state = installs.app.state
    tuner, watcher = state.tuner, state.gpu
    state.db.call(lambda conn: tuning.set_auto(conn, True))
    measured = []

    async def tune(model_id, *, automatic=False):  # what it measures is not this test's; it ends as tuning does
        measured.append(model_id)
        tuner.job = {"status": "idle"}
        return {"status": "same"}

    monkeypatch.setattr(tuner, "tune", tune)
    seen: list = []
    windows_games: set = set()
    two = {
        "two": True,
        "power_saving": {"luid": "i", "name": "Intel"},
        "high_performance": {"luid": "n", "vendor": "nvidia"},
    }
    monkeypatch.setattr(watcher, "_choice", lambda: two)
    monkeypatch.setattr(watcher, "_adapters", lambda: [{"luid": "n", "vendor": "nvidia"}, {"luid": "i"}])
    monkeypatch.setattr(watcher, "_look", lambda luids: list(seen))
    monkeypatch.setattr(watcher, "_facts", lambda: {"games": set(windows_games), "game_folders": [],
                                                    "windows": "c:\\windows\\", "own": []})  # fmt: skip
    monkeypatch.setattr(watcher, "_own", lambda: {1})  # the programs here are AFO's own processes (after 45.5)

    def on_card(*programs) -> None:
        seen[:] = programs
        installs.portal.call(watcher.check)

    def tuned(model_id: str) -> bool:
        measured.clear()
        installs.portal.call(tuner.request, model_id, True)
        time.sleep(1.0)
        return bool(measured)

    on_card(*EPIC)
    assert {p["why"] for p in watcher.state["programs"]} == {"game"}  # 43.6 keeps them on the card, as before
    assert tuned("fast"), "Epic's launcher, drawing nothing, kept background work waiting"
    on_card(
        _on_card(r"C:\Riot Games\Riot Client\RiotClientServices.exe", 22.0),
        _on_card(r"C:\Program Files\Rockstar Games\Launcher\Launcher.exe", 41.0),
        _on_card(r"C:\Windows\System32\dwm.exe", 1130.0, busy_3d=40.0),  # Windows' compositor
        _on_card(r"D:\AI model\llama.cpp\b11899\llama-server.exe", 9000.0, busy_3d=80.0),  # AFO's own engine
    )
    assert tuned("big"), "another launcher, the compositor or AFO's engine kept background work waiting"

    hades = r"D:\SteamLibrary\steamapps\common\Hades II\Ship\Hades2.exe"
    windows_games.add(hades.lower())  # Game Bar knows it
    on_card(_on_card(hades, 2100.0))  # paused: drawing nothing
    assert not tuned("fast"), "a game Windows knows, paused, did not keep background work waiting"
    on_card()
    wait(lambda: measured == ["fast"], timeout=10)

    quest = r"E:\Games\Quest\quest.exe"
    installs.app.state.db.call(lambda conn: gpu_prefs._put(conn, gpu_prefs.GAMES_SETTING, [quest.lower()]))
    on_card(_on_card(quest, 900.0))  # 43.6 saw it drawing once; in its menu now
    assert not tuned("big"), "a game 43.6 remembers, in its menu, did not keep background work waiting"
    on_card(_on_card(r"C:\Tools\new-game.exe", 1500.0, busy_3d=60.0))  # one nobody knows yet, drawing now
    time.sleep(1.0)
    assert not measured, "a program drawing 3D now did not keep background work waiting"
    on_card()
    wait(lambda: measured == ["big"], timeout=10)


@GRAPHICS
def test_another_program_s_model_keeps_background_work_waiting_as_a_game_does(installs, monkeypatch):  # noqa: F811
    """Found at 45.5 (the stand; the user's word after it - «Ждать, как игру»): another program's model on the card -
    the person's own AFO on 8080 with gemma, 15,8 GB - was not seen by the card's queue: not a game, and its
    llama-server is named as AFO's engine. Strata's trial went beside it, Windows pushed gemma out and the answer
    broke off. Now a program that works on the card and is not AFO's own, holding 2 GB or more, keeps background work
    waiting as a game does - when the card says so too: the counters of the desktop say more than it holds (the
    user's card, nothing loaded: dwm 7,1 GB by them, 1,5 GB by the card). AFO's own engine, its name the same, keeps
    nothing."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 0.3)
    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    state = installs.app.state
    tuner, watcher = state.tuner, state.gpu
    state.db.call(lambda conn: tuning.set_auto(conn, True))
    measured = []

    async def tune(model_id, *, automatic=False):  # what it measures is not this test's
        measured.append(model_id)
        tuner.job = {"status": "idle"}
        return {"status": "same"}

    monkeypatch.setattr(tuner, "tune", tune)
    seen: list = []
    one = {"two": False, "power_saving": {"luid": "n"}, "high_performance": {"luid": "n", "vendor": "nvidia"}}
    monkeypatch.setattr(watcher, "_choice", lambda: one)  # one card, no integrated graphics beside it
    monkeypatch.setattr(watcher, "_adapters", lambda: [{"luid": "n", "vendor": "nvidia", "dedicated_mib": 16303}])
    monkeypatch.setattr(watcher, "_look", lambda luids: list(seen))
    monkeypatch.setattr(watcher, "_facts", lambda: {"games": set(), "game_folders": [], "windows": "c:\\windows\\",
                                                    "own": []})  # fmt: skip
    monkeypatch.setattr(watcher, "_own", lambda: {7})  # AFO's own process: pid 7

    def on_card(used_mib: int, *programs) -> None:
        state.status.latest = {**state.status.latest, "gpu": {**state.status.latest["gpu"], "vram_used_mib": used_mib}}
        seen[:] = programs
        installs.portal.call(watcher.check)

    def tuned(model_id: str) -> bool:
        measured.clear()
        installs.portal.call(tuner.request, model_id, True)
        time.sleep(1.0)
        return bool(measured)

    theirs = {**_on_card(r"C:\Users\p\AppData\Local\Programs\AFO\engines\llama.cpp\llama-server.exe", 16180.0),
              "pids": [8]}  # fmt: skip
    desktop = [_on_card(r"C:\Windows\System32\dwm.exe", 7095.0),
               _on_card(r"C:\Program Files\NVIDIA Corporation\NVIDIA App\CEF\NVIDIA Overlay.exe", 3568.0)]  # fmt: skip
    on_card(16100, theirs, *desktop)
    assert not tuned("fast"), "tuning measured beside another program's model"
    assert state.card.other() == {"kind": "program", "name": "llama-server", "gib": 15.8}
    assert tuner.job["card"] == state.card.other(), tuner.job  # the window names it (after 45.5)
    on_card(1542, *desktop)  # its model unloaded; the desktop's counters as they were on the user's card
    wait(lambda: measured == ["fast"], timeout=10)
    assert state.card.other() is None

    ours = {**_on_card(r"D:\AFO\engines\llama.cpp\llama-server.exe", 15000.0), "pids": [7]}
    on_card(16600, ours, *desktop)
    assert state.card.other() is None and tuned("big"), "AFO's own model kept background work waiting"
    comfy = {**_on_card(r"C:\ComfyUI\python_embeded\python.exe", 9000.0), "pids": [9]}
    on_card(10500, comfy, *desktop)
    assert state.card.other() == {"kind": "program", "name": "python", "gib": 8.8}
    on_card(1500, comfy, *desktop)  # its counter says 9 GB, the card 1,5: nothing of it there
    assert state.card.other() is None


def test_a_game_that_takes_the_card_during_a_trial_leaves_no_verdict(installs, monkeypatch):  # noqa: F811
    """48.9б4: a game started during an install's trial (the quiet is looked at before it starts) took the card's
    memory - the model did not start, and the trial wrote it smaller settings, then «не запустилась» and took it out of
    the config: a verdict on a sound model, by the game. The trial does not give way to the game, but what it found
    beside it is not kept: no try written, its settings as they were, «ждёт пробного запуска» again as background
    work - tried once the card has been still for QUIET_S, the game gone."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 0.5)
    state = installs.app.state
    game = {"exe": r"E:\Games\Quest\quest.exe", "name": "quest.exe", "mib": 9000.0, "where": "card", "why": "",
            "playing": True}  # fmt: skip
    FakeLlamaSwap.answering = answering = threading.Event()
    try:
        spec = {"repo": "test/Tiny-GGUF", "quant": "Q4_K_M", "projector": False, "drive": "T"}
        job = installs.post("/v1/install", json=spec).json()["job"]
        wait(lambda: any(b.get("model") == "tiny-q4_k_m" for b in FakeLlamaSwap.asked), timeout=20)  # its question
        planned = lc.model_view(lc.config_path().read_text(encoding="utf-8"), "tiny-q4_k_m")["context"]
        state.gpu.state = {**state.gpu.state, "programs": [game]}  # a game begins and takes the card's memory
        state.gpu.looked = time.monotonic()  # 43.6 has looked: since the trial began
        FakeLlamaSwap.logs["tiny-q4_k_m"] = "cudaMalloc failed: out of memory\n"
        FakeLlamaSwap.fail = True  # the model does not start
    finally:
        answering.set()
    waiting = wait_for(installs, job["id"], "trialwait", "done", "failed", timeout=20)
    assert waiting["status"] == "trialwait", ("a verdict beside a game", waiting["status"], waiting["error"])
    assert waiting["error"] in ("", "ждёт: на видеокарте игра quest")  # not failed: waiting, and why (48.9б5)
    assert not (waiting.get("trial") or {}).get("tries")  # nothing of it written
    text = lc.config_path().read_text(encoding="utf-8")
    assert "tiny-q4_k_m" in lc.model_blocks(text) and lc.model_view(text, "tiny-q4_k_m")["context"] == planned
    FakeLlamaSwap.fail = False
    time.sleep(1.2)
    again = wait_for(installs, job["id"], "trialwait")  # not tried again beside the game
    assert again["error"] == "ждёт: на видеокарте игра quest", again["error"]
    state.gpu.state = {**state.gpu.state, "programs": []}  # the game closed
    done = wait_for(installs, job["id"], "done", "failed", timeout=20)
    assert done["status"] == "done", done["error"]
    tries = done["trial"]["tries"]
    assert len(tries) == 1 and tries[0]["ok"] and tries[0]["context"] == planned  # not smaller


def test_a_trial_by_the_button_with_a_game_on_the_card_loads_nothing(installs, monkeypatch):  # noqa: F811
    """48.9б5: «Пробный запуск» by the person's button did not look at the quiet - with a game on the card the model
    was loaded beside it and asked its question, and the answer thrown away after (48.9б4): the game hindered, the
    work for nothing. The trial looks for a game before the model loads: with one, nothing is loaded, the row says
    why, and the trial waits for the card still - then it goes."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 0.5)
    state = installs.app.state
    model = installs.tmp / "E" / "LLM" / "Mine-Q8_0.gguf"
    model.parent.mkdir(parents=True)
    model.write_bytes(tiny_gguf(340_000))
    job = installs.post("/v1/install/local", json={"path": str(model), "name": "Mine-Q8_0"}).json()["job"]
    added = wait_for(installs, job["id"], "added", "failed")
    assert added["status"] == "added", added["error"]
    game = {"exe": r"E:\Games\Quest\quest.exe", "name": "quest.exe", "mib": 900.0, "where": "kept", "why": "game",
            "playing": True}  # fmt: skip
    state.gpu.state = {**state.gpu.state, "programs": [game]}  # a game on the card - in its menu
    assert installs.post(f"/v1/install/jobs/{job['id']}/trial").status_code == 200
    time.sleep(1.0)
    asked = [b for b in FakeLlamaSwap.asked if b.get("model") == added["model_id"]]
    assert not asked, "the model was loaded beside the game"
    waiting = wait_for(installs, job["id"], "trialwait")
    assert waiting["error"] == "ждёт: на видеокарте игра quest", waiting["error"]
    state.gpu.state = {**state.gpu.state, "programs": []}  # the game closed
    done = wait_for(installs, job["id"], "done", "failed", timeout=20)
    assert done["status"] == "done" and not done["error"], done["error"]


def test_a_trial_waits_while_another_program_s_model_holds_the_card_and_names_it(installs, monkeypatch):  # noqa: F811
    """After 45.5 (the user's word «Ждать, как игру»): Strata's trial went beside the person's own AFO with gemma on
    the card (15,8 GB), Windows pushed one of them out and the answer broke off. With another program's model on the
    card a trial - by the person's button too - loads nothing, says why by name and what it holds, and goes once the
    card is still: that model unloaded."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 0.5)
    state = installs.app.state
    model = installs.tmp / "E" / "LLM" / "Mine-Q8_0.gguf"
    model.parent.mkdir(parents=True)
    model.write_bytes(tiny_gguf(340_000))
    job = installs.post("/v1/install/local", json={"path": str(model), "name": "Mine-Q8_0"}).json()["job"]
    added = wait_for(installs, job["id"], "added", "failed")
    assert added["status"] == "added", added["error"]
    theirs = {"exe": r"C:\Users\p\AppData\Local\Programs\AFO\engines\llama.cpp\llama-server.exe",
              "name": "llama-server.exe", "mib": 16180.0, "where": "kept", "why": "tool", "playing": False,
              "afo_mib": 0.0, "other_mib": 16180.0}  # fmt: skip
    state.status.latest = {**state.status.latest, "gpu": {**state.status.latest["gpu"], "vram_used_mib": 16100}}
    state.gpu.state = {**state.gpu.state, "programs": [theirs]}  # the person's own AFO holds gemma
    assert installs.post(f"/v1/install/jobs/{job['id']}/trial").status_code == 200
    time.sleep(1.0)
    asked = [b for b in FakeLlamaSwap.asked if b.get("model") == added["model_id"]]
    assert not asked, "the model was loaded beside another program's model"
    waiting = wait_for(installs, job["id"], "trialwait")
    assert waiting["error"] == "ждёт: видеокарту занимает llama-server — 15,8 ГБ", waiting["error"]
    state.status.latest = {**state.status.latest, "gpu": {**state.status.latest["gpu"], "vram_used_mib": 1500}}
    state.gpu.state = {**state.gpu.state, "programs": []}  # its model unloaded
    done = wait_for(installs, job["id"], "done", "failed", timeout=20)
    assert done["status"] == "done" and not done["error"], done["error"]


@GRAPHICS
def test_a_trial_waiting_for_a_game_goes_at_once_by_the_person_s_word(installs, monkeypatch):  # noqa: F811
    """«Стабилизация», portion 11, step 5 (the user's word of 2026-12-04: «нужно добавить принудительный запуск»): a
    trial waiting for a game - one that was no game on the user's computer - had no way to go but the game's end.
    «Запустить сейчас» (POST …/now), offered while it waits so (`forcible` in its row), starts it at once, and its
    answer is taken though the game stays on the card (48.9б4 is not for it); a trial not waiting so is refused."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 600.0)  # the quiet would not come in this test
    state = installs.app.state
    model = installs.tmp / "E" / "LLM" / "Mine-Q8_0.gguf"
    model.parent.mkdir(parents=True)
    model.write_bytes(tiny_gguf(340_000))
    job = installs.post("/v1/install/local", json={"path": str(model), "name": "Mine-Q8_0"}).json()["job"]
    added = wait_for(installs, job["id"], "added", "failed")
    assert added["status"] == "added", added["error"]
    game = {"exe": r"E:\Games\Quest\quest.exe", "name": "quest.exe", "mib": 900.0, "where": "kept", "why": "game",
            "playing": True, "game": True}  # fmt: skip
    state.gpu.state = {**state.gpu.state, "programs": [game]}
    state.gpu.looked = time.monotonic() + 3600  # 43.6 looks at the card all through the trial: the game is seen
    assert installs.post(f"/v1/install/jobs/{job['id']}/trial").status_code == 200
    waiting = wait_for(installs, job["id"], "trialwait")
    assert waiting["error"] == "ждёт: на видеокарте игра quest", waiting["error"]
    wait(lambda: next(j for j in installs.get("/v1/install/jobs").json()["jobs"] if j["id"] == job["id"]).get(
        "forcible"), timeout=10)  # fmt: skip
    pressed = installs.post(f"/v1/install/jobs/{job['id']}/now")
    assert pressed.status_code == 200, pressed.text
    assert pressed.json()["job"]["forcible"] is False
    done = wait_for(installs, job["id"], "done", "failed", timeout=20)
    assert done["status"] == "done" and not done["error"], done["error"]  # beside the game, taken
    assert [b for b in FakeLlamaSwap.asked if b.get("model") == added["model_id"]], "the model was not asked"
    again = installs.post(f"/v1/install/jobs/{job['id']}/now")
    assert again.status_code == 409, again.text  # not waiting: nothing to start


@GRAPHICS
def test_the_trial_s_own_model_is_not_read_as_another_s_that_has_just_left(installs, monkeypatch):  # noqa: F811
    """Found by the live check after 45.5 (the stand, the 7B): another program's model left the card, the card's use
    fell at once - the trial went; it loaded its own model and the use rose again while 43.6's last look (up to
    CHECK_S old) still named the other program: «ждёт: видеокарту занимает llama-server — 4,7 ГБ», the trial's answer
    thrown away as one given beside it. Only a look made since the work began says what came on the card meanwhile."""
    state = installs.app.state
    watcher = state.gpu
    model = installs.tmp / "E" / "LLM" / "Mine-Q8_0.gguf"
    model.parent.mkdir(parents=True)
    model.write_bytes(tiny_gguf(340_000))
    job = installs.post("/v1/install/local", json={"path": str(model), "name": "Mine-Q8_0"}).json()["job"]
    added = wait_for(installs, job["id"], "added", "failed")
    assert added["status"] == "added", added["error"]
    one = {"two": False, "power_saving": {"luid": "n"}, "high_performance": {"luid": "n", "vendor": "nvidia"}}
    theirs = {**_on_card(r"D:\Other\llama.cpp\llama-server.exe", 4800.0), "pids": [8]}  # another's, started by hand
    monkeypatch.setattr(watcher, "_choice", lambda: one)
    monkeypatch.setattr(watcher, "_adapters", lambda: [{"luid": "n", "vendor": "nvidia", "dedicated_mib": 16303}])
    monkeypatch.setattr(watcher, "_look", lambda luids: [theirs])
    monkeypatch.setattr(watcher, "_facts", lambda: {"games": set(), "game_folders": [], "windows": "c:\\windows\\",
                                                    "own": []})  # fmt: skip
    monkeypatch.setattr(watcher, "_own", lambda: {7})
    state.status.latest = {**state.status.latest, "gpu": {**state.status.latest["gpu"], "vram_used_mib": 6409}}
    installs.portal.call(watcher.check)  # 43.6's look: another program's model on the card
    assert state.card.other() == {"kind": "program", "name": "llama-server", "gib": 4.7}
    state.status.latest = {**state.status.latest, "gpu": {**state.status.latest["gpu"], "vram_used_mib": 1610}}
    assert state.card.other() is None  # it left: the card holds nothing of it; 43.6 has not looked since
    FakeLlamaSwap.answering = answering = threading.Event()
    try:
        assert installs.post(f"/v1/install/jobs/{job['id']}/trial").status_code == 200
        wait(lambda: any(b.get("model") == added["model_id"] for b in FakeLlamaSwap.asked), timeout=20)
        # the trial's own model loaded: the card's use up again; 43.6 has not looked since
        state.status.latest = {**state.status.latest, "gpu": {**state.status.latest["gpu"], "vram_used_mib": 6409}}
        assert state.card.other() == {"kind": "program", "name": "llama-server", "gib": 4.7}  # what the old look says
        time.sleep(1.5)  # the trial looks at the card every CARD_WAIT_S beside its question
    finally:
        answering.set()
    done = wait_for(installs, job["id"], "done", "failed", "trialwait", timeout=20)
    assert done["status"] == "done" and not done["error"], (done["status"], done["error"])
    assert done["trial"]["tries"][0]["ok"]


def test_unload_stops_the_studio_as_by_x_and_its_queue_waits_for_the_person(installs, monkeypatch):  # noqa: F811
    """48.9г (finding 4): «Выгрузить модель» unloaded everything telling no one - the Studio's video looked at its job
    through /upstream and loaded the model again a second later; a picture lost its model and stepped a rung lower,
    remembered as the model's place. «Выгрузить» goes through the card's owner: the Studio's job stops as by ✕ -
    «отменено» -, and the card is the person's: the Studio's queue does not take it back by itself, the person's next
    Studio job does. Removing a model stops the job filming with it as ✕ does and unloads that model only."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [DRAW, CLIP]}), encoding="utf-8")
    monkeypatch.setattr(installs.app.state.installer, "machine", lambda: MACHINE)
    monkeypatch.setattr(installs.app.state.visual, "_machine", lambda: MACHINE)
    first = installs.post("/v1/install/pictures", json={"id": "clip"}).json()["job"]
    assert wait_for(installs, first["id"], "done", "failed")["status"] == "done"
    monkeypatch.setattr(FakeLlamaSwap, "video", [])
    state = installs.app.state

    def film(prompt):
        return installs.post("/v1/visual/videos", json={"prompt": prompt, "model": "clip"}).json()["job"]

    def studio(job):
        return installs.get(f"/v1/visual/jobs/{job['id']}").json()["job"]["status"]

    FakeLlamaSwap.filming = filming = threading.Event()
    try:
        fox = film("a fox")
        wait(lambda: len(FakeLlamaSwap.video) == 1, timeout=20)  # it films
        cat = film("a cat")  # in the queue
        assert installs.post("/v1/models/unload").status_code == 200
        wait(lambda: studio(fox) in ("cancelled", "failed", "done"), timeout=20)
        assert studio(fox) == "cancelled", "«Выгрузить» did not stop the video as ✕ does"
        assert state.card.given
        time.sleep(0.6)
        assert studio(cat) == "queued" and len(FakeLlamaSwap.video) == 1, "the queue took the card back by itself"
        filming.set()
        dog = film("a dog")  # the person's own: the card is theirs again, and the queue goes on
        wait(lambda: studio(dog) == "done", timeout=20)
        assert studio(cat) == "done" and not state.card.given
    finally:
        filming.set()

    FakeLlamaSwap.filming = filming = threading.Event()
    try:
        owl = film("an owl")
        wait(lambda: len(FakeLlamaSwap.video) == 4, timeout=20)
        state.status.latest = {**state.status.latest, "local": {"reachable": True, "running": [{"model": "clip"}]}}
        FakeLlamaSwap.unloaded.clear()
        removed = installs.delete("/v1/install/models/clip")
        assert removed.status_code == 200, removed.text
        wait(lambda: studio(owl) in ("cancelled", "failed", "done"), timeout=20)
        assert studio(owl) == "cancelled", "removing its model failed the video instead of stopping it"
        assert "/api/models/unload" not in FakeLlamaSwap.unloaded, "removing one model unloaded every model"
    finally:
        filming.set()


def test_unload_puts_a_trial_off_and_the_persons_unattended_work_waits_for_them(installs, monkeypatch):  # noqa: F811
    """48.9г: «Выгрузить» during an install's trial left it «не запустилась», and smaller settings went on a sound
    model. Through the card's owner the trial is put off as a senior puts it off (48.9в) - «ждёт пробного
    запуска», nothing written - and the card is the person's until their next action: background work does not take
    it back, nor does the person's work without them - an outside client is told so (503, Retry-After), the editor's
    completion says why it is silent. The person's chat takes the card back; the trial goes on once the card has been
    still."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 0.5)
    state = installs.app.state
    FakeLlamaSwap.answering = answering = threading.Event()
    try:
        spec = {"repo": "test/Tiny-GGUF", "quant": "Q4_K_M", "projector": False, "drive": "T"}
        job = installs.post("/v1/install", json=spec).json()["job"]
        wait(lambda: any(b.get("model") == "tiny-q4_k_m" for b in FakeLlamaSwap.asked), timeout=20)  # its question
        assert installs.post("/v1/models/unload").status_code == 200
        waiting = wait_for(installs, job["id"], "trialwait", "done", "failed", timeout=10)
        assert waiting["status"] == "trialwait", "«Выгрузить» failed the trial"
        assert "не запустилась" not in waiting["error"]
    finally:
        answering.set()
    assert state.card.given
    time.sleep(1.0)
    assert wait_for(installs, job["id"], "trialwait"), "the trial took the card the person was given"

    body = {"model": "llama-swap/fast", "messages": [{"role": "user", "content": "привет"}]}
    refused = installs.post("/v1/openai/chat/completions", json=body)
    assert refused.status_code == 503 and refused.headers.get("retry-after"), refused.text
    assert "Продолжить" in refused.json()["error"]["message"]
    folder = installs.tmp / "project"
    folder.mkdir()
    pid = installs.post("/v1/projects", json={"path": str(folder)}).json()["id"]
    roles = {"model_id": "", "settings": {"roles": {"complete": "llama-swap/fast"}}}
    assert installs.put("/v1/model_settings", json=roles).status_code == 200
    around = {"project_id": pid, "path": "app.py", "before": "x = ", "after": "\n", "load": True}
    head = json.loads(installs.post("/v1/editor/complete", json=around).text.splitlines()[0])
    assert head.get("paused") == "given" and "Продолжить" in head["message"]
    assert state.card.given and wait_for(installs, job["id"], "trialwait")

    conv = installs.post("/v1/conversations", json={}).json()["id"]
    hello = {"content": "привет", "model_id": "llama-swap/fast"}
    assert installs.post(f"/v1/conversations/{conv}/messages", json=hello).status_code == 202
    wait(lambda: _answered(installs, conv), timeout=20)
    assert not state.card.given  # the person's own action takes the card back
    done = wait_for(installs, job["id"], "done", "failed", timeout=20)
    assert done["status"] == "done" and len(done["trial"]["tries"]) == 1


def test_unload_stops_tuning_and_it_waits_while_the_card_is_the_persons(installs, monkeypatch):  # noqa: F811
    """48.9г: «Выгрузить» while tuning measured unloaded the models under llama-bench, which measured on - and the
    numbers it wrote by were not the card's. Through the card's owner tuning is stopped, nothing kept, and it does not
    come back while the card is the person's; after their next action, once the card has been still."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 0.3)
    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    tuner = installs.app.state.tuner
    seen = _measuring(tuner, monkeypatch)
    installs.portal.call(tuner.request, "fast")
    wait(lambda: seen["runs"] == 1, timeout=10)
    assert installs.post("/v1/models/unload").status_code == 200
    wait(lambda: seen["halted"] is not None, timeout=10)
    time.sleep(0.8)
    assert seen["runs"] == 1 and installs.app.state.card.given, "tuning took the card the person was given"
    conv = installs.post("/v1/conversations", json={}).json()["id"]
    hello = {"content": "привет", "model_id": "llama-swap/fast"}
    assert installs.post(f"/v1/conversations/{conv}/messages", json=hello).status_code == 202
    wait(lambda: _answered(installs, conv), timeout=20)
    wait(lambda: seen["runs"] == 2 and "fast" in tuner.results, timeout=20)


def test_continue_gives_the_card_back_and_tuning_goes_on_at_once(installs, monkeypatch):  # noqa: F811
    """48.9д: after «Выгрузить» the card is the person's - the window's status line says so (the hub's status), tuning
    says what it waits for; «Продолжить» gives it back: what waited goes on at once, in the order of seniority, not
    after QUIET_S of quiet."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 30.0)  # longer than the test: only «Продолжить» lets it go on
    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    tuner = installs.app.state.tuner
    seen = _measuring(tuner, monkeypatch)
    installs.portal.call(tuner.request, "fast")
    wait(lambda: seen["runs"] == 1, timeout=10)
    assert installs.get("/v1/status").json()["card"] == {"given": False, "studio_held": False}
    assert installs.post("/v1/models/unload").status_code == 200
    wait(lambda: seen["halted"] is not None, timeout=10)
    assert installs.get("/v1/status").json()["card"] == {"given": True, "studio_held": True}
    wait(lambda: installs.get("/v1/tune").json()["job"].get("why") == "given", timeout=10)
    went = installs.post("/v1/gpu/continue")
    assert went.status_code == 200 and went.json()["card"] == {"given": False, "studio_held": False}
    wait(lambda: seen["runs"] == 2 and "fast" in tuner.results, timeout=10)


def test_a_macs_queue_names_its_chips_graphics():
    """M3.1: a Mac has no graphics card - the queue's words (a chat waiting for the person's turn, the Studio's video
    and film, the film's sound, a trial and tuning letting go, «Выгрузить»'s „Продолжить“ - the hub's, the editor's,
    the tray's) name the chip's graphics there; on Windows, as they were."""
    from app.ui import tray
    from hub import director

    assert gpu_card.MAC_WORDS.keys() == gpu_card.CARD_WORDS.keys()
    said = [gpu_card.PERSON_WORDS, gpu_card.GIVEN_WORDS, *gpu_card.WORDS.values(), completion.PAUSES["given"],
            director.FILM_WORDS, tray.GIVEN]  # fmt: skip
    if sys.platform == "darwin":
        assert all("графика чипа" in w and "видеокарт" not in w for w in said), said
    else:
        assert all("видеокарта" in w for w in said), said


def test_continue_lets_a_trial_put_off_by_unload_go_on_at_once(installs, monkeypatch):  # noqa: F811
    """48.9д: an install's trial put off by «Выгрузить» says why it waits - «видеокарта отдана — „Продолжить“» - and
    goes on at once by «Продолжить»."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 30.0)
    FakeLlamaSwap.answering = answering = threading.Event()
    try:
        spec = {"repo": "test/Tiny-GGUF", "quant": "Q4_K_M", "projector": False, "drive": "T"}
        job = installs.post("/v1/install", json=spec).json()["job"]
        wait(lambda: any(b.get("model") == "tiny-q4_k_m" for b in FakeLlamaSwap.asked), timeout=20)  # its question
        assert installs.post("/v1/models/unload").status_code == 200
        assert wait_for(installs, job["id"], "trialwait", "done", "failed", timeout=10)["status"] == "trialwait"
    finally:
        answering.set()
    wait(lambda: "Продолжить" in wait_for(installs, job["id"], "trialwait")["error"], timeout=10)
    assert installs.post("/v1/gpu/continue").status_code == 200
    done = wait_for(installs, job["id"], "done", "failed", timeout=15)
    assert done["status"] == "done" and not done["error"]


# --- a found model that draws, installed beside its family's set (47.6) ---


def test_a_found_picture_model_installs_with_its_familys_parts_and_draws(installs, monkeypatch):  # noqa: F811
    """47.6: a model found on Hugging Face whose family AFO knows (47.2) installs as the family's set does - the
    engine, a block for sd-server, a trial picture - with its own variant as the model and the encoder and VAE the set
    already keeps (47.3), not downloaded again. It is its own install: the set's card does not take it for the set,
    the same variant twice is refused, another variant is another model; removing it keeps the set's parts."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [DRAW]}), encoding="utf-8")
    monkeypatch.setattr(installs.app.state.installer, "machine", lambda: MACHINE)
    monkeypatch.setattr(installs.app.state.visual, "_machine", lambda: MACHINE)
    repo = "someone/Draw-More-GGUF"

    def install(spec: dict) -> dict:
        answer = installs.post("/v1/install/pictures", json=spec)
        assert answer.status_code == 200, answer.text
        done = wait_for(installs, answer.json()["job"]["id"], "done", "failed")
        assert done["status"] == "done", done["error"]
        return done

    draw = install({"id": "draw"})
    found = install({"id": "draw", "repo": repo, "quant": "Q4_0"})
    pictures = installs.tmp / "localchat-model" / "pictures"
    model = pictures / "someone" / "Draw-More-GGUF" / "draw-more-Q4_0.gguf"
    shared = {f["role"]: f.get("at") for f in draw["files"] if f["role"] not in ("engine", "diffusion-model")}
    assert [(f["role"], f.get("repo"), f.get("at")) for f in found["files"]] == [
        ("diffusion-model", repo, None), ("llm", "test/Words-GGUF", shared["llm"]),
        ("vae", "test/Vae", shared["vae"])]  # fmt: skip
    assert model.read_bytes() == b"d" * 40_000 and (found["repo"], found["quant"]) == (repo, "Q4_0")
    assert (found["model_id"], found["name"], found["plan"]["set"]) == ("draw-more-q4_0", "Draw-More Q4_0", "draw")
    command = lc.model_view(installs.config.read_text(encoding="utf-8"), found["model_id"])["command"]
    assert f'--diffusion-model "{model.as_posix()}"' in command
    assert f'--llm "{Path(shared["llm"]).as_posix()}"' in command
    assert "draw-more-q4_0" in [b.get("model") for b in FakeLlamaSwap.asked]  # its trial picture
    drawing = {m["model_id"] for m in installs.get("/v1/visual/models").json()["models"]}
    assert drawing == {"draw", "draw-more-q4_0"}
    assert installs.get("/v1/install/pictures").json()["models"][0]["installed"] == ["draw"]  # the set's card: its own

    again = installs.post("/v1/install/pictures", json={"id": "draw", "repo": repo, "quant": "Q4_0"})
    assert again.status_code == 409 and "уже установлена" in again.json()["detail"]
    for wrong, status in (({"id": "draw", "repo": repo, "quant": "Q5_K"}, 404),
                          ({"id": "draw", "repo": "test/Words-GGUF", "quant": "Q4_K_M"}, 422)):  # fmt: skip
        assert installs.post("/v1/install/pictures", json=wrong).status_code == status, wrong
    other = install({"id": "draw", "repo": repo, "quant": "Q2_K"})  # another variant: another model
    assert other["model_id"] == "draw-more-q2_k"

    installs.delete(f"/v1/install/models/{found['model_id']}")
    assert not model.exists() and Path(shared["llm"]).exists()  # the set and the other variant name them


FOUND_FILM = {
    "id": "someone/Film-Two-GGUF",
    "downloads": 9,
    "likes": 1,
    "trendingScore": 1,
    "createdAt": "2026-09-05T00:00:00.000Z",
    "lastModified": "2026-10-05T00:00:00.000Z",
    "tags": ["gguf", "text-to-video", "license:apache-2.0", "base_model:quantized:test/Film"],
    "gguf": {"total": 70_000},
}  # unsloth's LTX-2.5: dev and distilled, the families' own repository
FOUND_DRAW = {
    "id": "test/Draw-GGUF",
    "downloads": 8,
    "likes": 1,
    "trendingScore": 1,
    "createdAt": "2026-09-04T00:00:00.000Z",
    "lastModified": "2026-10-04T00:00:00.000Z",
    "tags": ["gguf", "text-to-image", "license:apache-2.0"],
    "gguf": {"total": 120_000},
}  # a card's own


def _lines(text, model_id):
    """A model's own lines in the config."""
    start, end = lc.model_blocks(text)[model_id]
    return text.splitlines()[start:end]


def test_a_failed_launch_trial_takes_back_its_own_models_lines_only(installs):  # noqa: F811
    """The audit of internal errors, step 1.9 (ВО15) - the launch sheet's «Проверить запуск» × an install. A write of
    the sheet left its copy of the whole file to put back should the model not start, and nothing ever let that copy
    go: a model installed after the write went out of config.yaml with the next failed trial (its files stayed on the
    disk), and once ten later writes had pushed the copy out the trial answered 500. Now the hub remembers the file as
    its write left it: changed since by another writer - only this model's own lines come back from the copy; the copy
    gone - nothing is put back and the answer says so in words; a trial that answered lets the copy go."""
    hub = installs  # noqa: F811
    config = hub.config
    before = config.read_text(encoding="utf-8")
    written = hub.put("/v1/llama/models/big", json={"changes": {"ttl": 300}}).json()
    assert written["changed"] and lc.model_view(config.read_text(encoding="utf-8"), "big")["ttl"] == 300
    job = hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q8_0"}).json()["job"]
    done = wait_for(hub, job["id"], "done", "failed")
    assert done["status"] == "done", done["error"]
    installed = config.read_text(encoding="utf-8")
    assert "tiny-q8_0" in lc.model_blocks(installed)

    FakeLlamaSwap.fail = True  # big does not start now
    trial = hub.post("/v1/llama/models/big/trial").json()
    after = config.read_text(encoding="utf-8")
    assert not trial["ok"] and trial["restored"] == written["backup"]
    assert "tiny-q8_0" in lc.model_blocks(after)  # the model installed meanwhile stays in the file
    assert _lines(after, "tiny-q8_0") == _lines(installed, "tiny-q8_0")
    assert _lines(after, "big") == _lines(before, "big")  # big's own lines as before the sheet's write
    assert "llama-swap/tiny-q8_0" in {m["id"] for m in hub.get("/v1/models").json()["models"]}
    again = hub.post("/v1/llama/models/big/trial").json()  # the copy was used: a second failure takes nothing back
    assert not again["ok"] and "restored" not in again and config.read_text(encoding="utf-8") == after

    written = hub.put("/v1/llama/models/big", json={"changes": {"ttl": 600}}).json()
    (config.parent / written["backup"]).unlink()  # the copy gone, as after ten later writes
    gone = hub.post("/v1/llama/models/big/trial")
    assert gone.status_code == 200 and not gone.json()["ok"] and "restored" not in gone.json()
    assert written["backup"] in gone.json()["not_restored"] and "уже нет" in gone.json()["not_restored"]
    assert lc.model_view(config.read_text(encoding="utf-8"), "big")["ttl"] == 600  # as written: nothing to put back

    FakeLlamaSwap.fail = False
    hub.put("/v1/llama/models/big", json={"changes": {"ttl": 900}})
    assert hub.post("/v1/llama/models/big/trial").json()["ok"]  # it starts with them: the copy is let go
    FakeLlamaSwap.fail = True  # a later failure is not these settings': they stay
    later = hub.post("/v1/llama/models/big/trial").json()
    assert not later["ok"] and "restored" not in later and "not_restored" not in later
    assert lc.model_view(config.read_text(encoding="utf-8"), "big")["ttl"] == 900
    assert "tiny-q8_0" in lc.model_blocks(config.read_text(encoding="utf-8"))


@contextmanager
def window_on(server, qapp):  # noqa: F811
    """The window on this hub: its client the real one, each call through the hub's own routes."""
    from app.hub_client import HubClient
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        token = server.headers["Authorization"].removeprefix("Bearer ")
        quick.controller.attach(HubClient("http://127.0.0.1:8765", token, http=server), start_events=False)
        wait_until(lambda: not quick.controller.bg.busy, timeout=20)
        yield quick
    finally:
        quick.close()


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_the_project_editors_save_button_writes_the_file(hub, repo, qapp):  # noqa: F811
    """Found at the audit of complaint 16 (2026-11-29, «Стабилизация» portion 7, step 1): «Сохранить» over the
    project's editor called `Editor.check()` without its tab - the slot has wanted one since 14.4 - and QML threw
    before `Editor.save()`: the file stayed as it was (the user's window, 24.11). Ctrl+S in the editor saved. A
    person's click on the button, through the real hub: the file on the disk is the text typed."""
    from PySide6.QtCore import QEvent, QObject, QPointF, Qt
    from PySide6.QtGui import QGuiApplication, QKeyEvent

    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    target = repo / "src" / "app.py"
    before = target.read_bytes()
    with window_on(hub, qapp) as quick:
        window, app = quick.window, quick.controller
        wizard = window.findChild(QObject, "wizardSheet")
        wait_until(lambda: wizard.property("opened"), timeout=10)  # a hub with no models: «Первый запуск» over all
        click(window, item_named(window.contentItem(), "wizardLater"))
        wait_until(lambda: not wizard.property("visible"))
        app.setMode("projects")
        app.projects.openProject(pid)
        app.projects.openFile("src/app.py", False)
        # the row of buttons as the person sees it: git's mark of the changed file puts «Файл | Изменения» beside
        # «Править» - come after the click, it took the click (GitHub's Windows, M1.7)
        wait_until(lambda: app.projects.file.get("path") == "src/app.py" and app.projects.file.get("hasDiff"),
                   timeout=10)  # fmt: skip
        # ВО94 (timed out in full runs only): «Править» clicked before it was shown and enabled is a click lost; the
        # editor's open goes through the window's pool and the hub, slow under a full run's load
        edit = item_named(window.contentItem(), "editFile")
        wait_until(lambda: edit.isVisible() and edit.isEnabled(), timeout=10, message="«Править» not shown, enabled")
        click(window, edit)
        try:
            wait_until(lambda: app.editor.busy or app.editor.editing, timeout=10, message="click not taken")
            wait_until(lambda: app.editor.editing and not app.editor.busy, timeout=30, message="the file not opened")
        except AssertionError as exc:  # what the window was at: on GitHub's Windows the file was not taken (M1.7)
            spot = edit.mapToScene(QPointF(edit.width() / 2, edit.height() / 2))
            file = {k: app.projects.file.get(k) for k in ("path", "editBlock", "binary", "missing", "diffMode")}
            raise AssertionError(
                f"{exc}: «Править» visible {edit.property('visible')}, enabled {edit.property('enabled')}, at "
                f"{spot.x():.0f},{spot.y():.0f} of {window.width()}x{window.height()}; the editor opening "
                f"{app.editor._opening}, busy {app.editor.busy}; the file {file}; said {quick.warnings}"
            ) from None
        body = item_named(window.contentItem(), "editorText")
        wait_until(lambda: body.property("text") == before.decode("utf-8"), timeout=10)
        window.requestActivate()
        body.forceActiveFocus()
        body.setProperty("cursorPosition", body.property("length"))
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QGuiApplication.sendEvent(window, QKeyEvent(kind, Qt.Key.Key_X, Qt.KeyboardModifier.NoModifier, "x"))
        wait_until(lambda: app.editor.dirty)  # a pause in typing: the button is enabled
        click(window, item_named(window.contentItem(), "saveFile"))

        def saved() -> bool:
            try:
                return target.read_bytes() != before and not app.editor.busy
            except PermissionError:  # Windows, under a full run's load: read the moment the hub puts the new file in
                return False  # place (2026-12-06, problem 156's run) - the next look reads it

        wait_until(saved, timeout=10)
        assert target.read_bytes() == before + b"x"
        assert not app.editor.dirty and quick.warnings == []


def past_the_wizard(quick):
    """A hub with no models opens «Первый запуск» over all: «Позже», as a person clicks it."""
    from PySide6.QtCore import QObject

    wizard = quick.window.findChild(QObject, "wizardSheet")
    wait_until(lambda: wizard.property("opened"), timeout=10)
    click(quick.window, item_named(quick.window.contentItem(), "wizardLater"))
    wait_until(lambda: not wizard.property("visible"))


def quicker_asking(monkeypatch) -> None:
    """These windows have no events' link to the hub: it is asked how a fetch goes (app/ui/link_files.py), and soon.
    (A window from before 63.5 has no such part: the test goes on to the button it has not either.)"""
    import importlib.util

    if importlib.util.find_spec("app.ui.link_files") is not None:
        monkeypatch.setattr("app.ui.link_files.QUIET_S", 0.1)
        monkeypatch.setattr("app.ui.link_files.LOOK_MS", 50)


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_a_file_by_its_link_goes_with_a_message_as_one_from_the_disk(hub, qapp, link_cloud, isolated_data_dir,  # noqa: F811
                                                                     monkeypatch):  # fmt: skip
    """63.5 (the user's word of 2026-12-08: «нужна поддержка облачных файлов»): a link given in the composer is a row
    of a file at once; the hub fetches the file and the row says how far, as of a file being read; fetched, it goes
    with the message as a file from the disk does. One still coming holds the message - it would go without the
    file; one that did not come says why and is fetched again or cleared; a row taken away stops its fetch."""
    from app.ui.chat_pane import file_size
    from tests.test_chat import FakeProvider, default_script

    quicker_asking(monkeypatch)
    hub.app.state.gateway.register(FakeProvider(default_script()))
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    with window_on(hub, qapp) as quick:
        window, app = quick.window, quick.controller
        root = window.contentItem()
        past_the_wizard(quick)
        app.pane.chooseModel("fake/echo")

        by_link(quick, "attachLink", f"{link_cloud}/drip")  # a file that comes a byte at a time
        assert [a["phase"] for a in app.pane.attachments] == ["reading"]  # a row at once: on the old code - no button
        key = app.pane.attachments[0]["key"]
        assert app.pane.attachments[0]["name"] == "127.0.0.1" and app.pane.attachments[0]["note"] == "скачивается"
        wait_until(
            lambda: app.pane.attachments[0]["name"] == "drip" and " из " in app.pane.attachments[0]["note"], timeout=10
        )
        assert app.pane.attachSummary == "Скачиваю 1 из 1"
        # the hub's own word of it, over the events' link: how far, in the row
        coming = {**hub.get(f"/v1/fetches/{key}").json()["fetch"], "got": 50_000, "total": 100_000}
        app.on_event({"type": "fetch.changed", "payload": {"fetch": coming}})
        assert app.pane.attachments[0]["note"] == f"скачивается: {file_size(50_000)} из {file_size(100_000)}"
        assert app.pane.attachments[0]["percent"] == 50
        app.pane.send("вот файл")  # it would go without the file: held, the words back in the input
        assert "ещё скачивается" in app.flashText and app.flashError and len(app.pane.attachments) == 1
        assert hub.get("/v1/conversations").json()["conversations"] == []
        click(window, item_named(root, "removeAttachment_0"))  # not wanted: the hub stops fetching it
        assert app.pane.attachments == []
        wait(lambda: hub.get(f"/v1/fetches/{key}").status_code == 404)
        wait(lambda: left(isolated_data_dir) == [])

        by_link(quick, "attachLink", f"{link_cloud}/page")  # a page, not a file: said in the row, in red
        by_link(quick, "attachLink", f"{link_cloud}/old")
        wait_until(lambda: [a["phase"] for a in app.pane.attachments] == ["failed", "ready"], timeout=10)
        assert app.pane.attachments[0]["note"].startswith("не скачался: по ссылке открылась страница, а не файл")
        assert item_named(root, "retryAttachment_0").property("visible")
        assert app.pane.attachments[1]["name"] == "report.txt" and app.pane.attachments[1]["note"] == ""
        assert item_named(root, "attachmentNote_1").property("text") == file_size(len(REPORT))
        wait_until(lambda: item_named(root, "attachmentDone_1").property("visible"))  # ✓ by its name, as of one read
        click(window, item_named(root, "retryAttachment_0"))  # «прочитать снова»: fetched again - the same page
        wait_until(lambda: [a["phase"] for a in app.pane.attachments] == ["failed", "ready"] and not app.bg.busy,
                   timeout=10)  # fmt: skip
        click(window, item_named(root, "clearUnsent"))
        assert [a["name"] for a in app.pane.attachments] == ["report.txt"] and app.pane.attachSummary == ""

        app.pane.send("вот отчёт")
        wait_until(lambda: not app.bg.busy and not app.pane.sendingNow and app.pane.current is not None, timeout=20)
        sent = hub.get(f"/v1/conversations/{app.pane.current}").json()["messages"][0]["content"]
        assert {(b["type"], b.get("name")) for b in sent} == {("text", None), ("file", "report.txt")}
        went = next(b for b in sent if b["type"] == "file")
        assert went["text"].startswith("Отчёт за ноябрь") and went["size"] == len(REPORT)
        assert app.pane.attachments == []
        wait(lambda: left(isolated_data_dir) == [])  # the hub keeps what went: the fetched copy is gone
        assert quick.warnings == []


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_stop_when_the_hub_has_no_answer_going_on_frees_the_chat(hub, qapp):  # noqa: F811
    """«Стабилизация» portion 9, step 3 (the audit of 2026-11-10, set aside by the user): the window holds a chat
    «busy» whose answer has ended at the hub - its `chat.done` missed. «Стоп» asked the hub, the hub said there was
    nothing to stop (`cancelled` false), and the window did not read the answer: the chat stayed «busy», and Enter
    in it pressed «Стоп» again instead of sending. Now such a «Стоп» frees the chat and reads it again - the answer
    the hub kept is on the screen."""
    from hub import store

    cid = hub.post("/v1/conversations", json={}).json()["id"]
    with window_on(hub, qapp) as quick:
        app = quick.controller
        app.openChat(cid)
        wait_until(lambda: not app.bg.busy, timeout=10)
        app.on_event({"type": "chat.run_started", "payload": {"conversation_id": cid, "model_id": "fake/echo"}})
        assert app.pane.busyNow
        hub.app.state.db.call(lambda c: store.add_message(c, cid, "assistant", [{"type": "text", "text": "Готово"}],
                                                          model_id="fake/echo"))  # fmt: skip
        app.pane.stop()  # the hub: nothing goes on there
        wait_until(lambda: not app.pane.busyNow, timeout=10)
        wait_until(lambda: any("Готово" in str(r) for r in app.pane.messages.rows), timeout=10)


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_the_tools_probe_button_in_a_models_sheet(hub, qapp):  # noqa: F811
    """Portion 9, step 5 in the window, on the real hub: the local model's sheet has «Проверить вызовом» under
    «Инструменты»; a click asks the model (the stand-in llama-swap writes its call as text) and the sheet says what it
    did; opened again, the sheet says it from what the hub kept."""
    from PySide6.QtCore import QMetaObject, QObject

    probed = Probed()
    probed.how = "text"
    try:
        hub.app.state.gateway.register(OpenAICompatProvider("probe", probed.url))
        assert hub.post("/v1/models/sync").status_code == 200
        with window_on(hub, qapp) as quick:
            window, app = quick.window, quick.controller
            wizard = window.findChild(QObject, "wizardSheet")
            if wizard.property("opened"):
                click(window, item_named(window.contentItem(), "wizardLater"))
            app.load_models()
            wait_until(lambda: "probe/coder" in app.models and not app.bg.busy, timeout=10)
            sheet = window.findChild(QObject, "modelsSheet")
            app.model_setup.open("probe/coder")
            QMetaObject.invokeMethod(sheet, "open")
            wait_until(lambda: not app.bg.busy and sheet.property("opened") and app.model_setup.local, timeout=10)
            words = item_named(window.contentItem(), "toolsProbe")
            assert words.property("text") == ""  # not asked yet
            click(window, item_named(window.contentItem(), "probeTools"))
            wait_until(lambda: "пишет вызовы текстом" in words.property("text") and not app.model_setup.probing,
                       timeout=20)  # fmt: skip
            assert not app.model_setup.probeFailed
            app.model_setup.open("probe/coder")  # opened again: the catalog's word
            wait_until(lambda: not app.bg.busy, timeout=10)
            app.model_setup._probe = ("", "", False)
            app.model_setup.changed.emit()
            wait_until(lambda: "пишет вызовы текстом" in words.property("text"), timeout=10)
            assert quick.warnings == []
    finally:
        probed.close()


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_the_continue_button_writes_a_broken_off_answer_on_in_its_row(hub, qapp, broke_off):  # noqa: F811
    """Portion 9, step 6 in the window, on the real hub: under an answer the server broke off - «Продолжить»; a
    click asks the hub, the row goes on as the live answer from its own text, and the hub's answer (its events, as the
    hub kept them) makes it one answer: the whole text, no «оборван», no button."""
    from PySide6.QtCore import QObject

    hub.app.state.gateway.register(OpenAICompatProvider("cut", broke_off.url))
    assert hub.post("/v1/models/sync").status_code == 200
    cid = hub.post("/v1/conversations", json={}).json()["id"]
    body = {"content": "Скажи привет", "model_id": "cut/coder"}
    assert hub.post(f"/v1/conversations/{cid}/messages", json=body).status_code == 202
    wait_until(lambda: not hub.get(f"/v1/conversations/{cid}").json()["busy"], timeout=10)
    broke_off.whole, broke_off.piece = True, "вет!"
    with window_on(hub, qapp) as quick:
        window, app = quick.window, quick.controller
        window.resize(1200, 800)
        window.show()
        wizard = window.findChild(QObject, "wizardSheet")
        wait_until(lambda: wizard.property("opened"), timeout=10)  # a hub with no engine: «Первый запуск» over all
        click(window, item_named(window.contentItem(), "wizardLater"))
        wait_until(lambda: not wizard.property("visible"))
        app.load_models()
        app.openChat(cid)
        wait_until(lambda: not app.bg.busy and any(r.get("broken") for r in app.pane.messages.rows), timeout=10)

        def drawn():
            window.grabWindow()
            item = item_named(window.contentItem(), "continueAnswer")
            return item if item is not None and item.isVisible() else None

        wait_until(drawn, timeout=10)
        click(window, drawn())
        live = app.pane.messages.find("live")
        assert live == len(app.pane.messages.rows) - 1 and app.pane.messages.rows[live]["markdown"] == BrokeOff.PIECE
        wait_until(lambda: app.pane.busyNow and not app.bg.busy, timeout=10)
        wait_until(lambda: not hub.get(f"/v1/conversations/{cid}").json()["busy"], timeout=10)

        def kept(conn):
            found = conn.execute("SELECT type, payload FROM events WHERE type IN ('chat.message', 'chat.done')"
                                 " ORDER BY id").fetchall()  # fmt: skip
            return [(t, json.loads(p)) for t, p in found]

        said = [(t, p) for t, p in hub.app.state.db.call(kept) if p.get("conversation_id") == cid]
        app.on_event({"type": "chat.run_started", "payload": {"conversation_id": cid, "model_id": "cut/coder"}})
        for kind, payload in said[-2:]:  # the answer that went on, and its end
            app.on_event({"type": kind, "payload": payload})
        answers = [r for r in app.pane.messages.rows if r["role"] == "assistant"]
        assert [r["markdown"] for r in answers] == ["Привет!"] and app.pane.messages.find("live") < 0
        assert not answers[0]["broken"] and "оборван" not in answers[0]["footer"] and not app.pane.busyNow
        wait_until(lambda: drawn() is None, timeout=10)
        app.openChat(cid)  # opened again: the same one answer
        wait_until(lambda: not app.bg.busy, timeout=10)
        assert [r["markdown"] for r in app.pane.messages.rows if r["role"] == "assistant"] == ["Привет!"]
        assert quick.warnings == []


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_an_answer_being_written_on_is_shown_once_and_keeps_its_button_after_an_error(hub, qapp, broke_off, stalled):  # noqa: F811
    """The «Чаты» audit, step 18 (finding Ч18), in the window on the real hub. A chat read anew while «Продолжить»
    writes its broken-off answer on showed the broken part twice: the hub's history brought the stored answer back,
    and the row of the answer being written began with the same words. And when the writing on failed, the row lost
    «Продолжить» until the chat was opened again: it stayed as a cut answer with no line under it. Now the stored
    answer is left out while it is written on, and a failure puts the row back as it was."""
    from PySide6.QtCore import QObject

    def broken_chat():
        hub.app.state.gateway.register(OpenAICompatProvider("cut", broke_off.url))
        assert hub.post("/v1/models/sync").status_code == 200
        made = hub.post("/v1/conversations", json={}).json()["id"]
        body = {"content": "Скажи привет", "model_id": "cut/coder"}
        assert hub.post(f"/v1/conversations/{made}/messages", json=body).status_code == 202
        wait_until(lambda: not hub.get(f"/v1/conversations/{made}").json()["busy"], timeout=10)
        return made

    def kept(cid, *kinds):
        """The chat's events of these kinds, as the hub kept them."""
        found = hub.app.state.db.call(lambda c: c.execute("SELECT type, payload FROM events ORDER BY id").fetchall())
        return [(t, json.loads(p)) for t, p in found if t in kinds and json.loads(p).get("conversation_id") == cid]

    first, second = broken_chat(), broken_chat()
    with closing(socket.socket()) as free:  # a port nobody listens on: the model's server is gone
        free.bind(("127.0.0.1", 0))
        nobody = f"http://127.0.0.1:{free.getsockname()[1]}"
    with window_on(hub, qapp) as quick:
        window, app = quick.window, quick.controller
        window.resize(1200, 800)
        window.show()
        wizard = window.findChild(QObject, "wizardSheet")
        wait_until(lambda: wizard.property("opened"), timeout=10)  # a hub with no engine: «Первый запуск» over all
        click(window, item_named(window.contentItem(), "wizardLater"))
        wait_until(lambda: not wizard.property("visible"))
        app.load_models()

        def answers():
            return [r for r in app.pane.messages.rows if r["role"] == "assistant"]

        def drawn():
            window.grabWindow()
            item = item_named(window.contentItem(), "continueAnswer")
            return item if item is not None and item.isVisible() else None

        def started(cid):
            wait_until(lambda: not app.bg.busy and any(r.get("broken") for r in app.pane.messages.rows), timeout=10)
            wait_until(drawn, timeout=10)
            click(window, drawn())
            wait_until(lambda: app.pane.busyNow and not app.bg.busy, timeout=10)
            app.on_event({"type": "chat.run_started", "payload": {"conversation_id": cid, "model_id": "cut/coder"}})

        # the server writes the rest slowly: the chat is read anew meanwhile (a click on it in the list, the link back)
        hub.app.state.gateway.register(OpenAICompatProvider("cut", stalled.url))
        app.openChat(first)
        started(first)
        wait_until(lambda: hub.get(f"/v1/conversations/{first}").json()["busy"], timeout=10)
        piece = {"conversation_id": first, "kind": "content", "text": Stalled.PIECE}
        app.on_event({"type": "chat.delta", "payload": piece})  # the hub's deltas are not kept: as it sent them
        app.pane._render_live()
        for again in (lambda: app.openChat(first), lambda: (app.openChat(second), app.openChat(first))):
            again()  # read anew in its place, and opened again from another chat
            wait_until(lambda: not app.bg.busy and app.pane.messages.find("live") >= 0, timeout=10)
            app.pane._render_live()
            # the old code: «При» under the question and «ПриНачало ответа» after it
            assert [r["markdown"] for r in answers()] == [BrokeOff.PIECE + Stalled.PIECE]
            assert drawn() is None  # nothing to «Продолжить» while it is written on
        assert hub.post(f"/v1/conversations/{first}/cancel").json()["cancelled"] is True
        wait_until(lambda: not hub.get(f"/v1/conversations/{first}").json()["busy"], timeout=10)

        # the model's server is gone: the writing on fails, and the answer is as it was, «Продолжить» under it
        hub.app.state.gateway.register(OpenAICompatProvider("cut", nobody))
        app.openChat(second)
        wait_until(lambda: not app.bg.busy and any(r.get("broken") for r in app.pane.messages.rows), timeout=10)
        was = dict(answers()[-1])
        started(second)
        wait_until(lambda: not hub.get(f"/v1/conversations/{second}").json()["busy"], timeout=30)
        failed = kept(second, "chat.error")
        assert failed, "the hub said no chat.error"
        app.on_event({"type": "chat.error", "payload": failed[-1][1]})
        assert not app.pane.busyNow and app.pane.messages.find("live") < 0
        now = answers()[-1]
        # the old code: the key «cut1», not broken, no line under it - and no button
        assert (now["key"], now["broken"], now["markdown"], now["footer"]) == (
            was["key"], True, BrokeOff.PIECE, was["footer"])  # fmt: skip
        wait_until(drawn, timeout=10)

        # and the button does its work: the server is back, the answer is written on to its end
        broke_off.whole, broke_off.piece = True, "вет!"
        hub.app.state.gateway.register(OpenAICompatProvider("cut", broke_off.url))
        started(second)
        live = app.pane.messages.rows[-1]  # the card of the failure went: the answer is written on at the chat's end
        assert (live["key"], live["markdown"]) == ("live", BrokeOff.PIECE)
        wait_until(lambda: not hub.get(f"/v1/conversations/{second}").json()["busy"], timeout=10)
        for kind, payload in kept(second, "chat.message", "chat.done")[-2:]:  # the answer that went on, and its end
            app.on_event({"type": kind, "payload": payload})
        assert [(r["markdown"], r["broken"]) for r in answers()] == [("Привет!", False)] and not app.pane.busyNow
        assert quick.warnings == []


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_an_error_in_a_chat_that_is_not_open_is_said_and_stays_under_its_question(hub, qapp, broke_off):  # noqa: F811
    """The «Чаты» audit, step 14 (finding Ч2), in the window on the real hub. A model's server that is gone (a port
    nobody listens on) fails a chat's answer while another chat is open: the error was shown nowhere - not then, not
    when the chat was opened - and its question stayed with nothing under it. Now the window says whose chat it is,
    the chat opened later has the error's card under the question, and an answer that came after takes it away."""
    hub.app.state.gateway.register(OpenAICompatProvider("cut", broke_off.url))
    assert hub.post("/v1/models/sync").status_code == 200
    with closing(socket.socket()) as free:  # a port nobody listens on: the model's server is gone
        free.bind(("127.0.0.1", 0))
        nobody = f"http://127.0.0.1:{free.getsockname()[1]}"
    hub.app.state.gateway.register(OpenAICompatProvider("cut", nobody))
    failed = hub.post("/v1/conversations", json={"title": "Отчёт"}).json()["id"]
    other = hub.post("/v1/conversations", json={"title": "Другой"}).json()["id"]

    def free_again():
        wait_until(lambda: not hub.get(f"/v1/conversations/{failed}").json()["busy"], timeout=30)

    def kept(*kinds):
        found = hub.app.state.db.call(lambda c: c.execute("SELECT type, payload FROM events ORDER BY id").fetchall())
        return [json.loads(p) for t, p in found if t in kinds and json.loads(p).get("conversation_id") == failed]

    with window_on(hub, qapp) as quick:
        app = quick.controller
        app.load_models()
        app.openChat(other)
        wait_until(lambda: not app.bg.busy)
        body = {"content": "Скажи привет", "model_id": "cut/coder"}
        assert hub.post(f"/v1/conversations/{failed}/messages", json=body).status_code == 202
        free_again()
        said = kept("chat.error")
        assert said, "the hub said no chat.error"
        app.on_event({"type": "chat.error", "payload": said[-1]})  # as the hub sent it
        assert app.flashError and "Отчёт" in app.flashText, app.flashText  # the old code: no word of it
        assert app.pane.messages.rows == []  # the open chat is another

        app.openChat(failed)
        wait_until(lambda: not app.bg.busy and app.pane.messages.rows, timeout=10)
        # the old code: the question alone
        assert [r["role"] for r in app.pane.messages.rows] == ["user", "error"]
        assert said[-1]["detail"] in app.pane.messages.rows[-1]["text"]
        app.openChat(failed)  # read anew in its place
        wait_until(lambda: not app.bg.busy)
        assert [r["role"] for r in app.pane.messages.rows] == ["user", "error"]

        # the server is back: the next message is answered, and the chat no longer says the error
        broke_off.whole, broke_off.piece = True, "Привет!"
        hub.app.state.gateway.register(OpenAICompatProvider("cut", broke_off.url))
        assert hub.post(f"/v1/conversations/{failed}/messages", json=body).status_code == 202
        free_again()
        assert hub.get(f"/v1/conversations/{failed}").json()["error"] is None
        app.openChat(other)
        app.openChat(failed)
        wait_until(lambda: not app.bg.busy and app.pane.messages.rows, timeout=10)
        assert [r["role"] for r in app.pane.messages.rows] == ["user", "user", "assistant"]
        assert quick.warnings == []


@pytest.mark.parametrize("tool", ["yarn", "pnpm"])
def test_a_package_command_in_a_tasks_copy_leaves_the_projects_packages(hub, repo, tmp_path, tool):  # noqa: F811
    """Portion 9, step 8 (DirectorIssues, problem 48, recommendation Ф2): a task's copy has the project's packages
    through a link (portion 6), and real yarn 1.22.22 run there removed the project's packages its package.json did
    not name, pnpm 12.23.0 wrote its own among them (npm takes the link away itself, portion 8). Now the hub takes the
    link away before a command that changes packages: it installs into the copy's own folder, the project's packages
    stay as they were, the model reads why; a command that changes none keeps the link, and the copy is not linked
    again. Real git, the hub's own terminal; yarn and pnpm really run when they are on this computer."""
    import os
    from functools import partial

    from hub import commands
    from hub import sandbox as sb
    from tests.conftest import run_git
    from tests.folder_link import is_folder_link
    from tests.test_sandbox import project_of

    (repo / "package.json").write_text('{"name": "proj", "version": "1.0.0", "scripts": {"lint": "node -e 0"}}',
                                       encoding="utf-8", newline="\n")  # fmt: skip
    with (repo / ".gitignore").open("a", encoding="utf-8", newline="\n") as ignored:
        ignored.write("node_modules/\n")
    run_git(repo, "add", "package.json", ".gitignore")
    run_git(repo, "commit", "-q", "-m", "node")
    package = repo / "node_modules" / "tiny"
    package.mkdir(parents=True)
    (package / "package.json").write_text('{"name": "tiny", "version": "1.0.0"}', encoding="utf-8")
    (package / "index.js").write_text("module.exports = 41\n", encoding="utf-8")
    project = project_of(repo, hub.post("/v1/projects", json={"path": str(repo)}).json()["id"])
    copy = sb.ensure(tmp_path / "worktrees", "conv-y", project)
    link = copy.root / "node_modules"
    assert is_folder_link(link)

    def run(command: str) -> str:
        return hub.portal.call(partial(commands.run, hub.app.state.terminals, copy, {"command": command}, by="model"))

    said = run(f"{tool} run lint")  # changes no packages
    assert is_folder_link(link) and "was a link" not in said
    said = run(f"{tool} install --offline" + (" --non-interactive" if tool == "yarn" else ""))
    assert "the link was taken away first" in said, said
    assert not is_folder_link(link)  # the old code: the link, and yarn writing through it
    assert sorted(os.listdir(repo / "node_modules")) == ["tiny"] and (package / "index.js").is_file()
    sb.link_packages(repo, copy.root)  # as the next turn's ensure does
    assert not is_folder_link(link)  # its packages are its own now
    sb.discard(tmp_path / "worktrees", "conv-y", project)
    assert (package / "index.js").is_file()


def install_of(server, family):
    """The install as this picture set's or family's, if there is one."""
    return next((j for j in server.get("/v1/install/jobs").json()["jobs"] if j["plan"].get("set") == family), None)


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_a_found_model_for_amd_cards_says_so_and_its_variant_is_not_installed(installs, qapp, monkeypatch):  # noqa: F811
    """«Стабилизация» portion 7, step 3 (found at the audit of complaint 16): 23.11 the user clicked «Установить» six
    times at a video model for AMD cards (Harsha001's LTX-2.5 ROCmFPX) - a format AFO's engine does not read. In the
    window on the real hub: the search row says «не для этой видеокарты», and the variant in that format has its words
    and an «Установить» that is not enabled - a click on it starts nothing."""
    from PySide6.QtCore import QObject

    from tests import test_model_install as tmi

    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [DRAW, FILM, DISTILLED]}), encoding="utf-8")
    monkeypatch.setattr(installs.app.state.installer, "machine", lambda: MACHINE)
    monkeypatch.setattr(installs.app.state.visual, "_machine", lambda: MACHINE)
    rocm = {**FOUND_FILM, "id": "someone/Film-ROCmFPX-GGUF", "tags": [*FOUND_FILM["tags"], "amd", "rocm", "rocmfp4"]}
    monkeypatch.setattr(tmi, "SEARCH", [*tmi.SEARCH, rocm])
    memory = {**tmi.SPACE["memory"], "commit_limit_gib": 80.0, "commit_used_gib": 20.0}
    installs.app.state.status.latest = {**tmi.SPACE, "memory": memory}
    with window_on(installs, qapp) as quick:
        window, view = quick.window, quick.controller.install_view
        quick.controller.openUi("install-models")
        sheet = window.findChild(QObject, "installSheet")
        wait_until(lambda: sheet.property("opened"))
        body = sheet.property("contentItem")
        click(window, item_saying(body, "Поиск на Hugging Face"))
        click(window, item_saying(body, "Видео"))
        wait_until(lambda: not view.searching and any(r["repo"] == rocm["id"] for r in view.found), timeout=10)
        row = next(r for r in view.found if r["repo"] == rocm["id"])
        assert row["fit"].startswith("не для этой видеокарты") and row["fitTone"] == "error"
        assert item_saying(body, row["fit"]) is not None  # on the row
        click(window, item_saying(body, rocm["id"]))
        wait_until(lambda: view.repoName == rocm["id"] and view.variants, timeout=10)
        shown = next(v for v in view.variants if v["key"] == "film-dev/Q4_0_ROCMFP4")
        assert shown["tone"] == "error" and "движок AFO его не читает" in shown["words"]
        button = item_named(body, "installVariant_film-dev/Q4_0_ROCMFP4")
        assert button is not None and button.isVisible() and not button.property("enabled")
        click(window, button)
        for _ in range(20):
            qapp.processEvents()
        assert install_of(installs, "film-dev") is None and quick.warnings == []


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_a_found_model_clicked_in_the_search_shows_its_variants_to_install(installs, qapp, monkeypatch):  # noqa: F811
    """The user's complaint (2026-11-17, AFO 0.1.15): a video model could not be installed through the window - a
    click on unsloth/LTX-2.5-GGUF in «Поиск на Hugging Face» led to «Подборка», «Рисовать», where it is not: 0.1.13's
    jump to a picture set's card (`picture`) stood before 47.7б's path, and the hub names the set of every repository
    holding a family's main file - 26 families without a card since 0.1.14. The window's tests had stood in an answer
    of the hub's own making. Here the hub is the real one: a click on a found model, of a family without a card and of
    a set with one, shows its variants in the search, and «Установить» there installs the one chosen."""
    from PySide6.QtCore import QObject

    from tests import test_model_install as tmi

    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [DRAW, FILM, DISTILLED]}), encoding="utf-8")
    monkeypatch.setattr(installs.app.state.installer, "machine", lambda: MACHINE)
    monkeypatch.setattr(installs.app.state.visual, "_machine", lambda: MACHINE)
    monkeypatch.setattr(tmi, "SEARCH", [*tmi.SEARCH, FOUND_FILM, FOUND_DRAW])
    memory = {**tmi.SPACE["memory"], "commit_limit_gib": 80.0, "commit_used_gib": 20.0}  # as the hub's own look says
    installs.app.state.status.latest = {**tmi.SPACE, "memory": memory}
    with window_on(installs, qapp) as quick:
        window, view = quick.window, quick.controller.install_view
        quick.controller.openUi("install-models")
        sheet = window.findChild(QObject, "installSheet")
        wait_until(lambda: sheet.property("opened"))
        body = sheet.property("contentItem")
        click(window, item_saying(body, "Поиск на Hugging Face"))
        click(window, item_saying(body, "Видео"))
        wait_until(lambda: not view.searching and view.found, timeout=10)
        click(window, item_saying(body, FOUND_FILM["id"]))
        wait_until(lambda: view.repoName == FOUND_FILM["id"] and view.variants, timeout=10)
        assert view.tab == "search"  # still the search: its variants open in it
        row = next(r for r in view.found if r["repo"] == FOUND_FILM["id"])
        assert "«Рисовать»" not in row["fit"]  # nowhere else to go
        assert [v["quant"] for v in view.variants] == ["Film dev · Q4_0", "Film dev · UD-Q4_0",
                                                       "Film distilled · Q4_0"]  # fmt: skip
        button = item_named(body, "installVariant_film-distilled/Q4_0")
        assert button is not None and button.isVisible() and button.property("text") == "Установить"
        click(window, button)
        wait_until(lambda: install_of(installs, "film-distilled"), timeout=10)
        film = install_of(installs, "film-distilled")
        assert (film["repo"], film["quant"], film["plan"].get("found")) == (FOUND_FILM["id"], "Q4_0", FOUND_FILM["id"])
        assert wait_for(installs, film["id"], "done", "failed")["status"] == "done"

        # a set with a card among «Рисовать» - its own repository's variants too, the card's variant the card's install
        assert item_saying(body, "Назад") is None  # one way back: the arrow by the title (Д15.7)
        click(window, item_named(body, "sheetBack"))
        wait_until(lambda: view.repoName == "")
        click(window, item_saying(body, "Рисовать"))
        wait_until(lambda: not view.searching and any(r["repo"] == FOUND_DRAW["id"] for r in view.found), timeout=10)
        click(window, item_saying(body, FOUND_DRAW["id"]))
        wait_until(lambda: view.repoName == FOUND_DRAW["id"] and view.variants, timeout=10)
        click(window, item_named(body, "installVariant_draw/Q4_0"))
        wait_until(lambda: install_of(installs, "draw"), timeout=10)
        draw = install_of(installs, "draw")
        assert wait_for(installs, draw["id"], "done", "failed")["status"] == "done"
        assert "found" not in draw["plan"]  # the card's own model: the card says it is installed
        card = next(m for m in installs.get("/v1/install/pictures").json()["models"] if m["id"] == "draw")
        assert card["installed"] == [draw["model_id"]]
        assert quick.warnings == []


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_a_found_picture_model_says_what_goes_on_the_card_and_what_into_memory(installs, qapp, monkeypatch):  # noqa: F811
    """The user's complaint (2026-11-17, AFO 0.1.15): MiniMax-H3 on a 16 GB card - «≈ 35,7 ГБ с кодировщиком и VAE —
    помещается в видеопамять — быстро», though only the model goes on the card, the encoder and VAE into the
    computer's memory. Now a found model says how much goes on the card, how much into the computer's memory and how
    much comes from the internet; one the memory cannot hold - «не хватит памяти компьютера»; a family nobody ran
    here - «по расчёту, не проверялась»; the line over the sheet says what the video memory it names is. The catalog's
    descriptions say what a model is, not how fast it is: the verdict beside it does not argue with them."""
    import re

    from PySide6.QtCore import QObject

    from app.ui.install_view import gb
    from tests import test_model_install as tmi

    real = json.loads(Path(mi.__file__).with_name("model_catalog.json").read_text(encoding="utf-8"))["pictures"]
    speed = re.compile(r"быстр|медлен|за секунд|за несколько|\d+ с\b|минут", re.IGNORECASE)
    assert [e["id"] for e in real if speed.search(e["about"]["ru"]) or speed.search(e["about"].get("en", ""))] == []
    assert {e["id"] for e in real if e.get("checked")} == {
        "sdxs-512", "flux2-klein-4b", "z-image-turbo", "wan2.2-ti2v-5b-turbo", "qwen-image-2.1-turbo",
        "flux3-image-klein", "qwen-image", "wan2.2-ti2v-5b", "wan2.2-i2v-a14b", "ltx-2.3-distilled"}  # fmt: skip

    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [{**DRAW, "checked": True}, FILM, DISTILLED]}),
                          encoding="utf-8")  # fmt: skip
    installer = installs.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: MACHINE)
    monkeypatch.setattr(tmi, "SEARCH", [*tmi.SEARCH, FOUND_FILM, FOUND_DRAW])
    for name in ("PICTURE_COMPUTE_GIB", "PICTURE_STAGING_GIB", "SD_MARGIN_GIB", "TIGHT_GIB"):  # the stand: kilobytes
        monkeypatch.setattr(mi, name, 0.0)
    card = {"gpu": "RTX", "vram_total_gib": 15.9, "vram_gib": 14.9, "ram_total_gib": 64.0, "ram_gib": 60.0,
            "loaded": [], "busy": ""}  # fmt: skip
    space = {"now": card}
    monkeypatch.setattr(installer, "space", lambda: space["now"])
    with window_on(installs, qapp) as quick:
        window, view = quick.window, quick.controller.install_view
        quick.controller.openUi("install-models")
        sheet = window.findChild(QObject, "installSheet")
        wait_until(lambda: sheet.property("opened") and not quick.controller.bg.busy)
        body = sheet.property("contentItem")
        line = item_named(body, "installSystem").property("text")
        assert line.startswith("RTX: модели можно занять ≈ 14,9 ГБ видеопамяти из 15,9 ГБ — остальное оставлено "
                               "рабочему столу и другим программам · ")  # fmt: skip

        # the model (≈ 42 875 bytes, 70 000 parameters as about Q4_K_M) on the card, its encoder and VAE (90 000)
        # beyond the card's rest - in the computer's memory
        space["now"] = {**card, "vram_gib": 50_000 / mi.GIB, "ram_gib": 1_000_000 / mi.GIB}
        click(window, item_saying(body, "Поиск на Hugging Face"))
        click(window, item_saying(body, "Видео"))
        wait_until(lambda: not view.searching and any(r["repo"] == FOUND_FILM["id"] for r in view.found), timeout=10)
        fit = next(m for m in view._found if m["repo"] == FOUND_FILM["id"])["fit"]
        model = int(70_000 * mi.FIT_BITS / 8)
        assert (fit["verdict"], fit["card"], fit["ram"], fit["download"]) == ("gpu", model, 90_000, model + 90_000)
        said = (f"AFO ставит её сам: на видеокарте ≈ {gb(model)}, в памяти компьютера ≈ {gb(90_000)} — быстро "
                f"(по расчёту, не проверялась) · скачается ≈ {gb(model + 90_000)}")  # fmt: skip
        assert next(r for r in view.found if r["repo"] == FOUND_FILM["id"])["fit"] == said
        assert item_saying(body, said) is not None  # in the window, under the found model

        click(window, item_saying(body, FOUND_FILM["id"]))
        wait_until(lambda: view.repoName == FOUND_FILM["id"] and view.variants, timeout=10)
        words = {v["quant"]: v["words"] for v in view.variants}
        assert words["Film distilled · Q4_0"] == (
            f"на видеокарте ≈ {gb(41_000)}, в памяти компьютера ≈ {gb(90_000)} — быстро (по расчёту, не проверялась) "
            f"· скачается ≈ {gb(41_000 + 90_000)}")  # fmt: skip
        assert item_saying(body, words["Film distilled · Q4_0"]) is not None
        click(window, item_named(body, "sheetBack"))  # back to the list: the arrow by the title (Д15.7)
        wait_until(lambda: view.repoName == "")

        # a checked family whose model does not fit the card: all of it in the computer's memory, no «по расчёту»
        click(window, item_saying(body, "Рисовать"))
        wait_until(lambda: not view.searching and any(r["repo"] == FOUND_DRAW["id"] for r in view.found), timeout=10)
        drawn = int(120_000 * mi.FIT_BITS / 8)
        assert next(r for r in view.found if r["repo"] == FOUND_DRAW["id"])["fit"] == (
            f"AFO ставит её сам: в памяти компьютера ≈ {gb(drawn + 90_000)} — медленнее: модель не помещается в "
            f"видеопамять, видеокарта считает её по частям · скачается ≈ {gb(drawn + 90_000)}")  # fmt: skip

        # the computer's memory does not hold the encoder and VAE beside the model
        space["now"] = {**card, "vram_gib": 50_000 / mi.GIB, "ram_gib": 1_000 / mi.GIB}
        click(window, item_saying(body, "Видео"))
        wait_until(lambda: not view.searching and any(r["repo"] == FOUND_FILM["id"] for r in view.found), timeout=10)
        row = next(r for r in view.found if r["repo"] == FOUND_FILM["id"])
        assert row["fit"].startswith("AFO ставит её сам: не хватит памяти компьютера: нужно ≈ ")
        assert row["fitTone"] == "error"
        assert quick.warnings == []


def gguf_header(tensors):
    """A GGUF file's header alone: an architecture, a few tokens and the table of `tensors` - (name, dims, ggml type) -
    with no weights after it: what Hugging Face's first bytes of an encoder show."""

    def string(text):
        data = text.encode()
        return struct.pack("<Q", len(data)) + data

    out = b"GGUF" + struct.pack("<IQQ", 3, len(tensors), 2)
    out += string("general.architecture") + struct.pack("<I", 8) + string("gemma3")
    out += string("tokenizer.ggml.tokens") + struct.pack("<IIQ", 9, 8, 3) + b"".join(map(string, "abc"))
    for name, dims, kind in tensors:
        out += string(name) + struct.pack(f"<I{len(dims)}Q", len(dims), *dims) + struct.pack("<IQ", kind, 0)
    return out


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_a_found_video_model_at_the_cards_edge_is_not_called_fast(installs, qapp, monkeypatch):  # noqa: F811
    """The user's complaint and 48.8's numbers: LTX-2.3 distilled Q4_0 on the RTX 5080 was «помещается — быстро», and
    sd.cpp's auto-fit put all of it in RAM - the hub took the card less 1 GB while the desktop held 1,3, and half a
    gigabyte for the encoder's largest tensor while gemma's is ≈ 0,8. Now a picture or video model is judged by what
    the card has free when sd.cpp starts: the desktop and other programs as they are (measured while llama-swap holds
    no model, kept while it does), not less than the reserve; the encoder's largest tensor is read from its file's
    header on Hugging Face; less than 0,5 GB to spare is «впритык». A chat model's room stays the computer's (38.1)."""
    from PySide6.QtCore import QObject

    from tests import test_model_install as tmi

    mib = 1 << 20
    model, encoder, vae = 12_127 * mib, 9_286 * mib, 1_384 * mib  # 48.8's auto-fit plan, MiB
    embedding = 262_144 * 3_840 * 210 // 256  # gemma-3-12b's token_embd in Q6_K: ≈ 0,8 GB
    header = gguf_header([("token_embd.weight", (3_840, 262_144), 14), ("blk.0.attn_q.weight", (3_840, 4_096), 12)])
    monkeypatch.setitem(tmi.PICTURES["test/Words-GGUF"], "words-Q4_K_M.gguf", header)
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [DISTILLED]}), encoding="utf-8")
    installer = installs.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: MACHINE)
    monkeypatch.setattr(tmi, "SEARCH", [*tmi.SEARCH, FOUND_FILM])
    listed, real = installer._listed, {"distilled/film-distilled-Q4_0.gguf": model, "words-Q4_K_M.gguf": encoder,
                                       "split_files/vae/vae.safetensors": vae}  # fmt: skip

    async def sized(repo, **how):  # the stand's files are kilobytes: Hugging Face's sizes of the real ones
        found = await listed(repo, **how)
        return {**found, "files": {p: {**f, "size": real.get(p, f["size"])} for p, f in found["files"].items()}}

    monkeypatch.setattr(installer, "_listed", sized)
    memory = {**tmi.SPACE["memory"], "commit_limit_gib": 80.0, "commit_used_gib": 20.0}
    card = {"name": "RTX 5080", "vram_total_mib": 16_303, "vram_used_mib": 1_331}  # the desktop: 1,3 GB
    installs.app.state.status.latest = {"gpu": card, "memory": memory, "local": {"reachable": True, "running": []}}
    with window_on(installs, qapp) as quick:
        window, view = quick.window, quick.controller.install_view
        quick.controller.openUi("install-models")
        sheet = window.findChild(QObject, "installSheet")
        wait_until(lambda: sheet.property("opened") and not quick.controller.bg.busy)
        body = sheet.property("contentItem")
        click(window, item_saying(body, "Поиск на Hugging Face"))
        click(window, item_saying(body, "Видео"))
        wait_until(lambda: not view.searching and any(r["repo"] == FOUND_FILM["id"] for r in view.found), timeout=10)
        click(window, item_saying(body, FOUND_FILM["id"]))
        wait_until(lambda: view.repoName == FOUND_FILM["id"] and view.variants, timeout=10)
        (variant,) = view.variants
        assert variant["words"].startswith("в памяти компьютера ≈ ") and "медленнее" in variant["words"]
        assert "быстро" not in variant["words"] and variant["tone"] == "warn"
        assert item_saying(body, variant["words"]) is not None  # in the window
        assert embedding in installer._largest.values()  # read from the encoder's header
        assert quick.warnings == []

        space = installs.get("/v1/install/system").json()["space"]
        assert (space["vram_gib"], space["picture_gib"]) == (14.9, 14.6)  # a chat model's room: the reserve's (38.1)
        # the desktop as it was: kept while llama-swap holds a model of its own (it would count with the others)
        held = {"reachable": True, "running": [{"model": "llama-swap/a"}]}
        installs.app.state.status.latest = {"gpu": {**card, "vram_used_mib": 14_000}, "memory": memory, "local": held}
        assert installs.get("/v1/install/system").json()["space"]["picture_gib"] == 14.6
    space = {"vram_gib": 14.9, "picture_gib": 14.6, "vram_total_gib": 15.9, "ram_gib": 61.0}
    assert mi.picture_fit(model, encoder + vae, space, staging=embedding) == "split"
    assert mi.picture_fit(11_500 * mib, encoder + vae, space, staging=embedding) == "tight"  # 0,1 GB to spare
    assert mi.picture_fit(11_000 * mib, encoder + vae, space, staging=embedding) == "gpu"


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_a_part_closed_on_hugging_face_is_said_before_anything_downloads(installs, qapp, monkeypatch):  # noqa: F811
    """The user's complaint (2026-11-18, AFO 0.1.16): LTX-2.5 Q3_K_M from the search - «1,0 МБ/с · ещё ≈ 359 мин».
    Beside the slow GitHub, its encoder (Gemma 4 12B, 8,4 GB) lies in a gated repository (elix3r's): without a token
    and its terms accepted Hugging Face answers 401, and the install would have stopped on it after the engine and the
    11 GB model - the hub looked at the found repository's gating only. Now the variants say which part is closed,
    where to accept its terms and where the token goes; «Установить» starts nothing until the token may read it."""
    from PySide6.QtCore import QObject

    from tests import test_model_install as tmi

    closed = "someone/Closed-Words-GGUF"
    encoder = {"role": "llm", "repo": closed, "path": "closed-words-Q4_K_M.gguf"}  # LTX-2.5's Gemma 4 12B, as it lies
    family = {**DISTILLED, "files": [DISTILLED["files"][0], encoder, DISTILLED["files"][2]]}
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [family]}), encoding="utf-8")
    installer = installs.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: MACHINE)
    monkeypatch.setattr(installs.app.state.visual, "_machine", lambda: MACHINE)
    monkeypatch.setattr(tmi, "SEARCH", [*tmi.SEARCH, FOUND_FILM])
    token = {"now": None}  # «Подключения»: no Hugging Face token, as on the user's computer
    monkeypatch.setattr(installer, "token", lambda: token["now"])
    memory = {**tmi.SPACE["memory"], "commit_limit_gib": 80.0, "commit_used_gib": 20.0}
    installs.app.state.status.latest = {**tmi.SPACE, "memory": memory}
    with window_on(installs, qapp) as quick:
        window, view, controller = quick.window, quick.controller.install_view, quick.controller
        controller.openUi("install-models")
        sheet = window.findChild(QObject, "installSheet")
        wait_until(lambda: sheet.property("opened") and not controller.bg.busy)
        body = sheet.property("contentItem")
        click(window, item_saying(body, "Поиск на Hugging Face"))
        click(window, item_saying(body, "Видео"))
        wait_until(lambda: not view.searching and any(r["repo"] == FOUND_FILM["id"] for r in view.found), timeout=10)
        click(window, item_saying(body, FOUND_FILM["id"]))
        wait_until(lambda: view.repoName == FOUND_FILM["id"] and view.variants, timeout=10)

        # the variants say it before a click: which part, where to accept its terms, where the token goes
        note = item_named(body, "installRepoClosed")
        assert note is not None and note.isVisible(), "nothing says a part of the model is closed"
        said = note.property("text")
        assert f"huggingface.co/{closed}" in said and "«Настройки → Подключения»" in said, said
        assert item_named(body, "installRepoClosedPage").isVisible()  # its page, a click away

        # «Установить» is not enabled while it is closed («Стабилизация» portion 7, step 4): a click starts nothing - no
        # job, no engine archive from GitHub, no file of the model
        button = item_named(body, "installVariant_film-distilled/Q4_0")
        assert button.isVisible() and not button.property("enabled")
        click(window, button)
        for _ in range(20):
            qapp.processEvents()
        assert install_of(installs, "film-distilled") is None and FakeHub.github_auth == []
        assert not (installs.tmp / "localchat-model" / "pictures" / "someone").exists()

        # the token of an account that accepted the terms: the note goes, the install goes to the end
        token["now"] = "hf_good"
        click(window, item_named(body, "sheetBack"))  # back to the list: the arrow by the title (Д15.7)
        wait_until(lambda: view.repoName == "")
        click(window, item_saying(body, FOUND_FILM["id"]))
        wait_until(lambda: view.repoName == FOUND_FILM["id"] and view.variants and not view.repoLoading, timeout=10)
        assert not item_named(body, "installRepoClosed").isVisible()
        click(window, item_named(body, "installVariant_film-distilled/Q4_0"))
        wait_until(lambda: install_of(installs, "film-distilled"), timeout=10)
        film = install_of(installs, "film-distilled")
        assert wait_for(installs, film["id"], "done", "failed")["status"] == "done"
        assert quick.warnings == []


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_a_closed_model_installs_after_its_terms_are_accepted_and_checked_again(installs, qapp, monkeypatch):  # noqa: F811
    """«Стабилизация» portion 7, step 4 (found at the audit of complaint 16): 23.11 the user clicked «Установить» six
    times under «closed», each a refusal; and once the terms were accepted, the hub believed «closed» a minute more.
    In the window on the real hub: while a part is closed «Установить» is not enabled; «Проверить снова» beside the
    page's button asks Hugging Face again - still closed, it stays so; the terms accepted with the same key, the note
    goes, «Установить» is enabled and the install goes to the end."""
    from PySide6.QtCore import QObject

    from tests import test_model_install as tmi

    closed = "someone/Closed-Words-GGUF"
    encoder = {"role": "llm", "repo": closed, "path": "closed-words-Q4_K_M.gguf"}  # LTX-2.5's Gemma 4 12B, as it lies
    family = {**DISTILLED, "files": [DISTILLED["files"][0], encoder, DISTILLED["files"][2]]}
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [family]}), encoding="utf-8")
    installer = installs.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: MACHINE)
    monkeypatch.setattr(installs.app.state.visual, "_machine", lambda: MACHINE)
    monkeypatch.setattr(tmi, "SEARCH", [*tmi.SEARCH, FOUND_FILM])
    monkeypatch.setattr(installer, "token", lambda: "hf_someone")  # a key whose account has not accepted the terms
    memory = {**tmi.SPACE["memory"], "commit_limit_gib": 80.0, "commit_used_gib": 20.0}
    installs.app.state.status.latest = {**tmi.SPACE, "memory": memory}
    with window_on(installs, qapp) as quick:
        window, view, controller = quick.window, quick.controller.install_view, quick.controller
        controller.openUi("install-models")
        sheet = window.findChild(QObject, "installSheet")
        wait_until(lambda: sheet.property("opened") and not controller.bg.busy)
        body = sheet.property("contentItem")
        click(window, item_saying(body, "Поиск на Hugging Face"))
        click(window, item_saying(body, "Видео"))
        wait_until(lambda: not view.searching and any(r["repo"] == FOUND_FILM["id"] for r in view.found), timeout=10)
        click(window, item_saying(body, FOUND_FILM["id"]))
        wait_until(lambda: view.repoName == FOUND_FILM["id"] and view.variants, timeout=10)
        assert item_named(body, "installRepoClosed").isVisible()
        button = item_named(body, "installVariant_film-distilled/Q4_0")
        assert button.isVisible() and not button.property("enabled")

        again = item_named(body, "installRepoRecheck")
        assert again is not None and again.isVisible() and again.property("text") == "Проверить снова"
        click(window, again)  # nothing changed on the site: still closed
        wait_until(lambda: not view.repoChecking, timeout=10)
        assert item_named(body, "installRepoClosed").isVisible() and not button.property("enabled")

        monkeypatch.setattr(tmi, "ACCEPTED", {closed})  # the terms accepted on the site, the same key
        click(window, item_named(body, "installRepoRecheck"))
        wait_until(lambda: not view.repoChecking and not item_named(body, "installRepoClosed").isVisible(), timeout=10)
        button = item_named(body, "installVariant_film-distilled/Q4_0")
        assert button.isVisible() and button.property("enabled")
        click(window, button)
        wait_until(lambda: install_of(installs, "film-distilled"), timeout=10)
        film = install_of(installs, "film-distilled")
        downloaded = wait_for(installs, film["id"], "trialwait", "trial", "done", "failed")  # its files came: the
        assert downloaded["status"] != "failed", downloaded["error"]  # trial may wait for a game on this card
        assert quick.warnings == []


def test_a_sum_hidden_before_the_token_came_does_not_spoil_the_download(installs, monkeypatch):  # noqa: F811
    """The user's complaint (2026-11-19, AFO 0.1.17): «LTX-2.5 UD-Q3_K_XL — не вышло: gemma4-12b-with-proj-ltx-2.5-
    Q4_K_M.gguf: файл пришёл повреждённым (sha256 не совпал) — скачается заново» - four times in half an hour, after
    8,4 GB twice each. Hugging Face lists a gated repository's files to one it does not let in with 64 asterisks in
    place of each sha256; the hub had looked at the encoder's repository before the token came (AFO 0.1.16), kept the
    answer in hf_answers.json, and the install and its «Повторить» checked the file against the asterisks. Now an answer
    kept before is asked again, and a file whose sum is not known - in an install 0.1.17 made - has its sum asked at its
    commit with the token before it comes: «Повторить» brings that file alone."""
    from tests import test_model_install as tmi

    closed, path = "someone/Closed-Words-GGUF", "closed-words-Q4_K_M.gguf"
    encoder = {"role": "llm", "repo": closed, "path": path}  # LTX-2.5's Gemma 4 12B, as it lies
    family = {**DISTILLED, "files": [DISTILLED["files"][0], encoder, DISTILLED["files"][2]]}
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [family]}), encoding="utf-8")
    installer = installs.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: MACHINE)
    monkeypatch.setattr(installs.app.state.visual, "_machine", lambda: MACHINE)
    monkeypatch.setattr(tmi, "SEARCH", [*tmi.SEARCH, FOUND_FILM])
    token = {"now": None}  # «Подключения»: no Hugging Face token yet, as on the user's computer
    monkeypatch.setattr(installer, "token", lambda: token["now"])
    memory = {**tmi.SPACE["memory"], "commit_limit_gib": 80.0, "commit_used_gib": 20.0}
    installs.app.state.status.latest = {**tmi.SPACE, "memory": memory}
    real = hashlib.sha256(tmi.PICTURES[closed][path]).hexdigest()

    # AFO 0.1.16 looked at the model without the token and kept what Hugging Face said as it said it: the asterisks
    assert installs.get(f"/v1/install/pictures/repo/{FOUND_FILM['id']}").status_code == 200
    file = data_paths().hf_answers
    kept = json.loads(file.read_text(encoding="utf-8"))
    for entry in kept["repos"].values():
        entry["found"].pop("hidden", None)
    for listed in kept["repos"][f"files:{closed}"]["found"]["files"].values():
        listed["sha256"] = "*" * 64
    file.write_text(json.dumps(kept), encoding="utf-8")
    installer._repos.clear()
    installer._load_answers()  # the update to 0.1.17: a new hub, the answers from the file

    # the token of an account that accepted the terms: the install goes to the end, the encoder checked
    token["now"] = "hf_good"
    answer = installs.post("/v1/install/pictures", json={"id": "film-distilled", "repo": FOUND_FILM["id"],
                                                         "quant": "Q4_0"})  # fmt: skip
    assert answer.status_code == 200, answer.text
    film = wait_for(installs, answer.json()["job"]["id"], "done", "failed")
    assert film["status"] == "done", film["error"]
    part = next(f for f in film["files"] if f["role"] == "llm")
    assert part["sha256"] == real

    # the install as 0.1.17 left it on the user's computer: the encoder's sum the asterisks, its file thrown away
    model = Path(film["folder"]) / "distilled" / "film-distilled-Q4_0.gguf"
    before = model.stat().st_mtime_ns
    Path(part["at"]).unlink()
    files = [{**f, "sha256": "*" * 64, "done": False} if f["role"] == "llm" else f for f in film["files"]]
    said = f"{path}: файл пришёл повреждённым (sha256 не совпал) — скачается заново"
    installs.app.state.db.call(lambda conn: mi._update(conn, film["id"], files=files, status="failed", error=said))
    assert installs.post(f"/v1/install/jobs/{film['id']}/resume").status_code == 200  # «Повторить»
    again = wait_for(installs, film["id"], "done", "failed")
    assert again["status"] == "done", again["error"]
    assert Path(part["at"]).read_bytes() == tmi.PICTURES[closed][path]
    assert next(f for f in again["files"] if f["role"] == "llm")["sha256"] == real
    assert model.stat().st_mtime_ns == before  # the model's 12 GB stayed: only the encoder came again


def received(ws, seconds: float = 120.0) -> dict:
    """The hub's next event within `seconds` - an install that never ends fails its test, not the whole run after
    ten minutes (the small leftovers, Т2)."""
    box: list[dict] = []
    reader = threading.Thread(target=lambda: box.append(ws.receive_json()), daemon=True)
    reader.start()
    reader.join(seconds)
    assert box, f"no event from the hub in {seconds:.0f} s"
    return box[0]


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_the_time_said_while_the_engine_comes_from_github_is_the_engines(installs, qapp, monkeypatch):  # noqa: F811
    """The user's complaint (2026-11-18, AFO 0.1.16): «0,3 ГБ из 22,1 ГБ · 1,0 МБ/с · ещё ≈ 359 мин» - the video
    engine (0,94 GB) comes first, from GitHub (0,6 MB/s a connection here), and the window counted all 22,1 GB at its
    speed; the model's files come from Hugging Face at ≈ 35. Now while the engine comes the hub says how much of it is
    left and the window says its time - «программа для видео: ещё ≈ …»; the model's time comes with its own files, at
    their speed. The hub's events as the window's event thread hands them, the window's own code reading them."""
    import os

    from app.ui.install_view import left_text
    from tests import test_model_install as tmi

    engine = next(name for name in tmi.ENGINE if "cuda12" in name)
    archive = tmi._zip({"sd-server.exe": b"MZ server", "ggml-cuda.dll": os.urandom(400_000)})  # 25 chunks of 16 KB
    monkeypatch.setitem(tmi.ENGINE, engine, archive)
    model = "distilled/film-distilled-Q4_0.gguf"
    monkeypatch.setitem(tmi.PICTURES["someone/Film-Two-GGUF"], model, b"F" * 400_000)
    FakeHub.github_slow, FakeHub.slow = 0.08, 0.01  # GitHub: 25 chunks ≈ 2 s; Hugging Face: 25 ≈ 0,3 s
    monkeypatch.setattr(mi, "PROGRESS_S", 0.1)
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [DISTILLED]}), encoding="utf-8")
    monkeypatch.setattr(installs.app.state.installer, "machine", lambda: MACHINE)
    monkeypatch.setattr(installs.app.state.visual, "_machine", lambda: MACHINE)
    memory = {**tmi.SPACE["memory"], "commit_limit_gib": 80.0, "commit_used_gib": 20.0}  # as the hub's own look says
    installs.app.state.status.latest = {**tmi.SPACE, "memory": memory}
    events = {**dict(installs.headers), "Host": "127.0.0.1:8765"}
    with window_on(installs, qapp) as quick:
        view = quick.controller.install_view
        with installs.websocket_connect("/v1/events", headers=events) as ws:
            answer = installs.post("/v1/install/pictures", json={"id": "film-distilled", "repo": FOUND_FILM["id"],
                                                                 "quant": "Q4_0"})  # fmt: skip
            assert answer.status_code == 200, answer.text
            job_id, progress, said = answer.json()["job"]["id"], [], []
            for _ in range(5000):
                message = received(ws)  # not a wait for ever when the install never ends (Т2)
                kind, payload = message.get("type") or "", message.get("payload") or {}
                if kind.startswith("install."):
                    view.on_event(kind, payload)
                if kind == "install.progress" and payload["id"] == job_id and payload["speed"] > 0:
                    progress.append(payload)
                    said.append(view.status["text"])
                if kind == "install.changed" and payload["job"]["id"] == job_id and payload["job"]["status"] in (
                        "done", "failed"):  # fmt: skip
                    assert payload["job"]["status"] == "done", payload["job"]["error"]
                    break
    engine_bytes = sum(len(data) for data in tmi.ENGINE.values())
    github = [(p, s) for p, s in zip(progress, said, strict=True) if p.get("engine_left")]
    assert github, "the hub does not say how much of the engine is left"
    for p, s in github:  # the engine's own time, at GitHub's speed
        assert 0 < p["engine_left"] <= engine_bytes and p["engine_left"] < p["total_bytes"] - p["done_bytes"]
        assert f"программа для видео: {left_text(p['engine_left'] / p['speed'])}" in s, s
    hugging_face = [(p, s) for p, s in zip(progress, said, strict=True) if not p.get("engine_left")]
    assert hugging_face, said
    for p, s in hugging_face:  # the model's files: the rest of it, at their speed
        assert "программа" not in s and left_text((p["total_bytes"] - p["done_bytes"]) / p["speed"]) in s, s


# --- «Доверенный» by rules (0.1.17, the user's complaint of 2026-11-17 and his word of 2026-11-18) ---


def cards_of(hub, conv):  # noqa: F811 - the fixture's name
    """Every request of this chat the queue has kept, answered or not, oldest first."""
    rows = hub.app.state.db.call(lambda c: c.execute(
        "SELECT tool, status, decided_by FROM approvals WHERE conversation_id = ? ORDER BY created_at, rowid",
        (conv,)).fetchall())  # fmt: skip
    return [dict(r) for r in rows]


def answered(hub, conv):  # noqa: F811
    """The chat's answer has ended - or a card of it waits (then the test says which, instead of hanging)."""
    waits = lambda: [a for a in hub.get("/v1/approvals").json()["approvals"] if a["conversation_id"] == conv]  # noqa: E731
    wait(lambda: waits() or not hub.get(f"/v1/conversations/{conv}").json()["busy"])
    assert [a["tool"] for a in waits()] == []
    messages = hub.get(f"/v1/conversations/{conv}").json()["messages"]
    return [b for m in messages if m["role"] == "tool" for b in m["content"]]


def test_a_trusted_chat_that_read_the_web_goes_on_without_cards(hub, repo, site):  # noqa: F811
    """The user's complaint: «Доверенный», a task that reads a site - and a card on every edit after it. His word:
    it asks nothing inside the project, after reading what others wrote too."""
    steps = [[fetch_call(f"{site}/doc")], [{"id": "w1", "name": "edit_file", "input": edit()}],
             [tc.run("Write-Output after-the-page")]]  # fmt: skip
    pid, conv, _provider = ch.setup_chat(hub, repo, steps, mode="trusted")
    hub.patch(f"/v1/projects/{pid}", json={"cloud_ok": True})  # the page itself is read unasked then (2026-10-28)
    ch.say(hub, conv)
    page, written, ran = answered(hub, conv)
    assert "# Установка" in page["output"] and hub.portal.call(hub.app.state.chat.read_the_web, conv)
    assert written["error"] is False and (repo / "src" / "app.py").read_text(encoding="utf-8").startswith("print('пр")
    assert ran["error"] is False and "after-the-page" in ran["output"]
    assert cards_of(hub, conv) == []  # nothing was asked


def test_a_trusted_chat_is_refused_what_cannot_be_undone_and_asked_only_when_it_insists(hub, repo):  # noqa: F811
    """The user's word 2026-11-18, «как auto»: what deletes or cannot be undone is not asked on every step - the
    model reads a refusal and looks for another way; refused twice in a row, the person is asked. A command into the
    hub's own data is refused every time, never asked."""
    push, reset = tc.run("git push origin main"), tc.run("git reset --hard HEAD~1")
    _pid, conv, provider = ch.setup_chat(hub, repo, [[push], [tc.run("Write-Output another-way")]], mode="trusted")
    ch.say(hub, conv)
    refused, ran = answered(hub, conv)
    assert refused["error"] is True and refused["output"].startswith("not done: «Доверенный» does not do this unasked")
    assert "cannot be undone" in refused["output"] and "once more" in refused["output"]
    assert ran["error"] is False and "another-way" in ran["output"]
    assert cards_of(hub, conv) == [{"tool": "run_command", "status": "denied", "decided_by": "rules"}]

    provider.steps += [[push], [reset]]  # it found no other way: the second refusal in a row is the person's to say
    ch.say(hub, conv)
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]
    assert asked["destructive"] is True and asked["input"]["command"] == "git reset --hard HEAD~1"
    hub.post(f"/v1/approvals/{asked['id']}", json={"allow": False, "comment": "не надо"})
    results = answered(hub, conv)
    assert results[-2]["output"].startswith("not done: «Доверенный» does not do this unasked")
    assert results[-1]["output"] == "not done: the user said no - не надо"

    provider.steps += [[tc.run("Get-Content app.token")], [tc.run("type hub-claude-code.token")]]
    ch.say(hub, conv)
    first, second = answered(hub, conv)[-2:]  # twice in a row - and still no card
    for said in (first, second):
        assert said["error"] is True and said["output"].startswith("not done: «Доверенный» never does this")
        assert "own data" in said["output"]
    assert [c["decided_by"] for c in cards_of(hub, conv)] == ["rules", "rules", "app", "rules", "rules"]


def test_always_in_the_project_covers_every_edit_or_every_command_of_it(hub, repo):  # noqa: F811
    """The user's word 2026-11-17: «Разрешить всегда в «web»» on an edit takes the questions off all edits of this
    project, on a command - off all its commands; the button says what it allows. Before, the answer covered one
    tool (edit_file, not write_file) or that very command, and the next one was asked again."""
    from app.ui import project_rows
    from app.ui.approvals import approval_rows

    new_file = {"id": "w2", "name": "write_file", "input": {"project": "proj", "path": "docs/new.md", "content": "x\n"}}
    pid, conv, provider = ch.setup_chat(hub, repo, [[{"id": "w1", "name": "edit_file", "input": edit()}]])
    projects = {pid: {"name": "proj", "path": str(repo)}}
    ch.say(hub, conv)
    asked = tc.answer_next(hub, scope="project")
    assert approval_rows([asked], projects=projects, chats={})[0]["projectScope"] == "все правки файлов в «proj»"
    ch.finished(hub, conv)
    provider.steps += [[new_file], [tc.run("Write-Output one")]]  # another write tool, another chat: not asked
    other = ch.new_chat(hub, pid)
    ch.say(hub, other)
    asked = tc.answer_next(hub, scope="project")
    assert asked["tool"] == "run_command" and (repo / "docs" / "new.md").read_text(encoding="utf-8") == "x\n"
    assert approval_rows([asked], projects=projects, chats={})[0]["projectScope"] == "все команды в «proj»"
    ch.finished(hub, other)
    rules = [r["grant_key"] for r in hub.get(f"/v1/projects/{pid}/rules").json()["rules"]]
    assert rules == ["write", "command"]
    assert [project_rows.rule_text(r) for r in rules] == ["все правки файлов", "все команды"]

    provider.steps += [[tc.run("Write-Output two")], [tc.run("pip install --dry-run nothing-at-all")]]
    third = ch.new_chat(hub, pid)  # another command: not asked; one that reaches the network: asked as ever
    ch.say(hub, third)
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]
    assert asked["network"] is True and "nothing-at-all" in asked["input"]["command"]
    assert approval_rows([asked], projects=projects, chats={})[0]["projectScope"] == ""
    hub.post(f"/v1/approvals/{asked['id']}", json={"allow": False})
    two = ch.result_of(ch.finished(hub, third))
    assert two["error"] is False and "two" in two["output"]


def test_an_answer_for_the_chat_or_the_project_holds_after_reading_the_web(hub, repo, site):  # noqa: F811
    """The user's complaint 2026-11-17: after the chat had read a site, «Разрешить: все edit_file в чате» and
    «Разрешить всегда» did nothing - the answer was read as «this once» and the rule never written, though the card
    offered both. An answer the person gave holds; the card says the chat has read what others wrote."""
    from app.ui.approvals import approval_rows

    second = {"id": "w2", "name": "edit_file", "input": edit("README.md", "# Проект", "# Проект web")}
    steps = [[fetch_call(f"{site}/doc")], [{"id": "w1", "name": "edit_file", "input": edit()}], [second],
             [tc.run("Write-Output one")], [tc.run("Write-Output two")]]  # fmt: skip
    pid, conv, _provider = ch.setup_chat(hub, repo, steps)  # «Спрашивать»
    ch.say(hub, conv)
    assert tc.answer_next(hub)["tool"] == "web_fetch"
    asked = wait(lambda: [a for a in hub.get("/v1/approvals").json()["approvals"] if a["tool"] == "edit_file"])[0]
    assert asked["tainted"] is True
    row = approval_rows([asked], projects={pid: {"name": "proj", "path": str(repo)}}, chats={})[0]
    assert row["readOthers"] is True
    hub.post(f"/v1/approvals/{asked['id']}", json={"allow": True, "scope": "chat"})
    asked = wait(lambda: [a for a in hub.get("/v1/approvals").json()["approvals"] if a["tool"] == "run_command"])[0]
    assert "one" in asked["input"]["command"] and asked["tainted"] is True  # the second edit was not asked
    hub.post(f"/v1/approvals/{asked['id']}", json={"allow": True, "scope": "project"})
    results = answered(hub, conv)  # the second command was not asked
    assert [r["error"] for r in results] == [False] * 5 and "two" in results[-1]["output"]
    assert (repo / "README.md").read_text(encoding="utf-8").startswith("# Проект web")
    assert [r["grant_key"] for r in hub.get(f"/v1/projects/{pid}/rules").json()["rules"]] == ["command"]
    fresh = ch.new_chat(hub, pid)  # a chat that read nothing of others': the card does not say it
    hub.app.state.gateway.resolve("fake/echo")[0].steps += [[second]]
    ch.say(hub, fresh)
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]
    assert asked["tainted"] is False
    hub.post(f"/v1/approvals/{asked['id']}", json={"allow": False})
    ch.finished(hub, fresh)


def test_switching_to_trusted_lets_the_open_card_go(hub, repo):  # noqa: F811
    """The user's word 2026-11-17: «смена режима действует сразу, в том числе на идущий ответ». The next action took
    the new mode already; the card open at that moment stayed and the answer stood on it. Now it closes as allowed
    when «Доверенный» would not have asked it - a card for what cannot be undone stays the person's."""
    steps = [[{"id": "w1", "name": "edit_file", "input": edit()}], [tc.run("Write-Output next")]]
    pid, conv, provider = ch.setup_chat(hub, repo, steps)  # «Спрашивать»
    ch.say(hub, conv)
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]
    assert asked["tool"] == "edit_file"
    assert hub.put(f"/v1/conversations/{conv}/context", json={"mode": "trusted"}).status_code == 200
    written, ran = answered(hub, conv)
    assert written["error"] is False and ran["error"] is False and "next" in ran["output"]
    assert cards_of(hub, conv) == [{"tool": "edit_file", "status": "allowed", "decided_by": "hub"}]

    provider.steps += [[tc.run("git push origin main")]]
    other = ch.new_chat(hub, pid)
    ch.say(hub, other)
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]
    assert asked["destructive"] is True
    assert hub.put(f"/v1/conversations/{other}/context", json={"mode": "trusted"}).status_code == 200
    assert [a["id"] for a in hub.get("/v1/approvals").json()["approvals"]] == [asked["id"]]  # still the person's
    hub.post(f"/v1/approvals/{asked['id']}", json={"allow": False})
    ch.finished(hub, other)


def test_what_the_rules_refused_is_listed_and_can_be_let_through_once(hub, repo):  # noqa: F811
    """The user's word 2026-11-18, «Недавно заблокировано»: what a trusted chat's rules refused is listed for the
    window; «Разрешить» there lets the chat's next same request through, once. What reaches the hub's own data is
    listed too - and can never be let through."""
    push = tc.run("git push origin main")
    _pid, conv, provider = ch.setup_chat(hub, repo, [[push], [tc.run("Get-Content app.token")]], mode="trusted")
    ch.say(hub, conv)
    answered(hub, conv)
    never, blocked = hub.get("/v1/approvals/blocked").json()["blocked"]  # the newest first
    assert blocked["tool"] == "run_command" and blocked["input"]["command"] == "git push origin main"
    assert blocked["conversation_id"] == conv and blocked["pass"] is None and blocked["never"] is False
    assert never["never"] is True and hub.post(f"/v1/approvals/{never['id']}/pass").status_code == 409
    assert hub.post(f"/v1/approvals/{blocked['id']}/pass").json()["pass"] == "open"
    assert hub.post(f"/v1/approvals/{blocked['id']}/pass").status_code == 409  # let through already

    provider.steps += [[tc.run("git   push origin main")], [push]]  # the same command, spaced otherwise; then again
    ch.say(hub, conv)
    passed, again = answered(hub, conv)[-2:]
    assert passed["error"] is False and passed["output"].startswith("$ git   push origin main")  # it ran
    assert again["output"].startswith("not done: «Доверенный» does not do this unasked")  # once means once
    states = [b["pass"] for b in hub.get("/v1/approvals/blocked").json()["blocked"]]
    assert states == [None, None, "used"]  # the new refusal, the hub's data, the one let through


MARK = b"\xef\xbb\xbf"  # the UTF-8 mark (BOM) PowerShell 5.1 and the old Notepad begin a file with
MARKED_MODELS = """models:
  "big":
    name: "Big model"
    cmd: |
      ${llama_server}
      -m "F:/models/big.gguf"
      -ngl 99 -fa on -c 32768 -ctk q8_0 -ctv q8_0 -np 1
      --host 127.0.0.1 --port ${PORT}
    checkEndpoint: /health
    metadata:
      engine: llama.cpp
      context: 32768
"""


def marks(path):
    """How many UTF-8 marks the file begins with."""
    data, count = path.read_bytes(), 0
    while data.startswith(MARK):
        data, count = data[len(MARK) :], count + 1
    return count


@pytest.mark.parametrize("first", ["models", "macros"])
def test_a_config_that_begins_with_the_utf8_mark_is_read_and_keeps_it(installs, monkeypatch, first):  # noqa: F811
    """The audit of internal errors, ВО23: a config saved by PowerShell 5.1 or the old Notepad begins with the UTF-8
    mark, and the hub read it as a letter of the first line - with `models:` there the launch sheet and every install
    said «в config.yaml нет раздела models», with `macros:` there llama-server's macro was not found. llama-swap
    itself reads such a file. Now the hub reads the text without the mark, by one function, and a write puts the mark
    back: the sheet's change, a failed trial's settings taken back - the whole copy, or the model's own lines - and a
    copy restored by hand leave exactly one."""
    hub = installs  # noqa: F811
    config = hub.config
    # llama-swap reads a file with the mark as usual (checked live on v267, 2026-12-01), and so does its stand-in
    monkeypatch.setattr(lc, "configured", lc.configured)  # the choice made below is taken back with the test
    server = hub.tmp / "llama.cpp" / "llama-server.exe"
    macros = f"macros:\n  llama_server: {engines.macro_of(server)}\n"
    text = MARKED_MODELS + "\n" + macros if first == "models" else macros + "\n" + MARKED_MODELS
    as_saved = MARK + text.encode("utf-8")
    config.write_bytes(as_saved)

    listed = hub.get("/v1/llama/models")  # the old code, `models:` first: 422 «в config.yaml нет раздела models»
    assert listed.status_code == 200, listed.text
    (big,) = listed.json()["models"]
    # the macro is found (the old code, `macros:` first: the command kept its «${llama_server}»)
    assert lc.arguments(big["command"])[0] == server.as_posix()
    assert (big["id"], big["engine"], big["editable"], big["context"]) == ("big", "llama.cpp", True, 32768)
    assert "problem" not in listed.json() and "problem" not in big
    assert lc.server_of(lc.read(config)) == server and lc.read(config) == text and lc.shown(config) == (text, "")
    with monkeypatch.context() as here:  # the tests' own variable names the config, and a choice is refused under it
        here.delenv(lc.CONFIG_ENV)  # (the settings' audit, Н47) - so only for this one choice
        chosen = hub.put("/v1/autostart", json={"llama_swap_config": str(config)})  # «Настройки → Запуск» takes it
    assert chosen.status_code == 200, chosen.text
    hub.put("/v1/autostart", json={"llama_swap_config": ""})
    seen = hub.get("/v1/setup").json()  # the wizard's look at the file, and the scanner's of what local models need
    assert seen["engine"]["server"] == "${llama_server}" and seen["resources"]["server"] == str(server)
    assert hub.get("/v1/setup/update").json()["server"] == str(server)  # and the update's
    job = hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q8_0"})  # an install: read, then written
    assert job.status_code == 200, job.text
    done = wait_for(hub, job.json()["job"]["id"], "done", "failed")
    assert done["status"] == "done", done["error"]
    assert marks(config) == 1 and set(lc.model_blocks(lc.read(config))) == {"big", "tiny-q8_0"}
    hub.delete("/v1/install/models/tiny-q8_0")  # and taken out again: the mark stays, one
    assert marks(config) == 1 and set(lc.model_blocks(lc.read(config))) == {"big"}
    if first == "macros":
        assert config.read_bytes() == as_saved  # the file as it was saved, to the byte
    text, as_saved = lc.read(config), config.read_bytes()  # (`models:` not the last section: a blank line more stays)

    written = hub.put("/v1/llama/models/big", json={"changes": {"context": 16384}})
    assert written.status_code == 200, written.text
    written = written.json()
    assert written["changed"] and written["verified"] and written["models"][0]["context"] == 16384
    assert marks(config) == 1 and "-c 16384" in lc.read(config)
    assert config.read_bytes() == MARK + lc.edit(text, "big", {"context": 16384}).encode("utf-8")
    assert (config.parent / written["backup"]).read_bytes() == as_saved  # the copy: the file as it was

    FakeLlamaSwap.fail = True  # it does not start with them: nobody wrote since - the whole copy comes back
    trial = hub.post("/v1/llama/models/big/trial").json()
    assert not trial["ok"] and trial["restored"] == written["backup"]
    assert config.read_bytes() == as_saved

    FakeLlamaSwap.fail = False
    written = hub.put("/v1/llama/models/big", json={"changes": {"context": 8192}}).json()
    mine = lc.read(config).replace("macros:\n", "macros:\n  mine: x\n")  # the person's own edit since, the mark kept
    config.write_bytes(MARK + mine.encode("utf-8"))
    FakeLlamaSwap.fail = True  # written by another since: only the model's own lines come back
    trial = hub.post("/v1/llama/models/big/trial").json()
    assert not trial["ok"] and trial["restored"] == written["backup"]
    assert config.read_bytes() == MARK + text.replace("macros:\n", "macros:\n  mine: x\n").encode("utf-8")

    FakeLlamaSwap.fail = False
    old = config.with_name(f"{config.name}.bak-2026-01-01-000000")  # a copy with the mark, the file without it
    old.write_bytes(as_saved)
    config.write_bytes(text.replace("32768", "4096").encode("utf-8"))
    back = hub.post("/v1/llama/restore", json={"backup": old.name})
    assert back.status_code == 200 and back.json()["verified"], back.text
    assert config.read_bytes() == as_saved  # the copy's mark is not lost
    old.write_bytes(text.replace("32768", "4096").encode("utf-8"))  # a copy without the mark, the file with it
    back = hub.post("/v1/llama/restore", json={"backup": old.name})
    assert back.status_code == 200 and back.json()["models"][0]["context"] == 4096
    assert marks(config) == 1 and lc.read(config) == text.replace("32768", "4096")  # the file's mark stays, one


# --- the audit of internal errors, part 10 (step 10.2): another copy's hub is not this copy's ---


def test_a_second_copy_of_afo_finds_its_own_hub_not_the_first_ones(isolated_data_dir, tmp_path, monkeypatch):
    """ВО47: a second copy of AFO (another data folder: a portable one, a checkout) with no hub of its own asked the
    hub's port, and any AFO hub that answered there was taken for its own - the first copy's. Its own hub was never
    started, its own app token did not fit the other's: «нет токена приложения», or 401 on every request. Now a hub
    says in /v1/health which data folder it serves (a mark, not the path), and only the hub of one's own folder is
    the hub; another's is a taken port - one's own starts on the next free one (43.9). Two real hubs."""
    from app.hub_client import connect
    from common.paths import DataPaths
    from hub import locate

    port = ep.free_port()
    monkeypatch.setenv(PORT_ENV, str(port))
    monkeypatch.setenv(LLAMA_SWAP_URL_ENV, "http://127.0.0.1:9")
    others = tmp_path / "the-first-copy" / "data"
    first = subprocess.Popen([sys.executable, "-m", "hub"], cwd=PROJECT_ROOT,
                             env={**os.environ, "LOCALCHAT_DATA_DIR": str(others)})  # fmt: skip
    mine = data_paths().ensure()
    client = None
    try:
        health = ep.wait_healthy(port, timeout=60)
        client = connect(mine, timeout=60)  # starts this copy's own hub
        assert client.base_url != f"http://127.0.0.1:{port}"
        info = client._call("GET", "/v1/info")
        assert Path(info["data_dir"]) == mine.root and info["client"]["name"] == "app"
        assert first.poll() is None  # the first copy's hub goes on
        assert health["data"] == DataPaths(others).mark != mine.mark
        assert str(others) not in json.dumps(health)  # the open answer names no folder
        assert locate.probe(f"http://127.0.0.1:{port}") == "ok"  # an AFO hub - whose, the caller did not ask
        assert locate.probe(f"http://127.0.0.1:{port}", mine) == "foreign"
        assert locate.probe(client.base_url, mine) == "ok"
    finally:
        if client is not None:
            client.shutdown()
            client.close()
        ep.stop_tree(first)
        stop_left_hub(mine)


def stop_left_hub(paths) -> None:
    """A hub left by a failed check - or one still stopping (GitHub's Mac, M1.7): it has a while to end on its own,
    then it is stopped with what it started; on any system."""
    try:
        pid = json.loads(paths.hub_info.read_text(encoding="utf-8"))["pid"]
        left = psutil.Process(pid)
    except OSError, ValueError, KeyError, psutil.Error:  # none, or gone meanwhile
        return
    try:
        left.wait(15)
    except psutil.TimeoutExpired:
        for process in [*left.children(recursive=True), left]:
            with suppress(psutil.Error):
                process.kill()
