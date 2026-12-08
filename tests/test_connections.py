"""Connections (D13): keys, tokens and addresses behind the user's password. Values go in and never come out; the
window unlocks for a while with the password; wrong passwords make the hub wait; other clients see nothing.

The secret store lives in memory and the providers are fakes, so nothing leaves this machine.
"""

import json
from types import SimpleNamespace

import httpx
import pytest
from starlette.testclient import TestClient

from common.paths import data_paths
from hub import connections as conns
from hub import websearch
from hub.__main__ import main
from hub.auth import create_client
from hub.db import Database, migrate
from hub.gateway.anthropic_provider import AnthropicProvider
from hub.secret_filter import clean
from hub.secrets import ANTHROPIC_API_KEY, MemorySecretStore
from hub.server import create_app
from hub.settings import HubSettings

BASE = "http://127.0.0.1:8765"
KEY = "sk-ant-test-value-123"
PASSWORD = "кот-в-сапогах"


class FakeModelsClient:
    def __init__(self):
        self.models = SimpleNamespace(list=self._list)

    async def _list(self):
        yield SimpleNamespace(id="claude-opus-5-5", display_name="Claude Opus 5.5", max_input_tokens=1_000_000)


@pytest.fixture
def hub():
    store = MemorySecretStore()
    app = create_app(HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9"), secret_store=store)
    with TestClient(app, base_url=BASE) as client:
        client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        client.store = store
        app.state.gateway.register(
            AnthropicProvider(lambda: store.get(ANTHROPIC_API_KEY), client_factory=lambda key: FakeModelsClient())
        )
        yield client


def unlocked(hub, password=PASSWORD):
    """The password set (the first time) and a ticket for changes."""
    if not hub.get("/v1/connections").json()["password"]:
        assert hub.post("/v1/connections/password", json={"password": password}).status_code == 200
    ticket = hub.post("/v1/connections/unlock", json={"password": password}).json()["ticket"]
    return {conns.UNLOCK_HEADER: ticket}


def row(hub, name, headers=None):
    return next(c for c in hub.get("/v1/connections", headers=headers).json()["connections"] if c["name"] == name)


def enabled_ids(hub):
    return {m["id"] for m in hub.get("/v1/models").json()["models"]}


# --- the password ---


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_the_password_and_the_unlocks():
    clock = Clock()
    lock = conns.ConnectionLock(MemorySecretStore(), clock=clock)
    with pytest.raises(conns.LockError) as none:
        lock.unlock("anything")
    assert none.value.code == "no_password" and not lock.has_password
    with pytest.raises(conns.LockError, match="не короче 6"):
        lock.set_password("12345")
    lock.set_password(PASSWORD)
    ticket = lock.unlock(PASSWORD)
    lock.check(ticket)
    clock.now += conns.TICKET_S - 1
    lock.check(ticket)  # a use keeps it alive
    clock.now += conns.TICKET_S - 1
    assert lock.is_open(ticket)
    clock.now += 2
    with pytest.raises(conns.LockError) as lapsed:
        lock.check(ticket)  # ten minutes without a change: locked
    assert lapsed.value.code == "locked" and lapsed.value.status == 401

    with pytest.raises(conns.LockError) as wrong:
        lock.set_password("новый-пароль", old="не тот")
    assert wrong.value.code == "wrong_password"
    ticket = lock.unlock(PASSWORD)
    lock.set_password("новый-пароль", old=PASSWORD)
    assert not lock.is_open(ticket)  # a new password locks every window
    assert lock.unlock("новый-пароль")
    lock.lock()
    assert not lock.is_open(ticket)


def test_wrong_passwords_make_the_next_try_wait():
    clock = Clock()
    lock = conns.ConnectionLock(MemorySecretStore(), clock=clock)
    lock.set_password(PASSWORD)
    for _ in range(conns.FREE_TRIES):
        with pytest.raises(conns.LockError, match="неверный пароль"):
            lock.unlock("угадайка")
    with pytest.raises(conns.LockError) as waiting:
        lock.unlock(PASSWORD)  # even the right one waits
    assert waiting.value.code == "wait" and waiting.value.status == 429 and waiting.value.retry_after == 30
    clock.now += 30
    with pytest.raises(conns.LockError):
        lock.unlock("опять")
    with pytest.raises(conns.LockError) as longer:
        lock.unlock(PASSWORD)
    assert longer.value.retry_after == 60  # each wrong one after the free tries waits longer
    clock.now += 60
    assert lock.unlock(PASSWORD)  # and the right one resets the count


def test_the_hash_is_salted_and_slow():
    one, two = conns.hash_password(PASSWORD), conns.hash_password(PASSWORD)
    assert one["hash"] != two["hash"] and one["n"] == conns.SCRYPT_N
    assert conns.password_matches(one, PASSWORD) and not conns.password_matches(one, PASSWORD + "!")
    assert PASSWORD not in json.dumps(one)


# --- the API ---


def test_a_key_goes_in_and_never_comes_out(hub):
    listed = hub.get("/v1/connections").json()
    assert listed["password"] is False and listed["unlocked"] is False
    assert [c["name"] for c in listed["connections"]] == [c.name for c in conns.CONNECTIONS]
    refused = hub.put(f"/v1/connections/{ANTHROPIC_API_KEY}", json={"value": KEY})
    assert refused.status_code == 401 and refused.json()["detail"]["code"] == "locked"  # no password, no change

    headers = unlocked(hub)
    assert "anthropic/claude-opus-5-5" not in enabled_ids(hub)
    put = hub.put(f"/v1/connections/{ANTHROPIC_API_KEY}", json={"value": f"  {KEY}\n"}, headers=headers)
    assert put.status_code == 200 and put.json()["catalog"]["synced"] >= 1 and KEY not in put.text
    assert hub.store.get(ANTHROPIC_API_KEY) == KEY  # trimmed
    assert "anthropic/claude-opus-5-5" in enabled_ids(hub)  # its models came with it
    shown = row(hub, ANTHROPIC_API_KEY, headers)
    assert shown["set"] is True and shown["tail"] == "-123"  # unlocked: the last four characters, to recognise it
    assert row(hub, ANTHROPIC_API_KEY)["tail"] == ""  # locked: not even the last characters
    events = hub.app.state.db.call(lambda c: [r[0] for r in c.execute("SELECT payload FROM events").fetchall()])
    assert not [p for p in events if KEY in p or PASSWORD in p]

    assert hub.delete(f"/v1/connections/{ANTHROPIC_API_KEY}", headers=headers).json()["set"] is False
    assert "anthropic/claude-opus-5-5" not in enabled_ids(hub)
    hub.post("/v1/connections/lock", headers=headers)
    assert hub.put(f"/v1/connections/{ANTHROPIC_API_KEY}", json={"value": KEY}, headers=headers).status_code == 401


def test_values_are_checked(hub):
    headers = unlocked(hub)
    bad = hub.put(f"/v1/connections/{conns.TELEGRAM_TOKEN}", json={"value": "not-a-token"}, headers=headers)
    assert bad.status_code == 422 and "@BotFather" in bad.json()["detail"]
    assert hub.put("/v1/connections/ssh_password", json={"value": "x" * 10}, headers=headers).status_code == 404
    assert hub.put(f"/v1/connections/{conns.SEARXNG_URL}", json={"value": "127.0.0.1"}, headers=headers).status_code \
        == 422  # fmt: skip
    ok = hub.put(f"/v1/connections/{conns.SEARXNG_URL}", json={"value": "http://127.0.0.1:8888/"}, headers=headers)
    assert ok.status_code == 200
    assert row(hub, conns.SEARXNG_URL)["value"] == "http://127.0.0.1:8888"  # an address is no secret: shown
    assert hub.store.get(conns.SEARXNG_URL) is None  # and kept in the settings, not the Credential Manager


def test_wrong_passwords_reach_the_feed_and_other_clients_see_nothing(hub):
    unlocked(hub)
    wrong = hub.post("/v1/connections/unlock", json={"password": "не тот"})
    assert wrong.status_code == 403 and wrong.json()["detail"]["code"] == "wrong_password"
    feed = hub.get("/v1/feed", params={"types": "connections.denied,connections.password"}).json()["events"]
    assert [e["type"] for e in feed] == ["connections.denied", "connections.password"]
    assert "не тот" not in json.dumps(feed)
    cline = hub.app.state.db.call(lambda c: create_client(c, "cline"))
    other = {"Authorization": f"Bearer {cline}"}
    assert hub.get("/v1/connections", headers=other).status_code == 403
    assert hub.post("/v1/connections/unlock", json={"password": PASSWORD}, headers=other).status_code == 403
    assert hub.post("/v1/connections/password", json={"password": "захват!"}, headers=other).status_code == 403


def test_checking_a_connection(hub, monkeypatch):
    headers = unlocked(hub)
    hub.put(f"/v1/connections/{ANTHROPIC_API_KEY}", json={"value": KEY}, headers=headers)
    checked = hub.post(f"/v1/connections/{ANTHROPIC_API_KEY}/check", headers=headers).json()
    assert checked == {"name": ANTHROPIC_API_KEY, "ok": True, "detail": "ключ работает: моделей — 1"}

    def brave(request):
        assert request.headers["X-Subscription-Token"] == "BSA-test-key-1"
        return httpx.Response(200, json={"web": {"results": [{"title": "LocalChat", "url": "https://x.example"}]}})

    monkeypatch.setattr(websearch, "TRANSPORT", httpx.MockTransport(brave))
    hub.put(f"/v1/connections/{conns.BRAVE_SEARCH_KEY}", json={"value": "BSA-test-key-1"}, headers=headers)
    assert hub.post(f"/v1/connections/{conns.BRAVE_SEARCH_KEY}/check", headers=headers).json()["detail"] == \
        "поиск работает: результатов — 1"  # fmt: skip

    def telegram(request):
        assert request.url.path.endswith("/getMe")
        return httpx.Response(200, json={"ok": True, "result": {"username": "my_localchat_bot"}})

    hub.app.state.telegram._http = httpx.AsyncClient(transport=httpx.MockTransport(telegram))
    hub.put(f"/v1/connections/{conns.TELEGRAM_TOKEN}", json={"value": "123456789:" + "A" * 35}, headers=headers)
    assert hub.post(f"/v1/connections/{conns.TELEGRAM_TOKEN}/check", headers=headers).json() == {
        "name": conns.TELEGRAM_TOKEN, "ok": True, "detail": "бот @my_localchat_bot на связи"}  # fmt: skip
    gemini = hub.post(f"/v1/connections/{conns.GEMINI_API_KEY}/check", headers=headers).json()
    assert gemini == {"name": conns.GEMINI_API_KEY, "ok": False, "detail": "не задан: проверять нечего"}
    assert hub.post(f"/v1/connections/{ANTHROPIC_API_KEY}/check").status_code == 401  # locked


def test_an_expired_openrouter_key_does_not_pass_the_check(hub):
    """«Стабилизация» (61.9): OpenRouter's list of models answers without a key, so «Проверить» said «ключ работает»
    of an expired one, and the first request got 401. Now its key is asked about itself (/v1/key): refused - its
    words; working - the models, as before."""
    from hub.gateway.cloud_openai import OpenRouterProvider

    key_status = {"code": 401}
    asked = []

    def api(request):
        asked.append((request.url.path, request.headers.get("Authorization")))
        if request.url.path.endswith("/v1/key"):
            if key_status["code"] != 200:
                return httpx.Response(401, json={"error": {"message": "API key expired", "code": 401}})
            return httpx.Response(200, json={"data": {"label": "sk-or-v1-abc...", "limit": 5, "usage": 0.1}})
        return httpx.Response(200, json={"data": [  # the list: open, with a key or without
            {"id": "qwen/qwen3.8-coder", "name": "Qwen3.8 Coder", "context_length": 262144,
             "pricing": {"prompt": "0.0000002", "completion": "0.0000008"},
             "supported_parameters": ["tools"], "architecture": {"output_modalities": ["text"]}}]})  # fmt: skip

    async def chosen():
        return ["qwen/qwen3.8-coder"]

    hub.app.state.gateway.register(OpenRouterProvider(lambda: hub.store.get(conns.OPENROUTER_API_KEY), chosen,
                                                      transport=httpx.MockTransport(api)))  # fmt: skip
    headers = unlocked(hub)
    hub.put(f"/v1/connections/{conns.OPENROUTER_API_KEY}", json={"value": "sk-or-v1-" + "a" * 64}, headers=headers)
    checked = hub.post(f"/v1/connections/{conns.OPENROUTER_API_KEY}/check", headers=headers).json()
    assert checked == {"name": conns.OPENROUTER_API_KEY, "ok": False,
                       "detail": "openrouter: the API key was rejected (401): API key expired"}  # fmt: skip
    assert ("/api/v1/key", "Bearer sk-or-v1-" + "a" * 64) in asked
    key_status["code"] = 200
    checked = hub.post(f"/v1/connections/{conns.OPENROUTER_API_KEY}/check", headers=headers).json()
    assert checked == {"name": conns.OPENROUTER_API_KEY, "ok": True, "detail": "ключ работает: моделей — 1"}


def test_linking_the_telegram_chat_needs_the_password(hub):
    assert hub.post("/v1/connections/telegram/link").status_code == 401
    headers = unlocked(hub)
    link = hub.post("/v1/connections/telegram/link", headers=headers).json()
    assert len(link["code"]) == 6 and link["code"].isdigit() and link["valid_s"] == 600
    assert hub.get("/v1/connections").json()["telegram"] == {"linked": False}
    assert hub.delete("/v1/connections/telegram/link", headers=headers).json() == {"linked": False}


def test_a_forgotten_password_takes_the_connections_with_it(tmp_path):
    store = MemorySecretStore({ANTHROPIC_API_KEY: KEY, conns.TELEGRAM_TOKEN: "1:x"})
    conns.ConnectionLock(store).set_password(PASSWORD)
    db = Database(tmp_path / "hub.db")
    db.call(migrate)
    db.call(lambda conn: conns.set_address(conn, conns.SEARXNG_URL, "http://127.0.0.1:8888"))
    db.call(lambda conn: conn.execute("INSERT INTO mcp_servers (name, transport, command) VALUES ('gh', 'stdio', 'x')"))
    store.set("mcp_env.gh", '{"GITHUB_TOKEN": "t"}')  # an MCP server's keys, set under the password too (9.5)
    removed = db.call(lambda conn: conns.reset(store, conn))
    assert removed == [ANTHROPIC_API_KEY, conns.TELEGRAM_TOKEN, conns.SEARXNG_URL, "mcp_env.gh"]
    assert store.get(conns.PASSWORD) is None and store.get(ANTHROPIC_API_KEY) is None
    assert db.call(lambda conn: conns.address(conn, conns.SEARXNG_URL)) == ""
    db.close()


def test_kept_secrets_are_masked_by_their_value():
    """A key whose look no pattern knows reaches neither a model nor a log as it is (step 22.1): the hub masks the
    secrets it keeps by their values - those kept at its start, and a key set later at once. A server's environment
    gives the values whose names say they are secrets; an app password counts with its spaces and without; a value
    shorter than 8 characters is left alone, it would mask words."""
    plain = "plain-key-0042"  # no pattern of the secret filter knows it
    store = MemorySecretStore({
        conns.OPENAI_API_KEY: plain,
        conns.TELEGRAM_TOKEN: "1:x",
        "mail_password": "abcd efgh ijkl mnop",
        "agent_key.weather": "w-secret-123",
        "mcp_env.gh": json.dumps({"GITHUB_PERSONAL_ACCESS_TOKEN": "pat0value99", "LOG_LEVEL": "debugging"}),
    })  # fmt: skip
    db = Database(data_paths().ensure().db)
    db.call(migrate)
    server = "INSERT INTO mcp_servers (name, transport, command, enabled) VALUES ('gh', 'stdio', 'x', 0)"
    db.call(lambda conn: conn.execute(server))
    weather = json.dumps([{"name": "weather", "host": "api.weather.example", "header": "X-Key", "prefix": ""}])
    db.call(lambda conn: conn.execute("INSERT INTO settings (key, value) VALUES ('agent.keys', ?)", (weather,)))
    db.close()
    text = f"{plain}; abcd efgh ijkl mnop, abcdefghijklmnop; w-secret-123; pat0value99; 1:x; debugging"
    assert clean(text) == text  # nothing knows them before the hub

    app = create_app(HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9"), secret_store=store)
    with TestClient(app, base_url=BASE) as hub:
        hub.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        masked = "[REDACTED]; [REDACTED], [REDACTED]; [REDACTED]; [REDACTED]; 1:x; debugging"
        assert clean(text) == masked
        later = "BSA0fresh7781"
        assert clean(f"brave {later}") == f"brave {later}"
        put = hub.put(f"/v1/connections/{conns.BRAVE_SEARCH_KEY}", json={"value": later}, headers=unlocked(hub))
        assert put.status_code == 200 and store.get(conns.BRAVE_SEARCH_KEY) == later
        assert clean(f"brave {later}") == "brave [REDACTED]"  # at once, not at the next start


def test_the_console(capsys):
    assert main(["key", "status"]) == 0
    out = capsys.readouterr().out
    assert "anthropic_api_key" in out and "telegram_bot_token" in out and "searxng_url" not in out
    assert main(["key", "set", "anthropic_api_key"]) == 1  # a memory store would lose the key at exit
    assert main(["key", "set", "nope"]) == 1
    assert main(["connections", "reset"]) == 1  # the same: not without the Windows store


class Chooser:
    """A provider with too many models to list, like OpenRouter."""

    name = "openrouter"

    def __init__(self):
        self.everything_calls = 0

    async def everything(self):
        self.everything_calls += 1
        return [
            {
                "id": "deepseek/deepseek-v4-pro",
                "name": "DeepSeek V4 Pro",
                "input": 0.66,
                "output": 1.98,
                "context": 1_000_000,
            },
            {"id": "qwen/qwen3.8-coder", "name": "Qwen3.8 Coder", "input": 0.2, "output": 0.8, "context": 262_144},
        ]

    async def list_models(self):
        return []


def test_choosing_a_providers_models(hub):
    hub.app.state.gateway.register(Chooser())
    listed = hub.get(f"/v1/connections/{conns.OPENROUTER_API_KEY}/models").json()
    assert [m["id"] for m in listed["models"]] == ["deepseek/deepseek-v4-pro", "qwen/qwen3.8-coder"]
    assert listed["chosen"] == [] and not any(m["chosen"] for m in listed["models"])
    ids = ["qwen/qwen3.8-coder", " deepseek/deepseek-v4-pro ", "qwen/qwen3.8-coder"]
    assert hub.put(f"/v1/connections/{conns.OPENROUTER_API_KEY}/models", json={"ids": ids}).status_code == 401
    headers = unlocked(hub)
    saved = hub.put(f"/v1/connections/{conns.OPENROUTER_API_KEY}/models", json={"ids": ids}, headers=headers).json()
    assert saved["chosen"] == ["deepseek/deepseek-v4-pro", "qwen/qwen3.8-coder"] and "catalog" in saved
    assert row(hub, conns.OPENROUTER_API_KEY)["chosen"] == 2
    assert hub.get(f"/v1/connections/{ANTHROPIC_API_KEY}/models").status_code == 404  # its models are not chosen


# --- the audit of internal errors, part 10 (step 10.3): the hub says when keys will not be kept ---


def test_the_hub_says_when_keys_will_not_be_kept(isolated_data_dir, monkeypatch):
    """ВО48: when Windows' store of secrets does not open, the hub kept keys in its memory and said so only in its
    log - the window wrote «сохранено в хабе», and after a restart every key was gone with no word why. Now the state
    of «Подключения» says the store is not there and why, a saved key's answer says it is not kept, and «Проверить
    систему» has a line of its own. A real hub whose keyring has no store to open."""
    import subprocess
    import sys

    from app.hub_client import connect
    from common.paths import PROJECT_ROOT
    from hub.secrets import STORE_ENV
    from hub.settings import LLAMA_SWAP_URL_ENV, PORT_ENV
    from tests.test_entry_points import free_port

    monkeypatch.delenv(STORE_ENV)  # the hub's own choice of a store...
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.fail.Keyring")  # ...and none to open
    # this hub must never reach the real Credential Manager: the same python in the same environment says first
    # which store a hub would take here
    chosen = subprocess.run(
        [sys.executable, "-c", "from hub.secrets import default_secret_store as s; print(type(s()).__name__)"],
        cwd=PROJECT_ROOT, capture_output=True, text=True, check=True,
    ).stdout.strip()  # fmt: skip
    assert chosen == "MemorySecretStore"
    monkeypatch.setenv(PORT_ENV, str(free_port()))
    monkeypatch.setenv(LLAMA_SWAP_URL_ENV, "http://127.0.0.1:9")
    client = connect(data_paths().ensure(), timeout=60)
    try:
        storage = client.connections()["storage"]  # before any key is given
        assert storage["kept"] is False and "keyring" in storage["detail"]
        client.set_connections_password(PASSWORD)
        ticket = client.unlock_connections(PASSWORD)
        saved = client.set_connection(conns.TAVILY_API_KEY, "tvly-" + "a" * 24, ticket)
        assert saved["set"] is True and saved["kept"] is False
        address = client.set_connection(conns.SEARXNG_URL, "http://127.0.0.1:8888", ticket)
        assert "kept" not in address  # an address is a setting: the database keeps it
        # ВО115: the other writers to the store say it too - the mail's password, the agent's keys, an MCP server's
        # environment (on the old code their answers had no `kept`, and the window said «сохранено», «подключена»)
        mail = client.set_mail({"address": "anna@example.com", "password": "app-password-1", "imap_host": "127.0.0.1",
                                "imap_port": 9, "imap_security": "plain", "smtp_host": "127.0.0.1", "smtp_port": 9,
                                "smtp_security": "plain"}, ticket)  # fmt: skip
        assert mail["password"] is True and mail["kept"] is False, mail
        key = client.set_agent_key("weather", {"host": "api.weather.example", "header": "X-Api-Key", "prefix": "",
                                               "value": "w-secret-1"}, ticket)  # fmt: skip
        assert key["kept"] is False, key
        server = client.add_mcp_server("notes", "http://127.0.0.1:9/mcp", "TOKEN=t-1", ticket)
        assert server["env"] == ["TOKEN"] and server["kept"] is False, server
        assert client.set_mcp_server("notes", ticket, env="TOKEN=t-2")["kept"] is False
        assert "kept" not in client.set_mcp_server("notes", ticket, enabled=False)  # no secret given: nothing to say
        line = next(one for one in client.support_check()["lines"] if one["id"] == "secrets")
        assert line["ok"] is False and "до перезапуска" in line["advice"] and "keyring" in line["text"]
    finally:
        client.shutdown()
        client.close()


def test_a_store_that_keeps_says_nothing(hub):
    """The other side of ВО48: a store that was asked for (the tests' one in memory, Windows' own) is no trouble -
    no warning in the state, no word in a saved key's answer."""
    assert hub.get("/v1/connections").json()["storage"] == {"kept": True, "detail": ""}
    key = {"value": "tvly-" + "a" * 24}
    saved = hub.put(f"/v1/connections/{conns.TAVILY_API_KEY}", json=key, headers=unlocked(hub))
    assert saved.status_code == 200 and "kept" not in saved.json()
    from hub.secrets import Masking, unkept

    assert unkept(Masking(MemorySecretStore())) == "" and unkept(MemorySecretStore(lost="нет")) == "нет"


def test_a_value_that_does_not_fit_is_refused_in_the_persons_words(hub):
    """The settings' audit, Н32: a value that does not fit its field - a key file of more than 20 000 characters, a
    port «abc» - was refused in pydantic's English, «value: String should have at most 20000 characters», «port:
    Input should be a valid integer, unable to parse string as an integer». Now what is wrong is said in the
    person's language, the field too, and where it is (`loc`) and its kind (`type`) stay as they were."""
    from app.hub_client import _misfit

    headers = unlocked(hub)
    long = hub.put("/v1/connections/anthropic_api_key", json={"value": "x" * 20_001}, headers=headers)
    said = long.json()["detail"]
    assert long.status_code == 422 and said[0]["loc"] == ["body", "value"] and said[0]["type"] == "string_too_long"
    assert said[0]["msg"] == "не длиннее 20000 знаков", said  # the old code: «String should have at most …»
    port = hub.put("/v1/mail", json={"address": "me@example.com", "imap_port": "abc"}, headers=headers)
    assert port.status_code == 422 and port.json()["detail"][0]["msg"] == "нужно целое число"
    assert hub.put("/v1/connections/anthropic_api_key", json={}, headers=headers).json()["detail"][0]["msg"] == (
        "не задано")  # fmt: skip
    assert _misfit(said) == "значение: не длиннее 20000 знаков"  # the window's line


def test_a_key_saved_waits_for_its_own_provider_only_and_not_for_ever(hub, monkeypatch):
    """The settings' audit, Н30: saving a provider's key asked every provider for its models, one after another -
    llama-swap that does not answer, a slow cloud - and the window gives up after 30 s: «хаб не отвечает» though the
    key was saved. Now only the provider of the key is asked, and not longer than SYNC_WAIT_S: past it the answer
    comes, the key saved, and says the provider did not answer in time."""
    import asyncio
    import time

    from hub.api import connections as api

    entered = []

    class Slow:
        def __init__(self, name):
            self.name = name

        async def list_models(self):
            entered.append(self.name)
            await asyncio.sleep(60)
            return []

        def accepts(self, model_ref):
            return frozenset()

    hub.app.state.gateway.register(Slow("slowpoke"))
    headers = unlocked(hub)
    begun = time.monotonic()
    saved = hub.put("/v1/connections/anthropic_api_key", json={"value": "sk-ant-x"}, headers=headers)
    took = time.monotonic() - begun
    assert saved.status_code == 200 and took < 10 and entered == [], (took, entered)  # the old code: 60 s, asked
    assert saved.json()["catalog"]["synced"] == 1  # Claude's own model, listed
    monkeypatch.setattr(api, "SYNC_WAIT_S", 0.5)
    hub.app.state.gateway.register(Slow("anthropic"))  # its own provider silent
    begun = time.monotonic()
    again = hub.put("/v1/connections/anthropic_api_key", json={"value": "sk-ant-y"}, headers=headers)
    assert again.status_code == 200 and time.monotonic() - begun < 10
    assert "не ответил" in again.json()["catalog"]["errors"] and hub.store.get(ANTHROPIC_API_KEY) == "sk-ant-y"
