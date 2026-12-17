"""Stage 79: «Пачка» - 500 files with the model failing on the 200th: 199 answers kept, «Продолжить» from the 200th
asking none again, the CSV whole rows only (79.1, 79.3); a table's columns in the request, a file that cannot be read
passed over (79.2); the person's chat answered in the middle, the night and a game waited for (79.4); a cloud
model's limit (79.5); a hub restarted in the middle going on by itself (79.1); the morning's one message (79.7); the
window (79.6). The real hub; the model answers by the item it is given."""

from __future__ import annotations

import asyncio
import csv
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from common.paths import data_paths
from hub import batch as bt
from hub import gpu_card, schedule, telegram
from hub.gateway.base import Model, StreamEvent
from hub.server import create_app
from hub.settings import HubSettings
from tests.test_telegram import CHAT, bot  # noqa: F401 - the Telegram bot on its stand-in API
from tests.test_tools import BASE, WS_HOST, hub  # noqa: F401 - the real hub
from tests.test_ui import qapp  # noqa: F401 - offscreen: the window's test does not show on the user's screen


class Items:
    """The model: «ответ <file>» for each item; `fail` - items it fails on the first time; `slow` - each answer
    takes so long; `prices` - a cloud model's. Each question kept with when it began and ended."""

    name = "fake"

    def __init__(self, fail=(), slow=0.0, locality="local", prices=None):
        self.models = [Model("fake/echo", "fake", "echo", "Echo", locality, {}, prices or {})]
        self.fail, self.slow = set(fail), slow
        self.asked: list[tuple[str, float, float]] = []

    async def list_models(self):
        return self.models

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
        prompt = str(messages[-1]["content"])
        began = time.monotonic()
        if self.slow:
            await asyncio.sleep(self.slow)
        name = next((w for w in prompt.split() if w.endswith(".txt")), prompt[-40:])
        self.asked.append((name if messages[0]["content"] == bt.SYSTEM else "chat", began, time.monotonic()))
        if name in self.fail:
            self.fail.discard(name)
            raise RuntimeError("the model fell")
        text = f"ответ {name}" if messages[0]["content"] == bt.SYSTEM else "Готово"
        yield StreamEvent("content", text)
        yield StreamEvent("end", usage={"input_tokens": 100, "output_tokens": 10}, stop_reason="end_turn")


def model(hub, provider):  # noqa: F811
    hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    return provider


def folder(tmp_path, count, name="files") -> Path:
    place = tmp_path / name
    place.mkdir()
    for n in range(1, count + 1):
        (place / f"f{n:03d}.txt").write_text(f"Счёт №{n} на {n * 10} руб.", encoding="utf-8")
    return place


def begin(hub, source, **more):  # noqa: F811
    """A batch of «Сумма?» for each item - not waiting for a still card unless told."""
    return hub.post("/v1/batches", json={"model_id": "fake/echo", "prompt": "Сумма?", "source": str(source),
                                         "wait_still": False, **more})  # fmt: skip


def until(hub, batch_id, statuses, wait_s=120):  # noqa: F811
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        found = hub.get(f"/v1/batches/{batch_id}").json()
        if found["status"] in statuses:
            return found
        time.sleep(0.1)
    raise AssertionError(f"still {found['status']} ({found['done']} done, {found['detail']})")


def rows(path: Path) -> list[list[str]]:
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.reader(file, delimiter=";"))


def test_a_fall_on_the_200th_of_500_loses_nothing_and_goes_on_from_there(hub, tmp_path):  # noqa: F811
    """79.1 + 79.3: the 200th item's model failure halts the batch with 199 answers kept and exactly 199 whole rows in
    the CSV; «Продолжить» goes from the 200th - none of the first asked again; at the end the CSV and Excel hold all
    500, each with its answer."""
    provider = model(hub, Items(fail={"f200.txt"}))
    source = folder(tmp_path, 500)
    made = hub.post("/v1/batches", json={"model_id": "fake/echo", "prompt": "Выпиши номер счёта и сумму",
                                         "source": str(source), "wait_still": False})  # fmt: skip
    assert made.status_code == 201, made.text
    bid = made.json()["id"]
    assert made.json()["total"] == 500
    halted = until(hub, bid, ("error", "done"))
    assert halted["status"] == "error" and halted["done"] == 199 and "f200.txt" in halted["detail"]
    table = Path(halted["output"]) / f"{halted['name']}.csv"
    got = rows(table)
    assert len(got) == 200 and got[0][:2] == ["Источник", "Ответ"] and got[-1][:2] == ["f199.txt", "ответ f199.txt"]
    assert hub.post(f"/v1/batches/{bid}/resume").json()["status"] in ("queued", "running")
    done = until(hub, bid, ("done", "error"))
    assert done["status"] == "done" and done["done"] == 500 and done["failed"] == 0
    asked = [a[0] for a in provider.asked]
    assert asked.count("f001.txt") == 1 and asked.count("f199.txt") == 1 and asked.count("f200.txt") == 2
    final = rows(table)
    assert len(final) == 501 and [r[0] for r in final[1:4]] == ["f001.txt", "f002.txt", "f003.txt"]
    assert (Path(done["output"]) / f"{done['name']}.xlsx").is_file()


def test_a_tables_columns_go_into_the_request_and_an_unreadable_file_is_passed_over(hub, tmp_path):  # noqa: F811
    """79.2: a CSV's header names the fields in {braces}; a file that is neither text nor a document is marked and
    passed over - the batch goes on."""
    provider = model(hub, Items())
    table = tmp_path / "люди.csv"
    table.write_text("Имя;Город\nАнна;Тверь\nБорис;Псков\n", encoding="utf-8")
    bid = hub.post("/v1/batches", json={"model_id": "fake/echo", "prompt": "Где живёт {Имя}? В городе {Город}.",
                                        "source": str(table), "wait_still": False}).json()["id"]  # fmt: skip
    found = until(hub, bid, ("done", "error"))
    assert found["done"] == 2 and found["columns"] == ["Имя", "Город"]
    prompts = [m for m in hub.app.state.db.call(lambda c: [r[0] for r in c.execute(
        "SELECT source FROM batch_items WHERE batch_id = ? ORDER BY n", (bid,))])]  # fmt: skip
    assert prompts == ["строка 2", "строка 3"]
    assert bt.question("Где живёт {Имя}? В городе {Город}.", {"Имя": "Анна", "Город": "Тверь"}) == \
        "Где живёт Анна? В городе Тверь."  # fmt: skip
    got = rows(Path(found["output"]) / f"{found['name']}.csv")
    assert got[0] == ["Источник", "Имя", "Город", "Ответ", "Пометка"] and got[1][1:3] == ["Анна", "Тверь"]

    place = folder(tmp_path, 3, "mixed")
    (place / "picture.bin").write_bytes(b"\x89PNG\x00\x00\x00binary")
    bid = begin(hub, place).json()["id"]
    found = until(hub, bid, ("done", "error"))
    assert found["status"] == "done" and found["done"] == 3 and found["failed"] == 1
    failed = [i for i in hub.get(f"/v1/batches/{bid}/items").json()["items"] if i["status"] == "failed"]
    assert failed[0]["source"] == "picture.bin" and "не текст" in failed[0]["note"]
    assert len(provider.asked) == 2 + 3


def test_the_persons_chat_the_night_and_a_game_come_first(hub, tmp_path, monkeypatch):  # noqa: F811
    """79.4: a question in a chat in the middle of a batch is answered, the batch goes on after it (an item at work
    then ends - no new one begins while the chat answers); a batch for the night waits outside the quiet hours; a
    batch that waits for a still card waits while a game is on it."""
    provider = model(hub, Items(slow=0.15))
    bid = begin(hub, folder(tmp_path, 20)).json()["id"]
    end = time.monotonic() + 30
    while hub.get(f"/v1/batches/{bid}").json()["done"] < 3 and time.monotonic() < end:
        time.sleep(0.05)
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(f"/v1/conversations/{conv}/messages", json={"content": "Привет", "model_id": "fake/echo"})
        while ws.receive_json()["type"] not in ("chat.done", "chat.error"):
            pass
    assert until(hub, bid, ("done",))["done"] == 20
    chat = next(a for a in provider.asked if a[0] == "chat")
    began_during = [a for a in provider.asked if a[0] != "chat" and chat[1] < a[1] < chat[2]]
    assert began_during == []  # no item began while the person's chat was answered

    now = datetime.now()
    away = {"enabled": True, "from": f"{(now + timedelta(hours=3)):%H}:00", "to": f"{(now + timedelta(hours=5)):%H}:00"}
    hub.app.state.db.call(lambda c: schedule.set_quiet_hours(c, away))
    night = begin(hub, folder(tmp_path, 2, "night"), night_only=True).json()
    time.sleep(1.0)
    waiting = hub.get(f"/v1/batches/{night['id']}").json()
    assert waiting["done"] == 0 and waiting["detail"] == "Ждёт тихих часов"
    hub.post(f"/v1/batches/{night['id']}/stop")

    monkeypatch.setattr(gpu_card, "QUIET_S", 0.3)
    card = hub.app.state.card
    game = {"on": True}
    monkeypatch.setattr(card, "other", lambda: game["on"])
    still = begin(hub, folder(tmp_path, 2, "game"), wait_still=True).json()
    time.sleep(1.0)
    held = hub.get(f"/v1/batches/{still['id']}").json()
    assert held["done"] == 0 and held["detail"] == "Ждёт свободной видеокарты"
    game["on"] = False
    assert until(hub, still["id"], ("done",), 30)["done"] == 2


def test_a_cloud_model_needs_a_limit_and_the_limit_pauses_it(hub, tmp_path):  # noqa: F811
    """79.5: a cloud model's batch is not made without «Не дороже»; with one, up to four go at once and the limit
    pauses it - not an error - with what was done whole; the price is guessed from the first three."""
    model(hub, Items(locality="cloud", prices={"input": 100.0, "output": 100.0}))  # 0.011 $ an item
    source = str(folder(tmp_path, 40))
    refused = hub.post("/v1/batches", json={"model_id": "fake/echo", "prompt": "Сумма?", "source": source})
    assert refused.status_code == 422 and "предел расхода" in refused.json()["detail"]
    bid = hub.post("/v1/batches", json={"model_id": "fake/echo", "prompt": "Сумма?", "source": source,
                                        "limit_usd": 0.1}).json()["id"]  # fmt: skip
    found = until(hub, bid, ("paused", "done", "error"))
    assert found["status"] == "paused" and found["detail"].startswith("Достигнут предел расхода")
    assert 9 <= found["done"] <= 12 and found["spent_usd"] >= 0.1 and found["estimate_usd"] == pytest.approx(0.44, 0.1)
    done = [i for i in hub.get(f"/v1/batches/{bid}/items").json()["items"] if i["status"] == "done"]
    assert len(done) == found["done"] and all(i["answer"].startswith("ответ f") for i in done)


def test_a_hub_restarted_in_the_middle_goes_on_by_itself(tmp_path):
    """79.1 with a real restart: the first hub is stopped in the middle; the second, on the same data folder, goes on
    by itself - the items done before are not asked again."""
    settings = HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0,
                           process_interval_s=0)  # fmt: skip
    token = data_paths().tokens / "app.token"
    first = TestClient(create_app(settings), base_url=BASE)
    first.__enter__()
    try:
        first.headers["Authorization"] = "Bearer " + token.read_text(encoding="utf-8")
        before = model(first, Items(slow=0.05))
        bid = begin(first, folder(tmp_path, 60)).json()["id"]
        end = time.monotonic() + 30
        while first.get(f"/v1/batches/{bid}").json()["done"] < 10 and time.monotonic() < end:
            time.sleep(0.05)
    finally:
        first.__exit__(None, None, None)
    kept = {a[0] for a in before.asked}
    with TestClient(create_app(settings), base_url=BASE) as second:
        second.headers["Authorization"] = "Bearer " + token.read_text(encoding="utf-8")
        after = model(second, Items())
        found = until(second, bid, ("done", "error"))
        assert found["status"] == "done" and found["done"] == 60
        done_first = second.app.state.db.call(lambda c: c.execute(
            "SELECT COUNT(*) FROM batch_items WHERE batch_id = ?", (bid,)).fetchone()[0])  # fmt: skip
        assert done_first == 60
    again = [a[0] for a in after.asked if a[0] in kept]
    assert len(again) <= 1  # at most the one the stop cut in its answer


def test_the_mornings_one_message(bot):  # noqa: F811
    """79.7: a batch that ends in the quiet hours says nothing at night; in the morning one message - done, failed,
    where the table is."""
    tg, api, db, _queue = bot
    db.call(lambda c: telegram._set(c, telegram.CHAT_KEY, CHAT))
    night = {"quiet": True}

    async def quiet():
        return "08:00" if night["quiet"] else None

    tg._quiet = quiet

    async def scenario():
        sub = tg._bus.subscribe(("batch.*",))
        await tg._bus.publish("batch.finished", {"batch": {"name": "Счета", "done": 498, "total": 500, "failed": 2},
                                                 "table": "D:\\Пачки\\Счета.csv"})  # fmt: skip
        assert await tg._hold(await sub.queue.get()) is True
        assert api.sent() == []
        night["quiet"] = False
        await tg._hold(None)

    asyncio.run(scenario())
    assert [m["text"] for m in api.sent()] == [
        "<b>Пачка «Счета»: сделано 498 из 500, не вышло 2.</b>\nТаблица: D:\\Пачки\\Счета.csv"]  # fmt: skip


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_the_batch_sheet_starts_one_and_opens_its_table(hub, tmp_path, qapp, monkeypatch):  # noqa: F811
    """79.6 on the real hub, the window offscreen: «Пачка» from the agent's side - a folder, a request and a model,
    «Начать»; how far it went; «Открыть таблицу» opens its CSV."""
    from PySide6.QtCore import QObject

    from tests.test_together import window_on
    from tests.test_ui import wait_until

    model(hub, Items())
    source = folder(tmp_path, 5)
    with window_on(hub, qapp) as quick:
        app = quick.controller
        app.openUi("batches")
        sheet = quick.window.findChild(QObject, "batchSheet")
        wait_until(lambda: sheet.property("opened"))
        view = app.batches_view
        wait_until(lambda: any(m["id"] == "fake/echo" for m in view.models))
        view.make(str(source), "Сумма?", "fake/echo", "", False, False)
        wait_until(lambda: len(view.items) == 1)
        bid = view.items[0]["id"]
        until(hub, bid, ("done",))
        view.load()
        wait_until(lambda: view.items and view.items[0]["status"] == "done")
        assert view.items[0]["doneText"] == "Сделано 5 из 5"
        opened = []
        monkeypatch.setattr(app, "openFile", lambda path: opened.append(path))
        view.openTable(bid)
        assert opened == [view.items[0]["table"]] and opened[0].endswith(".csv")
        assert quick.warnings == []
