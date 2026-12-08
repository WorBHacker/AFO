"""The OpenAI-compatible adapter: model listing, SSE parsing, loading/reasoning/content split, cost."""

import asyncio
import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from hub.gateway.base import cost_usd
from hub.gateway.openai_compat import OpenAICompatProvider
from hub.gateway.registry import locality_of


def sse(*chunks: str) -> bytes:
    return "".join(f"data: {c}\n\n" for c in chunks).encode() + b"data: [DONE]\n\n"


async def collect(provider, cancel=None):
    cancel = cancel or asyncio.Event()
    return [e async for e in provider.stream_chat("coder", [{"role": "user", "content": "hi"}], "medium", cancel)]


def provider_with(handler) -> OpenAICompatProvider:
    return OpenAICompatProvider("llama-swap", "http://x", transport=httpx.MockTransport(handler))


class Stalled:
    """llama-swap whose answer stops midway and never goes on - a llama-server that hung, a half-open connection to
    the cloud: its one model, and a chat stream that sends one piece and then holds the connection without a word.
    `closed` is set once the hub lets the connection go."""

    PIECE = "Начало ответа"

    def __init__(self):
        self.closed = threading.Event()
        stalled = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"  # the end of a stream is the closed connection

            def log_message(self, *_args) -> None:
                pass

            def do_GET(self) -> None:
                data = json.dumps({"data": [{"id": "coder"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self) -> None:
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                piece = {"choices": [{"delta": {"content": Stalled.PIECE}}]}
                self.wfile.write(f"data: {json.dumps(piece)}\n\n".encode())
                self.wfile.flush()
                try:  # not a word more: only the hub closing the connection ends this
                    while self.connection.recv(1024):
                        pass
                except OSError:
                    pass
                stalled.closed.set()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def stalled():
    server = Stalled()
    yield server
    server.close()


class BrokeOff:
    """llama-swap stopping the model midway because its config changed: as the stand's real llama-swap did it
    (2026-11-30, portion 8 step 3) - the answer's first piece, then the stream closes cleanly, no [DONE], no
    finish_reason. With `whole`, the same piece ends properly. Its one model is «coder». Each request's body is kept
    (`bodies`); with `no_prefill`, a request ending with an assistant turn is refused, as a server that takes no answer
    to go on from (portion 9, step 6). `fail`: that many next requests are answered 500 (a model that did not
    start). `as_is`: the piece's text goes unescaped, as llama.cpp writes it. `torn`: the connection breaks after
    the piece - a chunked answer left without its end, as a network that dropped: an error to the reader, not a clean
    close. `error_after`: the service's error comes after the piece, in the stream (OpenRouter's way); `stall`: after
    the piece not a word more, until the reader lets the connection go (`released` is set then)."""

    PIECE = "При"
    FAILED = "Provider returned error: upstream overloaded"

    def __init__(self):
        self.whole = False
        self.piece = BrokeOff.PIECE
        self.no_prefill = False
        self.fail = 0
        self.as_is = False
        self.torn = False
        self.error_after = False
        self.stall = False
        self.released = threading.Event()
        self.bodies: list[dict] = []
        broke = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"  # the end of a stream is the closed connection

            def log_message(self, *_args) -> None:
                pass

            def do_GET(self) -> None:
                data = json.dumps({"data": [{"id": "coder"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                broke.bodies.append(body)
                refused = broke.no_prefill and body["messages"][-1]["role"] == "assistant"
                if refused or broke.fail:
                    said = "Assistant response prefill is not supported" if refused else "the model did not start"
                    broke.fail -= 0 if refused else 1
                    data = json.dumps({"error": {"message": said}}).encode()
                    self.send_response(400 if refused else 500)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                piece = {"choices": [{"index": 0, "delta": {"content": broke.piece}, "finish_reason": None}]}
                if broke.torn:
                    self.protocol_version = "HTTP/1.1"  # a chunked body: its end is the last chunk, which never comes
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    data = f"data: {json.dumps(piece)}\n\n".encode()
                    self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
                    self.wfile.flush()
                    self.close_connection = True
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(f"data: {json.dumps(piece, ensure_ascii=not broke.as_is)}\n\n".encode())
                if broke.whole:
                    end = {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
                    self.wfile.write(f"data: {json.dumps(end)}\n\ndata: [DONE]\n\n".encode())
                if broke.error_after:
                    failed = {"error": {"message": BrokeOff.FAILED, "code": 502}}
                    self.wfile.write(f"data: {json.dumps(failed)}\n\n".encode())
                self.wfile.flush()
                if broke.stall:
                    try:  # not a word more: only the reader closing the connection ends this
                        while self.connection.recv(1024):
                            pass
                    except OSError:
                        pass
                    broke.released.set()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def broke_off():
    server = BrokeOff()
    yield server
    server.close()


SEPARATORS = "Первая строка\u2028вторая\u2029третья\u0085и конец"  # line ends to Python and httpx, text to JSON


def test_a_line_separator_in_the_answers_text_does_not_break_the_stream(broke_off):
    """The «Чаты» audit, Ч8: llama.cpp writes a model's text unescaped, and U+2028, U+2029 or U+0085 in it cut the
    stream's `data:` line in two for httpx - neither half was JSON, the error was not one the adapter caught, and the
    whole answer ended as «internal error». The stream is cut into lines at the line feed alone. A line that is not
    JSON at all is the provider's failure in words, not an error inside the hub."""
    from hub.gateway.base import ProviderError

    broke_off.whole, broke_off.as_is, broke_off.piece = True, True, SEPARATORS
    events = asyncio.run(collect(OpenAICompatProvider("llama-swap", broke_off.url)))
    assert "".join(e.text for e in events if e.kind == "content") == SEPARATORS
    assert events[-1].kind == "end" and events[-1].stop_reason == "stop"

    def not_json(request):
        return httpx.Response(200, content=b'data: {"choices": [{"delta": {"content": "a"}}]}\n\ndata: {oops\n\n')

    with pytest.raises(ProviderError, match="could not be read"):
        asyncio.run(collect(provider_with(not_json)))

    def not_an_object(request):
        return httpx.Response(200, content=sse('["a list"]', '"a text"', '{"choices": [{"delta": {"content": "b"}}]}'))

    events = asyncio.run(collect(provider_with(not_an_object)))
    assert [e.text for e in events if e.kind == "content"] == ["b"]  # was: AttributeError, «internal error»


def test_list_models_maps_fields():
    def handler(request):
        return httpx.Response(
            200,
            json={"data": [{"id": "coder", "name": "Coder", "meta": {"vision": True, "context": 65536}}]},
        )

    models = asyncio.run(provider_with(handler).list_models())
    assert len(models) == 1
    m = models[0]
    assert (m.id, m.provider, m.model_ref, m.locality) == ("llama-swap/coder", "llama-swap", "coder", "local")
    assert m.capabilities["vision"] is True
    assert m.prices == {}


def test_a_picture_model_is_no_chat_model():
    """29.3 (D55): llama-swap lists sd-server's models with the chat models; a chat cannot talk to them."""

    def handler(request):
        return httpx.Response(200, json={"data": [
            {"id": "coder", "name": "Coder", "meta": {"llamaswap": {"engine": "llama.cpp"}}},
            {"id": "flux2-klein-4b", "name": "FLUX.2 klein", "meta": {"llamaswap": {"engine": "stable-diffusion.cpp"}}},
        ]})  # fmt: skip

    assert [m.model_ref for m in asyncio.run(provider_with(handler).list_models())] == ["coder"]


def test_list_models_wraps_errors():
    def handler(request):
        return httpx.Response(503, text="down")

    from hub.gateway.base import ProviderError

    with pytest.raises(ProviderError):
        asyncio.run(provider_with(handler).list_models())


def test_stream_splits_reasoning_and_content_and_ends_with_usage():
    body = sse(
        '{"choices":[{"delta":{"reasoning_content":"think"}}]}',
        '{"choices":[{"delta":{"content":"Hel"}}]}',
        '{"choices":[{"delta":{"content":"lo"}}]}',
        '{"choices":[],"usage":{"prompt_tokens":10,"completion_tokens":2,"prompt_tokens_details":{"cached_tokens":4}}}',
    )

    def handler(request):
        return httpx.Response(200, content=body)

    events = asyncio.run(collect(provider_with(handler)))
    kinds = [(e.kind, e.text) for e in events if e.kind != "end"]
    assert kinds == [("reasoning", "think"), ("content", "Hel"), ("content", "lo")]
    end = events[-1]
    assert end.kind == "end"
    assert end.usage == {"input_tokens": 10, "cached_input_tokens": 4, "output_tokens": 2}


def test_loading_lines_are_separated_from_reasoning():
    body = sse(
        '{"choices":[{"delta":{"reasoning_content":"llama-swap loading model: coder"}}]}',
        '{"choices":[{"delta":{"reasoning_content":"Done! (12s)"}}]}',
        '{"choices":[{"delta":{"content":"ready"}}]}',
        '{"choices":[],"usage":{"prompt_tokens":1,"completion_tokens":1}}',
    )

    def handler(request):
        return httpx.Response(200, content=body)

    events = asyncio.run(collect(provider_with(handler)))
    assert [e.kind for e in events if e.kind == "loading"]  # loading was reported
    assert all(e.kind != "reasoning" for e in events)  # ...and not as reasoning
    assert [e.text for e in events if e.kind == "content"] == ["ready"]


def test_the_loading_banner_in_pieces():
    """llama-swap v267+ (found live 2026-10-28): the banner in pieces of five characters between lines of ━; none of
    it is reasoning, the model's own reasoning after it is; a stream that only looks like the banner's start is not
    lost; the reasoning of a model already loaded starts at once."""
    banner = ["━━━━━", "\n", "llama", "-swap", " load", "ing m", "odel:", " code", "r", "\n", "\n", "Done!", " (0.4",
              "7s)", "\n", "━━━━━", "\n", " ", "\n"]  # fmt: skip
    lines = [json.dumps({"choices": [{"delta": {"reasoning_content": piece}}]}) for piece in banner]
    body = sse(*lines, '{"choices":[{"delta":{"reasoning_content":"I think"}}]}',
               '{"choices":[{"delta":{"content":"ready"}}]}')  # fmt: skip
    events = asyncio.run(collect(provider_with(lambda request: httpx.Response(200, content=body))))
    assert "".join(e.text for e in events if e.kind == "loading") == "".join(banner)
    assert [e.text for e in events if e.kind == "reasoning"] == ["I think"]
    assert [e.text for e in events if e.kind == "content"] == ["ready"]

    for pieces, kinds in (([" ━", "ll"], [("reasoning", " ━ll")]),  # held to the end: let through
                          (["let me", " see"], [("reasoning", "let me"), ("reasoning", " see")])):  # fmt: skip
        body = sse(*[json.dumps({"choices": [{"delta": {"reasoning_content": p}}]}) for p in pieces])
        events = asyncio.run(collect(provider_with(lambda request, body=body: httpx.Response(200, content=body))))
        assert [(e.kind, e.text) for e in events if e.kind != "end"] == kinds


def test_reasoning_a_model_writes_between_its_own_marks_is_reasoning():
    """48.9е: Kimi-VL-A3B-Thinking writes its reasoning into the answer itself, between its marks («◁think▷Хорошо,
    пользователь спрашивает…◁/think▷») - llama.cpp b11899 does not take them apart, and the chat showed it as the
    answer, not folded as «думает». Now what is between the marks at the answer's start is reasoning, the marks in
    pieces too; the usual <think> the same; an answer that only begins like a mark, a mark later in the answer, or one
    after reasoning the server took apart itself - as they are; a mark never closed - reasoning to the end."""

    def run(*deltas: dict) -> tuple[str, str]:
        body = sse(*[json.dumps({"choices": [{"delta": d}]}) for d in deltas])
        events = asyncio.run(collect(provider_with(lambda request: httpx.Response(200, content=body))))
        return ("".join(e.text for e in events if e.kind == "reasoning"),
                "".join(e.text for e in events if e.kind == "content"))  # fmt: skip

    kimi = ["◁thi", "nk▷Хорошо, пользователь", " спрашивает", " о погоде…◁/th", "ink▷", "\n\nПривет!", " Ясно."]
    assert run(*({"content": p} for p in kimi)) == ("Хорошо, пользователь спрашивает о погоде…", "Привет! Ясно.")
    assert run({"content": "<think>шаг 1</think>Ответ"}) == ("шаг 1", "Ответ")
    assert run({"content": " "}, {"content": "<thinking"}, {"content": " — это мысли"}) == (
        "",
        " <thinking — это мысли",
    )  # only like a mark: the answer as it is
    assert run({"content": "Ответ: "}, {"content": "<think>нет</think>"}) == ("", "Ответ: <think>нет</think>")
    assert run({"reasoning_content": "сам"}, {"content": "<think>x</think>y"}) == ("сам", "<think>x</think>y")
    assert run({"content": "◁think▷"}, {"content": "думаю и"}, {"content": " обрываюсь ◁/"}) == (
        "думаю и обрываюсь ◁/",
        "",
    )  # never closed: all of it reasoning, the held piece too


def test_a_local_model_is_asked_only_the_depths_its_template_takes():
    """0.1.13: Qwen3.8's chat template takes xhigh, medium and low only - «max» was a 500 from llama.cpp. The levels
    llama-swap's models take (read from their templates, hub/llama_config.model_efforts) are in the catalog for the
    window, and a request asks the nearest one the model takes at or below the chat's; a model whose template names
    none is asked as the chat says."""
    sent = []

    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "qwen38", "aliases": ["qwen"]}, {"id": "coder"}]})
        sent.append(json.loads(request.content))
        return httpx.Response(200, content=sse('{"choices":[{"delta":{"content":"ok"}}]}'))

    provider = provider_with(handler)
    asked = []

    async def efforts():
        asked.append(1)
        return {"qwen38": ["low", "medium", "xhigh"]}

    provider.efforts = efforts
    models = {m.model_ref: m for m in asyncio.run(provider.list_models())}
    assert models["qwen38"].capabilities["efforts"] == ["low", "medium", "xhigh"]
    assert "efforts" not in models["coder"].capabilities

    async def ask(model, effort):
        return [e async for e in provider.stream_chat(model, [{"role": "user", "content": "hi"}], effort,
                                                      asyncio.Event())]  # fmt: skip

    for model, effort, wanted in (("qwen38", "max", "xhigh"), ("qwen38", "high", "medium"), ("qwen38", "low", "low"),
                                  ("qwen", "max", "xhigh"), ("coder", "max", "max")):  # fmt: skip
        asyncio.run(ask(model, effort))
        assert sent[-1]["reasoning_effort"] == wanted, (model, effort)
    assert len(asked) == 6  # read anew for each answer (the hub keeps the files' reading): a template changed is seen


def test_a_refusal_after_the_loading_banner_is_an_error_not_an_empty_answer():
    """0.1.13 (found 2026-11-14, then on a stand llama-swap v267): while a model loads, llama-swap answers 200 and
    sends its banner; when the model then refuses the request, llama-swap passes its JSON error on as is - not a
    `data:` line, so the answer was empty and no error was shown."""
    banner = ["llama-swap loading model: qwen38\n", "Done! (290s)\n"]
    lines = [json.dumps({"choices": [{"delta": {"reasoning_content": piece}}]}) for piece in banner]
    refusal = ('{"error": {"code": 500, "message": "Jinja Exception: Unexpected reasoning effort max. Supported types '
               'are xhigh (default), medium, and low.", "type": "server_error"}}')  # fmt: skip
    body = "".join(f"data: {line}\n\n" for line in lines).encode() + refusal.encode()

    from hub.gateway.base import ProviderError

    with pytest.raises(ProviderError, match=r"llama-swap: HTTP 500: .*Unexpected reasoning effort max"):
        asyncio.run(collect(provider_with(lambda request: httpx.Response(200, content=body))))


def test_http_error_becomes_provider_error():
    from hub.gateway.base import ProviderError

    def handler(request):
        return httpx.Response(500, text="boom")

    with pytest.raises(ProviderError, match="500"):
        asyncio.run(collect(provider_with(handler)))


def test_cancel_stops_the_stream_but_still_ends():
    body = sse(*[f'{{"choices":[{{"delta":{{"content":"{i}"}}}}]}}' for i in range(100)])

    def handler(request):
        return httpx.Response(200, content=body)

    cancel = asyncio.Event()
    cancel.set()  # cancelled before the first line is read
    events = asyncio.run(collect(provider_with(handler), cancel))
    assert events[-1].kind == "end"
    assert not [e for e in events if e.kind == "content"]


def test_a_stream_that_went_silent_is_given_up_after_its_read_timeout(stalled, monkeypatch):
    """A llama-server that hung, a half-open connection to the cloud: the answer stops midway and the socket says
    nothing more. There was no read timeout, so whoever read the stream waited for ever - a goal's turn with nobody
    to press «Стоп», the judge. Now the stream ends with the provider's error after READ_TIMEOUT_S, and the connection
    is let go. The piece that came before it was handed on first: the chat keeps it as a broken-off answer (C1); with
    no word yet the error is the model's failure (the spare model may answer)."""
    from hub.gateway.base import ProviderError

    monkeypatch.setattr(OpenAICompatProvider, "READ_TIMEOUT_S", 0.5, raising=False)
    provider = OpenAICompatProvider("llama-swap", stalled.url)
    came: list[str] = []

    async def read():
        async def each():
            async for event in provider.stream_chat("coder", [{"role": "user", "content": "hi"}], "medium",
                                                    asyncio.Event()):  # fmt: skip
                if event.kind == "content":
                    came.append(event.text)

        return await asyncio.wait_for(each(), 10)

    with pytest.raises(ProviderError, match="nothing came"):
        asyncio.run(read())
    assert came == [Stalled.PIECE]
    assert stalled.closed.wait(5), "the silent connection was kept"


def test_a_stop_ends_the_answer_even_when_the_providers_cancel_was_lost(stalled, monkeypatch, caplog):
    """ВО89: a cancel that lands while httpx (anyio) is busy is now and then taken by anyio for its own and the request
    goes on (one of 6000 against a real local server). «Стоп» on an answer whose socket went silent said cancel() to
    the provider's stream once and then waited for its end - for ever, the chat busy, a new message refused. It says
    it again now until the stream has ended, and leaves one that still goes on behind after STOP_LEFT_S. The provider
    here is the test's own: a real stream from a server gone silent, deaf to its first cancel as that one was - and
    then to every cancel, until the test lets it go."""
    from hub.gateway.base import StreamEvent, until_cancelled

    monkeypatch.setattr("hub.cancelling.AGAIN_S", 0.05, raising=False)
    monkeypatch.setattr("hub.gateway.base.STOP_LEFT_S", 0.3, raising=False)
    lost, deaf_to = [], [1]

    async def deaf(heard: asyncio.Event):
        yield StreamEvent("content", text=Stalled.PIECE)
        async with httpx.AsyncClient(timeout=None) as client:
            try:
                async with client.stream("POST", f"{stalled.url}/v1/chat/completions", content=b"{}") as answer:
                    async for _piece in answer.aiter_bytes():
                        heard.set()  # inside the read of a socket that says nothing more: the cancel lands here
                return
            except asyncio.CancelledError:
                lost.append(True)  # taken for anyio's own
        while True:  # the request goes on
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                if len(lost) >= deaf_to[0]:
                    raise
                lost.append(True)

    async def stopped() -> tuple[bool, list[StreamEvent]]:
        cancel, heard, events = asyncio.Event(), asyncio.Event(), []

        async def read() -> None:
            async for event in until_cancelled(deaf(heard), cancel, grace=0.05):
                events.append(event)

        reading = asyncio.create_task(read())
        await asyncio.wait_for(heard.wait(), 5)
        cancel.set()
        done, _ = await asyncio.wait({reading}, timeout=2)
        deaf_to[0] = 0  # what goes on hears its next cancel: the loop's own end at the latest
        if not done:  # the stop still waits: the stream is told once more, so that nothing is left behind
            reading.cancel()
            await asyncio.wait({reading}, timeout=5)
        return bool(done), events

    done, events = asyncio.run(stopped())
    assert done, "the stop waits for the provider's stream that goes on: its cancel was lost"
    assert lost == [True] and [event.kind for event in events] == ["content", "end"]
    assert events[-1].usage == {"output_tokens": 1, "estimated": 1}

    lost.clear()
    deaf_to[0] = 10**6  # deaf to every cancel: left behind, the answer ends without it
    with caplog.at_level(logging.ERROR, logger="hub.cancelling"):
        done, events = asyncio.run(stopped())
    assert done and len(lost) > 1 and [event.kind for event in events] == ["content", "end"]
    assert any("left behind" in record.getMessage() for record in caplog.records)


@pytest.mark.parametrize(
    ("usage", "prices", "expected"),
    [
        ({"input_tokens": 1_000_000, "output_tokens": 1_000_000}, {}, 0.0),  # local model: free
        ({"input_tokens": 1_000_000, "output_tokens": 1_000_000}, {"input": 2.0, "output": 10.0}, 12.0),
        (
            {"input_tokens": 1_000_000, "cached_input_tokens": 400_000, "output_tokens": 0},
            {"input": 2.0, "cache_read": 0.2},
            600_000 / 1e6 * 2.0 + 400_000 / 1e6 * 0.2,
        ),
    ],
)
def test_cost(usage, prices, expected):
    assert cost_usd(usage, prices) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("url", "locality"),
    [("http://127.0.0.1:8080", "local"), ("http://localhost:8080/v1", "local"), ("http://[::1]:8080", "local"),
     ("http://192.168.1.20:8080", "cloud"), ("https://gpu.example.com", "cloud"), ("http://box:8080", "cloud")],
)  # fmt: skip
def test_a_llama_swap_elsewhere_counts_as_the_cloud(url, locality):
    """The audit (D46): what a chat sends to llama-swap on another machine leaves this one - D10 treats it so."""
    assert locality_of(url) == locality
