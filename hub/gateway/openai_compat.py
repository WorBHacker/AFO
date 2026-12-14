"""An OpenAI-compatible adapter. Serves llama-swap (D5); the cloud ones - OpenAI, DeepSeek, OpenRouter - build on it
(hub/gateway/cloud_openai.py) through its hooks: the request body, the history on the wire, the raw answer kept.

llama-swap streams model-swap progress in the reasoning field, prefixed `llama-swap loading model:`
(sendLoadingState). Those lines are separated out as "loading" events, so they never land in the saved
reasoning, and the time-to-first-token clock starts only once loading is done. Since llama-swap v267 the banner
comes in pieces of a few characters between two lines of ━ (`_Banner`; found live 2026-10-28). A model that refuses
the request once loaded - its answer already begun by the banner - comes after it as llama-swap got it: a JSON error
outside the `data:` lines, which is an error, not an empty answer (`_refusal`, 0.1.13).

Tools go out as OpenAI functions (llama.cpp serves them for models started with --jinja); a call streams in
fragments by index and is put together at the end. Arguments that are not valid JSON are passed on marked
({"__invalid_json__": text}), so the chat answers the model with an error instead of failing the run. A local model
that wrote its call as text, with no `tool_calls` (61.6), has it read from the text (hub/gateway/text_calls.py).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any, ClassVar

import httpx

from common.efforts import nearest_effort
from common.i18n import tr

from .. import llama_config
from . import text_calls
from .base import BROKE_OFF, INVALID_JSON, Model, ProviderError, StreamEvent, again_in, stream_lines

log = logging.getLogger("hub.gateway.openai")

LOADING_PREFIX = "llama-swap loading model:"
RULE = "━"  # llama-swap's banner lines


class _Banner:
    """llama-swap's loading banner at the start of the reasoning. Pieces are held while they may still be its start
    («━━━━━», «\n», «llama», «-swap», « load»…); its lines, «Done! (0.5s)» and the closing ━ line after it are
    loading; anything else lets the held pieces through as the model's own reasoning."""

    def __init__(self) -> None:
        self.held = ""
        self.state = "start"  # start -> on -> tail -> over
        self.line_open = False  # the «Done! (…)» line has not ended yet

    def feed(self, think: str, text: str) -> tuple[list[str], str, str, bool]:
        """(pieces that are loading, reasoning and text to go on with, whether loading has just finished)."""
        if self.state == "over":
            return [], think, text, False
        if self.state == "start":
            if text or not think:  # the answer (or a tool call) came first: no banner
                self.state = "over"
                return [], self.flush() + think, text, False
            self.held += think
            head = self.held.lstrip().lstrip(RULE).lstrip()
            if head.startswith(LOADING_PREFIX):
                self.state = "on"
                return [self.flush()], "", "", False
            if LOADING_PREFIX.startswith(head):
                return [], "", "", False  # it may still be the banner
            self.state = "over"
            return [], self.flush(), text, False
        piece = think or text
        if self.state == "on":
            if "Done!" in piece:
                self.state, self.line_open = "tail", "\n" not in piece.split("Done!", 1)[1]
                return [piece], "", "", True
            return [piece] if piece else [], "", "", False
        if text:  # tail: the answer begins
            self.state = "over"
            return [], think, text, False
        if self.line_open or not think.strip().strip(RULE):  # the rest of «Done!», the closing line, blanks
            self.line_open = self.line_open and "\n" not in think
            return [think] if think else [], "", "", False
        self.state = "over"
        return [], think, text, False

    def flush(self) -> str:
        held, self.held = self.held, ""
        return held


# a model's own marks around the reasoning it writes into its answer: Kimi-VL-A3B-Thinking's, and the usual ones
THINK_MARKS = {"◁think▷": "◁/think▷", "<think>": "</think>"}


class _Marks:
    """Reasoning a model writes into the answer itself, between its own marks (48.9е: Kimi-VL-A3B-Thinking's
    «◁think▷…◁/think▷» - llama.cpp b11899 does not take them apart into reasoning_content, and the chat showed the
    reasoning as the answer). Looked for only at the answer's very start, and only while no reasoning came apart: a
    server that takes it apart itself, or an answer that begins otherwise, goes as it is. Pieces are held while they may
    still be a mark's start (one arrives in pieces: «◁thi», «nk▷»)."""

    def __init__(self) -> None:
        self.state = "start"  # start -> inside -> after (the line breaks after the closing mark) -> over
        self.held = ""
        self.close = ""

    def feed(self, think: str, text: str) -> tuple[str, str]:
        """(reasoning, answer) to go on with."""
        if self.state == "start" and think:  # the server took the reasoning apart itself
            self.state = "over"
            return think, self.flush() + text
        if self.state == "over" or not text:
            return think, text
        if self.state == "inside":
            return self._inside(text)
        if self.state == "after":
            return think, self._after(text)
        self.held += text
        head = self.held.lstrip()
        for mark, close in THINK_MARKS.items():
            if head.startswith(mark):
                self.state, self.close, self.held = "inside", close, ""
                return self._inside(head[len(mark) :])
        if head and not any(mark.startswith(head) for mark in THINK_MARKS):
            self.state = "over"
            return "", self.flush()
        return "", ""  # it may still be a mark («◁thi»), or only blanks so far

    def _inside(self, piece: str) -> tuple[str, str]:
        held = self.held + piece
        if self.close in held:
            thought, answer = held.split(self.close, 1)
            self.state, self.held = "after", ""
            return thought, self._after(answer)
        keep = next((n for n in range(min(len(self.close) - 1, len(held)), 0, -1)
                     if self.close.startswith(held[-n:])), 0)  # fmt: skip
        self.held = held[len(held) - keep :] if keep else ""
        return held[: len(held) - keep], ""

    def _after(self, piece: str) -> str:
        """The answer after the reasoning begins at its first word, not at the marks' line breaks."""
        answer = piece.lstrip("\r\n")
        if answer:
            self.state = "over"
        return answer

    def end(self) -> tuple[str, str]:
        """The stream ended: what was held - the answer's start that only looked like a mark, or the reasoning of one
        never closed."""
        held, self.held = self.held, ""
        return (held, "") if self.state == "inside" else ("", held)

    def flush(self) -> str:
        held, self.held = self.held, ""
        return held


class OpenAICompatProvider:
    # the answer's parameters this API takes (D39): the hub's name -> the request's; llama.cpp's server takes them all
    param_names: ClassVar[dict[str, str]] = {
        "temperature": "temperature",
        "top_p": "top_p",
        "top_k": "top_k",
        "min_p": "min_p",
        "repeat_penalty": "repeat_penalty",
        "max_tokens": "max_tokens",
        "stop": "stop",
    }
    thinking_switch = True  # thinking can be turned off (llama.cpp: the chat template's enable_thinking)
    # how long the stream may say nothing before it is given up: llama.cpp is silent while it reads a long
    # prompt - minutes, with layers on the CPU - so a local server is given long; the cloud ones less
    READ_TIMEOUT_S: ClassVar[float] = 30 * 60
    # Strata's per-request switch of the control vector it was started with: here a refusal-direction projection
    # (abliteration at runtime), off = the stock model; llama-swap's metadata says which models have one
    VECTOR_FIELD = "experimental_speed_projection"

    def __init__(
        self,
        name: str,
        base_url: str,
        locality: str = "local",
        api_key: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        key_getter=None,
    ):
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.locality = locality
        self._key_getter = key_getter or (lambda: api_key)  # read on every use: the user may change the key
        self._transport = transport  # tests inject a mock; production leaves it None
        self._vectors: set[str] = set()  # the models (and their aliases) with a refusal vector to switch, as listed
        # llama-swap's: the hub's card gate (29.8а, hub/gpu_card.py) - a video or an install's trial holds the card, an
        # answer waits for its end; `gate_words` - who holds it, in words (stage 48's review)
        self.gate: Callable[[asyncio.Event], Awaitable[bool]] | None = None
        self.gate_words: Callable[[], str] | None = None
        # llama-swap's: each request counted on the card while it goes on, waiting at the gate too (48.9а)
        self.asking: Callable[[], contextlib.AbstractContextManager[None]] | None = None
        # llama-swap's: an answer going on at it, past the gate (the Studio's audit, Б11) - one who unloads every
        # model waits for it (`GpuCard.after_answers`)
        self.answering: Callable[[], contextlib.AbstractContextManager[None]] | None = None
        # llama-swap's: told when a request did not reach it - the hub brings it up (the settings' audit, Н46)
        self.unreachable: Callable[[], None] | None = None
        # llama-swap's on this computer (0.1.13): each model's reasoning depths, as its chat template names them
        # (hub/llama_config.model_efforts) - in the catalog for the window, and a request asks one the model takes
        self.efforts: Callable[[], Awaitable[dict[str, list[str]]]] | None = None
        # and whether each takes tools, as its chat template says («Стабилизация», portion 6: the picker's mark)
        self.tools_known: Callable[[], Awaitable[dict[str, bool]]] | None = None
        self._levels: dict[str, list[str]] = {}  # a model (or its alias) -> the depths it takes, when it names them
        self._aliases: dict[str, str] = {}  # llama-swap's aliases of a model -> its id, as listed

    def _headers(self) -> dict[str, str]:
        key = self._key_getter()
        return {"Authorization": f"Bearer {key}"} if key else {}

    async def list_models(self) -> list[Model]:
        async with httpx.AsyncClient(timeout=5.0, transport=self._transport) as client:
            try:
                response = await client.get(f"{self.base_url}/v1/models", headers=self._headers())
                response.raise_for_status()
            except httpx.HTTPError as exc:
                raise ProviderError(f"{self.name}: cannot list models ({exc})") from exc
        models = []
        vectors: set[str] = set()
        known = await self.efforts() if self.efforts is not None else {}
        takes = await self.tools_known() if self.tools_known is not None else {}
        self._aliases = {alias: item["id"] for item in response.json().get("data", [])
                         for alias in item.get("aliases") or []}  # fmt: skip
        self._levels = self._with_aliases(known)
        for item in response.json().get("data", []):
            ref = item["id"]
            # llama-swap nests the config's metadata (meta.llamaswap) and also says the context itself
            meta = item.get("meta") or {}
            meta = {**meta, **(meta.get("llamaswap") or {})}
            if meta.get("engine") == "stable-diffusion.cpp":
                continue  # a picture model (D55, 29.3): the visual module's, a chat cannot talk to it
            if item.get("context_length") and not meta.get("context"):
                meta["context"] = item["context_length"]
            if refusal_vector(meta):
                vectors |= {ref, *(item.get("aliases") or [])}
            models.append(
                Model(
                    id=f"{self.name}/{ref}",
                    provider=self.name,
                    model_ref=ref,
                    name=item.get("name") or ref,
                    locality=self.locality,
                    capabilities={
                        "vision": bool(meta.get("vision")),
                        "context": _window(meta.get("context")),
                        "description": item.get("description", ""),
                        **({"refusal_vector": True} if refusal_vector(meta) else {}),
                        **({"efforts": known[ref]} if known.get(ref) else {}),  # 0.1.13: the depths it takes
                        **({"tools": takes[ref]} if ref in takes else {}),  # portion 6: whether it takes tools
                    },
                    prices={},  # local models are free; a cloud OpenAI-compat provider fills this in
                )
            )
        self._vectors = vectors
        return models

    def _with_aliases(self, known: dict[str, list[str]]) -> dict[str, list[str]]:
        """The models' depths under their aliases too (a client may ask a model by one)."""
        return {**{alias: known[ref] for alias, ref in self._aliases.items() if ref in known}, **known}

    async def stream_chat(
        self,
        model_ref: str,
        messages: list[dict[str, Any]],
        effort: str,
        cancel: asyncio.Event,
        tools: list[dict[str, Any]] | None = None,
        params: dict[str, Any] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        with self.asking() if self.asking is not None else contextlib.nullcontext():  # a local request (48.9а)
            async with contextlib.aclosing(self._stream(model_ref, messages, effort, cancel, tools, params)) as events:
                async for event in events:
                    yield event

    async def _stream(
        self,
        model_ref: str,
        messages: list[dict[str, Any]],
        effort: str,
        cancel: asyncio.Event,
        tools: list[dict[str, Any]] | None,
        params: dict[str, Any] | None,
    ) -> AsyncIterator[StreamEvent]:
        if self.efforts is not None:  # 0.1.13: as the templates are now (a file changed is read again, else cached)
            self._levels = self._with_aliases(await self.efforts())
        body = self.request_body(model_ref, messages, effort, tools, params)
        calls: dict[int, dict[str, str]] = {}  # tool calls being put together, by index
        written: list[str] = []  # the answer's text as it came: a local model's call written in it (61.6)
        thought: list[str] = []  # the reasoning as it came, for a provider that wants it back (DeepSeek)
        details: list[dict[str, Any]] = []  # OpenRouter's reasoning_details, to be sent back unchanged
        started = time.monotonic()
        first_at: float | None = None
        banner = _Banner()
        marks = _Marks()
        chunks = 0
        usage: dict = {}
        timings: dict = {}
        finish_reason: str | None = None
        ended = False  # its [DONE] came
        if self.gate is not None:  # a video or a trial holds the card (29.8а): llama-swap would swap its model out
            waiting = asyncio.ensure_future(self.gate(cancel))
            await asyncio.sleep(0)
            if not waiting.done():
                said = self.gate_words() if self.gate_words is not None else ""
                yield StreamEvent("loading", said or tr("видеокарта снимает видео — ответ начнётся после него"))
            await waiting
            # it went through a loop step or more ago: the card may be taken again since (a piece of sound unloading
            # every model sees no answer going on). It passes in the step it is counted in, `answering` below (С10)
            while not cancel.is_set() and await self.gate(cancel):
                pass
            if cancel.is_set():
                yield StreamEvent("end", usage=self.priced(model_ref, _usage({}, 0), {}),
                                  stats=_stats({}, {}, started, None), stop_reason=None, tool_calls=[],
                                  raw=self.kept("", []))  # fmt: skip
                return
        # read: a local model can be slow between tokens, and silent over a long prompt (READ_TIMEOUT_S)
        timeout = httpx.Timeout(connect=10.0, read=self.READ_TIMEOUT_S, write=30.0, pool=10.0)
        going = contextlib.ExitStack()  # the answer going on at the server, to its end - or to this one's close
        if self.answering is not None:
            going.enter_context(self.answering())
        try:
            async with (
                httpx.AsyncClient(timeout=timeout, transport=self._transport) as client,
                client.stream(
                    "POST", f"{self.base_url}/v1/chat/completions", json=body, headers=self._headers()
                ) as response,
            ):
                if response.status_code != 200:
                    detail = (await response.aread()).decode("utf-8", "replace")[:500]
                    said = self.describe(response.status_code, detail)
                    if self.locality == "local" and "exited prematurely" in detail:  # 0.1.12: llama.cpp's own words
                        words = await llama_config.said(self.base_url, model_ref)
                        said += f" - llama.cpp: {words}" if words else ""
                    again = None if self.locality == "local" else again_in(response.status_code, response.headers,
                                                                           detail)  # fmt: skip
                    raise ProviderError(f"{self.name}: {said}", again=again)
                async for line in stream_lines(response):
                    if cancel.is_set():
                        break
                    if not line.startswith("data:"):
                        if (refused := _refusal(line)) is not None:  # 0.1.13: after llama-swap's loading banner
                            code = refused.get("code")
                            raise ProviderError(f"{self.name}: {self.describe(code if isinstance(code, int) else 500,
                                                                              line.strip()[:500])}")  # fmt: skip
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        ended = True
                        break
                    try:
                        obj = json.loads(data)
                    except ValueError as exc:  # not an error inside the hub: the server's line is not JSON (Ч8)
                        raise ProviderError(f"{self.name}: an answer that could not be read; try again") from exc
                    if not isinstance(obj, dict):
                        continue
                    if isinstance(obj.get("error"), dict):  # a failure after the stream began (OpenRouter)
                        raise ProviderError(f"{self.name}: {obj['error'].get('message') or 'the answer broke off'}")
                    usage = obj.get("usage") or usage
                    timings = obj.get("timings") or timings
                    if not obj.get("choices"):
                        continue
                    finish_reason = obj["choices"][0].get("finish_reason") or finish_reason
                    delta = obj["choices"][0].get("delta") or {}
                    for part in delta.get("tool_calls") or []:
                        call = calls.setdefault(part.get("index", len(calls)), {"id": "", "name": "", "args": ""})
                        call["id"] = part.get("id") or call["id"]
                        function = part.get("function") or {}
                        call["name"] += function.get("name") or ""
                        call["args"] += function.get("arguments") or ""
                    think = delta.get("reasoning_content") or delta.get("reasoning") or ""
                    text = delta.get("content") or ""
                    details += [d for d in delta.get("reasoning_details") or [] if isinstance(d, dict)]
                    loading, think, text, loaded = banner.feed(think, text)
                    think, text = marks.feed(think, text)  # (48.9е) reasoning between the model's own marks
                    for piece in loading:
                        yield StreamEvent("loading", piece)
                    if loaded:
                        started = time.monotonic()  # TTFT is measured after the swap finishes
                    if think or text:
                        first_at = first_at or time.monotonic()
                        chunks += 1
                    if think:
                        thought.append(think)
                        yield StreamEvent("reasoning", think)
                    if text:
                        written.append(text)
                        yield StreamEvent("content", text)
        except httpx.ReadTimeout as exc:  # the socket went silent: a hung server, a half-open connection
            raise ProviderError(f"{self.name}: nothing came for {self.READ_TIMEOUT_S:g} s") from exc
        except httpx.HTTPError as exc:
            torn = str(exc) or type(exc).__name__
            if isinstance(exc, httpx.ConnectError) and self.unreachable is not None:
                self.unreachable()  # nobody listens there: llama-swap gone midway (Н46)
            if not written:
                raise ProviderError(f"{self.name}: {torn}") from exc
        else:
            torn = ""
        finally:
            going.close()
        if torn:  # the connection broke after the answer had begun (the «Чаты» audit, Ч13): what came is kept, as
            # of a stream closed midway - it used to be lost with the provider's error
            log.info("%s: the connection broke midway (%s): what came is kept", model_ref, torn)
        if not ended and finish_reason is None and not cancel.is_set():
            # closed cleanly midway, no [DONE], no reason (llama-swap stopping the model for a new config, seen on the
            # stand 2026-11-30): not an answer that ended - said so, not saved as if it were whole
            finish_reason = BROKE_OFF
            log.info("%s: the answer stopped midway (no [DONE], no finish_reason)", model_ref)
        if held := banner.flush():  # it ended while still looking like the banner's start: the model's own
            thought.append(held)
            yield StreamEvent("reasoning", held)
        think, text = marks.end()
        if think:
            thought.append(think)
            yield StreamEvent("reasoning", think)
        if text:
            written.append(text)
            yield StreamEvent("content", text)
        made = [_call(index, call) for index, call in sorted(calls.items()) if call["name"]]
        if not made and tools and self.locality == "local" and not cancel.is_set():  # its call written as text (61.6)
            made = text_calls.found("".join(written), {t["name"] for t in tools},
                                    {t["name"]: t.get("parameters") for t in tools})  # fmt: skip
            if made:
                log.info("%s: %d tool call(s) read from the answer's text", model_ref, len(made))
        yield StreamEvent(
            "end",
            usage=self.priced(model_ref, _usage(usage, chunks), usage),
            stats=_stats(usage, timings, started, first_at),
            stop_reason=finish_reason,
            tool_calls=made,
            raw=self.kept("".join(thought), details),
        )

    def accepts(self, model_ref: str) -> frozenset[str]:
        return (frozenset(self.param_names) | ({"thinking"} if self.thinking_switch else frozenset())
                | ({"refusal_vector"} if model_ref in self._vectors else frozenset()))  # fmt: skip

    # --- hooks for the cloud providers (cloud_openai.py) ---

    def request_body(
        self,
        model_ref: str,
        messages: list[dict[str, Any]],
        effort: str,
        tools: list[dict[str, Any]] | None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": model_ref,
            # only the visible text travels; other providers' raw messages are not for this API
            "messages": self.wire(messages),
            "stream": True,
            "stream_options": {"include_usage": True},
            # 0.1.13: one the model takes - Qwen3.8's template raises an exception for any but its own three
            "reasoning_effort": nearest_effort(effort, self._levels.get(model_ref)),
        }
        if tools:
            body["tools"] = [
                {"type": "function", "function": {k: t[k] for k in ("name", "description", "parameters")}}
                for t in tools
            ]
        for name, value in (params or {}).items():
            if name in self.param_names:
                body[self.param_names[name]] = value
        if (params or {}).get("thinking") is False and self.thinking_switch:
            self.no_thinking(body)
        if isinstance((params or {}).get("refusal_vector"), bool) and model_ref in self._vectors:
            body[self.VECTOR_FIELD] = params["refusal_vector"]
        return body

    def no_thinking(self, body: dict[str, Any]) -> None:
        """The answer without thinking: llama.cpp hands the chat template enable_thinking (Qwen and others)."""
        body["chat_template_kwargs"] = {"enable_thinking": False}

    def wire(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return wire_messages(messages)

    def kept(self, reasoning: str, details: list[dict[str, Any]]) -> dict[str, Any] | None:
        """What of the answer is stored to be sent back later (None: nothing, as for local models)."""
        return None

    def describe(self, status: int, detail: str) -> str:
        return f"HTTP {status}: {detail}"

    def priced(self, model_ref: str, counted: dict[str, int], reported: dict[str, Any]) -> dict[str, int]:
        """The usage, with the request's own price (`cost_microusd`) when the provider knows it better than the
        catalog's per-token prices."""
        price = self.price(model_ref, counted, reported)
        return {**counted, "cost_microusd": price} if price is not None else counted

    def price(self, model_ref: str, counted: dict[str, int], reported: dict[str, Any]) -> int | None:
        return None


def _refusal(line: str) -> dict[str, Any] | None:
    """The error of a JSON object outside the stream's `data:` lines: llama-swap had answered 200 for its loading
    banner, and passes the model's refusal on as is (found 2026-11-14 with Qwen3.8 and «max», then on a stand
    llama-swap v267); None - any other line."""
    if not line.lstrip().startswith("{"):
        return None
    try:
        found = json.loads(line)
    except ValueError:
        return None
    error = found.get("error") if isinstance(found, dict) else None
    return error if isinstance(error, dict) else None


def refusal_vector(meta: dict[str, Any]) -> bool:
    """A Strata model whose abliteration is a vector applied at runtime (not baked into its weights): it can be
    switched per request. llama-swap's metadata says so: `engine: strata` and `abliteration: runtime ...`, or
    `refusal_vector: true`."""
    if meta.get("refusal_vector") is True:
        return True
    return str(meta.get("engine", "")).lower() == "strata" and "runtime" in str(meta.get("abliteration", "")).lower()


def _window(value: Any) -> int | None:
    """A model's context as a whole number of tokens, or None. llama-swap tells a block's `metadata:` as written, and a
    person's block may say it in words («context: много», «context: 32k») or quoted («"32768"»): a word went on to
    the chat, which counts a quarter of the window for one answer, and stopped it with a TypeError."""
    if isinstance(value, bool):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, str) and value.strip().isascii() and value.strip().isdigit():
        value = int(value.strip())
    return value if isinstance(value, int) and value > 0 else None


def wire_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The conversation for the chat API. A system message inside the conversation (the hub's context) joins the
    user turn before it: many local chat templates take a system message only at the very start. The joining is
    deterministic, so the same history gives the same prompt and the server's prompt cache keeps working.

    User turns in a row go as one, as the Anthropic and Gemini adapters send them (the «Чаты» audit, Ч4): a message
    whose request failed or was stopped before its first word has no answer after it, and a chat template that wants
    the turns to alternate (Gemma's raises an exception) refused every later message of such a chat."""
    out: list[dict[str, Any]] = []
    for message in messages:
        if message["role"] == "system" and out:
            text = f"<context>\n{message['content']}\n</context>"
            if out[-1]["role"] == "user":
                out[-1] = {**out[-1], "content": _joined(out[-1]["content"], text)}
            else:
                out.append({"role": "user", "content": text})
            continue
        wire = to_wire(message)
        if wire["role"] == "user" and out and out[-1]["role"] == "user":
            out[-1] = {**out[-1], "content": _joined(out[-1]["content"], wire["content"])}
            continue
        out.append(wire)
    return out


def _joined(before: str | list[dict[str, Any]], more: str | list[dict[str, Any]]) -> str | list[dict[str, Any]]:
    """Two contents of one user turn as one: texts with an empty line between them; with pictures in either (a list
    of parts) - the parts of both in their order, an empty text left out."""
    if isinstance(before, str) and isinstance(more, str):
        return "\n\n".join(filter(None, [before, more]))
    parts = [*(before if isinstance(before, list) else [{"type": "text", "text": before}]),
             *(more if isinstance(more, list) else [{"type": "text", "text": more}])]  # fmt: skip
    return [part for part in parts if part.get("type") != "text" or part.get("text")]


def data_url(image: dict[str, str]) -> str:
    """A picture of a prompt message ({media_type, data}) as a data: URL."""
    return f"data:{image['media_type']};base64,{image['data']}"


def to_wire(message: dict[str, Any]) -> dict[str, Any]:
    """One hub prompt message as the OpenAI chat API takes it."""
    if message["role"] == "tool":
        return {"role": "tool", "tool_call_id": message["tool_call_id"], "content": message["content"]}
    wire: dict[str, Any] = {"role": message["role"], "content": message["content"]}
    if message["role"] == "user" and message.get("images"):  # the pictures sent with it (2026-10-29)
        pictures = [{"type": "image_url", "image_url": {"url": data_url(i)}} for i in message["images"]]
        wire["content"] = [{"type": "text", "text": message["content"] or ""}, *pictures]
    if message.get("tool_calls"):
        wire["content"] = message["content"] or None
        wire["tool_calls"] = [
            {
                "id": call["id"],
                "type": "function",
                "function": {"name": call["name"], "arguments": json.dumps(call["input"], ensure_ascii=False)},
            }
            for call in message["tool_calls"]
        ]
    return wire


def _call(index: int, call: dict[str, str]) -> dict[str, Any]:
    try:
        args = json.loads(call["args"] or "{}")
    except ValueError:
        args = {INVALID_JSON: call["args"]}
    return {"id": call["id"] or f"call_{index}", "name": call["name"], "input": args}


def _usage(usage: dict, chunks: int) -> dict[str, int]:
    details = usage.get("prompt_tokens_details") or {}
    return {
        "input_tokens": usage.get("prompt_tokens", 0),
        # OpenAI and OpenRouter say cached_tokens; DeepSeek, prompt_cache_hit_tokens
        "cached_input_tokens": details.get("cached_tokens") or usage.get("prompt_cache_hit_tokens") or 0,
        "output_tokens": usage.get("completion_tokens") or chunks,
    }


def _stats(usage: dict, timings: dict, started: float, first_at: float | None) -> dict[str, float]:
    end = time.monotonic()
    tokens = usage.get("completion_tokens") or 0
    tok_s = timings.get("predicted_per_second")
    if not tok_s and first_at and end > first_at:
        tok_s = tokens / (end - first_at)
    return {
        "tok_s": round(tok_s or 0, 1),
        "ttft_s": round(first_at - started, 2) if first_at else 0.0,
        "total_s": round(end - started, 2),
    }
