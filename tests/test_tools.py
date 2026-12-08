"""Stage 3: the reading tools a chat's model gets, the tool loop through the hub, and tool turns on the wire."""

import asyncio
import itertools
import json
import os
import sys
import time
import unicodedata

import httpx
import pytest
from starlette.testclient import TestClient

from common import hardlinks
from common.paths import data_paths
from hub import changes, projects
from hub import chat as chat_module
from hub.chat import NEW_CHAT_TOOLS, NOT_RUN, _to_prompt
from hub.gateway.anthropic_provider import replay_blocks, to_wire
from hub.gateway.base import INVALID_JSON, Model, StreamEvent
from hub.gateway.openai_compat import OpenAICompatProvider
from hub.gateway.openai_compat import to_wire as openai_wire
from hub.gateway.openai_responses import cache_key
from hub.gateway.openai_responses import to_input as openai_input
from hub.projects import Project
from hub.server import create_app
from hub.settings import HubSettings
from hub.store import MessageRow
from hub.tools import TOOLS, ToolContext, plain_terminal_text, run_tool
from tests.conftest import run_git

BASE = "http://127.0.0.1:8765"
WS_HOST = {"Host": "127.0.0.1:8765"}
SECRET = "sk-ant-api03-" + "q" * 40


def project(root, name="proj", pid="p1", cloud_ok=False):
    return Project(id=pid, name=name, path=str(root), description="", cloud_ok=cloud_ok, created_at="", updated_at="")


@pytest.fixture
def ctx(repo):
    (repo / ".env").write_text(f"ANTHROPIC_API_KEY={SECRET}\nprint = 1\n", encoding="utf-8")
    (repo / "config.py").write_text(f"KEY = '{SECRET}'\nTIMEOUT = 5\n", encoding="utf-8")
    (repo / "long.txt").write_text("".join(f"line {n}\n" for n in range(1, 701)), encoding="utf-8")
    return ToolContext([project(repo.resolve())])


def tool(name, args, ctx):
    return asyncio.run(run_tool(name, args, ctx))


# --- the tools ---


def test_list_and_read(ctx):
    listing, error = tool("list_files", {"project": "PROJ", "depth": 2}, ctx)  # names ignore case
    assert not error and "src/\n  app.py" in listing and ".env" in listing and "(secret: not readable)" in listing
    text, error = tool("read_file", {"project": "proj", "path": "README.md"}, ctx)
    assert not error and text == "README.md (lines 1-1 of 1)\n1| # Проект"
    first, _ = tool("read_file", {"project": "proj", "path": "long.txt"}, ctx)
    assert "lines 1-300 of 700" in first and "read on with start_line=301" in first
    page, _ = tool("read_file", {"project": "proj", "path": "long.txt", "start_line": 650, "line_count": 1000}, ctx)
    assert "lines 650-700 of 700" in page and "read on" not in page  # line_count is capped, the end is the end
    secret, error = tool("read_file", {"project": "proj", "path": ".env"}, ctx)
    assert error and "holds secrets" in secret
    masked, error = tool("read_file", {"project": "proj", "path": "config.py"}, ctx)
    assert not error and SECRET not in masked and "[REDACTED]" in masked and "TIMEOUT = 5" in masked
    escape, error = tool("read_file", {"project": "proj", "path": "../../etc/hosts"}, ctx)
    assert error and "leaves the project" in escape


def test_the_hubs_own_data_and_the_names_windows_opens_as_secret(ctx, repo, monkeypatch):
    """The audit (D46): a checkout of LocalChat holds the hub's data - its tokens, database, logs - and no path through
    a project reaches it (a sandbox's copy there is a project of its own); a secret file is known by the names Windows
    opens as it (.env., .env::$DATA)."""
    data = repo / "data"
    (data / "tokens").mkdir(parents=True)
    (data / "tokens" / "app.token").write_text("token-of-the-window\n", encoding="utf-8")
    monkeypatch.setattr(projects, "HUB_DATA", data.resolve())
    said, error = tool("read_file", {"project": "proj", "path": "data/tokens/app.token"}, ctx)
    assert error and "hub's own data" in said
    listing, _ = tool("list_files", {"project": "proj", "depth": 3}, ctx)
    assert "data/" not in listing and "app.token" not in listing
    found, _ = tool("search_code", {"project": "proj", "query": "token-of-the-window"}, ctx)
    assert "app.token" not in found
    with pytest.raises(changes.WriteError, match="hub's own data"):
        changes.plan("write_file", ctx.projects[0], {"path": "data/tokens/app.token", "content": "x"})
    copy = data / "worktrees" / "chat" / "p1"
    copy.mkdir(parents=True)
    (copy / "a.txt").write_text("копия\n", encoding="utf-8")
    text, error = tool("read_file", {"project": "copy", "path": "a.txt"}, ToolContext([project(copy, "copy", "p2")]))
    assert not error and "копия" in text

    for name in (".env.", ".env ", ".env::$DATA"):
        said, error = tool("read_file", {"project": "proj", "path": name}, ctx)
        assert error and "holds secrets" in said, name


def test_the_hubs_data_in_another_case_or_spelling_is_the_hubs_data(ctx, repo, monkeypatch):
    """The macOS plan, M1.4б: a Mac's disk (APFS as it comes) takes `DATA` for `data` and a name in NFD for the one in
    NFC, as Windows' takes the case - and a project's path compared as written let `DATA/tokens/app.token` read the
    hub's token on a Mac. However spelled, the hub's data is not read or written through a project."""
    data = repo / "мой-хаб"
    (data / "tokens").mkdir(parents=True)
    (data / "tokens" / "app.token").write_text("token-of-the-window\n", encoding="utf-8")
    if not (repo / "МОЙ-ХАБ").exists():
        pytest.skip("a disk that tells a name's case apart (Linux)")
    monkeypatch.setattr(projects, "HUB_DATA", data.resolve())
    spellings = ["МОЙ-ХАБ/tokens/app.token", "Мой-Хаб/TOKENS/App.Token", "src/../МОЙ-хаб/hub.db"]
    if sys.platform == "darwin":
        spellings.append(unicodedata.normalize("NFD", "мой-хаб/tokens/app.token"))
    for path in spellings:
        said, error = tool("read_file", {"project": "proj", "path": path}, ctx)
        assert error and "hub's own data" in said, path
        with pytest.raises(changes.WriteError, match="hub's own data"):
            changes.plan("write_file", ctx.projects[0], {"path": path, "content": "x"})
    assert projects.private_part(repo.parent / repo.name.upper()) == "мой-хаб/"  # the project spelled otherwise


def test_a_link_to_a_secret_file_is_one(ctx, repo, monkeypatch):
    """A link named notes.txt that leads to .env is .env (D46). Where Windows lets no test make a symbolic link
    (Developer Mode off), the path resolves as the link would."""
    try:
        os.symlink(repo / ".env", repo / "notes.txt")
    except OSError:
        resolve = projects.resolve_inside
        monkeypatch.setattr(projects, "resolve_inside",
                            lambda root, rel: resolve(root, ".env" if rel == "notes.txt" else rel))  # fmt: skip
    said, error = tool("read_file", {"project": "proj", "path": "notes.txt"}, ctx)
    assert error and "holds secrets" in said


@pytest.mark.skipif(os.name != "nt", reason="a junction")
def test_a_folder_link_to_a_secret_folder_inside_the_project_is_one(ctx, repo):
    """The internal errors' audit, ВО75: a file was a secret by the name asked for and by its own name - not by the
    folder it really is in: a folder link inside the project to its `.kube` (`k`), `.docker` (`d`), `.ssh` (`s`) let
    `k/config` (a cluster's client key, base64 the content filter does not mask), `d/config.json`, `s/known_hosts` be
    read. Now the path is also judged as it is inside the project's resolved root. Real junctions."""
    import _winapi

    for folder, name, text in ((".kube", "config", "client-key-data: QUJDREVGR0hJSktMTU5PUA==\n"),
                               (".docker", "config.json", '{"auths": {"x": {"auth": "dXNlcjpwYXNz"}}}\n'),
                               (".ssh", "known_hosts", "example.org ssh-ed25519 AAAAC3NzaC1lZDI1\n")):  # fmt: skip
        (repo / folder).mkdir()
        (repo / folder / name).write_text(text, encoding="utf-8")
        _winapi.CreateJunction(str(repo / folder), str(repo / folder[1]))  # k -> .kube, d -> .docker, s -> .ssh
    root = repo.resolve()
    for path in ("k/config", "d/config.json", "s/known_hosts"):
        assert projects.secret_file(root, path), path  # on the old code: False
        said, error = tool("read_file", {"project": "proj", "path": path}, ctx)
        assert error and "holds secrets" in said, (path, said)
    assert not projects.secret_file(root, "README.md")


def test_a_hard_link_is_every_file_it_is(ctx, repo, tmp_path, monkeypatch):
    """A hard link has no target to resolve (D46, step 13.12): memo.txt made a hard link of a .env elsewhere is that
    .env, and copy.txt made one of the hub's token file is the token - by any of their names: for reading, searching,
    the symbol index, writing. A file with one name costs one stat."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / ".env").write_text("def leaked_name():\n    return 'hunter2-of-the-mail'\n", encoding="utf-8")
    data = tmp_path / "hubdata"
    (data / "tokens").mkdir(parents=True)
    (data / "tokens" / "app.token").write_text("token-of-the-window-xyz\n", encoding="utf-8")
    monkeypatch.setattr(projects, "HUB_DATA", data.resolve())
    os.link(elsewhere / ".env", repo / "memo.txt")
    os.link(elsewhere / ".env", repo / "helpers.py")
    os.link(data / "tokens" / "app.token", repo / "copy.txt")
    names = hardlinks.other_names(repo / "memo.txt")
    if os.name == "nt":
        assert sorted(os.path.normcase(n) for n in names) == sorted(
            os.path.normcase(os.path.realpath(p)) for p in (elsewhere / ".env", repo / "helpers.py")
        )
    else:  # a Mac lists no file's names (no call of the system does): one with several is taken as a secret
        assert names is None
    assert hardlinks.other_names(repo / "README.md") == [] and hardlinks.other_names(repo / "src") == []

    for path in ("memo.txt", "helpers.py", "copy.txt"):
        said, error = tool("read_file", {"project": "proj", "path": path}, ctx)
        assert error and "holds secrets" in said, path
        with pytest.raises(changes.WriteError, match="holds secrets"):
            changes.plan("write_file", ctx.projects[0], {"path": path, "content": "x"})
    for query in ("hunter2-of-the-mail", "token-of-the-window"):
        found, _ = tool("search_code", {"project": "proj", "query": query}, ctx)
        assert found.startswith("no matches") and not {"memo.txt", "helpers.py", "copy.txt"} & set(found.split())
    found, _ = tool("find_symbol", {"project": "proj", "name": "leaked_name"}, ctx)
    assert "helpers.py" not in found
    outline, error = tool("file_outline", {"project": "proj", "path": "helpers.py"}, ctx)
    assert error and "holds secrets" in outline
    plain, error = tool("read_file", {"project": "proj", "path": "README.md"}, ctx)
    assert not error and "# Проект" in plain  # a file with one name reads as before


def test_search_and_find_symbol_go_through_all_the_projects_without_one_named(repo, tmp_path):
    """A chat with several projects searched them one call per project, and a model that did not know where a name
    lived guessed (D46, step 13.9). Without `project`, search_code and find_symbol look through every project the
    chat's model may read; with it, as before."""
    other = tmp_path / "web"
    (other / "src").mkdir(parents=True)
    (other / "src" / "client.py").write_text("def fetch_hi():\n    print('hi from web')\n", encoding="utf-8")
    (repo / "src" / "hub.py").write_text("def fetch_hi():\n    return 1\n", encoding="utf-8")
    both = ToolContext([project(repo.resolve()), project(other.resolve(), "web", "p2")])

    found, error = tool("search_code", {"query": "hi"}, both)
    assert not error and "matches in 2 projects (proj, web):" in found.splitlines()[0]
    assert "[proj] src/app.py:1: print('hi')" in found and "[web] src/client.py:2: print('hi from web')" in found
    only, _ = tool("search_code", {"project": "web", "query": "hi"}, both)
    assert "proj" not in only and "src/client.py:2:" in only

    defined, error = tool("find_symbol", {"name": "fetch_hi"}, both)
    assert not error and "[proj] src/hub.py:1-2 function fetch_hi" in defined and "[web] src/client.py:1-2" in defined
    nowhere, error = tool("find_symbol", {"name": "no_such_thing"}, both)
    assert not error and "no definitions named like 'no_such_thing' in proj, web" in nowhere
    assert tool("search_code", {"query": "hi"}, ToolContext([]))[1] is True  # no project: nothing to search

    names = {t["name"]: t for t in TOOLS}
    for name in ("search_code", "find_symbol"):
        assert "project" not in names[name]["parameters"]["required"]


def test_the_chats_only_project_needs_no_name(ctx, repo, tmp_path):
    """31.1 (live, 2026-11-08): `coder` left `project` out of an edit_file in a chat with one project and lost a step
    to «`project` must be a project's name». With one project the hub takes it, as a goal's criterion does; with
    several the name is still needed, and an unknown name is still refused."""
    text, error = tool("read_file", {"path": "README.md"}, ctx)
    assert not error and "# Проект" in text
    text, error = tool("list_files", {"project": "  "}, ctx)
    assert not error and "README.md" in text

    other = tmp_path / "web"
    other.mkdir()
    both = ToolContext([project(repo.resolve()), project(other.resolve(), "web", "p2")])
    said, error = tool("read_file", {"path": "README.md"}, both)
    assert error and "`project` must be a project's name: proj, web" in said
    said, error = tool("read_file", {"project": "nope", "path": "README.md"}, ctx)
    assert error and "no project 'nope'" in said


def test_an_idea_is_searched_by_several_words_of_the_code_at_once(ctx, repo):
    """18.1 (D52): «where are rights checked?» is no word in the code - the description tells a model to look once
    for several words the code would use, in English, as a regular expression; a small window's short description
    says it too, and a search that finds nothing says what to try."""
    from hub import compact

    full = {t["name"]: t for t in TOOLS}["search_code"]["description"]
    small = {t["name"]: t for t in compact.for_model(TOOLS, 8192)}["search_code"]["description"]
    for said in (full, small):
        assert "English" in said and "permission|authoriz|forbidden" in said and "regex" in said, said
    (repo / "auth.py").write_text("def require_permission(user):\n    return user.admin\n", encoding="utf-8")
    (repo / "guard.py").write_text("class AccessGuard:\n    forbidden = 403\n", encoding="utf-8")
    found, error = tool("search_code", {"project": "proj", "query": "permission|authoriz|forbidden", "regex": True},
                        ctx)  # fmt: skip
    assert not error and "auth.py:1:" in found and "guard.py:2:" in found
    nothing, error = tool("search_code", {"project": "proj", "query": "проверка прав"}, ctx)
    assert not error and nothing.startswith("no matches for 'проверка прав' in proj")
    assert "the words the code would use" in nothing and "a|b|c" in nothing


def test_search_git_and_bad_input(ctx):
    found, error = tool("search_code", {"project": "proj", "query": "print"}, ctx)
    assert not error and "src/app.py:1: print('hi')" in found
    assert ".env" not in found  # .env has "print" too: never shown - the tool leaves a secret file's matches out
    status, _ = tool("git_status", {"project": "proj"}, ctx)
    assert "branch main" in status and "M src/app.py" in status and "first (Test," in status
    diff, _ = tool("git_diff", {"project": "proj", "path": "src/app.py"}, ctx)
    assert "+print('new line')" in diff
    assert tool("git_diff", {"project": "proj", "path": ".env"}, ctx)[1] is True

    for name, args, says in [
        ("read_file", {"project": "other", "path": "x"}, "among those you may read: proj"),
        ("read_file", {"project": "proj", "path": 5}, "`path` must be a string"),
        ("read_file", {"project": "proj"}, "`path` must be a string"),
        ("read_file", {"project": "proj", "path": "README.md", "start_line": "2"}, "whole number"),
        ("search_code", {"project": "proj", "query": "x", "regex": "yes"}, "true or false"),
        ("search_code", {"project": "proj", "query": "(", "regex": True}, "the search failed"),
        ("rm_rf", {}, "no tool"),
        ("list_files", ["proj"], "JSON object"),
        ("list_files", {"project": "proj", "__invalid_json__": "{"}, ""),  # unknown keys are ignored
    ]:
        output, error = tool(name, args, ctx)
        if says:
            assert error and says in output, (name, args, output)


def test_terminals_and_processes(ctx):
    class Terminals:
        async def list(self, project_id, limit):
            return [{"id": "t1", "title": "npm run dev", "status": "running", "exit_code": None,
                     "created_at": "2026-10-27T01:00:00.000Z"}]  # fmt: skip

        async def output(self, terminal_id, max_chars):
            return {"data": "\x1b[32mready\x1b[0m on :3000\r\nprogress 10%\rprogress 100%\r\n" + f"token {SECRET}\n"}

    node = {"name": "node.exe", "pid": 7, "ports": [3000], "cpu": 1.5, "memory_mb": 80, "depth": 0}

    class Processes:
        def __init__(self):
            self.latest = {"p1": [{**node, "args": f"server.js --key={SECRET}"}]}

    ctx.terminals, ctx.processes = Terminals(), Processes()
    listing, _ = tool("terminal_output", {"project": "proj"}, ctx)
    assert "t1  npm run dev  [running]" in listing
    tail, _ = tool("terminal_output", {"project": "proj", "terminal": "npm run dev"}, ctx)
    assert "ready on :3000\nprogress 100%" in tail and SECRET not in tail  # colours out, \r rewrites, secret masked
    procs, _ = tool("list_processes", {"project": "proj"}, ctx)
    assert "node.exe (pid 7) ports 3000" in procs and SECRET not in procs
    assert plain_terminal_text("a\rb\r\nc") == "b\nc"


# --- the history as prompt ---


def test_tool_turns_in_the_prompt_and_an_unanswered_call():
    call = {"type": "tool_call", "id": "c1", "name": "read_file", "input": {"project": "p", "path": "a"}}
    history = [
        MessageRow(1, 1, "user", None, [{"type": "text", "text": "почитай"}], ""),
        MessageRow(2, 2, "assistant", "fake/x", [{"type": "text", "text": "Смотрю"}, call], ""),
        MessageRow(3, 3, "tool", None, [{"type": "tool_result", "id": "c1", "name": "read_file", "output": "ok"}], ""),
        MessageRow(4, 4, "assistant", "fake/x", [{**call, "id": "c2", "name": "git_status"}], ""),
    ]
    prompt = _to_prompt(history)
    assert [m["role"] for m in prompt] == ["user", "assistant", "tool", "assistant", "tool"]
    assert prompt[1]["tool_calls"] == [{"id": "c1", "name": "read_file", "input": {"project": "p", "path": "a"}}]
    assert prompt[2] == {"role": "tool", "tool_call_id": "c1", "name": "read_file", "content": "ok", "is_error": False}
    assert prompt[4]["tool_call_id"] == "c2" and prompt[4]["content"] == NOT_RUN  # the run crashed before it


def test_tool_turns_on_the_wire():
    call = {"id": "c1", "name": "read_file", "input": {"path": "a"}}
    messages = [
        {"role": "system", "content": "проекты"},
        {"role": "user", "content": "почитай"},
        {"role": "assistant", "content": "", "tool_calls": [call]},
        {"role": "tool", "tool_call_id": "c1", "name": "read_file", "content": "текст", "is_error": False},
    ]
    system, turns = to_wire(messages, "anthropic")
    assert system == "проекты"
    assert turns[1] == {"role": "assistant", "content": [{"type": "tool_use", "id": "c1", "name": "read_file",
                                                          "input": {"path": "a"}}]}  # fmt: skip
    assert turns[2]["role"] == "user" and turns[2]["content"][0]["type"] == "tool_result"
    use = {"type": "tool_use", "id": "toolu_1", "name": "git_status", "input": {"project": "p"}}
    raw = {"content": [{"type": "thinking", "thinking": "t", "signature": "s"}, use]}
    assert [b["type"] for b in replay_blocks(raw["content"])] == ["thinking", "tool_use"]
    wire = openai_wire(messages[2])
    assert wire["content"] is None and json.loads(wire["tool_calls"][0]["function"]["arguments"]) == {"path": "a"}
    assert openai_wire(messages[3]) == {"role": "tool", "tool_call_id": "c1", "content": "текст"}


def test_openai_tool_calls_come_in_pieces():
    def piece(index, name, args, call_id=None):
        part = {"index": index, "function": {"name": name, "arguments": args}}
        return {"choices": [{"delta": {"tool_calls": [part | ({"id": call_id} if call_id else {})]}}]}

    chunks = [
        {"choices": [{"delta": {"content": "Смотрю"}}]},
        piece(0, "read_", '{"pro', "call_a"),
        piece(0, "file", 'ject": "p"}'),
        piece(1, "git_status", "{bad"),
        {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
    ]
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks).encode() + b"data: [DONE]\n\n"
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, content=body)

    provider = OpenAICompatProvider("llama-swap", "http://x", transport=httpx.MockTransport(handler))
    tools = [{"name": t["name"], "description": t["description"], "parameters": t["parameters"]} for t in TOOLS]

    async def collect():
        return [e async for e in provider.stream_chat("coder", [{"role": "user", "content": "x"}], "low",
                                                        asyncio.Event(), tools=tools)]  # fmt: skip

    events = asyncio.run(collect())
    end = events[-1]
    assert [t["function"]["name"] for t in seen["tools"]] == [t["name"] for t in TOOLS]
    assert end.tool_calls == [
        {"id": "call_a", "name": "read_file", "input": {"project": "p"}},
        {"id": "call_1", "name": "git_status", "input": {"__invalid_json__": "{bad"}},
    ]
    assert end.stop_reason == "tool_calls"


# --- the tool loop through the hub ---


class ToolProvider:
    """Asks for tools as scripted (one list of calls per step), then answers with text."""

    name = "fake"

    def __init__(self, steps, locality="local"):
        self.steps = list(steps)
        self.calls = []  # (messages, tools) per request
        self.models = [Model("fake/echo", "fake", "echo", "Echo", locality, {}, {})]

    async def list_models(self):
        return self.models

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
        self.calls.append((messages, tools))
        if tools and self.steps:
            calls = self.steps.pop(0)
            yield StreamEvent("content", "Смотрю. ")
            yield StreamEvent("end", usage={"input_tokens": 10, "output_tokens": 2}, stop_reason="tool_use",
                              tool_calls=calls)  # fmt: skip
            return
        yield StreamEvent("content", "Готово")
        yield StreamEvent("end", usage={"input_tokens": 20, "output_tokens": 3}, stop_reason="end_turn")


@pytest.fixture
def hub():
    app = create_app(
        HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0, process_interval_s=0)
    )
    with TestClient(app, base_url=BASE) as client:
        client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        yield client


def run_chat(hub, provider, attach=None, text="что в README?"):
    hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    if attach:
        assert hub.put(f"/v1/conversations/{conv}/projects", json={"project_ids": attach}).json()["projects"] == attach
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(f"/v1/conversations/{conv}/messages", json={"content": text, "model_id": "fake/echo"})
        events = []
        while not events or events[-1]["type"] not in ("chat.done", "chat.error"):
            events.append(ws.receive_json())
    return conv, events


def test_the_tool_loop(hub, repo):
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    read = {"id": "c1", "name": "read_file", "input": {"project": "proj", "path": "README.md"}}
    status = {"id": "c2", "name": "git_status", "input": {"project": "proj"}}
    provider = ToolProvider([[read, status]])
    conv, events = run_chat(hub, provider, attach=[pid])

    done = events[-1]["payload"]
    assert events[-1]["type"] == "chat.done" and done["steps"] == 2
    assert done["usage"]["input_tokens"] == 30 and done["usage"]["output_tokens"] == 5  # both steps
    assert [e["payload"]["name"] for e in events if e["type"] == "chat.tool"] == ["read_file", "git_status"]
    first, second = provider.calls
    assert [t["name"] for t in first[1]] == [t["name"] for t in NEW_CHAT_TOOLS]  # reading, then writing (stage 5)
    user, ctx_message = first[0][:2]  # the context comes right after the user's message, stored (D14)
    assert user["role"] == "user" and ctx_message["role"] == "system"
    assert "- proj [local-only]:" in ctx_message["content"] and '<project name="proj">' in ctx_message["content"]
    assert '<live_state project="proj">' in ctx_message["content"] and "M src/app.py" in ctx_message["content"]
    assert second[0][:2] == first[0][:2]  # the second step sees the very same start
    results = [m for m in second[0] if m["role"] == "tool"]
    assert "1| # Проект" in results[0]["content"] and "branch main" in results[1]["content"]

    saved = hub.get(f"/v1/conversations/{conv}").json()
    assert saved["projects"] == [pid]
    assert [m["role"] for m in saved["messages"]] == ["user", "system", "assistant", "tool", "assistant"]
    assert [b["type"] for b in saved["messages"][2]["content"]] == ["text", "tool_call", "tool_call"]
    assert saved["messages"][3]["content"][0]["output"].startswith("README.md")
    assert saved["messages"][2]["usage"]["output_tokens"] == 2  # each step keeps its own usage

    # the next message: the map and the project did not change, so only the live state comes again
    provider.steps = []
    hub.post(f"/v1/conversations/{conv}/messages", json={"content": "а теперь?", "model_id": "fake/echo"})
    for _ in range(200):
        if len(hub.get(f"/v1/conversations/{conv}").json()["messages"]) == 8:
            break
        hub.portal.call(asyncio.sleep, 0.02)
    second_context = hub.get(f"/v1/conversations/{conv}").json()["messages"][6]
    keys = [b["key"] for b in second_context["content"]]
    assert second_context["role"] == "system" and keys == ["header", f"live:{pid}", "tools"]


def test_a_chats_requests_only_grow(hub, repo):
    """A provider's prompt cache reads the start a request shares with the one before, byte for byte: whatever changes
    between them - the time, processes, a file the user saved - has to come after it, never inside the system prompt
    (D46, step 13.15; the outside review asked). The hub's context is a message of its own after the user's (D22) and
    the system prompt only the user's own text: request after request - the steps of one answer, the answers of one
    chat, the project changing in between - each starts with the one before, as Claude's wire has it (with and
    without mid-conversation system messages) and as OpenAI's does, and the tools stay the same."""
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    provider = ToolProvider([[{"id": "c1", "name": "read_file", "input": {"project": "proj", "path": "README.md"}}]])
    hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    hub.put(f"/v1/conversations/{conv}/projects", json={"project_ids": [pid]})
    hub.put(f"/v1/conversations/{conv}/context", json={"instructions": "Отвечай кратко."})
    asked = []
    for n, text in enumerate(("что в README?", "а теперь?", "и ещё раз")):
        if n:  # the project changes between the answers: the live state with it
            (repo / f"заметка{n}.md").write_text(f"новое {n}\n", encoding="utf-8")
        hub.post(f"/v1/conversations/{conv}/messages", json={"content": text, "model_id": "fake/echo"})
        for _ in range(500):
            if not hub.get(f"/v1/conversations/{conv}").json()["busy"] and len(provider.calls) > len(asked):
                break
            hub.portal.call(asyncio.sleep, 0.02)
        asked.append(len(provider.calls))
    assert asked == [2, 3, 4]  # the tool step and the answer, then one request per message

    for (before, tools), (after, more_tools) in itertools.pairwise(provider.calls):
        assert more_tools == tools and after[: len(before)] == before
        for mid_system in (True, False):
            system, turns = to_wire(before, "anthropic", mid_system=mid_system)
            later_system, later_turns = to_wire(after, "anthropic", mid_system=mid_system)
            assert later_system == system == "Отвечай кратко." and later_turns[: len(turns)] == turns
        instructions, items = openai_input(before, "openai")
        later_instructions, later_items = openai_input(after, "openai")
        assert later_instructions == instructions and later_items[: len(items)] == items
        assert cache_key(later_instructions, later_items) == cache_key(instructions, items)
    for (before, _tools), (after, _more) in itertools.pairwise(provider.calls[1:]):  # the next message's context
        added = [m for m in after[len(before) :] if m["role"] == "system"]
        assert added and "<live_state" in added[0]["content"]  # comes after the start, in a message of its own


def test_a_chat_without_projects_has_tools_and_cloud_models_see_only_cloud_projects(hub, repo):
    provider = ToolProvider([])
    run_chat(hub, provider)
    messages, tools = provider.calls[0]
    assert [m["role"] for m in messages] == ["user"]  # an ordinary chat: no context
    assert {"web_search", "web_fetch"} <= {t["name"] for t in tools}  # but the web tools, local model or not (D19)

    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]  # local only by default
    cloud = ToolProvider([], locality="cloud")
    hub.app.state.gateway._providers.pop("fake", None)
    _conv, _events = run_chat(hub, cloud, attach=[pid])
    messages, _tools = cloud.calls[0]
    shown = messages[1]["content"]
    assert "proj [local-only: you may not see more of it]" in shown
    assert "[proj: local-only, details hidden from cloud models]" in shown and "Проект" not in shown
    assert "src/app.py" not in shown  # neither its files nor its live state


def chat_with_questions(hub, provider, answers, *, mode="trusted", text="создай index.html"):
    """A chat with no project: each question the hub asks is answered with the next of `answers`."""
    hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    hub.put(f"/v1/conversations/{conv}/context", json={"mode": mode})
    answers, events = list(answers), []
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(f"/v1/conversations/{conv}/messages", json={"content": text, "model_id": "fake/echo"})
        while not events or events[-1]["type"] not in ("chat.done", "chat.error"):
            events.append(ws.receive_json())
            if events[-1]["type"] == "run.question":
                asked = events[-1]["payload"]
                hub.post(f"/v1/runs/{conv}/questions/{asked['id']}", json={"answer": answers.pop(0)})
    return conv, events


def test_a_chat_without_a_project_asks_which_one(hub, repo, tmp_path):
    """31.2 (live, 2026-11-08; the user's choice «Спросить проект»): in a chat with no project `coder` guessed project
    names, got «no project ... none» three times and lost its way. Now a project tool there makes the hub ask in the
    chat which of the user's projects; the one picked is attached as with the chip (`chat.projects`), the call runs
    in it, and the model gets the project's context before its next step."""
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    other = tmp_path / "site"
    other.mkdir()
    hub.post("/v1/projects", json={"path": str(other)})
    write = {"id": "c1", "name": "write_file", "input": {"project": "my-website", "path": "index.html",
                                                          "content": "<h1>Привет</h1>\n"}}  # fmt: skip
    provider = ToolProvider([[write]])
    conv, events = chat_with_questions(hub, provider, ["proj"])

    asked = [e["payload"] for e in events if e["type"] == "run.question"]
    assert len(asked) == 1 and "В каком проекте" in asked[0]["question"]
    assert [o["label"] for o in asked[0]["options"]] == ["proj", "site", "Без проекта"]
    assert (repo / "index.html").read_text(encoding="utf-8") == "<h1>Привет</h1>\n"
    assert [e["payload"]["projects"] for e in events if e["type"] == "chat.projects"] == [[pid]]
    saved = hub.get(f"/v1/conversations/{conv}").json()
    assert saved["projects"] == [pid]
    assert [m["role"] for m in saved["messages"]] == ["user", "assistant", "tool", "system", "assistant"]
    assert "index.html created" in saved["messages"][2]["content"][0]["output"]
    last = provider.calls[-1][0]
    assert '<project name="proj">' in last[-1]["content"]  # its context, after the tool's result

    # «Без проекта»: nothing is written, and the next call of the same answer is not asked again
    (repo / "index.html").unlink()
    again = ToolProvider([[write], [{"id": "c2", "name": "list_files", "input": {"project": "proj"}}]])
    hub.app.state.gateway._providers.pop("fake", None)
    conv, events = chat_with_questions(hub, again, ["Без проекта"])
    assert len([e for e in events if e["type"] == "run.question"]) == 1 and not (repo / "index.html").exists()
    results = [m for m in hub.get(f"/v1/conversations/{conv}").json()["messages"] if m["role"] == "tool"]
    assert [r["content"][0]["error"] for r in results] == [True, True]
    assert "the user chose no project" in results[0]["content"][0]["output"]
    assert hub.get(f"/v1/conversations/{conv}").json()["projects"] == []


def test_a_cloud_model_is_offered_only_projects_that_allow_the_cloud(hub, repo, tmp_path):
    """D10: a cloud model's question offers only the projects it may see; with none, it is told so and nobody is
    asked. With no projects at all, the same."""
    hub.post("/v1/projects", json={"path": str(repo)})  # local only by default
    write = {"id": "c1", "name": "write_file", "input": {"path": "a.txt", "content": "x"}}
    cloud = ToolProvider([[write]], locality="cloud")
    conv, events = chat_with_questions(hub, cloud, [])
    assert not [e for e in events if e["type"] == "run.question"]
    said = next(m for m in hub.get(f"/v1/conversations/{conv}").json()["messages"] if m["role"] == "tool")
    assert "no project of the user allows cloud models" in said["content"][0]["output"]

    shared = tmp_path / "shared"
    shared.mkdir()
    sid = hub.post("/v1/projects", json={"path": str(shared)}).json()["id"]
    hub.patch(f"/v1/projects/{sid}", json={"cloud_ok": True})
    cloud = ToolProvider([[write]], locality="cloud")
    hub.app.state.gateway._providers.pop("fake", None)
    conv, events = chat_with_questions(hub, cloud, ["shared"])
    asked = [e["payload"] for e in events if e["type"] == "run.question"]
    assert [o["label"] for o in asked[0]["options"]] == ["shared", "Без проекта"]
    assert (shared / "a.txt").read_text(encoding="utf-8") == "x"


def test_with_no_projects_at_all_nobody_is_asked(hub):
    provider = ToolProvider([[{"id": "c1", "name": "list_files", "input": {}}]])
    conv, events = chat_with_questions(hub, provider, [])
    assert not [e for e in events if e["type"] == "run.question"]
    said = next(m for m in hub.get(f"/v1/conversations/{conv}").json()["messages"] if m["role"] == "tool")
    assert "no projects in AFO yet" in said["content"][0]["output"]


def test_a_call_whose_arguments_are_not_json_is_told_so(hub, repo):
    """«Стабилизация» (61.9, live): a call whose arguments did not parse ({INVALID_JSON: the text}) is not run on a
    guess - delegate_tasks answered «`tasks`: a list of 1 to 8 tasks», list_files ran with none of them - but told
    that they are not JSON: the parser's word and the text as sent."""
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    cut = '{"tasks": [{"task_id": "a", "agent_profile": "Верстальщик", "prompt": "Сделай'
    provider = ToolProvider([[{"id": "c1", "name": "delegate_tasks", "input": {INVALID_JSON: cut}},
                              {"id": "c2", "name": "list_files", "input": {INVALID_JSON: '{"project": "proj",}'}}]
                             ])  # fmt: skip
    conv, events = run_chat(hub, provider, attach=[pid])
    assert events[-1]["type"] == "chat.done"
    told = next(m for m in hub.get(f"/v1/conversations/{conv}").json()["messages"] if m["role"] == "tool")["content"]
    assert [b["error"] for b in told] == [True, True]
    assert all(b["output"].startswith("not done: this call's arguments are not valid JSON (") for b in told), told
    assert "Unterminated string" in told[0]["output"] and repr(cut) in told[0]["output"]
    assert "trailing comma" in told[1]["output"]
    assert not [e for e in events if e["type"] == "chat.tool"]  # neither ran


def test_a_cloud_model_may_not_take_over_a_chat_with_local_only_data(hub, repo):
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]  # local only
    local = ToolProvider([[{"id": "c1", "name": "read_file", "input": {"project": "proj", "path": "README.md"}}]])
    conv, _events = run_chat(hub, local, attach=[pid])
    hub.app.state.gateway._providers.pop("fake", None)
    cloud = ToolProvider([], locality="cloud")
    hub.app.state.gateway.register(cloud)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    refused = hub.post(f"/v1/conversations/{conv}/messages", json={"content": "дальше", "model_id": "fake/echo"})
    assert refused.status_code >= 400 and "only local models may see" in refused.text and cloud.calls == []
    hub.patch(f"/v1/projects/{pid}", json={"cloud_ok": True})  # the user allows the cloud: it may go on
    allowed = hub.post(f"/v1/conversations/{conv}/messages", json={"content": "дальше", "model_id": "fake/echo"})
    assert allowed.status_code == 202


def test_the_step_limit(hub, repo, monkeypatch):
    """31.3 (live, 2026-11-08): `coder` makes one call a step, and 12 steps did not hold an app of a few files with
    its tests - a chat's answer has 30 now, as a goal's turn has; one cut there says so (`limited`), for the window."""
    assert chat_module.Limits().max_steps == 30
    monkeypatch.setattr(chat_module, "MAX_TOOL_STEPS", 3)
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]

    def asks(count):
        return [[{"id": f"c{n}", "name": "git_status", "input": {"project": "proj"}}] for n in range(count)]

    # three steps run their tools; the fourth call is answered "answer now", and the model then answers
    provider = ToolProvider(asks(4))
    conv, events = run_chat(hub, provider, attach=[pid])
    assert events[-1]["payload"]["steps"] == 5 and not events[-1]["payload"].get("limited")  # it answered
    assert all(tools is not None for _m, tools in provider.calls)  # the tool list never changes in a chat
    results = [m for m in hub.get(f"/v1/conversations/{conv}").json()["messages"] if m["role"] == "tool"]
    assert results[-1]["content"][0]["output"] == chat_module.STEP_LIMIT and len(results) == 4

    # a model that keeps asking even then: the run ends after one more refusal
    stubborn = ToolProvider(asks(10))
    hub.app.state.gateway._providers.pop("fake", None)
    _conv, events = run_chat(hub, stubborn, attach=[pid])
    assert events[-1]["type"] == "chat.done" and events[-1]["payload"]["steps"] == 5 and len(stubborn.calls) == 5
    assert events[-1]["payload"]["limited"] is True


def test_an_answer_whose_last_turn_goes_round_again_still_ends_with_a_word(hub, repo, monkeypatch):
    """The «Чаты» audit, Ч9: on the run's last turn the model's call was cut off by its length - the hub says so to it
    and goes round again, but there was no turn left: the loop ended with neither `chat.done` nor `chat.error`, the
    window stayed on «ответ идёт…» and a goal heard «done». The run ends as one that reached its step limit."""
    monkeypatch.setattr(chat_module, "MAX_TOOL_STEPS", 3)
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]

    class CutAtTheEnd(ToolProvider):
        async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
            if len(self.calls) < 4:  # three steps run their tools, the fourth is answered «answer now»
                async for event in super().stream_chat(model_ref, messages, effort, cancel, tools):
                    yield event
                return
            self.calls.append((messages, tools))  # the last turn: a call cut off by the answer's length
            yield StreamEvent("content", "Запишу. ")
            yield StreamEvent("end", usage={"input_tokens": 10, "output_tokens": 2}, stop_reason="length",
                              tool_calls=[{"id": "cut", "name": "git_status", "input": {}}])  # fmt: skip

    provider = CutAtTheEnd([[{"id": f"c{n}", "name": "git_status", "input": {"project": "proj"}}] for n in range(4)])
    hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    hub.put(f"/v1/conversations/{conv}/projects", json={"project_ids": [pid]})
    hub.post(f"/v1/conversations/{conv}/messages", json={"content": "что в проекте?", "model_id": "fake/echo"})
    deadline = time.monotonic() + 30
    while hub.get(f"/v1/conversations/{conv}").json()["busy"] and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not hub.get(f"/v1/conversations/{conv}").json()["busy"] and len(provider.calls) == 5

    def ended(conn):
        rows = conn.execute("SELECT type, payload FROM events WHERE type IN ('chat.done', 'chat.error') ORDER BY id")
        return [(r["type"], json.loads(r["payload"])) for r in rows]

    ends = [(kind, payload) for kind, payload in hub.app.state.db.call(ended) if payload["conversation_id"] == conv]
    assert [kind for kind, _ in ends] == ["chat.done"], ends  # on the old code: nothing at all
    assert ends[0][1]["limited"] is True and ends[0][1]["steps"] == 5


def test_context_settings_shape_the_next_context(hub, repo):
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    hub.app.state.gateway.register(ToolProvider([]))
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    hub.put(f"/v1/conversations/{conv}/projects", json={"project_ids": [pid]})
    pin = {"project_id": pid, "path": "README.md"}
    settings = hub.put(f"/v1/conversations/{conv}/context", json={"map": False, "pinned": [pin, pin]}).json()
    assert settings == {"map": False, "live": True, "pinned": [pin], "mode": "ask", "instructions": "", "preset": "",
                        "refusal_vector": "", "map_projects": None, "map_shown": [pid],
                        "map_chosen": False}  # fmt: skip

    def ask(text, count):
        hub.post(f"/v1/conversations/{conv}/messages", json={"content": text, "model_id": "fake/echo"})
        for _ in range(300):
            messages = hub.get(f"/v1/conversations/{conv}").json()["messages"]
            if len(messages) == count:
                return [m for m in messages if m["role"] == "system"][-1]["content"]
            hub.portal.call(asyncio.sleep, 0.02)
        raise AssertionError("no answer")

    first = ask("раз", 3)
    assert [b["key"] for b in first] == ["header", f"project:{pid}", f"file:{pid}:README.md", f"live:{pid}", "tools"]
    assert "1| # Проект" in next(b["text"] for b in first if b["key"].startswith("file:"))
    hub.put(f"/v1/conversations/{conv}/context", json={"live": False})
    second = ask("два", 6)
    assert [b["key"] for b in second] == ["header", "tools"]  # nothing changed, the live state is off
    assert hub.get(f"/v1/conversations/{conv}").json()["context"]["live"] is False


def test_a_projects_session_is_made_as_such(hub, repo):
    """2026-10-28: a chat begun in «Проекты» is that project's session - its project attached from the start, and
    the list says whose it is; an unknown project - 404."""
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    cid = hub.post("/v1/conversations", json={"home_project": pid}).json()["id"]
    plain = hub.post("/v1/conversations", json={}).json()["id"]
    assert hub.post("/v1/conversations", json={"home_project": "nope"}).status_code == 404
    listed = {c["id"]: c for c in hub.get("/v1/conversations").json()["conversations"]}
    assert listed[cid]["home_project"] == pid and listed[plain]["home_project"] is None
    assert [p["id"] if isinstance(p, dict) else p for p in hub.get(f"/v1/conversations/{cid}").json()["projects"]] == [
        pid
    ]


def test_git_diff_staged_a_branch_and_the_log(ctx, repo):
    """The audit (D46): a model sees what is staged and what its branch changed since main (a review), reads the log
    in a chat as through MCP; a secret file is left out of a diff even with a space in its name."""
    (repo / "my secrets.env").write_text(f"ANTHROPIC_API_KEY={SECRET}\n", encoding="utf-8")
    run_git(repo, "add", "src/app.py", "my secrets.env")
    staged, error = tool("git_diff", {"project": "proj", "staged": True}, ctx)
    assert not error and "+print('new line')" in staged and "my secrets.env" not in staged and SECRET not in staged
    run_git(repo, "checkout", "-q", "-b", "feature")
    run_git(repo, "commit", "-q", "-m", "feature work")
    since, error = tool("git_diff", {"project": "proj", "base": "main"}, ctx)
    assert not error and "+print('new line')" in since and "my secrets.env" not in since
    assert tool("git_diff", {"project": "proj", "base": "--output=x"}, ctx)[1] is True
    nope, error = tool("git_diff", {"project": "proj", "base": "nope"}, ctx)
    assert error and "no branch or commit 'nope'" in nope
    log, error = tool("git_log", {"project": "proj", "count": 1}, ctx)
    assert not error and "feature work" in log and "first" not in log


def test_a_file_renamed_into_a_secret_name_stays_out_of_a_models_diff(hub, ctx, repo):
    """The «Проекты» audit (2026-11-30), finding 8: a diff's section was held back by the first of its two names only
    (`diff --git a/X b/Y`): a file renamed into a secret name and changed (`git mv settings.txt prod.env`) came to a
    model with its lines - plain keys are masked by the filter, the rest is not. Now a section is secret by either
    name: the chat's tool and another client's GET …/diff alike; the window shows the user their own file."""
    from hub.auth import create_client

    (repo / "settings.txt").write_text("DB_HOST=prod-db.internal\nMODE = 1\nREGION = eu\n", encoding="utf-8")
    run_git(repo, "add", "settings.txt")
    run_git(repo, "commit", "-q", "-m", "settings")
    run_git(repo, "mv", "settings.txt", "prod.env")
    (repo / "prod.env").write_text("DB_HOST=prod-db.internal\nMODE = 2\nREGION = eu\nPIN_HINT = кот\n", "utf-8")
    run_git(repo, "add", "src/app.py", "prod.env")
    staged, error = tool("git_diff", {"project": "proj", "staged": True}, ctx)
    assert not error and "+print('new line')" in staged
    assert "prod.env" not in staged and "PIN_HINT" not in staged and "MODE" not in staged, staged  # old: all three
    for was, now in [("a.txt", "a.txt"), ("a b.txt", "a b.txt"), ("a b/c.txt", "key.pem"), ("x.env", "y.txt")]:
        head = f"diff --git a/{was} b/{now}\n--- a/{was}\t\n+++ b/{now}\t\n@@ -1 +1 @@\n-x\n+rename to id_rsa\n"
        assert projects._diff_names(head) >= {was, now} and "id_rsa" not in projects._diff_names(head), head

    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    agent = hub.app.state.db.call(lambda conn: create_client(conn, "local-agent", cloud=False))
    seen = hub.get(f"/v1/projects/{pid}/diff", params={"staged": "true"}, headers={"Authorization": f"Bearer {agent}"})
    assert seen.status_code == 200 and "+print('new line')" in seen.json()["diff"]
    assert "prod.env" not in seen.json()["diff"] and "PIN_HINT" not in seen.json()["diff"], seen.json()["diff"]
    own = hub.get(f"/v1/projects/{pid}/diff", params={"staged": "true"}).json()["diff"]
    assert "rename to prod.env" in own and "+PIN_HINT = кот" in own  # the user's own window


def test_encodings_line_ends_and_invisible_characters(ctx, repo):
    """The audit (D46): a byte order mark is not text, UTF-16 is not binary, a model is told of CRLF - and of bidi
    or zero-width characters that can make code read differently from what it does."""
    (repo / "bom.txt").write_bytes(b"\xef\xbb\xbfone\r\ntwo\r\n")
    (repo / "wide.txt").write_bytes("привет\n".encode("utf-16"))
    data = projects.read_file(repo, "bom.txt")
    assert data["text"] == "one\r\ntwo\r\n" and data["encoding"] == "utf-8 BOM" and data["eol"] == "CRLF"
    wide = projects.read_file(repo, "wide.txt")
    assert not wide["binary"] and wide["text"] == "привет\n" and wide["encoding"] == "utf-16" and wide["eol"] == "LF"
    shown, error = tool("read_file", {"project": "proj", "path": "bom.txt"}, ctx)
    assert not error and "CRLF line ends, utf-8 BOM)" in shown.splitlines()[0] and "1| one" in shown
    (repo / "trojan.py").write_text("ok = True\nif user == 'admin\u202e \u2066':  # admin\n    grant()\n",
                                    encoding="utf-8")  # fmt: skip
    shown, error = tool("read_file", {"project": "proj", "path": "trojan.py"}, ctx)
    assert not error and "invisible characters (bidi or zero-width) on lines 2:" in shown
