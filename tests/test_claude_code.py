"""Claude Code under the hub (stage 4.3, D8, D18): finding the CLI, reading its stream, and whole turns against a real
hub over HTTP - with a stand-in CLI (tests/fake_claude.py), never the user's Claude Code."""

import json
import logging
import os
import socket
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
import uvicorn
from websockets.sync.client import connect

from common.paths import data_paths
from hub import approvals, guard, projects, store
from hub.auth import find_client, rotate_token
from hub.chat import _to_prompt
from hub.claude_code import (
    CONVERSATION_HEADER,
    HUB_CLIENT,
    PERMISSION_TOOL,
    ClaudeCodeProvider,
    ClaudeCodeRunner,
    Translator,
    child_env,
    current_limits,
    earlier_text,
    effort_for,
    error_text,
    find_cli,
    private_rules,
    read_limit,
    since_own,
    usage_of,
    user_line,
)
from hub.server import create_app
from hub.settings import HubSettings

FAKE = [sys.executable, str(Path(__file__).with_name("fake_claude.py"))]
NO = "not done: the user said no - "  # how a «no» with a comment reaches a model (stage 28)


# --- finding the CLI ---


@pytest.mark.skipif(sys.platform == "darwin", reason="Windows' places; a Mac's are the test after it (M1.5)")
def test_the_cli_is_found_where_its_installers_put_it(tmp_path):
    empty = {"USERPROFILE": str(tmp_path / "home"), "APPDATA": str(tmp_path / "roaming"), "PATH": ""}
    assert find_cli({**empty, "LOCALCHAT_CLAUDE": str(tmp_path / "missing.exe")}) is None
    bundled = tmp_path / "roaming" / "Claude" / "claude-code"
    for version in ("2.1.99", "2.1.308", "2.1.304"):
        (bundled / version / "abc").mkdir(parents=True)
        (bundled / version / "abc" / "claude.exe").write_bytes(b"")
    assert find_cli(empty) == [str(bundled / "2.1.308" / "abc" / "claude.exe")]  # the desktop app's newest copy
    native = tmp_path / "home" / ".local" / "bin"
    native.mkdir(parents=True)
    (native / "claude.exe").write_bytes(b"")
    assert find_cli(empty) == [str(native / "claude.exe")]  # the native installer's comes first
    chosen = tmp_path / "my-claude.exe"
    chosen.write_bytes(b"")
    assert find_cli({**empty, "LOCALCHAT_CLAUDE": str(chosen)}) == [str(chosen)]


def test_without_the_cli_there_are_no_claude_code_models():
    import asyncio

    assert asyncio.run(ClaudeCodeProvider(lambda: None).list_models()) == []
    models = asyncio.run(ClaudeCodeProvider(lambda: FAKE).list_models())
    assert [m.id for m in models] == ["claude-code/default", "claude-code/opus", "claude-code/sonnet",
                                      "claude-code/haiku"]  # fmt: skip
    assert all(m.locality == "cloud" and m.prices == {} for m in models)  # a cloud model, paid by the subscription


# --- its stream ---


def assistant(message_id, *blocks, parent=None):
    return {"type": "assistant", "parent_tool_use_id": parent, "message": {"id": message_id, "content": list(blocks)}}


def test_the_blocks_of_one_message_become_one_message():
    t = Translator()
    steps = [
        *t.feed({"type": "system", "subtype": "init", "session_id": "s1"}),
        *t.feed({"type": "stream_event", "event": {"delta": {"type": "text_delta", "text": "Сейчас"}}}),
        *t.feed(assistant("m1", {"type": "thinking", "thinking": "думаю"})),
        *t.feed(assistant("m1", {"type": "text", "text": "Сейчас посмотрю."})),
        *t.feed(assistant("m1", {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "a.py"}})),
        *t.feed(assistant("m1", {"type": "tool_use", "id": "t2", "name": "Bash", "input": {"command": "ls"}})),
        *t.feed(assistant("x", {"type": "text", "text": "subagent"}, parent="t9")),
        *t.feed({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "text", "text": "print(1)"}]},
            {"type": "tool_result", "tool_use_id": "t2", "content": "x" * 40_000, "is_error": True}]}}),
        *t.feed(assistant("m2", {"type": "text", "text": "Готово."})),
        *t.feed({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed_warning"}}),
        *t.feed({"type": "result", "subtype": "success", "is_error": False}),
    ]  # fmt: skip
    kinds = [(s.kind, s.role) for s in steps]
    assert kinds == [("session", ""), ("delta", "content"), ("message", "assistant"), ("message", "assistant"),
                     ("sub", ""), ("message", "tool"), ("message", "assistant"), ("limit", ""),
                     ("result", "")]  # fmt: skip
    first, second, results, last = (s.data for s in steps if s.kind == "message")
    assert [b["type"] for b in first] == ["reasoning", "text", "tool_call"]  # gathered, up to the first call
    assert second == [{"type": "tool_call", "id": "t2", "name": "Bash", "input": {"command": "ls"}}]
    assert results[0] == {"type": "tool_result", "id": "t1", "name": "Read", "output": "print(1)", "error": False}
    assert results[1]["error"] is True and results[1]["name"] == "Bash" and "ещё 10000 символов" in results[1]["output"]
    assert last == [{"type": "text", "text": "Готово."}]
    messages = [s.data for s in steps if s.kind == "message"]
    assert "subagent" not in json.dumps(messages, ensure_ascii=False)  # a subagent's text is not the chat's own


def test_a_subagents_steps_go_with_the_call_that_started_it():
    """21.3: a subagent's texts, calls and results come as steps under the call that started it, and go with that
    call's result; a long text is cut, a call's input keeps its short values."""
    t = Translator()
    t.feed(assistant("m1", {"type": "tool_use", "id": "a1", "name": "Agent", "input": {"description": "Найти"}}))
    sub = [*t.feed(assistant("s1", {"type": "text", "text": "Ищу. " + "x" * 3000}, parent="a1")),
           *t.feed(assistant("s1", {"type": "tool_use", "id": "r1", "name": "Write",
                                    "input": {"file_path": "a.py", "content": "y" * 5000}}, parent="a1")),
           *t.feed({"type": "user", "parent_tool_use_id": "a1", "message": {"content": [
               {"type": "tool_result", "tool_use_id": "r1", "content": "denied", "is_error": True}]}})]  # fmt: skip
    assert [(s.kind, s.data["parent"], s.data["step"]["type"]) for s in sub] == [
        ("sub", "a1", "text"), ("sub", "a1", "call"), ("sub", "a1", "result")]  # fmt: skip
    text, call, result = (s.data["step"] for s in sub)
    assert len(text["text"]) == 2000 and text["text"].endswith("…")
    assert call["name"] == "Write" and call["input"]["file_path"] == "a.py" and len(call["input"]["content"]) == 200
    assert result == {"type": "result", "name": "Write", "error": True, "output": "denied"}
    (done,) = t.feed({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "a1",
                                                                "content": "Нашёл"}]}})  # fmt: skip
    assert done.data[0]["output"] == "Нашёл" and done.data[0]["sub"] == [text, call, result]


def test_usage_errors_input_and_environment():
    result = {"usage": {"input_tokens": 10, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 20,
                        "output_tokens": 30}}  # fmt: skip
    assert usage_of(result) == {"input_tokens": 130, "cached_input_tokens": 100, "cache_write_tokens": 20,
                                "output_tokens": 30, "estimated": 1}  # fmt: skip
    assert error_text({"errors": ["limit", "again"]}) == "limit; again"
    assert error_text({"result": "boom", "errors": ["x"]}) == "boom"
    assert error_text({"subtype": "error_max_turns"}) == "error_max_turns"
    line = user_line("строка\nвторая")
    assert line.endswith(b"\n") and line.count(b"\n") == 1
    assert json.loads(line) == {"type": "user", "message": {"role": "user", "content": "строка\nвторая"},
                                "parent_tool_use_id": None}  # fmt: skip
    billing = {"ANTHROPIC_API_KEY": "sk", "anthropic_auth_token": "t", "CLAUDE_CODE_USE_VERTEX": "1"}
    env = child_env({"PATH": "x", **billing})
    assert env["PATH"] == "x" and not set(billing) & set(env)
    assert int(env["MCP_TOOL_TIMEOUT"]) >= 3600_000 and env["CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT"] == "0"


def test_the_chats_depth_and_the_models_that_have_none():
    """21.2: the chat's depth goes as --effort - not to a session whose model has no effort levels (as the CLI
    named it); the user's CLAUDE_CODE_EFFORT_LEVEL would win over the flag, so it stays out when the hub gives one."""
    assert effort_for("high", None) == "high" and effort_for("xhigh", "claude-opus-4-6") == "xhigh"
    assert effort_for("max", "claude-opus-5-5") == "max" and effort_for("low", "claude-haiku-5-5") == "low"
    for old in ("claude-3-5-sonnet-20241022", "claude-opus-4-5-20251101", "claude-sonnet-4-20250514",
                "claude-haiku-4-5-20251001", "claude-opus-4-1-20250805"):  # fmt: skip
        assert effort_for("high", old) is None, old
    assert effort_for("high", "claude-opus-4-8[1m]") == "high" and effort_for("", "claude-opus-5-5") is None
    env = {"PATH": "x", "CLAUDE_CODE_EFFORT_LEVEL": "low"}
    assert child_env(env)["CLAUDE_CODE_EFFORT_LEVEL"] == "low"  # no depth from the hub: the user's own stands
    assert "CLAUDE_CODE_EFFORT_LEVEL" not in child_env(env, effort=True)


def test_a_limits_info_in_either_spelling():
    """20.3: the documentation spells the fields two ways and does not say seconds or milliseconds."""
    camel = read_limit({"status": "rejected", "resetsAt": 1890000000, "rateLimitType": "five_hour", "utilization": 1})
    snake = read_limit({"status": "allowed_warning", "resets_at": 1890000000000, "rate_limit_type": "seven_day",
                        "utilization": 85})  # a percentage  # fmt: skip
    assert camel == {"status": "rejected", "window": "five_hour", "used": 1.0, "resets_at": 1890000000.0}
    assert snake == {"status": "allowed_warning", "window": "seven_day", "used": 0.85, "resets_at": 1890000000.0}
    assert read_limit({"status": "allowed"}) == {"status": "allowed", "window": "", "used": None, "resets_at": None}
    known = {
        "five_hour": {**camel, "resets_at": 100.0, "seen_at": 50.0},  # reset already: gone
        "seven_day": {**snake, "seen_at": 50.0},
        "": {"status": "rejected", "window": "", "resets_at": None, "seen_at": 90.0},
    }
    assert [s["window"] for s in current_limits(known, now=200.0)] == ["", "seven_day"]  # no reset said: a while
    assert [s["window"] for s in current_limits(known, now=90.0 + 601)] == ["seven_day"]


def rule_form(path):
    """A path as Claude Code's rules name it: an absolute path //path; on Windows its POSIX form - D:\\x is //d/x."""
    if os.name != "nt":
        return "/" + path.as_posix()
    form = "//" + path.as_posix().replace(":", "", 1)
    return form[:2] + form[2].lower() + form[3:]


def test_the_data_folder_closed_but_the_way_to_a_copy_inside_it(tmp_path, monkeypatch):
    """20.5: a project outside the hub's data folder - the whole folder closed; one inside it (a proving ground's
    copy) - every entry beside the way down to it closed, the way itself open; a command there may name its own
    path, not climb out of it."""
    data = tmp_path / "Data"
    for folder in ("tokens", "logs", "proving/r1", "proving/r2"):
        (data / folder).mkdir(parents=True)
    (data / "hub.db").write_bytes(b"")
    monkeypatch.setattr(projects, "HUB_DATA", data.resolve())
    form = rule_form(data.resolve())
    assert private_rules(tmp_path / "elsewhere") == [f"Read({form}/**)", f"Edit({form}/**)"]
    assert private_rules() == private_rules(data)  # the folder itself is no copy
    rules = private_rules(data / "proving" / "r1")
    assert rules == [f"Read({form}/hub.db)", f"Edit({form}/hub.db)", f"Read({form}/logs/**)", f"Edit({form}/logs/**)",
                     f"Read({form}/tokens/**)", f"Edit({form}/tokens/**)", f"Read({form}/proving/r2/**)",
                     f"Edit({form}/proving/r2/**)"]  # fmt: skip
    if (tmp_path / "DATA").exists():  # a disk without case (Windows', a Mac's: M1.4б) - the copy spelled otherwise
        assert private_rules(tmp_path / "DATA" / "Proving" / "R1") == rules
    copy = data / "proving" / "r1"
    own = f'python "{copy}\\fizz.py"'
    assert not approvals.hub_data("Bash", {"command": own}, copy)
    assert approvals.hub_data("Bash", {"command": f'type "{copy}\\..\\..\\tokens\\x"'}, copy)
    assert approvals.hub_data("Bash", {"command": own}, tmp_path / "elsewhere")  # from outside: the hub's data


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's places")
def test_claude_code_is_found_in_a_macs_places(tmp_path):
    """The macOS plan, M1.5: Claude Code where a Mac keeps it - on PATH (the login shell's: a program started from
    Finder has the system's alone, M1.5), the native installer's ~/.local/bin/claude, the old ~/.claude/local, and the
    Claude app's own copy, ~/Library/Application Support/Claude/claude-code/<version>/<build>/claude.app/…/claude, the
    newest. Windows' places (claude.exe, npm's claude.cmd, %APPDATA%) were all it looked in."""
    from hub.claude_code import find_cli

    if any(Path(p).exists() for p in ("/opt/homebrew/bin/claude", "/usr/local/bin/claude")):
        pytest.skip("a Claude Code of this Mac's own in Homebrew's place")
    home = tmp_path / "me"
    env = {"HOME": str(home), "PATH": str(tmp_path / "empty")}
    assert find_cli(env) is None

    def made(path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n", encoding="utf-8")
        path.chmod(0o755)
        return path

    bundled = home / "Library" / "Application Support" / "Claude" / "claude-code"
    for version in ("2.1.9", "2.1.10"):
        made(bundled / version / "b86f" / "claude.app" / "Contents" / "MacOS" / "claude")
    assert find_cli(env) == [str(bundled / "2.1.10" / "b86f" / "claude.app" / "Contents" / "MacOS" / "claude")]
    old = made(home / ".claude" / "local" / "claude")
    assert find_cli(env) == [str(old)]
    native = made(home / ".local" / "bin" / "claude")
    assert find_cli(env) == [str(native)]
    on_path = made(tmp_path / "bin" / "claude")
    assert find_cli({**env, "PATH": str(tmp_path / "bin")}) == [str(on_path)]


def message(seq, role, content, model_id=None):
    return store.MessageRow(seq, seq, role, model_id, content, "")


def test_other_models_get_claude_codes_turns_as_text_only():
    call = {"type": "tool_call", "id": "t1", "name": "Edit", "input": {}}
    history = [
        message(1, "user", [{"type": "text", "text": "поправь"}]),
        message(2, "assistant", [{"type": "text", "text": "Правлю."}, call], "claude-code/default"),
        message(3, "tool", [{"type": "tool_result", "id": "t1", "name": "Edit", "output": "ok", "error": False}]),
        message(4, "assistant", [{"type": "text", "text": "Готово."}], "claude-code/default"),
        message(5, "user", [{"type": "text", "text": "а теперь ты"}]),
    ]  # fmt: skip
    prompt = _to_prompt(history)
    expected = [("user", "поправь"), ("assistant", "Правлю."), ("assistant", "Готово."), ("user", "а теперь ты")]
    assert [(p["role"], p["content"]) for p in prompt] == expected
    assert not any("tool_calls" in p or "provider_raw" in p for p in prompt)
    assert earlier_text(history[:1] + history[4:]) == "User: поправь\n\nUser: а теперь ты"
    other = message(6, "assistant", [{"type": "text", "text": "Порт 4242."}], "llama-swap/coder")
    asked = message(7, "user", [{"type": "text", "text": "а хост?"}])
    assert since_own(history) == []  # the person alone wrote after its answer: its session will hear them itself
    assert since_own([*history, other, asked]) == [history[4], other, asked]  # another model answered there
    assert since_own([history[0], other]) == [history[0], other]  # it has not answered in this chat yet
    assert since_own([history[0], other], heard=1) == [other]  # ... but its session was given the first (ВО108)
    assert since_own([*history, other, asked], heard=1) == [history[4], other, asked]  # its answer came later


# --- whole turns, through a real hub ---


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class LiveHub:
    """The hub app served by uvicorn on a free port in a thread: the stand-in CLI reaches its /mcp over HTTP."""

    def __init__(self):
        port = free_port()
        self.app = create_app(HubSettings(paths=data_paths(), port=port, llama_swap_url="http://127.0.0.1:9",
                                          status_interval_s=0, process_interval_s=0))  # fmt: skip
        config = uvicorn.Config(self.app, host="127.0.0.1", port=port, log_config=None, lifespan="on",
                                ws="websockets-sansio")  # fmt: skip
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        deadline = time.monotonic() + 30
        while not self.server.started:
            assert time.monotonic() < deadline, "the hub did not start"
            time.sleep(0.05)
        # the catalog read at start: a test's own sync comes after it, or a late one disables the stand-in's models
        while not self.app.state.initial_sync.done():
            assert time.monotonic() < deadline, "the hub's first catalog read did not end"
            time.sleep(0.05)
        token = (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {token}"},
                                 timeout=30)  # fmt: skip

    def close(self):
        self.http.close()
        self.server.should_exit = True
        self.thread.join(30)

    def wait_idle(self, cid, timeout=60):
        deadline = time.monotonic() + timeout
        while self.http.get(f"/v1/conversations/{cid}").json()["busy"]:
            assert time.monotonic() < deadline, "the turn did not end"
            time.sleep(0.05)
        return self.http.get(f"/v1/conversations/{cid}").json()

    def wait_approval(self, timeout=30):
        deadline = time.monotonic() + timeout
        while not (pending := self.http.get("/v1/approvals").json()["approvals"]):
            assert time.monotonic() < deadline, "no approval request came"
            time.sleep(0.05)
        return pending[0]

    def feed(self, types):
        events = self.http.get("/v1/feed", params={"limit": 200, "types": types}).json()["events"]
        return [e["type"] for e in events]


@pytest.fixture
def hub(repo, tmp_path, monkeypatch):
    log = tmp_path / "fake-claude.log"
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(log))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-api03-not-for-claude-code")  # must not reach the CLI (D8)
    live = LiveHub()
    try:
        live.app.state.claude_code._find = lambda: FAKE
        live.app.state.gateway.register(ClaudeCodeProvider(lambda: FAKE))
        assert live.http.post("/v1/models/sync").status_code == 200
        live.repo, live.log = repo, log
        pid = live.http.post("/v1/projects", json={"path": str(repo)}).json()["id"]
        live.http.patch(f"/v1/projects/{pid}", json={"cloud_ok": True})
        live.pid = pid
        yield live
    finally:
        live.close()


def runs(hub):
    return [json.loads(line) for line in hub.log.read_text(encoding="utf-8").splitlines()]


def chat_with_project(hub):
    cid = hub.http.post("/v1/conversations", json={}).json()["id"]
    hub.http.put(f"/v1/conversations/{cid}/projects", json={"project_ids": [hub.pid]})
    return cid


def send(hub, cid, text, model="claude-code/default"):
    response = hub.http.post(f"/v1/conversations/{cid}/messages", json={"content": text, "model_id": model})
    assert response.status_code == 202, response.text


def test_a_turn_asks_the_user_and_edits_when_allowed(hub):
    cid = chat_with_project(hub)
    send(hub, cid, "edit notes.txt please")
    asked = hub.wait_approval()
    assert asked["tool"] == "Edit" and asked["conversation_id"] == cid and asked["project_id"] == hub.pid
    assert "-свежий файл" in asked["preview"]["text"] and "+правленый файл" in asked["preview"]["text"]  # the real file
    assert hub.http.post(f"/v1/approvals/{asked['id']}", json={"allow": True}).status_code == 200
    chat = hub.wait_idle(cid)
    roles = [(m["role"], [b["type"] for b in m["content"]]) for m in chat["messages"]]
    assert roles == [("user", ["text"]), ("assistant", ["reasoning", "text", "tool_call"]), ("tool", ["tool_result"]),
                     ("assistant", ["text"])]  # fmt: skip
    assert chat["messages"][-1]["content"][0]["text"] == "Готово." and chat["messages"][-1]["model_id"] == (
        "claude-code/default"
    )
    assert (hub.repo / "notes.txt").read_text(encoding="utf-8") == "правленый файл\n"
    (first,) = runs(hub)
    assert first["cwd"] == str(hub.repo) and "--resume" not in first["argv"]
    assert first["argv"][first["argv"].index("--permission-prompt-tool") + 1] == PERMISSION_TOOL
    # its own file tools stay out of the hub's data folder (D46, step 13.12): deny rules in the turn's settings file
    data = rule_form(data_paths().root.resolve())
    assert first["settings"] == {"permissions": {"deny": [f"Read({data}/**)", f"Edit({data}/**)"]}}
    assert first["env"]["ANTHROPIC_API_KEY"] is None  # the subscription, never an API key (D8)
    assert int(first["env"]["MCP_TOOL_TIMEOUT"]) > 60_000
    assert not list((data_paths().root / "claude-code").glob(f"{cid}*"))  # its MCP config (with a token) is gone
    usage = hub.http.get("/v1/usage").json()
    assert usage["today_cost_usd"] == 0  # the subscription pays: no money counted (D12)
    assert "approval.requested" in hub.feed("approval.*") and "approval.decided" in hub.feed("approval.*")

    send(hub, cid, "and now something else")
    chat = hub.wait_idle(cid)
    second = runs(hub)[1]
    assert second["argv"][second["argv"].index("--resume") + 1]  # the same Claude Code session goes on
    assert chat["messages"][-1]["content"][0]["text"].startswith("Ответ на:")


def test_a_subagents_steps_are_kept_under_its_call(hub, monkeypatch):
    """21.3: Claude Code's subagent reads a file; the chat keeps what it did with the call that started it - its text
    too, with a CLI that knows --forward-subagent-text (2.1.211+); an older one sends its calls and results only."""
    cid = chat_with_project(hub)
    send(hub, cid, "use an agent")
    chat = hub.wait_idle(cid)
    roles = [(m["role"], [b["type"] for b in m["content"]]) for m in chat["messages"]]
    assert roles == [("user", ["text"]), ("assistant", ["tool_call"]), ("tool", ["tool_result"]),
                     ("assistant", ["text"])]  # the subagent's steps are no messages of their own  # fmt: skip
    result = chat["messages"][2]["content"][0]
    assert result["output"] == "Конфиг — conf.py"
    assert result["sub"] == [{"type": "text", "text": "Ищу конфиг."},
                             {"type": "call", "name": "Read", "input": {"file_path": "conf.py"}},
                             {"type": "result", "name": "Read", "error": False, "output": "x = 1"}]  # fmt: skip
    assert "--forward-subagent-text" in runs(hub)[0]["argv"]

    hub.app.state.claude_code._versions.clear()
    monkeypatch.setenv("FAKE_CLAUDE_VERSION", "2.1.200")
    send(hub, cid, "use an agent again")
    chat = hub.wait_idle(cid)
    assert "--forward-subagent-text" not in runs(hub)[1]["argv"]
    assert [s["type"] for s in chat["messages"][-2]["content"][0]["sub"]] == ["call", "result"]


def test_the_chats_depth_reaches_claude_code(hub, monkeypatch):
    """21.2: the depth the chat sends goes as --effort, and the user's CLAUDE_CODE_EFFORT_LEVEL - which would win
    over it - does not reach the CLI then."""
    monkeypatch.setenv("CLAUDE_CODE_EFFORT_LEVEL", "low")
    cid = chat_with_project(hub)
    body = {"content": "hello", "model_id": "claude-code/default", "effort": "xhigh"}
    assert hub.http.post(f"/v1/conversations/{cid}/messages", json=body).status_code == 202
    hub.wait_idle(cid)
    (run,) = runs(hub)
    assert run["argv"][run["argv"].index("--effort") + 1] == "xhigh"
    assert run["env"]["CLAUDE_CODE_EFFORT_LEVEL"] is None
    assert run["settings"]["permissions"]["deny"]  # its file tools stay out of the hub's data folder as before


def test_a_denial_with_a_comment_reaches_claude_code(hub):
    """The «no» as the hub's own models hear it, not the bare comment: live (stage 28) Haiku took «нет: папка данных
    хаба» for what PowerShell printed."""
    cid = chat_with_project(hub)
    send(hub, cid, "edit it")
    asked = hub.wait_approval()
    hub.http.post(f"/v1/approvals/{asked['id']}", json={"allow": False, "comment": "не трогай заметки"})
    chat = hub.wait_idle(cid)
    result = chat["messages"][2]["content"][0]
    assert result["error"] is True and result["output"] == f"{NO}не трогай заметки"
    assert chat["messages"][-1]["content"][0]["text"] == f"Не стал править: {NO}не трогай заметки"
    assert (hub.repo / "notes.txt").read_text(encoding="utf-8") == "свежий файл\n"


def test_a_part_of_claude_codes_edit_is_written_by_the_hub(hub):
    """17.3 (D51): Claude Code's Edit of several hunks shows them on the card as the hub's own writes do; allowed in
    part, the hub writes that part itself (a change in «Изменения», undone the same) and answers Claude Code with a
    «no» that says what went, where the rest is and to read the file again - its own Edit would have put it all."""
    (hub.repo / "conf.py").write_text("".join("x = 1\n" if n in (1, 20, 40) else f"# {n}\n" for n in range(1, 41)),
                                      encoding="utf-8", newline="\n")  # fmt: skip
    cid = chat_with_project(hub)
    send(hub, cid, "edit every x")
    asked = hub.wait_approval()
    assert asked["tool"] == "Edit" and [h["index"] for h in asked["preview"]["hunks"]] == [0, 1, 2]
    decided = hub.http.post(f"/v1/approvals/{asked['id']}", json={"allow": True, "hunks": [0, 2],
                                                                  "comment": "20-ю не трогай"})  # fmt: skip
    assert decided.status_code == 200
    chat = hub.wait_idle(cid)
    said = chat["messages"][2]["content"][0]["output"]
    assert said.startswith("Not run as asked: the user allowed a part of it, and the hub wrote that part. conf.py: "
                           "2 of 3 hunks applied")  # fmt: skip
    assert "line 20" in said and "20-ю не трогай" in said and "read it again" in said
    lines = (hub.repo / "conf.py").read_text(encoding="utf-8").splitlines()
    assert (lines[0], lines[19], lines[39]) == ("x = 2", "x = 1", "x = 2")
    (change,) = hub.http.get(f"/v1/projects/{hub.pid}/changes").json()["changes"]
    assert (change["tool"], change["path"], change["approval_id"]) == ("Edit", "conf.py", asked["id"])


def test_earlier_turns_of_other_models_go_with_the_first_message(hub):
    cid = chat_with_project(hub)
    hub.app.state.db.call(lambda c: store.add_message(c, cid, "user", [{"type": "text", "text": "что в проекте?"}]))
    hub.app.state.db.call(lambda c: store.add_message(c, cid, "assistant", [{"type": "text", "text": "Файлы."}],
                                                      model_id="llama-swap/coder"))  # fmt: skip
    send(hub, cid, "hello")
    hub.wait_idle(cid)
    (run,) = runs(hub)
    assert run["text"].startswith("<earlier_in_this_chat>\nUser: что в проекте?\n\nAssistant: Файлы.")
    assert run["text"].endswith("\n\nhello")


def session_of(hub, cid):
    row = hub.app.state.db.call(lambda c: c.execute("SELECT agent_session FROM conversations WHERE id = ?",
                                                    (cid,)).fetchone())  # fmt: skip
    return json.loads(row["agent_session"] or "{}")


def test_other_models_tool_calls_reach_claude_code_and_a_cut_start_is_marked(hub):
    """ВО107 (the user's word, the plan of 2026-12-06): what Claude Code learnt of other models' turns was their
    visible text only - which files they edited, which commands they ran was dropped -, and a long chat was cut from
    its start in the middle of a line with no mark, so the first half sentence read as the chat's start. Now each of
    another model's tool calls is a line - its name and its target (`path`, `command`, `url`, cut at 200 characters),
    never its result -, and a cut chat starts with a mark. (The tools' names here are not the hub's edit_file,
    run_command, web_fetch: the stand-in would take their words for what to do.)"""
    cid = chat_with_project(hub)
    write_it = {"project": "proj", "path": "src/app.py", "content": "x = 2"}
    long_command = "python -m pytest " + "tests/test_a.py " * 40

    def write(conn):
        store.add_message(conn, cid, "user", [{"type": "text", "text": "поправь app.py"}])
        store.add_message(conn, cid, "assistant", [{"type": "text", "text": "Правлю."},
                                                   {"type": "tool_call", "id": "t1", "name": "write_file",
                                                    "input": write_it},
                                                   {"type": "tool_call", "id": "t2", "name": "shell",
                                                    "input": {"project": "proj", "command": long_command}}],
                          model_id="llama-swap/coder")  # fmt: skip
        store.add_message(conn, cid, "tool", [{"type": "tool_result", "id": "t1", "name": "write_file",
                                               "output": "the secret result", "error": False}])  # fmt: skip
        store.add_message(conn, cid, "assistant", [{"type": "tool_call", "id": "t3", "name": "open_page",
                                                    "input": {"url": "https://example.com/doc"}}],
                          model_id="llama-swap/coder")  # fmt: skip

    hub.app.state.db.call(write)
    send(hub, cid, "hello")
    hub.wait_idle(cid)
    (run,) = runs(hub)
    said = run["text"]
    assert "Assistant: Правлю.\nAssistant called write_file: src/app.py\nAssistant called shell: python -m" in said
    called = next(line for line in said.splitlines() if line.startswith("Assistant called shell: "))
    assert len(called.removeprefix("Assistant called shell: ")) <= 200 and called.endswith("…")
    assert "Assistant called open_page: https://example.com/doc" in said
    assert "the secret result" not in said and "x = 2" not in said  # no results, no other arguments
    assert said.startswith("<earlier_in_this_chat>\nUser: поправь app.py\n\n")  # whole: no mark

    long = chat_with_project(hub)
    hub.app.state.db.call(lambda c: [store.add_message(c, long, "user", [{"type": "text", "text": f"строка {n} " * 50}])
                                     for n in range(30)])  # fmt: skip
    send(hub, long, "hello")
    hub.wait_idle(long)
    cut = runs(hub)[1]["text"]
    assert cut.startswith("<earlier_in_this_chat>\n[the start of the chat is left out]\n")
    assert "строка 29" in cut and "строка 0 " not in cut


def test_a_session_claude_code_no_longer_has_is_begun_anew(hub, monkeypatch):
    """ВО54: Claude Code clears its old sessions away; `--resume` of one it no longer has is refused («No
    conversation found with session ID»), and the chat kept that id - every message after it ended in the same
    error. Now the refusal is told from other failures: the session is forgotten and the turn asked once more in a
    new one, with the chat so far in words - Claude Code's own answers too, the new session knows none of them. No
    error in the chat; the new session is the chat's from then on. The same words go with the first message after
    the chat's folder changed (a session lives in its folder)."""
    cid = chat_with_project(hub)
    send(hub, cid, "one")
    hub.wait_idle(cid)
    old = session_of(hub, cid)["id"]
    monkeypatch.setenv("FAKE_CLAUDE_GONE", "1")
    send(hub, cid, "two")
    chat = hub.wait_idle(cid)
    assert chat["messages"][-1]["role"] == "assistant", chat["messages"][-1]
    answer = chat["messages"][-1]["content"][0]["text"]  # the stand-in says the end of what it was sent
    assert answer.startswith("Ответ на:") and answer.endswith("two")
    _first, refused, again = runs(hub)
    assert refused["argv"][refused["argv"].index("--resume") + 1] == old and "--resume" not in again["argv"]
    assert again["text"] == ("<earlier_in_this_chat>\nUser: one\n\nYou (Claude Code): Ответ на: one\n"
                             "</earlier_in_this_chat>\n\ntwo")  # fmt: skip
    assert "chat.error" not in hub.feed("chat.*")
    new = session_of(hub, cid)["id"]
    assert new and new != old
    monkeypatch.delenv("FAKE_CLAUDE_GONE")
    send(hub, cid, "three")
    hub.wait_idle(cid)
    third = runs(hub)[3]
    assert third["argv"][third["argv"].index("--resume") + 1] == new and third["text"] == "three"

    hub.http.put(f"/v1/conversations/{cid}/projects", json={"project_ids": []})  # the chat's own folder now
    send(hub, cid, "four")
    hub.wait_idle(cid)
    moved = runs(hub)[4]
    assert "--resume" not in moved["argv"] and moved["cwd"] != str(hub.repo)
    assert moved["text"].startswith("<earlier_in_this_chat>\nUser: one\n\nYou (Claude Code): Ответ на: one\n\n")
    assert "You (Claude Code): Ответ на: three\n</earlier_in_this_chat>\n\nfour" in moved["text"]


def test_a_session_refused_in_other_words_is_begun_anew_too(hub, monkeypatch, caplog):
    """ВО106: the refusal to go on with a session was known by the CLI's English words alone; a version that words it
    otherwise (or in another language) made it an error, and the chat kept the dead id - every message after it
    failed the same way (as before ВО54). Now a resumed turn that ended before its session began - no `system/init`,
    no message, a non-zero exit code, not stopped - is a session gone too; what the CLI said then is logged, so its
    new words are noticed."""
    cid = chat_with_project(hub)
    send(hub, cid, "one")
    hub.wait_idle(cid)
    old = session_of(hub, cid)["id"]
    monkeypatch.setenv("FAKE_CLAUDE_GONE", "1")
    monkeypatch.setenv("FAKE_CLAUDE_GONE_SAYS", "Keine Unterhaltung mit dieser Sitzungs-ID gefunden")
    with caplog.at_level(logging.WARNING, logger="hub.claude_code"):
        send(hub, cid, "two")
        chat = hub.wait_idle(cid)
    assert chat["messages"][-1]["role"] == "assistant", chat["messages"][-1]
    assert chat["messages"][-1]["content"][0]["text"].endswith("two")
    assert "chat.error" not in hub.feed("chat.*")
    _first, refused, again = runs(hub)
    assert refused["argv"][refused["argv"].index("--resume") + 1] == old and "--resume" not in again["argv"]
    new = session_of(hub, cid)["id"]
    assert new and new != old
    assert "Keine Unterhaltung mit dieser Sitzungs-ID gefunden" in caplog.text


def test_what_other_models_said_meanwhile_reaches_claude_code(hub):
    """ВО55, by the user's word of 2026-12-02 (question 7): a chat may be answered by Claude Code and by another
    model in turn. Claude Code's session holds its own turns only, so it did not know what the other model was asked
    and said after its last answer - the other way round worked. Now a message that goes on with its session
    carries what was said in the chat since its last answer, when another model answered there; nothing was - the
    message alone, as before; and what it was given once is not given again."""
    cid = chat_with_project(hub)
    send(hub, cid, "one")
    hub.wait_idle(cid)

    def other(asked: str, answered: str) -> None:
        def write(conn):
            store.add_message(conn, cid, "user", [{"type": "text", "text": asked}])
            store.add_message(conn, cid, "assistant", [{"type": "text", "text": answered}],
                              model_id="llama-swap/coder")  # fmt: skip

        hub.app.state.db.call(write)

    other("какой порт?", "the port is 4242")
    send(hub, cid, "two")
    hub.wait_idle(cid)
    second = runs(hub)[1]
    assert "--resume" in second["argv"]
    tag = "said_in_this_chat_since_your_last_answer"
    assert second["text"] == f"<{tag}>\nUser: какой порт?\n\nAssistant: the port is 4242\n</{tag}>\n\ntwo"
    send(hub, cid, "three")  # no one else spoke: the message alone
    hub.wait_idle(cid)
    assert runs(hub)[2]["text"] == "three"
    other("а хост?", "the host is local")
    send(hub, cid, "four")
    hub.wait_idle(cid)
    fourth = runs(hub)[3]["text"]
    assert "the host is local" in fourth and "4242" not in fourth and fourth.endswith("\n\nfour")


def test_what_a_stopped_turns_session_heard_is_not_said_again(hub):
    """ВО108: `since_own` went on from Claude Code's last answer in the chat; a turn stopped after its session began
    and before it answered left the session with its message and no answer - the next turn, another model having
    answered meanwhile, said the whole chat again, that message too. Now the session keeps the last message it was
    given (written with it at the turn's `init`), and what is said goes on from the later of that and its last
    answer."""
    cid = chat_with_project(hub)
    send(hub, cid, "hang on a moment")
    deadline = time.monotonic() + 30
    while not session_of(hub, cid).get("id"):  # its session began: the stand-in waits after `init`
        assert time.monotonic() < deadline, "the session did not begin"
        time.sleep(0.05)
    assert hub.http.post(f"/v1/conversations/{cid}/cancel").status_code in (200, 202)
    hub.wait_idle(cid, timeout=30)

    def other(conn):
        store.add_message(conn, cid, "user", [{"type": "text", "text": "какой порт?"}])
        store.add_message(conn, cid, "assistant", [{"type": "text", "text": "the port is 4242"}],
                          model_id="llama-swap/coder")  # fmt: skip

    hub.app.state.db.call(other)
    send(hub, cid, "two")
    deadline = time.monotonic() + 30
    while len(runs(hub)) < 2:  # read as it starts: the old code's text would hang it again
        assert time.monotonic() < deadline, "the second turn did not start"
        time.sleep(0.05)
    second = runs(hub)[1]
    assert "--resume" in second["argv"]
    tag = "said_in_this_chat_since_your_last_answer"
    assert second["text"] == f"<{tag}>\nUser: какой порт?\n\nAssistant: the port is 4242\n</{tag}>\n\ntwo"
    assert hub.wait_idle(cid)["messages"][-1]["content"][0]["text"].endswith("two")


def test_a_read_in_the_middle_of_its_answer_says_what_it_has_written(hub):
    """Ч63 (the «Чаты» audit of 2026-12-14): as for the hub's own answers - a window opened in the middle had only
    what came after."""
    cid = chat_with_project(hub)
    send(hub, cid, "halfway, please")
    deadline = time.monotonic() + 30
    while not ((found := hub.http.get(f"/v1/conversations/{cid}").json()["writing"]) or {}).get("text"):
        assert time.monotonic() < deadline, "nothing of the answer"
        time.sleep(0.05)
    assert found["reasoning"] == "Надо сказать." and found["model_id"].startswith("claude-code/")
    hub.http.post(f"/v1/conversations/{cid}/cancel")
    ended = hub.wait_idle(cid, timeout=30)
    assert ended["writing"] is None and ended["messages"][-1]["content"][-1]["text"] == found["text"]


def test_turns_at_once_get_one_token_and_an_empty_read_changes_none(hub):
    """ВО57: each turn asked for the hub's own client token and wrote its file anew, not whole; a turn that read
    the file while another wrote it saw it empty and made a new token - the one in the MCP config of the turns
    already running stopped working (401). Now one asks at a time, the file is written only when its token is not
    the client's, whole; a file read empty is read again before a new token is made - by a runner that holds no
    token yet: one that holds a token the hub knows reads no file (ВО109)."""
    runner = hub.app.state.claude_code
    token_file = data_paths().tokens / f"{HUB_CLIENT}.token"
    token_file.unlink(missing_ok=True)
    start = threading.Barrier(20)

    def ask() -> str:
        start.wait(10)
        return runner.token()

    with ThreadPoolExecutor(20) as pool:
        tokens = [asked.result(30) for asked in [pool.submit(ask) for _ in range(20)]]
    assert len(set(tokens)) == 1  # twenty turns at once: one token
    token = tokens[0]
    assert hub.app.state.db.call(lambda c: find_client(c, token)).name == HUB_CLIENT
    assert token_file.read_text(encoding="utf-8") == token
    written = token_file.stat().st_mtime_ns
    time.sleep(0.05)
    assert runner.token() == token and token_file.stat().st_mtime_ns == written  # it holds the token: not written

    # as after the hub's restart: nothing held, the file is read (ВО109)
    fresh = ClaudeCodeRunner(hub.app.state.db, hub.app.state.bus, data_paths(), lambda: "")
    token_file.write_text("", encoding="utf-8")  # read empty - another program has it for a moment
    back = threading.Timer(0.15, lambda: token_file.write_text(token, encoding="utf-8"))
    back.start()
    try:
        assert fresh.token() == token  # read again: the running turns' token stays
    finally:
        back.join()
    token_file.write_text("", encoding="utf-8")  # empty for good: the token held stays, written back (ВО109)
    assert runner.token() == token and token_file.read_text(encoding="utf-8") == token
    hub.app.state.db.call(lambda c: rotate_token(c, HUB_CLIENT))  # the hub no longer knows it: a new one, written
    new = runner.token()
    assert new != token and token_file.read_text(encoding="utf-8") == new
    assert hub.app.state.db.call(lambda c: find_client(c, new)).name == HUB_CLIENT
    assert not [f for f in token_file.parent.iterdir() if f.name.endswith(".localchat")]  # nothing left beside it


def test_a_token_file_held_emptied_or_deleted_keeps_the_running_token(hub):
    """ВО109: the file was the token's only keeper - held by another program (an antivirus, an indexer) or empty
    for longer than a third of a second, or deleted, and the hub made a new token: the one in every running turn's
    MCP config (and a hub terminal's) stopped working (401). Now the runner keeps the token it read or made; while
    the hub still knows it, that is the token - a file found missing or empty is written back -, and the file is read
    only when nothing is held."""
    runner = hub.app.state.claude_code
    token_file = data_paths().tokens / f"{HUB_CLIENT}.token"
    token = runner.token()

    def known(asked: str):
        return hub.app.state.db.call(lambda c: find_client(c, asked))

    token_file.write_bytes(b"")  # empty for good
    assert runner.token() == token and known(token).name == HUB_CLIENT
    assert token_file.read_text(encoding="utf-8") == token  # written back
    token_file.unlink()  # deleted
    assert runner.token() == token and token_file.read_text(encoding="utf-8") == token
    if sys.platform == "win32":  # held: another program has its bytes locked, a read fails
        import msvcrt

        with open(token_file, "r+b") as held:
            msvcrt.locking(held.fileno(), msvcrt.LK_NBLCK, len(token))
            try:
                assert runner.token() == token
            finally:
                held.seek(0)
                msvcrt.locking(held.fileno(), msvcrt.LK_UNLCK, len(token))
    assert known(token).name == HUB_CLIENT and token_file.read_text(encoding="utf-8") == token


def test_a_limit_and_an_error_end_the_turn(hub):
    cid = chat_with_project(hub)
    send(hub, cid, "limit")
    hub.wait_idle(cid)
    feed = hub.http.get("/v1/feed", params={"types": "chat.error,claude_code.limit"}).json()["events"]
    error = next(e for e in feed if e["type"] == "chat.error")
    assert error["payload"]["detail"] == "Claude Code: You've hit your session limit"
    limit = next(e for e in feed if e["type"] == "claude_code.limit")
    assert limit["payload"]["info"]["status"] == "rejected"


def test_the_subscriptions_limits_are_kept_and_a_goal_waits_for_them(hub):
    """20.3: what Claude Code tells of its subscription's limits is kept per window - both spellings its documentation
    shows, a reset in seconds or milliseconds -, and the window asks for it; a goal whose turn hits a reached limit
    does not fail: it pauses until the limit resets, and says so."""
    cid = chat_with_project(hub)
    send(hub, cid, "nearly there")
    hub.wait_idle(cid)
    found = hub.http.get("/v1/claude-code/limits").json()
    (week,) = found["limits"]
    assert (week["window"], week["status"], week["used"], week["resets_at"]) == ("seven_day", "allowed_warning",
                                                                                 0.85, 1890000000.0)  # fmt: skip
    assert found["limited_until"] is None
    set_goal(hub, cid, objective="the limit of the subscription")
    done = goal_settled(hub, cid, "paused", "blocked")
    assert done["goal"]["status"] == "paused" and "лимит подписки Claude Code до " in done["goal"]["detail"]
    found = hub.http.get("/v1/claude-code/limits").json()
    assert found["limited_until"] == 1890000000.0
    assert [s["window"] for s in found["limits"]] == ["five_hour", "seven_day"]
    told = hub.http.get("/v1/feed", params={"types": "goal.status"}).json()["events"]
    assert any(e["payload"]["status"] == "paused" and e["payload"]["subscription"] == 1890000000.0 for e in told)


def test_claude_code_sits_an_exam_in_its_copy(hub, monkeypatch):
    """20.5: Claude Code may sit the proving ground's exam - it works in its copy inside the hub's data folder, and the
    rest of that folder (the tokens, the database, the other copies) stays closed to its file tools; its run costs
    no money."""
    from tests.test_proving import FIZZ

    monkeypatch.setenv("FAKE_CLAUDE_WRITE", json.dumps({"fizzbuzz.py": FIZZ}))
    body = {"model_ids": ["claude-code/default"], "task_ids": ["fizzbuzz"]}
    started = hub.http.post("/v1/proving/exams", json=body)
    assert started.status_code == 201, started.text
    deadline, where = time.monotonic() + 180, f"/v1/proving/exams/{started.json()['exam']['id']}"
    while (exam := hub.http.get(where).json()["exam"])["status"] != "done":
        assert time.monotonic() < deadline, "the exam did not end"
        time.sleep(0.2)
    (run,) = exam["runs"]
    assert run["status"] == "passed", run["detail"]
    assert run["cost_usd"] == 0 and run["tokens"] > 0
    (rules,) = [r["settings"]["permissions"]["deny"] for r in runs(hub)]
    data = rule_form(data_paths().root.resolve())
    assert f"Read({data}/tokens/**)" in rules and f"Edit({data}/tokens/**)" in rules
    assert not any(r.startswith((f"Read({data}/**", f"Read({data}/proving/**")) for r in rules)  # the way is open
    assert not any(Path(run["folder"]).name in r for r in rules)  # and its own copy


def test_a_turn_can_be_stopped(hub):
    cid = chat_with_project(hub)
    send(hub, cid, "hang")
    deadline = time.monotonic() + 30
    while not runs_started(hub):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert hub.http.post(f"/v1/conversations/{cid}/cancel").status_code in (200, 202)
    hub.wait_idle(cid, timeout=30)
    done = hub.http.get("/v1/feed", params={"types": "chat.done"}).json()["events"]
    assert done[0]["payload"]["cancelled"] is True


def test_a_stopped_turns_tokens_are_in_the_usage(hub):
    """ВО99: a turn stopped before its result - «Стоп», a goal's minutes - wrote no usage row: what its messages had
    used, added up as they came, went to the goal and nowhere else; «Расход» never had it. Now it is written too,
    an estimate, said to be a stopped turn's."""
    cid = chat_with_project(hub)
    send(hub, cid, "spend")
    spent = hub.repo / "spent.txt"
    deadline = time.monotonic() + 30
    while not (spent.exists() and spent.read_text(encoding="utf-8") >= "2"):  # two messages of its model came
        assert time.monotonic() < deadline, "the turn did not go on"
        time.sleep(0.05)
    assert hub.http.post(f"/v1/conversations/{cid}/cancel").status_code in (200, 202)
    hub.wait_idle(cid, timeout=30)
    rows = hub.app.state.db.call(lambda c: c.execute(
        "SELECT input_tokens, cached_input_tokens, output_tokens, cost_usd, estimated, meta FROM usage"
        " WHERE conversation_id = ?", (cid,)).fetchall())  # fmt: skip
    assert len(rows) == 1, "a stopped turn wrote no usage"  # the old code: none
    (row,) = rows
    assert row["output_tokens"] >= 600 and row["cached_input_tokens"] >= 2000 and row["input_tokens"] >= 2200
    assert row["cost_usd"] == 0 and row["estimated"] == 1  # the subscription pays (D12)
    meta = json.loads(row["meta"])
    assert meta["cancelled"] is True and meta["subscription"] is True


def test_a_session_is_kept_when_its_new_start_failed_too(hub, monkeypatch):
    """ВО106, the other side: a resumed turn that fails before its session begins is taken for a session Claude Code
    no longer has, and the session was forgotten before the turn was tried in a new one. When that failed too, before
    its own start - Claude Code not logged in, its network down - the chat had lost a session that was fine: the next
    message began anew, the chat so far told in words. Now the session is kept until a new one begins."""
    cid = chat_with_project(hub)
    send(hub, cid, "one")
    hub.wait_idle(cid)
    old = session_of(hub, cid)["id"]
    monkeypatch.setenv("FAKE_CLAUDE_LOGGED_OUT", "1")
    send(hub, cid, "two")
    hub.wait_idle(cid)
    assert "chat.error" in hub.feed("chat.*")  # said: both tries failed
    assert session_of(hub, cid).get("id") == old  # the old code: forgotten
    monkeypatch.delenv("FAKE_CLAUDE_LOGGED_OUT")
    send(hub, cid, "three")
    hub.wait_idle(cid)
    last = runs(hub)[-1]
    assert last["argv"][last["argv"].index("--resume") + 1] == old and last["text"].endswith("three")


def test_claude_code_hears_the_persons_own_instructions(hub):
    """Ч42 (the «Чаты» audit of 2026-12-14): «Указания чата» are at hand in every chat now - and Claude Code was the
    one model that never got them, nor the general prompt. They go with a session's beginning; the CLI then sends the
    system prompt it began with on every resume, so a change of them goes with the next message, once."""
    cid = hub.http.post("/v1/conversations", json={}).json()["id"]

    def says(general, own):
        for path, body in (("model_settings", {"model_id": "", "settings": {"system_prompt": general}}),
                           (f"conversations/{cid}/context", {"instructions": own})):  # fmt: skip
            answer = hub.http.put(f"/v1/{path}", json=body)
            assert answer.status_code == 200, answer.text

    def turn():
        send(hub, cid, "привет")
        hub.wait_idle(cid)
        last = runs(hub)[-1]
        return last["argv"][last["argv"].index("--append-system-prompt") + 1], last["text"]

    says("Пиши по-русски", "Отвечай кратко")
    prompt, text = turn()
    assert prompt.endswith("Пиши по-русски\n\nОтвечай кратко")  # the old code: not a word of them
    assert text == "привет"
    assert turn()[1] == "привет"  # heard already
    says("Пиши по-русски", "Отвечай подробно")
    prompt, text = turn()
    assert prompt.endswith("Отвечай подробно")  # what the CLI takes after it made its long chat shorter
    assert "Отвечай подробно" in text and text.endswith("привет")
    assert turn()[1] == "привет"
    says("", "")
    prompt, text = turn()
    assert "instructions for this chat" not in prompt and "took them back" in text
    says("", "я" * 20_000)  # more than may go: the CLI starts still
    assert turn()[0].endswith("\n" + "я" * 12_000)


def test_a_cmd_is_never_given_the_persons_words_in_its_arguments(tmp_path):
    """Ч42: cmd.exe runs a .cmd, ends its command at a new line and takes & and % as its own."""
    from hub.claude_code import with_told

    runner = ClaudeCodeRunner(None, None, None, lambda: "", find=lambda: [str(tmp_path / "claude.cmd")])
    assert not runner.takes_told()
    assert ClaudeCodeRunner(None, None, None, lambda: "", find=lambda: list(FAKE)).takes_told()
    said = with_told("привет", "кратко", "")
    assert "кратко" in said and said.endswith("\n\nпривет")


def runs_started(hub):
    return hub.log.exists() and hub.log.read_text(encoding="utf-8").strip()


def test_projects_only_for_local_models_stay_closed(hub, tmp_path):
    cid = hub.http.post("/v1/conversations", json={}).json()["id"]
    send(hub, cid, "hello")  # no project: it works in a folder of the chat's own (2026-10-28)
    hub.wait_idle(cid)
    assert len(runs(hub)) == 1
    hub.http.patch(f"/v1/projects/{hub.pid}", json={"cloud_ok": False})
    hub.http.put(f"/v1/conversations/{cid}/projects", json={"project_ids": [hub.pid]})
    send(hub, cid, "hello")
    hub.wait_idle(cid)
    errors = [e["payload"]["detail"] for e in
              hub.http.get("/v1/feed", params={"types": "chat.error"}).json()["events"]]  # fmt: skip
    assert any("открыт только локальным моделям" in e and "настройках проекта" in e for e in errors)
    assert len(runs(hub)) == 1  # with the local-only project Claude Code was not started
    refused = hub.http.post(f"/v1/projects/{hub.pid}/claude-code/terminal", json={})
    assert refused.status_code == 409 and "local models only" in refused.json()["detail"]


def test_status_and_a_terminal(hub):
    status = hub.http.get("/v1/claude-code").json()
    assert status["installed"] is True and status["command"] == FAKE
    terminal = hub.http.post(f"/v1/projects/{hub.pid}/claude-code/terminal", json={"cols": 100, "rows": 30})
    assert terminal.status_code == 201, terminal.text
    info = terminal.json()
    assert info["title"] == "Claude Code" and "--mcp-config" in info["command"]
    deadline = time.monotonic() + 30
    while "interactive" not in hub.http.get(f"/v1/terminals/{info['id']}/output").json().get("data", ""):
        assert time.monotonic() < deadline, "the terminal printed nothing"
        time.sleep(0.1)
    config = json.loads((data_paths().root / "claude-code" / f"terminal-{hub.pid}.mcp.json").read_text("utf-8"))
    server = config["mcpServers"]["localchat"]
    assert server["type"] == "http" and server["url"].endswith("/mcp") and CONVERSATION_HEADER not in server["headers"]
    hub.app.state.claude_code._find = lambda: None
    assert hub.http.get("/v1/claude-code").json()["installed"] is False


def test_a_chat_with_no_project_its_rights_and_claude_codes_questions(hub):
    """2026-10-28 (the user's word): Claude Code in a chat with no project - an empty folder of the chat's own; its
    AskUserQuestion comes to the chat with the options to pick, the answer goes back as its input's `answers`; the
    chat's rights hold for it: «Только чтение» refuses its edit, «Доверенный» lets it through without a card."""
    from tests.test_changes import wait

    cid = hub.http.post("/v1/conversations", json={}).json()["id"]
    send(hub, cid, "hello")
    chat = hub.wait_idle(cid)
    assert chat["messages"][-1]["content"][0]["text"].startswith("Ответ на:")
    (first,) = runs(hub)
    folder = data_paths().root / "claude-code" / "chats" / cid
    assert first["cwd"] == str(folder) and folder.is_dir() and not any(folder.iterdir())
    assert "no project attached" in first["argv"][first["argv"].index("--append-system-prompt") + 1]
    send(hub, cid, "a question please")
    asked = wait(lambda: hub.http.get(f"/v1/conversations/{cid}/questions").json()["questions"])[0]
    assert asked["question"] == "Какой цвет?"
    assert asked["options"] == [{"label": "Синий", "description": "спокойный"},
                                {"label": "Красный", "description": "яркий"}]  # fmt: skip
    assert hub.http.post(f"/v1/runs/{cid}/questions/{asked['id']}", json={"answer": "Синий"}).status_code == 200
    chat = hub.wait_idle(cid)
    assert chat["messages"][-1]["content"][0]["text"] == "Выбрано: Синий"
    assert hub.http.get(f"/v1/conversations/{cid}/questions").json()["questions"] == []
    assert runs(hub)[1]["argv"][runs(hub)[1]["argv"].index("--resume") + 1]  # the same session in the same folder

    read_only = chat_with_project(hub)
    hub.http.put(f"/v1/conversations/{read_only}/context", json={"mode": "read_only"})
    send(hub, read_only, "edit notes.txt")
    chat = hub.wait_idle(read_only)
    assert chat["messages"][-1]["content"][0]["text"].startswith("Не стал править: This chat is read-only")
    assert (hub.repo / "notes.txt").read_text(encoding="utf-8") == "свежий файл\n"
    trusted = chat_with_project(hub)
    hub.http.put(f"/v1/conversations/{trusted}/context", json={"mode": "trusted"})
    send(hub, trusted, "edit notes.txt")
    chat = hub.wait_idle(trusted)
    assert chat["messages"][-1]["content"][0]["text"] == "Готово."
    assert (hub.repo / "notes.txt").read_text(encoding="utf-8") == "правленый файл\n"
    cards = hub.app.state.db.call(lambda c: c.execute("SELECT COUNT(*) FROM approvals WHERE conversation_id IN"
                                                        " (?, ?)", (read_only, trusted)).fetchone()[0])  # fmt: skip
    assert cards == 0  # no card for either: the chat's rights answered

    # a command (2026-10-28, the user's word): a trusted chat runs it without a card, a read-only one refuses it -
    # PowerShell too, Claude Code's shell on Windows; a destructive one is refused by the rules in a trusted chat,
    # and asked when it calls for one again right after (2026-11-18)
    send(hub, trusted, "run it")
    assert hub.wait_idle(trusted)["messages"][-1]["content"][0]["text"] == "Выполнил: node make_docx.js"
    send(hub, read_only, "run it")
    assert hub.wait_idle(read_only)["messages"][-1]["content"][0]["text"].startswith("Не стал: This chat is read-only")
    send(hub, trusted, "run push")
    refused = hub.wait_idle(trusted)["messages"][-1]["content"][0]["text"]
    assert refused.startswith("Не стал: not done: «Доверенный» does not do this unasked")
    assert hub.http.get("/v1/approvals").json()["approvals"] == []
    send(hub, trusted, "run push")
    asked = wait(lambda: hub.http.get("/v1/approvals").json()["approvals"])[0]
    assert asked["tool"] == "PowerShell" and asked["destructive"] is True
    hub.http.post(f"/v1/approvals/{asked['id']}", json={"allow": False, "comment": "не сейчас"})
    assert hub.wait_idle(trusted)["messages"][-1]["content"][0]["text"] == f"Не стал: {NO}не сейчас"

    # a trusted chat lets it read a page without a card - and the edit after it too (the user's word 2026-11-18:
    # «Доверенный» asks nothing inside the project; until then the page made every edit after it asked, D19)
    (hub.repo / "notes.txt").write_text("свежий файл\n", encoding="utf-8")
    later = chat_with_project(hub)
    hub.http.put(f"/v1/conversations/{later}/context", json={"mode": "trusted"})
    send(hub, later, "fetch the docs, then edit notes.txt")
    assert hub.wait_idle(later)["messages"][-1]["content"][0]["text"] == "Готово."
    assert later in hub.app.state.chat.outside  # it has read the web
    assert hub.http.get("/v1/approvals").json()["approvals"] == []
    assert (hub.repo / "notes.txt").read_text(encoding="utf-8") == "правленый файл\n"

    # a file the window's editor holds with unsaved edits (D47, step 14.2c): Claude Code's edit of it - its path
    # counts from the project - is asked in a trusted chat too
    hub.http.put("/v1/editor/dirty", json={"files": [{"project_id": hub.pid, "path": "notes.txt"}]})
    send(hub, trusted, "edit notes.txt")
    asked = wait(lambda: hub.http.get("/v1/approvals").json()["approvals"])[0]
    assert asked["tool"] == "Edit" and asked["unsaved"] is True and asked["conversation_id"] == trusted
    hub.http.post(f"/v1/approvals/{asked['id']}", json={"allow": False, "comment": "там мои правки"})
    assert hub.wait_idle(trusted)["messages"][-1]["content"][0]["text"] == f"Не стал править: {NO}там мои правки"


def test_many_chats_with_no_project_do_not_keep_claude_code_from_starting(hub):
    """Ч37 (the «Чаты» audit of 2026-12-14): a chat with no project works in a folder beside every other such chat's,
    and each of those is closed to it by two rules of some hundred and thirty characters - in the command line, which
    Windows keeps under 32767: at about a hundred and forty chats `claude` did not start at all, in any of them. The
    rules go in a settings file now. And a deleted chat's empty folder goes with it; one with files in it stays."""
    chats = data_paths().root / "claude-code" / "chats"
    others = [f"{n:032x}" for n in range(200)]
    for name in others:
        (chats / name).mkdir(parents=True)
    cid = hub.http.post("/v1/conversations", json={}).json()["id"]
    send(hub, cid, "hello")
    chat = hub.wait_idle(cid)
    assert chat["messages"][-1]["content"][0]["text"].startswith("Ответ на:"), hub.feed("chat.error")
    (run,) = runs(hub)
    form, denied = rule_form(chats.resolve()), run["settings"]["permissions"]["deny"]
    assert all(f"{tool}({form}/{name}/**)" in denied for name in others for tool in ("Read", "Edit"))
    assert not any(f"/{cid}/" in rule for rule in denied)  # its own is open
    assert not list((data_paths().root / "claude-code").glob(f"{cid}*"))  # the turn's files are gone after it

    kept = hub.http.post("/v1/conversations", json={}).json()["id"]
    send(hub, kept, "hello")
    hub.wait_idle(kept)
    (chats / kept / "site.html").write_text("<h1>Привет</h1>", encoding="utf-8")
    for chat_id in (cid, kept):
        assert hub.http.delete(f"/v1/conversations/{chat_id}").status_code == 204
    assert not (chats / cid).exists() and (chats / kept / "site.html").is_file()


def test_what_claude_code_was_writing_is_kept_at_a_stop_and_at_its_death(hub):
    """Ч38 of the same audit: the CLI gives a block of its answer whole only when the block is finished; the one being
    written at «Стоп» - or when the CLI died - the person had read in the window, and the chat kept nothing of it."""
    begun = [{"type": "reasoning", "text": "Надо сказать."}, {"type": "text", "text": "Первая половина ответа"}]
    cid = chat_with_project(hub)
    events = str(hub.http.base_url).replace("http://", "ws://").rstrip("/") + "/v1/events"
    with connect(events, additional_headers={"Authorization": hub.http.headers["Authorization"]}) as ws:
        send(hub, cid, "halfway")
        while json.loads(ws.recv(timeout=30)).get("payload", {}).get("text") != " ответа":
            pass  # the window has it on the screen
    assert hub.http.post(f"/v1/conversations/{cid}/cancel").status_code in (200, 202)
    chat = hub.wait_idle(cid, timeout=30)
    assert [(m["role"], m["content"]) for m in chat["messages"][1:]] == [("assistant", begun)]

    died = chat_with_project(hub)
    send(hub, died, "halfway and dies")
    chat = hub.wait_idle(died, timeout=30)
    assert [(m["role"], m["content"]) for m in chat["messages"][1:]] == [("assistant", begun)]
    errors = hub.http.get("/v1/feed", params={"types": "chat.error"}).json()["events"]
    assert "the connection was closed" in errors[0]["payload"]["detail"]


# --- a goal's worker (11.7, D44) ---

X_IS_2 = ("if ((Get-Content conf.py -Raw) -match 'x = 2') { exit 0 } else { exit 1 }" if os.name == "nt"
          else "grep -q 'x = 2' conf.py")  # the terminal's shell: PowerShell, a Mac's zsh (M1.7)  # fmt: skip


def goal_settled(hub, cid, *statuses, timeout=90):
    deadline = time.monotonic() + timeout
    while True:
        found = hub.http.get(f"/v1/conversations/{cid}/goal").json()
        busy = cid in hub.http.get("/v1/conversations").json()["busy"]
        if found["goal"] and found["goal"]["status"] in statuses and not found["checking"] and not busy:
            return found
        assert time.monotonic() < deadline, f"the goal did not settle: {found['goal'] and found['goal']['status']}"
        time.sleep(0.1)


def test_the_folder_of_a_chat_with_no_project_is_listed(hub):
    """31.7 (the user's choice, 2026-11-08: «показывать его папку в окне»): what Claude Code made in a chat with no
    project lay in a folder of the hub's data that the window never showed. The hub lists it for the window - newest
    first, caches left out; a chat Claude Code has not worked in, or one with a project, has none."""
    import os

    cid = hub.http.post("/v1/conversations", json={}).json()["id"]
    empty = {"path": "", "files": [], "count": 0, "truncated": False}
    assert hub.http.get(f"/v1/conversations/{cid}/folder").json() == empty
    send(hub, cid, "hello")
    hub.wait_idle(cid)
    folder = data_paths().root / "claude-code" / "chats" / cid
    assert hub.http.get(f"/v1/conversations/{cid}/folder").json() == {**empty, "path": str(folder)}
    (folder / "site").mkdir()
    (folder / "site" / "index.html").write_text("<h1>Привет</h1>\n", encoding="utf-8")
    (folder / "README.md").write_text("# сайт\n", encoding="utf-8")
    os.utime(folder / "README.md", (1_700_000_000, 1_700_000_000))  # the older one
    (folder / "node_modules" / "x").mkdir(parents=True)
    (folder / "node_modules" / "x" / "index.js").write_text("", encoding="utf-8")
    found = hub.http.get(f"/v1/conversations/{cid}/folder").json()
    assert found["path"] == str(folder) and found["count"] == 2 and not found["truncated"]
    newest_first = ["site/index.html", "README.md"]
    assert [(f["path"], f["size"]) for f in found["files"]] == [(p, (folder / p).stat().st_size) for p in newest_first]

    with_project = chat_with_project(hub)
    assert hub.http.get(f"/v1/conversations/{with_project}/folder").json() == empty
    assert hub.http.get("/v1/conversations/nope/folder").status_code == 404


def set_goal(hub, cid, **fields):
    body = {"objective": "edit every x in conf.py", "criteria": [{"command": X_IS_2}],
            "model_id": "claude-code/default", **fields}  # fmt: skip
    response = hub.http.put(f"/v1/conversations/{cid}/goal", json=body)
    assert response.status_code == 201, response.text
    return response.json()["goal"]


def test_claude_code_works_on_a_goal(hub):
    """11.7 (D44): Claude Code as a goal's worker - the hub starts its turn with the note on stdin, within
    --max-turns, and checks the goal when the turn ends, as any worker's; its tokens count, its money does not
    (the subscription pays, D12)."""
    (hub.repo / "conf.py").write_text("x = 1\n", encoding="utf-8", newline="\n")
    cid = chat_with_project(hub)
    assert hub.http.put(f"/v1/conversations/{cid}/context", json={"mode": "trusted"}).status_code == 200
    set_goal(hub, cid)
    done = goal_settled(hub, cid, "achieved")
    assert done["goal"]["turns_used"] == 1 and done["goal"]["tokens_used"] == 60  # 130 in - 100 from the cache + 30
    assert done["goal"]["cost_usd"] == 0 and [c["route"] for c in done["checks"]] == ["achieved"]
    (run,) = runs(hub)
    assert run["text"].startswith('[AFO hub] <goal_loop type="start">')
    assert "GOAL: edit every x in conf.py" in run["text"]
    assert run["argv"][run["argv"].index("--max-turns") + 1] == "30"
    assert (hub.repo / "conf.py").read_text(encoding="utf-8") == "x = 2\n"


def test_a_goals_tokens_stop_claude_codes_turn_in_the_middle(hub):
    """ВО99 (the user's word to ВО13: «Останавливать»): a goal's tokens stop its turn where it is, but Claude Code's
    turn was given its steps alone (--max-turns) - what it used was known at its end, so one long turn went far past
    the tokens the goal had left. Now the hub adds up what each message of its model used as the messages come (once
    a message: the CLI repeats it on each of the message's blocks; the cache read left out, as the goal counts), and
    when the goal's tokens run out the turn is stopped as the goal's minutes stop it; the goal stands at its limit
    with what the cut turn used."""
    (hub.repo / "conf.py").write_text("x = 1\n", encoding="utf-8", newline="\n")
    cid = chat_with_project(hub)
    set_goal(hub, cid, objective="spend the tokens", limits={"max_tokens": 1000})
    parked = goal_settled(hub, cid, "budget")
    assert (hub.repo / "spent.txt").read_text(encoding="utf-8") == "3"  # 400 a message: the third reached 1000
    assert parked["goal"]["tokens_used"] == 1200 and parked["goal"]["turns_used"] == 1
    assert parked["goal"]["detail"] == "предел: токенов 1200 из 1000 — ход остановлен"
    assert [c["route"] for c in parked["checks"]] == ["budget"]  # a turn cut in the middle is not checked
    (done,) = hub.http.get("/v1/feed", params={"types": "chat.done"}).json()["events"]
    assert done["payload"]["cancelled"] is True
    texts = ["".join(b["text"] for b in m["content"]) for m in
             hub.http.get(f"/v1/conversations/{cid}").json()["messages"] if m["role"] == "assistant"]  # fmt: skip
    assert texts[:2] == ["Считаю шаг 1.", "Считаю шаг 2."]  # what it said before the stop is kept
    assert texts[2:] in (["Считаю"], ["Считаю шаг 3."])  # stopped at the third's first block, or right after it


def test_a_goals_constraints_and_its_investigation_hold_for_claude_code(hub):
    """11.7: Claude Code asks for its edits and commands through the hub's permission tool, and in a goal's turn the
    hub refuses there what a constraint forbids - in «Доверенном» too, before anything is asked; an investigation
    turn refuses every edit and command (D44: «the investigator is a denial of the permission request»)."""
    (hub.repo / "conf.py").write_text("x = 1\n", encoding="utf-8", newline="\n")
    cid = chat_with_project(hub)
    hub.http.put(f"/v1/conversations/{cid}/context", json={"mode": "trusted"})
    set_goal(hub, cid, constraints=["не трогать: conf.py"], limits={"max_turns": 1})
    parked = goal_settled(hub, cid, "budget")
    assert [c["route"] for c in parked["checks"]] == ["budget"]
    chat = hub.http.get(f"/v1/conversations/{cid}").json()
    refused = [b for m in chat["messages"] if m["role"] == "tool" for b in m["content"]]
    assert refused[0]["error"] is True and "«не трогать: conf.py» forbids writing conf.py" in refused[0]["output"]
    assert (hub.repo / "conf.py").read_text(encoding="utf-8") == "x = 1\n"
    assert hub.http.get("/v1/approvals").json()["approvals"] == []

    hub.app.state.chat.guards[cid] = guard.TurnGuard([], investigating=True)  # as a goal's investigation sets it
    send(hub, cid, "edit every x")
    chat = hub.wait_idle(cid)
    assert chat["messages"][-1]["content"][0]["text"].startswith("Не стал править: not done: this is an investigation")
    assert (hub.repo / "conf.py").read_text(encoding="utf-8") == "x = 1\n"
