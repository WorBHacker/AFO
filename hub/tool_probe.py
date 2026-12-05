"""(«Стабилизация» portion 9, step 5: recommendation Ц2) Whether a model calls tools - asked of it once, by the
person's button in its sheet: one short request with one harmless tool. The mark «с инструментами» said only what the
chat template takes (portion 6); a template may take tools while the model writes its calls as text (Flash-Next, 61.6)
or calls none. What the probe found is kept per model and shown instead; the person's own «Инструменты: да/нет» stays
above both (the models' catalog, hub/api/models.py)."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from typing import Any

from .db import utc_now
from .gateway import GatewayError

SETTING = "models.tool_probe"  # {model_id: {"result", "at"}} in the hub's settings table
RESULTS = ("native", "text", "none")  # a real call; a call written in its text (the hub reads it, 61.6); none
PROBE_S = 300.0  # a local model may load for minutes (as «Проверить»)
# (portion 10, step 1: А3) a local model's answer to the probe at most this long: whether it called the tool shows at
# once - a model that does not stop (llama3.1-8b-text: it goes on with the text) wrote to the end of its window, 132 s
# on the live check; a thinking model's short reasoning on «low» fits in it. A cloud one is not capped: its provider
# may want room for its thinking budget
PROBE_TOKENS = 1024
TOOL: dict[str, Any] = {
    "name": "get_time",
    "description": "The current date and time on the user's computer. Call it to know the time; nothing else does.",
    "parameters": {"type": "object", "properties": {}, "required": []},
}
ASK = "What time is it on my computer right now? Call the get_time tool to find out - do not guess."


def results(conn: sqlite3.Connection) -> dict[str, dict[str, str]]:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (SETTING,)).fetchone()
    found = json.loads(row["value"]) if row else {}
    return found if isinstance(found, dict) else {}  # a row written over by something else (the settings' audit, Н3)


def keep(conn: sqlite3.Connection, model_id: str, result: str) -> dict[str, str]:
    found = {**results(conn), model_id: {"result": result, "at": utc_now()}}
    conn.execute("INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET"
                 " value = excluded.value, updated_at = excluded.updated_at",
                 (SETTING, json.dumps(found, ensure_ascii=False), utc_now()))  # fmt: skip
    return found[model_id]


async def probe(gateway: Any, model_id: str, *, local: bool = False) -> str:
    """One request with TOOL: "native" - it called it; "text" - it wrote the call in its answer (61.6: the hub's
    llama-swap provider reads such a call, its id `text_call_…`); "none" - it answered without, or a `local` model
    reached PROBE_TOKENS without a call. Raises GatewayError (and TimeoutError) when the model does not answer."""
    provider, ref = gateway.resolve(model_id)
    capped = {"params": {"max_tokens": PROBE_TOKENS}} if local and "max_tokens" in gateway.accepts(model_id) else {}
    end = None
    async with asyncio.timeout(PROBE_S):
        async for event in provider.stream_chat(ref, [{"role": "user", "content": ASK}], "low", asyncio.Event(),
                                                tools=[TOOL], **capped):  # fmt: skip
            if event.kind == "end":
                end = event
    if end is None:
        raise GatewayError("the model's answer ended with nothing")
    calls = [c for c in end.tool_calls or [] if c.get("name") == TOOL["name"]]
    if not calls:
        return "none"
    return "text" if str(calls[0].get("id", "")).startswith("text_call_") else "native"
