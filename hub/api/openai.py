"""/v1/openai - the hub as an OpenAI-compatible server (stage 6, D33): base URL http://127.0.0.1:8765/v1/openai, the
client's token as the API key. See hub/openai_proxy.py.

A request's answer is read from its provider in a task of the request's own, which also watches for the client's
leaving (the audit of internal errors, ВО52, ВО53): a program that goes away midway - its time-out, its «Stop» - stops
the model, whole answer or stream, and what the answer took by then goes into the spending, as a chat's «Стоп»
does. The usage row is written in that one place, once: for an answer that ended and for one its client cut off; a
request the provider failed leaves none, as in chats. A paid request is held to the budgets as a chat's is: refused
when one is used up, and when the request may cost more than one has left."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse

from common.i18n import tr

from .. import budgets, fit, model_settings, store
from ..auth import Client
from ..claude_code import PROVIDER as CLAUDE_CODE
from ..gateway import GatewayError
from ..gateway.base import StreamEvent, cost_usd, until_cancelled
from ..gpu_card import GIVEN_WORDS, OPENAI, ask_as
from ..openai_proxy import (
    EFFORTS,
    Chunks,
    ProxyError,
    client_params,
    finish_reason,
    model_list,
    to_hub_messages,
    to_hub_tools,
)
from ..openai_proxy import tool_calls_of as openai_calls
from ..openai_proxy import usage_of as openai_usage
from .deps import require_client

log = logging.getLogger("hub.openai")
router = APIRouter(prefix="/v1/openai")
GIVEN_RETRY_S = 60  # «Выгрузить» (48.9г): an outside client asks again after this, the card may be the person's still
_reading: set[asyncio.Task[None]] = set()  # the answers being read: one outlives its request when the client left


@dataclass
class _Answer:
    """What a request's reading task leaves for whoever answers the client: the answer's pieces as they come (None
    after the last one), then its end - or the provider's failure."""

    pieces: asyncio.Queue[StreamEvent | None] = field(default_factory=asyncio.Queue)
    end: StreamEvent | None = None
    failed: GatewayError | None = None


async def _left(request: Request, cancel: asyncio.Event) -> None:
    """Sets `cancel` once the client's connection is gone. The request's body was read whole before its answer
    began, so nothing of it is taken here: all the server has left to say is that the client went away."""
    while (await request.receive())["type"] != "http.disconnect":
        pass
    cancel.set()


def _ended(task: asyncio.Task[None]) -> None:
    _reading.discard(task)
    if not task.cancelled() and task.exception() is not None:  # its client may be gone: no one else would hear of it
        log.error("a request's answer was not read to its end", exc_info=task.exception())


def _cut_usage(usage: dict[str, Any], model: dict[str, Any], messages: list[dict[str, Any]],
               tools: list[dict[str, Any]] | None, received: int) -> dict[str, Any]:  # fmt: skip
    """The count of an answer its client cut off (ВО53), an estimate: the provider's own figures where it had them,
    and where it had not - the prompt's count comes with the answer's end, which never came - the size of what was
    sent and of the `received` characters, by hub/fit.py's measure. The prompt counts once an answer began or the
    model is a cloud one: a local request may not have reached its model yet (the card's gate, a model loading)."""
    prompt = int(usage.get("input_tokens") or 0)
    answer = max(int(usage.get("output_tokens") or 0), math.ceil(received / fit.CHARS_PER_TOKEN))
    if not prompt and (received or model["locality"] == "cloud"):
        prompt = fit.estimate(messages, tools)
    out = {**usage, "input_tokens": prompt, "output_tokens": answer, "estimated": 1}
    if (prompt, answer) != (int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0)):
        out.pop("cost_microusd", None)  # the provider's own price was of its count: this one goes by the catalog's
    return out


@router.get("/models")
async def models(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    return model_list(await request.app.state.db.acall(store.list_models))


@router.post("/chat/completions", response_model=None)
async def completions(
    request: Request, client: Annotated[Client, Depends(require_client)]
) -> JSONResponse | StreamingResponse:
    try:
        body = await request.json()
        return await _complete(request, client, body if isinstance(body, dict) else {})
    except ProxyError as exc:
        return JSONResponse(exc.body(), status_code=exc.status, headers=exc.headers)
    except ValueError:
        return JSONResponse(ProxyError(400, "invalid_request_error", "the body is not JSON").body(), status_code=400)


async def _complete(request: Request, client: Client, body: dict[str, Any]) -> JSONResponse | StreamingResponse:
    ask_as(OPENAI)  # its local requests are an outside client's (48.9а) - the streamed answer's too
    state = request.app.state
    model_id = str(body.get("model") or "")
    model = await state.db.acall(lambda conn: store.get_model(conn, model_id))
    if model is None or not model["enabled"] or model["provider"] == CLAUDE_CODE:
        raise ProxyError(404, "model_not_found", f"no model {model_id!r} here; GET /v1/openai/models lists them")
    if model["prices"] and await state.db.acall(lambda conn: budgets.reached(conn, model_id)):
        raise ProxyError(402, "insufficient_quota", "a budget for this model is used up (AFO budgets, D12)")
    messages = to_hub_messages(body.get("messages"))
    tools = to_hub_tools(body.get("tools"))
    number, own = await state.db.acall(lambda conn: model_settings.current(conn, model_id))
    effort = EFFORTS.get(str(body.get("reasoning_effort") or ""), own.get("effort") or "medium")
    try:
        provider, ref = state.gateway.resolve(model_id)
    except GatewayError as exc:
        raise ProxyError(404, "model_not_found", str(exc)) from exc
    if model["locality"] != "cloud" and state.card.given:  # «Выгрузить» (48.9г): not waiting at the gate for hours
        raise ProxyError(503, "card_given", tr(GIVEN_WORDS), {"Retry-After": str(GIVEN_RETRY_S)})
    # the model's settings, and over them what the client asked for; only what the provider takes goes out
    params = model_settings.clean_params({**(own.get("params") or {}), **client_params(body)},
                                         state.gateway.accepts(model_id))  # fmt: skip
    if model["prices"]:  # as chats (stage 20.2): the most it may cost - the prompt, the longest answer - is weighed
        estimate = budgets.upper_cost(model, fit.estimate(messages, tools), params)  # against what the budgets have
        over = await state.db.acall(lambda conn: budgets.too_dear(conn, model_id, estimate))  # left; no one confirms
        if over:
            raise ProxyError(402, "insufficient_quota",
                             f"{budgets.held_back(over, 'this request')} (AFO budgets, D12)")  # fmt: skip
    cancel = asyncio.Event()  # the client is gone: the provider stops, as at a chat's «Стоп»
    answer = _Answer()
    chunks = Chunks(model_id)
    extra: dict[str, Any] = {"tools": tools} if tools else {}
    if params:
        extra["params"] = params
    options = body.get("stream_options") or {}
    if not isinstance(options, dict):
        raise ProxyError(400, "invalid_request_error", "`stream_options` must be an object")
    include_usage = bool(options.get("include_usage"))

    async def record(usage: dict[str, Any], end: StreamEvent | None, cut: bool) -> None:
        cost = cost_usd(usage, model["prices"])

        def write(conn):
            store.record_usage(conn, client_id=client.id, conversation_id=None, message_id=None, model_id=model_id,
                               usage=usage, cost_usd=cost, estimated=bool(usage.get("estimated")),
                               meta={"proxy": True, "stats": (end.stats if end else None) or {},
                                     "stop_reason": end.stop_reason if end else None, "cancelled": cut,
                                     **({"params": params} if params else {}),
                                     **({"settings_version": number} if number else {})})  # fmt: skip
            return budgets.crossed(conn, model_id, cost)

        for kind, budget in await state.db.acall(write):
            await state.bus.publish(f"budget.{kind}", {"model_id": model_id, "budget": budget})

    async def read() -> None:
        """The answer read to its end, whatever becomes of the request: a client that leaves sets `cancel`, the
        provider stops and its connection is let go - and the usage row is written, here and nowhere else."""
        leaving = asyncio.create_task(_left(request, cancel))
        end, received = None, 0
        try:
            # beside `cancel` itself: a provider looks at it when a piece comes - on a silent socket, never
            events = until_cancelled(provider.stream_chat(ref, messages, effort, cancel, **extra), cancel)
            async with contextlib.aclosing(events):
                async for event in events:
                    if event.kind == "end":
                        end = event
                    elif event.kind in ("content", "reasoning"):
                        received += len(event.text)
                        answer.pieces.put_nowait(event)  # not held back by a slow client: an answer is small
            cut = cancel.is_set()
            leaving.cancel()
            usage = (end.usage if end else None) or {}
            if cut:
                await record(_cut_usage(usage, model, messages, tools, received), end, True)
            elif end is not None:
                await record(usage, end, False)
            answer.end = end
        except GatewayError as exc:
            answer.failed = exc
        finally:
            leaving.cancel()
            answer.pieces.put_nowait(None)

    def start() -> asyncio.Task[None]:
        task = asyncio.create_task(read())
        _reading.add(task)
        task.add_done_callback(_ended)
        return task

    if not body.get("stream"):
        reading = start()
        try:
            await asyncio.shield(reading)
        finally:
            if not reading.done():  # the request itself was cancelled: the model stops, the reading ends with its row
                cancel.set()
        if answer.failed is not None:
            raise ProxyError(502, "upstream_error", str(answer.failed)) from answer.failed
        end = answer.end
        if end is None:
            raise ProxyError(502, "upstream_error", "the model ended without an answer")
        if end.refusal:
            raise ProxyError(400, "refusal", end.refusal)
        said: dict[str, list[str]] = {"content": [], "reasoning": []}
        while (event := answer.pieces.get_nowait()) is not None:
            said[event.kind].append(event.text)
        calls = list(end.tool_calls or [])
        finish = finish_reason(end.stop_reason, calls, False)
        return JSONResponse(chunks.whole("".join(said["content"]), "".join(said["reasoning"]), calls, finish,
                                         openai_usage(end.usage or {})))  # fmt: skip

    async def stream() -> AsyncIterator[bytes]:
        reading = start()  # here, not before: a response that is never begun asks no model
        try:
            yield chunks.line({"role": "assistant", "content": ""})
            while (event := await answer.pieces.get()) is not None:
                yield chunks.line({"content" if event.kind == "content" else "reasoning_content": event.text})
            await reading
            if answer.failed is not None:
                yield chunks.error_line(str(answer.failed))
                return
            end = answer.end
            if end is None:  # the provider ended without its end: half an answer is not closed as a whole one -
                yield chunks.error_line("the model ended without an answer")  # the same request, not streamed: 502
                return
            calls = list(end.tool_calls or [])
            if calls:
                yield chunks.line({"tool_calls": openai_calls(calls)})
            if end.refusal:
                yield chunks.line({"content": end.refusal}, "content_filter")
            else:
                yield chunks.line({}, finish_reason(end.stop_reason, calls, False))
            if include_usage:
                yield chunks.usage_line(openai_usage(end.usage or {}))
            yield b"data: [DONE]\n\n"
        finally:
            if not reading.done():
                cancel.set()  # the client went away: the model stops, and the reading ends by itself, with its row

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})
