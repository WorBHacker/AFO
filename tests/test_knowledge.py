"""Stage 84: «База знаний» - a folder of documents read page by page into its own index, once (84.1); found by
words' stems, an exact phrase first (84.2); the model's kb_search and kb_read, a cloud model kept out of a folder not
opened to it (84.3); the folder watched - a new file found in seconds, a deleted one gone, a burst of 500 not hanging
the hub (84.4). The real hub, real files in a test folder; the models answer by their scripts."""

from __future__ import annotations

import json
import time

import pytest

from common.stems import stem
from hub.gateway.base import Model, StreamEvent
from tests.test_attachments import pdf
from tests.test_tools import WS_HOST, hub  # noqa: F401 - the real hub
from tests.test_ui import qapp  # noqa: F401 - offscreen: the window's test does not show on the user's screen


def settled(hub, folder_id, files=None, wait_s=30.0):  # noqa: F811
    until = time.monotonic() + wait_s
    found = {}
    while time.monotonic() < until:
        found = next((f for f in hub.get("/v1/knowledge").json()["folders"] if f["id"] == folder_id), {})
        if found and not found["reading"] and (files is None or found["files"] == files):
            return found
        time.sleep(0.1)
    raise AssertionError(f"still reading: {found}")


def page_ids(hub):  # noqa: F811
    return hub.app.state.knowledge.index.call(lambda conn: [r[0] for r in conn.execute("SELECT id FROM kb_pages")])


def test_a_folder_is_read_page_by_page_once_and_a_broken_file_is_marked(hub, tmp_path):  # noqa: F811
    """84.1: 30 files - PDFs of two pages, texts, notes, one broken PDF - every page in the index; a second pass reads
    nothing again; the broken file marked, the others whole; a scan marked, not read (В4)."""
    folder = tmp_path / "Документы"
    folder.mkdir()
    for n in range(10):
        (folder / f"report{n}.pdf").write_bytes(pdf([f"Report {n} first page", f"Report {n} totals {n * 100}"]))
    for n in range(15):
        (folder / f"note{n}.txt").write_text(f"Заметка {n}: договор номер {n} подписан.", encoding="utf-8")
    for n in range(4):
        (folder / "sub").mkdir(exist_ok=True)
        (folder / "sub" / f"plan{n}.md").write_text(f"# План {n}\nВстреча по договору.", encoding="utf-8")
    (folder / "broken.pdf").write_bytes(b"%PDF-1.4\nnot a pdf at all")
    (folder / ".hidden.txt").write_text("не читается", encoding="utf-8")
    (folder / "picture.png").write_bytes(b"\x89PNG\r\n\x1a\n")  # not a document
    made = hub.post("/v1/knowledge", json={"path": str(folder)})
    assert made.status_code == 201, made.text
    found = settled(hub, made.json()["id"], files=30)
    assert found["pages"] == 10 * 2 + 15 + 4 and found["broken"] == 1 and found["name"] == "Документы"
    before = page_ids(hub)
    hub.post(f"/v1/knowledge/{found['id']}/rescan")
    time.sleep(0.3)
    settled(hub, found["id"], files=30)
    assert page_ids(hub) == before  # nothing read again
    again = hub.post("/v1/knowledge", json={"path": str(folder / "sub")})
    assert again.status_code == 409  # inside a connected one


def test_the_search_by_stems_with_the_exact_phrase_first(hub, tmp_path):  # noqa: F811
    """84.2: «договоры» finds «договора» and «договором»; the exact phrase comes first; each find - the file, the page
    and a passage."""
    assert stem("договоры") == stem("договора") == stem("договором")
    folder = tmp_path / "base"
    folder.mkdir()
    (folder / "a.txt").write_text("Срок действия договора — один год. Оплата ежемесячно.", encoding="utf-8")
    (folder / "b.txt").write_text("Акт подписан вместе с договором поставки.", encoding="utf-8")
    (folder / "c.txt").write_text("Счёт на оплату. Договоры поставки хранятся в архиве.", encoding="utf-8")
    (folder / "d.txt").write_text("Ничего похожего здесь нет.", encoding="utf-8")
    folder_id = hub.post("/v1/knowledge", json={"path": str(folder)}).json()["id"]
    settled(hub, folder_id, files=4)
    found = hub.get("/v1/knowledge/search", params={"q": "договоры"}).json()["found"]
    assert {f["file"] for f in found} == {"a.txt", "b.txt", "c.txt"}
    first = hub.get("/v1/knowledge/search", params={"q": "договоры поставки"}).json()["found"]
    assert first[0]["file"] == "c.txt" and first[0]["page"] == 1 and "Договоры поставки" in first[0]["passage"]
    page = hub.get("/v1/knowledge/page", params={"file": "b.txt", "number": 1}).json()
    assert page["text"] == "Акт подписан вместе с договором поставки." and page["folder"] == "base"


class Asks:
    """A model that calls kb_search with `query`, then answers with the first find's file and page."""

    def __init__(self, name, locality):
        self.name = name
        self.models = [Model(f"{name}/m", name, "m", name.title(), locality, {}, {})]
        self.results: list[str] = []

    async def list_models(self):
        return self.models

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None, **more):
        last = messages[-1]
        if last["role"] == "tool":
            self.results.append(last["content"])
            first = last["content"].splitlines()[1] if "\n" in last["content"] else last["content"]
            yield StreamEvent("content", f"По документам: {first}")
            yield StreamEvent("end", usage={"input_tokens": 10, "output_tokens": 5}, stop_reason="end_turn")
            return
        assert any(t["name"] == "kb_search" for t in tools or [])
        call = {"id": "k1", "name": "kb_search", "input": {"query": "штраф за просрочку"}}
        yield StreamEvent("end", usage={"input_tokens": 10, "output_tokens": 5}, stop_reason="tool_use",
                          tool_calls=[call])  # fmt: skip


def ask(hub, conv, model):  # noqa: F811
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(f"/v1/conversations/{conv}/messages", json={"content": "Какой штраф за просрочку?", "model_id": model})
        while ws.receive_json()["type"] not in ("chat.done", "chat.error"):
            pass
    return [m for m in hub.get(f"/v1/conversations/{conv}").json()["messages"] if m["role"] == "assistant"][-1]


def test_the_models_tools_name_the_file_and_page_and_keep_a_cloud_model_out(hub, tmp_path):  # noqa: F811
    """84.3: a local model's kb_search gives the file and the page, and its answer names them; a cloud model is told
    the folder is closed to it until the person opens it."""
    ground, sky = Asks("ground", "local"), Asks("sky", "cloud")
    for provider in (ground, sky):
        hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    folder = tmp_path / "contracts"
    folder.mkdir()
    (folder / "lease.pdf").write_bytes(pdf(["Lease of the office", "Penalty: 0.1 percent", "Signatures"]))
    (folder / "terms.txt").write_text("Штраф за просрочку оплаты — 0,1% в день.", encoding="utf-8")
    folder_id = hub.post("/v1/knowledge", json={"path": str(folder)}).json()["id"]
    settled(hub, folder_id, files=2)
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    answer = ask(hub, conv, "ground/m")
    assert "terms.txt" in ground.results[-1] and "page 1" in ground.results[-1]
    assert "terms.txt" in answer["content"][0]["text"]
    cloud = hub.post("/v1/conversations", json={}).json()["id"]
    ask(hub, cloud, "sky/m")
    assert "closed to cloud models" in sky.results[-1] and "Штраф" not in sky.results[-1]
    hub.put(f"/v1/knowledge/{folder_id}", json={"cloud_ok": True})
    again = hub.post("/v1/conversations", json={}).json()["id"]
    ask(hub, again, "sky/m")
    assert "terms.txt" in sky.results[-1]
    assert json.loads(json.dumps(hub.get("/v1/knowledge").json()))["folders"][0]["cloud_ok"] is True


def test_the_folder_is_watched_new_found_deleted_gone_and_a_burst_does_not_hang(hub, tmp_path):  # noqa: F811
    """84.4 on real files: a new file is found by the search in seconds; a deleted one is gone; 500 files at once -
    the hub answers meanwhile, and all of them are read."""
    folder = tmp_path / "watched"
    folder.mkdir()
    (folder / "first.txt").write_text("Первый файл.", encoding="utf-8")
    folder_id = hub.post("/v1/knowledge", json={"path": str(folder)}).json()["id"]
    settled(hub, folder_id, files=1)
    (folder / "fresh.txt").write_text("Пароль от склада сменили на зимний.", encoding="utf-8")
    until = time.monotonic() + 15
    while not hub.get("/v1/knowledge/search", params={"q": "склада"}).json()["found"]:
        assert time.monotonic() < until, "the new file was not found"
        time.sleep(0.2)
    (folder / "fresh.txt").unlink()
    until = time.monotonic() + 15
    while hub.get("/v1/knowledge/search", params={"q": "склада"}).json()["found"]:
        assert time.monotonic() < until, "the deleted file is still found"
        time.sleep(0.2)
    burst = folder / "burst"
    burst.mkdir()
    for n in range(500):
        (burst / f"item{n}.txt").write_text(f"Позиция {n}: болт М{n}.", encoding="utf-8")
    began = time.monotonic()
    assert hub.get("/v1/knowledge").status_code == 200 and time.monotonic() - began < 5  # the hub answers
    time.sleep(SETTLE := 1.5)
    found = settled(hub, folder_id, files=501, wait_s=60 + SETTLE)
    assert found["pages"] == 501


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_the_knowledge_base_in_the_window_and_a_cited_page_opens(hub, qapp, tmp_path):  # noqa: F811
    """84.5 + 84.6 on the real hub, the window offscreen: «База знаний» lists the folder and how far it is read; a
    model's «(file, p. N)» is a link that opens the page; «Спросить по папке» begins a new chat."""
    from app import render
    from tests.test_together import window_on
    from tests.test_ui import wait_until

    folder = tmp_path / "Договоры"
    folder.mkdir()
    (folder / "terms.txt").write_text("Штраф за просрочку оплаты — 0,1% в день.", encoding="utf-8")
    with window_on(hub, qapp) as quick:
        app = quick.controller
        view = app.knowledge_view
        view.add(str(folder))
        wait_until(lambda: any(f["files"] == 1 and not f["reading"] for f in view.folders), timeout=20)
        row = view.folders[0]
        assert row["name"] == "Договоры" and "страниц: 1" in row["facts"] and not row["cloud_ok"]
        html = render._md.render("Штраф — 0,1% в день (terms.txt, стр. 1).")
        link = html.split('href="')[1].split('"')[0]
        assert link == "afo-page:terms.txt#1"
        shown = []
        view.pageShown.connect(lambda: shown.append(True))
        app.openLink(link)
        wait_until(lambda: shown)
        assert view.page["text"].startswith("Штраф за просрочку") and view.page["title"] == "terms.txt, стр. 1"
        view.setCloud(row["id"], True)
        wait_until(lambda: view.folders and view.folders[0]["cloud_ok"])
        view.ask("Договоры")
        wait_until(lambda: app.pane.current is None)
        assert app._drafts.get(app.pane._here(), "").startswith("По папке «Договоры»")
        assert quick.warnings == []
