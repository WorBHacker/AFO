"""A file by its link (stage 63.5; hub/fetched.py): the hub fetches it by the web tool's rules - never this computer
or its local network, each redirect checked again - into the data folder, within the limit of what it is for; a page
in place of a file, a file too large, a site that refuses are said in the person's words, and a fetch stopped or
failed leaves nothing on the disk."""

import http.server
import threading
import time

import pytest

from hub import web
from tests.test_changes import wait
from tests.test_tools import WS_HOST, hub  # noqa: F401 - the hub fixture

REPORT = ("Отчёт за ноябрь\n" * 40).encode("utf-8")
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
SHARE_PAGE = b"<!doctype html><html><head><title>Sign in</title></head><body>Sign in to see the file</body></html>"
SEEN: list[str] = []  # the paths the small cloud below was asked for
HEADERS: list[dict] = []  # and the headers of each request


@pytest.fixture
def cloud(monkeypatch):
    """A small cloud on this computer - which the hub refuses, so the test lets this one host through, as the web
    tool's own tests do (`web._local`)."""
    going = threading.Event()
    going.set()

    class Cloud(http.server.BaseHTTPRequestHandler):
        def _send(self, status, body=b"", kind="application/octet-stream", length=True, **headers):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            if length:
                self.send_header("Content-Length", str(len(body)))
            for name, value in headers.items():
                self.send_header(name.replace("_", "-"), value)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            SEEN.append(self.path)
            HEADERS.append(dict(self.headers))
            path = self.path.split("?")[0]
            if path == "/old":
                self._send(302, Location="/files/report.txt")
            elif path == "/files/report.txt":
                self._send(200, REPORT, "text/plain; charset=utf-8")
            elif path == "/named":
                self._send(200, b"%PDF-1.4 demo", "application/pdf", Content_Disposition=(
                    "attachment; filename=\"x.pdf\"; filename*=UTF-8''%D0%BE%D1%82%D1%87%D1%91%D1%82.pdf"))  # fmt: skip
            elif path == "/download":
                self._send(200, PNG, "image/png")
            elif path == "/page":
                self._send(200, SHARE_PAGE, "text/html; charset=utf-8")
            elif path == "/empty":
                self._send(200, b"")
            elif path == "/big":  # says it is large, and the hub does not read it
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", str(50 * 1024 * 1024))
                self.end_headers()
                self.wfile.write(b"PK" + b"\x00" * 4096)
            elif path == "/big-unsaid":  # does not say how large it is
                self._send(200, b"z" * 6000, length=False)
            elif path == "/gone":
                self._send(404, b"no such file")
            elif path == "/closed":
                self._send(403, b"sign in")
            elif path == "/to-local":
                self._send(302, Location="http://192.168.0.10/secret.txt")
            elif path == "/drip":  # a byte now and then, for as long as it is listened to
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", "100000")
                self.end_headers()
                try:
                    while going.is_set():
                        self.wfile.write(b"x")
                        self.wfile.flush()
                        time.sleep(0.02)
                except OSError:
                    pass
            else:
                self._send(404, b"?")

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Cloud)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    real = web._local
    monkeypatch.setattr(web, "_local", lambda address: address != "127.0.0.1" and real(address))
    SEEN.clear()
    HEADERS.clear()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    going.clear()
    server.shutdown()
    server.server_close()


def fetched(hub, url, kind="file"):  # noqa: F811 - the fixture's name
    """A fetch begun and waited for: its state at the end."""
    began = hub.post("/v1/fetches", json={"url": url, "kind": kind})
    assert began.status_code == 200, began.text
    fetch_id = began.json()["fetch"]["id"]
    return wait(lambda: (s := hub.get(f"/v1/fetches/{fetch_id}").json()["fetch"])["state"] != "loading" and s)


def left(data_dir):
    """What lies in the folder of fetched files now: the files' names."""
    folder = data_dir / "fetched"
    return sorted(p.name for p in folder.rglob("*") if p.is_file()) if folder.is_dir() else []


def test_a_file_is_fetched_by_its_link_as_the_web_tool_reads_a_page(hub, cloud, isolated_data_dir):  # noqa: F811
    # a redirect is followed; the file lies in the data folder under its own name, whole
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        began = hub.post("/v1/fetches", json={"url": f"{cloud}/old", "kind": "file"})
        assert began.status_code == 200, began.text  # on the old code: 404, the hub fetches no file
        fetch_id = began.json()["fetch"]["id"]
        told = []
        while not told or told[-1]["state"] == "loading":
            event = ws.receive_json()
            if event["type"] == "fetch.changed" and event["payload"]["fetch"]["id"] == fetch_id:
                told.append(event["payload"]["fetch"])
    done = told[-1]
    assert done["state"] == "done" and done["name"] == "report.txt" and done["error"] == ""
    assert done["got"] == done["total"] == len(REPORT) and done["picture"] is False
    path = isolated_data_dir / "fetched" / fetch_id / "report.txt"
    assert done["path"] == str(path) and path.read_bytes() == REPORT
    assert hub.get(f"/v1/fetches/{fetch_id}").json()["fetch"] == done
    # nothing of the person or the project goes with the request: no cookie, no token, a plain name of the program
    assert all("Authorization" not in h and "Cookie" not in h for h in HEADERS)
    assert {h["User-Agent"] for h in HEADERS} == {web.USER_AGENT}

    # the name the site gives the file - Russian too - and not the link's; a picture is known by its bytes, and one
    # with no name in the link has its kind's ending
    named = fetched(hub, f"{cloud}/named")
    assert named["state"] == "done" and named["name"] == "отчёт.pdf"
    picture = fetched(hub, f"{cloud}/download?id=7", "picture")
    assert picture["state"] == "done" and picture["name"] == "download.png" and picture["picture"] is True

    # the window's «убрать»: the file is gone with its folder, the fetch forgotten
    assert hub.delete(f"/v1/fetches/{fetch_id}").json() == {"deleted": fetch_id}
    assert not path.parent.exists() and hub.get(f"/v1/fetches/{fetch_id}").status_code == 404
    assert hub.delete(f"/v1/fetches/{fetch_id}").status_code == 200  # twice: the same answer


@pytest.mark.parametrize(
    ("url", "words"),
    [
        ("ftp://example.com/file.txt", "это не ссылка на файл"),
        ("просто слова", "это не ссылка на файл"),
        ("http://localhost:8080/file.txt", "этот компьютер или его локальная сеть"),
        ("http://127.0.0.1:8765/v1/info", "этот компьютер или его локальная сеть"),
        ("http://192.168.0.10/file.txt", "этот компьютер или его локальная сеть"),
    ],
)
def test_what_is_no_link_to_a_file_is_refused_at_once(hub, url, words, isolated_data_dir):  # noqa: F811
    refused = hub.post("/v1/fetches", json={"url": url, "kind": "file"})
    assert refused.status_code == 422 and words in refused.json()["detail"], refused.text
    assert left(isolated_data_dir) == []


def test_a_fetched_files_name_is_a_plain_name_in_its_own_folder():
    """The name is the site's to say, and a site may say anything: it is made a name Windows takes, the last part
    alone - no way out of the fetch's folder, no device's name; a Russian name comes whole however the site wrote it."""
    from hub import fetched

    for said, name in (
        ("attachment; filename*=UTF-8''%D0%BE%D1%82%D1%87%D1%91%D1%82%20%D0%B7%D0%B0%20%D0%B3%D0%BE%D0%B4.pdf",
         "отчёт за год.pdf"),
        ('attachment; filename="q3 \\"final\\".txt"', "q3 _final_.txt"),
        ("attachment; filename=plain.csv", "plain.csv"),
        ('attachment; filename="' + "отчёт.txt".encode().decode("latin-1") + '"', "отчёт.txt"),  # UTF-8 sent raw
        ('attachment; filename="..\\..\\..\\Windows\\evil.cmd"', "evil.cmd"),
        ('attachment; filename="../../etc/passwd"', "passwd.txt"),  # and its kind's ending: it has none
        ('attachment; filename="CON.txt"', "_CON.txt"),
        ("inline", "report.txt"),  # no name said: the link's last part
    ):  # fmt: skip
        assert fetched.name_of(said, "https://example.com/files/report.txt?v=2", "text/plain") == name
    assert fetched.name_of("", "https://example.com/", "") == "file"
    assert fetched.name_of("", "https://example.com/get?id=7", "image/jpeg") == "get.jpg"  # its kind's ending
    show = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    assert fetched.name_of("", "https://example.com/get?id=8", show) == "get.pptx"  # a presentation is read (71.1)
    assert fetched.name_of("", "https://example.com/a.tar.gz", "image/png") == "a.tar.gz"  # it has its own
    assert fetched.name_of("", "https://example.com/%D1%84%D0%BE%D1%82%D0%BE.png", "") == "фото.png"
    assert len(fetched.name_of("", "https://example.com/" + "x" * 300 + ".png", "")) <= 100


def test_a_file_may_be_as_large_as_what_it_is_fetched_for_takes():
    from hub import attachments, director, fetched

    assert fetched.LIMITS == {"file": attachments.MAX_BYTES, "picture": attachments.MAX_BYTES,
                              "music": director.MUSIC_BYTES}  # fmt: skip


def test_a_fetch_that_does_not_come_out_says_why_and_leaves_nothing(hub, cloud, isolated_data_dir, monkeypatch):  # noqa: F811
    from hub import fetched as fetching

    monkeypatch.setitem(fetching.LIMITS, "file", 4096)
    page = fetched(hub, f"{cloud}/page")
    assert page["state"] == "failed" and "открылась страница, а не файл" in page["error"], page
    big = fetched(hub, f"{cloud}/big")
    assert big["state"] == "failed" and "файл больше" in big["error"], big
    unsaid = fetched(hub, f"{cloud}/big-unsaid")  # no length said: counted as it comes
    assert unsaid["state"] == "failed" and "файл больше" in unsaid["error"], unsaid
    gone = fetched(hub, f"{cloud}/gone")
    assert gone["state"] == "failed" and "файла по ссылке нет" in gone["error"], gone
    closed = fetched(hub, f"{cloud}/closed")
    assert closed["state"] == "failed" and "откройте доступ" in closed["error"], closed
    empty = fetched(hub, f"{cloud}/empty")
    assert empty["state"] == "failed" and "пустой" in empty["error"], empty
    # a redirect is checked as the link was: the site sends on to the local network, and the hub does not go
    local = fetched(hub, f"{cloud}/to-local")
    assert local["state"] == "failed" and "на этот компьютер или в его локальную сеть" in local["error"], local
    assert "/secret.txt" not in SEEN
    assert all(f["path"] == "" for f in (page, big, unsaid, gone, closed, empty, local))
    assert left(isolated_data_dir) == []  # no half of a file, no empty one


def test_a_fetch_is_stopped_at_once_and_two_go_side_by_side(hub, cloud, isolated_data_dir, monkeypatch):  # noqa: F811
    one = hub.post("/v1/fetches", json={"url": f"{cloud}/drip?n=1", "kind": "file"}).json()["fetch"]
    two = hub.post("/v1/fetches", json={"url": f"{cloud}/drip?n=2", "kind": "file"}).json()["fetch"]
    assert one["id"] != two["id"] and one["state"] == two["state"] == "loading"
    for fetch in (one, two):  # both come, a byte at a time
        wait(lambda fetch=fetch: hub.get(f"/v1/fetches/{fetch['id']}").json()["fetch"]["got"] > 3)
    began = time.monotonic()
    assert hub.delete(f"/v1/fetches/{one['id']}").json() == {"deleted": one["id"]}
    assert time.monotonic() - began < 5  # not when the file has come: it would take half an hour
    assert not (isolated_data_dir / "fetched" / one["id"]).exists()
    other = hub.get(f"/v1/fetches/{two['id']}").json()["fetch"]
    assert other["state"] == "loading"  # the other one goes on
    got = other["got"]
    wait(lambda: hub.get(f"/v1/fetches/{two['id']}").json()["fetch"]["got"] > got)

    # no more at once than the hub takes: said in words, nothing begun
    from hub import fetched as fetching

    monkeypatch.setattr(fetching, "MOST", 1)
    refused = hub.post("/v1/fetches", json={"url": f"{cloud}/drip?n=3", "kind": "file"})
    assert refused.status_code == 409 and "уже скачива" in refused.json()["detail"], refused.text
    hub.delete(f"/v1/fetches/{two['id']}")
    assert left(isolated_data_dir) == []


def test_a_stopped_hub_leaves_no_half_fetched_file(isolated_data_dir, cloud):
    """The hub's end stops the fetches going on; what a hub that died left half fetched goes when the next one
    starts - a fetched file whole stays, for the message it was fetched for."""
    from starlette.testclient import TestClient

    from common.paths import data_paths
    from hub.server import create_app
    from hub.settings import HubSettings
    from tests.test_tools import BASE

    half = isolated_data_dir / "fetched" / ("a" * 32)
    half.mkdir(parents=True)
    (half / "film.mp4.part").write_bytes(b"half")
    whole = isolated_data_dir / "fetched" / ("b" * 32)
    whole.mkdir(parents=True)
    (whole / "notes.txt").write_bytes(b"whole")
    settings = HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0,
                           process_interval_s=0)  # fmt: skip
    with TestClient(create_app(settings), base_url=BASE) as client:
        client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        assert left(isolated_data_dir) == ["notes.txt"] and not half.exists()
        going = client.post("/v1/fetches", json={"url": f"{cloud}/drip", "kind": "file"}).json()["fetch"]
        wait(lambda: client.get(f"/v1/fetches/{going['id']}").json()["fetch"]["got"] > 3)
    assert left(isolated_data_dir) == ["notes.txt"]  # the hub stopped: its fetch with it, no half left
