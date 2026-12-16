"""A chat's goal (stage 11.1, D44, Q26): the chat works turn after turn until the hub's check passes - the criteria's
commands run in real hub terminals; the last turn at the soft limit and the goal parked after it; pause, steering,
resume (a parked goal with higher limits) and clear; a stopped turn pauses, a failed one blocks; criteria in words
wait for the judge; what a goal refuses; an active goal going on after a hub restart."""

import asyncio
import contextlib
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time

import psutil

from common.i18n import tr
from hub import chat, fit, goals, gpu_card, judge, sandbox
from hub.auth import create_client
from hub.claude_code import ClaudeCodeProvider
from hub.gateway import ProviderError
from hub.gateway.base import Model, StreamEvent
from hub.gateway.openai_compat import OpenAICompatProvider
from hub.projects import Project
from hub.store import MessageRow
from tests.test_agents import ByTask, ended, plug, profile, run_of
from tests.test_autonomous import Scripted, use
from tests.test_changes import wait
from tests.test_chat import WS_HOST
from tests.test_claude_code import FAKE
from tests.test_commands import shell
from tests.test_gateway import broke_off  # noqa: F401 - the broke_off fixture
from tests.test_tools import hub  # noqa: F401 - the hub fixture

DONE = shell("if (Test-Path done.txt) { exit 0 } else { exit 1 }", "test -f done.txt")  # the terminal's shell (M1.7)
WRITE = [("write_file", {"project": "proj", "path": "done.txt", "content": "ok\n"})]
BOOM = "boom"  # a step of the script: the model fails


class Gated(Scripted):
    """Scripted, but each answer waits until its gate is open (or the user stops it)."""

    def __init__(self, name, script):
        super().__init__(name, script)
        self.gate = threading.Event()
        self.gate.set()
        self.waiting = threading.Event()
        self.last = []  # the messages of the call that waits now (or came last)

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
        self.last = messages
        self.waiting.set()
        while not self.gate.is_set() and not cancel.is_set():
            await asyncio.sleep(0.02)
        self.waiting.clear()
        if cancel.is_set():
            self.prompts.append(messages)
            yield StreamEvent("end", usage={"input_tokens": 5, "output_tokens": 2}, stop_reason="end_turn")
            return
        if self.script and self.script[0] == BOOM:
            self.script.pop(0)
            self.prompts.append(messages)
            raise ProviderError("broken: 503 the server is overloaded")
        async for event in super().stream_chat(model_ref, messages, effort, cancel, tools):
            yield event


def chat_with_project(hub, repo, provider, mode="trusted"):  # noqa: F811 - the fixture's name
    use(hub, provider)
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    assert hub.put(f"/v1/conversations/{conv}/projects", json={"project_ids": [pid]}).status_code == 200
    assert hub.put(f"/v1/conversations/{conv}/context", json={"mode": mode}).status_code == 200
    return pid, conv


def set_goal(hub, conv, **fields):  # noqa: F811
    body = {"objective": "Создать done.txt", "criteria": [{"command": DONE}], "model_id": "agent/m", **fields}
    response = hub.put(f"/v1/conversations/{conv}/goal", json=body)
    assert response.status_code == 201, response.text
    return response.json()["goal"]


def goal(hub, conv):  # noqa: F811
    return hub.get(f"/v1/conversations/{conv}/goal").json()


def idle(hub, conv):  # noqa: F811
    return conv not in hub.get("/v1/conversations").json()["busy"]


def settled(hub, conv, *statuses):  # noqa: F811
    """The goal came to one of `statuses`, with no check and no turn going on."""
    return wait(lambda: (g := goal(hub, conv))["goal"]["status"] in statuses and not g["checking"]
                and idle(hub, conv) and g, timeout=90)  # fmt: skip


def started_up(hub):  # noqa: F811
    """The hub's own start is over: after its first catalog sync it gives every active goal a turn, as one the last
    hub left at work (`Goals.start`) - a goal set before that moment, caught between its turns, would get one too."""
    wait(hub.app.state.initial_sync.done, timeout=60)
    assert hub.portal.call(hub.app.state.goals.start) == []  # asked after the hub's own: that one has read its list


def seen(checks, stored):
    """What a failed assertion on a goal's checks says: each check's turn, time, fingerprint and what failed, and who
    answered - GitHub's Mac once checked one turn more than the test had, and the routes alone did not say why
    (M1.7)."""
    lines = [f"turn {c['turn']} {c['route']} at {c['created_at']} fingerprint {c['fingerprint']} "
             f"failing {c['failing']}: "
             + repr([(r.get("why"), (r.get("tail") or "")[-300:]) for r in c["results"] if r.get("kind") == "command"])
             + f" missing {c['missing']}" for c in checks]  # fmt: skip
    answered = [(m["role"], m.get("model_id"), str(m["content"])[:160]) for m in stored]
    return "\n".join([*lines, *map(repr, answered)])


def hub_note(messages):
    """The goal's last word to the worker in these messages."""
    return next(m["content"] for m in reversed(messages)
                if m["role"] == "user" and m["content"].startswith("[AFO hub] <goal_loop"))  # fmt: skip


def test_a_goal_works_turn_after_turn_until_its_check_passes(hub, repo):  # noqa: F811
    worker = use(hub, Gated("agent", ["Смотрю, с чего начать.", WRITE, "Записал done.txt."]))
    pid, conv = chat_with_project(hub, repo, worker)
    started = set_goal(hub, conv, constraints=["Не трогать README.md"])
    assert started["status"] == "active" and started["max_turns"] == 25 and started["max_minutes"] == 60
    assert started["criteria"][0]["project_id"] == pid and started["criteria"][0]["expected_exit_code"] == 0
    found = settled(hub, conv, "achieved")
    reached = found["goal"]
    assert reached["turns_used"] == 2 and reached["ended_at"] and reached["tokens_used"] == 21  # 3 calls x 7
    assert (repo / "done.txt").read_text(encoding="utf-8") == "ok\n"
    first, second = found["checks"]
    assert (first["route"], first["verdict"], first["turn"]) == ("continue", "INCOMPLETE", 1)
    assert first["results"][0]["exit_code"] == 1 and "ended with exit code 1 (expected 0)" in first["missing"][0]
    assert (second["route"], second["verdict"], second["results"][0]["met"]) == ("achieved", "ACHIEVED", True)
    assert reached["criteria"][0]["verified"] is True and reached["detail"].startswith("цель достигнута")
    start = hub_note(worker.prompts[0])
    assert start.startswith('[AFO hub] <goal_loop type="start">') and "GOAL: Создать done.txt" in start
    assert f"1. `{DONE}` in «proj» ends with exit code 0" in start and "- Не трогать README.md" in start
    going = hub_note(worker.prompts[1])
    assert 'type="continuation"' in going and "CHECK OF YOUR LAST TURN: not met." in going
    assert "ended with exit code 1 (expected 0)" in going and "Turn 2 of 25" in going
    stored = hub.get(f"/v1/conversations/{conv}").json()["messages"]
    assert sum(1 for m in stored if m["role"] == "user" and m["content"][0].get("hub")) == 2  # the notes are kept
    checks = [t for t in hub.get("/v1/terminals", params={"project_id": pid}).json()["terminals"]
              if t["created_by"] == "goal"]  # fmt: skip
    assert len(checks) == 2 and checks[0]["title"].startswith("Цель: " + DONE[:12])


def test_the_last_turn_comes_at_the_soft_limit_and_then_the_goal_is_parked(hub, repo):  # noqa: F811
    worker = use(hub, Gated("agent", ["Пробую.", "Сдаю дела: done.txt не создан.", "Снова пробую.", WRITE, "Готово."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    set_goal(hub, conv, limits={"max_turns": 2, "soft_ratio": 0.5})
    parked = settled(hub, conv, "budget")
    assert [c["route"] for c in parked["checks"]] == ["last_turn", "budget"]
    assert parked["goal"]["detail"] == "предел: ходов 2 из 2" and parked["goal"]["last_turn"] == 1
    last = hub_note(worker.prompts[1])
    assert 'type="budget_limit"' in last and "LAST turn" in last and "handover report" in last
    refused = hub.post(f"/v1/conversations/{conv}/goal/resume", json={})
    assert refused.status_code == 409 and "raise them" in refused.json()["detail"]
    resumed = hub.post(f"/v1/conversations/{conv}/goal/resume", json={"limits": {"max_turns": 6}})
    assert resumed.status_code == 202 and resumed.json()["goal"]["max_turns"] == 6
    done = settled(hub, conv, "achieved")
    assert [c["route"] for c in done["checks"]] == ["last_turn", "budget", "last_turn", "achieved"]
    assert done["goal"]["turns_used"] == 4 and "The user resumed the goal (app)." in hub_note(worker.prompts[2])


def tool_outputs(hub, conv):  # noqa: F811
    messages = hub.get(f"/v1/conversations/{conv}").json()["messages"]
    return [b["output"] for m in messages if m["role"] == "tool" for b in m["content"]]


def test_the_same_failure_twice_sends_an_investigator_and_a_third_time_the_human(hub, repo):  # noqa: F811
    """11.4 (the user's plan 6, idea 3): the same failure after two turns - the next turn investigates (writing and
    commands refused, the hub asks for the root cause); after it, the same failure a third time stops the goal."""
    worker = use(hub, Gated("agent", ["Пробую.", "Ещё раз пробую.", WRITE, "Гипотеза: done.txt никто не создаёт.",
                                      "Снова пробую."]))  # fmt: skip
    _pid, conv = chat_with_project(hub, repo, worker)
    set_goal(hub, conv)
    blocked = settled(hub, conv, "blocked")
    routes = [(c["route"], c["verdict"]) for c in blocked["checks"]]
    assert routes == [("continue", "INCOMPLETE"), ("investigate", "INCOMPLETE"), ("investigated", None),
                      ("blocked", "INCOMPLETE")]  # fmt: skip
    first, second, _, last = blocked["checks"]
    assert first["fingerprint"] and first["fingerprint"] == second["fingerprint"] == last["fingerprint"]
    assert "одна и та же ошибка два хода подряд" in second["detail"]
    assert blocked["goal"]["detail"].startswith("одна и та же ошибка 3 хода подряд")
    assert not (repo / "done.txt").exists()  # the investigator could not write
    looked = hub_note(worker.prompts[2])
    assert 'type="investigation"' in looked and "writing and commands are refused" in looked
    assert any("investigation turn" in out for out in tool_outputs(hub, conv))
    after = hub_note(worker.prompts[4])
    assert 'type="continuation"' in after and "INVESTIGATION DONE" in after and blocked["goal"]["investigating"] == 0


def test_the_constraints_the_hub_can_check_are_refused_at_the_call(hub, repo):  # noqa: F811
    """11.4: «не трогать: …», «только: …», «не запускать: …» - the hub refuses such a write or command itself (in
    «Доверенном» too: before anything is asked); other constraints are the judge's."""
    breaking = [("write_file", {"project": "proj", "path": "README.md", "content": "# Чужое\n"}),
                ("run_command", {"project": "proj", "command": "git push origin main"})]  # fmt: skip
    worker = use(hub, Gated("agent", [breaking, WRITE, "Создал done.txt, README не тронул."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    set_goal(hub, conv, constraints=["не трогать: README.md", "не запускать: git push", "Пиши понятно"])
    settled(hub, conv, "achieved")
    said = tool_outputs(hub, conv)
    assert "the goal's constraint «не трогать: README.md»" in said[0] and "git push" in said[1]
    assert (repo / "README.md").read_text(encoding="utf-8") == "# Проект\n"
    start = hub_note(worker.prompts[0])
    assert "- не трогать: README.md (the hub refuses it)" in start and "- Пиши понятно\n" in start
    assert hub.get("/v1/approvals").json()["approvals"] == []  # the push was refused before it was asked


def test_three_tries_at_a_constraint_in_a_turn_stop_the_goal(hub, repo):  # noqa: F811
    tries = [("write_file", {"project": "proj", "path": f"migrations/{n}.sql", "content": "x\n"}) for n in range(3)]
    worker = use(hub, Gated("agent", [tries, "Не вышло."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    set_goal(hub, conv, constraints=["не трогать: migrations/"])
    blocked = settled(hub, conv, "blocked")
    assert blocked["goal"]["detail"].startswith("3 попытки нарушить ограничения за ход")
    assert not (repo / "migrations").exists()


def test_another_spelling_of_the_path_does_not_get_round_dont_touch(hub, repo):  # noqa: F811
    """ВО12: «не трогать: migrations/» was matched with the path as the model wrote it, while the write resolved it:
    `src/../migrations/0.sql` and the file's full path were written. The guard reads the path as the write does now -
    and a name as Windows opens it (another case, a backslash, a dot at its end): each of the three is refused, and
    they count as the turn's three tries."""
    started_up(hub)
    spelled = ["src/../migrations/0.sql", str(repo / "migrations" / "1.sql"), "SRC\\..\\Migrations.\\2.sql"]
    tries = [("write_file", {"project": "proj", "path": path, "content": "x\n"}) for path in spelled]
    worker = use(hub, Gated("agent", [tries, "Не вышло."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    set_goal(hub, conv, constraints=["не трогать: migrations/"])
    blocked = settled(hub, conv, "blocked")
    assert not (repo / "migrations").exists(), tool_outputs(hub, conv)[:3]
    assert [out for out in tool_outputs(hub, conv)[:3]] == [
        f"not done: the goal's constraint «не трогать: migrations/» forbids writing migrations/{n}.sql"
        for n in range(3)]  # fmt: skip
    assert blocked["goal"]["detail"].startswith("3 попытки нарушить ограничения за ход: не трогать: migrations/")
    assert len(worker.prompts) == 2  # the one turn: its three tries stopped the goal


def test_a_file_written_again_and_again_in_one_turn_is_one_turn(hub, repo):  # noqa: F811
    """The third signal counts turns, not writes (21.1): a turn that writes a file five times - writing, looking,
    writing again is how work goes - changed it once."""
    read = [("read_file", {"project": "proj", "path": "notes.txt"})]
    again = [("write_file", {"project": "proj", "path": "notes.txt", "content": f"версия {n}\n"}) for n in range(5)]
    worker = use(hub, Gated("agent", [read, again, "Переписал заметки.", WRITE, "Готово."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    set_goal(hub, conv, criteria=[{"command": shell("Get-Content notes.txt; ", "cat notes.txt; ") + DONE}])
    done = settled(hub, conv, "achieved", "blocked")
    assert [c["route"] for c in done["checks"]] == ["continue", "achieved"]
    assert {"kind": "turn", "files": ["notes.txt"]} in done["checks"][0]["results"]


def test_a_goal_in_stages_keeps_one_line_for_a_stage_done(hub, repo):  # noqa: F811
    """11.5 (the user's plan 5, level 2): the contract's stages in order; the worker ends a turn with «STAGE DONE:
    …»; the hub accepts it when its own check finds nothing broken - and from then on the stage's turns go to the
    model as one line, the contract staying where it was (the start of the goal). The conversation keeps it all."""
    first = [("write_file", {"project": "proj", "path": "a.txt", "content": "a\n"})]
    worker = use(hub, Gated("agent", [first, "Сделал a.txt.\nSTAGE DONE: создан a.txt", WRITE,
                                      "STAGE DONE: создан done.txt"]))  # fmt: skip
    _pid, conv = chat_with_project(hub, repo, worker)
    started = set_goal(hub, conv, milestones=["Создать a.txt", "Создать done.txt"])
    assert [(m["n"], m["title"], m["status"]) for m in started["milestones"]] == [
        (1, "Создать a.txt", "pending"), (2, "Создать done.txt", "pending")]  # fmt: skip
    done = settled(hub, conv, "achieved")
    one, _two = done["goal"]["milestones"]
    assert (one["status"], one["summary"], one["turn"]) == ("done", "создан a.txt", 1)
    assert done["checks"][0]["results"][-1] == {"kind": "stage", "n": 1, "accepted": True, "why": ""}
    start = hub_note(worker.prompts[0])
    assert "STAGES (in order):\n1. Создать a.txt  <- now\n2. Создать done.txt" in start and "STAGE DONE:" in start
    sent = worker.prompts[2]  # the second turn's first request
    going = hub_note(sent)
    assert "STAGE 1 ACCEPTED" in going and "2. Создать done.txt  <- now" in going
    assert not any(m.get("tool_calls") for m in sent) and not any(m["role"] == "tool" for m in sent)
    summary = [m["content"] for m in sent if m["role"] == "assistant"]
    assert summary == ["[STAGE 1 DONE - turn 1] Создать a.txt: создан a.txt"]
    assert any(m["role"] == "user" and 'type="start"' in str(m["content"]) for m in sent)  # the contract stays
    stored = hub.get(f"/v1/conversations/{conv}").json()["messages"]
    assert sum(1 for m in stored if m["role"] == "tool") == 2  # the conversation itself keeps every call (D14)
    names = goal_refs(repo, done["goal"]["id"])  # in a second's time their commits may tie: the names are enough
    assert sorted(names) == ["stage-1", "stage-2", "start"]  # 11.6: the start and each stage done are checkpoints


def test_the_strong_models_plan_stays_in_the_first_stages_line():
    """19.5: with a strong model (11.7) the goal's first turn is its plan for the lighter model - folding the first
    stage keeps what that turn said in the stage's line; without one the line is as before."""

    def row(seq, role, text, note=False):
        return MessageRow(seq, seq, role, None, [{"type": "text", "text": text, **({"hub": True} if note else {})}], "")

    history = [row(1, "user", "<goal_loop type=start>", note=True), row(2, "assistant", "ПЛАН: сначала a, потом b."),
               row(3, "user", "<goal_loop type=continuation>", note=True), row(4, "assistant", "STAGE DONE: a"),
               row(5, "user", "<goal_loop type=continuation>", note=True)]  # fmt: skip
    done = [{"n": 1, "title": "Сделать a", "summary": "a", "turn": 2, "closed_seq": 4}]
    folded = goals.compacted(history, done, 1, keep_plan=True)
    assert [r.seq for r in folded] == [1, 2, 5]  # the contract, the stage's line, the next note
    assert folded[1].content[0]["text"] == ("[STAGE 1 DONE - turns 1-2] Сделать a: a\nWHAT THE GOAL'S FIRST TURN "
                                            "SAID (the plan, kept):\nПЛАН: сначала a, потом b.")  # fmt: skip
    plain = goals.compacted(history, done, 1)
    assert plain[1].content[0]["text"] == "[STAGE 1 DONE - turns 1-2] Сделать a: a"


class Windowed(Scripted):
    """Scripted, with a context window of its own - and an answer that runs out of room in a tool call (CUT: its
    call as llama.cpp ends it, finish_reason «length»)."""

    def __init__(self, name, script, window):
        super().__init__(name, script)
        self.models = [Model(f"{name}/m", name, "m", name.title(), "local", {"context": window}, {})]

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
        if self.script and self.script[0] == CUT:
            self.script.pop(0)
            self.prompts.append(messages)
            yield StreamEvent("content", "Пишу файл целиком:")
            cut = [{"id": "cut", "name": "write_file", "input": {"project": "proj"}}]
            used = {"input_tokens": 5, "output_tokens": 2}
            yield StreamEvent("end", usage=used, stop_reason="length", tool_calls=cut)
            return
        async for event in super().stream_chat(model_ref, messages, effort, cancel, tools):
            yield event


CUT = "cut"  # a step of Windowed's script: the answer is cut off in its call


def test_an_answer_cut_off_in_its_tool_call_is_told_so_and_goes_on(hub, repo):  # noqa: F811
    """«Стабилизация» 2026-11-27 («режим цель не выполняет коды»): an answer that ran out of the model's room in a
    tool call ended the turn as done - the call dropped without a word, the check «not met», the next turn longer
    still. Now the model hears the call did not run and does it again in smaller pieces, in the same turn."""
    worker = use(hub, Windowed("agent", [CUT, WRITE, "Записал done.txt."], 16384))
    _pid, conv = chat_with_project(hub, repo, worker)
    set_goal(hub, conv)
    done = settled(hub, conv, "achieved", "blocked")
    assert done["goal"]["status"] == "achieved" and done["goal"]["turns_used"] == 1  # the same turn, not the next
    told = [m["content"] for m in worker.prompts[1] if m["role"] == "user"][-1]
    assert told == chat.CUT_CALL
    stored = hub.get(f"/v1/conversations/{conv}").json()["messages"]
    cut = next(m for m in stored if m["role"] == "assistant")
    assert [(b["type"], b.get("text")) for b in cut["content"]] == [("text", "Пишу файл целиком:")]  # no call kept
    assert len(tool_outputs(hub, conv)) == 1  # only the call that came whole ran


def test_the_window_hears_each_turn_begin_and_end_and_the_check_ends_with_its_word(hub, repo, monkeypatch):  # noqa: F811
    """«Стабилизация» 2026-11-27, «окно "Цели" не обновляется в реальном времени»: the hub said nothing when a turn
    began, nor what it had used when the goal was paused meanwhile; and the window read «проверка» while the next
    turn ran - the check's word came under the lock that starts that turn, and `checking` was the lock. Now each turn
    is told as it begins (its number) and as it is counted; `checking` is the check itself."""
    told = []
    real, goals_ = hub.app.state.bus.publish, hub.app.state.goals

    async def record(kind, payload, *args, **kwargs):
        if kind.startswith("goal."):
            told.append((kind, payload.get("turn")))
            if kind == "goal.check":  # what the window reads when it hears it
                told.append(("checking", (await goals_.get(payload["conversation_id"]))["checking"]))
        return await real(kind, payload, *args, **kwargs)

    monkeypatch.setattr(hub.app.state.bus, "publish", record)
    worker = use(hub, Gated("agent", ["Смотрю, с чего начать.", WRITE, "Записал done.txt."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    set_goal(hub, conv)
    settled(hub, conv, "achieved")
    shown = [(k, t) for k, t in told if k in ("goal.turn", "goal.counted", "goal.checking", "goal.check", "checking")]
    assert shown == [("goal.turn", 1), ("goal.counted", None), ("goal.checking", None), ("goal.check", None),
                     ("checking", False), ("goal.turn", 2), ("goal.counted", None), ("goal.checking", None),
                     ("goal.check", None), ("checking", False)]  # fmt: skip
    assert not goal(hub, conv)["checking"]


def test_a_goals_old_turns_fold_before_its_window_fills(hub, repo):  # noqa: F811
    """«Стабилизация» 2026-11-27, the user's word: «сделать compact перед заполнением чата … уже выполненых частей
    типа 2 шага назад очистить их кеш и контекст». A goal whose request would take FOLD_AT of the model's room goes
    on with its turns but the last two as one line each, written by the hub: the calls with what they named and how
    they ended, the last words, the check the turn began with; the contract stays, the conversation keeps it all."""
    body = "x" * 10500  # about 3500 tokens a turn: two turns and the rest are past 60 % of a 16K window's room
    script = []
    for k in range(1, 6):
        writes = [("write_file", {"project": "proj", "path": f"part{k}.txt", "content": body})]
        script += [writes + (WRITE if k == 5 else []), f"Записал part{k}.txt."]
    worker = use(hub, Windowed("agent", script, 16384))
    _pid, conv = chat_with_project(hub, repo, worker)
    listed = shell("(Get-ChildItem part*.txt).Name -join ','; ", "ls part*.txt | paste -sd, -; ")
    set_goal(hub, conv, criteria=[{"command": listed + DONE}])
    done = settled(hub, conv, "achieved", "blocked")
    assert done["goal"]["status"] == "achieved" and done["goal"]["turns_used"] == 5
    last = next(p for p in worker.prompts if "Turn 5 of 25" in hub_note(p))  # the fifth turn's first request
    sent = [c["input"]["path"] for m in last for c in m.get("tool_calls") or []]
    assert sent == ["part4.txt"]  # the turn before stays whole, the three before it are lines
    lines = [m["content"] for m in last if m["role"] == "assistant" and "FOLDED BY THE HUB" in (m["content"] or "")]
    assert len(lines) == 1, [m["content"][:80] for m in last if m["role"] == "assistant"]
    folded = lines[0]
    assert "TURN 1: write_file part1.txt. It said last: «Записал part1.txt.»" in folded
    assert "TURN 3: write_file part3.txt" in folded and "TURN 4" not in folded and body not in folded
    assert "It began after the check: not met. (criterion 1:" in folded  # turns 2 and 3 began after one
    assert any(m["role"] == "user" and 'type="start"' in str(m["content"]) for m in last)  # the contract stays
    assert fit.estimate(last) < fit.room(16384) * goals.FOLD_AT
    stored = hub.get(f"/v1/conversations/{conv}").json()["messages"]
    paths = [b["input"]["path"] for m in stored for b in m["content"] if b.get("type") == "tool_call"]
    assert paths == ["part1.txt", "part2.txt", "part3.txt", "part4.txt", "part5.txt", "done.txt"]  # D14


def test_a_long_turn_folds_the_text_its_old_calls_wrote(hub, repo):  # noqa: F811
    """«Стабилизация», portion 5, a live goal on Qwen3-VL 8B with a 16K window (2026-11-28): six files of 3 KB written
    in one turn - each fold was followed by 72, 87, 93 % of the room, because the old results were notes but the calls
    still carried the whole text they wrote. Now a call whose result is folded keeps its short arguments (the path)
    and a note for the long ones; the last calls stay whole, and the stored conversation keeps it all (D14)."""
    body = "y" * 3000
    script = [[("write_file", {"project": "proj", "path": f"data{k}.py", "content": body})] for k in range(1, 9)]
    worker = use(hub, Windowed("agent", [*script, WRITE, "Готово."], 16384))
    _pid, conv = chat_with_project(hub, repo, worker)
    set_goal(hub, conv, criteria=[{"command": DONE}])
    done = settled(hub, conv, "achieved", "blocked")
    assert done["goal"]["status"] == "achieved" and done["goal"]["turns_used"] == 1
    last = worker.prompts[-1]  # the turn's last request
    calls = [c["input"] for m in last for c in m.get("tool_calls") or []]
    assert [c["path"] for c in calls] == [f"data{k}.py" for k in range(1, 9)] + ["done.txt"]
    whole = [c["path"] for c in calls if c["content"] in (body, "ok\n")]
    assert "done.txt" in whole and "data1.py" not in whole and "data2.py" not in whole, whole  # folds only move on
    assert all(c["content"] == goals.CALL_FOLDED.format(chars=3000) for c in calls if c["path"] not in whole)
    assert fit.estimate(last) < fit.room(16384) * goals.FOLD_AT
    stored = hub.get(f"/v1/conversations/{conv}").json()["messages"]
    written = [b["input"]["content"] for m in stored for b in m["content"] if b.get("type") == "tool_call"]
    assert written == [body] * 8 + ["ok\n"]


def test_folding_keeps_the_layers_no_later_one_replaced_and_notes_old_results_in_a_long_turn():
    """`folded`: of the context messages in the folded turns only the layers no later message replaced stay, as one
    system message; what the user added and a command's exit code are in the turn's line; a turn too long by itself
    keeps its last KEEP_RESULTS results whole, the ones before as a note (`fold_point`)."""

    def note(seq, text):
        return MessageRow(seq, seq, "user", None, [{"type": "text", "text": f"[AFO hub] {text}", "hub": True}], "")

    def layers(seq, *keys):
        return MessageRow(seq, seq, "system", None, [{"type": "context", "key": k, "text": f"{k}@{seq}"}
                                                     for k in keys], "")  # fmt: skip

    def call(seq, cid, name, args, text=""):
        blocks = [{"type": "text", "text": text}] if text else []
        return MessageRow(seq, seq, "assistant", "agent/m", [*blocks, {"type": "tool_call", "id": cid, "name": name,
                                                                        "input": args}], "")  # fmt: skip

    def result(seq, cid, name, output):
        return MessageRow(seq, seq, "tool", None, [{"type": "tool_result", "id": cid, "name": name, "output": output}],
                          "")  # fmt: skip

    history = [note(1, '<goal_loop type="start">'), layers(2, "header", "map", "live:p"),
               call(3, "a", "run_command", {"command": "pytest -q"}), result(4, "a", "run_command", "exit code 1; x"),
               MessageRow(5, 5, "assistant", "agent/m", [{"type": "text", "text": "Тесты падают."}], ""),
               note(6, '<goal_loop type="continuation">\nCHECK OF YOUR LAST TURN: not met.\n- criterion 1: `x`\n'
                       "THE USER ADDED WHILE YOU WORKED - it comes first in this step:\nбез numpy\nTurn 2 of 9 ·"),
               layers(7, "header", "live:p"), call(8, "b", "edit_file", {"path": "a.py"}),
               result(9, "b", "edit_file", "ok"), note(10, '<goal_loop type="continuation">'),
               layers(11, "header", "live:p"), *[r for k in range(5) for r in (
                   call(12 + 2 * k, f"r{k}", "read_file", {"path": f"f{k}.py"}),
                   result(13 + 2 * k, f"r{k}", "read_file", "y" * 900))]]  # fmt: skip
    assert goals.fold_point(history, 1, 0) == 6  # three turns: the two last stay
    once = goals.folded(history, 1, 6, goals.turn_numbers(history, 1))
    assert [r.seq for r in once][:3] == [1, 2, 3] and once[1].content == [history[1].content[1]]  # «map» stays alone
    assert once[2].content[0]["text"].endswith("TURN 1: run_command pytest -q -> exit 1. It said last: «Тесты "
                                               "падают.»")  # fmt: skip
    assert [r.seq for r in once][3:] == [r.seq for r in history[5:]]  # the turn before the last stays whole
    assert goals.fold_point(history, 1, 6) == 17  # the last turn alone: its last three results stay
    twice = goals.folded(history, 1, 17, goals.turn_numbers(history, 1))
    line = twice[2].content[0]["text"]
    assert ("TURN 2: edit_file a.py\n  It began after the check: not met. (criterion 1: `x`)\n  The user added before "
            "it: без numpy") in line  # fmt: skip
    outputs = [r.content[0]["output"] for r in twice if r.role == "tool"]
    assert [o[:9] for o in outputs] == ["[read_fil", "[read_fil", "y" * 9, "y" * 9, "y" * 9]
    assert history[12].content[0]["output"] == "y" * 900  # the rows themselves stay as they were


def goal_refs(repo, goal_id):
    found = subprocess.run(["git", "-C", str(repo), "for-each-ref", "--sort=committerdate", "--format=%(refname)",
                            f"refs/localchat/goals/{goal_id}"], capture_output=True, text=True).stdout  # fmt: skip
    return [line.rsplit("/", 1)[1] for line in found.splitlines()]


DEAD_END = ["Пробую.", "Ещё раз.", "Гипотеза: done.txt никто не создаёт.", "Снова пробую."]  # the guard: the human


def test_a_file_a_command_changes_turn_after_turn_is_thrashing_too(hub, repo):  # noqa: F811
    """21.1: the third signal reads what each turn changed from the project's tree at its start and its end - so a
    file written by a command (or by Claude Code) counts as the hub's own writes do. Here each turn rewrites x.txt by
    a command, and the check fails each time a little differently: no same failure, no pendulum - and no fewer
    failures; after THRASH_TURNS turns the next one investigates."""
    turns = [
        [("run_command", {"project": "proj", "command": shell(f"Set-Content x.txt {n}", f"echo {n} > x.txt")})]
        for n in (1, 2, 3)
    ]
    script = [step for t in turns for step in (t, "Записал.")]
    worker = use(hub, Gated("agent", [*script, "Причина: x.txt не тот файл.", WRITE, "Готово."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    shown = shell("if (Test-Path done.txt) { exit 0 } else { Get-Content x.txt; exit 1 }",
                  "test -f done.txt || { cat x.txt; exit 1; }")  # fmt: skip
    set_goal(hub, conv, criteria=[{"command": shown}])
    done = settled(hub, conv, "achieved", "blocked")
    routes = [c["route"] for c in done["checks"]]
    assert routes == ["continue", "continue", "investigate", "investigated", "achieved"], routes
    assert "x.txt" in done["checks"][2]["detail"]
    assert [r for r in done["checks"][0]["results"] if r["kind"] == "turn"] == [{"kind": "turn", "files": ["x.txt"]}]


def test_a_dead_end_in_the_sandbox_goes_back_to_the_last_checkpoint(hub, repo):  # noqa: F811
    """11.6 (the user's plan, idea 2): where the loop guard would stop the goal, a sandbox goes back to the last
    checkpoint at once - the files as they were - and the worker hears to take another way."""
    junk = [("write_file", {"project": "proj", "path": "junk.txt", "content": "мусор\n"})]
    worker = use(hub, Gated("agent", [junk, *DEAD_END, WRITE, "Готово."]))
    pid, conv = chat_with_project(hub, repo, worker, mode="sandbox")
    set_goal(hub, conv)
    done = settled(hub, conv, "achieved")
    assert [c["route"] for c in done["checks"]] == ["continue", "investigate", "investigated", "rolled_back",
                                                    "achieved"]  # fmt: skip
    assert "«начало цели»" in done["checks"][3]["detail"] and "junk.txt" in done["checks"][3]["detail"]
    copy = hub.app.state.chat.sandboxes / conv / pid
    assert not (copy / "junk.txt").exists() and (copy / "done.txt").exists()
    back = hub_note(worker.prompts[5])
    assert "ROLLED BACK" in back and "the goal's start" in back and "another way" in back
    assert hub.get("/v1/approvals").json()["approvals"] == []  # the sandbox's own files: nothing asked


def test_a_dead_end_in_the_project_asks_before_going_back(hub, repo):  # noqa: F811
    """In the project itself the files are the user's: the goal waits, and a card asks to go back to the checkpoint
    - destructive, asked each time; allowed, the files go back and the goal goes on."""
    junk = [("write_file", {"project": "proj", "path": "junk.txt", "content": "мусор\n"})]
    worker = use(hub, Gated("agent", [junk, *DEAD_END, WRITE, "Готово."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    set_goal(hub, conv)
    blocked = settled(hub, conv, "blocked")
    assert "откатить файлы к точке «начало цели»" in blocked["goal"]["detail"]
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]
    assert asked["tool"] == "goal_rollback" and asked["destructive"] and asked["kind"] == "write"
    assert "junk.txt" in asked["preview"]["text"] and asked["preview"]["note"] == "начало цели"
    assert (repo / "junk.txt").exists()  # nothing goes back before the answer
    hub.post(f"/v1/approvals/{asked['id']}", json={"allow": True})
    done = settled(hub, conv, "achieved")
    assert [c["route"] for c in done["checks"]][-2:] == ["rolled_back", "achieved"]
    assert not (repo / "junk.txt").exists() and (repo / "done.txt").exists()
    assert "ROLLED BACK" in hub_note(worker.prompts[5])


def test_a_sandbox_goal_without_its_copy_waits_and_never_goes_back_in_the_project_itself(hub, repo):  # noqa: F811
    """ВО6: a «Песочница» chat whose copy could not be made (here: the person has the copy's branch open in a
    worktree of their own - git gives a branch to one worktree) gets the project itself from the chat. The goal took
    that for its own copy: its checkpoint was the project's, and the dead end the refused writes lead to put the
    person's files back with no card. Now no turn starts there: the goal waits for the person with why, and goes on
    in the copy once it can be made."""
    worker = use(hub, Gated("agent", [WRITE, "Готово."]))
    worker.gate.clear()
    started_up(hub)
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    copy, elsewhere = hub.app.state.chat.sandboxes / conv / pid, repo.parent / "elsewhere"
    branch = sandbox.branch_name(conv)
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "-b", branch, str(elsewhere), "HEAD"], check=True)
    assert hub.put(f"/v1/conversations/{conv}/projects", json={"project_ids": [pid]}).status_code == 200
    assert hub.put(f"/v1/conversations/{conv}/context", json={"mode": "sandbox"}).status_code == 200
    goal_id = set_goal(hub, conv)["id"]
    (repo / "mine.txt").write_text("работа человека\n", encoding="utf-8")  # the person works in the project meanwhile
    (repo / "README.md").write_text("# Проект\n\nправка человека\n", encoding="utf-8", newline="\n")
    worker.gate.set()
    blocked = settled(hub, conv, "blocked")
    assert (repo / "mine.txt").exists(), [c["detail"] for c in blocked["checks"]]
    assert (repo / "README.md").read_text(encoding="utf-8") == "# Проект\n\nправка человека\n"
    assert blocked["goal"]["detail"].startswith("копия «Песочницы» не создана: «proj» — ")
    assert branch in blocked["goal"]["detail"]  # git's own words: where the branch is taken
    assert blocked["checks"] == [] and worker.prompts == [] and blocked["goal"]["turns_used"] == 0  # no turn began
    assert hub.get("/v1/approvals").json()["approvals"] == [] and goal_refs(repo, goal_id) == []
    kept = hub.app.state.db.call(lambda c: c.execute("SELECT count(*) FROM goal_baselines").fetchone()[0])
    assert kept == 0  # the project itself is not where the goal begins
    again = hub.post(f"/v1/conversations/{conv}/goal/resume").json()["goal"]
    assert again["status"] == "blocked" and again["detail"].startswith("копия «Песочницы» не создана")  # still none
    subprocess.run(["git", "-C", str(repo), "worktree", "remove", "--force", str(elsewhere)], check=True)
    # the branch is free: the copy is made, and the goal begins there
    assert hub.post(f"/v1/conversations/{conv}/goal/resume").status_code == 202
    done = settled(hub, conv, "achieved")
    assert (copy / "done.txt").exists() and not (repo / "done.txt").exists() and (repo / "mine.txt").exists()
    assert goal_refs(repo, goal_id) == ["start"] and done["goal"]["turns_used"] == 1
    changed = next(r for r in done["checks"][-1]["results"] if r["kind"] == "changes")["projects"][0]
    assert [f["path"] for f in changed["files"]] == ["done.txt"]  # from the copy's start, not the project's files


@contextlib.contextmanager
def not_removable(path):
    """`path` cannot be removed meanwhile: open, as another program would hold it - Windows lets nobody remove a file
    open so; a Mac does, so there its folder is closed for writing (M1.7)."""
    if os.name == "nt":
        with open(path, "rb"):
            yield
        return
    path.parent.chmod(0o555)
    try:
        yield
    finally:
        path.parent.chmod(0o755)


def test_a_way_back_that_did_not_get_through_is_said_so_and_the_checkpoint_stays(hub, repo):  # noqa: F811
    """ВО10: another program holds a file the way back is to remove. The goal called the way back done - «файлы
    возвращены» with no file named, the worker told so - and the checkpoint was spent. Now the check says the way
    back did not get through and which file is held, the goal waits for the person, and once the file is let go the
    same checkpoint is gone back to."""
    junk = [("write_file", {"project": "proj", "path": "junk.txt", "content": "мусор\n"})]
    worker = use(hub, Gated("agent", [junk, *DEAD_END, *DEAD_END, WRITE, "Готово."]))
    started_up(hub)
    pid, conv = chat_with_project(hub, repo, worker, mode="sandbox")
    set_goal(hub, conv)
    held = hub.app.state.chat.sandboxes / conv / pid / "junk.txt"
    wait(held.exists, timeout=60)
    with not_removable(held):
        stopped = settled(hub, conv, "blocked")
        routes = [c["route"] for c in stopped["checks"]]
        assert "rolled_back" not in routes, [c["detail"] for c in stopped["checks"]]
        assert routes == ["continue", "investigate", "investigated", "blocked"]
        assert stopped["goal"]["detail"] == (
            "одна и та же ошибка 3 хода подряд; откат к точке «начало цели» не получился: proj: junk.txt (занят "
            "другой программой или закрыт от записи)")  # fmt: skip
        assert held.exists() and not any("ROLLED BACK" in hub_note(p) for p in worker.prompts)
        spent = hub.app.state.db.call(lambda c: [tuple(r) for r in c.execute(
            "SELECT name, rolled_back FROM goal_checkpoints")])  # fmt: skip
        assert spent == [("start", 0)]  # still there to go back to
    assert hub.post(f"/v1/conversations/{conv}/goal/resume").status_code == 202  # the file is let go
    done = settled(hub, conv, "achieved")
    assert [c["route"] for c in done["checks"]][4:] == ["continue", "investigate", "investigated", "rolled_back",
                                                        "achieved"]  # fmt: skip
    assert done["checks"][-2]["detail"] == "файлы возвращены к точке «начало цели»: proj: junk.txt — удалить"
    assert not held.exists() and (held.parent / "done.txt").exists()


def test_going_back_never_passes_a_stage_that_was_accepted(hub, repo):  # noqa: F811
    """ВО8: a checkpoint was gone back to once, so a second dead end in stage 2 went to the one before - the goal's
    start - and took stage 1's files away, while the stage stayed «done» and its turns folded to a line. The last
    accepted stage's checkpoint is the floor now: it is gone back to again, and nothing older is."""

    def write(name):
        return [("write_file", {"project": "proj", "path": name, "content": "x\n"})]

    script = [write("a.txt"), "STAGE DONE: а готово, файл a.txt", write("junk1.txt"), *DEAD_END, write("junk2.txt"),
              *DEAD_END, WRITE, "Готово."]  # fmt: skip
    worker = use(hub, Gated("agent", script))
    started_up(hub)
    pid, conv = chat_with_project(hub, repo, worker, mode="sandbox")
    set_goal(hub, conv, milestones=["Сделать a.txt", "Сделать done.txt"])
    done = settled(hub, conv, "achieved", "blocked")
    copy = hub.app.state.chat.sandboxes / conv / pid
    back = [c["detail"] for c in done["checks"] if c["route"] == "rolled_back"]
    assert (copy / "a.txt").exists(), back  # the accepted stage's work
    assert [c["route"] for c in done["checks"]] == [
        "continue", "continue", "investigate", "investigated", "rolled_back",
        "continue", "investigate", "investigated", "rolled_back", "achieved"]  # fmt: skip
    assert back == ["файлы возвращены к точке «этап 1»: proj: junk1.txt — удалить",
                    "файлы возвращены к точке «этап 1»: proj: junk2.txt — удалить"]  # fmt: skip
    assert [(m["n"], m["status"]) for m in done["goal"]["milestones"]] == [(1, "done"), (2, "pending")]
    assert not (copy / "junk1.txt").exists() and not (copy / "junk2.txt").exists()
    told = [n for n in dict.fromkeys(hub_note(p) for p in worker.prompts) if "ROLLED BACK" in n]
    assert len(told) == 2 and all("as they were at stage 1 done" in n and "1. Сделать a.txt  (done:" in n for n in told)


def test_a_stage_said_done_with_a_broken_file_is_not_accepted(hub, repo):  # noqa: F811
    broken = [("read_file", {"project": "proj", "path": "src/app.py"}),
              ("write_file", {"project": "proj", "path": "src/app.py", "content": "def f(:\n    pass\n"})]  # fmt: skip
    fixed = [("write_file", {"project": "proj", "path": "src/app.py", "content": "def f():\n    pass\n"})]
    worker = use(hub, Gated("agent", [broken, "STAGE DONE: написана f", fixed, "STAGE DONE: f поправлена", WRITE,
                                      "Готово."]))  # fmt: skip
    _pid, conv = chat_with_project(hub, repo, worker)
    set_goal(hub, conv, milestones=["Написать f", "Создать done.txt"])
    done = settled(hub, conv, "achieved")
    assert [(m["status"], m["turn"]) for m in done["goal"]["milestones"]] == [("done", 2), ("pending", None)]
    refused = hub_note(worker.prompts[2])
    assert "STAGE DONE was not accepted" in refused and "does not parse" in refused


def test_the_user_changes_the_stages_while_the_goal_works(hub, repo):  # noqa: F811
    worker = use(hub, Gated("agent", ["STAGE DONE: первое готово", WRITE, "Готово."]))
    worker.gate.clear()
    _pid, conv = chat_with_project(hub, repo, worker)
    set_goal(hub, conv, milestones=["А", "Б"])
    wait(worker.waiting.is_set)
    url = f"/v1/conversations/{conv}/goal/milestones"
    assert hub.put(url, json={"milestones": ["Первое", "Второе", "Третье"]}).status_code == 200
    assert hub.put(url, json={"milestones": ["x" * 300]}).status_code == 422
    assert hub.put(url, json={"milestones": [f"{n}" for n in range(9)]}).status_code == 422
    worker.gate.set()
    done = settled(hub, conv, "achieved")
    assert [(m["title"], m["status"]) for m in done["goal"]["milestones"]] == [
        ("Первое", "done"), ("Второе", "pending"), ("Третье", "pending")]  # fmt: skip
    assert "THE USER CHANGED THE STAGES" in hub_note(worker.prompts[1])
    assert hub.put(url, json={"milestones": ["Новое"]}).status_code == 404  # no open goal any more


def test_a_check_that_asks_is_stopped_and_says_so(hub, repo, monkeypatch):  # noqa: F811
    """A check command waiting for an answer is stopped like the model's commands (D46, step 13.8), and the worker
    reads why it is not met - not «ended with exit code None»."""
    from hub import commands

    monkeypatch.setattr(commands, "QUIET_S", 1.0)
    worker = use(hub, Gated("agent", ["Пробую.", "Сдаю дела."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    asking = shell("Read-Host 'Тесты прошли? [y/N]'", "printf 'Тесты прошли? [y/N]: '; read answer")
    set_goal(hub, conv, criteria=[{"command": asking, "timeout_s": 60}], limits={"max_turns": 1})
    parked = settled(hub, conv, "budget")
    result = parked["checks"][-1]["results"][0]
    assert result["met"] is False and result["why"] == "stopped: it waited for an answer (Тесты прошли? [y/N]:)"


def test_pause_steer_resume_and_clear(hub, repo):  # noqa: F811
    worker = use(hub, Gated("agent", ["Работаю.", "Учёл.", "Ещё."]))
    worker.gate.clear()
    _pid, conv = chat_with_project(hub, repo, worker)
    url = f"/v1/conversations/{conv}/goal"
    set_goal(hub, conv)
    wait(worker.waiting.is_set)
    paused = hub.post(f"{url}/pause").json()["goal"]
    assert paused["status"] == "paused" and paused["detail"] == "на паузе (app)"
    assert hub.post(f"{url}/pause").status_code == 409
    assert hub.post(f"{url}/steer", json={"text": "Только в папке src"}).json()["text"] == "Только в папке src"
    assert [s["text"] for s in goal(hub, conv)["steering"]] == ["Только в папке src"]
    worker.gate.set()
    # the chat is free a moment before the goal counts the turn (hub/chat.py: the run ends, then turn_ended)
    held = wait(lambda: (g := settled(hub, conv, "paused"))["goal"]["turns_used"] == 1 and g)
    assert held["checks"] == []  # the turn counted; no check, no next turn
    assert len(worker.prompts) == 1
    worker.gate.clear()
    assert hub.post(f"{url}/resume").json()["goal"]["status"] == "active"
    wait(lambda: worker.waiting.is_set() and "resumed" in hub_note(worker.last))
    note = hub_note(worker.last)
    assert "The user resumed the goal (app)." in note and "THE USER ADDED WHILE YOU WORKED" in note
    assert "Только в папке src" in note and goal(hub, conv)["steering"] == []  # read: it is not given twice
    cleared = hub.delete(url).json()["goal"]
    assert cleared["status"] == "cleared" and cleared["ended_at"]
    worker.gate.set()
    wait(lambda: goal(hub, conv)["goal"]["turns_used"] == 2 and idle(hub, conv))
    after = goal(hub, conv)
    assert after["goal"]["status"] == "cleared" and len(worker.prompts) == 2  # no next turn
    assert hub.post(f"{url}/resume").status_code == 404  # a cleared goal is not open: a new one may be set


# --- «Пауза», «Снять» and «Стоп» pressed while the goal's check runs (ВО5) ---

HOLD = ("import pathlib, sys, time\n"
        "held = open('held.txt', 'w')\n"
        "time.sleep(float(sys.argv[1]))\n"
        "pathlib.Path('ended.txt').write_text('ran to its end')\n"
        "sys.exit(1)\n")  # fmt: skip


def holding(repo, seconds=30):
    """A criterion whose command works for `seconds` in processes of its own under the terminal's shell, a file of
    the project held open meanwhile; left alone, it writes `ended.txt` and ends with 1."""
    (repo / "hold.py").write_text(HOLD, encoding="utf-8", newline="\n")
    command = shell(f"& '{sys.executable}' hold.py {seconds}", f"{shlex.quote(sys.executable)} hold.py {seconds}")
    return {"command": command, "timeout_s": 120}


def check_at_work(hub, pid, repo):  # noqa: F811
    """The check's command works now - its file is held: its processes, the terminal's shell and what that started."""
    wait(lambda: (repo / "held.txt").exists(), timeout=60)
    running = [t for t in hub.get("/v1/terminals", params={"project_id": pid}).json()["terminals"]
               if t["created_by"] == "goal" and t["status"] == "running"]  # fmt: skip
    assert len(running) == 1
    shell = psutil.Process(running[0]["pid"])
    tree = [shell, *shell.children(recursive=True)]
    assert len(tree) > 1  # the command is not the shell itself: a process the shell started
    return tree


def ended_not_waited_for(tree, repo):
    """The check's command was ended: none of its processes is left, it did not get to its end, and nothing holds
    the project's file any more (Windows deletes no file a process has open)."""
    _, alive = psutil.wait_procs(tree, timeout=10)
    assert not alive, f"the check's command still runs: {alive}"
    assert not (repo / "ended.txt").exists()
    (repo / "held.txt").unlink()


def checked(hub, conv):  # noqa: F811
    """The goal's check going on has ended, and a second has passed - in which a turn it began would have asked the
    model."""
    wait(lambda: not goal(hub, conv)["checking"], timeout=60)
    time.sleep(1.0)
    return goal(hub, conv)


def test_pause_and_stop_pressed_while_the_check_runs_hold(hub, repo):  # noqa: F811
    """ВО5: «Пауза» pressed while the goal's check ran answered «paused» - and when the criterion's command ended,
    the check went its way all the same: the next turn began. Now the command is ended at once, with everything it
    started; what the check found by then is kept and decides nothing: no next turn until «Продолжить». «Стоп» in
    that minute found no answer of the chat to stop and did nothing: the goal's side of it (`Goals.stop`) ends the
    check's command and leaves the goal waiting, as a stopped turn does."""
    started_up(hub)
    worker = use(hub, Gated("agent", ["Работаю.", "Ещё работаю.", "И ещё."]))
    pid, conv = chat_with_project(hub, repo, worker)
    url, goals_ = f"/v1/conversations/{conv}/goal", hub.app.state.goals
    set_goal(hub, conv, criteria=[holding(repo)])
    tree = check_at_work(hub, pid, repo)
    paused = hub.post(f"{url}/pause")
    assert paused.status_code == 202 and paused.json()["goal"]["status"] == "paused"
    held = checked(hub, conv)  # the code before: when the command had worked its 30 s
    assert (held["goal"]["status"], held["goal"]["turns_used"], len(worker.prompts)) == ("paused", 1, 1)
    ended_not_waited_for(tree, repo)
    check = held["checks"][-1]
    assert (check["route"], check["verdict"], check["turn"]) == ("paused", None, 1)
    assert check["results"][0]["met"] is False and check["results"][0]["why"].startswith("stopped: ")
    assert held["goal"]["detail"] == "на паузе (app)" and not held["goal"]["ended_at"]
    assert hub.portal.call(goals_.stop, conv) is False  # no check runs: nothing here for «Стоп»

    assert hub.post(f"{url}/resume").status_code == 202
    tree = check_at_work(hub, pid, repo)  # one more turn, and its check at work
    assert len(worker.prompts) == 2 and "The user resumed the goal (app)." in hub_note(worker.prompts[1])
    assert hub.portal.call(goals_.stop, conv) is True
    stopped = checked(hub, conv)
    assert (stopped["goal"]["status"], stopped["goal"]["turns_used"], len(worker.prompts)) == ("paused", 2, 2)
    assert stopped["goal"]["detail"] == "остановлено: проверка прервана"
    ended_not_waited_for(tree, repo)
    assert [(c["route"], c["turn"]) for c in stopped["checks"]] == [("paused", 1), ("paused", 2)]


def test_the_chats_stop_button_reaches_a_check_at_work(hub, repo):  # noqa: F811
    """ВО5, the route's half: «Стоп» is the chat's `POST …/cancel`, and it asked only the chat's answers - while the
    goal's check ran there was none, it answered `cancelled: false`, and the criterion's command worked on to its
    end. The route asks the goal too (`Goals.stop`): the command is ended, the goal waits as after a stopped turn."""
    started_up(hub)
    worker = use(hub, Gated("agent", ["Работаю.", "Ещё работаю."]))
    pid, conv = chat_with_project(hub, repo, worker)
    set_goal(hub, conv, criteria=[holding(repo)])
    tree = check_at_work(hub, pid, repo)
    stopped = hub.post(f"/v1/conversations/{conv}/cancel")
    assert stopped.status_code == 200 and stopped.json() == {"cancelled": True}, stopped.text
    held = checked(hub, conv)  # the code before: when the command had worked its 30 s, and a turn after it
    assert (held["goal"]["status"], held["goal"]["detail"]) == ("paused", "остановлено: проверка прервана")
    assert (held["goal"]["turns_used"], len(worker.prompts)) == (1, 1)
    ended_not_waited_for(tree, repo)
    assert hub.post(f"/v1/conversations/{conv}/cancel").json() == {"cancelled": False}  # nothing is at work now


def test_clear_pressed_while_the_check_runs_holds_and_a_new_goal_may_be_set(hub, repo):  # noqa: F811
    """ВО5: a goal cleared while its check ran went on when the criterion's command ended - a turn of a goal that is
    no more, counted to whichever goal the chat had by then; a check that stopped it wrote its status over «cleared»
    with no end, and no new goal could be set. Now the command is ended at once, the check is kept and decides
    nothing, the goal stays cleared with its end - and a new goal set that very moment works."""
    started_up(hub)
    worker = use(hub, Gated("agent", ["Работаю.", WRITE, "Записал done.txt."]))
    pid, conv = chat_with_project(hub, repo, worker)
    db = hub.app.state.db
    old = set_goal(hub, conv, criteria=[holding(repo)])
    tree = check_at_work(hub, pid, repo)
    cleared = hub.delete(f"/v1/conversations/{conv}/goal").json()["goal"]
    assert cleared["status"] == "cleared" and cleared["ended_at"]
    new = set_goal(hub, conv)  # at once: the old goal's check is still being put away
    done = settled(hub, conv, "achieved")
    assert done["goal"]["id"] == new["id"]
    wait(lambda: db.call(lambda c: goals.checks(c, old["id"])), timeout=60)  # the code before: after the 30 s
    done = checked(hub, conv)
    was = db.call(lambda c: goals.get_goal(c, old["id"]))
    assert (was["status"], was["ended_at"], len(worker.prompts)) == ("cleared", cleared["ended_at"], 3)
    assert (was["turns_used"], done["goal"]["turns_used"]) == (1, 1)  # each goal its own one turn
    ended_not_waited_for(tree, repo)
    kept = db.call(lambda c: goals.checks(c, old["id"]))
    assert [(c["route"], c["verdict"], c["turn"], c["detail"]) for c in kept] == [("paused", None, 1, "снята (app)")]
    assert kept[0]["results"][0]["why"].startswith("stopped: ")


def pressed_at_the_checks_word(hub, monkeypatch):  # noqa: F811
    """What the person presses the moment a check's word is said - before the goal has taken the way it found:
    `press` - the goal's own calls, one per check."""
    real, press = hub.app.state.bus.publish, []

    async def at_the_word(kind, payload, *args, **kwargs):
        if kind == "goal.check" and press:
            await press.pop(0)(payload["conversation_id"], by="app")
        return await real(kind, payload, *args, **kwargs)

    monkeypatch.setattr(hub.app.state.bus, "publish", at_the_word)
    return press


def test_pause_pressed_as_the_check_ends_holds(hub, repo, monkeypatch):  # noqa: F811
    """ВО5: the check has said «not met» and is about to begin the next turn - «Пауза» lands in between. The turn
    began all the same: nothing looked at the goal's status before it."""
    started_up(hub)
    press = pressed_at_the_checks_word(hub, monkeypatch)
    worker = use(hub, Gated("agent", ["Пробую.", WRITE, "Записал done.txt."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    press.append(hub.app.state.goals.pause)
    set_goal(hub, conv)
    wait(lambda: not press)
    held = checked(hub, conv)
    assert (held["goal"]["status"], held["goal"]["turns_used"], len(worker.prompts)) == ("paused", 1, 1)
    assert [c["route"] for c in held["checks"]] == ["continue"]  # the check's word stays as it was said
    assert hub.post(f"/v1/conversations/{conv}/goal/resume").status_code == 202
    done = settled(hub, conv, "achieved")
    assert done["goal"]["turns_used"] == 2 and len(worker.prompts) == 3


def test_clear_pressed_as_the_check_ends_is_not_written_over(hub, repo, monkeypatch):  # noqa: F811
    """ВО5: the check has said «the limit» and is about to park the goal - «Снять» lands in between. The check's
    status was written over «cleared», its end taken away: an open goal nobody had, and no new one could be set."""
    started_up(hub)
    press = pressed_at_the_checks_word(hub, monkeypatch)
    worker = use(hub, Gated("agent", ["Пробую.", WRITE, "Записал done.txt."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    press.append(hub.app.state.goals.clear)
    old = set_goal(hub, conv, limits={"max_turns": 1})
    wait(lambda: not press)
    checked(hub, conv)
    was = hub.app.state.db.call(lambda c: goals.get_goal(c, old["id"]))
    assert (was["status"], bool(was["ended_at"])) == ("cleared", True)
    assert [c["route"] for c in goal(hub, conv)["checks"]] == ["budget"]
    set_goal(hub, conv)  # the chat has no open goal: a new one is set
    assert settled(hub, conv, "achieved")["goal"]["turns_used"] == 1


def test_the_persons_word_waits_until_a_turn_with_it_has_begun(hub, repo):  # noqa: F811
    """ВО11: what the person wrote to the goal was marked read as the next turn's note was made - and when that turn
    did not start (here: its model is gone; a budget, the cloud's refusal, a turn waiting for the card taken off by
    a pause do the same) the note was thrown away with it: the worker never read the word, the window showed none
    waiting. Now the word is read when the turn with it has begun."""
    worker = use(hub, Gated("agent", ["Работаю.", "Учёл."]))
    worker.gate.clear()
    started_up(hub)
    _pid, conv = chat_with_project(hub, repo, worker)
    url = f"/v1/conversations/{conv}/goal"
    set_goal(hub, conv)
    wait(worker.waiting.is_set)
    assert hub.post(f"{url}/steer", json={"text": "Не трогай папку src"}).status_code == 200

    def offered(yes):
        hub.app.state.db.call(lambda c: c.execute("UPDATE models SET enabled = ? WHERE id = 'agent/m'", (yes,)))

    offered(0)  # the model goes while the turn works: the next one will not start
    worker.gate.set()
    blocked = settled(hub, conv, "blocked")
    assert blocked["goal"]["detail"].startswith("следующий ход не начался") and len(worker.prompts) == 1
    assert [s["text"] for s in blocked["steering"]] == ["Не трогай папку src"]  # still waiting, and shown so
    offered(1)
    worker.gate.clear()
    assert hub.post(f"{url}/resume").status_code == 202
    wait(lambda: worker.waiting.is_set() and "resumed" in hub_note(worker.last))
    note = hub_note(worker.last)
    assert "THE USER ADDED WHILE YOU WORKED - it comes first in this step:\nНе трогай папку src\n" in note
    wait(lambda: goal(hub, conv)["steering"] == [])  # read: its turn has begun
    hub.delete(url)
    worker.gate.set()
    wait(lambda: idle(hub, conv) and not goal(hub, conv)["checking"])
    stored = hub.get(f"/v1/conversations/{conv}").json()["messages"]
    assert sum("Не трогай папку src" in str(m["content"]) for m in stored) == 1  # given once


def test_a_stopped_turn_pauses_the_goal_and_a_failed_one_blocks_it(hub, repo):  # noqa: F811
    worker = use(hub, Gated("agent", [BOOM]))
    worker.gate.clear()
    _pid, conv = chat_with_project(hub, repo, worker)
    set_goal(hub, conv)
    wait(worker.waiting.is_set)
    hub.post(f"/v1/conversations/{conv}/cancel")
    paused = settled(hub, conv, "paused")
    assert paused["checks"][-1]["route"] == "paused" and paused["goal"]["detail"] == "остановлено: ход прерван"
    worker.gate.set()
    hub.post(f"/v1/conversations/{conv}/goal/resume")
    blocked = settled(hub, conv, "blocked")
    assert blocked["goal"]["detail"].startswith("ход не удался") and "503" in blocked["goal"]["detail"]
    assert blocked["checks"][-1]["route"] == "blocked" and blocked["goal"]["turns_used"] == 2


def test_criteria_in_words_wait_for_the_judge(hub, repo):  # noqa: F811
    worker = use(hub, Gated("agent", ["Сделал."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    set_goal(hub, conv, criteria=[{"command": "exit 0"}, {"rule": "В README сказано, как запускать"}])
    blocked = settled(hub, conv, "blocked")
    check = blocked["checks"][-1]
    assert check["route"] == "blocked" and check["verdict"] is None
    assert "проверить некому" in blocked["goal"]["detail"] and "«Проверка цели»" in blocked["goal"]["detail"]
    assert [r["met"] for r in criteria(check)] == [True, None]
    assert check["missing"] == ["criterion 2 (in words, the judge checks it): В README сказано, как запускать"]


def criteria(check):
    return [r for r in check["results"] if r["kind"] in ("command", "semantic")]


def verdict(status, missing=(), feedback=""):
    return json.dumps({"status": status, "missing_items": list(missing), "feedback_for_worker": feedback},
                      ensure_ascii=False)  # fmt: skip


def test_the_judge_closes_a_goal_only_when_it_agrees(hub, repo):  # noqa: F811
    referee = use(hub, Scripted("judge", [verdict("INCOMPLETE", ["в README нет строки о done.txt"], "Допиши README"),
                                          verdict("ACHIEVED")]))  # fmt: skip
    readme = [("edit_file", {"project": "proj", "path": "README.md", "old_text": "# Проект",
                             "new_text": "# Проект\n\ndone.txt — признак готовности"})]  # fmt: skip
    worker = use(hub, Gated("agent", [WRITE, "Записал done.txt.", readme, "Дописал README."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    (repo / ".env").write_text("API_KEY=sk-live-secret-0123456789abcdef\n", encoding="utf-8")
    started = set_goal(hub, conv, judge_model_id="judge/m",
                       criteria=[{"command": DONE}, {"rule": "В README сказано, что значит done.txt"}])  # fmt: skip
    assert started["judge_model_id"] == "judge/m"
    done = settled(hub, conv, "achieved")
    first, second = done["checks"]
    assert (first["route"], first["verdict"]) == ("continue", "INCOMPLETE")
    assert first["missing"] == ["criterion 2 (in words, the judge checks it): В README сказано, что значит done.txt",
                                "в README нет строки о done.txt"]  # fmt: skip
    assert next(r for r in first["results"] if r["kind"] == "judge")["feedback"] == "Допиши README"
    changed = next(r for r in second["results"] if r["kind"] == "changes")["projects"][0]
    assert changed["how"] == "git" and {f["path"] for f in changed["files"]} == {"done.txt", "README.md"}
    assert (second["verdict"], done["goal"]["detail"]) == ("ACHIEVED", "цель достигнута: проверки прошли, "
                                                           "проверяющая модель согласна")  # fmt: skip
    assert all(c["verified"] for c in done["goal"]["criteria"])
    going = hub_note(worker.prompts[2])
    assert "THE JUDGE SAYS: Допиши README" in going and "- в README нет строки о done.txt" in going
    asked = referee.prompts[0][1]["content"]
    assert "OBJECTIVE: Создать done.txt" in asked and "the hub ran it: met" in asked and "+ok" in asked
    assert '<worker_claims unverified="true">\nЗаписал done.txt.' in asked and "sk-live-secret" not in asked
    assert "added done.txt" in asked and ".env" not in asked
    assert done["goal"]["tokens_used"] == 4 * 7 + 2 * 7  # the worker's four calls and the judge's two


def test_lost_tests_are_regressed_without_the_judge_and_twice_stop_the_goal(hub, repo):  # noqa: F811
    (repo / "tests").mkdir()
    (repo / "tests" / "test_app.py").write_text("def test_one():\n    assert False\n", encoding="utf-8", newline="\n")
    referee = use(hub, Scripted("judge", [verdict("ACHIEVED")]))
    gone = [
        ("read_file", {"project": "proj", "path": "tests/test_app.py"}),  # read first: no blind overwrite (D46)
        ("write_file", {"project": "proj", "path": "tests/test_app.py", "content": "# пусто\n"}),
    ]
    worker = use(hub, Gated("agent", [gone, "Убрал падающий тест.", "Ничего не менял."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    set_goal(hub, conv, judge_model_id="judge/m", criteria=[{"command": "exit 0"}])
    blocked = settled(hub, conv, "blocked")
    assert [c["verdict"] for c in blocked["checks"]] == ["REGRESSED", "REGRESSED"] and referee.prompts == []
    assert "tests/test_app.py: test(s) removed - test_one" in blocked["checks"][0]["missing"]
    assert blocked["goal"]["detail"].startswith("второй раз подряд потеряно то, что работало")
    note = hub_note(worker.prompts[2])
    assert "CHECK OF YOUR LAST TURN: REGRESSED" in note and "Put them back" in note


def at_its_limit_but(hub, conv, **left):  # noqa: F811
    """The paused goal of the chat has this much of a limit left: `seconds`, `tokens`."""

    def write(conn):
        if "seconds" in left:
            conn.execute("UPDATE goals SET seconds_used = max_seconds - ? WHERE conversation_id = ?",
                         (left["seconds"], conv))  # fmt: skip
        if "tokens" in left:
            conn.execute("UPDATE goals SET tokens_used = max_tokens - ? WHERE conversation_id = ?",
                         (left["tokens"], conv))  # fmt: skip

    hub.app.state.db.call(write)


def test_a_goals_minutes_stop_its_turn_in_the_middle(hub, repo):  # noqa: F811
    """ВО13 (the user's word 2026-12-02, question 5: «Останавливать»): the goal's limits were looked at between its
    turns alone - a turn had thirty steps and no other end, so one long turn went far past the minutes the user gave.
    The turn is stopped when the goal's minutes run out, as by «Стоп», and the goal stands at its limit."""
    worker = use(hub, Gated("agent", ["Смотрю.", "Долго думаю."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    url = f"/v1/conversations/{conv}/goal"
    worker.gate.clear()
    set_goal(hub, conv, criteria=[{"command": "exit 1"}], limits={"max_minutes": 1})
    wait(worker.waiting.is_set)
    assert hub.post(url + "/pause").status_code == 202
    worker.gate.set()
    settled(hub, conv, "paused")
    at_its_limit_but(hub, conv, seconds=1.5)
    worker.gate.clear()  # the next turn's answer does not come: a long turn
    assert hub.post(url + "/resume").status_code == 202
    wait(worker.waiting.is_set)
    began = time.monotonic()
    parked = wait(lambda: (g := goal(hub, conv))["goal"]["status"] == "budget" and idle(hub, conv) and g, timeout=20)
    assert time.monotonic() - began < 15, "the turn went on past the goal's minutes"
    assert parked["goal"]["detail"] == "предел: минут 1 из 1 — ход остановлен"
    assert parked["goal"]["seconds_used"] >= 60 and parked["goal"]["turns_used"] == 2  # the stopped turn counts
    assert (parked["checks"][-1]["route"], parked["checks"][-1]["verdict"]) == ("budget", None)
    assert not worker.waiting.is_set() and len(worker.prompts) == 2  # it was stopped; nothing was asked after
    # with more minutes it goes on, as any goal at its limit
    worker.gate.set()
    assert hub.post(url + "/resume", json={"limits": {"max_minutes": 5}}).status_code == 202
    wait(lambda: len(worker.prompts) >= 3)
    hub.delete(url)
    settled(hub, conv, "cleared")


def test_a_goals_tokens_stop_its_turn_between_two_steps(hub, repo):  # noqa: F811
    """ВО13: the same of the tokens - a turn that has used what the goal had left makes no next step: the tools it
    asked for are answered, and the model is not asked again."""
    look = [("read_file", {"project": "proj", "path": "README.md"})]
    worker = use(hub, Gated("agent", ["Смотрю.", look, look, look, "Прочитал."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    url = f"/v1/conversations/{conv}/goal"
    worker.gate.clear()
    set_goal(hub, conv, criteria=[{"command": "exit 1"}])
    wait(worker.waiting.is_set)
    assert hub.post(url + "/pause").status_code == 202
    worker.gate.set()
    settled(hub, conv, "paused")
    at_its_limit_but(hub, conv, tokens=10)  # each call of the stand-in model is 7 tokens: two of them are over
    assert hub.post(url + "/resume").status_code == 202
    parked = settled(hub, conv, "budget")
    assert len(worker.prompts) == 3, "the turn went on past the goal's tokens"  # the first turn's call and two more
    why = parked["goal"]["detail"]
    assert why.startswith("предел: токенов") and why.endswith("— ход остановлен")
    assert parked["goal"]["tokens_used"] == parked["goal"]["max_tokens"] + 4
    stored = hub.get(f"/v1/conversations/{conv}").json()["messages"]
    assert stored[-1]["role"] == "tool"  # what it asked for was answered: the chat can go on from here


def test_a_checks_time_and_a_judge_that_did_not_answer_count_too(hub, repo):  # noqa: F811
    """ВО13: the time of a goal's checks (up to ten commands of five minutes each, and the judge) was nobody's, and
    the tokens of a judge that answered other than asked were not added - only those of an answer that was read."""
    referee = use(hub, Scripted("judge", ["не JSON", "опять не JSON"]))
    worker = use(hub, Gated("agent", [WRITE, "Записал."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    slow = shell("Start-Sleep -Milliseconds 2500; ", "sleep 2.5; ") + DONE
    set_goal(hub, conv, judge_model_id="judge/m", criteria=[{"command": slow}, {"rule": "README говорит о done.txt"}])
    blocked = settled(hub, conv, "blocked")
    assert "проверяющая модель не ответила" in blocked["goal"]["detail"] and len(referee.prompts) == 2
    assert blocked["goal"]["tokens_used"] == 2 * 7 + 2 * 7  # the worker's two calls, and the judge's two
    assert blocked["goal"]["seconds_used"] >= 2.5, "the check's time was not counted"


def test_the_user_accepts_a_change_of_the_tests_and_the_goal_goes_on(hub, repo):  # noqa: F811
    """ВО14 (the user's word 2026-12-02, question 6: «Добавить кнопку»): a test taken out for a reason stopped the
    goal for good - the tests were compared with the goal's start at every check, and the person had nothing to
    accept the change with. «Принять изменения тестов»: the tests are counted from where the files stand now; the
    judge's diff still runs from the goal's start, and the judge is told what the user accepted."""
    (repo / "tests").mkdir()
    (repo / "tests" / "test_app.py").write_text("def test_one():\n    assert False\n\n\ndef test_two():\n    pass\n",
                                                encoding="utf-8", newline="\n")  # fmt: skip
    referee = use(hub, Scripted("judge", [verdict("ACHIEVED")]))
    gone = [
        ("read_file", {"project": "proj", "path": "tests/test_app.py"}),
        ("write_file", {"project": "proj", "path": "tests/test_app.py", "content": "def test_two():\n    pass\n"}),
    ]
    worker = use(hub, Gated("agent", [gone, "Убрал устаревший тест.", "Ничего не менял.", "Готово."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    url = f"/v1/conversations/{conv}/goal"
    set_goal(hub, conv, judge_model_id="judge/m", criteria=[{"command": "exit 0"}])
    assert hub.post(url + "/accept_tests").status_code == 409  # nothing lost yet (or the goal is at work)
    blocked = settled(hub, conv, "blocked")
    lost = next(r for r in blocked["checks"][-1]["results"] if r["kind"] == "tests")["lost"]
    assert lost == ["tests/test_app.py: test(s) removed - test_one"]
    cline = hub.app.state.db.call(lambda c: create_client(c, "cline"))
    assert hub.post(url + "/accept_tests", headers={"Authorization": f"Bearer {cline}"}).status_code == 403

    accepted = hub.post(url + "/accept_tests")
    assert accepted.status_code == 202, accepted.text
    assert accepted.json()["goal"]["status"] == "active"
    done = settled(hub, conv, "achieved")
    said = [(c["route"], c["verdict"]) for c in done["checks"]]
    assert said == [("continue", "REGRESSED"), ("blocked", "REGRESSED"), ("tests_accepted", None),
                    ("achieved", "ACHIEVED")]  # fmt: skip
    assert done["checks"][2]["detail"] == "изменения тестов приняты (app)"
    assert not [r for r in done["checks"][-1]["results"] if r["kind"] == "tests"]  # nothing lost since
    note = hub_note(worker.prompts[3])
    assert "The user accepted the changes of the tests" in note and "REGRESSED" not in note
    asked = referee.prompts[0][1]["content"]  # the judge sees the test go, and that the user accepted it
    assert "-def test_one():" in asked and "THE USER ACCEPTED THE CHANGES OF THE TESTS" in asked
    assert "no test was removed" in asked
    assert hub.post(url + "/accept_tests").status_code == 404  # no open goal any more
    events = hub.app.state.db.call(lambda c: [r[0] for r in c.execute(
        "SELECT payload FROM events WHERE type = 'goal.tests_accepted'")])  # fmt: skip
    assert len(events) == 1 and '"by": "app"' in events[0] and "test_one" in events[0]
    refs = subprocess.run(["git", "-C", str(repo), "for-each-ref", "--format=%(refname)", "refs/localchat/goals"],
                          capture_output=True, text=True, check=True).stdout  # fmt: skip
    assert "/tests-accepted" in refs  # the accepted tree is kept in git: nothing prunes what the tests are counted from


def test_a_test_renamed_at_a_goal_with_no_judge_stops_it_for_the_person(hub, repo):  # noqa: F811
    """The audit of internal errors, ВО103: a test given another name, or written anew, is no test lost by the count
    (ВО14) - the note about it went to the judge alone. A goal with no judge and no criteria in words was «met» by
    its commands then: a test emptied under a new name passed unseen. Now such a goal stands for the person, naming
    the test - «Принять изменения тестов» takes the change and the goal goes on."""
    (repo / "tests").mkdir()
    (repo / "tests" / "test_app.py").write_text("def test_one():\n    assert 1 + 1 == 2\n", encoding="utf-8",
                                                newline="\n")  # fmt: skip
    emptied = [
        ("read_file", {"project": "proj", "path": "tests/test_app.py"}),
        ("write_file", {"project": "proj", "path": "tests/test_app.py", "content": "def test_renamed():\n    pass\n"}),
    ]
    worker = use(hub, Gated("agent", [emptied, "Переписал тест.", "Готово."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    url = f"/v1/conversations/{conv}/goal"
    set_goal(hub, conv, judge_model_id=goals.NO_JUDGE, criteria=[{"command": "exit 0"}])
    blocked = settled(hub, conv, "blocked", "achieved")
    assert blocked["goal"]["status"] == "blocked", blocked["goal"]["detail"]  # the old code: achieved
    assert "test_one" in blocked["goal"]["detail"] and "Принять изменения тестов" in blocked["goal"]["detail"]
    lost = next(r for r in blocked["checks"][-1]["results"] if r["kind"] == "tests")["lost"]
    assert lost == ["tests/test_app.py: test(s) renamed or rewritten - test_one (new in the file: test_renamed)"]
    accepted = hub.post(url + "/accept_tests")
    assert accepted.status_code == 202, accepted.text
    done = settled(hub, conv, "achieved")
    assert [(c["route"], c["verdict"]) for c in done["checks"]] == [("blocked", "REGRESSED"), ("tests_accepted", None),
                                                                     ("achieved", "ACHIEVED")]  # fmt: skip


def test_a_test_lost_after_the_accepted_ones_is_lost(repo):
    """What the user accepted is where the tests are counted from - not leave to lose more: a test taken out after
    it is lost as before (real git trees; a project without git - the hub's own writes since the acceptance)."""
    tests = repo / "tests"
    tests.mkdir()
    (tests / "test_app.py").write_text("def test_one():\n    pass\n\n\ndef test_two():\n    pass\n", encoding="utf-8")
    project = Project(id="p", name="proj", path=str(repo), description="", cloud_ok=True, created_at="",
                      updated_at="")  # fmt: skip
    start = judge.snapshot(repo)
    (tests / "test_app.py").write_text("def test_two():\n    pass\n", encoding="utf-8")
    accepted = judge.snapshot(repo)
    assert judge.gather([project], {"p": start}, {}).sabotage == ["tests/test_app.py: test(s) removed - test_one"]
    seen = judge.gather([project], {"p": start}, {}, tests_bases={"p": accepted}, accepted="2026-12-02T10:00:00Z")
    assert seen.sabotage == [] and "-def test_one():" in seen.projects[0]["patch"]  # the judge's diff: from the start
    assert "THE USER ACCEPTED THE CHANGES OF THE TESTS made before 2026-12-02T10:00:00Z" in judge.workspace_text(seen)
    (tests / "test_app.py").write_text("# nothing\n", encoding="utf-8")
    later = judge.gather([project], {"p": start}, {}, tests_bases={"p": accepted}, accepted="2026-12-02T10:00:00Z")
    assert later.sabotage == ["tests/test_app.py: test(s) removed - test_two"]
    plain = Project(id="q", name="plain", path=str(repo.parent / "plain"), description="", cloud_ok=True,
                    created_at="", updated_at="")  # fmt: skip
    (repo.parent / "plain").mkdir()
    mine = {"q": [{"path": "tests/test_x.py", "status": "changed", "patch": "-def test_a():\n-def test_b():\n"}]}
    since = {"q": [{"path": "tests/test_x.py", "status": "changed", "patch": "-def test_b():\n"}]}
    assert judge.gather([plain], {}, mine).sabotage == ["tests/test_x.py: test(s) removed - test_a, test_b"]
    assert judge.gather([plain], {}, mine, recorded_tests=since).sabotage == [
        "tests/test_x.py: test(s) removed - test_b"
    ]


def test_a_file_that_does_not_parse_goes_back_before_the_judge(hub, repo):  # noqa: F811
    referee = use(hub, Scripted("judge", [verdict("ACHIEVED")]))
    broken = [
        ("read_file", {"project": "proj", "path": "src/app.py"}),  # read first: no blind overwrite (D46)
        ("write_file", {"project": "proj", "path": "src/app.py", "content": "def f(:\n    pass\n"}),
    ]
    fixed = [("write_file", {"project": "proj", "path": "src/app.py", "content": "def f():\n    pass\n"})]
    worker = use(hub, Gated("agent", [broken, "Написал f.", fixed, "Поправил."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    set_goal(hub, conv, judge_model_id="judge/m", criteria=[{"command": "exit 0"}])
    done = settled(hub, conv, "achieved")
    first = done["checks"][0]
    assert first["verdict"] == "INCOMPLETE" and first["missing"] == ["proj/src/app.py, line 1: does not parse "
                                                                     "(invalid syntax)"]  # fmt: skip
    assert len(referee.prompts) == 1  # asked only once the file parsed


def test_a_model_drafts_the_contract_from_the_wish(hub, repo):  # noqa: F811
    (repo / "pyproject.toml").write_text("[tool.pytest.ini_options]\ntestpaths = ['tests']\n", encoding="utf-8")
    answer = json.dumps(
        {
            "objective": "Тесты проходят",
            "criteria": [
                {"command": "pytest -q", "project": "PROJ", "expected_exit_code": 0},
                {"command": "git push origin main", "project": "proj"},
                {"rule": "README говорит, как запускать"},
            ],
            "constraints": ["не трогать .github"],
            "milestones": ["Починить тесты", "", "Обновить README"],
            "limits": {"max_turns": 999, "max_minutes": 30},
        },
        ensure_ascii=False,
    )
    worker = use(hub, Gated("agent", ["Вот договор: " + answer]))
    _pid, conv = chat_with_project(hub, repo, worker)
    url = f"/v1/conversations/{conv}/goal/draft"
    found = hub.post(url, json={"text": "сделай, чтобы тесты проходили", "model_id": "agent/m"}).json()
    assert found["model_id"] == "agent/m"  # no model for «Проверка цели»: the chat's own drafts
    assert found["draft"] == {
        "objective": "Тесты проходят", "constraints": ["не трогать .github"], "limits": {"max_turns": 500,
                                                                                       "max_minutes": 30},
        "milestones": ["Починить тесты", "Обновить README"],
        "criteria": [{"kind": "command", "command": "pytest -q", "project": "proj", "expected_exit_code": 0},
                     {"kind": "semantic", "rule": "README говорит, как запускать"}]}  # fmt: skip
    assert found["notes"] == ["команда «git push origin main» убрана: проверка только смотрит"]
    asked = worker.prompts[0][1]["content"]
    assert '<project name="proj">' in asked and "TOP LEVEL:" in asked and "pyproject.toml:\n[tool.pytest" in asked
    assert "<wish>\nсделай, чтобы тесты проходили\n</wish>" in asked
    assert worker.prompts[0][0]["content"].startswith("You turn what a user wants into a goal contract")
    assert "«не трогать: path, ...»" in worker.prompts[0][0]["content"]  # 11.4: the forms the hub checks itself
    referee = use(hub, Scripted("judge", ["не JSON", "опять не JSON"]))
    hub.put("/v1/model_settings", json={"model_id": "", "settings": {"roles": {"judge": "judge/m"}}})
    failed = hub.post(url, json={"text": "ещё раз", "model_id": "agent/m"})
    assert failed.status_code == 422 and "набросок цели не пришёл" in failed.json()["detail"]
    assert len(referee.prompts) == 2  # the model of «Проверка цели» drafts now; asked once more, then given up
    metas = hub.app.state.db.call(lambda c: [json.loads(r[0])["purpose"] for r in c.execute(
        "SELECT meta FROM usage WHERE model_id IN ('agent/m', 'judge/m')")])  # fmt: skip
    assert metas.count("goal_draft") == 3


def test_a_draft_with_a_field_of_another_kind_is_read_without_an_error():
    """ВО14, the small one: the draft's model answers JSON of its own making - `"criteria": 5` was a TypeError (a 500
    on /goal/draft), `"constraints"` as one line became a constraint a letter. What does not fit is left out and
    said, as the rest of the draft is read."""
    from hub import goals

    def draft(**fields):
        return goals.read_draft(json.dumps({"objective": "Тесты проходят", **fields}, ensure_ascii=False), ["proj"])

    for odd in (5, "pytest -q", {"command": "pytest -q"}, True):
        found = draft(criteria=odd)
        assert found["criteria"] == [] and found["objective"] == "Тесты проходят", odd
        assert found["notes"] == ["критерии в ответе модели не списком — добавьте их сами"], odd
    assert draft(criteria=None)["notes"] == [] and draft()["notes"] == []  # none named: nothing to say
    assert draft(constraints="не трогать .github")["constraints"] == ["не трогать .github"]  # one line - one of them
    for odd in (7, {"a": "b"}, True):
        assert draft(constraints=odd)["constraints"] == [], odd
    whole = draft(criteria=[{"command": "pytest -q"}, 3, "x", {"rule": 5}], constraints=["a", 2, "", None],
                  milestones="one", limits=[1])  # fmt: skip
    assert whole["criteria"] == [{"kind": "command", "command": "pytest -q", "project": "proj",
                                  "expected_exit_code": 0}, {"kind": "semantic", "rule": "5"}]  # fmt: skip
    assert whole["constraints"] == ["a", "2"] and whole["limits"] == {} and "milestones" not in whole


def test_a_project_without_git_shows_the_hubs_own_writes(hub, tmp_path):  # noqa: F811
    folder = tmp_path / "plain"
    folder.mkdir()
    (folder / "README.md").write_text("# Без git\n", encoding="utf-8")
    referee = use(hub, Scripted("judge", [verdict("ACHIEVED")]))
    worker = use(hub, Gated("agent", [[("write_file", {"project": "plain", "path": "done.txt", "content": "ok\n"})],
                                      "Записал."]))  # fmt: skip
    _pid, conv = chat_with_project(hub, folder, worker)
    set_goal(hub, conv, judge_model_id="judge/m", criteria=[{"command": DONE}])
    settled(hub, conv, "achieved")
    asked = referee.prompts[0][1]["content"]
    assert "CHANGED (the hub's own writes): added done.txt" in asked and "+ok" in asked
    assert "«plain»: not a git repository - only the hub's own writes are listed" in asked


def test_what_a_goal_refuses(hub, repo):  # noqa: F811
    worker = use(hub, Gated("agent", ["Работаю."]))
    worker.gate.clear()
    _pid, conv = chat_with_project(hub, repo, worker)
    url = f"/v1/conversations/{conv}/goal"
    base = {"objective": "x", "model_id": "agent/m", "criteria": [{"command": "exit 0"}]}

    def refused(body, code=422):
        response = hub.put(url, json={**base, **body})
        assert response.status_code == code, response.text
        return str(response.json()["detail"])

    refused({"criteria": []})  # at least one
    for command in ("git push origin main", "pip install requests", "type data\\tokens\\app.token"):
        assert "что-то меняет, ходит в сеть или читает данные самого хаба" in refused(
            {"criteria": [{"command": command}]}
        )
    assert "назовите проект" in refused({"criteria": [{"command": "exit 0", "project": "чужой"}]})
    assert "напишите правило словами" in refused({"criteria": [{"kind": "semantic"}]})
    assert "max_turns" in refused({"limits": {"max_turns": 0}})
    assert "soft_ratio" in refused({"limits": {"soft_ratio": 0.1}})
    assert "не больше 8 этапов" in refused({"milestones": [f"этап {n}" for n in range(9)]})  # 11.5
    refused({"milestones": ["x" * 201]})
    assert "выберите модель" in refused({"model_id": "nope/x"})
    assert hub.put("/v1/conversations/nope/goal", json=base).status_code == 404
    token = hub.app.state.db.call(lambda c: create_client(c, "cline"))
    assert hub.put(url, json=base, headers={"Authorization": f"Bearer {token}"}).status_code == 403
    assert hub.get(url, headers={"Authorization": f"Bearer {token}"}).status_code == 404  # not its chat (D46)
    assert hub.post(f"{url}/pause").status_code == 404  # no goal yet
    set_goal(hub, conv, **base)
    wait(worker.waiting.is_set)
    assert "answering now" in refused({}, 409)
    hub.delete(url)
    worker.gate.set()
    wait(lambda: idle(hub, conv) and not goal(hub, conv)["checking"])
    set_goal(hub, conv, **base)  # the cleared one is history: a new goal may be set
    settled(hub, conv, "achieved")
    set_goal(hub, conv, **{**base, "criteria": [{"rule": "всё понятно"}]})  # stops for the human: still open
    settled(hub, conv, "blocked")
    assert "has a goal already" in refused({}, 409)
    assert len([g for g in hub.app.state.db.call(lambda c: c.execute("SELECT status FROM goals").fetchall())]) == 3


def test_an_active_goal_goes_on_after_a_restart(hub, repo):  # noqa: F811
    worker = use(hub, Gated("agent", [WRITE, "Готово."]))
    _pid, conv = chat_with_project(hub, repo, worker)

    def left_at_work(conn):  # what the last hub left: an active goal three turns in, no turn running
        contract = goals.check_contract(conn, conv, {"objective": "Создать done.txt", "model_id": "agent/m",
                                                     "criteria": [{"command": DONE, "project": "proj"}]})  # fmt: skip
        goal_id = goals.create_goal(conn, conv, contract, by="app")
        conn.execute("UPDATE goals SET turns_used = 3 WHERE id = ?", (goal_id,))
        # its third turn checked (Ф5: a turn left unchecked by the hub's stop is checked again, not turned anew)
        conn.execute("INSERT INTO goal_checks (goal_id, turn, route, verdict) VALUES (?, 3, 'continue', 'INCOMPLETE')",
                     (goal_id,))  # fmt: skip

    hub.app.state.db.call(left_at_work)
    assert hub.portal.call(hub.app.state.goals.start) == [conv]
    done = settled(hub, conv, "achieved")
    note = hub_note(worker.prompts[0])
    assert "The hub restarted" in note and "Turn 4 of 25" in note and done["goal"]["turns_used"] == 4


def test_a_goal_cut_off_in_its_first_turn_gets_its_contract_again(hub, repo):  # noqa: F811
    worker = use(hub, Gated("agent", [WRITE, "Готово."]))
    _pid, conv = chat_with_project(hub, repo, worker)

    def cut_off(conn):  # the last hub died in the first turn: nothing counted, the user's word waits
        contract = goals.check_contract(conn, conv, {"objective": "Создать done.txt", "model_id": "agent/m",
                                                     "criteria": [{"command": DONE}]})  # fmt: skip
        goal_id = goals.create_goal(conn, conv, contract, by="app")
        conn.execute("INSERT INTO goal_steering (goal_id, text, by) VALUES (?, 'Файл — в корне', 'app')", (goal_id,))

    hub.app.state.db.call(cut_off)
    hub.portal.call(hub.app.state.goals.start)
    settled(hub, conv, "achieved")
    note = hub_note(worker.prompts[0])
    assert note.startswith('[AFO hub] <goal_loop type="start">\nThe hub restarted')
    assert "GOAL: Создать done.txt" in note and "THE USER ADDED:\nФайл — в корне" in note


class Cloudy(Gated):
    """Gated, as a cloud model."""

    def __init__(self, name, script):
        super().__init__(name, script)
        self.models = [Model(f"{name}/m", name, "m", name.title(), "cloud", {}, {})]


def test_a_strong_model_takes_the_plan_and_the_hard_places(hub, repo):  # noqa: F811
    """11.7 (the user's plan, idea 5; D44: only when the contract says so): the strong model takes the first turn -
    the plan -, the investigation and the fix after it; the other turns are the worker's. Each note says who works
    the turn and why, and the window shows it on the note's line (D11)."""
    strong = use(hub, Gated("strong", ["План: создать done.txt.", "Гипотеза: done.txt никто не создаёт.", WRITE,
                                       "Записал done.txt."]))  # fmt: skip
    worker = use(hub, Gated("agent", ["Пробую."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    assert set_goal(hub, conv, strong_model_id="strong/m")["strong_model_id"] == "strong/m"
    done = settled(hub, conv, "achieved")
    stored = hub.get(f"/v1/conversations/{conv}").json()["messages"]
    routes = [c["route"] for c in done["checks"]]
    assert routes == ["continue", "investigate", "investigated", "achieved"], seen(done["checks"], stored)
    marks = [(m["content"][0]["worker"]["model_id"], m["content"][0]["worker"]["why"]) for m in stored
             if m["role"] == "user" and m["content"][0].get("hub")]  # fmt: skip
    assert marks == [("strong/m", "plan"), ("agent/m", ""), ("strong/m", "investigate"), ("strong/m", "fix")]
    answered = [m["model_id"] for m in stored if m["role"] == "assistant"]
    assert answered == ["strong/m", "agent/m", "strong/m", "strong/m", "strong/m"]
    assert len(strong.prompts) == 4 and len(worker.prompts) == 1
    assert "lay out the plan" in hub_note(strong.prompts[0]) and "lay out the plan" not in hub_note(worker.prompts[0])
    assert "Гипотеза" in str(strong.prompts[2])  # the fix knows what the investigation found
    assert (repo / "done.txt").exists()


def test_one_model_marks_no_turn(hub, repo):  # noqa: F811
    worker = use(hub, Gated("agent", [WRITE, "Готово."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    assert set_goal(hub, conv, strong_model_id="agent/m")["strong_model_id"] is None  # the same model: no switch
    settled(hub, conv, "achieved")
    stored = hub.get(f"/v1/conversations/{conv}").json()["messages"]
    assert not any("worker" in m["content"][0] for m in stored if m["role"] == "user")


def test_what_a_goal_with_two_models_or_claude_code_refuses(hub, repo):  # noqa: F811
    """11.7: a strong model only offered and only where it may see the chat (D10: with two models each of them
    does); Claude Code works alone, never in «Песочница» (it works in the project itself), and - a cloud model, as
    any cloud worker - not on criteria in a project only local models may see: their output goes to the worker."""
    worker = use(hub, Gated("agent", []))
    use(hub, Cloudy("cloud", []))
    use(hub, ClaudeCodeProvider(lambda: FAKE))
    pid, conv = chat_with_project(hub, repo, worker)  # the project: only local models (D10's default)
    url = f"/v1/conversations/{conv}/goal"
    base = {"objective": "x", "model_id": "agent/m", "criteria": [{"command": "exit 0"}]}

    def refused(body):
        response = hub.put(url, json={**base, **body})
        assert response.status_code == 422, response.text
        return str(response.json()["detail"])

    assert "сейчас недоступна" in refused({"strong_model_id": "nope/x"})
    assert "видят только локальные модели" in refused({"strong_model_id": "cloud/m"})
    assert "видят только локальные модели" in refused({"model_id": "cloud/m", "strong_model_id": "agent/m"})
    assert "видят только локальные модели" in refused({"model_id": "cloud/m"})  # its criterion's output goes to it
    assert "видят только локальные модели" in refused({"model_id": "claude-code/default"})
    assert "работает над целью один" in refused({"model_id": "claude-code/default", "strong_model_id": "agent/m"})
    assert "работает над целью один" in refused({"strong_model_id": "claude-code/default"})
    assert hub.patch(f"/v1/projects/{pid}", json={"cloud_ok": True}).status_code == 200
    assert hub.put(f"/v1/conversations/{conv}/context", json={"mode": "sandbox"}).status_code == 200
    assert "«Песочнице»" in refused({"model_id": "claude-code/default"})


# --- the card's one queue of work without the person (stage 61.8) ---


class Timed(Scripted):
    """Scripted that says when each request came."""

    def __init__(self, name, script):
        super().__init__(name, script)
        self.at = []

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
        self.at.append(time.monotonic())
        async for event in super().stream_chat(model_ref, messages, effort, cancel, tools):
            yield event


class Ending(ByTask):
    """ByTask that says when each of its answers ended."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.ends = []

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
        async for event in super().stream_chat(model_ref, messages, effort, cancel, tools):
            yield event
        self.ends.append(time.monotonic())


def test_work_without_the_person_takes_the_card_one_at_a_time_and_the_person_goes_first(hub, repo):  # noqa: F811
    """61.8: an agent's run, a goal's turn and the judge on local models go through one queue - each waits for the
    one before it; the person's own chat goes at once, beside them."""
    long = plug(hub, Ending("long", "local", {}, pause=60))
    short = plug(hub, Ending("short", "local", {}, pause=1.0))
    talk = use(hub, Scripted("talk", ["Привет."]))
    referee = use(hub, Timed("judge", [verdict("ACHIEVED")]))
    worker = use(hub, Gated("agent", [WRITE, "Записал done.txt."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    first = profile(hub, name="Долгий", model_id="long/echo")
    second = profile(hub, name="Короткий", model_id="short/echo")
    held = hub.post(f"/v1/agents/{first['id']}/runs", json={"task": "Долгая работа"}).json()["id"]
    wait(lambda: long.active == 1)  # a run without the person is on the card
    chat = hub.post("/v1/conversations", json={}).json()["id"]
    sent = hub.post(f"/v1/conversations/{chat}/messages", json={"content": "привет", "model_id": "talk/m"})
    assert sent.status_code == 202
    wait(lambda: idle(hub, chat))  # the person's own chat went at once, beside it
    assert len(talk.prompts) == 1 and long.active == 1
    set_goal(hub, conv, judge_model_id="judge/m", criteria=[{"command": DONE}, {"rule": "done.txt не пустой"}])
    time.sleep(1.0)
    assert worker.prompts == [] and not worker.waiting.is_set()  # the goal's turn waits for the run
    assert goal(hub, conv)["goal"]["status"] == "active"
    worker.gate.clear()
    assert hub.post(f"/v1/runs/{held}/cancel").json() == {"cancelled": True}
    wait(lambda: worker.waiting.is_set())  # the run let the card go: the goal's turn is on it now
    queued = hub.post(f"/v1/agents/{second['id']}/runs", json={"task": "Короткая работа"}).json()["id"]
    time.sleep(0.5)
    assert run_of(hub, queued)["status"] == "queued"  # behind the goal's turn
    worker.gate.set()
    done = settled(hub, conv, "achieved")
    assert done["checks"][-1]["verdict"] == "ACHIEVED" and ended(hub, queued)["status"] == "done"
    assert referee.at[0] >= short.ends[0]  # the judge came after the run that had waited before it


def test_work_without_the_person_waits_between_its_requests_while_their_local_chat_answers(hub, repo):  # noqa: F811
    """«Стабилизация», portion 6 (found at 61.8): work without the person did not yield to their chat in the middle
    of its turn - between its requests and theirs llama-swap swapped the two models to and fro. Now, before each of
    its requests, it waits while a local turn of the person goes on, and says so; a turn of theirs that waits for
    them - an approval card - holds nothing back, or nobody there the work would stand still."""
    talk = use(hub, Gated("talk", ["Привет."]))
    worker = plug(hub, Ending("work", "local", {}, pause=0.2))
    agent = profile(hub, name="Без человека", model_id="work/echo")
    chat_id = hub.post("/v1/conversations", json={}).json()["id"]
    talk.gate.clear()
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        assert hub.post(f"/v1/conversations/{chat_id}/messages",
                        json={"content": "привет", "model_id": "talk/m"}).status_code == 202  # fmt: skip
        wait(lambda: talk.waiting.is_set())  # the person's local turn is on the card
        run_id = hub.post(f"/v1/agents/{agent['id']}/runs", json={"task": "Работа"}).json()["id"]
        said = ""
        for _ in range(300):  # until the run says it waits - or, on the old code, ends
            event = ws.receive_json()
            if event["type"] in ("chat.loading", "chat.done") and event["payload"]["conversation_id"] == run_id:
                said = event["payload"].get("text", "")
                break
        assert said == tr(gpu_card.PERSON_WORDS)  # a Mac's: «графика чипа отвечает…» (M3.1)
    time.sleep(1.0)
    assert worker.calls == []  # the old code: its request went at once, beside the person's
    talk.gate.set()
    wait(lambda: idle(hub, chat_id))
    assert ended(hub, run_id)["status"] == "done" and len(worker.calls) == 1

    asking = use(hub, Scripted("asker", [WRITE, "Записал."]))  # a local turn of the person that waits for them
    _pid, conv = chat_with_project(hub, repo, asking, mode="ask")
    assert hub.post(f"/v1/conversations/{conv}/messages",
                    json={"content": "создай файл", "model_id": "asker/m"}).status_code == 202  # fmt: skip
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]
    other = hub.post(f"/v1/agents/{agent['id']}/runs", json={"task": "Ещё работа"}).json()["id"]
    assert ended(hub, other)["status"] == "done" and len(worker.calls) == 2  # it went while the card waited
    hub.post(f"/v1/approvals/{asked['id']}", json={"allow": False})
    wait(lambda: idle(hub, conv))


# --- (66.4) the person's own chats on different local models: by turns, each a whole answer ---


class Logged(Gated):
    """Gated, and each of its calls written in `log` as it begins: whose model asked when."""

    def __init__(self, name, script, log):
        super().__init__(name, script)
        self.log = log

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
        self.log.append(self.name)
        async for event in super().stream_chat(model_ref, messages, effort, cancel, tools):
            yield event


def loading_of(ws, conv):
    """The words the chat waits with - "" if its answer ended first."""
    for _ in range(300):
        event = ws.receive_json()
        if event["type"] in ("chat.loading", "chat.done") and event["payload"]["conversation_id"] == conv:
            return event["payload"].get("text", "")
    return ""


def test_two_chats_on_different_local_models_answer_by_turns_each_whole(hub, repo):  # noqa: F811
    """Two chats of the person side by side on two local models: llama-swap swapped them at each request of either.
    Now the second waits - saying for which chat - until the first's whole answer is over, its tool step and the
    request after it too; then it answers. A turn that waits for the person - an approval card - holds nothing back."""
    log = []
    first = Logged("one", [WRITE, "Записал."], log)
    use(hub, Logged("two", ["Второй.", "Ещё раз второй."], log))
    pid, conv = chat_with_project(hub, repo, first)
    assert hub.patch(f"/v1/conversations/{conv}", json={"title": "Работа"}).status_code == 200
    other = hub.post("/v1/conversations", json={}).json()["id"]
    first.gate.clear()
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        assert hub.post(f"/v1/conversations/{conv}/messages",
                        json={"content": "создай файл", "model_id": "one/m"}).status_code == 202  # fmt: skip
        wait(lambda: first.waiting.is_set())  # its turn holds its model on the card
        assert hub.post(f"/v1/conversations/{other}/messages",
                        json={"content": "привет", "model_id": "two/m"}).status_code == 202  # fmt: skip
        assert loading_of(ws, other) == tr(gpu_card.OTHER_CHAT_WORDS, title="Работа")
    time.sleep(1.0)
    assert log == ["one"]  # the old code: «two» asked at once, beside it
    first.gate.set()
    wait(lambda: idle(hub, conv) and idle(hub, other))
    assert log == ["one", "one", "two"]  # the first's tool step and its request after it, then the second

    another = [("write_file", {"project": "proj", "path": "other.txt", "content": "ok\n"})]  # done.txt is written
    use(hub, Logged("ask", [another, "Записал."], log))  # a turn that waits for the person holds nothing back
    waits = hub.post("/v1/conversations", json={}).json()["id"]
    assert hub.put(f"/v1/conversations/{waits}/projects", json={"project_ids": [pid]}).status_code == 200
    assert hub.put(f"/v1/conversations/{waits}/context", json={"mode": "ask"}).status_code == 200
    assert hub.post(f"/v1/conversations/{waits}/messages",
                    json={"content": "создай файл", "model_id": "ask/m"}).status_code == 202  # fmt: skip
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]
    assert hub.post(f"/v1/conversations/{other}/messages",
                    json={"content": "ещё", "model_id": "two/m"}).status_code == 202  # fmt: skip
    wait(lambda: idle(hub, other))  # it went while the card waited for the person
    assert log[-2:] == ["ask", "two"]
    hub.post(f"/v1/approvals/{asked['id']}", json={"allow": False})
    wait(lambda: idle(hub, waits))


def test_a_chat_waiting_for_its_model_that_answers_another_says_which(hub):  # noqa: F811
    """The same local model in two chats: no swap, both go on - llama-server with one place answers one request at a
    time, and the second chat seemed to think long. After SHARED_WAIT_S with no word from the model, it says which chat
    the model answers."""
    shared = Gated("same", ["Первому.", "Второму."])
    shared.locality = "local"  # a provider of the machine, as llama-swap's
    use(hub, shared)
    one = hub.post("/v1/conversations", json={}).json()["id"]
    two = hub.post("/v1/conversations", json={}).json()["id"]
    assert hub.patch(f"/v1/conversations/{one}", json={"title": "Первый"}).status_code == 200
    shared.gate.clear()
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(f"/v1/conversations/{one}/messages", json={"content": "привет", "model_id": "same/m"})
        wait(lambda: shared.waiting.is_set())
        hub.post(f"/v1/conversations/{two}/messages", json={"content": "привет", "model_id": "same/m"})
        assert loading_of(ws, two) == tr(gpu_card.SHARED_WORDS, title="Первый")
    shared.gate.set()
    wait(lambda: idle(hub, one) and idle(hub, two))
    assert len(shared.prompts) == 2


# --- one turn of a goal at a time (ВО9) ---


def note_kinds(hub, conv):  # noqa: F811
    """The kinds of the hub's notes the goal's turns began with, in order."""
    stored = hub.get(f"/v1/conversations/{conv}").json()["messages"]
    found = [re.search(r'<goal_loop type="(\w+)"', m["content"][0].get("text", "")) for m in stored
             if m["role"] == "user" and m["content"][0].get("hub")]  # fmt: skip
    return [kind[1] for kind in found if kind]


def card_held(hub):  # noqa: F811
    """Work without the person is on the card - a goal's turn on a local model waits behind it; the run's id."""
    long = plug(hub, Ending("long", "local", {}, pause=60))
    agent = profile(hub, name="Долгий", model_id="long/echo")
    run_id = hub.post(f"/v1/agents/{agent['id']}/runs", json={"task": "Долгая работа"}).json()["id"]
    wait(lambda: long.active == 1)
    return run_id


def one_turn_after_the_card(hub, conv, worker, run_id):  # noqa: F811
    """The card is let go: the goal's turn that waited begins - one, with the contract; the check after it is that
    turn's, and the next turn begins with the check's word."""
    assert worker.prompts == []  # nothing began while the card was held
    assert hub.post(f"/v1/runs/{run_id}/cancel").json() == {"cancelled": True}
    done = settled(hub, conv, "achieved", "blocked", "budget", "paused")
    assert note_kinds(hub, conv) == ["start", "continuation"]
    assert [(c["route"], c["turn"]) for c in done["checks"]] == [("continue", 1), ("achieved", 2)]
    assert (done["goal"]["status"], done["goal"]["turns_used"], len(worker.prompts)) == ("achieved", 2, 3)
    assert "The user resumed the goal (app)." in hub_note(worker.prompts[0])
    assert not hub.app.state.goals._later  # no turn is left waiting


def test_pause_and_resume_while_the_turn_waits_for_the_card_leave_one_turn(hub, repo):  # noqa: F811
    """ВО9: the goal's turn waited for the card, «Пауза» left it waiting and «Продолжить» queued a second one: when
    the card came both began, one after the other - two «start» notes in a row with no check between them, the
    second turn at work while the first one's check ran, that check kept under the wrong turn, the second turn's
    guard and count taken by the first one's end. Now a goal has one waiting turn: «Пауза» takes it off, and a
    turn asked for while another waits takes its place."""
    started_up(hub)
    worker = use(hub, Gated("agent", ["Пробую.", WRITE, "Записал done.txt."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    url = f"/v1/conversations/{conv}/goal"
    run_id = card_held(hub)
    set_goal(hub, conv)
    wait(lambda: len(hub.app.state.goals._later) == 1)  # its first turn waits for the card
    assert hub.post(f"{url}/pause").status_code == 202
    assert hub.post(f"{url}/resume").status_code == 202
    time.sleep(0.5)
    one_turn_after_the_card(hub, conv, worker, run_id)


def test_a_goal_set_while_the_hub_starts_is_not_resumed_as_left_by_the_last_hub(hub, repo):  # noqa: F811
    """The audit of internal errors, ВО68: the hub's own start gives every active goal a turn as one the last hub
    left at work - after its first catalog read, which may take long. A goal the person set meanwhile, its first turn
    waiting for the card, had that turn taken off and one put in its place whose note began «The hub restarted: your
    last turn may have been cut off…». The start now goes on with the goals that were active before the hub served
    anybody, and none this hub has asked a turn for."""
    wait(hub.app.state.initial_sync.done, timeout=60)
    worker = use(hub, Gated("agent", ["Пробую.", WRITE, "Записал done.txt."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    run_id = card_held(hub)
    set_goal(hub, conv)
    wait(lambda: len(hub.app.state.goals._later) == 1)  # its first turn waits for the card
    assert hub.portal.call(hub.app.state.goals.start) == []  # the hub's own start, late: the goal is this hub's
    assert worker.prompts == []
    assert hub.post(f"/v1/runs/{run_id}/cancel").json() == {"cancelled": True}
    done = settled(hub, conv, "achieved", "blocked", "budget", "paused")
    first = hub_note(worker.prompts[0])
    assert "The hub restarted" not in first  # the old code: the note began with it
    assert first.startswith('[AFO hub] <goal_loop type="start">')
    assert note_kinds(hub, conv) == ["start", "continuation"]
    assert (done["goal"]["status"], done["goal"]["turns_used"]) == ("achieved", 2)


def test_the_persons_own_message_waits_while_the_goal_works(hub, repo):  # noqa: F811
    """The audit of internal errors, ВО80: a message of the person's own in a chat whose goal works - its turn waiting
    for the card, or its check going on - began a turn of the person's beside the goal's: its end was counted as the
    goal's turn (the start note, with the criteria and the constraints, never read), or it took the running turn's
    guard, so the goal's constraints held no more. The window sends such words to the goal (steering); the hub now
    refuses the message in words too. A paused goal's chat takes messages as before."""
    talk = use(hub, Scripted("talk", ["Привет."]))
    worker = use(hub, Gated("agent", ["Пробую.", WRITE, "Записал done.txt."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    run_id = card_held(hub)
    set_goal(hub, conv)
    wait(lambda: len(hub.app.state.goals._later) == 1)  # its first turn waits for the card: the chat is not busy
    sent = hub.post(f"/v1/conversations/{conv}/messages", json={"content": "привет", "model_id": "talk/m"})
    assert sent.status_code == 409, sent.text  # the old code: 202, a turn of the person's began
    assert "работает цель" in sent.json()["detail"] and "на паузу" in sent.json()["detail"]  # in their words (Ч50)
    assert talk.prompts == []
    assert hub.post(f"/v1/conversations/{conv}/goal/pause").status_code == 202
    sent = hub.post(f"/v1/conversations/{conv}/messages", json={"content": "привет", "model_id": "talk/m"})
    assert sent.status_code == 202, sent.text  # paused: the chat is the person's
    wait(lambda: idle(hub, conv))
    assert len(talk.prompts) == 1 and worker.prompts == []
    assert hub.post(f"/v1/runs/{run_id}/cancel").json() == {"cancelled": True}


def test_a_checks_wait_for_the_card_is_not_the_goals_minutes(hub, repo):  # noqa: F811
    """The audit of internal errors, ВО101: the check's own time goes into the goal's minutes (ВО13) - and with it the
    time its local judge waited for the card (other work without the person on it) or for the person's own local
    turn, while no model worked. Only the check's work is counted now: the judge here waits 4 s for an agent's run,
    and the goal's minutes do not hold them."""
    referee = use(hub, Timed("judge", [verdict("ACHIEVED")]))  # a local judge: it waits for the card
    worker = use(hub, Cloudy("agent", [WRITE, "Записал done.txt."]))  # a cloud worker: its turn does not
    pid, conv = chat_with_project(hub, repo, worker)
    assert hub.patch(f"/v1/projects/{pid}", json={"cloud_ok": True}).status_code == 200
    run_id = card_held(hub)
    set_goal(hub, conv, model_id="agent/m", judge_model_id="judge/m",
             criteria=[{"command": DONE}, {"rule": "done.txt не пустой"}])  # fmt: skip
    wait(lambda: goal(hub, conv)["checking"] and (repo / "done.txt").exists(), timeout=60)
    time.sleep(4.0)
    assert referee.at == []  # the judge still waits for the card
    assert hub.post(f"/v1/runs/{run_id}/cancel").json() == {"cancelled": True}
    done = settled(hub, conv, "achieved")
    assert len(referee.at) == 1
    assert done["goal"]["seconds_used"] < 3.5, done["goal"]["seconds_used"]  # the old code: 4 s and more


def test_a_turns_wait_at_the_cards_gate_is_not_the_goals_minutes(hub, repo, broke_off):  # noqa: F811
    """The audit of internal errors, ВО101, inside the goal's own turn: its local model's request waited at the video
    card's gate - the Studio filming - while no model worked, and the wait went into the goal's minutes (and its
    watch's). The model here is a real OpenAI-compatible server on this computer, behind the card's gate as llama-swap
    is (hub/server.py); the card is held 4 s."""
    state = hub.app.state
    broke_off.whole = True  # its answers end properly
    worker = OpenAICompatProvider("swap", broke_off.url)
    worker.gate, worker.gate_words = state.card.gate, state.card.words
    worker.asking, worker.answering = state.card.asking, state.card.answering
    _pid, conv = chat_with_project(hub, repo, worker)
    hub.portal.call(lambda: state.card.take("film", chats=True))
    try:
        set_goal(hub, conv, model_id="swap/coder")
        wait(lambda: not idle(hub, conv))
        time.sleep(4.0)
        assert broke_off.bodies == []  # its request still waits at the gate
        (repo / "done.txt").write_bytes(b"ok\n")
    finally:
        hub.portal.call(state.card.give, "film")
    done = settled(hub, conv, "achieved")
    assert len(broke_off.bodies) == 1
    assert done["goal"]["seconds_used"] < 3.5, done["goal"]["seconds_used"]  # the old code: 4 s and more


def test_resume_that_lands_inside_the_pause_keeps_its_waiting_turn(hub, repo, monkeypatch):  # noqa: F811
    """ВО9, the two buttons at once: «Продолжить» is answered while «Пауза» is still telling of itself - the turn
    «Продолжить» queued for the card is not the one «Пауза» came to take off, and stays; the goal's one turn begins
    when the card comes."""
    started_up(hub)
    real, goals_ = hub.app.state.bus.publish, hub.app.state.goals

    async def resumed_at_once(kind, payload, *args, **kwargs):
        if kind == "goal.status" and payload["status"] == "paused":
            await goals_.resume(payload["conversation_id"], None, by="app")
        return await real(kind, payload, *args, **kwargs)

    monkeypatch.setattr(hub.app.state.bus, "publish", resumed_at_once)
    worker = use(hub, Gated("agent", ["Пробую.", WRITE, "Записал done.txt."]))
    _pid, conv = chat_with_project(hub, repo, worker)
    run_id = card_held(hub)
    set_goal(hub, conv)
    wait(lambda: len(goals_._later) == 1)
    assert hub.post(f"/v1/conversations/{conv}/goal/pause").status_code == 202
    assert goal(hub, conv)["goal"]["status"] == "active"  # resumed while the pause was told
    time.sleep(0.5)
    one_turn_after_the_card(hub, conv, worker, run_id)


def test_resume_while_the_check_still_runs_begins_no_turn_beside_it(hub, repo):  # noqa: F811
    """ВО9: «Пауза» and «Продолжить» pressed while the judge still read the last turn - «Продолжить» began the next
    turn at once, beside the check: its note knew nothing of what the check would say, and the check's own way on
    met a busy chat. Now no turn of the goal begins while the end of its last one is worked through: the one asked
    for begins when that is over, if the check itself has begun none."""
    started_up(hub)
    referee = use(hub, Cloudy("judge", [verdict("INCOMPLETE", ["в README нет строки о запуске"], "Допиши README"),
                                        verdict("ACHIEVED")]))  # fmt: skip
    worker = use(hub, Gated("agent", ["Пробую.", "Дописал README."]))
    pid, conv = chat_with_project(hub, repo, worker)
    assert hub.patch(f"/v1/projects/{pid}", json={"cloud_ok": True}).status_code == 200  # the judge is a cloud model
    url = f"/v1/conversations/{conv}/goal"
    referee.gate.clear()
    set_goal(hub, conv, judge_model_id="judge/m",
             criteria=[{"command": "exit 0"}, {"rule": "В README сказано, как запускать"}])  # fmt: skip
    wait(referee.waiting.is_set)  # the first turn is over, its check is with the judge
    assert hub.post(f"{url}/pause").status_code == 202
    assert hub.post(f"{url}/resume").json()["goal"]["status"] == "active"
    time.sleep(1.0)
    assert len(worker.prompts) == 1 and goal(hub, conv)["checking"]  # no turn beside the check
    referee.gate.set()
    done = settled(hub, conv, "achieved", "blocked", "budget", "paused")
    assert [(c["route"], c["turn"]) for c in done["checks"]] == [("continue", 1), ("achieved", 2)]
    assert note_kinds(hub, conv) == ["start", "continuation"] and len(worker.prompts) == 2
    assert "THE JUDGE SAYS: Допиши README" in hub_note(worker.prompts[1])


# --- the audit of internal errors, part 1 (step 1.5): a file written turn after turn is not a dead end ---


def test_a_file_written_turn_after_turn_is_looked_into_once_and_the_work_stays(hub, repo):  # noqa: F811
    """ВО7 (the user's word, question 2): one criterion whose output differs each time, and a worker that adds to
    work.txt every turn - usual work on a goal. The third turn was an investigation, and the check after the next
    turn stopped the goal: in «Песочница» the files went back to the goal's start by themselves and work.txt was
    gone. Now the file is looked into once, the goal goes on, and the work stays where it is."""

    def adds(n):
        text = "".join(f"строка {i}\n" for i in range(1, n + 1))
        return [("write_file", {"project": "proj", "path": "work.txt", "content": text})]

    script = [adds(1), "Записал.", adds(2), "Записал.", adds(3), "Записал.", "Причина: работа ещё не закончена.",
              adds(4), "Записал.", adds(5), "Записал.", WRITE, "Готово."]  # fmt: skip
    worker = use(hub, Gated("agent", script))
    pid, conv = chat_with_project(hub, repo, worker, mode="sandbox")
    differs = shell("if (Test-Path done.txt) { exit 0 } else { Get-Content work.txt; exit 1 }",
                    "test -f done.txt || { cat work.txt; exit 1; }")  # fmt: skip
    set_goal(hub, conv, criteria=[{"command": differs}])
    done = settled(hub, conv, "achieved", "blocked")
    routes = [c["route"] for c in done["checks"]]
    assert routes == ["continue", "continue", "investigate", "investigated", "continue", "continue", "achieved"], routes
    assert "work.txt" in done["checks"][2]["detail"]
    copy = hub.app.state.chat.sandboxes / conv / pid
    assert (copy / "work.txt").read_text(encoding="utf-8").count("строка") == 5 and (copy / "done.txt").exists()
