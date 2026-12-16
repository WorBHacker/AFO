"""Documents read part by part (stage 71.1): a PDF's pages and a presentation's slides stand under their marks in
what the model reads, a Word document's table comes row by row, and a PDF under a password is refused in words.
(71.3) A document's pages are kept in the database - once, whichever chats it is sent to; a long one goes to the model
as its map, and its pages are found by words. (71.4) The model finds and reads the pages with its tools - doc_search
and doc_read; a chat without them gets the document whole, as before. (71.6) An agent reads a document in a folder
it is allowed, a chat - one in its project. (71.2) A workbook of Excel is read sheet by sheet, its rows under their
numbers. (71.5) A scanned page is drawn and read by a model that sees - once. (71.7) A
large document goes to the hub by its path: the window names the file, the hub reads it."""

import base64
import datetime
import functools
import io
import re
import struct
import zipfile
import zlib

import openpyxl
import pypdf
import pytest

from hub import agent_tools as at
from hub import attachments, chat, documents
from hub.auth import create_client
from hub.db import Database, migrate
from hub.gateway.base import Model
from tests.test_attachments import b64, pdf, qapp  # noqa: F401 - qapp is a fixture
from tests.test_autonomous import Scripted, use
from tests.test_changes import wait
from tests.test_tools import WS_HOST, ctx, hub, tool  # noqa: F401 - the fixtures

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
NOTES = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide"
SLIDE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"


def zipped(parts: dict[str, str]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, text in parts.items():
            archive.writestr(name, text)
    return out.getvalue()


def word_with_a_table() -> bytes:
    def paragraph(text):
        return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"

    def row(*cells):
        return "<w:tr>" + "".join(f"<w:tc>{paragraph(cell)}</w:tc>" for cell in cells) + "</w:tr>"

    body = (paragraph("Продажи за март") + "<w:tbl>" + row("Товар", "Штук", "Сумма") + row("Чай", "12", "3 600")
            + "</w:tbl>" + paragraph("Итог верен."))  # fmt: skip
    return zipped({"word/document.xml": f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>'})


def shape(text: str, kind: str = "") -> str:
    """A slide's shape with one paragraph; `kind` - its placeholder (title, body...)."""
    place = f'<p:nvSpPr><p:nvPr><p:ph type="{kind}"/></p:nvPr></p:nvSpPr>' if kind else ""
    return f"<p:sp>{place}<p:txBody><a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:txBody></p:sp>"


def slide(*shapes: str) -> str:
    return f'<p:sld xmlns:p="{P}" xmlns:a="{A}"><p:cSld><p:spTree>{"".join(shapes)}</p:spTree></p:cSld></p:sld>'


def presentation() -> bytes:
    """Three slides whose files are numbered otherwise than they are shown: the show's order is the list in
    ppt/presentation.xml. The first has a title written after its text, the second a table and the speaker's notes,
    the third nothing but its number."""
    table = ('<p:graphicFrame><a:graphic><a:graphicData><a:tbl>'
             "<a:tr><a:tc><a:txBody><a:p><a:r><a:t>Год</a:t></a:r></a:p></a:txBody></a:tc>"
             "<a:tc><a:txBody><a:p><a:r><a:t>Выручка</a:t></a:r></a:p></a:txBody></a:tc></a:tr>"
             "<a:tr><a:tc><a:txBody><a:p><a:r><a:t>2026</a:t></a:r></a:p></a:txBody></a:tc>"
             "<a:tc><a:txBody><a:p><a:r><a:t>4,2 млн</a:t></a:r></a:p></a:txBody></a:tc></a:tr>"
             "</a:tbl></a:graphicData></a:graphic></p:graphicFrame>")  # fmt: skip
    number = '<p:sp><p:txBody><a:p><a:fld type="slidenum"><a:t>3</a:t></a:fld></a:p></p:txBody></p:sp>'
    notes = (f'<p:notes xmlns:p="{P}" xmlns:a="{A}"><p:cSld><p:spTree>{shape("2", "sldNum")}'
             f"{shape('Сказать о росте вдвое', 'body')}</p:spTree></p:cSld></p:notes>")  # fmt: skip
    return zipped({
        "ppt/presentation.xml": (f'<p:presentation xmlns:p="{P}" xmlns:r="{R}"><p:sldIdLst>'
                                 '<p:sldId id="256" r:id="rId7"/><p:sldId id="257" r:id="rId2"/>'
                                 '<p:sldId id="258" r:id="rId5"/></p:sldIdLst></p:presentation>'),
        "ppt/_rels/presentation.xml.rels": (f'<Relationships xmlns="{RELS}">'
                                            f'<Relationship Id="rId2" Type="{SLIDE}" Target="slides/slide1.xml"/>'
                                            f'<Relationship Id="rId5" Type="{SLIDE}" Target="/ppt/slides/slide2.xml"/>'
                                            f'<Relationship Id="rId7" Type="{SLIDE}" Target="slides/slide3.xml"/>'
                                            "</Relationships>"),
        "ppt/slides/slide3.xml": slide(shape("Три причины"), shape("План на год", "title")),
        "ppt/slides/slide1.xml": slide(shape("Рост", "title"), table),
        "ppt/slides/_rels/slide1.xml.rels": (f'<Relationships xmlns="{RELS}"><Relationship Id="rId1" Type="{NOTES}" '
                                             'Target="../notesSlides/notesSlide1.xml"/></Relationships>'),
        "ppt/notesSlides/notesSlide1.xml": notes,
        "ppt/slides/slide2.xml": slide(number),
    })  # fmt: skip


def test_a_pdfs_pages_and_a_shows_slides_stand_under_their_marks(tmp_path):
    """Before 71.1 a PDF's pages were joined by an empty line - the model could not say which page a fact was on -
    and a presentation was refused «не текст и не картинка»."""
    report, show = attachments.blocks(tmp_path, [
        {"name": "отчёт.pdf", "data": b64(pdf(["First page", "", "Third page"]))},
        {"name": "доклад.pptx", "data": b64(presentation())},
    ])  # fmt: skip
    assert report["source"] == "pdf" and report["pages"] == 3 and report["unit"] == "page"
    assert report["text"] == "[page 1]\nFirst page\n\n[page 3]\nThird page"  # a page without text keeps its number
    assert show["source"] == "pptx" and show["pages"] == 3 and show["unit"] == "slide"
    assert show["text"] == (
        "[slide 1]\nПлан на год\nТри причины\n\n"  # the title first, wherever it is written
        "[slide 2]\nРост\nГод | Выручка\n2026 | 4,2 млн\n(notes: Сказать о росте вдвое)"
    )
    read = attachments.prompt_text([{"type": "text", "text": "Что на третьей?"}, report, show])
    assert '<attachment name="отчёт.pdf" pages="3">\n[page 1]\nFirst page' in read
    assert '<attachment name="доклад.pptx" slides="3">\n[slide 1]\n' in read
    old = {"type": "file", "name": "прежний.pdf", "text": "one\n\ntwo", "source": "pdf"}  # a message of before 71.1
    assert attachments.as_text(old) == '<attachment name="прежний.pdf">\none\n\ntwo\n</attachment>'  # as it was sent
    assert attachments.look("доклад.pptx", presentation()) == ""  # the window's row: it goes whole
    # (the live check of 71.8) a PDF that spaces its words with no-break spaces - PyMuPDF's, many a program's - reads
    # with plain ones: the model is not sent a strange character between every two words
    assert documents.read("a.pdf", pdf(["The\xa0fee\xa0is\xa0500"])).pages[0].text == "The fee is 500"
    broken = b"PK\x03\x04\x14\x00\x00\x00"
    assert attachments.look("доклад.pptx", broken) == "unknown"
    with pytest.raises(attachments.AttachmentError, match="презентация не читается"):
        attachments.blocks(tmp_path, [{"name": "доклад.pptx", "data": b64(broken)}])


def test_a_word_documents_table_comes_row_by_row(tmp_path):
    """Before 71.1 every cell was a line of its own: «Чай», «12», «3 600» - which number is whose, nobody could say."""
    (found,) = attachments.blocks(tmp_path, [{"name": "продажи.docx", "data": b64(word_with_a_table())}])
    assert found["text"] == "Продажи за март\nТовар | Штук | Сумма\nЧай | 12 | 3 600\nИтог верен."
    assert "pages" not in found  # a Word file does not say where its pages end
    assert attachments.look("продажи.docx", word_with_a_table()) == ""


def test_a_pdf_under_a_password_is_refused_in_words(tmp_path):
    def locked(user: str) -> bytes:
        writer = pypdf.PdfWriter()
        for page in pypdf.PdfReader(io.BytesIO(pdf(["Secret page"]))).pages:
            writer.add_page(page)
        writer.encrypt(user_password=user, owner_password="owner", algorithm="RC4-128")
        out = io.BytesIO()
        writer.write(out)
        return out.getvalue()

    with pytest.raises(attachments.AttachmentError, match="защищён паролем"):
        attachments.blocks(tmp_path, [{"name": "договор.pdf", "data": b64(locked("1234"))}])
    (found,) = attachments.blocks(tmp_path, [{"name": "договор.pdf", "data": b64(locked(""))}])
    assert found["text"] == "[page 1]\nSecret page"  # locked against changes only: it opens without a password
    assert documents.read("notes.txt", b"plain text") is None  # not a document: the text reader's


def test_the_model_is_told_which_page_it_reads(hub):  # noqa: F811
    """Through the hub: the message goes with a PDF, and the request the model gets holds the pages' marks."""
    reader = use(hub, Scripted("reader", ["Это на странице 2."]))
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    files = [{"name": "устав.pdf", "data": b64(pdf(["Chapter one", "The fee is 500", "Chapter three"]))}]
    sent = hub.post(f"/v1/conversations/{conv}/messages",
                    json={"content": "Где сказано о взносе?", "model_id": "reader/m", "files": files})  # fmt: skip
    assert sent.status_code == 202, sent.text
    (stored,) = sent.json()["user_message"]["content"][1:]
    assert stored["pages"] == 3 and stored["unit"] == "page"
    wait(lambda: reader.prompts)
    asked = reader.prompts[0][-1]["content"]
    assert '<attachment name="устав.pdf" pages="3">' in asked and "[page 2]\nThe fee is 500" in asked
    wait(lambda: conv not in hub.get("/v1/conversations").json()["busy"])


# --- 71.3: a document's pages in the database, its map, the search ---

SECRET = "sk-ant-api03-" + "x" * 40
FILLER = " ".join(["quarterly figures of the northern branch were reviewed and found in order"] * 9)  # ~700 letters


def long_pdf(pages: int = 300) -> bytes:
    """A report of `pages` pages, each about 700 letters long: more than a model reads at once. One page names the
    fee, another holds a key."""
    said = {157: "The membership fee is 500 a year.", 201: f"The key of the archive is {SECRET} for now."}
    return pdf([f"Section {n}. {said.get(n, '')} {FILLER}" for n in range(1, pages + 1)])


def shelf(tmp_path):
    db = Database(tmp_path / "hub.db")
    db.call(migrate)
    return db, documents.Library(db)


def test_a_long_document_goes_as_its_map_and_is_found_by_words(tmp_path, monkeypatch):
    """Before 71.3 a PDF of 300 pages went to the model as its first 200 000 characters with every request: more than
    a local model's window, so the middle was cut - and what stood past the cut was nowhere at all."""
    db, library = shelf(tmp_path)
    read = []
    whole = documents.pdf
    monkeypatch.setattr(documents, "pdf", lambda data, *more: read.append(len(data)) or whole(data, *more))
    files = [{"name": "report.pdf", "data": b64(long_pdf())}]
    (block,) = attachments.blocks(tmp_path / "blobs", files, read=library.read)
    assert block["pages"] == 300 and block["chars"] > attachments.TEXT_CHARS and block["cut"] is True
    assert SECRET not in block["text"] and SECRET not in block["map"]

    as_before = attachments.prompt_text([block])  # no word of how much the model takes: whole, as it was
    assert len(as_before) > attachments.TEXT_CHARS and "[page 157]" in as_before
    shown = attachments.prompt_text([block], room=20_000)  # a model with a small window
    assert shown.startswith('<attachment name="report.pdf" pages="300" shown="map">') and len(shown) < 5_000
    assert "the rest is NOT here" in shown and shown.endswith("find it with doc_search]\n</attachment>")
    assert "doc_search" in shown and "doc_read" in shown and "[page 1]\nSection 1." in shown
    assert "[page 157]" not in shown  # the fee's page is not in the map: it is found
    small = attachments.blocks(tmp_path / "blobs", [{"name": "a.pdf", "data": b64(pdf(["One page"]))}],
                               read=library.read)  # fmt: skip
    assert "map" not in small[0] and "[page 1]\nOne page" in attachments.prompt_text(small, room=20_000)

    blob = block["blob"]
    assert db.call(lambda conn: documents.facts(conn, blob)) == {"kind": "pdf", "unit": "page", "pages": 300,
                                                                 "chars": block["chars"]}  # fmt: skip
    found = db.call(lambda conn: documents.search(conn, blob, "membership fees"))
    assert found[0][0] == 157 and "[membership]" in found[0][1]  # one word of the two is there: found all the same
    assert db.call(lambda conn: documents.search(conn, blob, "fee of the membership"))[0][0] == 157
    assert db.call(lambda conn: documents.search(conn, blob, "zebra")) == []
    assert db.call(lambda conn: documents.search(conn, blob, '"); DROP TABLE documents; --')) == []
    pages = db.call(lambda conn: documents.pages(conn, blob, 157, 158))
    assert [page.number for page in pages] == [157, 158] and pages[0].text.startswith("Section 157. The membership")
    (kept,) = db.call(lambda conn: documents.pages(conn, blob, 201, 201))
    assert SECRET not in kept.text and "The key of the archive is" in kept.text  # kept as the model reads it

    (again,) = attachments.blocks(tmp_path / "blobs", [{"name": "copy.pdf", "data": files[0]["data"]}],
                                  read=library.read)  # fmt: skip
    assert len(read) == 2 and again["blob"] == blob  # the long one and the small one: each read once
    assert {k: v for k, v in again.items() if k != "name"} == {k: v for k, v in block.items() if k != "name"}

    assert documents.forget_missing(db, tmp_path / "blobs", spare_s=0) == 0  # the files are there: so are the pages
    (tmp_path / "blobs" / blob).unlink()
    assert documents.forget_missing(db, tmp_path / "blobs") == 0  # read just now: its file may be on its way
    assert documents.forget_missing(db, tmp_path / "blobs", spare_s=0) == 1  # the pages live while the file does
    assert db.call(lambda conn: documents.facts(conn, blob)) is None
    assert db.call(lambda conn: documents.search(conn, blob, "membership")) == []
    assert db.call(lambda conn: conn.execute("SELECT count(*) FROM document_pages").fetchone()[0]) == 1
    db.call(lambda conn: conn.execute("INSERT INTO document_pages_fts(document_pages_fts) VALUES ('integrity-check')"))
    db.close()


def test_a_word_document_has_the_pages_word_left_in_it(tmp_path):
    """A Word file holds no pages - but Word leaves a mark where each began when it last showed the document. A file
    with the marks is read by them; a long one without them (another program's) - in parts of about a page."""

    def paragraph(text, mark=False):
        return f"<w:p><w:r>{'<w:lastRenderedPageBreak/>' if mark else ''}<w:t>{text}</w:t></w:r></w:p>"

    def word(body):
        return zipped({"word/document.xml": f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>'})

    marked = documents.read("договор.docx", word(paragraph("Стороны договора") + paragraph("Предмет", mark=True)
                                                 + paragraph("Подписи", mark=True)))  # fmt: skip
    assert marked.unit == "page" and [(p.number, p.text) for p in marked.pages] == [
        (1, "Стороны договора"), (2, "Предмет"), (3, "Подписи")]  # fmt: skip
    plain = documents.read("заметка.docx", word(paragraph("Короткая заметка")))
    assert plain.unit == "" and plain.text() == "Короткая заметка"
    long = documents.read("книга.docx", word("".join(paragraph(f"Абзац {n}. " + "слово " * 80) for n in range(40))))
    assert long.unit == "part" and len(long.pages) > 5
    assert all(len(page.text) <= documents.PART_CHARS for page in long.pages)
    whole = "\n".join(f"Абзац {n}. " + "слово " * 80 for n in range(40)).strip()
    assert "\n".join(page.text for page in long.pages) == whole  # nothing is lost between the parts
    assert long.text().startswith("[part 1]\nАбзац 0.")


def test_a_file_sent_to_two_chats_is_read_once(hub, monkeypatch):  # noqa: F811
    use(hub, Scripted("reader", ["Прочитал.", "Прочитал."]))
    read = []
    whole = documents.pdf
    monkeypatch.setattr(documents, "pdf", lambda data, *more: read.append(len(data)) or whole(data, *more))
    files = [{"name": "устав.pdf", "data": b64(long_pdf(30))}]
    blobs = set()
    for _chat in range(2):
        conv = hub.post("/v1/conversations", json={}).json()["id"]
        sent = hub.post(f"/v1/conversations/{conv}/messages",
                        json={"content": "Прочти", "model_id": "reader/m", "files": files})  # fmt: skip
        assert sent.status_code == 202, sent.text
        blobs.add(sent.json()["user_message"]["content"][1]["blob"])
        wait(lambda conv=conv: conv not in hub.get("/v1/conversations").json()["busy"])
    assert len(read) == 1 and len(blobs) == 1
    (blob,) = blobs
    db = hub.app.state.db
    assert db.call(lambda conn: documents.facts(conn, blob))["pages"] == 30
    assert db.call(lambda conn: documents.search(conn, blob, "northern branch"))[0][0] in range(1, 31)


# --- 71.4: the model's tools for a long document ---


class Small(Scripted):
    """A scripted model with a window of 8 000 tokens: a long document does not fit in it."""

    def __init__(self, name, script):
        super().__init__(name, script)
        self.models = [Model(f"{name}/m", name, "m", "Small", "local", {"context": 8192}, {})]


def ask(hub, model, files, text="Какой взнос?", conv=None):  # noqa: F811
    conv = conv or hub.post("/v1/conversations", json={}).json()["id"]
    sent = hub.post(f"/v1/conversations/{conv}/messages",
                    json={"content": text, "model_id": f"{model.name}/m", "files": files})  # fmt: skip
    assert sent.status_code == 202, sent.text
    wait(lambda: not model.script and conv not in hub.get("/v1/conversations").json()["busy"])
    return conv


def test_the_model_finds_and_reads_the_page_of_a_long_document(hub):  # noqa: F811
    """Before 71.4 a model with a small window got the document's first 200 000 characters, and the hub cut their
    middle out to fit them in: what stood on page 157 of 300 never reached it, and it had no way to ask for it."""
    reader = use(hub, Small("reader", [
        [("doc_search", {"file": "report.pdf", "query": "membership fees"})],
        [("doc_read", {"file": "report.pdf", "page": 157})],
        [("doc_read", {"page": 299, "last": 300}), ("doc_read", {"file": "REPORT.PDF", "page": 1, "last": 300}),
         ("doc_read", {"file": "report.pdf", "page": 301}), ("doc_read", {"file": "other.pdf", "page": 1}),
         ("doc_search", {"query": "zebra"}), ("doc_read", {"file": "report.pdf", "page": "157-158"}),
         ("doc_read", {"file": "report.pdf"})],
        "Взнос — 500 в год (стр. 157).",
    ]))  # fmt: skip
    files = [{"name": "report.pdf", "data": b64(long_pdf())}]
    conv = ask(hub, reader, files)
    assert {"doc_search", "doc_read"} <= {tool["name"] for tool in chat.NEW_CHAT_TOOLS}
    first = reader.prompts[0][-1]["content"]
    assert first.startswith('Какой взнос?\n\n<attachment name="report.pdf" pages="300" shown="map">')
    assert len(first) < 5_000 and "[page 157]" not in first  # the map, not 200 000 characters
    again = next(turn["content"] for turn in reader.prompts[-1] if turn["role"] == "user")
    assert again == first  # and the same in every request of the chat
    # as the chat keeps them: a later request may hold an earlier answer shortened to fit the window
    kept = hub.get(f"/v1/conversations/{conv}").json()["messages"]
    found, page, last, row, past, unknown, nothing, two, unsaid = [
        block["output"] for message in kept if message["role"] == "tool" for block in message["content"]
    ]
    assert found.startswith("report.pdf: 300 pages. Found on 1:\n[page 157] ") and "[membership]" in found
    assert page.startswith("[page 157]\nSection 157. The membership fee is 500 a year.") and "[page 158]" not in page
    assert last.startswith("[page 299]\nSection 299.") and "\n\n[page 300]\nSection 300." in last  # the chat's one
    assert row.startswith("[page 1]\nSection 1.") and len(row) <= documents.read_chars(8192) + 200
    assert re.search(r"\[pages \d+-300 are not shown: too much for one call - ask for them in the next\]$", row)
    assert documents.read_chars(8192) == 3_500 and documents.read_chars(131072) == 40_000  # (71.8) an eighth
    assert past == "not done: report.pdf has 300 pages - there is no page 301"
    assert unknown == "not done: no document «other.pdf» in this chat - its documents: report.pdf"
    assert nothing.startswith("report.pdf: nothing found for these words in its 300 pages")
    assert two.startswith("[page 157]\n") and "\n\n[page 158]\nSection 158." in two  # «157-158» as a model may write
    assert unsaid == "not done: say which page to read - `page`, a number from 1 to 300"

    # a chat begun before these tools keeps its own list (D14): the document goes to it whole, as before
    old = hub.post("/v1/conversations", json={}).json()["id"]
    hub.app.state.db.call(lambda conn: conn.execute("UPDATE conversations SET tools = '[]' WHERE id = ?", (old,)))
    blind = use(hub, Small("blind", ["Не знаю."]))
    ask(hub, blind, files, conv=old)
    whole = blind.prompts[0][-1]["content"]
    assert 'shown="map"' not in whole and '<attachment name="report.pdf" pages="300" cut="first 200000 char' in whole

    # a model whose window takes the document whole gets it whole: nothing to look up
    wide = use(hub, Scripted("wide", ["Прочитал."]))  # its window is not known: as before
    ask(hub, wide, [{"name": "short.pdf", "data": b64(long_pdf(12))}])
    assert "[page 12]\nSection 12." in wide.prompts[0][-1]["content"]
    roomy = use(hub, Small("roomy", ["Прочитал."]))
    roomy.models = [Model("roomy/m", "roomy", "m", "Roomy", "local", {"context": 131072}, {})]
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    ask(hub, roomy, [{"name": "short.pdf", "data": b64(long_pdf(12))}])
    assert "[page 12]\nSection 12." in roomy.prompts[0][-1]["content"]


# --- 71.6: documents in an agent's folder and in a project ---


def test_an_agent_and_a_project_read_documents(tmp_path, ctx, repo):  # noqa: F811
    """Before 71.6 the agent's folder_read said of a PDF «not read: a binary file», and a project's read_file - «is
    a binary file»: a report lying in the folder was closed to the model."""
    db, _library = shelf(tmp_path)
    folder = tmp_path / "Отчёты"
    folder.mkdir()
    files = {"устав.pdf": pdf(["Chapter one", "The fee is 500", f"The key is {SECRET}"]),
             "продажи.docx": word_with_a_table(), "доклад.pptx": presentation(), "program.bin": b"MZ\0\0binary",
             "сломан.pdf": b"%PDF-1.7\n...", "книга.pdf": long_pdf(900)}  # fmt: skip
    for name, data in files.items():
        (folder / name).write_bytes(data)
        (repo / name).write_bytes(data)
    db.call(lambda c: at.set_setting(c, at.FOLDERS, at.check_folders([{"path": str(folder)}])))

    def read(name, **more):
        return db.call(lambda c: at.folder_read(c, str(folder / name), **more))

    text = read("устав.pdf")
    assert text.startswith("[устав.pdf: a pdf document read as text, 3 pages]\n[page 1]\nChapter one\n\n[page 2]\n")
    assert SECRET not in text and "[page 3]\nThe key is" in text  # through the secret filter
    assert read("устав.pdf", page=2).startswith("[устав.pdf: a pdf document read as text, 3 pages - from page 2]\n"
                                                "[page 2]\nThe fee is 500")  # fmt: skip
    assert read("продажи.docx") == ("[продажи.docx: a docx document read as text]\n"
                                    "Продажи за март\nТовар | Штук | Сумма\nЧай | 12 | 3 600\nИтог верен.")  # fmt: skip
    assert "[slide 2]\nРост\nГод | Выручка" in read("доклад.pptx")
    book = read("книга.pdf")  # more than one call gives: it says where to read on
    assert len(book) <= at.READ_MAX + 200 and "are not shown: read on with page=" in book
    on = int(book.rsplit("page=", 1)[1].rstrip("]"))
    assert f"[page {on - 1}]\n" in book and f"[page {on}]\n" not in book
    assert read("книга.pdf", page=on).split("\n", 2)[1] == f"[page {on}]"
    with pytest.raises(at.AgentToolError, match="has 3 pages"):
        read("устав.pdf", page=4)
    with pytest.raises(at.AgentToolError, match="not read: a binary file"):
        read("program.bin")  # not a document: as it was
    with pytest.raises(at.AgentToolError, match="not read: "):
        read("сломан.pdf")
    assert "PDF" in next(t for t in at.TOOLS if t["name"] == "folder_read")["description"]

    # the same files in a project: read_file gives a document's text by lines, as any text
    first, error = tool("read_file", {"project": "proj", "path": "устав.pdf"}, ctx)
    assert not error and first.startswith(
        "устав.pdf (lines 1-8 of 8, a pdf document read as text: 3 pages)\n1| [page 1]"
    )
    assert "5| The fee is 500" in first and SECRET not in first
    table, _ = tool("read_file", {"project": "proj", "path": "продажи.docx", "start_line": 2, "line_count": 2}, ctx)
    assert table == ("продажи.docx (lines 2-3 of 4, a docx document read as text)\n2| Товар | Штук | Сумма\n"
                     "3| Чай | 12 | 3 600\n[1 more lines: read on with start_line=4]")  # fmt: skip
    binary, _ = tool("read_file", {"project": "proj", "path": "program.bin"}, ctx)
    assert binary == "program.bin is a binary file (10 bytes)"
    broken, error = tool("read_file", {"project": "proj", "path": "сломан.pdf"}, ctx)
    assert error and broken.startswith("сломан.pdf: ")


# --- 71.2: Excel ---


def workbook(rows: int = 0) -> bytes:
    """A real workbook of two sheets, as openpyxl writes it: text, whole and broken numbers, a date, a date with its
    hour, a share in per cent, an empty row; `rows` more rows on the first sheet."""
    book = openpyxl.Workbook()
    sales = book.active
    sales.title = "Продажи"
    sales.append(["Товар", "Штук", "Цена", "Дата", "Доля"])
    sales.append(["Чай", 12, 300.5, datetime.date(2026, 3, 15), 0.25])
    sales.append([])
    sales.append(["Кофе", 7, 700.0, datetime.datetime(2026, 3, 16, 14, 30), 0.75])
    sales["E2"].number_format = sales["E4"].number_format = "0%"
    for n in range(rows):
        sales.append([f"Товар {n}", n, n * 1.5, datetime.date(2026, 1, 1) + datetime.timedelta(days=n % 300), 0.5])
    totals = book.create_sheet("Итоги")
    totals.append(["Всего штук", 19])
    totals.append(["Ключ", SECRET])
    book.create_sheet("Пустой")
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def test_a_workbook_is_read_sheet_by_sheet(tmp_path):
    """Before 71.2 a table of Excel was refused: «не текст и не картинка»."""
    db, library = shelf(tmp_path)
    (found,) = attachments.blocks(tmp_path / "blobs", [{"name": "продажи.xlsx", "data": b64(workbook())}],
                                  read=library.read)  # fmt: skip
    assert found["source"] == "xlsx" and found["unit"] == "part" and found["pages"] == 2
    assert found["text"] == (
        "[part 1]\nSheet «Продажи»: rows 1-4 of 4\n"
        "1: Товар | Штук | Цена | Дата | Доля\n"
        "2: Чай | 12 | 300.5 | 2026-03-15 | 25%\n"  # a date as a date, a share as it is shown
        "4: Кофе | 7 | 700 | 2026-03-16 14:30 | 75%\n\n"  # a row keeps its own number
        "[part 2]\nSheet «Итоги»: rows 1-2 of 2\n1: Всего штук | 19\n2: Ключ | [REDACTED]"
    )
    assert attachments.prompt_text([found]).startswith('<attachment name="продажи.xlsx" parts="2">\n[part 1]\nSheet')
    assert attachments.look("продажи.xlsx", workbook()) == ""  # the window's row: it goes
    assert attachments.look("макрос.xlsm", workbook()) == ""
    broken = b"PK\x03\x04\x14\x00\x00\x00"
    assert attachments.look("продажи.xlsx", broken) == "unknown"
    with pytest.raises(attachments.AttachmentError, match="таблица Excel не читается"):
        attachments.blocks(tmp_path / "blobs", [{"name": "продажи.xlsx", "data": b64(broken)}])

    # a long sheet: in parts by its rows, each saying which rows it holds - found by words, read by number
    long = documents.read("склад.xlsx", workbook(rows=3000))
    assert long.unit == "part" and len(long.pages) > 10
    assert all(len(page.text) <= documents.SHEET_PART_CHARS + 200 for page in long.pages)
    assert (
        long.pages[0].text.startswith("Sheet «Продажи»: rows 1-") and " of 3004\n1: Товар | Штук" in long.pages[0].text
    )
    assert long.pages[-1].text.startswith("Sheet «Итоги»: rows 1-2 of 2")
    assert long.contents[0][1] == "Sheet «Продажи»: 3004 rows" and long.contents[-1] == (
        len(long.pages),
        "Sheet «Итоги»: 2 rows",
    )
    (block,) = attachments.blocks(tmp_path / "blobs", [{"name": "склад.xlsx", "data": b64(workbook(rows=3000))}],
                                  read=library.read)  # fmt: skip
    shown = attachments.prompt_text([block], room=20_000)
    assert 'parts="' in shown and 'shown="map"' in shown and "Sheet «Итоги»: 2 rows" in shown
    (number, place), *_ = db.call(lambda conn: documents.search(conn, block["blob"], "Товар 2999"))
    assert place.startswith("3004: Товар 2999 | 2999 | 4498.5")  # (71.8) the row whole, with its number
    (page,) = db.call(lambda conn: documents.pages(conn, block["blob"], number, number))
    assert "3004: Товар 2999 | 2999 | 4498.5 | 2026-" in page.text and "2999" in place

    # an agent reads a workbook that lies in a folder it is allowed (71.6)
    folder = tmp_path / "Таблицы"
    folder.mkdir()
    (folder / "продажи.xlsx").write_bytes(workbook())
    db.call(lambda c: at.set_setting(c, at.FOLDERS, at.check_folders([{"path": str(folder)}])))
    said = db.call(lambda c: at.folder_read(c, str(folder / "продажи.xlsx")))
    assert said.startswith("[продажи.xlsx: a xlsx document read as text, 2 parts]\n[part 1]\nSheet «Продажи»: rows 1-4")
    assert SECRET not in said and "2: Чай | 12 | 300.5 | 2026-03-15 | 25%" in said

    # more rows than a sheet is read to: it says where it stopped
    cut = documents.xlsx(workbook(rows=3000), sheet_chars=30_000)
    last = next(page for page in reversed(cut.pages) if page.text.startswith("Sheet «Продажи»"))
    assert "[the sheet goes on: rows after " in last.text and "are not read - it is too long]" in last.text
    assert cut.pages[-1].text.startswith("Sheet «Итоги»")  # the next sheet is read all the same


# --- 71.5: scans ---


def scan_pdf(pages: int = 2, text_first: str = "", ballast: int = 0) -> bytes:
    """A PDF of scanned pages, made without libraries: each page is one picture - its left half black, its right half
    white - and holds no text. `text_first`: the first page is a page of text instead. `ballast`: so many bytes more
    in it, of nothing - a heavy file."""
    picture = b"".join(b"\x00\x00\xff\xff" for _row in range(4))  # 4 x 4 dots of grey, a byte a dot
    objects: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>", b"",
                            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
                            b"<< /Type /XObject /Subtype /Image /Width 4 /Height 4 /ColorSpace /DeviceGray "
                            b"/BitsPerComponent 8 /Length 16 >>\nstream\n" + picture + b"\nendstream"]  # fmt: skip
    kids = []
    for number in range(1, pages + 1):
        drawn = (f"BT /F1 18 Tf 72 720 Td ({text_first}) Tj ET" if text_first and number == 1
                 else "q 612 0 0 792 0 0 cm /Im1 Do Q").encode()  # fmt: skip
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(drawn), drawn))
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R /Resources "
                       b"<< /Font << /F1 3 0 R >> /XObject << /Im1 4 0 R >> >> >>" % len(objects))  # fmt: skip
        kids.append(b"%d 0 R" % len(objects))
    objects[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(kids), len(kids))
    if ballast:
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (ballast, bytes(ballast)))
    out, offsets = b"%PDF-1.4\n", []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (n, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)


def dots(png: bytes) -> tuple[int, int, int, bytes]:
    """A PNG as the hub writes one: its width, its height, bytes a dot, and its rows one after another."""
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    width, height, depth, colour = struct.unpack(">IIBB", png[16:26])
    assert depth == 8 and colour in (0, 2)
    packed, at = b"", 8
    while at < len(png):
        (size,), kind = struct.unpack(">I", png[at : at + 4]), png[at + 4 : at + 8]
        packed += png[at + 8 : at + 8 + size] if kind == b"IDAT" else b""
        at += size + 12
    channels = 3 if colour == 2 else 1
    rows = zlib.decompress(packed)
    assert len(rows) == height * (1 + width * channels)
    return width, height, channels, rows


class Seeing(Small):
    """A scripted model that sees pictures, its window 8 000 tokens."""

    def __init__(self, name, script):
        super().__init__(name, script)
        self.models = [Model(f"{name}/m", name, "m", "Seeing", "local", {"context": 8192, "vision": True}, {})]


def tool_answers(hub, conv):  # noqa: F811
    kept = hub.get(f"/v1/conversations/{conv}").json()["messages"]
    return [block["output"] for message in kept if message["role"] == "tool" for block in message["content"]]


def test_a_scanned_page_is_drawn_for_a_model_that_sees():
    png = documents.picture(scan_pdf(), 2)
    width, height, channels, rows = dots(png)
    assert (width, height) == (1237, 1600) and attachments.picture_side(png) == documents.SCAN_SIDE
    assert len(png) < documents.PICTURE_BYTES

    def dot(x, y):
        at = y * (1 + width * channels) + 1 + x * channels
        return rows[at]

    assert dot(60, 800) < 40 and dot(width - 60, 800) > 215  # the page itself: black on the left, white on the right
    with pytest.raises(documents.DocumentError, match="нет страницы 3"):
        documents.picture(scan_pdf(), 3)
    with pytest.raises(documents.DocumentError):
        documents.picture(b"%PDF-1.7\n...", 1)


def test_a_scan_is_read_by_a_model_that_sees_and_once(hub):  # noqa: F811
    """Before 71.5 a scanned PDF was refused - «в файле нет текста»: its pages are pictures."""
    reader = use(hub, Seeing("reader", [
        [("doc_read", {"page": 1})],
        "Договор аренды.\nПлата 500 в месяц.",  # what it reads off the first page's picture
        [("doc_read", {"page": 1, "last": 2}), ("doc_search", {"query": "аренды"})],
        f"Подписи сторон. Ключ {SECRET}",  # ... off the second: the first is not asked for again
        "Плата — 500 в месяц (стр. 1).",
    ]))  # fmt: skip
    files = [{"name": "скан.pdf", "data": b64(scan_pdf())}]
    conv = ask(hub, reader, files, text="Какая плата?")
    assert len(reader.prompts) == 5
    first = reader.prompts[0][-1]["content"]
    assert first.startswith(
        'Какая плата?\n\n<attachment name="скан.pdf" pages="2" shown="scan">\nThis document is a scan'
    )
    assert "doc_read" in first
    asked = reader.prompts[1][-1]  # the question to the model that sees: the page's picture with it
    (shown,) = asked["images"]
    assert shown["media_type"] == "image/png" and dots(base64.b64decode(shown["data"]))[:2] == (1237, 1600)
    assert "page 1" in asked["content"] and "скан.pdf" in asked["content"]
    assert "page 2" in reader.prompts[3][-1]["content"]
    one, both, found = tool_answers(hub, conv)
    assert one == "[page 1]\nДоговор аренды.\nПлата 500 в месяц."
    assert both == f"{one}\n\n[page 2]\nПодписи сторон. Ключ [REDACTED]"
    assert found.startswith("скан.pdf: 2 pages. Found on 1:\n[page 1] ") and "[аренды]" in found
    blob = hub.get(f"/v1/conversations/{conv}").json()["messages"][0]["content"][1]["blob"]
    db = hub.app.state.db
    kept = db.call(lambda conn: documents.pages(conn, blob))
    assert [page.text for page in kept] == ["Договор аренды.\nПлата 500 в месяц.", "Подписи сторон. Ключ [REDACTED]"]

    # the same scan in another chat: read already - no model is asked again
    again = use(hub, Seeing("again", [[("doc_read", {"page": 2})], "Подписи есть."]))
    other = ask(hub, again, files)
    assert len(again.prompts) == 2 and tool_answers(hub, other) == ["[page 2]\nПодписи сторон. Ключ [REDACTED]"]

    # a model that sees nothing, and no eyes set for it: said in words when the file is sent
    blind = use(hub, Small("blind", ["Не вижу."]))
    fresh = [{"name": "новый.pdf", "data": b64(scan_pdf(3))}]
    chat_id = hub.post("/v1/conversations", json={}).json()["id"]
    refused = hub.post(f"/v1/conversations/{chat_id}/messages",
                       json={"content": "Что тут?", "model_id": "blind/m", "files": fresh})  # fmt: skip
    assert refused.status_code == 409 and "нужна модель, видящая картинки" in refused.json()["detail"]

    # ... with eyes set - a local model for the role «vision» - they read the page for it
    eyes = use(hub, Seeing("eyes", ["Счёт на оплату № 7."]))
    saved = hub.put("/v1/model_settings", json={"model_id": "", "settings": {"roles": {"vision": "eyes/m"}}})
    assert saved.status_code == 200, saved.text
    blind.script = [[("doc_read", {"file": "новый.pdf", "page": 3})], "Это счёт № 7."]
    led = ask(hub, blind, fresh, text="Что тут?")
    assert tool_answers(hub, led) == ["[page 3]\nСчёт на оплату № 7."]
    assert len(eyes.prompts) == 1 and eyes.prompts[0][-1]["images"]

    # a chat begun before the tools cannot read a scan: said in words
    old = hub.post("/v1/conversations", json={}).json()["id"]
    db.call(lambda conn: conn.execute("UPDATE conversations SET tools = '[]' WHERE id = ?", (old,)))
    unseen = [{"name": "ещё.pdf", "data": b64(scan_pdf(4))}]
    refused = hub.post(f"/v1/conversations/{old}/messages",
                       json={"content": "Что тут?", "model_id": "reader/m", "files": unseen})  # fmt: skip
    assert refused.status_code == 409 and "это скан" in refused.json()["detail"]

    # a document of text with a scanned page in it: the text goes as ever, the scanned page is read when asked for
    mixed = use(hub, Seeing("mixed", [[("doc_read", {"page": 1, "last": 2})], "Печать и подпись.", "Готово."]))
    both_kinds = ask(hub, mixed, [{"name": "смесь.pdf", "data": b64(scan_pdf(2, text_first="Typed page"))}])
    sent = mixed.prompts[0][-1]["content"]
    assert '<attachment name="смесь.pdf" pages="2">\n(Page 2 of this document is scanned, not read yet' in sent
    assert "[page 1]\nTyped page" in sent and "[page 2]" not in sent
    assert documents.ranges([4, 5, 6, 7, 8, 9, 10, 15, 2]) == "2, 4-10, 15"

    # (the live check of 71.8) asked for more scanned pages than a call reads: it says where to read on, once
    many = use(hub, Seeing("many", [[("doc_read", {"page": 1, "last": 5})], "Первая.", "Вторая.", "Третья.",
                                    "Прочитал три страницы."]))  # fmt: skip
    five = ask(hub, many, [{"name": "пять.pdf", "data": b64(scan_pdf(5))}])
    (read_three,) = tool_answers(hub, five)
    assert read_three == ("[page 1]\nПервая.\n\n[page 2]\nВторая.\n\n[page 3]\nТретья.\n\n[pages 4-5: scans not "
                          "read yet - one call reads 3 of them; call doc_read with page=4 to read on]")  # fmt: skip
    assert tool_answers(hub, both_kinds) == ["[page 1]\nTyped page\n\n[page 2]\nПечать и подпись."]


# --- 71.7: a large document goes to the hub by its path ---


def test_a_large_document_goes_to_the_hub_by_its_path(hub, tmp_path):  # noqa: F811
    """Before 71.7 a file went to the hub inside the message, and no heavier than 20 MB: a scan of a hundred pages
    did not go at all."""
    reader = use(hub, Seeing("reader", ["Вижу документ."]))
    big = tmp_path / "большой.pdf"
    big.write_bytes(scan_pdf(2, text_first="Typed page", ballast=21 * 1024 * 1024))
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    url = f"/v1/conversations/{conv}/messages"

    def sent(files, **headers):
        return hub.post(url, json={"content": "Что тут?", "model_id": "reader/m", "files": files}, headers=headers)

    went = sent([{"name": "большой.pdf", "path": str(big)}])
    assert went.status_code == 202, went.text
    block = went.json()["user_message"]["content"][1]
    assert block["size"] == big.stat().st_size > 20 * 1024 * 1024 and block["pages"] == 2
    assert (hub.app.state.chat.blobs / block["blob"]).stat().st_size == block["size"]  # kept, as any file sent
    wait(lambda: not reader.script and conv not in hub.get("/v1/conversations").json()["busy"])
    assert "[page 1]\nTyped page" in reader.prompts[0][-1]["content"]

    def refused(files, **headers):
        answer = sent(files, **headers)
        assert answer.status_code in (403, 409, 422), answer.text
        return answer.status_code, str(answer.json()["detail"])

    # inside the message it is refused as before - and so is a file that is no document, however it comes
    assert "больше 20 МБ" in refused([{"name": "большой.pdf", "data": b64(big.read_bytes())}])[1]
    logs = tmp_path / "логи.txt"
    logs.write_bytes(b"line of a log\n" * (2 * 1024 * 1024))
    assert "больше 20 МБ" in refused([{"name": "логи.txt", "path": str(logs)}])[1]
    assert "не прочитался" in refused([{"name": "нет.pdf", "path": str(tmp_path / "нет.pdf")}])[1]
    assert refused([{"name": "пусто.pdf"}])[0] == 422  # neither its bytes nor its path
    # a long one says how far its reading is - to the window, as the message goes
    book = tmp_path / "книга.pdf"
    book.write_bytes(long_pdf(60))
    use(hub, Small("second", ["Прочитал."]))
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        went = hub.post(url, json={"content": "А тут?", "model_id": "second/m",
                                   "files": [{"name": "книга.pdf", "path": str(book)}]})  # fmt: skip
        assert went.status_code == 202, went.text
        events = []
        while not events or events[-1]["type"] not in ("chat.done", "chat.error"):
            events.append(ws.receive_json())
    told = [event["payload"] for event in events if event["type"] == "document.progress"]
    assert told[0] == {"conversation_id": conv, "name": "книга.pdf", "page": 1, "pages": 60}
    assert told[-1]["page"] == 60 and len(told) < 10  # the last page always, and not a word a page
    # a path is the window's alone to name: another program's is not read
    cline = hub.app.state.db.call(lambda conn: create_client(conn, "cline"))
    mine = hub.post("/v1/conversations", json={}, headers={"Authorization": f"Bearer {cline}"}).json()["id"]
    answer = hub.post(f"/v1/conversations/{mine}/messages", headers={"Authorization": f"Bearer {cline}"},
                      json={"content": "Что тут?", "model_id": "reader/m",
                            "files": [{"name": "большой.pdf", "path": str(big)}]})  # fmt: skip
    assert answer.status_code == 403 and "path" in str(answer.json()["detail"])


def test_a_long_read_says_how_far_it_is_and_has_an_end(tmp_path):
    db, library = shelf(tmp_path)
    said = []
    files = [{"name": "report.pdf", "data": b64(long_pdf(40))}]
    telling = functools.partial(library.read, progress=lambda page, pages: said.append((page, pages)))
    attachments.blocks(tmp_path / "blobs", files, read=telling)
    assert said[0] == (1, 40) and said[-1] == (40, 40) and len(said) == 40
    said.clear()
    attachments.blocks(tmp_path / "blobs", files, read=telling)
    assert said == []  # read before: nothing to wait for

    # told no more often than the window can show, the last page always; and not for ever
    clock = iter([0.0, 0.0, 0.1, 0.2, 0.5, 0.6, 700.0])
    told = []
    pace = documents.paced(lambda page, pages: told.append(page), limit_s=600, every_s=0.3, clock=lambda: next(clock))
    for page in range(1, 6):
        pace(page, 5)
    assert told == [1, 4, 5]
    with pytest.raises(documents.DocumentError, match="читается дольше 10 мин"):
        pace(6, 9)

    def late(page, pages):
        raise documents.DocumentError("слишком долго")

    with pytest.raises(attachments.AttachmentError, match="слишком долго"):
        attachments.blocks(tmp_path / "blobs", [{"name": "other.pdf", "data": b64(long_pdf(41))}],
                           read=functools.partial(library.read, progress=late))  # fmt: skip
    assert db.call(lambda conn: conn.execute("SELECT count(*) FROM documents").fetchone()[0]) == 1  # not kept half


def test_the_composer_sends_a_document_by_its_path(qapp, tmp_path):  # noqa: F811
    """Before 71.7 the window refused a file over 20 MB in its row - «больше 20 МБ — не отправится» - a document too."""
    from app.ui.main import QuickApp
    from common.paths import data_paths
    from tests.test_ui import FakeClient, opened, wait_until

    scan = tmp_path / "скан.pdf"
    scan.write_bytes(scan_pdf(2, text_first="Typed page", ballast=21 * 1024 * 1024))
    book = tmp_path / "книга.pdf"
    book.write_bytes(scan_pdf(3, text_first="Another", ballast=21 * 1024 * 1024))
    logs = tmp_path / "логи.txt"
    logs.write_bytes(b"line of a log\n" * (2 * 1024 * 1024))
    notes = tmp_path / "notes.md"
    notes.write_bytes(b"# Notes")
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        opened(app)
        app.pane.attachFiles([str(scan), str(book), str(logs), str(notes)])
        wait_until(lambda: all(a["phase"] != "reading" for a in app.pane.attachments), timeout=60)
        rows_ = {a["name"]: a for a in app.pane.attachments}
        assert rows_["скан.pdf"]["phase"] == rows_["книга.pdf"]["phase"] == rows_["notes.md"]["phase"] == "ready"
        assert rows_["логи.txt"]["phase"] == "big" and "20" in rows_["логи.txt"]["note"]  # no document: as before
        assert app.pane.attachWarning == ""  # two documents of 21 MB each: they are not carried in the message
        assert app.pane.documentLimitMb == 200
        app.pane.send("Что тут?")
        wait_until(lambda: not app.bg.busy and client.sent)
        assert client.files_sent[:2] == [
            {"name": "скан.pdf", "path": str(scan)},
            {"name": "книга.pdf", "path": str(book)},
        ]
        assert (
            client.files_sent[2]["name"] == "notes.md" and base64.b64decode(client.files_sent[2]["data"]) == b"# Notes"
        )
        assert len(client.files_sent) == 3
        # the hub's word of a long document it reads as the message goes: shown as it comes
        word = {"conversation_id": "c1", "name": "книга.pdf", "page": 120, "pages": 300}
        app.on_event({"type": "document.progress", "payload": word})
        assert app.flashText == "Читаю «книга.pdf»: страница 120 из 300"
        for _ in range(10):
            qapp.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()
