"""(73.1) Files out: a text with Markdown marks as a Word document (.docx), a PDF (73.2), Markdown (.md); a table as an
Excel workbook (.xlsx). The hub writes them - a model gives words, no code of a model's runs (73.3).

Word is written here, without a library (the plan's В1 advised python-docx; a new download waits for the person's
word): a .docx is a zip of XML - the body's headings, paragraphs, lists (real numbering), tables with a head row, code
in a fixed-width face, bold, italics and links as text - with its own styles (Title, Heading 1-3), as Word reads it
without a question. Excel - by openpyxl, already the hub's (stage 71). PDF - Qt prints it, in a process of its own
(app/pdf.py): the hub has no Qt, the window's Python has.

Names are made safe as the files sent with a message are (hub/attachments.py `file_names`)."""

from __future__ import annotations

import csv
import html
import io
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from common.i18n import N_, tr

from . import attachments

KINDS = {"docx": N_("Документ Word"), "pdf": N_("PDF"), "xlsx": N_("Таблица Excel"), "md": N_("Markdown")}
PDF_TIMEOUT_S = 60.0
MOST_CHARS = 1_000_000  # as a canvas and the editor's file
ROOT = Path(__file__).resolve().parents[1]


class ExportError(Exception):
    """What is wrong, in the person's words."""


@dataclass
class Run:
    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False


@dataclass
class Block:
    kind: str  # title, heading, paragraph, bullet, number, table, code, rule
    runs: list[Run] = field(default_factory=list)
    level: int = 0  # a heading's (1-3), a list item's depth (0-)
    rows: list[list[str]] = field(default_factory=list)  # a table's, the first its head
    text: str = ""  # a code block's


def safe_name(name: str, kind: str) -> str:
    """A file's name as Windows and macOS take it, with the kind's own ending."""
    root = Path(str(name or "").strip() or tr("Документ")).stem if name else tr("Документ")
    return attachments.file_names([f"{root}.{kind}"])[0]


# ---------- Markdown to blocks ----------


def _inline(token: Any) -> list[Run]:
    runs: list[Run] = []
    bold = italic = False
    for child in token.children or []:
        kind = child.type
        if kind == "strong_open":
            bold = True
        elif kind == "strong_close":
            bold = False
        elif kind == "em_open":
            italic = True
        elif kind == "em_close":
            italic = False
        elif kind == "code_inline":
            runs.append(Run(child.content, bold, italic, True))
        elif kind in ("text", "html_inline"):
            if child.content:
                runs.append(Run(child.content, bold, italic))
        elif kind in ("softbreak", "hardbreak"):
            runs.append(Run("\n" if kind == "hardbreak" else " ", bold, italic))
        elif kind == "image":
            runs.append(Run(child.content or child.attrs.get("alt") or "", bold, italic))
    return runs


def blocks(markdown: str) -> list[Block]:
    """The text's blocks, in order: what a writer lays out."""
    from markdown_it import MarkdownIt

    tokens = MarkdownIt("commonmark").enable("table").parse(markdown or "")
    out: list[Block] = []
    lists: list[str] = []  # the open lists, outermost first: "bullet" or "number"
    heading = 0
    table: list[list[str]] | None = None
    row: list[str] | None = None
    for token in tokens:
        kind = token.type
        if kind == "heading_open":
            heading = int(token.tag[1:])
        elif kind == "heading_close":
            heading = 0
        elif kind in ("bullet_list_open", "ordered_list_open"):
            lists.append("bullet" if kind.startswith("bullet") else "number")
        elif kind in ("bullet_list_close", "ordered_list_close"):
            lists.pop()
        elif kind == "table_open":
            table = []
        elif kind == "table_close":
            out.append(Block("table", rows=table or []))
            table = None
        elif kind == "tr_open":
            row = []
        elif kind == "tr_close" and table is not None and row is not None:
            table.append(row)
            row = None
        elif kind == "inline" and row is not None:
            row.append("".join(r.text for r in _inline(token)))
        elif kind == "inline":
            runs = _inline(token)
            if heading:
                out.append(Block("heading", runs, level=min(heading, 3)))
            elif lists:
                out.append(Block(lists[-1], runs, level=len(lists) - 1))
            else:
                out.append(Block("paragraph", runs))
        elif kind in ("fence", "code_block"):
            out.append(Block("code", text=token.content.rstrip("\n")))
        elif kind == "hr":
            out.append(Block("rule"))
    if out and out[0].kind == "heading" and out[0].level == 1:  # the first big heading: the document's title
        out[0] = Block("title", out[0].runs)
    return out


def title_of(markdown: str) -> str:
    for block in blocks(markdown):
        if block.kind in ("title", "heading") and block.runs:
            return "".join(r.text for r in block.runs).strip()
    return ""


def name_of(text: str) -> str:
    """(73.5) A file's name for a text: its heading, else its first line's first words, else «Документ»."""
    title = title_of(text)
    if title:
        return title[:80]
    for line in (text or "").splitlines():
        words = re.sub(r"[#*_`>|\[\]]", "", line).strip()
        if words:
            return words[:60].rstrip(" .,:;-")
    return tr("Документ")


def markdown_table(rows: list[list[str]]) -> str:
    """(73.6) A table's rows as a Markdown table - for Word, PDF and Markdown of a table canvas."""
    width = max(len(row) for row in rows)

    def line(cells: list[str]) -> str:
        return "| " + " | ".join(c.replace("|", "\\|") for c in cells + [""] * (width - len(cells))) + " |"

    return "\n".join([line(rows[0]), "|" + "---|" * width, *(line(row) for row in rows[1:])]) + "\n"


# ---------- Word ----------

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
STYLES = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="{W}">
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri" w:eastAsia="Calibri"/>
<w:sz w:val="22"/><w:lang w:val="ru-RU"/></w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/>
<w:pPr><w:spacing w:after="240"/></w:pPr><w:rPr><w:b/><w:sz w:val="40"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>
<w:next w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:before="240" w:after="120"/><w:outlineLvl w:val="0"/></w:pPr>
<w:rPr><w:b/><w:sz w:val="32"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/>
<w:next w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:before="200" w:after="100"/><w:outlineLvl w:val="1"/></w:pPr>
<w:rPr><w:b/><w:sz w:val="28"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading3"><w:name w:val="heading 3"/><w:basedOn w:val="Normal"/>
<w:next w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:before="160" w:after="80"/><w:outlineLvl w:val="2"/></w:pPr>
<w:rPr><w:b/><w:sz w:val="24"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="ListParagraph"><w:name w:val="List Paragraph"/><w:basedOn w:val="Normal"/>
<w:pPr><w:spacing w:after="60"/><w:ind w:left="720"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Code"><w:name w:val="Code"/><w:basedOn w:val="Normal"/>
<w:pPr><w:shd w:val="clear" w:color="auto" w:fill="F2F2F2"/>
<w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>
<w:rPr><w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/><w:sz w:val="20"/></w:rPr></w:style>
<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/><w:tblPr><w:tblBorders>
<w:top w:val="single" w:sz="4" w:space="0" w:color="A6A6A6"/>
<w:left w:val="single" w:sz="4" w:space="0" w:color="A6A6A6"/>
<w:bottom w:val="single" w:sz="4" w:space="0" w:color="A6A6A6"/>
<w:right w:val="single" w:sz="4" w:space="0" w:color="A6A6A6"/>
<w:insideH w:val="single" w:sz="4" w:space="0" w:color="A6A6A6"/>
<w:insideV w:val="single" w:sz="4" w:space="0" w:color="A6A6A6"/>
</w:tblBorders><w:tblCellMar><w:left w:w="100" w:type="dxa"/><w:right w:w="100" w:type="dxa"/></w:tblCellMar></w:tblPr>
</w:style>
</w:styles>"""


def _levels(fmt: str, text: str) -> str:
    """A list's six levels: each indented further; a numbered one says «1.» on its own level."""
    out = []
    for n in range(6):
        shown = text.replace("%", f"%{n + 1}")
        out.append(
            f'<w:lvl w:ilvl="{n}"><w:start w:val="1"/><w:numFmt w:val="{fmt}"/><w:lvlText w:val="{shown}"/>'
            f'<w:lvlJc w:val="left"/><w:pPr><w:ind w:left="{720 + 360 * n}" w:hanging="360"/></w:pPr></w:lvl>'
        )
    return "".join(out)


NUMBERING = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:numbering xmlns:w="{W}">'
             f'<w:abstractNum w:abstractNumId="0">{_levels("bullet", "•")}</w:abstractNum>'
             f'<w:abstractNum w:abstractNumId="1">{_levels("decimal", "%.")}</w:abstractNum>'
             '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
             '<w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num></w:numbering>')  # fmt: skip
TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml"
 ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml"
 ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/word/numbering.xml"
 ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
</Types>"""
RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
 Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties"
 Target="docProps/core.xml"/>
</Relationships>"""
DOCUMENT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles"
 Target="styles.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering"
 Target="numbering.xml"/>
</Relationships>"""


def _text(text: str) -> str:
    """A run's words: a line break inside it as Word's own."""
    parts = text.split("\n")
    return "<w:br/>".join(f'<w:t xml:space="preserve">{escape(p)}</w:t>' for p in parts)


def _runs(runs: list[Run], *, bold: bool = False) -> str:
    out = []
    for run in runs:  # the run's marks in the schema's order: Word refuses a file with them out of it
        props = '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/>' if run.code else ""
        props += ("<w:b/>" if run.bold or bold else "") + ("<w:i/>" if run.italic else "")
        out.append(f"<w:r>{f'<w:rPr>{props}</w:rPr>' if props else ''}{_text(run.text)}</w:r>")
    return "".join(out)


def _paragraph(style: str, inner: str, extra: str = "") -> str:
    return f'<w:p><w:pPr><w:pStyle w:val="{style}"/>{extra}</w:pPr>{inner}</w:p>'


def _table(rows: list[list[str]]) -> str:
    width = max((len(r) for r in rows), default=1)
    grid = "".join('<w:gridCol w:w="2000"/>' for _ in range(width))
    body = []
    for n, row in enumerate(rows):
        cells = "".join(f'<w:tc><w:tcPr><w:tcW w:w="0" w:type="auto"/></w:tcPr>'
                        f'<w:p>{_runs([Run(cell)], bold=n == 0)}</w:p></w:tc>'
                        for cell in row + [""] * (width - len(row)))  # fmt: skip
        head = "<w:trPr><w:tblHeader/></w:trPr>" if n == 0 else ""
        body.append(f"<w:tr>{head}{cells}</w:tr>")
    return (f'<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/><w:tblW w:w="0" w:type="auto"/></w:tblPr>'
            f"<w:tblGrid>{grid}</w:tblGrid>{''.join(body)}</w:tbl><w:p/>")  # fmt: skip


def to_docx(markdown: str, title: str = "") -> bytes:
    """A Word document of the text: its own styles, real lists, tables with a head row."""
    parts = []
    for block in blocks(markdown):
        if block.kind == "title":
            parts.append(_paragraph("Title", _runs(block.runs)))
        elif block.kind == "heading":
            parts.append(_paragraph(f"Heading{block.level}", _runs(block.runs)))
        elif block.kind in ("bullet", "number"):
            number = 1 if block.kind == "bullet" else 2
            extra = f'<w:numPr><w:ilvl w:val="{min(block.level, 5)}"/><w:numId w:val="{number}"/></w:numPr>'
            parts.append(_paragraph("ListParagraph", _runs(block.runs), extra))
        elif block.kind == "table":
            parts.append(_table(block.rows))
        elif block.kind == "code":
            parts.extend(_paragraph("Code", _runs([Run(line or " ")])) for line in block.text.split("\n"))
        elif block.kind == "rule":
            parts.append('<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="A6A6A6"/>'
                         "</w:pBdr></w:pPr></w:p>")  # fmt: skip
        else:
            parts.append(_paragraph("Normal", _runs(block.runs)))
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{W}"><w:body>'
                f'{"".join(parts) or "<w:p/>"}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
                '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" w:header="708" w:footer="708" '
                'w:gutter="0"/></w:sectPr></w:body></w:document>')  # fmt: skip
    core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties '
            'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>'
            f"{escape(title or title_of(markdown))}</dc:title><dc:creator>AFO</dc:creator>"
            "</cp:coreProperties>")  # fmt: skip
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as package:
        package.writestr("[Content_Types].xml", TYPES)
        package.writestr("_rels/.rels", RELS)
        package.writestr("word/_rels/document.xml.rels", DOCUMENT_RELS)
        package.writestr("word/document.xml", document)
        package.writestr("word/styles.xml", STYLES)
        package.writestr("word/numbering.xml", NUMBERING)
        package.writestr("docProps/core.xml", core)
    return out.getvalue()


# ---------- Excel ----------


def table_rows(text: str) -> list[list[str]]:
    """The table of a text: its first Markdown table, else the text as CSV (a comma, a semicolon or a tab) - when
    every row has the same two or more cells; [] - no table (prose with commas is not one)."""
    for block in blocks(text):
        if block.kind == "table" and block.rows:
            return block.rows
    sample = text[:4096]
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter if sample.strip() else ","
    except csv.Error:
        return []
    rows = [row for row in csv.reader(io.StringIO(text), delimiter=delimiter) if any(cell.strip() for cell in row)]
    widths = {len(row) for row in rows}
    return rows if len(widths) == 1 and min(widths) >= 2 else []


NUMBER = re.compile(r"[+-]?\d+(?:[.,]\d+)?")
SHEET_REFUSED = re.compile(r"[\[\]:*?/\\]")  # what Excel refuses in a sheet's name


def _cell(value: str) -> Any:
    """A number stays a number in Excel («1 250,5» too); the rest - text: a code with its leading zeros («007», a
    postcode), «nan» and «inf» (Python would take them for numbers)."""
    plain = value.strip().replace("\u00a0", "").replace(" ", "")
    if not NUMBER.fullmatch(plain) or (len(plain) > 1 and plain[0] == "0" and plain[1] not in ".,"):
        return value
    if "." in plain or "," in plain:
        return float(plain.replace(",", "."))
    return int(plain)


def to_xlsx(rows: list[list[str]], title: str = "") -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    if not rows:
        raise ExportError(tr("в тексте нет таблицы — нечего положить в Excel"))
    book = Workbook()
    sheet = book.active
    sheet.title = SHEET_REFUSED.sub("_", title or tr("Таблица"))[:31].strip("' ") or "Sheet1"
    for n, row in enumerate(rows):
        sheet.append([cell if n == 0 else _cell(cell) for cell in row])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for column in sheet.columns:
        longest = max((len(str(c.value or "")) for c in column), default=8)
        sheet.column_dimensions[column[0].column_letter].width = min(60, max(8, longest + 2))
    sheet.freeze_panes = "A2"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


# ---------- PDF (73.2) ----------

PAGE_CSS = ("body { font-family: 'Segoe UI', 'Helvetica Neue', Arial, sans-serif; font-size: 11pt; } "
            "h1 { font-size: 20pt; } h2 { font-size: 16pt; } h3 { font-size: 13pt; } "
            "table { border-collapse: collapse; } th, td { border: 1px solid #a6a6a6; padding: 4px 8px; } "
            "th { background: #f2f2f2; } "
            "pre { background: #f2f2f2; font-family: Consolas, Menlo, monospace; }")  # fmt: skip


def page_html(markdown: str, title: str = "") -> str:
    from markdown_it import MarkdownIt

    body = MarkdownIt("commonmark", {"html": False}).enable("table").render(markdown or "")
    name = html.escape(title or title_of(markdown) or "")
    return (f'<!doctype html><html><head><meta charset="utf-8"><title>{name}</title>'
            f"<style>{PAGE_CSS}</style></head><body>{body}</body></html>")  # fmt: skip


def to_pdf(markdown: str, title: str = "", *, timeout_s: float = PDF_TIMEOUT_S) -> bytes:
    """A PDF of the text: printed by Qt in a process of its own (app/pdf.py) - the system's platform, not the one
    without a screen: there Qt has no fonts and the text would not be read back."""
    with tempfile.TemporaryDirectory(prefix="afo-pdf-") as folder:
        source, target = Path(folder) / "page.html", Path(folder) / "page.pdf"
        source.write_text(page_html(markdown, title), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(ROOT), env.get("PYTHONPATH", "")]))
        try:
            done = subprocess.run([sys.executable, "-m", "app.pdf", str(source), str(target)], cwd=ROOT, env=env,
                                  capture_output=True, timeout=timeout_s,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # fmt: skip
        except subprocess.TimeoutExpired:
            raise ExportError(tr("PDF не напечатался за {count} с — сохраните документ в Word",
                                 count=round(timeout_s))) from None  # fmt: skip
        except OSError as exc:
            raise ExportError(tr("PDF не напечатался: {why}", why=exc)) from None
        if done.returncode != 0 or not target.is_file():
            said = (done.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-1:] or ["?"]
            raise ExportError(tr("PDF не напечатался: {why}", why=said[0][:300]))
        return target.read_bytes()


# ---------- one entry ----------


def export(text: str, kind: str, title: str = "") -> bytes:
    """The text as a file of `kind` (KINDS); ExportError in words."""
    if len(text) > MOST_CHARS:
        raise ExportError(tr("текст длиннее {count} знаков", count=f"{MOST_CHARS:,}".replace(",", " ")))
    if kind == "docx":
        return to_docx(text, title)
    if kind == "xlsx":
        return to_xlsx(table_rows(text), title)
    if kind == "pdf":
        return to_pdf(text, title)
    if kind == "md":
        return text.encode("utf-8")
    raise ExportError(tr("нет такого вида файла: {kind}", kind=kind))
