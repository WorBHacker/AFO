"""OpenAI's models on the person's ChatGPT subscription (2026-12-14): finding Codex, starting it with nothing of its own
on, its models in the catalog, and whole answers - with a stand-in for the CLI (tests/fake_codex.py), a real process
with real pipes, never the person's Codex."""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from common.paths import data_paths
from common.plain_errors import explain
from hub import codex, fit, projects
from hub.gateway.base import BROKE_OFF, ProviderError
from hub.gateway.chatgpt_provider import ChatGptProvider, model_name, read_limits
from hub.processes import is_alive
from hub.server import create_app
from hub.settings import HubSettings
from tests.test_chat import BASE, WS_HOST, auth, drain_until

FAKE = [sys.executable, str(Path(__file__).with_name("fake_codex.py"))]
TOOL = {"name": "read_file", "description": "Read a file", "parameters": {"type": "object", "properties": {
    "path": {"type": "string"}}}}  # fmt: skip


@pytest.fixture
def log(tmp_path, monkeypatch):
    """What the stand-in was started with, and every message it got."""
    path = tmp_path / "codex.log"
    monkeypatch.setenv("FAKE_CODEX_LOG", str(path))

    def read(method: str | None = None) -> list[dict]:
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
        found = [json.loads(line) for line in lines]
        return found if method is None else [m.get("params") for m in found if m.get("method") == method]

    return read


def started(log, *argv: str) -> list[dict]:
    return [run for run in log() if run.get("argv", [])[: len(argv)] == list(argv)]


def settings_of(run: dict) -> dict[str, str]:
    """The `-c` settings a Codex was started with."""
    argv = run["argv"]
    return dict(argv[i + 1].split("=", 1) for i, part in enumerate(argv) if part == "-c")


# --- finding the CLI, and starting it with nothing of its own ---


@pytest.mark.skipif(sys.platform == "darwin", reason="Windows' places")
def test_codex_is_found_where_its_installers_put_it(tmp_path, monkeypatch):
    local, roaming = tmp_path / "local", tmp_path / "roaming"
    empty = {"USERPROFILE": str(tmp_path / "home"), "LOCALAPPDATA": str(local), "APPDATA": str(roaming), "PATH": ""}
    assert codex.find_cli(empty) is None
    shim = roaming / "npm" / "codex.cmd"
    script = shim.parent / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
    script.parent.mkdir(parents=True)
    script.write_bytes(b"")
    shim.write_bytes(b"")
    monkeypatch.setattr(codex.shutil, "which", lambda name, path=None: "node.exe" if name == "node" else None)
    assert codex.find_cli(empty) == ["node.exe", str(script)]  # no cmd.exe between the hub and it
    for at, build in enumerate(("bbb", "aaa", "ccc")):  # the Codex app's builds: the last one put, not by name
        exe = local / "OpenAI" / "Codex" / "bin" / build / "codex.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"")
        os.utime(exe, (1000 + (at == 1) * 50, 1000 + (at == 1) * 50))
    assert codex.find_cli(empty) == [str(local / "OpenAI" / "Codex" / "bin" / "aaa" / "codex.exe")]
    chosen = tmp_path / "my-codex.exe"
    assert codex.find_cli({**empty, codex.CLI_ENV: str(chosen)}) is None  # named and not there: no other instead
    chosen.write_bytes(b"")
    assert codex.find_cli({**empty, codex.CLI_ENV: str(chosen)}) == [str(chosen)]


def test_codex_hears_of_no_key_and_keeps_no_tool_of_its_own(tmp_path):
    env = codex.child_env({"openai_api_key": "sk", "CODEX_API_KEY": "k", "CODEX_HOME": "C:/mine", "PATH": "x"})
    assert env == {"CODEX_HOME": "C:/mine", "PATH": "x"}  # a key would be billed in the subscription's place
    args = codex.switches(["blender", "my server.v2"], tmp_path / "models.json")
    given = dict(part.split("=", 1) for part in args[1::2])
    assert set(args[::2]) == {"-c"}
    assert given["features.shell_tool"] == given["features.computer_use"] == given["features.hooks"] == "false"
    assert given["mcp_servers"] == '{"blender"={enabled=false},"my server.v2"={enabled=false}}'
    assert json.loads(given["model_catalog_json"]) == str(tmp_path / "models.json")
    with pytest.raises(codex.CodexError):
        codex.plain_catalog({"models": []})


# --- the catalog ---


def provider(tmp_path, **more) -> ChatGptProvider:
    return ChatGptProvider(tmp_path / "codex", lambda: FAKE, **more)


def test_the_models_are_those_codex_offers_the_account(tmp_path, log, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-of-the-person")
    told = []

    async def on_limits(limits):
        told.append(limits)

    async def run():
        p = provider(tmp_path, on_limits=on_limits)
        models = await p.list_models()
        again = await p.list_models()  # the catalog is read whenever any of it changes: no second look so soon
        assert again == models and len(started(log, "app-server")) == 1
        p.look_again()
        await p.list_models()
        assert len(started(log, "app-server")) == 2
        await p.stop()
        return models, p.status()

    models, status = asyncio.run(run())
    assert [(m.id, m.name, m.locality, m.prices) for m in models] == [
        ("chatgpt/gpt-6-luna", "ChatGPT · GPT-6 Luna", "cloud", {}),
        ("chatgpt/gpt-7-sol", "ChatGPT · GPT-7 Sol", "cloud", {}),  # a new one comes by itself; the hidden one does not
    ]
    assert models[0].capabilities == {"subscription": True, "vision": True, "efforts": ["low", "medium", "high"],
                                      "context": 258400}  # fmt: skip
    assert models[1].capabilities["vision"] is False and models[1].capabilities["efforts"] == ["low"]
    assert (status["installed"], status["signed_in"], status["plan"]) == (True, True, "plus")
    assert [(s["window"], s["used"], s["status"]) for s in status["limits"]] == [
        ("five_hour", 0.12, "allowed"), ("seven_day", 0.3, "allowed")]  # fmt: skip
    assert len(told) == 1 and "example.com" not in json.dumps(status)  # the account's address is nobody's business
    assert all(run["env"]["OPENAI_API_KEY"] is None for run in log() if "env" in run)
    written = json.loads((tmp_path / "codex" / "models.json").read_text(encoding="utf-8"))["models"]
    luna = next(m for m in written if m["slug"] == "gpt-6-luna")
    assert luna["tool_mode"] is None and luna["multi_agent_version"] is None and not luna["supports_search_tool"]
    assert luna["truncation_policy"]["limit"] > 1_000_000 and luna["context_window"] == 272000
    assert "tool_mode" not in next(m for m in written if m["slug"] == "gpt-7-sol")  # nothing it did not have


@pytest.mark.parametrize("who", ["1", "key"])
def test_without_codex_or_its_sign_in_there_are_no_models(tmp_path, monkeypatch, who):
    none = ChatGptProvider(tmp_path / "none", lambda: None)
    assert asyncio.run(none.list_models()) == [] and none.status()["installed"] is False
    monkeypatch.setenv("FAKE_CODEX_SIGNED_OUT", who)  # nobody, or an API key: that one is paid by the token
    p = provider(tmp_path)
    assert asyncio.run(p.list_models()) == []
    assert (p.status()["installed"], p.status()["signed_in"]) == (True, False)
    broken = ChatGptProvider(tmp_path / "broken", lambda: [sys.executable, "-c", "raise SystemExit('no such file')"])
    with pytest.raises(ProviderError, match="Codex: it ended"):
        asyncio.run(broken.list_models())
    assert broken.status()["detail"]


def test_the_hubs_start_and_the_persons_check_at_once(tmp_path, log):
    """Both looks together (seen live, 2026-12-15): the second put «not signed in» over what the first had found, and
    «Проверить» answered so with the models already in the list."""

    async def run():
        p = provider(tmp_path)
        start = asyncio.create_task(p.list_models())
        await asyncio.sleep(0.05)
        p.look_again()
        seen = []

        async def watch():
            while not check.done():
                seen.append(p.status()["signed_in"])
                await asyncio.sleep(0.01)

        check = asyncio.create_task(p.list_models())
        watching = asyncio.create_task(watch())
        assert await check == await start
        await watching
        assert p.status()["signed_in"] is True
        assert seen == sorted(seen)  # once found, not taken back while the other look goes on
        await p.stop()

    asyncio.run(run())
    assert len(started(log, "app-server")) == 2  # asked again after the first had begun: looked again


def test_names_and_limits_as_codex_tells_them():
    assert model_name("GPT-6-Luna") == "GPT-6 Luna" and model_name("GPT-5.6-Luna") == "GPT-5.6 Luna"
    assert model_name("o7 mini") == "o7 mini"
    found = read_limits({"primary": {"usedPercent": 100, "windowDurationMins": 43200, "resetsAt": 1797674990},
                         "secondary": {"usedPercent": 81.5, "windowDurationMins": 77, "resetsAt": None}})  # fmt: skip
    assert (found["month"]["status"], found["month"]["resets_at"]) == ("rejected", 1797674990.0)
    assert (found["secondary"]["status"], found["secondary"]["used"]) == ("allowed_warning", 0.815)
    assert read_limits({"primary": None}) == {}


# --- an answer ---


class Talk:
    """A conversation with the model, as the chat keeps it: each answer goes back with its own items."""

    def __init__(self, p: ChatGptProvider, prompt: str = "Ты - AFO."):
        self.p, self.messages = p, [{"role": "system", "content": prompt}]

    async def step(self, words: str = "", *, cancel=None, stop_at: str = "", effort="max", tools=True):
        if words:
            self.messages.append({"role": "user", "content": words})
        cancel, got = cancel or asyncio.Event(), {"content": "", "reasoning": ""}
        extra = {"tools": [TOOL]} if tools else {}
        async for event in self.p.stream_chat("gpt-6-luna", self.messages, effort, cancel, **extra):
            if event.kind in got:
                got[event.kind] += event.text
            if stop_at and stop_at in got["content"]:
                cancel.set()
        self.messages.append(
            {
                "role": "assistant",
                "content": got["content"],
                "provider": "chatgpt",
                "provider_raw": json.loads(json.dumps(event.raw)),
                "tool_calls": event.tool_calls,
            }
        )
        self.thought = got["reasoning"]
        return got["content"], event

    def result(self, call: dict, output: str) -> None:
        self.messages.append({"role": "tool", "tool_call_id": call["id"], "name": call["name"], "content": output,
                              "is_error": False})  # fmt: skip


def test_a_conversation_goes_on_in_one_thread(tmp_path, log):
    """A call comes back as the step's end and its result goes on with the same turn; the next message goes into the
    same thread, alone: the service reads the rest from its cache."""

    async def run():
        p = provider(tmp_path)
        await p.list_models()
        talk = Talk(p)
        _, end = await talk.step("read it")
        assert end.tool_calls == [{"id": "call_1", "name": "read_file", "input": {"path": "notes.txt"}}]
        assert end.raw["output"][0]["type"] == "function_call" and "turn_id" not in json.dumps(end.raw)
        assert (end.usage["output_tokens"], end.usage["cached_input_tokens"]) == (5, 90)
        talk.result(end.tool_calls[0], "число 42")
        assert (await talk.step())[0] == "В файле: число 42"
        text, end = await talk.step("think about it")
        assert text == "Придумал." and talk.thought == "Подумаю.\n\nЕщё подумаю."
        assert end.usage["output_tokens"] == 40 and end.stats["subscription"] is True
        assert (await talk.step("and now?"))[0] == "Сообщений: 5."
        running = p._running[1]._process.pid
        await p.stop()
        return running

    pid = asyncio.run(run())
    assert len(log("thread/start")) == 1 and len(log("turn/start")) == 3
    (begun,) = log("thread/start")
    assert begun["baseInstructions"] == "Ты - AFO." and begun["environments"] == [] and begun["ephemeral"] is True
    assert begun["dynamicTools"] == [{"type": "function", "name": "read_file", "description": "Read a file",
                                      "inputSchema": TOOL["parameters"]}]  # fmt: skip
    put = [params["items"] for params in log("thread/inject_items")]
    assert [len(items) for items in put] == [1, 1, 1]  # each message once
    assert put[0] == [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": "read it"}]}]
    assert all(turn["input"] == [] and turn["effort"] == "high" for turn in log("turn/start"))  # its strongest
    last = settings_of(started(log, "app-server")[-1])
    assert last["mcp_servers"] == '{"blender"={enabled=false},"my server.v2"={enabled=false}}'
    assert Path(json.loads(last["model_catalog_json"])) == tmp_path / "codex" / "models.json"
    assert Path(started(log, "app-server")[-1]["cwd"]) == tmp_path / "codex"
    assert not is_alive(pid)


def test_a_history_that_changed_is_a_new_thread(tmp_path, log):
    """Another prompt, a history shortened to fit, a hub restarted: the thread is made anew, from the whole history -
    the model's own items in it as they came."""

    async def run():
        p = provider(tmp_path)
        await p.list_models()
        talk = Talk(p)
        await talk.step("think")
        talk.messages[0]["content"] = "Ты - AFO. Отвечай коротко."
        assert (await talk.step("second"))[0] == "Сообщений: 3."
        await p.stop()  # as a restarted hub: it has no threads, the history is in its database
        fresh = provider(tmp_path)
        talk.p = fresh  # its catalog is not read yet
        assert (await talk.step("third"))[0] == "Сообщений: 5."
        del talk.messages[1:3]  # the beginning left out
        assert (await talk.step("fourth"))[0] == "Сообщений: 5."
        await fresh.stop()

    asyncio.run(run())
    assert len(log("thread/start")) == 4
    whole = log("thread/inject_items")[1]["items"]
    assert [i["type"] for i in whole] == ["message", "reasoning", "message", "message"]
    assert whole[1]["encrypted_content"] == "gAAAA-opaque"


def test_two_conversations_at_once_do_not_mix(tmp_path, log):
    async def run():
        p = provider(tmp_path)
        await p.list_models()
        one, two = Talk(p), Talk(p)
        (_, first), (said, _) = await asyncio.gather(one.step("read"), two.step("hello"))
        one.result(first.tool_calls[0], "раз")
        both = await asyncio.gather(one.step(), two.step("again"))
        assert (said, [text for text, _ in both]) == ("Сообщений: 1.", ["В файле: раз", "Сообщений: 3."])
        await p.stop()

    asyncio.run(run())
    assert len(log("thread/start")) == 2 and len(started(log, "app-server")) == 2  # the look's, then one for both


def test_a_stop_ends_the_turn_and_the_next_message_has_it_all(tmp_path, log):
    async def run():
        p = provider(tmp_path)
        await p.list_models()
        talk = Talk(p)
        before = time.monotonic()
        text, end = await talk.step("hang", stop_at="Начинаю")
        assert time.monotonic() - before < 10
        assert text == "Начинаю" and end.usage["estimated"] == 1 and end.raw is None and end.stop_reason is None
        assert (await talk.step("and?"))[0] == "Сообщений: 3."
        await p.stop()

    asyncio.run(run())
    assert log("turn/interrupt") == [{"threadId": "thread-1", "turnId": "thread-1-turn-1"}]
    assert log("thread/inject_items")[1]["items"][1]["content"] == [{"type": "output_text", "text": "Начинаю"}]


def test_what_codex_refuses_is_said_in_the_hubs_words(tmp_path):
    limits = []

    async def on_limits(found):
        limits.append(found)

    async def run():
        p = provider(tmp_path, on_limits=on_limits)
        await p.list_models()
        said = []
        for words in ("limit", "too long"):
            with pytest.raises(ProviderError) as refused:
                await Talk(p).step(words)
            assert refused.value.again is None
            said.append(str(refused.value))
        assert p.limits()[0]["status"] == "rejected"
        await p.stop()
        return said

    limit, long = asyncio.run(run())
    at = time.strftime("%d.%m %H:%M", time.localtime(limits[-1][0]["resets_at"]))
    assert f"limit is reached until {at}" in limit and "You've hit your usage limit." in limit
    assert "подписк" in explain(limit)[0]  # plainly, not «Поставщик просит подождать»
    assert fit.OVERFLOW.search(long)  # the hub shortens the chat and asks again
    assert [len(told) for told in limits] == [2, 2]


def test_codex_gone_in_the_middle_and_between_two_messages(tmp_path, log):
    async def run():
        p = provider(tmp_path)
        await p.list_models()
        talk = Talk(p)
        await talk.step("hello")
        with pytest.raises(ProviderError) as died:
            await Talk(p).step("die")
        assert "thread panicked" in str(died.value) and "example.com" not in str(died.value)
        assert died.value.again is not None  # nothing but Codex itself is the matter: it may be asked again
        assert (await talk.step("and?"))[0] == "Сообщений: 3."  # a new one, with the history
        p._running[1]._process.kill()
        await asyncio.to_thread(p._running[1]._process.wait)
        await asyncio.sleep(0.2)
        assert (await talk.step("still?"))[0] == "Сообщений: 5."
        await p.stop()

    asyncio.run(run())
    assert len(started(log, "app-server")) == 4


def test_codex_gets_no_permission_and_its_own_tool_is_left_out(tmp_path):
    async def run():
        p = provider(tmp_path)
        await p.list_models()
        talk = Talk(p)
        assert (await talk.step("permission"))[0] == "Отказано."
        text, end = await talk.step("own tool")
        assert text == "Сделал сам." and end.raw is None  # a call the hub never had is no part of the chat (Ч1)
        assert (await talk.step("go on"))[0] == "Сообщений: 5."
        await p.stop()

    asyncio.run(run())


def test_an_older_codex_that_tells_no_items(tmp_path, monkeypatch, log):
    monkeypatch.setenv("FAKE_CODEX_NO_RAW", "1")
    monkeypatch.setattr("hub.gateway.chatgpt_provider.QUIET_S", 0.3)

    async def run():
        p = provider(tmp_path)
        await p.list_models()
        talk = Talk(p)
        _, end = await talk.step("read")
        assert end.tool_calls[0]["name"] == "read_file" and end.raw is None
        talk.result(end.tool_calls[0], "42")
        text, end = await talk.step()
        assert text == "В файле: 42" and end.usage["output_tokens"] == 7
        await p.stop()

    asyncio.run(run())
    assert [i["type"] for i in log("thread/inject_items")[1]["items"]] == [
        "message", "function_call", "function_call_output"]  # fmt: skip


def test_a_codex_that_keeps_its_own_shell_is_not_used(tmp_path, monkeypatch, log):
    """Its model would read a project only local models may see (D10) past the hub: asked for nothing."""
    monkeypatch.setenv("FAKE_CODEX_OWN_SHELL", "1")

    async def run():
        p = provider(tmp_path)
        await p.list_models()
        with pytest.raises(ProviderError, match="update it") as refused:
            await Talk(p).step("read")
        await p.stop()
        return str(refused.value)

    assert "Codex" in explain(asyncio.run(run()))[0]
    assert log("turn/start") == [] and log("thread/inject_items") == []


def test_codex_nobody_needs_is_closed(tmp_path, log):
    async def run():
        p = provider(tmp_path, rest_s=0.5)
        await p.list_models()
        talk = Talk(p)
        await talk.step("hello")
        pid = p._running[1]._process.pid
        async with asyncio.timeout(15):
            while is_alive(pid):
                await asyncio.sleep(0.05)
        assert p._running is None and p._held == []
        assert (await talk.step("again"))[0] == "Сообщений: 3."
        task = asyncio.create_task(talk.step("hang"))  # an answer under way is not «nobody»
        await asyncio.sleep(1.5)
        assert p._running is not None and not task.done()
        pid = p._running[1]._process.pid
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await p.stop()
        assert not is_alive(pid)

    asyncio.run(run())


# --- in the hub ---


@pytest.fixture
def hub(tmp_path, log):
    app = create_app(HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9"))
    with TestClient(app, base_url=BASE) as client:
        client.token = (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        assert client.get("/v1/chatgpt", headers=auth(client)).json()["installed"] is False
        app.state.chatgpt._find = lambda: FAKE  # Codex installed and signed in to while the hub runs
        status = client.post("/v1/chatgpt/look", headers=auth(client)).json()
        assert status["signed_in"] is True and status["plan"] == "plus"
        yield client


def test_a_chat_works_with_the_hubs_tools_and_rights(hub, tmp_path, log):
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "notes.txt").write_text("число 42", encoding="utf-8")
    state = hub.app.state
    project = hub.portal.call(state.db.acall, lambda conn: projects.add_project(conn, str(folder), "Мой"))
    assert hub.patch(f"/v1/projects/{project.id}", headers=auth(hub), json={"cloud_ok": True}).status_code == 200
    chat = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
    hub.put(f"/v1/conversations/{chat}/projects", headers=auth(hub), json={"project_ids": [project.id]})
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()
        sent = hub.post(f"/v1/conversations/{chat}/messages", headers=auth(hub),
                        json={"content": "read the notes", "model_id": "chatgpt/gpt-6-luna"})  # fmt: skip
        assert sent.status_code == 202, sent.text
        done = drain_until(ws, "chat.done")[-1]["payload"]
        assert done["cost_usd"] == 0.0 and done["stats"]["subscription"] is True
        hub.post(f"/v1/conversations/{chat}/messages", headers=auth(hub),
                 json={"content": "thanks", "model_id": "chatgpt/gpt-6-luna"})  # fmt: skip
        drain_until(ws, "chat.done")
        hub.post(f"/v1/conversations/{chat}/messages", headers=auth(hub),
                 json={"content": "limit", "model_id": "chatgpt/gpt-6-luna"})  # fmt: skip
        seen = []
        while not seen or seen[-1]["type"] != "chat.error":
            seen.append(ws.receive_json())
        assert "chatgpt.limits" in [e["type"] for e in seen]
    messages = hub.get(f"/v1/conversations/{chat}", headers=auth(hub)).json()["messages"]
    texts = ["".join(b.get("text", "") for b in m["content"]) for m in messages if m["role"] == "assistant"]
    assert "число 42" in texts[1] and texts[2].startswith("Сообщений:")  # the hub read the file
    assert len(log("thread/start")) == 1  # the chat's own words for a model do not change from message to message
    begun = log("thread/start")[0]
    assert {"read_file", "write_file"} <= {t["name"] for t in begun["dynamicTools"]}
    assert str(folder) in begun["baseInstructions"] or "Мой" in json.dumps(log(), ensure_ascii=False)
    assert hub.get("/v1/chatgpt", headers=auth(hub)).json()["limits"][0]["status"] == "rejected"


def test_other_programs_do_not_get_the_subscription(hub):
    listed = hub.get("/v1/openai/models", headers=auth(hub)).json()["data"]
    assert not [m for m in listed if m["id"].startswith("chatgpt/")]
    asked = hub.post("/v1/openai/chat/completions", headers=auth(hub), json={
        "model": "chatgpt/gpt-6-luna", "messages": [{"role": "user", "content": "hi"}]})  # fmt: skip
    assert asked.status_code == 404


def test_the_hub_leaves_no_codex_behind(tmp_path, log):
    app = create_app(HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9"))
    with TestClient(app, base_url=BASE) as client:
        client.token = (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        app.state.chatgpt._find = lambda: FAKE
        client.post("/v1/chatgpt/look", headers=auth(client))
        chat = client.post("/v1/conversations", headers=auth(client), json={}).json()["id"]
        with client.websocket_connect("/v1/events", headers={**auth(client), **WS_HOST}) as ws:
            ws.receive_json()
            client.post(f"/v1/conversations/{chat}/messages", headers=auth(client),
                        json={"content": "hang", "model_id": "chatgpt/gpt-6-luna"})  # fmt: skip
            while ws.receive_json()["type"] != "chat.delta":
                pass
    runs = [run["pid"] for run in started(log, "app-server")]
    assert len(runs) == 2 and not [pid for pid in runs if is_alive(pid)]


def test_an_interrupted_answer_is_broken_off(tmp_path):
    """Codex ends a turn by itself: what came is no whole answer."""
    from hub.gateway.chatgpt_provider import Answer, Held

    held = Held(None, "t", "m", "", "", None, turn="t1")
    answer = Answer()
    answer.hear(held, "turn/completed", {"turn": {"id": "t1", "status": "interrupted"}}, None)
    assert answer.over and answer.cut and not answer.replayed and BROKE_OFF
