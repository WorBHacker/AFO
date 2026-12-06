"""The model checks its own page («Стабилизация», portion 5; the user's complaint 7 of 2026-11-27): page_check opens
it in the real Edge without a window at two or three widths and says in words what is wrong - the console's errors,
the CSS the browser dropped, blocks past the edge or of zero size, pictures not shown; a model that sees pictures
gets the page's picture too. Nothing is fetched from the internet."""

import base64
import logging
import re
import sys
import time
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage

from hub import chat as chat_module
from hub import pagecheck, snapshot
from hub.gateway.base import Model
from tests.test_autonomous import Scripted, use
from tests.test_changes import finished
from tests.test_snapshot import pages  # noqa: F401 - the fixture: a server of this computer
from tests.test_tools import hub  # noqa: F401 - the hub fixture

needs_edge = pytest.mark.skipif(snapshot.edge() is None, reason="no browser for pages on this computer (Edge; Chrome)")

STYLE = """/* a comment; with { braces } */
.card { colr: red; display: flexbox; color: var(--ink) !important; --ink: #123; -moz-appearance: none }
.a:hovr { color: blue }
.wide { width: 600px; height: 20px; background: url("data:image/svg+xml;utf8,<svg></svg>") }
.z { height: 0; overflow: hidden }
@media (max-width: 500px) { .b { gap: 2px; colour: x } }
@font-face { font-family: X; src: url(x.woff2); font-display: swap }
@keyframes spin { from { transform: rotate(0deg) } to { transfrom: rotate(1turn) } }
.n { color: red; &:hover { color: bleu } }
@tailwind base;
"""
PAGE = """<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="style.css"><link rel="stylesheet" href="https://fonts.example.com/inter.css">
</head><body style="margin: 0">
<div class="card">карточка</div><div class="wide">широкий</div><div class="z">не видно</div>
<p style="widht: 3px">абзац</p><img src="missing.png" alt="">
<script src="app.js"></script></body></html>"""
APP = "console.error('bad thing', 42);\ndocument.getElementById('nope').addEventListener('click', () => {});\n"
CLEAN = ("<!doctype html><html><head><meta name='viewport' content='width=device-width'><style>body { margin: 0; "
         "font: 16px sans-serif } main { max-width: 900px; margin: auto; padding: 8px }</style></head><body><main>"
         "<h1>Готово</h1><p>Всё на месте.</p></main></body></html>")  # fmt: skip


def site(root):
    (root / "site").mkdir(parents=True, exist_ok=True)
    phone = CLEAN.replace("<meta name='viewport' content='width=device-width'>", "")
    files = {"index.html": PAGE, "style.css": STYLE, "app.js": APP, "clean.html": CLEAN, "phone.html": phone}
    for name, text in files.items():
        (root / "site" / name).write_bytes(text.encode())  # LF, as written by a model
    return root / "site"


def test_the_browser_of_the_page_tools_is_edge_and_on_a_mac_else_chrome(tmp_path):
    """M5.3в: a Mac has no Edge of its own - the page tools take Edge from a folder of programs, else Chrome: the
    program inside its .app, run by the hub with its own empty profile like Edge on Windows; the model is told the
    browser it is (Windows: Edge, as always) and, when there is none, which ones would do."""
    assert snapshot.who(Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")) == "Edge"
    if sys.platform != "darwin":
        assert snapshot.missing("page_check") == "Microsoft Edge is not found on this computer: page_check needs it"
        return
    assert snapshot.missing("page_check") == (
        "neither Microsoft Edge nor Google Chrome is found on this Mac: page_check needs one of them")  # fmt: skip

    def put(name: str) -> Path:  # a program of a folder of programs, as the Mac lays an .app out
        program = tmp_path / f"{name}.app" / "Contents" / "MacOS" / name
        program.parent.mkdir(parents=True)
        program.write_text("#!/bin/sh\n")
        program.chmod(0o755)
        return program

    assert snapshot.edge([tmp_path]) is None
    chrome = put("Google Chrome")
    assert snapshot.edge([tmp_path]) == chrome and snapshot.who(chrome) == "Chrome"
    edge = put("Microsoft Edge")
    assert snapshot.edge([tmp_path]) == edge and snapshot.who(edge) == "Edge"  # Edge first, as on Windows
    real = snapshot.edge()  # this Mac's own, if it has one
    assert real is None or (real.parent.parts[-2:] == ("Contents", "MacOS")
                            and real.name in ("Microsoft Edge", "Google Chrome"))  # fmt: skip
    assert "--use-mock-keychain" in snapshot.QUIET  # a Mac's Chrome asks the Keychain otherwise: the Mac's window


def test_the_css_a_page_asks_for_is_read_piece_by_piece():
    """The pieces the browser is asked about, with their lines: the selectors of style rules (not a nested rule's,
    not a keyframe's), the declarations (not a custom property, not another browser's own, `!important` aside; a
    `;` inside url(...) or a string is not an end), at-rules no browser holds and what stands outside any rule; the
    descriptors of @font-face are not properties."""
    items = pagecheck.css_items(STYLE, "style.css")
    seen = [(i.where, i.kind, i.text) for i in items]
    assert ("style.css:2", "rule", ".card") in seen and ("style.css:3", "rule", ".a:hovr") in seen
    decls = {i.text: i for i in items if i.kind == "decl"}
    assert decls["colr: red"].rule == ".card" and decls["colr: red"].where == "style.css:2"
    assert decls["color: var(--ink) !important"].value == "var(--ink)"
    assert not any(t.startswith(("--ink", "-moz-")) for t in decls)
    assert decls['background: url("data:image/svg+xml;utf8,<svg></svg>")'].prop == "background"
    assert decls["colour: x"].where == "style.css:6" and decls["colour: x"].rule == ".b"
    assert "font-family: X" not in decls and "src: url(x.woff2)" not in decls  # descriptors
    assert decls["transfrom: rotate(1turn)"].rule == "to" and ("style.css:8", "rule", "from") not in seen
    assert decls["color: bleu"].rule == ".n" and not any(t == "&:hover" for _w, _k, t in seen)  # nested: relative
    assert ("style.css:10", "at", "@tailwind") in seen
    inline = pagecheck.css_items("widht: 3px; color: red", "the style attribute of `p`:", inside="")
    attribute = "the style attribute of `p`:"
    assert [(i.where, i.kind, i.prop, i.rule) for i in inline] == [(attribute, "decl", "widht", ""),
                                                                   (attribute, "decl", "color", "")]  # fmt: skip
    assert next(i.kind for i in pagecheck.css_items("color: red; .x { a: b }", "s.css")) == "stray"


@needs_edge
def test_a_page_with_mistakes_is_told_back_at_each_width(tmp_path):
    """The real Edge: a script's error and console.error with their places, a file not there, a sheet of the internet
    (not fetched - said apart: not the page's own error), every dropped piece of CSS and nothing of what the browser
    takes; at 375 px the block of 600 px goes past the right edge and the page is wider than the phone, not at 1280;
    a box of zero height that holds text, a picture that did not load (once, not as of zero size too). The picture
    of the first width when asked, and Edge is gone after the check."""
    page = snapshot.page_file(site(tmp_path), "index.html")
    before = {p.pid for p in snapshot._left("afo-check-")}
    found, shot = pagecheck.check(page, [1280, 375], picture=True)
    text = pagecheck.report(found, "site/index.html", picture=True)
    assert text.startswith("Page check of site/index.html at 1280, 375 px wide"), text
    assert "console.error: bad thing 42 - app.js:1" in text
    assert ("script error: Uncaught TypeError: Cannot read properties of null (reading 'addEventListener') - "
            "app.js:2") in text  # fmt: skip
    assert "not loaded: missing.png (no such file)" in text
    assert "Not loaded from the internet" in text and "https://fonts.example.com/inter.css" in text
    for said in ("style.css:2 `colr: red` in `.card` - there is no such property",
                 "style.css:2 `display: flexbox` in `.card` - the browser does not take this value",
                 "style.css:3 `.a:hovr` - the browser cannot read this selector",
                 "style.css:6 `colour: x` in `.b` - there is no such property",
                 "style.css:8 `transfrom: rotate(1turn)` in `to` - there is no such property",
                 "style.css:9 `color: bleu` in `.n` - the browser does not take this value",
                 "style.css:10 `@tailwind` - the browser does not know this at-rule",
                 "the style attribute of `p`: `widht: 3px` - there is no such property"):  # fmt: skip
        assert said in text, (said, text)
    for fine in ("var(--ink)", "gap: 2px", "font-display", 'url("data', "--ink", "-moz-"):
        assert fine not in text.split("CSS the browser dropped")[1].split("At ")[0], (fine, text)
    narrow = text.split("At 375 px:")[1]
    assert "the page is 600 px wide, wider than the phone's screen" in narrow
    assert "`div.wide` goes past the right edge: from 0 to 600 px" in narrow
    assert "`div.z` is 375x0 px - zero size" in narrow and '`img[src="missing.png"]` - the picture is not shown' in text
    wide = text.split("At 1280 px:")[1].split("At 375 px:")[0]
    assert "goes past" not in wide and wide.count("missing.png") == 1  # not shown - not «zero size» as well
    assert text.endswith("The page's picture at 1280x800 comes to you after this result.")
    image = QImage.fromData(shot, "PNG")
    assert (image.width(), image.height()) == (1280, 800)
    assert {p.pid for p in snapshot._left("afo-check-")} <= before


@needs_edge
def test_a_clean_page_is_told_clean_and_a_phone_hears_of_the_viewport(tmp_path, pages):  # noqa: F811
    """Nothing wrong - said so; a page of this computer's server is checked as well; a page without <meta
    name="viewport"> is laid out 980 px wide on a phone - said at the narrow width. No picture unless asked."""
    root = site(tmp_path)
    found, shot = pagecheck.check(snapshot.page_file(root, "clean.html"), [1280, 768, 375], picture=False)
    text = pagecheck.report(found, "site/clean.html", picture=False)
    assert shot is None and text.endswith("Nothing found: no console errors, no CSS dropped, nothing past the edge or "
                                          "of zero size, every picture shown."), text  # fmt: skip
    found, _ = pagecheck.check(snapshot.page_file(root, "phone.html"), [1280, 375], picture=False)
    text = pagecheck.report(found, "site/phone.html", picture=False)
    assert re.search(r'At 375 px:\n- there is no <meta name="viewport">: a phone lays the page out 98[01] px wide',
                     text), text  # fmt: skip
    served = f"http://127.0.0.1:{pages.port}/"
    found, _ = pagecheck.check(served, [800], picture=False)
    assert found["widths"][0].loaded and pages.asked
    assert pagecheck.widths_of({}) == [1280, 768, 375] and pagecheck.widths_of({"widths": [640, 640]}) == [640]
    for wrong in ([100], [1, 2, 3, 4], "1280", [True]):
        with pytest.raises(snapshot.SnapshotError):
            pagecheck.widths_of({"widths": wrong})


ALERT = "<!doctype html><html><body><script>alert('hello')</script><p>after the window</p></body></html>"
ASKING = ("<!doctype html><html><head><meta name='viewport' content='width=device-width'></head><body><script>"
          "alert('hello');\nconst sure = confirm('Sure?');\nconst name = prompt('Your name?', 'Bob');\n"
          "console.error('answered ' + sure + ' ' + name + ' ' + prompt(''));</script></body></html>")  # fmt: skip
ENDLESS = "<!doctype html><html><body><script>while (true) alert('again')</script></body></html>"


@needs_edge
def test_a_page_that_opens_an_alert_is_checked_and_its_windows_are_told(tmp_path):
    """ВО65: a page that opens alert(), confirm() or prompt() as it loads waited for the answer of the check, which
    never gave one - the load did not end, the check's own script got no answer, and after half a minute the model
    was told «Edge did not answer (Runtime.evaluate)», not a word of the page. The real Edge: the check presses OK
    in each window (a prompt is answered with its own default), the page is checked in seconds as any other, and
    the report says which windows it opened, with their text. A page that opens them without end is not checked,
    and that is said, with the text too. No Edge is left."""
    root = site(tmp_path)
    for name, page in {"alert.html": ALERT, "asking.html": ASKING, "endless.html": ENDLESS}.items():
        (root / name).write_bytes(page.encode())
    before = {p.pid for p in snapshot._left("afo-check-")}
    started = time.monotonic()
    found, _ = pagecheck.check(snapshot.page_file(root, "alert.html"), [1280, 375], picture=False)
    took = time.monotonic() - started
    text = pagecheck.report(found, "site/alert.html", picture=False)
    assert took < 15 and all(width.loaded for width in found["widths"]), (took, text)
    assert "The page opened dialog windows (1)" in text and "\n- alert: hello\n" in text, text
    assert "the check pressed OK" in text and "(at " not in text, text  # at both widths: no width is named
    found, _ = pagecheck.check(snapshot.page_file(root, "asking.html"), [800], picture=False)
    text = pagecheck.report(found, "site/asking.html", picture=False)
    assert "The page opened dialog windows (4)" in text, text
    for said in ("- alert: hello", "- confirm: Sure?", "- prompt: Your name? - answered with its own `Bob`",
                 "- prompt: (no text) - answered with an empty line",
                 "console.error: answered true Bob "):  # fmt: skip
        assert said in text, (said, text)
    started = time.monotonic()
    with pytest.raises(snapshot.SnapshotError, match="alert: again") as refused:
        pagecheck.check(snapshot.page_file(root, "endless.html"), [1280], picture=False)
    assert time.monotonic() - started < 15 and "one after another" in str(refused.value), refused.value
    assert {p.pid for p in snapshot._left("afo-check-")} <= before


GROUND, DOT, FAR = "#ffcc00", "#00aa00", "#ff0000"  # the page's own background, its picture, the file outside
FRAME = "<iframe style='display:block;border:0;width:300px;height:80px' src='{}'></iframe>"
FRAMED = ("<!doctype html><html><head><link rel='stylesheet' href='look/style.css'></head><body>{frames}"
          "<img src='look/dot.png' alt=''></body></html>")  # fmt: skip


def framed(root, *more):
    """A project whose page holds frames to its own `.env`, to a file beside the project (by a relative address and
    by a file: one) and to `more`, then a picture and a style sheet of the project. What the frames are named."""
    (root / "look").mkdir(parents=True, exist_ok=True)
    far = root.parent / "outside.html"
    far.write_bytes(f"<body style='margin:0;background:{FAR}'>OUTSIDE</body>".encode())
    (root / ".env").write_bytes(b"SECRET_TOKEN=MMMMMMMMMMMMMMMMMMMMMMMMMMMMMM\n" * 4)
    (root / "look" / "style.css").write_bytes(f"body {{ margin: 0; background: {GROUND} }} img {{ display: block }}"
                                              .encode())  # fmt: skip
    dot = QImage(60, 60, QImage.Format.Format_RGB32)
    dot.fill(QColor(DOT))
    assert dot.save(str(root / "look" / "dot.png"), "PNG")
    frames = {".env": ".env", "the file outside": "../outside.html", "the file outside, by file:": far.as_uri()}
    frames |= {address: address for address in more}
    page = FRAMED.format(frames="".join(FRAME.format(address) for address in frames.values()))
    (root / "frames.html").write_bytes(page.encode())
    return list(frames)


def seen_in_frames(data, names):
    """The frames of framed()'s page that show anything but the page's background, by their names; the picture and
    the style sheet of the project are drawn."""
    image = QImage.fromData(data, "PNG")
    assert not image.isNull()
    below = 80 * len(names)
    assert image.pixelColor(30, below + 30).name() == DOT  # the project's picture
    assert image.pixelColor(600, below + 30).name() == GROUND  # and its style sheet: the page's background
    ground = {QColor(GROUND).rgb()}
    return [name for k, name in enumerate(names)
            if {image.pixel(x, y) for x in range(300) for y in range(80 * k, 80 * k + 80)} != ground]  # fmt: skip


@needs_edge
def test_a_page_shows_no_secret_file_and_no_file_outside_the_project(tmp_path, caplog):
    """ВО2: a page of a project drew its `.env` and a file beside the project in its frames, and the picture went to
    the model. The page is drawn through the hub's own server now: it gives the project's files only, never a secret
    one, and a page that came over http cannot open a file: address - the frames stay empty (the page's background),
    the refusal is written down, page_check says the file was not loaded; the project's own picture and style sheet
    are drawn as before. page_snapshot and page_check go the same way."""
    names = framed(tmp_path / "proj")
    page = snapshot.page_file(tmp_path / "proj", "frames.html")
    with caplog.at_level(logging.WARNING, logger="hub.snapshot"):
        assert seen_in_frames(snapshot.take(page, 800, 400), names) == []
        found, shot = pagecheck.check(page, [1280], picture=True)
        assert seen_in_frames(shot, names) == []
    refused = [r.getMessage() for r in caplog.records if r.name == "hub.snapshot"]
    assert len([said for said in refused if ".env" in said and "secrets" in said]) == 2, refused  # each of the two
    assert all("outside.html" in said or ".env" in said for said in refused), refused
    text = pagecheck.report(found, "frames.html", picture=True)
    assert "not loaded: .env (a file of secrets: it is not shown)" in text, text
    assert "not loaded: outside.html (no such file)" in text and "favicon" not in text, text


TOOLS_OF = "SELECT tools FROM conversations WHERE id = ?"


class Eyes(Scripted):
    """Scripted, its model seeing pictures or not."""

    def __init__(self, name, script, vision):
        super().__init__(name, script)
        self.models = [Model(f"{name}/m", name, "m", name.title(), "local", {"vision": vision, "context": 65536}, {})]


@needs_edge
def test_a_chat_model_checks_its_page_and_one_that_sees_gets_its_picture(hub, repo):  # noqa: F811
    """In a chat with a project (and so in a goal, whose turns are the chat's): page_check is among the tools; the
    page the model wrote is checked, the words come as the call's result, the picture is kept with the chat (shown
    under the call) and comes to a model that sees pictures with its next request - a model that does not see them
    gets the words alone. AFO's own pages are not opened."""
    own = hub.app.state.settings.port
    write = ("write_file", {"project": "proj", "path": "site/index.html", "content": PAGE})
    check = ("page_check", {"project": "proj", "path": "site/index.html", "widths": [1024, 375]})
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    for vision in (True, False):
        name = "eyes" if vision else "blind"
        model = use(hub, Eyes(name, [[write], [check, ("page_check", {"url": f"http://127.0.0.1:{own}/v1/runs"})],
                                     "Вижу."], vision))  # fmt: skip
        conv = hub.post("/v1/conversations", json={}).json()["id"]
        assert hub.put(f"/v1/conversations/{conv}/projects", json={"project_ids": [pid]}).status_code == 200
        assert hub.put(f"/v1/conversations/{conv}/context", json={"mode": "trusted"}).status_code == 200
        sent = hub.post(f"/v1/conversations/{conv}/messages", json={"content": "Сделай страницу и проверь её",
                                                                    "model_id": f"{name}/m"})  # fmt: skip
        assert sent.status_code == 202, sent.text
        messages = finished(hub, conv)
        results = [b for m in messages for b in m["content"] if b.get("type") == "tool_result"]
        checked, refused = [b for b in results if b["name"] == "page_check"]
        assert checked["error"] is False and checked["output"].startswith("Page check of site/index.html of «proj»")
        assert "At 375 px:" in checked["output"] and "not loaded: style.css (no such file)" in checked["output"]
        assert refused["error"] is True and "AFO's own" in refused["output"]
        tools = hub.app.state.db.call(lambda c, conv=conv: c.execute(TOOLS_OF, (conv,)).fetchone()["tools"])
        assert '"name": "page_check"' in tools
        after = [m for m in model.prompts[-1] if m.get("images")]
        if vision:
            assert checked["blob"] and checked["media_type"] == "image/png"  # kept: the window shows it under the call
            assert checked["output"].endswith("The page's picture at 1024x800 comes to you after this result.")
            (shown,) = after
            assert shown["content"] == chat_module.SNAPSHOTS_SHOWN
            image = QImage.fromData(base64.b64decode(shown["images"][0]["data"]), "PNG")
            assert (image.width(), image.height()) == (1024, 800)
        else:
            assert not checked.get("blob") and not after and "picture at" not in checked["output"]


@needs_edge
def test_a_page_the_model_checks_shows_it_no_secret_and_no_page_of_afo_itself(hub, repo, pages):  # noqa: F811
    """ВО2 in a chat: the model writes a page with frames to the project's `.env`, to a file beside the project and
    to a port of AFO itself (here a server of the test stands in for the hub's own) and checks it. AFO's port is
    never asked - under no name of this computer - and the picture the model gets shows none of them."""
    names = framed(repo, f"http://127.0.0.1:{pages.port}/own", f"http://localhost:{pages.port}/own")
    hub.app.state.chat.own_ports = {*hub.app.state.chat.own_ports, pages.port}
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    look = f"<script>fetch('http://127.0.0.1:{pages.port}/asked').catch(() => 0)</script></body>"
    page = (repo / "frames.html").read_text(encoding="utf-8").replace("</body>", look)
    write = ("write_file", {"project": "proj", "path": "site.html", "content": page})
    model = use(hub, Eyes("eyes", [[write], [("page_check", {"project": "proj", "path": "site.html",
                                                              "widths": [1280]})], "Вижу."], True))  # fmt: skip
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    assert hub.put(f"/v1/conversations/{conv}/projects", json={"project_ids": [pid]}).status_code == 200
    assert hub.put(f"/v1/conversations/{conv}/context", json={"mode": "trusted"}).status_code == 200
    sent = hub.post(f"/v1/conversations/{conv}/messages", json={"content": "Сделай и проверь", "model_id": "eyes/m"})
    assert sent.status_code == 202, sent.text
    (checked,) = [b for m in finished(hub, conv) for b in m["content"]
                  if b.get("type") == "tool_result" and b["name"] == "page_check"]  # fmt: skip
    assert checked["error"] is False, checked["output"]
    assert pages.asked == []  # AFO's own port: not a frame's, not a script's request
    (shown,) = [m for m in model.prompts[-1] if m.get("images")]
    leaked = seen_in_frames(base64.b64decode(shown["images"][0]["data"]), names)
    assert not {".env", "the file outside", "the file outside, by file:"} & set(leaked), leaked
    assert "not loaded: .env (a file of secrets: it is not shown)" in checked["output"], checked["output"]
