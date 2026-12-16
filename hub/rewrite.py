"""The model edits the selection in the window's editor (D47, step 14.7): Ctrl+I, «что сделать».

The role «Правка в редакторе» (`edit`) gets the selected code between <SELECTION> marks, with some code around it,
the file's path and the person's words; it answers with the replacement alone. The window shows it as a diff in the
text, and the person takes it (one undo step) or not; the file is saved by them, so there is no approval card.

Asked by the person, a local model may be loaded for it (unlike the grey text, hub/completion.py). Where the code goes
is as everywhere (D10, D12): a cloud model only for a project that allows the cloud, through the secret filter; a
secret file is not edited. The request is in the usage table.

(72.5) A selection of a chat's canvas too (`rewrite_canvas`): text, not code, by the chat's own model (В4 of stage
72); a cloud model not for a chat over a project closed to the cloud, the text through the secret filter.
"""

from __future__ import annotations

import asyncio
import re
import time
from typing import Any

from common.i18n import N_, tr

from . import store
from .completion import chosen
from .db import Database
from .gateway.base import cost_usd
from .gateway.registry import Gateway
from .projects import Project
from .secret_filter import clean, is_secret_file

ROLE = "edit"
AROUND = 2000  # characters of code before and after the selection that go with it
TIMEOUT_S = 120.0
PROMPT = (
    "You edit code as the user asks. Reply with only the code that replaces the part between <SELECTION> and "
    "</SELECTION> - no explanation, no Markdown fence, nothing from before or after it. Keep its indentation."
)
PROMPT_TEXT = (
    "You edit a document as the user asks. Reply with only the text that replaces the part between <SELECTION> and "
    "</SELECTION> - no explanation, no quotes or fence around it, nothing from before or after it. Keep its language, "
    "its Markdown and its line breaks unless asked to change them."
)
REFUSALS = {
    "no_model": N_("Правка: модель не выбрана — роль «Правка в редакторе» в настройках моделей"),
    "no_chat_model": N_("Правка: у чата нет модели — выберите её у поля ввода"),
    "closed": N_("Правка: облачная модель, а в чате проект только для этого компьютера (D10)"),
    "off": N_("Правка: модель недоступна"),
    "local_only": N_("Правка: облачная модель, а проект — только локально (D10)"),
    "secret": N_("Правка: файлы с секретами модели не правят"),
}
FENCE = re.compile(r"^\s*```[\w+-]*\n(?P<code>.*?)\n?```\s*$", re.DOTALL)


class Refused(Exception):
    def __init__(self, reason: str):
        super().__init__(tr(REFUSALS[reason]))
        self.reason = reason


def unfenced(text: str) -> str:
    """The code without a Markdown fence a model put round it anyway."""
    found = FENCE.match(text)
    return found.group("code") if found else text


async def rewrite(db: Database, gateway: Gateway, project: Project, path: str, selected: str, before: str,
                  after: str, instruction: str) -> dict[str, Any]:  # fmt: skip
    """{replacement, model}; Refused when it may not be done."""
    if is_secret_file(path):
        raise Refused("secret")
    model_id = await db.acall(lambda conn: chosen(conn, ROLE))
    if not model_id:
        raise Refused("no_model")
    return await _asked(db, gateway, model_id, project.cloud_ok, "local_only", PROMPT, f"File: {path}", selected,
                        before, after, instruction)  # fmt: skip


async def rewrite_canvas(db: Database, gateway: Gateway, model_id: str, cloud_ok: bool, title: str, selected: str,
                         before: str, after: str, instruction: str) -> dict[str, Any]:  # fmt: skip
    """(72.5) A selection of a canvas: {replacement, model}; Refused when it may not be done. `cloud_ok` - no project
    of the chat is closed to the cloud."""
    if not model_id:
        raise Refused("no_chat_model")
    return await _asked(db, gateway, model_id, cloud_ok, "closed", PROMPT_TEXT, f"Document: {title}", selected, before,
                        after, instruction)  # fmt: skip


async def _asked(db: Database, gateway: Gateway, model_id: str, cloud_ok: bool, closed: str, prompt: str, head: str,
                 selected: str, before: str, after: str, instruction: str) -> dict[str, Any]:  # fmt: skip
    model = await db.acall(lambda conn: store.get_model(conn, model_id))
    if model is None or not model["enabled"]:
        raise Refused("off")
    if model["locality"] == "cloud":
        if not cloud_ok:
            raise Refused(closed)
        selected, before, after, instruction = clean(selected), clean(before), clean(after), clean(instruction)
    provider, ref = gateway.resolve(model_id)
    messages = [{"role": "system", "content": prompt},
                {"role": "user", "content": f"{head}\nWhat to do: {instruction}\n\n{before[-AROUND:]}<SELECTION>"
                                            f"{selected}</SELECTION>{after[:AROUND]}"}]  # fmt: skip
    pieces: list[str] = []
    usage: dict[str, int] = {}
    began = time.monotonic()
    cancel = asyncio.Event()

    async def run() -> None:
        async for event in provider.stream_chat(ref, messages, "low", cancel):
            if event.kind == "content":
                pieces.append(event.text)
            elif event.kind == "end" and event.usage:
                usage.update(event.usage)

    try:
        await asyncio.wait_for(run(), TIMEOUT_S)
    finally:
        cancel.set()
        meta = {"kind": "edit", "stats": {"total_s": round(time.monotonic() - began, 3)}}
        await db.acall(lambda conn: store.record_usage(
            conn, client_id=None, conversation_id=None, message_id=None, model_id=model_id, usage=usage,
            cost_usd=cost_usd(usage, model["prices"]), meta=meta))  # fmt: skip
    return {"replacement": unfenced("".join(pieces)), "model": model_id}
