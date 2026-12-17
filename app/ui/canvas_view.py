"""(72.3) A place's canvas: the document beside its chat (hub/canvas.py) - the panel's state, the text being changed,
a selection being rewritten, the versions.

Each place (`ChatPane`) has one, as it has its goal's view: two chats side by side - two canvases. The panel stands
beside the conversation where the area is wide enough (ChatArea.qml), else it is a tab «Беседа | Холст». The chat's
canvases are listed, the last changed first; the one shown is read whole.

The text is changed by hand in the panel: a pause after typing saves it as a version (72.4), from the version it was
read at - another window or the model changed it meanwhile: «Текст уже изменился — перечитайте», and what was typed
stays in the field until the person reads the canvas again. A selection is rewritten by the chat's model (72.5): its
replacement is shown with «Принять» / «Отклонить», nothing changes before «Принять». The versions are listed, two of
them compared, one brought back (72.6) - as a new version.

QML gets lists and words only (66.7в: a QObject handed out by a slot crashed the window)."""

from __future__ import annotations

import csv
import difflib
import hashlib
import io
import re
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QByteArray, QObject, QRectF, QSize, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QImage, QPainter
from PySide6.QtQuick import QQuickImageProvider
from PySide6.QtSvg import QSvgRenderer

from common.i18n import N_, tr

from . import made_files, rows

if TYPE_CHECKING:
    from .chat_pane import ChatPane
    from .controller import Controller

SAVE_PAUSE_MS = 1500  # a hand's pause: what was typed is a version
TABLE_ROWS = 20_000  # (72.8) rows of a table drawn at most: a longer one is edited as text
WHO = {"person": N_("вы"), "model": N_("модель"), "rewrite": N_("правка модели"), "restore": N_("возврат")}
DIFF_LINES = 4000  # lines of a comparison shown at most


def utf16_index(text: str, position: int) -> int:
    """A place in `text` as QML counts it (UTF-16 units) - as Python counts it (characters)."""
    if position <= 0:
        return 0
    encoded = text.encode("utf-16-le")
    return len(encoded[: position * 2].decode("utf-16-le", errors="ignore"))


# (72.9) a drawing: what is drawn of it, never what it would run or fetch
SVG_DROPPED = re.compile(r"<(script|foreignObject|iframe|object|embed)\b.*?(</\1\s*>|/>)", re.I | re.S)
SVG_HANDLERS = re.compile(r"\s+on[a-z]+\s*=\s*(\"[^\"]*\"|'[^']*')", re.I)
SVG_LINKS = re.compile(r"\s+(?:xlink:)?href\s*=\s*(\"(?!#|data:image/)[^\"]*\"|'(?!#|data:image/)[^']*')", re.I)
SVG_STYLE_URLS = re.compile(r"url\(\s*['\"]?(?!#)[^)'\"]*['\"]?\s*\)|@import[^;]*;", re.I)
SVGS: dict[str, bytes] = {}  # the drawings shown, cleaned, by their key - and (72.10) pages' pictures (PNG)
PNG = b"\x89PNG\r\n\x1a\n"


def clean_svg(text: str) -> str:
    """(72.9) A drawing with nothing that runs or fetches: no scripts, no foreign content, no handlers, no link out of
    it (a link inside it - «#id» - and an image written into it stay), no style that fetches."""
    for pattern in (SVG_DROPPED, SVG_HANDLERS, SVG_LINKS, SVG_STYLE_URLS):
        text = pattern.sub("", text)
    return text


class CanvasSvgProvider(QQuickImageProvider):
    """`image://canvassvg/<key>` - a drawing of a canvas, cleaned (`clean_svg`), drawn by QtSvg at the size asked."""

    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image)

    def requestImage(self, key: str, size: QSize, requested: QSize) -> QImage:
        data = SVGS.get(key.partition("?")[0], b"")
        if data.startswith(PNG):  # (72.10) a page's picture, as Edge drew it
            return QImage.fromData(data, "PNG")
        renderer = QSvgRenderer(QByteArray(data))
        natural = renderer.defaultSize() if renderer.isValid() else QSize(16, 16)
        width = requested.width() if requested.width() > 0 else max(16, natural.width())
        height = requested.height() if requested.height() > 0 else max(16, natural.height())
        image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        if renderer.isValid():
            renderer.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
            painter = QPainter(image)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            renderer.render(painter, QRectF(0, 0, width, height))
            painter.end()
        return image


def table_of(text: str) -> tuple[list[list[str]], str]:
    """(72.8) A CSV table's rows - all of the same length - and its delimiter (a comma, a semicolon, a tab: as its
    first lines show)."""
    sample = text[:4096]
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter if sample.strip() else ","
    except csv.Error:
        delimiter = ","
    found = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    width = max((len(r) for r in found), default=0)
    return [r + [""] * (width - len(r)) for r in found], delimiter


def table_text(table: list[list[str]], delimiter: str) -> str:
    out = io.StringIO()
    csv.writer(out, delimiter=delimiter, lineterminator="\n").writerows(table)
    return out.getvalue()


def diff_lines(before: str, after: str) -> list[dict[str, str]]:
    """Two texts compared line by line, for the panel: each line with its mark (+ new, - gone, " " the same; "@" - the
    lines between that are the same and not shown)."""
    out: list[dict[str, str]] = []
    for line in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=2):
        if line.startswith(("---", "+++")):
            continue
        mark = line[:1] if line[:1] in "+-@ " else " "
        out.append({"mark": mark, "text": line[1:] if mark != "@" else "…"})
        if len(out) >= DIFF_LINES:
            out.append({"mark": "@", "text": tr("… дальше разница не показана")})
            break
    return out


class CanvasView(QObject):
    changed = Signal()  # the panel, the canvas shown, its state
    textReplaced = Signal()  # the text came anew (read again, another window, the model): the field takes it
    tableChanged = Signal()  # (72.8) a table's cells: not with every word of the panel - a thousand rows go over

    def __init__(self, app: Controller, pane: ChatPane):
        super().__init__(pane)
        self.app = app
        self.pane = pane
        self._conversation = ""
        self._list: list[dict[str, Any]] = []  # the chat's canvases, the last changed first (no text)
        self._canvas: dict[str, Any] = {}  # the one shown, its text as the hub has it
        self._text = ""  # what the field holds: a hand's edit not saved yet goes before the hub's
        self._opened: set[str] = set()  # the chats whose panel is open
        self._tab = "chat"  # a narrow area: "chat" or "canvas"
        self._preview = False
        self._error = ""
        self._stale = False  # the last save was refused: another version is live - «Перечитать»
        self._busy = False
        self._pending: dict[str, Any] = {}  # a rewrite to take: {replacement, start, end, instruction, model, base}
        self._versions: list[dict[str, Any]] = []
        self._versions_open = False
        self._compare: dict[str, Any] = {}  # {a, b, lines}
        self._asked = 0
        self._picture = ""  # (72.10) a page's picture: its key in SVGS; "" - none yet
        self._picture_of = (0, "")  # the version and the canvas it is of
        self._saver = QTimer(self)
        self._saver.setSingleShot(True)
        self._saver.setInterval(SAVE_PAUSE_MS)
        self._saver.timeout.connect(self.saveNow)
        self.textReplaced.connect(self.tableChanged)  # a text come anew: its table too

    # ---------- what QML reads ----------

    @Property(bool, notify=changed)
    def shown(self) -> bool:
        return bool(self._conversation) and self._conversation in self._opened

    @Property(str, notify=changed)
    def tab(self) -> str:
        return self._tab

    @Property(bool, notify=changed)
    def preview(self) -> bool:
        return self._preview

    @Property(bool, notify=changed)
    def hasCanvas(self) -> bool:
        return bool(self._canvas)

    @Property(str, notify=changed)
    def canvasId(self) -> str:
        return str(self._canvas.get("id") or "")

    @Property(str, notify=changed)
    def title(self) -> str:
        return str(self._canvas.get("title") or "")

    # ---------- (73.6) the canvas as a file ----------

    @Property(list, notify=changed)
    def exportKinds(self) -> list:
        """What «Скачать как…» offers: a document - Word, PDF, Markdown; a table - Excel first; a drawing and a page
        none (their text is there to copy)."""
        kinds = {"docx": tr("Документ Word"), "pdf": tr("PDF"), "md": tr("Markdown"), "xlsx": tr("Таблица Excel")}
        order = {"text": ("docx", "pdf", "md"), "table": ("xlsx", "docx", "pdf", "md")}.get(self.kind, ())
        return [{"id": k, "icon": "file", "name": kinds[k]} for k in order]

    @Slot(str, result=str)
    def exportTarget(self, kind: str) -> str:
        name = re.sub(r'[<>:"/\\|?*]', "_", self.title or tr("Холст")).strip(" .") or tr("Холст")
        return made_files.save_target(f"{name}.{kind}")

    @Slot(str, str)
    def exportAs(self, kind: str, url: str) -> None:
        """«Скачать как…»: the hub writes the canvas's live text as a file (kept in the chat's folder), then a copy
        goes where the person chose. Text typed and not yet saved goes first."""
        canvas_id, chat = self.canvasId, self._conversation
        if not canvas_id or not url:
            return

        def written(found: dict[str, Any]) -> None:
            name = (found.get("file") or {}).get("name", "")
            if name:
                made_files.save_copy(self.app, chat, name, url)

        def ask() -> None:
            self.app._call(lambda: self.app.client.export_canvas(canvas_id, kind), written,
                           lambda e: self.app.show_error(tr("Файл не сделан: {error}", error=e)))  # fmt: skip

        self._when_saved(ask)

    def _when_saved(self, then, tries: int = 80) -> None:
        """(73.6) `then` once what was typed is in the hub - the hub writes the file from what it has: after a save
        under way (a cell's is at once), else after one made now. A save refused - words, no file."""
        if self._busy and tries > 0:
            QTimer.singleShot(125, lambda: self._when_saved(then, tries - 1))
            return
        if self._stale:
            self._say(tr("Файл не сделан: текст холста не сохранён — перечитайте его"))
            return
        if self._canvas and self._text != self._canvas.get("content", ""):
            self._after_save(then)
            return
        then()

    @Property(str, notify=changed)
    def kind(self) -> str:
        return str(self._canvas.get("kind") or "text")

    @Property(int, notify=changed)
    def version(self) -> int:
        return int(self._canvas.get("version") or 0)

    @Property(str, notify=textReplaced)
    def text(self) -> str:
        """The text to put in the field when it comes anew - not bound while typing (the field keeps its cursor)."""
        return self._text

    @Property(str, notify=tableChanged)
    def svgUrl(self) -> str:
        """(72.9) A drawing as the panel shows it - cleaned; "" - not a drawing."""
        if self.kind != "svg" or not self._text.strip():
            return ""
        data = clean_svg(self._text).encode("utf-8")
        key = hashlib.sha1(data).hexdigest()[:16]
        SVGS[key] = data
        return f"image://canvassvg/{key}"

    @Property(str, notify=changed)
    def pictureUrl(self) -> str:
        """(72.10) A page's picture, as Edge drew it; "" - not taken yet."""
        return f"image://canvassvg/{self._picture}" if self._picture else ""

    @Slot()
    def snap(self) -> None:
        """(72.10) A page's picture asked of the hub: Edge without a window and without the internet."""
        if self.kind != "html" or not self._canvas:
            return
        self.saveNow()
        canvas_id, version = self._canvas["id"], self.version

        def shown(data: bytes) -> None:
            if canvas_id == self.canvasId:
                key = "page-" + hashlib.sha1(data).hexdigest()[:16]
                SVGS[key] = data
                self._picture, self._picture_of = key, (version, canvas_id)

        self._run(lambda: self.app.client.canvas_snapshot(canvas_id), shown)

    @Slot()
    def openInBrowser(self) -> None:
        """(72.10) The page in the person's browser - with the internet: asked first."""
        if not self._canvas:
            return
        text, title = self._text, self.title

        def decide(yes: bool) -> None:
            if not yes:
                return
            import tempfile
            from pathlib import Path

            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices

            folder = Path(tempfile.gettempdir()) / "AFO-canvas"
            folder.mkdir(parents=True, exist_ok=True)
            page = folder / f"{self.canvasId or 'page'}.html"
            page.write_bytes(text.encode("utf-8"))
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(page)))

        warning = tr("Страница откроется в браузере с интернетом: её скрипты будут работать, и она сможет обращаться в "
                     "сеть. Снимок в холсте сделан без интернета.")  # fmt: skip
        self.app._ask(tr("Открыть «{title}» в браузере?", title=title), warning, tr("Открыть"), decide)

    @Property(list, notify=tableChanged)
    def tableRows(self) -> list:
        """(72.8) A table's rows of cells, the first its head; [] - not a table, or too long to draw."""
        if self.kind != "table":
            return []
        rows_, _delimiter = table_of(self._text)
        return rows_ if len(rows_) <= TABLE_ROWS else []

    @Property(int, notify=tableChanged)
    def tableColumns(self) -> int:
        rows_ = self.tableRows
        return len(rows_[0]) if rows_ else 0

    @Slot(int, int, str)
    def setCell(self, row: int, column: int, value: str) -> None:
        """(72.8) A cell changed: the table is a new version at once - a cell is a step, not typing."""
        table, delimiter = table_of(self._text)
        if not (0 <= row < len(table) and 0 <= column < (len(table[0]) if table else 0)) or table[row][column] == value:
            return
        table[row][column] = value
        self._text = table_text(table, delimiter)
        self.tableChanged.emit()
        self.saveNow()

    @Slot()
    def addRow(self) -> None:
        table, delimiter = table_of(self._text)
        table.append([""] * (len(table[0]) if table else 1))
        self._text = table_text(table, delimiter)
        self.tableChanged.emit()
        self.saveNow()

    @Property(list, notify=changed)
    def segments(self) -> list:
        """«Просмотр»: the text as an answer is drawn."""
        return rows.segments(self._text) if self._preview and self.kind == "text" else []

    @Property(list, notify=changed)
    def canvases(self) -> list:
        current = self.canvasId
        # the open one marked as the window's other menus mark it: its row lit, the check on the right (Д16.5)
        return [{"id": c["id"], "name": c["title"], "icon": "file", "selected": c["id"] == current} for c in self._list]

    @Property(str, notify=changed)
    def status(self) -> str:
        """Under the title: the version, and whether what was typed is in the hub yet."""
        if not self._canvas:
            return ""
        if self._saver.isActive() or self._text != self._canvas.get("content", ""):
            return tr("версия {number} · не сохранено", number=self.version)
        return tr("версия {number}", number=self.version)

    @Property(str, notify=changed)
    def error(self) -> str:
        return self._error

    @Property(bool, notify=changed)
    def stale(self) -> bool:
        return self._stale

    @Property(bool, notify=changed)
    def busy(self) -> bool:
        return self._busy

    @Property(bool, notify=changed)
    def pending(self) -> bool:
        return bool(self._pending)

    @Property(list, notify=changed)
    def pendingLines(self) -> list:
        """The rewrite to take: the selection and its replacement, compared."""
        if not self._pending:
            return []
        return diff_lines(self._pending["selected"], self._pending["replacement"]) or [
            {"mark": " ", "text": tr("(модель вернула тот же текст)")}]  # fmt: skip

    @Property(str, notify=changed)
    def pendingNote(self) -> str:
        if not self._pending:
            return ""
        model = self.app.models.get(self._pending.get("model") or "") or {}
        return tr("«{instruction}» — {model}", instruction=self._pending["instruction"],
                  model=model.get("name") or self._pending.get("model") or "")  # fmt: skip

    @Property(bool, notify=changed)
    def versionsOpen(self) -> bool:
        return self._versions_open

    @Property(list, notify=changed)
    def versions(self) -> list:
        out = []
        for v in self._versions:
            who = tr(WHO.get(v["by"], v["by"]))
            note = f" · {v['note']}" if v.get("note") else ""
            when = str(v.get("created_at") or "")[11:16]
            out.append({"number": v["number"], "label": tr("Версия {number}", number=v["number"]),
                        "note": f"{who}{note} · {when}".strip(" ·"), "live": v["number"] == self.version})  # fmt: skip
        return out

    @Property(list, notify=changed)
    def compareLines(self) -> list:
        return self._compare.get("lines") or []

    @Property(str, notify=changed)
    def compareTitle(self) -> str:
        if not self._compare:
            return ""
        return tr("Версия {a} → версия {b}", a=self._compare["a"], b=self._compare["b"])

    # ---------- the panel ----------

    @Slot()
    def open(self) -> None:
        if self._conversation:
            self._opened.add(self._conversation)
            self._tab = "canvas"
            self.changed.emit()

    @Slot()
    def close(self) -> None:
        self.saveNow()
        self._opened.discard(self._conversation)
        self._tab = "chat"
        self.changed.emit()

    @Slot()
    def toggle(self) -> None:
        self.close() if self.shown else self.open()

    @Slot(str)
    def showTab(self, name: str) -> None:
        self._tab = "canvas" if name == "canvas" else "chat"
        self.changed.emit()

    @Slot(bool)
    def setPreview(self, on: bool) -> None:
        self.saveNow()
        self._preview = bool(on)
        self.changed.emit()
        if self._preview and self.kind == "html" and self._picture_of != (self.version, self.canvasId):
            self.snap()  # (72.10) a page: its picture as it is now

    # ---------- the chat's canvases ----------

    def load(self) -> None:
        """Another chat is open: its canvases - the last changed shown."""
        self._saver.stop()
        cid = self.pane.current or ""
        self._asked += 1
        asked = self._asked
        self._conversation, self._list, self._canvas, self._text = cid, [], {}, ""
        self._pending, self._versions, self._versions_open, self._compare = {}, [], False, {}
        self._error, self._stale, self._tab = "", False, "chat"
        self.changed.emit()
        self.textReplaced.emit()
        self.tableChanged.emit()
        if not cid or self.app.client is None:
            return

        def shown(found: dict[str, Any]) -> None:
            if asked != self._asked:
                return
            self._list = found.get("canvases") or []
            if self._list:
                self._read(self._list[0]["id"])
            self.changed.emit()

        self.app._call(lambda: self.app.client.canvases(cid), shown, lambda _e: None)

    def _read(self, canvas_id: str, *, keep_typed: bool = False) -> None:
        asked = self._asked

        def shown(found: dict[str, Any]) -> None:
            if asked != self._asked or found.get("conversation_id") != self._conversation:
                return
            self._canvas = found
            if not keep_typed:
                self._text = found.get("content") or ""
                self._stale = False
                self.textReplaced.emit()
            self.changed.emit()

        self.app._call(lambda: self.app.client.canvas(canvas_id), shown, self._failed)

    def _relist(self) -> None:
        cid, asked = self._conversation, self._asked

        def shown(found: dict[str, Any]) -> None:
            if asked == self._asked:
                self._list = found.get("canvases") or []
                self.changed.emit()

        if cid and self.app.client is not None:
            self.app._call(lambda: self.app.client.canvases(cid), shown, lambda _e: None)

    @Slot(str)
    def choose(self, canvas_id: str) -> None:
        if canvas_id and canvas_id != self.canvasId:
            self.saveNow()
            self._pending, self._versions_open, self._compare = {}, False, {}
            self._read(canvas_id)

    @Slot()
    def create(self) -> None:
        """A new empty canvas for the chat."""
        self._made(tr("# Новый документ\n\n"), tr("Новый документ"))

    @Slot(str)
    def fromAnswer(self, markdown: str) -> None:
        """(72.4) «В холст»: an answer becomes a canvas of its chat, the panel opens with it - any chat, any model."""
        if markdown.strip():
            self._made(markdown, "")

    def _made(self, content: str, title: str) -> None:
        cid = self._conversation
        if not cid or self.app.client is None:
            self._say(tr("Сначала отправьте сообщение: холст принадлежит чату"))
            return
        self.saveNow()

        def done(found: dict[str, Any]) -> None:
            if found.get("conversation_id") != self._conversation:
                return
            self._canvas, self._text, self._preview = found, found.get("content") or "", False
            self._pending, self._versions_open, self._compare, self._stale = {}, False, {}, False
            self._opened.add(cid)
            self._tab = "canvas"
            self.textReplaced.emit()
            self._relist()

        self._run(lambda: self.app.client.create_canvas(cid, content, title), done)

    # ---------- a hand's changes (72.4) ----------

    @Slot(str)
    def edited(self, text: str) -> None:
        """The field's text as the person typed it: saved after a pause."""
        if text == self._text:
            return
        self._text = text
        if self._canvas:
            self._saver.start()
        self.changed.emit()

    @Slot()
    def saveNow(self) -> None:
        self._saver.stop()
        if not self._canvas or self._text == self._canvas.get("content", "") or self._stale:
            return
        canvas_id, text, base = self._canvas["id"], self._text, self.version

        def saved(found: dict[str, Any]) -> None:
            if found.get("id") == self.canvasId:
                self._canvas = found
                self._relist()

        self._run(lambda: self.app.client.save_canvas(canvas_id, text, base), saved)

    @Slot()
    def reread(self) -> None:
        """«Перечитать»: the canvas as the hub has it - what was typed and not saved goes."""
        if self._canvas:
            self._stale, self._error = False, ""
            self._read(self._canvas["id"])

    # ---------- a selection rewritten (72.5) ----------

    @Slot(int, int, str)
    def rewrite(self, start16: int, end16: int, instruction: str) -> None:
        """The selection [start16, end16) of the field (QML's places) rewritten by the chat's model as asked."""
        instruction = " ".join(instruction.split())
        if not self._canvas or not instruction:
            return
        start, end = utf16_index(self._text, start16), utf16_index(self._text, end16)
        if start >= end:
            self._say(tr("Выделите кусок текста, который изменить"))
            return
        if self._text != self._canvas.get("content", ""):  # what was typed goes first: the hub rewrites what it has
            self._after_save(lambda: self._ask_rewrite(start, end, instruction))
            return
        self._ask_rewrite(start, end, instruction)

    def _after_save(self, then) -> None:
        canvas_id, text, base = self._canvas["id"], self._text, self.version
        self._saver.stop()

        def saved(found: dict[str, Any]) -> None:
            self._canvas = found
            then()

        self._run(lambda: self.app.client.save_canvas(canvas_id, text, base), saved)

    def _ask_rewrite(self, start: int, end: int, instruction: str) -> None:
        canvas_id, base, text = self._canvas["id"], self.version, self._canvas.get("content", "")
        selected, model = text[start:end], self.pane.modelId

        def asked(found: dict[str, Any]) -> None:
            if canvas_id == self.canvasId and found.get("base") == self.version:
                self._pending = {**found, "selected": selected, "instruction": instruction}

        self._run(lambda: self.app.client.rewrite_canvas(canvas_id, start, end, selected, instruction, base, model),
                  asked)  # fmt: skip

    @Slot()
    def accept(self) -> None:
        if not self._pending or not self._canvas:
            return
        found, text = self._pending, self._canvas.get("content", "")
        if found.get("base") != self.version or text[found["start"] : found["end"]] != found["selected"]:
            self._pending = {}
            self._stale = True
            self._say(tr("Текст уже изменился — перечитайте"))
            return
        new = text[: found["start"]] + found["replacement"] + text[found["end"] :]
        canvas_id, base, note = self._canvas["id"], self.version, found["instruction"]

        def saved(made: dict[str, Any]) -> None:
            self._pending = {}
            if made.get("id") == self.canvasId:
                self._canvas, self._text = made, made.get("content") or ""
                self.textReplaced.emit()
                self._relist()

        self._run(lambda: self.app.client.save_canvas(canvas_id, new, base, note, "rewrite"), saved)

    @Slot()
    def decline(self) -> None:
        self._pending = {}
        self.changed.emit()

    # ---------- versions (72.6) ----------

    @Slot()
    def openVersions(self) -> None:
        if not self._canvas:
            return
        self.saveNow()
        canvas_id = self._canvas["id"]

        def shown(found: dict[str, Any]) -> None:
            if canvas_id == self.canvasId:
                self._versions, self._versions_open, self._compare = found.get("versions") or [], True, {}

        self._run(lambda: self.app.client.canvas_versions(canvas_id), shown)

    @Slot()
    def closeVersions(self) -> None:
        self._versions_open, self._compare = False, {}
        self.changed.emit()

    @Slot(int, int)
    def compare(self, a: int, b: int) -> None:
        """Version `a` against version `b` (0 - the text in the field)."""
        if not self._canvas:
            return
        canvas_id, live = self._canvas["id"], self._text

        def read_both() -> dict[str, Any]:
            first = self.app.client.canvas_version(canvas_id, a)["content"]
            second = live if not b else self.app.client.canvas_version(canvas_id, b)["content"]
            return {"a": a, "b": b or self.version, "lines": diff_lines(first, second)}

        def shown(found: dict[str, Any]) -> None:
            if canvas_id == self.canvasId:
                self._compare = found

        self._run(read_both, shown)

    @Slot(int)
    def restore(self, number: int) -> None:
        if not self._canvas:
            return
        canvas_id, base = self._canvas["id"], self.version

        def back(found: dict[str, Any]) -> None:
            if found.get("id") == self.canvasId:
                self._canvas, self._text, self._compare = found, found.get("content") or "", {}
                self.textReplaced.emit()
                self.openVersions()
                self._relist()

        self._run(lambda: self.app.client.restore_canvas(canvas_id, number, base), back)

    @Slot(str)
    def rename(self, title: str) -> None:
        if self._canvas and " ".join(title.split()):
            canvas_id = self._canvas["id"]
            self._run(lambda: self.app.client.rename_canvas(canvas_id, title), lambda found: self._renamed(found))

    def _renamed(self, found: dict[str, Any]) -> None:
        if found.get("id") == self.canvasId:
            self._canvas = {**self._canvas, "title": found.get("title") or self.title}
            self._relist()

    @Slot()
    def remove(self) -> None:
        if not self._canvas:
            return
        canvas_id, title = self._canvas["id"], self.title

        def decide(yes: bool) -> None:
            if yes:
                self._run(lambda: self.app.client.delete_canvas(canvas_id), lambda _r: self._gone(canvas_id))

        self.app._ask(tr("Удалить холст «{title}»?", title=title), tr("Его версии удалятся вместе с ним."),
                      tr("Удалить"), decide)  # fmt: skip

    def _gone(self, canvas_id: str) -> None:
        self._list = [c for c in self._list if c["id"] != canvas_id]
        if self.canvasId == canvas_id:
            self._canvas, self._text, self._pending, self._versions_open = {}, "", {}, False
            self.textReplaced.emit()
            if self._list:
                self._read(self._list[0]["id"])
        self.changed.emit()

    # ---------- the hub's word ----------

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        """canvas.changed / canvas.deleted: another window, the model, a save of this one - for this chat only."""
        if payload.get("conversation_id") != self._conversation or not self._conversation:
            return
        canvas_id = payload.get("canvas_id") or ""
        if kind == "canvas.deleted":
            self._gone(canvas_id)
            return
        self._relist()
        if canvas_id == self.canvasId:
            if int(payload.get("version") or 0) > self.version:  # not this window's own save
                typed = self._text != self._canvas.get("content", "")
                self._read(canvas_id, keep_typed=typed)  # what was typed stays; its save will be refused in words
        elif not self._canvas or payload.get("by") == "model":  # the model made or changed another: shown
            self._read(canvas_id)
            if payload.get("by") == "model":
                self._opened.add(self._conversation)
                self._tab = "canvas"

    # ---------- talking to the hub ----------

    def _run(self, call, done) -> None:
        self._busy, self._error = True, ""
        self.changed.emit()

        def ok(result: Any) -> None:
            self._busy = False
            done(result)
            self.changed.emit()

        self.app.call_or_fail(call, ok, self._failed)

    def _failed(self, error: Exception) -> None:
        self._busy = False
        if getattr(error, "code", None) == "stale":
            self._stale = True
        self._say(str(error))

    def _say(self, text: str) -> None:
        self._error = text
        self.changed.emit()
