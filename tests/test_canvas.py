"""Stage 72: a chat's canvas - its versions in the hub (72.1), the addresses (72.2), the rewrite of a selection (72.5)
and the model's tools (72.7)."""

from __future__ import annotations

import pytest

from hub import canvas, store
from hub.db import Database, migrate
from tests.test_tools import hub  # noqa: F401 - the real hub, for the addresses (72.2)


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
