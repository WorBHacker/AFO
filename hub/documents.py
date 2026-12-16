"""Documents read part by part (stage 71.1): what a file says and where in it.

- a PDF: page by page (the pypdf package) - a page is a part; one under a password is refused in words, one locked
  against changes alone opens;
- a presentation (.pptx): slide by slide, in the order of the show (the list in ppt/presentation.xml - the slides'
  files are numbered as they were made): the title first, a table row by row, the speaker's notes last - a slide is
  a part;
- a Word document (.docx): its paragraphs, a table row by row. The file holds no pages - Word counts them as it
  shows the document - but Word leaves a mark where each page began when it last showed it: a file with the marks is
  read by them, page by page; a long one without them (another program's) in parts of about a page («[part 4]»); a
  short one is one part;
- a workbook of Excel (.xlsx, .xlsm - the openpyxl package, 71.2): sheet by sheet, each row under its own number,
  its cells as the person sees them - a date as a date, a share in per cent, a formula's result; a long sheet comes
  in parts by its rows, each saying which sheet and which rows it holds.

Word and PowerPoint need no library: the files are zips of XML. `Document.text` is what a model reads: each part
under its mark - «[page 3]», «[slide 2]» - so that it can say where a fact stands. A part without text has no mark,
and the others keep their own numbers.

(71.3) The documents read are kept in the hub's database page by page (`Library`, migration 092): a file is read
once, by its content, whichever chats it is sent to; its pages are found by words (`search`) and given by number
(`pages`) - a long document goes to the model as its map (`chart`), not whole. The text is kept as a model reads
it, through the secret filter, and lives while the file does (`forget_missing`).

(71.4) The model's tools for it: `doc_search` - the pages that hold given words, `doc_read` - pages by number
(`TOOLS`, `answer`). A model takes whole a document of up to a quarter of its window (`whole_chars`); one page
call gives as much (`read_chars`).

(71.6) A document that lies in a folder - an agent's allowed one, a project's - is read from its file (`from_file`).

(71.5) A scan - a PDF whose pages are pictures - is read by a model that sees: a page is drawn (`picture`, the
pypdfium2 package), the model writes out what stands on it, and that text is kept in the page's place (`keep_seen`)
- once: the page is found by the search and read without a model from then on. Who reads, and when - hub/chat.py.

(71.7) A long PDF says how far its reading is, page by page (`pdf` with `progress`), and is not read for ever
(`paced`).
"""

from __future__ import annotations

import dataclasses
import datetime
import hashlib
import io
import json
import logging
import posixpath
import re
import sqlite3
import struct
import threading
import time
import zipfile
import zlib
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from common.i18n import tr

from .db import Database
from .memory import match_query
from .secret_filter import clean

WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
DRAWING = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
SHOW = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
LINK = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
RELATION = "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"
FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"  # the same text for older programs
TITLES = ("title", "ctrTitle")
OFFICE = {".docx": "docx", ".pptx": "pptx", ".xlsx": "xlsx", ".xlsm": "xlsx"}  # an Office file by its name's end
PART_BYTES = 64 * 1024 * 1024  # of one XML part unpacked: a zip that swells past it is not read
BREAK = "\f"  # where Word began a page when it last showed the document
PART_CHARS = 3000  # of a part of a long Word document that has no such marks: about a page
SHEET_PART_CHARS = 3000  # of a part of a sheet of Excel: about fifty rows - a part one call gives whole (71.8)
SHEET_CHARS = 2_000_000  # of one sheet's rows: past it the sheet is not read on
CELL_CHARS = 2000  # of one cell
MAP_CHARS = 3000  # of a long document's map (`chart`)
CONTENTS = 200  # entries of a document's own contents that are kept
TITLE_CHARS = 80  # of one of them
FOUND = 8  # pages a search gives
SPARE_S = 3600.0  # a document read this lately is not forgotten for its missing file: the file may be on its way
WHOLE_SHARE = 0.25  # of a model's window: a document up to this goes to it whole, a longer one as its map
CHARS_PER_TOKEN = 3.0  # as hub/fit.py counts
READ_CHARS = 12_000  # of the pages one doc_read call gives a model whose window is not known ...
# ... an eighth of the window of one whose window is known (71.8: a quarter of 8192 was a part of 6 000 characters,
# and the request no longer fitted - the hub cut its middle out, the row asked about with it, and the model had no
# room left to think), at least a part or a page and at most so much
READ_SHARE, READ_LEAST, READ_MOST = 0.125, 3_500, 40_000
FILE_BYTES = 20 * 1024 * 1024  # of a document read from a folder: as much as of one sent with a message
READ_S = 600.0  # a document is read no longer than this
SAID_EVERY_S = 0.3  # ... and says how far it is no more often than this
TOLD_EVERY_S = 1.0  # ... to the window: a line the person reads
LONG_PAGES = 50  # a PDF of fewer pages is read before anyone would look
Progress = Callable[[int, int], None]  # (the page being read, the pages there are)
# a PDF's spaces that are not plain ones - a no-break space between every two words, as PyMuPDF and many programs write
# them (the live check of 71.8) - as plain ones
SPACES = str.maketrans({"\xa0": " ", "\u2007": " ", "\u202f": " "})
ANY_LENGTH = 10**12  # the characters of a document a model takes whole when its window is not known: any
SCAN_SIDE = 1600  # dots of the longer side of a scanned page's picture
PICTURE_BYTES = 3_000_000  # of that picture: less than a cloud service takes of one (hub/attachments.py)
SEEN_PER_CALL = 3  # scanned pages one doc_read call has read: each is a question to a model that sees
SEE_TIMEOUT_S = 240.0  # for one page
EMPTY_PAGE = "(nothing readable on this page)"
SEE_SYSTEM = ("You read scanned pages for a person who cannot see them. You write out what stands on the page - and "
              "nothing of your own.")  # fmt: skip
SEE_PROMPT = ("This is page {number} of the document «{name}». Write out all the text on it, as it stands and in its "
              "own language: headings, paragraphs in their reading order, a table row by row with « | » between its "
              "cells, numbers and dates as they are written. Do not translate, shorten or comment. A picture, a stamp "
              "or a chart - one line in square brackets that says what it shows. If nothing can be read on the page, "
              "answer with these words alone: " + EMPTY_PAGE)  # fmt: skip
NOT_SEEN = "(a scan not read yet: ask for this page again)"
_PDFIUM = threading.Lock()  # PDFium is not made for threads: one page is drawn at a time

FILE = {"type": "string", "description": "The document's name, as its attachment says it. May be left out when the "
                                         "chat has one document."}  # fmt: skip
DOC_SEARCH: dict[str, Any] = {
    "name": "doc_search",
    "description": "Find where a document sent to this chat speaks of something: its pages (slides, parts) that hold "
    "the given words, each with the place the words stand in. For a document given to you as its map - too long to "
    "be sent whole. Then read the page with doc_read.",
    "parameters": {
        "type": "object",
        "properties": {
            "file": FILE,
            "query": {
                "type": "string",
                "description": "A few words that would stand on the page, in the document's own language.",
            },
        },
        "required": ["query"],
    },
}
DOC_READ: dict[str, Any] = {
    "name": "doc_read",
    "description": "Read pages (slides, parts) of a document sent to this chat, by their numbers: one page, or a few "
    "in a row. When you answer from a page, name it.",
    "parameters": {
        "type": "object",
        "properties": {
            "file": FILE,
            "page": {"type": "integer", "description": "The page to read, counted from 1."},
            "last": {"type": "integer", "description": "The last page of a row to read; left out - the one page."},
        },
        "required": ["page"],
    },
}
TOOLS = [DOC_SEARCH, DOC_READ]
TOOL_NAMES = frozenset(tool["name"] for tool in TOOLS)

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
    kind: str  # "pdf", "docx", "pptx", "xlsx"
    unit: str  # what a part is - "page", "slide", "part"; "" - the text is one part
    pages: tuple[Page, ...]
    contents: tuple[tuple[int, str], ...] = ()  # what stands where, as the file says it: (page, title)

    def text(self) -> str:
        """As a model reads it: each part that has text under its mark."""
        if not self.unit:
            return "\n\n".join(page.text for page in self.pages if page.text)
        return "\n\n".join(f"[{self.unit} {page.number}]\n{page.text}" for page in self.pages if page.text)


def kind_of(name: str, data: bytes) -> str:
    """Which document a file is - "pdf", "docx", "pptx", "xlsx"; "" - not one this module reads."""
    if data.startswith(b"%PDF"):
        return "pdf"
    if data.startswith(b"PK"):
        lower = name.lower()
        return next((kind for ending, kind in OFFICE.items() if lower.endswith(ending)), "")
    return ""


def read(name: str, data: bytes, progress: Progress | None = None) -> Document | None:
    """The document in `data`; None - not a document (a text file, a picture, a table). Raises DocumentError.
    `progress` (71.7): told of every page of a PDF as it is read - and may end the reading by raising."""
    kind = kind_of(name, data)
    if kind == "pdf" and progress is not None:
        return pdf(data, progress)
    return {"pdf": pdf, "docx": docx, "pptx": pptx, "xlsx": xlsx}[kind](data) if kind else None


def paced(say: Progress, limit_s: float = READ_S, every_s: float = SAID_EVERY_S,
          clock: Callable[[], float] = time.monotonic) -> Progress:  # fmt: skip
    """A reading's progress that tells `say` no more often than every `every_s` seconds - the last page always -
    and ends the reading (DocumentError) once it has taken `limit_s`: a file made to be read for ever is not."""
    began = clock()
    said: list[float] = []

    def progress(page: int, pages: int) -> None:
        now = clock()
        if now - began > limit_s:
            raise DocumentError(tr("документ читается дольше {minutes} мин — отправьте его по частям",
                                   minutes=round(limit_s / 60)))  # fmt: skip
        if not said or now - said[-1] >= every_s or page == pages:
            said.append(now)
            say(page, pages)

    return progress


def from_file(path: Path) -> Document | None:
    """The document in the file at `path`; None - not a document. Raises DocumentError: a broken one, or one of
    more than FILE_BYTES; OSError - the file cannot be read."""
    with path.open("rb") as file:
        head = file.read(8)
        if not kind_of(path.name, head):
            return None
        data = head + file.read(FILE_BYTES + 1 - len(head))
    if len(data) > FILE_BYTES:
        raise DocumentError(tr("документ больше {size} МБ", size=FILE_BYTES // (1024 * 1024)))
    return read(path.name, data)


def pdf(data: bytes, progress: Progress | None = None) -> Document:
    try:
        import pypdf
    except ImportError:
        raise DocumentError(tr("PDF пока не читается: нужен пакет pypdf. Сохраните документ как текст или .docx")) \
            from None  # fmt: skip
    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
        locked = reader.is_encrypted and not reader.decrypt("")  # no password opens what is locked against changes
        found: list[Page] = []
        count = 0 if locked else len(reader.pages)
        for number in range(1, count + 1):
            if progress is not None:
                progress(number, count)
            said = (reader.pages[number - 1].extract_text() or "").translate(SPACES)
            found.append(Page(number, said.strip()))
        pages = tuple(found)
        contents = () if locked else _bookmarks(reader)
    except DocumentError:  # its reading ended by `progress`
        raise
    except Exception as exc:  # a broken file
        raise DocumentError(tr("PDF не читается ({error})", error=exc)) from None
    if locked:
        raise DocumentError(tr("PDF защищён паролем: снимите пароль и отправьте файл снова"))
    return Document("pdf", "page", pages, contents)


def _bookmarks(reader: Any) -> tuple[tuple[int, str], ...]:
    """A PDF's own contents - (page, title), in their order; a broken list is no list."""
    found: list[tuple[int, str]] = []

    def walk(items: Any) -> None:
        for item in items:
            if isinstance(item, list):
                walk(item)
            elif len(found) < CONTENTS:
                number = reader.get_destination_page_number(item)
                title = " ".join(str(item.title or "").split())
                if number is not None and number >= 0 and title:
                    found.append((number + 1, title[:TITLE_CHARS]))

    try:
        walk(reader.outline)
    except Exception:
        return ()
    return tuple(found)


def docx(data: bytes) -> Document:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            root = _xml(archive, "word/document.xml")
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as exc:
        raise DocumentError(tr("документ Word не читается ({error})", error=exc)) from None
    text = "\n".join(_written(root))
    if BREAK in text:  # Word's marks of where its pages began
        return Document("docx", "page", tuple(Page(n, part.strip()) for n, part in enumerate(text.split(BREAK), 1)))
    text = text.strip()
    if len(text) <= PART_CHARS:
        return Document("docx", "", (Page(1, text),))
    return Document("docx", "part", tuple(Page(n, part) for n, part in enumerate(_parts(text), 1)))


def _parts(text: str, most: int = PART_CHARS) -> list[str]:
    """`text` in parts of at most `most` characters, cut at the ends of lines; a line longer than a part is cut
    where it must be."""
    parts: list[str] = []
    lines: list[str] = []
    size = 0
    for line in text.split("\n"):
        while len(line) > most:
            if lines:
                parts.append("\n".join(lines))
                lines, size = [], 0
            parts.append(line[:most])
            line = line[most:]
        if lines and size + 1 + len(line) > most:
            parts.append("\n".join(lines))
            lines, size = [], 0
        size += len(line) + (1 if lines else 0)
        lines.append(line)
    if lines:
        parts.append("\n".join(lines))
    return parts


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
    titles = tuple((page.number, page.text.split("\n", 1)[0][:TITLE_CHARS]) for page in pages if page.text)
    return Document("pptx", "slide", tuple(pages), titles[:CONTENTS])


def xlsx(data: bytes, sheet_chars: int = SHEET_CHARS) -> Document:
    """A workbook of Excel: its sheets one after another, each in parts by its rows (a short one is one part). A row
    stands under its own number - «7: Чай | 12 | 300.5» - without its empty cells at the end; an empty row is left
    out. A formula gives the value Excel kept for it. A sheet is read up to `sheet_chars` characters of rows."""
    try:
        import openpyxl
    except ImportError:
        raise DocumentError(tr("таблица Excel пока не читается: нужен пакет openpyxl. Сохраните её как CSV")) from None
    pages: list[Page] = []
    contents: list[tuple[int, str]] = []
    try:
        book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        try:
            for sheet in book.worksheets:
                rows, cut = _sheet_rows(sheet, sheet_chars)
                if not rows:
                    continue
                title = f"Sheet «{sheet.title}»" + ("" if sheet.sheet_state == "visible" else " (hidden)")
                contents.append((len(pages) + 1, f"{title}: {rows[-1][0]} rows"[:TITLE_CHARS]))
                note = f"[the sheet goes on: rows after {rows[-1][0]} are not read - it is too long]" if cut else ""
                pages += [Page(len(pages) + n, part) for n, part in enumerate(_sheet_parts(title, rows, note), 1)]
        finally:
            book.close()
    except Exception as exc:  # not a workbook, or a broken one
        raise DocumentError(tr("таблица Excel не читается ({error})", error=exc)) from None
    return Document("xlsx", "part", tuple(pages), tuple(contents[:CONTENTS]))


def _sheet_rows(sheet: Any, most: int) -> tuple[list[tuple[int, str]], bool]:
    """A sheet's rows that hold something - (the row's number, its cells in a line) - and whether the sheet was
    left before its end: its rows came to more than `most` characters."""
    rows: list[tuple[int, str]] = []
    size = 0
    for row in sheet.iter_rows():
        number = next((cell.row for cell in row if cell.value is not None), None)
        if number is None:
            continue
        cells = [_cell(cell) for cell in row]
        while cells and not cells[-1]:
            cells.pop()
        if not cells:
            continue
        if size > most:
            return rows, True
        line = f"{number}: " + " | ".join(cells)
        rows.append((number, line))
        size += len(line) + 1
    return rows, False


def _cell(cell: Any) -> str:
    """A cell as the person sees it, on one line."""
    value = cell.value
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, datetime.datetime):
        if (value.hour, value.minute, value.second) == (0, 0, 0):
            return value.strftime("%Y-%m-%d")
        return value.strftime("%Y-%m-%d %H:%M:%S" if value.second else "%Y-%m-%d %H:%M")
    if isinstance(value, datetime.date):
        return value.isoformat()
    if isinstance(value, datetime.time):
        return value.strftime("%H:%M:%S" if value.second else "%H:%M")
    if isinstance(value, int | float):
        if str(getattr(cell, "number_format", "") or "").endswith("%"):
            return f"{value * 100:.10g}%"
        return f"{value:.12g}" if isinstance(value, float) else str(value)
    said = " ".join(str(value).split())
    return said if len(said) <= CELL_CHARS else said[:CELL_CHARS] + "…"


def _sheet_parts(title: str, rows: list[tuple[int, str]], note: str) -> list[str]:
    """A sheet's rows in parts of about SHEET_PART_CHARS characters, each under a line that says which rows of the
    sheet it holds; `note` ends the last."""
    last = rows[-1][0]
    parts: list[str] = []
    held: list[tuple[int, str]] = []
    size = 0

    def close() -> None:
        head = f"{title}: rows {held[0][0]}-{held[-1][0]} of {last}"
        parts.append("\n".join([head, *(line for _number, line in held)]))

    for number, line in rows:
        if held and size + len(line) + 1 > SHEET_PART_CHARS:
            close()
            held, size = [], 0
        held.append((number, line))
        size += len(line) + 1
    close()
    if note:
        parts[-1] += "\n" + note
    return parts


def chart(document: Document, most: int = MAP_CHARS) -> str:
    """A long document's map, for a model that cannot take it whole: what stands where, as the file itself says it
    (a PDF's contents, a show's slide titles) - in half of `most` characters - then how the document begins."""
    lines: list[str] = []
    room = most // 2
    for number, title in document.contents:
        line = f"[{document.unit} {number}] {title}"
        if len(line) + 1 > room:
            lines.append("…")
            break
        lines.append(line)
        room -= len(line) + 1
    listed = "Contents:\n" + "\n".join(lines) + "\n\n" if lines else ""
    return f"{listed}It begins:\n{document.text()[: most - len(listed)].rstrip()}"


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
        elif child.tag == f"{WORD}lastRenderedPageBreak":
            yield BREAK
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


# --- the documents read so far (71.3) ---


class Library:
    """The documents the hub has read, in its database: a file is read once, by its content, whichever chats it is
    sent to."""

    def __init__(self, db: Database):
        self._db = db

    def read(self, name: str, data: bytes, progress: Progress | None = None) -> Document | None:
        """As `read` - but a document read before comes from the database, and one read now is kept there, its text
        through the secret filter: as a model reads it. Blocking - for a worker thread."""
        if not kind_of(name, data):
            return None
        blob = hashlib.sha256(data).hexdigest()
        kept = self._db.call(lambda conn: _kept(conn, blob))
        if kept is not None:
            return kept
        found = read(name, data, progress)
        assert found is not None  # it is a document: `kind_of` said so
        cleaned = tuple(Page(page.number, clean(page.text)) for page in found.pages)
        found = dataclasses.replace(
            found, pages=cleaned, contents=tuple((number, clean(title)) for number, title in found.contents)
        )
        with self._db.transaction() as conn:
            _keep(conn, blob, found)
        return found


def _kept(conn: sqlite3.Connection, blob: str) -> Document | None:
    row = conn.execute("SELECT kind, unit, contents FROM documents WHERE blob = ?", (blob,)).fetchone()
    if row is None:
        return None
    contents = tuple((int(number), str(title)) for number, title in json.loads(row["contents"]))
    return Document(row["kind"], row["unit"], tuple(pages(conn, blob)), contents)


def _keep(conn: sqlite3.Connection, blob: str, document: Document) -> None:
    """The document's pages, once: another answer of the hub may have kept the same file meanwhile."""
    added = conn.execute("INSERT OR IGNORE INTO documents (blob, kind, unit, pages, chars, contents) "
                         "VALUES (?, ?, ?, ?, ?, ?)",
                         (blob, document.kind, document.unit, len(document.pages), len(document.text()),
                          json.dumps(document.contents, ensure_ascii=False)))  # fmt: skip
    if added.rowcount:
        conn.executemany("INSERT INTO document_pages (blob, number, text) VALUES (?, ?, ?)",
                         [(blob, page.number, page.text) for page in document.pages])  # fmt: skip


def facts(conn: sqlite3.Connection, blob: str) -> dict[str, Any] | None:
    """Of a document read: its kind, what its parts are, how many, how long its text is; None - not read."""
    row = conn.execute("SELECT kind, unit, pages, chars FROM documents WHERE blob = ?", (blob,)).fetchone()
    return dict(row) if row is not None else None


def pages(conn: sqlite3.Connection, blob: str, first: int = 1, last: int | None = None) -> list[Page]:
    """The document's parts from `first` to `last`, both counted; to its end without `last`."""
    asked = "SELECT number, text FROM document_pages WHERE blob = ? AND number >= ?"
    values: tuple[Any, ...] = (blob, first)
    if last is not None:
        asked, values = f"{asked} AND number <= ?", (*values, last)
    return [Page(int(number), str(text)) for number, text in conn.execute(f"{asked} ORDER BY number", values)]


def search(conn: sqlite3.Connection, blob: str, query: str, limit: int = FOUND) -> list[tuple[int, str]]:
    """The document's parts that hold the words of `query` - (number, the place in it, the words found in square
    brackets), the best first. Words are matched by their beginnings (hub/memory.py, `match_query`): parts that hold
    them all, and with none such - any of them."""
    asked = match_query(query)
    if not asked:
        return []
    found = ("SELECT p.number, snippet(document_pages_fts, 0, '[', ']', '…', 24) FROM document_pages_fts "
             "JOIN document_pages p ON p.id = document_pages_fts.rowid WHERE document_pages_fts MATCH ? AND p.blob = ? "
             "ORDER BY bm25(document_pages_fts), p.number LIMIT ?")  # fmt: skip
    for words in (asked.replace(" OR ", " AND "), asked):
        rows = conn.execute(found, (words, blob, limit)).fetchall()
        if rows:
            sheet = (facts(conn, blob) or {}).get("kind") == "xlsx"
            return [(int(number), _row_of(conn, blob, int(number), query) if sheet else " ".join(str(place).split()))
                    for number, place in rows]  # fmt: skip
    return []


def _row_of(conn: sqlite3.Connection, blob: str, number: int, query: str) -> str:
    """(71.8) Of a workbook's part: the row that holds the words of `query` - whole, with its number, as «214: …»: a
    snippet cut the row's number off, and the model read the whole part to find it."""
    stems = [stem.strip('"*') for stem in match_query(query).split(" OR ")]
    lines = [line for page in pages(conn, blob, number, number) for line in page.text.split("\n")]
    folded = [(line, line.partition(": ")[2].casefold()) for line in lines]  # the cells, not the row's number
    found = next((line for line, low in folded if all(stem in low for stem in stems)), None) or \
        next((line for line, low in folded if any(stem in low for stem in stems)), "")  # fmt: skip
    return found if len(found) <= TITLE_CHARS * 4 else found[: TITLE_CHARS * 4] + "…"


def ranges(numbers: Iterable[int]) -> str:
    """Page numbers in a few words: «4-10, 15»."""
    out: list[str] = []
    run: list[int] = []
    for number in sorted(set(numbers)):
        if run and number != run[-1] + 1:
            out.append(f"{run[0]}-{run[-1]}" if len(run) > 1 else str(run[0]))
            run = []
        run.append(number)
    if run:
        out.append(f"{run[0]}-{run[-1]}" if len(run) > 1 else str(run[0]))
    return ", ".join(out)


def unread(conn: sqlite3.Connection, blob: str, first: int = 1, last: int | None = None) -> list[int]:
    """The numbers of a PDF's pages - among these - that hold no text: scans no model has read yet."""
    known = facts(conn, blob)
    if known is None or known["kind"] != "pdf":
        return []
    return [page.number for page in pages(conn, blob, first, last) if not page.text]


def keep_seen(db: Database, blob: str, number: int, text: str) -> None:
    """A scanned page's text, as a model that sees read it off the page's picture: kept in the empty page's place -
    found by the search and read without a model from now on. Through the secret filter, as every page."""
    said = clean(text).strip() or EMPTY_PAGE
    with db.transaction() as conn:
        if conn.execute("SELECT 1 FROM documents WHERE blob = ?", (blob,)).fetchone() is None:
            return  # its file went meanwhile
        conn.execute("DELETE FROM document_pages WHERE blob = ? AND number = ?", (blob, number))
        conn.execute("INSERT INTO document_pages (blob, number, text) VALUES (?, ?, ?)", (blob, number, said))
        conn.execute("UPDATE documents SET chars = chars + ? WHERE blob = ?", (len(said), blob))


def seen(answer: str) -> dict[str, Any]:
    """A seeing model's answer about a page, for hub/judge.py's `complete`: any words are an answer."""
    return {"text": answer.strip()}


def picture(data: bytes, number: int) -> bytes:
    """Page `number` of a PDF as a PNG picture (the pypdfium2 package), its longer side SCAN_SIDE dots: what a model
    that sees reads a scan from. In colour - or in grey, and then smaller, when the picture would be heavier than
    PICTURE_BYTES. Raises DocumentError."""
    try:
        import pypdfium2
    except ImportError:
        raise DocumentError(tr("сканы пока не читаются: нужен пакет pypdfium2")) from None
    with _PDFIUM:
        try:
            pdf = pypdfium2.PdfDocument(data)
        except Exception as exc:
            raise DocumentError(tr("PDF не читается ({error})", error=exc)) from None
        try:
            if not 1 <= number <= len(pdf):
                raise DocumentError(tr("в документе нет страницы {number}", number=number))
            try:
                page = pdf[number - 1]
                try:
                    scale = SCAN_SIDE / max(*page.get_size(), 1)
                    png = b""
                    for grey, part in ((False, 1.0), (True, 1.0), (True, 0.7), (True, 0.5)):
                        bitmap = page.render(scale=scale * part, grayscale=grey, rev_byteorder=True)
                        try:
                            png = _png(bitmap.width, bitmap.height, bitmap.n_channels, bitmap.stride,
                                       bytes(bitmap.buffer))  # fmt: skip
                        finally:
                            bitmap.close()
                        if len(png) <= PICTURE_BYTES:
                            break
                    return png
                finally:
                    page.close()
            except Exception as exc:
                raise DocumentError(tr("страница {number} не рисуется ({error})", number=number, error=exc)) from None
        finally:
            pdf.close()


def _png(width: int, height: int, channels: int, stride: int, dots: bytes) -> bytes:
    """A PNG file of a drawn page: `dots` are its rows, `stride` bytes each, `channels` bytes a dot - grey, RGB or
    RGBA. Written by hand: the hub has no library that draws."""
    row = width * channels
    rows = b"".join(b"\x00" + dots[at : at + row] for at in range(0, height * stride, stride))

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    head = struct.pack(">IIBBBBB", width, height, 8, {1: 0, 3: 2, 4: 6}[channels], 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(rows, 6))
            + chunk(b"IEND", b""))  # fmt: skip


def forget(db: Database, blobs: Iterable[str]) -> None:
    """The pages of these documents go: their files are no more."""
    with db.transaction() as conn:
        for blob in blobs:
            conn.execute("DELETE FROM document_pages WHERE blob = ?", (blob,))
            conn.execute("DELETE FROM documents WHERE blob = ?", (blob,))


def forget_missing(db: Database, folder: Path, spare_s: float = SPARE_S) -> int:
    """Forgets the documents whose files are no longer in `folder` (data/blobs): the pages live while the file does.
    One read in the last `spare_s` seconds stays - its file may not be written yet. How many were forgotten."""
    asked = "SELECT blob FROM documents WHERE read_at <= strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?)"
    known = db.call(lambda conn: [row[0] for row in conn.execute(asked, (f"-{spare_s:.3f} seconds",))])
    gone = [blob for blob in known if not (folder / blob).is_file()]
    if gone:
        forget(db, gone)
    return len(gone)


# --- the model's tools (71.4) ---


def whole_chars(window: int | None) -> int | None:
    """The characters of one document a model with this window takes whole; None - its window is not known."""
    return int(window * CHARS_PER_TOKEN * WHOLE_SHARE) if window else None


def read_chars(window: int | None) -> int:
    """The characters of pages one doc_read call gives a model with this window."""
    if not window:
        return READ_CHARS
    return max(READ_LEAST, min(READ_MOST, int(window * CHARS_PER_TOKEN * READ_SHARE)))


def _named(conn: sqlite3.Connection, files: list[dict[str, Any]], args: dict[str, Any]) -> tuple[dict | None, str]:
    """The chat's document a call names - (its file block, "") - or (None, why there is none)."""
    kept = {block["blob"]: block for block in files if facts(conn, str(block.get("blob") or "")) is not None}
    names = ", ".join(dict.fromkeys(str(block["name"]) for block in kept.values()))
    if not kept:
        return None, "not done: this chat has no document kept page by page - a file's text stands in its message"
    asked = " ".join(str(args.get("file") or "").split())
    if asked:
        same = [b for b in kept.values() if b["name"] == asked] or \
               [b for b in kept.values() if str(b["name"]).casefold() == asked.casefold()]  # fmt: skip
        if not same:
            return None, f"not done: no document «{asked}» in this chat - its documents: {names}"
        return same[-1], ""  # the latest sent under that name
    if len(kept) == 1:
        return next(iter(kept.values())), ""
    return None, f"not done: say which document - `file`: {names}"


def scans_asked(conn: sqlite3.Connection, files: list[dict[str, Any]], args: Any) -> tuple[str, str, list[int]] | None:
    """Of a doc_read call: the document it names - (its blob, its name) - and the pages it asks for that are scans
    no model has read yet; None - it names no document, or no such pages."""
    args = args if isinstance(args, dict) else {}
    block, _why = _named(conn, files, args)
    row = _row(args.get("page"), args.get("last"))
    if block is None or row is None:
        return None
    numbers = unread(conn, str(block["blob"]), *row)
    return (str(block["blob"]), str(block["name"]), numbers) if numbers else None


def answer(conn: sqlite3.Connection, files: list[dict[str, Any]], tool: str, args: Any, most: int,
           blank: str = "") -> tuple[str, bool]:  # fmt: skip
    """A doc_search or doc_read call answered - what the model reads, and whether it is a refusal. `files`: the
    chat's file blocks, the latest last; `most`: the characters of pages one call gives; `blank` (71.5): what
    stands for a PDF's page that holds no text - why a scan was not read."""
    args = args if isinstance(args, dict) else {}
    block, why = _named(conn, files, args)
    if block is None:
        return why, True
    name, blob = str(block["name"]), str(block["blob"])
    known = facts(conn, blob) or {}
    unit, count = known.get("unit") or "part", int(known.get("pages") or 0)
    if tool == DOC_SEARCH["name"]:
        found = search(conn, blob, str(args.get("query") or ""))
        waits = len(unread(conn, blob))
        scans = (f" ({waits} of its {unit}s are scans not read yet - a search does not see them; doc_read reads a "
                 f"{unit})") if waits else ""  # fmt: skip
        if not found:
            return (f"{name}: nothing found for these words in its {count} {unit}s. Try other words, or fewer of "
                    f"them - or read {unit}s by their numbers with doc_read.{scans}"), False  # fmt: skip
        places = "\n".join(f"[{unit} {number}] {place}" for number, place in found)
        return (f"{name}: {count} {unit}s. Found on {len(found)}:\n{places}\nRead a {unit} whole with "
                f"doc_read.{scans}"), False  # fmt: skip
    row = _row(args.get("page"), args.get("last"))
    if row is None:
        return f"not done: say which {unit} to read - `page`, a number from 1 to {count}", True
    first, last = row
    if first > count:
        return f"not done: {name} has {count} {unit}s - there is no {unit} {first}", True
    last = min(last, count)
    shown: list[str] = []
    room = most
    for page in pages(conn, blob, first, last):
        if not page.text and blank and known.get("kind") == "pdf":  # a scan's page not read: once, and where to go on
            if blank == NOT_SEEN:
                shown.append(f"[{unit}s {page.number}-{last}: scans not read yet - one call reads {SEEN_PER_CALL} of "
                             f"them; call doc_read with page={page.number} to read on]")  # fmt: skip
            else:
                shown.append(f"[{unit}s {page.number}-{last}]\n{blank}")
            break
        said = f"[{unit} {page.number}]\n{page.text or f'(no text on this {unit})'}"
        if shown and len(said) + 2 > room:
            shown.append(f"[{unit}s {page.number}-{last} are not shown: too much for one call - ask for them in the "
                         "next]")  # fmt: skip
            break
        if len(said) > room:  # one page longer than a call gives
            said = f"{said[:room]}\n[… the rest of this {unit} is not shown: {len(said) - room} characters more]"
        shown.append(said)
        room -= len(said) + 2
    return "\n\n".join(shown), False


def _row(page: Any, last: Any) -> tuple[int, int] | None:
    """The pages a doc_read call asks for - (first, last); None - it names none. A model may write «157-158» as
    the page."""
    said = " ".join(str(value) for value in (page, last) if value is not None)
    numbers = [number for number in map(int, re.findall(r"\d+", said)) if number >= 1]
    return (min(numbers), max(numbers)) if numbers else None
