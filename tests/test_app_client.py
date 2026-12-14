"""The app's hub client: its calls against the real API, and finding or starting a real hub process."""

import contextlib
import http.server
import json
import os
import socket
import subprocess
import threading
import time

import pytest
from starlette.testclient import TestClient

from app.hub_client import HubClient, HubError, connect, hub_address, probe
from common.paths import data_paths
from hub.autostart import PORTS_TRIED
from hub.server import create_app
from hub.settings import LLAMA_SWAP_URL_ENV, PORT_ENV, HubSettings
from tests.test_chat import FakeProvider, default_script
from tests.test_fetched import REPORT, cloud  # noqa: F401 - the small cloud's fixture

BASE = "http://127.0.0.1:8765"


@pytest.fixture
def client():
    app = create_app(HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0))
    with TestClient(app, base_url=BASE) as http:
        app.state.gateway.register(FakeProvider(default_script()))
        http.portal.call(app.state.gateway.sync_catalog)
        token = (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        yield HubClient(BASE, token, http=http)


def test_calls_through_the_api(client):
    assert "fake/echo" in {m["id"] for m in client.models()}
    cid = client.create_conversation()
    assert client.rename(cid, "Тест")["title"] == "Тест"
    assert client.send(cid, "привет", "fake/echo", "low")["user_message"]["role"] == "user"
    assert client.conversation(cid)["title"] == "Тест"
    assert client.conversations()["conversations"][0]["id"] == cid
    assert set(client.status()) >= {"gpu", "memory", "local", "busy"}
    assert "today_cost_usd" in client.usage()
    assert client.connections()["connections"][0]["set"] is False
    assert client.events_url == "ws://127.0.0.1:8765/v1/events"


def test_errors_carry_the_hubs_detail(client):
    cid = client.create_conversation()
    with pytest.raises(HubError, match="Хаб не знает модель «nope/model»"):  # in the person's language (Ч50)
        client.send(cid, "x", "nope/model", "low")
    with pytest.raises(HubError, match="no such conversation"):
        client.conversation("ghost")


def test_a_refused_file_says_its_http_status(client):
    """The Studio's audit, А6 (the window's part): a file asked as bytes (`_raw`: a picture, a video, a film) and
    refused gave a `HubError` with no status, so «the hub has no such file» (404) could not be told from a lost
    link - and the window asked for the same missing picture at every opening of the Studio."""
    with pytest.raises(HubError) as refused:
        client.visual_file("ghost")
    assert refused.value.status == 404 and str(refused.value)  # on the old code: None
    with pytest.raises(HubError) as refused:
        client.conversation("ghost")  # the JSON calls carried it already
    assert refused.value.status == 404


def test_a_request_that_does_not_fit_is_said_field_by_field(client):
    """The Studio's audit, Б12: the hub answers a request that does not fit its route (422) with a list - where and
    what is wrong -, and the window showed that list as Python writes it: «Не нарисовать: [{'type':
    'string_too_long', 'loc': ['body', 'prompt'], 'msg': …}]». Now it is «field: what is wrong; …»."""
    with pytest.raises(HubError) as refused:
        client.visual_draw({"prompt": "x" * 4001, "model": "m", "width": 5000, "height": 64})
    said = str(refused.value)
    assert said == "запрос: не длиннее 4000 знаков; ширина: не больше 4096", said  # in words (the settings' audit, Н32)
    assert refused.value.status == 422


def test_cleaning_the_old_now_waits_long_for_the_hub(client):
    """The settings' audit, Н51: «Очистить старое сейчас» walks every project's folders and git, and waits for a
    cleaning the hub's timer began - the client gave up after its usual 30 s («хаб не отвечает») while the hub went
    on. It waits up to 10 minutes now: a long wait, the window's thread let go meanwhile (`long_wait`)."""
    waited = []

    @contextlib.contextmanager
    def long_wait():
        waited.append(True)
        yield

    client.long_wait = long_wait
    found = client.prune_kept()
    assert waited == [True] and "removed" in found  # the old code: no long wait - the 30 s


def test_a_file_by_its_link_through_the_client(client, cloud):  # noqa: F811 - the fixture's name
    """63.5: the window names the fetch itself, the hub fetches the file, the window takes it away."""
    name = "c" * 32
    began = client.fetch_link(f"{cloud}/files/report.txt", "file", name)
    assert began["id"] == name and began["state"] == "loading"
    deadline = time.monotonic() + 20
    while (done := client.fetch_state(name))["state"] == "loading":
        assert time.monotonic() < deadline
        time.sleep(0.02)
    assert done["state"] == "done" and done["name"] == "report.txt"
    with open(done["path"], "rb") as fetched:
        assert fetched.read() == REPORT
    assert client.drop_fetch(name) == {"deleted": name} and not os.path.exists(done["path"])
    with pytest.raises(HubError, match="это не ссылка на файл") as refused:
        client.fetch_link("ftp://example.com/x")
    assert refused.value.status == 422
    with pytest.raises(HubError) as unknown:
        client.fetch_state(name)
    assert unknown.value.status == 404


class Restarting(http.server.BaseHTTPRequestHandler):
    """The hub's restart of llama-swap (the settings' audit, Н10): its state, or 409 with words."""

    def do_POST(self):
        self.server.asked.append(self.path)
        if self.server.refuse:
            code, body = 409, {"detail": "llama-swap запущен не AFO — перезапустите его сами"}
        else:
            code, body = 200, {"llama_swap_config_running": "", "llama_swap_restart": False}
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def test_the_client_restarts_llama_swap_or_says_why_not():
    """The settings' audit, Н10: «Перезапустить llama-swap» of «Запуск» - POST /v1/autostart/llama-swap/restart, the
    hub's state back, or its refusal in its words."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Restarting)
    server.asked, server.refuse = [], False
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client = HubClient(f"http://127.0.0.1:{server.server_address[1]}", "t")
    try:
        assert client.restart_llama_swap() == {"llama_swap_config_running": "", "llama_swap_restart": False}
        server.refuse = True
        with pytest.raises(HubError) as refused:
            client.restart_llama_swap()
        assert str(refused.value) == "llama-swap запущен не AFO — перезапустите его сами"
        assert refused.value.status == 409
        assert server.asked == ["/v1/autostart/llama-swap/restart"] * 2
    finally:
        client.close()
        server.shutdown()
        server.server_close()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_address_comes_from_hub_json_or_the_port_setting(isolated_data_dir, monkeypatch):
    paths = data_paths().ensure()
    monkeypatch.setenv(PORT_ENV, "9999")
    assert hub_address(paths) == "http://127.0.0.1:9999"
    paths.hub_info.write_text(json.dumps({"host": "127.0.0.1", "port": 8123}), encoding="utf-8")
    assert hub_address(paths) == "http://127.0.0.1:8123"
    # 43.8 (the live check): a hub that ended without tidying left its hub.json (2026-10-29) - its port is not the
    # hub's any more (another program held it), the configured one is
    import subprocess
    import sys

    gone = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True)
    paths.hub_info.write_text(json.dumps({"pid": int(gone.stdout.strip()), "host": "127.0.0.1", "port": 8765}),
                              encoding="utf-8")  # fmt: skip
    assert hub_address(paths) == "http://127.0.0.1:9999"
    paths.hub_info.write_text(json.dumps({"pid": os.getpid(), "host": "127.0.0.1", "port": 8124}), encoding="utf-8")
    assert hub_address(paths) == "http://127.0.0.1:8124"  # alive: its own word


class Other(http.server.BaseHTTPRequestHandler):
    """Another program on the hub's port: it answers, but it is not AFO's hub."""

    def do_GET(self):
        body = b'{"service": "something-else"}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def stopped(client: HubClient) -> None:
    client.shutdown()
    deadline = time.monotonic() + 30
    while probe(client.base_url) != "absent":
        assert time.monotonic() < deadline, "the hub did not stop"
        time.sleep(0.2)
    client.close()


def test_the_hub_moves_off_a_port_another_program_holds(monkeypatch):
    """43.9 (the user's word, 2026-11-13: «хаб сам уходит на свободный порт»): a Docker container answers on 8765 at
    the author's. The window does not stop at «порт занят»: it starts the hub, which listens on a free port after its
    own and says where in hub.json; the next start keeps that port though the other program is gone - the address
    the person gave other programs holds. Real processes: the hub, and an HTTP server of the test's own on its port."""
    server = http.server.HTTPServer(("127.0.0.1", 0), Other)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    monkeypatch.setenv(PORT_ENV, str(port))
    monkeypatch.setenv(LLAMA_SWAP_URL_ENV, "http://127.0.0.1:9")
    paths = data_paths().ensure()
    try:
        assert probe(f"http://127.0.0.1:{port}") == "foreign"
        with pytest.raises(HubError, match="не запущен"):
            connect(paths, start=False)  # the other program is not taken for the hub
        hub = connect(paths, timeout=60)
        moved = int(hub.base_url.rsplit(":", 1)[1])
        assert port < moved <= port + PORTS_TRIED
        assert hub.status()["local"]["reachable"] is False
        said = (paths.logs / "hub.log").read_text(encoding="utf-8")
        assert f"port {port} is taken by another program: the hub listens on {moved}" in said
        stopped(hub)
        server.shutdown()
        server.server_close()
        again = connect(paths, timeout=60)
        assert again.base_url == f"http://127.0.0.1:{moved}"  # kept, though its own port is free now
        stopped(again)
    finally:
        server.shutdown()
        server.server_close()
        if paths.hub_info.exists() and os.name == "nt":  # a hub left by a failed check
            pid = json.loads(paths.hub_info.read_text(encoding="utf-8"))["pid"]
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, check=False)
    assert probe(f"http://127.0.0.1:{free_port()}") == "absent"


def test_connect_starts_a_hub_that_outlives_the_client(monkeypatch):
    port = free_port()
    monkeypatch.setenv(PORT_ENV, str(port))
    monkeypatch.setenv(LLAMA_SWAP_URL_ENV, "http://127.0.0.1:9")
    paths = data_paths().ensure()
    with pytest.raises(HubError, match="не запущен"):
        connect(paths, start=False)
    hub = None
    try:
        hub = connect(paths, timeout=60)
        assert hub.base_url == f"http://127.0.0.1:{port}"
        assert hub.status()["local"]["reachable"] is False
        hub.close()
        again = connect(paths, start=False)  # the hub is still there for the next window
        again.shutdown()
        deadline = time.monotonic() + 30
        while probe(again.base_url) != "absent":
            assert time.monotonic() < deadline, "the hub did not stop"
            time.sleep(0.2)
    finally:
        if probe(f"http://127.0.0.1:{port}") == "ok":
            pid = json.loads(paths.hub_info.read_text(encoding="utf-8"))["pid"]
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, check=False)


class Older(http.server.BaseHTTPRequestHandler):
    """A hub from before the marks (ВО47): AFO's, but it does not say whose data folder it serves."""

    def do_GET(self):
        body = b'{"status": "ok", "service": "localchat-hub", "version": "0.1.18"}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def test_a_hub_from_before_the_marks_is_ones_own_when_ones_hub_json_names_it(isolated_data_dir, monkeypatch):
    """The hub outlives the window (D2): a window of the new code may meet a hub of the old one, which says no mark
    of its data folder. It is this folder's hub when the folder's own hub.json names its address - written by the
    hub itself; with no such word it is another copy's, as the audit found (ВО47)."""
    server = http.server.HTTPServer(("127.0.0.1", 0), Older)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    monkeypatch.setenv(PORT_ENV, str(server.server_address[1]))
    paths = data_paths().ensure()
    try:
        assert probe(base) == "ok" and probe(base, paths) == "foreign"  # on the port, with no word of this folder
        with pytest.raises(HubError, match="не запущен"):
            connect(paths, start=False)
        said = {"pid": os.getpid(), "host": "127.0.0.1", "port": server.server_address[1]}
        paths.hub_info.write_text(json.dumps(said), encoding="utf-8")
        assert probe(base, paths) == "ok" and hub_address(paths) == base
    finally:
        server.shutdown()
        server.server_close()
