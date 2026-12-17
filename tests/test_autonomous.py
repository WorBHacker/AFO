"""The autonomous agent (stage 9.1, D40, Q22): a goal, a plan as data with versions, steps that need their check,
failures that call for another way, the user approving the plan (or each step), a question and its answer, nudges
when the model stops before its report, a pause, the user's own plan, the planner handing over to the run's model."""

import asyncio
import json
import sqlite3
import sys
import threading
import time

import pytest

from hub import autonomous, programs, store
from hub import computer as pc
from hub.db import Database, available_migrations, migrate
from hub.gateway.base import Model, StreamEvent
from tests.test_changes import wait
from tests.test_commands import shell
from tests.test_tools import hub  # noqa: F401 - the hub fixture

PROGRAMS = pytest.mark.skipif(sys.platform != "win32", reason="Windows' programs (the registry, .exe); a Mac's - M5")


class Scripted:
    """A model that answers as scripted: a list of tool calls, or a text (it stops). Remembers what it was sent."""

    def __init__(self, name, script):
        self.name = name
        self.script = list(script)
        self.prompts = []
        self.models = [Model(f"{name}/m", name, "m", name.title(), "local", {}, {})]

    async def list_models(self):
        return self.models

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
        self.prompts.append(messages)
        step = self.script.pop(0) if self.script else "Готово."
        if isinstance(step, str):
            yield StreamEvent("content", step)
            yield StreamEvent("end", usage={"input_tokens": 5, "output_tokens": 2}, stop_reason="end_turn")
            return
        yield StreamEvent("end", usage={"input_tokens": 5, "output_tokens": 2}, stop_reason="tool_use",
                          tool_calls=[{"id": f"c{len(self.prompts)}{n}", "name": c[0], "input": c[1]}
                                      for n, c in enumerate(step)])  # fmt: skip


def use(hub, provider):  # noqa: F811
    hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    return provider


def start(hub, **fields):  # noqa: F811
    body = {"goal": "Посчитать строки в README", "done_when": "число строк названо", "model_id": "agent/m",
            "autonomy": "free", "project_ids": [], **fields}  # fmt: skip
    response = hub.post("/v1/runs/autonomous", json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def ended(hub, run_id):  # noqa: F811
    return wait(lambda: (r := hub.get(f"/v1/runs/{run_id}").json())["status"] in ("done", "error", "cancelled") and r)


def results(provider):
    """What the hub answered each tool call, in order."""
    out = []
    for prompt in provider.prompts:
        for turn in prompt:
            if turn["role"] == "tool" and (turn["tool_call_id"], turn["content"]) not in out:
                out.append((turn["tool_call_id"], turn["content"]))
    return [content for _id, content in out]


PLAN = ("set_plan", {"steps": [{"title": "Прочитать README", "check": "файл прочитан"},
                               {"title": "Посчитать строки", "check": "число сверено"}]})  # fmt: skip


def step(n, status, **more):
    return ("update_step", {"step": n, "status": status, **more})


def test_a_cloud_model_never_gets_a_run_with_a_local_only_project(hub, repo):  # noqa: F811
    """The audit (D46) feared a local planner would read a local-only project and hand it to a cloud run model: the
    run is refused before anything is read (D10) - the handover checks again all the same."""
    project = hub.post("/v1/projects", json={"path": str(repo)}).json()  # local-only, as every new project
    planner = use(hub, Scripted("planner", [[PLAN]]))
    cloudy = Scripted("cloudy", [[step(1, "running")]])
    cloudy.models = [Model("cloudy/m", "cloudy", "m", "Cloudy", "cloud", {}, {})]
    use(hub, cloudy)
    body = {"goal": "x", "model_id": "cloudy/m", "planner_model_id": "planner/m", "project_ids": [project["id"]]}
    refused = hub.post("/v1/runs/autonomous", json=body)
    assert refused.status_code == 422 and "видят только локальные модели" in refused.json()["detail"]
    assert planner.prompts == [] and cloudy.prompts == []


def test_a_cloud_model_sees_other_programs_windows_only_in_a_task_that_lets_it(hub, monkeypatch):  # noqa: F811
    """Q20 as the user decided it (22.3): a cloud model reads other programs' windows only in a task where that is
    turned on. The switch in «Папки и сайты для агента» is what a new task starts with: turned on later, it does not
    open the windows to a task that began without it."""
    use(hub, Scripted("agent", []))
    computer = hub.app.state.computer

    async def look(run_id, args):
        return "Window 7 «Заметки» - Notes; [3] edit «Текст» value «план на завтра»"

    async def cloud_looks(run_id):
        return await computer.handle(run_id, {"name": "screen_look", "input": {"window": 7}}, None, None, cloud=True)

    monkeypatch.setattr(computer, "_look", look)
    closed = start(hub)
    assert ended(hub, closed)["screen_cloud"] == 0
    output, error = hub.portal.call(cloud_looks, closed)
    assert error and "in this task" in output
    let = start(hub, screen_cloud=True)
    assert ended(hub, let)["screen_cloud"] == 1
    output, error = hub.portal.call(cloud_looks, let)
    assert not error and "план на завтра" in output

    assert hub.put("/v1/agent/access", json={"screen_cloud": True}).status_code == 200
    assert hub.portal.call(cloud_looks, closed)[1] is True  # began without it: stays so
    assert ended(hub, start(hub))["screen_cloud"] == 1  # a new task starts with the switch
    assert ended(hub, start(hub, screen_cloud=False))["screen_cloud"] == 0  # unless it says otherwise


def test_a_goal_planned_carried_out_checked_and_reported(hub):  # noqa: F811
    agent = use(hub, Scripted("agent", [
        [PLAN],
        [step(1, "running")],
        [step(1, "done", result="прочитан")],  # no check: refused
        [step(1, "done", result="прочитан", check="read_file вернул 12 строк")],
        [step(2, "failed")],  # no why: refused
        [step(2, "failed", result="сбился")], [step(2, "failed", result="снова")], [step(2, "failed", result="опять")],
        "Похоже, всё.",  # stops before its report: nudged
        [("set_plan", {"steps": ["Пересчитать"]})],  # a new plan without a reason: refused
        [("set_plan", {"steps": [{"title": "Пересчитать", "check": "два раза одно число"}], "reason": "сбивался"})],
        [step(1, "running")], [step(1, "done", result="12", check="посчитал дважды: 12 и 12")],
        [("finish", {"summary": "В README 12 строк.", "goal_met": True, "done": ["посчитал"], "files": []})],
        "В README 12 строк.",
    ]))  # fmt: skip
    run_id = start(hub)
    run = ended(hub, run_id)
    assert run["status"] == "done" and run["kind"] == "autonomous" and run["report"]["goal_met"] is True
    said = results(agent)
    assert said[0].startswith("Plan version 1 saved. Start step 1 «Прочитать README»")
    assert "say how you checked it" in said[2] and "Next: step 2 «Посчитать строки»" in said[3]
    assert "say why it failed" in said[4] and "failed (1 of 3)" in said[5]
    assert "failed 3 times" in said[7] and "change the plan" in said[7]
    assert "needs its reason" in said[8] and said[9].startswith("Plan version 2 saved")
    assert "Every step is done" in said[11] and said[12].startswith("Report saved")
    nudged = [t for t in agent.prompts[9] if t["role"] == "user" and t["content"].startswith("[AFO hub]")]
    assert "steps left - 2. Посчитать строки (failed)" in nudged[0]["content"]  # told what is left
    first = agent.prompts[0]
    assert first[0]["content"] == "Цель: Посчитать строки в README\nГотово, когда: число строк названо"
    assert "You work on your own toward a goal" in first[1]["content"] and "Autonomy: you go on" in first[1]["content"]
    sent = [t["name"] for t in hub.app.state.db.call(lambda c: __import__("json").loads(
        c.execute("SELECT tools FROM conversations WHERE id = ?", (run_id,)).fetchone()[0]))]  # fmt: skip
    at = sent.index("set_plan")  # its own tools, together, after the profile's
    assert sent[at : at + 6] == ["set_plan", "update_step", "finish", "note", "remember", "recall"]
    assert sent.count("ask_user") == 1  # the chat's and the agent's are one definition (2026-10-28)
    plan = hub.get(f"/v1/runs/{run_id}/plan").json()
    assert [p["version"] for p in plan["plans"]] == [1, 2] and plan["plans"][1]["reason"] == "сбивался"
    assert [(s["status"], s["attempts"]) for s in plan["plans"][0]["steps"]] == [("done", 0), ("failed", 3)]
    assert plan["plans"][1]["steps"][0]["note"] == "12 · проверка: посчитал дважды: 12 и 12"


def test_a_model_that_never_reports_is_nudged_only_so_often(hub):  # noqa: F811
    use(hub, Scripted("agent", ["Думаю."] * 6))
    run = ended(hub, start(hub))
    messages = hub.get(f"/v1/conversations/{run['id']}").json()["messages"]
    notes = [m for m in messages if m["role"] == "user" and m["content"][0].get("hub")]
    assert len(notes) == autonomous.MAX_NUDGES and "not made a plan" in notes[0]["content"][0]["text"]
    assert run["status"] == "done" and run["detail"] == "закончил без отчёта" and run["report"] is None


def test_the_user_approves_the_plan_and_answers_a_question(hub):  # noqa: F811
    agent = use(hub, Scripted("agent", [
        [PLAN], [PLAN],
        [("ask_user", {"question": "Считать пустые строки?"})],
        [("finish", {"summary": "Спросил и посчитал.", "goal_met": True})],
    ]))  # fmt: skip
    run_id = start(hub, autonomy="plan")
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]
    assert asked["tool"] == "set_plan" and asked["conversation_id"] == run_id
    assert asked["preview"]["text"].startswith("1. Прочитать README — проверка: файл прочитан\n2. Посчитать строки")
    assert asked["preview"]["note"] == "Цель: Посчитать строки в README"
    hub.post(f"/v1/approvals/{asked['id']}", json={"allow": False, "comment": "сначала спроси про пустые строки"})
    again = wait(lambda: [a for a in hub.get("/v1/approvals").json()["approvals"] if a["id"] != asked["id"]])[0]
    hub.post(f"/v1/approvals/{again['id']}", json={"allow": True})
    question = wait(lambda: [q for q in hub.get(f"/v1/runs/{run_id}/plan").json()["questions"]
                             if q["status"] == "pending"])[0]  # fmt: skip
    assert question["question"] == "Считать пустые строки?" and hub.get(f"/v1/runs/{run_id}").json()["waiting"]
    assert hub.post(f"/v1/runs/{run_id}/questions/nope", json={"answer": "да"}).status_code == 404
    assert (
        hub.post(f"/v1/runs/{run_id}/questions/{question['id']}", json={"answer": "Нет, без пустых"}).status_code == 200
    )
    run = ended(hub, run_id)
    assert run["status"] == "done"
    said = results(agent)
    assert "did not approve this plan: сначала спроси про пустые строки" in said[0]
    assert "approved by the user" in said[1] and said[2] == "The user answered: Нет, без пустых"
    plan = hub.get(f"/v1/runs/{run_id}/plan").json()
    assert plan["plans"][0]["approved"] == "user" and plan["questions"][0]["status"] == "answered"


def test_each_step_waits_for_the_user(hub):  # noqa: F811
    use(hub, Scripted("agent", [[PLAN], [step(1, "running")], [("finish", {"summary": "—", "goal_met": False})]]))
    run_id = start(hub, autonomy="each_step")
    plan = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]
    hub.post(f"/v1/approvals/{plan['id']}", json={"allow": True})
    first = wait(lambda: [a for a in hub.get("/v1/approvals").json()["approvals"] if a["tool"] == "start_step"])[0]
    assert first["preview"] == {"kind": "text", "text": "1. Прочитать README", "note": "проверка: файл прочитан"}
    hub.post(f"/v1/approvals/{first['id']}", json={"allow": False})
    run = ended(hub, run_id)
    assert run["status"] == "done" and run["report"]["goal_met"] is False
    steps = hub.get(f"/v1/runs/{run_id}/plan").json()["plans"][0]["steps"]
    assert steps[0]["status"] == "pending"  # not let start


def test_an_agent_going_round_in_circles_hears_where_it_is(hub):  # noqa: F811
    """2026-10-28 (the user's check: the message was sent, and the agent went on checking it for 60 more actions,
    step 1 still «running», until the step limit): every 20 actions with the plan standing still, the agent hears it
    - mark the step, or say what could not be confirmed and go on."""
    agent = use(hub, Scripted("agent", [[PLAN], [step(1, "running")],
                                        [("note", {"text": f"смотрю ещё раз {n}"}) for n in range(20)],
                                        [("finish", {"summary": "Сделано.", "goal_met": True})]]))  # fmt: skip
    run = ended(hub, start(hub))
    assert run["status"] == "done"
    told = json.dumps(agent.prompts[3:], ensure_ascii=False, default=str)
    assert "20 actions since the plan last moved (step 1 «Прочитать README» is still running)" in told
    assert "20 actions since" not in json.dumps(agent.prompts[:3], ensure_ascii=False, default=str)


def test_at_the_step_limit_the_agent_still_reports(hub):  # noqa: F811
    """At the step limit an autonomous run may still mark its step and finish: it ends with a report, not with
    «the step limit was reached» and nothing said."""
    agent = use(hub, Scripted("agent", [[PLAN], [step(1, "running")], [("note", {"text": "смотрю"})],
                                        [("note", {"text": "ещё"})],
                                        [step(1, "done", result="прочитан", check="файл открыт"),
                                         ("finish", {"summary": "Шаги кончились: README прочитан, строки не "
                                                                "посчитаны.", "goal_met": False})]]))  # fmt: skip
    run = ended(hub, start(hub, max_steps=3))
    said = results(agent)
    assert said[2] == "Noted." and said[3] == autonomous.LIMIT  # an action at the limit: not run
    assert run["status"] == "done" and run["report"]["goal_met"] is False
    assert run["report"]["summary"].startswith("Шаги кончились")
    steps = hub.get(f"/v1/runs/{run['id']}/plan").json()["plans"][0]["steps"]
    assert steps[0]["status"] == "done"


def test_the_user_writes_to_a_running_task(hub):  # noqa: F811
    """The input under a running task: a word the agent reads before its next step, or the answer it waits on."""
    agent = use(hub, Scripted("agent", [[PLAN], [("ask_user", {"question": "Какой файл?"})],
                                        [("finish", {"summary": "Сделано.", "goal_met": True})]]))  # fmt: skip
    run_id = start(hub, autonomy="plan")
    plan = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]
    assert hub.post(f"/v1/runs/{run_id}/message", json={"text": "   "}).status_code == 422
    noted = hub.post(f"/v1/runs/{run_id}/message", json={"text": " Только README, другие файлы не трогай "})
    assert noted.json() == {"noted": True}
    hub.post(f"/v1/approvals/{plan['id']}", json={"allow": True})
    question = wait(lambda: [q for q in hub.get(f"/v1/runs/{run_id}/plan").json()["questions"]
                             if q["status"] == "pending"])[0]  # fmt: skip
    assert hub.post(f"/v1/runs/{run_id}/message", json={"text": "README.md"}).json() == {"answered": question["id"]}
    run = ended(hub, run_id)
    assert run["status"] == "done"
    seen = json.dumps(agent.prompts[1:], ensure_ascii=False, default=str)
    assert "The user writes to you now - take it into account from your next step: Только README, другие" in seen
    assert results(agent)[1] == "The user answered: README.md"
    assert hub.post(f"/v1/runs/{run_id}/message", json={"text": "ещё"}).status_code in (404, 409)  # it ended


def test_the_level_changes_on_the_way(hub):  # noqa: F811
    """«Каждый шаг» waits on its plan; switched to «Сам», the plan it waits on is answered and the steps go on."""
    use(hub, Scripted("agent", [[PLAN], [step(1, "running")], [step(1, "done", result="прочитан", check="да")],
                                [("finish", {"summary": "Сделано.", "goal_met": True})]]))  # fmt: skip
    run_id = start(hub, autonomy="each_step")
    plan = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]
    assert plan["tool"] == "set_plan"
    assert hub.put(f"/v1/runs/{run_id}/autonomy", json={"autonomy": "turbo"}).status_code == 422
    changed = hub.put(f"/v1/runs/{run_id}/autonomy", json={"autonomy": "free"}).json()
    assert changed == {"autonomy": "free", "answered": [plan["id"]]}
    run = ended(hub, run_id)
    assert run["status"] == "done" and run["autonomy"] == "free"
    assert not [a for a in hub.get("/v1/approvals").json()["approvals"] if a["conversation_id"] == run_id]
    assert hub.put(f"/v1/runs/{run_id}/autonomy", json={"autonomy": "plan"}).status_code in (404, 409)  # it ended


def test_a_pause_the_users_plan_and_the_planner_handing_over(hub):  # noqa: F811
    planner = use(hub, Scripted("planner", [[PLAN]]))
    agent = use(hub, Scripted("agent", [[step(1, "running")], [step(1, "done", result="ok", check="видно")],
                                        [("finish", {"summary": "Сделано.", "goal_met": True})]]))  # fmt: skip
    run_id = start(hub, planner_model_id="planner/m", autonomy="plan")
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]  # the planner's plan waits for the user
    assert hub.post(f"/v1/runs/{run_id}/pause").status_code == 202
    assert hub.get(f"/v1/runs/{run_id}/plan").json()["paused"]
    hub.post(f"/v1/approvals/{asked['id']}", json={"allow": True})
    wait(lambda: hub.get(f"/v1/runs/{run_id}/plan").json()["plans"])
    time.sleep(0.3)
    assert agent.prompts == []  # paused: the run's model has not been asked yet
    edited = hub.put(f"/v1/runs/{run_id}/plan", json={"steps": [{"title": "Только посчитать", "check": "число"}],
                                                      "reason": "README уже прочитан"})  # fmt: skip
    assert edited.json()["version"] == 2 and edited.json()["made_by"] == "app"
    hub.post(f"/v1/runs/{run_id}/resume")
    run = ended(hub, run_id)
    assert run["status"] == "done" and len(planner.prompts) == 1  # the planner planned; the run's model went on
    heard = [t["content"] for t in agent.prompts[0] if t["role"] == "user" and "changed your plan" in t["content"]]
    assert heard and "1. Только посчитать — проверка: число" in heard[0]
    assert hub.put(f"/v1/runs/{run_id}/plan", json={"steps": ["x"]}).status_code == 409  # it ended
    bad = hub.post("/v1/runs/autonomous", json={"goal": "x", "model_id": "agent/m", "autonomy": "wild"})
    assert bad.status_code == 422 and "неизвестный режим" in bad.json()["detail"]
    assert hub.post("/v1/runs/autonomous", json={"goal": "x"}).status_code == 422  # no model, no profile


def test_a_local_planner_waits_its_turn_for_the_video_card(hub):  # noqa: F811
    """The agents' audit, #13: local runs go one at a time - the video card holds one model - and whether a run is
    local was read off its own model. A task with a cloud model and a local planner was «cloud»: its planner was
    asked at once, beside the local run that had the card - two local models at a time, one of them pushed out. Now
    a run whose planner is local waits its turn like any local run, and gives the turn on when the planner has
    planned and the cloud model takes over."""
    use(hub, Scripted("holder", [[PLAN]]))
    planner = use(hub, Scripted("planner", [[PLAN]]))
    cloudy = Scripted("cloudy", [[("ask_user", {"question": "Какой файл?"})],
                                 [("finish", {"summary": "Сделано.", "goal_met": True})]])  # fmt: skip
    cloudy.models = [Model("cloudy/m", "cloudy", "m", "Cloudy", "cloud", {}, {})]
    use(hub, cloudy)
    third = use(hub, Scripted("third", [[PLAN]]))

    first = start(hub, model_id="holder/m", autonomy="plan")
    wait(lambda: hub.get("/v1/approvals").json()["approvals"])  # its plan waits for the user: it has the card
    run_id = start(hub, model_id="cloudy/m", planner_model_id="planner/m")
    time.sleep(0.5)
    assert planner.prompts == [] and hub.get(f"/v1/runs/{run_id}").json()["status"] == "queued"  # the old code: asked
    hub.post(f"/v1/runs/{first}/cancel")
    wait(lambda: [q for q in hub.get(f"/v1/runs/{run_id}/plan").json()["questions"] if q["status"] == "pending"])
    assert len(planner.prompts) == 1 and len(cloudy.prompts) == 1  # planned in its turn; the cloud model went on

    # the cloud model works now - it waits for the person: the card is the next local run's meanwhile
    last = start(hub, model_id="third/m", autonomy="plan")
    wait(lambda: hub.get("/v1/approvals").json()["approvals"])
    assert len(third.prompts) == 1 and run_id not in hub.app.state.agents._held
    (question,) = hub.get(f"/v1/runs/{run_id}/plan").json()["questions"]
    hub.post(f"/v1/runs/{run_id}/questions/{question['id']}", json={"answer": "README.md"})
    assert ended(hub, run_id)["status"] == "done"
    hub.post(f"/v1/runs/{last}/cancel")
    assert ended(hub, last)["status"] == "cancelled"


def test_the_card_counts_the_model_that_works_now_after_the_planner_hands_over(hub):  # noqa: F811
    """The agents' audit, A7: a turn was counted on the video card by the model it began with. A cloud planner handing
    over to a local model left the card «free» while that model worked - between its requests tuning or a trial
    took the card; a local planner handing over to a cloud one kept it counted for nothing. Now the count follows
    the model that works."""
    card = hub.app.state.card

    def asks(run_id, question):
        """The run's model waits on its question (aside: it holds the card for itself, not against the person)."""
        return wait(lambda: [q for q in hub.get(f"/v1/runs/{run_id}/plan").json()["questions"]
                             if q["status"] == "pending" and q["question"] == question])[0]  # fmt: skip

    cloud_planner = Scripted("cloudplan", [[PLAN]])
    cloud_planner.models = [Model("cloudplan/m", "cloudplan", "m", "Cloudplan", "cloud", {}, {})]
    use(hub, cloud_planner)
    use(hub, Scripted("agent", [[("ask_user", {"question": "Какой файл?"})],
                                [("finish", {"summary": "Сделано.", "goal_met": True})]]))  # fmt: skip
    run_id = start(hub, model_id="agent/m", planner_model_id="cloudplan/m")
    question = asks(run_id, "Какой файл?")
    assert card.asked == {"agent": 1}, card.asked  # the old code: {} - free for tuning and trials
    hub.post(f"/v1/runs/{run_id}/questions/{question['id']}", json={"answer": "README.md"})
    assert ended(hub, run_id)["status"] == "done"
    assert card.asked == {}

    use(hub, Scripted("planner", [[PLAN]]))
    cloudy = Scripted("cloudy", [[("ask_user", {"question": "Какую строку?"})],
                                 [("finish", {"summary": "Сделано.", "goal_met": True})]])  # fmt: skip
    cloudy.models = [Model("cloudy/m", "cloudy", "m", "Cloudy", "cloud", {}, {})]
    use(hub, cloudy)
    run_id = start(hub, model_id="cloudy/m", planner_model_id="planner/m")
    question = asks(run_id, "Какую строку?")
    assert card.asked == {}, card.asked  # the old code: {"agent": 1} - a cloud model counted on the card
    hub.post(f"/v1/runs/{run_id}/questions/{question['id']}", json={"answer": "первую"})
    assert ended(hub, run_id)["status"] == "done"
    assert card.asked == {}


def test_a_paused_local_task_lets_the_cards_queue_go(hub):  # noqa: F811
    """The agents' audit, A10: a local task paused by the person held the video card's queue for as long as it stood
    - the next local task stayed «queued» behind one that did nothing. Now a paused task lets the queue go, and takes
    its turn in it again when it goes on; stopped while it waits for that turn, it ends there, and the queue is as it
    was - nobody's turn given twice."""
    use(hub, Scripted("holder", [[PLAN], [("finish", {"summary": "Не стал.", "goal_met": False})]]))
    use(hub, Scripted("other", [[PLAN], [("finish", {"summary": "Тоже не стал.", "goal_met": False})]]))
    card, runner = hub.app.state.card, hub.app.state.agents

    def plan_of(run_id):
        return wait(lambda: [a for a in hub.get("/v1/approvals").json()["approvals"] if a["conversation_id"] == run_id
                             and a["tool"] == "set_plan"])[0]  # fmt: skip

    first = start(hub, model_id="holder/m", autonomy="plan")
    asked = plan_of(first)  # its plan waits for the person: it has the card's queue
    assert hub.post(f"/v1/runs/{first}/pause").status_code == 202
    hub.post(f"/v1/approvals/{asked['id']}", json={"allow": True})  # its step ends: it stands, paused
    wait(lambda: first not in runner._held)
    second = start(hub, model_id="other/m", autonomy="plan")
    other = plan_of(second)  # the old code: «queued» behind the paused task
    assert hub.get(f"/v1/runs/{second}").json()["status"] == "running"

    hub.post(f"/v1/runs/{first}/resume")  # it waits for its turn again: the second task has the queue now
    time.sleep(0.5)
    assert first not in runner._held and hub.get(f"/v1/runs/{first}").json()["status"] == "running"
    assert hub.post(f"/v1/runs/{first}/cancel").json() == {"cancelled": True}  # «Стоп» while it waits for its turn
    assert ended(hub, first)["status"] == "cancelled"
    hub.post(f"/v1/approvals/{other['id']}", json={"allow": True})
    assert ended(hub, second)["status"] == "done"
    assert runner._held == set() and card.lane._value == 1  # the queue free, its one turn not given twice


class Failing(Scripted):
    """A local model that does not start: every request fails before a word."""

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
        from hub.gateway.base import ProviderError

        self.prompts.append(messages)
        raise ProviderError(f"{self.name}: the model did not start")
        yield  # an async generator, as a provider's stream is


def test_work_without_the_person_takes_no_spare_model_of_the_other_place(hub, caplog):  # noqa: F811
    """The agents' audit, A7, as decided: the spare model (D39) of the other place - a cloud one for a local model,
    or the other way round - is not taken in work without the person: a local run holds the video card's queue for
    nothing then, a cloud one would ask a local model past that queue. The run ends with its model's error, and the
    hub's log says why the spare did not answer. The person's own chat takes it as before."""
    broken = use(hub, Failing("broken", []))
    cloudy = Scripted("cloudy", ["Отвечаю вместо неё."])
    cloudy.models = [Model("cloudy/m", "cloudy", "m", "Cloudy", "cloud", {}, {})]
    use(hub, cloudy)
    roles = {"model_id": "", "settings": {"roles": {"fallback": "cloudy/m"}}}
    assert hub.put("/v1/model_settings", json=roles).status_code == 200
    with caplog.at_level("INFO", logger="hub.chat"):
        run = ended(hub, start(hub, model_id="broken/m"))
    assert broken.prompts and cloudy.prompts == []  # the old code: the cloud spare worked the local run
    assert run["status"] == "error" and "the model did not start" in run["detail"]
    assert any("cloudy/m" in r.getMessage() and "not taken" in r.getMessage() for r in caplog.records)

    cid = hub.post("/v1/conversations", json={}).json()["id"]
    assert hub.post(f"/v1/conversations/{cid}/messages", json={"content": "привет", "model_id": "broken/m"}
                    ).status_code == 202  # fmt: skip
    wait(lambda: not hub.get(f"/v1/conversations/{cid}").json()["busy"])
    assert len(cloudy.prompts) == 1  # the person's chat: the spare answers


def test_the_users_own_plans_are_not_the_agents_new_plans(hub):  # noqa: F811
    """The agents' audit, #14: a task may plan anew a few times (`max_replans`), and the count was the plan's version -
    which the user's own edits of the plan raise too. Two edits by the user, and the agent's first new plan was
    refused: «the limit of new plans is reached». Now only the plans the agent made are counted; its limit holds."""
    again = {"steps": [{"title": "Посчитать иначе", "check": "число сверено"}], "reason": "первый способ не вышел"}
    agent = use(hub, Scripted("agent", [[PLAN], [("set_plan", again)], [("set_plan", {**again, "reason": "ещё раз"})],
                                        [("finish", {"summary": "Не вышло.", "goal_met": False})]]))  # fmt: skip
    run_id = start(hub, max_replans=1, autonomy="plan")
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]
    assert hub.post(f"/v1/runs/{run_id}/pause").status_code == 202  # the user edits the plan while it stands
    hub.post(f"/v1/approvals/{asked['id']}", json={"allow": True})
    wait(lambda: hub.get(f"/v1/runs/{run_id}/plan").json()["plans"])
    for reason in ("короче", "ещё короче"):
        edited = hub.put(f"/v1/runs/{run_id}/plan", json={"steps": [{"title": "Только посчитать", "check": "число"}],
                                                          "reason": reason})  # fmt: skip
        assert edited.status_code == 200, edited.text
    assert edited.json()["version"] == 3
    hub.post(f"/v1/runs/{run_id}/resume")
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]  # the agent's own new plan, its first
    hub.post(f"/v1/approvals/{asked['id']}", json={"allow": True})
    assert ended(hub, run_id)["status"] == "done"
    said = results(agent)
    assert said[1].startswith("Plan version 4 saved"), said[1]  # the old code: «the limit of new plans is reached»
    assert said[2].startswith("the limit of new plans is reached")  # its second: the limit is one


def test_the_plan_comes_before_acting(hub):  # noqa: F811
    agent = use(hub, Scripted("agent", [
        [("run_command", {"project": "x", "command": "echo hi"})],  # acting before a plan: refused
        [("finish", {"summary": "Сделал.", "goal_met": True})],  # "met" with no plan: refused
        [("finish", {"summary": "Нельзя: нет проекта.", "goal_met": False})],  # giving up honestly: fine
        "Не получилось.",
    ]))  # fmt: skip
    run = ended(hub, start(hub))
    said = results(agent)
    assert said[0] == autonomous.PLAN_FIRST and "there is no plan" in said[1] and said[2].startswith("Report saved")
    assert run["report"]["goal_met"] is False


def trusted_agent(hub, repo):  # noqa: F811
    """A project, and the agent's profile that writes and runs commands there without asking."""
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    body = {"name": "Правщик", "instructions": "", "model_id": "agent/m", "mode": "trusted", "max_steps": 30,
            "tools": ["read_file", "write_file", "run_command"], "project_ids": [pid]}  # fmt: skip
    made = hub.post("/v1/agents", json=body)
    assert made.status_code == 201, made.text
    return made.json()["id"]


def test_a_step_is_checked_against_what_it_changed(hub, repo):  # noqa: F811
    """25.1 (§5.4: «coder» changed a line its condition «готово» forbade, and wrote that it had not): a step marked
    done gets what it actually changed - the project's files where the step began against now, so a command's writes
    count as the hub's own. The condition's forms the hub checks refuse at the call, as a goal's constraints (11.4);
    what a command did against them goes into the step's record and on the card, and «goal met» is not taken while
    it stands. The report's files are compared with the run's diff."""
    agent = use(hub, Scripted("agent", [
        [PLAN],
        [step(1, "running")],
        [("write_file", {"project": "proj", "path": "README.md", "content": "x\n"})],  # refused at the call
        [("write_file", {"project": "proj", "path": "count.txt", "content": "12\n"})],
        [step(1, "done", result="прочитан", check="README не трогал")],
        [("run_command", {"project": "proj", "command": shell("Add-Content README.md 'more'",
                                                              "echo more >> README.md")})],  # unseen at the call
        [step(2, "done", result="12", check="посчитал")],  # never «running»: from where step 1 ended
        [("finish", {"summary": "12 строк.", "goal_met": True, "files": ["count.txt"]})],  # not taken
        [("finish", {"summary": "12 строк, но README изменён.", "goal_met": False,
                     "files": ["proj/count.txt", "docs/guide.md"]})],
        "Готово.",
    ]))  # fmt: skip
    condition = "число строк названо; не трогать: README.md"
    run_id = start(hub, profile_id=trusted_agent(hub, repo), done_when=condition, project_ids=None)
    run = ended(hub, run_id)
    said = results(agent)
    assert said[0].startswith("Plan version 1 saved") and "the hub refuses what breaks «не трогать: README.md»" in \
        said[0]  # fmt: skip
    assert "forbids writing readme.md" in said[2] and (repo / "README.md").read_text(encoding="utf-8").startswith("#")
    assert "What the step changed, by the hub's diff: count.txt (added, +1 -0)." in said[4]
    assert "Next: step 2" in said[4] and "does not fit" not in said[4]
    assert "README.md (changed, +1 -0)" in said[6] and "It does not fit the condition «не трогать: README.md»" in \
        said[6]  # fmt: skip
    assert said[7].startswith("not saved: the condition «не трогать: README.md» is broken") and "README.md" in said[7]
    assert said[8].startswith("Report saved")
    first, second = hub.get(f"/v1/runs/{run_id}/plan").json()["plans"][0]["steps"]
    assert first["files"] == [{"path": "count.txt", "status": "added", "added": 1, "removed": 0}]
    assert first["mismatch"] == "" and first["note"] == "прочитан · проверка: README не трогал"
    assert second["files"] == [{"path": "README.md", "status": "changed", "added": 1, "removed": 0}]
    assert second["mismatch"] == "условие «не трогать: README.md» — изменён README.md"
    report = run["report"]
    assert report["goal_met"] is False and report["changed"] == ["README.md", "count.txt"]
    assert report["unlisted"] == ["README.md"] and report["unchanged"] == ["docs/guide.md"]
    assert report["broken"] == ["условие «не трогать: README.md» — изменён README.md"]


class Gate(Scripted):
    """A Scripted model whose first request waits till the test opens the gate."""

    def __init__(self, name, script):
        super().__init__(name, script)
        self.gate = threading.Event()

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
        while not self.gate.is_set() and not cancel.is_set():
            await asyncio.sleep(0.02)
        async for event in super().stream_chat(model_ref, messages, effort, cancel, tools):
            yield event


def test_the_persons_plan_before_the_agents_keeps_where_the_run_began(hub, repo):  # noqa: F811
    """«План исправлений мелочей» A8 (A9): where the files stood as the run began (`baselines`) was written only with
    the agent's own first plan. The person made the plan first - while the agent was looking around - and it was never
    written: the run's diff at «finish» was empty, a file the condition «готово» forbids was changed and «goal met»
    was taken, the report saying nothing changed. Now the person's first plan writes it too."""
    agent = use(hub, Gate("agent", [
        [("run_command", {"project": "proj", "command": shell("Add-Content README.md 'more'",
                                                              "echo more >> README.md")})],  # unseen at the call
        [("finish", {"summary": "Посчитал.", "goal_met": True})],  # not taken: README.md changed
        [("finish", {"summary": "Посчитал, но README изменён.", "goal_met": False})],
        "Готово.",
    ]))  # fmt: skip
    condition = "число строк названо; не трогать: README.md"
    run_id = start(hub, profile_id=trusted_agent(hub, repo), done_when=condition, project_ids=None)
    wait(lambda: agent.prompts == [] and hub.get(f"/v1/runs/{run_id}").json()["status"] == "running")
    made = hub.put(f"/v1/runs/{run_id}/plan", json={"steps": [{"title": "Посчитать строки", "check": "число"}],
                                                    "reason": "мой план"})  # fmt: skip
    assert made.status_code == 200 and made.json()["version"] == 1 and made.json()["made_by"] == "app"
    agent.gate.set()
    run = ended(hub, run_id)
    said = results(agent)
    assert said[1].startswith("not saved: the condition «не трогать: README.md» is broken"), said[1]  # old: saved
    assert run["report"]["goal_met"] is False and run["report"]["changed"] == ["README.md"]


def test_questions_come_with_answers_to_pick_in_a_task_and_in_a_chat(hub):  # noqa: F811
    """2026-10-28 (the user's word): ask_user offers answers (options) - an agent's task shows them as buttons, and
    an ordinary chat's model has the same tool now; a chat's question waits in the chat and its answer goes back."""
    agent = use(hub, Scripted("agent", [
        [PLAN], [("ask_user", {"question": "Считать пустые строки?", "options": ["Да", "Нет", "Да", " "]})],
        [("finish", {"summary": "Посчитал.", "goal_met": True})],
    ]))  # fmt: skip
    run_id = start(hub, autonomy="free")
    asked = wait(lambda: [q for q in hub.get(f"/v1/runs/{run_id}/plan").json()["questions"]
                          if q["status"] == "pending"])[0]  # fmt: skip
    assert asked["options"] == [{"label": "Да"}, {"label": "Нет"}]  # the same once, no empty one
    hub.post(f"/v1/runs/{run_id}/questions/{asked['id']}", json={"answer": "Нет"})
    assert ended(hub, run_id)["status"] == "done" and results(agent)[1] == "The user answered: Нет"

    chat = use(hub, Scripted("chatty", [
        [("ask_user", {"question": "Какой файл?", "options": ["README.md", "notes.txt"]})], "Беру README.md.",
    ]))  # fmt: skip
    cid = hub.post("/v1/conversations", json={}).json()["id"]
    assert hub.post(f"/v1/conversations/{cid}/messages", json={"content": "посчитай строки",
                                                               "model_id": "chatty/m"}).status_code == 202  # fmt: skip
    waiting = wait(lambda: hub.get(f"/v1/conversations/{cid}/questions").json()["questions"])[0]
    tools = json.loads(hub.app.state.db.call(lambda c: c.execute("SELECT tools FROM conversations WHERE id = ?",
                                                                 (cid,)).fetchone()["tools"]))  # fmt: skip
    assert "ask_user" in [t["name"] for t in tools]
    assert waiting["question"] == "Какой файл?"
    assert [o["label"] for o in waiting["options"]] == ["README.md", "notes.txt"]
    hub.post(f"/v1/runs/{cid}/questions/{waiting['id']}", json={"answer": "README.md"})
    wait(lambda: not hub.get(f"/v1/conversations/{cid}").json().get("busy") and len(chat.prompts) == 2)
    assert results(chat)[0] == "The user answered: README.md"


def test_an_agents_request_does_not_reach_this_computer(hub):  # noqa: F811
    """The agents' audit, #2: `http_request` did not look at where the address leads. Reading a page refuses this
    computer and its local network, a script in the container cannot reach them - and here, in «Полный», where
    nothing is asked, a request went to a server of this computer: llama-swap (no password), the router, any program
    listening here, at the word of a page or a letter the agent had read. Now such an address is refused in every
    mode, before anyone is asked. A real server on this computer: nothing reaches it."""
    import http.server
    import threading

    reached = []

    class Local(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            reached.append((self.command, self.path))
            body = b'{"unloaded": true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_POST = do_GET

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Local)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    try:
        agent = use(hub, Scripted("agent", [
            [PLAN], [step(1, "running")],
            [("http_request", {"method": "POST", "url": f"http://127.0.0.1:{port}/api/models/unload"})],
            [("http_request", {"url": f"http://localhost:{port}/running"})],
            [("finish", {"summary": "Не вышло.", "goal_met": False})],
            "Готово.",
        ]))  # fmt: skip
        run_id = start(hub, autonomy="full")
        assert ended(hub, run_id)["status"] == "done"
        said = results(agent)
        assert reached == []  # the old code: [("POST", "/api/models/unload"), ("GET", "/running")]
        for answer, host in ((said[2], "127.0.0.1"), (said[3], "localhost")):
            assert answer == f"not sent: {host} is this computer or its local network: http_request does not go there"
        asked = hub.app.state.db.call(lambda c: c.execute(
            "SELECT COUNT(*) FROM approvals WHERE conversation_id = ? AND tool = 'http_request'",
            (run_id,)).fetchone()[0])  # fmt: skip
        assert asked == 0  # refused before the level's own «allowed» is written, or a card shown

        # with a card too («Авто»): the address is refused, nobody is asked
        asking = use(hub, Scripted("asking", [
            [PLAN], [step(1, "running")],
            [("http_request", {"url": f"http://127.0.0.1:{port}/running"})],
            [("finish", {"summary": "Не вышло.", "goal_met": False})],
            "Готово.",
        ]))  # fmt: skip
        other = start(hub, autonomy="free", model_id="asking/m")
        assert ended(hub, other)["status"] == "done"
        assert results(asking)[2].startswith("not sent: 127.0.0.1 is this computer") and reached == []
        assert hub.get("/v1/approvals").json()["approvals"] == []
    finally:
        server.shutdown()


def test_full_asks_nothing_and_refuses_what_is_never_done_unasked(hub, repo):  # noqa: F811
    """«Полный» (33.1, D56; the user's word 2026-11-08: «не должен спросить о разрешение даже когда оно пишет или
    что-то делает»): a write, a command, a personal fact - done with no card, each kept in the approvals as allowed by
    the level; what deletes or cannot be undone, and a command that reaches the hub's own data, are refused - not
    asked (the user's choice)."""
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    agent = use(hub, Scripted("agent", [
        [PLAN], [step(1, "running")],
        [("write_file", {"project": "proj", "path": "count.txt", "content": "12\n"})],
        [("run_command", {"project": "proj", "command": shell("Add-Content count.txt '13'", "echo 13 >> count.txt")})],
        [("run_command", {"project": "proj", "command": "git push origin main"})],
        [("run_command", {"project": "proj", "command": shell("Get-Content ..\\data\\hub.db", "cat ../data/hub.db")})],
        [("remember", {"fact": "Телефон Анны +998 90 123 45 67", "personal": True})],
        [("finish", {"summary": "Записал и запомнил.", "goal_met": True})],
        "Готово.",
    ]))  # fmt: skip
    run_id = start(hub, autonomy="full", project_ids=[pid])
    run = ended(hub, run_id)
    said = results(agent)
    assert run["status"] == "done" and run["autonomy"] == "full"
    assert "the user can undo it" in said[2] and not said[3].startswith("not done")
    assert (repo / "count.txt").read_text(encoding="utf-8").split() == ["12", "13"]
    assert said[4].startswith("not done: «Полный» asks nothing") and "deletes or cannot be undone" in said[4]
    assert said[5].startswith("not done: «Полный» asks nothing") and "the hub's own data" in said[5]
    assert said[6].startswith("Kept for good")
    rows = hub.app.state.db.call(lambda c: [dict(r) for r in c.execute(
        "SELECT tool, status, scope, decided_by FROM approvals WHERE conversation_id = ? ORDER BY created_at",
        (run_id,))])  # fmt: skip
    assert [r["tool"] for r in rows] == ["write_file", "run_command", "remember"]
    assert all((r["status"], r["scope"], r["decided_by"]) == ("allowed", "auto", "full") for r in rows)
    told = json.dumps(agent.prompts[0], ensure_ascii=False)
    assert "Autonomy: nothing is asked" in told and "never ask the user for permission" in told


def test_switched_to_full_the_card_it_waits_on_is_answered(hub, repo):  # noqa: F811
    """«Авто» asks a write; switched to «Полный» on the way, the card it waits on is answered and the rest goes
    unasked."""
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    use(hub, Scripted("agent", [
        [PLAN], [step(1, "running")],
        [("write_file", {"project": "proj", "path": "count.txt", "content": "12\n"})],  # «Авто»: a card
        [("write_file", {"project": "proj", "path": "more.txt", "content": "13\n"})],  # «Полный»: none
        [("finish", {"summary": "Записал.", "goal_met": True})],
        "Готово.",
    ]))  # fmt: skip
    run_id = start(hub, autonomy="free", project_ids=[pid])
    write = wait(lambda: [a for a in hub.get("/v1/approvals").json()["approvals"] if a["tool"] == "write_file"])[0]
    changed = hub.put(f"/v1/runs/{run_id}/autonomy", json={"autonomy": "full"}).json()
    assert changed == {"autonomy": "full", "answered": [write["id"]]}
    assert ended(hub, run_id)["status"] == "done"
    assert (repo / "count.txt").exists() and (repo / "more.txt").exists()


TELEGRAM = "C:\\Users\\u\\AppData\\Roaming\\Telegram Desktop\\Telegram.exe"
SIGNAL = "C:\\Users\\u\\AppData\\Local\\Programs\\signal-desktop\\Signal.exe"
VIBER = "C:\\Users\\u\\AppData\\Local\\Viber\\Viber.exe"


def three_programs(hub):  # noqa: F811
    """Telegram and Signal decided by no one, Viber denied; the window open (its frame and «stop», D41)."""

    def add(conn):
        for exe, name in ((TELEGRAM, "Telegram"), (SIGNAL, "Signal"), (VIBER, "Viber")):
            found, _new = programs.add_manual(conn, exe, name, "2026-11-08T00:00:00Z")
            if name == "Viber":
                programs.decide(conn, found["id"], "deny", "app", "2026-11-08T00:00:00Z")

    hub.app.state.db.call(add)
    hub.app.state.computer._watched = lambda: True


def decision(hub, name):  # noqa: F811
    return hub.app.state.db.call(lambda c: dict(c.execute("SELECT decision, decided_by FROM programs WHERE name = ?",
                                                          (name,)).fetchone()))  # fmt: skip


def test_a_program_not_allowed_yet_is_asked_by_the_hub_itself(hub, monkeypatch):  # noqa: F811
    """33.2 (D56, D43): in «Авто» Telegram was refused until the user allowed it in the settings by hand - their
    «разрешаю программу» in an answer to the agent changed nothing. Now the hub asks itself, once, with buttons:
    «Разрешить» writes the decision where the settings keep it, «Не разрешать» is the agent's no; a denied program is
    never asked about."""
    three_programs(hub)
    opened = []
    monkeypatch.setattr(pc, "start_file", opened.append)
    agent = use(hub, Scripted("agent", [
        [PLAN], [step(1, "running")],
        [("open_program", {"program": "Telegram"})], [("open_program", {"program": "Signal"})],
        [("open_program", {"program": "Viber"})], [("open_program", {"program": "Skype"})],
        [("finish", {"summary": "Открыл Telegram.", "goal_met": True})], "Готово.",
    ]))  # fmt: skip
    run_id = start(hub, autonomy="free")

    def waiting():
        return wait(lambda: [q for q in hub.get(f"/v1/runs/{run_id}/plan").json()["questions"]
                             if q["status"] == "pending"])[0]  # fmt: skip

    asked = waiting()
    assert "«Telegram»" in asked["question"] and "Программы для агента" in asked["question"]
    assert [o["label"] for o in asked["options"]] == ["Разрешить «Telegram»", "Не разрешать"]
    hub.post(f"/v1/runs/{run_id}/questions/{asked['id']}", json={"answer": "Разрешить «Telegram»"})
    asked = waiting()
    assert "«Signal»" in asked["question"]
    hub.post(f"/v1/runs/{run_id}/questions/{asked['id']}", json={"answer": "Не разрешать"})
    assert ended(hub, run_id)["status"] == "done"
    said = results(agent)
    assert said[2].startswith("started «Telegram»") and opened == [TELEGRAM]
    assert said[3].startswith("not done: the user did not allow «Signal»")
    assert "«Viber»: the user denied it" in said[4] and "no program «Skype» on this computer" in said[5]
    assert decision(hub, "Telegram") == {"decision": "allow", "decided_by": "app"}
    assert decision(hub, "Signal") == {"decision": None, "decided_by": None}
    assert len(hub.get(f"/v1/runs/{run_id}/plan").json()["questions"]) == 2  # Viber and Skype: no question


@PROGRAMS
def test_full_controls_any_program_the_user_did_not_deny(hub, monkeypatch):  # noqa: F811
    """«Полный» (33.2, D56): a program nobody decided opens with no question - its decision stays the user's to make;
    its window is seen; a denied one is neither opened nor seen."""
    three_programs(hub)
    opened = []
    monkeypatch.setattr(pc, "start_file", opened.append)
    shown = [{"id": 7, "title": "Signal", "exe": SIGNAL.lower(), "aumid": "", "pid": 70, "minimized": False},
             {"id": 8, "title": "Viber", "exe": VIBER.lower(), "aumid": "", "pid": 80, "minimized": False}]  # fmt: skip
    monkeypatch.setattr(pc, "top_windows", lambda: shown)
    monkeypatch.setattr(pc, "is_localchat", lambda pid: False)
    agent = use(hub, Scripted("agent", [
        [PLAN], [step(1, "running")], [("screen_windows", {})],
        [("open_program", {"program": "Signal"})], [("open_program", {"program": "Viber"})],
        [("finish", {"summary": "Открыл Signal.", "goal_met": True})], "Готово.",
    ]))  # fmt: skip
    run_id = start(hub, autonomy="full")
    assert ended(hub, run_id)["status"] == "done"
    said = results(agent)
    assert "7: «Signal» - Signal" in said[2] and "Viber" not in said[2]
    assert said[3].startswith("started «Signal»") and "«Viber»: the user denied it" in said[4]
    assert opened == [SIGNAL] and not hub.get(f"/v1/runs/{run_id}/plan").json()["questions"]
    assert decision(hub, "Signal") == {"decision": None, "decided_by": None}  # «Полный» decides nothing for the user
    other = start(hub, model_id="agent/m")  # «Авто»: a window of a program nobody allowed is not seen
    ended(hub, other)
    windows, _error = hub.portal.call(hub.app.state.computer.handle, other, {"name": "screen_windows", "input": {}},
                                      None, None)  # fmt: skip
    assert "Signal" not in windows and "No window of a program you may control" in windows


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's own parts and its settings (M5.4)")
def test_full_on_a_mac_asks_for_its_settings_and_never_opens_its_own_parts(hub, monkeypatch):  # noqa: F811
    """M5.4: «Полный» opens a program nobody decided with no question - not «Системные настройки» (nor «Пароли»): the
    hub asks the user for them; a part of macOS itself (Ticket Viewer, added and allowed by hand before) is never
    opened - the agent is told what it is."""
    calculator = "/System/Applications/Calculator.app/Contents/MacOS/Calculator"
    settings = "/System/Applications/System Settings.app/Contents/MacOS/System Settings"
    viewer = "/System/Library/CoreServices/Applications/Ticket Viewer.app/Contents/MacOS/Ticket Viewer"

    def add(conn):
        programs.apply_scan(conn, [
            programs.Found("aumid:com.apple.calculator", "Калькулятор", "desktop", exe=calculator,
                           aumid="com.apple.calculator"),
            programs.Found("aumid:com.apple.systempreferences", "Системные настройки", "desktop", exe=settings,
                           aumid="com.apple.systempreferences")], "2026-12-07T00:00:00Z")  # fmt: skip
        found, _new = programs.add_manual(conn, viewer, "Ticket Viewer", "2026-12-07T00:00:00Z")
        programs.decide(conn, found["id"], "allow", "app", "2026-12-07T00:00:00Z")

    hub.app.state.db.call(add)
    hub.app.state.computer._watched = lambda: True
    opened = []
    monkeypatch.setattr(pc, "start_file", opened.append)
    agent = use(hub, Scripted("agent", [
        [PLAN], [step(1, "running")],
        [("open_program", {"program": "Калькулятор"})], [("open_program", {"program": "Системные настройки"})],
        [("open_program", {"program": "Ticket Viewer"})],
        [("finish", {"summary": "Открыл калькулятор.", "goal_met": True})], "Готово.",
    ]))  # fmt: skip
    run_id = start(hub, autonomy="full")
    asked = wait(lambda: [q for q in hub.get(f"/v1/runs/{run_id}/plan").json()["questions"]
                          if q["status"] == "pending"])[0]  # fmt: skip
    assert "«Системные настройки»" in asked["question"]
    hub.post(f"/v1/runs/{run_id}/questions/{asked['id']}", json={"answer": "Не разрешать"})
    assert ended(hub, run_id)["status"] == "done"
    said = results(agent)
    assert said[2].startswith("started «Калькулятор»"), said[2]
    assert said[3].startswith("not done: the user did not allow «Системные настройки»"), said[3]
    assert "«Ticket Viewer» is a part of macOS itself" in said[4], said[4]
    assert opened == [calculator] and len(hub.get(f"/v1/runs/{run_id}/plan").json()["questions"]) == 1
    assert decision(hub, "Системные настройки") == {"decision": None, "decided_by": None}


def test_the_runs_table_takes_full_and_keeps_its_rows(tmp_path, monkeypatch):
    """Migration 051: SQLite keeps a CHECK as it was made - the table is made again, its runs kept."""
    migrating = sys.modules["hub.db.migrate"]  # hub.db re-exports the function `migrate`, hiding the module
    every = available_migrations()
    monkeypatch.setattr(migrating, "available_migrations", lambda: [m for m in every if m[0] < 51])
    db = Database(tmp_path / "hub.db")
    db.call(migrate)

    def run(conn):
        cid = store.create_conversation(conn, kind="agent_run", title="Задача")
        conn.execute("INSERT INTO agent_runs (conversation_id, profile_name, model_id, max_steps, max_minutes, task,"
                     " kind, goal, autonomy) VALUES (?, 'Агент', 'agent/m', 100, 60, 'Цель: x', 'autonomous', 'x',"
                     " 'free')", (cid,))  # fmt: skip
        return cid

    cid = db.call(run)
    full = "UPDATE agent_runs SET autonomy = 'full' WHERE conversation_id = ?"
    with pytest.raises(sqlite3.IntegrityError):
        db.call(lambda c: c.execute(full, (cid,)))
    monkeypatch.setattr(migrating, "available_migrations", lambda: every)
    assert 51 in db.call(migrate)
    kept = db.call(lambda c: dict(c.execute("SELECT * FROM agent_runs WHERE conversation_id = ?", (cid,)).fetchone()))
    assert (kept["goal"], kept["autonomy"], kept["kind"], kept["max_steps"]) == ("x", "free", "autonomous", 100)
    db.call(lambda c: c.execute(full, (cid,)))
    assert db.call(lambda c: c.execute("SELECT autonomy FROM agent_runs").fetchone()[0]) == "full"
    db.close()


def test_a_task_makes_a_word_file_and_its_report_shows_it(hub):  # noqa: F811
    """73.7: a task gets make_file as a chat does; the file it made is in data/files/<task>, its record in the report
    («made») - the window shows a card, the phone gets the file with the report."""
    from hub import telegram_media

    report_md = "# Итоги\n\n| Город | Дней |\n|---|---|\n| Самарканд | 2 |\n"
    use(hub, Scripted("agent", [
        [PLAN],
        [step(1, "running")],
        [("make_file", {"name": "Итоги", "kind": "docx", "content": report_md})],
        [step(1, "done", result="файл сделан", check="make_file вернул имя")],
        [step(2, "done", result="готово", check="таблица в файле")],
        [("finish", {"summary": "Итоги в Word.", "goal_met": True, "done": ["сделал файл"], "files": []})],
        "Итоги — в файле.",
    ]))  # fmt: skip
    run_id = start(hub, goal="Сделать итоги в Word", done_when="файл есть")
    run = ended(hub, run_id)
    sent = [t["name"] for t in hub.app.state.db.call(lambda c: json.loads(
        c.execute("SELECT tools FROM conversations WHERE id = ?", (run_id,)).fetchone()[0]))]  # fmt: skip
    assert "make_file" in sent
    [made] = run["report"]["made"]
    assert made["name"] == "Итоги.docx" and made["kind"] == "docx" and made["lines"][:2] == ["Итоги", "Город | Дней"]
    path = hub.app.state.chat.files / run_id / "Итоги.docx"
    assert path.is_file()
    files, left = telegram_media.of_report(run["report"], hub.app.state.chat.files, run_id)
    assert [f["path"] for f in files] == [path] and left == []
