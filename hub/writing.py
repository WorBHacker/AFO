"""The answers being written now, as far as they have come (the «Чаты» audit of 2026-12-14, Ч63).

An answer goes out as it comes (`chat.delta`, live only) and is stored when it has ended: a window that opens its chat
in the middle - or comes back after a break of the link - knew only what came after. Each delta says where in the
answer it stands (`at`), and a read of the chat (`GET /v1/conversations/{id}`, `writing`) what has been written by
then: from the two the window has the whole, and no word twice.
"""

from __future__ import annotations

from typing import Any

from .events import EventBus

KINDS = {"content": "text", "reasoning": "reasoning"}  # a delta's kind -> its part of the read


class Writing:
    def __init__(self, bus: EventBus):
        self._bus = bus
        self._now: dict[str, dict[str, Any]] = {}

    async def delta(self, conversation_id: str, model_id: str, kind: str, text: str) -> None:
        part = KINDS[kind]
        answer = self._now.setdefault(conversation_id, {"model_id": model_id, "text": [], "reasoning": [], "at": {}})
        at = answer["at"].get(part, 0)
        answer[part].append(text)  # before it goes out: a read between the two has it, and its `at` says so
        answer["at"][part] = at + len(text)
        payload = {"conversation_id": conversation_id, "kind": kind, "text": text, "at": at}
        await self._bus.publish("chat.delta", payload, persist=False)

    def over(self, conversation_id: str) -> None:
        """This answer has ended (or this step of one): it is stored next, and what comes after begins anew."""
        self._now.pop(conversation_id, None)

    def of(self, conversation_id: str) -> dict[str, Any] | None:
        answer = self._now.get(conversation_id)
        if answer is None:
            return None
        return {"model_id": answer["model_id"], "text": "".join(answer["text"]),
                "reasoning": "".join(answer["reasoning"])}  # fmt: skip
