"""Stage 73: files out - a report in Word, a table in Excel (73.1), a PDF printed by Qt in a process of its own
(73.2)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import pypdf
import pytest

from hub import documents, exporters
from tests.test_tools import hub  # noqa: F401 - the real hub
from tests.test_ui import qapp  # noqa: F401 - offscreen: the window's test does not show on the user's screen

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
REPORT = """# Отчёт о поездке

Короткое **вступление** с *курсивом* и `кодом`.

## Достопримечательности

- Регистан: билет 75 000 сумов
- Шахи-Зинда
  - утром меньше людей
1. первое
2. второе

| Место | Цена |
|---|---|
| Регистан | 75 000 |
| Обсерватория | 50 000 |

```
print("привет")
```
"""


def styled(data: bytes) -> list[tuple[str, str]]:
    """The Word file's paragraphs that have a style: (style, words)."""
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        body = ElementTree.fromstring(package.read("word/document.xml"))
    out = []
    for paragraph in body.iter(f"{W}p"):
        style = paragraph.find(f"{W}pPr/{W}pStyle")
        if style is not None:
            out.append((style.get(f"{W}val"), "".join(t.text or "" for t in paragraph.iter(f"{W}t"))))
    return out


def test_a_report_in_word_and_a_table_in_excel_read_back_as_written():
    """73.1: the Word file read back by stage 71's own reader - the words in their order, the table row by row; in
    the file - the title and the heading by Word's own styles, the lists Word's own, one table; the table in Excel -
    numbers as numbers, the sheet named without what Excel refuses; a name with refused characters made safe."""
    data = exporters.to_docx(REPORT)
    lines = documents.read("отчёт.docx", data).text().splitlines()
    assert lines[:3] == ["Отчёт о поездке", "Короткое вступление с курсивом и кодом.", "Достопримечательности"]
    assert "Регистан | 75 000" in lines and 'print("привет")' in lines
    found = styled(data)
    assert ("Title", "Отчёт о поездке") in found and ("Heading2", "Достопримечательности") in found
    assert [words for style, words in found if style == "ListParagraph"] == [
        "Регистан: билет 75 000 сумов", "Шахи-Зинда", "утром меньше людей", "первое", "второе"]  # fmt: skip
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        assert {"word/styles.xml", "word/numbering.xml", "docProps/core.xml"} <= set(package.namelist())
        assert "<dc:title>Отчёт о поездке</dc:title>" in package.read("docProps/core.xml").decode("utf-8")

    book = exporters.to_xlsx(exporters.table_rows(REPORT), "Поездка: итог")
    sheet = documents.read("t.xlsx", book).text()
    assert "Лист «Поездка_ итог»" in sheet or "Sheet «Поездка_ итог»" in sheet
    assert "2: Регистан | 75000" in sheet  # «75 000» is a number in Excel
    assert exporters.table_rows("Имя;Код\nАня;007\n") == [["Имя", "Код"], ["Аня", "007"]]  # a CSV, its zeros kept
    with pytest.raises(exporters.ExportError):
        exporters.export("просто текст без таблицы", "xlsx")

    assert exporters.safe_name('отчёт: "итог"?', "docx") == "отчёт_ _итог__.docx"
    assert exporters.safe_name("CON", "md") == "_CON.md"
    assert exporters.safe_name("", "pdf") == "Документ.pdf"


def test_a_pdf_printed_by_qt_in_its_own_process_reads_back_in_russian():
    """73.2: the PDF made by a real process (app/pdf.py): pypdf reads its Russian words and counts its pages; the
    title is the text's; a process that does not finish in time - words, not a hang."""
    long = REPORT + "\n\n" + "\n\n".join(f"Абзац {n}: " + "текст про Самарканд " * 30 for n in range(30))
    reader = pypdf.PdfReader(io.BytesIO(exporters.export(long, "pdf")))
    text = "".join(page.extract_text() for page in reader.pages)
    assert len(reader.pages) >= 4
    assert "Регистан" in text and "75 000" in text and "Абзац 29" in text
    assert reader.metadata.title == "Отчёт о поездке"
    with pytest.raises(exporters.ExportError, match="PDF не напечатался"):
        exporters.to_pdf(REPORT, timeout_s=0.05)


def test_the_model_makes_a_word_file_and_a_pdf_the_hub_writes_them_with_the_chat(hub):  # noqa: F811
    """73.3 on the real hub: the model's make_file in a new chat - the hub writes the file into data/files/<chat>, the
    call's result in the message carries its name, kind, size and first lines (a PDF - its first page as a picture
    too), the window takes it by its address; two alike are told apart; a wrong kind - words the model can correct;
    the chat deleted - its files gone."""
    from hub.gateway.base import StreamEvent
    from tests.test_tools import WS_HOST, ToolProvider

    class Steps(ToolProvider):
        async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
            self.calls.append((messages, tools))
            step = self.steps.pop(0) if self.steps else None
            if tools and step:
                yield StreamEvent("end", usage={"input_tokens": 9, "output_tokens": 2}, stop_reason="tool_use",
                                  tool_calls=step)  # fmt: skip
                return
            yield StreamEvent("content", "Готово")
            yield StreamEvent("end", usage={"input_tokens": 9, "output_tokens": 1}, stop_reason="end_turn")

    word = {"id": "f1", "name": "make_file", "input": {"name": "Отчёт: поездка", "kind": "docx", "content": REPORT}}
    again = {"id": "f2", "name": "make_file", "input": {"name": "Отчёт: поездка", "kind": "docx", "content": REPORT}}
    pdf = {"id": "f3", "name": "make_file", "input": {"name": "Отчёт", "kind": "pdf", "content": REPORT}}
    wrong = {"id": "f4", "name": "make_file", "input": {"name": "x", "kind": "doc", "content": "текст"}}
    model = Steps([[word, again], [pdf, wrong], None])
    hub.app.state.gateway.register(model)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(f"/v1/conversations/{conv}/messages", json={"content": "Сделай отчёт в Word", "model_id": "fake/echo"})
        while ws.receive_json()["type"] not in ("chat.done", "chat.error"):
            pass
    results = [b for m in hub.get(f"/v1/conversations/{conv}").json()["messages"] if m["role"] == "tool"
               for b in m["content"] if b.get("type") == "tool_result"]  # fmt: skip
    files = [r["file"] for r in results if r.get("file")]
    assert [f["name"] for f in files] == ["Отчёт_ поездка.docx", "Отчёт_ поездка (2).docx", "Отчёт.pdf"]
    first = files[0]
    assert first["kind"] == "docx" and first["size"] > 1000
    assert first["lines"][:2] == ["Отчёт о поездке", "Короткое вступление с курсивом и кодом."]
    assert files[2]["blob"] and hub.get(f"/v1/visual/pictures/{files[2]['blob']}").status_code == 200  # its first page
    assert results[1]["output"].startswith("file made: Отчёт_ поездка (2).docx (docx,")
    assert results[3]["error"] and "kind must be one of docx, pdf, xlsx, md" in results[3]["output"]

    offered = next(t for t in model.calls[0][1] if t["name"] == "make_file")  # as every tool: its `parameters`
    assert offered["parameters"]["properties"]["kind"]["enum"] == ["docx", "pdf", "xlsx", "md"]
    folder = hub.app.state.chat.files / conv
    assert sorted(p.name for p in folder.iterdir()) == ["Отчёт.pdf", "Отчёт_ поездка (2).docx", "Отчёт_ поездка.docx"]
    got = hub.get(f"/v1/files/{conv}/{first['name']}")
    assert got.status_code == 200 and got.content == (folder / first["name"]).read_bytes()
    assert hub.get(f"/v1/files/{conv}/..%2Fsecret.txt").status_code == 404
    assert hub.delete(f"/v1/conversations/{conv}").status_code in (200, 204)
    assert not folder.exists()


class Steps:  # the scripted model of these tests: its steps in turn, then «Готово»
    @staticmethod
    def provider(steps):
        from hub.gateway.base import StreamEvent
        from tests.test_tools import ToolProvider

        class Scripted(ToolProvider):
            async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
                self.calls.append((messages, tools))
                step = self.steps.pop(0) if self.steps else None
                if tools and step:
                    yield StreamEvent("end", usage={"input_tokens": 9, "output_tokens": 2}, stop_reason="tool_use",
                                      tool_calls=step)  # fmt: skip
                    return
                yield StreamEvent("content", "Готово")
                yield StreamEvent("end", usage={"input_tokens": 9, "output_tokens": 1}, stop_reason="end_turn")

        return Scripted(steps)


def items_named(root, name):
    """Every item of the visual tree with this objectName (a list's delegates are not QObject children)."""
    found, stack = [], [root]
    while stack:
        item = stack.pop()
        if item.objectName() == name:
            found.append(item)
        stack.extend(item.childItems())
    return found


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_the_files_card_opens_shows_and_saves_the_file(hub, qapp, monkeypatch, tmp_path):  # noqa: F811
    """73.4 in the window on the real hub: under the model's call - a card per file: the name, its kind and size, the
    Word file's first lines, the PDF's first page as a picture; «Открыть» gives the file to the system's program,
    «Показать в папке» picks it out in the folder, «Сохранить как…» copies it where the person chose; a window on
    another computer fetches the file from the hub first."""
    from app.ui import controller as ui_controller
    from common.paths import DataPaths
    from tests.test_together import window_on
    from tests.test_tools import WS_HOST
    from tests.test_ui import wait_until

    word = {"id": "f1", "name": "make_file", "input": {"name": "Отчёт", "kind": "docx", "content": REPORT}}
    pdf = {"id": "f2", "name": "make_file", "input": {"name": "Отчёт", "kind": "pdf", "content": REPORT}}
    hub.app.state.gateway.register(Steps.provider([[word, pdf], None]))
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(f"/v1/conversations/{conv}/messages", json={"content": "Сделай отчёт", "model_id": "fake/echo"})
        while ws.receive_json()["type"] not in ("chat.done", "chat.error"):
            pass
    opened, shown = [], []
    monkeypatch.setattr(ui_controller.QDesktopServices, "openUrl", lambda url: opened.append(Path(url.toLocalFile())))
    with window_on(hub, qapp) as quick:
        app = quick.controller
        monkeypatch.setattr(app, "showFile", shown.append)  # Explorer itself is the user's: not opened by a test
        app.setMode("chats")
        app.openChat(conv)
        area = quick.areas.area_of(app.pane)
        wait_until(lambda: len([c for c in items_named(area, "fileCard") if c.property("visible")]) == 2)
        cards = {c.property("name"): c for c in items_named(area, "fileCard") if c.property("visible")}
        assert set(cards) == {"Отчёт.docx", "Отчёт.pdf"}
        docx, pdf_card = cards["Отчёт.docx"], cards["Отчёт.pdf"]
        assert docx.property("kind") == "Документ Word" and docx.property("size").endswith("КБ")
        assert docx.property("lines").startswith("Отчёт о поездке\nКороткое вступление")
        [page] = items_named(pdf_card, "fileCardPage")
        wait_until(lambda: page.property("implicitWidth") > 0)  # the first page came from the hub
        assert not items_named(pdf_card, "fileCardLines")[0].property("visible")

        here = hub.app.state.chat.files / conv
        app.pane.openMadeFile("Отчёт.docx")
        assert opened == [here / "Отчёт.docx"]
        app.pane.showMadeFile("Отчёт.pdf")
        assert shown == [str(here / "Отчёт.pdf")]
        target = tmp_path / "копия.docx"
        app.pane.saveMadeFileAs("Отчёт.docx", target.as_uri())
        assert target.read_bytes() == (here / "Отчёт.docx").read_bytes()

        far = DataPaths(tmp_path / "other-computer")  # a window whose data folder is not the hub's: over HTTP
        monkeypatch.setattr(app, "paths", far)
        app.pane.openMadeFile("Отчёт.pdf")
        wait_until(lambda: len(opened) == 2)
        assert opened[1] != here / "Отчёт.pdf" and opened[1].read_bytes() == (here / "Отчёт.pdf").read_bytes()
        assert quick.warnings == []


def answered(hub, text):  # noqa: F811
    """A chat whose model answered `text` without any tool (an old chat, a model that calls none)."""
    from hub.gateway.base import StreamEvent
    from tests.test_tools import WS_HOST, ToolProvider

    class Says(ToolProvider):
        async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
            yield StreamEvent("content", text)
            yield StreamEvent("end", usage={"input_tokens": 9, "output_tokens": 50}, stop_reason="end_turn")

    hub.app.state.gateway.register(Says([]))
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(f"/v1/conversations/{conv}/messages", json={"content": "Отчёт, пожалуйста", "model_id": "fake/echo"})
        while ws.receive_json()["type"] not in ("chat.done", "chat.error"):
            pass
    messages = hub.get(f"/v1/conversations/{conv}").json()["messages"]
    return conv, next(m["id"] for m in messages if m["role"] == "assistant"), messages[0]["id"]


def test_any_answer_and_a_canvas_become_files_without_a_tool(hub):  # noqa: F811
    """73.5, 73.6 on the real hub: an answer written without tools - into Word, PDF (its words read back), Markdown,
    and its table into Excel; the person's own message and another's chat - none; a canvas: the document into Word,
    the table into Excel (numbers as numbers) and into Markdown as a table; a drawing - refused in words."""
    import pypdf

    conv, answer, asked = answered(hub, REPORT)
    url = f"/v1/conversations/{conv}/messages/{answer}/export"
    made = {kind: hub.post(url, json={"kind": kind}).json()["file"] for kind in ("docx", "pdf", "md", "xlsx")}
    folder = hub.app.state.chat.files / conv
    assert made["docx"]["name"] == "Отчёт о поездке.docx" and made["md"]["name"] == "Отчёт о поездке.md"
    assert documents.read("a.docx", (folder / made["docx"]["name"]).read_bytes()).text().startswith("Отчёт о поездке")
    pdf = pypdf.PdfReader(folder / made["pdf"]["name"])
    assert "Регистан" in "".join(p.extract_text() for p in pdf.pages)
    assert (folder / made["md"]["name"]).read_text(encoding="utf-8") == REPORT
    assert "Регистан | 75000" in documents.read("t.xlsx", (folder / made["xlsx"]["name"]).read_bytes()).text()
    assert hub.post(f"/v1/conversations/{conv}/messages/{asked}/export", json={"kind": "pdf"}).status_code == 404
    other = hub.post("/v1/conversations", json={}).json()["id"]
    assert hub.post(f"/v1/conversations/{other}/messages/{answer}/export", json={"kind": "pdf"}).status_code == 404
    assert hub.post(url, json={"kind": "exe"}).status_code == 422

    text = hub.post("/v1/canvases", json={"conversation_id": conv, "content": REPORT}).json()
    prices = "Место;Цена\nРегистан;75 000\nОбсерватория;50 000\n"
    table = hub.post("/v1/canvases", json={"conversation_id": conv, "kind": "table", "title": "Цены",
                                           "content": prices}).json()  # fmt: skip
    drawing = hub.post("/v1/canvases", json={"conversation_id": conv, "kind": "svg", "content": "<svg/>"}).json()
    word = hub.post(f"/v1/canvases/{text['id']}/export", json={"kind": "docx"}).json()["file"]
    assert documents.read("c.docx", (folder / word["name"]).read_bytes()).text().startswith("Отчёт о поездке")
    excel = hub.post(f"/v1/canvases/{table['id']}/export", json={"kind": "xlsx"}).json()["file"]
    assert excel["name"] == "Цены.xlsx"
    assert "3: Обсерватория | 50000" in documents.read("c.xlsx", (folder / excel["name"]).read_bytes()).text()
    marked = hub.post(f"/v1/canvases/{table['id']}/export", json={"kind": "md"}).json()["file"]
    assert (folder / marked["name"]).read_text(encoding="utf-8").startswith("| Место | Цена |\n|---|---|\n")
    refused = hub.post(f"/v1/canvases/{drawing['id']}/export", json={"kind": "docx"})
    assert refused.status_code == 422 and "рисунок" in refused.json()["detail"]


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_download_as_under_an_answer_and_in_the_canvas(hub, qapp, tmp_path):  # noqa: F811
    """73.5, 73.6 in the window on the real hub: «Скачать как…» under an answer offers Word, PDF, Markdown - and Excel,
    the answer holding a table; the chosen kind lands where the person chose; the canvas's «Скачать как…» - its table
    into Excel, text typed and not yet saved going first."""
    from PySide6.QtCore import QMetaObject, QObject

    from tests.test_together import window_on
    from tests.test_ui import wait_until

    conv, answer, _asked = answered(hub, REPORT)
    with window_on(hub, qapp) as quick:
        app = quick.controller
        app.setMode("chats")
        app.openChat(conv)
        area = quick.areas.area_of(app.pane)
        wait_until(lambda: any(b.property("visible") for b in items_named(area, "exportAnswer")))
        button = next(b for b in items_named(area, "exportAnswer") if b.property("visible"))
        QMetaObject.invokeMethod(button, "click")
        wait_until(lambda: button.findChild(QObject, "exportMenu") is not None)
        menu = button.findChild(QObject, "exportMenu")
        assert [i["id"] for i in menu.property("items").toVariant()] == ["docx", "pdf", "md", "xlsx"]
        assert app.pane.exportTarget(REPORT, "pdf").endswith("/Отчёт о поездке.pdf")

        target = tmp_path / "ответ.pdf"
        app.pane.exportAnswer(f"m{answer}", "pdf", target.as_uri())
        wait_until(lambda: target.exists() and target.stat().st_size > 1000, timeout=60)
        assert target.read_bytes().startswith(b"%PDF")

        view = app.pane.canvas_view
        hub.post("/v1/canvases", json={"conversation_id": conv, "kind": "table", "title": "Цены",
                                       "content": "Место;Цена\nРегистан;75 000\n"})  # fmt: skip
        view.load()  # the test's window hears no events: the chat's canvases read again
        wait_until(lambda: any(c["name"] == "Цены" for c in view.canvases))
        view.choose(next(c["id"] for c in view.canvases if c["name"] == "Цены"))
        wait_until(lambda: view.kind == "table")
        assert [k["id"] for k in view.exportKinds] == ["xlsx", "docx", "pdf", "md"]
        view.setCell(1, 1, "80 000")  # typed: saved before the file is written
        sheet = tmp_path / "цены.xlsx"
        view.exportAs("xlsx", sheet.as_uri())
        wait_until(lambda: sheet.exists(), timeout=30)
        assert "2: Регистан | 80000" in documents.read("s.xlsx", sheet.read_bytes()).text()
        assert quick.warnings == []
