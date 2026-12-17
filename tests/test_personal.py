"""Stage 83: «Фильтр личного» - labels for personal values and the table that stays here (83.1); on the way to a
cloud model: the request without them, the answer with them, as it streams too, a tool called with a label getting
the real value, a local model getting the text as it is (83.2); names by a local model, asked once, and the rules
alone without one - said (83.3); what went to the cloud (83.4); the judge's question with labels too (83.6). The real
hub; the models answer by their scripts and keep what they were asked."""

from __future__ import annotations

import json

import pytest

from hub import personal
from hub.gateway.base import Model, StreamEvent
from tests.test_tools import WS_HOST, hub  # noqa: F401 - the real hub
from tests.test_ui import qapp  # noqa: F401 - offscreen: the window's test does not show on the user's screen

PHONE = "+7 (999) 123-45-67"
MAIL = "ivan.petrov@example.com"


def test_labels_one_for_each_value_and_back_again():
    """83.1: a phone and an e-mail become labels; the same value is the same label in another message; the real
    values come back; amounts and dates stay; «Ивану» and «Иван» of the person's words - one label; a label cut
    between two pieces of a stream comes back whole."""
    table = personal.Table("c")
    first = f"Позвоните Ивану: {PHONE}, почта {MAIL}. Сумма 100 000 000 руб., срок 17.12.2026."
    for kind, value in personal.by_rules(first, ["Иван"]):
        table.label_of(kind, value)
    masked = table.mask(first)
    assert PHONE not in masked and MAIL not in masked and "Ивану" not in masked
    assert "[PHONE_1]" in masked and "[EMAIL_1]" in masked and "[WORD_1]" in masked
    assert "100 000 000" in masked and "17.12.2026" in masked
    second = f"Иван ждёт звонка на {PHONE}."
    for kind, value in personal.by_rules(second, ["Иван"]):
        table.label_of(kind, value)
    assert table.mask(second) == "[WORD_1] ждёт звонка на [PHONE_1]."
    assert table.unmask(masked).replace("Иван:", "Ивану:") == first
    stream = personal.Unmasker(table)
    said = (
        "".join(stream.feed(p) for p in ["Звоню на [PHO", "NE_1] и пишу на [EMAIL", "_1]", " — [WO"]) + stream.flush()
    )
    assert said == f"Звоню на {PHONE} и пишу на {MAIL} — [WO"
    assert table.unmask_value({"to": "[EMAIL_1]", "list": ["[PHONE_1]"]}) == {"to": MAIL, "list": [PHONE]}
    kept = personal.by_rules(first, keep={MAIL})
    assert all(value != MAIL for _kind, value in kept)


class Recorder:
    """A provider of one model: each request kept; its answers by `script` - text pieces, or a tool call."""

    def __init__(self, name, locality, script=None, finds=None):
        self.name = name
        self.models = [Model(f"{name}/m", name, "m", name.title(), locality, {}, {})]
        self.script = list(script or [])
        self.finds = finds
        self.asked: list[list[dict]] = []

    async def list_models(self):
        return self.models

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None, **more):
        self.asked.append(messages)
        if self.finds is not None and messages[0]["content"] == personal.FIND_SYSTEM:
            yield StreamEvent("content", json.dumps(self.finds, ensure_ascii=False))
            yield StreamEvent("end", usage={"input_tokens": 10, "output_tokens": 5}, stop_reason="end_turn")
            return
        step = self.script.pop(0) if self.script else ["Готово."]
        if isinstance(step, dict):  # a tool call
            yield StreamEvent("end", usage={"input_tokens": 10, "output_tokens": 5}, stop_reason="tool_use",
                              tool_calls=[step])  # fmt: skip
            return
        for piece in step:
            yield StreamEvent("content", piece)
        yield StreamEvent("end", usage={"input_tokens": 10, "output_tokens": 5}, stop_reason="end_turn")


def providers(hub, *found):  # noqa: F811
    for provider in found:
        hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)


def turn(hub, conv, text, model):  # noqa: F811
    deltas = []
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(f"/v1/conversations/{conv}/messages", json={"content": text, "model_id": model})
        while True:
            event = ws.receive_json()
            if event["type"] == "chat.delta":
                deltas.append(event["payload"]["text"])
            if event["type"] in ("chat.done", "chat.error"):
                break
    return "".join(deltas), hub.get(f"/v1/conversations/{conv}").json()["messages"]


def sent_text(asked: list[dict]) -> str:
    return json.dumps(asked, ensure_ascii=False)


def test_the_cloud_gets_labels_the_answer_and_the_tool_get_the_values(hub):  # noqa: F811
    """83.2 + 83.4: the filter on for the chat - no phone in the cloud's request; the answer streamed with a label cut
    in two is shown with the real phone; canvas_create called with a label writes the real value; what went is kept
    with its table; a local model gets the text as it is; the filter off - the cloud gets it as it is."""
    sky = Recorder("sky", "cloud", script=[
        {"id": "c1", "name": "canvas_create", "input": {"title": "Контакты", "content": "Телефон: [PHONE_1]"}},
        ["Записал ваш телефон [PHO", "NE_1] в холст."]])  # fmt: skip
    ground = Recorder("ground", "local")
    providers(hub, sky, ground)
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    assert hub.put(f"/v1/conversations/{conv}/personal", json={"own": True}).json()["on"]
    shown, messages = turn(hub, conv, f"Запиши мой телефон {PHONE} в холст", "sky/m")
    assert all(PHONE not in sent_text(asked) for asked in sky.asked) and "[PHONE_1]" in sent_text(sky.asked[0])
    assert shown == f"Записал ваш телефон {PHONE} в холст."
    assert messages[-1]["content"][0]["text"] == f"Записал ваш телефон {PHONE} в холст."
    canvas = hub.get("/v1/canvases", params={"conversation_id": conv}).json()["canvases"][0]
    whole = hub.get(f"/v1/canvases/{canvas['id']}").json()
    assert PHONE in json.dumps(whole, ensure_ascii=False)
    question = next(m for m in messages if m["role"] == "user")
    went = hub.get(f"/v1/conversations/{conv}/sent/{question['id']}").json()
    assert "[PHONE_1]" in went["text"] and PHONE not in went["text"]
    assert went["labels"] == [{"label": "[PHONE_1]", "value": PHONE, "kind": "PHONE"}]

    turn(hub, conv, f"А теперь ты: мой телефон {PHONE}", "ground/m")
    assert PHONE in sent_text(ground.asked[-1])  # a local model: the text as it is

    plain = hub.post("/v1/conversations", json={}).json()["id"]
    turn(hub, plain, f"Мой телефон {PHONE}", "sky/m")
    assert PHONE in sent_text(sky.asked[-1])  # the filter is off by default


def test_names_by_the_local_model_once_and_the_rules_alone_without_one(hub):  # noqa: F811
    """83.3: a local model named a name - it goes to the cloud as a label, the same text is not asked again; with no
    local model the rules work alone and the window is told."""
    sky = Recorder("sky", "cloud", script=[["Передам."], ["Ещё раз передам."]])
    providers(hub, sky)
    hub.put("/v1/personal", json={"all": True})
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(
            f"/v1/conversations/{conv}/messages", json={"content": f"Петру Сидорову: {PHONE}", "model_id": "sky/m"}
        )
        said = []
        while True:
            event = ws.receive_json()
            said.append(event)
            if event["type"] in ("chat.done", "chat.error"):
                break
    assert any(e["type"] == "personal.warning" and "нет локальной модели" in e["payload"]["text"] for e in said)
    assert PHONE not in sent_text(sky.asked[-1])  # the rules worked

    finder = Recorder("finder", "local", finds={"names": ["Петру Сидорову"], "addresses": ["ул. Ленина, 5"]})
    providers(hub, finder)
    text = "Передай Петру Сидорову привет, он живёт на ул. Ленина, 5"
    turn(hub, conv, text, "sky/m")
    sent = sent_text(sky.asked[-1])
    assert "Сидоров" not in sent and "Ленина" not in sent and "[NAME_1]" in sent and "[ADDRESS_1]" in sent
    asked_finder = len(finder.asked)
    turn(hub, conv, "И ещё раз: " + text, "sky/m")
    assert len(finder.asked) == asked_finder + 1  # the new words only: the old text is known
    assert "Сидоров" not in sent_text(sky.asked[-1])


def test_the_judges_question_to_a_cloud_model_goes_with_labels(hub):  # noqa: F811
    """83.6: a question outside the chat's turns (the judge's) to a cloud model - with labels; what it answers is
    read with the real values."""
    sky = Recorder("sky", "cloud", script=[['{"verdict": "[PHONE_1]"}']])
    providers(hub, sky)
    hub.put("/v1/personal", json={"all": True})

    async def ask():
        return await hub.app.state.judge.complete("sky/m", "Answer JSON.", f"Чей это телефон: {PHONE}?",
                                                  lambda text: json.loads(text), conversation_id=None,
                                                  meta={"kind": "test"}, form="{}")  # fmt: skip

    found = hub.portal.call(ask)
    assert PHONE not in sent_text(sky.asked[-1]) and found["verdict"] == PHONE
    words = hub.put("/v1/personal/words", json={"words": ["Проект Альфа"], "keep": ["Альфа-Банк"]}).json()
    assert words == {"words": ["Проект Альфа"], "keep": ["Альфа-Банк"]}
    assert hub.get("/v1/personal").json()["all"] is True


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_the_filter_in_the_chats_inspector(hub, qapp):  # noqa: F811
    """83.5 on the real hub, the window offscreen: the chat's switch on, a message to a cloud model - «Что ушло в
    облако» shows the text with labels and the table; «Скрыть ещё это» hides a word; «Не скрывать» lets it go."""
    from tests.test_together import window_on
    from tests.test_ui import wait_until

    sky = Recorder("sky", "cloud", script=[["Принял."]])
    providers(hub, sky)
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    with window_on(hub, qapp) as quick:
        app = quick.controller
        app.setMode("chats")
        app.openChat(conv)
        pane = app.pane
        wait_until(lambda: pane.current == conv)
        pane.loadPersonal()
        wait_until(lambda: pane.personal.get("own", "?") is None)
        assert not pane.personal["on"] and pane.personal["finder"] is None
        pane.setChatPersonal("on")
        wait_until(lambda: pane.personal.get("own") is True)
        turn(hub, conv, f"Мой телефон {PHONE}", "sky/m")
        pane.loadPersonal()
        wait_until(lambda: bool(pane.personal.get("sent")))
        assert pane.personal["sent"]["labels"] == [{"label": "[PHONE_1]", "value": PHONE, "kind": "PHONE"}]
        assert "[PHONE_1]" in pane.personal["sent"]["text"]
        pane.hideAlso("Проект Альфа")
        wait_until(lambda: pane.personal.get("words") == ["Проект Альфа"])
        pane.letGo("Проект Альфа")
        wait_until(lambda: pane.personal.get("keep") == ["Проект Альфа"] and pane.personal.get("words") == [])
        assert quick.warnings == []
