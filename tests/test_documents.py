"""Documents read part by part (stage 71.1): a PDF's pages and a presentation's slides stand under their marks in
what the model reads, a Word document's table comes row by row, and a PDF under a password is refused in words."""

import io
import zipfile

import pypdf
import pytest

from hub import attachments, documents
from tests.test_attachments import b64, pdf
from tests.test_autonomous import Scripted, use
from tests.test_changes import wait
from tests.test_tools import hub  # noqa: F401 - the hub fixture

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
