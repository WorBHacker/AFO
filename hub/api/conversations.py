"""/v1/conversations - chats and their messages; posting a message starts a streamed assistant reply.

The reply itself streams over the WebSocket /v1/events (chat.* events), not over this HTTP response:
POST .../messages returns at once with the stored user message, and the answer follows as events.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, model_validator

from .. import checkpoints, links, personas, retention, sandbox, store
from ..auth import APP_CLIENT, Client
from ..chat import DEFAULT_EFFORT, BudgetReached, _attached
from ..gateway import GatewayError
from ..telegram_chat import CONVERSATION_KEY as TELEGRAM_CHAT
from .deps import Words, own_conversation, require_client

router = APIRouter(prefix="/v1")
log = logging.getLogger("hub.conversations")

EFFORTS = {"low", "medium", "high", "xhigh", "max"}


class NewConversation(BaseModel):
    title: Words = ""
    home_project: str | None = None  # a session of this project: it lives in «Проекты» (2026-10-28)


class ConversationPatch(BaseModel):
    title: Words = Field(max_length=200)


class SentFile(BaseModel):
    name: Words = Field(min_length=1, max_length=300)
    data: str | None = None  # the file's bytes, base64
    # (71.7) or where the file lies on this computer - the window's alone to say (`send_message`): the hub reads it
    # itself, and a document may then be heavier than a message carries
    path: str = Field(default="", max_length=4096)

    @model_validator(mode="after")
    def its_bytes_or_its_path(self) -> SentFile:
        if self.data is None and not self.path:
            raise ValueError("a file comes with its data or its path")
        return self


class SendMessage(BaseModel):
    content: Words = ""  # may be empty when files go with it
    model_id: str = Field(min_length=1)
    effort: str = DEFAULT_EFFORT
    confirm_over_budget: bool = False  # the user saw that a budget is used up and sends anyway
    files: list[SentFile] = Field(default_factory=list)  # files and pictures sent with it (2026-10-29)


def _listed(conn) -> list[dict]:
    """The chats, the chat «Telegram» marked (69.9): the window shows it with its own mark."""
    rows = store.list_conversations(conn)
    kept = conn.execute("SELECT value FROM settings WHERE key = ?", (TELEGRAM_CHAT,)).fetchone()
    phone = json.loads(kept["value"]) if kept else None
    return [r | {"telegram": r["id"] == phone} for r in rows]


@router.get("/conversations")
async def list_conversations(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    rows = await request.app.state.db.acall(_listed)
    busy = request.app.state.chat.busy
    if client.name != APP_CLIENT:  # another client: only what it began (D46)
        mine = await request.app.state.db.acall(lambda conn: store.owned_conversations(conn, client.id))
        rows, busy = [r for r in rows if r["id"] in mine], [c for c in busy if c in mine]
    return {"conversations": rows, "busy": busy}


@router.post("/conversations", status_code=201)
async def create_conversation(
    body: NewConversation, request: Request, client: Annotated[Client, Depends(require_client)]
) -> dict:
    def make(conn):
        if body.home_project and conn.execute("SELECT 1 FROM projects WHERE id = ?", (body.home_project,)).fetchone() \
                is None:  # fmt: skip
            return None
        return store.create_conversation(conn, title=body.title, home_project=body.home_project,
                                         client_id=None if client.name == APP_CLIENT else client.id)  # fmt: skip

    cid = await request.app.state.db.acall(make)
    if cid is None:
        raise HTTPException(status_code=404, detail="no such project")
    return {"id": cid}


@router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: str, request: Request, client: Annotated[Client, Depends(require_client)]
) -> dict:
    await own_conversation(request, client, conversation_id)

    def read(conn):
        title = store.get_title(conn, conversation_id)
        if title is None:
            return None
        usage = store.usage_by_message(conn, conversation_id)
        messages = [{**m.to_json(), "usage": usage.get(m.id)} for m in store.get_messages(conn, conversation_id)]
        return (
            title,
            messages,
            store.conversation_projects(conn, conversation_id),
            with_map(conn, conversation_id, store.context_settings(conn, conversation_id)),
            store.context_fill(conn, conversation_id),
            store.last_error(conn, conversation_id),
            conn.execute("SELECT model_choice FROM conversations WHERE id = ?", (conversation_id,)).fetchone()[0],
            personas.of_chat(conn, conversation_id),
        )

    found = await request.app.state.db.acall(read)
    if found is None:
        raise HTTPException(status_code=404, detail="no such conversation")
    title, messages, attached, settings, fill, error, choice, persona = found
    busy = conversation_id in request.app.state.chat.busy
    return {
        "id": conversation_id,
        "title": title,
        "messages": messages,
        "projects": attached,
        "context": settings,
        "fill": fill,  # how full the model's window is after the last answer (stage 40)
        "busy": busy,
        "writing": request.app.state.chat.written(conversation_id) if busy else None,  # the answer so far (Ч63)
        # (Ч2) the error its last answer ended with, nothing stored since - it is kept as an event only, and a chat
        # opened after it showed a question with nothing under it; none while an answer is being written
        "error": None if busy else error,
        "model_choice": choice,  # (82.2) «auto» - the chat is «Авто»; None - it goes on with its last answer's model
        # (90.2) a persona's chat: who, its greeting as the chat's opening, its portrait
        "persona": {k: persona[k] for k in ("id", "name", "greeting", "portrait")} if persona else None,
    }


class Pinned(BaseModel):
    project_id: str
    path: str


class ContextSettings(BaseModel):
    map: bool | None = None
    live: bool | None = None
    pinned: list[Pinned] | None = None
    mode: Literal["read_only", "ask", "sandbox", "trusted"] | None = None  # the chat's rights (D17, 9.4b)
    instructions: Words | None = None  # the chat's own system prompt (D39)
    preset: Literal["", "precise", "balanced", "creative"] | None = None  # over the model's parameters
    refusal_vector: Literal["", "on", "off"] | None = None  # Strata's refusal vector for this chat; '' - as the model
    map_projects: list[str] | None = None  # the projects of its map, ticked by the user («Стабилизация», portion 5)
    map_default: bool = False  # the map's projects as by default again: the chat's own and those linked to them


def with_map(conn, conversation_id: str, settings: dict) -> dict:
    """A chat's context settings with its map as it is now (`map_shown`: the projects on it; `map_chosen`: the user
    ticked them - else the chat's own projects and those linked to them, `links.chat_map`)."""
    shown, chosen = links.chat_map(conn, conversation_id)
    return {**settings, "map_shown": shown, "map_chosen": chosen}


@router.put("/conversations/{conversation_id}/context")
async def set_context(
    conversation_id: str, body: ContextSettings, request: Request, client: Annotated[Client, Depends(require_client)]
) -> dict:
    """What the chat's context includes from its next message on (D22): the map and its projects, the live state,
    pinned files."""
    if client.name != APP_CLIENT:
        raise HTTPException(status_code=403, detail="only the desktop app may change a chat's context")
    pinned = [p.model_dump() for p in body.pinned] if body.pinned is not None else None

    def write(conn):
        if store.get_title(conn, conversation_id) is None:
            return None
        settings = store.set_context_settings(conn, conversation_id, map=body.map, live=body.live, pinned=pinned,
                                              mode=body.mode, instructions=body.instructions, preset=body.preset,
                                              refusal_vector=body.refusal_vector, map_projects=body.map_projects,
                                              map_default=body.map_default)  # fmt: skip
        return with_map(conn, conversation_id, settings)

    settings = await request.app.state.db.acall(write)
    if settings is None:
        raise HTTPException(status_code=404, detail="no such conversation")
    if body.mode is not None:  # the rights hold at once, for a card open right now too (0.1.17)
        await request.app.state.chat.mode_changed(conversation_id)
    return settings


class ProjectList(BaseModel):
    project_ids: list[str]


@router.put("/conversations/{conversation_id}/projects")
async def attach_projects(
    conversation_id: str, body: ProjectList, request: Request, client: Annotated[Client, Depends(require_client)]
) -> dict:
    """The projects this chat works with (D27): its tools reach only these, its prompt describes them."""
    if client.name != APP_CLIENT:
        raise HTTPException(status_code=403, detail="only the desktop app may change a chat's projects")

    def write(conn):
        if store.get_title(conn, conversation_id) is None:
            return None
        return store.set_conversation_projects(conn, conversation_id, body.project_ids)

    attached = await request.app.state.db.acall(write)
    if attached is None:
        raise HTTPException(status_code=404, detail="no such conversation")
    await request.app.state.bus.publish(
        "chat.projects", {"conversation_id": conversation_id, "projects": attached}, persist=False
    )
    return {"projects": attached}


@router.patch("/conversations/{conversation_id}")
async def rename_conversation(
    conversation_id: str, body: ConversationPatch, request: Request, client: Annotated[Client, Depends(require_client)]
) -> dict:
    await own_conversation(request, client, conversation_id)
    title = body.title.strip()
    renamed = await request.app.state.db.acall(lambda conn: store.set_title(conn, conversation_id, title))
    if not renamed:
        raise HTTPException(status_code=404, detail="no such conversation")
    await request.app.state.bus.publish("chat.titled", {"conversation_id": conversation_id, "title": title})
    return {"id": conversation_id, "title": title}


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: str, request: Request, client: Annotated[Client, Depends(require_client)]
) -> None:
    await own_conversation(request, client, conversation_id)
    chat = request.app.state.chat
    chat.after_turn.pop(conversation_id, None)  # nothing waits for its turn now (19.7)
    # an agent's run stops first: one waiting for the GPU would take it with its row gone, and keep it
    await request.app.state.agents.chat_deleting(conversation_id)
    # and the chat goes once its answer has ended (portion 9, step 1): else the answer's end writes into nothing
    if not await chat.ended(conversation_id):
        log.warning("the answer in %s did not end within its time: the chat is deleted under it", conversation_id)
    await request.app.state.agents.chat_deleted(conversation_id)  # a batch's task: its row while it is found
    attached = await request.app.state.db.acall(lambda conn: _attached(conn, conversation_id))
    checkpoints_of = await request.app.state.db.acall(lambda conn: _goal_checkpoints(conn, conversation_id))
    files = await request.app.state.db.acall(lambda conn: store.blobs_of(conn, conversation_id))
    deleted = await request.app.state.db.acall(lambda conn: store.delete_conversation(conn, conversation_id))
    if not deleted:
        raise HTTPException(status_code=404, detail="no such conversation")
    if chat.blobs is not None:
        await asyncio.to_thread(retention.drop_chats_files, request.app.state.db, chat.blobs, conversation_id, files)
    # the journal (WAL) still holds the pages as they were: written into the file and emptied (Х8)
    await request.app.state.db.acall(lambda conn: conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone())
    if checkpoints_of:  # its goals' checkpoints go with it; pruning leaves refs of goals the hub does not know (Н50)
        await asyncio.to_thread(_drop_checkpoints, checkpoints_of)
    if chat.sandboxes is not None:  # its «Песочница» goes with it: worktree, branch, ref (D46), its symbols (19.4)
        await asyncio.to_thread(_drop_sandboxes, chat.sandboxes, conversation_id, attached)
        for project in attached:
            chat.symbols.forget(project.id, sandbox.place(chat.sandboxes, conversation_id, project))
    await asyncio.to_thread(request.app.state.claude_code.chat_gone, conversation_id)
    for kept in (chat.sandbox_broken, chat.seen_files, chat.scales):  # what the hub held for it in memory
        kept.pop(conversation_id, None)
    chat.outside.discard(conversation_id)


def _goal_checkpoints(conn, conversation_id: str) -> dict[str, set[str]]:
    """The projects' folders where the chat's goals keep checkpoints (11.6), and those goals."""
    found: dict[str, set[str]] = {}
    for row in conn.execute(
        "SELECT DISTINCT p.path, c.goal_id FROM goal_checkpoints c JOIN goals g ON g.id = c.goal_id"
        " JOIN projects p ON p.id = c.project_id WHERE g.conversation_id = ?",
        (conversation_id,),
    ):
        found.setdefault(row[0], set()).add(row[1])
    return found


def _drop_checkpoints(found: dict[str, set[str]]) -> None:
    """A deleted chat's goals' checkpoints' refs removed - as far as git lets: what it refuses stays, said in the log
    (the settings' audit, Н50; the pruning no longer takes refs of goals the hub does not know)."""
    for root, goals in found.items():
        try:
            checkpoints.prune(Path(root), goals)
        except OSError as exc:
            log.warning("the checkpoints in %s stay: %s", root, exc)


def _drop_sandboxes(folder, conversation_id: str, attached: list) -> None:
    for project in attached:
        if sandbox.is_git(project):
            try:
                sandbox.discard(folder, conversation_id, project)
            except sandbox.SandboxError as exc:  # the user's git busy: the next start of the hub tries again
                log.warning("the sandbox of %s in %s stays for now: %s", project.name, conversation_id, exc)


@router.post("/conversations/{conversation_id}/messages", status_code=202)
async def send_message(
    conversation_id: str, body: SendMessage, request: Request, client: Annotated[Client, Depends(require_client)]
) -> dict:
    await own_conversation(request, client, conversation_id)
    if body.effort not in EFFORTS:
        raise HTTPException(status_code=422, detail=f"effort must be one of {sorted(EFFORTS)}")
    if not body.content.strip() and not body.files:
        raise HTTPException(status_code=422, detail="an empty message: write something or send a file")
    exists = await request.app.state.db.acall(lambda conn: store.conversation_exists(conn, conversation_id))
    if not exists:
        raise HTTPException(status_code=404, detail="no such conversation")
    if client.name != APP_CLIENT and any(file.path for file in body.files):  # (71.7) the hub opens no file of this
        # computer for a program that only names it
        raise HTTPException(status_code=403, detail="a file by its path is the app's own to send: send its data")
    try:
        user_message = await request.app.state.chat.send(
            conversation_id,
            body.content,
            body.model_id,
            effort=body.effort,
            client_id=client.id,
            confirm_over_budget=body.confirm_over_budget,
            files=[f.model_dump() for f in body.files],
        )
    except BudgetReached as exc:
        detail = {
            "code": "budget_exceeded",
            "message": str(exc),
            "budgets": exc.budgets,
            "can_confirm": exc.can_confirm,  # send again with confirm_over_budget to go ahead
        }
        raise HTTPException(status_code=409, detail=detail) from exc
    except GatewayError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"user_message": user_message}


class GoOn(BaseModel):
    effort: str = DEFAULT_EFFORT
    confirm_over_budget: bool = False  # «Продолжить всё равно»: after a 409 budget_exceeded with can_confirm (329)


@router.post("/conversations/{conversation_id}/continue", status_code=202)
async def continue_answer(
    conversation_id: str, body: GoOn, request: Request, client: Annotated[Client, Depends(require_client)]
) -> dict:
    """(portion 9, step 6; Э2) «Продолжить» under the chat's last answer, one the server broke off: its model writes
    it on (`ChatService.resume`). 409 - nothing to go on with, the chat busy, the model or a budget says no - one
    that allows asking: go on with `confirm_over_budget`, as a message does (problem 329)."""
    await own_conversation(request, client, conversation_id)
    if body.effort not in EFFORTS:
        raise HTTPException(status_code=422, detail=f"effort must be one of {sorted(EFFORTS)}")
    exists = await request.app.state.db.acall(lambda conn: store.conversation_exists(conn, conversation_id))
    if not exists:
        raise HTTPException(status_code=404, detail="no such conversation")
    try:
        broken = await request.app.state.chat.resume(conversation_id, effort=body.effort, client_id=client.id,
                                                     confirm_over_budget=body.confirm_over_budget)  # fmt: skip
    except BudgetReached as exc:  # the window says which budget (Ч50), and asks when it may go over (329)
        detail = {"code": "budget_exceeded", "message": str(exc), "budgets": exc.budgets,
                  "can_confirm": exc.can_confirm}  # fmt: skip
        raise HTTPException(status_code=409, detail=detail) from exc
    except GatewayError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"goes_on": broken["id"]}


@router.post("/conversations/{conversation_id}/cancel")
async def cancel_run(
    conversation_id: str, request: Request, client: Annotated[Client, Depends(require_client)]
) -> dict:
    """«Стоп»: the chat's answer at work is stopped - or, when none is and the chat's goal is being checked, that
    check (ВО5: the criterion's command worked on, and «Стоп» answered that there was nothing to stop)."""
    await own_conversation(request, client, conversation_id)
    state = request.app.state
    return {"cancelled": state.chat.cancel(conversation_id) or await state.goals.stop(conversation_id)}
