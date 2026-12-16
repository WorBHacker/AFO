"""Documents read part by part (stage 71.1): what a file says and where in it.

- a PDF: page by page (the pypdf package) - a page is a part; one under a password is refused in words, one locked
  against changes alone opens;
- a presentation (.pptx): slide by slide, in the order of the show (the list in ppt/presentation.xml - the slides'
  files are numbered as they were made): the title first, a table row by row, the speaker's notes last - a slide is
  a part;
- a Word document (.docx): its paragraphs, a table row by row - one part: the file does not hold its pages, Word
  counts them as it shows the document (the marks Word leaves of its last showing are not read: a file from another
  program has none).

No library but pypdf: the Office files are zips of XML. `Document.text` is what a model reads: each part under its
mark - «[page 3]», «[slide 2]» - so that it can say where a fact stands. A part without text has no mark, and the
others keep their own numbers.
"""

from __future__ import annotations

import io
import logging
import posixpath
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from xml.etree import ElementTree

from common.i18n import tr

WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
DRAWING = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
SHOW = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
LINK = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
RELATION = "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"
FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"  # the same text for older programs
TITLES = ("title", "ctrTitle")
PART_BYTES = 64 * 1024 * 1024  # of one XML part unpacked: a zip that swells past it is not read

# pypdf warns of every line of a font's table it cannot read - three lines a page of a PDF made by PyMuPDF, hundreds
# in the hub's log for one document; the text is read all the same
logging.getLogger("pypdf").setLevel(logging.ERROR)


class DocumentError(ValueError):
    """What is wrong with a document, in the user's words."""


@dataclass(frozen=True)
class Page:
    number: int  # from 1, as a person counts
    text: str


@dataclass(frozen=True)
class Document:
    kind: str  # "pdf", "docx", "pptx"
    unit: str  # what a part is - "page", "slide"; "" - the text is one part
    pages: tuple[Page, ...]

    def text(self) -> str:
        """As a model reads it: each part that has text under its mark."""
        if not self.unit:
            return "\n\n".join(page.text for page in self.pages if page.text)
        return "\n\n".join(f"[{self.unit} {page.number}]\n{page.text}" for page in self.pages if page.text)


def kind_of(name: str, data: bytes) -> str:
    """Which document a file is - "pdf", "docx", "pptx"; "" - not one this module reads."""
    if data.startswith(b"%PDF"):
        return "pdf"
    if data.startswith(b"PK"):
        lower = name.lower()
        return "docx" if lower.endswith(".docx") else "pptx" if lower.endswith(".pptx") else ""
    return ""


def read(name: str, data: bytes) -> Document | None:
    """The document in `data`; None - not a document (a text file, a picture, a table). Raises DocumentError."""
    kind = kind_of(name, data)
    return {"pdf": pdf, "docx": docx, "pptx": pptx}[kind](data) if kind else None


def pdf(data: bytes) -> Document:
    try:
        import pypdf
    except ImportError:
        raise DocumentError(tr("PDF пока не читается: нужен пакет pypdf. Сохраните документ как текст или .docx")) \
            from None  # fmt: skip
    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
        locked = reader.is_encrypted and not reader.decrypt("")  # no password opens what is locked against changes
        pages = () if locked else tuple(Page(number, (page.extract_text() or "").strip())
                                        for number, page in enumerate(reader.pages, 1))  # fmt: skip
    except Exception as exc:  # a broken file
        raise DocumentError(tr("PDF не читается ({error})", error=exc)) from None
    if locked:
        raise DocumentError(tr("PDF защищён паролем: снимите пароль и отправьте файл снова"))
    return Document("pdf", "page", pages)


def docx(data: bytes) -> Document:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            root = _xml(archive, "word/document.xml")
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as exc:
        raise DocumentError(tr("документ Word не читается ({error})", error=exc)) from None
    return Document("docx", "", (Page(1, "\n".join(_written(root)).strip()),))


def pptx(data: bytes) -> Document:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            pages = []
            for number, path in enumerate(_shown(archive), 1):
                lines = _slide_lines(_xml(archive, path))
                notes = _notes(archive, path)
                if notes:
                    lines.append(f"(notes: {notes})")
                pages.append(Page(number, "\n".join(lines).strip()))
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as exc:
        raise DocumentError(tr("презентация не читается ({error})", error=exc)) from None
    return Document("pptx", "slide", tuple(pages))


def _xml(archive: zipfile.ZipFile, path: str) -> ElementTree.Element:
    """One part of an Office file, parsed. KeyError: no such part, or one that swells past PART_BYTES."""
    if archive.getinfo(path).file_size > PART_BYTES:
        raise KeyError(f"{path} is too large")
    return ElementTree.fromstring(archive.read(path))


def _relations(archive: zipfile.ZipFile, path: str) -> dict[str, tuple[str, str]]:
    """What the part at `path` points to: {id: (kind, the other part's path in the archive)}."""
    folder, name = posixpath.split(path)
    listed = posixpath.join(folder, "_rels", name + ".rels")
    if listed not in archive.namelist():
        return {}
    found = {}
    for relation in _xml(archive, listed).iter(RELATION):
        target = relation.get("Target", "")
        if relation.get("TargetMode") == "External" or not target:
            continue
        inside = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(folder, target))
        found[relation.get("Id", "")] = (relation.get("Type", ""), inside)
    return found


# --- a Word document ---


def _written(node: ElementTree.Element) -> list[str]:
    """The lines under `node` as they come: a paragraph is a line, a table's row is a line of its cells."""
    lines = []
    for child in node:
        if child.tag == f"{WORD}p":
            lines.append(_paragraph(child))
        elif child.tag == f"{WORD}tbl":
            for row in (r for r in child if r.tag == f"{WORD}tr"):
                cells = [" ".join(line for line in _written(cell) if line.strip())
                         for cell in row if cell.tag == f"{WORD}tc"]  # fmt: skip
                if any(cells):
                    lines.append(" | ".join(cells))
        else:
            lines.extend(_written(child))
    return lines


def _paragraph(node: ElementTree.Element) -> str:
    return "".join(_runs(node))


def _runs(node: ElementTree.Element) -> Iterator[str]:
    for child in node:
        if child.tag == FALLBACK:
            continue
        if child.tag == f"{WORD}t":
            yield child.text or ""
        elif child.tag == f"{WORD}tab":
            yield "\t"
        elif child.tag in (f"{WORD}br", f"{WORD}cr"):
            yield "\n"
        else:
            yield from _runs(child)


# --- a presentation ---


def _shown(archive: zipfile.ZipFile) -> list[str]:
    """The slides' parts in the order of the show."""
    links = _relations(archive, "ppt/presentation.xml")
    listed = _xml(archive, "ppt/presentation.xml").iter(f"{SHOW}sldId")
    return [links[slide.get(f"{LINK}id", "")][1] for slide in listed]


def _slide_lines(root: ElementTree.Element) -> list[str]:
    """A slide's lines: its title, then the rest as it is written - a shape's paragraphs, a table's rows."""
    title: list[str] = []
    rest: list[str] = []

    def walk(node: ElementTree.Element) -> None:
        for child in node:
            if child.tag == f"{SHOW}sp":
                (title if _place(child) in TITLES else rest).extend(_drawn(child))
            elif child.tag == f"{DRAWING}tbl":
                for row in (r for r in child if r.tag == f"{DRAWING}tr"):
                    cells = [" ".join(_drawn(cell)) for cell in row if cell.tag == f"{DRAWING}tc"]
                    if any(cells):
                        rest.append(" | ".join(cells))
            else:
                walk(child)

    walk(root)
    return [*title, *rest]


def _place(shape: ElementTree.Element) -> str:
    """Which placeholder a shape fills: "title", "body", "sldNum"...; "" - none."""
    found = shape.find(f"{SHOW}nvSpPr/{SHOW}nvPr/{SHOW}ph")
    return found.get("type", "") if found is not None else ""


def _drawn(node: ElementTree.Element) -> list[str]:
    """The paragraphs under `node` that say something; a field - the slide's number, the date - is not text."""
    lines = []
    for paragraph in node.iter(f"{DRAWING}p"):
        parts = []
        for child in paragraph:
            if child.tag == f"{DRAWING}r":
                parts.extend(piece.text or "" for piece in child.iter(f"{DRAWING}t"))
            elif child.tag == f"{DRAWING}br":
                parts.append("\n")
        line = "".join(parts).strip()
        if line:
            lines.append(line)
    return lines


def _notes(archive: zipfile.ZipFile, slide: str) -> str:
    """What the speaker wrote under the slide; "" - nothing."""
    for kind, path in _relations(archive, slide).values():
        if kind.endswith("/notesSlide"):
            try:
                root = _xml(archive, path)
            except KeyError:
                return ""
            said = (shape for shape in root.iter(f"{SHOW}sp") if _place(shape) == "body")
            return " ".join(line for shape in said for line in _drawn(shape))
    return ""
