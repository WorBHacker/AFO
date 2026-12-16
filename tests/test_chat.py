"""Chat through the hub end to end: a run streams over the WebSocket and is saved to the database."""

import asyncio
import json
import sqlite3
import time

import pytest
from starlette.testclient import TestClient

from common.paths import data_paths
from hub import privacy, store
from hub.gateway.base import Model, ProviderError, StreamEvent
from hub.server import create_app
from hub.settings import HubSettings

BASE = "http://127.0.0.1:8765"
WS_HOST = {"Host": "127.0.0.1:8765"}


class FakeProvider:
    """A provider that replays a fixed script and then ends with usage (no network)."""

    name = "fake"

    def __init__(self, script: list[StreamEvent], block: bool = False, end: StreamEvent | None = None, models=None):
        self.script = script
        self.block = block  # after the script, wait for cancel instead of ending (for the cancel test)
        self.end = end or StreamEvent("end", usage={"input_tokens": 5, "output_tokens": 3}, stats={"tok_s": 50.0})
        self.models = models if models is not None else [Model("fake/echo", "fake", "echo", "Echo", "local", {}, {})]

    async def list_models(self) -> list[Model]:
        return self.models

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
        self.last_prompt = messages
        for event in self.script:
            if cancel.is_set():
                break
            yield event
            await asyncio.sleep(0)  # a point where cancel can take effect
        else:
            if self.block:
                await cancel.wait()  # park until the caller cancels: makes the cancel test deterministic
        yield self.end


def default_script() -> list[StreamEvent]:
    return [
        StreamEvent("reasoning", "дай подумаю"),
        StreamEvent("content", "Привет"),
        StreamEvent("content", ", мир"),
    ]


@pytest.fixture
def hub():
    # a dead llama-swap url so the real provider's startup sync fails fast and never reaches port 8080
    app = create_app(HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9"))
    with TestClient(app, base_url=BASE) as client:
        client.token = (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        yield client


def auth(client):
    return {"Authorization": f"Bearer {client.token}"}


def register_fake(hub, script=None, block=False, end=None, models=None) -> FakeProvider:
    provider = FakeProvider(script or default_script(), block=block, end=end, models=models)
    hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    return provider


def drain_until(ws, event_type, limit=200):
    collected = []
    for _ in range(limit):
        message = ws.receive_json()
        collected.append(message)
        if message.get("type") == event_type:
            return collected
        if message.get("type") == "chat.error":  # the run is over: waiting on would block forever
            raise AssertionError(f"chat.error while waiting for {event_type}: {message['payload'].get('detail')}")
    raise AssertionError(f"did not see {event_type}; saw {[m.get('type') for m in collected]}")


def test_models_catalog_and_sync(hub):
    provider = register_fake(hub)
    assert provider.name in hub.get("/v1/models", headers=auth(hub)).json()["providers"]
    body = hub.get("/v1/models", headers=auth(hub)).json()
    ids = {m["id"] for m in body["models"]}
    assert "fake/echo" in ids
    echo = next(m for m in body["models"] if m["id"] == "fake/echo")
    assert echo["locality"] == "local"


def test_send_message_streams_and_saves(hub):
    register_fake(hub)
    conv = hub.post("/v1/conversations", headers=auth(hub), json={"title": "t"}).json()["id"]
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()  # hub.hello
        posted = hub.post(
            f"/v1/conversations/{conv}/messages",
            headers=auth(hub),
            json={"content": "привет", "model_id": "fake/echo"},
        )
        assert posted.status_code == 202
        assert posted.json()["user_message"]["role"] == "user"

        events = drain_until(ws, "chat.done")
        by_type = [e["type"] for e in events]
        assert "chat.delta" in by_type
        assert by_type.count("chat.message") == 2  # user, then assistant
        done = events[-1]
        assert done["payload"]["cancelled"] is False
        assert done["payload"]["cost_usd"] == 0.0  # local model
        assert done["payload"]["usage"] == {"input_tokens": 5, "output_tokens": 3}

    saved = hub.get(f"/v1/conversations/{conv}", headers=auth(hub)).json()["messages"]
    assert [m["role"] for m in saved] == ["user", "assistant"]
    assistant = saved[1]
    assert assistant["model_id"] == "fake/echo"
    assert {b["type"] for b in assistant["content"]} == {"reasoning", "text"}
    text = next(b["text"] for b in assistant["content"] if b["type"] == "text")
    assert text == "Привет, мир"


def test_reasoning_is_not_sent_back_to_the_model(hub):
    provider = register_fake(hub)
    conv = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(
            f"/v1/conversations/{conv}/messages", headers=auth(hub), json={"content": "раз", "model_id": "fake/echo"}
        )
        drain_until(ws, "chat.done")
        hub.post(
            f"/v1/conversations/{conv}/messages", headers=auth(hub), json={"content": "два", "model_id": "fake/echo"}
        )
        drain_until(ws, "chat.done")
    # the second run's prompt: user, assistant (text only, no reasoning), user
    roles = [m["role"] for m in provider.last_prompt]
    assert roles == ["user", "assistant", "user"]
    assert all("думаю" not in m["content"] for m in provider.last_prompt)


def test_unknown_model_is_rejected(hub):
    register_fake(hub)
    conv = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
    r = hub.post(f"/v1/conversations/{conv}/messages", headers=auth(hub), json={"content": "hi", "model_id": "nope/x"})
    assert r.status_code == 409


def test_bad_effort_and_missing_conversation(hub):
    register_fake(hub)
    conv = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
    assert (
        hub.post(
            f"/v1/conversations/{conv}/messages",
            headers=auth(hub),
            json={"content": "hi", "model_id": "fake/echo", "effort": "turbo"},
        ).status_code
        == 422
    )
    assert (
        hub.post(
            "/v1/conversations/ghost/messages", headers=auth(hub), json={"content": "hi", "model_id": "fake/echo"}
        ).status_code
        == 404
    )


def test_cancel_saves_partial_answer(hub):
    # block=True: after two deltas the stream parks until cancel, so the cancel deterministically lands
    # mid-run rather than racing a fast stream to its natural end
    register_fake(hub, [StreamEvent("content", "часть 1 "), StreamEvent("content", "часть 2 ")], block=True)
    conv = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(
            f"/v1/conversations/{conv}/messages", headers=auth(hub), json={"content": "go", "model_id": "fake/echo"}
        )
        for _ in range(200):
            if ws.receive_json().get("type") == "chat.delta":
                break
        assert hub.post(f"/v1/conversations/{conv}/cancel", headers=auth(hub)).json()["cancelled"] is True
        done = drain_until(ws, "chat.done")[-1]
        assert done["payload"]["cancelled"] is True
    saved = hub.get(f"/v1/conversations/{conv}", headers=auth(hub)).json()["messages"]
    assert saved[-1]["role"] == "assistant"  # the partial answer is kept
    text = next(b["text"] for b in saved[-1]["content"] if b["type"] == "text")
    assert text == "часть 1 часть 2 "


def test_delete_conversation(hub):
    register_fake(hub)
    conv = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
    assert hub.delete(f"/v1/conversations/{conv}", headers=auth(hub)).status_code == 204
    assert hub.get(f"/v1/conversations/{conv}", headers=auth(hub)).status_code == 404
    assert hub.delete(f"/v1/conversations/{conv}", headers=auth(hub)).status_code == 404


def test_a_deleted_chats_words_leave_the_events_too(hub):
    """The «Чаты» audit, Ч7: every message of a chat is also written whole into the events (`chat.message`), which
    are kept for good - so a chat the person deleted stayed in hub.db word for word, and in «Лента». Deleting a chat
    takes the events that name it too; another chat's stay, and so does the count of what was spent."""
    register_fake(hub)
    kept = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
    gone = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()
        send(hub, kept, "вопрос, который остаётся")
        drain_until(ws, "chat.done")
        send(hub, gone, "тайна удалённого чата")
        drain_until(ws, "chat.done")

    def stored(conn):
        return [(r["type"], r["payload"]) for r in conn.execute("SELECT type, payload FROM events ORDER BY id")]

    before = hub.app.state.db.call(stored)
    assert any("тайна удалённого чата" in payload for _, payload in before)
    assert hub.delete(f"/v1/conversations/{gone}", headers=auth(hub)).status_code == 204
    after = hub.app.state.db.call(stored)
    assert not [kind for kind, payload in after if gone in payload or "тайна удалённого чата" in payload]
    assert [kind for kind, payload in after if kept in payload] == [kind for kind, payload in before if kept in payload]
    assert "тайна удалённого чата" not in hub.get("/v1/feed", headers=auth(hub)).text
    assert hub.get("/v1/usage", headers=auth(hub)).json()["requests"] == 2  # the spending is counted as before


def test_a_deleted_chats_words_leave_the_database_file_too(hub):
    """The small leftovers, Х8 (C2): deleted rows stayed in the free pages of hub.db and in its journal (WAL) until
    something wrote over them - the deleted chat's words could be read from the file. The hub writes zeros over what
    it deletes and empties the journal after a chat is deleted. The real database file, read as bytes."""
    register_fake(hub)
    gone = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
    secret = "SECRET-of-the-deleted-chat-7731"
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()
        send(hub, gone, " ".join([secret] * 200))  # a page's worth and more
        drain_until(ws, "chat.done")
    path = hub.app.state.db.path
    assert hub.delete(f"/v1/conversations/{gone}", headers=auth(hub)).status_code == 204
    files = [p for p in (path, path.with_name(path.name + "-wal")) if p.exists()]
    assert not [p.name for p in files if secret.encode() in p.read_bytes()]  # the old code: hub.db and its journal


def test_a_chats_read_says_the_error_its_last_answer_ended_with(hub):
    """The «Чаты» audit, Ч2: the hub keeps an answer's error as an event only, so a chat read after it - opened
    later, or read anew - had a question with nothing under it and no word of why. The chat's read says the error
    its last answer ended with, until something is stored in the chat after it; another chat's read says none."""
    priced = [Model("fake/echo", "fake", "echo", "Echo", "cloud", {}, {"input": 1.0, "output": 2.0})]
    refused = StreamEvent(
        "end", usage={"input_tokens": 10, "output_tokens": 4}, stop_reason="refusal", refusal="Claude declined this."
    )
    provider = register_fake(hub, end=refused, models=priced)
    conv = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
    other = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]

    def read(cid):
        return hub.get(f"/v1/conversations/{cid}", headers=auth(hub)).json()

    assert read(conv)["error"] is None
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()
        send(hub, conv, "что-то")
        drain_until(ws, "chat.error")
        wait_free(hub, conv)
        said = read(conv)["error"]
        assert (said["detail"], said["refusal"]) == ("Claude declined this.", True)
        assert said["cost_usd"] == pytest.approx((10 * 1.0 + 4 * 2.0) / 1e6)
        assert read(other)["error"] is None
        provider.end = StreamEvent("end", usage={"input_tokens": 5, "output_tokens": 3})
        send(hub, conv, "ещё раз")  # answered: the error is the past
        drain_until(ws, "chat.done")
    wait_free(hub, conv)
    assert [m["role"] for m in read(conv)["messages"]] == ["user", "user", "assistant"]
    assert read(conv)["error"] is None


def wait_free(hub, conv, seconds=10.0):
    """Till the hub no longer counts the chat as answering (its events come a moment before that)."""
    import time

    until = time.monotonic() + seconds
    while conv in hub.get("/v1/conversations", headers=auth(hub)).json()["busy"]:
        assert time.monotonic() < until, "the chat is still answering"
        time.sleep(0.01)


def test_usage_endpoint_counts_the_run(hub):
    register_fake(hub)
    conv = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(
            f"/v1/conversations/{conv}/messages", headers=auth(hub), json={"content": "hi", "model_id": "fake/echo"}
        )
        drain_until(ws, "chat.done")
    totals = hub.get("/v1/usage", headers=auth(hub)).json()
    assert totals["requests"] == 1
    assert totals["total_output_tokens"] == 3
    assert totals["total_cost_usd"] == 0.0


def send(hub, conv, text, model_id="fake/echo"):
    body = {"content": text, "model_id": model_id}
    return hub.post(f"/v1/conversations/{conv}/messages", headers=auth(hub), json=body)


def test_provider_raw_is_stored_and_replayed_to_its_provider(hub):
    raw = {"content": [{"type": "thinking", "thinking": "t", "signature": "s"}, {"type": "text", "text": "Привет"}]}
    end = StreamEvent("end", usage={"input_tokens": 5, "output_tokens": 3}, stop_reason="end_turn", raw=raw)
    provider = register_fake(hub, end=end)
    conv = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()
        send(hub, conv, "раз")
        assert drain_until(ws, "chat.done")[-1]["payload"]["stop_reason"] == "end_turn"
        send(hub, conv, "два")
        drain_until(ws, "chat.done")
    assistant_turn = provider.last_prompt[1]
    assert assistant_turn["role"] == "assistant"
    assert assistant_turn["provider"] == "fake"
    assert assistant_turn["provider_raw"] == raw  # exactly as the provider returned it (D7, D14)
    saved = hub.get(f"/v1/conversations/{conv}", headers=auth(hub)).json()["messages"]
    assert "provider_raw" not in saved[1]  # clients get the hub's own blocks


def _wire(prompt, service, provider="fake"):
    """What a cloud adapter would send for `prompt`, by its own wire function (no network): the calls in it left
    with no result after them - what the service refuses («tool_use ids were found without tool_result blocks») -
    and all of it as one string."""
    import json

    from hub.gateway import anthropic_provider, gemini_provider, openai_responses

    if service == "claude":
        sent = anthropic_provider.to_wire(prompt, provider)
        blocks = [(t["role"], b) for t in sent[1] if t["role"] != "system" for b in t["content"]]
        asked = [b["id"] for role, b in blocks if b["type"] == "tool_use"]
        told = [b["tool_use_id"] for role, b in blocks if b["type"] == "tool_result"]
    elif service == "gemini":
        sent = gemini_provider.to_wire(prompt, provider)
        parts = [p for t in sent[1] for p in t["parts"]]
        asked = [p["functionCall"].get("id") for p in parts if "functionCall" in p]
        told = [p["functionResponse"].get("id") for p in parts if "functionResponse" in p]
    else:
        sent = openai_responses.to_input(prompt, provider)
        asked = [i["call_id"] for i in sent[1] if i.get("type") == "function_call"]
        told = [i["call_id"] for i in sent[1] if i.get("type") == "function_call_output"]
    return sorted(set(asked) - set(told)), json.dumps(sent, ensure_ascii=False)


def test_a_stop_during_a_tool_call_does_not_leave_the_call_in_the_next_request(hub):
    """The «Чаты» audit, Ч1: Claude wrote some text and began a tool call, the person pressed «Стоп». The hub dropped
    the answer's calls but stored the service's own blocks with the call in them; the next request replayed that
    `tool_use` with no result after it, and the service refused every later message of the chat. The same answer of
    Gemini and of OpenAI Responses. A chat stored that way before the fix is healed as its request is put together."""
    call = {"id": "toolu_1", "name": "write_file", "input": {"path": "a.txt"}}
    raws = {
        "claude": {"content": [{"type": "text", "text": "Сейчас запишу. "}, {"type": "tool_use", **call}]},
        "gemini": {"content": {"role": "model", "parts": [
            {"text": "Сейчас запишу. "}, {"functionCall": {"id": "toolu_1", "name": "write_file", "args": {}}}]}},
        "openai": {"output": [
            {"type": "reasoning", "id": "rs_1", "encrypted_content": "x"},
            {"type": "function_call", "call_id": "toolu_1", "name": "write_file", "arguments": "{}"}]},
    }  # fmt: skip
    for name, raw in raws.items():
        end = StreamEvent("end", usage={"input_tokens": 5, "output_tokens": 3}, raw=raw, tool_calls=[call])
        provider = register_fake(hub, [StreamEvent("content", "Сейчас запишу. ")], block=True, end=end)
        conv = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
        with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
            ws.receive_json()
            send(hub, conv, "запиши файл")
            for _ in range(200):
                if ws.receive_json().get("type") == "chat.delta":
                    break
            assert hub.post(f"/v1/conversations/{conv}/cancel", headers=auth(hub)).json()["cancelled"] is True
            assert drain_until(ws, "chat.done")[-1]["payload"]["cancelled"] is True
            provider.block, provider.end = False, StreamEvent("end", usage={"input_tokens": 5, "output_tokens": 3})
            send(hub, conv, "дальше")
            drain_until(ws, "chat.done")
        saved = hub.get(f"/v1/conversations/{conv}", headers=auth(hub)).json()["messages"]
        assert [b["type"] for b in saved[1]["content"]] == ["text"], name  # the call was not run and is not kept
        assert [m["role"] for m in provider.last_prompt] == ["user", "assistant", "user"], name
        assert provider.last_prompt[1]["content"] == "Сейчас запишу. ", name
        assert _wire(provider.last_prompt, name)[0] == [], name

    # a chat stored by the old hub: the answer has no calls of its own, its raw blocks still hold one
    from hub import store
    from hub.gateway.base import text_block

    for name, raw in raws.items():
        conv = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]

        def old(conn, conv=conv, raw=raw):
            store.add_message(conn, conv, "user", [text_block("запиши файл")])
            store.add_message(conn, conv, "assistant", [text_block("Сейчас запишу. ")], model_id="fake/echo",
                              provider_raw=raw)  # fmt: skip

        hub.app.state.db.call(old)
        with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
            ws.receive_json()
            send(hub, conv, "дальше")
            drain_until(ws, "chat.done")
        unanswered, sent = _wire(provider.last_prompt, name)
        assert unanswered == [], name
        assert "Сейчас запишу." in sent, (name, sent)  # its text still goes back


OPENAI_REASONING = {"type": "reasoning", "id": "rs_1", "encrypted_content": "gAAAA-opaque", "summary": []}


class Responses:
    """OpenAI's Responses API on 127.0.0.1: its one model «gpt-5.5». The first answer finishes its reasoning item,
    writes a piece of text and goes on with nothing but SSE comments until the hub lets the connection go (a stopped
    answer: OpenAI's own items of it are only the finished reasoning); later answers end properly. Each request's
    body is kept (`bodies`)."""

    TEXT = "Сейчас подумаю над этим. "

    def __init__(self):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        self.bodies: list[dict] = []
        api = self

        def event(kind: str, **fields) -> bytes:
            return f"event: {kind}\ndata: {json.dumps({'type': kind, **fields})}\n\n".encode()

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"  # the end of a stream is the closed connection

            def log_message(self, *_args) -> None:
                pass

            def do_GET(self) -> None:
                data = json.dumps({"object": "list", "data": [{"id": "gpt-5.5"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self) -> None:
                api.bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                if len(api.bodies) > 1:
                    done = {"status": "completed", "usage": {"input_tokens": 5, "output_tokens": 2}}
                    self.wfile.write(event("response.output_text.delta", delta="Да.") +
                                     event("response.completed", response=done))  # fmt: skip
                    return
                self.wfile.write(event("response.output_item.done", item=OPENAI_REASONING) +
                                 event("response.output_text.delta", delta=Responses.TEXT))  # fmt: skip
                try:
                    for _ in range(400):  # until the hub closes the connection (a stop), 20 s at most
                        self.wfile.write(b": keep-alive\n\n")
                        self.wfile.flush()
                        threading.Event().wait(0.05)
                except OSError:
                    pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def test_a_stopped_responses_answer_goes_back_as_the_text_it_wrote(hub):
    """The «Чаты» audit, C4: OpenAI's answer was stopped as it wrote. The adapter's end still carried its own items
    - only the finished ones, the reasoning - the hub stored them as the answer's blocks, and the next request sent
    them back instead of the answer's text: the model never saw what it had written."""
    from hub.gateway.openai_responses import OpenAIProvider

    api = Responses()
    try:
        hub.app.state.gateway.register(OpenAIProvider(lambda: "sk-test-openai-123456", name="oai", api=api.url))
        hub.portal.call(hub.app.state.gateway.sync_catalog)
        conv = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
        with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
            ws.receive_json()
            assert send(hub, conv, "подумай", "oai/gpt-5.5").status_code == 202
            for _ in range(200):
                if ws.receive_json().get("type") == "chat.delta":
                    break
            assert hub.post(f"/v1/conversations/{conv}/cancel", headers=auth(hub)).json()["cancelled"] is True
            assert drain_until(ws, "chat.done")[-1]["payload"]["cancelled"] is True
            send(hub, conv, "дальше", "oai/gpt-5.5")
            drain_until(ws, "chat.done")
    finally:
        api.close()
    assert len(api.bodies) == 2
    sent = api.bodies[1]["input"]
    assert {"role": "assistant", "content": Responses.TEXT} in sent, sent  # what it wrote goes back to it
    assert OPENAI_REASONING not in sent


def test_refusal_records_its_cost_but_not_a_message(hub):
    priced = [Model("fake/echo", "fake", "echo", "Echo", "cloud", {}, {"input": 1.0, "output": 2.0})]
    end = StreamEvent(
        "end", usage={"input_tokens": 10, "output_tokens": 4}, stop_reason="refusal", refusal="Claude declined this."
    )
    register_fake(hub, end=end, models=priced)
    conv = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()
        send(hub, conv, "что-то")
        error = drain_until(ws, "chat.error")[-1]["payload"]
    assert error["refusal"] is True
    assert error["detail"] == "Claude declined this."
    assert error["cost_usd"] == pytest.approx((10 * 1.0 + 4 * 2.0) / 1e6)
    saved = hub.get(f"/v1/conversations/{conv}", headers=auth(hub)).json()["messages"]
    assert [m["role"] for m in saved] == ["user"]  # the refused turn does not join the history
    totals = hub.get("/v1/usage", headers=auth(hub)).json()
    assert (totals["requests"], totals["total_output_tokens"]) == (1, 4)  # ...but the money is counted


def test_models_a_provider_stops_listing_are_disabled(hub):
    provider = register_fake(hub)
    provider.models = []
    hub.post("/v1/models/sync", headers=auth(hub))
    ids = {m["id"] for m in hub.get("/v1/models", headers=auth(hub)).json()["models"]}
    assert "fake/echo" not in ids
    conv = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
    r = send(hub, conv, "hi")
    assert r.status_code == 409
    assert "сейчас недоступна" in r.json()["detail"]


def test_first_message_names_the_chat_and_patch_renames_it(hub):
    register_fake(hub)
    conv = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
    long_text = "Как   устроен\nхаб " + "очень " * 20
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()
        send(hub, conv, long_text)
        titled = drain_until(ws, "chat.titled")[-1]["payload"]
        drain_until(ws, "chat.done")
        send(hub, conv, "второе сообщение")
        drain_until(ws, "chat.done")
    assert titled["title"].startswith("Как устроен хаб очень")
    assert len(titled["title"]) <= 60 and titled["title"].endswith("…")
    body = hub.get(f"/v1/conversations/{conv}", headers=auth(hub)).json()
    assert body["title"] == titled["title"]  # the second message did not rename it
    renamed = hub.patch(f"/v1/conversations/{conv}", headers=auth(hub), json={"title": "  Хаб  "})
    assert renamed.json()["title"] == "Хаб"
    assert hub.get("/v1/conversations", headers=auth(hub)).json()["conversations"][0]["title"] == "Хаб"
    assert hub.patch("/v1/conversations/ghost", headers=auth(hub), json={"title": "x"}).status_code == 404


def test_history_carries_each_answers_usage_and_stats(hub):
    register_fake(hub)
    conv = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()
        send(hub, conv, "hi")
        drain_until(ws, "chat.done")
    user, assistant = hub.get(f"/v1/conversations/{conv}", headers=auth(hub)).json()["messages"]
    assert user["usage"] is None
    assert assistant["usage"]["output_tokens"] == 3
    assert assistant["usage"]["stats"]["tok_s"] == 50.0
    assert assistant["usage"]["stats"]["think_s"] >= 0  # the fake model reasoned before answering
    assert assistant["usage"]["cancelled"] is False
    totals = hub.get("/v1/usage", headers=auth(hub)).json()
    assert totals["today_requests"] == 1


def test_a_stop_while_the_person_is_asked_ends_even_when_the_asks_cancel_was_lost(hub, monkeypatch):
    """ВО89: «Стоп» while a run waits for the person's «да» cancelled the question once and waited for its end. A
    cancel can be lost (anyio now and then takes one for its own, one of 6000), and then the run waited for ever. It is
    said again now until the question has ended, and one that still goes on after a time is left behind. The question
    here is the real queue's, deaf to its first cancel as that one was: it asks on."""
    from hub.chat import NOT_RUN

    monkeypatch.setattr("hub.cancelling.AGAIN_S", 0.05, raising=False)
    conv = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
    chat, lost = hub.app.state.chat, []
    real_ask = chat.approvals.ask

    async def deaf_once(*args, **kwargs):
        try:
            return await real_ask(*args, **kwargs)
        except asyncio.CancelledError:
            lost.append(True)  # taken for anyio's own: the question goes on
        while True:
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                if len(lost) >= 1:
                    raise
                lost.append(True)

    monkeypatch.setattr(chat.approvals, "ask", deaf_once)

    async def stopped() -> tuple[bool, object]:
        cancel = asyncio.Event()
        args = {"url": "https://example.org/"}
        deciding = asyncio.create_task(chat._decision(conv, "web_fetch", args, None, cancel))
        async with asyncio.timeout(5):
            while not await chat.approvals.open_of(conv):  # the question is in the queue: the person is asked
                await asyncio.sleep(0.02)
        cancel.set()
        done, _ = await asyncio.wait({deciding}, timeout=2)
        if not done:  # the run still waits: the question is told once more, so that nothing is left behind
            deciding.cancel()
            await asyncio.wait({deciding}, timeout=5)
        return bool(done), deciding.result() if done else None

    done, said = hub.portal.call(stopped)
    assert done, "the run waits for a question that goes on: its cancel was lost"
    assert said == NOT_RUN and lost == [True]
    assert not hub.portal.call(chat.approvals.open_of, conv)  # the request closed unanswered


def test_a_stop_while_an_agent_asks_the_person_ends_even_when_the_asks_cancel_was_lost(hub, monkeypatch):
    """ВО89, the third place: an autonomous run's own question to the person - its plan, a step, personal data to
    keep - was cancelled once on «Стоп» and waited for, as the chat's was. The run's question is the real queue's,
    deaf to its first cancel: the run ends all the same."""
    from hub.autonomous import AutonomyError

    monkeypatch.setattr("hub.cancelling.AGAIN_S", 0.05, raising=False)
    conv = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
    approvals, lost = hub.app.state.approvals, []
    real_ask = approvals.ask

    async def deaf_once(*args, **kwargs):
        try:
            return await real_ask(*args, **kwargs)
        except asyncio.CancelledError:
            lost.append(True)  # taken for anyio's own: the question goes on
        while True:
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                if len(lost) >= 1:
                    raise
                lost.append(True)

    monkeypatch.setattr(approvals, "ask", deaf_once)

    async def stopped() -> tuple[bool, str]:
        cancel = asyncio.Event()
        fact = {"fact": "мой номер телефона", "about": "я"}
        asking = asyncio.create_task(hub.app.state.autonomy._ask_approval(conv, "remember", fact, cancel, cover=False))
        async with asyncio.timeout(5):
            while not await approvals.open_of(conv):  # the question is in the queue: the person is asked
                await asyncio.sleep(0.02)
        cancel.set()
        done, _ = await asyncio.wait({asking}, timeout=2)
        if not done:  # the run still waits: told once more, so that nothing is left behind
            asking.cancel()
            await asyncio.wait({asking}, timeout=5)
        error = asking.exception() if done else None
        return bool(done), str(error) if isinstance(error, AutonomyError) else repr(error)

    done, said = hub.portal.call(stopped)
    assert done, "the run waits for a question that goes on: its cancel was lost"  # the old code: it waited
    assert said == "not done: the run was stopped while waiting for the user" and lost == [True]
    assert not hub.portal.call(approvals.open_of, conv)  # the request closed unanswered


def test_a_stopped_question_is_closed_even_when_its_close_takes_its_time(hub, monkeypatch):
    """ВО89, what the cancel said again cut: «Стоп» while the person is asked cancels the question again every
    AGAIN_S until it has ended - and the question's own close of its card, under way on the first cancel, was cut by
    the second: the card stayed «pending», its row never closed. The close here waits 1.5 s before it writes; it is
    finished all the same now, and the run is not held by it."""
    monkeypatch.setattr("hub.cancelling.AGAIN_S", 0.05, raising=False)
    conv = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
    chat = hub.app.state.chat
    approvals = chat.approvals
    real_close = approvals._close

    async def slow_close(*args, **kwargs):
        await asyncio.sleep(1.5)
        return await real_close(*args, **kwargs)

    monkeypatch.setattr(approvals, "_close", slow_close)

    async def stopped() -> bool:
        cancel = asyncio.Event()
        args = {"url": "https://example.org/"}
        deciding = asyncio.create_task(chat._decision(conv, "web_fetch", args, None, cancel))
        async with asyncio.timeout(5):
            while not await approvals.open_of(conv):  # the question is in the queue: the person is asked
                await asyncio.sleep(0.02)
        cancel.set()
        done, _ = await asyncio.wait({deciding}, timeout=1.0)
        return bool(done)

    assert hub.portal.call(stopped), "the run waits for the question's close"
    deadline = time.monotonic() + 5
    while hub.portal.call(approvals.open_of, conv):  # the old code: «pending» for good
        assert time.monotonic() < deadline, "the stopped question's card stays open"
        time.sleep(0.05)


def test_a_question_of_a_turn_that_was_cancelled_is_not_left_open(hub):
    """ВО89: a question to the person (`ask_user`) closed only when its «Стоп» came as the stop's event; the turn's
    task cancelled instead - the hub stopping, a stop said again - left the question «pending» in the database, and
    the window showed it to answer when nobody waited for the answer."""
    from hub import cancelling

    conv = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
    autonomy = hub.app.state.autonomy

    def statuses(conn):
        return [r[0] for r in conn.execute("SELECT status FROM run_questions WHERE conversation_id = ?", (conv,))]

    async def cut() -> bool:
        asking = asyncio.create_task(autonomy.ask_question(conv, "Какой файл?", None, asyncio.Event()))
        async with asyncio.timeout(5):
            while await hub.app.state.db.acall(statuses) != ["pending"]:
                await asyncio.sleep(0.02)
        return await cancelling.ended(asking, limit_s=5)

    assert hub.portal.call(cut)
    assert hub.app.state.db.call(statuses) == ["expired"]  # the old code: «pending»


def _chats(hub):
    return hub.get("/v1/conversations", headers=auth(hub)).json()["conversations"]


def test_a_renamed_chat_stays_in_its_place(hub):
    """Ч60 (the «Чаты» audit of 2026-12-14): a new name put the chat on the top of the list, as a new message does."""
    register_fake(hub)
    first, second = (hub.post("/v1/conversations", headers=auth(hub), json={"title": t}).json()["id"] for t in "аб")
    for conv in (first, second):
        send(hub, conv, "привет")
        wait_free(hub, conv)
    assert [c["id"] for c in _chats(hub)] == [second, first]
    renamed = hub.patch(f"/v1/conversations/{first}", headers=auth(hub), json={"title": "Другое"})
    assert renamed.status_code == 200
    assert [(c["id"], c["title"]) for c in _chats(hub)] == [
        (second, "б"),
        (first, "Другое"),
    ]  # the old code: first on top


def test_half_an_emoji_in_a_message_or_a_title_is_no_error_of_the_hub(hub):
    """Ч70: an emoji cut in two by a paste is a half of a pair UTF-8 cannot say: the hub answered 500."""
    register_fake(hub)
    half = json.dumps({"title": "Кот \ud83d"})  # as the window's own JSON says it
    kind = {**auth(hub), "Content-Type": "application/json"}
    made = hub.post("/v1/conversations", headers=kind, content=half)
    assert made.status_code == 201, made.text
    conv = made.json()["id"]
    said = json.dumps({"content": "Смотри \ud83d и \ud83d\ude3a", "model_id": "fake/echo"})
    sent = hub.post(f"/v1/conversations/{conv}/messages", headers=kind, content=said)
    assert sent.status_code == 202, sent.text
    wait_free(hub, conv)
    messages = hub.get(f"/v1/conversations/{conv}", headers=auth(hub)).json()["messages"]
    assert messages[0]["content"][0]["text"] == "Смотри ? и \U0001f63a"  # the whole one stays


def test_a_deleted_chat_goes_whole_or_not_at_all_and_its_files_with_it(hub):
    """Ч71: the chat and the events that hold its words went one after the other - a hub stopped between them left the
    words for good; and the pictures sent in it lay on the disk for ninety days more."""
    register_fake(hub)
    blobs = hub.app.state.chat.blobs
    mine, shared = "a" * 64, "b" * 64

    def chat_with(*names):
        conv = hub.post("/v1/conversations", headers=auth(hub), json={"title": "т"}).json()["id"]
        blocks = [{"type": "image", "name": "p.png", "media_type": "image/png", "blob": n} for n in names]
        hub.app.state.db.call(lambda c: store.add_message(c, conv, "user", blocks))
        return conv

    blobs.mkdir(parents=True, exist_ok=True)
    for name in (mine, shared):
        (blobs / name).write_bytes(b"x")
    conv, other = chat_with(mine, shared), chat_with(shared)
    copies = blobs.parent / "attachments" / conv / "1"
    copies.mkdir(parents=True)
    (copies / "p.png").write_bytes(b"x")

    def broken(conn):
        conn.execute("CREATE TEMP TRIGGER no BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT, 'stopped'); END")
        with pytest.raises(sqlite3.Error):
            store.delete_conversation(conn, conv)
        conn.execute("DROP TRIGGER no")
        return store.conversation_exists(conn, conv)

    send(hub, conv, "слова чата")
    wait_free(hub, conv)
    assert hub.app.state.db.call(broken)  # the old code: the chat gone, its words in the events
    assert hub.delete(f"/v1/conversations/{conv}", headers=auth(hub)).status_code == 204
    assert not (blobs / mine).exists() and not copies.parent.exists()
    assert (blobs / shared).exists()  # another chat's too
    assert hub.delete(f"/v1/conversations/{other}", headers=auth(hub)).status_code == 204
    assert not (blobs / shared).exists()


def test_a_client_back_after_a_long_while_gets_every_event(hub):
    """Ч72: past five thousand missed events the rest were left out with no word."""

    def many(conn):
        conn.executemany("INSERT INTO events (ts, type, payload) VALUES ('2026-12-14T00:00:00.000Z', 'note.x', ?)",
                         [(json.dumps({"n": n}),) for n in range(5200)])  # fmt: skip

    hub.app.state.db.call(many)
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()
        ws.send_json({"op": "subscribe", "topics": ["note.*"], "since": 0})
        got = []
        while (event := ws.receive_json())["type"] != "hub.subscribed":
            got.append(event["payload"]["n"])
    assert got == list(range(5200))


def test_a_models_new_name_reaches_the_messages(hub):
    """Ч79: a message is never edited, and the rule refused a model's new id (36.1) too: the rename stopped midway."""
    register_fake(hub)
    conv = hub.post("/v1/conversations", headers=auth(hub), json={"title": "т"}).json()["id"]
    send(hub, conv, "привет")
    wait_free(hub, conv)
    db = hub.app.state.db
    db.call(lambda c: store.rename_model_references(c, "fake/echo", "fake/new"))
    assert hub.get(f"/v1/conversations/{conv}", headers=auth(hub)).json()["messages"][-1]["model_id"] == "fake/new"
    with pytest.raises(sqlite3.Error, match="append-only"):
        db.call(lambda c: c.execute("UPDATE messages SET content = '[]' WHERE conversation_id = ?", (conv,)))


def test_a_read_in_the_middle_of_an_answer_says_what_has_been_written(hub):
    """Ч63: a window opened while a chat answered had only what came after: the hub kept the beginning and gave no
    way to it. Each piece says its place in the answer, so the read and the pieces after it join with no word twice."""
    register_fake(hub, block=True)
    conv = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]

    def writing():
        return hub.get(f"/v1/conversations/{conv}", headers=auth(hub)).json()["writing"]

    assert writing() is None
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()
        send(hub, conv, "привет")
        pieces = []
        while len(pieces) < 3:
            if (event := ws.receive_json())["type"] == "chat.delta":
                pieces.append((event["payload"]["kind"], event["payload"]["at"], event["payload"]["text"]))
    assert pieces == [("reasoning", 0, "дай подумаю"), ("content", 0, "Привет"), ("content", 6, ", мир")]
    assert writing() == {"model_id": "fake/echo", "text": "Привет, мир", "reasoning": "дай подумаю"}
    hub.post(f"/v1/conversations/{conv}/cancel", headers=auth(hub))
    wait_free(hub, conv)
    assert writing() is None


class Cloudy(FakeProvider):
    """A cloud model's provider; it counts who asked it."""

    name = "cloudy"
    locality = "cloud"

    def __init__(self):
        super().__init__(default_script(), models=[Model("cloudy/big", "cloudy", "big", "Big", "cloud", {}, {})])
        self.asked = 0

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
        self.asked += 1
        async for event in super().stream_chat(model_ref, messages, effort, cancel, tools):
            yield event


class Falling(FakeProvider):
    """A local model that fails at once: the chat looks for its spare."""

    name = "falling"
    locality = "local"

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
        raise ProviderError("локальная модель упала")
        yield  # an async generator, as the others


def error_of(ws, limit=200) -> str:
    for _ in range(limit):
        message = ws.receive_json()
        assert message.get("type") != "chat.done", "answered"
        if message.get("type") == "chat.error":
            return message["payload"]["detail"]
    raise AssertionError("no chat.error")


def test_only_local_models_lets_no_request_go_to_a_cloud_model(hub):
    """67.0, «Только локальные модели» (the shared decision О1): with it on, a cloud model is asked by no one - not in
    a chat, not as the spare when the local model fails, not by the judge, not by a program over the hub's OpenAI-like
    address - and the refusal says why; local models answer as before; off again, the cloud answers. Kept by the hub
    and read at its start. Before 67.0 the hub had no such switch."""
    from hub.judge import JudgeError, parse

    cloudy = Cloudy()
    hub.app.state.gateway.register(cloudy)
    hub.app.state.gateway.register(Falling([], models=[Model("falling/small", "falling", "small", "Small", "local",
                                                             {}, {})]))  # fmt: skip
    register_fake(hub)  # fake/echo, local; the catalog synced with all three
    said = "Включено «Только локальные модели»: облачная модель cloudy/big не используется"
    assert hub.get("/v1/privacy", headers=auth(hub)).json() == {"local_only": False}
    on = hub.put("/v1/privacy", headers=auth(hub), json={"local_only": True})
    assert on.status_code == 200 and on.json() == {"local_only": True}
    assert hub.app.state.db.call(privacy.saved) is True  # the next start begins with it on
    conv = hub.post("/v1/conversations", headers=auth(hub), json={}).json()["id"]
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()

        def ask(model_id, text="привет"):
            posted = hub.post(f"/v1/conversations/{conv}/messages", headers=auth(hub),
                              json={"content": text, "model_id": model_id})  # fmt: skip
            assert posted.status_code == 202, posted.text

        ask("cloudy/big")
        assert error_of(ws) == said
        wait_free(hub, conv)
        settings = {"model_id": "", "settings": {"roles": {"fallback": "cloudy/big"}}}
        assert hub.put("/v1/model_settings", headers=auth(hub), json=settings).status_code == 200
        ask("falling/small")  # the local model fails: the spare is a cloud one - not taken, the model's own error said
        assert error_of(ws) == "локальная модель упала"
        wait_free(hub, conv)
        ask("fake/echo")  # a local model answers as before
        drain_until(ws, "chat.done")
        wait_free(hub, conv)
    judge = hub.app.state.judge
    with pytest.raises(JudgeError, match="Только локальные модели"):
        hub.portal.call(lambda: judge.complete("cloudy/big", "system", "вопрос", parse, conversation_id=None,
                                               meta={"purpose": "judge"}, form="{}"))  # fmt: skip
    outside = hub.post("/v1/openai/chat/completions", headers=auth(hub),
                       json={"model": "cloudy/big", "messages": [{"role": "user", "content": "привет"}]})  # fmt: skip
    assert outside.status_code == 404 and said in outside.text
    assert cloudy.asked == 0  # asked by no one

    assert hub.put("/v1/privacy", headers=auth(hub), json={"local_only": False}).json() == {"local_only": False}
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(f"/v1/conversations/{conv}/messages", headers=auth(hub),
                 json={"content": "снова", "model_id": "cloudy/big"})  # fmt: skip
        drain_until(ws, "chat.done")  # off: the cloud answers
    assert cloudy.asked == 1 and hub.app.state.db.call(privacy.saved) is False
