"""Stage 73: files out - a report in Word, a table in Excel (73.1), a PDF printed by Qt in a process of its own
(73.2)."""

from __future__ import annotations

import io
import zipfile
from xml.etree import ElementTree

import pypdf
import pytest

from hub import documents, exporters
from tests.test_tools import hub  # noqa: F401 - the real hub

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
    hub.app.state.gateway.register(Steps([[word, again], [pdf, wrong], None]))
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

    folder = hub.app.state.chat.files / conv
    assert sorted(p.name for p in folder.iterdir()) == ["Отчёт.pdf", "Отчёт_ поездка (2).docx", "Отчёт_ поездка.docx"]
    got = hub.get(f"/v1/files/{conv}/{first['name']}")
    assert got.status_code == 200 and got.content == (folder / first["name"]).read_bytes()
    assert hub.get(f"/v1/files/{conv}/..%2Fsecret.txt").status_code == 404
    assert hub.delete(f"/v1/conversations/{conv}").status_code in (200, 204)
    assert not folder.exists()
