"""(Stage 81) «Совет моделей»: more answers to the question of one answer, from other models - beside it, as tabs; the
chat's history keeps the main answer only (decision В1), so the next turn knows that one alone. A council's model
answers with text only, the same history and question, no tools (В2): three models would edit the files three times.

Each answer streams on its own way and its own events (council.delta, .done, .error) - the chat's one answer is not
touched; two cloud models answer at once, local ones in turn (one local council answer at a time, after the chat's
own answer), and a stop ends one answer only. A cloud model is refused where a local one has seen a project closed to
the cloud (as the chat itself, D10); a question larger than the model's window is said, not cut silently. The price
is reckoned before a start; the summary - what they agree on, where they differ, by the models' names - is asked of
the chat's model (В3), and identical answers need no question: «расхождений нет»."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import uuid
from typing import Any

from common.i18n import tr

from . import budgets, fit, model_settings, personal, store
from .db import Database, utc_now
from .events import EventBus
from .gateway.base import GatewayError, cost_usd

log = logging.getLogger("hub.council")

MOST = 3  # (В4) models in a council, the chat's own among them
SUBSCRIPTIONS = ("claude-code", "chatgpt")  # Claude Code and ChatGPT through Codex: not in a council at its first step
REPLY_TOKENS = 4000
SUMMARY_SYSTEM = (
    "You compare the answers several models gave to the same question. Answer with JSON only: "
    '{"agree": ["a point all of them agree on", ...], "differ": [{"point": "where they differ", '
    '"positions": {"<model name>": "what it says", ...}}]}. Differences in wording are not differences. In the '
    "question's language."
)


class CouncilError(ValueError):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _row(row: Any) -> dict[str, Any]:
    return dict(row)


def answers_of(conn: Any, message_id: int) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM council_answers WHERE message_id = ? ORDER BY created_at, rowid",
                        (message_id,)).fetchall()  # fmt: skip
    return [_row(r) for r in rows]


def summary_of(conn: Any, message_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM council_summaries WHERE message_id = ?", (message_id,)).fetchone()
    if row is None:
        return None
    return {"model_id": row["model_id"], "agree": json.loads(row["agree"]), "differ": json.loads(row["differ"]),
            "created_at": row["created_at"]}  # fmt: skip


def of_chat(conn: Any, conversation_id: str) -> dict[str, dict[str, Any]]:
    """Every answer's council in the chat, by the answer's message: {answers, summary}."""
    out: dict[str, dict[str, Any]] = {}
    for row in conn.execute("SELECT * FROM council_answers WHERE conversation_id = ? ORDER BY created_at, rowid",
                            (conversation_id,)).fetchall():  # fmt: skip
        out.setdefault(str(row["message_id"]), {"answers": [], "summary": None})["answers"].append(_row(row))
    for key in out:
        out[key]["summary"] = summary_of(conn, int(key))
    return out


def text_of(message: Any) -> str:
    return "\n".join(b.get("text", "") for b in message.content if b.get("type") == "text").strip()


def history_before(conn: Any, message_id: int) -> tuple[str, list[dict[str, str]], Any]:
    """The chat's history up to the answer (not with it): text only - no tools, no calls, no pictures (В2)."""
    row = conn.execute("SELECT conversation_id, seq, role FROM messages WHERE id = ?", (message_id,)).fetchone()
    if row is None or row["role"] != "assistant":
        raise CouncilError(tr("нет такого ответа"), 404)
    history = []
    for message in store.get_messages(conn, row["conversation_id"]):
        if message.seq >= row["seq"]:
            break
        if message.role in ("user", "assistant") and (text := text_of(message)):
            history.append({"role": message.role, "content": text})
    while history and history[-1]["role"] != "user":  # the question is the last person's words
        history.pop()
    if not history:
        raise CouncilError(tr("у этого ответа нет вопроса"))
    main = store.get_messages(conn, row["conversation_id"])
    return row["conversation_id"], history, next((m for m in main if m.id == message_id), None)


class Council:
    def __init__(self, db: Database, bus: EventBus, gateway: Any, judge: Any, chat: Any):
        self._db = db
        self._bus = bus
        self._gateway = gateway
        self.judge = judge
        self.chat = chat
        self._going: dict[str, tuple[asyncio.Task, asyncio.Event]] = {}
        self._local = asyncio.Lock()  # (В4) one local council answer at a time

    async def ask(self, message_id: int, model_id: str, *, force: bool = False) -> dict[str, Any]:
        """Another model's answer to that answer's question - started, its row returned at once. (81.3) A budget its
        answer may cross is said before the start (status 402); `force` - the person said «Отправить» anyway."""

        def prepare(conn):
            conversation_id, history, _main = history_before(conn, message_id)
            model = store.get_model(conn, model_id)
            if model is None or not model["enabled"]:
                raise CouncilError(tr("модель «{model}» сейчас недоступна", model=model_id))
            if model["provider"] in SUBSCRIPTIONS:  # (risk 5) a subscription's agent, not a plain text answer
                raise CouncilError(tr("подписки в совет не входят — выберите модель с ключом или локальную"))
            if len(answers_of(conn, message_id)) >= MOST - 1:
                raise CouncilError(tr("в совете уже {count} модели — больше нельзя", count=MOST))
            return conversation_id, history, model

        conversation_id, history, model = await self._db.acall(prepare)
        if model["locality"] == "cloud" and self.chat is not None:
            try:
                await self.chat._check_cloud(conversation_id)  # (D10) as the chat itself refuses
            except GatewayError as exc:
                raise CouncilError(str(exc), 409) from exc
        accepts = self._gateway.accepts(model_id)

        def setup(conn):
            from .chat import _answer_setup

            return _answer_setup(conn, conversation_id, model_id, accepts)[0]

        system = await self._db.acall(setup)
        messages = [{"role": "system", "content": system}, *history]
        window = (model.get("capabilities") or {}).get("context")
        if window and fit.estimate(messages) + 512 > window:  # (risk 4) said, not cut silently
            raise CouncilError(tr("Этой модели вопрос не поместился: её окно {window} токенов", window=window))
        if model["prices"] and not force:
            usd = budgets.upper_cost(model, fit.estimate(messages), {"max_tokens": REPLY_TOKENS})
            over = await self._db.acall(lambda conn: budgets.too_dear(conn, model_id, usd))
            if over:
                raise CouncilError(budgets.held_back(over, f"«{model['name']}»"), 402)
        answer_id = uuid.uuid4().hex[:12]
        await self._db.acall(lambda conn: conn.execute(
            "INSERT INTO council_answers (id, message_id, conversation_id, model_id, status, created_at) VALUES"
            " (?, ?, ?, ?, 'running', ?)", (answer_id, message_id, conversation_id, model_id, utc_now())))  # fmt: skip
        cancel = asyncio.Event()
        task = asyncio.create_task(self._answer(answer_id, model, messages, cancel))
        self._going[answer_id] = (task, cancel)
        task.add_done_callback(lambda _t: self._going.pop(answer_id, None))
        found = await self._db.acall(lambda conn: _row(conn.execute("SELECT * FROM council_answers WHERE id = ?",
                                                                    (answer_id,)).fetchone()))  # fmt: skip
        await self._bus.publish("council.started", {"answer": found}, persist=False)
        return found

    async def cancel(self, answer_id: str) -> bool:
        going = self._going.get(answer_id)
        if going is None:
            return False
        going[1].set()
        await asyncio.wait({going[0]}, timeout=10)
        return True

    async def close(self) -> None:
        for task, cancel in list(self._going.values()):
            cancel.set()
            task.cancel()

    async def _answer(self, answer_id: str, model: dict[str, Any], messages: list[dict[str, str]],
                      cancel: asyncio.Event) -> None:  # fmt: skip
        local = model["locality"] != "cloud"
        conversation_id = await self._db.acall(lambda conn: conn.execute(
            "SELECT conversation_id FROM council_answers WHERE id = ?", (answer_id,)).fetchone()[0])  # fmt: skip
        text: list[str] = []
        status, error, spent = "done", "", 0.0
        table = None
        if not local:  # (83.6) «Фильтр личного»: the chat's labels go to a cloud model, the values stay here
            messages, table = await self._db.acall(lambda conn: personal.prepare(conn, conversation_id, messages))
        unmask = personal.Unmasker(table) if table is not None else None
        try:
            async with self._local if local else contextlib.nullcontext():
                if local:  # after the chat's own answer: one model on the card at a time
                    while self.chat is not None and conversation_id in self.chat.busy and not cancel.is_set():
                        await asyncio.sleep(0.2)
                provider, ref = self._gateway.resolve(model["id"])
                params = model_settings.clean_params(
                    (await self._db.acall(lambda conn: model_settings.current(conn, model["id"])))[1].get("params")
                    or {}, self._gateway.accepts(model["id"]))  # fmt: skip
                if "max_tokens" in self._gateway.accepts(model["id"]):
                    params["max_tokens"] = min(params.get("max_tokens") or REPLY_TOKENS, REPLY_TOKENS)
                extra = {"params": params} if params else {}
                end = None
                async with contextlib.aclosing(
                    provider.stream_chat(ref, messages, "medium", cancel, **extra)
                ) as events:
                    async for event in events:
                        if cancel.is_set():
                            break
                        if event.kind == "content":
                            piece = unmask.feed(event.text) if unmask else event.text
                            text.append(piece)
                            if piece:
                                await self._bus.publish("council.delta", {"answer_id": answer_id, "text": piece},
                                                        persist=False)  # fmt: skip
                        elif event.kind == "end":
                            end = event
                if unmask is not None and (held := unmask.flush()):
                    text.append(held)
                    await self._bus.publish("council.delta", {"answer_id": answer_id, "text": held}, persist=False)
                usage = (end.usage if end else None) or {}
                spent = cost_usd(usage, model["prices"])

                def write(conn):
                    store.record_usage(conn, client_id=None, conversation_id=conversation_id, message_id=None,
                                       model_id=model["id"], usage=usage, cost_usd=spent,
                                       meta={"kind": "council", "answer_id": answer_id})  # fmt: skip
                    return budgets.crossed(conn, model["id"], spent)

                for kind, budget in await self._db.acall(write):
                    await self._bus.publish(f"budget.{kind}", {"model_id": model["id"], "budget": budget})
                if cancel.is_set():
                    status = "cancelled"
        except asyncio.CancelledError:
            status = "cancelled"
        except Exception as exc:  # one council answer's failure: said in its tab, the rest go on
            status, error = "error", str(exc)[:500] or type(exc).__name__
        await self._db.acall(lambda conn: conn.execute(
            "UPDATE council_answers SET status = ?, text = ?, error = ?, cost_usd = ?, ended_at = ? WHERE id = ?",
            (status, "".join(text), error, spent, utc_now(), answer_id)))  # fmt: skip
        found = await self._db.acall(lambda conn: _row(conn.execute("SELECT * FROM council_answers WHERE id = ?",
                                                                    (answer_id,)).fetchone()))  # fmt: skip
        await self._bus.publish("council.error" if status == "error" else "council.done", {"answer": found})

    async def summarize(self, message_id: int) -> dict[str, Any]:
        """(81.5) What the answers agree on, where they differ - by the models' names. Identical answers: none."""

        def gather(conn):
            _conversation_id, history, main = history_before(conn, message_id)
            done = [a for a in answers_of(conn, message_id) if a["status"] == "done" and a["text"].strip()]
            names = {m["id"]: m["name"] for m in store.list_models(conn, enabled_only=False)}
            return history[-1]["content"], main, done, names

        question, main, done, names = await self._db.acall(gather)
        if main is None or not done:
            raise CouncilError(tr("для сводки нужен хотя бы один ответ совета"))
        said = [(names.get(main.model_id or "", main.model_id or "?"), text_of(main))] + [
            (names.get(a["model_id"], a["model_id"]), a["text"]) for a in done]  # fmt: skip
        if len({" ".join(t.casefold().split()) for _n, t in said}) == 1:  # the same words: nothing to ask
            agree, differ, model_id = [tr("ответы совпадают")], [], main.model_id or ""
        else:
            prompt = f"The question: {question}\n\n" + "\n\n".join(f"Answer of «{n}»:\n{t}" for n, t in said)
            model_id = main.model_id or ""
            found = await self.judge.complete(model_id, SUMMARY_SYSTEM, prompt, read_summary, conversation_id=None,
                                              meta={"kind": "council", "step": "summary"},
                                              form='{"agree": [...], "differ": [...]}', max_tokens=1500)  # fmt: skip
            agree, differ = found["agree"], found["differ"]
        await self._db.acall(lambda conn: conn.execute(
            "INSERT INTO council_summaries (message_id, model_id, agree, differ, created_at) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT (message_id) DO UPDATE SET model_id = excluded.model_id, agree = excluded.agree,"
            " differ = excluded.differ, created_at = excluded.created_at",
            (message_id, model_id, json.dumps(agree, ensure_ascii=False), json.dumps(differ, ensure_ascii=False),
             utc_now())))  # fmt: skip
        summary = await self._db.acall(lambda conn: summary_of(conn, message_id))
        await self._bus.publish("council.summary", {"message_id": message_id, "summary": summary}, persist=False)
        return summary  # type: ignore[return-value]

    async def estimate(self, conversation_id: str, model_ids: list[str], text: str) -> dict[str, Any]:
        """(81.3) What the council's next question costs at most, model by model; the budgets it would go over -
        asked before the start; whether local models answer in turn."""

        def reckon(conn):
            history = [{"role": m.role, "content": text_of(m)} for m in store.get_messages(conn, conversation_id)
                       if m.role in ("user", "assistant")]  # fmt: skip
            history.append({"role": "user", "content": text})
            tokens = fit.estimate(history)
            rows, over = [], []
            for model_id in model_ids[:MOST]:
                model = store.get_model(conn, model_id)
                if model is None:
                    continue
                params = model_settings.current(conn, model_id)[1].get("params") or {}
                usd = budgets.upper_cost(model, tokens, {**params, "max_tokens": REPLY_TOKENS}) if model["prices"] \
                    else 0.0  # fmt: skip
                rows.append({"id": model_id, "name": model["name"], "usd": round(usd, 4),
                             "local": model["locality"] != "cloud"})  # fmt: skip
                if usd and (dear := budgets.too_dear(conn, model_id, usd)):
                    over.append(budgets.held_back(dear, f"«{model['name']}»"))
            return rows, over

        rows, over = await self._db.acall(reckon)
        return {"models": rows, "total_usd": round(sum(r["usd"] for r in rows), 4), "over": over,
                "local_turns": sum(1 for r in rows if r["local"]) > 1}  # fmt: skip


SUMMARY_KEYS = ("agree", "differ")


def read_summary(text: str) -> dict[str, Any] | None:
    found = re.search(r"\{.*\}", text or "", re.S)
    if not found:
        return None
    try:
        data = json.loads(found.group(0))
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    agree = [str(a)[:400] for a in data.get("agree") or [] if str(a).strip()][:10]
    differ = []
    for item in data.get("differ") or []:
        if isinstance(item, dict) and str(item.get("point") or "").strip():
            positions = item.get("positions") if isinstance(item.get("positions"), dict) else {}
            differ.append({"point": str(item["point"])[:400],
                           "positions": {str(k)[:80]: str(v)[:400] for k, v in positions.items()}})  # fmt: skip
    return {"agree": agree, "differ": differ[:10]}
