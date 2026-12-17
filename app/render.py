"""Markdown -> what the chat shows: the prose as HTML (the subset Qt's rich text understands) and each code block
apart, as (language, code), so the window gives every code block its own widget with a header and a copy button.

Colours come from the current palette; after a theme switch the window renders its HTML again.
"""

from __future__ import annotations

import functools
import html
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from markdown_it import MarkdownIt
from markdown_it.token import Token as Piece
from pygments import highlight
from pygments.formatter import Formatter
from pygments.lexers import TextLexer, get_lexer_by_name
from pygments.styles import get_all_styles
from pygments.token import Token
from pygments.util import ClassNotFound

from common.i18n import tr

from . import formulas, palette

_MARK = "\x00"  # CommonMark turns NUL in the input into U+FFFD, so this never comes from the model
_FORMATTERS: dict[str, Formatter] = {}


@dataclass(frozen=True)
class Prose:
    html: str


@dataclass(frozen=True)
class Code:
    lang: str
    code: str


def style_sheet() -> str:
    """The CSS for message HTML in the current theme."""
    p = palette.current()
    return f"""
body {{ color: {p.text_soft}; }}
p, li, blockquote {{ line-height: {palette.LINE_HEIGHT}; }}
a {{ color: {p.link}; text-decoration: none; }}
code {{ font-family: {palette.MONO_CSS}; background-color: {p.inline_code_bg}; }}
pre {{ font-family: {palette.MONO_CSS}; }}
th {{ padding: 4px 8px; }}
td {{ padding: 4px 8px; }}
blockquote {{ color: {p.muted}; margin-left: 12px; }}
h1 {{ font-size: 140%; }} h2 {{ font-size: 125%; }} h3 {{ font-size: 112%; }}
"""


class QtRichFormatter(Formatter):
    """Pygments -> the rich text Qt reads fastest: <font color>, <b>, <i>, <u> instead of CSS spans (Qt parses a
    style attribute per span: a 2700-line file is ~1 MB of them), and a run of tokens of one look in one tag."""

    def __init__(self, **options):
        super().__init__(**options)
        self._tags: dict[Any, tuple[str, str]] = {}
        for token, look in self.style:
            opening, closing = "", ""
            if look["color"]:
                opening, closing = f'<font color="#{look["color"]}">', "</font>"
            for flag, tag in (("bold", "b"), ("italic", "i"), ("underline", "u")):
                if look[flag]:
                    opening, closing = f"{opening}<{tag}>", f"</{tag}>{closing}"
            self._tags[token] = (opening, closing)
        self._tags[Token] = self._tags[Token.Text] = ("", "")  # plain text keeps the window's own text colour

    def _tags_of(self, token) -> tuple[str, str]:
        while token not in self._tags and token.parent is not None:  # a lexer's own subtype: its family's look
            token = token.parent
        return self._tags.get(token, ("", ""))

    def format(self, tokensource, outfile) -> None:
        current, run = ("", ""), []
        for token, value in tokensource:
            tags = self._tags_of(token)
            # blanks take the look they come in (their colour does not show): fewer tags
            if tags != current and not (value.isspace() and "<u>" not in current[0]):
                if run:
                    outfile.write(current[0] + html.escape("".join(run), quote=False) + current[1])
                    run = []
                current = tags
            run.append(value)
        text = "".join(run)
        text = text[:-1] if text.endswith("\n") else text  # the lexer's own last newline: the code has none
        if text:
            outfile.write(current[0] + html.escape(text, quote=False) + current[1])


def _formatter() -> Formatter:
    """Pygments colours that suit the current theme (inline, so Qt needs no style sheet for them)."""
    p = palette.current()
    if p.name not in _FORMATTERS:
        installed = set(get_all_styles())
        style = next((s for s in p.code_styles if s in installed), "default")
        _FORMATTERS[p.name] = QtRichFormatter(style=style)
    return _FORMATTERS[p.name]


def _fence(self, tokens, idx, options, env):
    token = tokens[idx]
    info = token.info.strip()
    codes = env.setdefault("codes", [])
    codes.append(Code(info.split()[0] if info else "", token.content.rstrip("\n")))
    return f"{_MARK}{len(codes) - 1}{_MARK}"


def _image(self, tokens, idx, options, env):
    """A picture in the model's text is not drawn (the «Чаты» audit of 2026-12-14, Ч30): Qt's rich text fetches what
    an <img> names by itself, the moment the answer is laid out - from the web (a request the person did not make,
    to an address the model or a page it read chose, with whatever was put into it), from another computer's shared
    folder (Windows signs in there), from this disk. In its place stand its words: a link to a web address, which
    only a click opens, and plain words for any other address."""
    token = tokens[idx]
    address = str(token.attrGet("src") or "")
    words = self.renderInlineAsText(token.children or [], options, env).strip()
    label = html.escape(tr("картинка: {words}", words=words or address), quote=False)
    if address.lower().startswith(("http://", "https://")):
        return f'<a href="{html.escape(address)}">{label}</a>'
    return label if not words or words == address else f"{label} ({html.escape(address, quote=False)})"


_ADDRESS = re.compile(r"https?://[^\s<>\"'`«»]+")


def _address_end(address: str) -> str:
    """The address without the sentence's own signs after it: «…/page).» - the bracket too, unless it opened in it."""
    while address:
        last = address[-1]
        if last in ".,;:!?…*_" or (last in ")]}" and address.count(last) > address.count("([{"[")]}".index(last)])):
            address = address[:-1]
        else:
            break
    return address


def _bare_links(state) -> None:
    """An address written as plain words is a link too (the «Чаты» audit of 2026-12-14, Ч74): models write most of
    theirs so, and they could only be selected and copied. Not in code, nor in a link's own words."""
    for block in state.tokens:
        if block.type != "inline" or "://" not in block.content:
            continue
        out, inside = [], 0
        for token in block.children or []:
            inside += (token.type == "link_open") - (token.type == "link_close")
            if token.type != "text" or inside or "://" not in token.content:
                out.append(token)
                continue
            text, at = token.content, 0
            for found in _ADDRESS.finditer(text):
                address = _address_end(found.group())
                if not address.partition("://")[2]:
                    continue
                opened, words, closed = Piece("link_open", "a", 1), Piece("text", "", 0), Piece("link_close", "a", -1)
                opened.attrSet("href", address)
                words.content = address
                before = Piece("text", "", 0)
                before.content = text[at : found.start()]
                out += [before, opened, words, closed]
                at = found.start() + len(address)
            rest = Piece("text", "", 0)
            rest.content = text[at:]
            out.append(rest)
        block.children = out


# (84.6) a model's «(file, p. N)» of the knowledge base (hub/knowledge.py CITE): a link that opens the page
_CITE = re.compile(r"\(([^()\n]{1,200}?\.(?:pdf|docx|pptx|xlsx|xlsm|txt|md|csv)),\s*"  # i18n: keep - «стр.» as written
                   r"(?:стр\.|с\.|p\.|page|pp\.)\s*(\d{1,5})\)", re.IGNORECASE)  # fmt: skip
PAGE_LINK = "afo-page:"


def _page_links(state) -> None:
    for block in state.tokens:
        if block.type != "inline" or "(" not in block.content:
            continue
        out, inside = [], 0
        for token in block.children or []:
            inside += (token.type == "link_open") - (token.type == "link_close")
            if token.type != "text" or inside or not _CITE.search(token.content):
                out.append(token)
                continue
            text, at = token.content, 0
            for found in _CITE.finditer(text):
                opened, words, closed = Piece("link_open", "a", 1), Piece("text", "", 0), Piece("link_close", "a", -1)
                opened.attrSet("href", f"{PAGE_LINK}{quote(found.group(1).strip())}#{found.group(2)}")
                words.content = found.group()
                before = Piece("text", "", 0)
                before.content = text[at : found.start()]
                out += [before, opened, words, closed]
                at = found.end()
            rest = Piece("text", "", 0)
            rest.content = text[at:]
            out.append(rest)
        block.children = out


_FORMULA_MAX = 4000  # longer is no formula: a «$» of a price far from another


def _formula(state, silent: bool) -> bool:
    """(Д16.1) A formula: \\( … \\) and $ … $ in a line, \\[ … \\] and $$ … $$ on their own. Before Markdown's own
    escapes, which ate «\\(» to «(». A single «$» opens one only before a non-space and closes after one, not before a
    digit (pandoc's rule): «$5 и $10» stay prices. A code span is never one - it is taken whole before this."""
    s, at, end = state.src, state.pos, state.posMax
    if s.startswith(("\\(", "\\["), at):
        close = "\\)" if s[at + 1] == "(" else "\\]"
        stop = s.find(close, at + 2, min(end, at + 2 + _FORMULA_MAX))
        if stop < 0 or not s[at + 2 : stop].strip():
            return False
        kind, inner, after = ("formula_block" if close == "\\]" else "formula"), s[at + 2 : stop], stop + 2
    elif s.startswith("$$", at):
        stop = s.find("$$", at + 2, min(end, at + 2 + _FORMULA_MAX))
        if stop < 0 or not s[at + 2 : stop].strip():
            return False
        kind, inner, after = "formula_block", s[at + 2 : stop], stop + 2
    elif s[at] == "$" and at + 1 < end and not s[at + 1].isspace():
        stop = at + 1
        while True:
            stop = s.find("$", stop, min(end, at + 1 + _FORMULA_MAX))
            if stop < 0:
                return False
            if s[stop - 1] != "\\":
                break
            stop += 1  # an escaped «\$» inside
        if s[stop - 1].isspace() or (stop + 1 < end and s[stop + 1].isdigit()):
            return False
        kind, inner, after = "formula", s[at + 1 : stop], stop + 1
    else:
        return False
    if not silent:
        state.push(kind, "", 0).content = inner
    state.pos = after
    return True


def _formula_alone(state) -> None:
    """A paragraph that is one formula only stands in the middle, as a formula on its own line does in a book."""
    tokens = state.tokens
    for i, token in enumerate(tokens[:-1]):
        if token.type != "paragraph_open" or tokens[i + 1].type != "inline":
            continue
        kinds = [c.type for c in tokens[i + 1].children or [] if c.type != "softbreak" and c.content.strip() != ""]
        if kinds == ["formula_block"]:
            token.attrSet("align", "center")


def _formula_html(self, tokens, idx, options, env):
    return formulas.to_html(tokens[idx].content)


_md = MarkdownIt("commonmark", {"html": False, "breaks": True}).enable(["table", "strikethrough"])
_md.inline.ruler.before("escape", "formula", _formula)
_md.core.ruler.push("formula_alone", _formula_alone)
_md.core.ruler.push("bare_links", _bare_links)
_md.core.ruler.push("page_links", _page_links)
_md.add_render_rule("fence", _fence)
_md.add_render_rule("code_block", _fence)
_md.add_render_rule("image", _image)
_md.add_render_rule("formula", _formula_html)
_md.add_render_rule("formula_block", _formula_html)


_HEAD = re.compile(r'<th(?: style="([^"]*)")?>')


def _grid(prose: str) -> str:
    """A table in the window's style (Design.md, Д4.4: a grid of lines all round): no lines - the table on the
    card's soft ground, its head in muted bold. Qt Quick's rich text draws neither a line on one side of a cell nor a
    cell's ground past its text; the table's own ground it draws whole. A column's alignment is kept."""
    p = palette.current()

    def head(found: re.Match) -> str:
        own = (found.group(1) or "").rstrip(";")
        align = "" if "text-align" in own else ' align="left"'
        look = f"{own}; " if own else ""
        return f'<th{align} style="{look}color: {p.muted}; font-weight: 600;">'

    table = f'<table border="0" cellspacing="0" cellpadding="7" width="100%" bgcolor="{p.card}"'
    return _HEAD.sub(head, prose.replace("<table", table))


# (Д9.3) the top-level blocks a streamed answer's prose piece may begin at: in Qt's rich text the room above each of
# them is 12 px whatever block comes before it - the room the chat leaves between two pieces (AssistantMessage.qml,
# Theme.gap.xl), so the pieces stand as the text in one. Above a heading it is up to 18, above a table none (its frame
# takes no margin), above a line («---») it depends on the block before: those stay in the piece before them
_PARAGRAPHS = {"paragraph_open", "bullet_list_open", "ordered_list_open", "blockquote_open"}
_CODE = {"fence", "code_block"}


def _chunks(tokens: list, paragraphs: bool) -> list[list]:
    """The tokens of a message, cut where a prose piece may end: at its top-level paragraphs, lists and quotes
    (never inside one), and not after a block with code in it - its own end goes with the prose after it, as it
    does in one piece."""
    if not paragraphs:
        return [tokens]
    chunks: list[list] = [[]]
    coded = False  # the top-level block before has code in it (a fence in a list item)
    for token in tokens:
        if token.level == 0 and token.nesting >= 0:  # a top-level block begins
            if token.type in _PARAGRAPHS and chunks[-1] and not coded:
                chunks.append([])
            coded = False
        coded = coded or token.type in _CODE
        chunks[-1].append(token)
    return chunks


_LIST_TAG = re.compile(r"<(/?)(ol|ul|li)\b([^>]*)>")


def _whole_lists(parts: list[str]) -> list[str]:
    """The pieces of a chunk's HTML between its code blocks (every other one is a code's number), each with lists of its
    own (the «Чаты» audit of 2026-12-14, Ч53). A code block inside a list's item cut the list in two: the piece after
    it had no list at all, and its items lost their numbers and marks. The list goes on in that piece from the number
    it stopped at, as deep as it was; what is left of the cut item stands under it, with no number."""
    lists: list[dict[str, Any]] = []  # open at this place: the tag, its item's number, whether this piece opened it
    out = []
    for i, part in enumerate(parts):
        if i % 2:
            out.append(part)
            continue
        for one in lists:
            one["here"] = one["item"] = False
        said, at = [], 0

        def words(text: str, said: list[str] = said) -> None:
            if lists and not lists[-1]["item"] and text.strip():  # the rest of an item the code has cut
                indent = f'<p style="-qt-block-indent:{len(lists)};">'
                text = text.replace("<p>", indent) if "<p>" in text else f"{indent}{text.strip()}</p>"
            said.append(text)

        for tag in _LIST_TAG.finditer(part):
            words(part[at : tag.start()])
            at = tag.end()
            closing, name, own = tag.groups()
            if name != "li" and not closing:
                start = re.search(r'start="(\d+)"', own)
                cut = any(not one["here"] for one in lists)  # Qt counts the depth by the lists of this piece alone
                lists.append({"tag": name, "number": int(start[1]) - 1 if start else 0, "here": True, "item": False})
                said.append(f'<{name}{own} style="-qt-list-indent:{len(lists)};">' if cut else tag[0])
            elif name != "li":
                said.append(tag[0] if lists.pop()["here"] else "")
            elif closing:
                said.append(tag[0] if lists[-1]["item"] else "")
                lists[-1]["item"] = False
            else:
                one = lists[-1]
                one["number"] += 1
                if not one["here"]:
                    number = f' start="{one["number"]}"' if one["tag"] == "ol" else ""
                    said.append(f'<{one["tag"]}{number} style="-qt-list-indent:{len(lists)};">')
                one["here"] = one["item"] = True
                said.append(tag[0])
        words(part[at:])
        if said and "".join(said).rstrip().endswith("<li>"):  # an item that begins with code: Qt draws the number of
            said.append("&nbsp;")  # no empty one
        for one in reversed(lists):  # cut here by a code block: this piece's lists end with it
            said.append(("</li>" if one["item"] else "") + (f"</{one['tag']}>" if one["here"] else ""))
        out.append("".join(said).lstrip())
    return out


def render_segments(markdown_text: str, *, paragraphs: bool = False) -> list[Prose | Code]:
    """The message in reading order: prose HTML between code blocks. Raw HTML from the model is escaped.
    `paragraphs` (Д9.3, an answer as it streams): prose is cut at its paragraphs too, each a piece - one piece of a
    long answer was laid out whole again on every word."""
    env: dict = {}
    tokens = _md.parse(markdown_text, env)
    segments: list[Prose | Code] = []
    for chunk in _chunks(tokens, paragraphs):
        parts = _md.renderer.render(chunk, _md.options, env).split(_MARK)
        if len(parts) > 1:
            parts = _whole_lists(parts)
        for i, part in enumerate(parts):
            if i % 2:
                segments.append(env["codes"][int(part)])
            elif part.strip():
                segments.append(Prose(_grid(part) if "<table" in part else part))
    return segments


def highlight_code(code: str, lang: str) -> str:
    """Coloured spans for a code block in the current theme (no wrapper, inline styles)."""
    return _highlighted(code, lang, palette.current().name)


@functools.lru_cache(maxsize=512)
def _highlighted(code: str, lang: str, theme: str) -> str:
    """A streamed answer is rendered again many times a second: its finished code blocks come from here."""
    try:
        lexer = get_lexer_by_name(lang) if lang else TextLexer()
    except ClassNotFound:
        lexer = TextLexer()
    return highlight(code, lexer, _formatter()).rstrip("\n")


def render_plain(text: str) -> str:
    """User messages and reasoning: keep line breaks, no Markdown surprises."""
    return f'<p style="white-space:pre-wrap; line-height:{palette.LINE_HEIGHT};">{html.escape(text)}</p>'


def page(body: str) -> str:
    """A full document for Qt's rich text (a QML TextEdit has no default style sheet of its own)."""
    return f"<html><head><style>{style_sheet()}</style></head><body>{body}</body></html>"


def language_label(lang: str) -> str:
    return _lexer_name(lang) if lang else tr("текст")


@functools.lru_cache(maxsize=256)
def _lexer_name(lang: str) -> str:
    try:
        return get_lexer_by_name(lang).name.lower()
    except ClassNotFound:
        return lang
