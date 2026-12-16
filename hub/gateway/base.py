"""Shared gateway types: the model record, the unified message blocks, the stream event, providers.

A message's content is a list of blocks in the hub's own format:
    {"type": "text", "text": "..."}        the visible answer
    {"type": "reasoning", "text": "..."}   the model's thinking (not sent back to a model as input, D14)
    {"type": "tool_call", "id", "name", "input"}           an assistant asks the hub to run a tool (stage 3)
    {"type": "tool_result", "id", "name", "output", "error"}   the hub's answer, in a message of role "tool"
Each provider adapter turns these into its own wire format and back. A tool is described to an adapter as
{name, description, parameters (JSON schema)}.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol

from .. import cancelling
from ..secret_filter import clean

log = logging.getLogger("hub.gateway")


class GatewayError(Exception):
    """Base for gateway problems the API turns into a clean error for the client."""


class ModelNotFound(GatewayError):
    pass


class CloudOff(ModelNotFound):
    """(67.0) «Только локальные модели» is on and the model is a cloud one: it is not asked. A kind of «not found»:
    whoever passes over a model that is not there (the editor's grey text) passes over this one the same way; the
    message is for the window (hub/privacy.py)."""


class ProviderError(GatewayError):
    """The upstream provider refused or failed; `detail` is safe to show. `again`: it may be asked the same after so
    many seconds (`again_in`) - None: asking again changes nothing, or the wait is a long one."""

    def __init__(self, detail: str, *, again: float | None = None):
        super().__init__(detail)
        self.detail = detail
        self.again = again


@dataclass(frozen=True)
class Model:
    id: str  # "<provider>/<model_ref>", e.g. "llama-swap/coder"
    provider: str
    model_ref: str  # the id the provider itself expects
    name: str
    locality: str  # "local" | "cloud"
    capabilities: dict[str, Any] = field(default_factory=dict)
    prices: dict[str, float] = field(default_factory=dict)  # USD per 1M tokens; a long prompt's tier too (long_tier)


@dataclass
class StreamEvent:
    """One piece of a streamed answer.

    kind "loading"   - the provider is still getting ready (llama-swap model swap); not part of the answer
    kind "reasoning" - a thinking delta
    kind "content"   - an answer delta
    kind "end"       - the final event: usage and stats, no text

    The "end" event may also carry why the model stopped (`stop_reason`), the provider's message as received
    (`raw`, stored as is for providers that need their own blocks back, D7/D14) and, when the provider declined
    the request, a safe explanation (`refusal`): the tokens were still spent and must be accounted for.
    """

    kind: str
    text: str = ""
    usage: dict[str, int] | None = None
    stats: dict[str, float] | None = None
    stop_reason: str | None = None
    raw: dict[str, Any] | None = None
    refusal: str | None = None
    tool_calls: list[dict[str, Any]] | None = None  # [{id, name, input}] the model wants run


@dataclass
class Completion:
    """What a finished run produced, assembled from the stream."""

    text: str = ""
    reasoning: str = ""
    usage: dict[str, int] = field(default_factory=dict)
    stats: dict[str, float] = field(default_factory=dict)
    stop_reason: str | None = None
    raw: dict[str, Any] | None = None
    refusal: str | None = None
    cancelled: bool = False
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)  # the answer's parameters it was asked with (D39)
    settings_version: int = 0  # the version of the model's settings in force then
    fallback: dict[str, Any] | None = None  # the spare answered instead of {from, from_name, reason} (D39)
    window: int | None = None  # the context window of the model asked (stage 40)
    shortened: int = 0  # old messages the request was shortened by to fit that window (hub/fit.py)
    provider_error: str = ""  # the service's words when its error cut the answer after it began (C1): BROKE_OFF

    def blocks(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if self.reasoning:
            out.append(reasoning_block(self.reasoning))
        if self.text or not self.tool_calls:
            out.append(text_block(self.text))
        out += [tool_call_block(c["id"], c["name"], c["input"]) for c in self.tool_calls]
        return out


def text_block(text: str) -> dict[str, str]:
    return {"type": "text", "text": text}


def reasoning_block(text: str) -> dict[str, str]:
    return {"type": "reasoning", "text": text}


def tool_call_block(call_id: str, name: str, args: Any) -> dict[str, Any]:
    return {"type": "tool_call", "id": call_id, "name": name, "input": args}


# a call whose arguments did not parse as JSON: {INVALID_JSON: the text as sent} - the chat answers the model why
INVALID_JSON = "__invalid_json__"
# a stream that ended with neither its end mark nor a reason to stop: the server stopped the model midway - llama-swap
# rereading its config after a launch setting changed (portion 8, step 3), a llama-server that died. The window
# writes «ответ оборван» under it (app/presenter.py), its tool calls do not run
BROKE_OFF = "broken_off"
CUT_SHORT = ("max_tokens", "length", "model_context_window_exceeded")  # it stopped at a limit, not at its end


def tool_result_block(call_id: str, name: str, output: str, error: bool = False) -> dict[str, Any]:
    return {"type": "tool_result", "id": call_id, "name": name, "output": output, "error": error}


def blocks_to_prompt_text(blocks: list[dict[str, Any]]) -> str:
    """The text a model should receive as input: visible text only, never reasoning (D14)."""
    return "".join(b.get("text", "") for b in blocks if b.get("type") == "text")


def own_raw(message: dict[str, Any], provider_name: str, call_ids: Any) -> dict[str, Any] | None:
    """The answer a provider gave, as it goes back to that provider unchanged - or None when the turn goes as its
    text and its own calls: another provider's turn, or one whose stored answer holds a call the hub did not keep
    (`call_ids`: the ids of the calls in a raw answer). Such a call never ran - the answer was stopped or broke off
    in it - and has no result: a service refuses the whole request for it, and so every later message of the chat
    (the «Чаты» audit, Ч1). The hub stores no such answer any more; chats stored before are read this way."""
    raw = message.get("provider_raw")
    if not raw or message.get("provider") != provider_name:
        return None
    kept = {call["id"] for call in message.get("tool_calls") or []}
    return raw if all(found in kept for found in call_ids(raw)) else None


# «Продолжить» under an answer the server broke off (portion 9, step 6; Э2): the answer written on is a message of its
# own - messages are only appended (D14) - whose first text block says which one it goes on from; the model's prompt,
# the window and whoever reads «the last answer» take the two as one answer
GOES_ON = "goes_on"


def goes_on(content: list[dict[str, Any]]) -> bool:
    """An assistant message written on from the broken-off one before it."""
    return any(b.get(GOES_ON) for b in content if b.get("type") == "text")


def last_answer(messages: list[Any]) -> str:
    """The text of the conversation's last assistant answer that has any (stored messages, oldest first), with the
    broken-off answers it went on from as one (GOES_ON)."""
    for at in range(len(messages) - 1, -1, -1):
        message = messages[at]
        text = blocks_to_prompt_text(message.content) if message.role == "assistant" else ""
        if not text.strip():
            continue
        while goes_on(messages[at].content) and at > 0 and messages[at - 1].role == "assistant":
            at -= 1
            text = blocks_to_prompt_text(messages[at].content) + text
        return text.strip()
    return ""


PRICES_FRESH_DAYS = 60  # a price table checked longer ago is marked: compare it with the provider's page (20.1)


def long_tier(prices: dict[str, float], over: int, input_x: float, output_x: float) -> dict[str, float]:
    """The prices with a dearer tier for a prompt over `over` tokens - the whole request at it (stage 20.1): input
    and the cache `input_x` times theirs, output `output_x` times. Kept in the same table as `long_over` and
    `long_<part>`, so a user's own price for a part leaves the tier as the provider has it."""
    dearer = {f"long_{k}": round(v * (output_x if k == "output" else input_x), 6) for k, v in prices.items()}
    return {**prices, "long_over": over, **dearer}


def tier(prices: dict[str, float], prompt_tokens: int) -> dict[str, float]:
    """The prices one request pays: the long tier's when its prompt (cache included) is over `long_over` tokens; a
    part the tier does not name keeps its usual price."""
    usual = {k: v for k, v in prices.items() if not k.startswith("long_")}
    over = prices.get("long_over")
    if over is None or prompt_tokens <= over:
        return usual
    return usual | {k.removeprefix("long_"): v for k, v in prices.items() if k.startswith("long_") and k != "long_over"}


def scheduled(
    schedule: list[tuple[str, dict[str, float]]], day: date, asof: str, *, promo_until: str | None = None
) -> tuple[dict[str, float], dict[str, Any]]:
    """A provider's dated prices (an announced rise; a promotion's end - `promo_until`, the day the usual price is
    back): the prices on `day` and what the catalog row says of them (capabilities: `prices_asof` - when the table
    was checked, `prices_ahead` - the changes to come, which the row makes on their day by itself, `on_day`). The
    first entry is the price from before; its date is not looked at."""
    ahead = [{"since": since, "prices": prices, **({"promo_end": True} if since == promo_until else {})}
             for since, prices in schedule[1:]]  # fmt: skip
    caps: dict[str, Any] = {"prices_asof": asof, **({"promo_until": promo_until} if promo_until else {})}
    row = on_day({"prices": schedule[0][1], "capabilities": {**caps, "prices_ahead": ahead}}, day)
    if not row["capabilities"].get("prices_ahead"):
        row["capabilities"].pop("prices_ahead", None)
    return row["prices"], row["capabilities"]


def on_day(model: dict[str, Any], day: date) -> dict[str, Any]:
    """A catalog row on `day` (stage 20.1): a price change it carries that has come is its price now - a hub that
    runs for weeks does not wait for the next catalog read. A promotion that ended after the table was checked says
    so (`promo_ended`): the usual price after it is the provider's from before, and the window asks to compare."""
    caps = model.get("capabilities") or {}
    ahead = caps.get("prices_ahead") or []
    now = day.isoformat()
    come = [change for change in ahead if change["since"] <= now]
    if not come:
        return model
    caps = {**caps, "prices_ahead": [change for change in ahead if change["since"] > now]}
    if not caps["prices_ahead"]:
        del caps["prices_ahead"]
    ended = [change["since"] for change in come if change.get("promo_end")]
    if ended:
        caps.pop("promo_until", None)
        if ended[-1] > str(caps.get("prices_asof") or ""):
            caps["promo_ended"] = ended[-1]
    return {**model, "prices": come[-1]["prices"], "capabilities": caps}


def cost_usd(usage: dict[str, int], prices: dict[str, float]) -> float:
    """USD for one request from its token counts and the model's per-1M prices. Local models cost 0.

    `input_tokens` is the whole prompt; the parts read from or written to the cache are inside it and are
    priced at their own rates - all of it at the long tier's when the prompt is over its line (`tier`). A provider
    that knows the request's price itself - OpenRouter says it, DeepSeek's depends on the hour - puts it in
    `cost_microusd`, which then counts instead.
    """
    if "cost_microusd" in usage:
        return round(usage["cost_microusd"] / 1_000_000, 6)
    if not prices:
        return 0.0
    prices = tier(prices, usage.get("input_tokens", 0))
    cached = usage.get("cached_input_tokens", 0)
    cache_write = usage.get("cache_write_tokens", 0)
    fresh_input = max(usage.get("input_tokens", 0) - cached - cache_write, 0)
    million = 1_000_000
    return round(
        fresh_input / million * prices.get("input", 0)
        + cached / million * prices.get("cache_read", prices.get("input", 0))
        + cache_write / million * prices.get("cache_write", prices.get("input", 0))
        + usage.get("output_tokens", 0) / million * prices.get("output", 0),
        6,
    )


class Provider(Protocol):
    """One model provider. Adapters live next to this file (openai_compat for llama-swap, etc.)."""

    name: str

    async def list_models(self) -> list[Model]: ...

    def accepts(self, model_ref: str) -> frozenset[str]:
        """The answer's parameters this model takes (hub/model_settings.PARAMS): the window shows only these, and
        the gateway sends only these (Claude has no temperature, D15)."""
        ...

    def stream_chat(
        self,
        model_ref: str,
        messages: list[dict[str, Any]],
        effort: str,
        cancel: asyncio.Event,
        tools: list[dict[str, Any]] | None = None,
        params: dict[str, Any] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """Yields StreamEvents for one completion.

        `messages` are {role, content} in OpenAI shape, content being the visible text. An assistant turn may
        also carry "provider" and "provider_raw": the message exactly as that provider returned it. An adapter
        replays its own raw messages (Claude needs its thinking blocks back unchanged, D14) and ignores others.
        An assistant turn may carry "tool_calls" [{id, name, input}]; a turn of role "tool" answers one call:
        {tool_call_id, name, content, is_error}. With `tools`, the model may ask for them; the "end" event then
        lists the calls it made. `params` are the answer's parameters the user set (D39), already cut to what
        `accepts` names; the adapter puts them into its provider's own request.

        Must stop promptly once `cancel` is set, and must end with exactly one kind=="end" event
        (even when cancelled), so the caller always gets final usage and stats.
        """
        ...


async def stream_lines(response: Any) -> AsyncIterator[str]:
    """The lines of a streamed answer (SSE, an httpx response), cut at "\\n" alone - "\\r\\n" too. httpx's own
    `aiter_lines` cuts as `str.splitlines` does: also at U+2028, U+2029, U+0085 and the old control separators, which
    a JSON string may hold as they are - llama.cpp writes a model's text unescaped. A `data:` line cut there was not
    JSON any more, and the whole answer was lost for one sign in it (the «Чаты» audit, Ч8)."""
    held = ""
    async for text in response.aiter_text():
        *whole, held = (held + text).split("\n")
        for line in whole:
            yield line.removesuffix("\r")
    if held:
        yield held.removesuffix("\r")


BUSY = {429, 502, 503, 504, 529}  # the service, not the request: it may take the same in a moment
AGAIN_S, AGAIN_MOST_S = 2.0, 20.0  # the wait when the service says none; a longer one is the person's to wait
AGAIN_TIMES = 2


def again_in(status: int, headers: Any = None, detail: str = "") -> float | None:
    """How long to wait before asking a service the same again: what it says itself - `Retry-After`, Google's
    `retryDelay` - or AGAIN_S; None - not to be asked again by itself (the «Чаты» audit of 2026-12-14, Ч69: only
    Claude's requests were, by its SDK; any other service busy for a second ended the answer)."""
    if status not in BUSY or "insufficient_quota" in detail:
        return None
    said = str((headers or {}).get("retry-after") or "").strip()
    if not said:
        found = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', detail)
        said = found.group(1) if found else ""
    try:
        wait = max(float(said), 0.5) if said else AGAIN_S
    except ValueError:  # a date: as good as «later»
        return None
    return wait if wait <= AGAIN_MOST_S else None


async def asked_again(ask: Callable[[], AsyncIterator[StreamEvent]], cancel: asyncio.Event
                      ) -> AsyncIterator[StreamEvent]:  # fmt: skip
    """The service's answer (`ask` begins it), asked for again - AGAIN_TIMES at most - while it is refused before a
    word of it came and the refusal may pass by itself (`ProviderError.again`). «Стоп» ends the wait."""
    for left in range(AGAIN_TIMES, -1, -1):
        began = False
        try:
            async with contextlib.aclosing(ask()) as stream:
                async for event in stream:
                    began = True
                    yield event
            return
        except ProviderError as exc:
            if began or not left or exc.again is None or cancel.is_set():
                raise
            log.info("%s - asked again in %.1f s", exc.detail, exc.again)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(cancel.wait(), exc.again)
            if cancel.is_set():
                return


SAID_CHARS = 300  # of a service's own words about its refusal
NO_CREDIT = "no credit left on the account"


def refused(short: str, detail: Any) -> str:
    """What the hub makes of a service's refusal, then the service's own words: `detail` is its answer - JSON, whole
    or cut, or the message itself (the «Чаты» audit of 2026-12-14, Ч49: at 401, 403, 404 and 429 they were dropped -
    a country it does not serve, a model's new name, a quota that is the account's and not the minute's). Never the
    request or the key: what looks like a secret is masked."""
    said = clean(" ".join(service_words(detail).split()))
    if len(said) > SAID_CHARS:
        said = said[: SAID_CHARS - 1] + "…"
    return f"{short}: {said}" if said else short


def service_words(detail: Any) -> str:
    text = detail if isinstance(detail, str) else json.dumps(detail or "", ensure_ascii=False)
    try:
        found = json.loads(text)
    except ValueError:  # cut short (the hub reads so much of it), or no JSON at all: a page of a proxy says nothing
        cut = re.search(r'"message"\s*:\s*"((?:[^"\\]|\\.)*)', text)
        return cut.group(1).replace('\\"', '"') if cut else "" if text.lstrip()[:1] in "<{[" else text
    found = found[0] if isinstance(found, list) and found else found
    error = (found.get("error") or found) if isinstance(found, dict) else found
    said = error.get("message") if isinstance(error, dict) else error
    return said if isinstance(said, str) else ""


def stray_error(lines: list[str]) -> dict[str, Any] | None:
    """The error a service wrote into a stream outside its `data:` lines, as plain JSON over one line or several - None
    when those lines are no such thing (an empty line, a comment, `event:`)."""
    try:
        said = json.loads("\n".join(lines)) if lines else None
    except ValueError:
        return None
    said = said[0] if isinstance(said, list) and said else said
    error = said.get("error") if isinstance(said, dict) else None
    return error if isinstance(error, dict) else None


STOP_GRACE_S = 1.0  # after a stop: the time a provider has to see it at its next piece and end with its own count
STOP_LEFT_S = 5.0  # and a provider still going this long after its cancel is left behind (ВО89)


async def until_cancelled(
    events: AsyncIterator[StreamEvent], cancel: asyncio.Event, *, grace: float = STOP_GRACE_S
) -> AsyncIterator[StreamEvent]:
    """A provider's stream (its `stream_chat`) that ends soon after `cancel` is set - even while the provider waits on
    a socket that says nothing, a hung llama-server or a half-open connection to the cloud: the provider looks at
    `cancel` only when a piece comes. The stream is read in a task of its own. After the stop the provider has
    `grace` to end by itself, with its own end and count; one that does not is cancelled in that task - its HTTP
    stream is closed in the task that opened it - and its end is made here: the pieces that came counted as the
    answer's tokens, an estimate, as llama-swap's count of a stopped stream is. A caller that leaves before the end
    closes it (`contextlib.aclosing`), and the provider's task goes with it. The cancel is said again until that task
    has ended (anyio now and then takes one for its own, ВО89), and after STOP_LEFT_S the task is left behind - named
    in the log - and the answer ends without it."""
    queue: asyncio.Queue[StreamEvent | None] = asyncio.Queue()
    left: list[bool] = []

    async def pump() -> None:
        try:
            async with contextlib.aclosing(events):
                async for event in events:
                    queue.put_nowait(event)
        finally:
            queue.put_nowait(None)

    async def stop() -> None:
        await cancel.wait()
        await asyncio.wait({reading}, timeout=grace)
        if not reading.done() and not await cancelling.ended(reading, limit_s=STOP_LEFT_S):
            left.append(True)
            queue.put_nowait(None)  # the answer ends all the same

    reading = asyncio.create_task(pump())
    stopping = asyncio.create_task(stop())
    pieces, ended = 0, False
    try:
        while (event := await queue.get()) is not None:
            pieces += event.kind in ("reasoning", "content")
            ended = ended or event.kind == "end"
            yield event
        if not left:
            await asyncio.wait({reading})
        if not left and not reading.cancelled():
            reading.result()  # the provider's own error goes on to the caller
        elif not ended:
            yield StreamEvent("end", usage={"output_tokens": pieces, "estimated": 1}, stats={})
    finally:
        going = (stopping,) if left else (stopping, reading)
        await cancelling.ended(*(task for task in going if not task.done()), limit_s=STOP_LEFT_S)
