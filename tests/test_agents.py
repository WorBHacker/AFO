"""The hub's own agents (stage 5.3, D16): profiles with versions, runs with their role, tools, rights and limits, the
GPU queue, stopping, and going on after a restart."""

import asyncio
import json
import shutil
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from hub import agents, checks, shellwords, store
from hub import projects as projects_module
from hub import sandbox as sandbox_module
from hub.chat import Limits
from hub.gateway.base import Model, ProviderError, StreamEvent
from hub.gateway.openai_compat import OpenAICompatProvider
from tests.conftest import run_git
from tests.test_changes import edit, wait
from tests.test_commands import shell
from tests.test_tools import ToolProvider, hub  # noqa: F401 - the hub fixture

INSTRUCTIONS = "Правь аккуратно, по одному файлу."


def register(hub, provider, name="fake", locality="local", prices=None):  # noqa: F811 - the fixture's name
    provider.name = name
    provider.models = [Model(f"{name}/echo", name, "echo", "Echo", locality, {}, prices or {})]
    hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    return provider


def profile(hub, **fields):  # noqa: F811
    body = {"name": "Правщик", "instructions": INSTRUCTIONS, "model_id": "fake/echo", "mode": "ask",
            "tools": ["read_file", "edit_file"], "project_ids": [], "max_steps": 10, **fields}  # fmt: skip
    response = hub.post("/v1/agents", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def run_of(hub, run_id):  # noqa: F811
    return hub.get(f"/v1/runs/{run_id}").json()


def ended(hub, run_id, timeout=20.0):  # noqa: F811
    return wait(lambda: (r := run_of(hub, run_id))["status"] in ("done", "error", "cancelled") and r, timeout)


def test_profiles_are_checked_and_versioned(hub, repo):  # noqa: F811
    register(hub, ToolProvider([]))
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    made = profile(hub, project_ids=[pid])
    assert made["version"] == 1 and made["tools"] == ["read_file", "edit_file"] and made["project_ids"] == [pid]
    bad = {"name": "x", "model_id": "fake/echo"}
    wrong = [({"name": " "}, "должно быть имя"), ({"model_id": "nope/x"}, "модели nope/x нет"),
             ({"model_id": "claude-code/default"}, "агент сам по себе"), ({"tools": ["rm"]}, "инструменты: rm"),
             ({"mode": "root"}, "режим «root»"), ({"max_steps": 0}, "шагов"),
             ({"project_ids": ["ghost"]}, "проекта «ghost» нет"), ({"budget_usd": -1}, "положительное"),
             ({"name": "Правщик"}, "уже есть")]  # fmt: skip
    for change, error in wrong:
        response = hub.post("/v1/agents", json={**bad, **change})
        assert response.status_code == 422 and error in response.json()["detail"], (change, response.text)
    changed = hub.put(f"/v1/agents/{made['id']}", json={**made, "instructions": "Только тесты.", "max_steps": 5})
    assert changed.json()["version"] == 2
    versions = hub.get(f"/v1/agents/{made['id']}/versions").json()["versions"]
    assert [(v["version"], v["instructions"]) for v in versions] == [(2, "Только тесты."), (1, INSTRUCTIONS)]
    assert hub.get("/v1/agents").json()["tools"][:2] == ["list_files", "read_file"]
    assert hub.delete(f"/v1/agents/{made['id']}").status_code == 204
    assert hub.get(f"/v1/agents/{made['id']}").status_code == 404


def test_an_agent_outlives_a_project_that_was_removed(hub, repo):  # noqa: F811
    """The agents' audit, #7: a profile keeps its projects as a list of ids, and removing a project left its id
    there. The agent could then neither be run («project not found») nor saved («unknown project») - and the window
    had no box to untick, the project being gone from its list. Now a profile is read without the projects that are
    no more: it runs with the rest and is saved as it is shown. A project named in the request itself is still
    checked."""
    provider = register(hub, ToolProvider([]))
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    made = profile(hub, project_ids=[pid])
    assert hub.delete(f"/v1/projects/{pid}").status_code == 204

    read = hub.get(f"/v1/agents/{made['id']}").json()
    assert read["project_ids"] == []  # the old code: [pid]
    assert hub.get("/v1/agents").json()["agents"][0]["project_ids"] == []
    started = hub.post(f"/v1/agents/{made['id']}/runs", json={"task": "Скажи привет"})
    assert started.status_code == 201, started.text  # the old code: 404, «project not found»
    assert ended(hub, started.json()["id"])["status"] == "done" and len(provider.calls) == 1
    saved = hub.put(f"/v1/agents/{made['id']}", json={**read, "instructions": "Коротко."})
    assert saved.status_code == 200 and saved.json()["version"] == 2, saved.text
    assert hub.post("/v1/runs/autonomous", json={
        "goal": "Скажи привет", "profile_id": made["id"], "autonomy": "free"}).status_code == 201  # fmt: skip

    # what the request itself names is checked as before
    assert hub.post(f"/v1/agents/{made['id']}/runs", json={"task": "x", "project_ids": [pid]}).status_code == 404
    assert hub.put(f"/v1/agents/{made['id']}", json={**read, "project_ids": [pid]}).status_code == 422


def test_a_run_works_within_its_profile(hub, repo):  # noqa: F811
    provider = register(hub, ToolProvider([[{"id": "w1", "name": "edit_file", "input": edit()}]]))
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    made = profile(hub, project_ids=[pid])
    started = hub.post(f"/v1/agents/{made['id']}/runs", json={"task": "Поправь приветствие в src/app.py"})
    assert started.status_code == 201
    run_id = started.json()["id"]
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]
    assert asked["conversation_id"] == run_id and run_of(hub, run_id)["shown_status"] == "waiting"
    hub.post(f"/v1/approvals/{asked['id']}", json={"allow": True})
    run = ended(hub, run_id)
    # its steps are its turns of tools, as its limit counts them (A10); the old code: 2 - its requests
    assert run["status"] == "done" and run["steps"] == 1 and run["profile_version"] == 1
    assert (repo / "src" / "app.py").read_text(encoding="utf-8").startswith("print('привет')")

    sent_tools = [t["name"] for t in provider.calls[0][1]]
    assert sent_tools == ["read_file", "edit_file"]  # the profile's tools only, fixed for the run
    first_prompt = provider.calls[0][0]
    assert first_prompt[0] == {"role": "user", "content": "Поправь приветствие в src/app.py"}
    assert "<agent_role>\nYou are the agent «Правщик»" in first_prompt[1]["content"]
    chat = hub.get(f"/v1/conversations/{run_id}").json()
    assert chat["title"].startswith("Правщик: Поправь приветствие")
    feed = [e["type"] for e in hub.get("/v1/feed", params={"types": "run.started,run.finished"}).json()["events"]]
    assert feed == ["run.finished", "run.started"]
    assert hub.get("/v1/runs").json()["runs"][0]["id"] == run_id


def test_the_limits_of_a_run(hub, repo):  # noqa: F811
    looping = [[{"id": f"r{n}", "name": "read_file", "input": {"project": "proj", "path": "README.md"}}]
               for n in range(10)]  # fmt: skip
    register(hub, ToolProvider(looping))
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    made = profile(hub, project_ids=[pid], max_steps=2)
    run = ended(hub, hub.post(f"/v1/agents/{made['id']}/runs", json={"task": "читай"}).json()["id"])
    assert run["status"] == "error" and run["detail"] == "the step limit (2) was reached"

    paid = register(hub, ToolProvider(looping), name="paid", prices={"input": 1000.0, "output": 1000.0})
    budgeted = profile(hub, name="Дорогой", model_id="paid/echo", project_ids=[pid], budget_usd=0.01)
    run = ended(hub, hub.post(f"/v1/agents/{budgeted['id']}/runs", json={"task": "читай"}).json()["id"])
    assert run["status"] == "error" and "budget ($0.01) was reached" in run["detail"] and run["cost_usd"] > 0.01
    assert len(paid.calls) == 1  # stopped after the step that crossed it

    # the time limit, straight through the chat's loop: a deadline already gone stops it after its first step
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    hub.put(f"/v1/conversations/{conv}/projects", json={"project_ids": [pid]})
    ends = []

    async def go():
        async def record(outcome):
            ends.append(outcome)

        await hub.app.state.chat.start(conv, "fake/echo", "читай", limits=Limits(deadline=time.monotonic() - 1),
                                       on_end=record)  # fmt: skip

    hub.portal.call(go)
    wait(lambda: ends)
    assert ends[0].status == "error" and "time limit" in ends[0].detail


def test_a_runs_money_is_what_its_requests_cost_even_when_its_end_was_not_written(hub, repo):  # noqa: F811
    """The agents' audit, A10: a run's money was written only at its end - its requests' costs were in the usage table
    from the first step. The hub killed before that end, the run went on after the restart with its budget whole and
    spent it again. Now what it spent is read from the usage table (the judge's checks are not the task's)."""
    looping = [[{"id": f"r{n}", "name": "read_file", "input": {"project": "proj", "path": "README.md"}}]
               for n in range(20)]  # fmt: skip
    paid = register(hub, ToolProvider(looping), name="paid", prices={"input": 1000.0, "output": 1000.0})
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    made = profile(hub, name="Дорогой", model_id="paid/echo", project_ids=[pid], budget_usd=0.03)
    run_id = hub.post(f"/v1/agents/{made['id']}/runs", json={"task": "читай"}).json()["id"]
    run = ended(hub, run_id)
    assert run["status"] == "error" and "budget ($0.03) was reached" in run["detail"]
    spent, asked = run["cost_usd"], len(paid.calls)
    assert spent == pytest.approx(0.036)  # three steps of $0.012

    def judged(conn):  # the judge's look at it: its own row, not the task's money
        store.record_usage(conn, client_id=None, conversation_id=run_id, message_id=None, model_id="paid/echo",
                           usage={"input_tokens": 100, "output_tokens": 10}, cost_usd=0.5,
                           meta={"purpose": "judge"})  # fmt: skip

    def killed_before_its_end(conn):  # as a hub killed before the run's end was written
        conn.execute("UPDATE agent_runs SET status = 'running', cost_usd = 0, ended_at = NULL"
                     " WHERE conversation_id = ?", (run_id,))  # fmt: skip

    hub.app.state.db.call(judged)
    hub.app.state.db.call(killed_before_its_end)
    assert hub.portal.call(hub.app.state.agents.start) == [run_id]
    run = ended(hub, run_id)
    assert len(paid.calls) == asked  # the old code: it went on and spent its budget again
    assert run["status"] == "error" and "budget ($0.03) was reached at $0.0360" in run["detail"], run["detail"]
    assert run["cost_usd"] == pytest.approx(spent)  # the judge's $0.5 is not in it


def test_waiting_for_the_person_is_not_the_tasks_time(hub, repo):  # noqa: F811
    """The agents' audit, #9: a task's deadline was one moment ahead of its start, looked at after each step - the
    time it waited for the person moved nothing. The agent asked, the person answered an hour later, and the next
    step ended the task: «the task's time limit was reached». Now a card, a question and a pause are the person's
    time: here the card waits longer than the task has left, and the task goes on to its end."""
    register(hub, ToolProvider([[{"id": "w1", "name": "edit_file", "input": edit()}]]))
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    hub.put(f"/v1/conversations/{conv}/projects", json={"project_ids": [pid]})
    ends = []

    async def go():
        async def record(outcome):
            ends.append(outcome)

        await hub.app.state.chat.start(conv, "fake/echo", "правь", limits=Limits(deadline=time.monotonic() + 1.5),
                                       on_end=record)  # fmt: skip

    hub.portal.call(go)
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]
    time.sleep(2.0)  # the person thinks for longer than the task has left
    assert hub.post(f"/v1/approvals/{asked['id']}", json={"allow": False}).status_code == 200
    wait(lambda: ends)
    assert ends[0].status == "done", ends[0].detail  # the old code: error, «the task's time limit was reached»
    assert ends[0].waited >= 2.0 and ends[0].seconds - ends[0].waited < 1.5

    # an agent's run keeps how long it worked, the wait left out - and its minutes are the whole task's: a run that
    # has worked its minutes through (its rounds, its launches before a restart) does not begin again
    worker = register(hub, ToolProvider([[{"id": "w2", "name": "edit_file", "input": edit()}]]), name="worker")
    made = profile(hub, model_id="worker/echo", project_ids=[pid], max_minutes=1)
    began = time.monotonic()
    run_id = hub.post(f"/v1/agents/{made['id']}/runs", json={"task": "правь"}).json()["id"]
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]
    time.sleep(1.2)
    hub.post(f"/v1/approvals/{asked['id']}", json={"allow": False})
    run = ended(hub, run_id)
    assert run["status"] == "done" and 0 < run["seconds"] <= time.monotonic() - began - 1.2

    def worked_through(conn):  # as the hub's stop left it: under way, its minute spent
        again = agents.create_run(conn, agents.get_profile(conn, made["id"]), "ещё", [pid])
        conn.execute("UPDATE agent_runs SET status = 'running', seconds = 60.5 WHERE conversation_id = ?", (again,))
        return again

    again = hub.app.state.db.call(worked_through)
    asked_before = len(worker.calls)
    assert again in hub.portal.call(hub.app.state.agents.start)
    run = ended(hub, again)
    assert (run["status"], run["detail"]) == ("error", "the task's time limit was reached; give it more time or a "
                                              "narrower task")  # fmt: skip
    assert len(worker.calls) == asked_before  # nothing was asked of its model


class Calls:
    """An OpenAI-compatible server on this computer, its one model «coder»: its first answer calls a tool (`call`),
    the next ones say «Готово.»; each request's body is kept."""

    def __init__(self, call: dict) -> None:
        self.bodies: list[dict] = []
        served = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"  # the end of a stream is the closed connection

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
                served.bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                if len(served.bodies) == 1:
                    asked = {"index": 0, "id": "call_1", "type": "function",
                             "function": {"name": call["name"], "arguments": json.dumps(call["input"])}}  # fmt: skip
                    chunks = [{"choices": [{"index": 0, "delta": {"tool_calls": [asked]}}]},
                              {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]}]  # fmt: skip
                else:
                    chunks = [{"choices": [{"index": 0, "delta": {"content": "Готово."}}]},
                              {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}]  # fmt: skip
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(("".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n").encode())

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def test_a_tasks_wait_at_the_cards_gate_is_not_its_time(hub, repo):  # noqa: F811
    """«Доделки» П2 (problem 155), as a goal's turn after ВО101: an agent's task waited at the graphics card's gate -
    the Studio filming - while no model worked, and the wait went into its time limit: the task's next step ended it,
    «the task's time limit was reached», and the wait was written into its minutes. The model is a real
    OpenAI-compatible server on this computer, behind the card's gate as llama-swap is (hub/server.py); the task has
    2.5 s of its minute left, the card is held 3.5 s."""
    state = hub.app.state
    served = Calls({"name": "read_file", "input": {"project": "proj", "path": "README.md"}})
    try:
        worker = OpenAICompatProvider("swap", served.url)
        worker.gate, worker.gate_words = state.card.gate, state.card.words
        worker.asking, worker.answering = state.card.asking, state.card.answering
        state.gateway.register(worker)
        hub.portal.call(state.gateway.sync_catalog)
        pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
        made = profile(hub, model_id="swap/coder", project_ids=[pid], tools=["read_file"], max_minutes=1)

        def worked_most_of_its_minute(conn):  # as a restart leaves it: under way, 57.5 s of its minute worked
            run_id = agents.create_run(conn, agents.get_profile(conn, made["id"]), "читай", [pid])
            conn.execute("UPDATE agent_runs SET status = 'running', seconds = 57.5 WHERE conversation_id = ?",
                         (run_id,))  # fmt: skip
            return run_id

        run_id = state.db.call(worked_most_of_its_minute)
        hub.portal.call(lambda: state.card.take("film", chats=True))
        try:
            assert run_id in hub.portal.call(state.agents.start)
            wait(lambda: state.card.asked.get("agent"))  # its request waits at the gate
            time.sleep(3.5)
            assert served.bodies == [] and run_of(hub, run_id)["status"] == "running"
        finally:
            hub.portal.call(state.card.give, "film")
        run = ended(hub, run_id)
        assert (run["status"], run["detail"]) == ("done", None), run  # the old code: error, «time limit was reached»
        assert len(served.bodies) == 2 and run["seconds"] < 57.5 + 2.5, run["seconds"]
    finally:
        served.close()


def test_local_runs_queue_for_the_gpu_and_can_be_stopped(hub, repo):  # noqa: F811
    register(hub, ToolProvider([[{"id": "w1", "name": "edit_file", "input": edit()}]]))
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    made = profile(hub, project_ids=[pid])
    first = hub.post(f"/v1/agents/{made['id']}/runs", json={"task": "первая"}).json()["id"]
    wait(lambda: hub.get("/v1/approvals").json()["approvals"])  # the first holds the GPU, waiting for the user
    second = hub.post(f"/v1/agents/{made['id']}/runs", json={"task": "вторая"}).json()["id"]
    time.sleep(0.3)
    assert run_of(hub, second)["status"] == "queued"  # one local model at a time
    assert hub.post(f"/v1/runs/{second}/cancel").json() == {"cancelled": True}
    assert ended(hub, second)["status"] == "cancelled"
    assert [m["role"] for m in hub.get(f"/v1/conversations/{second}").json()["messages"]] == []  # it never began
    assert hub.post(f"/v1/runs/{first}/cancel").json() == {"cancelled": True}
    assert ended(hub, first)["status"] == "cancelled"
    assert hub.get("/v1/approvals").json()["approvals"] == []  # its open request closed with it


def test_a_cloud_agent_and_a_local_only_project(hub, repo):  # noqa: F811
    register(hub, ToolProvider([]), name="cloudy", locality="cloud")
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]  # local-only by default (D10)
    made = profile(hub, model_id="cloudy/echo", project_ids=[pid])
    refused = hub.post(f"/v1/agents/{made['id']}/runs", json={"task": "посмотри"})
    assert refused.status_code == 422 and "only local models may see it (D10)" in refused.json()["detail"]


def test_a_run_goes_on_after_the_hub_restarts(hub, repo):  # noqa: F811
    provider = register(hub, ToolProvider([]))
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    made = profile(hub, project_ids=[pid])

    def interrupted(conn):  # as if the hub had stopped in the middle of it
        db_profile = agents.get_profile(conn, made["id"])
        run_id = agents.create_run(conn, db_profile, "долгая задача", [pid])
        conn.execute("UPDATE agent_runs SET status = 'running' WHERE conversation_id = ?", (run_id,))
        return run_id

    run_id = hub.app.state.db.call(interrupted)
    assert hub.portal.call(hub.app.state.agents.start) == [run_id]
    run = ended(hub, run_id)
    assert run["status"] == "done"
    assert provider.calls[0][0][0]["content"] == agents.RESUMED
    started = hub.get("/v1/feed", params={"types": "run.started"}).json()["events"][0]
    assert started["payload"]["resumed"] is True
    asyncio.run(asyncio.sleep(0))


# --- a coordinator (stage 6.4, D20) ---


def delegate(agent, task, call_id="d1"):
    return {"id": call_id, "name": "delegate_task", "input": {"agent": agent, "task": task}}


def test_a_coordinator_gives_a_task_and_gets_the_answer(hub, repo):  # noqa: F811
    provider = register(hub, ToolProvider([[delegate("Писатель", "Напиши одно слово")]]))
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    profile(hub, name="Писатель", instructions="Пишешь коротко.\nВторая строка не видна координатору.",
            tools=["read_file"], project_ids=[pid])  # fmt: skip
    boss = profile(hub, name="Координатор", instructions="Делишь задачу.", tools=["delegate_task", "read_file"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай дело"}).json()["id"]
    run = ended(hub, run_id)
    assert run["status"] == "done"  # both local: the coordinator gave up the GPU while it waited (no deadlock)
    role = provider.calls[0][0][1]["content"]
    assert "Agents you can give tasks to with delegate_task:\n- Писатель: Пишешь коротко." in role
    assert "Вторая строка" not in role and "- Координатор" not in role
    (child,) = [r for r in hub.get("/v1/runs").json()["runs"] if r["parent_run"] == run_id]
    assert child["status"] == "done" and child["profile_name"] == "Писатель" and child["parent_name"] == "Координатор"
    assert child["task"] == "Напиши одно слово"
    results = [b for m in hub.get(f"/v1/conversations/{run_id}").json()["messages"] if m["role"] == "tool"
               for b in m["content"]]  # fmt: skip
    assert results[0]["output"] == "agent «Писатель» finished. Its answer:\nГотово" and results[0]["error"] is False


def test_one_level_only_and_unknown_agents(hub, repo):  # noqa: F811
    register(hub, ToolProvider([[delegate("Никто", "x")], [delegate("Помощник", "x", "d2")],
                                [delegate("Координатор", "x", "d3")]]))  # fmt: skip
    profile(hub, name="Помощник", tools=["delegate_task"])
    boss = profile(hub, name="Координатор", tools=["delegate_task"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    assert ended(hub, run_id)["status"] == "done"
    results = [b["output"] for m in hub.get(f"/v1/conversations/{run_id}").json()["messages"] if m["role"] == "tool"
               for b in m["content"]]  # fmt: skip
    assert results[0].startswith("no agent 'Никто'; the agents are: Координатор, Помощник")
    (child,) = [r for r in hub.get("/v1/runs").json()["runs"] if r["parent_run"] == run_id]
    child_results = [b["output"] for m in hub.get(f"/v1/conversations/{child['id']}").json()["messages"]
                     if m["role"] == "tool" for b in m["content"]]  # fmt: skip
    assert child_results == ["you are a sub-agent yourself: you cannot give tasks further (one level, D20)"]


def test_all_tools_by_default_means_no_delegation(hub):  # noqa: F811
    provider = register(hub, ToolProvider([]))
    plain = profile(hub, name="Обычный", tools=[])
    ended(hub, hub.post(f"/v1/agents/{plain['id']}/runs", json={"task": "x"}).json()["id"])
    names = [t["name"] for t in provider.calls[0][1]]
    assert "delegate_task" not in names and "delegate_tasks" not in names and "web_fetch" in names
    assert "run_command" not in names and "read_file" not in names  # no projects: no project tools (2026-10-28)
    assert len(names) == len(set(names))  # one definition per name
    listing = hub.get("/v1/agents").json()  # (A7) the window is told the basic set, to show it for []
    assert listing["default_tools"] == agents.DEFAULT_TOOLS and "delegate_tasks" in listing["tools"]
    assert "delegate_tasks" not in listing["default_tools"]


def test_stopping_the_coordinator_stops_its_sub_run(hub, repo):  # noqa: F811
    register(
        hub, ToolProvider([[delegate("Правщик", "Поправь")], [{"id": "w1", "name": "edit_file", "input": edit()}]])
    )
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    profile(hub, name="Правщик", tools=["edit_file"], project_ids=[pid])
    boss = profile(hub, name="Координатор", tools=["delegate_task"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]  # the sub-agent waits for the user
    (child,) = [r for r in hub.get("/v1/runs").json()["runs"] if r["parent_run"] == run_id]
    assert asked["conversation_id"] == child["id"] and child["shown_status"] == "waiting"
    hub.post(f"/v1/runs/{run_id}/cancel")
    assert ended(hub, child["id"])["status"] == "cancelled"
    assert ended(hub, run_id)["status"] == "cancelled"
    assert hub.get("/v1/approvals").json()["approvals"] == []


# --- a coordinator's batch (stage 16.1, D50) ---


def _first_text(messages):
    content = messages[0]["content"]
    return content if isinstance(content, str) else "".join(b.get("text", "") for b in content)


class ByTask:
    """Answers by the run's task, its first message: the coordinator's asks for tools as scripted; any other is a
    worker's - it works for `pause` seconds (stopping when asked) and answers; «зациклись» calls a tool forever. Who
    worked when is recorded. `edits` / `work`: what a worker's task (its first line) does with a tool at the start of
    each round - the first message, then each word of the hub after a check (16.3)."""

    def __init__(self, name, locality, scripts, pause=0.3, refs=("echo",), edits=None, work=None, prices=None):
        self.name = name
        self.scripts = {task: list(steps) for task, steps in scripts.items()}
        self.work = {k: [{"name": "edit_file", "input": v}] for k, v in (edits or {}).items()}
        self.work |= {k: list(v) for k, v in (work or {}).items()}
        self.pause = pause
        self.calls = []  # (model_ref, messages, tools) per request
        self.active = self.peak = 0
        self.started = []  # (model_ref, task) in the order the workers began
        self.models = [Model(f"{name}/{ref}", name, ref, ref.title(), locality, {}, prices or {}) for ref in refs]

    async def list_models(self):
        return self.models

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
        task = _first_text(messages)
        self.calls.append((model_ref, messages, tools))
        usage = {"input_tokens": 10, "output_tokens": 2}
        steps = self.scripts.get(task)
        if steps:
            yield StreamEvent("content", "Делю. ")
            yield StreamEvent("end", usage=usage, stop_reason="tool_use", tool_calls=steps.pop(0))
            return
        if steps is None and "зациклись" in task:
            yield StreamEvent("end", usage=usage, stop_reason="tool_use",
                              tool_calls=[{"id": f"n{len(self.calls)}", "name": "nothing", "input": {}}])  # fmt: skip
            return
        planned = self.work.get(task.splitlines()[0])
        fresh = [m for m in messages if m["role"] != "system"][-1]["role"] == "user"  # a round begins
        if steps is None and planned and fresh:
            call = {"id": f"e{len(self.calls)}", **planned.pop(0)}
            yield StreamEvent("end", usage=usage, stop_reason="tool_use", tool_calls=[call])
            return
        if steps is None:
            self.active += 1
            self.peak = max(self.peak, self.active)
            self.started.append((model_ref, task))
            try:
                until = time.monotonic() + self.pause
                while time.monotonic() < until and not cancel.is_set():
                    await asyncio.sleep(0.02)
            finally:
                self.active -= 1
        yield StreamEvent("content", f"ответ: {task.splitlines()[0][:40]}" if steps is None else "Итог готов")
        yield StreamEvent("end", usage=usage, stop_reason="end_turn")


def plug(hub, provider):  # noqa: F811
    hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    return provider


def batch(*tasks, call_id="b1"):
    """(task_id, agent, prompt[, dependencies[, criteria]]) each."""
    return {"id": call_id, "name": "delegate_tasks", "input": {"tasks": [
        {"task_id": t[0], "agent_profile": t[1], "prompt": t[2], **({"dependencies": t[3]} if len(t) > 3 else {}),
         **({"criteria": t[4]} if len(t) > 4 else {})} for t in tasks]}}  # fmt: skip


def outputs(hub, run_id):  # noqa: F811
    return [b for m in hub.get(f"/v1/conversations/{run_id}").json()["messages"] if m["role"] == "tool"
            for b in m["content"]]  # fmt: skip


def test_a_batch_runs_cloud_tasks_at_once_and_a_dependent_after_them(hub):  # noqa: F811
    provider = plug(hub, ByTask("cloudy", "cloud", {"Сделай дело": [[batch(
        ("a", "Писатель", "Напиши введение"), ("b", "Читатель", "Прочти план"),
        ("c", "Ревьюер", "Сведи всё", ["a", "b"]))]]}))  # fmt: skip
    for name in ("Писатель", "Читатель", "Ревьюер"):
        profile(hub, name=name, instructions=f"{name} делает своё.", model_id="cloudy/echo", tools=[])
    boss = profile(hub, name="Координатор", model_id="cloudy/echo", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай дело"}).json()["id"]
    assert ended(hub, run_id)["status"] == "done"
    role = provider.calls[0][1][1]["content"]
    assert "Agents you can give tasks to with delegate_tasks:\n" in role and "- Ревьюер: Ревьюер делает" in role
    assert provider.peak == 2  # a and b at once (cloud), c after both
    assert sorted(t for _, t in provider.started[:2]) == ["Напиши введение", "Прочти план"]
    reviewer = provider.started[2][1]
    assert reviewer.startswith("Сведи всё\n\n") and "[a] «Писатель»:\nответ: Напиши введение" in reviewer
    assert "[b] «Читатель»:\nответ: Прочти план" in reviewer  # what the tasks it waited for found
    (board,) = outputs(hub, run_id)
    assert board["error"] is False and board["output"].startswith("3 tasks: 3 done.")
    assert "[c] «Ревьюер» — done. Answer:\nответ: Сведи всё" in board["output"]
    tasks = hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]
    assert [(t["task_id"], t["agent"], t["status"], t["dependencies"]) for t in tasks] == [
        ("a", "Писатель", "done", []), ("b", "Читатель", "done", []), ("c", "Ревьюер", "done", ["a", "b"])]  # fmt: skip
    children = {r["id"]: r for r in hub.get("/v1/runs").json()["runs"] if r["parent_run"] == run_id}
    assert {t["run_id"] for t in tasks} == set(children) and tasks[0]["answer"] == "ответ: Напиши введение"


def test_a_batch_is_checked_before_anything_starts(hub):  # noqa: F811
    nine = [(f"t{n}", "Писатель", "x") for n in range(9)]
    wrong = [
        (batch(), "`tasks`: a list of 1 to 8 tasks"),
        (batch(*nine), "`tasks`: a list of 1 to 8 tasks"),
        (batch(("a b", "Писатель", "x")), "task_id 'a b': 1 to 40 letters, digits, - or _"),
        (batch(("a", "Писатель", " ")), "task 'a' needs `agent_profile` and `prompt`"),
        (batch(("a", "Писатель", "x"), ("a", "Писатель", "y")), "task_id 'a' is used twice"),
        (batch(("a", "Писатель", "x", ["z"])), "task 'a' depends on 'z', which is not in this batch"),
        (batch(("a", "Писатель", "x", ["b"]), ("b", "Писатель", "y", ["a"])),
         "the tasks wait for each other in a circle: a, b"),
        (batch(("a", "Писатель", "x", ["a"])), "the tasks wait for each other in a circle: a"),
        (batch(("a", "Никто", "x")), "no agent 'Никто'; the agents are: Координатор, Писатель"),
    ]  # fmt: skip
    plug(hub, ByTask("fake", "local", {"Сделай": [[dict(call, id=f"c{n}")] for n, (call, _) in enumerate(wrong)]}))
    profile(hub, name="Писатель", tools=[])
    boss = profile(hub, name="Координатор", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    assert ended(hub, run_id)["status"] == "done"
    said = outputs(hub, run_id)
    assert [(b["output"], b["error"]) for b in said] == [(error, True) for _, error in wrong]
    assert [r for r in hub.get("/v1/runs").json()["runs"] if r["parent_run"] == run_id] == []  # nothing began
    assert hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"] == []


def test_a_failed_task_skips_the_tasks_after_it(hub):  # noqa: F811
    tasks = batch(("a", "Зацикленный", "зациклись"), ("b", "Писатель", "Напиши"), ("c", "Ревьюер", "Сведи", ["a"]))
    plug(hub, ByTask("cloudy", "cloud", {"Сделай дело": [[tasks]]}))
    profile(hub, name="Зацикленный", model_id="cloudy/echo", tools=[], max_steps=1)
    for name in ("Писатель", "Ревьюер"):
        profile(hub, name=name, model_id="cloudy/echo", tools=[])
    boss = profile(hub, name="Координатор", model_id="cloudy/echo", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай дело"}).json()["id"]
    assert ended(hub, run_id)["status"] == "done"
    tasks = {t["task_id"]: t for t in hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]}
    assert (tasks["a"]["status"], tasks["a"]["detail"]) == ("failed", "the step limit (1) was reached")
    assert tasks["b"]["status"] == "done"  # it did not wait for a
    assert (tasks["c"]["status"], tasks["c"]["detail"], tasks["c"]["run_id"]) == ("skipped", "a failed", None)
    (board,) = outputs(hub, run_id)
    assert board["error"] is True and board["output"].startswith("3 tasks: 1 done, 1 failed, 1 skipped.")
    assert "[c] «Ревьюер» — skipped: a failed" in board["output"]


def test_the_windows_board_says_why_a_task_ended_in_the_windows_language(hub):  # noqa: F811
    """63.4г (DirectorIssues, problem 54; Ю2): under a task's status the window's board showed the hub's `detail` as
    it is written for the coordinator's model - «the step limit (1) was reached», «a failed» in a Russian window. The
    board of a real batch through the window's rows: the hub's own phrases in the window's language - Russian, and
    English when the window is English -, the coordinator's model reading what it read before. A phrase inside a
    phrase is said too; what a model, a command or a program said inside one, and a text that is none of the hub's
    phrases, stay as they were said."""
    from app.ui.tasks_view import board_rows

    tasks = batch(("a", "Зацикленный", "зациклись"), ("b", "Писатель", "Напиши"), ("c", "Ревьюер", "Сведи", ["a"]))
    plug(hub, ByTask("cloudy", "cloud", {"Сделай дело": [[tasks]]}))
    profile(hub, name="Зацикленный", model_id="cloudy/echo", tools=[], max_steps=1)
    for name in ("Писатель", "Ревьюер"):
        profile(hub, name=name, model_id="cloudy/echo", tools=[])
    boss = profile(hub, name="Координатор", model_id="cloudy/echo", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай дело"}).json()["id"]
    assert ended(hub, run_id)["status"] == "done"
    listed = hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]
    rows = {row["id"]: row for row in board_rows(listed, {})}
    assert (rows["a"]["statusText"], rows["a"]["detail"]) == ("не удалась", "предел шагов (1) исчерпан")
    assert (rows["c"]["statusText"], rows["c"]["detail"]) == ("пропущена", "a — не удалась")
    assert rows["b"]["detail"] == ""
    (board,) = outputs(hub, run_id)  # the model's own reading: the hub's words, as they were
    assert "[c] «Ревьюер» — skipped: a failed" in board["output"]

    from common import i18n, task_words

    said = {  # every phrase the hub makes, filled as the hub fills it
        task_words.NOT_BEGUN: "хаб перезапустился раньше, чем задача началась",
        task_words.UNCHECKED: "хаб перезапустился до проверки задачи: теперь её никто не проверит",
        task_words.CHAT_DELETED: "её чат удалён",
        task_words.AGENT_GONE.format(agent="Писатель"): "её агент «Писатель» удалён",
        task_words.SANDBOX.format(error="файл занят"): (
            "её копия проекта не собралась из того, что оставили задачи перед ней: файл занят"),
        task_words.LIMIT.format(limit=task_words.BUDGET.format(budget="0.02", spent="0.0240")): (
            "проверка не пройдена, и бюджет задачи ($0.02) исчерпан на $0.0240"),
        task_words.LIMIT.format(limit=task_words.TIME_LIMIT): (
            "проверка не пройдена, и время задачи вышло: дайте ей больше времени или задачу поуже"),
        task_words.NOT_PASSED.format(rounds=3, short="criterion 1: exit code 1; criterion 2: no such file"): (
            "проверка не пройдена и после 3-го круга: criterion 1: exit code 1; criterion 2: no such file"),
        task_words.NOT_PASSED.format(rounds=3, short="INCOMPLETE"): (
            "проверка не пройдена и после 3-го круга: не дотянула"),
        task_words.RUN_FAILED.format(short=task_words.NO_PASS): (
            "её работа кончилась ошибкой, и проверка не пройдена: проверка не пройдена"),
        task_words.RUN_FAILED_WHY.format(failed="the server is overloaded (503)", short="criterion 1: x"): (
            "её работа кончилась ошибкой (the server is overloaded (503)), и проверка не пройдена: criterion 1: x"),
        task_words.INTERNAL: "внутренняя ошибка хаба",
        "a failed; b-2 was skipped; c_3 was cancelled; d needs a person": (
            "a — не удалась; b-2 — пропущена; c_3 — отменена; d — ждёт человека"),
        "модель молчит": "модель молчит",  # not the hub's phrase: as it was said
        "a failed; and then the disk was full": "a failed; and then the disk was full",
        "закончил без отчёта": "закончил без отчёта",
        "": "",
    }  # fmt: skip
    assert {detail: task_words.shown(detail) for detail in said} == said
    i18n.set_language("en")  # an English window: English words - the window's, by its catalogue
    assert task_words.shown(task_words.AGENT_GONE.format(agent="Writer")) == "its agent «Writer» was deleted"
    assert task_words.shown("a failed; b was skipped") == "a failed; b was skipped"
    assert task_words.shown(task_words.LIMIT.format(limit=task_words.STEP_LIMIT.format(steps=40))) == (
        "the check did not pass, and the step limit (40) is used up")  # fmt: skip


def test_local_tasks_take_the_gpu_one_at_a_time_grouped_by_model(hub):  # noqa: F811
    tasks = batch(("x", "Первый", "x"), ("y", "Второй", "y"), ("z", "Третий", "z"))
    provider = plug(hub, ByTask("fake", "local", {"Сделай дело": [[tasks]]}, pause=0.1, refs=("echo", "other")))
    profile(hub, name="Первый", tools=[])
    profile(hub, name="Второй", model_id="fake/other", tools=[])
    profile(hub, name="Третий", tools=[])
    boss = profile(hub, name="Координатор", tools=["delegate_tasks"])  # local too: it gives up the GPU meanwhile
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай дело"}).json()["id"]
    assert ended(hub, run_id)["status"] == "done"
    assert provider.peak == 1  # one model on the GPU at a time
    assert provider.started == [("echo", "x"), ("echo", "z"), ("other", "y")]  # llama-swap loads «other» once


def test_stopping_the_coordinator_stops_the_whole_batch(hub):  # noqa: F811
    provider = plug(hub, ByTask("cloudy", "cloud", {"Сделай дело": [[batch(
        ("a", "Писатель", "долго"), ("b", "Ревьюер", "потом", ["a"]))]]}, pause=30))  # fmt: skip
    for name in ("Писатель", "Ревьюер"):
        profile(hub, name=name, model_id="cloudy/echo", tools=[])
    boss = profile(hub, name="Координатор", model_id="cloudy/echo", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай дело"}).json()["id"]
    wait(lambda: provider.active == 1)
    hub.post(f"/v1/runs/{run_id}/cancel")
    assert ended(hub, run_id)["status"] == "cancelled"
    tasks = {t["task_id"]: t for t in hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]}
    assert tasks["a"]["status"] == "cancelled" and ended(hub, tasks["a"]["run_id"])["status"] == "cancelled"
    assert (tasks["b"]["status"], tasks["b"]["run_id"]) == ("cancelled", None)  # it never began


@pytest.mark.parametrize("in_time", [True, False])
def test_a_batch_task_whose_chat_is_deleted_is_cancelled_on_the_board(hub, in_time):  # noqa: F811
    """«Стабилизация» portion 9, step 2 (the audit of 2026-11-10, set aside by the user): the user deletes the chat
    of a batch's task while it works. Deleting the chat let go of the board row's `run_id` (ON DELETE SET NULL), and
    the run's end, looking for its row by that `run_id`, found none: the row stood «running» for ever, under a
    coordinator that had long finished. Now it is «cancelled», saying its chat was deleted - whether the run ended
    before its chat went (step 1 waits for it) or not (`in_time` False: the wait over at once)."""
    provider = plug(hub, ByTask("cloudy", "cloud", {"Сделай дело": [[batch(
        ("a", "Писатель", "долго"), ("b", "Читатель", "быстро"))]]}, pause=30))  # fmt: skip
    profile(hub, name="Писатель", model_id="cloudy/echo", tools=[])
    profile(hub, name="Читатель", model_id="cloudy/echo", tools=[])
    boss = profile(hub, name="Координатор", model_id="cloudy/echo", tools=["delegate_tasks"])
    if not in_time:
        hub.app.state.chat.end_wait_s = 0
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай дело"}).json()["id"]
    wait(lambda: provider.active == 2)
    tasks = {t["task_id"]: t for t in hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]}
    assert hub.delete(f"/v1/conversations/{tasks['a']['run_id']}").status_code == 204
    hub.post(f"/v1/runs/{tasks['b']['run_id']}/cancel")  # b ends too: the coordinator is not kept waiting 30 s
    assert ended(hub, run_id)["status"] == "done"
    tasks = {t["task_id"]: t for t in hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]}
    assert (tasks["a"]["status"], tasks["a"]["detail"]) == ("cancelled", "its chat was deleted"), tasks["a"]
    assert tasks["b"]["status"] == "cancelled"


def test_writing_tasks_work_in_sandboxes_and_the_user_applies_them_all(hub, repo):  # noqa: F811
    """16.2 (D50): a task that may write gets a sandbox of its own (the project stays as it is); the task after it
    starts from what it left; the board names the changes; «Применить всё» puts them onto the project in order."""
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-q", "-m", "second")
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    tasks = batch(("a", "Правщик", "Поправь a"), ("b", "Правщик", "Поправь b", ["a"]), ("r", "Читатель", "Прочти"))
    plug(hub, ByTask("fake", "local", {"Сделай дело": [[tasks]]}, pause=0.05, edits={
        "Поправь a": edit(old="print('hi')", new="print('a')"),
        "Поправь b": edit(old="print('a')", new="print('b')")}))  # b can only make its edit on a's result  # fmt: skip
    profile(hub, name="Правщик", tools=["read_file", "edit_file"], project_ids=[pid])
    profile(hub, name="Читатель", tools=["read_file"], project_ids=[pid], mode="read_only")
    boss = profile(hub, name="Координатор", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай дело"}).json()["id"]
    assert ended(hub, run_id)["status"] == "done"
    board = {t["task_id"]: t for t in hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]}
    shown = {k: (t["status"], t["sandbox"]) for k, t in board.items()}  # the reader writes nothing: no copy
    assert shown == {"a": ("done", True), "b": ("done", True), "r": ("done", False)}
    assert hub.get("/v1/approvals").json()["approvals"] == []  # the edits went into the copies unasked
    assert (repo / "src" / "app.py").read_text(encoding="utf-8") == "print('hi')\nprint('new line')\n"  # untouched
    own = hub.get(f"/v1/conversations/{board['b']['run_id']}/sandbox").json()["projects"][0]
    assert [(f["path"], f["status"]) for f in own["files"]] == [("src/app.py", "changed")]
    assert "-print('a')" in own["diff"] and "+print('b')" in own["diff"]  # b's diff is only its own
    (said,) = outputs(hub, run_id)
    assert "[b] «Правщик» — done." in said["output"]
    assert agents.WAITING_CHANGES + "«proj»: src/app.py" in said["output"]
    waiting = hub.get(f"/v1/conversations/{run_id}/sandbox").json()["tasks"]
    assert [(t["task_id"], [f["path"] for p in t["projects"] for f in p["files"]]) for t in waiting] == [
        ("a", ["src/app.py"]), ("b", ["src/app.py"])]  # fmt: skip
    applied = hub.post(f"/v1/runs/{run_id}/tasks/apply").json()["applied"]
    assert [(x["task_id"], x["files"], x["conflicts"]) for x in applied] == [
        ("a", ["src/app.py"], []), ("b", ["src/app.py"], [])]  # fmt: skip
    assert (repo / "src" / "app.py").read_text(encoding="utf-8") == "print('b')\nprint('new line')\n"
    assert hub.get(f"/v1/conversations/{run_id}/sandbox").json()["tasks"] == []  # the copies went
    assert hub.post(f"/v1/runs/{run_id}/tasks/apply").json()["applied"] == []


def test_the_user_applies_only_the_tasks_files_ticked(hub, repo):  # noqa: F811
    """17.1 (D51): «Применить выбранные» at a coordinator - per task and project, the files ticked; what is not
    ticked stays in its task's sandbox. A file a task does not have stops it all before anything is written."""
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-q", "-m", "second")  # the project's own new line is not next to a's edit then
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    plug(hub, ByTask("fake", "local", {"Сделай": [[batch(("a", "Правщик", "Правь a"), ("c", "Правщик", "Правь c"))]]},
                     pause=0.05, edits={"Правь a": edit(old="print('hi')", new="print('a')"),
                                        "Правь c": edit(path="README.md", old="# Проект", new="# C")}))  # fmt: skip
    profile(hub, name="Правщик", tools=["edit_file"], project_ids=[pid])
    boss = profile(hub, name="Координатор", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    assert ended(hub, run_id)["status"] == "done"
    url = f"/v1/runs/{run_id}/tasks/apply"
    wrong = hub.post(url, json={"files": {"a": {pid: ["src/app.py"]}, "c": {pid: ["nope.md"]}}})
    assert wrong.status_code == 409 and "nope.md" in wrong.json()["detail"]
    assert (repo / "src" / "app.py").read_text(encoding="utf-8").startswith("print('hi')")  # a did not go either
    applied = hub.post(url, json={"files": {"a": {pid: ["src/app.py"]}}}).json()["applied"]
    assert [(x["task_id"], x["files"], x["kept"]) for x in applied] == [("a", ["src/app.py"], [])]
    assert (repo / "src" / "app.py").read_text(encoding="utf-8").startswith("print('a')")
    assert (repo / "README.md").read_text(encoding="utf-8") == "# Проект\n"
    waiting = hub.get(f"/v1/conversations/{run_id}/sandbox").json()["tasks"]
    assert [t["task_id"] for t in waiting] == ["c"]  # c's file waits in its copy
    assert [x["task_id"] for x in hub.post(url).json()["applied"]] == ["c"]
    assert (repo / "README.md").read_text(encoding="utf-8") == "# C\n"


def test_a_tasks_files_git_does_not_see_are_listed_taken_by_a_tick_and_counted(hub, repo):  # noqa: F811
    """The audit of internal errors, ВО116: the files git does not see in a coordinator's task copies (what a build
    left in build/, an .env) were shown nowhere, «Применить всё» never named them, the hub refused one named by its
    tick (409 «not in the sandbox»), its answer left out how many went with the copies, and a task whose copy held
    only such files was not listed at all - its copy went and the files with it, nothing said. Now they are listed
    with the task, a tick takes one, and the answer counts the ones left behind."""
    from hub import sandbox as sb
    from hub.projects import Project

    run_git(repo, "add", ".")
    run_git(repo, "commit", "-q", "-m", "second")
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    plug(hub, ByTask("fake", "local", {"Сделай": [[batch(("a", "Правщик", "Правь a"))]],
                                       "Сделай ещё": [[batch(("b", "Правщик", "Правь b"))]]}, pause=0.05,
                     edits={"Правь a": edit(old="print('hi')", new="print('a')"),
                            "Правь b": edit(path="README.md", old="# Проект", new="# B")}))  # fmt: skip
    profile(hub, name="Правщик", tools=["edit_file"], project_ids=[pid])
    boss = profile(hub, name="Координатор", tools=["delegate_tasks"])
    project = Project(pid, "proj", str(repo), "", True, "", "")

    def finished_run(task: str, report: str) -> str:
        run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": task}).json()["id"]
        assert ended(hub, run_id)["status"] == "done"
        (listed,) = hub.get(f"/v1/conversations/{run_id}/sandbox").json()["tasks"]
        copy = sb.place(hub.app.state.chat.sandboxes, listed["run_id"], project)
        (copy / "build").mkdir(exist_ok=True)
        (copy / "build" / "report.txt").write_bytes(report.encode("utf-8"))  # what the task's build left
        return run_id

    run_id = finished_run("Сделай", "отчёт")
    (listed,) = hub.get(f"/v1/conversations/{run_id}/sandbox").json()["tasks"]
    assert [h["path"] for p in listed["projects"] for h in p["hidden"]] == ["build/report.txt"]
    url = f"/v1/runs/{run_id}/tasks/apply"
    taken = hub.post(url, json={"files": {"a": {pid: ["src/app.py", "build/report.txt"]}}})
    assert taken.status_code == 200, taken.text  # the old code: 409 «not in the sandbox: build/report.txt»
    assert (repo / "build" / "report.txt").read_bytes() == "отчёт".encode()

    run_id = finished_run("Сделай ещё", "отчёт 2")
    left = hub.post(f"/v1/runs/{run_id}/tasks/apply").json()  # nothing of the hidden ticked: it goes with the copy
    assert left.get("hidden_lost") == 1, left  # the old code: not said
    assert (repo / "README.md").read_text(encoding="utf-8") == "# B\n"


def test_the_user_applies_a_tasks_hunks_ticked(hub, repo):  # noqa: F811
    """17.4 (D51): at a coordinator too - per task, project and file, the hunks ticked; the rest waits."""
    (repo / "conf.py").write_text("".join("x = 1\n" if n in (1, 20) else f"# {n}\n" for n in range(1, 21)),
                                  encoding="utf-8", newline="\n")  # fmt: skip
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-q", "-m", "conf")
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    plug(hub, ByTask("fake", "local", {"Сделай": [[batch(("a", "Правщик", "Правь"))]]}, pause=0.05,
                     edits={"Правь": edit(path="conf.py", old="x = 1", new="x = 2", replace_all=True)}))  # fmt: skip
    profile(hub, name="Правщик", tools=["edit_file"], project_ids=[pid])
    boss = profile(hub, name="Координатор", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    assert ended(hub, run_id)["status"] == "done"
    url = f"/v1/runs/{run_id}/tasks/apply"
    assert hub.post(url, json={"hunks": {"a": {pid: {"conf.py": [2]}}}}).status_code == 409  # it has two
    applied = hub.post(url, json={"hunks": {"a": {pid: {"conf.py": [1]}}}}).json()["applied"]
    assert [(x["task_id"], x["files"], x["kept"]) for x in applied] == [("a", ["conf.py"], ["conf.py"])]
    lines = (repo / "conf.py").read_text(encoding="utf-8").splitlines()
    assert (lines[0], lines[19]) == ("x = 1", "x = 2")
    waiting = hub.get(f"/v1/conversations/{run_id}/sandbox").json()["tasks"]
    assert [len(f["hunks"]) for t in waiting for p in t["projects"] for f in p["files"]] == [1]  # the first waits


def test_a_reading_task_after_a_writing_one_reads_its_result(hub, repo):  # noqa: F811
    """Live on 2026-11-05 (16.5) a reviewer that waited for two writers read the project as it was - their changes
    were in their copies - and said nothing was done. A read-only task that waits for writing ones gets a copy that
    starts from what they left, and no tool that writes or runs (even if its profile has one)."""
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    look = {"name": "read_file", "input": {"project": "proj", "path": "src/app.py"}}
    tasks = batch(("a", "Правщик", "Поправь a"), ("r", "Читатель", "Посмотри", ["a"]))
    provider = plug(hub, ByTask("fake", "local", {"Сделай": [[tasks]]}, pause=0.02, work={
        "Поправь a": [{"name": "edit_file", "input": edit(old="print('hi')", new="print('a')")}],
        "Посмотри": [look]}))  # fmt: skip
    profile(hub, name="Правщик", tools=["edit_file"], project_ids=[pid])
    profile(hub, name="Читатель", tools=["read_file", "edit_file", "run_command"], project_ids=[pid],
            mode="read_only")  # fmt: skip
    boss = profile(hub, name="Координатор", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    assert ended(hub, run_id)["status"] == "done"
    board = {t["task_id"]: t for t in hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]}
    assert board["r"]["status"] == "done" and board["r"]["sandbox"] is True
    reader = [c for c in provider.calls if _first_text(c[1]).startswith("Посмотри")]
    assert [t["name"] for t in reader[0][2]] == ["read_file"]  # it reads, and only reads
    seen = [m for m in reader[-1][1] if m["role"] == "tool"][-1]["content"]
    assert "print('a')" in seen  # a's result, not the project as it was
    assert (repo / "src" / "app.py").read_text(encoding="utf-8").startswith("print('hi')")  # untouched so far
    waiting = hub.get(f"/v1/conversations/{run_id}/sandbox").json()["tasks"]
    assert [t["task_id"] for t in waiting] == ["a"]  # the reader left nothing to apply
    assert [x["task_id"] for x in hub.post(f"/v1/runs/{run_id}/tasks/apply").json()["applied"]] == ["a"]


def test_a_task_after_two_that_clashed_is_told_of_the_conflict(hub, repo):  # noqa: F811
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    tasks = batch(("a", "Правщик", "Правь A"), ("c", "Правщик", "Правь C"), ("b", "Читатель", "Сведи", ["a", "c"]))
    provider = plug(hub, ByTask("fake", "local", {"Сделай": [[tasks]]}, pause=0.05, edits={
        "Правь A": edit(path="README.md", old="# Проект", new="# A"),
        "Правь C": edit(path="README.md", old="# Проект", new="# C")}))  # fmt: skip
    profile(hub, name="Правщик", tools=["edit_file"], project_ids=[pid])
    profile(hub, name="Читатель", tools=["read_file", "edit_file"], project_ids=[pid])
    boss = profile(hub, name="Координатор", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    assert ended(hub, run_id)["status"] == "done"
    (told,) = [t for _, t in provider.started if t.startswith("Сведи")]
    assert told.endswith(agents.CONFLICTED + "«proj»: README.md")  # it begins knowing what to mend
    b_run = next(t["run_id"] for t in hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"] if t["task_id"] == "b")
    project = hub.app.state.db.call(lambda conn: projects_module.get_project(conn, pid))
    copy = sandbox_module.place(hub.app.state.chat.sandboxes, b_run, project)
    assert "<<<<<<<" in (copy / "README.md").read_text(encoding="utf-8")


def test_the_user_throws_the_tasks_changes_away(hub, repo):  # noqa: F811
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    plug(hub, ByTask("fake", "local", {"Сделай": [[batch(("a", "Правщик", "Поправь a"))]]}, pause=0.05,
                     edits={"Поправь a": edit(old="print('hi')", new="print('a')")}))  # fmt: skip
    profile(hub, name="Правщик", tools=["edit_file"], project_ids=[pid])
    boss = profile(hub, name="Координатор", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    assert ended(hub, run_id)["status"] == "done"
    before = (repo / "src" / "app.py").read_text(encoding="utf-8")
    assert hub.post(f"/v1/runs/{run_id}/tasks/discard").json() == {"discarded": ["a"]}
    assert hub.get(f"/v1/conversations/{run_id}/sandbox").json()["tasks"] == []
    assert (repo / "src" / "app.py").read_text(encoding="utf-8") == before


# --- the architect sees what its tasks changed (stage 61.1) ---


def test_the_coordinator_reads_what_its_tasks_changed(hub, repo, monkeypatch):  # noqa: F811
    """61.1: the board shows each task's changes in short - the lines taken out and put in, none around, secrets cut;
    task_diff (given to whoever gives batches) gives them whole, one file's alone, in pieces."""
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-q", "-m", "second")
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    key = "sk-proj-" + "a1b2c3d4" * 4
    look = [{"id": "t1", "name": "task_diff", "input": {"task_id": "a"}}]
    provider = plug(hub, ByTask("fake", "local", {"Сделай": [[batch(("a", "Правщик", "Поправь a"), ("b", "Правщик",
                                                                    "Поправь b"))], look]}, pause=0.02, edits={
        "Поправь a": edit(old="print('hi')", new=f"print('{key}')"),
        "Поправь b": edit(path="README.md", old="# Проект", new="# B")}))  # fmt: skip
    profile(hub, name="Правщик", tools=["edit_file"], project_ids=[pid])
    boss = profile(hub, name="Координатор", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    assert ended(hub, run_id)["status"] == "done"
    assert "task_diff" in [t["name"] for t in provider.calls[0][2]]  # given with delegate_tasks
    said, whole = outputs(hub, run_id)
    assert agents.IN_SHORT in said["output"] and "-print('hi')" in said["output"] and "+# B" in said["output"]
    assert "+print('[REDACTED]')" in said["output"] and key not in said["output"]  # the secret is cut out
    assert "print('new line')" not in said["output"]  # no lines around a change on the board
    assert whole["error"] is False and whole["output"].startswith("Task a: its changes, characters 0-")
    assert "=== «proj» ===" in whole["output"] and " print('new line')" in whole["output"]  # whole: with them
    assert key not in whole["output"] and "README" not in whole["output"]  # a's own changes only

    def diff(**args):
        return hub.portal.call(hub.app.state.agents.task_diff, run_id, args)

    text, error = diff(task_id="b", path="README.md")
    assert not error and "-# Проект" in text and "+# B" in text
    assert diff(task_id="a", path="README.md") == ("task 'a' did not change 'README.md'; it changed: src/app.py", True)
    assert diff(task_id="zz") == ("no task 'zz' in your batches; yours: a, b", True)
    full = whole["output"].split("\n", 1)[1]
    assert diff(task_id="a", start_char=10)[0].split("\n", 1)[1] == full[10:]  # where the last piece was cut
    assert diff(task_id="a", start_char=99999)[1] is True
    monkeypatch.setattr(agents, "DIFF_PIECE", 40)
    first = diff(task_id="a")[0]
    assert first.startswith(f"Task a: its changes, characters 0-40 of {len(full)}; cut here - ask again with "
                            "start_char=40.\n") and first.endswith(full[:40])  # fmt: skip
    hub.post(f"/v1/runs/{run_id}/tasks/apply")
    assert diff(task_id="a")[0].startswith("task 'a' has no changes waiting in its copies")  # applied: gone
    secret = agents.safe_part(".env", "diff --git a/.env b/.env\n+TOKEN=x1y2z3w4v5u6\n")
    assert secret == "diff --git a/.env b/.env\n" + agents.SECRET_PART  # a file of secrets: its head only


def test_a_cloud_coordinator_is_not_shown_a_local_only_projects_changes(hub, repo):  # noqa: F811
    """D10, 61.1: a local agent worked on a local-only project - the cloud coordinator hears that it changed files,
    not what is in them."""
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]  # local-only by default (D10)
    plug(hub, ByTask("cloudy", "cloud", {"Сделай": [[batch(("a", "Правщик", "Поправь a"))]]}))
    plug(hub, ByTask("fake", "local", {}, pause=0.02, edits={"Поправь a": edit(old="print('hi')", new="print('a')")}))
    profile(hub, name="Правщик", tools=["edit_file"], project_ids=[pid])
    boss = profile(hub, name="Координатор", model_id="cloudy/echo", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    assert ended(hub, run_id)["status"] == "done"
    (said,) = outputs(hub, run_id)
    assert "[a] «Правщик» — done: it worked with «proj» - local-only (D10)" in said["output"]
    assert "print('a')" not in said["output"]
    text, error = hub.portal.call(hub.app.state.agents.task_diff, run_id, {"task_id": "a"})
    assert not error and agents.LOCAL_ONLY.format(name="proj") in text and "print" not in text


def test_a_cloud_model_is_not_told_what_a_local_only_projects_task_found(hub, repo):  # noqa: F811
    """«Стабилизация» (61.1, D10): a local agent's task of a local-only project - its answer and the names of its
    files reach no cloud model: not the cloud coordinator's board, not the prompt of a cloud task that waited for it,
    not delegate_task's result; they say how it ended. A local coordinator is told all, as before."""
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]  # local-only by default (D10)
    tell = {"id": "d1", "name": "delegate_task", "input": {"agent": "Правщик", "task": "Поправь c"}}
    cloudy = plug(hub, ByTask("cloudy", "cloud", {"Сделай": [[batch(("a", "Правщик", "Поправь a"),
                                                                    ("b", "Облачный", "Сведи", ["a"]))]],
                                                  "Поручи": [[tell]]}))  # fmt: skip
    plug(hub, ByTask("fake", "local", {"Сделай здесь": [[batch(("a", "Правщик", "Поправь снова"))]]}, pause=0.02,
                     edits={"Поправь a": edit(old="print('hi')", new="print('a')"),
                            "Поправь снова": edit(old="print('hi')", new="print('b')")}))  # fmt: skip
    profile(hub, name="Правщик", tools=["edit_file"], project_ids=[pid])
    profile(hub, name="Облачный", model_id="cloudy/echo", tools=[])
    boss = profile(hub, name="Координатор", model_id="cloudy/echo", tools=["delegate_tasks", "delegate_task"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    assert ended(hub, run_id)["status"] == "done"
    (said,) = outputs(hub, run_id)
    hidden = "[a] «Правщик» — done: " + agents.LOCAL_ANSWER.format(names="«proj»")
    assert hidden in said["output"], said["output"]
    assert "ответ: Поправь a" not in said["output"] and "src/app.py" not in said["output"]
    assert "[b] «Облачный» — done. Answer:\nответ: Сведи" in said["output"]  # its own project-less work: as before
    (prompt,) = [task for ref, task in cloudy.started if task.startswith("Сведи")]
    assert "[a] «Правщик»:\n" + agents.LOCAL_ANSWER.format(names="«proj»") in prompt and "ответ:" not in prompt
    rows = hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]
    assert rows[0]["answer"] == "ответ: Поправь a"  # the window shows it whole

    one = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Поручи"}).json()["id"]
    assert ended(hub, one)["status"] == "done"
    (said,) = outputs(hub, one)
    assert said["output"] == "agent «Правщик» finished: " + agents.LOCAL_ANSWER.format(names="«proj»")

    local_boss = profile(hub, name="Свой", tools=["delegate_tasks"])  # on fake/echo: local
    near = hub.post(f"/v1/agents/{local_boss['id']}/runs", json={"task": "Сделай здесь"}).json()["id"]
    assert ended(hub, near)["status"] == "done"
    (said,) = outputs(hub, near)
    assert "[a] «Правщик» — done. Answer:\nответ: Поправь снова" in said["output"]
    assert "src/app.py" in said["output"] and "+print('b')" in said["output"]


# --- a task's own files and model (stages 61.2, 61.3) ---


def given(*tasks, call_id="b1"):
    """A batch of tasks written whole: (task_id, agent, prompt, {more fields}) each."""
    written = [{"task_id": t[0], "agent_profile": t[1], "prompt": t[2], **(t[3] if len(t) > 3 else {})} for t in tasks]
    return {"id": call_id, "name": "delegate_tasks", "input": {"tasks": written}}


def _system(call):
    return "\n".join(m["content"] for m in call[1] if m["role"] == "system")


def test_a_task_gets_its_own_files_and_nothing_else_of_the_projects(hub, repo):  # noqa: F811
    """61.2: a task's `files` are put before its agent - from its copy, as the task it waited for left them - and the
    map of the projects and their live state are left out; a path outside a project, a file of secrets, files for an
    agent with no project are refused before anything starts."""
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    wrong = [
        (given(("a", "Правщик", "x", {"files": ["../x.py"]})), "task 'a': «../x.py» is not a path inside a project"),
        (given(("a", "Правщик", "x", {"files": [".env"]})), "task 'a': «.env» holds secrets - a model never gets it"),
        (given(("a", "Правщик", "x", {"files": ["a", "b", "c", "d"]})), "task 'a': `files` - up to 3 paths"),
        (given(("a", "Пустой", "x", {"files": ["x.py"]})),
         "task 'a' names files, but its agent «Пустой» has no project"),
    ]  # fmt: skip
    good = given(
        ("a", "Правщик", "Поправь a"),
        ("b", "Читатель", "Посмотри", {"dependencies": ["a"], "files": ["proj: src/app.py"]}),
    )
    provider = plug(hub, ByTask("fake", "local", {"Сделай": [*([dict(c, id=f"c{n}")] for n, (c, _) in
                                                                enumerate(wrong)), [good]]}, pause=0.02,
                                edits={"Поправь a": edit(old="print('hi')", new="print('a')")}))  # fmt: skip
    profile(hub, name="Правщик", tools=["edit_file"], project_ids=[pid])
    profile(hub, name="Читатель", tools=["read_file"], project_ids=[pid], mode="read_only")
    profile(hub, name="Пустой", tools=[])
    boss = profile(hub, name="Координатор", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    assert ended(hub, run_id)["status"] == "done"
    said = outputs(hub, run_id)
    assert [(b["output"], b["error"]) for b in said[:-1]] == [(error, True) for _, error in wrong]
    assert said[-1]["output"].startswith("2 tasks: 2 done.")
    writer = next(c for c in provider.calls if _first_text(c[1]).startswith("Поправь a"))
    reader = next(c for c in provider.calls if _first_text(c[1]).startswith("Посмотри"))
    assert "Projects on this computer" in _system(writer) and "<live_state" in _system(writer)  # as before
    seen = _system(reader)
    assert '<file project="proj" path="src/app.py">\n1| print(\'a\')' in seen  # from its copy: a's result
    assert "Projects on this computer" not in seen and "<live_state" not in seen  # nothing else of the projects
    assert _first_text(reader[1]).endswith(agents.FILES_NOTE + "«proj: src/app.py»")
    tasks = hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]
    assert tasks[1]["files"] == [{"project_id": pid, "path": "src/app.py", "project": "proj"}]


def test_a_task_runs_on_the_model_it_names(hub, repo):  # noqa: F811
    """61.3: a task's `model` instead of a profile for each model - its agent's role, tools and rights on it; the GPU's
    queue goes by it; a model the hub does not offer, a cloud one for a local-only project are refused before
    anything starts; the coordinator's role names the models."""
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]  # local-only by default (D10)
    wrong = [
        (given(("a", "Писатель", "x", {"model": "nope"})),
         "task 'a': no model 'nope' to run it on; the models: cloudy/echo (cloud), fake/echo (local), fake/other "
         "(local)"),
        (given(("a", "Правщик", "x", {"model": "cloudy/echo"})),
         "task 'a': proj - only local models may see it (D10), and cloudy/echo is a cloud one"),
    ]  # fmt: skip
    good = given(("x", "Писатель", "x1", {"model": "fake/other"}), ("y", "Писатель", "y1"),
                 ("z", "Писатель", "z1", {"model": "other"}))  # fmt: skip
    script = [*([dict(c, id=f"c{n}")] for n, (c, _) in enumerate(wrong)), [good]]
    provider = plug(hub, ByTask("fake", "local", {"Сделай": script}, pause=0.05, refs=("echo", "other")))
    plug(hub, ByTask("cloudy", "cloud", {}))
    profile(hub, name="Писатель", tools=[])
    profile(hub, name="Правщик", tools=["read_file"], project_ids=[pid])
    boss = profile(hub, name="Координатор", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    assert ended(hub, run_id)["status"] == "done"
    said = outputs(hub, run_id)
    assert [(b["output"], b["error"]) for b in said[:-1]] == [(error, True) for _, error in wrong]
    assert said[-1]["output"].startswith("3 tasks: 3 done.")
    assert ("Models a task of delegate_tasks may run on (`model`): cloudy/echo (cloud), fake/echo (local), "
            "fake/other (local)") in _system(provider.calls[0])  # fmt: skip
    assert provider.started == [("other", "x1"), ("other", "z1"), ("echo", "y1")]  # the GPU's queue: by the model
    tasks = {t["task_id"]: t for t in hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]}
    assert {k: (t["model_id"], t["given_model_id"]) for k, t in tasks.items()} == {
        "x": ("fake/other", "fake/other"), "y": ("fake/echo", None), "z": ("fake/other", "fake/other")}  # fmt: skip
    assert run_of(hub, tasks["x"]["run_id"])["profile_name"] == "Писатель"  # its agent, on another model


# --- a task checked before the coordinator gets it (stage 16.3, D50) ---

DONE = shell("if (Test-Path done.txt) { exit 0 } else { exit 1 }", "test -f done.txt")  # the terminal's shell (M1.7)
WRITE_DONE = {"name": "write_file", "input": {"project": "proj", "path": "done.txt", "content": "ok\n"}}


def allow_checks(hub):  # noqa: F811
    """The batch's check commands are the user's to allow (the coordinator wrote them): one card, then go."""
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]
    hub.post(f"/v1/approvals/{asked['id']}", json={"allow": True})
    return asked


def test_a_task_goes_round_after_round_until_its_check_passes(hub, repo):  # noqa: F811
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-q", "-m", "second")
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    tasks = batch(("a", "Правщик", "Сделай done.txt", [], [{"command": DONE}]), ("b", "Читатель", "Потом", ["a"]))
    provider = plug(hub, ByTask("fake", "local", {"Сделай": [[tasks]]}, pause=0.05, work={"Сделай done.txt": [
        {"name": "edit_file", "input": edit(old="print('hi')", new="print('a')")}, WRITE_DONE]}))  # fmt: skip
    profile(hub, name="Правщик", tools=["edit_file", "write_file"], project_ids=[pid])
    profile(hub, name="Читатель", tools=["read_file"], project_ids=[pid], mode="read_only")
    boss = profile(hub, name="Координатор", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    asked = allow_checks(hub)
    assert asked["conversation_id"] == run_id and DONE in asked["input"]["command"]  # before anything starts
    assert ended(hub, run_id)["status"] == "done"
    board = {t["task_id"]: t for t in hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]}
    a = board["a"]
    assert (a["status"], a["rounds"], a["verdict"]) == ("done", 2, "ACHIEVED")  # the first round fell short
    assert board["b"]["status"] == "done"  # it waited for a checked a
    told = [m for m in provider.calls if _first_text(m[1]).startswith("Сделай done.txt")]
    first = _first_text(told[0][1])
    assert "DONE WHEN (the hub checks it when you end; you cannot declare it done):" in first and DONE in first
    note = [m for m in told[-1][1] if m["role"] == "user"][-1]["content"]
    assert "round 2 of 3" in note and "CHECK OF YOUR LAST TURN: not met." in note
    assert f"`{DONE}` ended with exit code 1 (expected 0)" in note
    assert not (repo / "done.txt").exists()  # the check ran in the task's copy, not in the project
    (said,) = outputs(hub, run_id)
    assert "[a] «Правщик» — done (checked: цель достигнута: все критерии выполнены)." in said["output"]


def test_a_tasks_limits_are_the_whole_tasks_not_each_rounds(hub, repo):  # noqa: F811
    """The agents' audit, #3: each round of a task's check is a new launch of its run, and each launch got its limits
    from zero - what the rounds before it spent was counted nowhere. An agent with a budget of $0.02 and a check that
    never passes spent $0.072 over its three rounds, and so with steps. Now the limits are the task's: a launch gets
    what the earlier ones spent, and a task whose limit is used up is not given another round - a person looks."""
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-q", "-m", "second")
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    read = {"name": "read_file", "input": {"project": "proj", "path": "README.md"}}
    tasks = batch(("a", "Дорогой", "Сделай done.txt", [], [{"command": DONE}]))
    provider = plug(hub, ByTask("paid", "local", {"Сделай": [[tasks]]}, pause=0.02, work={
        "Сделай done.txt": [read, read, read]}, prices={"input": 1000.0, "output": 1000.0}))  # fmt: skip
    profile(hub, name="Дорогой", model_id="paid/echo", tools=["read_file"], project_ids=[pid], budget_usd=0.02)
    boss = profile(hub, name="Координатор", model_id="paid/echo", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    allow_checks(hub)
    assert ended(hub, run_id)["status"] == "done"
    (a,) = hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]
    asked = [m for m in provider.calls if _first_text(m[1]).startswith("Сделай done.txt")]
    # a round: a file read, then its answer - 12 tokens each at $0.001 a token; the old code: three rounds, $0.072
    assert len(asked) == 2 and run_of(hub, a["run_id"])["cost_usd"] == pytest.approx(0.024)
    assert (a["status"], a["rounds"]) == ("escalated", 1)
    assert a["detail"] == "the check did not pass, and the task's budget ($0.02) was reached at $0.0240"

    # the same with steps: one step a round, a limit of two - the third round is not begun
    stepping = plug(hub, ByTask("fake", "local", {"Шагай": [[batch(
        ("s", "Шагающий", "Сделай done.txt", [], [{"command": DONE}]))]]}, pause=0.02, work={
            "Сделай done.txt": [read, read, read]}))  # fmt: skip
    profile(hub, name="Шагающий", tools=["read_file"], project_ids=[pid], max_steps=2)
    walker = profile(hub, name="Второй координатор", tools=["delegate_tasks"])
    second = hub.post(f"/v1/agents/{walker['id']}/runs", json={"task": "Шагай"}).json()["id"]
    allow_checks(hub)
    assert ended(hub, second)["status"] == "done"
    (s,) = hub.get(f"/v1/runs/{second}/tasks").json()["tasks"]
    assert (s["status"], s["rounds"]) == ("escalated", 2)
    assert s["detail"] == "the check did not pass, and the step limit (2) was reached"
    assert len([m for m in stepping.calls if _first_text(m[1]).startswith("Сделай done.txt")]) == 4


def test_a_projects_own_checks_run_in_a_tasks_copy_unasked(hub, repo):  # noqa: F811
    """61.4: {"checks": true} - the commands the hub found by the project's files (here ruff of its own environment);
    one card for the batch, then the check runs in the copy round after round, and the task's agent runs it there
    itself with no card; a project with no checks the hub knows is refused before anything starts."""
    scripts = repo / ".venv" / shellwords.ENVIRONMENT  # Scripts, a Mac's bin (M1.7)
    scripts.mkdir(parents=True)
    ruff = shellwords.program(scripts, "ruff")
    shutil.copy2(Path(sys.executable).parent / ruff.name, ruff)
    (repo / "pyproject.toml").write_text("[tool.ruff]\nline-length = 100\n", encoding="utf-8", newline="\n")
    with (repo / ".gitignore").open("a", encoding="utf-8", newline="\n") as ignored:
        ignored.write(".venv/\n")
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-q", "-m", "ruff")
    (check,) = checks.found(repo)
    assert check == f"{shellwords.call(ruff)} check ."
    other = repo.parent / "other"
    other.mkdir()
    run_git(other, "init", "-q", "-b", "main")
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    oid = hub.post("/v1/projects", json={"path": str(other)}).json()["id"]
    wrong = given(("a", "Чужой", "x", {"criteria": [{"checks": True}]}), call_id="b0")
    tasks = given(("a", "Правщик", "Сделай чисто", {"criteria": [{"checks": True}]}),
                  ("b", "Правщик", "Проверь сам", {"criteria": [{"checks": True, "project": "proj"}]}))  # fmt: skip
    provider = plug(hub, ByTask("fake", "local", {"Сделай": [[wrong], [tasks]]}, pause=0.02, work={
        "Сделай чисто": [{"name": "edit_file", "input": edit(old="print('hi')", new="import os\nprint('a')")},
                         {"name": "edit_file", "input": edit(old="import os\n", new="")}],
        "Проверь сам": [{"name": "run_command", "input": {"project": "proj", "command": check}}]}))  # fmt: skip
    profile(hub, name="Правщик", tools=["edit_file", "run_command"], project_ids=[pid])
    profile(hub, name="Чужой", tools=["edit_file"], project_ids=[oid])
    boss = profile(hub, name="Координатор", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    asked = allow_checks(hub)  # the batch's one card
    assert asked["input"]["command"] == check and "may run it there itself" in asked["input"]["purpose"]
    assert ended(hub, run_id, timeout=60)["status"] == "done"  # nothing else was asked: no card waits
    refused, said = outputs(hub, run_id)
    assert refused["error"] and refused["output"].startswith("task 'a': the hub found no checks of «other» it can run")
    board = {t["task_id"]: t for t in hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]}
    assert (board["a"]["status"], board["a"]["rounds"]) == ("done", 2)  # the unused import failed round 1
    assert [c["command"] for c in board["a"]["criteria"]] == [check]
    assert (board["b"]["status"], board["b"]["rounds"]) == ("done", 1)
    mine = [c[1] for c in provider.calls if _first_text(c[1]).startswith("Проверь сам")]
    ran = [m for messages in mine for m in messages if m["role"] == "tool"]
    assert "All checks passed!" in ran[-1]["content"]  # its own run of the check, in its copy, with no card
    assert hub.get("/v1/approvals").json()["approvals"] == []
    assert said["output"].startswith("2 tasks: 2 done.")
    assert hub.app.state.chat.checks == {}  # forgotten with the batch


def test_a_task_that_never_passes_needs_a_person(hub, repo):  # noqa: F811
    """A task whose check never passes needs a person after its rounds; the one that waited for it is skipped.
    Criteria in words with no model to judge them refuse the batch before anything starts («Стабилизация», 61.9) -
    it used to run and end «проверить некому»; so does a judge that may not see the task's projects (D10)."""
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    worded = batch(("a", "Правщик", "Не делай", [], [{"command": DONE}]),
                   ("w", "Правщик", "Словами", [], [{"rule": "В README есть раздел «Запуск»"}]),
                   call_id="b0")  # fmt: skip
    tasks = batch(("a", "Правщик", "Не делай", [], [{"command": DONE}]), ("b", "Читатель", "Потом", ["a"]))
    plug(hub, ByTask("fake", "local", {"Сделай": [[worded], [tasks]]}, pause=0.02))
    writer = profile(hub, name="Правщик", tools=["edit_file"], project_ids=[pid])
    profile(hub, name="Читатель", tools=["read_file"], project_ids=[pid], mode="read_only")
    boss = profile(hub, name="Координатор", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    allow_checks(hub)
    assert ended(hub, run_id, timeout=60)["status"] == "done"
    board = {t["task_id"]: t for t in hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]}
    assert set(board) == {"a", "b"}  # nothing of the refused batch ran
    a = board["a"]
    assert (a["status"], a["rounds"], a["verdict"]) == ("escalated", 3, "INCOMPLETE")
    assert a["detail"].startswith("not passed after 3 rounds: criterion 1:")
    assert (board["b"]["status"], board["b"]["detail"]) == ("skipped", "a needs a person")
    refused, said = outputs(hub, run_id)
    assert refused["error"] is True, refused
    assert refused["output"].startswith("nothing started: the criteria in words of 'w' need a model to check them")
    assert said["output"].startswith("2 tasks: 1 escalated, 1 skipped.") and said["error"] is True
    plug(hub, ByTask("sky", "cloud", {}))
    roles = {"model_id": "", "settings": {"roles": {"judge": "sky/echo"}}}
    assert hub.put("/v1/model_settings", json=roles).status_code == 200

    def ready(conn):
        task = {"task_id": "w", "criteria": [{"kind": "semantic", "rule": "готово", "n": 1}]}
        agents._judge_ready(conn, [task], {"w": agents.get_profile(conn, writer["id"])})

    with pytest.raises(agents.AgentError, match=r"its criteria in words cannot be checked: the judge «.*» is a cloud"):
        hub.app.state.db.call(ready)


def test_the_checks_of_a_batch_are_the_users_to_allow(hub, repo):  # noqa: F811
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    wrong = batch(("a", "Правщик", "x", [], [{"command": "git push origin main"}]), call_id="b0")
    tasks = batch(("a", "Правщик", "x", [], [{"command": DONE}]))
    plug(hub, ByTask("fake", "local", {"Сделай": [[wrong], [tasks]]}, pause=0.02))
    profile(hub, name="Правщик", tools=["edit_file"], project_ids=[pid])
    boss = profile(hub, name="Координатор", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]
    hub.post(f"/v1/approvals/{asked['id']}", json={"allow": False, "comment": "не сейчас"})
    assert ended(hub, run_id)["status"] == "done"
    first, second = outputs(hub, run_id)
    assert first["output"].startswith("task 'a': criterion 1: «git push origin main» changes things")
    assert second["output"].startswith("nothing started: the checks' commands were not allowed") and second["error"]
    assert "не сейчас" in second["output"]
    assert hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"] == []  # nothing began


class Breaking(ByTask):
    """A ByTask whose worker of «Сломайся» fails at the provider: its run ends with an error."""

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
        if _first_text(messages).startswith("Сломайся"):
            self.calls.append((model_ref, messages, tools))
            raise ProviderError("the server is overloaded (503)")
        async for event in super().stream_chat(model_ref, messages, effort, cancel, tools):
            yield event


def test_a_task_the_person_stopped_stays_stopped_and_a_failed_one_is_checked_once(hub, repo):  # noqa: F811
    """«План исправлений мелочей» A1: the run of a task with criteria ended - the board wrote it «cancelled» or
    «failed» - and `_rounds` checked it anyway: the check wrote «checking» over it and the run began again with the
    hub's round note. A task the person stopped is stopped now; a failed one is checked once, and if the check does not
    pass a person looks - with no new round."""
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    tasks = batch(("a", "Правщик", "Долго", [], [{"command": DONE}]))
    provider = plug(hub, Breaking("fake", "local", {"Сделай": [[tasks]], "Ломай": [[batch(
        ("f", "Правщик", "Сломайся", [], [{"command": DONE}]))]]}, pause=30))  # fmt: skip
    profile(hub, name="Правщик", tools=["edit_file"], project_ids=[pid])
    boss = profile(hub, name="Координатор", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    allow_checks(hub)
    wait(lambda: provider.active == 1)
    (working,) = hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]
    provider.pause = 0.02  # a round the old code began again would not keep the test waiting
    assert hub.post(f"/v1/runs/{working['run_id']}/cancel").json() == {"cancelled": True}
    assert ended(hub, run_id, timeout=60)["status"] == "done"
    (a,) = hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]
    asked = [c for c in provider.calls if _first_text(c[1]).startswith("Долго")]
    assert len(asked) == 1, [m for c in asked[1:] for m in c[1] if m["role"] == "user"][-1:]  # no round note
    assert (a["status"], a["run_status"]) == ("cancelled", "cancelled")

    second = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Ломай"}).json()["id"]
    allow_checks(hub)
    assert ended(hub, second, timeout=60)["status"] == "done"
    (f,) = hub.get(f"/v1/runs/{second}/tasks").json()["tasks"]
    assert len([c for c in provider.calls if _first_text(c[1]).startswith("Сломайся")]) == 1  # checked once
    assert (f["status"], f["rounds"], f["verdict"]) == ("escalated", 1, "INCOMPLETE")
    assert f["detail"].startswith("its run failed (the server is overloaded (503)), and its check did not pass:")


# --- the board in the window, and the money a batch keeps first (stage 16.4, D50) ---


def test_the_board_says_what_the_window_shows_and_tells_it_live(hub, repo, monkeypatch):  # noqa: F811
    told = []
    real = hub.app.state.bus.publish

    async def record(kind, payload, *args, **kwargs):
        if kind == "run.tasks":
            told.append(payload)
        return await real(kind, payload, *args, **kwargs)

    monkeypatch.setattr(hub.app.state.bus, "publish", record)
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    command = {"name": "run_command", "input": {"project": "proj", "command": "git log -1"}}  # not of SAFE_COMMANDS
    tasks = batch(("a", "Правщик", "Запусти"), ("r", "Читатель", "Прочти", ["a"]))
    plug(hub, ByTask("fake", "local", {"Сделай": [[tasks]]}, pause=0.02, work={"Запусти": [command]}))
    profile(hub, name="Правщик", tools=["run_command"], project_ids=[pid])
    profile(hub, name="Читатель", tools=["read_file"], project_ids=[pid], mode="read_only")
    boss = profile(hub, name="Координатор", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]  # a command in its copy: asked
    waiting = {t["task_id"]: t for t in hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]}
    assert (waiting["a"]["status"], waiting["a"]["waiting"], waiting["a"]["run_status"]) == ("running", True, "running")
    assert asked["conversation_id"] == waiting["a"]["run_id"] and waiting["r"]["status"] == "pending"
    hub.post(f"/v1/approvals/{asked['id']}", json={"allow": True})
    assert ended(hub, run_id)["status"] == "done"
    a = hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"][0]
    assert (a["model_id"], a["steps"], a["cost_usd"], a["run_status"], a["waiting"]) == ("fake/echo", 1, 0.0, "done",
                                                                                        False)  # fmt: skip
    assert told and {t["run_id"] for t in told} == {run_id}  # the window hears each change of the board
    assert len(told) >= 5  # saved, a running, a done, r running, r done


def test_a_batch_keeps_money_for_its_paid_tasks_first(hub):  # noqa: F811
    """D12 checks a budget by what is spent; four cloud tasks at once could go over it together - so a batch keeps
    each paid task's own budget (or RESERVE_USD) out of what its budgets have left, before anything starts."""
    first, second = batch(("a", "Дорогой", "x"), ("b", "Дорогой", "y")), batch(("c", "Дорогой", "z"), call_id="b2")
    plug(hub, ByTask("paid", "cloud", {"Сделай": [[first], [second]]}, pause=0.02, prices={"input": 1.0,
                                                                                         "output": 1.0}))  # fmt: skip
    assert hub.put("/v1/budgets", json={"scope": "provider", "provider": "paid", "period": "month", "hard_usd": 1.0,
                                        "hard_action": "block"}).status_code == 200  # fmt: skip
    profile(hub, name="Дорогой", model_id="paid/echo", tools=[], budget_usd=0.6)
    boss = profile(hub, name="Координатор", model_id="paid/echo", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    assert ended(hub, run_id)["status"] == "done"
    refused, went = outputs(hub, run_id)
    assert refused["error"] and refused["output"].startswith(
        "nothing started: the batch's paid tasks may spend up to $1.20 under the budget «paid · month» - $1.00 of "
        "$1.00 is left")  # fmt: skip
    assert went["output"].startswith("1 task: 1 done.")  # one fits
    assert [t["task_id"] for t in hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]] == ["c"]


def test_tasks_not_begun_when_the_hub_stopped_are_cancelled(hub):  # noqa: F811
    plug(hub, ByTask("fake", "local", {}))
    made = profile(hub, name="Координатор", tools=["delegate_tasks"])

    def interrupted(conn):  # a batch whose second task had not begun when the hub stopped, its third was checked
        run_id = agents.create_run(conn, agents.get_profile(conn, made["id"]), "Сделай", [])
        conn.execute("UPDATE agent_runs SET status = 'done' WHERE conversation_id = ?", (run_id,))
        agents.save_batch(conn, run_id, [
            {"task_id": "a", "agent_profile": "Координатор", "prompt": "x", "dependencies": []},
            {"task_id": "b", "agent_profile": "Координатор", "prompt": "y", "dependencies": ["a"]},
            {"task_id": "c", "agent_profile": "Координатор", "prompt": "z", "dependencies": [],
             "criteria": [{"kind": "semantic", "rule": "готово", "n": 1}]}])  # fmt: skip
        conn.execute("UPDATE delegated_tasks SET status = 'done', answer = 'ok' WHERE task_id = 'a'")
        conn.execute("UPDATE delegated_tasks SET status = 'checking' WHERE task_id = 'c'")
        return run_id

    run_id = hub.app.state.db.call(interrupted)
    hub.portal.call(hub.app.state.agents.start)
    tasks = hub.get(f"/v1/runs/{run_id}/tasks").json()["tasks"]
    assert [(t["task_id"], t["status"], t["detail"]) for t in tasks] == [
        ("a", "done", None), ("b", "cancelled", "the hub restarted before it began"),
        ("c", "escalated", agents.UNCHECKED)]  # nobody checks it now: a person looks  # fmt: skip
    assert tasks[2]["criteria"] == [{"kind": "semantic", "rule": "готово", "n": 1}]
    assert hub.get("/v1/runs/nope/tasks").status_code == 404


def _stopped_in_a_batch(hub, boss_profile, writer_profile, *, checked=True):  # noqa: F811
    """As if the hub had stopped while the coordinator waited for its batch: a done, b running, c (after a and b) not
    begun, d being checked."""

    def interrupted(conn):
        boss = agents.create_run(conn, agents.get_profile(conn, boss_profile["id"]), "Сделай", [])
        conn.execute("UPDATE agent_runs SET status = 'running' WHERE conversation_id = ?", (boss,))
        store.add_message(conn, boss, "user", [{"type": "text", "text": "Сделай"}])
        call = {"type": "tool_call", "id": "b1", "name": "delegate_tasks", "input": {"tasks": []}}
        store.add_message(conn, boss, "assistant", [{"type": "text", "text": "Делю. "}, call])
        writer = agents.get_profile(conn, writer_profile["id"])
        rows = [
            {"task_id": "a", "agent_profile": "Писатель", "prompt": "Готово раньше", "dependencies": []},
            {"task_id": "b", "agent_profile": "Писатель", "prompt": "Работай b", "dependencies": []},
            {"task_id": "c", "agent_profile": "Писатель", "prompt": "Потом c", "dependencies": ["a", "b"]},
        ]
        if checked:
            rows.append({"task_id": "d", "agent_profile": "Писатель", "prompt": "Проверяли d", "dependencies": [],
                         "criteria": [{"kind": "semantic", "rule": "готово", "n": 1}]})  # fmt: skip
        agents.save_batch(conn, boss, rows)
        conn.execute("UPDATE delegated_tasks SET status = 'done', answer = 'раньше' WHERE task_id = 'a'")
        b_run = agents.create_run(conn, writer, "Работай b", [], parent_run=boss)
        store.add_message(conn, b_run, "user", [{"type": "text", "text": "Работай b"}])
        conn.execute("UPDATE agent_runs SET status = 'running' WHERE conversation_id = ?", (b_run,))
        conn.execute("UPDATE delegated_tasks SET status = 'running', run_id = ?, started_at = ? WHERE task_id = 'b'",
                     (b_run, "2026-11-20T10:00:00.000Z"))  # fmt: skip
        if checked:
            d_run = agents.create_run(conn, writer, "Проверяли d", [], parent_run=boss)
            conn.execute("UPDATE agent_runs SET status = 'done' WHERE conversation_id = ?", (d_run,))
            conn.execute("UPDATE delegated_tasks SET status = 'checking', run_id = ?, rounds = 1 WHERE task_id = 'd'",
                         (d_run,))  # fmt: skip
        return boss, b_run

    return hub.app.state.db.call(interrupted)


def test_a_task_whose_answer_the_hub_did_not_store_is_not_given_again(hub, repo):  # noqa: F811
    """The agents' audit, #5, the other way the same thing happened: the hub was killed (or cut its stop short) after
    the sub-run had ended and before its answer was stored as the coordinator's call's result. The coordinator went on
    with «not run: the turn was interrupted» for that call and gave the task again. Now the open call is answered with
    what its sub-run ended with; and a coordinator stopped while it waits for a sub-run after a restart is stopped
    with it."""
    provider = register(hub, ToolProvider([[delegate("Писатель", "Напиши одно слово")]]))
    profile(hub, name="Писатель", tools=[])
    boss = profile(hub, name="Координатор", tools=["delegate_task"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай дело"}).json()["id"]
    assert ended(hub, run_id)["status"] == "done"
    (child,) = [r for r in hub.get("/v1/runs").json()["runs"] if r["parent_run"] == run_id]

    def killed_before_the_answer(conn, child_status="done"):
        last = conn.execute("SELECT MAX(seq) FROM messages WHERE conversation_id = ? AND role = 'tool'",
                            (run_id,)).fetchone()[0]  # fmt: skip
        conn.execute("DELETE FROM messages WHERE conversation_id = ? AND seq >= ?", (run_id, last))
        conn.execute("UPDATE agent_runs SET status = 'running', ended_at = NULL WHERE conversation_id = ?", (run_id,))
        conn.execute("UPDATE agent_runs SET status = ? WHERE conversation_id = ?", (child_status, child["id"]))

    hub.app.state.db.call(killed_before_the_answer)
    asked = len(provider.calls)
    assert hub.portal.call(hub.app.state.agents.start) == [run_id]
    assert ended(hub, run_id)["status"] == "done"
    (said,) = outputs(hub, run_id)
    assert (said["id"], said["error"]) == ("d1", False)
    assert said["output"] == "agent «Писатель» finished. Its answer:\nГотово"  # the old code: no stored answer
    assert len(provider.calls) == asked + 1  # the coordinator alone went on; nothing was given again
    assert len([r for r in hub.get("/v1/runs").json()["runs"] if r["parent_run"] == run_id]) == 1

    # stopped while it waits for its sub-run after a restart: both end stopped
    hub.app.state.db.call(lambda conn: killed_before_the_answer(conn, "running"))
    waiting = register(hub, ByTask("slow", "local", {}, pause=30), name="slow")
    hub.app.state.db.call(lambda conn: conn.execute(
        "UPDATE agent_runs SET model_id = 'slow/echo' WHERE conversation_id = ?", (child["id"],)))  # fmt: skip
    assert set(hub.portal.call(hub.app.state.agents.start)) == {run_id, child["id"]}
    wait(lambda: waiting.active == 1)
    assert hub.post(f"/v1/runs/{run_id}/cancel").status_code == 202
    assert ended(hub, child["id"])["status"] == "cancelled" and ended(hub, run_id)["status"] == "cancelled"
    assert hub.app.state.agents._resumed == {} and hub.app.state.agents._ended == {}


def sqlites_clock_behind(hub) -> None:  # noqa: F811
    """SQLite's own clock a second behind Python's. On Windows it steps by up to 15.6 ms and stands behind by as much;
    a second - for the tests not to hang on how fast the computer is."""

    def behind(form, _when):
        assert form == "%Y-%m-%dT%H:%M:%fZ"  # the schema's column defaults
        late = datetime.now(UTC) - timedelta(seconds=1)
        return late.isoformat(timespec="milliseconds").replace("+00:00", "Z")

    hub.app.state.db.call(lambda conn: conn.create_function("strftime", 2, behind))


def test_a_sub_run_is_found_after_a_restart_though_sqlites_clock_is_behind(hub, repo):  # noqa: F811
    """The CI of the Mac branch, 2026-12-13, on Windows: after the restart the coordinator's call had no answer. Its
    sub-run is looked for among the runs made after the call's message, and the two times came from two clocks: the
    message's from Python's, the run's from SQLite's own (the column's default) - a sub-run begun at once was «made
    before» the call. Not found, its task could be given again."""
    sqlites_clock_behind(hub)
    provider = register(hub, ToolProvider([[delegate("Писатель", "Напиши одно слово")]]))
    profile(hub, name="Писатель", tools=[])
    boss = profile(hub, name="Координатор", tools=["delegate_task"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай дело"}).json()["id"]
    assert ended(hub, run_id)["status"] == "done"

    def killed_before_the_answer(conn):
        last = conn.execute("SELECT MAX(seq) FROM messages WHERE conversation_id = ? AND role = 'tool'",
                            (run_id,)).fetchone()[0]  # fmt: skip
        conn.execute("DELETE FROM messages WHERE conversation_id = ? AND seq >= ?", (run_id, last))
        conn.execute("UPDATE agent_runs SET status = 'running', ended_at = NULL WHERE conversation_id = ?", (run_id,))

    hub.app.state.db.call(killed_before_the_answer)
    asked = len(provider.calls)
    assert hub.portal.call(hub.app.state.agents.start) == [run_id]
    assert ended(hub, run_id)["status"] == "done"
    assert [(b["id"], b["error"], b["output"]) for b in outputs(hub, run_id)] == [
        ("d1", False, "agent «Писатель» finished. Its answer:\nГотово")]  # fmt: skip
    assert len(provider.calls) == asked + 1  # the coordinator alone went on; nothing was given again


def test_a_runs_first_write_is_the_judges_to_see_though_sqlites_clock_is_behind(hub, tmp_path):  # noqa: F811
    """The judge reads the hub's own writes since the run began: the run's time and the write's are one clock's."""
    from hub import changes, judge

    sqlites_clock_behind(hub)
    register(hub, ToolProvider([[]]))
    made = profile(hub, name="Писатель", tools=[])
    folder = tmp_path / "plain"
    folder.mkdir()

    def write(conn):
        project = projects_module.add_project(conn, str(folder))
        run_id = agents.create_run(conn, agents.get_profile(conn, made["id"]), "Напиши", [project.id])
        planned = changes.Planned("a.txt", folder / "a.txt", None, b"one\n")
        kept = changes.keep(tmp_path / "kept", planned.after)
        changes.record(conn, project.id, planned, (None, kept), "write_file", run_id, None)
        began = agents.get_run(conn, run_id)["created_at"]
        return project.id, judge.recorded(conn, tmp_path / "kept", run_id, began, [project.id])

    project_id, seen = hub.app.state.db.call(write)
    assert [(c["path"], c["status"]) for c in seen.get(project_id, [])] == [("a.txt", "added")]


def test_a_batch_goes_on_after_the_hub_restarts(hub):  # noqa: F811
    """61.5: the hub stopped while the coordinator waited for its batch - a task done stays, one running ends as its
    run does, one not begun starts after them with their answers, one being checked is checked again; the board
    answers the coordinator's call, and the coordinator goes on with it."""
    provider = plug(hub, ByTask("fake", "local", {"Сделай": []}, pause=0.05))
    writer = profile(hub, name="Писатель", tools=[])
    boss_profile = profile(hub, name="Координатор", tools=["delegate_tasks"])
    boss, b_run = _stopped_in_a_batch(hub, boss_profile, writer)
    assert set(hub.portal.call(hub.app.state.agents.start)) == {boss, b_run}
    assert ended(hub, boss)["status"] == "done"
    tasks = {t["task_id"]: t for t in hub.get(f"/v1/runs/{boss}/tasks").json()["tasks"]}
    assert {k: t["status"] for k, t in tasks.items()} == {"a": "done", "b": "done", "c": "done", "d": "escalated"}
    assert "проверить некому" in tasks["d"]["detail"]  # checked again - not «nobody checks it now»
    started = [t for _, t in provider.started]
    later = next(t for t in started if t.startswith("Потом c"))
    assert started.index("Работай b") < started.index(later)  # c after b, with what a and b found
    assert "[a] «Писатель»:\nраньше" in later and "[b] «Писатель»:\nответ: Работай b" in later
    (said,) = outputs(hub, boss)
    assert said["id"] == "b1" and said["error"] is True and said["output"].startswith("4 tasks: 3 done, 1 escalated.")
    last = provider.calls[-1][1]
    assert [m for m in last if m["role"] == "user"][-1]["content"] == agents.BATCH_RESUMED
    assert hub.app.state.agents._resumed == {}


def test_a_batch_going_on_after_a_restart_is_not_applied_or_discarded(hub):  # noqa: F811
    """The agents' audit, #6: «Применить всё» and «Отбросить всё» are refused while the batch works - by whether the
    coordinator or a task's run is answering now. After a restart the coordinator is not: it waits aside for its
    batch, and a task whose turn for the video card has not come is not answering either - here another local run,
    begun before the stop, has the card. The buttons took the tasks' copies from under a batch that goes on. Now a
    coordinator that waits for its batch, and a run that waits for its turn, are «still working» too."""
    provider = plug(hub, ByTask("fake", "local", {"Сделай": []}, pause=30))
    writer = profile(hub, name="Писатель", tools=[])
    boss_profile = profile(hub, name="Координатор", tools=["delegate_tasks"])

    def another(conn):  # a run of its own, under way when the hub stopped: begun first, it gets the card first
        run_id = agents.create_run(conn, agents.get_profile(conn, writer["id"]), "Занят", [])
        store.add_message(conn, run_id, "user", [{"type": "text", "text": "Занят"}])
        conn.execute("UPDATE agent_runs SET status = 'running' WHERE conversation_id = ?", (run_id,))
        return run_id

    other = hub.app.state.db.call(another)
    time.sleep(0.01)  # the runs' order is their time of making
    boss, b_run = _stopped_in_a_batch(hub, boss_profile, writer, checked=False)
    hub.portal.call(hub.app.state.agents.start)
    wait(lambda: provider.active == 1)
    assert [task for _, task in provider.started] == ["Занят"] and run_of(hub, b_run)["status"] == "queued"
    for button in ("apply", "discard"):
        refused = hub.post(f"/v1/runs/{boss}/tasks/{button}")
        assert refused.status_code == 409, (button, refused.text)  # the old code: 200
        assert refused.json()["detail"] == "the tasks are still working: wait for them to end"
    for run_id in (boss, other):
        hub.post(f"/v1/runs/{run_id}/cancel")
    assert ended(hub, boss)["status"] == "cancelled" and ended(hub, other)["status"] == "cancelled"
    assert hub.post(f"/v1/runs/{boss}/tasks/discard").status_code == 200  # ended: its copies can go


def test_stopping_a_coordinator_whose_batch_goes_on_after_a_restart(hub):  # noqa: F811
    """61.5: «Стоп» while the batch goes on after the restart stops it - its running task and the one not begun -
    and the coordinator ends stopped, its call answered with the board."""
    provider = plug(hub, ByTask("fake", "local", {"Сделай": []}, pause=30))
    writer = profile(hub, name="Писатель", tools=[])
    boss_profile = profile(hub, name="Координатор", tools=["delegate_tasks"])
    boss, b_run = _stopped_in_a_batch(hub, boss_profile, writer, checked=False)
    hub.portal.call(hub.app.state.agents.start)
    wait(lambda: provider.active == 1)
    assert hub.post(f"/v1/runs/{boss}/cancel").json() == {"cancelled": True}
    assert ended(hub, boss)["status"] == "cancelled"
    tasks = {t["task_id"]: t for t in hub.get(f"/v1/runs/{boss}/tasks").json()["tasks"]}
    assert (tasks["b"]["status"], ended(hub, b_run)["status"]) == ("cancelled", "cancelled")
    assert (tasks["c"]["status"], tasks["c"]["run_id"]) == ("cancelled", None)  # it never began
    (said,) = outputs(hub, boss)
    assert said["output"].startswith("3 tasks: 1 done, 2 cancelled.")
