"""Stage 72: a chat's canvas - its versions in the hub (72.1), the addresses (72.2), the rewrite of a selection (72.5)
and the model's tools (72.7)."""

from __future__ import annotations

import json

import pytest

from hub import canvas, store
from hub.db import Database, migrate
from tests.test_tools import hub  # noqa: F401 - the real hub, for the addresses (72.2)
from tests.test_ui import qapp  # noqa: F401 - offscreen: the window's test does not show on the user's screen


@pytest.fixture
def db(tmp_path):
    base = Database(tmp_path / "hub.db")
    base.call(migrate)
    return base


def test_a_canvas_keeps_its_versions_and_goes_with_its_chat(db, monkeypatch):
    """72.1: created, changed, an older version brought back - every version stays, the one brought back is a new
    one; a change from a version no longer live is refused, not written over; the same text twice is no new version;
    past KEPT versions the oldest go, never the live one; the chat's deletion takes the canvas and its versions."""
    cid = db.call(lambda c: store.create_conversation(c, title="План"))
    made = db.call(lambda c: canvas.create(c, cid, "# План поездки\n\nДень 1: Самарканд.\n"))
    assert (made["title"], made["version"], made["kind"], made["by"]) == ("План поездки", 1, "text", "person")

    second = db.call(lambda c: canvas.save(c, made["id"], made["content"] + "День 2: Бухара.\n", 1))
    assert second["version"] == 2
    with pytest.raises(canvas.Stale) as stale:  # a window that read version 1 saves after it
        db.call(lambda c: canvas.save(c, made["id"], "чужая правка", 1))
    assert (stale.value.status, stale.value.live, str(stale.value)) == (409, 2, "Текст уже изменился — перечитайте")
    assert db.call(lambda c: canvas.save(c, made["id"], second["content"], 2))["version"] == 2  # the same: no version

    back = db.call(lambda c: canvas.restore(c, made["id"], 1, 2))
    assert back["version"] == 3 and back["content"] == made["content"] and back["by"] == "restore"
    assert [(v["number"], v["by"], v["note"]) for v in db.call(lambda c: canvas.versions(c, made["id"]))] == [
        (3, "restore", "возвращена версия 1"), (2, "person", ""), (1, "person", "")]  # fmt: skip
    assert db.call(lambda c: canvas.version(c, made["id"], 2)).endswith("День 2: Бухара.\n")

    monkeypatch.setattr(canvas, "KEPT", 3)
    live = back
    for n in range(4):
        live = db.call(lambda c, n=n, live=live: canvas.save(c, made["id"], f"версия {n}", live["version"]))
    assert [v["number"] for v in db.call(lambda c: canvas.versions(c, made["id"]))] == [7, 6, 5]
    assert db.call(lambda c: canvas.get(c, made["id"]))["content"] == "версия 3"  # the live one stays

    other = db.call(lambda c: canvas.create(c, cid, "a,b\n1,2\n", kind="table", title="Цены"))
    assert [c["id"] for c in db.call(lambda c: canvas.of_conversation(c, cid))] == [other["id"], made["id"]]
    with pytest.raises(canvas.CanvasError):
        db.call(lambda c: canvas.create(c, cid, "x", kind="video"))
    monkeypatch.setattr(canvas, "MOST_CHARS", 10)
    with pytest.raises(canvas.CanvasError) as big:
        db.call(lambda c: canvas.save(c, made["id"], "длинный текст холста", live["version"]))
    assert big.value.status == 413

    assert db.call(lambda c: store.delete_conversation(c, cid))
    assert db.call(lambda c: c.execute("SELECT COUNT(*) FROM canvases").fetchone()[0]) == 0
    assert db.call(lambda c: c.execute("SELECT COUNT(*) FROM canvas_versions").fetchone()[0]) == 0


def test_a_piece_is_put_in_place_only_where_it_stands_once():
    """72.7: the model's edit names the piece it replaces - not there, or there twice, it is told to read again or to
    say more; there once, only it changes."""
    text = "Первый абзац.\n\nВторой абзац.\n\nТретий абзац.\n"
    assert canvas.replaced(text, "Второй абзац.", "Второй, короче.") == text.replace("Второй абзац.", "Второй, короче.")
    with pytest.raises(canvas.CanvasError, match="read it again"):
        canvas.replaced(text, "Четвёртый", "x")
    with pytest.raises(canvas.CanvasError, match="3 times"):
        canvas.replaced(text, "абзац.", "x")


def test_two_saves_from_one_version_the_second_is_refused_not_written_over(hub):  # noqa: F811
    """72.2: the addresses on the real hub - created, read, listed by chat; two saves from the same version (the
    window and another one): the first is a version, the second «Текст уже изменился — перечитайте» (409, code stale,
    the live version named) and the text is the first's; versions, one read, an older one brought back; renamed;
    deleted; a canvas of a chat that is not there - 404; each change says canvas.changed."""
    bus = hub.app.state.bus
    heard = hub.portal.call(lambda: bus.subscribe(("canvas.*",)))
    cid = hub.post("/v1/conversations", json={}).json()["id"]
    made = hub.post("/v1/canvases", json={"conversation_id": cid, "content": "# Отчёт\n\nПервая строка.\n"})
    assert made.status_code == 201, made.text
    canvas_id = made.json()["id"]
    assert made.json()["title"] == "Отчёт" and made.json()["version"] == 1
    assert [c["id"] for c in hub.get("/v1/canvases", params={"conversation_id": cid}).json()["canvases"]] == [canvas_id]

    first = hub.put(f"/v1/canvases/{canvas_id}", json={"content": "# Отчёт\n\nМоя правка.\n", "base": 1})
    second = hub.put(f"/v1/canvases/{canvas_id}", json={"content": "# Отчёт\n\nЧужая правка.\n", "base": 1})
    assert first.status_code == 200 and first.json()["version"] == 2
    assert second.status_code == 409
    assert second.json()["detail"] == {"message": "Текст уже изменился — перечитайте", "code": "stale", "live": 2}
    assert hub.get(f"/v1/canvases/{canvas_id}").json()["content"] == "# Отчёт\n\nМоя правка.\n"

    assert [v["number"] for v in hub.get(f"/v1/canvases/{canvas_id}/versions").json()["versions"]] == [2, 1]
    assert hub.get(f"/v1/canvases/{canvas_id}/versions/1").json()["content"] == "# Отчёт\n\nПервая строка.\n"
    back = hub.post(f"/v1/canvases/{canvas_id}/restore", json={"number": 1, "base": 2}).json()
    assert back["version"] == 3 and back["content"] == "# Отчёт\n\nПервая строка.\n"
    assert hub.patch(f"/v1/canvases/{canvas_id}", json={"title": "Итоги"}).json()["title"] == "Итоги"
    assert hub.post("/v1/canvases", json={"conversation_id": "нет", "content": "x"}).status_code == 404

    said = []
    while not heard.queue.empty():
        said.append(heard.queue.get_nowait())
    assert [(e.type, e.payload.get("version"), e.payload.get("by")) for e in said] == [
        ("canvas.changed", 1, "person"), ("canvas.changed", 2, "person"), ("canvas.changed", 3, "restore"),
        ("canvas.changed", 3, "person")]  # fmt: skip
    assert all(e.payload["conversation_id"] == cid for e in said)

    assert hub.delete(f"/v1/canvases/{canvas_id}").json() == {"deleted": canvas_id}
    assert hub.get(f"/v1/canvases/{canvas_id}").status_code == 404
    assert heard.queue.get_nowait().type == "canvas.deleted"


def test_the_model_makes_a_canvas_and_changes_a_piece_only_from_what_it_read(hub):  # noqa: F811
    """72.7: the model's tools in a new chat - canvas_create makes the canvas; the person changes it by hand; the
    model's canvas_edit from what it saw before is not done («read it again»), canvas_read gives the text as it is
    now, and the next canvas_edit replaces the one piece - the person's change stays, the rest byte for byte, the
    whole text never sent back; each change is a version with who made it."""
    from hub.gateway.base import StreamEvent
    from tests.test_tools import WS_HOST, ToolProvider

    class Steps(ToolProvider):
        """Its scripted steps in turn; a None ends the answer with text - the next message goes on from there."""

        async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
            self.calls.append((messages, tools))
            step = self.steps.pop(0) if self.steps else None
            if tools and step:
                yield StreamEvent("end", usage={"input_tokens": 9, "output_tokens": 2}, stop_reason="tool_use",
                                  tool_calls=step)  # fmt: skip
                return
            yield StreamEvent("content", "Готово")
            yield StreamEvent("end", usage={"input_tokens": 9, "output_tokens": 1}, stop_reason="end_turn")

    doc = "# План\n\nПервый абзац.\n\nВторой абзац.\n"
    edit = {"name": "canvas_edit", "input": {"old_text": "Второй абзац.", "new_text": "Второй, короче.",
                                             "note": "короче"}}  # fmt: skip
    create = {"id": "k1", "name": "canvas_create", "input": {"title": "План", "content": doc}}
    read = {"id": "k3", "name": "canvas_read", "input": {}}
    provider = Steps([[create], None, [{"id": "k2", **edit}], [read], [{"id": "k4", **edit}], None])
    hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    conv = hub.post("/v1/conversations", json={}).json()["id"]

    def turn(text):
        with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
            ws.receive_json()
            hub.post(f"/v1/conversations/{conv}/messages", json={"content": text, "model_id": "fake/echo"})
            while ws.receive_json()["type"] not in ("chat.done", "chat.error"):
                pass

    turn("Сделай план поездки")
    [made] = hub.get("/v1/canvases", params={"conversation_id": conv}).json()["canvases"]
    canvas_id = made["id"]
    assert hub.get(f"/v1/canvases/{canvas_id}").json()["content"] == doc
    hand = doc.replace("Первый абзац.", "Первый абзац, поправлен рукой.")
    assert hub.put(f"/v1/canvases/{canvas_id}", json={"content": hand, "base": 1}).json()["version"] == 2

    turn("Сделай второй абзац короче")
    assert hub.get(f"/v1/canvases/{canvas_id}").json()["content"] == hand.replace("Второй абзац.", "Второй, короче.")
    said = [b["output"] for m in hub.get(f"/v1/conversations/{conv}").json()["messages"] if m["role"] == "tool"
            for b in m["content"] if b.get("type") == "tool_result"]  # fmt: skip
    assert said[0].startswith("Made the canvas «План»")
    assert said[1] == ("not done: the user changed it since you read it (now version 2) - read it again with "
                       "canvas_read, then make the change in the text as it is now")  # fmt: skip
    assert said[2].startswith("Canvas «План»") and "Первый абзац, поправлен рукой." in said[2]
    assert said[3] == "Changed: canvas «План» is version 3 now."
    versions = hub.get(f"/v1/canvases/{canvas_id}/versions").json()["versions"]
    assert [(v["number"], v["by"], v["note"]) for v in versions] == [(3, "model", "короче"), (2, "person", ""),
                                                                     (1, "model", "")]  # fmt: skip
    sent = [m for messages, _tools in provider.calls for m in messages if m.get("role") == "assistant"]
    assert not any(hand in json.dumps(m, ensure_ascii=False) for m in sent)  # the model never sent the text back


def test_a_small_window_gets_no_canvas_tools_and_reads_less():
    """72.7: a model whose window is under 16K tokens gets no canvas tools (a canvas would fill it; the button «В
    холст» needs none); one with a larger window gets them, and canvas_read gives it only so many characters."""
    from hub import chat, compact

    names = {t["name"] for t in compact.for_model(chat.NEW_CHAT_TOOLS, 8192)}
    assert not names & canvas.TOOL_NAMES and "doc_read" in names
    assert {t["name"] for t in compact.for_model(chat.NEW_CHAT_TOOLS, 32768)} >= canvas.TOOL_NAMES


def test_a_selection_is_rewritten_by_the_chats_model_and_the_rest_stays_byte_for_byte(hub, tmp_path):  # noqa: F811
    """72.5: «Сделай короче» over one paragraph - the chat's model gets the selection between marks with the text
    around it and answers its replacement; nothing changes until the person takes it; taken, only that paragraph is
    new and the rest is byte for byte (a version by «rewrite»); declined, nothing at all. A selection of a text that
    changed meanwhile - 409; a cloud model in a chat over a project closed to the cloud - refused in words."""
    from hub.gateway.base import Model
    from tests.test_telegram import Talker

    talker, cloudy = Talker("talker"), Talker("cloudy")
    cloudy.models = [Model("cloudy/m", "cloudy", "m", "Cloudy", "cloud", {}, {})]
    for model in (talker, cloudy):
        model.go.set()
        hub.app.state.gateway.register(model)
    talker.answers.append("Короткий второй абзац.")
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    text = "# Письмо\n\nПервый абзац — как был.\n\nВторой абзац, длинный и подробный, на три строки.\n\nПодпись.\n"
    made = hub.post("/v1/canvases", json={"conversation_id": conv, "content": text}).json()
    selected = "Второй абзац, длинный и подробный, на три строки."
    start, end = text.index(selected), text.index(selected) + len(selected)
    body = {"start": start, "end": end, "selected": selected, "instruction": "Сделай короче", "base": 1,
            "model_id": "talker/m"}  # fmt: skip
    asked = hub.post(f"/v1/canvases/{made['id']}/rewrite", json=body)
    assert asked.status_code == 200, asked.text
    assert asked.json() == {"replacement": "Короткий второй абзац.", "model": "talker/m", "start": start, "end": end,
                            "base": 1}  # fmt: skip
    assert f"<SELECTION>{selected}</SELECTION>" in talker.asked[-1] and "What to do: Сделай короче" in talker.asked[-1]
    assert hub.get(f"/v1/canvases/{made['id']}").json()["version"] == 1  # nothing changed yet: «Отклонить» is this

    taken = text[:start] + asked.json()["replacement"] + text[end:]
    change = {"content": taken, "base": 1, "note": "Сделай короче", "by": "rewrite"}
    saved = hub.put(f"/v1/canvases/{made['id']}", json=change).json()
    assert saved["content"].encode() == text[:start].encode() + "Короткий второй абзац.".encode() + text[end:].encode()
    assert hub.get(f"/v1/canvases/{made['id']}/versions").json()["versions"][0]["by"] == "rewrite"

    stale = hub.post(f"/v1/canvases/{made['id']}/rewrite", json=body)  # the text changed since that selection
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "stale"

    repo = tmp_path / "closed"
    repo.mkdir()
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]  # local-only, as every new project
    assert hub.put(f"/v1/conversations/{conv}/projects", json={"project_ids": [pid]}).status_code == 200
    first = saved["content"].index("Первый абзац — как был.")
    closed = {**body, "start": first, "end": first + 23, "selected": "Первый абзац — как был.", "base": 2,
              "model_id": "cloudy/m"}  # fmt: skip
    refused = hub.post(f"/v1/canvases/{made['id']}/rewrite", json=closed)
    assert refused.status_code == 409
    said = refused.json()["detail"]["message"]
    assert said == "Правка: облачная модель, а в чате проект только для этого компьютера (D10)"
    assert cloudy.asked == []


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_the_canvas_beside_a_wide_chat_a_tab_of_a_narrow_one_and_its_own_in_each_area(hub, qapp):  # noqa: F811
    """72.3, 72.4, 72.5, 72.6 in the window, on the real hub through the window's own client: «В холст» makes the
    canvas and opens it beside a wide area; a hand's change is a version after a pause; a selection rewritten by the
    chat's model is shown and taken («Принять») or not («Отклонить»); the versions listed, compared, one brought back;
    narrowed, the canvas is a tab «Беседа | Холст»; a chat beside it and a chat in a window of its own have their own
    canvases; no QML warnings."""
    from tests.test_telegram import Talker
    from tests.test_together import window_on
    from tests.test_ui import item_named, wait_until

    talker = Talker("talker")
    talker.go.set()
    talker.answers += ["Короче.", "Совсем иначе."]
    hub.app.state.gateway.register(talker)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    cid, other, apart = (hub.post("/v1/conversations", json={}).json()["id"] for _ in range(3))
    with window_on(hub, qapp) as quick:
        app = quick.controller
        app.setMode("chats")
        quick.window.resize(1400, 860)
        app.openChat(cid)
        pane = app.pane
        wait_until(lambda: pane.current == cid)
        canvas = pane.canvas_view
        canvas._saver.setInterval(50)
        area = quick.areas.area_of(pane)
        panel, chat = item_named(area, "canvasPanel"), item_named(area, "chatView")
        assert panel.property("visible") is False

        canvas.fromAnswer("# План\n\nПервый абзац.\n\nВторой абзац, длинный и подробный.\n")
        wait_until(lambda: canvas.hasCanvas and canvas.shown and panel.property("visible"))
        assert canvas.title == "План" and canvas.version == 1 and area.property("canvasBeside") is True
        assert chat.property("width") + panel.property("width") == area.property("width")  # side by side
        assert panel.property("x") == chat.property("width") and chat.property("width") >= 480

        typed = canvas.text.replace("Первый абзац.", "Первый абзац, рукой.")
        canvas.edited(typed)
        wait_until(lambda: hub.get(f"/v1/canvases/{canvas.canvasId}").json()["version"] == 2)
        wait_until(lambda: canvas.version == 2 and canvas.status == "версия 2")

        pane.chooseModel("talker/m")
        start = typed.index("Второй абзац, длинный и подробный.")
        canvas.rewrite(start, start + len("Второй абзац, длинный и подробный."), "Сделай короче")
        wait_until(lambda: canvas.pending)
        assert [line["mark"] for line in canvas.pendingLines if line["mark"] in "+-"] == ["-", "+"]
        canvas.accept()
        wait_until(lambda: canvas.version == 3 and not canvas.pending)
        assert canvas.text == typed.replace("Второй абзац, длинный и подробный.", "Короче.")
        start = canvas.text.index("Короче.")
        canvas.rewrite(start, start + len("Короче."), "Перепиши")
        wait_until(lambda: canvas.pending)
        canvas.decline()
        assert not canvas.pending and canvas.version == 3  # «Отклонить»: nothing changed

        canvas.openVersions()
        wait_until(lambda: canvas.versionsOpen and len(canvas.versions) == 3)
        assert [(v["number"], v["live"]) for v in canvas.versions] == [(3, True), (2, False), (1, False)]
        canvas.compare(1, 0)
        wait_until(lambda: canvas.compareLines)
        assert canvas.compareTitle == "Версия 1 → версия 3"
        canvas.restore(1)
        wait_until(lambda: canvas.version == 4)
        assert canvas.text == "# План\n\nПервый абзац.\n\nВторой абзац, длинный и подробный.\n"
        canvas.closeVersions()

        quick.window.resize(700, 860)  # narrow: a tab
        wait_until(lambda: area.property("canvasTab") is True)
        assert item_named(area, "canvasTabs").property("visible") is True
        canvas.showTab("chat")
        wait_until(lambda: chat.property("visible") and not panel.property("visible"))
        canvas.showTab("canvas")
        wait_until(lambda: panel.property("visible") and not chat.property("visible"))

        quick.window.resize(1600, 860)
        app.openBeside(other)
        second = app.pane
        wait_until(lambda: second is not pane and second.current == other)
        assert not second.canvas_view.hasCanvas and pane.canvas_view.hasCanvas  # each its own

        app.openApart(apart)
        wait_until(lambda: any(p.current == apart for g in app.windows for p in g.places if g is not app.main))
        own = next(p for g in app.windows for p in g.places if p.current == apart)
        wait_until(lambda: quick.areas.area_of(own) is not None)
        own.canvas_view.fromAnswer("Свой документ")
        wait_until(lambda: own.canvas_view.hasCanvas)
        assert own.canvas_view.canvasId != canvas.canvasId
        assert item_named(quick.areas.area_of(own), "canvasPanel") is not None
        assert quick.warnings == []


def test_a_drawing_is_drawn_without_what_would_run_or_fetch(qapp):  # noqa: F811
    """72.9: an SVG with a script, a handler, a link out and a style that fetches is drawn without them - its own
    shapes stay, a link inside it stays; QtSvg draws what is left."""
    from PySide6.QtCore import QSize

    from app.ui.canvas_view import SVGS, CanvasSvgProvider, clean_svg

    drawing = ('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="40" '
               'height="40" onload="alert(1)"><script>fetch("https://example.com/steal")</script>'
               '<style>@import url("https://example.com/a.css"); rect { fill: url(https://example.com/x.svg) }</style>'
               '<defs><linearGradient id="g"><stop offset="0" stop-color="red"/></linearGradient></defs>'
               '<rect width="40" height="40" fill="url(#g)" onclick="go()"/>'
               '<image xlink:href="https://example.com/track.png" width="10" height="10"/>'
               '<use href="#g"/><foreignObject><div>html</div></foreignObject></svg>')  # fmt: skip
    clean = clean_svg(drawing)
    for gone in ("<script", "onload", "onclick", "example.com", "@import", "foreignObject"):
        assert gone not in clean, gone
    assert 'fill="url(#g)"' in clean and 'href="#g"' in clean and "<rect" in clean
    SVGS["t"] = clean.encode()
    image = CanvasSvgProvider().requestImage("t", QSize(), QSize(40, 40))
    assert image.width() == 40 and image.pixelColor(20, 20).alpha() > 0  # drawn


def test_a_table_cell_changed_is_a_version_and_a_thousand_rows_scroll(hub, qapp):  # noqa: F811
    """72.8: a table canvas (CSV) is drawn as cells; a cell changed is a new version at once, the rest of the table as
    it was (its delimiter too); a thousand rows are a list that makes only the rows in sight."""
    from tests.test_together import window_on
    from tests.test_ui import item_named, wait_until

    cid = hub.post("/v1/conversations", json={}).json()["id"]
    lines = ["Город;Дни"] + [f"Город {n};{n % 7}" for n in range(1, 1001)]
    made = hub.post("/v1/canvases", json={"conversation_id": cid, "content": "\n".join(lines) + "\n",
                                          "kind": "table", "title": "Поездки"}).json()  # fmt: skip
    with window_on(hub, qapp) as quick:
        app = quick.controller
        app.setMode("chats")
        quick.window.resize(1400, 860)
        app.openChat(cid)
        pane = app.pane
        canvas = pane.canvas_view
        wait_until(lambda: canvas.hasCanvas and canvas.kind == "table")
        canvas.open()
        assert canvas.tableColumns == 2 and len(canvas.tableRows) == 1001
        rows = item_named(quick.areas.area_of(pane), "canvasTableRows")
        wait_until(lambda: rows is not None and rows.property("visible"))
        assert rows.property("count") == 1001
        assert 0 < len([c for c in rows.property("contentItem").childItems() if c.property("visible")]) < 100

        canvas.setCell(2, 1, "5")
        wait_until(lambda: hub.get(f"/v1/canvases/{made['id']}").json()["version"] == 2)
        saved = hub.get(f"/v1/canvases/{made['id']}").json()["content"].splitlines()
        assert saved[2] == "Город 2;5" and saved[:2] == lines[:2] and saved[3:] == lines[3:]
        assert quick.warnings == []


def test_a_page_canvas_is_drawn_by_edge_without_the_internet(hub):  # noqa: F811
    """72.10: a page canvas's picture - Edge without a window, the internet cut off: a PNG of the page; another kind
    has none; without a browser the hub says so in words (the window keeps «Открыть в браузере»)."""
    from hub import snapshot

    cid = hub.post("/v1/conversations", json={}).json()["id"]
    page = ('<!doctype html><html><body style="margin:0;background:#2050a0"><h1 style="color:white">Отчёт</h1>'
            '<img src="https://example.com/x.png"></body></html>')  # fmt: skip
    made = hub.post("/v1/canvases", json={"conversation_id": cid, "content": page, "kind": "html"}).json()
    text = hub.post("/v1/canvases", json={"conversation_id": cid, "content": "просто текст"}).json()
    assert hub.get(f"/v1/canvases/{text['id']}/snapshot").status_code == 422
    if snapshot.edge() is None:
        refused = hub.get(f"/v1/canvases/{made['id']}/snapshot")
        assert refused.status_code == 422 and refused.json()["detail"]
        pytest.skip("no Edge here: only the words were checked")
    shot = hub.get(f"/v1/canvases/{made['id']}/snapshot", params={"width": 640, "height": 400})
    assert shot.status_code == 200, shot.text
    assert shot.headers["content-type"] == "image/png" and shot.content.startswith(b"\x89PNG\r\n\x1a\n")
    from PySide6.QtGui import QImage

    picture = QImage.fromData(shot.content, "PNG")
    assert picture.width() == 640 and picture.pixelColor(320, 390).blue() > 120  # the page's own blue ground
