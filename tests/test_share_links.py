"""A cloud's share link made the address its file comes from (stage 63.5; hub/share_links.py) - and the hub's fetch
going by it: the cloud asked where the file is, Google's «скачать всё равно» of a large file, a page of the cloud in
place of the file said in words. No real cloud is asked: the links are made by pure functions, and the fetch goes
to a small cloud on this computer."""

import base64
import http.server
import json
import threading
from urllib.parse import parse_qs, urlsplit

import pytest

from hub import web
from tests.test_changes import wait
from tests.test_tools import hub  # noqa: F401 - the hub fixture

GOOGLE = "https://drive.google.com/uc?export=download&id="
ONE = "https://1drv.ms/t/s!AbCdEf123?e=xYz"
SHARED = [
    # Google Drive: a file's link in each of its forms; the key of an old shared file goes on with it
    ("https://drive.google.com/file/d/1AbC_dEf-123456789/view?usp=sharing", GOOGLE + "1AbC_dEf-123456789", "google"),
    ("https://drive.google.com/open?id=1AbC_dEf-123456789", GOOGLE + "1AbC_dEf-123456789", "google"),
    ("https://drive.google.com/uc?id=1AbC_dEf-123456789&export=view", GOOGLE + "1AbC_dEf-123456789", "google"),
    ("https://drive.google.com/file/d/0B1234567890abc/view?resourcekey=0-AbCd",
     GOOGLE + "0B1234567890abc&resourcekey=0-AbCd", "google"),
    # Google's own documents have no file to give: they are made one AFO reads
    ("https://docs.google.com/document/d/1AbC_dEf-123456789/edit?usp=sharing",
     "https://docs.google.com/document/d/1AbC_dEf-123456789/export?format=docx", "google"),
    ("https://docs.google.com/spreadsheets/d/1AbC_dEf-123456789/edit#gid=42",
     "https://docs.google.com/spreadsheets/d/1AbC_dEf-123456789/export?format=csv&gid=42", "google"),
    ("https://docs.google.com/presentation/d/1AbC_dEf-123456789/edit",
     "https://docs.google.com/presentation/d/1AbC_dEf-123456789/export/pdf", "google"),
    # a folder has no one file: the link stays, and its page is said as the cloud's
    ("https://drive.google.com/drive/folders/1AbC_dEf-123456789", "https://drive.google.com/drive/folders/1AbC_dEf-123456789",
     "google"),
    # Dropbox: dl=1 in place of dl=0, the link's key kept
    ("https://www.dropbox.com/s/abc123/report.pdf?dl=0", "https://www.dropbox.com/s/abc123/report.pdf?dl=1", "dropbox"),
    ("https://www.dropbox.com/scl/fi/abc/report.pdf?rlkey=k1&st=s2&dl=0",
     "https://www.dropbox.com/scl/fi/abc/report.pdf?rlkey=k1&st=s2&dl=1", "dropbox"),
    ("https://www.dropbox.com/s/abc123/report.pdf", "https://www.dropbox.com/s/abc123/report.pdf?dl=1", "dropbox"),
    # OneDrive: the shares API by the link itself; SharePoint - download=1
    (ONE, "https://api.onedrive.com/v1.0/shares/u!"
     + base64.urlsafe_b64encode(ONE.encode()).decode().rstrip("=") + "/root/content", "onedrive"),
    ("https://contoso-my.sharepoint.com/:w:/g/personal/a_b/EAbc?e=1",
     "https://contoso-my.sharepoint.com/:w:/g/personal/a_b/EAbc?e=1&download=1", "onedrive"),
    # Yandex Disk: its public API is asked where the file is; a file inside a shared folder - by its path there
    ("https://disk.yandex.ru/i/AbCdEf123456", "https://cloud-api.yandex.net/v1/disk/public/resources/download?"
     "public_key=https%3A%2F%2Fdisk.yandex.ru%2Fi%2FAbCdEf123456", "yandex"),
    ("https://yadi.sk/d/AbCdEf123456", "https://cloud-api.yandex.net/v1/disk/public/resources/download?"
     "public_key=https%3A%2F%2Fyadi.sk%2Fd%2FAbCdEf123456", "yandex"),
    ("https://disk.yandex.ru/d/AbCdEf123456/%D0%BE%D1%82%D1%87%D1%91%D1%82.pdf",
     "https://cloud-api.yandex.net/v1/disk/public/resources/download?"
     "public_key=https%3A%2F%2Fdisk.yandex.ru%2Fd%2FAbCdEf123456&path=%2F%D0%BE%D1%82%D1%87%D1%91%D1%82.pdf", "yandex"),
    # anything else is the address as it is
    ("https://example.com/files/report.pdf?v=2", "https://example.com/files/report.pdf?v=2", ""),
    ("https://notdrive.google.com.example.org/file/d/1AbC_dEf-123456789/view",
     "https://notdrive.google.com.example.org/file/d/1AbC_dEf-123456789/view", ""),
]  # fmt: skip
FORM = """<!DOCTYPE html><html><body><p class="uc-warning-caption">Google Drive can't scan this file for viruses.</p>
<form id="download-form" action="{action}" method="get"><input type="submit" value="Download anyway"/>
<input type="hidden" name="id" value="1AbC_dEf-123456789"><input type="hidden" name="export" value="download">
<input type="hidden" name="confirm" value="t"><input type="hidden" name="uuid" value="7f1e-22"></form></body></html>"""


@pytest.mark.parametrize(("shared", "address", "cloud"), SHARED)
def test_a_share_link_is_made_its_files_address(shared, address, cloud):
    from hub import share_links

    link = share_links.direct(shared)
    assert (link.url, link.cloud) == (address, cloud)
    assert link.asks is (cloud == "yandex")  # only Yandex Disk is asked where the file is


def test_googles_question_about_a_large_file_is_answered_only_to_google():
    from hub import share_links

    asked = "https://drive.google.com/uc?export=download&id=1AbC_dEf-123456789"
    page = FORM.format(action="https://drive.usercontent.google.com/download")
    said = "https://drive.usercontent.google.com/download?id=1AbC_dEf-123456789&export=download&confirm=t&uuid=7f1e-22"
    assert share_links.confirmed(page, asked) == said
    # a form that sends elsewhere is not answered: a page cannot lead the fetch off to a site of its choosing
    assert share_links.confirmed(FORM.format(action="https://evil.example.com/take"), asked) is None
    assert share_links.confirmed(FORM.format(action="http://drive.usercontent.google.com/download"), asked) is None
    # the older form of the same question: a link with the word to say
    old = '<a id="uc-download-link" href="/uc?export=download&amp;confirm=AbCd&amp;id=1AbC_dEf-123456789">Download</a>'
    assert share_links.confirmed(old, asked) == ("https://drive.google.com/uc?export=download&confirm=AbCd&"
                                                 "id=1AbC_dEf-123456789")  # fmt: skip
    assert share_links.confirmed("<html><body>Sign in</body></html>", asked) is None


def test_what_the_cloud_says_of_the_files_address():
    from hub import share_links

    assert share_links.href_of(b'{"href": "https://downloader.disk.yandex.ru/disk/abc?x=1", "method": "GET"}') == (
        "https://downloader.disk.yandex.ru/disk/abc?x=1")  # fmt: skip
    for wrong in (b"", b"<html>", b"[]", b'{"href": 5}', b'{"href": "ftp://x/y"}', b'{"error": "DiskNotFoundError"}'):
        assert share_links.href_of(wrong) is None


@pytest.fixture
def cloud(monkeypatch):
    """A small cloud on this computer: it answers where a file is (as Yandex Disk's API does), asks «download
    anyway?» (as Google Drive does of a large file), shows a page in place of a file, and gives the file."""
    seen: list[str] = []

    class Cloud(http.server.BaseHTTPRequestHandler):
        def _send(self, status, body, kind):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            seen.append(self.path)
            here = f"http://127.0.0.1:{self.server.server_address[1]}"
            path, query = urlsplit(self.path).path, parse_qs(urlsplit(self.path).query)
            if path == "/api/download":  # the cloud's public API: where the file is
                if query.get("public_key") == ["https://disk.yandex.ru/i/closed"]:
                    self._send(404, b'{"error": "DiskNotFoundError"}', "application/json")
                else:
                    self._send(200, json.dumps({"href": f"{here}/store/notes.txt", "method": "GET"}).encode(),
                               "application/json")  # fmt: skip
            elif path == "/store/notes.txt":
                self._send(200, "заметки из облака".encode(), "text/plain; charset=utf-8")
            elif path == "/uc":  # a large file: the question first
                self._send(200, FORM.format(action=f"{here}/download").encode(), "text/html; charset=utf-8")
            elif path == "/download" and query.get("confirm") == ["t"] and query.get("uuid") == ["7f1e-22"]:
                self._send(200, b"ID3 music", "audio/mpeg")
            elif path == "/folder":
                self._send(200, b"<!doctype html><html><body>a folder's page</body></html>", "text/html")
            else:
                self._send(404, b"?", "text/plain")

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Cloud)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    real = web._local
    monkeypatch.setattr(web, "_local", lambda address: address != "127.0.0.1" and real(address))
    server.seen = seen
    yield server
    server.shutdown()
    server.server_close()


def test_the_hub_fetches_by_a_clouds_share_link(hub, cloud, isolated_data_dir, monkeypatch):  # noqa: F811
    from hub import share_links

    here = f"http://127.0.0.1:{cloud.server_address[1]}"
    real = share_links.direct

    def local(url: str):  # each real cloud's address made the small one's: the rest is the hub's own way
        link = real(url)
        moved = {"cloud-api.yandex.net": f"{here}/api/download", "drive.google.com": f"{here}{urlsplit(link.url).path}"}
        host = urlsplit(link.url).hostname
        if host not in moved:
            return link
        return share_links.Link(f"{moved[host]}?{urlsplit(link.url).query}", link.cloud, link.asks)

    monkeypatch.setattr(share_links, "direct", local)
    monkeypatch.setattr(share_links, "FORM_HOSTS", frozenset({"127.0.0.1"}))
    monkeypatch.setattr(share_links, "SCHEMES", ("http", "https"))  # the small cloud has no certificate

    def fetched(url, kind="file"):
        began = hub.post("/v1/fetches", json={"url": url, "kind": kind})
        assert began.status_code == 200, began.text  # on the old code a share link is fetched as it is: its page
        fetch_id = began.json()["fetch"]["id"]
        return wait(lambda: (s := hub.get(f"/v1/fetches/{fetch_id}").json()["fetch"])["state"] != "loading" and s)

    # Yandex Disk: the cloud is asked where the file is, and the file comes from there
    notes = fetched("https://disk.yandex.ru/i/AbCdEf123456")
    assert notes["state"] == "done" and notes["name"] == "notes.txt", notes
    kept = isolated_data_dir / "fetched" / notes["id"] / "notes.txt"
    assert kept.read_text(encoding="utf-8") == "заметки из облака"
    assert cloud.seen[0].startswith("/api/download?public_key=https%3A%2F%2Fdisk.yandex.ru%2Fi%2FAbCdEf123456")
    closed = fetched("https://disk.yandex.ru/i/closed")
    assert closed["state"] == "failed" and "файла по ссылке нет" in closed["error"], closed

    # Google Drive: a large file is asked about first - answered once, the file comes; its name from what it is
    music = fetched("https://drive.google.com/file/d/1AbC_dEf-123456789/view", "music")
    assert music["state"] == "done" and music["name"].endswith(".mp3"), music
    assert (isolated_data_dir / "fetched" / music["id"] / music["name"]).read_bytes() == b"ID3 music"

    # a folder's link, a file closed to others: the cloud's page comes - said in words that name the cloud
    folder = fetched("https://drive.google.com/folder?x=1AbC_dEf-123456789")  # no file's link: the small cloud's page
    assert folder["state"] == "failed" and "Google Диск" in folder["error"] and "а не файл" in folder["error"], folder
    assert "всем, у кого есть ссылка" in folder["error"]
