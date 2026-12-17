"""Stage 82: «Авто» - the hub picks the chat's model by its rules in order and says why (82.1): a picture goes to a
model that sees, a closed project never to the cloud, a model in memory before one to load, a question too big for a
window to one it fits; paid cloud only within «Авто»'s day (82.4); the chat stays «Авто» (82.2); the window - the
picker's «Авто», the line over the answer, «Переспросить у другой» (82.3). The real hub and its base."""

from __future__ import annotations

import base64
import json

import pytest

from hub import advisor, store
from hub.db import Database, migrate
from hub.gateway.base import Model, StreamEvent
from tests.test_tools import WS_HOST, hub  # noqa: F401 - the real hub
from tests.test_ui import qapp  # noqa: F401 - offscreen: the window's test does not show on the user's screen

OPUS = Model("cloud/opus", "cloud", "opus", "Claude Opus 5.5", "cloud", {}, {"input": 4.0, "output": 20.0})
CODER = Model("local/coder", "local", "coder", "Coder", "local", {"vision": False, "context": 4096}, {})
EYE = Model("local/eye", "local", "eye", "Eye", "local", {"vision": True, "context": 32768}, {})
BIG = Model("local/big", "local", "big", "Big", "local", {"context": 32768}, {})
PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64).decode()


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "hub.db")
    database.call(migrate)

    def fill(conn):
        for model in (OPUS, CODER, EYE, BIG):
            store.upsert_model(conn, model)
        conn.execute("INSERT INTO projects (id, name, path, cloud_ok) VALUES ('p1', 'Секрет', 'x', 0)")
        conn.execute("INSERT INTO conversations (id, kind) VALUES ('closed', 'chat'), ('open', 'chat')")
        store.set_conversation_projects(conn, "closed", ["p1"])

    database.call(fill)
    yield database
    database.close()


def picked(db, **kwargs):
    return db.call(lambda conn: advisor.pick(conn, **kwargs))


def test_autos_rules_in_order_and_its_reason_in_words(db):
    """82.1: a picture - the model that sees; a closed project - never the cloud, and said; of two that fit, the one in
    memory; a question too big for a window - one it fits; no day budget - no paid cloud."""
    seen = picked(db, conversation_id="open", pictures=True)
    assert seen["model_id"] == "local/eye" and "видит картинки" in seen["reason"]

    memory = picked(db, conversation_id="open", loaded={"big"})
    assert memory["model_id"] == "local/big" and memory["reasons"][0] == "уже в видеопамяти"

    big = picked(db, conversation_id="open", loaded={"coder"}, prompt_tokens=10_000)
    assert big["model_id"] != "local/coder" and "вопрос помещается" in big["reason"]

    db.call(lambda conn: advisor.set_auto_day(conn, 5.0))  # paid cloud allowed now - but not to a closed project
    closed = picked(db, conversation_id="closed")
    assert closed["model_id"].startswith("local/") and "проект закрыт от облака" in closed["reason"]
    assert picked(db, conversation_id="closed", local_only=False)["model_id"] != "cloud/opus"
    assert picked(db, conversation_id="open", local_only=True)["model_id"] != "cloud/opus"


def test_paid_cloud_only_within_autos_day(db):
    """82.4: no day set - «Авто» takes no paid cloud model; a day set - it may; the day spent - only free ones, and the
    reason says so; a limit of $0 - local ones only."""
    db.call(lambda conn: conn.execute("UPDATE models SET enabled = 0 WHERE id IN ('local/eye', 'local/big')"))
    assert picked(db, conversation_id="open")["model_id"] == "local/coder"
    db.call(lambda conn: advisor.set_auto_day(conn, 1.0))
    assert picked(db, conversation_id="open")["model_id"] == "cloud/opus"

    def spend(conn):
        conn.execute("INSERT INTO usage (model_id, cost_usd, meta) VALUES ('cloud/opus', 0.999, ?)",
                     (json.dumps({"auto": {"model_id": "cloud/opus"}}),))  # fmt: skip

    db.call(spend)
    spent = picked(db, conversation_id="open")
    assert spent["model_id"] == "local/coder" and "бюджет «Авто» на сегодня исчерпан" in spent["reason"]
    assert db.call(advisor.auto_spent) == pytest.approx(0.999)
    db.call(lambda conn: advisor.set_auto_day(conn, 0))
    assert picked(db, conversation_id="open")["model_id"] == "local/coder"
    db.call(lambda conn: conn.execute("UPDATE models SET enabled = 0"))
    with pytest.raises(advisor.AutoError):
        picked(db, conversation_id="open")


class Says:
    """A provider of a few models; each answers its name. What each was asked, kept."""

    def __init__(self, *models):
        self.name = models[0].provider
        self.models = list(models)
        self.asked: list[str] = []

    async def list_models(self):
        return self.models

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None, **more):
        self.asked.append(model_ref)
        yield StreamEvent("content", f"Отвечает {model_ref}.")
        yield StreamEvent("end", usage={"input_tokens": 100, "output_tokens": 10}, stop_reason="end_turn")


def ask(hub, conv, text, model, files=None):  # noqa: F811
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        sent = hub.post(f"/v1/conversations/{conv}/messages", json={"content": text, "model_id": model,
                                                                    "files": files or []})  # fmt: skip
        assert sent.status_code == 202, sent.text
        while ws.receive_json()["type"] not in ("chat.done", "chat.error"):
            pass
    return [m for m in hub.get(f"/v1/conversations/{conv}").json()["messages"] if m["role"] == "assistant"][-1]


def test_a_message_to_auto_goes_to_its_pick_and_the_chat_stays_auto(hub):  # noqa: F811
    """82.1 + 82.2 through the hub: «auto» sends to the picked model - the seeing one with a picture - and the answer
    carries which and why; the chat's choice is kept as «auto» though a real model answered; a message to a model by
    name makes the chat that model's again."""
    local = Says(Model("local/coder", "local", "coder", "Coder", "local", {"vision": False}, {}),
                 Model("local/eye", "local", "eye", "Eye", "local", {"vision": True}, {}))  # fmt: skip
    hub.app.state.gateway.register(local)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    answer = ask(hub, conv, "Что на картинке?", "auto", files=[{"name": "cat.png", "data": PNG}])
    assert local.asked[-1] == "eye" and answer["model_id"] == "local/eye"
    assert answer["usage"]["auto"]["name"] == "Eye" and "видит картинки" in answer["usage"]["auto"]["reason"]
    assert hub.get(f"/v1/conversations/{conv}").json()["model_choice"] == "auto"
    ask(hub, conv, "А теперь ты", "local/coder")
    assert hub.get(f"/v1/conversations/{conv}").json()["model_choice"] is None
    assert hub.post("/v1/advice/pick", json={"conversation_id": conv, "pictures": True}).json()["model_id"] == \
        "local/eye"  # fmt: skip
    assert hub.put("/v1/advice/auto", json={"day_usd": 0.5}).json()["day_usd"] == 0.5
    assert hub.get("/v1/advice").json()["auto"]["model_id"] in ("local/coder", "local/eye")


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_auto_in_the_window(hub, qapp):  # noqa: F811
    """82.3 on the real hub, the window offscreen: «Авто» first in the picker; chosen, the answer's line says «Авто:
    «…» — …» with «Переспросить у другой»; the chat read again stays «Авто»."""
    from tests.test_together import window_on
    from tests.test_ui import wait_until

    local = Says(Model("local/coder", "local", "coder", "Coder", "local", {}, {}))
    hub.app.state.gateway.register(local)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    with window_on(hub, qapp) as quick:
        app = quick.controller
        app.setMode("chats")
        pane = app.pane
        wait_until(lambda: "local/coder" in app.models)
        pane.load_advice()
        wait_until(lambda: any(i.get("id") == "auto" and "Coder" in i["note"] for i in pane.pickerItems))
        auto = next(i for i in pane.pickerItems if i.get("id") == "auto")
        assert auto["name"] == "Авто" and "Coder" in auto["note"]
        pane.chooseModel("auto")
        assert pane.modelId == "auto" and pane.modelName == "Авто"
        conv = hub.post("/v1/conversations", json={}).json()["id"]
        app.openChat(conv)
        wait_until(lambda: pane.current == conv)
        pane.chooseModel("auto")
        with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
            ws.receive_json()
            pane.send("Привет")
            while True:
                event = ws.receive_json()
                app.on_event(event)
                if event["type"] in ("chat.done", "chat.error"):
                    break
        app.openChat(conv)  # read again: the answer's line, and the chat still «Авто»
        wait_until(lambda: any((r.get("notice") or "").startswith("Авто: «Coder»") for r in pane.messages.rows))
        row = next(r for r in pane.messages.rows if r.get("auto"))
        assert row["notice"].startswith("Авто: «Coder»")
        pane._model_id = "local/coder"  # as a window that opens the chat anew
        pane._shown = None
        app.openChat(conv)
        wait_until(lambda: pane.modelId == "auto")
        assert quick.warnings == []
