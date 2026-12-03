"""/v1/conversations/{id}/sandbox - what the model changed in a «Песочница» chat (D17, stage 9.4b): per project, the
files and the diff; «Применить» puts it onto the project's working tree - all, or the files ticked (17.1, D51) -,
«Отбросить» throws it away. The desktop app only: the user decides what reaches the project. For a coordinator's
run, `tasks` - what its tasks left in their own sandboxes (16.2, D50); /v1/runs/{id}/tasks/apply and /discard take
them.
"""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .. import sandbox as sb
from ..auth import Client
from ..chat import _attached
from ..goals import goal_of
from .connections import _app_only
from .deps import require_client

router = APIRouter(prefix="/v1/conversations")


async def _projects(request: Request, conversation_id: str):
    return await request.app.state.db.acall(lambda conn: _attached(conn, conversation_id))


@router.get("/{conversation_id}/sandbox")
async def sandbox_changes(conversation_id: str, request: Request,
                          client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    _app_only(client)
    folder = request.app.state.chat.sandboxes
    found = []
    for project in await _projects(request, conversation_id):
        if sb.is_git(project):
            try:
                found.append(await asyncio.to_thread(sb.changes, folder, conversation_id, project))
            except sb.SandboxError as exc:
                found.append({"project_id": project.id, "name": project.name, "files": [], "hidden": [], "diff": "",
                              "exists": False, "error": str(exc)})  # fmt: skip
    # `goal`: the chat's goal is open - its copy stays after «Применить» (19.2), and so does what git does not see
    # in it (ВО34): the window warns of losing that only when the copy would go
    goal = await request.app.state.db.acall(lambda conn: goal_of(conn, conversation_id)) is not None
    try:
        tasks = await request.app.state.agents.task_changes(conversation_id)
    except sb.SandboxError as exc:
        return {"projects": found, "goal": goal, "tasks": [], "tasks_error": str(exc)}
    return {"projects": found, "goal": goal, "tasks": tasks}


async def _one(request: Request, conversation_id: str, project_id: str):
    project = next((p for p in await _projects(request, conversation_id) if p.id == project_id), None)
    if project is None:
        raise HTTPException(status_code=404, detail="no such project in this chat")
    return project


class Files(BaseModel):
    # the files ticked (17.1); none: every file git sees - one it does not see (`hidden`, ВО34) goes only named here
    files: list[str] | None = None
    hunks: dict[str, list[int]] | None = None  # of a file, only these hunks (17.4) - their index in its `hunks`


@router.post("/{conversation_id}/sandbox/{project_id}/apply")
async def apply_sandbox(conversation_id: str, project_id: str, request: Request,
                        client: Annotated[Client, Depends(require_client)],
                        body: Files | None = None) -> dict:  # fmt: skip
    """The sandbox's changes onto the project; with `files`, only those, and with `hunks` only those hunks of a
    file - the rest stays in the sandbox (`kept`). A file or hunk that is not there: 409, nothing written; so is a
    file of the project that cannot be replaced - read-only, open in another program (ВО36) - in words. With all
    of it gone the sandbox goes too - but not while the chat's goal is open: it works on there (19.2). While the
    model writes, the choice waits for its turn to end and goes then, before the next turn (19.7): `deferred`; and
    the event `sandbox.applied` (or `sandbox.apply_failed`) says how it went."""
    _app_only(client)
    project = await _one(request, conversation_id, project_id)
    only, hunks = (body.files, body.hunks) if body else (None, None)
    state = request.app.state
    if conversation_id in state.chat.busy:  # not under the running turn's feet: after it
        state.chat.after_turn.setdefault(conversation_id, []).append(
            lambda: _apply(state, conversation_id, project, only, hunks, later=True))  # fmt: skip
        return {"applied": [], "conflicts": [], "kept": [], "deferred": True}
    try:
        return await _apply(state, conversation_id, project, only, hunks)
    except sb.SandboxError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


async def _apply(state, conversation_id: str, project, only, hunks, *, later: bool = False) -> dict:
    goal = await state.db.acall(lambda conn: goal_of(conn, conversation_id))  # it works on there (19.2)
    try:
        done = await asyncio.to_thread(sb.apply, state.chat.sandboxes, conversation_id, project, only, hunks,
                                       keep=goal is not None)  # fmt: skip
    except sb.SandboxError as exc:
        if not later:
            raise
        await state.bus.publish("sandbox.apply_failed", {"conversation_id": conversation_id, "project_id": project.id,
                                                         "detail": str(exc)}, project_id=project.id)  # fmt: skip
        return {}
    forget_copy(state.symbols, state.chat.sandboxes, conversation_id, project)
    said = {"conversation_id": conversation_id, "project_id": project.id, **done, "after_turn": later}
    await state.bus.publish("sandbox.applied", said, project_id=project.id)
    return done


def forget_copy(symbols, folder, conversation_id: str, project) -> None:
    """A sandbox gone takes its index of symbols with it (19.4: a copy has its own)."""
    place = sb.place(folder, conversation_id, project)
    if not (place / ".git").exists():
        symbols.forget(project.id, place)


@router.post("/{conversation_id}/sandbox/{project_id}/discard")
async def discard_sandbox(conversation_id: str, project_id: str, request: Request,
                          client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    """The copy, its branch and its ref go; the project stays as it is. While the model writes, this waits for its
    turn to end, as «Применить» does (19.7; the audit of internal errors, ВО35: the copy went from under the turn,
    the turn's next write put a folder back in its place, and no copy could be made there again): `deferred`; the
    event `sandbox.discarded` (with `after_turn`) or `sandbox.discard_failed` says how it went."""
    _app_only(client)
    project = await _one(request, conversation_id, project_id)
    state = request.app.state
    if conversation_id in state.chat.busy:  # not under the running turn's feet: after it
        state.chat.after_turn.setdefault(conversation_id, []).append(
            lambda: _discard(state, conversation_id, project, later=True))  # fmt: skip
        return {"discarded": None, "deferred": True}
    try:
        await _discard(state, conversation_id, project)
    except sb.SandboxError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"discarded": project.id}


async def _discard(state, conversation_id: str, project, *, later: bool = False) -> None:
    try:
        await asyncio.to_thread(sb.discard, state.chat.sandboxes, conversation_id, project)
    except sb.SandboxError as exc:
        if not later:
            raise
        await state.bus.publish("sandbox.discard_failed", {"conversation_id": conversation_id,
                                                           "project_id": project.id, "detail": str(exc)},
                                project_id=project.id)  # fmt: skip
        return
    forget_copy(state.symbols, state.chat.sandboxes, conversation_id, project)
    said = {"conversation_id": conversation_id, "project_id": project.id, "after_turn": later}
    await state.bus.publish("sandbox.discarded", said, project_id=project.id)
