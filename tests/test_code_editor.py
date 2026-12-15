"""The window's code editor (stage 14.2a, D47): a file's text edited where it is shown - the indent of the file kept
by Enter, Tab and Shift+Tab (each one undo step), Ctrl+S through the hub's save (14.1), «не сохранено», the file
changing on the disk while it is open, the question before unsaved edits are left - and in the real QML window. Its
colours (14.2b): the whole text lexed once off the window's thread, laid on line by line, the screen's first. Find
and replace (14.3). Tabs, the question before unsaved edits go, drafts and tabs restored after a crash, VS Code
(14.4). Completions and the way to a definition (14.5). The model's grey text (14.6). Its edit of the selection,
Ctrl+I (14.7)."""

import json
import re
import sys
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QGuiApplication as QApplication
from PySide6.QtGui import QKeyEvent, QTextCursor, QTextDocument

from app import palette
from app.ui import completions, editor, finder, ghost, highlighter
from common.paths import data_paths
from tests.test_ui import FILES, FakeClient, app, items_below, qapp, sha, wait_until  # noqa: F401 - the app and qapp fixtures


class Quick(QObject):
    """What CodeEditor.qml hands over (its TextEdit's textDocument), for a test without the window."""

    def __init__(self, document: QTextDocument):
        super().__init__()
        self._document = document

    def textDocument(self) -> QTextDocument:
        return self._document


def typed(document: QTextDocument, text: str, at: int | None = None) -> None:
    cursor = QTextCursor(document)
    cursor.setPosition(document.characterCount() - 1 if at is None else at)
    cursor.insertText(text)


APP, README = "p1:src/app.py", "p1:README.md"


class Tabs:
    """What ProjectView.qml does for each tab, without the window: a document of its own, attached as its CodeEditor
    would, taking the text it is given."""

    def __init__(self, view: editor.EditorView):
        self.view = view
        self.documents: dict[str, QTextDocument] = {}
        view.loaded.connect(lambda key, text: self.documents[key].setPlainText(text))
        view.tabs.rowsInserted.connect(self._added)

    def _added(self, _parent, first: int, last: int) -> None:
        for row in self.view.tabs.rows[first : last + 1]:
            document = QTextDocument(self.view)  # Qt deletes it before the tab's colours and the finder, as a
            document.documentLayout()  # TextEdit's; a TextEdit's has a layout: Qt sends contentsChange only then
            self.documents[row["key"]] = document
            self.view.attach(row["key"], Quick(document))

    def __getitem__(self, key: str) -> QTextDocument:
        return self.documents[key]


def shown(quick, name: str):
    """The visible item of this objectName in the window - one a Repeater made too (not a QObject child of it)."""
    found = [quick.window.contentItem()]
    while found:
        item = found.pop()
        if item.objectName() == name and item.isVisible():
            return item
        found.extend(item.childItems())
    return None


def test_the_files_own_indent_and_one_undo_step(qapp):  # noqa: F811
    assert editor.indent_unit("def f():\n    return 1\n") == "    "
    assert editor.indent_unit("a:\n  b:\n    c\n") == "  "
    assert editor.indent_unit("x {\n\ty\n}\n") == "\t" and editor.indent_unit("plain\ntext\n") == "    "
    assert editor.next_indent("    if x:", "    ") == "        " and editor.next_indent("    y = 1", "    ") == "    "
    assert editor.next_indent("\tcall(", "\t") == "\t\t"

    document = QTextDocument()
    document.setPlainText("def f():\n    return 1")
    end = len("def f():")
    assert editor.newline(document, end, end, "    ") == end + 5
    assert document.toPlainText() == "def f():\n    \n    return 1"
    document.undo()
    assert document.toPlainText() == "def f():\n    return 1"  # Enter and its indent: one step

    document.setPlainText("a\n\nb\n  c")
    assert editor.tab(document, 0, len("a\n\nb"), "  ", False) == (0, len("  a\n\n  b"))
    assert document.toPlainText() == "  a\n\n  b\n  c"  # the empty line stays empty
    document.undo()
    assert document.toPlainText() == "a\n\nb\n  c"
    editor.tab(document, len("a\n\nb\n"), len("a\n\nb\n  c"), "  ", True)  # Shift+Tab
    assert document.toPlainText() == "a\n\nb\nc"
    document.setPlainText("ab")
    assert editor.tab(document, 1, 1, "    ", False) == (4, 4) and document.toPlainText() == "a   b"  # the next stop
    assert editor.where(document, 3) == "Строка 1, столбец 4"

    assert editor.why_not({"text": "x", "encoding": "utf-8", "size": 1}) == ""
    assert editor.why_not({"text": "a\r\nb", "encoding": "cp1251", "size": 4}) == ""
    assert "1 МБ" in editor.why_not({"text": "x", "encoding": "utf-8", "size": 2_000_000})
    assert editor.why_not({"binary": True}) == "двоичный файл"
    for text in ("a\u2028b", "a\u2029b", "a\rb"):  # a TextEdit would make line ends of them: saving changes them
        assert "U+2028" in editor.why_not({"text": text, "encoding": "utf-8", "size": 3}), repr(text)
    assert editor.status({"encoding": "cp1251", "eol": "CRLF"}, "\t") == "Windows-1251 · CRLF · табуляция"
    assert editor.status({"encoding": "utf-8", "eol": "CRLF+LF", "text": "a\r\nb\r\nc\n"}, "  ") == (
        "UTF-8 · CRLF и LF — сохранится как CRLF · пробелы: 2")  # fmt: skip


def test_editing_saving_and_the_disk(app):  # noqa: F811
    client, view, projects = app.client, app.editor, app.projects
    tabs = Tabs(view)
    projects.openProject("p1")
    projects.openFile("src/app.py", False)
    wait_until(lambda: projects.file.get("path") == "src/app.py")
    assert projects.file["editBlock"] == ""
    original = FILES["src/app.py"]

    view.open("p1", "src/app.py")
    wait_until(lambda: view.editing and not view.busy)
    document = tabs[APP]
    assert document.toPlainText() == original and not view.dirty and view.status == "UTF-8 · LF · пробелы: 4"
    typed(document, "print('ещё')\n")
    view.check(APP)
    assert view.dirty
    view.save()
    wait_until(lambda: not view.busy)
    assert client.saves[-1] == ("p1", "src/app.py", original + "print('ещё')\n", "utf-8", sha(original))
    assert not view.dirty and app.flashText == "Сохранено: app.py"

    def disk(text: str) -> None:  # another program writes the file; the hub's watcher says so
        client.files["src/app.py"] = text
        projects.on_event("project.files", {"project_id": "p1", "changed": ["src/app.py"], "folders": []})

    disk(client.files["src/app.py"])  # our own save, coming back: nothing happens
    wait_until(lambda: not app.bg.busy)
    assert not view.conflict and document.toPlainText() == original + "print('ещё')\n"
    disk("print('другое')\n")  # no edits: taken in place
    wait_until(lambda: document.toPlainText() == "print('другое')\n")
    assert not view.dirty and not view.conflict

    typed(document, "x = 1\n", 0)
    view.check(APP)
    disk("print('третье')\n")  # with edits: the bar asks
    wait_until(lambda: view.conflict.get("reason") == "changed")
    view.compare()
    assert "+print('" in view.compareView["text"] and view.compareView["lexer"] == "diff"  # the viewer colours it
    assert not view.compareView["empty"]
    view.takeDisk()
    assert document.toPlainText() == "print('третье')\n" and not view.dirty and not view.conflict
    document.undo()  # the edits come back with Ctrl+Z
    assert document.toPlainText() == "x = 1\nprint('другое')\n"
    view.check(APP)
    assert view.dirty

    disk("print('четвёртое')\n")
    wait_until(lambda: view.conflict.get("reason") == "changed")
    view.keepMine()  # mine stays, and the save writes over the disk's
    assert not view.conflict and view.dirty
    view.save()
    wait_until(lambda: not view.busy)
    assert client.files["src/app.py"] == "x = 1\nprint('другое')\n" and not view.dirty

    client.files["src/app.py"] = "чужое\n"  # changed between the watcher's look and the save: the hub refuses
    typed(document, "y = 2\n")
    view.check(APP)
    view.save()
    wait_until(lambda: view.conflict.get("reason") == "changed")
    assert client.files["src/app.py"] == "чужое\n"

    projects.openFile("README.md", False)  # another file: no question, the tab keeps its edits (14.4)
    wait_until(lambda: projects.file.get("path") == "README.md")
    assert app.question == {} and view.has("p1", "src/app.py") and view.dirty

    client.files["big.txt"] = "x" * (editor.EDIT_LIMIT + 1)  # the viewer alone
    projects.openFile("big.txt", False)
    wait_until(lambda: projects.file.get("path") == "big.txt")
    assert "1 МБ" in projects.file["editBlock"]


def test_the_hub_knows_the_unsaved_edits(app):  # noqa: F811
    """D47, step 14.2c: the window tells the hub which file its editor holds with edits not saved - when that
    changes, and again whenever its events connect (the hub forgets a window gone away); a model's write into it is
    asked then, a trusted chat's too, and the card says why."""
    from app.ui.approvals import approval_rows
    from tests.test_ui import APPROVAL

    client, view = app.client, app.editor
    tabs = Tabs(view)
    view.open("p1", "src/app.py")
    wait_until(lambda: view.editing and not view.busy)
    document = tabs[APP]
    assert client.unsaved == []  # opened, not edited: nothing to say
    typed(document, "x = 1\n")
    view.check(APP)
    wait_until(lambda: client.unsaved)
    assert client.unsaved == [[{"project_id": "p1", "path": "src/app.py"}]]
    typed(document, "y = 2\n")
    view.check(APP)
    view.save()
    wait_until(lambda: len(client.unsaved) == 2 and not app.bg.busy)
    assert client.unsaved[-1] == []  # saved
    app._on_connected(True)  # the events connected (again): said again
    wait_until(lambda: len(client.unsaved) == 3)
    typed(document, "z = 3\n")
    view.check(APP)
    wait_until(lambda: len(client.unsaved) == 4)
    view.stop()
    app.answerOther()  # «Не сохранять»
    wait_until(lambda: len(client.unsaved) == 5)
    assert client.unsaved[2:] == [[], [{"project_id": "p1", "path": "src/app.py"}], []]

    asked = {**APPROVAL, "tool": "edit_file", "kind": "write", "unsaved": True}
    (row,) = approval_rows([asked], projects={"p1": {"id": "p1", "name": "LocalChat"}}, chats={})
    assert row["alwaysAsk"] == "unsaved" and row["projectScope"] == ""


def test_the_editor_in_the_window(qapp):  # noqa: F811
    from PySide6.QtCore import QMetaObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)

    def key(code, text="", modifiers=Qt.KeyboardModifier.NoModifier) -> None:
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QApplication.sendEvent(quick.window, QKeyEvent(kind, code, modifiers, text))

    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.setMode("projects")
        app.projects.openProject("p1")
        app.projects.openFile("src/app.py", False)
        wait_until(lambda: app.projects.file.get("path") == "src/app.py")
        edit_button = quick.window.findChild(QObject, "editFile")
        assert edit_button.property("visible") and edit_button.property("enabled")
        app.editor.open("p1", "src/app.py")
        wait_until(lambda: app.editor.editing)
        body = shown(quick, "editorText")
        assert body is not None and body.property("text") == FILES["src/app.py"]
        assert quick.window.findChild(QObject, "saveFile").property("visible")
        assert not quick.window.findChild(QObject, "codeView").property("visible")  # the viewer steps aside
        quick.window.requestActivate()
        body.forceActiveFocus()
        body.setProperty("cursorPosition", len(FILES["src/app.py"]))

        for char in "def f():":
            key(Qt.Key.Key_unknown if char in "():" else getattr(Qt.Key, f"Key_{char.upper()}", 0), char)
        key(Qt.Key.Key_Return)
        assert body.property("text") == FILES["src/app.py"] + "def f():\n    "  # the next line, one step in
        key(Qt.Key.Key_P, "p")
        wait_until(lambda: app.editor.dirty)  # a pause in typing: «не сохранено»
        key(Qt.Key.Key_S, "", Qt.KeyboardModifier.ControlModifier)
        wait_until(lambda: client.saves and not app.editor.busy)
        assert client.saves[-1][2] == FILES["src/app.py"] + "def f():\n    p"
        assert not app.editor.dirty

        body.setProperty("cursorPosition", 0)
        body.setProperty("selectionEnd", 0)
        key(Qt.Key.Key_Tab)
        assert body.property("text").startswith("    print('hi')")
        key(Qt.Key.Key_Z, "", Qt.KeyboardModifier.ControlModifier)  # the TextEdit's own undo
        assert body.property("text").startswith("print('hi')")
        status = quick.window.findChild(QObject, "editorStatusText").property("text")
        assert "UTF-8 · LF · пробелы: 4" in status and "Строка 1" in status

        # the colours reach the screen: a pixel of `print`'s colour in the editor (14.2b)
        from pygments.token import Name

        wait_until(lambda: app.editor.current().document.firstBlock().userState() >= 0)
        wanted = highlighter._style(palette.current().name).style_for_token(Name.Builtin)["color"]
        red, green, blue = (int(wanted[i : i + 2], 16) for i in (0, 2, 4))
        shot = quick.window.grabWindow()
        corner = body.mapToScene(body.position())
        found = False
        for y in range(int(corner.y()), int(corner.y()) + 40):
            for x in range(int(corner.x()), int(corner.x()) + 200):
                pixel = shot.pixelColor(x, y)
                if abs(pixel.red() - red) + abs(pixel.green() - green) + abs(pixel.blue() - blue) < 60:
                    found = True
                    break
            if found:
                break
        assert found, f"no pixel of #{wanted} where `print` is drawn"

        # the list under the cursor (14.5): the last line is `    p`; `ri` - the list, Tab puts `print` in
        body.setProperty("cursorPosition", len(body.property("text")))
        if sys.platform == "darwin":  # ⌘Space is Spotlight's: the Control key itself asks for the list at one letter
            key(Qt.Key.Key_Space, "", Qt.KeyboardModifier.MetaModifier)
            wait_until(lambda: shown(quick, "completions") is not None)
            key(Qt.Key.Key_Escape)
            assert shown(quick, "completions") is None and body.property("text").endswith("\n    p")
        key(Qt.Key.Key_R, "r")
        key(Qt.Key.Key_I, "i")
        wait_until(lambda: shown(quick, "completions") is not None)
        key(Qt.Key.Key_Tab)
        assert body.property("text").endswith("\n    print") and shown(quick, "completions") is None

        # the model's grey text (14.6): `(` after `print` - asked once typing pauses; Tab takes it
        client.complete_pieces = ("'ok')",)
        key(Qt.Key.Key_ParenLeft, "(")
        wait_until(lambda: shown(quick, "ghostText") is not None)
        key(Qt.Key.Key_Tab)
        assert body.property("text").endswith("\n    print('ok')") and shown(quick, "ghostText") is None

        # a second tab (14.4): its own editor shown, the first one's kept; the window closing asks about edits
        app.projects.openFile("README.md", False)
        wait_until(lambda: app.projects.file.get("path") == "README.md")
        app.editor.open("p1", "README.md")
        wait_until(lambda: shown(quick, "editorText") is not None and shown(quick, "editorText") is not body)
        assert shown(quick, "editorText").property("text") == FILES["README.md"] and not body.isVisible()
        assert shown(quick, "editorTabs") is not None
        key(Qt.Key.Key_X, "x")
        wait_until(lambda: app.editor.dirty)
        QMetaObject.invokeMethod(quick.window, "close")
        assert quick.window.isVisible() and app.question["other"] == "Не сохранять"
        app.answerOther()
        wait_until(lambda: not quick.window.isVisible())
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_long_text_replaced_by_a_short_one_in_the_window(qapp):  # noqa: F811
    """24.1: the disk's short version taken in place of a long text scrolled far down - at once: while a text is
    replaced its height and its line count change one after the other, and the line numbers for a moment were
    100 000 (17 px over 3000 lines), the window held for seconds."""
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.files["long.py"] = "".join(f"x_{n} = {n}\n" for n in range(3000))
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.setMode("projects")
        app.projects.openProject("p1")
        app.projects.openFile("long.py", False)
        wait_until(lambda: app.projects.file.get("path") == "long.py")
        app.editor.open("p1", "long.py")
        wait_until(lambda: shown(quick, "editorText") is not None)
        body = shown(quick, "editorText")
        body.setProperty("cursorPosition", len(client.files["long.py"]))  # the screen at the end
        for _ in range(10):
            QApplication.processEvents()
        client.files["long.py"] = "short = 1\n"
        began = time.monotonic()
        app.editor.files_changed("p1", ["long.py"], False)  # no edits: the disk's version taken in place
        wait_until(lambda: body.property("text") == "short = 1\n")
        for _ in range(5):
            QApplication.processEvents()
        assert time.monotonic() - began < 2 and shown(quick, "lineNumbers").property("count") < 100
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_whole_text_lexed_once_the_screen_coloured(app):  # noqa: F811
    """A comment over two lines is one token for the whole text (lexed a line at a time, it would not be); Qt counts
    an emoji as two. The screen's reach (on it and AROUND it) gets its colours at once, then from the whole text's
    lexing - the lines on screen first, in short slices; lines further off when the screen comes to them. A line
    being typed in gets its own at once, the whole text after the pause."""
    from pygments.token import Comment, Keyword, Number

    lines, marks = highlighter.lex_lines(highlighter.lexer_for("a.c"), "/* one\n   two */ int x = 1;\n")
    assert len(lines) == 3 and lines[2] == () and marks[0] == highlighter.mark(lines[0])
    assert lines[1][0][:2] == (0, len("   two */")) and lines[1][0][2] in Comment
    (row,), _ = highlighter.lex_lines(highlighter.lexer_for("a.py"), "s = '\U0001f600'; n = 1")
    assert next(r for r in row if r[2] in Number)[0] == len("s = '\U0001f600'; n = ") + 1
    assert highlighter.lexer_for("notes.unknownext") is None
    asked = []  # a lexing nobody waits for any more stops on the way (24.1)
    wanted = lambda: asked.append(1) or len(asked) < 2  # noqa: E731
    assert highlighter.lex_lines(highlighter.lexer_for("a.py"), "x = 1\n" * 10_000, wanted) is None
    assert len(asked) == 2

    document = QTextDocument(app)  # Qt deletes it before the highlighter made after it
    document.documentLayout()  # a TextEdit's document has its layout; without one Qt sends no contentsChange
    document.setPlainText("\n".join(f"def f{n}():\n    return {n}" for n in range(3000)))
    colours = highlighter.Highlighter(app)
    laid = []
    set_ = colours._set
    colours._set = lambda block, ranges, state: (laid.append(block.blockNumber()), set_(block, ranges, state))
    colours.attach(document)
    colours.screen(4000, 40)
    colours.start("big.py")
    reach = list(range(4000 - highlighter.AROUND, 4040 + highlighter.AROUND + 1))
    assert laid == reach  # the screen's reach at once, before the whole text is lexed
    wait_until(lambda: colours._revision == document.revision() and not colours._pending, timeout=20)
    assert laid[len(reach) :] == []  # the whole text's lexing says the same of them: nothing laid again
    block = document.findBlockByNumber(4000)  # `def f2000():`
    assert (block.layout().formats()[0].start, block.layout().formats()[0].length) == (0, 3)
    assert block.userState() == highlighter.mark(colours._lines[4000])
    assert document.firstBlock().userState() == -1  # far from the screen: not yet

    colours.screen(0, 40)  # the screen comes to the top: its lines from the lexing, in slices
    wait_until(lambda: not colours._pending)
    assert document.firstBlock().userState() == highlighter.mark(colours._lines[0])
    assert colours.slices and max(colours.slices) < 50  # short slices (8 ms, a line over at most)

    QTextCursor(document.firstBlock()).insertText("async ")  # typing: this line at once
    first = document.firstBlock().layout().formats()
    assert (first[0].start, first[0].length) == (0, 5)  # `async`, before the whole text is lexed again
    del laid[:]
    wait_until(lambda: colours._revision == document.revision() and not colours._pending)
    assert len(laid) < 10  # after the pause, only what changed is laid on again
    keyword = highlighter._style(palette.current().name).style_for_token(Keyword)["color"]
    assert first[0].format.foreground().color().name() == "#" + keyword.lower()
    colours.stop()


def test_a_diff_in_the_themes_own_colours(app):  # noqa: F811
    """24.1: the viewer shows a diff as one text too, coloured by the highlighter - in the theme's own colours (code
    styles colour diffs unevenly): added lines green, removed red, hunk headers in the accent, file headers muted. A
    viewer's highlighter colours nothing as the text comes in (it is not typed): its colours come once it is told
    which (`begin`)."""
    diff = "diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1,2 +1,2 @@\n-old\n+new\n same\n"
    lines, _ = highlighter.lex_lines(highlighter.lexer_named("diff"), diff.rstrip("\n"))
    assert [len(r) for r in lines] == [1, 1, 1, 1, 1, 1, 0]  # a whole line each, the unchanged one none
    assert lines[5][0][:2] == (0, len("+new"))
    assert highlighter.lexer_named("python") is not None and highlighter.lexer_named("") is None

    document = QTextDocument(app)
    document.documentLayout()
    colours = highlighter.Highlighter(app, typing=False)
    colours.attach(document)
    document.setPlainText(diff.rstrip("\n"))
    assert all(document.findBlockByNumber(n).userState() == -1 for n in range(7))  # not coloured as it came in
    colours.begin(highlighter.lexer_named("diff"))

    def colour(line: int) -> str:
        ranges = document.findBlockByNumber(line).layout().formats()  # held: a range's format lives with it
        return ranges[0].format.foreground().color().name()

    p = palette.current()
    assert (colour(0), colour(1), colour(3)) == (p.muted.lower(), p.muted.lower(), p.accent.lower())
    assert (colour(4), colour(5)) == (p.error.lower(), p.ok.lower())
    assert document.findBlockByNumber(6).layout().formats() == []
    app.setTheme("light" if p.name == "dark" else "dark")
    colours.again()
    assert colour(5) == palette.current().ok.lower()
    colours.stop()


# --- find and replace (14.3) ---


def test_what_is_found_and_what_replaces_it():
    """D47, step 14.3: the query as typed (a dot is a dot) or a regular expression (^ at each line), case or not; the
    positions are Qt's - an emoji counts two; a replacement with groups as $1 or \\1, $& the whole match; a broken
    expression says why."""
    text = "Total = total + 1\n# \U0001f600 total\n"
    assert finder.find_all(text, finder.pattern("total", False, False)) == ([(0, 5), (8, 13), (23, 28)], False)
    assert finder.find_all(text, finder.pattern("total", True, False))[0] == [(8, 13), (23, 28)]
    assert finder.find_all("a.b axb", finder.pattern("a.b", False, False))[0] == [(0, 3)]
    assert finder.find_all("a.b axb", finder.pattern("a.b", False, True))[0] == [(0, 3), (4, 7)]
    assert finder.find_all("x\ny\n", finder.pattern("^", False, True))[0] == [(0, 0), (2, 2), (4, 4)]
    assert finder.find_all("aaaa", finder.pattern("a", False, False), 3) == ([(0, 1), (1, 2), (2, 3)], True)
    with pytest.raises(re.error):
        finder.pattern("(", False, True)
    match = re.search(r"(\w+)@(\w+)", "me@host")
    assert finder.replacement(match, "$2 at $1 ($&) $$", True) == "host at me (me@host) $"
    assert finder.replacement(match, r"\2-\1", True) == "host-me"
    assert finder.replacement(match, "$1", False) == "$1"  # as typed


def test_finding_going_and_replacing(app, monkeypatch):  # noqa: F811
    """The matches found off the window's thread, «2 из 3»; F3 round the file; the ones on screen marked, a piece per
    line; typing moves the matches after it and drops the touched one at once, the text is searched again after the
    pause; «Заменить» - the selected match, one undo step, the next one selected; «Заменить все» - every match, one
    Ctrl+Z; past the limit «2+»."""
    document = QTextDocument(app)  # Qt deletes it before the finder made after it
    document.documentLayout()
    document.setPlainText("one two one\nthree one\n")
    found = finder.Finder(app, lambda: document.toRawText().replace("\u2029", "\n"))
    found.attach(document)
    found.open(False, "")
    found.setQuery("one")
    wait_until(lambda: found.ready)
    assert found._spans == [(0, 3), (8, 11), (18, 21)]
    assert found.label(8, 11) == "2 из 3" and found.label(4, 4) == "3 совпадения"
    assert found.step(8, 11, False) == [18, 21] and found.step(18, 21, False) == [0, 3]  # round to the top
    assert found.step(0, 3, True) == [18, 21] and found.seek(4) == [8, 11]
    assert found.marks(1, 1, 18, 21) == [[18, 21, 1]]  # the second line on screen: its match, the selected one

    typed(document, "X", 1)  # into the first match: dropped; the ones after it move
    assert found._spans == [(9, 12), (19, 22)] and not found.ready
    wait_until(lambda: found.ready)
    assert found._spans == [(9, 12), (19, 22)]

    assert found.replace(4, 4, "1") == [9, 12]  # no match selected: only the next one
    assert found.replace(9, 12, "один") == [20, 23]
    assert document.toPlainText() == "oXne two один\nthree one\n"
    document.undo()  # one step
    assert document.toPlainText() == "oXne two one\nthree one\n"

    found.setRegex(True)
    found.setQuery("(o)ne")
    wait_until(lambda: found.ready)
    assert found.replaceAll("$1NE") == 2 and app.flashText == "Заменено: 2"
    assert document.toPlainText() == "oXne two oNE\nthree oNE\n"
    document.undo()  # every one with one Ctrl+Z
    assert document.toPlainText() == "oXne two one\nthree one\n"

    found.setQuery("(")
    assert found.error.startswith("Ошибка в выражении") and found.count == 0 and found.label(0, 0) == ""
    found.setQuery("zzz")
    wait_until(lambda: found.ready)
    assert found.label(0, 0) == "Нет совпадений"
    monkeypatch.setattr(finder, "LIMIT", 2)
    found.open(True, "t.o")  # a selection on one line: the query, its dot escaped while regex is on
    assert found.query == r"t\.o" and found.replacing
    found.setRegex(False)
    found.setQuery("e")
    wait_until(lambda: found.ready)
    assert found.label(*found._spans[0]) == "1 из 2+"
    found.close()
    assert not found.active and found.marks(0, 10, 0, 0) == []


def test_find_and_replace_in_the_window(qapp):  # noqa: F811
    from PySide6.QtCore import QMetaObject
    from PySide6.QtQuick import QQuickItem

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    ctrl = Qt.KeyboardModifier.ControlModifier

    def key(code, text="", modifiers=Qt.KeyboardModifier.NoModifier) -> None:
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QApplication.sendEvent(quick.window, QKeyEvent(kind, code, modifiers, text))

    def typing(text: str) -> None:
        for char in text:
            key(getattr(Qt.Key, f"Key_{char.upper()}", Qt.Key.Key_unknown), char)

    try:
        app = quick.controller
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.setMode("projects")
        app.projects.openProject("p1")
        app.projects.openFile("src/app.py", False)
        wait_until(lambda: app.projects.file.get("path") == "src/app.py")
        app.editor.open("p1", "src/app.py")
        wait_until(lambda: app.editor.editing)
        body = shown(quick, "editorText")
        pane = shown(quick, "codeEditor")  # a tab's (14.4): its items are its own children, not the window's
        bar = pane.findChild(QQuickItem, "findBar")
        quick.window.requestActivate()
        body.forceActiveFocus()
        assert not bar.property("visible")

        key(Qt.Key.Key_F, "", ctrl)  # the bar, its field focused
        assert bar.property("visible") and pane.findChild(QQuickItem, "findQuery").hasActiveFocus()
        typing("print")
        found = app.editor.finder
        wait_until(lambda: found.ready and body.property("selectionEnd") == 5)  # the nearest match selected
        count = pane.findChild(QObject, "findCount")
        assert count.property("text") == "1 из 2"
        marks = [m for m in body.parentItem().childItems() if m.objectName() == "findMark"]  # a Repeater's: items only
        left = body.property("leftPadding")  # both `print`s begin their lines
        assert [m.x() for m in marks] == [left, left] and all(m.width() > 20 for m in marks)
        key(Qt.Key.Key_Return)
        assert (body.property("selectionStart"), body.property("selectionEnd")) == (12, 17)
        assert count.property("text") == "2 из 2"
        key(Qt.Key.Key_F3, "", Qt.KeyboardModifier.ShiftModifier)
        assert body.property("selectionStart") == 0

        if sys.platform == "darwin":  # ⌘H hides AFO: a Mac's replacing is ⌥⌘F, as in Xcode
            key(Qt.Key.Key_F, "", ctrl | Qt.KeyboardModifier.AltModifier)
        else:
            key(Qt.Key.Key_H, "", ctrl)  # replacing too
        replacement = pane.findChild(QQuickItem, "findReplacement")
        assert replacement.property("visible")
        QMetaObject.invokeMethod(replacement, "forceActiveFocus")
        typing("show")
        QMetaObject.invokeMethod(pane.findChild(QQuickItem, "replaceAll"), "click")
        assert body.property("text") == "show('hi')\nshow('new')\n" and app.flashText == "Заменено: 2"
        key(Qt.Key.Key_Escape)  # closed: the text has the focus
        assert not bar.property("visible") and body.hasActiveFocus()
        key(Qt.Key.Key_Z, "", ctrl)  # one undo step for all of them
        assert body.property("text") == FILES["src/app.py"]

        # Ctrl+I (14.7): the cursor's line, what to do, the model's edit as a diff, Ctrl+Enter takes it
        app.client.edit_answer = "print('привет')"
        body.setProperty("cursorPosition", 0)
        key(Qt.Key.Key_I, "", ctrl)
        assert pane.findChild(QQuickItem, "rewriteAsk").hasActiveFocus()
        typing("hello")
        key(Qt.Key.Key_Return)
        wait_until(lambda: app.editor.rewriter.ready)
        key(Qt.Key.Key_Return, "", ctrl)
        assert body.property("text") == "print('привет')\nprint('new')\n" and body.hasActiveFocus()
        assert app.client.edits[-1]["instruction"] == "hello"
        assert quick.warnings == []
    finally:
        quick.close()


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's keys")
def test_a_macs_find_and_replace_keys_in_the_window(qapp):  # noqa: F811
    """The review of a Mac's window (Design.md, Д8.2; М8, М10, М11): a Mac's ⌘H hides AFO and its F3 is a media
    key - the editor's replacing and its next and previous match had no key there, and the bar's hints said ⌘H and
    Shift+F3. A Mac's keys are Xcode's: ⌥⌘F replaces, ⌘G and ⇧⌘G go to the next match and the one before - in the
    bar and in the text, ⇧⌘G there not the window's «Агенты»; the hints say so."""
    from PySide6.QtQuick import QQuickItem
    from PySide6.QtTest import QTest

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    mods = Qt.KeyboardModifier
    cmd, shift = mods.ControlModifier, mods.ShiftModifier  # Qt's Control is a Mac's ⌘

    def press(key, modifiers=mods.NoModifier) -> None:  # through the window's shortcuts, as a keyboard's key comes
        QTest.keyClick(quick.window, key, modifiers)
        for _ in range(20):
            QApplication.processEvents()

    def selected() -> tuple[int, int]:
        return body.property("selectionStart"), body.property("selectionEnd")

    try:
        app, window = quick.controller, quick.window
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        window.show()
        window.requestActivate()
        app.setMode("projects")
        app.projects.openProject("p1")
        app.projects.openFile("src/app.py", False)
        wait_until(lambda: app.projects.file.get("path") == "src/app.py")
        app.editor.open("p1", "src/app.py")
        wait_until(lambda: app.editor.editing)
        body = shown(quick, "editorText")
        pane = shown(quick, "codeEditor")
        bar = pane.findChild(QQuickItem, "findBar")
        agents = window.findChild(QObject, "agentsSheet")
        body.forceActiveFocus()
        found = app.editor.finder

        press(Qt.Key.Key_F, cmd | mods.AltModifier)  # ⌥⌘F: the bar with its replacement
        assert bar.property("visible") and found.replacing, "⌥⌘F did not open replacing"
        assert pane.findChild(QQuickItem, "findQuery").hasActiveFocus()
        for char in "print":
            press(getattr(Qt.Key, f"Key_{char.upper()}"))
        wait_until(lambda: found.ready and selected() == (0, 5))
        press(Qt.Key.Key_G, cmd)  # ⌘G: the next one
        assert selected() == (12, 17), "⌘G did not go to the next match"
        press(Qt.Key.Key_G, cmd | shift)  # ⇧⌘G: the one before - not «Агенты»
        assert selected() == (0, 5) and not agents.property("visible")
        body.forceActiveFocus()  # in the text, the bar open: the same keys
        press(Qt.Key.Key_G, cmd)
        assert selected() == (12, 17) and body.hasActiveFocus()
        press(Qt.Key.Key_G, cmd | shift)
        assert selected() == (0, 5) and not agents.property("visible")
        tips = {str(i.property("tip")) for i in items_below(bar) if i.property("tip")}
        assert {"Замена (⌥⌘F)", "Предыдущее (⇧⌘G)", "Следующее (⌘G)"} <= tips, tips
        press(Qt.Key.Key_Escape)
        assert not bar.property("visible") and body.hasActiveFocus()
        press(Qt.Key.Key_G, cmd | shift)  # the bar closed: ⇧⌘G is the window's again
        assert agents.property("visible")
        assert quick.warnings == []
    finally:
        quick.close()


# --- tabs, the question before edits go, drafts (14.4) ---


def test_tabs_and_the_question_before_edits_go(app):  # noqa: F811
    """D47, step 14.4: a tab per file, each with its own document - its edits and their undo history stay while
    another is shown; the shown file's tab comes forward. A tab with unsaved edits is not let go without asking -
    closing it, another project, the window: «Сохранить» (it goes once saved; a save the hub refuses keeps it, with
    its bar), «Не сохранять», «Отмена»."""
    client, view, projects = app.client, app.editor, app.projects
    tabs = Tabs(view)
    projects.openProject("p1")
    projects.openFile("src/app.py", False)
    view.open("p1", "src/app.py")
    wait_until(lambda: view.editing and not view.busy)
    typed(tabs[APP], "x = 1\n", 0)
    view.check(APP)
    projects.openFile("README.md", False)  # another file: no question, the tab keeps its edits
    view.open("p1", "README.md")
    wait_until(lambda: view.active == README and not view.busy)
    assert [(r["name"], r["dirty"]) for r in view.tabs.rows] == [("app.py", True), ("README.md", False)]
    assert view.path == "README.md" and not view.dirty and app.question == {}
    projects.openFile("src/app.py", False)  # its tab forward: the edits and their undo there
    assert view.active == APP and view.dirty
    wait_until(lambda: projects.file.get("path") == "src/app.py")
    tabs[APP].undo()
    view.check(APP)
    assert not view.dirty and tabs[APP].toPlainText() == FILES["src/app.py"]
    typed(tabs[APP], "y = 2\n", 0)
    view.check(APP)

    projects.closeTab(README)  # no edits: no question
    assert [r["key"] for r in view.tabs.rows] == [APP] and app.question == {}
    projects.closeFile()  # «Закрыть файл» with edits: three answers
    assert (app.question["confirm"], app.question["other"]) == ("Сохранить", "Не сохранять")
    app.answer(False)  # «Отмена»
    assert view.has("p1", "src/app.py") and projects.file["path"] == "src/app.py"
    client.files["src/app.py"] = "чужое\n"  # «Сохранить», refused by the hub: the tab stays, with its bar
    projects.closeFile()
    app.answer(True)
    wait_until(lambda: view.conflict.get("reason") == "changed")
    assert view.has("p1", "src/app.py")
    view.keepMine()
    projects.closeFile()
    app.answer(True)  # saved, then closed: back to the overview
    wait_until(lambda: not view.has("p1", "src/app.py"))
    assert client.files["src/app.py"] == "y = 2\n" + FILES["src/app.py"] and projects.file == {}

    view.open("p1", "src/app.py")
    wait_until(lambda: view.editing and not view.busy)
    typed(tabs[APP], "z\n", 0)
    view.check(APP)
    went = []
    assert not view.leave(app.projects, lambda: went.append("another project"))
    app.answerOther()  # «Не сохранять»
    assert went == ["another project"] and view.tabs.rows == [] and client.files["src/app.py"].startswith("y = 2")
    assert view.mayClose()  # nothing unsaved: the window goes

    view.open("p1", "src/app.py")
    wait_until(lambda: view.editing and not view.busy)
    typed(tabs[APP], "w\n", 0)
    view.check(APP)
    closing = []
    view.closeWindow.connect(lambda: closing.append(True))
    assert not view.mayClose()  # the window closing: asked, it waits
    assert app.question["text"].startswith("Окно закрывается")
    app.answer(True)  # «Сохранить»: saved, then the window goes
    wait_until(lambda: closing)
    assert client.files["src/app.py"].startswith("w\ny = 2") and view.mayClose()


def test_drafts_and_tabs_restored_after_a_crash(app):  # noqa: F811
    """Within DRAFT_MS of an edit the tab's draft is in <data>/editor/drafts/ - text, the version the editing began
    from, cursor; clean again or saved, it is gone. A window that went without closing its tabs: the project shown
    again opens them, «восстановлено», the text as it was; a file the disk changed meanwhile has the bar, one gone is
    offered to be made again; a draft the disk holds already is only removed."""
    client, view, projects = app.client, app.editor, app.projects
    tabs = Tabs(view)
    projects.openProject("p1")
    view.open("p1", "src/app.py")
    wait_until(lambda: view.editing and not view.busy)
    typed(tabs[APP], "x = 1\n", 0)
    view.locate(APP, 3)
    wait_until(lambda: list(view.drafts.glob("*.json")))  # within DRAFT_MS
    (draft,) = [json.loads(p.read_text(encoding="utf-8")) for p in view.drafts.glob("*.json")]
    assert draft == {"project_id": "p1", "path": "src/app.py", "text": "x = 1\n" + FILES["src/app.py"],
                     "base": sha(FILES["src/app.py"]), "cursor": 3}  # fmt: skip
    tabs[APP].undo()
    view.check(APP)
    view.settle()
    assert not list(view.drafts.glob("*.json"))  # clean again: no draft
    typed(tabs[APP], "x = 1\n", 0)
    view.open("p1", "README.md")
    wait_until(lambda: view.active == README and not view.busy)
    typed(tabs[README], "# Новое\n", 0)
    view.write_drafts()
    editor.write_draft(view.drafts / editor.draft_name("p1:old.txt"),
                       {"project_id": "p1", "path": "old.txt", "text": "было\n", "base": sha("было\n")})  # fmt: skip
    editor.write_draft(view.drafts / editor.draft_name("p1:src/deep/x.txt"),
                       {"project_id": "p1", "path": "src/deep/x.txt", "text": "x", "base": sha("x")})  # fmt: skip
    client.files["README.md"] = "# Чужое\n"  # changed on the disk meanwhile

    view.settle()  # its drafts on the disk: the window that crashed wrote them before it went
    again = editor.EditorView(app)  # the window after the crash: the same data folder
    restored = Tabs(again)
    again.restore("p1")
    wait_until(lambda: len(again.tabs.rows) == 3 and not app.bg.busy)
    assert {r["path"]: (r["restored"], r["dirty"]) for r in again.tabs.rows} == {
        "src/app.py": (True, True), "README.md": (True, True), "old.txt": (True, True)}  # fmt: skip
    assert restored[APP].toPlainText() == "x = 1\n" + FILES["src/app.py"]
    assert restored[README].toPlainText() == "# Новое\n" + FILES["README.md"]
    again.show(app.projects, "src/app.py")
    assert not again.conflict and again.restored
    again.show(app.projects, "README.md")
    assert again.conflict["reason"] == "changed"  # the bar: take the disk's, compare, keep mine
    again.show(app.projects, "old.txt")
    assert again.conflict["reason"] == "gone"
    again.settle()
    assert not (again.drafts / editor.draft_name("p1:src/deep/x.txt")).exists()  # nothing was lost: only removed
    again.show(app.projects, "src/app.py")
    again.save()
    wait_until(lambda: not again.busy)
    again.settle()
    assert not again.restored and not (again.drafts / editor.draft_name(APP)).exists()
    assert client.files["src/app.py"] == "x = 1\n" + FILES["src/app.py"]


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's places")
def test_vs_code_is_found_in_a_macs_places(tmp_path, monkeypatch):
    """The macOS plan, M1.5: on a Mac VS Code is an app - its `code` (a shell script that hands the file to the VS
    Code that is open) is on PATH when the person put it there, else inside «Visual Studio Code.app» in the person's
    Applications or the Mac's; Windows' Code.exe was all it looked for."""
    from app import vscode

    def made(path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n", encoding="utf-8")
        path.chmod(0o755)
        return path

    mine = made(tmp_path / "me" / "Applications" / "Visual Studio Code.app" / "Contents" / "Resources" / "app" / "bin"
                / "code")  # fmt: skip
    monkeypatch.setenv("HOME", str(tmp_path / "me"))
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert vscode.find() == mine  # the person's own Applications before the Mac's
    on_path = made(tmp_path / "bin" / "code")
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    assert vscode.find() == on_path


def test_open_in_vs_code(app, tmp_path, monkeypatch):  # noqa: F811
    """«Открыть в VS Code»: its Code.exe (beside `code` on PATH, or where its installers put it) with -g path:line -
    not code.cmd, whose cmd.exe would take a `&` in a file's name for a command. Not found: said so."""
    from pathlib import Path

    from app import vscode

    if sys.platform != "darwin":  # a Mac's places: test_vs_code_is_found_in_a_macs_places
        (tmp_path / "VS" / "bin").mkdir(parents=True)
        (tmp_path / "VS" / "bin" / "code.cmd").write_text("@echo off", encoding="utf-8")
        (tmp_path / "VS" / "Code.exe").write_bytes(b"")
        monkeypatch.setenv("PATH", str(tmp_path / "VS" / "bin"))
        assert vscode.find() == tmp_path / "VS" / "Code.exe"
        installed = tmp_path / "local" / "Programs" / "Microsoft VS Code"
        installed.mkdir(parents=True)
        (installed / "Code.exe").write_bytes(b"")
        monkeypatch.setenv("PATH", str(tmp_path / "empty"))
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
        assert vscode.find() == installed / "Code.exe"
    started = []
    assert vscode.open_at(Path("D:/p/a & b.py"), 0, exe=Path("C:/VS/Code.exe"),
                          popen=lambda argv, **_options: started.append(argv))  # fmt: skip
    assert started == [[str(Path("C:/VS/Code.exe")), "-g", f"{Path('D:/p/a & b.py')}:1"]]

    asked = []
    monkeypatch.setattr(vscode, "open_at", lambda path, line: asked.append((path, line)) or True)
    app.projects.openProject("p1")
    app.projects.openFile("src/app.py", False)
    wait_until(lambda: app.projects.file.get("path") == "src/app.py")
    app.projects.openInCode(7)
    assert asked == [(Path("D:/Code/LocalChat") / "src/app.py", 7)]
    monkeypatch.setattr(vscode, "open_at", lambda path, line: False)
    app.projects.openInCode(1)
    assert "VS Code не найден" in app.flashText


# --- completions and the way to a definition (14.5) ---


def test_what_is_offered_and_in_what_order():
    """D47, step 14.5: those beginning with what was typed (the same case first), then those holding its letters in
    order, shorter first; the typed name itself is not offered. The language's own names: Python's keywords and
    built-ins, lists for the other languages the symbol index reads."""
    names = {n: {"name": n} for n in ("print", "Print", "property", "sprint", "p_r_i", "pri")}
    assert [i["name"] for i in completions.ranked("pri", names)] == ["print", "Print", "p_r_i", "sprint"]
    assert completions.fuzzy("prt", "print") and not completions.fuzzy("pti", "print")
    assert completions.name_before("    x = sel") == "sel" and completions.name_before("call(") == ""
    assert completions.name_at("a = helper(x)", 6) == (4, "helper") and completions.name_at("a = (", 5) == (5, "")
    assert completions.words("ab abc имя_файла 3dx abc") == {"abc", "имя_файла"}
    python = completions.KEYWORDS["python"]
    assert {"print", "def", "match", "len", "ValueError"} <= set(python) and "_" not in python
    assert "func" in completions.KEYWORDS["go"] and "fn" in completions.KEYWORDS["rust"]


def test_completing_and_going_to_a_definition(app, monkeypatch):  # noqa: F811
    """The list after two letters (one is not enough, but Ctrl+Space asks anyway): `pri` -> `print`, put in as one
    undo step; the words of the other tabs, the project's definitions from the hub's index (asked by two letters,
    they join the list when the answer comes). F12: the tab's own definition first - unsaved too, the window parses
    its text itself - else the index's; several - a list to pick from; none - said so."""
    client, view, projects = app.client, app.editor, app.projects
    tabs = Tabs(view)
    completer = view.completer
    util = "p1:src/util.py"
    client.files["src/util.py"] = "def helper_total(x):\n    return run(x)\n\nTELEMETRY_URL = 1\n"
    projects.openProject("p1")
    view.open("p1", "src/util.py")
    wait_until(lambda: view.active == util and not view.busy)
    view.open("p1", "src/app.py")
    wait_until(lambda: view.active == APP and not view.busy)
    typed(tabs[APP], "def helper():\n    pass\n\n", 0)  # unsaved: the index does not know it
    completer.read_tabs()
    wait_until(lambda: APP in completer._read and util in completer._read)

    def at_end(text: str) -> int:
        typed(tabs[APP], text)
        return tabs[APP].characterCount() - 1

    position = at_end("p")
    completer.update(APP, position, False)
    assert not completer.open  # one letter: not yet
    completer.update(APP, position, True)  # Ctrl+Space
    assert completer.open
    position = at_end("ri")
    completer.update(APP, position, False)
    assert completer.items[0]["name"] == "print" and completer.items[0]["kind"] == "язык"
    assert completer.accept() == position + 2 and tabs[APP].toPlainText().endswith("\nprint")
    tabs[APP].undo()  # the name put in: one step
    assert tabs[APP].toPlainText().endswith("\npri")

    completer.update(APP, at_end("\nhel"), False)
    found = {i["name"]: i for i in completer.items}
    assert found["helper"]["detail"] == "в этом файле" and found["helper_total"]["detail"] == "util.py"
    completer.update(APP, at_end("\nTEL"), False)
    assert completer.items[0]["name"] == "TELEMETRY_URL"
    completer.update(APP, at_end("\nAp"), False)  # the project's definitions: asked, then in the list
    wait_until(lambda: any(i["name"] == "App" for i in completer.items))
    assert next(i for i in completer.items if i["name"] == "App")["detail"] == "src/app.py"
    assert ("Ap", "") in client.symbol_calls
    completer.close()

    placed = []
    view.placed.connect(lambda key, at: placed.append((key, at)))
    call = tabs[APP].toPlainText().index("helper():")
    completer.define(APP, call + 2)  # its own, unsaved definition: line 1 of this tab
    wait_until(lambda: placed)
    assert placed[-1] == (APP, 0)
    view.show(app.projects, "src/util.py")
    completer.define(util, client.files["src/util.py"].index("run(") + 1)  # not its own: the index's
    wait_until(lambda: projects.file.get("path") == "src/app.py" and projects.file.get("gotoLine") == 2)
    assert placed[-1] == (APP, tabs[APP].findBlockByNumber(1).position())

    two = [{"path": "src/a.py", "name": "run", "kind": "function", "line": 3, "signature": "def run():"},
           {"path": "src/b.py", "name": "run", "kind": "method", "line": 9, "signature": "def run(self):"}]  # fmt: skip
    monkeypatch.setattr(client, "symbols", lambda pid, **_k: {"symbols": two, "total": 2, "complete": True})
    view.show(app.projects, "src/util.py")
    completer.define(util, client.files["src/util.py"].index("run(") + 1)  # several: a list
    wait_until(lambda: len(completer.places) == 2)
    completer.goTo(1)
    wait_until(lambda: projects.file.get("path") == "src/b.py" or "src/b.py" in client.file_calls)
    assert completer.places == []
    completer.define(util, client.files["src/util.py"].index("run(x)") + 4)  # `x`: in none - said so
    wait_until(lambda: "не найдено" in app.flashText)


# --- the model's grey text (14.6) ---


def test_the_models_grey_text(app, monkeypatch):  # noqa: F811
    """D47, step 14.6: once typing pauses at a line's end, the hub's completion is asked with the code around the
    cursor; its pieces come in as grey text. Typing what it begins with keeps the rest; Ctrl+→ takes a word, Tab all
    of it - one undo step; in the middle of a line nothing is asked. The next key closes a stream still coming (the hub
    cancels its request). A pause the hub reports is said, «Загрузить модель» asks with `load`; off for the project or
    everywhere - nothing is asked."""
    client, view = app.client, app.editor
    tabs = Tabs(view)
    grey = view.ghost
    view.open("p1", "src/app.py")
    wait_until(lambda: view.editing and not view.busy)
    client.complete_pieces = ("print(", "'done')\nreturn 1")

    def typing(text: str, at: int | None = None) -> int:
        typed(tabs[APP], text, at)
        position = (tabs[APP].characterCount() - 1) if at is None else at + len(text)
        view.locate(APP, position)
        grey.typed(APP, position, text if len(text) == 1 else "")
        return position

    end = typing("def f():\n    ")
    wait_until(lambda: grey.text == "print('done')\nreturn 1" and not app.bg.busy)
    asked = client.completions[-1]
    assert asked["before"].endswith("def f():\n    ") and asked["after"] == "" and asked["load"] is False
    assert (grey.key, grey.position) == (APP, end)
    typing("p")  # what it begins with: the rest stays
    assert grey.text == "rint('done')\nreturn 1" and grey.position == end + 1
    assert grey.accept(True) == end + 5 and grey.text == "('done')\nreturn 1"  # Ctrl+→: a word
    taken = grey.accept(False)  # Tab: all of it
    assert tabs[APP].toPlainText().endswith("    print('done')\nreturn 1") and grey.text == ""
    assert taken == tabs[APP].characterCount() - 1
    tabs[APP].undo()  # one step for it
    assert tabs[APP].toPlainText().endswith("    print")

    def quiet() -> None:  # the pause, and whatever it set going
        time.sleep(ghost.IDLE_MS / 1000 + 0.2)
        QApplication.processEvents()
        wait_until(lambda: not app.bg.busy)

    count = len(client.completions)
    typing("x", 0)  # the start of a line with text after it: nothing is asked
    quiet()
    assert len(client.completions) == count and grey.text == ""

    client.complete_delay = 0.2  # a stream still coming when the next key comes: closed
    typing("\n# end")
    wait_until(lambda: len(client.completions) == count + 1)
    grey.typed(APP, tabs[APP].characterCount() - 1, "")
    wait_until(lambda: client.completions[count]["stopped"] and not app.bg.busy)
    client.complete_delay = 0.0
    quiet()  # that key set the pause going again: its request comes and goes before the counting below

    client.complete_paused = ("not_loaded", "Дописывание на паузе: модель не загружена рядом с моделью чата")
    typing(" ")
    wait_until(lambda: grey.paused == "not_loaded" and "не загружена" in grey.state)
    client.complete_paused = None
    grey.load()  # the person's word: it may be loaded now
    wait_until(lambda: client.completions[-1]["load"] is True and grey.state == "" and not app.bg.busy)

    count = len(client.completions)
    grey.setInProject("p1", False)
    assert not grey.inProject("p1") and grey.everywhere
    typing(" ")
    quiet()
    assert len(client.completions) == count
    grey.setInProject("p1", True)
    grey.setEverywhere(False)
    typing(" ")
    quiet()
    assert len(client.completions) == count
    grey.setEverywhere(True)


NO_FILL = "Дописывание: модель не дописывает — выберите другую"
UNFIT = "эта модель не обучена дописывать код; подойдёт, например, Qwen2.5-Coder"


def test_a_model_that_does_not_fill_code_in_is_said_with_the_way_to_the_roles(app):  # noqa: F811
    """Н4 (the live check of 2026-12-07): Qwen3-VL answered every /infill with nothing and the editor stayed silent.
    Its answers empty again and again, the hub's lines end with {paused: no_fill} after their head: the bottom line
    says it, and «Выбрать другую модель» opens the models' roles. A request the next key cut after its head says
    nothing of the model - the words stay; an answer that came takes them away."""
    client, view = app.client, app.editor
    tabs = Tabs(view)
    grey = view.ghost
    view.open("p1", "src/app.py")
    wait_until(lambda: view.editing and not view.busy)

    def typing(text: str) -> None:
        typed(tabs[APP], text)
        position = tabs[APP].characterCount() - 1
        view.locate(APP, position)
        grey.typed(APP, position, text if len(text) == 1 else "")

    client.complete_pieces, client.complete_tail = (), {"paused": "no_fill", "message": NO_FILL}
    typing("x = ")
    wait_until(lambda: grey.paused == "no_fill" and grey.state == NO_FILL and not app.bg.busy)
    asked: list[str] = []
    app.uiRequested.connect(asked.append)
    grey.chooseModel()
    assert asked == ["model-roles"]

    count = len(client.completions)
    client.complete_tail, client.complete_pieces, client.complete_delay = None, ("1", "0"), 0.3
    typing("1")
    wait_until(lambda: len(client.completions) == count + 1)
    grey.dismiss()  # the next key: the stream closed after its head, nothing asked again
    wait_until(lambda: client.completions[count]["stopped"] and not app.bg.busy)
    assert grey.paused == "no_fill" and grey.state == NO_FILL
    client.complete_delay = 0.0
    typing(" ")
    wait_until(lambda: grey.text == "10" and not app.bg.busy)
    assert grey.paused == "" and grey.state == ""


def test_a_model_that_does_not_fill_code_in_in_the_window(qapp):  # noqa: F811
    """Н4 in the real window: «не дописывает» in the editor's bottom line, in the warning's colour; its menu has the
    way to the roles, which opens the models' sheet at them - the model's words under «Дописывание кода»."""
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)

    def key(code, text="") -> None:
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QApplication.sendEvent(quick.window, QKeyEvent(kind, code, Qt.KeyboardModifier.NoModifier, text))

    try:
        app = quick.controller
        client = FakeClient()
        client.fill_words = {"llama-swap/coder": UNFIT}
        client.model_saved[""] = [{"roles": {"complete": "llama-swap/coder"}}]
        client.complete_pieces, client.complete_tail = (), {"paused": "no_fill", "message": NO_FILL}
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.setMode("projects")
        app.projects.openProject("p1")
        app.projects.openFile("src/app.py", False)
        wait_until(lambda: app.projects.file.get("path") == "src/app.py")
        app.editor.open("p1", "src/app.py")
        wait_until(lambda: shown(quick, "editorText") is not None)
        body = shown(quick, "editorText")
        quick.window.requestActivate()
        body.forceActiveFocus()
        body.setProperty("cursorPosition", len(FILES["src/app.py"]))
        key(Qt.Key.Key_X, "x")
        wait_until(lambda: app.editor.ghost.paused == "no_fill" and not app.bg.busy)
        status = quick.window.findChild(QObject, "ghostStatus")
        assert status.property("text") == NO_FILL
        assert status.property("color").name() == palette.current().warn.lower()
        items = quick.window.findChild(QObject, "ghostMenu").property("items")
        items = items.toVariant() if hasattr(items, "toVariant") else items  # a QJSValue or already a list
        assert "roles" in [item["id"] for item in items]
        app.editor.ghost.chooseModel()
        sheet = quick.window.findChild(QObject, "modelsSheet")
        wait_until(lambda: sheet.property("opened") and app.model_setup.general and not app.bg.busy)
        wait_until(lambda: shown(quick, "roleWarning_complete") is not None)
        assert shown(quick, "roleWarning_complete").property("text") == UNFIT
        assert quick.warnings == []
    finally:
        quick.close()


# --- the model edits the selection, or explains it (14.7) ---


def test_the_model_edits_the_selection_and_explains_it(app):  # noqa: F811
    """D47, step 14.7: Ctrl+I over a selection takes the whole lines it touches; the model's replacement (with code
    around the lines sent too) shows as a diff, taken in one undo step. Lines changed meanwhile: not taken. The hub's
    refusal is said. «Объяснить» - a new chat of the project, asked at once; «Спросить в чате» - the input holds it;
    both with the path, the lines and the code."""
    client, view, projects = app.client, app.editor, app.projects
    tabs = Tabs(view)
    rewriter = view.rewriter
    projects.openProject("p1")
    source = "def total(items):\n    total = 0\n    for i in items:\n        total += i\n    return total\n"
    client.files["src/total.py"] = source
    key = "p1:src/total.py"
    view.open("p1", "src/total.py")
    wait_until(lambda: view.active == key and not view.busy)
    start, end = source.index("total = 0") + 2, source.index("total += i") + 3
    rewriter.begin(key, start, end)  # inside lines 2 and 4: the lines 2-4 whole
    assert rewriter.open and (rewriter.start, rewriter.end) == (source.index("    total"), source.index("\n    return"))
    rewriter.ask("через sum")
    wait_until(lambda: rewriter.ready)
    asked = client.edits[-1]
    assert asked["selected"] == "    total = 0\n    for i in items:\n        total += i"
    assert asked["instruction"] == "через sum"
    assert asked["before"] == "def total(items):\n" and asked["after"] == "\n    return total\n"
    assert sorted(r["kind"] for r in rewriter.rows) == ["+", "-", "-", "-"]
    rewriter.accept()
    assert tabs[key].toPlainText() == "def total(items):\n    return sum(items)\n    return total\n"
    assert not rewriter.open
    tabs[key].undo()  # one step
    assert tabs[key].toPlainText() == source

    rewriter.begin(key, 0, 0)  # the cursor's line
    rewriter.ask("переименуй")
    wait_until(lambda: rewriter.ready)
    typed(tabs[key], "#", 0)  # changed meanwhile: not taken
    rewriter.accept()
    assert "изменился" in rewriter.error and tabs[key].toPlainText().startswith("#def total")
    rewriter.close()
    client.edit_refused = ("no_model", "Правка: модель не выбрана — роль «Правка в редакторе» в настройках моделей")
    rewriter.begin(key, 0, 0)
    rewriter.ask("что-нибудь")
    wait_until(lambda: rewriter.error)
    assert rewriter.error.startswith("Правка: модель не выбрана") and not rewriter.ready
    rewriter.close()
    client.edit_refused = None

    rewriter.explain(key, start, end)  # a new chat of the project, asked at once
    wait_until(lambda: client.sent)
    said = client.sent[-1][1]
    assert said.startswith("Объясни этот код из `src/total.py`, строки 2–4:\n```python\n    total = 0")
    assert ("create", "p1") in client.log
    rewriter.askInChat(key, 0, 0)  # the input holds it, for the person's question
    assert app.pane.draftFor("").startswith("Про код из `src/total.py`, строка 1:\n```python\n#def total")

    # (Ч46) what is typed in a new chat and not sent yet stays: the ordinary new chat's, the project's next session's
    app.newChat()
    assert app.pane.draftFor("") == ""  # not the session's: the old code gave every new chat the one text
    app.pane.keepDraft("недописанный вопрос о погоде")
    app.newProjectChat()
    app.pane.keepDraft("мысль о сеансе")
    rewriter.askInChat(key, 0, 0)
    assert app.pane.draftFor("").startswith("мысль о сеансе\n\nПро код из `src/total.py`, строка 1:")
    app.newChat()
    assert app.pane.draftFor("") == "недописанный вопрос о погоде"  # the old code: the quoted code in its place


# --- a character Qt counts twice (the audit of internal errors, ВО49) ---


def test_a_smiley_in_the_file_shifts_nothing(app):  # noqa: F811
    """ВО49: Qt counts a text in UTF-16 units - a smiley is two - and Python in characters; the editor took Qt's
    positions as Python's indices, so every smiley before the cursor shifted what it cut by one. Ctrl+I under a line
    with a smiley: the model gets the whole line and the code around it, and that line is replaced. The same with the
    smiley in the line itself. The list of names: the name before the cursor, replaced where it begins. F12 at a name
    after a smiley. Enter keeps the indent of what is before the cursor, Tab's selection ends where the line does, the
    bottom line counts characters. Grey text: asked with the text up to the cursor, and a smiley typed that it begins
    with keeps the rest. «Объяснить» quotes the line."""
    client, view, projects = app.client, app.editor, app.projects
    tabs = Tabs(view)
    rewriter, grey, completer = view.rewriter, view.ghost, view.completer
    projects.openProject("p1")
    source = '# 😀 smile\ndef go():\n    s = "😀"; go()\n    return s\n'
    client.files["src/smile.py"] = source
    key = "p1:src/smile.py"
    view.open("p1", "src/smile.py")
    wait_until(lambda: view.active == key and not view.busy)
    document = tabs[key]

    def line(number: int):
        return document.findBlockByNumber(number - 1)

    def end_of(number: int) -> int:
        return line(number).position() + line(number).length() - 1

    rewriter.begin(key, line(2).position() + 2, line(2).position() + 2)  # Ctrl+I in the line under the smiley's
    assert (rewriter.start, rewriter.end) == (line(2).position(), end_of(2))
    client.edit_answer = "def go(): # 😀"
    rewriter.ask("пометь")
    wait_until(lambda: rewriter.ready)
    asked = client.edits[-1]
    assert asked["selected"] == "def go():" and asked["before"] == "# 😀 smile\n"
    assert asked["after"] == '\n    s = "😀"; go()\n    return s\n'
    assert rewriter.accept() == end_of(2)  # the cursor after what was put in: Qt's position
    assert document.toPlainText() == source.replace("def go():", "def go(): # 😀")
    document.undo()
    assert document.toPlainText() == source

    rewriter.begin(key, line(3).position(), line(3).position() + 1)  # the smiley is in the line itself
    assert (rewriter.start, rewriter.end) == (line(3).position(), end_of(3))
    rewriter.ask("ещё")
    wait_until(lambda: rewriter.ready)
    assert client.edits[-1]["selected"] == '    s = "😀"; go()' and client.edits[-1]["after"] == "\n    return s\n"
    rewriter.close()

    after_name = line(3).position() + len('    s = "😀"; go') + 1  # the smiley: one unit more
    completer.update(key, after_name, True)  # Ctrl+Space right after `go`
    assert completer.start == after_name - 2  # the name begins two back, not «no name here»
    completer.close()
    completer.read_tabs()
    wait_until(lambda: key in completer._read)
    placed = []
    view.placed.connect(lambda where, at: placed.append((where, at)))
    completer.define(key, after_name)  # F12 right after the name: its definition, line 2
    wait_until(lambda: placed)
    assert placed[-1] == (key, line(2).position())

    view.locate(key, end_of(1))
    assert view.position == "Строка 1, столбец 10"  # nine characters before the cursor, not ten units
    assert editor.newline(document, after_name, after_name, "    ") == after_name + 5  # Enter before the bracket:
    assert line(3).text() == '    s = "😀"; go' and line(4).text() == "    ()"  # it is not before the cursor
    document.undo()
    assert editor.tab(document, line(3).position(), end_of(3), "    ", False) == (line(3).position(), end_of(3))
    document.undo()
    assert document.toPlainText() == source

    client.complete_pieces = ("😀 ok",)
    at = end_of(2)
    view.locate(key, at)
    grey.typed(key, at, "")
    wait_until(lambda: grey.text == "😀 ok" and not app.bg.busy)
    asked = client.completions[-1]
    assert asked["before"] == "# 😀 smile\ndef go():" and asked["after"] == '\n    s = "😀"; go()\n    return s\n'
    assert grey.position == at
    typed(document, "😀", at)
    grey.typed(key, at + 2, "😀")  # what the grey text begins with: the rest stays, two units on
    assert grey.text == " ok" and grey.position == at + 2
    grey.dismiss()

    rewriter.explain(key, line(3).position() + 1, line(3).position() + 1)
    wait_until(lambda: client.sent)
    assert client.sent[-1][1].endswith('`src/smile.py`, строка 3:\n```python\n    s = "😀"; go()\n```')
