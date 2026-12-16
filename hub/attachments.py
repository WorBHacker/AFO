"""Files and pictures the user sends with a message (2026-10-29, the user's word: «сделай возможным отправить файлы и
изображение в ИИ модель»). Each is kept once by its content in data/blobs, the message holds blocks that name it, and
every request sends it the way the model takes it.

- a picture (PNG, JPEG, GIF, WebP - known by its bytes, not its name): an image block; a model that sees pictures
  gets it as one (the adapters: image_url for the OpenAI-compatible ones, image blocks for Claude, inline data for
  Gemini, input_image for the Responses API); one the user's settings say does not see them is refused with why.
- a text file (code, notes, CSV, JSON, HTML - UTF-8, or one of the encodings older programs write, guessed by its
  letters: `decode_text`): its text goes with the message in an <attachment> element, through the secret filter, cut
  at TEXT_CHARS - and the person is told of the cut.
- a document - a PDF, a Word file (.docx), a presentation (.pptx), a workbook of Excel (.xlsx, 71.2): its text, read
  part by part by hub/documents.py
  (stage 71.1); a PDF's pages and a presentation's slides stand under their marks («[page 3]»), and the block says
  how many there are - the model can name the page a fact is on. A long one is kept with its map (71.3): a model
  whose window it would not fit in gets the map (`as_text` with `room`) and reads the pages with its tools. A scan -
  a PDF of pictures, no text in it (71.5) - is taken by a chat that can read it: its pages are read by a model that
  sees, one by one, when the chat's model asks for them.
A file comes inside the message ({name, data}) - or, from the window alone, by where it lies on this computer ({name,
path}, 71.7): the hub reads it itself, and a document may then weigh DOC_BYTES.
Anything else is refused with why - by the window already, as it reads the file for its row (`look`; the «Чаты» audit
of 2026-12-14, Ч43: a table of Excel stood there «готов» and was refused once the message was sent). Claude Code is
given the files' paths instead: it reads them itself.

A cloud service takes pictures up to limits of its own (`Takes`, `takes`) and refuses the whole request past them:
a picture over them is refused when it is sent (`blocks`), and a request holds only what the service takes
(`within`) - the chat's pictures go with every request of it.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import ntpath
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from common.i18n import tr

from . import documents
from .secret_filter import clean

MAX_BYTES = 20 * 1024 * 1024  # one file
DOC_BYTES = 200 * 1024 * 1024  # ... a document the window names by its path (71.7): a scan of a hundred pages
MAX_TOTAL = 40 * 1024 * 1024  # one message's
MAX_FILES = 10
TEXT_CHARS = 200_000  # of one file's text the model reads
NAME_CHARS = 100  # of a file's name written for Claude Code: with the data folder's path, within Windows' 260
EXTENSION_CHARS = 16
REFUSED = re.compile(r'[<>:"/\\|?*\x00-\x1f]')  # what Windows takes in no file's name
PICTURES = ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"), (b"GIF87a", "image/gif"),
            (b"GIF89a", "image/gif"))  # fmt: skip
PHOTOS = (b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1", b"avif", b"avis")  # HEIC and AVIF


@dataclass(frozen=True)
class Takes:
    """What a cloud service takes of pictures, in bytes of their files (as sent, in base64, they are a third more):
    one picture, and the pictures of one request together."""

    picture: int
    request: int


# Past these a service refuses the whole request (the «Чаты» audit of 2026-12-14, Ч23). A service not named here
# gets the least that is known of any: 5 MB a picture as it is sent - Claude on Amazon Bedrock, which a router may
# answer with - and 20 MB a request, Gemini's with its inline data. The Claude API's own, by its documentation
# (read 2026-12-14): 10 MB a picture as it is sent, 128 MB a request.
OTHER_SERVICE = Takes(picture=3_750_000, request=14_000_000)
SERVICES = {"anthropic": Takes(picture=7_500_000, request=90_000_000)}
SIDE = 8000  # dots: no picture with a longer side (Claude's)
MANY, MANY_SIDE = 20, 2000  # a request of more pictures than that holds each to a smaller side (Claude's: the
# documentation said 2000 dots, then 3000, and that the service's error names «the current limit»)
HEAD = 393_216  # bytes of a JPEG file read for its size: it stands after the camera's own records


class AttachmentError(ValueError):
    """What is wrong with a file, in the user's words."""


def picture_type(data: bytes) -> str | None:
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return next((kind for magic, kind in PICTURES if data.startswith(magic)), None)


def picture_side(data: bytes) -> int | None:
    """A picture's longer side in dots, as the start of its file says it (the file is not drawn: the hub has
    nothing to draw with); None when it does not say."""
    width = height = 0
    if data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR":
        width, height = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    elif data[:6] in (b"GIF87a", b"GIF89a"):
        width, height = int.from_bytes(data[6:8], "little"), int.from_bytes(data[8:10], "little")
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        kind = data[12:16]
        if kind == b"VP8X":  # the canvas: each side less one, in three bytes
            width, height = int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
        elif kind == b"VP8L" and data[20:21] == b"\x2f":  # lossless: fourteen bits a side, less one
            bits = int.from_bytes(data[21:25], "little")
            width, height = (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        elif kind == b"VP8 " and data[23:26] == b"\x9d\x01\x2a":
            width = int.from_bytes(data[26:28], "little") & 0x3FFF
            height = int.from_bytes(data[28:30], "little") & 0x3FFF
    elif data.startswith(b"\xff\xd8"):
        at = 2
        while at + 9 <= len(data) and data[at] == 0xFF:
            marker = data[at + 1]
            if marker == 0xFF:  # a fill byte before a marker
                at += 1
            elif marker == 0xD8 or 0xD0 <= marker <= 0xD7 or marker == 0x01:  # markers with nothing after them
                at += 2
            elif 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):  # the frame's own record
                height = int.from_bytes(data[at + 5 : at + 7], "big")
                width = int.from_bytes(data[at + 7 : at + 9], "big")
                break
            elif marker == 0xDA:  # the picture's data begins: no size was said before it
                break
            else:
                at += 2 + int.from_bytes(data[at + 2 : at + 4], "big")
    return max(width, height) or None


def takes(model: dict[str, Any]) -> Takes | None:
    """What `model`'s service takes of pictures; None for a model with no such limits - a local one, whose server
    reads any picture, and Claude Code, which reads the files itself."""
    if model.get("locality") != "cloud" or model.get("provider") == "claude-code":
        return None
    return SERVICES.get(str(model.get("provider")), OTHER_SERVICE)


def keep(folder: Path, data: bytes) -> str:
    """The file in data/blobs under its sha256 (once, however often it is sent); its name there."""
    name = hashlib.sha256(data).hexdigest()
    path = folder / name
    if not path.exists():
        folder.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".part")
        temp.write_bytes(data)
        temp.replace(path)
    return name


def load(folder: Path, name: str) -> bytes | None:
    if not re.fullmatch(r"[0-9a-f]{64}", name):
        return None
    try:
        return (folder / name).read_bytes()
    except OSError:
        return None


def file_names(names: list[str]) -> list[str]:
    """The names the files sent with a message are written under for Claude Code: each one's own, as Windows takes a
    file's name - its last part (no way out of the folder), a character Windows refuses as «_», no dot or space at the
    end, not a device's (CON, NUL, COM1...), at most NAME_CHARS with its extension - and two alike told apart:
    «отчёт (2).txt»."""
    taken: set[str] = set()
    out = []
    for name in names:
        base = REFUSED.sub("_", name.replace("\\", "/").rsplit("/", 1)[-1]).rstrip(". ") or "file"
        root, ext = os.path.splitext(base)
        if len(ext) > EXTENSION_CHARS:  # a dot inside a long name, not an extension
            root, ext = base, ""
        root = root[: NAME_CHARS - len(ext)].rstrip(". ") or "file"
        if ntpath.isreserved(root + ext):
            root = "_" + root
        made, n = root + ext, 1
        while made.casefold() in taken:  # Windows does not tell «A.txt» from «a.txt»
            n += 1
            made = f"{root} ({n}){ext}"
        taken.add(made.casefold())
        out.append(made)
    return out


def decode_text(data: bytes) -> str | None:
    """A text file's text; None for one that is not text. UTF-16 with its mark at the start is text (the «Чаты»
    audit, Ч14: what `>` of PowerShell 5.1 writes) - its every second byte is zero, which else means «not text»."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16", errors="replace")
        return None if _controls(text.replace("\ufffd", "\x00")) > 8 else text  # what did not decode counts too
    if b"\x00" in data[:8192]:
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    if _controls(data[:8192].decode("cp1251", errors="replace")) > 8:
        return None
    return data.decode(_old_encoding(data), errors="replace")


OFTEN = frozenset("оеаинтсрвлОЕАИНТСРВЛ")  # i18n: keep - two letters of three in Russian
RUSSIAN = frozenset("абвгдеёжзийклмнопрстуфхцчшщъыьэюяАБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ")  # i18n: keep


def _old_encoding(data: bytes) -> str:
    """Which of the encodings before UTF-8 a text is in (Ч43: every one was read as Windows-1251, and what a console's
    program or a German table writes went to the model as «Їа®ўҐаЄ »). Each is tried on the text's start, and the one
    whose words look most like words is it: a Russian one is Cyrillic whole, written small, in capitals or with one
    capital, most of its letters the ones Russian uses most; a Western one holds a letter or two past ASCII among
    ASCII's. None better than another - Windows-1251."""
    best, score = "cp1251", 0.0
    for encoding in ("cp1251", "cp866", "koi8-r", "cp1252"):
        said = 0.0
        for word in re.findall(r"[^\W\d_]+", data[:65536].decode(encoding, errors="replace")):
            past = [ch for ch in word if ord(ch) > 127]
            if encoding == "cp1252":
                said += len(past) if len(past) < len(word) else 0
            elif len(past) == len(word) and (len(word) > 1 or encoding == "cp1251") and RUSSIAN.issuperset(word):
                usual = word.islower() or word.isupper() or word.istitle()
                said += sum(1.0 if ch in OFTEN else 0.25 for ch in word) * (1.0 if usual else 0.3)
        if said > score:
            best, score = encoding, said
    return best


def is_photo(data: bytes) -> bool:
    """HEIC (an iPhone's photograph) or AVIF: a picture no service and no model's server takes."""
    return data[4:8] == b"ftyp" and data[8:12] in PHOTOS


def look(name: str, data: bytes) -> str:
    """What becomes of a file, for the window's row before the message goes: "" - it goes whole, "cut" - its first
    TEXT_CHARS characters; or why the hub will not take it - "empty", "photo" (HEIC, AVIF), "word" (not read),
    "unknown" (no text and no picture, or a presentation that is not read), "blank" (no text in it). A PDF's pages
    are read by the hub alone."""
    if not data:
        return "empty"
    kind = documents.kind_of(name, data)
    if picture_type(data) or kind == "pdf":
        return ""
    if is_photo(data):
        return "photo"
    if kind:
        try:
            text: str | None = documents.read(name, data).text()  # type: ignore[union-attr] - it is a document
        except documents.DocumentError:
            return "word" if kind == "docx" else "unknown"
    else:
        text = decode_text(data)
    if text is None:
        return "unknown"
    return "blank" if not text.strip() else "cut" if len(text) > TEXT_CHARS else ""


def _controls(text: str) -> int:
    return sum(1 for ch in text[:8192] if ord(ch) < 32 and ch not in "\r\n\t\f")


Reader = Callable[[str, bytes], documents.Document | None]  # what reads a document out of a file's name and bytes


def blocks(folder: Path, items: list[dict[str, Any]], service: Takes | None = None,
           read: Reader = documents.read, scans: bool = False) -> list[dict[str, Any]]:  # fmt: skip
    """The message's blocks for the files sent with it ({name, data (base64)}): pictures by reference, text read
    out. Raises AttachmentError with what is wrong, before anything is kept. `service`: what the model's cloud
    service takes of pictures - one it would refuse is refused here, in words that say what to do. `read`: what
    reads a document - the hub's keeps its pages in the database, and reads a file once (`documents.Library`).
    `scans` (71.5): the chat can read a scan - a PDF with no text in it is taken, its block marked `scan`."""
    if len(items) > MAX_FILES:
        raise AttachmentError(tr("не больше {count} файлов в одном сообщении", count=MAX_FILES))
    decoded = []
    total = 0
    unnamed = tr("файл")
    for item in items:
        name = " ".join(str(item.get("name") or unnamed).split())[:200] or unnamed
        if item.get("path"):  # (71.7) read where it lies: not carried in the message, so not counted with those
            decoded.append((name, _from_path(name, Path(str(item["path"])))))
            continue
        try:
            data = base64.b64decode(str(item.get("data") or ""), validate=True)
        except binascii.Error, ValueError:
            raise AttachmentError(tr("«{name}»: файл пришёл повреждённым", name=name)) from None
        if not data:
            raise AttachmentError(tr("«{name}»: файл пустой", name=name))
        if len(data) > MAX_BYTES:
            raise AttachmentError(tr("«{name}»: больше {size} МБ", name=name, size=MAX_BYTES // (1024 * 1024)))
        total += len(data)
        decoded.append((name, data))
    if total > MAX_TOTAL:
        raise AttachmentError(tr("вместе файлы больше {size} МБ", size=MAX_TOTAL // (1024 * 1024)))
    if service is not None:
        pictures = [(name, data) for name, data in decoded if picture_type(data)]
        for name, data in pictures:
            if len(data) > service.picture:
                raise AttachmentError(tr("«{name}»: картинка слишком большая для облачной модели — уменьшите её до "
                                         "{size} МБ или отправьте локальной модели", name=name,
                                         size=service.picture // 1_000_000))  # fmt: skip
            if (picture_side(data) or 0) > SIDE:
                raise AttachmentError(tr("«{name}»: сторона картинки длиннее {side} точек — облачная модель такую не "
                                         "примет, уменьшите её", name=name, side=SIDE))  # fmt: skip
        if sum(len(data) for _name, data in pictures) > service.request:
            raise AttachmentError(tr("картинки этого сообщения вместе больше {size} МБ — облачная модель столько не "
                                     "примет: отправьте их по частям или уменьшите",
                                     size=service.request // 1_000_000))  # fmt: skip
    out = []
    for name, data in decoded:
        kind = picture_type(data)
        if kind:
            out.append(
                {"type": "image", "name": name, "media_type": kind, "size": len(data), "blob": keep(folder, data)}
            )
            continue
        if is_photo(data):
            raise AttachmentError(tr("«{name}»: снимок в формате HEIC или AVIF — модели такой не читают, сохраните его "
                                     "как JPEG", name=name))  # fmt: skip
        parts: dict[str, Any] = {}
        try:
            document = read(name, data)
        except documents.DocumentError as exc:
            raise AttachmentError(str(exc)) from None
        if document is not None:
            text, source = document.text(), document.kind
            if document.unit:  # its pages or slides are marked in the text
                parts = {"pages": len(document.pages), "unit": document.unit}
            if len(text) > 2 * documents.MAP_CHARS:  # long: its map, for a model it would not fit in (`as_text`)
                parts |= {"chars": len(text), "map": clean(documents.chart(document))}
            empty = [page.number for page in document.pages if not page.text] if document.kind == "pdf" else []
            if empty and text.strip():  # (71.5) scanned pages among pages of text: said to a chat that can read them
                parts["unread"] = documents.ranges(empty)
        else:
            text, source = decode_text(data), "text"
            if text is None:
                raise AttachmentError(tr("«{name}»: не текст и не картинка — такие файлы модель не прочтёт", name=name))
        if not text.strip() and document is not None and document.kind == "pdf" and document.pages:
            if not scans:
                raise AttachmentError(tr("«{name}»: это скан — его страницы картинки, а не текст. В этом чате "
                                         "прочитать их нечем: начните новый чат", name=name))  # fmt: skip
            out.append({"type": "file", "name": name, "size": len(data), "source": source, "blob": keep(folder, data),
                        "text": "", "cut": False, "scan": True, **parts})  # fmt: skip
            continue
        if not text.strip():
            raise AttachmentError(tr("«{name}»: в файле нет текста", name=name))
        cut = len(text) > TEXT_CHARS
        out.append({"type": "file", "name": name, "size": len(data), "source": source, "blob": keep(folder, data),
                    "text": clean(text[:TEXT_CHARS]), "cut": cut, **parts})  # fmt: skip
    return out


# (the live check of 71.8) a small model took the map for the whole document - «that product is not in the
# data» - and never searched: what is not here is said before the map and after it
MAPPED = ("This document is too long to be sent whole ({size}): only its contents and its beginning are below - the "
          "rest is NOT here. It is kept with the chat: find what you need with doc_search (the {unit}s that hold given "
          "words), read {unit}s by their numbers with doc_read, and name the {unit} you answer from. Never say that "
          "something is not in this document before you have searched it.")  # fmt: skip
MAP_END = "[… the rest of the document is not shown here: find it with doc_search]"


SCANNED = ("This document is a scan: its {pages} pages are pictures, not text. Read pages with doc_read - they are "
           "read off their pictures, a few in one call, which takes a while: ask for the pages you need, and read on "
           "before you say that something is not in the document. doc_search finds words only on the pages read "
           "before.")  # fmt: skip
NO_TOOLS = "(a scan: its pages are pictures, and this chat has no tools to read them)"
# (71.8) a model passed over this note when it stood after the text: it stands before it now, with the pages named
UNREAD = ("({pages} of this document {are} scanned, not read yet - {their} text is not below. Read {them} with "
          "doc_read before you say that something is not in this document.)")  # fmt: skip


def _from_path(name: str, path: Path) -> bytes:
    """A file's bytes, read where it lies (71.7): a document - known by its first bytes and its name - of up to
    DOC_BYTES, any other file of MAX_BYTES, as one that comes inside the message. Raises AttachmentError."""
    try:
        with path.open("rb") as file:
            head = file.read(8)
            limit = DOC_BYTES if documents.kind_of(name, head) else MAX_BYTES
            data = head + file.read(limit + 1 - len(head))
    except OSError as exc:
        raise AttachmentError(tr("«{name}»: файл не прочитался ({error})", name=name,
                                 error=exc.strerror or type(exc).__name__)) from None  # fmt: skip
    if not data:
        raise AttachmentError(tr("«{name}»: файл пустой", name=name))
    if len(data) > limit:
        raise AttachmentError(tr("«{name}»: больше {size} МБ", name=name, size=limit // (1024 * 1024)))
    return data


def as_text(block: dict[str, Any], room: int | None = None) -> str:
    """A file block as the model reads it. A document read part by part says how many parts it has: its text holds
    their marks. A block of before 71.1 has neither and reads as it did - a chat's earlier requests do not change.
    `room` (71.3): the characters of one file the model takes whole - a longer document that has a map goes as the
    map, and the model reads its pages with its tools; None - whole, as it was (a chat without those tools)."""
    parts = f' {block["unit"]}s="{block["pages"]}"' if block.get("unit") and block.get("pages") else ""
    if block.get("scan"):  # (71.5) nothing to send but how to read it
        said = SCANNED.format(pages=block.get("pages")) if room is not None else NO_TOOLS
        return f'<attachment name="{block["name"]}"{parts} shown="scan">\n{said}\n</attachment>'
    chars = int(block.get("chars") or 0)
    unread = str(block.get("unread") or "")
    many = "," in unread or "-" in unread
    head = (UNREAD.format(pages=f"Pages {unread}" if many else f"Page {unread}", are="are" if many else "is",
                          their="their" if many else "its", them="them" if many else "it") + "\n"
            if room is not None and unread else "")  # fmt: skip
    if room is not None and block.get("map") and chars > max(room, 2 * documents.MAP_CHARS):
        unit = block.get("unit") or "part"
        said = MAPPED.format(size=f"{block.get('pages')} {unit}s, {chars} characters", unit=unit)
        return (f'<attachment name="{block["name"]}"{parts} shown="map">\n{head}{said}\n\n{block["map"]}\n{MAP_END}\n'
                "</attachment>")  # fmt: skip
    cut = f' cut="first {TEXT_CHARS} characters"' if block.get("cut") else ""
    text = block.get("text", "").rstrip(chr(10))
    return f'<attachment name="{block["name"]}"{parts}{cut}>\n{head}{text}\n</attachment>'


def prompt_text(content: list[dict[str, Any]], room: int | None = None) -> str:
    """A user message's text for the model: what was typed, then the files' text - a document longer than `room`
    as its map (`as_text`)."""
    typed = "".join(b.get("text", "") for b in content if b.get("type") == "text")
    files = [as_text(b, room) for b in content if b.get("type") == "file"]
    pictures = [b["name"] for b in content if b.get("type") == "image"]
    note = f"[pictures attached: {', '.join(pictures)}]" if pictures else ""
    return "\n\n".join(p for p in (typed, *files, note) if p)


def images(folder: Path | None, content: list[dict[str, Any]]) -> list[dict[str, str]]:
    """The message's pictures for the request: [{media_type, data (base64)}] - those still kept."""
    out = []
    for block in content:
        if block.get("type") != "image" or folder is None:
            continue
        data = load(folder, str(block.get("blob") or ""))
        if data is not None:
            out.append({"media_type": block["media_type"], "data": base64.b64encode(data).decode("ascii")})
    return out


def has_images(content: list[dict[str, Any]]) -> bool:
    return any(b.get("type") == "image" for b in content)


LARGE = ("(not shown to you - {count} of the {of} pictures sent with this message: too large for this model's "
         "service; the user can send a smaller copy)")  # fmt: skip
EARLIER = ("(not shown to you any more - {count} of the {of} pictures sent with this message: they are from earlier "
           "in the chat, and a request holds only its latest pictures)")  # fmt: skip


def within(service: Takes | None, prompt: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """`prompt` with the pictures `service` takes: none larger than it takes one, none with a side over SIDE, and
    of the others the chat's latest - as many as a request holds together, and no more than MANY once one of them
    is wider than MANY_SIDE. Nothing is left out while the service takes them all: a request that changes loses the
    service's cache of it. A word to the model stands where pictures are left out. An entry that loses a picture is
    copied, not changed."""
    if service is None:
        return prompt
    every = [picture for entry in prompt for picture in entry.get("images") or ()]
    facts = {id(picture): _facts(picture) for picture in every}  # the bytes of its file, its longer side
    large = {key for key, (size, side) in facts.items() if size > service.picture or side > SIDE}
    latest, room = [], service.request
    for picture in reversed(every):  # from the chat's end: once one does not fit, nothing before it goes either
        if id(picture) in large:
            continue
        size = facts[id(picture)][0]
        if size > room:
            break
        room -= size
        latest.append(picture)
    if len(latest) > MANY and any(facts[id(picture)][1] > MANY_SIDE for picture in latest):
        latest = latest[:MANY]
    if len(latest) == len(every):
        return prompt
    shown = {id(picture) for picture in latest}
    out = []
    for entry in prompt:
        pictures = entry.get("images") or []
        kept = [p for p in pictures if id(p) in shown]
        if len(kept) < len(pictures):
            too_large = sum(id(p) in large for p in pictures)
            notes = [LARGE.format(count=too_large, of=len(pictures)) if too_large else "",
                     EARLIER.format(count=len(pictures) - len(kept) - too_large, of=len(pictures))
                     if len(pictures) - len(kept) > too_large else ""]  # fmt: skip
            entry = {k: v for k, v in entry.items() if k != "images"}
            entry["content"] = "\n\n".join(filter(None, [entry.get("content") or "", *notes]))
            if kept:
                entry["images"] = kept
        out.append(entry)
    return out


def _facts(picture: dict[str, str]) -> tuple[int, int]:
    """Of a request's picture ({media_type, data (base64)}): the bytes of its file and its longer side in dots - 0
    when the file's start does not say it."""
    data = picture["data"]
    size = len(data) * 3 // 4 - data[-2:].count("=")
    try:
        head = base64.b64decode(data[:64])
        if head.startswith(b"\xff\xd8"):  # a JPEG says its size after the camera's own records
            head = base64.b64decode(data[: HEAD // 3 * 4])
    except binascii.Error, ValueError:
        return size, 0
    return size, picture_side(head) or 0
