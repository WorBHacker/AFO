"""Stage 81: «Совет моделей» - another model's answer beside an answer, not in the next turn's history; a cloud model
refused where a local one saw a closed project (81.1); two cloud models at once, two local ones in turn, a stop of one
leaving the other (81.2); the price before a start and the budget it would cross (81.3); the summary of differences -
none for identical answers (81.5); the window's tabs and «Совет» at the input (81.4, 81.6). The real hub; the models
answer by their scripts."""

from __future__ import annotations

import asyncio
import json
import time

import pytest

from hub import budgets
from hub import council as cl
from hub.gateway.base import Model, StreamEvent
from tests.test_tools import WS_HOST, hub  # noqa: F401 - the real hub
from tests.test_ui import qapp  # noqa: F401 - offscreen: the window's test does not show on the user's screen


class Says:
    """A provider of one model: it answers `text` piece by piece (`slow` seconds a piece); `summary` - what it
    answers when asked to compare. Each question kept with when it began and ended."""

    def __init__(self, name, locality="local", text="Ответ", slow=0.0, prices=None, summary=None):
        self.name = name
        self.models = [Model(f"{name}/m", name, "m", name.title(), locality, {}, prices or {})]
        self.text, self.slow, self.summary = text, slow, summary
        self.asked: list[tuple[list, float, float]] = []

    async def list_models(self):
        return self.models

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None, **more):
        began = time.monotonic()
        answer = self.summary if self.summary and messages[0]["content"] == cl.SUMMARY_SYSTEM else self.text
        for piece in answer.split(" "):
            if cancel.is_set():
                break
            if self.slow:
                await asyncio.sleep(self.slow)
            yield StreamEvent("content", piece + " ")
        self.asked.append((messages, began, time.monotonic()))
        yield StreamEvent("end", usage={"input_tokens": 1000, "output_tokens": 200}, stop_reason="end_turn")


def models(hub, *providers):  # noqa: F811
    for provider in providers:
        hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    return providers


def chat(hub, text="Сколько планет в Солнечной системе?", model="main/m"):  # noqa: F811
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(f"/v1/conversations/{conv}/messages", json={"content": text, "model_id": model})
        while ws.receive_json()["type"] not in ("chat.done", "chat.error"):
            pass
    answer = [m for m in hub.get(f"/v1/conversations/{conv}").json()["messages"] if m["role"] == "assistant"][-1]
    return conv, answer["id"]


def ended(hub, message_id, count, wait_s=30):  # noqa: F811
    until = time.monotonic() + wait_s
    while time.monotonic() < until:
        found = hub.get(f"/v1/messages/{message_id}/council").json()["answers"]
        if len(found) >= count and all(a["status"] != "running" for a in found):
            return found
        time.sleep(0.05)
    raise AssertionError(f"still running: {found}")


def test_another_models_answer_stands_beside_and_the_next_turn_knows_only_the_main(hub):  # noqa: F811
    """81.1: «Спросить ещё у…» - the second model answers the same question beside the answer; the chat's next
    turn is asked with the main answer only."""
    main, other = models(hub, Says("main", text="Восемь планет."), Says("other", text="Восемь, Плутон не в счёт."))
    conv, mid = chat(hub)
    made = hub.post(f"/v1/messages/{mid}/council", json={"model_id": "other/m"})
    assert made.status_code == 201, made.text
    [found] = ended(hub, mid, 1)
    assert found["status"] == "done" and found["text"].strip() == "Восемь, Плутон не в счёт."
    asked = other.asked[0][0]
    assert asked[-1] == {"role": "user", "content": "Сколько планет в Солнечной системе?"}  # text only, no tools
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(f"/v1/conversations/{conv}/messages", json={"content": "А спутников?", "model_id": "main/m"})
        while ws.receive_json()["type"] not in ("chat.done", "chat.error"):
            pass
    sent = json.dumps(main.asked[-1][0], ensure_ascii=False)
    assert "Восемь планет." in sent and "Плутон" not in sent
    assert hub.get(f"/v1/conversations/{conv}/council").json()["messages"][str(mid)]["answers"][0]["id"] == found["id"]


def test_a_cloud_model_is_refused_where_a_local_one_saw_a_closed_project(hub, tmp_path):  # noqa: F811
    """81.1 (D10): a chat where a local model answered with a project closed to the cloud in front of it - a cloud
    model is not taken into its council."""
    models(hub, Says("main"), Says("sky", locality="cloud"))
    folder = tmp_path / "secret"
    folder.mkdir()
    project = hub.post("/v1/projects", json={"path": str(folder), "name": "Секрет"}).json()
    hub.put(f"/v1/projects/{project['id']}", json={"cloud_ok": False})
    conv = hub.post("/v1/conversations", json={}).json()["id"]

    def seen(conn):
        from hub import store

        store.add_message(conn, conv, "system", [{"type": "text", "key": f"project:{project['id']}",
                                                  "cloud_ok": False, "text": "код проекта"}])  # fmt: skip
        store.add_message(conn, conv, "user", [{"type": "text", "text": "Что в проекте?"}])
        return store.add_message(conn, conv, "assistant", [{"type": "text", "text": "Там код."}],
                                 model_id="main/m").id  # fmt: skip

    mid = hub.app.state.db.call(seen)
    refused = hub.post(f"/v1/messages/{mid}/council", json={"model_id": "sky/m"})
    assert refused.status_code == 409 and "Секрет" in refused.json()["detail"]
    assert hub.post(f"/v1/messages/{mid}/council", json={"model_id": "main/m"}).status_code == 201  # a local one may


def test_two_cloud_models_at_once_two_local_in_turn_and_a_stop_ends_one(hub):  # noqa: F811
    """81.2: two cloud models' answers overlap in time; two local ones do not; a stop ends one answer, the other goes
    on to its end."""
    words = " ".join(["слово"] * 12)
    _main, a, b, c, d = models(hub, Says("main"), Says("ca", "cloud", words, 0.03), Says("cb", "cloud", words, 0.03),
                               Says("la", text=words, slow=0.03), Says("lb", text=words, slow=0.03))  # fmt: skip
    _conv, mid = chat(hub)
    hub.post(f"/v1/messages/{mid}/council", json={"model_id": "ca/m"})
    hub.post(f"/v1/messages/{mid}/council", json={"model_id": "cb/m"})
    ended(hub, mid, 2)
    (_m1, a0, a1), (_m2, b0, b1) = a.asked[0], b.asked[0]
    assert a0 < b1 and b0 < a1  # at once

    _conv, mid = chat(hub)
    hub.post(f"/v1/messages/{mid}/council", json={"model_id": "la/m"})
    hub.post(f"/v1/messages/{mid}/council", json={"model_id": "lb/m"})
    ended(hub, mid, 2)
    (_m1, c0, c1), (_m2, d0, d1) = c.asked[0], d.asked[0]
    assert c1 <= d0 or d1 <= c0  # in turn

    slow = " ".join(["долго"] * 60)
    a.text = b.text = slow
    _conv, mid = chat(hub)
    first = hub.post(f"/v1/messages/{mid}/council", json={"model_id": "ca/m"}).json()
    hub.post(f"/v1/messages/{mid}/council", json={"model_id": "cb/m"})
    time.sleep(0.2)
    assert hub.post(f"/v1/council/{first['id']}/cancel").json()["cancelled"]
    found = {x["model_id"]: x for x in ended(hub, mid, 2)}
    assert found["ca/m"]["status"] == "cancelled" and found["cb/m"]["status"] == "done"
    assert found["cb/m"]["text"].strip() == slow


def test_the_price_before_a_start_and_the_budget_it_would_cross(hub):  # noqa: F811
    """81.3: the council's next question priced model by model; a budget it would go over is named before the
    start; local models answering in turn are said."""
    models(hub, Says("main"), Says("ca", "cloud", prices={"input": 3.0, "output": 15.0}),
           Says("cb", "cloud", prices={"input": 1.0, "output": 5.0}), Says("la"))  # fmt: skip
    conv, _mid = chat(hub)
    asked = {"model_ids": ["ca/m", "cb/m", "la/m"], "text": "Расскажи подробнее"}
    found = hub.post(f"/v1/conversations/{conv}/estimate", json=asked).json()
    by = {m["id"]: m for m in found["models"]}
    assert by["ca/m"]["usd"] > by["cb/m"]["usd"] > 0 and by["la/m"]["usd"] == 0 and by["la/m"]["local"]
    assert found["total_usd"] == pytest.approx(by["ca/m"]["usd"] + by["cb/m"]["usd"]) and found["over"] == []
    limit = {"scope": "provider", "scope_ref": "ca", "period": "month", "soft_usd": None, "hard_usd": 0.0001,
             "hard_action": "block"}  # fmt: skip
    hub.app.state.db.call(lambda conn: budgets.upsert_budget(conn, **limit))
    dear = hub.post(f"/v1/conversations/{conv}/estimate", json={"model_ids": ["ca/m"], "text": "Ещё"}).json()
    assert dear["over"] and "«Ca»" in dear["over"][0]
    two = hub.post(f"/v1/conversations/{conv}/estimate", json={"model_ids": ["main/m", "la/m"], "text": "x"}).json()
    assert two["local_turns"]


def test_the_summary_says_where_they_differ_and_none_for_the_same_words(hub):  # noqa: F811
    """81.5: three different answers - the chat's model says the points of difference by the models' names; the
    same answer from all - «расхождений нет», asked of no model."""
    differ = [{"point": "Плутон", "positions": {"Main": "не упомянут", "Other": "не в счёт"}}]
    summary = json.dumps({"agree": ["планет восемь"], "differ": differ}, ensure_ascii=False)
    main, _other, _third = models(hub, Says("main", text="Восемь планет.", summary=summary),
                                  Says("other", text="Восемь, Плутон не в счёт."),
                                  Says("third", text="Восемь больших планет."))  # fmt: skip
    _conv, mid = chat(hub)
    hub.post(f"/v1/messages/{mid}/council", json={"model_id": "other/m"})
    hub.post(f"/v1/messages/{mid}/council", json={"model_id": "third/m"})
    ended(hub, mid, 2)
    assert hub.post(f"/v1/messages/{mid}/council", json={"model_id": "third/m"}).status_code == 422  # three at most
    found = hub.post(f"/v1/messages/{mid}/council/summary").json()
    assert found["agree"] == ["планет восемь"] and found["differ"][0]["point"] == "Плутон"
    compared = next(m for m, _b, _e in main.asked if m[0]["content"] == cl.SUMMARY_SYSTEM)[-1]["content"]
    assert "«Other»" in compared and "«Third»" in compared

    same, _twin = models(hub, Says("same", text="Да."), Says("twin", text="Да."))
    asked_before = len(same.asked)
    _conv, mid = chat(hub, model="same/m")
    hub.post(f"/v1/messages/{mid}/council", json={"model_id": "twin/m"})
    ended(hub, mid, 1)
    plain = hub.post(f"/v1/messages/{mid}/council/summary").json()
    assert plain["differ"] == [] and len(same.asked) == asked_before + 1  # the chat's answer only: no comparing


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_the_councils_tabs_in_the_window_and_council_at_the_input(hub, qapp):  # noqa: F811
    """81.4 + 81.6 on the real hub, the window offscreen: «Спросить ещё у…» puts the other model's answer as a tab
    under the answer as it is written; a window that reads the chat again shows the tabs as they were; «Совет» at the
    input asks its model after the chat's next answer."""
    from tests.test_together import window_on
    from tests.test_ui import item_named, wait_until

    models(hub, Says("main", text="Восемь планет."), Says("other", text="Восемь, Плутон не в счёт.", slow=0.02))
    conv, mid = chat(hub)
    events = hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST})
    with window_on(hub, qapp) as quick, events as ws:
        ws.receive_json()
        app = quick.controller
        app.setMode("chats")
        quick.window.resize(1400, 860)
        app.openChat(conv)
        pane = app.pane
        wait_until(lambda: pane.current == conv)
        view = app.council_view

        def heard(until):
            while True:
                event = ws.receive_json()
                if event["type"].startswith(("council.", "chat.done")):
                    app.on_event(event)
                    if event["type"] == until:
                        return event

        view.ask(f"m{mid}", "other/m")
        heard("council.done")
        wait_until(lambda: (view.all.get(str(mid)) or {}).get("answers", [{}])[0].get("status") == "done")
        area = quick.areas.area_of(pane)
        block = item_named(area, "councilBlock")
        wait_until(lambda: block is not None and block.property("visible"))
        assert view.all[str(mid)]["answers"][0]["name"] == "Other"
        assert view.all[str(mid)]["answers"][0]["text"].strip() == "Восемь, Плутон не в счёт."

        view._all, view._followed = {}, set()  # a window that reads the chat again
        view.follow(conv)
        wait_until(lambda: len((view.all.get(str(mid)) or {}).get("answers", [])) == 1)

        pane.toggleCouncilModel("other/m")
        assert pane.councilModels == ["other/m"]
        pane.chooseModel("main/m")
        pane.send("А спутников?")
        heard("chat.done")
        messages = hub.get(f"/v1/conversations/{conv}").json()["messages"]
        second = [m for m in messages if m["role"] == "assistant"][-1]["id"]
        wait_until(lambda: len((view.all.get(str(second)) or {}).get("answers", [])) == 1)  # asked by «Совет»
        heard("council.done")
        wait_until(lambda: view.all[str(second)]["answers"][0]["status"] == "done")
        assert quick.warnings == []
