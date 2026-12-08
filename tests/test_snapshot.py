"""A picture of a web page for a model that sees pictures (stage 61.7): drawn by the real Edge without a window, only
this computer's pages and a project's or a task's HTML files, nothing fetched from the internet; a coordinator that
sees pictures gets the tool and the picture."""

import base64
import ctypes
import http.client
import json
import os
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psutil
import pytest
from PySide6.QtGui import QImage

from hub import agents, pagecheck, projects, snapshot
from hub import chat as chat_module
from hub.gateway.base import Model
from tests.folder_link import folder_link
from tests.test_agents import ByTask, ended, outputs, plug, profile
from tests.test_tools import hub  # noqa: F401 - the hub fixture

pytestmark = pytest.mark.skipif(snapshot.edge() is None, reason="no browser for pages on this computer (Edge; Chrome)")

LATE = "#00ccff"  # the colour a page's script gives it after a second
PAGE = ("<!doctype html><html><body style='margin:0;background:#ffcc00'><h1>ждём</h1>"
        "<img src='http://example.org/far.png'>"
        "<script>setTimeout(() => { document.body.style.background = '" + LATE + "' }, 1000)</script>"
        "</body></html>")  # fmt: skip


def picture(data):
    image = QImage.fromData(data, "PNG")
    assert not image.isNull()
    return image


class Pages:
    """A server on this computer: the page to every GET (/slow - after 15 s), and every request it got - a proxy's
    too (the whole URL)."""

    def __init__(self):
        self.asked = []
        pages = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args) -> None:
                pass

            def do_GET(self) -> None:
                pages.asked.append(self.path)
                if self.path == "/slow":
                    time.sleep(15)
                body = PAGE.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True  # a /slow one still asleep does not hold the test's end
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def pages():
    found = Pages()
    yield found
    found.close()


def test_a_page_of_this_computer_is_drawn_and_nothing_goes_to_the_internet(pages, monkeypatch):
    """localhost, 127.0.0.1, [::1] - not AFO's own ports, not a site, not a file:// address; the page's scripts run
    before the picture; a request beyond this computer goes to the proxy that is not there - here a server of the test
    stands in for it and sees the request come; a page that does not come in time is given up, Edge stopped - the
    process started and the ones it hands the page to (Edge 157 ends the one started at once, the picture comes
    later); none of them is left after the picture either."""
    own = {8765, 8080}
    assert snapshot.page_url(f"http://localhost:{pages.port}/app", own) == f"http://localhost:{pages.port}/app"
    assert snapshot.page_url("http://[::1]:5173/", own) and snapshot.page_url("https://127.0.0.1:3000", own)
    for url, said in [("http://127.0.0.1:8765/v1/models", "AFO's own"), ("http://localhost:8080/", "AFO's own"),
                      ("https://example.org/", "not this computer"), ("http://192.168.1.5:80/", "not this computer"),
                      ("file:///C:/Windows/win.ini", "`url`"), ("http://localhost:99999/", "`url`"), ("", "`url`"),
                      ("ftp://localhost/", "`url`")]:  # fmt: skip
        with pytest.raises(snapshot.SnapshotError, match=said):
            snapshot.page_url(url, own)
    assert snapshot.size({}) == (snapshot.WIDTH, snapshot.HEIGHT) and snapshot.size({"width": 640}) == (640, 800)
    for wrong in ({"width": 100}, {"height": 5000}, {"width": True}, {"width": "640"}):
        with pytest.raises(snapshot.SnapshotError):
            snapshot.size(wrong)
    profiles = set(Path(tempfile.gettempdir()).glob("afo-snapshot-*"))
    drawing = {process.pid for process in snapshot._left("afo-snapshot-")}  # Edge's processes of snapshots now
    stand_in = Pages()  # the proxy beyond which the internet would be
    monkeypatch.setattr(snapshot, "NOWHERE", f"http://127.0.0.1:{stand_in.port}")
    try:
        data = snapshot.take(f"http://localhost:{pages.port}/app", 640, 400)
    finally:
        stand_in.close()
    image = picture(data)
    assert (image.width(), image.height()) == (640, 400)
    assert image.pixelColor(320, 300).name() == LATE  # the page's script ran before the picture
    assert "/app" in pages.asked
    assert "http://example.org/far.png" in stand_in.asked  # the picture from the internet went to the proxy only
    assert {process.pid for process in snapshot._left("afo-snapshot-")} <= drawing  # Edge ended after the picture
    began = time.monotonic()
    with pytest.raises(snapshot.SnapshotError, match="not drawn in 3 s"):
        snapshot.take(f"http://127.0.0.1:{pages.port}/slow", timeout_s=3)
    assert time.monotonic() - began < 10  # Edge was stopped, not waited for
    assert {process.pid for process in snapshot._left("afo-snapshot-")} <= drawing  # and the ones it left drawing
    assert set(Path(tempfile.gettempdir()).glob("afo-snapshot-*")) == profiles  # no profile left behind


def test_a_projects_html_file_is_drawn_and_no_other(tmp_path):
    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "index.html").write_bytes(PAGE.encode())
    (tmp_path / "app.py").write_bytes(b"print('hi')\n")
    (tmp_path / ".env.html").write_bytes(b"<p>TOKEN=x1y2z3</p>")
    page = snapshot.page_file(tmp_path, "site\\index.html")
    assert page == snapshot.FilePage(tmp_path, "site/index.html")  # not a file:// address (ВО2): its folder's server
    # a full path, as the hub's tools read one (a Mac's from `/`, M1.4б): into the project - its file; else refused
    assert snapshot.page_file(tmp_path, str(tmp_path / "site" / "index.html")) == page
    elsewhere = "C:/Windows/x.html" if os.name == "nt" else "/etc/x.html"
    for path, said in [("app.py", "only an HTML file"), ("none.html", "no such file"), ("", "`path`"),
                       ("../outside.html", "leaves the project"), (elsewhere, "leaves the project"),
                       (".env.html", "a file of secrets")]:  # fmt: skip
        with pytest.raises(snapshot.SnapshotError, match=said):
            snapshot.page_file(tmp_path, path)
    image = picture(snapshot.take(page, 400, 300))
    assert (image.width(), image.height()) == (400, 300) and image.pixelColor(200, 250).name() == LATE


def asked(files, path, host=None, method="GET", mark=True):
    """What the server of a page's files answers a request as it is written - the path is not tidied on the way, as
    a browser would: (status, the reason said, the body). `mark`: the path is put after the picture's own mark, as
    its page's address has it (ВО74) - a path that does not begin with «/» is sent as it is."""
    connection = http.client.HTTPConnection("127.0.0.1", files.port, timeout=10)
    if mark and path.startswith("/") and getattr(files, "mark", None):
        path = f"/{files.mark}{path}"
    try:
        connection.putrequest(method, path, skip_host=True)
        connection.putheader("Host", host or f"127.0.0.1:{files.port}")
        connection.endheaders()
        response = connection.getresponse()
        return response.status, response.reason, response.read()
    finally:
        connection.close()


def listening():
    """The ports this process listens on."""
    return {c.laddr.port for c in psutil.Process().net_connections(kind="tcp") if c.status == psutil.CONN_LISTEN}


def test_the_server_of_a_pages_files_gives_the_projects_files_and_nothing_else(tmp_path, monkeypatch):
    """ВО2: the server a file's page comes through gives the files inside its folder, by their kind, and refuses -
    404, written down - a secret file under every name Windows opens it by, a file outside the folder however the
    path is spelled, what a junction or a hard link leads to, the hub's own data inside the project, and a request
    that names the server otherwise. It listens on 127.0.0.1 only, and after close() on nothing."""
    root = tmp_path / "proj"
    (root / "site" / "deep").mkdir(parents=True)
    (root / "data").mkdir()
    (root / "site" / "index.html").write_bytes(b"<p>page</p>")
    (root / "site" / "app.js").write_bytes(b"let a = 1\n")
    (root / "site" / "style.css").write_bytes(b"p { color: red }\n")
    (root / "site" / "two words.txt").write_bytes(b"words")
    (root / ".env").write_bytes(b"TOKEN=x1y2z3\n")
    (root / "data" / "hub.db").write_bytes(b"the hub's own")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_bytes(b'[remote "origin"]\n\turl = https://me:token@example.org/x.git\n')
    (tmp_path / "outside.html").write_bytes(b"<p>outside</p>")
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere" / "far.html").write_bytes(b"<p>far</p>")
    monkeypatch.setattr(projects, "HUB_DATA", (root / "data").resolve())
    os.link(root / ".env", root / "site" / "notes.txt")  # another name of the secret file
    folder_link(tmp_path / "elsewhere", root / "site" / "way-out")
    before = listening()
    files = snapshot.Files(root)
    try:
        assert files.port in listening() - before
        (mine,) = [c for c in psutil.Process().net_connections(kind="tcp") if c.laddr.port == files.port]
        assert mine.laddr.ip == "127.0.0.1"  # this computer only
        assert asked(files, "/site/index.html") == (200, "OK", b"<p>page</p>")
        assert asked(files, "/site/index.html?v=2#top")[0] == 200 and asked(files, "/site/two%20words.txt")[0] == 200
        assert asked(files, "/site/index.html", method="HEAD") == (200, "OK", b"")
        connection = http.client.HTTPConnection("127.0.0.1", files.port, timeout=10)
        kinds = {}
        for name in ("index.html", "app.js", "style.css"):
            connection.request("GET", f"/{files.mark}/site/{name}")  # after the picture's mark (ВО74)
            kinds[name] = connection.getresponse().getheader("Content-Type")
            connection.close()
        assert kinds == {"index.html": "text/html", "app.js": "text/javascript", "style.css": "text/css"}
        assert asked(files, "/site/none.png") == (404, snapshot.NO_FILE, b"")
        assert asked(files, "/site/")[:2] == (404, snapshot.NO_FILE) and asked(files, "/")[0] == 404  # no listing
        assert asked(files, "/favicon.ico")[0] == 204  # Edge's own question: not an error of the page
        assert asked(files, "//127.0.0.1/C$/Windows/win.ini")[:2] == (404, snapshot.NO_FILE)  # a path in the folder
        assert [asked(files, device)[0] for device in ("/NUL", "/site/CON", "/site/aux.html")] == [404, 404, 404]
        files.refused.clear()  # a device of Windows is «outside» or «no such file», as the system names it
        assert asked(files, "/site/index.html", method="POST")[0] == 501 and files.refused == []
        short = _short(root / ".env")
        # a full path: Windows' /C:/... names a drive - refused; a Mac's //Users/... is a path inside the folder
        full = "/" + (tmp_path / "outside.html").as_posix()
        secret = ["/.env", "/.ENV", "/.env.", "/.env%20", "/.env::$DATA", "/%2eenv", "/site/../.env",
                  "/site/notes.txt", *([f"/{short}"] if short else [])]  # fmt: skip
        outside = ["/../outside.html", "/%2e%2e/outside.html", "/site/..%2f..%2foutside.html", "/..%5coutside.html",
                   "/site\\..\\..\\outside.html", *([full] if os.name == "nt" else []),
                   "/C:/Windows/win.ini", "/C%3A/Windows/win.ini", "/%5c%5c127.0.0.1%5cC$%5cWindows%5cwin.ini",
                   "/site/index.html::$DATA", "/site/index.html.", "/site/index.html%20", "/site/way-out/far.html",
                   "/data/hub.db", "/.git/config", "/.GIT/config",
                   f"http://127.0.0.1:{files.port}/site/index.html"]  # fmt: skip
        for path in secret + outside:
            status, why, body = asked(files, path)
            assert (status, body) == (404, b"") and why in (snapshot.SECRET, snapshot.OUTSIDE), (path, status, why)
        assert [why for _path, why in files.refused if why == snapshot.SECRET] and len(files.refused) >= len(secret)
        assert {path for path, _why in files.refused} == set(secret + outside)
        if os.name != "nt":
            assert asked(files, full) == (404, snapshot.NO_FILE, b"")  # not there inside: nothing of the disk given
        for name in ("localhost", "evil.example", f"127.0.0.1:{files.port + 1}"):  # another site that names this one
            assert asked(files, "/site/index.html", host=name)[:2] == (404, snapshot.OUTSIDE)
        other = snapshot.Files(tmp_path / "elsewhere")  # two pictures at once: each its own server and folder
        try:
            assert other.port != files.port and asked(other, "/far.html")[0] == 200
            assert asked(other, "/site/index.html")[0] == 404 and asked(files, "/far.html")[0] == 404
        finally:
            other.close()
    finally:
        files.close()
    assert listening() == before and not [t for t in threading.enumerate() if t.name.startswith("afo-page-files")]
    with pytest.raises(OSError):
        asked(files, "/site/index.html")


def test_another_program_gets_nothing_a_key_is_not_drawn_and_the_models_ports_are_closed(tmp_path):
    """The internal errors' audit, ВО74, the rest after ВО2: (1) any program of this computer that found the port in
    the picture's second or two got the project's files - only the Host header was looked at; now the page's address
    has a mark of its own (the first part of the path), and a request without it - or without the cookie the page's
    own answer gave Edge, for an address from the root (`/assets/app.js`) - is 404. (2) A file with an ordinary name
    holding a key was given as it was, and drawn; now a text file goes through the secret filter. (3) The models'
    own servers llama-swap starts were open to the page's requests; now the ports the program on llama-swap's port
    started listen on are closed as AFO's own are - read from the system's list of connections, llama-swap is asked
    nothing. Real servers, real Edge, real processes."""
    import subprocess
    import sys

    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "index.html").write_bytes(b"<link rel='stylesheet' href='/site/style.css'><body>")
    (tmp_path / "site" / "style.css").write_bytes(b"body { background: #3366ff }\n")
    key = "sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcd"
    (tmp_path / "site" / "config.js").write_bytes(f'const API_KEY = "{key}";\nlet ready = "да";\n'.encode())
    files = snapshot.Files(tmp_path)
    try:
        assert asked(files, "/site/index.html", mark=False)[0] == 404  # on the old code: 200 to whoever asked
        assert files.refused[-1] == ("/site/index.html", snapshot.OUTSIDE)
        page = files.address("site/index.html")
        path = page.removeprefix(f"http://127.0.0.1:{files.port}")
        assert path.endswith("/site/index.html") and path != "/site/index.html"
        connection = http.client.HTTPConnection("127.0.0.1", files.port, timeout=10)
        connection.request("GET", path)
        answer = connection.getresponse()
        assert answer.status == 200 and answer.read().startswith(b"<link")
        cookie = answer.getheader("Set-Cookie").split(";")[0]
        connection.close()
        for header, status in ((cookie, 200), ("afo-page=a-guess", 404), ("", 404)):
            connection = http.client.HTTPConnection("127.0.0.1", files.port, timeout=10)
            connection.request("GET", "/site/style.css", headers={"Cookie": header} if header else {})
            assert connection.getresponse().status == status, header
            connection.close()
        status, _why, body = asked(files, path.replace("index.html", "config.js"), mark=False)
        assert status == 200 and key not in body.decode() and "[REDACTED]" in body.decode()  # old: the key as it was
        assert 'let ready = "да"' in body.decode()
    finally:
        files.close()
    picture_of = picture(snapshot.take(snapshot.page_file(tmp_path, "site/index.html"), 400, 300))
    assert picture_of.pixelColor(200, 150).name() == "#3366ff"  # the style from the root came with the cookie

    child = ("import socket, time; s = socket.create_server(('127.0.0.1', 0)); print(s.getsockname()[1], flush=True);"
             " time.sleep(60)")  # fmt: skip
    parent = ("import socket, subprocess, sys, time; s = socket.create_server(('127.0.0.1', 0));"
              f" c = subprocess.Popen([sys.executable, '-c', {child!r}], stdout=subprocess.PIPE, text=True);"
              " print(s.getsockname()[1], c.stdout.readline().strip(), flush=True); time.sleep(60)")  # fmt: skip
    swap = subprocess.Popen([sys.executable, "-c", parent], stdout=subprocess.PIPE, text=True)  # llama-swap and a
    try:  # model it started, each on its own port
        swap_port, model_port = map(int, swap.stdout.readline().split())
        rules = snapshot.closed({swap_port})
        assert f"MAP *:{model_port} ~NOTFOUND" in rules[0] and f"MAP *:{swap_port} ~NOTFOUND" in rules[0], rules
    finally:
        for process in [*psutil.Process(swap.pid).children(recursive=True), psutil.Process(swap.pid)]:
            process.kill()
        swap.wait(10)


def _short(path):
    """The 8.3 name Windows keeps for a file, when the disk keeps them and it differs (a Mac keeps none)."""
    if os.name != "nt":
        return None
    buffer = ctypes.create_unicode_buffer(600)
    if not ctypes.windll.kernel32.GetShortPathNameW(str(path), buffer, 600):
        return None
    name = Path(buffer.value).name
    return name if name.casefold() != path.name.casefold() else None


def test_the_server_of_a_pages_files_is_gone_when_the_picture_is_not_taken(tmp_path):
    """Edge that does not start, a page not drawn in time, a check that fails: the server of the page's files is
    closed all the same - nothing listens, no thread of it is left; and two pictures at once do not share one."""
    for name, colour in (("a", "#112233"), ("b", "#445566")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "index.html").write_bytes(f"<body style='background:{colour}'>".encode())
    page = snapshot.page_file(tmp_path / "a", "index.html")
    before = listening()

    def gone():
        return listening() == before and not [t for t in threading.enumerate() if t.name.startswith("afo-page-files")]

    with pytest.raises(snapshot.SnapshotError, match="Edge did not start"):
        snapshot.take(page, program=tmp_path / "no-edge.exe")
    assert gone()
    with pytest.raises(snapshot.SnapshotError, match="not drawn in 0 s"):
        snapshot.take(page, timeout_s=0.2)
    assert gone()
    with pytest.raises(snapshot.SnapshotError):
        pagecheck.check(page, [800], picture=False, timeout_s=0.2)
    assert gone()
    drawn = {}

    def draw(name):
        drawn[name] = snapshot.take(snapshot.page_file(tmp_path / name, "index.html"), 400, 300)

    both = [threading.Thread(target=draw, args=(name,)) for name in ("a", "b")]
    for thread in both:
        thread.start()
    for thread in both:
        thread.join(60)
    assert {name: picture(data).pixelColor(200, 150).name() for name, data in drawn.items()} == {
        "a": "#112233", "b": "#445566"}  # fmt: skip
    assert gone()


def _eyes(hub, name, locality, scripts, **extra):  # noqa: F811
    """A ByTask whose model sees pictures."""
    provider = ByTask(name, locality, scripts, pause=0.02, **extra)
    provider.models = [Model(f"{name}/echo", name, "echo", "Echo", locality, {"vision": True}, {})]
    return plug(hub, provider)


def _write_page(path="site/page.html"):
    return {"Сделай страницу": [{"name": "write_file", "input": {"project": "proj", "path": path, "content": PAGE}}]}


def test_a_coordinator_that_sees_pictures_looks_at_the_page_its_task_made(hub, repo):  # noqa: F811
    """61.7: a coordinator whose model sees pictures gets page_snapshot with its batches; the page a task wrote in
    its copy is drawn, kept with the chat (the window shows it under the call) and comes to the model with its next
    request; AFO's own pages are not drawn. A coordinator whose model does not see pictures does not get the tool."""
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    own = hub.app.state.settings.port
    look = [{"id": "s1", "name": "page_snapshot", "input": {"task_id": "a", "path": "site/page.html", "width": 640,
                                                            "height": 400}},
            {"id": "s2", "name": "page_snapshot", "input": {"url": f"http://127.0.0.1:{own}/v1/runs"}}]  # fmt: skip
    provider = _eyes(hub, "eyes", "local", {"Сделай": [[{"id": "b1", "name": "delegate_tasks", "input": {"tasks": [
        {"task_id": "a", "agent_profile": "Верстальщик", "prompt": "Сделай страницу"}]}}], look]},
        work=_write_page())  # fmt: skip
    profile(hub, name="Верстальщик", model_id="eyes/echo", tools=["write_file"], project_ids=[pid])
    boss = profile(hub, name="Координатор", model_id="eyes/echo", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    assert ended(hub, run_id, timeout=60)["status"] == "done"
    assert "page_snapshot" in [t["name"] for t in provider.calls[0][2]]  # given with delegate_tasks to one that sees
    _board, taken, refused = outputs(hub, run_id)
    assert taken["error"] is False and taken["media_type"] == "image/png" and taken["blob"]  # kept: shown under it
    assert taken["output"].startswith("The picture of site/page.html of task a («proj»), 640x400 pixels")
    assert refused["error"] is True and "AFO's own" in refused["output"]
    after = next(m for _ref, messages, _tools in provider.calls for m in messages if m.get("images"))
    assert after["role"] == "user" and after["content"] == chat_module.SNAPSHOTS_SHOWN
    (shown,) = after["images"]
    image = picture(base64.b64decode(shown["data"]))
    assert shown["media_type"] == "image/png" and (image.width(), image.height()) == (640, 400)
    assert image.pixelColor(320, 300).name() == LATE  # the page as the task left it in its copy
    assert not (repo / "site").exists()  # it is in the task's copy only
    plug(hub, ByTask("fake", "local", {}))
    blind = profile(hub, name="Слепой", model_id="fake/echo", tools=["delegate_tasks"])

    def tools_of(conn):
        run = agents.create_run(conn, agents.get_profile(conn, blind["id"]), "Сделай", [])
        return [t["name"] for t in json.loads(conn.execute("SELECT tools FROM conversations WHERE id = ?",
                                                           (run,)).fetchone()["tools"])]  # fmt: skip

    assert "task_diff" in (names := hub.app.state.db.call(tools_of)) and "page_snapshot" not in names


def test_a_cloud_coordinator_is_not_shown_a_local_only_projects_page(hub, repo):  # noqa: F811
    """D10: a local agent made the page in a local-only project - a cloud coordinator that sees pictures is not shown
    it."""
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]  # local-only by default (D10)
    look = [{"id": "s1", "name": "page_snapshot", "input": {"task_id": "a", "path": "site/page.html"}}]
    _eyes(hub, "cloudy", "cloud", {"Сделай": [[{"id": "b1", "name": "delegate_tasks", "input": {"tasks": [
        {"task_id": "a", "agent_profile": "Верстальщик", "prompt": "Сделай страницу"}]}}], look]})  # fmt: skip
    plug(hub, ByTask("fake", "local", {}, pause=0.02, work=_write_page()))
    profile(hub, name="Верстальщик", tools=["write_file"], project_ids=[pid])
    boss = profile(hub, name="Координатор", model_id="cloudy/echo", tools=["delegate_tasks"])
    run_id = hub.post(f"/v1/agents/{boss['id']}/runs", json={"task": "Сделай"}).json()["id"]
    assert ended(hub, run_id, timeout=60)["status"] == "done"
    _board, refused = outputs(hub, run_id)
    assert refused["error"] is True and refused["output"] == agents.LOCAL_PAGES.format(name="proj")
    assert not refused.get("blob")
