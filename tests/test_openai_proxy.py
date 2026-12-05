"""The hub as an OpenAI-compatible server (stage 6.3, D33): models, answers whole and streamed, tool calls both ways,
usage recorded for the client, budgets, errors in OpenAI's shape."""

import asyncio
import json
import select
import socket
import threading
import time
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import httpx
import pytest
from starlette.testclient import TestClient

from common.paths import data_paths
from hub import budgets
from hub.auth import APP_CLIENT, create_client
from hub.gateway import gemini_provider
from hub.gateway.base import STOP_GRACE_S, Model, StreamEvent
from hub.gateway.openai_compat import OpenAICompatProvider
from hub.openai_proxy import to_hub_messages
from hub.server import create_app
from hub.settings import HubSettings
from tests.test_claude_code import LiveHub

BASE = "http://127.0.0.1:8765"


class Scripted:
    """A provider that answers as scripted and remembers what it was asked."""

    name = "fake"

    def __init__(self, events, prices=None):
        self.events = events
        self.asked = []
        self.models = [Model("fake/echo", "fake", "echo", "Echo", "cloud" if prices else "local", {}, prices or {})]

    async def list_models(self):
        return self.models

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
        self.asked.append({"messages": messages, "effort": effort, "tools": tools})
        for event in self.events:
            yield event


ANSWER = [
    StreamEvent("reasoning", "думаю"),
    StreamEvent("content", "При"),
    StreamEvent("content", "вет"),
    StreamEvent("end", usage={"input_tokens": 12, "output_tokens": 3, "cached_input_tokens": 4},
                stats={"tok_s": 40.0}, stop_reason="end_turn"),
]  # fmt: skip
TOOL_CALL = [StreamEvent("end", usage={"input_tokens": 20, "output_tokens": 8}, stop_reason="tool_use",
                         tool_calls=[{"id": "t1", "name": "get_weather", "input": {"city": "Ташкент"}}])]  # fmt: skip


@pytest.fixture
def hub():
    app = create_app(HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0,
                                 process_interval_s=0))  # fmt: skip
    with TestClient(app, base_url=BASE) as client:
        token = app.state.db.call(lambda c: create_client(c, "cline", cloud=False))
        client.headers["Authorization"] = f"Bearer {token}"
        yield client


def use(hub, provider):
    hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    return provider


def test_models_and_a_whole_answer(hub):
    provider = use(hub, Scripted(ANSWER))
    listed = hub.get("/v1/openai/models").json()
    assert {"id": "fake/echo", "object": "model", "created": 0, "owned_by": "fake"} in listed["data"]
    body = {"model": "fake/echo", "reasoning_effort": "high", "messages": [
        {"role": "system", "content": "Отвечай кратко."},
        {"role": "user", "content": [{"type": "text", "text": "Привет?"}]},
    ]}  # fmt: skip
    answer = hub.post("/v1/openai/chat/completions", json=body).json()
    choice = answer["choices"][0]
    assert answer["object"] == "chat.completion" and answer["model"] == "fake/echo"
    assert choice["message"] == {"role": "assistant", "content": "Привет", "reasoning_content": "думаю"}
    assert choice["finish_reason"] == "stop"
    assert answer["usage"] == {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15,
                               "prompt_tokens_details": {"cached_tokens": 4}}  # fmt: skip
    assert provider.asked[0]["effort"] == "high"
    assert provider.asked[0]["messages"] == [{"role": "system", "content": "Отвечай кратко."},
                                             {"role": "user", "content": "Привет?"}]  # fmt: skip
    row = hub.app.state.db.call(lambda c: c.execute(
        "SELECT u.model_id, u.output_tokens, u.meta, c.name FROM usage u JOIN clients c ON c.id = u.client_id"
    ).fetchone())  # fmt: skip
    assert (row["model_id"], row["output_tokens"], row["name"]) == ("fake/echo", 3, "cline")
    assert json.loads(row["meta"])["proxy"] is True


def test_a_streamed_answer(hub):
    use(hub, Scripted(ANSWER))
    body = {"model": "fake/echo", "stream": True, "stream_options": {"include_usage": True},
            "messages": [{"role": "user", "content": "Привет?"}]}  # fmt: skip
    with hub.stream("POST", "/v1/openai/chat/completions", json=body) as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        lines = [line.removeprefix("data: ") for line in response.iter_lines() if line.startswith("data: ")]
    assert lines[-1] == "[DONE]"
    chunks = [json.loads(line) for line in lines[:-1]]
    deltas = [c["choices"][0]["delta"] for c in chunks if c["choices"]]
    assert deltas[0] == {"role": "assistant", "content": ""}
    assert "".join(d.get("content", "") for d in deltas) == "Привет" and {"reasoning_content": "думаю"} in deltas
    assert chunks[-2]["choices"][0]["finish_reason"] == "stop"
    assert chunks[-1]["choices"] == [] and chunks[-1]["usage"]["total_tokens"] == 15


WEATHER = {"type": "object", "properties": {"city": {"type": "string"}}}
USER = [{"role": "user", "content": "x"}]


def test_tool_calls_both_ways(hub):
    provider = use(hub, Scripted(TOOL_CALL))
    tools = [{"type": "function", "function": {"name": "get_weather", "description": "Погода", "parameters": WEATHER}}]
    earlier = {
        "id": "t0",
        "type": "function",
        "function": {"name": "get_weather", "arguments": '{"city": "Самарканд"}'},
    }
    history = [
        {"role": "user", "content": "Погода?"},
        {"role": "assistant", "content": None, "tool_calls": [earlier]},
        {"role": "tool", "tool_call_id": "t0", "content": "+20"},
    ]
    body = {"model": "fake/echo", "tools": tools, "messages": history}
    choice = hub.post("/v1/openai/chat/completions", json=body).json()["choices"][0]
    assert choice["finish_reason"] == "tool_calls"
    (call,) = choice["message"]["tool_calls"]
    assert call["id"] == "t1" and call["function"] == {"name": "get_weather", "arguments": '{"city": "Ташкент"}'}
    asked = provider.asked[0]
    assert asked["tools"] == [{"name": "get_weather", "description": "Погода", "parameters": WEATHER}]
    assert asked["messages"][1]["tool_calls"] == [{"id": "t0", "name": "get_weather", "input": {"city": "Самарканд"}}]
    # the function's name: OpenAI's tool message has only the call's id - found among the calls before it (ВО50)
    tool_turn = {"role": "tool", "tool_call_id": "t0", "name": "get_weather", "content": "+20", "is_error": False}
    assert asked["messages"][2] == tool_turn
    _system, turns = gemini_provider.to_wire(asked["messages"], "gemini")  # Gemini refuses an answer with no name
    assert turns[-1]["parts"] == [{"functionResponse": {"name": "get_weather", "response": {"output": "+20"},
                                                        "id": "t0"}}]  # fmt: skip
    assert to_hub_messages([history[2]])[0]["name"] == ""  # a result whose call was not sent: no name, no error
    named = to_hub_messages([{"role": "tool", "tool_call_id": "t9", "name": "own", "content": "1"}])
    assert named[0]["name"] == "own"  # a client that names it itself is believed


def test_errors_in_openais_shape(hub):
    use(hub, Scripted(ANSWER, prices={"input": 1.0, "output": 1.0}))
    missing = hub.post("/v1/openai/chat/completions", json={"model": "nope/x", "messages": USER})
    assert missing.status_code == 404 and missing.json()["error"]["type"] == "model_not_found"
    empty = hub.post("/v1/openai/chat/completions", json={"model": "fake/echo", "messages": []})
    assert empty.status_code == 400 and "messages" in empty.json()["error"]["message"]
    bad_tool = hub.post(
        "/v1/openai/chat/completions", json={"model": "fake/echo", "tools": [{"type": "code"}], "messages": USER}
    )
    assert bad_tool.status_code == 400
    used_up = (
        "INSERT INTO budgets (scope, scope_ref, period, hard_usd, hard_action) VALUES ('total', '', 'month', 0, 'ask')"
    )
    hub.app.state.db.call(lambda c: c.execute(used_up))
    over = hub.post("/v1/openai/chat/completions", json={"model": "fake/echo", "messages": USER})
    assert over.status_code == 402 and over.json()["error"]["type"] == "insufficient_quota"
    assert hub.get("/v1/openai/models", headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_tools_of_another_shape_are_refused_in_openais_shape_and_a_stream_with_no_end_is_an_error(hub):
    """The audit of internal errors, part 8, step 8.6: `tools`, `tool_calls` or `stream_options` that are not what
    OpenAI's shape says (a name where a description goes, a line where a list goes) were an AttributeError - 500
    with nothing a client could read; now 400 as any other request that does not fit. And a streamed answer whose
    provider ended without its end was closed as an ordinary «stop» and [DONE] - half an answer taken for a whole
    one, while the same request without a stream answered 502; now its stream ends with the error."""
    provider = use(hub, Scripted(ANSWER))
    call = {"id": "t0", "type": "function", "function": {"name": "f", "arguments": "{}"}}
    odd = [
        {"tools": ["get_weather"]},
        {"tools": "get_weather"},
        {"tools": {"name": "get_weather"}},
        {"tools": [{"type": "function", "function": "get_weather"}]},
        {"messages": [*USER, {"role": "assistant", "tool_calls": ["t0"]}]},
        {"messages": [*USER, {"role": "assistant", "tool_calls": "t0"}]},
        {"messages": [*USER, {"role": "assistant", "tool_calls": [{**call, "function": "f"}]}]},
        {"stream_options": "include_usage"},
    ]
    for part in odd:
        refused = hub.post("/v1/openai/chat/completions", json={"model": "fake/echo", "messages": USER, **part})
        assert refused.status_code == 400, part
        assert refused.json()["error"]["type"] == "invalid_request_error", part
    assert provider.asked == []  # none of them reached the model
    fits = {"messages": [*USER, {"role": "assistant", "tool_calls": [call]}], "stream_options": None, "tools": []}
    assert hub.post("/v1/openai/chat/completions", json={"model": "fake/echo", **fits}).status_code == 200

    use(hub, Scripted([StreamEvent("content", "При")]))  # the provider's answer broke off: no end came
    body = {"model": "fake/echo", "stream": True, "messages": USER}
    with hub.stream("POST", "/v1/openai/chat/completions", json=body) as response:
        lines = [line.removeprefix("data: ") for line in response.iter_lines() if line.startswith("data: ")]
    said = [json.loads(line) for line in lines if line != "[DONE]"]
    assert "[DONE]" not in lines and said[-1]["error"]["type"] == "upstream_error"
    assert [c["choices"][0]["finish_reason"] for c in said[:-1]] == [None, None]  # the role, the piece: no «stop»
    assert hub.post("/v1/openai/chat/completions", json={**body, "stream": False}).status_code == 502  # as before


# --- a client that leaves, and what a request leaves in the spending: a real socket on both sides of the hub


class Slow:
    """A paid cloud service as the OpenAI-compatible adapter meets it, on a real socket: its one model «big», whose
    answer comes a piece every PIECE_S - `pieces` of them, five seconds - and ends with the service's own count
    (USAGE). `silent`: after the first piece not a word more, the connection held (a server that hung). `fail`: it
    answers 500. `closed` is set once the hub lets a connection go before its answer's end (`closed_at` - when),
    `over` - once a request is over either way."""

    PIECE = "word "
    PIECE_S = 0.05
    USAGE: ClassVar[dict[str, int]] = {"prompt_tokens": 1000, "completion_tokens": 50}

    def __init__(self):
        self.pieces = 100
        self.silent = False
        self.fail = False
        self.broken = False  # the connection closed after the pieces: no end, no count, no [DONE]
        self.asked: list[dict] = []
        self.began = threading.Event()  # an answer's first piece went out
        self.closed = threading.Event()
        self.closed_at = 0.0
        self.over = threading.Event()
        self.stopping = threading.Event()
        slow = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"  # the end of a stream is the closed connection

            def log_message(self, *_args) -> None:
                pass

            def do_GET(self) -> None:
                self.whole(200, {"data": [{"id": "big"}]})

            def whole(self, status: int, body: dict) -> None:
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def gone(self, wait_s: float) -> bool:
                """Whether the hub closed the connection within `wait_s`."""
                try:
                    readable, _, _ = select.select([self.connection], [], [], wait_s)
                    if not readable or self.connection.recv(1024):
                        return False
                except OSError:
                    pass
                slow.closed_at = time.monotonic()
                slow.closed.set()
                return True

            def say(self, chunk: dict) -> None:
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.flush()

            def do_POST(self) -> None:
                slow.asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                try:
                    if slow.fail:
                        self.whole(500, {"error": {"message": "the service is down"}})
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    for _ in range(slow.pieces):
                        self.say({"choices": [{"index": 0, "delta": {"content": Slow.PIECE}}]})
                        slow.began.set()
                        while slow.silent and not slow.stopping.is_set():
                            if self.gone(Slow.PIECE_S):
                                return
                        if self.gone(Slow.PIECE_S):
                            return
                    if slow.broken:
                        return
                    self.say({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
                    self.say({"choices": [], "usage": Slow.USAGE})
                    self.wfile.write(b"data: [DONE]\n\n")
                except OSError:  # the hub was gone at a write
                    slow.closed_at = time.monotonic()
                    slow.closed.set()
                finally:
                    slow.over.set()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.stopping.set()
        self.server.shutdown()
        self.server.server_close()


class Paid(OpenAICompatProvider):
    """A paid cloud provider: the hub's real OpenAI-compatible adapter, its models with a price."""

    PRICES: ClassVar[dict[str, float]] = {"input": 10.0, "output": 30.0}  # USD per 1M tokens

    def __init__(self, url: str):
        super().__init__("paid", url, locality="cloud")

    async def list_models(self):
        return [replace(m, prices=dict(Paid.PRICES)) for m in await super().list_models()]


@pytest.fixture
def served():
    """The hub served by uvicorn on a port of its own: a client's leaving is a socket's end, as the hub sees it."""
    server = LiveHub()
    try:
        yield server
    finally:
        server.close()


@pytest.fixture
def slow():
    server = Slow()
    yield server
    server.close()


def paid(served, slow) -> httpx.Client:
    """The paid model «paid/big» in the hub's catalog, and an outside client program to ask it."""
    served.app.state.gateway.register(Paid(slow.url))
    assert served.http.post("/v1/models/sync").status_code == 200
    token = served.app.state.db.call(lambda c: create_client(c, "cline", cloud=False))
    return httpx.Client(base_url=served.http.base_url, headers={"Authorization": f"Bearer {token}"}, timeout=30)


def leave(client: httpx.Client, body: dict, slow: Slow) -> float:
    """A client program that sends its request and goes away - its socket closed, as a time-out or its «Stop» does
    it: a stream's after the answer's first piece reached it, a whole answer's 0.3 s after the model began. When it
    left."""
    data = json.dumps(body).encode()
    port = client.base_url.port
    head = (f"POST /v1/openai/chat/completions HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
            f"Authorization: {client.headers['Authorization']}\r\nContent-Type: application/json\r\n"
            f"Content-Length: {len(data)}\r\n\r\n").encode()  # fmt: skip
    with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
        sock.sendall(head + data)
        if body.get("stream"):
            got = b""
            while Slow.PIECE.encode() not in got:
                piece = sock.recv(4096)
                assert piece, f"the hub closed the stream: {got!r}"
                got += piece
        else:
            assert slow.began.wait(10), "the provider was not asked"
            time.sleep(0.3)
    return time.monotonic()


def spent(served) -> list[dict]:
    """The usage rows, oldest first, each with its client's name and its meta read."""
    rows = served.app.state.db.call(lambda c: c.execute(
        "SELECT u.model_id, u.input_tokens, u.output_tokens, u.cost_usd, u.estimated, u.meta, c.name"
        " FROM usage u JOIN clients c ON c.id = u.client_id ORDER BY u.id").fetchall())  # fmt: skip
    return [{**dict(row), "meta": json.loads(row["meta"])} for row in rows]


def at_work(served) -> list[str]:
    """The hub's tasks still busy with a request to /v1/openai: the reading of its provider, the watch for its
    client's leaving."""

    async def named() -> list[str]:
        return [repr(task.get_coro()) for task in asyncio.all_tasks() if task is not asyncio.current_task()]

    loop = served.server.servers[0].get_loop()
    names = asyncio.run_coroutine_threadsafe(named(), loop).result(10)
    return [name for name in names if any(mark in name for mark in ("_complete", "_left", "until_cancelled"))]


LONG = [{"role": "user", "content": "Напиши длинный ответ. " * 40}]


@pytest.mark.parametrize(
    ("streamed", "silent", "within_s"),
    [(False, False, 1.0), (True, False, 1.0), (False, True, STOP_GRACE_S + 1.0)],
    ids=["whole", "streamed", "whole-silent"],
)
def test_a_client_that_left_stops_the_model_and_its_answer_is_counted(served, slow, streamed, silent, within_s):
    """The audit of internal errors, part 3, step 3.8 (ВО52, ВО53). A program asks a paid model through /v1/openai
    and goes away midway - its time-out, its «Stop». The request without a stream never looked whether its client
    was there: the model answered no one to the end (a local one busy for nobody, a client that asks again after its
    time-out heaping such runs). The stream stopped the model and wrote nothing of it: the service took its money, the
    hub's spending and budgets knew nothing. Now both stop the provider - its connection is let go within a second,
    a provider that says nothing after the provider's second of grace - and leave one row: what the provider counted,
    and what it could not count by the size of what was sent and received, marked an estimate and cut off."""
    client = paid(served, slow)
    slow.silent = silent
    left = leave(client, {"model": "paid/big", "stream": streamed, "messages": LONG}, slow)
    assert slow.over.wait(10), "10 s after its client left the request to the provider still goes on"
    went_on = time.monotonic() - left
    assert slow.closed.is_set(), f"the client left, and the model answered no one to its end, {went_on:.1f} s more"
    took = slow.closed_at - left
    assert took < within_s, f"the provider was stopped {took:.2f} s after the client left"
    deadline = time.monotonic() + 5
    while not spent(served) and time.monotonic() < deadline:
        time.sleep(0.05)
    time.sleep(0.5)  # a second row would come by now
    rows = spent(served)
    assert len(rows) == 1, f"{len(rows)} usage rows for the request its client cut off"
    (row,) = rows
    assert (row["model_id"], row["name"], row["estimated"]) == ("paid/big", "cline", 1)
    assert row["meta"]["proxy"] is True and row["meta"]["cancelled"] is True
    assert row["input_tokens"] > 0 and row["output_tokens"] > 0 and row["cost_usd"] > 0, row
    assert at_work(served) == []
    print(f"\nthe provider's connection closed {took:.3f} s after the client left; the row: {row}")


def test_a_chats_answer_stopped_midway_counts_what_was_sent(served, slow):
    """The «Чаты» audit, Ч12 (the audit of internal errors, ВО79): «Стоп» on a paid model of the chat API (DeepSeek,
    OpenRouter, OpenAI's compatible ones) - the service's count comes with the answer's end, which never comes, and
    the row said 0 tokens in: the service took its money for the whole prompt, the spending and the budgets counted
    the few words that came. The row is an estimate now, as a request its client cut off is (ВО53): the prompt by the
    size of what was sent."""
    served.app.state.gateway.register(Paid(slow.url))
    assert served.http.post("/v1/models/sync").status_code == 200
    cid = served.http.post("/v1/conversations", json={}).json()["id"]
    body = {"content": LONG[0]["content"], "model_id": "paid/big"}
    assert served.http.post(f"/v1/conversations/{cid}/messages", json=body).status_code == 202
    assert slow.began.wait(10)
    assert served.http.post(f"/v1/conversations/{cid}/cancel").json()["cancelled"] is True
    answer = served.wait_idle(cid, timeout=10)["messages"][-1]
    assert answer["role"] == "assistant" and answer["usage"]["cancelled"] is True
    asked = "SELECT input_tokens, output_tokens, cost_usd, estimated FROM usage WHERE conversation_id = ?"
    rows = served.app.state.db.call(lambda c: [dict(r) for r in c.execute(asked, (cid,))])
    assert len(rows) == 1, rows
    sent = len(LONG[0]["content"]) // 4  # at least: no measure of the hub's counts a token longer than four signs
    assert rows[0]["input_tokens"] >= sent and rows[0]["estimated"] == 1, rows  # on the old code: 0 in, not marked
    assert rows[0]["cost_usd"] >= sent * Paid.PRICES["input"] / 1_000_000
    assert answer["usage"]["input_tokens"] == rows[0]["input_tokens"]  # the window shows the same


def test_an_answer_the_provider_broke_off_counts_its_prompt(served, slow):
    """The internal errors' audit, ВО79, the part left after Ч12: an answer the provider broke off - its connection
    closed midway, no end, no count - is kept (Ч13), and its row said 0 tokens in, not an estimate: the service took
    its money for the whole prompt, the spending and the budgets counted a token per piece. Now it is counted as a
    stopped one is - the prompt by the size of what was sent, marked an estimate -, in a chat and through
    /v1/openai."""
    client = paid(served, slow)
    slow.pieces, slow.broken = 2, True
    sent = len(LONG[0]["content"]) // 4  # at least: no measure of the hub's counts a token longer than four signs
    cid = served.http.post("/v1/conversations", json={}).json()["id"]
    body = {"content": LONG[0]["content"], "model_id": "paid/big"}
    assert served.http.post(f"/v1/conversations/{cid}/messages", json=body).status_code == 202
    answer = served.wait_idle(cid, timeout=10)["messages"][-1]
    assert answer["role"] == "assistant" and answer["content"][0]["text"] == Slow.PIECE * 2, answer
    asked = "SELECT input_tokens, estimated, meta FROM usage WHERE conversation_id = ?"
    rows = served.app.state.db.call(lambda c: [dict(r) for r in c.execute(asked, (cid,))])
    assert len(rows) == 1 and json.loads(rows[0]["meta"])["stop_reason"] == "broken_off", rows
    assert rows[0]["input_tokens"] >= sent and rows[0]["estimated"] == 1, rows  # on the old code: 0 in, not marked
    proxied = client.post("/v1/openai/chat/completions", json={"model": "paid/big", "messages": LONG})
    assert proxied.status_code == 200, proxied.text
    row = spent(served)[-1]
    assert row["name"] == "cline" and row["meta"]["stop_reason"] == "broken_off", row
    assert row["input_tokens"] >= sent and row["estimated"] == 1 and row["meta"]["cancelled"] is False, row


def test_a_request_that_ended_leaves_one_row_and_one_the_provider_failed_none(served, slow):
    """The other endings of a request to a paid model, on the same sockets: an answer that ended, whole or streamed -
    one row each, the provider's own count, neither an estimate nor cut off; a request the provider failed - none,
    as in chats."""
    client = paid(served, slow)
    slow.pieces = 3
    cost = round((1000 * Paid.PRICES["input"] + 50 * Paid.PRICES["output"]) / 1_000_000, 6)
    body = {"model": "paid/big", "messages": LONG}
    whole = client.post("/v1/openai/chat/completions", json=body)
    assert whole.status_code == 200, whole.text
    assert whole.json()["choices"][0]["message"]["content"] == Slow.PIECE * 3
    assert whole.json()["usage"]["prompt_tokens"] == 1000
    with client.stream("POST", "/v1/openai/chat/completions", json={**body, "stream": True}) as response:
        lines = [line.removeprefix("data: ") for line in response.iter_lines() if line.startswith("data: ")]
    assert lines[-1] == "[DONE]"
    said = [json.loads(line)["choices"][0]["delta"].get("content", "") for line in lines[:-1]]
    assert "".join(said) == Slow.PIECE * 3
    rows = spent(served)
    assert [(r["input_tokens"], r["output_tokens"], r["cost_usd"], r["estimated"], r["meta"]["cancelled"])
            for r in rows] == [(1000, 50, cost, 0, False)] * 2  # fmt: skip
    slow.fail = True
    failed = client.post("/v1/openai/chat/completions", json=body)
    assert failed.status_code == 502 and failed.json()["error"]["type"] == "upstream_error"
    with client.stream("POST", "/v1/openai/chat/completions", json={**body, "stream": True}) as response:
        lines = [line.removeprefix("data: ") for line in response.iter_lines() if line.startswith("data: ")]
    assert "error" in json.loads(lines[-1]) and "[DONE]" not in lines
    assert len(spent(served)) == 2
    assert at_work(served) == []


def test_half_a_smiley_in_a_request_is_mended_and_the_model_answers(served, slow):
    """The internal errors' audit, ВО105: half a smiley - a lone surrogate, JSON's «\\ud83d», what a JavaScript client
    sends when it cuts a string between the two halves - passed JSON's reading, and the provider's request could not
    be written as UTF-8: the request without a stream was answered 400 «the body is not JSON» (any ValueError while
    the answer was read was taken for that) and a stream was cut with no error line. Now every text of the body, the
    keys too, is mended («?») as it is read, and the model answers."""
    client = paid(served, slow)
    slow.pieces = 1
    tool = {"type": "function", "function": {"name": "f", "description": "half \ud83d a tool",
            "parameters": {"type": "object", "properties": {"x\ud83d": {"type": "string"}}}}}  # fmt: skip
    body = {"model": "paid/big", "messages": [{"role": "user", "content": "half \ud83d smiley"}], "tools": [tool]}
    raw = json.dumps(body)  # ASCII: the lone half as its escape, as a client sends it
    assert "\\ud83d" in raw
    headers = {"Content-Type": "application/json"}
    whole = client.post("/v1/openai/chat/completions", content=raw, headers=headers)
    assert whole.status_code == 200, whole.text  # on the old code: 400 «the body is not JSON», the model not asked
    assert whole.json()["choices"][0]["message"]["content"] == Slow.PIECE
    asked = slow.asked[0]
    assert asked["messages"][-1]["content"] == "half ? smiley"
    assert asked["tools"][0]["function"]["description"] == "half ? a tool"
    assert list(asked["tools"][0]["function"]["parameters"]["properties"]) == ["x?"]
    streamed = json.dumps({**body, "stream": True})
    with client.stream("POST", "/v1/openai/chat/completions", content=streamed, headers=headers) as response:
        lines = [line.removeprefix("data: ") for line in response.iter_lines() if line.startswith("data: ")]
    assert lines[-1] == "[DONE]" and len(slow.asked) == 2
    not_json = client.post("/v1/openai/chat/completions", content=b'{"model": ', headers=headers)
    assert not_json.status_code == 400 and not_json.json()["error"]["message"] == "the body is not JSON"


class Breaking(Scripted):
    """A provider whose own reading of the answer fails with what no provider's error is: its JSON, a number in it."""

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
        self.asked.append({"messages": messages})
        yield StreamEvent("content", "При")
        raise ValueError("invalid literal for int() with base 10: 'x'")


def test_a_failure_while_the_answer_is_read_is_the_upstreams_error(hub):
    """The internal errors' audit, ВО105: an error of another kind than the provider's while the answer was read - a
    ValueError above all - was answered 400 «the body is not JSON» to a request without a stream, and cut a stream
    with no word. Now both are the upstream's error in OpenAI's shape, 502 or the stream's error line."""
    provider = use(hub, Breaking(ANSWER))
    body = {"model": "fake/echo", "messages": USER}
    whole = hub.post("/v1/openai/chat/completions", json=body)
    assert whole.status_code == 502, whole.text
    assert whole.json()["error"]["type"] == "upstream_error" and "ValueError" in whole.json()["error"]["message"]
    with hub.stream("POST", "/v1/openai/chat/completions", json={**body, "stream": True}) as response:
        lines = [line.removeprefix("data: ") for line in response.iter_lines() if line.startswith("data: ")]
    said = [json.loads(line) for line in lines if line != "[DONE]"]
    assert "[DONE]" not in lines and said[-1]["error"]["type"] == "upstream_error", lines
    assert len(provider.asked) == 2


def budget(served, hard_usd: float) -> None:
    served.app.state.db.call(lambda c: budgets.upsert_budget(c, scope="total", period="month", soft_usd=None,
                                                             hard_usd=hard_usd))  # fmt: skip


def test_a_request_that_may_cost_more_than_the_budget_has_left_is_refused(served, slow):
    """Step 3.8, beside ВО53: the proxy held a paid request back only once a budget was used up - with a cent left
    any request went. Chats weigh the most a request may cost, its prompt and the longest answer (stage 20.2),
    against what the budgets have left; the proxy does too: such a request is refused before the provider is asked,
    in words that say how much, and leaves no row. One that fits goes."""
    client = paid(served, slow)
    slow.pieces = 2
    budget(served, 1.0)
    body = {"model": "paid/big", "messages": LONG}
    dear = client.post("/v1/openai/chat/completions", json=body)  # the longest answer: 64 000 tokens at $30 per 1M
    assert dear.status_code == 402, f"with $1 left a request that may cost $1.92 was answered {dear.status_code}"
    error = dear.json()["error"]
    assert error["type"] == "insufficient_quota" and "may cost up to $1.92" in error["message"], error
    assert slow.asked == [] and spent(served) == []
    fits = client.post("/v1/openai/chat/completions", json={**body, "max_tokens": 100})
    assert fits.status_code == 200, fits.text
    assert slow.asked[0]["max_tokens"] == 100 and len(spent(served)) == 1


def test_the_tools_probe_of_a_paid_model_is_counted_and_held_to_the_budget(served, slow):
    """Step 3.8, beside ВО53: POST /v1/models/tool_probe asked a paid model too, with no look at the budgets and no
    usage row (the window gives its button to local models only; the route takes any). Now, as «Проверить»: what
    the probe's request took is recorded as usage of the app, and a paid model whose budget is used up is not asked."""
    paid(served, slow)
    slow.pieces = 1
    cost = round((1000 * Paid.PRICES["input"] + 50 * Paid.PRICES["output"]) / 1_000_000, 6)
    probed = served.http.post("/v1/models/tool_probe", json={"model_id": "paid/big"})
    assert probed.status_code == 200 and probed.json()["result"] == "none", probed.text
    rows = spent(served)
    assert len(rows) == 1, f"{len(rows)} usage rows for the probe of a paid model"
    (row,) = rows
    assert (row["model_id"], row["name"], row["cost_usd"], row["estimated"]) == ("paid/big", APP_CLIENT, cost, 0)
    assert row["meta"]["tool_probe"] == "none"
    budget(served, 0.01)  # less than the probe took: used up
    refused = served.http.post("/v1/models/tool_probe", json={"model_id": "paid/big"})
    assert refused.status_code == 402, f"its budget used up, the paid model was probed again: {refused.status_code}"
    assert len(slow.asked) == 1 and len(spent(served)) == 1
    slow.fail = True  # a probe the provider failed: said so, nothing counted
    budget(served, 100.0)
    assert served.http.post("/v1/models/tool_probe", json={"model_id": "paid/big"}).status_code == 502
    assert len(slow.asked) == 2 and len(spent(served)) == 1
