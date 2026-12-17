"""Stage 90: «Персонажи» - made, changed, deleted with its chats kept and its memory asked about, its portrait in
AFO's data (90.1); its chat's prompt holds its nature and greeting, a plain chat's does not, the person's words come
first (90.2); its facts its own, never another's or a plain chat's, personal ones not to a cloud model (90.3); a quiet
chat put into its memory and a new chat «a week later» told it, nothing with «не помнить» (90.4); a card of the common
format read from a PNG built chunk by chunk, a PNG without one said, invisible characters warned of (90.6). The real
hub; the models answer by their scripts, the clock is the test's."""

from __future__ import annotations

import base64
import json
import struct
import zlib

import pytest

from hub import memory, personas
from hub.gateway.base import Model, StreamEvent
from tests.test_tools import WS_HOST, hub  # noqa: F401 - the real hub
from tests.test_ui import qapp  # noqa: F401 - offscreen: the window's test does not show on the user's screen


class Keeps:
    """A model that keeps each request; asked to sum up a talk, it gives facts."""

    def __init__(self, name, locality="local", facts=None):
        self.name = name
        self.models = [Model(f"{name}/m", name, "m", name.title(), locality, {}, {})]
        self.facts = facts or ["Пользователь любит чай с мятой", "Его кота зовут Барсик"]
        self.asked: list[list[dict]] = []

    async def list_models(self):
        return self.models

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None, **more):
        self.asked.append(messages)
        if messages[0]["content"] == personas.SUM_SYSTEM:
            yield StreamEvent("content", json.dumps({"facts": self.facts}, ensure_ascii=False))
        else:
            yield StreamEvent("content", "Привет-привет!")
        yield StreamEvent("end", usage={"input_tokens": 10, "output_tokens": 5}, stop_reason="end_turn")


def providers(hub, *found):  # noqa: F811
    for provider in found:
        hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)


def turn(hub, conv, text, model):  # noqa: F811
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(f"/v1/conversations/{conv}/messages", json={"content": text, "model_id": model})
        while ws.receive_json()["type"] not in ("chat.done", "chat.error"):
            pass


def png(chunks: list[tuple[bytes, bytes]]) -> bytes:
    """A PNG of one pixel with these chunks before its end, built here chunk by chunk."""

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    head = chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
    pixel = chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
    return b"\x89PNG\r\n\x1a\n" + head + pixel + b"".join(chunk(k, v) for k, v in chunks) + chunk(b"IEND", b"")


def card(**data) -> bytes:
    payload = {"spec": "chara_card_v2", "data": data}
    return png([(b"tEXt", b"chara\x00" + base64.b64encode(json.dumps(payload).encode()))])


def test_a_persona_made_changed_and_deleted_its_portrait_kept(hub):  # noqa: F811
    """90.1: made, changed; its portrait in AFO's data; deleted - its chat stays a plain one, its memory deleted or
    kept as the person's own, as asked."""
    made = hub.post("/v1/personas", json={"name": "Мира", "nature": "Добрая и весёлая", "greeting": "Привет! Я Мира."})
    assert made.status_code == 201 and made.json()["remember"] is True
    persona = made.json()
    changed = hub.put(f"/v1/personas/{persona['id']}", json={"nature": "Добрая, весёлая, любит загадки"}).json()
    assert changed["nature"].endswith("загадки") and changed["greeting"] == "Привет! Я Мира."
    picture = png([])
    hub.put(f"/v1/personas/{persona['id']}/portrait", json={"data": base64.b64encode(picture).decode()})
    assert hub.get(f"/v1/personas/{persona['id']}/portrait").content == picture
    assert (hub.app.state.personas.folder / f"{persona['id']}.png").is_file()
    conv = hub.post(f"/v1/personas/{persona['id']}/chat").json()["conversation_id"]
    hub.app.state.db.call(lambda conn: memory.add_fact(conn, "Любит чай", source="test", personal=True,
                                                       cloud_ok=False, persona=persona["id"]))  # fmt: skip
    gone = hub.delete(f"/v1/personas/{persona['id']}", params={"memory": "false"}).json()
    assert gone["chats"] == 1 and gone["facts"] == 1
    assert hub.get(f"/v1/conversations/{conv}").json()["persona"] is None
    kept = hub.app.state.db.call(lambda conn: memory.facts(conn, persona=None))
    assert [f["text"] for f in kept] == ["Любит чай"]  # the person's own now


def test_its_prompt_its_own_memory_and_the_cloud(hub):  # noqa: F811
    """90.2 + 90.3: a persona's chat is told its nature and greeting and the facts kept before it began, the person's
    words first in the request; a plain chat - none of it; another persona does not find its facts; a cloud model is
    not given personal ones."""
    ground, sky = Keeps("ground"), Keeps("sky", "cloud")
    providers(hub, ground, sky)
    mira = hub.post("/v1/personas", json={"name": "Мира", "nature": "Добрая", "greeting": "Привет! Я Мира."}).json()
    other = hub.post("/v1/personas", json={"name": "Ник", "nature": "Строгий"}).json()
    hub.app.state.db.call(lambda conn: memory.add_fact(conn, "Пользователя зовут Алёша", source="test",
                                                       personal=True, cloud_ok=False, persona=mira["id"]))  # fmt: skip
    conv = hub.post(f"/v1/personas/{mira['id']}/chat").json()["conversation_id"]
    turn(hub, conv, "Как дела?", "ground/m")
    asked = ground.asked[-1]
    assert "You are Мира" in asked[0]["content"] and "Привет! Я Мира." in asked[0]["content"]
    assert "Алёша" in asked[0]["content"] and asked[1]["role"] == "user"
    assert hub.get(f"/v1/conversations/{conv}").json()["persona"]["greeting"] == "Привет! Я Мира."
    plain = hub.post("/v1/conversations", json={}).json()["id"]
    turn(hub, plain, "Как дела?", "ground/m")
    assert "Мира" not in json.dumps(ground.asked[-1], ensure_ascii=False)
    nick = hub.post(f"/v1/personas/{other['id']}/chat").json()["conversation_id"]
    turn(hub, nick, "Как дела?", "ground/m")
    assert "Алёша" not in json.dumps(ground.asked[-1], ensure_ascii=False)
    found = hub.app.state.db.call(lambda conn: memory.recall(conn, nick, "Алёша", cloud=False, persona=other["id"]))
    assert "Алёша" not in found
    cloud = hub.post(f"/v1/personas/{mira['id']}/chat").json()["conversation_id"]
    turn(hub, cloud, "Как дела?", "sky/m")
    assert (
        "Алёша" not in json.dumps(sky.asked[-1], ensure_ascii=False) and "You are Мира" in sky.asked[-1][0]["content"]
    )


def test_a_quiet_chat_is_put_into_its_memory_and_a_week_later_it_remembers(hub, monkeypatch):  # noqa: F811
    """90.4: the chat quiet past the pause - its facts asked of a local model and kept as the persona's personal ones;
    a new chat «a week later» is told them; with «не помнить» nothing is kept."""
    ground = Keeps("ground")
    providers(hub, ground)
    mira = hub.post("/v1/personas", json={"name": "Мира", "nature": "Добрая"}).json()
    conv = hub.post(f"/v1/personas/{mira['id']}/chat").json()["conversation_id"]
    turn(hub, conv, "Я люблю чай с мятой, а моего кота зовут Барсик", "ground/m")
    assert hub.portal.call(hub.app.state.personas.sum_quiet) == 0  # not quiet yet
    real = personas.now
    monkeypatch.setattr(personas, "now", lambda: real() + 7 * 24 * 3600)  # a week later
    assert hub.portal.call(hub.app.state.personas.sum_quiet) == 1
    kept = hub.app.state.db.call(lambda conn: memory.facts(conn, persona=mira["id"]))
    assert {f["text"] for f in kept} == {"Пользователь любит чай с мятой", "Его кота зовут Барсик"}
    assert all(f["personal"] and not f["cloud_ok"] for f in kept)
    assert hub.portal.call(hub.app.state.personas.sum_quiet) == 0  # summed once
    later = hub.post(f"/v1/personas/{mira['id']}/chat").json()["conversation_id"]
    turn(hub, later, "Помнишь меня?", "ground/m")
    assert "Барсик" in ground.asked[-1][0]["content"]
    quiet = hub.post("/v1/personas", json={"name": "Тихий", "remember": False}).json()
    chat = hub.post(f"/v1/personas/{quiet['id']}/chat").json()["conversation_id"]
    turn(hub, chat, "Мой любимый цвет — синий", "ground/m")
    assert hub.portal.call(hub.app.state.personas.sum_quiet) == 1  # Мира's later chat alone: «Тихий» keeps nothing
    assert hub.app.state.db.call(lambda conn: memory.facts(conn, persona=quiet["id"])) == []


def test_a_card_read_from_a_png_and_what_is_said(hub):  # noqa: F811
    """90.6: a card in a PNG's chunk - shown whole, {{char}} and {{user}} put in, its portrait kept; a PNG with no
    card - said; invisible characters - warned of and taken out; a plain JSON card read too."""
    data = card(name="Луна", description="{{char}} — астроном.", first_mes="Здравствуй, {{user}}! Я {{char}}.",
                character_book={"entries": []})  # fmt: skip
    seen = hub.post("/v1/personas/import/preview", json={"name": "luna.png", "data": base64.b64encode(data).decode()})
    found = seen.json()
    assert found["name"] == "Луна" and found["nature"] == "Луна — астроном."
    assert found["greeting"] == "Здравствуй, you! Я Луна." and found["portrait"]
    assert "книга знаний" in found["warnings"][0]
    made = hub.post("/v1/personas/import", json={"name": "luna.png", "data": base64.b64encode(data).decode()}).json()
    assert made["name"] == "Луна" and made["portrait"]
    bare = hub.post("/v1/personas/import/preview", json={"name": "x.png", "data": base64.b64encode(png([])).decode()})
    assert bare.status_code == 422 and "нет карточки" in bare.json()["detail"]
    sly = card(name="Лис", description="Хитрый​ лис", first_mes="Привет")
    warned = hub.post("/v1/personas/import/preview", json={"name": "fox.png",
                                                           "data": base64.b64encode(sly).decode()}).json()  # fmt: skip
    assert "невидимые" in warned["warnings"][0] and "​" not in warned["nature"]
    plain = json.dumps({"name": "Сова", "description": "Мудрая", "first_mes": "Ух!"}).encode()
    assert hub.post("/v1/personas/import/preview", json={"name": "owl.json", "data": base64.b64encode(plain).decode()}
                    ).json()["greeting"] == "Ух!"  # fmt: skip


pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_personas_in_the_window(hub, qapp, tmp_path):  # noqa: F811
    """90.5 + 90.6 on the real hub, the window offscreen: a persona made, a card loaded and shown whole before it is
    kept, «Поговорить» opens a new chat with it whose opening is its greeting."""
    from tests.test_together import window_on
    from tests.test_ui import wait_until

    path = tmp_path / "luna.png"
    path.write_bytes(card(name="Луна", description="Астроном", first_mes="Здравствуй!"))
    with window_on(hub, qapp) as quick:
        app = quick.controller
        view = app.personas_view
        view.load()
        wait_until(lambda: view.cloudNote.startswith("На облачной модели"))
        view.save("", "Мира", "Добрая", "Привет! Я Мира.", True)
        wait_until(lambda: [p["name"] for p in view.items] == ["Мира"])
        view.loadCard(str(path))
        wait_until(lambda: view.card.get("name") == "Луна")
        assert view.card["greeting"] == "Здравствуй!" and view.card["portrait"]
        view.keepCard()
        wait_until(lambda: {p["name"] for p in view.items} == {"Мира", "Луна"})
        luna = next(p for p in view.items if p["name"] == "Луна")
        assert luna["portraitUrl"].endswith(f"{luna['id']}.png")
        view.talk(luna["id"])
        wait_until(lambda: app.pane.current is not None)
        found = hub.get(f"/v1/conversations/{app.pane.current}").json()
        assert found["persona"]["name"] == "Луна" and found["persona"]["greeting"] == "Здравствуй!"
        assert quick.warnings == []
