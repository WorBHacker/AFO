"""Stage 92: «Перевести…» - a Word file translated in its place keeps its heading's style, its table by rows and cells,
its header, and every part without text byte for byte (92.2); fifty paragraphs come back fifty, in their order, the
glossary told, a piece that lost its number asked again (92.1); a model gone in the middle - the pieces done kept, the
next start goes on from the first one left (92.1); subtitles keep their times (92.3); a PDF becomes a Word file by its
pages (92.4). The real hub, files on disk; the model translates by its script."""

from __future__ import annotations

import io
import json
import re
import time
import zipfile

from hub import documents, translate
from hub.gateway.base import GatewayError, Model, StreamEvent
from tests.test_attachments import pdf
from tests.test_tools import hub  # noqa: F401 - the real hub
from tests.test_ui import qapp  # noqa: F401 - offscreen: the window's test does not show on the user's screen

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
TYPES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/'
         'package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/></Types>')  # fmt: skip
WORDS = {"Договор поставки": "Supply contract", "Цена товара — 500 рублей.": "The price of the goods is 500 roubles.",
         "Товар": "Goods", "Количество": "Quantity", "Стол": "Table", "2": "2", "ООО «Ромашка»": "Romashka LLC",
         "Привет!": "Hello!", "Как дела?": "How are you?", "Цена 500 рублей.": "The price is 500 roubles.",
         "First page text.": "Текст первой страницы.", "Second page text.": "Текст второй страницы."}  # fmt: skip


def word_file() -> bytes:
    """A contract: a heading of style Heading1, a paragraph of three runs (one bold), a table of 2 by 2, a header."""

    def p(text, style=""):
        head = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
        return f"<w:p>{head}<w:r><w:t>{text}</w:t></w:r></w:p>"

    def row(*cells):
        return "<w:tr>" + "".join(f"<w:tc>{p(c)}</w:tc>" for c in cells) + "</w:tr>"

    body = (p("Договор поставки", "Heading1")
            + '<w:p><w:r><w:t xml:space="preserve">Цена товара — </w:t></w:r><w:r><w:rPr><w:b/></w:rPr>'
              "<w:t>500 рублей</w:t></w:r><w:r><w:t>.</w:t></w:r></w:p>"
            + "<w:tbl>" + row("Товар", "Количество") + row("Стол", "2") + "</w:tbl><w:p/><w:sectPr/>")  # fmt: skip
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{W}" '
                'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
                'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" mc:Ignorable="w14">'
                f"<w:body>{body}</w:body></w:document>")  # fmt: skip
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("[Content_Types].xml", TYPES)
        archive.writestr("word/document.xml", document)
        archive.writestr(
            "word/header1.xml", f'<w:hdr xmlns:w="{W}"><w:p><w:r><w:t>ООО «Ромашка»</w:t></w:r></w:p></w:hdr>'
        )
    return out.getvalue()


def english(text: str) -> str:
    if found := re.fullmatch(r"Абзац номер (\d+)\.", text):
        return f"Paragraph number {found.group(1)}."
    return WORDS.get(text, text)


class Translator:
    """A model that translates by its script; `lose_number` - the first answer drops that piece's number; `fail_at`
    - the n-th batch's first question fails as a model gone away would."""

    def __init__(self, name="tr", lose_number="", fail_at=0):
        self.name = name
        self.models = [Model(f"{name}/m", name, "m", name.title(), "local", {}, {})]
        self.lose_number, self.fail_at = lose_number, fail_at
        self.asked: list[list[dict]] = []
        self.batches = 0

    async def list_models(self):
        return self.models

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None, **more):
        self.asked.append(list(messages))  # as it was asked: the asker adds its next words to the same list
        if messages[0]["content"].startswith("You prepare the translation"):
            answer = json.dumps({"terms": [{"source": "Ромашка", "target": "Romashka"}]}, ensure_ascii=False)
        else:
            sources = json.loads(messages[1]["content"])
            first = len(messages) == 2
            if first:
                self.batches += 1
                if self.batches == self.fail_at:
                    raise GatewayError("the model went away")
            out = [english(s) for s in sources]
            if first and self.lose_number in sources:
                out = [
                    re.sub(r"\d+ ", "", o) if s == self.lose_number else o for s, o in zip(sources, out, strict=True)
                ]
            answer = json.dumps({"pieces": out}, ensure_ascii=False)
        yield StreamEvent("content", answer)
        yield StreamEvent("end", usage={"input_tokens": 10, "output_tokens": 5}, stop_reason="end_turn")


def use(hub, provider):  # noqa: F811
    hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    return provider


def until(hub, tid, *states, timeout=30.0):  # noqa: F811
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        found = hub.get(f"/v1/translations/{tid}").json()
        if found["state"] in states:
            return found
        time.sleep(0.05)
    raise AssertionError(f"still {found['state']}")


def test_a_word_file_translated_in_its_place_keeps_its_form():
    """92.2: the heading's style, the table's rows and cells, the header translated, the parts without text as they
    were byte for byte - Word's namespaces too."""
    data = word_file()
    pieces = translate.word_pieces(data)
    assert [t for _p, _a, t in pieces] == ["Договор поставки", "Цена товара — 500 рублей.", "Товар", "Количество",
                                           "Стол", "2", "ООО «Ромашка»"]  # fmt: skip
    assert pieces[-1][0] == "word/header1.xml"
    done = translate.word_written(data, {(part, at): english(text) for part, at, text in pieces})
    with zipfile.ZipFile(io.BytesIO(done)) as archive, zipfile.ZipFile(io.BytesIO(data)) as was:
        xml = archive.read("word/document.xml").decode("utf-8")
        assert archive.read("[Content_Types].xml") == was.read("[Content_Types].xml")
        assert "Romashka LLC" in archive.read("word/header1.xml").decode("utf-8")
    assert '<w:pStyle w:val="Heading1"/>' in xml and 'mc:Ignorable="w14"' in xml and "xmlns:w14=" in xml
    assert xml.count("<w:tr>") == 2 and xml.count("<w:tc>") == 4 and "<w:b/>" in xml
    text = documents.docx(done).text()
    assert "Supply contract" in text and "The price of the goods is 500 roubles." in text and "Quantity" in text


def test_fifty_paragraphs_in_order_the_glossary_told_and_a_lost_number_asked_again(hub, tmp_path):  # noqa: F811
    """92.1: the terms proposed, changed by the person; 50 paragraphs - 50 back in their order; the piece whose number
    the first answer dropped is asked again and comes with it; the new file beside, the document untouched."""
    lines = [f"Абзац номер {n}." for n in range(1, 51)]
    lines[12] = "Цена 500 рублей."
    source = tmp_path / "текст.txt"
    source.write_bytes("\n\n".join(lines).encode("utf-8"))
    model = use(hub, Translator(lose_number="Цена 500 рублей."))
    made = hub.post("/v1/translations", json={"path": str(source), "language": "en", "model_id": "tr/m"})
    assert made.status_code == 201, made.text
    tid = made.json()["id"]
    ready = until(hub, tid, "ready")
    assert ready["glossary"] == [{"source": "Ромашка", "target": "Romashka"}] and ready["total"] == 50
    terms = [{"source": "Ромашка", "target": "Camomile"}]
    assert hub.put(f"/v1/translations/{tid}/glossary", json={"terms": terms}).json()["glossary"] == terms
    hub.post(f"/v1/translations/{tid}/start")
    done = until(hub, tid, "done", "failed")
    assert done["state"] == "done", done["error"]
    result = (tmp_path / "текст.en.txt").read_bytes().decode("utf-8")
    expected = [english(line) for line in lines]
    assert [p.strip() for p in result.split("\n\n") if p.strip()] == expected
    assert "The price is 500 roubles." in result
    asked = [m for m in model.asked if not m[0]["content"].startswith("You prepare")]
    assert all("«Ромашка» → «Camomile»" in m[0]["content"] for m in asked)
    again = [m for m in asked if len(m) == 4]
    assert len(again) == 1 and "lost or changed a number" in again[0][3]["content"]
    assert source.read_bytes().decode("utf-8").startswith("Абзац номер 1.")


def test_a_model_gone_in_the_middle_goes_on_from_the_first_piece_left(hub, tmp_path):  # noqa: F811
    """92.1: the second batch's model fails - «failed», the first batch kept; started again - only the rest is asked."""
    source = tmp_path / "long.txt"
    source.write_bytes("\n\n".join(f"Абзац номер {n}." for n in range(1, 31)).encode("utf-8"))
    model = use(hub, Translator(fail_at=2))
    tid = hub.post("/v1/translations", json={"path": str(source), "language": "en", "model_id": "tr/m"}).json()["id"]
    until(hub, tid, "ready")
    hub.post(f"/v1/translations/{tid}/start")
    failed = until(hub, tid, "failed", "done")
    assert failed["state"] == "failed" and failed["done"] == 20 and "went away" in failed["error"]
    before = len(model.asked)
    hub.post(f"/v1/translations/{tid}/start")
    assert until(hub, tid, "done", "failed")["state"] == "done"
    later = [json.loads(m[1]["content"]) for m in model.asked[before:]]
    assert later == [[f"Абзац номер {n}." for n in range(21, 31)]]  # the first twenty not asked again
    assert "Paragraph number 30." in (tmp_path / "long.en.txt").read_text(encoding="utf-8")


def test_subtitles_keep_their_times_a_word_file_and_a_pdf(hub, tmp_path):  # noqa: F811
    """92.3, 92.2, 92.4 through the hub: the cues' times as they were; the Word file beside with its heading's style;
    a PDF - a Word file by its pages."""
    use(hub, Translator())
    subtitles = tmp_path / "ролик.srt"
    subtitles.write_bytes(
        "1\n00:00:01,000 --> 00:00:03,500\nПривет!\n\n2\n00:00:04,000 --> 00:00:06,000\nКак дела?\n".encode()
    )
    word = tmp_path / "договор.docx"
    word.write_bytes(word_file())
    paper = tmp_path / "report.pdf"
    paper.write_bytes(pdf(["First page text.", "Second page text."]))
    made = {}
    for path, language in ((subtitles, "en"), (word, "en"), (paper, "ru")):
        tid = hub.post("/v1/translations", json={"path": str(path), "language": language, "model_id": "tr/m"}).json()[
            "id"
        ]
        until(hub, tid, "ready")
        hub.post(f"/v1/translations/{tid}/start")
        made[path.suffix] = until(hub, tid, "done", "failed")
        assert made[path.suffix]["state"] == "done", made[path.suffix]["error"]
    srt = (tmp_path / "ролик.en.srt").read_text(encoding="utf-8")
    assert srt == "1\n00:00:01,000 --> 00:00:03,500\nHello!\n\n2\n00:00:04,000 --> 00:00:06,000\nHow are you?\n\n"
    data = (tmp_path / "договор.en.docx").read_bytes()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert '<w:pStyle w:val="Heading1"/>' in archive.read("word/document.xml").decode("utf-8")
    assert "Supply contract" in documents.docx(data).text()
    assert made[".pdf"]["result"].endswith("report.ru.docx")
    text = documents.docx((tmp_path / "report.ru.docx").read_bytes()).text()
    assert "Текст первой страницы." in text and "Текст второй страницы." in text


def roles(hub, **chosen):  # noqa: F811
    response = hub.put("/v1/model_settings", json={"model_id": "", "settings": {"roles": chosen}})
    assert response.status_code == 200, response.text


def test_a_document_translated_from_the_window(hub, qapp, tmp_path):  # noqa: F811
    """92.5 on the real hub, the window offscreen: a file and a language - the terms come, one is kept untranslated,
    «Перевести» - done, the new file named, the terms as the person left them."""
    from tests.test_together import window_on
    from tests.test_ui import wait_until

    use(hub, Translator())
    roles(hub, chat="tr/m")
    source = tmp_path / "ролик.srt"
    source.write_bytes("1\n00:00:01,000 --> 00:00:03,500\nПривет!\n".encode())
    with window_on(hub, qapp) as quick:
        view = quick.controller.translate_view
        assert view.languages[0]["id"] == "en"
        view.make(str(source), "en")
        wait_until(lambda: bool(view.now.get("id")))
        tid = view.now["id"]
        until(hub, tid, "ready")
        view.on_event("translation.changed", {"id": tid})  # as the hub's event tells the window
        wait_until(lambda: view.now.get("state") == "ready")
        assert view.now["glossary"] == [{"source": "Ромашка", "target": "Romashka"}]
        view.keepTerm(0)
        assert view.now["glossary"] == [{"source": "Ромашка", "target": "Ромашка"}]
        view.start()
        wait_until(lambda: view.now.get("state") in ("running", "done"))
        until(hub, tid, "done", "failed")
        view.on_event("translation.changed", {"id": tid})
        wait_until(lambda: view.now.get("state") == "done")
        assert view.now["resultName"] == "ролик.en.srt" and view.now["done"] == 1
        assert hub.get(f"/v1/translations/{tid}").json()["glossary"] == [{"source": "Ромашка", "target": "Ромашка"}]
        assert quick.warnings == []
