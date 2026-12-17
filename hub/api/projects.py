"""/v1/projects - the registry, a project's tree, files and git (stage 2, D4).

Reading (tree, file, git) is open to every client with a token - to one other than the window as MCP has it (D32,
D46): a cloud client sees only the projects that allow the cloud, a secret file is not given, text goes through the
secret filter. Adding, changing and removing projects is the app's, and so is saving a file - the user's editor
(D47, step 14.1). File and git work runs on worker threads, so a
slow `git` never holds up the hub. A project is watched from the moment it is added (hub/watch.py) until it is
removed.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .. import changes, projects, schedule, search, symbols
from ..auth import APP_CLIENT, Client
from ..projects import ProjectError
from ..review import ReviewError
from ..secret_filter import clean
from .deps import require_client

router = APIRouter(prefix="/v1")


class NewProject(BaseModel):
    path: str
    name: str = ""


class ProjectPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    cloud_ok: bool | None = None


def _app_only(client: Client) -> None:
    if client.name != APP_CLIENT:
        raise HTTPException(status_code=403, detail="only the desktop app may change the project list")


def _may_see(client: Client, project: projects.Project) -> bool:
    """The window sees every project; a cloud client only those that allow the cloud (D10, D32)."""
    return client.name == APP_CLIENT or not client.cloud or project.cloud_ok


async def _project(request: Request, project_id: str, client: Client | None = None) -> projects.Project:
    try:
        found = await request.app.state.db.acall(lambda conn: projects.get_project(conn, project_id))
    except ProjectError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if client is not None and not _may_see(client, found):
        raise HTTPException(status_code=404, detail=f"no project {project_id}")
    return found


async def _off_loop(fn, *args, **kwargs):
    try:
        return await asyncio.to_thread(fn, *args, **kwargs)
    except ProjectError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:  # a file another program holds, a folder gone meanwhile: words, not a 500 (finding 2)
        raise HTTPException(status_code=400, detail=f"could not read: {exc.strerror or exc}") from exc


@router.get("/projects")
async def list_projects(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    found = await request.app.state.db.acall(projects.list_projects)
    return {"projects": [p.to_json() for p in found if _may_see(client, p)]}


@router.post("/projects", status_code=201)
async def add_project(body: NewProject, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    _app_only(client)
    try:
        project = await request.app.state.db.acall(lambda conn: projects.add_project(conn, body.path, body.name))
    except ProjectError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    request.app.state.watcher.watch(project)
    request.app.state.processes.soon()
    await request.app.state.bus.publish("project.added", {"project": project.to_json()}, project_id=project.id)
    return project.to_json()


@router.patch("/projects/{project_id}")
async def change_project(
    project_id: str, body: ProjectPatch, request: Request, client: Annotated[Client, Depends(require_client)]
) -> dict:
    _app_only(client)
    await _project(request, project_id)
    project = await request.app.state.db.acall(
        lambda conn: projects.update_project(
            conn, project_id, name=body.name, description=body.description, cloud_ok=body.cloud_ok
        )
    )
    await request.app.state.bus.publish("project.changed", {"project": project.to_json()}, project_id=project_id)
    return project.to_json()


@router.delete("/projects/{project_id}", status_code=204)
async def remove_project(project_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> None:
    """Forgets the project; its folder is not touched. Its terminals end with it (ВО37): the window shows them by
    project, and one left running had no tab to stop it with."""
    _app_only(client)
    name = (await _project(request, project_id)).name  # the log keeps it: the row is about to go
    await request.app.state.terminals.end_project(project_id)

    def remove(conn) -> list[dict] | None:  # (A4) its schedules turned off with it, saying why
        return schedule.project_removed(conn, project_id, name) if projects.remove_project(conn, project_id) else None

    turned_off = await request.app.state.db.acall(remove)
    if turned_off is None:
        raise HTTPException(status_code=404, detail="no such project")
    for found in turned_off:
        await request.app.state.bus.publish("schedule.changed", {"schedule": found})
    await request.app.state.terminals.end_project(project_id)  # one started while the first ones were ending
    request.app.state.watcher.unwatch(project_id)
    request.app.state.symbols.forget(project_id)
    request.app.state.processes.soon()
    await request.app.state.bus.publish("project.removed", {"id": project_id, "name": name}, project_id=project_id)


@router.get("/projects/{project_id}/tree")
async def project_tree(
    project_id: str, request: Request, client: Annotated[Client, Depends(require_client)], path: str = ""
) -> dict:
    project = await _project(request, project_id, client)
    return {"path": path, "entries": await _off_loop(projects.tree, project.root, path)}


@router.get("/projects/{project_id}/trees")
async def project_trees(
    project_id: str, request: Request, client: Annotated[Client, Depends(require_client)],
    path: Annotated[list[str], Query(max_length=500)],
) -> dict:  # fmt: skip
    """Several folders at once (`path` given again for each; "" - the project's own), with git asked once: the
    window reads its tree again with every open folder (the «Проекты» audit, finding 10). A folder that is not
    there any more is left out of `folders`. The window's alone."""
    project = await _project(request, project_id, client)
    return {"folders": await _off_loop(projects.trees, project.root, path)}


@router.get("/projects/{project_id}/file")
async def project_file(
    project_id: str, request: Request, client: Annotated[Client, Depends(require_client)], path: str
) -> dict:
    project = await _project(request, project_id, client)
    if client.name != APP_CLIENT and await _off_loop(projects.secret_file, project.root, path):
        raise HTTPException(status_code=403, detail=f"{path} holds secrets: only the window shows it")
    found = await _off_loop(projects.read_file, project.root, path)
    return found if client.name == APP_CLIENT else {**found, "text": clean(found["text"])}


class Saved(BaseModel):
    path: str
    text: str = Field(max_length=changes.MAX_BYTES)
    encoding: str = "utf-8"  # as GET .../file named it: utf-8, utf-8 BOM, cp1251, utf-16
    base: str = ""  # sha256 of the version the editing began from (GET .../file); "" - a new file


@router.put("/projects/{project_id}/file")
async def save_file(
    project_id: str, body: Saved, request: Request, client: Annotated[Client, Depends(require_client)]
) -> dict:
    """The user's save from the window's editor (D47, step 14.1): the window's alone. Written whole, in the file's
    own encoding, BOM and line ends, when the file is still the version the editing began from; else 409 with what
    is there now (`reason`: changed, gone, exists). Kept in «Изменения» as the user's (`save`), to undo like a
    model's change; a secret file's content is not kept. `file.saved` goes out."""
    state = request.app.state
    project = await _project(request, project_id, client)
    folder = state.settings.paths.snapshots

    def write() -> tuple[changes.Planned, tuple[str | None, str] | None]:
        planned = changes.plan_save(project, body.path, body.text, body.encoding, body.base)
        return planned, changes.save(planned, folder)

    try:
        planned, hashes = await asyncio.to_thread(write)
    except changes.Conflict as exc:
        try:
            now = await asyncio.to_thread(projects.read_file, project.root, body.path)
        except ProjectError:
            now = None
        raise HTTPException(status_code=409, detail={"reason": exc.reason, "message": str(exc), "file": now}) from exc
    except (changes.WriteError, OSError) as exc:  # OSError: the disk refused the write itself (finding 4: a 500)
        raise HTTPException(status_code=422, detail=changes.for_window(exc)) from exc
    change = None
    if hashes is not None:
        change = await state.db.acall(lambda conn: changes.record(conn, project.id, planned, hashes, changes.SAVE_TOOL,
                                                                  None, None))  # fmt: skip
    saved = await _off_loop(projects.read_file, project.root, planned.path)
    result = {"path": planned.path, "sha256": saved["sha256"], "size": saved["size"], "encoding": saved["encoding"],
              "eol": saved["eol"], "created": planned.before is None, "change": change}  # fmt: skip
    await state.bus.publish("file.saved", {"project_id": project.id, **result}, project_id=project.id)
    return result


@router.get("/projects/{project_id}/git")
async def project_git(
    project_id: str, request: Request, client: Annotated[Client, Depends(require_client)], log: int = 20
) -> dict:
    project = await _project(request, project_id, client)
    status = await _off_loop(projects.git_status, project.root)
    commits = await _off_loop(projects.git_log, project.root, max(0, min(log, 200)))
    return {**status, "log": commits}


@router.get("/projects/{project_id}/search")
async def project_search(
    project_id: str,
    request: Request,
    client: Annotated[Client, Depends(require_client)],
    q: str,
    regex: bool = False,
    case: str = "smart",
    glob: str = "",
    limit: int = search.MAX_RESULTS,
) -> dict:
    """Lines that match `q` (text, or a regular expression with `regex`), grouped by file (hub/search.py)."""
    project = await _project(request, project_id, client)
    found = await _off_loop(search.search, project.root, q, regex=regex, case=case, glob=glob, limit=limit)
    if client.name != APP_CLIENT:
        found = await _off_loop(_search_for_a_model, project.root, found)
    return found


def _search_for_a_model(root: Path, found: dict) -> dict:
    """As a model's search: no secret file, no secret in a line. Aside from the event loop (audit #11): each file is
    asked by its real file and its other names, and thousands of them held the hub up for seconds."""
    found["files"] = [{**f, "matches": [{**m, "text": clean(m["text"])} for m in f["matches"]]}
                      for f in found["files"] if not projects.secret_file(root, f["path"])]  # fmt: skip
    return found


@router.get("/projects/{project_id}/files")
async def project_files(
    project_id: str, request: Request, client: Annotated[Client, Depends(require_client)], q: str = "", limit: int = 20
) -> dict:
    """Files whose path matches `q`, best first - for picking a file by a few letters (hub/search.py)."""
    project = await _project(request, project_id, client)
    return {"files": await _off_loop(search.find_files, project.root, q, max(1, min(limit, 200)))}


@router.get("/projects/{project_id}/symbols")
async def project_symbols(
    project_id: str,
    request: Request,
    client: Annotated[Client, Depends(require_client)],
    q: str = "",
    path: str = "",
    kind: str = "",
    limit: int = symbols.FIND_LIMIT,
) -> dict:
    """Definitions in the project's code (hub/symbols.py, D26): those named like `q`, or the outline of `path`."""
    project = await _project(request, project_id, client)
    index = request.app.state.symbols
    if path:
        outline = await _off_loop(index.outline, project, path)
        if outline is None:
            raise HTTPException(status_code=400, detail="not a code file the symbol index reads")
        return {"path": path, "symbols": outline}
    if not q.strip():
        raise HTTPException(status_code=422, detail="give q (a name) or path (a file)")
    return await _off_loop(index.find, project, q, kind=kind, limit=max(1, min(limit, 500)))


class ReviewAsk(BaseModel):
    staged: bool = False  # (91, В2) only the changes staged for the commit


@router.post("/projects/{project_id}/review", status_code=202)
async def review_start(project_id: str, body: ReviewAsk, request: Request,
                       client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    """(91.1) «Проверить изменения»: a model reads the changes file by file - notes at their lines, a commit message;
    how far it is - `project.review`, the result - `project.reviewed` and GET here."""
    project = await _project(request, project_id, client)
    try:
        return await request.app.state.reviews.start(project, staged=body.staged)
    except ReviewError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@router.get("/projects/{project_id}/review")
async def review_state(project_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    await _project(request, project_id, client)
    return request.app.state.reviews.state(project_id)


@router.delete("/projects/{project_id}/review")
async def review_stop(project_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    await _project(request, project_id, client)
    return {"stopped": await request.app.state.reviews.stop(project_id)}


@router.get("/projects/{project_id}/diff")
async def project_diff(
    project_id: str,
    request: Request,
    client: Annotated[Client, Depends(require_client)],
    path: str = "",
    staged: bool = False,
) -> dict:
    project = await _project(request, project_id, client)
    if client.name != APP_CLIENT and path and await _off_loop(projects.secret_file, project.root, path):
        raise HTTPException(status_code=403, detail=f"{path} holds secrets: only the window shows its changes")
    found = await _off_loop(projects.git_diff, project.root, path, staged=staged)
    if client.name != APP_CLIENT:
        found = await _off_loop(_diff_for_a_model, project.root, found)
    return found


def _diff_for_a_model(root: Path, found: dict) -> dict:
    """A secret file's changes left out whole, the rest through the filter - aside, as a model's search."""
    return {**found, "diff": clean(projects.diff_without_secrets(root, found["diff"]))}
